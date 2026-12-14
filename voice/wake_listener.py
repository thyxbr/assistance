"""Wake by name: listens locally for "Thyx, ..." and hands only that question to the brain.

Pipeline position: transport.input() -> PushToTalkGate -> WakeListener -> WhisperServerSTT -> ...

A voice detector (Silero, on the processor) cuts the microphone audio into segments of
speech. Each segment starts pre_roll_secs before the detector confirms speech, because the
detector confirms about half a second late and the name lasts about 0.4 s. The head of each
segment (until it ends, or head_secs of speech) is transcribed with the name as a hint; if it
starts with the name, the same audio is transcribed again without the hint and must agree.
Speech that does not start with the name is dropped: nothing is sent, shown or logged.

Time is counted in audio (samples received), not by the wall clock, except for the pause
after Whisper fails. Every frame is forwarded unchanged; this processor never emits VAD
frames. A question goes downstream as set_phase("thinking") + TranscriptionFrame.
"""

from __future__ import annotations

import asyncio
import io
import os
import wave
from collections.abc import Awaitable, Callable
from datetime import datetime
from dataclasses import dataclass, field, replace
from pathlib import Path

from loguru import logger
from pipecat.audio.vad.vad_analyzer import VADAnalyzer, VADParams, VADState
from pipecat.frames.frames import (
    CancelFrame,
    EndFrame,
    Frame,
    InputAudioRawFrame,
    InputTransportMessageFrame,
    StartFrame,
    TranscriptionFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.utils.time import time_now_iso8601

from voice.ptt import Session, SessionProcessor
from voice.stt import clean_transcript
from voice.wake import decide, is_end_phrase, match_wake, strip_name
from voice.wake_config import OFF_VALUES, WakeSettings, learn_variants, save_calibration, save_enabled

Transcribe = Callable[[bytes, "str | None"], Awaitable[str]]

RATE = 16000
SAMPLE_BYTES = 2
WHISPER_DOWN_NOTICE = "O Whisper não respondeu. O nome fica desligado por um minuto; use a barra de espaço."

CALIBRATION_SAMPLE_MAX_SECS = 3.0
CALIBRATION_STEP_TIMEOUT_SECS = 15.0
CALIBRATION_GOOD = 4
CAL_MUTED = "Desligue o Mudo para calibrar o nome."
CAL_BUSY = "Espere eu terminar de responder e tente de novo."
CAL_WHISPER_DOWN = "O Whisper não está respondendo agora. Tente calibrar daqui a um minuto."
CAL_NOTHING_HEARD = "Não ouvi nada. Tente de novo."
CAL_WHISPER_FAILED = "O Whisper não respondeu. Tente de novo daqui a pouco."
CAL_HARD = " Tente falar um pouco mais devagar, ou use a barra de espaço."


@dataclass
class _Calibration:
    step: int = 1
    samples: list = field(default_factory=list)  # (prompted, unprompted)
    quiet: int = 0  # samples since the step started, without speech
    segment: "_Segment | None" = None
    too_long: bool = False  # the sample passed 3 s: wait for it to end and repeat the step
    pending: list = field(default_factory=list)  # recorded samples waiting for Whisper
    busy: bool = False  # a worker is transcribing the pending samples

# Internal modes. The public `state` folds them into off/waiting/hearing/awake/calibrating.
WAITING = "waiting"      # no speech: only the pre-roll buffer and the detector run
HEARING = "hearing"      # a segment is open; its head is not checked yet
CHECKING = "checking"    # the head is being transcribed
DROPPING = "dropping"    # not the name: wait for the segment to end, without transcribing
AWAKE = "awake"          # the name alone, or a conversation: waiting for the next question to start
QUESTION = "question"    # the question segment is being recorded
ANSWERING = "answering"  # the question is being transcribed


def pcm_to_wav(pcm: bytes, rate: int = RATE) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(SAMPLE_BYTES)
        wav.setframerate(rate)
        wav.writeframes(pcm)
    return buffer.getvalue()


def _samples(seconds: float) -> int:
    return int(round(seconds * RATE))


@dataclass
class _Segment:
    audio: bytearray
    open: bool = True
    speech: int = 0  # samples since the detector confirmed speech
    extra: dict = field(default_factory=dict)

    def add(self, pcm: bytes) -> None:
        self.audio += pcm
        self.speech += len(pcm) // SAMPLE_BYTES


class WakeListener(SessionProcessor):
    RETRY_SECS = 60.0
    MAX_FAILURES = 3

    def __init__(
        self,
        session: Session,
        *,
        settings: WakeSettings,
        transcribe: Transcribe,
        vad: VADAnalyzer,
        data_dir: Path | None = None,
        **kwargs,
    ):
        super().__init__(session, **kwargs)
        self._settings = settings
        self._transcribe = transcribe
        self._vad = vad
        self._data_dir = Path(data_dir) if data_dir is not None else None
        self._muted = False
        self._whisper_down = False
        self._failures = 0
        self._mode = WAITING
        self._ring = bytearray()
        self._segment: _Segment | None = None
        self._follower: _Segment | None = None  # speech that started while the head was checked
        self._awake_samples = 0
        self._window_secs = 0.0  # how long AWAKE waits for speech
        self._conversing = False  # a question came by name: keep listening without it after the answer
        self._generation = 0
        self._owns_phase = False  # the "listening" phase was set by this listener
        self._key_open = False  # push-to-talk segment open
        self._resume_samples = 0
        self._vad_speaking = False
        self._suspended = False
        self._tasks: set[asyncio.Task] = set()
        self._retry_task: asyncio.Task | None = None
        self._last_wake: dict | None = None
        self._warned_rate = False
        self._cal: _Calibration | None = None

    # -- public -----------------------------------------------------------------------

    @property
    def settings(self) -> WakeSettings:
        return self._settings

    @property
    def muted(self) -> bool:
        return self._muted

    @property
    def state(self) -> str:
        if self._cal is not None:
            return "calibrating"
        if self._is_off():
            return "off"
        if self._mode in (AWAKE, QUESTION, ANSWERING):
            return "awake"
        if self._mode in (HEARING, CHECKING):
            return "hearing"
        return "waiting"

    async def announce(self) -> None:
        """Send the current wake message (after the hello)."""
        await self._publish(force=True)

    # -- frames -------------------------------------------------------------------------

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, StartFrame):
            self._prepare_vad()
        elif isinstance(frame, (EndFrame, CancelFrame)):
            await self._cancel_tasks()
        await self.push_frame(frame, direction)
        if direction != FrameDirection.DOWNSTREAM:
            return
        if isinstance(frame, InputAudioRawFrame):
            await self._on_audio(frame)
        elif isinstance(frame, InputTransportMessageFrame) and isinstance(frame.message, dict):
            await self._on_message(frame.message)
        elif isinstance(frame, VADUserStartedSpeakingFrame):
            await self._on_key(True)
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            await self._on_key(False)

    def _prepare_vad(self) -> None:
        s = self._settings
        self._vad.set_sample_rate(RATE)
        self._vad.set_params(VADParams(
            confidence=s.vad_confidence,
            start_secs=s.vad_start_secs,
            stop_secs=s.vad_stop_secs,
            min_volume=s.vad_min_volume,
        ))

    # -- messages from the screen -------------------------------------------------------

    async def _on_message(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "mute" and isinstance(message.get("muted"), bool):
            await self._set_muted(message["muted"])
        elif kind == "wake" and isinstance(message.get("enabled"), bool):
            await self._set_enabled(message["enabled"])
        elif kind == "calibrate" and message.get("action") == "start":
            await self._calibration_start()
        elif kind == "calibrate" and message.get("action") == "cancel":
            await self._calibration_end("cancelled")

    async def _set_muted(self, muted: bool) -> None:
        self._muted = muted
        if muted:
            self._conversing = False
            await self._calibration_end("cancelled")
            await self._drop_everything(release_phase=True)
        await self._publish()

    async def _set_enabled(self, enabled: bool) -> None:
        if self._data_dir is not None:
            try:
                save_enabled(self._data_dir, enabled)
            except OSError as e:
                logger.warning(f"Could not save wake.json: {e!r}")
        forced_off = (os.environ.get("ASSISTENTE_WAKE") or "").strip().lower() in OFF_VALUES
        self._settings = replace(self._settings, enabled=enabled and not forced_off)
        if not self._settings.enabled:
            self._conversing = False
            await self._drop_everything(release_phase=True)
        await self._publish()

    async def _on_key(self, down: bool) -> None:
        """Push-to-talk wins: whatever the listener was doing is dropped."""
        self._key_open = down
        if down:
            self._conversing = False
            await self._calibration_end("cancelled")
            self._owns_phase = False  # the gate owns "listening" now
            await self._drop_everything(release_phase=False)
            await self._publish()
        else:
            self._resume_samples = _samples(self._settings.resume_delay_secs)

    # -- audio --------------------------------------------------------------------------

    def _is_off(self) -> bool:
        return not self._settings.enabled or self._muted or self._whisper_down

    def _may_listen(self) -> bool:
        if self._is_off() or self._key_open:
            return False
        if self.session.phase == "idle":
            return True
        return self._owns_phase and self.session.phase == "listening"

    async def _on_audio(self, frame: InputAudioRawFrame) -> None:
        if frame.sample_rate != RATE or frame.num_channels != 1:
            if not self._warned_rate:
                self._warned_rate = True
                logger.warning(f"Wake listener needs 16 kHz mono audio, got {frame.sample_rate} Hz")
            return
        pcm = frame.audio
        count = len(pcm) // SAMPLE_BYTES
        if self._cal is not None:
            await self._calibration_audio(pcm, count)
            return
        if not self._may_listen():
            if not self._suspended:
                self._suspended = True
                await self._drop_everything(release_phase=False)
                await self._publish()
            self._resume_samples = _samples(self._settings.resume_delay_secs)
            return
        self._suspended = False
        self._add_to_ring(pcm)
        state = await self._vad.analyze_audio(pcm)
        if self._resume_samples > 0:
            # Right after a reply: no segment opens yet, but the audio fills the pre-roll and the
            # detector keeps track, so a name said in this short gap still reaches the check.
            self._resume_samples -= count
            return
        if not self._may_listen():  # something changed while the detector ran
            return
        if self._conversing and self._mode == WAITING:
            await self._open_window(self._settings.conversation_secs)
        speaking = state in (VADState.SPEAKING, VADState.STOPPING)
        started = speaking and not self._vad_speaking
        ended = self._vad_speaking and not speaking
        self._vad_speaking = speaking
        await self._step(pcm, count, started, ended)

    def _add_to_ring(self, pcm: bytes) -> None:
        self._ring += pcm
        limit = _samples(self._settings.pre_roll_secs) * SAMPLE_BYTES
        if len(self._ring) > limit:
            del self._ring[: len(self._ring) - limit]

    def _open_segment(self) -> _Segment:
        # The ring already holds this frame: the segment starts pre_roll_secs before now.
        return _Segment(audio=bytearray(self._ring))

    async def _step(self, pcm: bytes, count: int, started: bool, ended: bool) -> None:
        s = self._settings
        mode = self._mode
        if mode == WAITING:
            if started:
                self._segment = self._open_segment()
                self._mode = HEARING
                await self._publish()
        elif mode == HEARING:
            segment = self._segment
            segment.add(pcm)
            if ended:
                segment.open = False
                self._start_check(whole=True)
            elif segment.speech >= _samples(s.head_secs):
                self._start_check(whole=False)
            await self._publish()
        elif mode == CHECKING:
            segment = self._segment
            if segment.open:
                segment.add(pcm)
                if ended or segment.speech >= _samples(s.max_question_secs):
                    segment.open = False
            elif self._follower is None:
                if started:
                    self._follower = self._open_segment()
            elif self._follower.open:
                self._follower.add(pcm)
                if ended or self._follower.speech >= _samples(s.max_question_secs):
                    self._follower.open = False
        elif mode == DROPPING:
            if ended:
                self._mode = WAITING
                self._segment = None
                await self._publish()
        elif mode == AWAKE:
            self._awake_samples += count
            if started:
                self._segment = self._open_segment()
                self._mode = QUESTION
            elif self._awake_samples >= _samples(self._window_secs):
                self._mode = WAITING
                self._conversing = False
                await self._release_phase()
                await self._publish()
        elif mode == QUESTION:
            segment = self._segment
            segment.add(pcm)
            if ended or segment.speech >= _samples(s.max_question_secs):
                segment.open = False
                self._start_answer()

    # -- transcription ------------------------------------------------------------------

    def _spawn(self, coroutine, name: str) -> None:
        task = self.create_task(coroutine, name=name)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _start_check(self, *, whole: bool) -> None:
        self._mode = CHECKING
        head = bytes(self._segment.audio)
        self._spawn(self._check(head, whole, self._generation), "wake_check")

    def _start_answer(self) -> None:
        self._mode = ANSWERING
        audio = bytes(self._segment.audio)
        self._spawn(self._answer(audio, self._generation), "wake_answer")

    async def _call_whisper(self, wav: bytes, prompt: str | None) -> str | None:
        """The cleaned transcript, or None when Whisper failed."""
        try:
            raw = await self._transcribe(wav, prompt)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - any failure counts the same
            logger.warning(f"Wake listener: transcription failed: {type(e).__name__}")
            await self._failed()
            return None
        self._failures = 0
        return clean_transcript(raw)

    async def _check(self, head: bytes, whole: bool, generation: int) -> None:
        s = self._settings
        wav = pcm_to_wav(head)
        prompted = await self._call_whisper(wav, s.prompt)
        if generation != self._generation:
            return
        match = match_wake(prompted or "", s.variants)
        if match.matched and s.confirm:
            unprompted = await self._call_whisper(wav, None)
            if generation != self._generation:
                return
            match = decide(prompted or "", unprompted or "", s.variants)
        if self._mode != CHECKING:
            return
        if not match.matched:
            await self._not_the_name()
            return
        logger.info("Nome reconhecido")
        if whole and match.rest:
            await self._hand_over(match.rest)
        elif whole:
            await self._awake()
        else:
            await self._take_phase()
            self._mode = QUESTION
            if not self._segment.open:
                self._start_answer()
            await self._publish()

    async def _not_the_name(self) -> None:
        segment, follower = self._segment, self._follower
        self._follower = None
        if segment is not None and segment.open:
            self._mode = DROPPING
        else:
            self._mode = WAITING
            self._segment = None
            if follower is not None:  # speech that started during the check gets its own
                self._segment = follower
                self._mode = HEARING
                if not follower.open:
                    self._start_check(whole=True)
                elif follower.speech >= _samples(self._settings.head_secs):
                    self._start_check(whole=False)
        await self._publish()

    async def _awake(self) -> None:
        follower, self._follower = self._follower, None
        await self._take_phase()
        if follower is not None:  # the question already started
            self._segment = follower
            self._mode = QUESTION
            if not follower.open:
                self._start_answer()
        else:
            self._segment = None
            self._awake_samples = 0
            self._window_secs = self._settings.follow_up_secs
            self._mode = AWAKE
        await self._publish()

    async def _open_window(self, seconds: float) -> None:
        """After an answer: listen for the next question without the name, for a while."""
        await self._take_phase()
        self._segment = self._follower = None
        self._awake_samples = 0
        self._window_secs = seconds
        self._mode = AWAKE
        await self._publish()

    async def _answer(self, audio: bytes, generation: int) -> None:
        s = self._settings
        # In a conversation the name is not expected, and the hint would turn noise into "Oi, Thyx."
        text = await self._call_whisper(pcm_to_wav(audio), None if self._conversing else s.prompt)
        if generation != self._generation or self._mode != ANSWERING:
            return
        question = strip_name(text or "", s.variants)
        if self._conversing and not question.strip():
            # Noise or a cough: nothing to send; the window goes on where it was.
            self._segment = None
            self._mode = AWAKE
            await self._publish()
            return
        await self._hand_over(question)

    async def _hand_over(self, text: str) -> None:
        """Send the question, or end the conversation quietly when it only says goodbye."""
        if is_end_phrase(text):
            logger.info("Conversa encerrada")
            self._conversing = False
            self._generation += 1
            self._mode = WAITING
            self._segment = self._follower = None
            await self._release_phase()
            await self._publish()
            return
        await self._deliver(text)

    async def _deliver(self, text: str) -> None:
        """Hand the question to the bridge, as the push-to-talk path does."""
        self._generation += 1
        self._mode = WAITING
        self._segment = self._follower = None
        self._owns_phase = False
        self._conversing = self._settings.conversation_secs > 0
        await self.set_phase("thinking")
        await self.push_frame(TranscriptionFrame(text, "", time_now_iso8601()))
        await self._publish()

    async def _failed(self) -> None:
        self._failures += 1
        if self._failures < self.MAX_FAILURES or self._whisper_down:
            return
        self._whisper_down = True
        self._conversing = False
        await self._drop_everything(release_phase=True)
        await self.notice(WHISPER_DOWN_NOTICE, "warning")
        await self._publish()
        self._retry_task = self.create_task(self._retry_later(), name="wake_retry")

    async def _retry_later(self) -> None:
        await asyncio.sleep(self.RETRY_SECS)
        self._retry_task = None
        self._whisper_down = False
        self._failures = 0
        await self._publish()

    # -- calibration ----------------------------------------------------------------------
    # The user says only the name, calibration_samples times. Each sample is transcribed with
    # and without the prompt; spellings Whisper repeats are learned. Nothing reaches the brain.

    async def _calibration_send(self, status: str, step: int, **fields) -> None:
        message = {
            "type": "calibration",
            "status": status,
            "step": step,
            "total": self._settings.calibration_samples,
            "heard": None,
            "ok": None,
            "recognized_before": None,
            "recognized_after": None,
            "variants": None,
            "text": None,
        }
        message.update(fields)
        await self.send(message)

    async def _calibration_start(self) -> None:
        if self._cal is not None:
            return
        refusal = None
        if self._muted:
            refusal = CAL_MUTED
        elif self.session.phase != "idle" or self._key_open or self._mode in (AWAKE, QUESTION, ANSWERING):
            refusal = CAL_BUSY
        elif self._whisper_down:
            refusal = CAL_WHISPER_DOWN
        if refusal:
            await self._calibration_send("error", 0, text=refusal)
            return
        await self._drop_everything(release_phase=True)
        self._cal = _Calibration()
        await self._calibration_send("listening", 1)
        await self._publish()

    async def _calibration_end(self, status: str, text: str | None = None) -> None:
        cal, self._cal = self._cal, None
        if cal is None:
            return
        await self._calibration_send(status, cal.step, text=text)
        await self._drop_everything(release_phase=False)
        await self._publish()

    async def _calibration_audio(self, pcm: bytes, count: int) -> None:
        cal = self._cal
        if self.session.phase != "idle":
            return
        self._add_to_ring(pcm)
        state = await self._vad.analyze_audio(pcm)
        if self._cal is not cal:
            return
        speaking = state in (VADState.SPEAKING, VADState.STOPPING)
        started = speaking and not self._vad_speaking
        ended = self._vad_speaking and not speaking
        self._vad_speaking = speaking

        if cal.too_long:  # wait for the long speech to end, then ask for the same sample again
            if not speaking:
                cal.too_long = False
                cal.quiet = 0
                await self._calibration_send("listening", cal.step)
            return
        if cal.segment is None:
            if started:
                cal.segment = self._open_segment()
                return
            if not cal.busy and not cal.pending:
                cal.quiet += count
                if cal.quiet >= _samples(CALIBRATION_STEP_TIMEOUT_SECS):
                    await self._calibration_end("error", CAL_NOTHING_HEARD)
            return
        segment = cal.segment
        segment.add(pcm)
        if ended:
            cal.segment = None
            cal.quiet = 0
            self._ring.clear()
            cal.pending.append(bytes(segment.audio))
            if not cal.busy:
                cal.busy = True
                self._spawn(self._calibration_worker(cal), "wake_calibration")
        elif segment.speech > _samples(CALIBRATION_SAMPLE_MAX_SECS):
            cal.segment = None
            cal.too_long = True

    async def _calibration_whisper(self, wav: bytes, prompt: str | None) -> str | None:
        try:
            return clean_transcript(await self._transcribe(wav, prompt))
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            logger.warning(f"Wake calibration: transcription failed: {type(e).__name__}")
            return None

    async def _calibration_worker(self, cal: _Calibration) -> None:
        """Transcribes the recorded samples in order, while the audio keeps being recorded."""
        while self._cal is cal and cal.pending:
            await self._calibration_sample(cal, cal.pending.pop(0))
        cal.busy = False

    async def _calibration_sample(self, cal: _Calibration, audio: bytes) -> None:
        s = self._settings
        wav = pcm_to_wav(audio)
        prompted = await self._calibration_whisper(wav, s.prompt)
        unprompted = await self._calibration_whisper(wav, None) if prompted is not None else None
        if self._cal is not cal:
            return
        if prompted is None or unprompted is None:
            await self._calibration_end("error", CAL_WHISPER_FAILED)
            return
        cal.samples.append((prompted, unprompted))
        ok = decide(prompted, unprompted, s.variants).matched
        await self._calibration_send("heard", cal.step, heard=prompted, ok=ok)
        if len(cal.samples) >= s.calibration_samples:
            await self._calibration_finish(cal)
            return
        cal.step += 1
        cal.quiet = 0
        await self._calibration_send("listening", cal.step)
    async def _calibration_finish(self, cal: _Calibration) -> None:
        s = self._settings
        total = s.calibration_samples
        new = learn_variants(cal.samples, known=s.variants)
        learned = list(dict.fromkeys([*s.learned, *new]))
        variants = s.variants | frozenset(new)
        before = sum(decide(p, u, s.variants).matched for p, u in cal.samples)
        after = sum(decide(p, u, variants).matched for p, u in cal.samples)
        when = datetime.now().isoformat(timespec="seconds")
        samples = [{"prompted": p, "unprompted": u} for p, u in cal.samples]
        if self._data_dir is not None:
            try:
                save_calibration(self._data_dir, learned, samples, when)
            except OSError as e:
                logger.warning(f"Could not save wake.json: {e!r}")
        self._settings = replace(s, learned=tuple(learned), variants=variants, calibrated_at=when)
        text = f"Antes eu reconhecia {before} de {total}. Agora reconheço {after} de {total}."
        if after < CALIBRATION_GOOD:
            text += CAL_HARD
        self._cal = None
        await self._calibration_send(
            "done", total, recognized_before=before, recognized_after=after, variants=learned, text=text
        )
        await self._drop_everything(release_phase=False)
        await self._publish()

    # -- state --------------------------------------------------------------------------

    async def _take_phase(self) -> None:
        self._owns_phase = True
        await self.set_phase("listening")

    async def _release_phase(self) -> None:
        if self._owns_phase:
            self._owns_phase = False
            if self.session.phase == "listening":
                await self.set_phase("idle")

    async def _drop_everything(self, *, release_phase: bool) -> None:
        """Forget the audio and any decision in progress (results still on the way are ignored)."""
        self._generation += 1
        self._mode = WAITING
        self._segment = self._follower = None
        self._ring.clear()
        self._awake_samples = 0
        self._vad_speaking = False
        try:
            self._vad.set_params(self._vad.params)  # resets the detector's state machine
        except Exception:  # noqa: BLE001 - before the sample rate is known there is nothing to reset
            pass
        if release_phase:
            await self._release_phase()
        else:
            self._owns_phase = False

    def _wake_message(self) -> dict:
        state = self.state
        return {
            "type": "wake",
            "enabled": self._settings.enabled,
            "state": "hearing" if state == "awake" else state if state != "calibrating" else "off",
            "name": self._settings.name,
            "calibrated": self._settings.calibrated,
            "conversation": self._conversing and self._mode in (AWAKE, QUESTION, ANSWERING),
        }

    async def _publish(self, force: bool = False) -> None:
        message = self._wake_message()
        if force or message != self._last_wake:
            self._last_wake = message
            await self.send(message)

    async def _cancel_tasks(self) -> None:
        tasks = list(self._tasks)
        if self._retry_task is not None:
            tasks.append(self._retry_task)
            self._retry_task = None
        for task in tasks:
            if task is not asyncio.current_task() and not task.done():
                await self.cancel_task(task)
        self._tasks.clear()
