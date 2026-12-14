"""Notices left by routines: spoken when the user is around, or kept in the "Esperando você" list.

Life of a notice: born pending (or already waiting in quiet hours or when it was missed).
The voice server fetches the due ones, speaks them and marks them delivered, or marks them
waiting when muted. A pending notice nobody claimed within 90 s becomes waiting by itself."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from brain.routines import fmt

KINDS = ("reminder", "watch", "task", "system")
STATUSES = ("pending", "waiting", "delivered", "dismissed")
HOW = ("voice", "screen")
EXPIRE_AFTER_SECS = 90


def notice_dict(row: sqlite3.Row) -> dict:
    """A notice as the API shows it (Contract 3)."""
    panel = None
    if row["panel_title"] is not None or row["panel_markdown"] is not None:
        panel = {"title": row["panel_title"] or "", "markdown": row["panel_markdown"] or ""}
    return {
        "id": row["id"],
        "routine_id": row["routine_id"],
        "kind": row["kind"],
        "title": row["title"],
        "text": row["text"],
        "panel": panel,
        "due_at": row["due_at"],
        "missed": bool(row["missed"]),
        "status": row["status"],
    }


def insert_notice(
    db: sqlite3.Connection, *, kind: str, title: str, text: str, due_at: datetime, routine_id: int | None = None,
    panel: dict | None = None, missed: bool = False, status: str = "pending",
) -> int:
    """Like add_notice, without committing: for callers that change a routine in the same transaction."""
    if kind not in KINDS:
        raise ValueError(f"Unknown notice kind: {kind}")
    if status not in ("pending", "waiting"):
        raise ValueError(f"A notice is born pending or waiting, not {status}")
    panel_title = panel_markdown = None
    if panel:
        panel_title, panel_markdown = str(panel.get("title") or ""), str(panel.get("markdown") or "")
    cur = db.execute(
        "insert into notices(routine_id, kind, title, text, panel_title, panel_markdown, due_at, missed, status) "
        "values (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (routine_id, kind, title, text, panel_title, panel_markdown, fmt(due_at.replace(microsecond=0)),
         int(bool(missed)), status),
    )
    return cur.lastrowid


def add_notice(
    db: sqlite3.Connection, *, kind: str, title: str, text: str, due_at: datetime, routine_id: int | None = None,
    panel: dict | None = None, missed: bool = False, status: str = "pending",
) -> int:
    with db:
        return insert_notice(
            db, kind=kind, title=title, text=text, due_at=due_at, routine_id=routine_id, panel=panel,
            missed=missed, status=status,
        )


def due_notices(db: sqlite3.Connection, now: datetime) -> list[dict]:
    """Pending notices that may be spoken now, oldest first."""
    rows = db.execute(
        "select * from notices where status = 'pending' and due_at <= ? order by due_at, id", (fmt(now),)
    ).fetchall()
    return [notice_dict(r) for r in rows]


def waiting_notices(db: sqlite3.Connection) -> list[dict]:
    """The "Esperando você" list, oldest first."""
    rows = db.execute("select * from notices where status = 'waiting' order by due_at, id").fetchall()
    return [notice_dict(r) for r in rows]


def waiting_count(db: sqlite3.Connection) -> int:
    return db.execute("select count(*) from notices where status = 'waiting'").fetchone()[0]


def mark(db: sqlite3.Connection, notice_id: int, status: str, how: str | None = None) -> None:
    """Move a notice to waiting, delivered or dismissed. LookupError when it does not exist."""
    if status not in STATUSES:
        raise ValueError(f"Unknown notice status: {status}")
    if how is not None and how not in HOW:
        raise ValueError(f"Unknown delivery: {how}")
    with db:
        cur = db.execute(
            "update notices set status = ?, delivered_how = coalesce(?, delivered_how), "
            "updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') where id = ?",
            (status, how, notice_id),
        )
    if cur.rowcount == 0:
        raise LookupError(f"Notice not found: {notice_id}")


def dismiss_all(db: sqlite3.Connection) -> int:
    """The user saw the whole waiting list. Returns how many were dismissed."""
    with db:
        cur = db.execute(
            "update notices set status = 'dismissed', updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') "
            "where status = 'waiting'"
        )
    return cur.rowcount


def expire_pending(db: sqlite3.Connection, now: datetime, window_secs: float = EXPIRE_AFTER_SECS) -> int:
    """Pending notices nobody claimed (window closed) go to the waiting list."""
    limit = fmt(now - timedelta(seconds=window_secs))
    with db:
        cur = db.execute(
            "update notices set status = 'waiting', updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') "
            "where status = 'pending' and due_at < ?",
            (limit,),
        )
    return cur.rowcount
