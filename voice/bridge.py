"""AssistantBridge: transcription -> brain -> voice, and the messages that drive the screen.

Sits between the speech-to-text service and the text-to-speech service:
  TranscriptionFrame -> {"type": "transcript"} -> brain (in a background task) -> {"type": "reply"}
  -> TTSSpeakFrame(spoken part). BotStartedSpeakingFrame and BotStoppedSpeakingFrame come back
  upstream from transport.output() and move the phase to speaking and back to idle.
"""

from __future__ import annotations

import asyncio
import re

from loguru import logger
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    CancelFrame,
    EndFrame,
    Frame,
    InputAudioRawFrame,
    InputTransportMessageFrame,
    InterimTranscriptionFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection

from voice.brain_client import DOWN_TEXT, BrainError
from voice.ptt import THINKING_NOTICE, Session, SessionProcessor

PROTOCOL_VERSION = 2  # 2: wake name, mute, calibration, announcements, waiting (v1 messages unchanged)
MAX_PANEL_CHARS = 20000
MAX_SOURCES = 10

NOT_UNDERSTOOD = "Não entendi. Pode repetir?"
TRANSCRIPT_TIMEOUT_TEXT = "Demorei demais para entender o áudio. Pode repetir?"
EMPTY_REPLY_TEXT = "Não recebi resposta agora. Pode perguntar de novo?"
DONE_TEXT = "Feito."
CANCELLED_TEXT = "Cancelado, nada foi alterado."
# Texts the brain returns instead of an answer (brain/chat.py): shown, not spoken.
BRAIN_PROBLEM_TEXTS = {
    "O limite de gasto do mês foi atingido.",
    "Não consegui falar com o Claude agora. Sua mensagem está salva.",
    "Algo deu errado ao falar com o Claude. Sua mensagem está salva.",
}
_CLOSE_COMMANDS = {
    "fecha", "fechar", "pode fechar", "fecha o painel", "fechar o painel", "pode fechar o painel",
    "fecha isso", "pode fechar isso",
}
_POLITE = re.compile(r"^(obrigad[oa]|ok|beleza|valeu|certo)\s+")


def is_close_command(text: str) -> bool:
    """"pode fechar", "fecha o painel"...: closes the panel on the screen, no brain call."""
    plain = re.sub(r"[^\w\s]", " ", text.lower())
    plain = " ".join(plain.split())
    plain = _POLITE.sub("", plain)
    return plain in _CLOSE_COMMANDS


def reply_message(reply: dict) -> dict:
    """The brain's reply as the screen's {"type": "reply"} message (protocol version 1)."""
    panel = reply.get("panel")
    if isinstance(panel, dict) and (panel.get("markdown") or panel.get("title")):
        panel = {"title": str(panel.get("title") or "Detalhes"), "markdown": str(panel.get("markdown") or "")[:MAX_PANEL_CHARS]}
    else:
        panel = None
    sources = [
        {"title": str(s.get("title") or s.get("url")), "url": str(s.get("url"))}
        for s in (reply.get("sources") or [])
        if isinstance(s, dict) and s.get("url")
    ][:MAX_SOURCES]
    pending = reply.get("pending")
    if isinstance(pending, dict) and pending.get("id"):
        pending = {"id": str(pending["id"]), "description": str(pending.get("description") or "")}
    else:
        pending = None
    return {
        "type": "reply",
        "text": str(reply.get("text") or ""),
        "project": reply.get("project"),
        "panel": panel,
        "sources": sources,
        "pending": pending,
        "needs_photo": bool(reply.get("needs_photo")),
        "warning": reply.get("warning"),
    }


