"""Fakes for the wake listener tests: a scripted voice detector, a scripted Whisper and audio.

Speech frames carry a mark (every sample is SPEECH_LEVEL); silence frames are zeros. The
ScriptedVAD says SPEAKING on marked audio and QUIET otherwise, with no delay of its own.
"""

from __future__ import annotations

import asyncio
import io
import wave
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from pathlib import Path

from pipecat.audio.vad.vad_analyzer import VADAnalyzer, VADState
from pipecat.frames.frames import (
    InputAudioRawFrame,
    InputTransportMessageFrame,
    OutputTransportMessageUrgentFrame,
    SystemFrame,
    TranscriptionFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.tests.utils import SleepFrame, run_test

from voice.ptt import Session
from voice.wake import whisper_prompt
from voice.wake_config import load_wake_settings

RATE = 16000
FRAME_SECS = 0.02
SPEECH_LEVEL = 1000
PROMPT = whisper_prompt("Thyx")
NO_DIR = Path("__no_wake_dir__")


def audio(seconds: float, speech: bool = False) -> list[InputAudioRawFrame]:
    """Frames of 20 ms, 16 kHz mono 16-bit."""
    samples = int(RATE * FRAME_SECS)
    value = SPEECH_LEVEL if speech else 0
    chunk = value.to_bytes(2, "little", signed=True) * samples
    count = round(seconds / FRAME_SECS)
    return [InputAudioRawFrame(audio=chunk, sample_rate=RATE, num_channels=1) for _ in range(count)]


def speech(seconds: float) -> list:
    return audio(seconds, speech=True)


def silence(seconds: float) -> list:
    return audio(seconds, speech=False)


def message(payload: dict) -> InputTransportMessageFrame:
    return InputTransportMessageFrame(message=payload)


def wait(seconds: float) -> SleepFrame:
    return SleepFrame(sleep=seconds)


class ScriptedVAD(VADAnalyzer):
    """SPEAKING while the audio carries the speech mark, QUIET otherwise."""

    def __init__(self):
        super().__init__(sample_rate=RATE)
        self.calls = 0
        self.sample_rates: list[int] = []

    def num_frames_required(self) -> int:
        return int(RATE * FRAME_SECS)

    def voice_confidence(self, buffer: bytes) -> float:
        return 1.0 if any(buffer) else 0.0

    def set_sample_rate(self, sample_rate: int):
        self.sample_rates.append(sample_rate)
        super().set_sample_rate(sample_rate)

    async def analyze_audio(self, buffer: bytes) -> VADState:
        self.calls += 1
        await asyncio.sleep(0)  # the real one runs in a thread
        return VADState.SPEAKING if any(buffer) else VADState.QUIET


def wav_seconds(wav: bytes) -> float:
    with wave.open(io.BytesIO(wav)) as reader:
        assert (reader.getframerate(), reader.getnchannels(), reader.getsampwidth()) == (RATE, 1, 2)
        return reader.getnframes() / reader.getframerate()


class FakeTranscriber:
    """Answers from a script, in order; an exception in the script is raised. Records each call."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.prompts: list[str | None] = []
        self.seconds: list[float] = []

    @property
    def calls(self) -> int:
        return len(self.prompts)

    async def __call__(self, wav: bytes, prompt: str | None) -> str:
        self.prompts.append(prompt)
        self.seconds.append(wav_seconds(wav))
        await asyncio.sleep(0)
        answer = self.answers.pop(0) if self.answers else ""
        if isinstance(answer, BaseException):
            raise answer
        return answer


def make_settings(data_dir: Path | None = None, **overrides):
    settings = load_wake_settings(data_dir or NO_DIR, "Thyx", env={})
    return replace(settings, **overrides)


def make_listener(stt, *, phase="idle", data_dir=None, vad=None, **overrides):
    from voice.wake_listener import WakeListener

    session = Session(phase=phase)
    return WakeListener(
        session,
        settings=make_settings(data_dir, **overrides),
        transcribe=stt,
        vad=vad or ScriptedVAD(),
        data_dir=data_dir,
    )


@dataclass
class CallFrame(SystemFrame):
    """Runs `action` (a coroutine function) between frames; it never reaches the listener."""

    action: Callable[[], Awaitable[None]] | None = None


class _Hook(FrameProcessor):
    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, CallFrame):
            await frame.action()
            return
        await self.push_frame(frame, direction)


def run_listener(frames, stt, *, phase="idle", data_dir=None, vad=None, listener=None, **overrides):
    listener = listener or make_listener(stt, phase=phase, data_dir=data_dir, vad=vad, **overrides)
    pipeline = Pipeline([_Hook(), listener])
    down, _ = asyncio.run(run_test(pipeline, frames_to_send=list(frames) + [wait(0.1)]))
    return down


def msgs(frames) -> list[dict]:
    return [f.message for f in frames if isinstance(f, OutputTransportMessageUrgentFrame)]


def states(frames) -> list[str]:
    return [m["state"] for m in msgs(frames) if m.get("type") == "state"]


def wake_states(frames) -> list[str]:
    return [m["state"] for m in msgs(frames) if m.get("type") == "wake"]


def notices(frames) -> list[str]:
    return [m["text"] for m in msgs(frames) if m.get("type") == "notice"]


def transcriptions(frames) -> list[str]:
    return [f.text for f in frames if isinstance(f, TranscriptionFrame)]
