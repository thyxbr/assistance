"""Speech to text through the local whisper-server, as a Pipecat service.

A segment starts at VADUserStartedSpeakingFrame and ends at VADUserStoppedSpeakingFrame
(the push-to-talk gate sends them; this service has no voice detector of its own). For
every segment the service pushes exactly one TranscriptionFrame, with empty text when
nothing was understood, so whoever waits for it can always move on.
"""

from __future__ import annotations

import io
import re
import wave
from collections.abc import AsyncGenerator

import aiohttp
import numpy as np
from loguru import logger
from pipecat.frames.frames import (
    ErrorFrame,
    Frame,
    TranscriptionFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.services.settings import STTSettings
from pipecat.services.stt_service import SegmentedSTTService
from pipecat.utils.time import time_now_iso8601

WHISPER_RATE = 16000
MODEL_NAME = "ggml-large-v3-turbo"
SILENCE_THRESHOLD = 200.0  # RMS of the loudest 30 ms window, in 16-bit sample units
CONNECTION_RETRIES = 1  # whisper-server drops idle keep-alive connections

_TAGS = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|[♪♫]+")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
# Phrases Whisper invents on silence or noise in Portuguese videos (subtitle credits,
# YouTube endings). Matched per sentence, so a real question before them survives.
_HALLUCINATIONS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\blegendas?\b.*\bcomunidade\b",
        r"\bamara\s*\.?\s*org\b",
        r"^legendas? (por|pela|de)\b",
        r"^tradução e legendas?\b",
        r"^subtitles? by\b",
        r"^obrigad[oa]s? (por|pela) (assistir|ver|ter assistido|sua atenção|atenção)\b",
        r"^(inscreva-se|se inscreva|inscrevam-se)\b",
        r"^(deixe|deixa|deixem) (seu|o) like\b",
        r"^ative o sininho\b",
        r"^até o próximo vídeo\b",
    )
]


def clean_transcript(text: str) -> str:
    """Drop non-speech tags and invented phrases; return "" when no speech is left."""
    text = _TAGS.sub(" ", text or "")
    text = " ".join(text.split())
    kept = []
    for sentence in _SENTENCE_END.split(text):
        sentence = sentence.strip()
        if not re.search(r"\w", sentence):
            continue
        if any(pattern.search(sentence) for pattern in _HALLUCINATIONS):
            continue
        kept.append(sentence)
    return " ".join(kept)


def is_silence(pcm: bytes, threshold: float = SILENCE_THRESHOLD) -> bool:
    """True when no 30 ms window of the 16-bit mono PCM is louder than the threshold (RMS)."""
    samples = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float64)
    if samples.size == 0:
        return True
    window = 480
    usable = samples.size // window * window
    if usable == 0:
        loudest = float(np.sqrt(np.mean(samples**2)))
    else:
        frames = samples[:usable].reshape(-1, window)
        loudest = float(np.sqrt(np.mean(frames**2, axis=1)).max())
    return loudest < threshold


def wav_to_pcm(wav: bytes) -> bytes:
    with wave.open(io.BytesIO(wav)) as reader:
        return reader.readframes(reader.getnframes())


async def transcribe_wav(
    base_url: str,
    wav: bytes,
    *,
    language: str = "pt",
    prompt: str | None = None,
    timeout: float = 30.0,
    session: aiohttp.ClientSession | None = None,
) -> str:
    """Send a WAV file to whisper-server's /inference and return the text (stripped, not cleaned).

    whisper-server closes idle keep-alive connections after a few seconds, so the next call on a
    reused connection can fail (seen as WinError 10053). A dropped connection is tried once more.
    """

    def make_form() -> aiohttp.FormData:  # a FormData can be sent only once
        form = aiohttp.FormData()
        form.add_field("file", wav, filename="audio.wav", content_type="audio/wav")
        form.add_field("language", language)
        form.add_field("temperature", "0.0")
        form.add_field("response_format", "json")
        if prompt:
            form.add_field("prompt", prompt)
        return form

    own_session = session is None
    if own_session:
        session = aiohttp.ClientSession(trust_env=False)
    try:
        for attempt in range(1 + CONNECTION_RETRIES):
            try:
                async with session.post(
                    base_url.rstrip("/") + "/inference",
                    data=make_form(),
                    timeout=aiohttp.ClientTimeout(total=timeout),
                ) as response:
                    if response.status != 200:
                        body = (await response.text())[:200]
                        raise RuntimeError(f"o whisper-server respondeu {response.status}: {body}")
                    payload = await response.json(content_type=None)
                break
            except (aiohttp.ClientOSError, aiohttp.ServerDisconnectedError):
                if attempt >= CONNECTION_RETRIES:
                    raise
                logger.debug("whisper-server dropped the connection; trying again")
    finally:
        if own_session:
            await session.close()
    if not isinstance(payload, dict) or "error" in payload:
        raise RuntimeError(f"o whisper-server devolveu um erro: {payload}")
    return str(payload.get("text") or "").strip()


