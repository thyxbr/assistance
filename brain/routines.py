"""Routines (reminders, watches and tasks): schedules, storage and quiet hours.

All times here are naive local PC time, the same as ChatEngine.clock. Nothing in this
module reads the clock: callers pass `now`."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from brain.meta import get_meta, set_meta

KINDS = ("reminder", "watch", "task")
STATUSES = ("active", "paused", "done", "cancelled")
ACTIONS = ("pause", "resume", "cancel")
MAX_ACTIVE = 50
MIN_WATCH_MINUTES = 30
MIN_REPEATING_TASK_MINUTES = 60
QUIET_HOURS_KEY = "quiet_hours"
DEFAULT_QUIET_HOURS = "22:00-07:00"
TIME_FORMAT = "%Y-%m-%dT%H:%M:%S"

WHEN_KEYS = ("at", "in_minutes", "daily_time", "every_minutes")
WEEKDAY_SHORT = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")
KIND_NAMES = {"reminder": "lembrete", "watch": "vigia", "task": "tarefa"}


@dataclass(frozen=True)
class Schedule:
    type: str  # "once" | "daily" | "interval"
    at: datetime | None = None
    time: time | None = None
    weekdays: tuple[int, ...] = ()  # empty: every day; 0 = Monday
    minutes: int | None = None

    def to_json(self) -> str:
        return json.dumps(
            {
                "type": self.type,
                "at": self.at.strftime(TIME_FORMAT) if self.at else None,
                "time": self.time.strftime("%H:%M") if self.time else None,
                "weekdays": list(self.weekdays),
                "minutes": self.minutes,
            }
        )

    @classmethod
    def from_json(cls, text: str) -> Schedule:
        data = json.loads(text)
        kind = data["type"]
        if kind not in ("once", "daily", "interval"):
            raise ValueError(f"Unknown schedule type: {kind}")
        return cls(
            type=kind,
            at=datetime.strptime(data["at"], TIME_FORMAT) if data.get("at") else None,
            time=_parse_hhmm(data["time"]) if data.get("time") else None,
            weekdays=tuple(int(d) for d in data.get("weekdays") or ()),
            minutes=int(data["minutes"]) if data.get("minutes") is not None else None,
        )


def fmt(moment: datetime | None) -> str | None:
    return moment.strftime(TIME_FORMAT) if moment is not None else None


def parse_time(text: str | None) -> datetime | None:
    return datetime.strptime(text, TIME_FORMAT) if text else None


def _parse_hhmm(text) -> time:
    try:
        hours, minutes = str(text).strip().split(":")
        if len(hours) not in (1, 2) or len(minutes) != 2:
            raise ValueError
        return time(int(hours), int(minutes))
    except (ValueError, TypeError):
        raise ValueError(f"Use a hora no formato HH:MM (por exemplo 08:00), não {text!r}.") from None


def _positive_int(value, name: str) -> int:
    try:
        number = int(value)
        if isinstance(value, bool) or number != float(value):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError(f"{name} precisa ser um número inteiro de minutos.") from None
    if number < 1:
        raise ValueError(f"{name} precisa ser pelo menos 1 minuto.")
    return number


def _given(args: dict, key: str) -> bool:
    value = args.get(key)
    return value is not None and value != ""


def parse_schedule(args: dict, kind: str, now: datetime) -> Schedule:
    """The schedule from a tool call's arguments. Raises ValueError in Portuguese, ready to
    show to Claude (and from there to the user)."""
    if kind not in KINDS:
        raise ValueError("Tipo de rotina desconhecido: use reminder, watch ou task.")
    given = [key for key in WHEN_KEYS if _given(args, key)]
    if not given:
        raise ValueError("Diga quando: at (AAAA-MM-DDTHH:MM), in_minutes, daily_time (HH:MM) ou every_minutes.")
    if len(given) > 1:
        raise ValueError("Use só um jeito de marcar a hora: at, in_minutes, daily_time ou every_minutes.")
    key = given[0]
    now = now.replace(microsecond=0)

    if key == "at":
        try:
            at = datetime.fromisoformat(str(args["at"]).strip())
        except ValueError:
            raise ValueError(f"Data e hora inválidas: {args['at']!r}. Use AAAA-MM-DDTHH:MM.") from None
        at = at.replace(tzinfo=None, second=0, microsecond=0)
        if at <= now:
            raise ValueError(f"Esse horário já passou ({at:%d/%m %H:%M}). Agora são {now:%d/%m %H:%M}.")
        return Schedule("once", at=at)

    if key == "in_minutes":
        minutes = _positive_int(args["in_minutes"], "in_minutes (minutos)")
        return Schedule("once", at=now + timedelta(minutes=minutes))

    if key == "daily_time":
        weekdays = args.get("weekdays") or []
        if not isinstance(weekdays, (list, tuple)):
            weekdays = [weekdays]
        try:
            days = sorted({int(d) for d in weekdays})
        except (ValueError, TypeError):
            days = [-1]
        if any(d < 0 or d > 6 for d in days):
            raise ValueError("Dias da semana vão de 0 (segunda) a 6 (domingo).")
        if len(days) == 7:
            days = []
        return Schedule("daily", time=_parse_hhmm(args["daily_time"]), weekdays=tuple(days))

    minutes = _positive_int(args["every_minutes"], "every_minutes (minutos)")
    if kind == "watch" and minutes < MIN_WATCH_MINUTES:
        raise ValueError(f"Uma vigia confere no mínimo a cada {MIN_WATCH_MINUTES} minutos.")
    if kind == "task" and minutes < MIN_REPEATING_TASK_MINUTES:
        raise ValueError(f"Uma tarefa repetida roda no mínimo a cada {MIN_REPEATING_TASK_MINUTES} minutos.")
    return Schedule("interval", minutes=minutes)


def next_run(schedule: Schedule, after: datetime) -> datetime | None:
    """The first occurrence strictly after `after`, or None when there is none left."""
    if schedule.type == "once":
        return schedule.at if schedule.at is not None and schedule.at > after else None
    if schedule.type == "interval":
        return after.replace(microsecond=0) + timedelta(minutes=schedule.minutes or 1)
    day = after.date()
    for _ in range(9):
        candidate = datetime.combine(day, schedule.time or time())
        if candidate > after and (not schedule.weekdays or candidate.weekday() in schedule.weekdays):
            return candidate
        day += timedelta(days=1)
    return None


def first_run(schedule: Schedule, now: datetime) -> datetime | None:
    return next_run(schedule, now.replace(microsecond=0))


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " e " + items[-1]


def describe_schedule(schedule: Schedule, now: datetime) -> str:
    """'hoje às 19:30', 'todo dia às 08:00', 'seg, qua e sex às 07:00', 'a cada 60 minutos'."""
    if schedule.type == "once" and schedule.at is not None:
        at = schedule.at
        if at.date() == now.date():
            day = "hoje"
        elif at.date() == now.date() + timedelta(days=1):
            day = "amanhã"
        elif at.year == now.year:
            day = f"{at:%d/%m}"
        else:
            day = f"{at:%d/%m/%Y}"
        return f"{day} às {at:%H:%M}"
    if schedule.type == "daily":
        hour = (schedule.time or time()).strftime("%H:%M")
        if not schedule.weekdays:
            return f"todo dia às {hour}"
        return f"{_join([WEEKDAY_SHORT[d] for d in schedule.weekdays])} às {hour}"
    minutes = schedule.minutes or 1
    return "a cada 1 minuto" if minutes == 1 else f"a cada {minutes} minutos"


# Storage


def routine_dict(row: sqlite3.Row, now: datetime) -> dict:
    """A routine as the API and the tools show it (Contract 3), plus the watch state."""
    try:
        schedule = describe_schedule(Schedule.from_json(row["schedule_json"]), now)
    except (ValueError, KeyError, TypeError):
        schedule = "horário inválido"
    return {
        "id": row["id"],
        "kind": row["kind"],
        "title": row["title"],
        "text": row["text"],
        "schedule": schedule,
        "next_run_at": row["next_run_at"],
        "status": row["status"],
        "pause_reason": row["pause_reason"],
        "last_run_at": row["last_run_at"],
        "last_result": row["last_result"],
        "error_count": row["error_count"],
        "state": row["state"],
        "project_id": row["project_id"],
    }


def active_count(db: sqlite3.Connection) -> int:
    return db.execute("select count(*) from routines where status = 'active'").fetchone()[0]


def create_routine(
    db: sqlite3.Connection, kind: str, title: str, text: str, schedule: Schedule, *, now: datetime,
    project_id: int | None = None,
) -> int:
    if kind not in KINDS:
        raise ValueError("Tipo de rotina desconhecido: use reminder, watch ou task.")
    title = " ".join(str(title or "").split())
    text = str(text or "").strip()
    if not title:
        raise ValueError("Dê um título curto para a rotina.")
    if not text:
        raise ValueError("O texto da rotina está vazio.")
    if active_count(db) >= MAX_ACTIVE:
        raise ValueError(f"Já existem {MAX_ACTIVE} rotinas ativas. Cancele alguma antes de criar outra.")
    first = first_run(schedule, now)
    if first is None:
        raise ValueError("Esse horário já passou.")
    with db:
        cur = db.execute(
            "insert into routines(kind, title, text, schedule_json, next_run_at, project_id) values (?, ?, ?, ?, ?, ?)",
            (kind, title, text, schedule.to_json(), fmt(first), project_id),
        )
    return cur.lastrowid


def get_routine(db: sqlite3.Connection, routine_id: int, *, now: datetime | None = None) -> dict | None:
    row = db.execute("select * from routines where id = ?", (routine_id,)).fetchone()
    return None if row is None else routine_dict(row, now or datetime.now())


def list_routines(db: sqlite3.Connection, include_finished: bool = False, *, now: datetime | None = None) -> list[dict]:
    """Active and paused routines (all of them with include_finished), by next run."""
    where = "" if include_finished else "where status in ('active', 'paused')"
    rows = db.execute(
        f"select * from routines {where} order by next_run_at is null, next_run_at, id"
    ).fetchall()
    moment = now or datetime.now()
    return [routine_dict(r, moment) for r in rows]


def set_status(db: sqlite3.Connection, routine_id: int, action: str, *, now: datetime) -> dict:
    """pause, resume or cancel. LookupError when the routine does not exist, ValueError when
    the change makes no sense."""
    if action not in ACTIONS:
        raise ValueError(f"Ação desconhecida: {action}. Use pause, resume ou cancel.")
    row = db.execute("select * from routines where id = ?", (routine_id,)).fetchone()
    if row is None:
        raise LookupError(f"A rotina {routine_id} não existe.")
    status = row["status"]
    if action == "pause":
        if status != "active":
            raise ValueError(f"A rotina {routine_id} não está ativa.")
        with db:
            db.execute("update routines set status = 'paused', pause_reason = null where id = ?", (routine_id,))
    elif action == "resume":
        if status != "paused":
            raise ValueError(f"A rotina {routine_id} não está pausada.")
        schedule = Schedule.from_json(row["schedule_json"])
        moment = now.replace(microsecond=0)
        if schedule.type == "once":
            upcoming = max(schedule.at, moment) if schedule.at else moment  # a past one runs now
        else:
            upcoming = next_run(schedule, moment)
        with db:
            db.execute(
                "update routines set status = 'active', pause_reason = null, error_count = 0, next_run_at = ? "
                "where id = ?",
                (fmt(upcoming), routine_id),
            )
    else:
        if status == "cancelled":
            raise ValueError(f"A rotina {routine_id} já foi cancelada.")
        if status == "done":
            raise ValueError(f"A rotina {routine_id} já terminou.")
        with db:
            db.execute("update routines set status = 'cancelled', next_run_at = null where id = ?", (routine_id,))
    return get_routine(db, routine_id, now=now)


def cancel_all(db: sqlite3.Connection) -> int:
    """Cancel every active and paused routine. Returns how many."""
    with db:
        cur = db.execute(
            "update routines set status = 'cancelled', next_run_at = null where status in ('active', 'paused')"
        )
    return cur.rowcount


# Quiet hours


def _parse_window(text: str | None) -> tuple[time, time] | None:
    value = (text or "").strip().lower()
    if value in ("", "off"):
        return None
    start, _, end = value.partition("-")
    window = (_parse_hhmm(start), _parse_hhmm(end))
    return None if window[0] == window[1] else window


def quiet_window(db: sqlite3.Connection, config) -> tuple[time, time] | None:
    """(start, end) of the quiet hours, or None when they are off. What the user set through
    Claude (meta) beats ASSISTENTE_QUIET_HOURS. A broken value falls back to 22:00-07:00."""
    value = get_meta(db, QUIET_HOURS_KEY)
    if value is None:
        value = getattr(config, "quiet_hours", DEFAULT_QUIET_HOURS)
    try:
        return _parse_window(value)
    except ValueError:
        return _parse_window(DEFAULT_QUIET_HOURS)


def is_quiet(db: sqlite3.Connection, config, now: datetime) -> bool:
    window = quiet_window(db, config)
    if window is None:
        return False
    start, end = window
    moment = now.time()
    if start < end:
        return start <= moment < end
    return moment >= start or moment < end  # crosses midnight


def set_quiet_hours(db: sqlite3.Connection, start: str | None, end: str | None) -> None:
    """Both None turns the quiet hours off."""
    if start is None and end is None:
        set_meta(db, QUIET_HOURS_KEY, "off")
        return
    if start is None or end is None:
        raise ValueError("Diga o começo e o fim do horário de silêncio (HH:MM).")
    first, last = _parse_hhmm(start), _parse_hhmm(end)
    if first == last:
        raise ValueError("O começo e o fim do horário de silêncio são iguais.")
    set_meta(db, QUIET_HOURS_KEY, f"{first:%H:%M}-{last:%H:%M}")
