import asyncio
import json
from pathlib import Path

import httpx
import pytest
from fakes import FakeBrain
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    InputTransportMessageFrame,
    OutputTransportMessageUrgentFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.tests.utils import SleepFrame, run_test
from pipecat.utils.time import time_now_iso8601

from voice.brain_client import BrainClient, BrainError
from voice.bridge import AssistantBridge, is_close_command, reply_message
from voice.ptt import Session
from voice.settings import load_voice_settings


def transcription(text):
    return TranscriptionFrame(text, "usuario", time_now_iso8601())


def wait(seconds):
    return SleepFrame(sleep=seconds)


def msgs(frames):
    return [f.message for f in frames if isinstance(f, OutputTransportMessageUrgentFrame)]


def states(frames):
    return [m["state"] for m in msgs(frames) if m.get("type") == "state"]


def notices(frames):
    return [m["text"] for m in msgs(frames) if m.get("type") == "notice"]


def spoken(frames):
    return [f.text for f in frames if isinstance(f, TTSSpeakFrame)]


@pytest.fixture
def brain():
    return FakeBrain()


def make_bridge(brain, phase="thinking", **kwargs):
    session = Session(phase=phase, conversation_id=7)
    return AssistantBridge(session, brain, assistant_name="Assistente", **kwargs), session


def run_bridge(frames, brain, phase="thinking", settle=0.3, **kwargs):
    bridge, _ = make_bridge(brain, phase, **kwargs)
    down, _ = asyncio.run(run_test(bridge, frames_to_send=[*frames, wait(settle)]))
    return down


# Bridge


def test_transcription_goes_to_brain_and_is_spoken(brain):
    brain.reply = {"text": "Hoje é segunda.", "project": None, "panel": None, "sources": [], "pending": None,
                   "needs_photo": False, "warning": None}
    down = run_bridge([transcription("que dia é hoje")], brain)
    assert brain.sent == [("que dia é hoje", "voice")]
    assert [m["type"] for m in msgs(down)][:2] == ["transcript", "reply"]
    assert spoken(down) == ["Hoje é segunda."]


def test_transcription_is_not_passed_to_the_voice(brain):
    down = run_bridge([transcription("que dia é hoje")], brain)
    assert not any(isinstance(f, TranscriptionFrame) for f in down)


def test_empty_transcription_does_not_call_the_brain(brain):
    down = run_bridge([transcription("")], brain)
    assert brain.sent == [] and "Não entendi" in notices(down)[0] and states(down)[-1] == "idle"


def test_brain_down_returns_to_idle_with_a_notice(brain):
    brain.fail = True
    down = run_bridge([transcription("oi")], brain)
    assert states(down)[-1] == "idle" and any(m.get("level") == "error" for m in msgs(down))
    assert spoken(down) == []


def test_close_command_is_local(brain):
    down = run_bridge([transcription("Pode fechar.")], brain)
    assert brain.sent == [] and {"type": "panel", "action": "close"} in msgs(down)


@pytest.mark.parametrize("text", ["fecha", "Fecha o painel!", "pode fechar o painel", "Obrigado, pode fechar."])
def test_close_command_variants(text):
    assert is_close_command(text)


@pytest.mark.parametrize("text", ["fecha a porta da garagem amanhã", "o que é fechar um circuito?"])
def test_close_command_is_exact(text):
    assert not is_close_command(text)


def test_budget_text_is_a_notice_not_speech(brain):
    brain.reply = dict(brain.reply, text="O limite de gasto do mês foi atingido.")
    down = run_bridge([transcription("oi")], brain)
    assert spoken(down) == [] and states(down)[-1] == "idle"
    assert notices(down) == ["O limite de gasto do mês foi atingido."]


def test_problem_texts_match_the_brain():
    from brain import chat
    from voice import bridge

    assert {chat.BUDGET_TEXT, chat.NETWORK_TEXT, chat.ERROR_TEXT} <= bridge.BRAIN_PROBLEM_TEXTS


def test_bot_speaking_frames_drive_the_phase(brain):
    down = run_bridge([transcription("oi"), wait(0.2), BotStartedSpeakingFrame(), wait(0.1), BotStoppedSpeakingFrame()],
                      brain)
    assert states(down) == ["speaking", "idle"]


