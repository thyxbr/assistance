"""Ports, paths and token of the voice server, the whisper-server and the screen.

Light on purpose: importing this module does not import pipecat or piper.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from brain.config import load_config
from voice.whisper_server import default_exe, default_model

DEFAULT_VOICE_PORT = 8766
DEFAULT_WHISPER_PORT = 8767
DEFAULT_PIPER_VOICE = "pt_BR-faber-medium"  # same as voice.tts.DEFAULT_VOICE (tested)
REPO_DIR = Path(__file__).resolve().parent.parent
# The python of the venv, for install hints: the python on PATH is the system one (no piper).
VENV_PYTHON = r'& "$env:LOCALAPPDATA\Assistente\venv\Scripts\python.exe"'
INSTALL_VOICE_HINT = f"Na pasta do projeto, rode uma vez: {VENV_PYTHON} -m voice.tts"


@dataclass(frozen=True)
class VoiceSettings:
    data_dir: Path
    brain_url: str
    token: str
    assistant_name: str
    voice_port: int
    whisper_port: int
    whisper_exe: Path
    whisper_model: Path
    piper_voice: str
    electron_exe: Path
    screen_dir: Path
    logs_dir: Path

    @property
    def voice_url(self) -> str:
        return f"http://127.0.0.1:{self.voice_port}"

    @property
    def whisper_url(self) -> str:
        return f"http://127.0.0.1:{self.whisper_port}"


def read_token(data_dir: Path, env: Mapping[str, str] = os.environ) -> str:
    """ASSISTENTE_TOKEN, else the brain's token file; "" when the brain never ran."""
    token = (env.get("ASSISTENTE_TOKEN") or "").strip()
    if token:
        return token
    try:
        return (Path(data_dir) / "token").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def load_voice_settings(env: Mapping[str, str] = os.environ) -> VoiceSettings:
    config = load_config(env)
    data_dir = config.data_dir
    brain_url = (env.get("ASSISTENTE_URL") or f"http://127.0.0.1:{config.port}").rstrip("/")
    electron = env.get("ASSISTENTE_ELECTRON_EXE")
    return VoiceSettings(
        data_dir=data_dir,
        brain_url=brain_url,
        token=read_token(data_dir, env),
        assistant_name=config.assistant_name,
        voice_port=int(env.get("ASSISTENTE_VOICE_PORT") or DEFAULT_VOICE_PORT),
        whisper_port=int(env.get("ASSISTENTE_WHISPER_PORT") or DEFAULT_WHISPER_PORT),
        whisper_exe=default_exe(data_dir, env),
        whisper_model=default_model(data_dir, env),
        piper_voice=env.get("ASSISTENTE_PIPER_VOICE") or DEFAULT_PIPER_VOICE,
        electron_exe=Path(electron) if electron else data_dir / "electron" / "node_modules" / "electron" / "dist" / "electron.exe",
        screen_dir=REPO_DIR / "screen",
        logs_dir=data_dir / "logs",
    )
