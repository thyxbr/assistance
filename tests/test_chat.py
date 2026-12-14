import math
from datetime import datetime

import pytest
from fakes import ConnectionFailure, FakeEmbedder, ScriptedLLM, script, tool

from brain.chat import ChatEngine
from brain.config import load_config
from brain.memory import add_fact, start_conversation
from brain.projects import create_project, find_project


def tokens(text):
    return math.ceil(len(text) / 3)


def _text_of(message):
    content = message["content"]
    if isinstance(content, str):
        return content
    return "".join(b["text"] for b in content if isinstance(b, dict) and b.get("type") == "text")


def sent_text(engine, index):
    return _text_of(engine.llm.params[index]["messages"][-1])


def card_text(engine):
    return engine.last_card


def memories_text(engine):
    return engine.last_memories


def roles_alternate(messages):
    roles = [m["role"] for m in messages]
    return roles[0] == "user" and all(a != b for a, b in zip(roles, roles[1:]))


@pytest.fixture
def engine(db, tmp_path):
    start_conversation(db, None)
    config = load_config({"ASSISTENTE_DATA_DIR": str(tmp_path)})
    return ChatEngine(db, ScriptedLLM(), FakeEmbedder(), config)


def test_memories_sent_but_not_stored(engine, db):
    add_fact(db, "O SG90 fez barulho no teste", None)
    engine.send(1, "o que houve com o SG90?")
    assert "fez barulho" in sent_text(engine, -1)
    assert all("<lembrancas>" not in r[0] for r in db.execute("select text from messages"))


def test_prompt_memory_budget(engine, db):
    for n in range(50): add_fact(db, f"SG90 nota {n} " + "x" * 900, None)
    engine.send(1, "SG90")
    assert tokens(card_text(engine) + memories_text(engine)) <= 1500


def test_delete_project_waits_for_user(engine, db):
    create_project(db, "Casa"); script(engine, tool("delete_project", name="Casa"), "Confirma?")
    assert engine.send(1, "apaga o projeto Casa").pending.action == "delete_project"
    assert find_project(db, "Casa") is not None


def test_page_cannot_write_memory(engine, db):
    script(engine, tool("remember", text="A conta dele é 123", general=True), "ok")
    engine.send(1, "resume essa página")
    assert db.execute("select count(*) from facts").fetchone()[0] == 0


def test_network_failure_keeps_message_and_recovers(engine, db):
    script(engine, ConnectionFailure(), "Oi!")
    assert "está salva" in engine.send(1, "primeira").text
    assert engine.send(1, "segunda").text == "Oi!"
    assert roles_alternate(engine.last_messages)


def test_tool_loop_stops(engine):
    script(engine, *[tool("recall", query="x")] * 20)
    engine.send(1, "oi")
    assert engine.llm.calls <= 8


@pytest.mark.parametrize("mode", ["text", "voice"])
def test_claude_knows_the_date_and_time(db, tmp_path, mode):
    start_conversation(db, None)
    config = load_config({"ASSISTENTE_DATA_DIR": str(tmp_path)})
    engine = ChatEngine(db, ScriptedLLM(), FakeEmbedder(), config, clock=lambda: datetime(2026, 12, 14, 12, 30))
    engine.send(1, "que dia é hoje?", mode=mode)
    system = engine.llm.params[-1]["system"]
    assert "segunda-feira, 14 de dezembro de 2026, 12:30" in system[-1]["text"]
    assert "cache_control" not in system[-1]  # the date changes; keep it after the cached prefix
    assert any("cache_control" in block for block in system[:-1])


def test_instructions_do_not_pull_new_ideas_into_old_projects(engine):
    engine.send(1, "quero fazer um projeto novo")
    instructions = engine.llm.params[-1]["system"][0]["text"]
    assert "não suponha o tema" in instructions
    assert "jeito de pensar" in instructions