class AssistantBridge(SessionProcessor):
    def __init__(
        self,
        session: Session,
        brain,
        *,
        assistant_name: str,
        transcript_timeout_secs: float = 20.0,
        speak_timeout_secs: float = 15.0,
        **kwargs,
    ):
        super().__init__(session, **kwargs)
        self._brain = brain
        self._assistant_name = assistant_name
        self._transcript_timeout = transcript_timeout_secs
        self._speak_timeout = speak_timeout_secs
        self._transcript_task: asyncio.Task | None = None
        self._speak_task: asyncio.Task | None = None
        self._work: set[asyncio.Task] = set()
        self._open_pending: dict | None = None  # a confirmation card still on the screen
        # start_session and the first question may both want a conversation: only one is created
        self._conversation_lock = asyncio.Lock()

    # Session

    async def start_session(self) -> None:
        """The screen connected: open a conversation in the brain, then hello and idle."""
        problem = None
        try:
            await self._conversation_id()
        except BrainError as e:
            problem = str(e)
        except Exception:  # noqa: BLE001
            logger.exception("Could not start a conversation")
            problem = DOWN_TEXT
        await self.send({
            "type": "hello",
            "version": PROTOCOL_VERSION,
            "assistant": self._assistant_name,
            "project": self.session.project,
        })
        self.session.phase = "idle"
        await self.send({"type": "state", "state": "idle"})
        if problem:
            await self.notice(problem, "error")

    async def _conversation_id(self) -> int:
        """The open conversation, created in the brain if there is none yet."""
        async with self._conversation_lock:
            if self.session.conversation_id is None:
                self.session.conversation_id = await self._brain.start_conversation()
            return self.session.conversation_id

    async def end_session(self) -> None:
        """The screen went away: end the conversation so the brain organizes the memory."""
        conversation_id, self.session.conversation_id = self.session.conversation_id, None
        await self._cancel_work()
        if conversation_id is None:
            return
        try:
            await self._brain.end_conversation(conversation_id)
        except Exception:  # noqa: BLE001
            logger.warning(f"Could not end conversation {conversation_id}")

    async def handle_photo(self, image: bytes, text: str) -> None:
        """A photo taken by the screen (POST /api/photo): same path as a spoken question."""
        if self.session.phase == "thinking":
            await self.notice(THINKING_NOTICE)
            return
        if self.session.phase == "speaking":
            await self.broadcast_interruption()
        await self.set_phase("thinking")
        await self.send({"type": "transcript", "text": text})
        self._spawn(self._ask(text, image))

    async def announce(self, notice: dict) -> bool:
        """Show and speak one routine notice (Contract 2 "announcement"). Only when idle and not
        muted; returns False when it could not. The phase goes to thinking at once, so neither the
        key nor the name opens a question over it, and back to idle when the voice ends."""
        if self.session.phase != "idle" or self.session.muted:
            return False
        text = str(notice.get("text") or "").strip()
        if not text:
            return False
        await self.set_phase("thinking")
        kind = notice.get("kind") if notice.get("kind") in ("reminder", "watch", "task", "system") else "system"
        panel = notice.get("panel") if isinstance(notice.get("panel"), dict) else None
        await self.send({
            "type": "announcement",
            "id": int(notice.get("id") or 0),
            "kind": kind,
            "title": str(notice.get("title") or ""),
            "text": text,
            "panel": panel,
            "spoken": True,
            "missed": bool(notice.get("missed")),
        })
        if panel and (panel.get("markdown") or panel.get("title")):
            # the details go to the panel, as in a spoken reply (a v1 message)
            message = reply_message({"text": text, "project": self.session.project, "panel": panel})
            message["pending"] = self._open_pending
            await self.send(message)
        spoken = text
        if kind == "reminder" and not text.lower().startswith("lembrete"):
            spoken = f"Lembrete: {text}"
        await self._speak(spoken)
        return True

    # Frames

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            return  # the microphone stops here
        if isinstance(frame, InterimTranscriptionFrame):
            return
        if isinstance(frame, TranscriptionFrame):
            await self._on_transcription(frame.text)  # never passed on: the TTS would read it
            return
        if isinstance(frame, InputTransportMessageFrame):
            if isinstance(frame.message, dict) and frame.message.get("type") == "confirm":
                self._spawn(self._confirm(str(frame.message.get("id") or ""), bool(frame.message.get("accept"))))
            return
        if isinstance(frame, VADUserStartedSpeakingFrame):
            await self._cancel(self._transcript_task)
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            await self._cancel(self._transcript_task)
            self._transcript_task = self.create_task(self._transcript_deadline(), name="transcript_deadline")
        elif isinstance(frame, BotStartedSpeakingFrame):
            await self._cancel(self._speak_task)
            self._speak_task = None
            if self.session.phase in ("thinking", "idle"):
                await self.set_phase("speaking")
        elif isinstance(frame, BotStoppedSpeakingFrame):
            if self.session.phase == "speaking":
                await self.set_phase("idle")
        elif isinstance(frame, (EndFrame, CancelFrame)):
            await self._cancel_work()
        await self.push_frame(frame, direction)

    async def _on_transcription(self, text: str) -> None:
        await self._cancel(self._transcript_task)
        self._transcript_task = None
        text = (text or "").strip()
        if not text:
            await self.notice(NOT_UNDERSTOOD)
            await self.set_phase("idle")
            return
        if is_close_command(text):
            await self.send({"type": "panel", "action": "close"})
            await self.set_phase("idle")
            return
        await self.send({"type": "transcript", "text": text})
        self._spawn(self._ask(text, None))

    async def _ask(self, text: str, image: bytes | None) -> None:
        try:
            conversation_id = await self._conversation_id()
            reply = await self._brain.send(conversation_id, text, image)
        except BrainError as e:
            await self._fail(str(e))
            return
        except Exception:  # noqa: BLE001
            logger.exception("Brain call failed")
            await self._fail(DOWN_TEXT)
            return
        message = reply_message(reply)
        spoken = message["text"].strip()
        if spoken in BRAIN_PROBLEM_TEXTS:
            await self._fail(spoken)
            return
        self.session.project = message["project"]
        self._open_pending = message["pending"]
        if not spoken and not (message["panel"] or message["sources"] or message["pending"] or message["needs_photo"]):
            await self._fail(EMPTY_REPLY_TEXT)
            return
        await self.send(message)
        if spoken:
            await self._speak(spoken)
        else:
            await self.set_phase("idle")

    async def _confirm(self, pending_id: str, accept: bool) -> None:
        self._open_pending = None
        try:
            done = await self._brain.answer_pending(pending_id, accept)
        except BrainError as e:
            await self.notice(str(e), "error")
            return
        except Exception:  # noqa: BLE001
            logger.exception("Confirmation failed")
            await self.notice(DOWN_TEXT, "error")
            return
        await self._speak(DONE_TEXT if accept and done else CANCELLED_TEXT)

    async def _speak(self, text: str) -> None:
        await self.push_frame(TTSSpeakFrame(text))
        await self._cancel(self._speak_task)
        self._speak_task = self.create_task(self._speak_deadline(), name="speak_deadline")

    async def _fail(self, text: str) -> None:
        await self.notice(text, "error")
        await self.set_phase("idle")

    async def _transcript_deadline(self) -> None:
        await asyncio.sleep(self._transcript_timeout)
        self._transcript_task = None
        if self.session.phase == "thinking":
            await self._fail(TRANSCRIPT_TIMEOUT_TEXT)

    async def _speak_deadline(self) -> None:
        """If the voice never starts (nothing to say after cleaning, TTS error), do not stay stuck."""
        await asyncio.sleep(self._speak_timeout)
        self._speak_task = None
        if self.session.phase == "thinking":
            await self.set_phase("idle")

    # Tasks

    def _spawn(self, coroutine) -> None:
        task = self.create_task(coroutine)
        self._work.add(task)
        task.add_done_callback(self._work.discard)

    async def _cancel(self, task: asyncio.Task | None) -> None:
        if task is not None and task is not asyncio.current_task() and not task.done():
            await self.cancel_task(task)

    async def _cancel_work(self) -> None:
        for task in [self._transcript_task, self._speak_task, *self._work]:
            await self._cancel(task)
        self._transcript_task = self._speak_task = None
        self._work.clear()
