from brain.db import SCHEMA_VERSION, connect
from brain.memory import add_fact
from brain.meta import delete_meta, get_meta, set_meta
from brain.projects import build_card, create_project


def test_old_database_gains_meta_and_keeps_data(tmp_path):
    conn = connect(tmp_path)
    add_fact(conn, "Mora em Curitiba", None)
    conn.execute("drop table meta")
    conn.execute("alter table facts drop column merged_into")
    conn.execute("pragma user_version = 2")
    conn.commit()
    conn.close()
    conn = connect(tmp_path)
    assert tuple(conn.execute("select text, merged_into from facts").fetchone()) == ("Mora em Curitiba", None)
    assert get_meta(conn, "profile") is None
    assert conn.execute("pragma user_version").fetchone()[0] == SCHEMA_VERSION


def test_migration_is_safe_to_rerun(tmp_path):
    conn = connect(tmp_path)
    conn.execute("pragma user_version = 2")  # tables are already new: a half-applied migration
    conn.commit()
    conn.close()
    conn = connect(tmp_path)
    assert conn.execute("pragma user_version").fetchone()[0] == SCHEMA_VERSION


def test_meta_set_replaces(db):
    set_meta(db, "profile", "a")
    set_meta(db, "profile", "b")
    assert get_meta(db, "profile") == "b" and get_meta(db, "nada", "x") == "x"


def test_meta_delete(db):
    set_meta(db, "profile", "a")
    delete_meta(db, "profile")
    delete_meta(db, "profile")
    assert get_meta(db, "profile") is None


def test_card_starts_with_profile_and_stays_in_budget(db):
    set_meta(db, "profile", "Mora em Curitiba. " + "x" * 5000)
    for n in range(200):
        create_project(db, f"Projeto {n} " + "x" * 50)
    card = build_card(db, None)
    assert card.startswith("Sobre o usuário: Mora em Curitiba.") and "Projetos:" in card and len(card) <= 2400
    assert len(card.split("\n")[0]) <= len("Sobre o usuário: ") + 600
