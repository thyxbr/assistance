from datetime import timedelta

import pytest
from fakes import FakeEmbedder, ScriptedLLM, script, tool
from routine_fakes import NOW, FakeClock, make_reminder, make_watch

from brain.chat import ChatEngine
from brain.config import Config, load_config
from brain.memory import start_conversation
from brain.meta import get_meta
from brain.notices import add_notice, waiting_count
from brain.routines import get_routine, is_quiet, list_routines
from brain.tools import TOOLS, ToolContext, ToolError, apply_pending, run_tool


@pytest.fixture
def config(tmp_path):
    return Config(data_dir=tmp_path, model="m")


@pytest.fixture
def ctx(db, config):
    return ToolContext(
        db=db, embedder=FakeEmbedder(), min_similarity=0.35, conversation_id=1, project_id=None, turn_id="t",
        user_text="me lembra de treinar às 19:30", now=NOW, config=config,
    )


REMINDER = {"kind": "reminder", "title": "Treinar", "text": "Hora de treinar."}


def test_the_six_tools_are_offered():
    names = {t["name"] for t in TOOLS}
    assert {"create_routine", "list_routines", "update_routine", "cancel_all_routines", "set_quiet_hours",
            "waiting_notices"} <= names


def test_reminder_is_created_at_once_without_confirmation(ctx):
    text = run_tool(ctx, "create_routine", dict(REMINDER, at="2026-12-14T19:30"))
    assert ctx.pending is None and "19:30" in text and list_routines(ctx.db, now=NOW)[0]["title"] == "Treinar"
    assert text == "Rotina 1 criada: lembrete para hoje às 19:30."


def test_relative_time_uses_the_clock_of_the_conversation(ctx):
    run_tool(ctx, "create_routine", dict(REMINDER, in_minutes=10))
    assert get_routine(ctx.db, 1)["next_run_at"] == "2026-12-14T12:40:00"


def test_daily_task_with_weekdays(ctx):
    text = run_tool(ctx, "create_routine", {"kind": "task", "title": "Resumo", "text": "Resume o dia.",
                                             "daily_time": "08:00", "weekdays": [0, 2, 4]})
    assert "seg, qua e sex às 08:00" in text


def test_bad_time_comes_back_as_a_tool_error(ctx):
    with pytest.raises(ToolError, match="já passou"):
        run_tool(ctx, "create_routine", dict(REMINDER, at="2026-12-14T08:00"))
    with pytest.raises(ToolError, match="30 minutos"):
        run_tool(ctx, "create_routine", {"kind": "watch", "title": "x", "text": "y", "every_minutes": 5})


def test_list_routines_shows_numbers(ctx):
    assert "Nenhuma" in run_tool(ctx, "list_routines", {})
    make_reminder(ctx.db, at=NOW + timedelta(hours=7), title="Treinar")
    text = run_tool(ctx, "list_routines", {})
    assert "1" in text and "Treinar" in text and "hoje às 19:30" in text


def test_cancel_one_needs_no_confirmation(ctx):
    make_reminder(ctx.db, in_minutes=10)
    assert "cancelada" in run_tool(ctx, "update_routine", {"id": 1, "action": "cancel"})
    assert ctx.pending is None and list_routines(ctx.db, now=NOW) == []
    with pytest.raises(ToolError):
        run_tool(ctx, "update_routine", {"id": 1, "action": "cancel"})
    with pytest.raises(ToolError):
        run_tool(ctx, "update_routine", {"id": 99, "action": "pause"})


def test_pause_and_resume(ctx):
    make_watch(ctx.db, every_minutes=60)
    assert "pausada" in run_tool(ctx, "update_routine", {"id": 1, "action": "pause"})
    assert "retomada" in run_tool(ctx, "update_routine", {"id": 1, "action": "resume"})
    assert get_routine(ctx.db, 1)["status"] == "active"


def test_cancel_all_asks_first_and_then_cancels(ctx, db):
    make_reminder(db, in_minutes=10)
    make_watch(db, every_minutes=60)
    run_tool(ctx, "cancel_all_routines", {})
    assert ctx.pending.action == "cancel_all_routines" and "2 rotinas" in ctx.pending.description
    assert len(list_routines(db, now=NOW)) == 2  # nothing happened yet
    apply_pending(db, ctx.pending)
    assert list_routines(db) == []


def test_cancel_all_with_nothing_to_cancel_does_not_ask(ctx):
    assert "Não há" in run_tool(ctx, "cancel_all_routines", {}) and ctx.pending is None


def test_waiting_notices_can_be_read_and_marked_seen(ctx, db):
    assert "Nada" in run_tool(ctx, "waiting_notices", {})
    add_notice(db, kind="reminder", title="Lembrete", text="Lembrete perdido das 19:30: Hora de treinar.",
               due_at=NOW, missed=True, status="waiting")
    text = run_tool(ctx, "waiting_notices", {"mark_seen": False})
    assert "Hora de treinar" in text and waiting_count(db) == 1
    text = run_tool(ctx, "waiting_notices", {"mark_seen": True})
    assert "Hora de treinar" in text and waiting_count(db) == 0


def test_set_quiet_hours_and_turn_them_off(ctx, db, config):
    assert "23:30" in run_tool(ctx, "set_quiet_hours", {"start": "23:30", "end": "06:00"})
    assert get_meta(db, "quiet_hours") == "23:30-06:00"
    assert not is_quiet(db, config, NOW.replace(hour=23, minute=0))
    assert "desligado" in run_tool(ctx, "set_quiet_hours", {"enabled": False})
    assert not is_quiet(db, config, NOW.replace(hour=3))
    with pytest.raises(ToolError):
        run_tool(ctx, "set_quiet_hours", {"start": "25:00", "end": "06:00"})


@pytest.fixture
def engine(db, tmp_path):
    start_conversation(db, None)
    config = load_config({"ASSISTENTE_DATA_DIR": str(tmp_path)})
    return ChatEngine(db, ScriptedLLM(), FakeEmbedder(), config, clock=FakeClock(NOW))


def test_instructions_tell_reminders_apart_from_memories(engine):
    engine.send(1, "me lembra de treinar às 19:30")
    instructions = engine.llm.params[-1]["system"][0]["text"]
    assert "Rotinas e lembretes" in instructions and "create_routine" in instructions
    assert "Não use remember para isso" in instructions
    remember = next(t for t in TOOLS if t["name"] == "remember")
    assert "create_routine" in remember["description"]


def test_the_engine_passes_its_clock_to_the_tools(engine, db):
    script(engine, tool("create_routine", kind="reminder", title="Treinar", text="Hora de treinar.", in_minutes=10),
           "Combinado.")
    engine.send(1, "me lembra de treinar daqui a 10 minutos")
    assert get_routine(db, 1)["next_run_at"] == "2026-12-14T12:40:00"
