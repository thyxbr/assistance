"""Projects, topics, items and the short card sent with every message."""

from __future__ import annotations

import sqlite3
import unicodedata
from pathlib import Path

from brain.meta import get_meta

Row = sqlite3.Row

CARD_LIMIT = 2400  # about 800 tokens at ceil(len / 3)


def normalize(text: str) -> str:
    """Lowercase, accent-free and single-spaced, for name comparisons."""
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(plain.casefold().split())


# Projects


def find_project(db: sqlite3.Connection, name: str) -> Row | None:
    wanted = normalize(name)
    for row in db.execute("select * from projects order by id"):
        if normalize(row["name"]) == wanted:
            return row
    return None


def create_project(db: sqlite3.Connection, name: str, goal: str = "") -> int:
    name = " ".join(name.split())
    if not name:
        raise ValueError("Project name is empty")
    if find_project(db, name) is not None:
        raise ValueError(f"Project already exists: {name}")
    with db:
        cur = db.execute("insert into projects(name, goal) values (?, ?)", (name, goal))
    return cur.lastrowid


_BY_RECENT_USE = """
select p.*,
       max(p.created_at,
           coalesce((select max(created_at) from conversations c where c.project_id = p.id), ''),
           coalesce((select max(created_at) from facts f where f.project_id = p.id), '')
       ) as used_at
from projects p
where p.archived = ?
order by used_at desc, p.id desc
"""


def list_projects(db: sqlite3.Connection, archived: bool = False) -> list[Row]:
    """Active projects (or archived ones), most recently used first."""
    return db.execute(_BY_RECENT_USE, (int(archived),)).fetchall()


def update_progress(db: sqlite3.Connection, project_id: int, last_point: str, next_step: str) -> None:
    with db:
        db.execute(
            "update projects set last_point = ?, next_step = ? where id = ?",
            (last_point, next_step, project_id),
        )


def archive_project(db: sqlite3.Connection, project_id: int) -> None:
    with db:
        db.execute("update projects set archived = 1 where id = ?", (project_id,))


def delete_project(db: sqlite3.Connection, project_id: int) -> None:
    """Delete the project and everything in it, including photo files."""
    paths = [r["path"] for r in db.execute("select path from photos where project_id = ?", (project_id,))]
    with db:
        db.execute("delete from photos where project_id = ?", (project_id,))
        db.execute("delete from facts where project_id = ?", (project_id,))
        db.execute(
            "delete from messages where conversation_id in "
            "(select id from conversations where project_id = ?)",
            (project_id,),
        )
        db.execute("delete from conversations where project_id = ?", (project_id,))
        db.execute(
            "delete from items where topic_id in (select id from topics where project_id = ?)",
            (project_id,),
        )
        db.execute("delete from topics where project_id = ?", (project_id,))
        db.execute("delete from projects where id = ?", (project_id,))
    for path in paths:
        Path(path).unlink(missing_ok=True)


# Topics and items


def _find_topic(db: sqlite3.Connection, project_id: int, name: str) -> Row | None:
    wanted = normalize(name)
    for row in db.execute("select * from topics where project_id = ? order by id", (project_id,)):
        if normalize(row["name"]) == wanted:
            return row
    return None


def ensure_topic(db: sqlite3.Connection, project_id: int, name: str) -> int:
    name = " ".join(name.split())
    found = _find_topic(db, project_id, name)
    if found is not None:
        return found["id"]
    with db:
        cur = db.execute("insert into topics(project_id, name) values (?, ?)", (project_id, name))
    return cur.lastrowid


def set_item(
    db: sqlite3.Connection,
    project_id: int,
    topic: str,
    name: str,
    quantity: float | None,
    status: str = "",
) -> None:
    """Create the item, or replace its quantity and status (same name, any case or accents)."""
    name = " ".join(name.split())
    topic_id = ensure_topic(db, project_id, topic)
    wanted = normalize(name)
    existing = next(
        (r for r in db.execute("select * from items where topic_id = ?", (topic_id,)) if normalize(r["name"]) == wanted),
        None,
    )
    with db:
        if existing is None:
            db.execute(
                "insert into items(topic_id, name, quantity, status) values (?, ?, ?, ?)",
                (topic_id, name, quantity, status),
            )
        else:
            db.execute(
                "update items set name = ?, quantity = ?, status = ? where id = ?",
                (name, quantity, status, existing["id"]),
            )


def list_items(db: sqlite3.Connection, project_id: int, topic: str | None = None) -> list[Row]:
    rows = db.execute(
        "select i.*, t.name as topic from items i join topics t on t.id = i.topic_id "
        "where t.project_id = ? order by t.name, i.name",
        (project_id,),
    ).fetchall()
    if topic is None:
        return rows
    wanted = normalize(topic)
    return [r for r in rows if normalize(r["topic"]) == wanted]


# Card


def _open_project_section(db: sqlite3.Connection, project_id: int) -> str:
    p = db.execute("select * from projects where id = ?", (project_id,)).fetchone()
    if p is None:
        return ""
    lines = [f"Projeto aberto: {p['name']}"]
    if p["goal"]:
        lines.append(f"Objetivo: {p['goal']}")
    if p["last_point"]:
        lines.append(f"Onde parou: {p['last_point']}")
    if p["next_step"]:
        lines.append(f"Próximo passo: {p['next_step']}")
    topics = [r["name"] for r in db.execute("select name from topics where project_id = ? order by name", (project_id,))]
    if topics:
        lines.append("Tópicos: " + ", ".join(topics))
    return "\n".join(lines)[: CARD_LIMIT // 2]


def _projects_line(names: list[str], budget: int) -> str:
    """'Projetos: a, b, c' cut to the budget, ending with 'e mais N projetos'."""
    if not names:
        return "Projetos: nenhum"[:budget]
    full = "Projetos: " + ", ".join(names)
    if len(full) <= budget:
        return full
    kept: list[str] = []
    for name in names:
        rest = len(names) - len(kept) - 1
        candidate = "Projetos: " + ", ".join(kept + [name]) + f" e mais {rest} projetos"
        if len(candidate) > budget:
            break
        kept.append(name)
    rest = len(names) - len(kept)
    return ("Projetos: " + ", ".join(kept) + f" e mais {rest} projetos")[:budget]


PROFILE_LIMIT = 600


def _profile_line(db: sqlite3.Connection) -> str:
    profile = get_meta(db, "profile")
    if not profile or not profile.strip():
        return ""
    return "Sobre o usuário: " + " ".join(profile.split())[:PROFILE_LIMIT]


def build_card(db: sqlite3.Connection, project_id: int | None) -> str:
    """Who the user is, the project list (most recently used first) and, if one is open, its card."""
    head = _profile_line(db)
    section = _open_project_section(db, project_id) if project_id is not None else ""
    budget = CARD_LIMIT - (len(head) + 1 if head else 0) - (len(section) + 1 if section else 0)
    names = [r["name"] for r in list_projects(db)]
    parts = [head, _projects_line(names, budget), section]
    return "\n".join(p for p in parts if p)
