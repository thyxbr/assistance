"""Decide what maintenance is due (daily backup, weekly cleanup) and run it."""

from __future__ import annotations

import dataclasses
import logging
import sqlite3
from datetime import datetime, timedelta

from brain.backup import BackupError, create_backup, get_backup_key, list_backups, prune_backups
from brain.cleanup import run_cleanup
from brain.config import Config
from brain.meta import delete_meta, get_meta, set_meta

log = logging.getLogger(__name__)

CLEANUP_EVERY = timedelta(days=7)


def _parse(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def _backup_due(db: sqlite3.Connection, now: datetime, force: bool) -> bool:
    last = get_meta(db, "last_backup_at")
    return force or last is None or last[:10] != now.date().isoformat()


def _cleanup_due(db: sqlite3.Connection, now: datetime, idle: bool, force: bool) -> bool:
    if force:
        return True
    if not idle:
        return False
    last = _parse(get_meta(db, "last_cleanup_at"))
    try:
        return last is None or now - last >= CLEANUP_EVERY
    except TypeError:  # one of the dates carries a time zone and the other does not
        return True


def _run_backup(db: sqlite3.Connection, config: Config, now: datetime, key: bytes | None, forced: bool, errors: list[str]) -> str | None:
    if config.backup_dir is None:
        if forced:
            errors.append("A cópia está desligada: não há pasta de cópias.")
        return None
    try:
        key = key or get_backup_key()
        if key is None:
            if forced:
                errors.append("Não achei a chave da cópia no Gerenciador de Credenciais.")
            return None
        path = create_backup(db, config.backup_dir, key, config.data_dir, today=now.date())
        prune_backups(config.backup_dir, config.backup_keep_days, today=now.date())
    except (BackupError, OSError, sqlite3.Error) as error:
        log.warning("Backup failed: %s", error)
        errors.append(f"A cópia falhou: {error}")
        return None
    set_meta(db, "last_backup_at", now.isoformat(timespec="seconds"))
    return str(path)


def run_due(
    db: sqlite3.Connection,
    llm,
    embedder,
    config: Config,
    *,
    now: datetime | None = None,
    key: bytes | None = None,
    idle: bool = True,
    force_backup: bool = False,
    force_cleanup: bool = False,
) -> dict:
    """Run what is due (or forced). A failure in one part never stops the other.
    Returns {"backup": path | None, "cleanup": CleanupResult as dict | None, "errors": [...]}."""
    now = now or datetime.now()
    result: dict = {"backup": None, "cleanup": None, "errors": []}
    errors: list[str] = result["errors"]

    if _backup_due(db, now, force_backup):
        result["backup"] = _run_backup(db, config, now, key, force_backup, errors)

    if _cleanup_due(db, now, idle, force_cleanup):
        try:
            cleanup = run_cleanup(db, llm, embedder)
        except Exception as error:
            log.exception("Cleanup failed")
            errors.append(f"A limpeza falhou: {error}")
        else:
            result["cleanup"] = dataclasses.asdict(cleanup)
            if cleanup.skipped:
                errors.append(f"A limpeza ficou incompleta: {cleanup.skipped}. Tento de novo mais tarde.")
            else:
                set_meta(db, "last_cleanup_at", now.isoformat(timespec="seconds"))

    if errors:
        set_meta(db, "last_maintenance_error", " ".join(errors))
    elif result["backup"] or result["cleanup"] is not None:
        delete_meta(db, "last_maintenance_error")
    return result


def _backup_note(config: Config) -> str:
    if config.backup_dir is None:
        return "A cópia está desligada: não há pasta de cópias."
    try:
        if get_backup_key(create=False) is None:
            return "Ainda não há chave da cópia. Ela é criada na primeira cópia."
    except BackupError as error:
        return str(error)
    return "A cópia está ligada."


def status(db: sqlite3.Connection, config: Config) -> dict:
    try:
        count = len(list_backups(config.backup_dir)) if config.backup_dir else 0
    except OSError:
        count = 0
    return {
        "last_backup_at": get_meta(db, "last_backup_at"),
        "last_cleanup_at": get_meta(db, "last_cleanup_at"),
        "backup_dir": str(config.backup_dir) if config.backup_dir else None,
        "backups": count,
        "backup_note": _backup_note(config),
        "last_error": get_meta(db, "last_maintenance_error"),
    }
