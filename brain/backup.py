"""Encrypted daily backup of the database, and the assistente-backup command.

File format: b"ASSTBKP1" + 12-byte nonce + AES-256-GCM(gzip(database snapshot)), with the
first 20 bytes (magic and nonce) as authenticated data. Photos are not included."""

from __future__ import annotations

import argparse
import base64
import binascii
import gzip
import os
import re
import secrets
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from brain.config import load_config
from brain.db import DB_FILE

MAGIC = b"ASSTBKP1"
NONCE_SIZE = 12
HEADER_SIZE = len(MAGIC) + NONCE_SIZE
KEY_ENV = "ASSISTENTE_BACKUP_KEY"
KEYRING_SERVICE = "assistente"
KEYRING_USER = "backup-key"
_NAME = re.compile(r"^assistente-(\d{4})-(\d{2})-(\d{2})\.db\.enc$")


class BackupError(Exception):
    """Something went wrong with a backup. The message is in Portuguese."""


# Key


def get_backup_key(create: bool = True) -> bytes | None:
    """The 32-byte key: ASSISTENTE_BACKUP_KEY (base64), else the system keyring, else (when
    create is true) a new random one saved in the keyring. None when no key can be had.
    The key is never printed or logged."""
    from_env = os.environ.get(KEY_ENV)
    if from_env:
        return _decode_key(from_env, f"A variável {KEY_ENV} não é uma chave válida.")
    try:
        import keyring

        stored = keyring.get_password(KEYRING_SERVICE, KEYRING_USER)
        if stored:
            return _decode_key(stored, "A chave guardada no Gerenciador de Credenciais está inválida.")
        if not create:
            return None
        key = secrets.token_bytes(32)
        keyring.set_password(KEYRING_SERVICE, KEYRING_USER, base64.b64encode(key).decode("ascii"))
        return key
    except BackupError:
        raise
    except Exception:
        return None


def _decode_key(text: str, message: str) -> bytes:
    try:
        key = base64.b64decode(text.strip(), validate=True)
    except (binascii.Error, ValueError) as error:
        raise BackupError(message) from error
    if len(key) != 32:
        raise BackupError(message)
    return key


# Encryption


def encrypt(data: bytes, key: bytes) -> bytes:
    nonce = secrets.token_bytes(NONCE_SIZE)
    header = MAGIC + nonce
    return header + AESGCM(key).encrypt(nonce, data, header)


def decrypt(blob: bytes, key: bytes) -> bytes:
    if len(blob) < HEADER_SIZE + 16 or not blob.startswith(MAGIC):
        raise BackupError("Este arquivo não é uma cópia do assistente.")
    header = blob[:HEADER_SIZE]
    try:
        return AESGCM(key).decrypt(header[len(MAGIC) :], blob[HEADER_SIZE:], header)
    except (InvalidTag, ValueError) as error:
        raise BackupError("Chave errada ou arquivo danificado.") from error


# Backups


def backup_name(day: date) -> str:
    return f"assistente-{day.isoformat()}.db.enc"


def _integrity_ok(db_path: Path) -> bool:
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute("pragma integrity_check").fetchone()[0] == "ok"
    finally:
        conn.close()


def create_backup(
    db: sqlite3.Connection, backup_dir: Path, key: bytes, data_dir: Path, *, today: date | None = None
) -> Path:
    """Snapshot the database, encrypt it into backup_dir and check that it can be read back.
    The plain snapshot lives only in data_dir/tmp and is always deleted."""
    today = today or date.today()
    tmp_root = Path(data_dir) / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=tmp_root, prefix="backup-"))
    target = Path(backup_dir) / backup_name(today)
    part = target.with_name(target.name + ".part")
    try:
        snapshot = work / DB_FILE
        copy = sqlite3.connect(snapshot)
        try:
            db.backup(copy)
        finally:
            copy.close()
        blob = encrypt(gzip.compress(snapshot.read_bytes()), key)
        Path(backup_dir).mkdir(parents=True, exist_ok=True)
        part.write_bytes(blob)
        os.replace(part, target)

        checked = work / "check.db"
        try:
            checked.write_bytes(gzip.decompress(decrypt(target.read_bytes(), key)))
            ok = _integrity_ok(checked)
        except (BackupError, OSError, EOFError, sqlite3.Error):
            ok = False
        if not ok:
            target.unlink(missing_ok=True)
            raise BackupError("A cópia não passou na conferência e foi apagada.")
        return target
    finally:
        part.unlink(missing_ok=True)
        shutil.rmtree(work, ignore_errors=True)


