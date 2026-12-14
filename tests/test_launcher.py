import dataclasses
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from voice.launcher import Launcher, LauncherError, Part, brain_reuse_check, build_parts, missing_parts
from voice.settings import load_voice_settings

# A tiny server that answers 200 on every GET, like the real parts' /health.
SERVER = (
    "import sys, http.server\n"
    "class H(http.server.BaseHTTPRequestHandler):\n"
    "    def do_GET(self):\n"
    "        self.send_response(200); self.end_headers(); self.wfile.write(b'{\"ok\": true, \"voice\": true}')\n"
    "    def log_message(self, *a): pass\n"
    "http.server.HTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()\n"
)
OLD_BRAIN = SERVER.replace('"voice": true', '"embeddings": true')  # etapa 1: no voice mode
WINDOW = "import time; time.sleep(120)"
BROKEN = "import sys; print('quebrado'); sys.exit(3)"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def alive(proc):
    return proc.poll() is None


class Running:
    """A server the launcher did not start (a brain that was already on)."""

    def __init__(self, port):
        self.port = port
        self.proc = subprocess.Popen([sys.executable, "-c", SERVER, str(port)])
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                httpx.get(f"http://127.0.0.1:{port}/health", timeout=0.5)
                return
            except httpx.HTTPError:
                time.sleep(0.1)
        raise RuntimeError("fake brain did not start")

    @property
    def alive(self):
        return alive(self.proc)

    def kill(self):
        self.proc.kill()
        self.proc.wait()


def server_part(name, port, timeout=15):
    return Part(name, [sys.executable, "-c", SERVER, str(port)], health_url=f"http://127.0.0.1:{port}/health",
                timeout=timeout, failure=f"{name} não ligou.")


def window_part():
    return Part("screen", [sys.executable, "-c", WINDOW], failure="A janela não abriu.")


@pytest.fixture
def ports():
    return {name: free_port() for name in ("brain", "whisper", "voice")}


@pytest.fixture
def launcher(tmp_path, ports):
    parts = [server_part(n, ports[n]) for n in ("brain", "whisper", "voice")] + [window_part()]
    launcher = Launcher(parts, logs_dir=tmp_path / "logs", grace=1.0)
    yield launcher
    launcher.stop()


@pytest.fixture
def fake_brain_running(ports):
    brain = Running(ports["brain"])
    yield brain
    brain.kill()


@pytest.fixture
def launcher_with_broken_voice(tmp_path, ports):
    parts = [
        server_part("brain", ports["brain"]),
        server_part("whisper", ports["whisper"]),
        Part("voice", [sys.executable, "-c", BROKEN], health_url=f"http://127.0.0.1:{ports['voice']}/health",
             timeout=15, failure="O servidor de voz não ligou."),
        window_part(),
    ]
    launcher = Launcher(parts, logs_dir=tmp_path / "logs", grace=1.0)
    yield launcher
    launcher.stop()


def settings_in(tmp_path):
    return load_voice_settings({"ASSISTENTE_DATA_DIR": str(tmp_path)})


