import pytest
from fakes import FakeEmbedder, ScriptedLLM, script, tool
from fastapi.testclient import TestClient

from brain.api import create_app
from brain.config import load_config
from brain.memory import add_fact, start_conversation
from brain.projects import (
    create_project,
    ensure_topic,
    find_project,
    list_items,
    merge_preview,
    merge_projects,
    set_item,
)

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


def test_merge_moves_everything_and_removes_source(db):
    a, b = create_project(db, "Casa"), create_project(db, "Mudança", "Trocar de apartamento")
    add_fact(db, "Parede de 2 m", a)
    c = start_conversation(db, a)
    merge_projects(db, a, b)
    assert find_project(db, "Casa") is None
    assert db.execute("select project_id from facts").fetchone()[0] == b
    assert db.execute("select project_id from conversations where id = ?", (c,)).fetchone()[0] == b


def test_photos_move_too(db):
    a, b = create_project(db, "Casa"), create_project(db, "Mudança")
    db.execute("insert into photos(project_id, path) values (?, 'x.jpg')", (a,))
    db.commit()
    merge_projects(db, a, b)
    assert db.execute("select project_id from photos").fetchone()[0] == b


def test_same_name_topics_fuse_and_facts_follow(db):
    a, b = create_project(db, "Bancada"), create_project(db, "Eletrônica")
    ta, tb = ensure_topic(db, a, "Peças"), ensure_topic(db, b, "pecas")
    ensure_topic(db, a, "Lições")
    add_fact(db, "Comprou resistores", a, topic_id=ta)
    merge_projects(db, a, b)
    names = [r[0] for r in db.execute("select name from topics where project_id = ? order by name", (b,))]
    assert names == ["Lições", "pecas"]
    assert db.execute("select topic_id from facts").fetchone()[0] == tb


def test_same_item_keeps_target_and_is_shown_before(db):
    a, b = create_project(db, "Bancada"), create_project(db, "Eletrônica")
    set_item(db, a, "Peças", "Servo SG90", 2)
    set_item(db, a, "pecas", "LED", 10)
    set_item(db, b, "Peças", "servo sg90", 3)
    preview = merge_preview(db, a, b)
    assert "Servo SG90" in preview and "fica 3" in preview and "não 2" in preview
    merge_projects(db, a, b)
    assert [(i["name"], i["quantity"]) for i in list_items(db, b, "Peças")] == [("LED", 10), ("servo sg90", 3)]


def test_goal_is_copied_only_when_target_has_none_and_progress_is_kept(db):
    a, b = create_project(db, "Casa", "Reformar"), create_project(db, "Mudança")
    c = create_project(db, "Obra", "Outro objetivo")
    db.execute("update projects set last_point = 'p', next_step = 'n' where id = ?", (b,))
    db.commit()
    merge_projects(db, a, b)
    merge_projects(db, c, b)
    row = db.execute("select goal, last_point, next_step from projects where id = ?", (b,)).fetchone()
    assert tuple(row) == ("Reformar", "p", "n")


def test_merge_is_all_or_nothing(db, monkeypatch):
    a, b = create_project(db, "Casa"), create_project(db, "Mudança")
    add_fact(db, "Parede de 2 m", a)
    real_execute = db.execute

    class Failing:
        """Connection proxy that fails on the last step, deleting the source project."""

        def __getattr__(self, name):
            return getattr(db, name)

        def __enter__(self):
            return db.__enter__()

        def __exit__(self, *args):
            return db.__exit__(*args)

        def execute(self, sql, *params):
            if sql.startswith("delete from projects"):
                raise RuntimeError("boom")
            return real_execute(sql, *params)

    with pytest.raises(RuntimeError):
        merge_projects(Failing(), a, b)
    assert db.execute("select project_id from facts").fetchone()[0] == a


def test_invalid_merges_raise(db):
    a = create_project(db, "Casa")
    with pytest.raises(ValueError):
        merge_projects(db, a, a)
    with pytest.raises(ValueError):
        merge_projects(db, a, 999)


def test_merge_waits_for_user(engine, db):
    create_project(db, "Casa")
    create_project(db, "Mudança")
    script(engine, tool("merge_projects", source="Casa", target="Mudança"), "Confirma?")
    pending = engine.send(1, "junta o projeto Casa no Mudança").pending
    assert pending.action == "merge_projects" and "Casa" in pending.description and "Mudança" in pending.description
    assert find_project(db, "Casa") is not None


def test_confirmed_merge_through_the_api(client, auth, db, engine):
    create_project(db, "Casa")
    create_project(db, "Mudança")
    script(engine, tool("merge_projects", source="Casa", target="Mudança"), "Confirma?")
    p = client.post("/conversations/1/messages", data={"text": "junta"}, headers=auth).json()["pending"]
    assert client.post(f"/pending/{p['id']}", json={"accept": True}, headers=auth).json() == {"done": True}
    assert find_project(db, "Casa") is None


def test_merging_a_project_into_itself_is_refused(engine, db):
    create_project(db, "Casa")
    script(engine, tool("merge_projects", source="Casa", target="casa"), "Não dá.")
    assert engine.send(1, "junta Casa com Casa").pending is None


def test_unknown_project_is_refused(engine, db):
    create_project(db, "Casa")
    script(engine, tool("merge_projects", source="Casa", target="Nada"), "Não achei.")
    assert engine.send(1, "junta Casa com Nada").pending is None
