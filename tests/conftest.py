from types import SimpleNamespace

import pytest
from fakes import FakeClient, FakeEmbedder

from brain.db import connect


@pytest.fixture
def db(tmp_path):
    conn = connect(tmp_path)
    yield conn
    conn.close()


@pytest.fixture
def fake():
    return FakeEmbedder()


@pytest.fixture
def fake_client():
    return FakeClient()


@pytest.fixture
def seeded(db, fake):
    from brain.embeddings import backfill
    from brain.memory import add_fact, supersede_fact
    from brain.projects import create_project

    electronics = create_project(db, "Eletrônica")
    english = create_project(db, "Inglês")
    add_fact(db, "Tem três servos pequenos", electronics)
    add_fact(db, "O SG90 fez barulho no teste", electronics)
    old = add_fact(db, "Usa fonte de 9 V", electronics)
    new = add_fact(db, "Usa fonte de 5 V", electronics)
    supersede_fact(db, old, new)
    add_fact(db, "Prefere fonte de bancada ajustável", None)
    add_fact(db, "Treinou a palavra ship no restaurante", english)
    backfill(db, fake)
    return SimpleNamespace(electronics=electronics, english=english)


@pytest.fixture
def llm():
    from fakes import JsonLLM

    return JsonLLM()


@pytest.fixture
def fake_keyring(monkeypatch):
    """An in-memory stand-in for the keyring module. The real credential is never touched."""
    import sys

    store = {}
    module = SimpleNamespace(
        saved=set(),
        get_password=lambda service, user: store.get((service, user)),
    )

    def set_password(service, user, value):
        store[(service, user)] = value
        module.saved.add((service, user))

    module.set_password = set_password
    monkeypatch.setitem(sys.modules, "keyring", module)
    monkeypatch.delenv("ASSISTENTE_BACKUP_KEY", raising=False)
    return module
