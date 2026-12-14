"""Loose key/value settings stored in the database (user profile, maintenance dates)."""

from __future__ import annotations

import sqlite3

NOW = "strftime('%Y-%m-%dT%H:%M:%SZ', 'now')"


def get_meta(db: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = db.execute("select value from meta where key = ?", (key,)).fetchone()
    return default if row is None else row[0]


def set_meta(db: sqlite3.Connection, key: str, value: str) -> None:
    with db:
        db.execute(
            f"insert into meta(key, value, updated_at) values (?, ?, {NOW}) "
            f"on conflict(key) do update set value = excluded.value, updated_at = {NOW}",
            (key, value),
        )


def delete_meta(db: sqlite3.Connection, key: str) -> None:
    with db:
        db.execute("delete from meta where key = ?", (key,))
