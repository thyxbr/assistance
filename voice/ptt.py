"""Push-to-talk: turns the screen's key messages into the start and end of a speech segment.

The screen sends {"type": "ptt", "state": "down" | "up"} on the data channel. While the
screen is muted ({"type": "mute", "muted": true}) the key does nothing. A key held for
at least min_hold_secs opens a segment (VADUserStartedSpeakingFrame); releasing it closes the
segment release_tail_secs later (VADUserStoppedSpeakingFrame), so the end of the sentence is
not cut. The speech-to-text service keeps 1 s of audio from before the segment opened, so the
short wait at the start loses nothing.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from pipecat.frames.frames import (
    CancelFrame,
    EndFrame,
    Frame,
    InputTransportMessageFrame,
    OutputTransportMessageUrgentFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

PHASES = ("idle", "listening", "thinking", "speaking")
THINKING_NOTICE = "Um instante, ainda estou pensando."


@dataclass
class Session:
    """State shared by the gate and the bridge during one connection of the screen."""

    phase: str = "idle"
    conversation_id: int | None = None
    project: str | None = None
    muted: bool = False  # the screen's Mudo: no key, no wake name, no spoken notices


class SessionProcessor(FrameProcessor):
    """A processor that talks to the screen: messages go downstream to transport.output()."""

    def __init__(self, session: Session, **kwargs):
        super().__init__(**kwargs)
        self.session = session

    async def send(self, message: dict) -> None:
        await self.push_frame(OutputTransportMessageUrgentFrame(message=message))

    async def set_phase(self, phase: str) -> None:
        if phase not in PHASES:
            raise ValueError(f"Unknown phase: {phase}")
        if self.session.phase != phase:
            self.session.phase = phase
            await self.send({"type": "state", "state": phase})

    async def notice(self, text: str, level: str = "info") -> None:
        await self.send({"type": "notice", "level": level, "text": text})


class PushToTalkGate(SessionProcessor):
    def __init__(
        self,
        session: Session,
        *,
        min_hold_secs: float = 0.25,
        release_tail_secs: float = 0.35,
        max_hold_secs: float = 60.0,
        **kwargs,
    ):
        super().__init__(session, **kwargs)
        self._min_hold = min_hold_secs
        self._tail = release_tail_secs
        self._max_hold = max_hold_secs
        self._held = False  # the key is down
        self._open = False  # a segment is open (VADUserStartedSpeakingFrame sent)
        self._hold_task: asyncio.Task | None = None
        self._tail_task: asyncio.Task | None = None
        self._max_task: asyncio.Task | None = None

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputTransportMessageFrame) and isinstance(frame.message, dict):
            await self._on_message(frame.message)
        elif isinstance(frame, (EndFrame, CancelFrame)):
            await self._cancel_timers()
        await self.push_frame(frame, direction)

    async def _on_message(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "ptt" and message.get("state") == "down":
            await self._key_down()
        elif kind == "ptt" and message.get("state") == "up":
            await self._key_up()
        elif kind == "stop":
            await self._stop()
        elif kind == "mute" and isinstance(message.get("muted"), bool):
            self.session.muted = message["muted"]
            if self.session.muted and self._held:
                await self._key_up()  # what was said before the mute still counts

    async def _key_down(self) -> None:
        if self._held:
            return  # key repeat
        if self.session.muted:
            return
        self._held = True
        if self._open:  # pressed again before the tail ended: same segment
            await self._cancel(self._tail_task)
            self._tail_task = None
            return
        if self.session.phase == "thinking":
            await self.notice(THINKING_NOTICE)
            return
        self._hold_task = self.create_task(self._open_after_hold(), name="ptt_hold")

    async def _key_up(self) -> None:
        if not self._held:
            return
        self._held = False
        if self._hold_task is not None:  # a short tap: nothing happens
            await self._cancel(self._hold_task)
            self._hold_task = None
            return
        if self._open and self._tail_task is None:
            self._tail_task = self.create_task(self._close_after_tail(), name="ptt_tail")

    async def _stop(self) -> None:
        if self.session.phase == "speaking":
            await self.broadcast_interruption()
            await self.set_phase("idle")

    async def _open_after_hold(self) -> None:
        await asyncio.sleep(self._min_hold)
        self._hold_task = None
        if not self._held:
            return
        if self.session.phase == "thinking":
            await self.notice(THINKING_NOTICE)
            return
        if self.session.phase == "speaking":
            await self.broadcast_interruption()
        await self.push_frame(VADUserStartedSpeakingFrame(start_secs=self._min_hold))
        self._open = True
        await self.set_phase("listening")
        self._max_task = self.create_task(self._release_after_max(), name="ptt_max")

    async def _close_after_tail(self) -> None:
        await asyncio.sleep(self._tail)
        self._tail_task = None
        await self._close()

    async def _release_after_max(self) -> None:
        await asyncio.sleep(self._max_hold)
        self._max_task = None
        self._held = False
        await self._cancel(self._tail_task)
        self._tail_task = None
        await self._close()

    async def _close(self) -> None:
        if not self._open:
            return
        self._open = False
        if self._max_task is not None and self._max_task is not asyncio.current_task():
            await self._cancel(self._max_task)
        self._max_task = None
        await self.push_frame(VADUserStoppedSpeakingFrame(stop_secs=self._tail))
        await self.set_phase("thinking")

    async def _cancel(self, task: asyncio.Task | None) -> None:
        if task is not None and task is not asyncio.current_task() and not task.done():
            await self.cancel_task(task)

    async def _cancel_timers(self) -> None:
        for task in (self._hold_task, self._tail_task, self._max_task):
            await self._cancel(task)
        self._hold_task = self._tail_task = self._max_task = None
