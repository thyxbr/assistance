"""Start, wait for and stop the local whisper.cpp server (whisper-server.exe).

Run `python -m voice.whisper_server` to start it by hand and stop it with Ctrl+C.
"""

from __future__ import annotations

import io
import os
import socket
import subprocess
import sys
import time
import wave
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO

import httpx

DEFAULT_PORT = 8767
MODEL_NAME = "ggml-large-v3-turbo.bin"


class WhisperServerError(Exception):
    """The whisper server could not start. The message is in Portuguese, ready to show."""


def default_exe(data_dir: Path, env: Mapping[str, str] = os.environ) -> Path:
    override = env.get("ASSISTENTE_WHISPER_EXE")
    if override:
        return Path(override)
    return Path(data_dir) / "bin" / "whisper" / "whisper-server.exe"


def default_model(data_dir: Path, env: Mapping[str, str] = os.environ) -> Path:
    override = env.get("ASSISTENTE_WHISPER_MODEL")
    if override:
        return Path(override)
    return Path(data_dir) / "models" / "whisper" / MODEL_NAME


def default_port(env: Mapping[str, str] = os.environ) -> int:
    return int(env.get("ASSISTENTE_WHISPER_PORT") or DEFAULT_PORT)


def silent_wav(seconds: float = 1.0, rate: int = 16000) -> bytes:
    """A WAV file of silence, 16-bit mono."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(int(rate * seconds) * 2))
    return buffer.getvalue()


def _port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def _kill_tree(pid: int) -> None:
    """Kill a process and its children (the venv python.exe launcher has a child)."""
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
            check=False,
        )


class WhisperServer:
    def __init__(
        self,
        exe: Path | Sequence[str],
        model: Path,
        *,
        host: str = "127.0.0.1",
        port: int = DEFAULT_PORT,
        language: str = "pt",
        use_gpu: bool = True,
        threads: int | None = None,
        log_path: Path | None = None,
    ):
        self.exe = exe
        self.model = Path(model)
        self.host = host
        self.port = port
        self.language = language
        self.use_gpu = use_gpu
        self.threads = threads
        self.log_path = Path(log_path) if log_path else None
        self._process: subprocess.Popen | None = None
        self._log_file: IO[bytes] | None = None

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def _base_command(self) -> list[str]:
        if isinstance(self.exe, (str, os.PathLike)):
            return [str(self.exe)]
        return [str(part) for part in self.exe]

    def command(self) -> list[str]:
        cmd = self._base_command() + [
            "-m", str(self.model),
            "--host", self.host,
            "--port", str(self.port),
            "-l", self.language,
            "-nt",  # no timestamps: we only want the text
        ]
        if self.threads:
            cmd += ["-t", str(self.threads)]
        if not self.use_gpu:
            cmd.append("-ng")
        return cmd

    def _check_files(self) -> None:
        if isinstance(self.exe, (str, os.PathLike)) and not Path(self.exe).is_file():
            raise WhisperServerError(
                f"Não achei o whisper-server em {self.exe}. "
                "Rode scripts/build-whisper.ps1 para compilá-lo."
            )
        if not self.model.is_file():
            raise WhisperServerError(
                f"Não achei o modelo do Whisper em {self.model}. "
                "Rode scripts/get-whisper-model.ps1 para baixá-lo."
            )

    def _log_tail(self, lines: int = 8) -> str:
        if not self.log_path or not self.log_path.exists():
            return ""
        if self._log_file:
            self._log_file.flush()
        text = self.log_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        return "\n".join(text[-lines:])

    def start(self, timeout: float = 90.0, warm_up: bool = True) -> None:
        if self.is_running():
            return
        self._check_files()
        if _port_in_use(self.host, self.port):
            raise WhisperServerError(
                f"A porta {self.port} já está ocupada. Talvez outro whisper-server esteja "
                "aberto; feche-o ou escolha outra porta em ASSISTENTE_WHISPER_PORT."
            )

        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self._log_file = open(self.log_path, "ab")
            output = self._log_file
        else:
            output = subprocess.DEVNULL
        kwargs = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        try:
            self._process = subprocess.Popen(
                self.command(),
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                **kwargs,
            )
        except OSError as e:
            self._close_log()
            raise WhisperServerError(f"Não consegui abrir o whisper-server: {e}") from e

        try:
            self._wait_ready(timeout)
            if warm_up:
                self._warm_up(timeout)
        except BaseException:
            self.stop()
            raise

    def _wait_ready(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        with httpx.Client(timeout=2.0, trust_env=False) as client:
            while True:
                code = self._process.poll() if self._process else None
                if code is not None:
                    tail = self._log_tail()
                    detail = f" Últimas linhas do log:\n{tail}" if tail else ""
                    where = f" Veja o log em {self.log_path}." if self.log_path else ""
                    raise WhisperServerError(
                        f"O whisper-server fechou sozinho ao iniciar (código {code}).{where}{detail}"
                    )
                try:
                    if client.get(self.url + "/health").status_code == 200:
                        return
                except httpx.HTTPError:
                    pass
                if time.monotonic() >= deadline:
                    raise WhisperServerError(
                        f"O whisper-server não respondeu em {timeout:.0f} s na porta {self.port}."
                    )
                time.sleep(0.25)

    def _warm_up(self, timeout: float) -> None:
        """Transcribe one second of silence so the first real question is fast."""
        files = {"file": ("warmup.wav", silent_wav(), "audio/wav")}
        data = {"temperature": "0", "response_format": "json", "language": self.language}
        try:
            with httpx.Client(timeout=timeout, trust_env=False) as client:
                client.post(self.url + "/inference", files=files, data=data)
        except httpx.HTTPError:
            pass  # not fatal: the server is up, the first question will just be slower

    def is_running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def stop(self) -> None:
        process, self._process = self._process, None
        if process is not None:
            if process.poll() is None:
                if sys.platform == "win32":
                    _kill_tree(process.pid)
                else:
                    process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            else:
                _kill_tree(process.pid)  # a launcher may have left a child behind
        self._close_log()

    def _close_log(self) -> None:
        if self._log_file:
            self._log_file.close()
            self._log_file = None

    def __enter__(self) -> WhisperServer:
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.stop()


def main() -> None:
    from brain.config import load_config

    data_dir = load_config().data_dir
    use_gpu = "--cpu" not in sys.argv[1:]
    server = WhisperServer(
        default_exe(data_dir),
        default_model(data_dir),
        port=default_port(),
        use_gpu=use_gpu,
        log_path=data_dir / "logs" / "whisper.log",
    )
    print("Ligando o whisper-server (a primeira vez pode levar um minuto)...")
    try:
        server.start()
    except WhisperServerError as e:
        print(f"Erro: {e}")
        sys.exit(1)
    print(f"whisper-server pronto em {server.url}. Aperte Ctrl+C para desligar.")
    try:
        while server.is_running():
            time.sleep(1)
        print("O whisper-server fechou sozinho. Veja o log em", server.log_path)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
        print("whisper-server desligado.")


if __name__ == "__main__":
    main()
