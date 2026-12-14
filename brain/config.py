"""Settings from environment variables, and the Anthropic API key."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

PREFIX = "ASSISTENTE_"
DEFAULT_MODEL = "claude-sonnet-5-5"
KEYRING_SERVICE = "assistente"
KEYRING_USER = "anthropic"


@dataclass(frozen=True)
class Config:
    data_dir: Path
    model: str
    ollama_url: str = "http://127.0.0.1:11434"
    embed_model: str = "embeddinggemma"
    min_similarity: float = 0.35  # best in evals/run.py --sweep on 2026-12-14 (20/20 recall)
    monthly_limit_usd: float = 90.0
    assistant_name: str = "Thyx"  # also the wake name (voice/wake.py)
    port: int = 8765
    backup_dir: Path | None = None  # None: daily backup is off
    backup_keep_days: int = 30
    quiet_hours: str = "22:00-07:00"  # routines do not speak in this window; "off" disables it
    routines_daily_limit_usd: float = 1.0  # AI routines only; reminders keep working at the limit


def default_data_dir(env: Mapping[str, str]) -> Path:
    """%LOCALAPPDATA%\\Assistente on Windows, ~/.local/share/assistente elsewhere."""
    if sys.platform == "win32":
        base = env.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "Assistente"
    base = env.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "assistente"


def default_backup_dir(env: Mapping[str, str]) -> Path | None:
    """%OneDrive%\\Assistente\\backups on Windows when OneDrive exists; off elsewhere."""
    onedrive = env.get("OneDrive")
    if sys.platform == "win32" and onedrive:
        return Path(onedrive) / "Assistente" / "backups"
    return None


def _backup_dir(env: Mapping[str, str], configured: str | None) -> Path | None:
    if configured is None:
        return default_backup_dir(env)
    if configured.strip().lower() == "off":
        return None
    return Path(configured)


def load_config(env: Mapping[str, str] = os.environ) -> Config:
    def get(name: str) -> str | None:
        value = env.get(PREFIX + name)
        return value if value else None

    defaults = Config(data_dir=Path(), model=DEFAULT_MODEL)
    data_dir = get("DATA_DIR")
    return Config(
        data_dir=Path(data_dir) if data_dir else default_data_dir(env),
        model=get("MODEL") or DEFAULT_MODEL,
        ollama_url=get("OLLAMA_URL") or defaults.ollama_url,
        embed_model=get("EMBED_MODEL") or defaults.embed_model,
        min_similarity=float(get("MIN_SIMILARITY") or defaults.min_similarity),
        monthly_limit_usd=float(get("MONTHLY_LIMIT_USD") or defaults.monthly_limit_usd),
        assistant_name=get("ASSISTANT_NAME") or defaults.assistant_name,
        port=int(get("PORT") or defaults.port),
        backup_dir=_backup_dir(env, get("BACKUP_DIR")),
        backup_keep_days=int(get("BACKUP_KEEP_DAYS") or defaults.backup_keep_days),
        quiet_hours=(get("QUIET_HOURS") or defaults.quiet_hours).strip(),
        routines_daily_limit_usd=float(get("ROUTINES_DAILY_LIMIT_USD") or defaults.routines_daily_limit_usd),
    )


def get_api_key() -> str | None:
    """ANTHROPIC_API_KEY first, then the system keyring. Never logged."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        return key
    try:
        import keyring

        return keyring.get_password(KEYRING_SERVICE, KEYRING_USER)
    except Exception:
        return None