def test_reply_without_audio_does_not_stay_thinking(brain):
    down = run_bridge([transcription("oi")], brain, settle=0.5, speak_timeout_secs=0.2)
    assert states(down)[-1] == "idle"


def test_no_transcription_in_time_gives_a_notice(brain):
    down = run_bridge([VADUserStoppedSpeakingFrame(), wait(0.4)], brain, transcript_timeout_secs=0.2)
    assert states(down)[-1] == "idle" and any(m.get("level") == "error" for m in msgs(down))


def test_transcription_in_time_cancels_the_timeout(brain):
    down = run_bridge([VADUserStoppedSpeakingFrame(), wait(0.05), transcription("oi"), wait(0.3)], brain,
                      transcript_timeout_secs=0.2, speak_timeout_secs=5)
    assert notices(down) == []


@pytest.mark.parametrize("accept, text", [(True, "Feito."), (False, "Cancelado, nada foi alterado.")])
def test_confirm_answers_the_pending_action(brain, accept, text):
    message = {"type": "confirm", "id": "p1", "accept": accept}
    down = run_bridge([InputTransportMessageFrame(message=message)], brain, phase="idle")
    assert brain.answers == [("p1", accept)] and spoken(down) == [text]


def test_reply_message_follows_the_contract():
    reply = {
        "text": "Separei.", "project": "Casa", "panel": {"title": "T", "markdown": "x" * 30000},
        "sources": [{"title": f"s{n}", "url": f"https://e.com/{n}"} for n in range(15)],
        "pending": {"id": "p1", "action": "forget", "args": {"ids": [1]}, "description": "Esquecer", "conversation_id": 3},
        "needs_photo": True, "warning": None,
    }
    message = reply_message(reply)
    assert message["type"] == "reply" and message["text"] == "Separei." and message["project"] == "Casa"
    assert len(message["panel"]["markdown"]) == 20000 and len(message["sources"]) == 10
    assert message["pending"] == {"id": "p1", "description": "Esquecer"}
    assert message["needs_photo"] is True and message["warning"] is None
    json.dumps(message)


def test_photo_goes_to_the_brain_with_the_image(brain):
    async def scenario():
        bridge, session = make_bridge(brain, phase="idle")

        async def later():
            await asyncio.sleep(0.1)
            await bridge.handle_photo(b"\xff\xd8\xffjpeg", "Aqui está a foto.")

        (down, _), _ = await asyncio.gather(run_test(bridge, frames_to_send=[wait(0.5)]), later())
        return down

    down = asyncio.run(scenario())
    assert brain.sent == [("Aqui está a foto.", "voice")] and brain.images == [b"\xff\xd8\xffjpeg"]
    assert "reply" in [m["type"] for m in msgs(down)] and spoken(down) == ["Hoje é segunda."]


def test_session_start_says_hello_then_idle(brain):
    async def scenario():
        bridge, session = make_bridge(brain, phase="idle")
        session.conversation_id = None

        async def later():
            await asyncio.sleep(0.1)
            await bridge.start_session()

        (down, _), _ = await asyncio.gather(run_test(bridge, frames_to_send=[wait(0.3)]), later())
        return down, session

    down, session = asyncio.run(scenario())
    assert [m["type"] for m in msgs(down)] == ["hello", "state"]
    assert msgs(down)[0] == {"type": "hello", "version": 2, "assistant": "Assistente", "project": None}
    assert states(down) == ["idle"] and session.conversation_id == 1


def test_question_during_a_slow_session_start_uses_the_same_conversation(brain):
    brain.start_delay = 0.3  # the brain is busy organizing memories at startup

    async def scenario():
        bridge, session = make_bridge(brain)
        session.conversation_id = None

        async def later():
            await asyncio.sleep(0.05)
            await bridge.start_session()

        frames = [wait(0.15), transcription("que dia é hoje"), wait(0.6)]
        await asyncio.gather(run_test(bridge, frames_to_send=frames), later())
        return session

    session = asyncio.run(scenario())
    assert brain.started == 1
    assert brain.sent_to == [session.conversation_id] == [1]


def test_session_end_closes_the_conversation(brain):
    bridge, session = make_bridge(brain)
    asyncio.run(bridge.end_session())
    assert brain.ended == [7] and session.conversation_id is None


# Brain client


