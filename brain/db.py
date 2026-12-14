"""SQLite connection, vector extension and schema."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import sqlite_vec

DB_FILE = "assistente.db"
SCHEMA_VERSION = 4

# Changes applied in order to databases created by an older version. Each version maps to
# one or more statements, run together with the version bump in one transaction.
MIGRATIONS: dict[int, tuple[str, ...]] = {
    # Last message id covered by conversations.summary.
    2: ("alter table conversations add column summarized_until integer",),
    # Loose settings, and the fact that a repeated fact was merged into another one.
    3: (
        "create table if not exists meta ("
        "key text primary key, value text not null, "
        "updated_at text not null default (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')))",
        "alter table facts add column merged_into integer references facts(id) on delete set null",
    ),
    # Routines (reminders, watches, tasks) and the notices they leave for the user.
    # Times are naive local PC time, AAAA-MM-DDTHH:MM:SS; created_at stays UTC.
    4: (
        "create table if not exists routines ("
        "id integer primary key, "
        "kind text not null check (kind in ('reminder', 'watch', 'task')), "
        "title text not null, "
        "text text not null, "
        "schedule_json text not null, "
        "next_run_at text, "
        "status text not null default 'active' check (status in ('active', 'paused', 'done', 'cancelled')), "
        "pause_reason text, "
        "error_count integer not null default 0, "
        "state text, "
        "last_run_at text, "
        "last_result text, "
        "project_id integer references projects(id) on delete set null, "
        "created_at text not null default (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')))",
        "create table if not exists notices ("
        "id integer primary key, "
        "routine_id integer references routines(id) on delete set null, "
        "kind text not null check (kind in ('reminder', 'watch', 'task', 'system')), "
        "title text not null, "
        "text text not null, "
        "panel_title text, "
        "panel_markdown text, "
        "due_at text not null, "
        "missed integer not null default 0, "
        "status text not null default 'pending' check (status in ('pending', 'waiting', 'delivered', 'dismissed')), "
        "delivered_how text, "
        "created_at text not null default (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')), "
        "updated_at text)",
        "create index if not exists notices_status on notices(status, due_at)",
        "create index if not exists routines_due on routines(status, next_run_at)",
    ),
}

NOW = "(strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))"

SCHEMA = f"""
create table if not exists projects (
    id integer primary key,
    name text not null collate nocase unique,
    goal text not null default '',
    last_point text not null default '',
    next_step text not null default '',
    archived integer not null default 0,
    created_at text not null default {NOW}
);

create table if not exists topics (
    id integer primary key,
    project_id integer not null references projects(id) on delete cascade,
    name text not null,
    created_at text not null default {NOW},
    unique (project_id, name)
);

create table if not exists items (
    id integer primary key,
    topic_id integer not null references topics(id) on delete cascade,
    name text not null,
    quantity real,
    status text not null default '',
    created_at text not null default {NOW},
    unique (topic_id, name)
);

create table if not exists conversations (
    id integer primary key,
    project_id integer references projects(id) on delete cascade,
    agent text not null default 'assistente',
    summary text,
    ended_at text,
    organized_at text,
    created_at text not null default {NOW}
);

create table if not exists messages (
    id integer primary key,
    conversation_id integer not null references conversations(id) on delete cascade,
    turn_id text not null,
    role text not null,
    text text not null,
    blocks_json text,
    created_at text not null default {NOW}
);
create index if not exists messages_turn on messages(turn_id);

create table if not exists facts (
    id integer primary key,
    project_id integer references projects(id) on delete cascade,
    topic_id integer references topics(id) on delete set null,
    text text not null,
    origin text not null check (origin in ('user', 'research')),
    source_url text,
    turn_id text,
    valid_from text not null default {NOW},
    valid_to text,
    embedding blob,
    embed_model text,
    created_at text not null default {NOW}
);

create virtual table if not exists facts_fts using fts5(
    text,
    content='facts',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);
-- Deleted facts are really removed from the search index, not just hidden.
insert into facts_fts(facts_fts, rank) values ('secure-delete', 1);

create trigger if not exists facts_ai after insert on facts begin
    insert into facts_fts(rowid, text) values (new.id, new.text);
end;
create trigger if not exists facts_ad after delete on facts begin
    insert into facts_fts(facts_fts, rowid, text) values ('delete', old.id, old.text);
end;
create trigger if not exists facts_au after update of text on facts begin
    insert into facts_fts(facts_fts, rowid, text) values ('delete', old.id, old.text);
    insert into facts_fts(rowid, text) values (new.id, new.text);
end;

create table if not exists photos (
    id integer primary key,
    turn_id text,
    project_id integer references projects(id) on delete cascade,
    path text not null,
    description text,
    created_at text not null default {NOW}
);

create table if not exists usage (
    id integer primary key,
    kind text not null,
    input_tokens integer not null default 0,
    output_tokens integer not null default 0,
    cache_read integer not null default 0,
    cache_write integer not null default 0,
    searches integer not null default 0,
    cost_usd real not null default 0,
    created_at text not null default {NOW}
);
"""


def connect(data_dir: Path) -> sqlite3.Connection:
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(data_dir / DB_FILE, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.enable_load_extension(True)
    sqlite_vec.load(conn)
    conn.enable_load_extension(False)
    # The routine scheduler has its own connection: wait for the other writer instead of failing.
    conn.execute("pragma busy_timeout = 5000")
    conn.execute("pragma journal_mode = wal")
    conn.execute("pragma foreign_keys = on")
    conn.execute("pragma secure_delete = on")
    version = conn.execute("pragma user_version").fetchone()[0]
    if version < SCHEMA_VERSION:
        if version < 1:
            conn.executescript(SCHEMA)
            version = 1
        for target in sorted(MIGRATIONS):
            if version < target:
                _migrate(conn, target)
                version = target
        conn.execute(f"pragma user_version = {version}")
        conn.commit()
    return conn


def _migrate(conn: sqlite3.Connection, target: int) -> None:
    """Apply one migration and its version bump atomically. Running it again over a
    half-applied database is harmless: an already existing column is not an error."""
    conn.commit()
    conn.execute("begin")
    try:
        for statement in MIGRATIONS[target]:
            try:
                conn.execute(statement)
            except sqlite3.OperationalError as error:
                if "duplicate column name" not in str(error):
                    raise
        conn.execute(f"pragma user_version = {target}")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
