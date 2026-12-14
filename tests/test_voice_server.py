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
    assert client.get("/health").json() == {"ok": True, "brain": False, "stt": True, "tts": True, "wake": False}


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


# The wake listener in the pipeline (Task I2)

import asyncio  # noqa: E402

from pipecat.frames.frames import InputTransportMessageFrame  # noqa: E402
from pipecat.pipeline.pipeline import Pipeline  # noqa: E402
from pipecat.processors.frame_processor import FrameProcessor  # noqa: E402
from pipecat.tests.utils import SleepFrame, run_test  # noqa: E402
from test_voice_stt import FakeServer  # noqa: E402
from wake_fakes import FakeTranscriber, ScriptedVAD, message, msgs, notices, silence, speech, states  # noqa: E402

from voice.server import build_session, greet, ptt_stt  # noqa: E402
from voice.wake_config import save_enabled  # noqa: E402


class PassThrough(FrameProcessor):
    """Stands in for the TTS: lets every frame through."""

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)


def ptt(state):
    return InputTransportMessageFrame(message={"type": "ptt", "state": state})


@pytest.fixture
def settings(tmp_path):
    return dataclasses.replace(load_voice_settings({"ASSISTENTE_DATA_DIR": str(tmp_path)}), token=TOKEN)


@pytest.fixture
def whisper():
    server = FakeServer()
    yield server
    server.close()


def run_session(frames, settings, brain, transcriber, whisper_url="http://127.0.0.1:9", settle=0.4):
    port = int(whisper_url.rsplit(":", 1)[1])
    parts = build_session(
        settings, stt=ptt_stt(dataclasses.replace(settings, whisper_port=port)), tts=PassThrough(), brain=brain,
        vad=ScriptedVAD(), transcribe=transcriber,
    )
    down, _ = asyncio.run(run_test(Pipeline(parts.processors()), frames_to_send=[*frames, SleepFrame(sleep=settle)]))
    return down, parts


def test_name_and_question_pass_through_the_stt_to_the_brain(settings, brain):
    stt = FakeTranscriber(["Thyx, que horas são?", "Tix, que horas são?"])
    down, _ = run_session(speech(1.8) + silence(1.0), settings, brain, stt)
    assert brain.sent == [("que horas são?", "voice")]
    assert {"type": "transcript", "text": "que horas são?"} in msgs(down)
    assert states(down)[:1] == ["thinking"]


def test_speech_without_the_name_never_reaches_the_brain(settings, brain):
    stt = FakeTranscriber(["Eu acho que o Thyx não entendeu."])
    down, _ = run_session(speech(1.5) + silence(1.0), settings, brain, stt)
    assert brain.sent == [] and not [m for m in msgs(down) if m["type"] == "transcript"]


def test_name_alone_then_nothing_understood_goes_back_to_idle(settings, brain):
    stt = FakeTranscriber(["Thyx.", "Cheeks.", ""])
    down, _ = run_session(speech(0.4) + silence(2.0) + speech(1.2) + silence(1.0), settings, brain, stt)
    assert brain.sent == [] and "Não entendi" in notices(down)[-1] and states(down)[-1] == "idle"


def test_the_key_still_works_with_the_listener_in_the_middle(settings, brain, whisper):
    whisper.reply = "Que dia é hoje?"
    stt = FakeTranscriber([])
    frames = [ptt("down"), SleepFrame(sleep=0.35), *speech(1.0), ptt("up"), SleepFrame(sleep=0.6)]
    down, _ = run_session(frames, settings, brain, stt, whisper_url=whisper.url, settle=0.6)
    assert brain.sent == [("Que dia é hoje?", "voice")] and stt.calls == 0
    assert whisper.last["prompt"] == "Thyx. Oi, Thyx. Thyx, pode falar."


def test_mute_stops_the_name_and_the_key(settings, brain, whisper):
    stt = FakeTranscriber(["Thyx, que horas são?", "Tix, que horas são?"])
    frames = [message({"type": "mute", "muted": True}), *speech(1.8), *silence(1.0),
              ptt("down"), SleepFrame(sleep=0.35), *speech(0.5), ptt("up"), SleepFrame(sleep=0.5)]
    down, parts = run_session(frames, settings, brain, stt, whisper_url=whisper.url)
    assert stt.calls == 0 and whisper.calls == 0 and brain.sent == []
    assert parts.session.muted and parts.listener.muted


def test_without_a_detector_there_is_no_listener(settings, brain):
    parts = build_session(settings, stt=PassThrough(), tts=PassThrough(), brain=brain)
    assert parts.listener is None and len(parts.processors()) == 4


def test_greeting_says_hello_version_2_then_the_wake_state(settings):
    from test_voice_announcer import NoticeBrain, notice

    brain = NoticeBrain()
    brain.waiting = [notice(1)]
    brain.status["quiet_hours"]["now_quiet"] = True

    async def scenario():
        parts = build_session(settings, stt=PassThrough(), tts=PassThrough(), brain=brain,
                              vad=ScriptedVAD(), transcribe=FakeTranscriber([]))

        async def later():
            await asyncio.sleep(0.1)
            await greet(parts)
            await parts.announcer.stop()

        (down, _), _ = await asyncio.gather(
            run_test(Pipeline(parts.processors()), frames_to_send=[SleepFrame(sleep=0.4)]), later()
        )
        return down

    down = asyncio.run(scenario())
    kinds = [m["type"] for m in msgs(down)]
    # the wake message comes from the listener, upstream: it may pass the waiting count on the way
    assert kinds[:2] == ["hello", "state"] and sorted(kinds[2:4]) == ["waiting", "wake"]
    assert {"type": "waiting", "count": 1} in msgs(down)
    assert msgs(down)[0]["version"] == 2 and msgs(down)[0]["assistant"] == "Thyx"
    [wake] = [m for m in msgs(down) if m["type"] == "wake"]
    assert wake == {"type": "wake", "enabled": True, "state": "waiting", "name": "Thyx", "calibrated": False,
                    "conversation": False}


def wake_app(settings, brain):
    return create_voice_app(settings, stt_factory=lambda: None, tts_factory=lambda: None, brain=brain,
                            stt_check=_up, vad_factory=ScriptedVAD, transcribe=FakeTranscriber([]))


def test_health_says_whether_the_name_is_on(settings, brain):
    with TestClient(wake_app(settings, brain)) as c:
        assert c.get("/health").json()["wake"] is True
    save_enabled(settings.data_dir, False)
    with TestClient(wake_app(settings, brain)) as c:
        assert c.get("/health").json()["wake"] is False


def test_health_without_the_listener_says_the_name_is_off(client):
    assert client.get("/health").json()["wake"] is False
