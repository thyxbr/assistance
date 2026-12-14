from brain.projects import (
    build_card,
    create_project,
    find_project,
    list_items,
    set_item,
    update_progress,
)


def test_find_ignores_case_and_accents(db):
    pid = create_project(db, "Eletrônica")
    assert find_project(db, "eletronica")["id"] == pid


def test_item_quantity_is_exact(db):
    pid = create_project(db, "Eletrônica")
    set_item(db, pid, "Peças", "Servo SG90", 3)
    set_item(db, pid, "Peças", "Servo SG90", 2)
    assert [(i["name"], i["quantity"]) for i in list_items(db, pid, "Peças")] == [("Servo SG90", 2)]


def test_card_has_open_project_progress_only(db):
    a, b = create_project(db, "Eletrônica"), create_project(db, "Inglês")
    update_progress(db, a, "Terminou o LED", "Escolher a fonte")
    update_progress(db, b, "Restaurante", "Treinar ship")
    card = build_card(db, a)
    assert "Escolher a fonte" in card and "Inglês" in card and "Treinar ship" not in card


def test_card_stays_in_budget(db):
    for n in range(200): create_project(db, f"Projeto {n} " + "x" * 50)
    assert len(build_card(db, None)) <= 2400
