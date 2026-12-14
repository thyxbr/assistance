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

from brain.notices import expire_pending, insert_notice
from brain.routines import Schedule, fmt, is_quiet, next_run, parse_time

log = logging.getLogger(__name__)

MISSED_AFTER = timedelta(minutes=5)  # later than this: the PC was off or asleep
TASK_CATCH_UP = timedelta(hours=6)
RETRY_AFTER = timedelta(minutes=10)
MAX_ERRORS = 3

REMINDER_TITLE = "Lembrete"
MISSED_REMINDER = "Lembrete perdido das {time}: {text}"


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


def tick(db: sqlite3.Connection, llm, embedder, config, now: datetime) -> dict:
    """One pass: expire unclaimed notices, then run every due active routine, oldest first.
    Returns {"ran": [routine ids], "notices": [notice ids], "limit_reached": bool}."""
    result = {"ran": [], "notices": [], "limit_reached": False}
    expire_pending(db, now)
    rows = db.execute(
        "select * from routines where status = 'active' and next_run_at is not null and next_run_at <= ? "
        "order by next_run_at, id",
        (fmt(now),),
    ).fetchall()
    for row in rows:
        try:
            if row["kind"] == "reminder":
                result["notices"].append(_fire_reminder(db, config, row, now))
                result["ran"].append(row["id"])
        except Exception as error:  # one broken routine never blocks the others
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
