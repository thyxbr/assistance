import base64
from datetime import date
from pathlib import Path

import pytest

from brain.backup import (
    BackupError,
    create_backup,
    decrypt,
    encrypt,
    get_backup_key,
    list_backups,
    main,
    prune_backups,
    restore_backup,
)
from brain.config import load_config
from brain.db import connect
from brain.memory import add_fact

KEY = bytes(range(32))


def test_backup_restores_the_same_facts(db, tmp_path):
    add_fact(db, "Mora em Curitiba", None)
    path = create_backup(db, tmp_path / "onedrive", KEY, tmp_path, today=date(2026, 12, 14))
    assert path.name == "assistente-2026-12-14.db.enc"
    restored = connect(restore_backup(path, KEY, tmp_path / "volta").parent)
    assert restored.execute("select text from facts").fetchone()[0] == "Mora em Curitiba"


def test_copy_is_unreadable_without_the_key(db, tmp_path):
    add_fact(db, "Mora em Curitiba", None)
    blob = create_backup(db, tmp_path / "onedrive", KEY, tmp_path).read_bytes()
    assert b"SQLite format" not in blob and "Curitiba".encode() not in blob
    with pytest.raises(BackupError):
        decrypt(blob, bytes(32))


def test_tampered_or_foreign_file_is_refused():
    blob = encrypt(b"dados", KEY)
    assert decrypt(blob, KEY) == b"dados"
    with pytest.raises(BackupError):
        decrypt(blob[:-1] + bytes([blob[-1] ^ 1]), KEY)
    with pytest.raises(BackupError):
        decrypt(b"outra coisa qualquer, bem longa, sem cabecalho nenhum", KEY)


def test_no_plain_copy_is_left_behind(db, tmp_path):
    create_backup(db, tmp_path / "onedrive", KEY, tmp_path)
    assert [p.suffix for p in (tmp_path / "onedrive").iterdir()] == [".enc"]
    assert not list((tmp_path / "tmp").glob("*"))


def test_no_temp_file_left_when_the_folder_is_broken(db, tmp_path):
    blocked = tmp_path / "arquivo"
    blocked.write_text("x")
    with pytest.raises(Exception):
        create_backup(db, blocked / "sub", KEY, tmp_path)
    assert not list((tmp_path / "tmp").glob("*"))


def test_second_copy_on_the_same_day_replaces_the_first(db, tmp_path):
    today = date(2026, 12, 14)
    create_backup(db, tmp_path / "onedrive", KEY, tmp_path, today=today)
    add_fact(db, "Novo", None)
    path = create_backup(db, tmp_path / "onedrive", KEY, tmp_path, today=today)
    assert len(list(path.parent.iterdir())) == 1
    restored = connect(restore_backup(path, KEY, tmp_path / "volta").parent)
    assert restored.execute("select count(*) from facts").fetchone()[0] == 1


def test_only_our_old_files_expire(tmp_path):
    for name in ["assistente-2026-11-01.db.enc", "assistente-2026-12-10.db.enc", "notas.txt", "assistente-velho.db.enc"]:
        (tmp_path / name).write_bytes(b"x")
    gone = prune_backups(tmp_path, 30, today=date(2026, 12, 14))
    assert [p.name for p in gone] == ["assistente-2026-11-01.db.enc"]
    assert len(list(tmp_path.iterdir())) == 3
    assert [p.name for p in list_backups(tmp_path)] == ["assistente-2026-12-10.db.enc"]


def test_key_is_created_once_and_never_printed(monkeypatch, capsys, fake_keyring):
    first, second = get_backup_key(), get_backup_key()
    assert first == second and len(first) == 32
    assert fake_keyring.saved == {("assistente", "backup-key")} and capsys.readouterr().out == ""


def test_key_from_environment_wins(monkeypatch, fake_keyring):
    monkeypatch.setenv("ASSISTENTE_BACKUP_KEY", base64.b64encode(KEY).decode())
    assert get_backup_key() == KEY and fake_keyring.saved == set()


def test_no_keyring_means_no_key(monkeypatch):
    monkeypatch.delenv("ASSISTENTE_BACKUP_KEY", raising=False)
    monkeypatch.setitem(__import__("sys").modules, "keyring", None)
    assert get_backup_key() is None


def test_restore_refuses_to_overwrite(db, tmp_path):
    path = create_backup(db, tmp_path / "onedrive", KEY, tmp_path)
    restore_backup(path, KEY, tmp_path / "volta")
    with pytest.raises(BackupError):
        restore_backup(path, KEY, tmp_path / "volta")


def test_backup_dir_setting():
    assert load_config({"ASSISTENTE_BACKUP_DIR": "off"}).backup_dir is None
    assert load_config({"ASSISTENTE_BACKUP_DIR": "X:/copias"}).backup_dir == Path("X:/copias")
    assert load_config({}).backup_keep_days == 30


def test_default_backup_dir_follows_onedrive(monkeypatch):
    monkeypatch.setattr("sys.platform", "win32")
    config = load_config({"OneDrive": "C:/Users/x/OneDrive"})
    assert config.backup_dir == Path("C:/Users/x/OneDrive") / "Assistente" / "backups"
    assert load_config({}).backup_dir is None


@pytest.fixture
def cli_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ASSISTENTE_DATA_DIR", str(tmp_path / "dados"))
    monkeypatch.setenv("ASSISTENTE_BACKUP_DIR", str(tmp_path / "copias"))
    monkeypatch.setenv("ASSISTENTE_BACKUP_KEY", base64.b64encode(KEY).decode())
    return tmp_path


def test_cli_now_list_and_restore(cli_env, capsys):
    db = connect(cli_env / "dados")
    add_fact(db, "Mora em Curitiba", None)
    db.close()
    assert main(["--now"]) == 0
    assert main(["--list"]) == 0
    out = capsys.readouterr().out
    assert "assistente-" in out and ".db.enc" in out
    backup = next((cli_env / "copias").iterdir())
    assert main(["--restore", str(backup)]) == 0
    assert "feche" in capsys.readouterr().out.lower()
    restored = connect(cli_env / "dados" / "restore")
    assert restored.execute("select text from facts").fetchone()[0] == "Mora em Curitiba"
    assert main(["--restore", str(backup)]) == 1  # refuses to overwrite


def test_cli_export_key_asks_first(cli_env, capsys, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda *_: "n")
    assert main(["--export-key"]) == 1
    assert base64.b64encode(KEY).decode() not in capsys.readouterr().out
    monkeypatch.setattr("builtins.input", lambda *_: "s")
    assert main(["--export-key"]) == 0
    assert base64.b64encode(KEY).decode() in capsys.readouterr().out
