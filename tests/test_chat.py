import math
from itertools import count
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from fakes import FakeEmbedder, usage

from brain.chat import ChatEngine
from brain.config import load_config
from brain.memory import add_fact, start_conversation
from brain.projects import create_project, find_project

_ids = count(1)


class ScriptedLLM:
    """Fake brain.llm.LLM: returns scripted responses in order, then plain 'ok'."""

    def __init__(self):
        self.replies = []
        self.params = []

    @property
    def calls(self):
        return len(self.params)

    def create(self, kind, **params):
        self.params.append(params)
        reply = self.replies.pop(0) if self.replies else "ok"
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, str):
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text=reply)], stop_reason="end_turn", usage=usage()
            )
        return reply


def tool(tool_name, /, **args):
    block = SimpleNamespace(type="tool_use", id=f"toolu_{next(_ids)}", name=tool_name, input=args)
    return SimpleNamespace(content=[block], stop_reason="tool_use", usage=usage())


def ConnectionFailure():
    return anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))


def script(engine, *replies):
    engine.llm.replies.extend(replies)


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
