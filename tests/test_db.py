from brain.config import load_config
from brain.db import connect


def test_schema_is_idempotent(tmp_path):
    connect(tmp_path).close()
    assert connect(tmp_path).execute("select count(*) from facts").fetchone()[0] == 0


def test_fts_ignores_accents_and_follows_delete(db):
    db.execute("insert into facts(text, origin) values ('Concluiu a lição do SG90', 'user')")
    hit = "select count(*) from facts_fts where facts_fts match 'licao'"
    assert db.execute(hit).fetchone()[0] == 1
    db.execute("delete from facts")
    assert db.execute(hit).fetchone()[0] == 0


def test_env_overrides_data_dir(tmp_path):
    assert load_config({"ASSISTENTE_DATA_DIR": str(tmp_path)}).data_dir == tmp_path
