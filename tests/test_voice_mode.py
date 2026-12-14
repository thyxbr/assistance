import pytest
from fakes import FakeEmbedder, ScriptedLLM, script
from fastapi.testclient import TestClient

from brain.api import create_app
from brain.chat import ChatEngine, split_voice_reply
from brain.config import load_config
from brain.memory import start_conversation

TOKEN = "test-token"


@pytest.fixture
def engine(db, tmp_path):
    start_conversation(db, None)
    config = load_config({"ASSISTENTE_DATA_DIR": str(tmp_path)})
    return ChatEngine(db, ScriptedLLM(), FakeEmbedder(), config)


@pytest.fixture
def app(db, tmp_path):
    start_conversation(db, None)
    config = load_config({"ASSISTENTE_DATA_DIR": str(tmp_path)})
    return create_app(config, db, ScriptedLLM(), FakeEmbedder(), TOKEN)


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def auth():
    return {"Authorization": f"Bearer {TOKEN}"}


def system_text(engine):
    return "\n".join(block["text"] for block in engine.llm.params[-1]["system"])


def test_voice_reply_is_split(engine):
    script(engine, 'Separei três opções. Estão na tela.<painel titulo="Fontes de 5 V">- A\n- B\n- C</painel>')
    reply = engine.send(1, "compara fontes", mode="voice")
    assert reply.text == "Separei três opções. Estão na tela."
    assert reply.panel == {"title": "Fontes de 5 V", "markdown": "- A\n- B\n- C"}


def test_voice_mode_changes_instructions_only_in_voice(engine):
    engine.send(1, "oi", mode="voice")
    assert "painel" in system_text(engine)
    engine.send(1, "oi")
    assert "painel" not in system_text(engine)


def test_long_spoken_answer_overflows_to_panel(engine):
    script(engine, " ".join(f"Frase número {n} bem comprida para encher o texto falado." for n in range(30)))
    reply = engine.send(1, "explica", mode="voice")
    assert len(reply.text) <= 600 and reply.panel["title"] == "Detalhes"


def test_text_mode_is_unchanged(engine):
    script(engine, "**Oi**")
    reply = engine.send(1, "oi")
    assert reply.text == "**Oi**" and reply.panel is None


def test_full_reply_is_stored_in_history(engine, db):
    raw = 'Dito.<painel titulo="T">detalhe</painel>'
    script(engine, raw)
    engine.send(1, "oi", mode="voice")
    stored = db.execute("select text from messages where role = 'assistant'").fetchone()[0]
    assert stored == raw


def test_unknown_mode_is_refused(engine):
    with pytest.raises(ValueError):
        engine.send(1, "oi", mode="x")


def test_route_accepts_mode(client, auth, app):
    script(app.state.engine, 'Dito.<painel titulo="T">x</painel>')
    body = client.post("/conversations/1/messages", data={"text": "oi", "mode": "voice"}, headers=auth).json()
    assert body["text"] == "Dito." and body["panel"]["title"] == "T"
    assert client.post("/conversations/1/messages", data={"text": "oi", "mode": "x"}, headers=auth).status_code == 422


def test_route_default_is_text(client, auth, app):
    script(app.state.engine, 'Dito.<painel titulo="T">x</painel>')
    body = client.post("/conversations/1/messages", data={"text": "oi"}, headers=auth).json()
    assert body["text"] == 'Dito.<painel titulo="T">x</painel>' and body["panel"] is None


@pytest.mark.parametrize(
    "raw, spoken, panel",
    [
        ("Só isso.", "Só isso.", None),
        ('<painel titulo="Lista">- a</painel>Antes vem a fala.', "Antes vem a fala.", {"title": "Lista", "markdown": "- a"}),
        ("Falo.<painel>sem título</painel>", "Falo.", {"title": "Detalhes", "markdown": "sem título"}),
        ('Falo.<painel titulo="Aberto">sem fechar', "Falo.", {"title": "Aberto", "markdown": "sem fechar"}),
        ('Falo.<painel titulo="A">um</painel><painel titulo="B">dois</painel>', "Falo.",
         {"title": "A", "markdown": "um\n\ndois"}),
    ],
)
def test_split_voice_reply(raw, spoken, panel):
    assert split_voice_reply(raw) == (spoken, panel)


def test_panel_only_reply_still_says_something():
    spoken, panel = split_voice_reply('<painel titulo="T">detalhe</painel>')
    assert spoken and panel == {"title": "T", "markdown": "detalhe"}


def test_health_says_the_brain_knows_voice_mode(client):
    assert client.get("/health").json()["voice"] is True