def test_missing_parts_are_listed_in_portuguese(tmp_path, fake_keyring, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    parts = missing_parts(settings_in(tmp_path))
    assert any("build-whisper" in p for p in parts) and any("install-screen" in p for p in parts)
    assert any("get-whisper-model" in p for p in parts) and any("voice.tts" in p for p in parts)
    assert any("keyring set assistente anthropic" in p for p in parts)


def test_nothing_missing_when_everything_is_installed(tmp_path, fake_keyring, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    fake_keyring.set_password("assistente", "anthropic", "chave-falsa")
    s = settings_in(tmp_path)
    for path in (s.whisper_exe, s.whisper_model, s.electron_exe,
                 s.data_dir / "models" / "piper" / f"{s.piper_voice}.onnx",
                 s.data_dir / "models" / "piper" / f"{s.piper_voice}.onnx.json"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"0")
    assert missing_parts(s) == []


def test_without_window_electron_is_not_needed(tmp_path, fake_keyring, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert not any("install-screen" in p for p in missing_parts(settings_in(tmp_path), window=False))


def test_running_brain_is_reused_and_left_running(fake_brain_running, launcher):
    launcher.start()
    launcher.stop()
    assert fake_brain_running.alive and launcher.started == ["whisper", "voice", "screen"]


def test_everything_starts_in_order(launcher):
    launcher.start()
    assert launcher.started == ["brain", "whisper", "voice", "screen"]
    assert all(child.alive for child in launcher.children.values())
    assert (launcher.logs_dir / "brain.log").exists()


def test_closing_the_window_stops_everything(launcher):
    launcher.start()
    launcher.children["screen"].terminate()
    assert launcher.wait(timeout=10)
    assert all(not child.alive for child in launcher.children.values())


def test_wait_without_exit_times_out(launcher):
    launcher.start()
    assert launcher.wait(timeout=0.5) is False
    assert all(child.alive for child in launcher.children.values())


def test_failed_part_stops_the_ones_already_started(launcher_with_broken_voice):
    with pytest.raises(LauncherError, match="servidor de voz"):
        launcher_with_broken_voice.start()
    assert all(not child.alive for child in launcher_with_broken_voice.children.values())


def test_failure_message_points_to_the_log(launcher_with_broken_voice):
    with pytest.raises(LauncherError, match="voice.log"):
        launcher_with_broken_voice.start()


def test_stop_twice_is_fine(launcher):
    launcher.start()
    launcher.stop()
    launcher.stop()


def test_real_parts_follow_the_contract(tmp_path):
    s = dataclasses.replace(settings_in(tmp_path), token="t")
    parts = build_parts(s, window=True)
    assert [p.name for p in parts] == ["brain", "whisper", "voice", "screen"]
    by_name = {p.name: p for p in parts}
    assert by_name["brain"].command[-2:] == ["-m", "brain.api"] and by_name["brain"].reuse_check is brain_reuse_check
    assert by_name["voice"].command[-2:] == ["-m", "voice.server"]
    assert by_name["whisper"].health_url == "http://127.0.0.1:8767/health"
    screen = by_name["screen"]
    assert screen.command == [str(s.electron_exe), str(s.screen_dir)]
    assert screen.env["ASSISTENTE_VOICE_URL"] == "http://127.0.0.1:8766"
    assert screen.env["ASSISTENTE_URL"] == "http://127.0.0.1:8765"
    assert screen.env["ASSISTENTE_DATA_DIR"] == str(tmp_path)
    assert screen.env.get("ASSISTENTE_SCREEN_MOCK", "") == ""
    assert "ASSISTENTE_TOKEN" not in screen.env  # the window reads the token file itself


def test_no_window_and_mock_modes(tmp_path):
    s = settings_in(tmp_path)
    assert [p.name for p in build_parts(s, window=False)] == ["brain", "whisper", "voice"]
    mock = build_parts(s, mock=True)
    assert [p.name for p in mock] == ["screen"] and mock[0].env["ASSISTENTE_SCREEN_MOCK"] == "1"


def test_brain_can_run_as_a_module():
    source = (Path(__file__).resolve().parents[1] / "brain" / "api.py").read_text(encoding="utf-8")
    assert 'if __name__ == "__main__":' in source


def test_old_brain_already_running_is_reported(tmp_path, ports):
    old = subprocess.Popen([sys.executable, "-c", OLD_BRAIN, str(ports["brain"])])
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                httpx.get(f"http://127.0.0.1:{ports['brain']}/health", timeout=0.5)
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        parts = [dataclasses.replace(server_part("brain", ports["brain"]), reuse_check=brain_reuse_check),
                 server_part("whisper", ports["whisper"])]
        launcher = Launcher(parts, logs_dir=tmp_path / "logs", grace=1.0)
        with pytest.raises(LauncherError, match="versão antiga"):
            launcher.start()
        assert launcher.started == [] and old.poll() is None  # never stops a brain it did not start
    finally:
        old.kill()
        old.wait()


def test_window_knows_the_launcher_pid(tmp_path):
    import os

    screen = build_parts(settings_in(tmp_path), window=True)[-1]
    assert screen.env["ASSISTENTE_LAUNCHER_PID"] == str(os.getpid())
    assert build_parts(settings_in(tmp_path), mock=True)[0].env["ASSISTENTE_LAUNCHER_PID"] == str(os.getpid())


def test_messages_use_portuguese_labels(tmp_path, ports):
    said = []
    window = dataclasses.replace(window_part(), label="janela")
    brain = dataclasses.replace(server_part("brain", ports["brain"]), label="cérebro")
    launcher = Launcher([brain, window], logs_dir=tmp_path / "logs", grace=1.0, say=said.append)
    try:
        launcher.start()
        launcher.children["screen"].terminate()
        assert launcher.wait(timeout=10)
    finally:
        launcher.stop()
    assert "- cérebro: ligando..." in said and "- janela: ligando..." in said
    assert any(line.startswith("Fechou: janela.") for line in said)
    assert not any("brain" in line or "screen" in line for line in said)
    assert (launcher.logs_dir / "brain.log").exists()  # logs keep the internal name


def test_real_parts_have_portuguese_labels(tmp_path):
    parts = build_parts(settings_in(tmp_path), window=True)
    assert [p.label for p in parts] == ["cérebro", "Whisper", "servidor de voz", "janela"]


def test_install_hints_use_the_venv_python(tmp_path, fake_keyring, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    hint = next(p for p in missing_parts(settings_in(tmp_path)) if "voice.tts" in p)
    assert r'& "$env:LOCALAPPDATA\Assistente\venv\Scripts\python.exe" -m voice.tts' in hint


def test_missing_pipecat_is_reported(tmp_path, fake_keyring, monkeypatch):
    import importlib.util

    real = importlib.util.find_spec
    monkeypatch.setattr("voice.launcher.importlib.util.find_spec",
                        lambda name, *a: None if name == "pipecat" else real(name, *a))
    hint = [p for p in missing_parts(settings_in(tmp_path)) if "Pipecat" in p]
    assert hint and ".[dev,voice]" in hint[0]


def test_running_brain_must_know_routines():
    from voice.launcher import brain_problem

    assert brain_problem({"ok": True, "voice": True, "routines": True}) is None
    without_routines = brain_problem({"ok": True, "voice": True})
    assert "versão antiga" in without_routines and "rotinas" in without_routines and "de novo" in without_routines
    assert "modo de voz" in brain_problem({"ok": True, "embeddings": True})
    assert brain_problem("não é json") is not None


def test_final_line_says_the_name():
    from voice.launcher import ready_message

    s = load_voice_settings({"ASSISTENTE_DATA_DIR": "x"})
    assert ready_message(s, window=True) == (
        'Pronto. Diga "Thyx" ou segure a barra de espaço na janela para falar. Para encerrar, feche a janela.'
    )
    assert "Ctrl+C" in ready_message(s, window=False)
