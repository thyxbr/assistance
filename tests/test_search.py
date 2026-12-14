from fakes import DownEmbedder

from brain.search import search


def test_meaning_and_exact_code_both_work(db, seeded, fake):
    assert search(db, fake, "aquele motorzinho", None, min_similarity=.5)[0].text == "Tem três servos pequenos"
    assert search(db, fake, "SG90", None, min_similarity=.5)[0].text == "O SG90 fez barulho no teste"


def test_irrelevant_question_returns_nothing(db, seeded, fake):
    assert search(db, fake, "qual a capital da França?", None, min_similarity=.5) == []


def test_open_project_first_then_others(db, seeded, fake):
    hits = search(db, fake, "fonte", seeded.electronics, min_similarity=.5)
    assert {h.project for h in hits} <= {"Eletrônica", "Geral"}
    assert search(db, fake, "ship", seeded.electronics, min_similarity=.5)[0].project == "Inglês"


def test_old_facts_are_hidden(db, seeded, fake):
    assert all("9 V" not in h.text for h in search(db, fake, "fonte", None, min_similarity=.5))


def test_works_without_ollama(db, seeded):
    assert search(db, DownEmbedder(), "SG90", None, min_similarity=.5)[0].text == "O SG90 fez barulho no teste"


def test_query_with_fts_symbols_does_not_crash(db, seeded, fake):
    assert isinstance(search(db, fake, 'fonte" OR (*) -5V:', None, min_similarity=.5), list)
