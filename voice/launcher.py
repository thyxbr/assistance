"""assistente-tela: one command that opens everything.

Start order: brain (only if it is not running yet) -> whisper-server -> voice server -> window.
Closing the window, or Ctrl+C, stops everything this command started, and only that: a brain
that was already running keeps running.

  assistente-tela              everything, with the window
  assistente-tela --sem-janela the three servers only (for tests and voice.selfcheck --real-brain)
  assistente-tela --mock       only the window, with a simulated voice (no servers)
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import IO, Callable

import httpx

from voice.settings import INSTALL_VOICE_HINT, REPO_DIR, VENV_PYTHON, VoiceSettings, load_voice_settings
from voice.whisper_server import WhisperServer, silent_wav

POLL = 0.25
WINDOW_SETTLE = 1.5  # seconds a window must stay open to count as started
GRACE = 6.0  # seconds a part gets to close by itself before it is killed


class LauncherError(Exception):
    """A part did not start. The message is in Portuguese, ready to show."""


@dataclass
class Part:
    name: str
    command: list[str]
    health_url: str | None = None  # None: a window, started when it stays open
    timeout: float = 60.0
    failure: str = ""
    env: dict[str, str] | None = None  # extra variables
    after_ready: Callable[[], None] | None = None
    stop_with: str = "break"  # "break": Ctrl+Break; "close": ask the window to close; "kill"
    log_name: str | None = None
    reuse_check: Callable[[str], str | None] | None = None  # for a part already running: problem or None
    label: str = ""  # name shown to the user, in Portuguese (name stays for logs and tests)

    @property
    def shown(self) -> str:
        return self.label or self.name


def _kill_tree(pid: int, force: bool = True) -> None:
    if sys.platform == "win32":
        cmd = ["taskkill", "/T", "/PID", str(pid)] + (["/F"] if force else [])
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW, check=False)
    else:
        try:
            os.killpg(pid, signal.SIGKILL if force else signal.SIGTERM)
        except OSError:
            pass


class Child:
    """A process the launcher started."""

    def __init__(self, part: Part, process: subprocess.Popen, log: IO[bytes]):
        self.part = part
        self.process = process
        self.log = log

    @property
    def name(self) -> str:
        return self.part.name

    @property
    def pid(self) -> int:
        return self.process.pid

    @property
    def alive(self) -> bool:
        return self.process.poll() is None

    def terminate(self) -> None:
        """Kill it at once, with its child processes."""
        _kill_tree(self.pid)
        self._reap()

    def stop(self, grace: float = GRACE) -> None:
        """Ask it to close (so it can finish its work), then kill what is left."""
        if self.alive:
            self._ask_to_close()
            try:
                self.process.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                pass
        _kill_tree(self.pid)  # also any child left behind by the venv's python.exe launcher
        self._reap()

    def _ask_to_close(self) -> None:
        try:
            if self.part.stop_with == "break" and sys.platform == "win32":
                os.kill(self.pid, signal.CTRL_BREAK_EVENT)
            elif self.part.stop_with == "close" and sys.platform == "win32":
                _kill_tree(self.pid, force=False)
            elif sys.platform != "win32":
                self.process.terminate()
        except OSError:
            pass  # no console to share: it will be killed

    def _reap(self) -> None:
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
        if not self.log.closed:
            self.log.close()


def _healthy(url: str) -> bool:
    try:
        # A short connect timeout: on Windows a refused local connection takes about 2 s.
        return httpx.get(url, timeout=httpx.Timeout(3.0, connect=0.5), trust_env=False).status_code == 200
    except httpx.HTTPError:
        return False


class Launcher:
    def __init__(
        self, parts: list[Part], *, logs_dir: Path, say: Callable[[str], None] = lambda text: None, grace: float = GRACE
    ):
        self.parts = parts
        self.grace = grace
        self.logs_dir = Path(logs_dir)
        self.say = say
        self.started: list[str] = []
        self.reused: list[str] = []
        self.children: dict[str, Child] = {}

    def start(self) -> None:
        try:
            for part in self.parts:
                if part.health_url and _healthy(part.health_url):
                    problem = part.reuse_check(part.health_url) if part.reuse_check else None
                    if problem:
                        raise LauncherError(problem)
                    self.reused.append(part.name)
                    self.say(f"- {part.shown}: já estava ligado.")
                    continue
                self.say(f"- {part.shown}: ligando...")
                child = self._spawn(part)
                self.children[part.name] = child
                self._wait_ready(child)
                self.started.append(part.name)
                if part.after_ready:
                    part.after_ready()
        except BaseException:
            self.stop()
            raise

    def _spawn(self, part: Part) -> Child:
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        log = open(self.logs_dir / (part.log_name or f"{part.name}.log"), "ab")
        log.write(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} {part.name} ===\n".encode())
        log.flush()
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        env.update(part.env or {})
        kwargs = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        try:
            process = subprocess.Popen(
                part.command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                env=env, cwd=str(REPO_DIR), **kwargs,
            )
        except OSError as e:
            log.close()
            raise LauncherError(f"{part.failure} Não consegui abrir {part.command[0]}: {e}") from e
        return Child(part, process, log)

    def _wait_ready(self, child: Child) -> None:
        part = child.part
        log_path = self.logs_dir / (part.log_name or f"{part.name}.log")
        deadline = time.monotonic() + (part.timeout if part.health_url else WINDOW_SETTLE)
        while True:
            if not child.alive:
                raise LauncherError(f"{part.failure} O programa fechou sozinho. Veja o log em {log_path}")
            if part.health_url and _healthy(part.health_url):
                return
            if time.monotonic() >= deadline:
                if not part.health_url:
                    return  # the window stayed open
                raise LauncherError(
                    f"{part.failure} Não respondeu em {part.timeout:.0f} s. Veja o log em {log_path}"
                )
            time.sleep(POLL)

    def wait(self, timeout: float | None = None) -> bool:
        """Wait until one of the started programs closes (usually the window), then stop
        everything. False if the time ran out first (nothing is stopped then)."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while all(child.alive for child in self.children.values()):
            if deadline is not None and time.monotonic() >= deadline:
                return False
            time.sleep(POLL)
        closed = [child.part.shown for child in self.children.values() if not child.alive]
        self.say(f"Fechou: {', '.join(closed)}. Encerrando o resto...")
        self.stop()
        return True

    def stop(self) -> None:
        for name in reversed(list(self.children)):
            self.children[name].stop(self.grace)


