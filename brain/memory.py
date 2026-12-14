"""Conversations, facts, validity and forgetting."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from brain.guard import redact

NOW = "strftime('%Y-%m-%dT%H:%M:%SZ', 'now')"

# Block fields that are identifiers or binary data, never user text.
_KEEP_AS_IS = {"id", "tool_use_id", "type", "media_type", "data", "signature", "name"}


def _redact_blocks(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        value = value.model_dump()
    if isinstance(value, dict):
        return {k: (v if k in _KEEP_AS_IS else _redact_blocks(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_blocks(v) for v in value]
    if isinstance(value, str):
        return redact(value)
    return value


# Conversations and messages


def start_conversation(db: sqlite3.Connection, project_id: int | None) -> int:
    with db:
        cur = db.execute("insert into conversations(project_id) values (?)", (project_id,))
    return cur.lastrowid


def end_conversation(db: sqlite3.Connection, conversation_id: int) -> None:
    with db:
        db.execute(
            f"update conversations set ended_at = {NOW} where id = ? and ended_at is null",
            (conversation_id,),
        )


def save_message(
    db: sqlite3.Connection,
    conversation_id: int,
    turn_id: str,
    role: str,
    text: str,
    blocks: list | None = None,
) -> int:
    blocks_json = None if blocks is None else json.dumps(_redact_blocks(blocks), ensure_ascii=False)
    with db:
        cur = db.execute(
            "insert into messages(conversation_id, turn_id, role, text, blocks_json) values (?, ?, ?, ?, ?)",
            (conversation_id, turn_id, role, redact(text), blocks_json),
        )
    return cur.lastrowid


# Facts


def add_fact(
    db: sqlite3.Connection,
    text: str,
    project_id: int | None,
    *,
    topic_id: int | None = None,
    origin: str = "user",
    source_url: str | None = None,
    turn_id: str | None = None,
) -> int:
    with db:
        return insert_fact(
            db, text, project_id, topic_id=topic_id, origin=origin, source_url=source_url, turn_id=turn_id
        )


def insert_fact(
    db: sqlite3.Connection,
    text: str,
    project_id: int | None,
    *,
    topic_id: int | None = None,
    origin: str = "user",
    source_url: str | None = None,
    turn_id: str | None = None,
) -> int:
    """add_fact without committing, for callers that write several things in one transaction."""
    if origin not in ("user", "research"):
        raise ValueError(f"Unknown origin: {origin}")
    cur = db.execute(
        "insert into facts(project_id, topic_id, text, origin, source_url, turn_id) values (?, ?, ?, ?, ?, ?)",
        (project_id, topic_id, redact(text), origin, source_url, turn_id),
    )
    return cur.lastrowid


def supersede_fact(db: sqlite3.Connection, old_id: int, new_id: int, *, commit: bool = True) -> None:
    """The old fact stops being valid when the new one starts. It stays in history."""
    db.execute(
        "update facts set valid_to = (select valid_from from facts where id = ?) "
        "where id = ? and valid_to is null",
        (new_id, old_id),
    )
    if commit:
        db.commit()


def _with_merged_repeats(db: sqlite3.Connection, fact_ids: list[int]) -> list[int]:
    """The facts plus every fact merged into them, directly or through a chain of merges."""
    marks = ",".join("?" * len(fact_ids))
    rows = db.execute(
        f"with recursive chain(id) as (select id from facts where id in ({marks}) "
        "union select f.id from facts f join chain c on f.merged_into = c.id) select id from chain",
        fact_ids,
    )
    return [r[0] for r in rows]


def forget_facts(db: sqlite3.Connection, fact_ids: list[int]) -> None:
    """Really erase the facts, the turns they came from, those turns' photos and the
    summaries of the affected conversations. Other facts of the same turn stay, unlinked."""
    if not fact_ids:
        return
    fact_ids = _with_merged_repeats(db, fact_ids)
    marks = ",".join("?" * len(fact_ids))
    turns = [
        r[0]
        for r in db.execute(f"select distinct turn_id from facts where id in ({marks}) and turn_id is not null", fact_ids)
    ]
    turn_marks = ",".join("?" * len(turns))
    photo_paths: list[str] = []
    with db:
        db.execute(f"delete from facts where id in ({marks})", fact_ids)
        if turns:
            photo_paths = [r[0] for r in db.execute(f"select path from photos where turn_id in ({turn_marks})", turns)]
            db.execute(
                f"update conversations set summary = null, summarized_until = null where id in "
                f"(select conversation_id from messages where turn_id in ({turn_marks}))",
                turns,
            )
            db.execute(f"delete from messages where turn_id in ({turn_marks})", turns)
            db.execute(f"delete from photos where turn_id in ({turn_marks})", turns)
            db.execute(f"update facts set turn_id = null where turn_id in ({turn_marks})", turns)
    for path in photo_paths:
        Path(path).unlink(missing_ok=True)
    db.execute("pragma wal_checkpoint(TRUNCATE)")
