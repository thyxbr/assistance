import asyncio
import io
import json
import math
import struct
import threading
import wave
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from pipecat.frames.frames import (
    ErrorFrame,
    InputAudioRawFrame,
    TranscriptionFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.tests.utils import run_test

from voice.stt import WhisperServerSTT, clean_transcript, is_silence, transcribe_wav

RATE = 16000


class FakeServer:
    """A local HTTP server that records what /inference received and answers {"text": reply}."""

    def __init__(self):
        self.reply = " Teste.\n"
        self.status = 200
        self.calls = 0
        self.drop = 0  # close this many connections without an answer (whisper-server drops idle ones)
        self.last: dict = {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = self.rfile.read(int(self.headers["Content-Length"]))
                head = f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode()
                message = BytesParser(policy=HTTP).parsebytes(head + body)
                fields = {}
                for part in message.iter_parts():
                    name = part.get_param("name", header="content-disposition")
                    payload = part.get_payload(decode=True)
                    if name == "file":
                        with wave.open(io.BytesIO(payload)) as wav:
                            fields["wav_rate"] = wav.getframerate()
                            fields["wav_seconds"] = wav.getnframes() / wav.getframerate()
                        fields["filename"] = part.get_filename()
                    else:
                        fields[name] = payload.decode()
                outer.calls += 1
                outer.last = fields
                if outer.drop:
                    outer.drop -= 1
                    self.close_connection = True
                    return
                data = json.dumps({"text": outer.reply}).encode()
                self.send_response(outer.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self):
        self._httpd.shutdown()
        self._httpd.server_close()


@pytest.fixture
def fake_server():
    server = FakeServer()
    yield server
    server.close()


def speech_pcm(seconds: float, rate: int = RATE) -> bytes:
    """A 220 Hz tone, loud enough to count as speech."""
    n = int(seconds * rate)
    return struct.pack(f"<{n}h", *(int(8000 * math.sin(2 * math.pi * 220 * i / rate)) for i in range(n)))


def wav_bytes(pcm: bytes, rate: int = RATE) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(pcm)
    return buffer.getvalue()


def segment_frames(pcm: bytes, rate: int = RATE):
    chunk = rate // 50 * 2  # 20 ms
    audio = [
        InputAudioRawFrame(audio=pcm[i : i + chunk], sample_rate=rate, num_channels=1)
        for i in range(0, len(pcm), chunk)
    ]
    return [VADUserStartedSpeakingFrame(), *audio, VADUserStoppedSpeakingFrame()]


def run_segment_both_ways(stt, pcm: bytes, segments: int = 1):
    frames = []
    for _ in range(segments):
        frames += segment_frames(pcm)
    return asyncio.run(run_test(stt, frames_to_send=frames))


def run_segment(stt, pcm: bytes):
    down, _up = run_segment_both_ways(stt, pcm)
    return down


def texts(frames):
    return [f.text for f in frames if isinstance(f, TranscriptionFrame)]


def test_segment_becomes_transcription(fake_server):
    fake_server.reply = " Que dia é hoje?\n"
    frames = run_segment(WhisperServerSTT(base_url=fake_server.url), speech_pcm(seconds=1.0))
    assert texts(frames) == ["Que dia é hoje?"]
    assert fake_server.last["language"] == "pt" and fake_server.last["wav_rate"] == 16000
    assert fake_server.last["temperature"] in ("0", "0.0")
    assert fake_server.last["response_format"] == "json"
    assert fake_server.last["wav_seconds"] >= 1.0


def test_audio_at_48k_is_sent_at_16k(fake_server):
    fake_server.reply = "Oi."
    stt = WhisperServerSTT(base_url=fake_server.url, sample_rate=48000)
    pcm = speech_pcm(seconds=1.0, rate=48000)
    chunk = 48000 // 50 * 2
    frames = [VADUserStartedSpeakingFrame()]
    frames += [
        InputAudioRawFrame(audio=pcm[i : i + chunk], sample_rate=48000, num_channels=1)
        for i in range(0, len(pcm), chunk)
    ]
    frames.append(VADUserStoppedSpeakingFrame())
    down, _ = asyncio.run(run_test(stt, frames_to_send=frames))
    assert texts(down) == ["Oi."]
    assert fake_server.last["wav_rate"] == 16000


def test_two_segments_give_two_transcriptions(fake_server):
    fake_server.reply = "Sim."
    down, _ = run_segment_both_ways(
        WhisperServerSTT(base_url=fake_server.url), speech_pcm(seconds=0.5), segments=2
    )
    assert texts(down) == ["Sim.", "Sim."]
    assert fake_server.calls == 2


def test_prompt_is_sent(fake_server):
    run_segment(WhisperServerSTT(base_url=fake_server.url, prompt="Assistente"), speech_pcm(0.5))
    assert fake_server.last["prompt"] == "Assistente"


def test_silence_is_not_sent_and_yields_empty_text(fake_server):
    frames = run_segment(WhisperServerSTT(base_url=fake_server.url), bytes(32000))
    assert texts(frames) == [""] and fake_server.calls == 0


def test_segment_without_audio_yields_empty_text(fake_server):
    frames = [VADUserStartedSpeakingFrame(), VADUserStoppedSpeakingFrame()]
    down, _ = asyncio.run(run_test(WhisperServerSTT(base_url=fake_server.url), frames_to_send=frames))
    assert texts(down) == [""] and fake_server.calls == 0


def test_hallucination_from_server_yields_empty_text(fake_server):
    fake_server.reply = " Legendas pela comunidade Amara.org"
    frames = run_segment(WhisperServerSTT(base_url=fake_server.url), speech_pcm(seconds=1.0))
    assert texts(frames) == [""]


@pytest.mark.parametrize(
    "heard",
    [
        "Legendas pela comunidade Amara.org",
        "[Música]",
        " (risos) ",
        "Obrigado por assistir!",
        "Inscreva-se no canal!",
        "...",
        "♪ ♪",
        "[BLANK_AUDIO]",
        "Legendas pela comunidade Amara.org. Obrigado por assistir.",
    ],
)
def test_invented_phrases_are_dropped(heard):
    assert clean_transcript(heard) == ""


def test_real_sentences_survive():
    assert clean_transcript("  Obrigado, pode fechar.  ") == "Obrigado, pode fechar."
    assert clean_transcript("Sim.") == "Sim."
    assert clean_transcript("Obrigado.") == "Obrigado."
    assert clean_transcript("Que horas são? [Música]") == "Que horas são?"
    assert clean_transcript("Que horas são? Legendas pela comunidade Amara.org") == "Que horas são?"
    assert clean_transcript(" Abre o   projeto\n casa. ") == "Abre o projeto casa."


def test_is_silence():
    assert is_silence(bytes(32000))
    assert is_silence(b"")
    assert not is_silence(speech_pcm(0.5))
    quiet_noise = struct.pack("<4h", 30, -30, 20, -20) * 4000
    assert is_silence(quiet_noise)
    # Half a second of speech inside two seconds of silence is still speech.
    assert not is_silence(bytes(32000) + speech_pcm(0.5) + bytes(32000))


def test_transcribe_wav_returns_text(fake_server):
    fake_server.reply = " Bom dia.\n"
    text = asyncio.run(transcribe_wav(fake_server.url, wav_bytes(speech_pcm(0.5))))
    assert text == "Bom dia."
    assert fake_server.last["language"] == "pt"


def test_transcribe_wav_raises_on_http_error(fake_server):
    fake_server.status = 500
    with pytest.raises(Exception):
        asyncio.run(transcribe_wav(fake_server.url, wav_bytes(speech_pcm(0.5))))


def test_server_down_gives_error_and_empty_text():
    down, up = run_segment_both_ways(
        WhisperServerSTT(base_url="http://127.0.0.1:9", timeout=1), speech_pcm(seconds=1.0)
    )
    assert any(isinstance(f, ErrorFrame) for f in up)  # o erro sobe pela pipeline
    assert texts(down) == [""]


def test_settings_are_complete():
    from pipecat.utils.types import NOT_GIVEN

    settings = WhisperServerSTT()._settings
    assert settings.model is not NOT_GIVEN and settings.language is not NOT_GIVEN


def test_transcribe_wav_tries_again_once_when_the_connection_drops(fake_server):
    fake_server.reply = "Oi."
    fake_server.drop = 1
    assert asyncio.run(transcribe_wav(fake_server.url, wav_bytes(speech_pcm(0.5)))) == "Oi."
    assert fake_server.calls == 2


def test_transcribe_wav_gives_up_after_the_second_drop(fake_server):
    fake_server.drop = 2
    with pytest.raises(Exception):
        asyncio.run(transcribe_wav(fake_server.url, wav_bytes(speech_pcm(0.5))))
    assert fake_server.calls == 2


def test_push_to_talk_also_survives_a_dropped_connection(fake_server):
    fake_server.reply = "Que horas são?"
    fake_server.drop = 1
    frames = run_segment(WhisperServerSTT(base_url=fake_server.url), speech_pcm(seconds=0.5))
    assert texts(frames) == ["Que horas são?"]


def test_whisper_transcriber_keeps_one_session_and_survives_a_drop(fake_server):
    from voice.stt import WhisperTranscriber

    async def scenario():
        transcribe = WhisperTranscriber(fake_server.url)
        fake_server.reply = "Thyx."
        first = await transcribe(wav_bytes(speech_pcm(0.3)), "dica")
        prompt = fake_server.last.get("prompt")
        fake_server.drop = 1
        second = await transcribe(wav_bytes(speech_pcm(0.3)), None)
        no_prompt = "prompt" not in fake_server.last
        await transcribe.close()
        return first, prompt, second, no_prompt

    assert asyncio.run(scenario()) == ("Thyx.", "dica", "Thyx.", True)
