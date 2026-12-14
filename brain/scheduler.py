"""The routine scheduler: a thread with its own database connection that turns due
routines into notices.

Reminders never call Claude: the sentence to speak was written when the reminder was
created, so they keep working with the API down or the monthly limit reached."""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Callable
from datetime import datetime, timedelta

import anthropic

from brain.llm import BudgetExceeded
from brain.meta import get_meta, set_meta
from brain.notices import expire_pending, insert_notice
from brain.routine_runner import RoutineError, routine_cost_today, run_task, run_watch
from brain.routines import Schedule, fmt, is_quiet, next_run, parse_time, routine_dict

log = logging.getLogger(__name__)

MISSED_AFTER = timedelta(minutes=5)  # later than this: the PC was off or asleep
TASK_CATCH_UP = timedelta(hours=6)
RETRY_AFTER = timedelta(minutes=10)
MAX_ERRORS = 3

REMINDER_TITLE = "Lembrete"
MISSED_REMINDER = "Lembrete perdido das {time}: {text}"
MISSED_TASK = "Tarefa perdida das {time}: {title}."
LIMIT_KEY = "routines_limit_notice"  # local date of the last "limit reached" notice
DAILY_LIMIT_TEXT = "As rotinas com inteligência chegaram ao limite de gasto de hoje. Os lembretes continuam."
MONTHLY_LIMIT_TEXT = "As rotinas com inteligência pararam: o limite de gasto do mês foi atingido. Os lembretes continuam."


def _notice_status(db: sqlite3.Connection, config, now: datetime) -> str:
    return "waiting" if is_quiet(db, config, now) else "pending"


def _fire_reminder(db: sqlite3.Connection, config, row: sqlite3.Row, now: datetime) -> int:
    schedule = Schedule.from_json(row["schedule_json"])
    due = parse_time(row["next_run_at"])
    missed = now - due > MISSED_AFTER
    text = MISSED_REMINDER.format(time=f"{due:%H:%M}", text=row["text"]) if missed else row["text"]
    status = "waiting" if missed else _notice_status(db, config, now)
    upcoming = next_run(schedule, now)  # never replays each missed occurrence
    with db:
        notice_id = insert_notice(
            db, kind="reminder", title=REMINDER_TITLE, text=text, due_at=now, routine_id=row["id"],
            missed=missed, status=status,
        )
        db.execute(
            "update routines set next_run_at = ?, status = case when ? is null then 'done' else status end, "
            "last_run_at = ?, last_result = ?, error_count = 0 where id = ?",
            (fmt(upcoming), fmt(upcoming), fmt(now), "Aviso perdido." if missed else "Aviso criado.", row["id"]),
        )
    return notice_id


def record_failure(db: sqlite3.Connection, config, row: sqlite3.Row, now: datetime, reason: str) -> int | None:
    """One more error: retry in RETRY_AFTER (or at the next occurrence, if sooner). The third
    error in a row pauses the routine and leaves a system notice. Returns that notice's id."""
    errors = int(row["error_count"] or 0) + 1
    if errors >= MAX_ERRORS:
        text = (
            f'A rotina "{row["title"]}" pausou depois de três erros seguidos. '
            f"Para tentar de novo, diga: retoma a rotina {row['id']}."
        )
        with db:
            db.execute(
                "update routines set status = 'paused', error_count = ?, pause_reason = ?, last_run_at = ?, "
                "last_result = ? where id = ?",
                (errors, f"Três erros seguidos. Último: {reason}", fmt(now), reason, row["id"]),
            )
            return insert_notice(
                db, kind="system", title="Rotina pausada", text=text, due_at=now, routine_id=row["id"],
                status=_notice_status(db, config, now),
            )
    retry = now.replace(microsecond=0) + RETRY_AFTER
    try:
        upcoming = next_run(Schedule.from_json(row["schedule_json"]), now)
    except (ValueError, KeyError, TypeError):
        upcoming = None
    if upcoming is not None and upcoming < retry:
        retry = upcoming
    with db:
        db.execute(
            "update routines set error_count = ?, next_run_at = ?, last_run_at = ?, last_result = ? where id = ?",
            (errors, fmt(retry), fmt(now), reason, row["id"]),
        )
    return None


def _limit_reached(db: sqlite3.Connection, config, now: datetime, text: str) -> int | None:
    """The AI routine does not run and does not count an error. One system notice per local day."""
    today = now.date().isoformat()
    if get_meta(db, LIMIT_KEY) == today:
        return None
    with db:
        notice_id = insert_notice(
            db, kind="system", title="Limite das rotinas", text=text, due_at=now,
            status=_notice_status(db, config, now),
        )
    set_meta(db, LIMIT_KEY, today)
    return notice_id


def _failure_reason(error: Exception) -> str:
    if isinstance(error, RoutineError):
        return str(error)
    if isinstance(error, anthropic.APIConnectionError):
        return "Não consegui falar com o Claude."
    if isinstance(error, anthropic.APIStatusError):
        return f"O Claude respondeu com erro {error.status_code}."
    return "Erro na API do Claude."


def _skip_late_task(db: sqlite3.Connection, row: sqlite3.Row, schedule: Schedule, due: datetime, now: datetime):
    """A task more than TASK_CATCH_UP late is not redone. Returns the missed notice id, if any."""
    upcoming = next_run(schedule, now)
    with db:
        if upcoming is not None:
            db.execute("update routines set next_run_at = ? where id = ?", (fmt(upcoming), row["id"]))
            return None
        db.execute("update routines set next_run_at = null, status = 'done', last_result = ? where id = ?",
                   ("Tarefa perdida.", row["id"]))
        return insert_notice(
            db, kind="task", title=row["title"], text=MISSED_TASK.format(time=f"{due:%H:%M}", title=row["title"]),
            due_at=now, routine_id=row["id"], missed=True, status="waiting",
        )