def brain_problem(health) -> str | None:
    """What is wrong with a brain that is already running (its /health), or None.
    It must know the voice mode (etapa 2) and the routines (etapa 4)."""
    if not isinstance(health, dict) or health.get("voice") is not True:
        missing = "sem o modo de voz"
    elif health.get("routines") is not True:
        missing = "sem as rotinas e lembretes"
    else:
        return None
    return (f"O cérebro que já está ligado é de uma versão antiga, {missing}. "
            "Feche a janela dele (Ctrl+C) e rode assistente-tela de novo.")


def brain_reuse_check(health_url: str) -> str | None:
    try:
        health = httpx.get(health_url, timeout=5, trust_env=False).json()
    except (httpx.HTTPError, ValueError):
        health = {}
    return brain_problem(health)


def ready_message(settings: VoiceSettings, *, window: bool) -> str:
    if not window:
        return f"Pronto. Servidor de voz em {settings.voice_url}. Para encerrar, aperte Ctrl+C."
    from voice.wake_config import load_wake_settings

    if load_wake_settings(settings.data_dir, settings.assistant_name).enabled:
        how = f'Diga "{settings.assistant_name}" ou segure a barra de espaço na janela para falar.'
    else:
        how = "Segure a barra de espaço na janela para falar."
    return f"Pronto. {how} Para encerrar, feche a janela."


def _warm_up_whisper(url: str) -> None:
    files = {"file": ("aquecimento.wav", silent_wav(), "audio/wav")}
    data = {"temperature": "0", "response_format": "json", "language": "pt"}
    try:
        httpx.post(url + "/inference", files=files, data=data, timeout=60, trust_env=False)
    except httpx.HTTPError:
        pass


def screen_env(settings: VoiceSettings, *, mock: bool = False) -> dict[str, str]:
    return {
        "ASSISTENTE_VOICE_URL": settings.voice_url,
        "ASSISTENTE_URL": settings.brain_url,
        "ASSISTENTE_DATA_DIR": str(settings.data_dir),
        "ASSISTENTE_ASSISTANT_NAME": settings.assistant_name,
        "ASSISTENTE_SCREEN_MOCK": "1" if mock else "",
        "ASSISTENTE_SCREEN_SELFTEST": "",
        # The window closes itself when this process is gone (its terminal was closed).
        "ASSISTENTE_LAUNCHER_PID": str(os.getpid()),
    }


