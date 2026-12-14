import dataclasses
from types import SimpleNamespace

import pytest
from fakes import FakeBrain
from fastapi.testclient import TestClient

from voice.server import create_voice_app, shared_tts_factory
from voice.settings import load_voice_settings

TOKEN = "tok-de-teste"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100


async def _up():
    return True


@pytest.fixture
def brain():
    return FakeBrain()


@pytest.fixture
def app(tmp_path, brain):
    settings = dataclasses.replace(load_voice_settings({"ASSISTENTE_DATA_DIR": str(tmp_path)}), token=TOKEN)
    return create_voice_app(settings, stt_factory=lambda: None, tts_factory=lambda: None, brain=brain, stt_check=_up)


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def auth():
    return {"Authorization": f"Bearer {TOKEN}"}


class FakeBridge:
    def __init__(self):
        self.photos = []

    async def handle_photo(self, image, text):
        self.photos.append((image, text))


@pytest.fixture
def open_session(app):
    async def cancel():
        pass

    bridge = FakeBridge()
    app.state.voice.active = SimpleNamespace(bridge=bridge, worker=SimpleNamespace(cancel=cancel), task=None)
    return bridge


def test_token_required_except_health(client):
    assert client.get("/health").status_code == 200
    assert client.post("/api/offer", json={"sdp": "x", "type": "offer"}).status_code == 401
    assert client.post("/api/offer", json={"sdp": "x", "type": "offer"},
                       headers={"Authorization": "Bearer errado"}).status_code == 401


def test_health_reports_each_part(client, brain):
    brain.up = False
    assert client.get("/health").json() == {"ok": True, "brain": False, "stt": True, "tts": True}


def test_photo_without_session_is_refused(client, auth):
    r = client.post("/api/photo", data={"text": "olha"}, files={"image": JPEG}, headers=auth)
    assert r.status_code == 409


def test_photo_must_be_jpeg(client, auth, open_session):
    r = client.post("/api/photo", data={"text": "olha"}, files={"image": b"<html>"}, headers=auth)
    assert r.status_code == 415


def test_photo_goes_to_the_session(client, auth, open_session):
    r = client.post("/api/photo", data={"text": "Aqui está a foto."}, files={"image": JPEG}, headers=auth)
    assert r.status_code == 202 and r.json() == {"ok": True}
    assert open_session.photos == [(JPEG, "Aqui está a foto.")]


def test_photo_too_big_is_refused(client, auth, open_session):
    big = JPEG + b"0" * (10 * 1024 * 1024)
    r = client.post("/api/photo", data={"text": "olha"}, files={"image": big}, headers=auth)
    assert r.status_code == 413


def test_offer_must_be_an_offer(client, auth):
    assert client.post("/api/offer", json={"sdp": "x", "type": "answer"}, headers=auth).status_code == 400
    assert client.post("/api/offer", json={"type": "offer"}, headers=auth).status_code == 400


def test_brain_client_is_closed_on_shutdown(app, brain):
    with TestClient(app):
        pass
    assert brain.closed


def test_shared_tts_factory_loads_the_voice_once(tmp_path, monkeypatch):
    import pipecat.services.piper.tts as piper_tts_module

    folder = tmp_path / "models" / "piper"
    folder.mkdir(parents=True)
    (folder / "pt_BR-faber-medium.onnx").write_bytes(b"0")
    (folder / "pt_BR-faber-medium.onnx.json").write_text("{}", encoding="utf-8")
    loads = []

    class FakeVoice:
        config = SimpleNamespace(sample_rate=22050)

    def fake_load(*args, **kwargs):
        loads.append(args)
        return FakeVoice()

    monkeypatch.setattr(piper_tts_module.PiperVoice, "load", staticmethod(fake_load))
    original = piper_tts_module.PiperVoice
    factory = shared_tts_factory(tmp_path, "pt_BR-faber-medium")
    first, second, third = factory(), factory(), factory()
    assert len(loads) == 1
    assert first is not second and second is not third
    assert first._voice is second._voice is third._voice
    assert piper_tts_module.PiperVoice is original  # the shortcut is undone after each use
