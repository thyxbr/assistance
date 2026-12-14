from datetime import timedelta

import pytest
from routine_fakes import NOW, make_reminder

from brain.notices import (
    add_notice,
    dismiss_all,
    due_notices,
    expire_pending,
    mark,
    waiting_count,
    waiting_notices,
)


def test_pending_notice_is_due_then_delivered(db):
    notice = add_notice(db, kind="reminder", title="Lembrete", text="Hora de treinar.", due_at=NOW)
    assert due_notices(db, NOW - timedelta(seconds=1)) == []
    [due] = due_notices(db, NOW)
    assert due == {
        "id": notice, "routine_id": None, "kind": "reminder", "title": "Lembrete", "text": "Hora de treinar.",
        "panel": None, "due_at": "2026-12-14T12:30:00", "missed": False, "status": "pending",
    }
    mark(db, notice, "delivered", how="voice")
    assert due_notices(db, NOW) == [] and waiting_notices(db) == []
    assert db.execute("select delivered_how from notices").fetchone()[0] == "voice"


def test_panel_round_trip(db):
    add_notice(db, kind="task", title="Resumo", text="Pronto.", due_at=NOW,
               panel={"title": "Resumo", "markdown": "- a"})
    assert due_notices(db, NOW)[0]["panel"] == {"title": "Resumo", "markdown": "- a"}


def test_unclaimed_notice_moves_to_the_waiting_list_after_90_seconds(db):
    notice = add_notice(db, kind="reminder", title="Lembrete", text="Hora de treinar.", due_at=NOW)
    assert expire_pending(db, NOW + timedelta(seconds=60)) == 0
    assert expire_pending(db, NOW + timedelta(seconds=91)) == 1 and [n["id"] for n in waiting_notices(db)] == [notice]
    assert waiting_count(db) == 1


def test_wait_puts_it_on_the_list_oldest_first(db):
    newer = add_notice(db, kind="reminder", title="Lembrete", text="b", due_at=NOW + timedelta(minutes=5))
    older = add_notice(db, kind="system", title="Aviso", text="a", due_at=NOW, status="waiting", missed=True)
    mark(db, newer, "waiting")
    assert [n["id"] for n in waiting_notices(db)] == [older, newer]
    assert waiting_notices(db)[0]["missed"] is True


def test_dismiss_all_only_touches_the_waiting_list(db):
    pending = add_notice(db, kind="reminder", title="Lembrete", text="a", due_at=NOW)
    add_notice(db, kind="reminder", title="Lembrete", text="b", due_at=NOW, status="waiting")
    add_notice(db, kind="reminder", title="Lembrete", text="c", due_at=NOW, status="waiting")
    assert dismiss_all(db) == 2 and waiting_count(db) == 0
    assert [n["id"] for n in due_notices(db, NOW)] == [pending]


def test_mark_unknown_or_bad_status(db):
    with pytest.raises(LookupError):
        mark(db, 42, "dismissed")
    notice = add_notice(db, kind="reminder", title="Lembrete", text="a", due_at=NOW)
    with pytest.raises(ValueError):
        mark(db, notice, "exploded")
    with pytest.raises(ValueError):
        add_notice(db, kind="alarm", title="x", text="y", due_at=NOW)


def test_notice_survives_its_routine_being_deleted(db):
    routine = make_reminder(db, in_minutes=5)
    notice = add_notice(db, kind="reminder", title="Lembrete", text="a", due_at=NOW, routine_id=routine)
    assert due_notices(db, NOW)[0]["routine_id"] == routine
    with db:
        db.execute("delete from routines")
    [left] = due_notices(db, NOW)
    assert left["id"] == notice and left["routine_id"] is None
