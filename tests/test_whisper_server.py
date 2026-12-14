import socket
import sys
from pathlib import Path

import httpx
import pytest

from voice.whisper_server import WhisperServer, WhisperServerError, default_exe, default_model

FAKE = str(Path(__file__).parent / "fake_whisper.py")


@pytest.fixture
def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def fake_model(tmp_path):
    model = tmp_path / "ggml-fake.bin"
    model.write_bytes(b"fake model")
    return model


def test_missing_exe_explains_what_to_run(tmp_path):
    with pytest.raises(WhisperServerError, match="build-whisper"):
        WhisperServer(tmp_path / "nada.exe", tmp_path / "m.bin").start()


def test_missing_model_explains_what_to_run(tmp_path):
    exe = tmp_path / "w.exe"
    exe.write_bytes(b"")
    with pytest.raises(WhisperServerError, match="get-whisper-model"):
        WhisperServer(exe, tmp_path / "m.bin").start()


def test_start_waits_until_ready_and_stop_kills(tmp_path, free_port, fake_model):
    log = tmp_path / "w.log"
    server = WhisperServer(
        [sys.executable, FAKE, "--delay", "1"], fake_model, port=free_port, log_path=log
    )
    server.start(timeout=20)
    try:
        assert server.is_running()
        assert httpx.get(server.url).status_code == 200
    finally:
        server.stop()
        server.stop()
    assert not server.is_running()
    with pytest.raises(httpx.HTTPError):
        httpx.get(server.url, timeout=1)
    assert "listening" in log.read_text(encoding="utf-8", errors="replace")


def test_context_manager_stops(free_port, fake_model):
    with WhisperServer([sys.executable, FAKE], fake_model, port=free_port) as server:
        assert server.is_running()
    assert not server.is_running()


def test_process_that_dies_is_reported(free_port, fake_model):
    with pytest.raises(WhisperServerError, match="fechou"):
        WhisperServer([sys.executable, FAKE, "--crash"], fake_model, port=free_port).start(timeout=20)


def test_busy_port_is_reported(free_port, fake_model):
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", free_port))
        busy.listen()
        with pytest.raises(WhisperServerError, match="porta"):
            WhisperServer([sys.executable, FAKE], fake_model, port=free_port).start(timeout=5)


def test_timeout_is_reported_and_process_stopped(free_port, fake_model):
    server = WhisperServer([sys.executable, FAKE, "--delay", "30"], fake_model, port=free_port)
    with pytest.raises(WhisperServerError, match="não respondeu"):
        server.start(timeout=2, warm_up=False)
    assert not server.is_running()


def test_command_has_model_port_and_language(tmp_path):
    cmd = WhisperServer(tmp_path / "w.exe", tmp_path / "m.bin", port=9001).command()
    assert str(tmp_path / "m.bin") in cmd and "9001" in cmd and "pt" in cmd
    assert "-ng" not in cmd


def test_command_without_gpu_and_with_threads(tmp_path):
    cmd = WhisperServer(tmp_path / "w.exe", tmp_path / "m.bin", use_gpu=False, threads=6).command()
    assert "-ng" in cmd
    assert cmd[cmd.index("-t") + 1] == "6"


def test_url():
    assert WhisperServer(Path("w.exe"), Path("m.bin"), port=8767).url == "http://127.0.0.1:8767"


def test_default_paths(tmp_path):
    assert default_exe(tmp_path, env={}) == tmp_path / "bin" / "whisper" / "whisper-server.exe"
    assert default_model(tmp_path, env={}) == (
        tmp_path / "models" / "whisper" / "ggml-large-v3-turbo.bin"
    )
    env = {"ASSISTENTE_WHISPER_EXE": "X:/w.exe", "ASSISTENTE_WHISPER_MODEL": "X:/m.bin"}
    assert default_exe(tmp_path, env=env) == Path("X:/w.exe")
    assert default_model(tmp_path, env=env) == Path("X:/m.bin")
