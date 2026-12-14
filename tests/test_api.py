import pytest
from fakes import FakeEmbedder, ScriptedLLM, script, tool
from fastapi.testclient import TestClient

from brain.api import create_app
from brain.config import load_config
from brain.memory import add_fact, start_conversation

TOKEN = "test-token"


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


@pytest.fixture
def engine(app):
    return app.state.engine


def test_token_required(client):
    assert client.get("/projects").status_code == 401
    assert client.get("/health").status_code == 200


def test_forget_lists_and_deletes_only_chosen(client, auth, db, engine):
    a, b = add_fact(db, "Fonte de 5 V", None), add_fact(db, "Fonte de 12 V", None)
    script(engine, tool("forget", fact_ids=[a]), "Confirma?")
    p = client.post("/conversations/1/messages", data={"text": "esquece a de 5 V"}, headers=auth).json()["pending"]
    assert "Fonte de 5 V" in p["description"] and "12 V" not in p["description"]
    assert client.post(f"/pending/{p['id']}", json={"accept": True}, headers=auth).json() == {"done": True}
    assert [r[0] for r in db.execute("select id from facts")] == [b]
    assert client.post(f"/pending/{p['id']}", json={"accept": True}, headers=auth).status_code == 404


def _history_text(engine):
    """Everything sent to Claude on the last call, as text."""
    parts = []
    for message in engine.llm.params[-1]["messages"]:
        content = message["content"]
        parts.append(content if isinstance(content, str) else " ".join(b.get("text", "") for b in content))
    return "\n".join(parts)


@pytest.mark.parametrize("accept, expected", [(True, "confirmou"), (False, "recusou")])
def test_confirmation_result_reaches_the_conversation(client, auth, engine, accept, expected):
    script(engine, tool("create_project", name="Eletrônica"), "Confirma?")
    p = client.post("/conversations/1/messages", data={"text": "cria o projeto Eletrônica"}, headers=auth).json()["pending"]
    client.post(f"/pending/{p['id']}", json={"accept": accept}, headers=auth)
    client.post("/conversations/1/messages", data={"text": "e agora?"}, headers=auth)
    assert expected in _history_text(engine) and "Criar o projeto Eletrônica" in _history_text(engine)


def test_rejects_non_jpeg(client, auth):
    r = client.post("/conversations/1/messages", data={"text": "olha"}, files={"image": b"<html>"}, headers=auth)
    assert r.status_code == 415


def test_startup_warms_the_embedding_model(db, tmp_path):
    import time

    class RecordingEmbedder(FakeEmbedder):
        def __init__(self):
            self.batches = []

        def documents(self, texts):
            self.batches.append(list(texts))
            return super().documents(texts)

    embedder = RecordingEmbedder()
    config = load_config({"ASSISTENTE_DATA_DIR": str(tmp_path)})
    with TestClient(create_app(config, db, ScriptedLLM(), embedder, TOKEN)):
        deadline = time.monotonic() + 5
        while ["aquecimento"] not in embedder.batches and time.monotonic() < deadline:
            time.sleep(0.01)
    assert embedder.batches[0] == ["aquecimento"]