def _client(handler):
    return BrainClient("http://cerebro", "tok", transport=httpx.MockTransport(handler))


def test_client_sends_voice_mode_with_the_token():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["authorization"]
        seen["body"] = request.content.decode("utf-8", "replace")
        return httpx.Response(200, json={"text": "oi"})

    async def go():
        client = _client(handler)
        try:
            return await client.send(3, "olá")
        finally:
            await client.close()

    assert asyncio.run(go()) == {"text": "oi"}
    assert seen["auth"] == "Bearer tok" and "mode=voice" in seen["body"]


def test_client_health_is_false_when_brain_is_down():
    def handler(request):
        raise httpx.ConnectError("recusado")

    async def go():
        client = _client(handler)
        try:
            return await client.health()
        finally:
            await client.close()

    assert asyncio.run(go()) is False


def test_client_errors_are_in_portuguese():
    def handler(request):
        if request.url.path.startswith("/pending"):
            return httpx.Response(404, json={"detail": "x"})
        raise httpx.ConnectError("recusado")

    async def go(call):
        client = _client(handler)
        try:
            await call(client)
        finally:
            await client.close()

    with pytest.raises(BrainError, match="expirou"):
        asyncio.run(go(lambda c: c.answer_pending("p1", True)))
    with pytest.raises(BrainError, match="cérebro"):
        asyncio.run(go(lambda c: c.send(1, "oi")))


# Settings


def test_settings_come_from_the_environment(tmp_path):
    (tmp_path / "token").write_text("segredo\n", encoding="utf-8")
    s = load_voice_settings({"ASSISTENTE_DATA_DIR": str(tmp_path)})
    assert s.data_dir == tmp_path and s.token == "segredo"
    assert s.brain_url == "http://127.0.0.1:8765" and s.voice_port == 8766 and s.whisper_port == 8767
    assert s.whisper_exe == tmp_path / "bin" / "whisper" / "whisper-server.exe"
    assert s.whisper_model == tmp_path / "models" / "whisper" / "ggml-large-v3-turbo.bin"
    assert s.electron_exe == tmp_path / "electron" / "node_modules" / "electron" / "dist" / "electron.exe"
    assert s.logs_dir == tmp_path / "logs" and s.assistant_name == "Thyx"
    assert (s.screen_dir / "main.js").is_file()
    assert s.voice_url == "http://127.0.0.1:8766"


def test_the_assistant_is_called_thyx_by_default():
    from brain.config import load_config

    assert load_config({}).assistant_name == "Thyx"
    assert load_config({"ASSISTENTE_ASSISTANT_NAME": "Lia"}).assistant_name == "Lia"


def test_settings_overrides(tmp_path):
    s = load_voice_settings({
        "ASSISTENTE_DATA_DIR": str(tmp_path), "ASSISTENTE_TOKEN": "t2", "ASSISTENTE_PORT": "9000",
        "ASSISTENTE_VOICE_PORT": "9001", "ASSISTENTE_WHISPER_PORT": "9002", "ASSISTENTE_ASSISTANT_NAME": "Lia",
        "ASSISTENTE_ELECTRON_EXE": str(tmp_path / "e.exe"), "ASSISTENTE_PIPER_VOICE": "outra",
    })
    assert s.token == "t2" and s.brain_url == "http://127.0.0.1:9000"
    assert (s.voice_port, s.whisper_port) == (9001, 9002) and s.assistant_name == "Lia"
    assert s.electron_exe == tmp_path / "e.exe" and s.piper_voice == "outra"
    assert load_voice_settings({"ASSISTENTE_DATA_DIR": str(tmp_path), "ASSISTENTE_URL": "http://x:1/"}).brain_url == "http://x:1"


def test_settings_without_token_file(tmp_path):
    assert load_voice_settings({"ASSISTENTE_DATA_DIR": str(tmp_path)}).token == ""


def test_default_voice_matches_tts():
    from voice import settings, tts

    assert settings.DEFAULT_PIPER_VOICE == tts.DEFAULT_VOICE


def test_settings_do_not_import_pipecat():
    import subprocess
    import sys

    code = "import sys, voice.settings, voice.brain_client; print('pipecat' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=Path(__file__).resolve().parents[1], check=True)
    assert out.stdout.strip() == "False"