def _run_ai(db: sqlite3.Connection, llm, embedder, config, row: sqlite3.Row, now: datetime, result: dict) -> bool:
    """Run one watch or task. Returns True when Claude was called (even if it failed)."""
    schedule = Schedule.from_json(row["schedule_json"])
    due = parse_time(row["next_run_at"])
    if row["kind"] == "task" and now - due > TASK_CATCH_UP:
        notice = _skip_late_task(db, row, schedule, due, now)
        if notice is not None:
            result["notices"].append(notice)
        result["ran"].append(row["id"])
        return False
    if routine_cost_today(db, now) >= config.routines_daily_limit_usd:
        result["limit_reached"] = True
        notice = _limit_reached(db, config, now, DAILY_LIMIT_TEXT)
        if notice is not None:
            result["notices"].append(notice)
        return False

    routine = routine_dict(row, now)
    # The Claude call happens outside any database transaction.
    try:
        outcome = run_watch(llm, routine, now) if row["kind"] == "watch" else run_task(
            db, llm, embedder, routine, config, now
        )
    except BudgetExceeded:
        result["limit_reached"] = True
        notice = _limit_reached(db, config, now, MONTHLY_LIMIT_TEXT)
        if notice is not None:
            result["notices"].append(notice)
        return True
    except (anthropic.APIError, RoutineError) as error:
        log.warning("Routine %s failed: %s", row["id"], _failure_reason(error))
        notice = record_failure(db, config, row, now, _failure_reason(error))
        if notice is not None:
            result["notices"].append(notice)
        result["ran"].append(row["id"])
        return True

    upcoming = next_run(schedule, now)
    with db:
        if row["kind"] == "watch":
            notice = None
            if outcome.changed:
                notice = insert_notice(
                    db, kind="watch", title=row["title"], text=outcome.notice, due_at=now, routine_id=row["id"],
                    status=_notice_status(db, config, now),
                )
            last = outcome.notice if outcome.changed else "Sem novidade."
            db.execute("update routines set state = ? where id = ?", (outcome.state, row["id"]))
        else:
            notice = insert_notice(
                db, kind="task", title=row["title"], text=outcome.text, due_at=now, routine_id=row["id"],
                panel=outcome.panel, status=_notice_status(db, config, now),
            )
            last = outcome.text
        db.execute(
            "update routines set error_count = 0, last_run_at = ?, last_result = ?, next_run_at = ?, "
            "status = case when ? is null then 'done' else status end where id = ?",
            (fmt(now), last[:1000], fmt(upcoming), fmt(upcoming), row["id"]),
        )
    if notice is not None:
        result["notices"].append(notice)
    result["ran"].append(row["id"])
    return True


def tick(db: sqlite3.Connection, llm, embedder, config, now: datetime) -> dict:
    """One pass: expire unclaimed notices, then run every due active routine, oldest first.
    Reminders never call Claude; at most one watch or task calls Claude per tick.
    Returns {"ran": [routine ids], "notices": [notice ids], "limit_reached": bool}."""
    result = {"ran": [], "notices": [], "limit_reached": False}
    expire_pending(db, now)
    rows = db.execute(
        "select * from routines where status = 'active' and next_run_at is not null and next_run_at <= ? "
        "order by next_run_at, id",
        (fmt(now),),
    ).fetchall()
    ai_called = False  # at most one AI routine per tick
    for row in rows:
        try:
            if row["kind"] == "reminder":
                result["notices"].append(_fire_reminder(db, config, row, now))
                result["ran"].append(row["id"])
            elif not ai_called:
                ai_called = _run_ai(db, llm, embedder, config, row, now, result)
        except Exception as error:  # one broken routine never blocks the others
            if isinstance(error, sqlite3.OperationalError) and row["kind"] == "reminder":
                # e.g. "database is locked": not the reminder's fault, and retrying costs nothing.
                # (An AI routine still counts the error, so a lasting problem never re-calls Claude.)
                log.warning("Reminder %s will be retried on the next tick: %s", row["id"], error)
                continue
            log.exception("Routine %s failed", row["id"])
            try:
                notice = record_failure(db, config, row, now, f"Erro interno: {type(error).__name__}.")
                if notice is not None:
                    result["notices"].append(notice)
            except Exception:
                log.exception("Could not record the failure of routine %s", row["id"])
    return result


class RoutineScheduler:
    """Runs tick() every `every` seconds in its own thread. The thread opens its own
    connection (open_db) and its own LLM (make_llm(conn)); it never touches the API's
    connection or lock, so a slow chat reply does not delay a reminder."""

    def __init__(
        self,
        open_db: Callable[[], sqlite3.Connection],
        make_llm: Callable[[sqlite3.Connection], object],
        embedder,
        config,
        *,
        clock: Callable[[], datetime] = datetime.now,
        every: float = 15.0,
    ):
        self.open_db = open_db
        self.make_llm = make_llm
        self.embedder = embedder
        self.config = config
        self.clock = clock
        self.every = every
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()  # one tick at a time
        self._db: sqlite3.Connection | None = None
        self._llm = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _ensure(self):
        if self._db is None:
            self._db = self.open_db()
            self._llm = self.make_llm(self._db)
        return self._db, self._llm

    def run_once(self) -> dict:
        with self._lock:
            db, llm = self._ensure()
            return tick(db, llm, self.embedder, self.config, self.clock())

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception:
                log.exception("Routine tick failed")
            self._stop.wait(self.every)

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="routine-scheduler", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            if self._thread.is_alive():  # inside a long Claude call; it is a daemon thread
                log.warning("Routine scheduler did not stop within %s s", timeout)
                return
            self._thread = None
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None
                self._llm = None