def list_backups(backup_dir: Path) -> list[Path]:
    """Our backup files, oldest first."""
    folder = Path(backup_dir)
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.is_file() and _NAME.match(p.name))


def prune_backups(backup_dir: Path, keep_days: int = 30, *, today: date | None = None) -> list[Path]:
    """Delete our backups whose date in the NAME is older than keep_days. Other files are
    never touched, and modification times are ignored (OneDrive may change them)."""
    today = today or date.today()
    deleted = []
    for path in list_backups(backup_dir):
        year, month, day = (int(x) for x in _NAME.match(path.name).groups())
        try:
            when = date(year, month, day)
        except ValueError:
            continue
        if (today - when).days > keep_days:
            path.unlink()
            deleted.append(path)
    return deleted


def restore_backup(path: Path, key: bytes, dest_dir: Path) -> Path:
    """Decrypt a backup into dest_dir/assistente.db. Never overwrites an existing database."""
    dest = Path(dest_dir) / DB_FILE
    if dest.exists():
        raise BackupError(f"Já existe um banco em {dest}. Apague ou escolha outra pasta com --to.")
    try:
        blob = Path(path).read_bytes()
    except OSError as error:
        raise BackupError(f"Não consegui ler {path}.") from error
    try:
        data = gzip.decompress(decrypt(blob, key))
    except (OSError, EOFError) as error:
        raise BackupError("O conteúdo da cópia está danificado.") from error
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return dest


# Command line


def _key_or_explain(create: bool) -> bytes | None:
    try:
        key = get_backup_key(create=create)
    except BackupError as error:
        print(str(error))
        return None
    if key is None:
        print("Não achei a chave da cópia (Gerenciador de Credenciais, serviço 'assistente', usuário 'backup-key').")
    return key


def main(argv: list[str] | None = None) -> int:
    """assistente-backup: --now, --list, --restore ARQUIVO [--to PASTA], --export-key."""
    parser = argparse.ArgumentParser(prog="assistente-backup", description="Cópia criptografada do banco.")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--now", action="store_true", help="faz a cópia de hoje agora")
    what.add_argument("--list", action="store_true", help="lista as cópias")
    what.add_argument("--restore", metavar="ARQUIVO", help="restaura uma cópia em uma pasta nova")
    what.add_argument("--export-key", action="store_true", help="mostra a chave para você guardar")
    parser.add_argument("--to", metavar="PASTA", help="pasta da restauração (padrão: dados/restore)")
    args = parser.parse_args(argv)
    config = load_config()

    if args.export_key:
        key = _key_or_explain(create=False)
        if key is None:
            return 1
        answer = input("A chave abre todas as suas cópias. Mostrar na tela agora? (s/n) ")
        if answer.strip().lower() not in ("s", "sim"):
            print("Cancelado. A chave não foi mostrada.")
            return 1
        print(base64.b64encode(key).decode("ascii"))
        return 0

    if args.restore:
        key = _key_or_explain(create=False)
        if key is None:
            return 1
        dest_dir = Path(args.to) if args.to else config.data_dir / "restore"
        try:
            restored = restore_backup(Path(args.restore), key, dest_dir)
        except BackupError as error:
            print(str(error))
            return 1
        print(f"Cópia restaurada em: {restored}")
        print("Para usar esse banco no lugar do atual:")
        print("  1. Feche o assistente (o cérebro e a tela).")
        print(f"  2. Guarde o arquivo atual {config.data_dir / DB_FILE} em outro lugar, por segurança.")
        print(f"  3. Copie {restored} para {config.data_dir / DB_FILE} e apague os arquivos")
        print("     assistente.db-wal e assistente.db-shm da pasta de dados, se existirem.")
        print("  4. Abra o assistente de novo.")
        return 0

    if config.backup_dir is None:
        print("A cópia está desligada: não há pasta de cópias. Defina ASSISTENTE_BACKUP_DIR.")
        return 1

    if args.list:
        files = list_backups(config.backup_dir)
        if not files:
            print(f"Nenhuma cópia em {config.backup_dir}.")
        for path in files:
            print(f"{path.name}  {path.stat().st_size / 1024:.0f} KB")
        return 0

    key = _key_or_explain(create=True)
    if key is None:
        return 1
    from brain.db import connect

    db = connect(config.data_dir)
    try:
        path = create_backup(db, config.backup_dir, key, config.data_dir, today=datetime.now().date())
    except (BackupError, OSError, sqlite3.Error) as error:
        print(f"A cópia falhou: {error}")
        return 1
    finally:
        db.close()
    print(f"Cópia criada: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