class WhisperServerSTT(SegmentedSTTService):
    """Transcribes each push-to-talk segment with the local whisper-server."""

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:8767",
        language: str = "pt",
        prompt: str | None = None,
        timeout: float = 30.0,
        **kwargs,
    ):
        # The language goes in each request, so pipecat's own language field stays unused.
        kwargs.setdefault("settings", STTSettings(model=MODEL_NAME, language=None))
        super().__init__(**kwargs)
        self._base_url = base_url
        self._language = language
        self._prompt = prompt
        self._timeout = timeout
        self._session: aiohttp.ClientSession | None = None

    @property
    def segment_sample_rate(self) -> int:
        return WHISPER_RATE

    @property
    def wants_wav_segments(self) -> bool:
        return True

    def can_generate_metrics(self) -> bool:
        return True

    async def _handle_user_stopped_speaking(self, frame: VADUserStoppedSpeakingFrame):
        # The base class skips a segment that has no audio (or arrives when the service
        # is unusable) without a transcription. We promise one per segment, so push an
        # empty one in those cases.
        count_before = self._segment_count
        usable = self.is_usable
        await super()._handle_user_stopped_speaking(frame)
        if self._segment_count < count_before or not usable:
            await self.push_frame(TranscriptionFrame("", self._user_id, time_now_iso8601()))

    async def run_stt(self, audio: bytes) -> AsyncGenerator[Frame | None, None]:
        text = ""
        try:
            if is_silence(wav_to_pcm(audio)):
                logger.debug(f"{self}: silent segment, not sent to whisper-server")
            else:
                if self._session is None or self._session.closed:
                    self._session = aiohttp.ClientSession(trust_env=False)
                await self.start_processing_metrics()
                heard = await transcribe_wav(
                    self._base_url,
                    audio,
                    language=self._language,
                    prompt=self._prompt,
                    timeout=self._timeout,
                    session=self._session,
                )
                await self.stop_processing_metrics()
                text = clean_transcript(heard)
                if heard and not text:
                    logger.debug(f"{self}: dropped as non-speech: [{heard}]")
        except Exception as e:  # noqa: BLE001 - any failure must still end the segment
            await self.stop_processing_metrics()
            logger.warning(f"{self}: transcription failed: {e!r}")
            yield ErrorFrame(error=f"Não consegui transcrever o áudio: {e or type(e).__name__}")
        yield TranscriptionFrame(text, self._user_id, time_now_iso8601())

    async def _close_session(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def stop(self, frame):
        await super().stop(frame)
        await self._close_session()

    async def cancel(self, frame):
        await super().cancel(frame)
        await self._close_session()

    async def cleanup(self):
        await super().cleanup()
        await self._close_session()


class WhisperTranscriber:
    """The wake listener's transcribe: (WAV, prompt) -> raw text, on its own HTTP session.

    Raises when whisper-server fails (the listener counts failures). The session is created
    on first use, inside the running event loop.
    """

    def __init__(self, base_url: str, *, language: str = "pt", timeout: float = 15.0):
        self._base_url = base_url
        self._language = language
        self._timeout = timeout
        self._session: aiohttp.ClientSession | None = None

    async def __call__(self, wav: bytes, prompt: str | None) -> str:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(trust_env=False)
        return await transcribe_wav(
            self._base_url, wav, language=self._language, prompt=prompt, timeout=self._timeout, session=self._session
        )

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None
