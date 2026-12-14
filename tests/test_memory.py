from brain.guard import redact
from brain.memory import (
    add_fact,
    forget_facts,
    save_message,
    start_conversation,
    supersede_fact,
)


def test_secrets_are_not_stored(db):
    c = start_conversation(db, None)
    save_message(db, c, "t1", "user", "minha senha é abacaxi77")
    fact = add_fact(db, "A chave é sk-ant-api03-abcdefghijklmnop", None)
    assert "abacaxi77" not in db.execute("select text from messages").fetchone()[0]
    assert "sk-ant" not in db.execute("select text from facts where id=?", (fact,)).fetchone()[0]


def test_normal_numbers_survive():
    assert redact("Fonte de 5 V e 2 A, pedido 12345678901") == "Fonte de 5 V e 2 A, pedido 12345678901"


def test_forget_erases_fact_and_whole_turn(db):
    c = start_conversation(db, None)
    save_message(db, c, "t1", "user", "Moro na rua Azul")
    save_message(db, c, "t1", "assistant", "Anotado: rua Azul")
    save_message(db, c, "t2", "user", "Gosto de café")
    forget_facts(db, [add_fact(db, "Mora na rua Azul", None, turn_id="t1")])
    assert [r[0] for r in db.execute("select text from messages")] == ["Gosto de café"]
    assert db.execute("select count(*) from facts").fetchone()[0] == 0


def test_superseded_fact_stays_in_history(db):
    old, new = add_fact(db, "Usa fonte de 9 V", None), add_fact(db, "Usa fonte de 5 V", None)
    supersede_fact(db, old, new)
    assert db.execute("select valid_to from facts where id=?", (old,)).fetchone()[0] is not None
