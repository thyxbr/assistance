import threading
import time
from datetime import timedelta

import pytest
from fakes import FakeEmbedder, ScriptedLLM
from fastapi.testclient import TestClient
from routine_fakes import NOW, ExplodingLLM, FakeClock, make_reminder, make_watch, spend

from brain.api import create_app
from brain.config import load_config
from brain.db import connect
from brain.memory import start_conversation
from brain.meta import set_meta
from brain.notices import add_notice, due_notices
from brain.scheduler import RoutineScheduler

TOKEN = "test-token"


@pytest.fixture
def config(tmp_path):
    return load_config({"ASSISTENTE_DATA_DIR": str(tmp_path)})


@pytest.fixture
def clock():
    return FakeClock(NOW)


@pytest.fixture
def client(db, config, clock):
    return TestClient(create_app(config, db, ScriptedLLM(), FakeEmbedder(), TOKEN, clock=clock))


@pytest.fixture
def auth():
    return {"Authorization": f"Bearer {TOKEN}"}


def test_routes_need_the_token(client):
    for path in ("/routines", "/routines/status", "/notices"):
        assert client.get(path).status_code == 401, path
    for path in ("/routines/1/pause", "/notices/1/dismiss", "/notices/dismiss-all", "/notices/1/wait"):
        assert client.post(path).status_code == 401, path
    assert client.post("/notices/1/delivered", json={"how": "voice"}).status_code == 401


def test_health_says_routines(client):
    assert client.get("/health").json()["routines"] is True


def test_list_pause_resume_cancel(client, auth, db):
    make_reminder(db, at=NOW + timedelta(hours=7), title="Treinar")
    make_watch(db, every_minutes=60, title="Servo")
    listed = client.get("/routines", headers=auth).json()
    assert [r["title"] for r in listed] == ["Servo", "Treinar"]
    assert listed[1]["schedule"] == "hoje às 19:30" and listed[1]["next_run_at"] == "2026-12-14T19:30:00"
    body = client.post("/routines/2/pause", headers=auth).json()
    assert body["ok"] is True and body["routine"]["status"] == "paused"
    assert client.post("/routines/2/resume", headers=auth).json()["routine"]["status"] == "active"
    assert client.post("/routines/1/cancel", headers=auth).json()["routine"]["status"] == "cancelled"
    assert [r["id"] for r in client.get("/routines", headers=auth).json()] == [2]
    assert {r["id"] for r in client.get("/routines?all=1", headers=auth).json()} == {1, 2}


def test_unknown_routine_is_404_and_bad_transition_is_409(client, auth, db):
    assert client.post("/routines/9/pause", headers=auth).status_code == 404
    make_reminder(db, in_minutes=5)
    assert client.post("/routines/1/resume", headers=auth).status_code == 409
    assert client.post("/routines/1/delete", headers=auth).status_code in (404, 405, 422)


def test_due_then_delivered_leaves_both_lists(client, auth, db):
    notice = add_notice(db, kind="reminder", title="Lembrete", text="Hora de treinar.", due_at=NOW)
    [due] = client.get("/notices?status=due", headers=auth).json()
    assert due["id"] == notice and due["text"] == "Hora de treinar." and due["status"] == "pending"
    assert client.post(f"/notices/{notice}/delivered", json={"how": "voice"}, headers=auth).json() == {"ok": True}
    assert client.get("/notices?status=due", headers=auth).json() == []
    assert client.get("/notices", headers=auth).json() == []
    assert client.post("/notices/99/delivered", json={"how": "voice"}, headers=auth).status_code == 404
    assert client.post(f"/notices/{notice}/delivered", json={"how": "fax"}, headers=auth).status_code == 422


def test_due_uses_the_clock(client, auth, db, clock):
    add_notice(db, kind="reminder", title="Lembrete", text="Depois.", due_at=NOW + timedelta(minutes=1))
    assert client.get("/notices?status=due", headers=auth).json() == []
    clock.now = NOW + timedelta(minutes=1)
    assert len(client.get("/notices?status=due", headers=auth).json()) == 1


