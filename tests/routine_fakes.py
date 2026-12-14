"""Test doubles and helpers for routines. Never touch the network or the real clock."""

from __future__ import annotations

from datetime import datetime, timezone

from brain.routines import create_routine, parse_schedule

NOW = datetime(2026, 12, 14, 12, 30)  # a Monday


class Exploded(BaseException):
    """Raised by ExplodingLLM. A BaseException, so no `except Exception` can hide it."""


class ExplodingLLM:
    """Any call fails the test: reminders must never need Claude."""

    def __init__(self):
        self.calls = 0

    def create(self, kind, **params):
        self.calls += 1
        raise Exploded(f"Claude was called ({kind}) where it must not be")

    def month_cost(self):
        return 0.0


class FakeClock:
    """A clock the test moves by hand."""

    def __init__(self, now: datetime = NOW):
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _schedule_args(at=None, in_minutes=None, daily_time=None, weekdays=None, every_minutes=None) -> dict:
    args = {}
    if at is not None:
        args["at"] = at.strftime("%Y-%m-%dT%H:%M") if isinstance(at, datetime) else at
    if in_minutes is not None:
        args["in_minutes"] = in_minutes
    if daily_time is not None:
        args["daily_time"] = daily_time
    if weekdays is not None:
        args["weekdays"] = weekdays
    if every_minutes is not None:
        args["every_minutes"] = every_minutes
    return args


def make_routine(db, kind, *, title, text, now=NOW, **when) -> int:
    schedule = parse_schedule(_schedule_args(**when), kind, now)
    return create_routine(db, kind, title, text, schedule, now=now)


def make_reminder(db, *, text="Hora de treinar.", title="Treinar", now=NOW, **when) -> int:
    return make_routine(db, "reminder", title=title, text=text, now=now, **when)


def make_watch(db, *, text="Avisa se algo mudar.", title="Vigia", now=NOW, **when) -> int:
    return make_routine(db, "watch", title=title, text=text, now=now, **when)


def make_task(db, *, text="Faz um resumo do dia.", title="Resumo", now=NOW, **when) -> int:
    return make_routine(db, "task", title=title, text=text, now=now, **when)


def spend(db, *, kind: str, usd: float, when: datetime) -> None:
    """A usage row as brain.llm.LLM writes it: created_at in UTC. `when` is local time."""
    created = when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with db:
        db.execute("insert into usage(kind, cost_usd, created_at) values (?, ?, ?)", (kind, usd, created))


def all_notices(db) -> list[dict]:
    from brain.notices import notice_dict

    return [notice_dict(r) for r in db.execute("select * from notices order by id")]