def build_parts(settings: VoiceSettings, *, window: bool = True, mock: bool = False) -> list[Part]:
    screen = Part(
        "screen",
        [str(settings.electron_exe), str(settings.screen_dir)],
        failure="A janela não abriu (ela já está aberta?).",
        env=screen_env(settings, mock=mock),
        stop_with="close",
        log_name="electron.log",
        label="janela",
    )
    if mock:
        return [screen]
    whisper = WhisperServer(settings.whisper_exe, settings.whisper_model, port=settings.whisper_port)
    parts = [
        Part("brain", [sys.executable, "-m", "brain.api"], health_url=settings.brain_url + "/health",
             timeout=60, failure="O cérebro não ligou.", reuse_check=brain_reuse_check, label="cérebro"),
        Part("whisper", whisper.command(), health_url=settings.whisper_url + "/health", timeout=120,
             failure="O whisper-server não ligou.", stop_with="kill",
             after_ready=lambda: _warm_up_whisper(settings.whisper_url), label="Whisper"),
        Part("voice", [sys.executable, "-m", "voice.server"], health_url=settings.voice_url + "/health",
             timeout=90, failure="O servidor de voz não ligou.", label="servidor de voz"),
    ]
    if window:
        parts.append(screen)
    return parts


def _has_api_key() -> bool:
    from brain.config import get_api_key

    return bool(get_api_key())


def missing_parts(settings: VoiceSettings, *, window: bool = True) -> list[str]:
    """What is not installed yet, each with the command that fixes it (in Portuguese)."""
    missing = []
    if not settings.whisper_exe.is_file():
        missing.append(f"Falta o whisper-server ({settings.whisper_exe}). Rode: "
                       "powershell -ExecutionPolicy Bypass -File scripts\\build-whisper.ps1")
    if not settings.whisper_model.is_file():
        missing.append(f"Falta o modelo do Whisper ({settings.whisper_model}). Rode: "
                       "powershell -ExecutionPolicy Bypass -File scripts\\get-whisper-model.ps1")
    piper = settings.data_dir / "models" / "piper"
    if not all((piper / f"{settings.piper_voice}{ext}").is_file() for ext in (".onnx", ".onnx.json")):
        missing.append(f"Falta a voz {settings.piper_voice}. {INSTALL_VOICE_HINT}")
    if importlib.util.find_spec("pipecat") is None or importlib.util.find_spec("piper_tts") is None:
        missing.append("Falta o Pipecat ou o Piper (a parte de voz). Na pasta do projeto, rode: "
                       f"{VENV_PYTHON} -m pip install -e \".[dev,voice]\"")
    if window and not settings.electron_exe.is_file():
        missing.append(f"Falta o Electron ({settings.electron_exe}). Rode: "
                       "powershell -ExecutionPolicy Bypass -File scripts\\install-screen.ps1")
    if not _has_api_key():
        missing.append(f"Falta a chave da API do Claude. Guarde com: {VENV_PYTHON} -m keyring set assistente anthropic")
    return missing


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="assistente-tela", description="Abre o assistente com voz e tela.")
    parser.add_argument("--mock", action="store_true", help="só a janela, com voz simulada (sem servidores)")
    parser.add_argument("--sem-janela", action="store_true", help="só os servidores, sem a janela")
    args = parser.parse_args(argv)
    if sys.platform == "win32":
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding="utf-8")
            except (AttributeError, ValueError):
                pass

    settings = load_voice_settings()
    if args.mock:
        missing = [] if settings.electron_exe.is_file() else [
            "Falta o Electron. Rode: powershell -ExecutionPolicy Bypass -File scripts\\install-screen.ps1"]
    else:
        missing = missing_parts(settings, window=not args.sem_janela)
    if missing:
        print("Antes de abrir, falta instalar:")
        for item in missing:
            print(f"  - {item}")
        return 1

    launcher = Launcher(build_parts(settings, window=not args.sem_janela, mock=args.mock),
                        logs_dir=settings.logs_dir, say=lambda text: print(text, flush=True))
    print("Abrindo o assistente...", flush=True)
    try:
        launcher.start()
    except LauncherError as e:
        print(f"Erro: {e}")
        return 1
    except KeyboardInterrupt:
        print("Cancelado.")
        return 1
    print(ready_message(settings, window=not args.sem_janela), flush=True)
    try:
        launcher.wait()
    except KeyboardInterrupt:
        print("Encerrando...", flush=True)
    finally:
        launcher.stop()
    print("Tudo encerrado.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