def test_wait_moves_to_the_waiting_list_and_dismiss_all_empties_it(client, auth, db):
    first = add_notice(db, kind="reminder", title="Lembrete", text="a", due_at=NOW)
    second = add_notice(db, kind="watch", title="Servo", text="b", due_at=NOW)
    assert client.post(f"/notices/{first}/wait", headers=auth).json() == {"ok": True}
    assert client.post(f"/notices/{second}/wait", headers=auth).json() == {"ok": True}
    assert [n["id"] for n in client.get("/notices", headers=auth).json()] == [first, second]
    assert client.post(f"/notices/{first}/dismiss", headers=auth).json() == {"ok": True}
    assert client.post("/notices/dismiss-all", headers=auth).json() == {"dismissed": 1}
    assert client.get("/notices?status=waiting", headers=auth).json() == []
    assert client.get("/notices?status=other", headers=auth).status_code == 422


def test_status_reports_quiet_hours_spending_and_counts(client, auth, db, clock):
    make_reminder(db, in_minutes=5)
    add_notice(db, kind="reminder", title="Lembrete", text="a", due_at=NOW, status="waiting")
    spend(db, kind="routine_watch", usd=0.25, when=NOW)
    spend(db, kind="chat", usd=3.0, when=NOW)
    status = client.get("/routines/status", headers=auth).json()
    assert status == {
        "quiet_hours": {"enabled": True, "start": "22:00", "end": "07:00", "now_quiet": False},
        "spent_today_usd": 0.25, "daily_limit_usd": 1.0, "limit_reached": False, "active": 1, "waiting": 1,
    }
    set_meta(db, "quiet_hours", "off")
    clock.now = NOW.replace(hour=23)
    quiet = client.get("/routines/status", headers=auth).json()["quiet_hours"]
    assert quiet == {"enabled": False, "start": None, "end": None, "now_quiet": False}


def test_scheduler_starts_and_stops_with_the_app(db, config, tmp_path):
    make_reminder(db, at=NOW + timedelta(minutes=1))
    scheduler = RoutineScheduler(lambda: connect(tmp_path), lambda conn: ExplodingLLM(), None, config,
                                 clock=FakeClock(NOW + timedelta(minutes=2)), every=0.05)
    app = create_app(config, db, ScriptedLLM(), FakeEmbedder(), TOKEN, scheduler=scheduler)
    with TestClient(app):
        deadline = time.monotonic() + 5
        while not due_notices(db, NOW + timedelta(minutes=2)) and time.monotonic() < deadline:
            time.sleep(0.02)
        assert scheduler.running
    assert not scheduler.running and len(due_notices(db, NOW + timedelta(minutes=2))) == 1


class SlowLLM(ScriptedLLM):
    """A Claude call that takes as long as the test wants."""

    def __init__(self):
        super().__init__()
        self.inside = threading.Event()
        self.release = threading.Event()

    def create(self, kind, **params):
        self.inside.set()
        self.release.wait(10)
        return super().create(kind, **params)


def test_a_slow_chat_reply_does_not_delay_a_reminder(db, config, tmp_path, auth):
    """The chat holds the API lock inside a slow Claude call; the scheduler, with its own
    connection, still creates the notice on time."""
    start_conversation(db, None)
    make_reminder(db, at=NOW + timedelta(minutes=1), text="Hora de treinar.")
    clock = FakeClock(NOW)
    scheduler = RoutineScheduler(lambda: connect(tmp_path), lambda conn: ExplodingLLM(), None, config,
                                 clock=clock, every=0.05)
    llm = SlowLLM()
    app = create_app(config, db, llm, FakeEmbedder(), TOKEN, scheduler=scheduler, clock=clock)
    other = connect(tmp_path)
    with TestClient(app) as client:
        chat = threading.Thread(
            target=lambda: client.post("/conversations/1/messages", data={"text": "oi"}, headers=auth)
        )
        chat.start()
        try:
            assert llm.inside.wait(5)  # the chat is inside Claude, holding the API lock
            clock.now = NOW + timedelta(minutes=1, seconds=1)
            deadline = time.monotonic() + 5
            while not due_notices(other, clock.now) and time.monotonic() < deadline:
                time.sleep(0.02)
            assert [n["text"] for n in due_notices(other, clock.now)] == ["Hora de treinar."]
            assert chat.is_alive()  # the reply is still not back
        finally:
            llm.release.set()
            chat.join(10)
    other.close()
