import base64
import time
from datetime import datetime, timedelta

import pytest
from fakes import DownLLM, FakeEmbedder, ScriptedLLM, script
from fastapi.testclient import TestClient

from brain.api import create_app
from brain.backup import list_backups
from brain.config import load_config
from brain.maintenance import run_due, status
from brain.memory import add_fact, start_conversation
from brain.meta import get_meta, set_meta

KEY = bytes(range(32))
TOKEN = "test-token"
MONDAY = datetime(2026, 12, 14, 9, 0)


@pytest.fixture
def config(tmp_path):
    return load_config({"ASSISTENTE_DATA_DIR": str(tmp_path), "ASSISTENTE_BACKUP_DIR": str(tmp_path / "copias")})


def test_backup_once_a_day_and_cleanup_once_a_week(db, tmp_path, fake, llm, config):
    first = run_due(db, llm, fake, config, now=MONDAY, key=KEY)
    assert first["backup"] and first["cleanup"] is not None
    again = run_due(db, llm, fake, config, now=MONDAY + timedelta(hours=3), key=KEY)
    assert again == {"backup": None, "cleanup": None, "errors": []}
    tuesday = run_due(db, llm, fake, config, now=MONDAY + timedelta(days=1), key=KEY)
    assert tuesday["backup"] and tuesday["cleanup"] is None
    assert run_due(db, llm, fake, config, now=MONDAY + timedelta(days=7), key=KEY)["cleanup"] is not None


def test_old_backups_expire_after_a_new_one(db, fake, llm, config):
    for day in range(1, 5):
        run_due(db, llm, fake, config, now=datetime(2026, 10, day, 9, 0), key=KEY)
    run_due(db, llm, fake, config, now=datetime(2026, 12, 14, 9, 0), key=KEY)
    assert [p.name for p in list_backups(config.backup_dir)] == ["assistente-2026-12-14.db.enc"]


def test_busy_brain_postpones_cleanup_but_not_backup(db, fake, llm, config):
    result = run_due(db, llm, fake, config, now=MONDAY, key=KEY, idle=False)
    assert result["backup"] and result["cleanup"] is None and get_meta(db, "last_cleanup_at") is None


def test_broken_backup_folder_does_not_stop_cleanup(db, fake, llm, tmp_path):
    blocked = tmp_path / "arquivo"
    blocked.write_text("x")
    config = load_config({"ASSISTENTE_DATA_DIR": str(tmp_path), "ASSISTENTE_BACKUP_DIR": str(blocked / "sub")})
    result = run_due(db, llm, fake, config, now=MONDAY, key=KEY)
    assert result["backup"] is None and result["errors"] and result["cleanup"] is not None
    assert status(db, config)["last_error"]
    assert get_meta(db, "last_backup_at") is None


def test_broken_cleanup_does_not_stop_backup(db, fake, config, monkeypatch):
    def boom(*args):
        raise RuntimeError("falhou")

    monkeypatch.setattr("brain.maintenance.run_cleanup", boom)
    result = run_due(db, ScriptedLLM(), fake, config, now=MONDAY, key=KEY)
    assert result["backup"] and result["cleanup"] is None and result["errors"]
    assert get_meta(db, "last_cleanup_at") is None


def test_skipped_cleanup_is_tried_again(db, fake, config):
    add_fact(db, "Mora em Curitiba", None)  # something for Claude to summarize
    run_due(db, DownLLM(), fake, config, now=MONDAY, key=KEY)
    assert get_meta(db, "last_cleanup_at") is None
    assert get_meta(db, "last_maintenance_error")


def test_success_clears_the_error(db, fake, llm, config):
    add_fact(db, "Mora em Curitiba", None)
    run_due(db, DownLLM(), fake, config, now=MONDAY, key=KEY)
    assert get_meta(db, "last_maintenance_error")
    run_due(db, llm, fake, config, now=MONDAY + timedelta(hours=1), key=KEY)
    assert get_meta(db, "last_maintenance_error") is None
    assert get_meta(db, "last_cleanup_at")


def test_no_folder_or_no_key_skips_backup_and_status_says_why(db, fake, llm, tmp_path, config, monkeypatch):
    off = load_config({"ASSISTENTE_DATA_DIR": str(tmp_path), "ASSISTENTE_BACKUP_DIR": "off"})
    assert run_due(db, llm, fake, off, now=MONDAY, key=KEY)["backup"] is None
    assert "desligada" in status(db, off)["backup_note"]
    monkeypatch.delenv("ASSISTENTE_BACKUP_KEY", raising=False)
    monkeypatch.setitem(__import__("sys").modules, "keyring", None)
    assert run_due(db, llm, fake, config, now=MONDAY)["backup"] is None
    assert "chave" in status(db, config)["backup_note"]


@pytest.fixture
def app(db, config, monkeypatch):
    monkeypatch.setenv("ASSISTENTE_BACKUP_KEY", base64.b64encode(KEY).decode())
    start_conversation(db, None)
    return create_app(config, db, ScriptedLLM(), FakeEmbedder(), TOKEN)


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def auth():
    return {"Authorization": f"Bearer {TOKEN}"}


def test_routes_need_token_and_report_status(client, auth):
    assert client.get("/maintenance").status_code == 401
    assert client.post("/maintenance/run", json={}).status_code == 401
    assert set(client.get("/maintenance", headers=auth).json()) >= {"last_backup_at", "last_cleanup_at", "backups"}


def test_run_route_forces_what_was_asked(client, auth, config, db):
    set_meta(db, "last_cleanup_at", datetime.now().isoformat(timespec="seconds"))  # not due
    first = client.post("/maintenance/run", json={}, headers=auth).json()
    assert first["backup"] and first["cleanup"] is None
    again = client.post("/maintenance/run", json={"backup": True, "cleanup": True}, headers=auth).json()
    assert again["backup"] and again["cleanup"] is not None
    assert client.get("/maintenance", headers=auth).json()["backups"] == 1


def test_messages_mark_activity_and_the_scheduler_is_off_by_default(client, auth, app):
    script(app.state.engine, "ok")
    assert app.state.maintenance_thread is None and app.state.last_activity() is None
    client.post("/conversations/1/messages", data={"text": "oi"}, headers=auth)
    assert time.monotonic() - app.state.last_activity() < 5
