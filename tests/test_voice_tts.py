import asyncio
import wave
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import TTSSpeakFrame
from pipecat.tests.utils import SleepFrame, run_test

from voice import tts
from voice.tts import (
    DEFAULT_VOICE,
    create_tts,
    ensure_voice,
    synthesize_wav,
    voice_ready,
    voices_dir,
)


class FakePiper:
    """Stands in for piper.PiperVoice: no model, no network."""

    spoken: list[str] = []
    configs: list = []
    sample_rate = 22050

    def __init__(self):
        self.config = SimpleNamespace(sample_rate=self.sample_rate)

    @classmethod
    def load(cls, model_path, config_path=None, use_cuda=False):
        return cls()

    def synthesize(self, text, syn_config=None):
        FakePiper.spoken.append(text)
        FakePiper.configs.append(syn_config)
        # two chunks of 0.1 s of a quiet tone-like pattern (non-zero samples)
        samples = (b"\x10\x20" * (self.sample_rate // 10))
        for _ in range(2):
            yield SimpleNamespace(audio_int16_bytes=samples)


def make_voice_files(data_dir, voice=DEFAULT_VOICE):
    folder = voices_dir(data_dir)
    folder.mkdir(parents=True)
    (folder / f"{voice}.onnx").write_bytes(b"fake")
    (folder / f"{voice}.onnx.json").write_text("{}")


@pytest.fixture
def fake_piper(tmp_path, monkeypatch):
    FakePiper.spoken = []
    FakePiper.configs = []
    monkeypatch.setattr("pipecat.services.piper.tts.PiperVoice", FakePiper)
    monkeypatch.setattr("voice.tts.PiperVoice", FakePiper, raising=False)
    make_voice_files(tmp_path)
    return FakePiper


def speak(service, text):
    async def go():
        down, _ = await run_test(
            service, frames_to_send=[TTSSpeakFrame(text), SleepFrame(0.5)]
        )
        return down

    return asyncio.run(go())


def test_missing_voice_explains_what_to_run(tmp_path):
    with pytest.raises(RuntimeError, match="voice.tts"):
        create_tts(tmp_path)


def test_create_tts_never_downloads(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("download attempted")

    monkeypatch.setattr("piper_tts.download_voices.download_voice", boom)
    monkeypatch.setattr("pipecat.services.piper.tts.download_voice", boom)
    with pytest.raises(RuntimeError):
        create_tts(tmp_path)


def test_speak_frame_becomes_audio(tmp_path, fake_piper):
    frames = speak(create_tts(tmp_path), "Olá, tudo bem?")
    kinds = [type(f).__name__ for f in frames]
    assert "TTSStartedFrame" in kinds
    assert "TTSAudioRawFrame" in kinds
    assert "TTSStoppedFrame" in kinds


def test_text_is_cleaned_before_synthesis(tmp_path, fake_piper):
    speak(create_tts(tmp_path), "**Fonte** de 5 V")
    assert fake_piper.spoken == ["Fonte de 5 volts"]


def test_nothing_left_to_say_makes_no_audio(tmp_path, fake_piper):
    frames = speak(create_tts(tmp_path), "😀")
    assert fake_piper.spoken == []
    assert "TTSAudioRawFrame" not in [type(f).__name__ for f in frames]


def test_length_scale_reaches_piper(tmp_path, fake_piper):
    speak(create_tts(tmp_path, length_scale=1.2), "Olá")
    assert fake_piper.configs[0].length_scale == 1.2


def test_voices_live_outside_the_project(tmp_path):
    assert voices_dir(tmp_path) == tmp_path / "models" / "piper"


def test_voice_ready(tmp_path):
    assert not voice_ready(tmp_path)
    make_voice_files(tmp_path)
    assert voice_ready(tmp_path)
    assert not voice_ready(tmp_path, "pt_BR-outra-medium")


def test_ensure_voice_skips_download_when_present(tmp_path, monkeypatch):
    make_voice_files(tmp_path)

    def boom(*a, **k):
        raise AssertionError("download attempted")

    monkeypatch.setattr("piper_tts.download_voices.download_voice", boom)
    assert ensure_voice(tmp_path) == voices_dir(tmp_path) / f"{DEFAULT_VOICE}.onnx"


def test_ensure_voice_downloads_when_missing(tmp_path, monkeypatch):
    calls = []

    def fake_download(voice, download_dir, **kwargs):
        calls.append((voice, download_dir))
        (download_dir / f"{voice}.onnx").write_bytes(b"x")
        (download_dir / f"{voice}.onnx.json").write_text("{}")

    monkeypatch.setattr("piper_tts.download_voices.download_voice", fake_download)
    path = ensure_voice(tmp_path)
    assert calls == [(DEFAULT_VOICE, voices_dir(tmp_path))]
    assert path.exists() and voice_ready(tmp_path)


def test_ensure_voice_offline_gives_portuguese_error(tmp_path, monkeypatch):
    def offline(*a, **k):
        raise OSError("getaddrinfo failed")

    monkeypatch.setattr("piper_tts.download_voices.download_voice", offline)
    with pytest.raises(RuntimeError, match="internet"):
        ensure_voice(tmp_path)


def test_synthesize_wav_writes_audio(tmp_path, fake_piper):
    out = tmp_path / "tmp" / "x.wav"
    seconds = synthesize_wav("**Oi** 5 V", tmp_path, out)
    assert seconds >= 0
    assert fake_piper.spoken == ["Oi 5 volts"]
    with wave.open(str(out)) as w:
        assert w.getnchannels() == 1
        assert w.getframerate() == 22050
        assert w.getnframes() == 2 * 2205
        assert any(w.readframes(100))


def test_main_prints_summary(tmp_path, fake_piper, monkeypatch, capsys):
    monkeypatch.setenv("ASSISTENTE_DATA_DIR", str(tmp_path))
    assert tts.main(["Olá, mundo."]) == 0
    out = capsys.readouterr().out
    assert "primeiro áudio" in out and ".wav" in out
    assert list((tmp_path / "tmp").glob("*.wav"))
