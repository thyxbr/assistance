"""Announcer: speaks the routine notices the brain has ready (GET /notices?status=due).

Every few seconds while a screen is connected:
- idle, not muted, nobody talking: shows and speaks ONE notice, waits for the voice to end and
  marks it delivered (how="voice");
- muted: the notices go to the "Esperando você" list (POST /notices/{id}/wait) and the screen
  gets the new {"type": "waiting", "count"};
- thinking, speaking, listening, or the name being checked: tries again on the next round, so a
  notice never interrupts the user;
- brain down or slow: ignored, silently.
When the screen connects: the waiting count, and, outside quiet hours, one spoken sentence
saying how many notices are waiting.
"""

from __future__ import annotations

import asyncio
import contextlib

from loguru import logger

from voice.ptt import Session

SPEAK_WAIT_SECS = 120.0  # longest wait for a notice to be spoken
LISTENER_BUSY = {"hearing", "awake", "calibrating"}


def waiting_sentence(count: int) -> str:
    if count == 1:
        return "Você tem 1 aviso esperando. Está em Rotinas."
    return f"Você tem {count} avisos esperando. Estão em Rotinas."


class Announcer:
    def __init__(self, bridge, brain, session: Session, *, every: float = 5.0, listener=None):
        self._bridge = bridge
        self._brain = brain
        self._session = session
        self._every = every
        self._listener = listener
        self._task: asyncio.Task | None = None
        self._last_count: int | None = None
        self._unconfirmed: dict[int, str] = {}  # notice id -> how, shown but not yet marked delivered
        self._lock = asyncio.Lock()  # one round at a time (the loop and on_connect)

    # -- life -----------------------------------------------------------------------------

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop(), name="announcer")

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    async def _loop(self) -> None:
        while True:
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - the loop must survive anything
                logger.exception("Announcer round failed")
            await asyncio.sleep(self._every)

    # -- rounds ---------------------------------------------------------------------------

    def _may_speak(self) -> bool:
        if self._session.muted or self._session.phase != "idle":
            return False
        state = getattr(self._listener, "state", None)
        return state not in LISTENER_BUSY

    async def poll_once(self) -> None:
        async with self._lock:
            try:
                due = await self._brain.due_notices()
            except Exception:  # noqa: BLE001 - brain down or busy: try again later
                return
            due = await self._confirm_unconfirmed(due)
            if not due:
                # the list also grows by itself (quiet hours, unclaimed notices): keep the badge right
                await self._send_waiting_count()
                return
            if self._session.muted:
                for notice in due:
                    with contextlib.suppress(Exception):
                        await self._brain.notice_wait(notice["id"])
                await self._send_waiting_count(force=True)
                return
            if not self._may_speak():
                return
            await self._deliver(due[0])

    async def on_connect(self) -> None:
        """The screen connected: send the waiting count and, outside quiet hours, say it once."""
        async with self._lock:
            count = await self._send_waiting_count(force=True)
            if not count:
                return
            try:
                status = await self._brain.routines_status()
            except Exception:  # noqa: BLE001
                return
            if (status.get("quiet_hours") or {}).get("now_quiet"):
                return
            if self._may_speak():
                summary = {"id": 0, "kind": "system", "title": "Esperando você", "text": waiting_sentence(count),
                           "panel": None, "missed": False}
                if await self._bridge.announce(summary):
                    await self._wait_until_spoken()

    # -- helpers --------------------------------------------------------------------------

    async def _deliver(self, notice: dict) -> None:
        if not await self._bridge.announce(notice):
            return
        spoke = await self._wait_until_spoken()
        how = "voice" if spoke else "screen"
        try:
            await self._brain.notice_delivered(notice["id"], how)
        except Exception:  # noqa: BLE001 - brain busy: mark it on a later round, never say it twice
            self._unconfirmed[notice["id"]] = how

    async def _confirm_unconfirmed(self, due: list[dict]) -> list[dict]:
        """Retries marking the notices already shown; returns the due notices still to show."""
        ids = {notice["id"] for notice in due}
        shown = ids & set(self._unconfirmed)
        for notice_id in list(self._unconfirmed):
            if notice_id not in ids:  # marked some other way, or expired
                del self._unconfirmed[notice_id]
                continue
            with contextlib.suppress(Exception):
                await self._brain.notice_delivered(notice_id, self._unconfirmed[notice_id])
                del self._unconfirmed[notice_id]
        return [notice for notice in due if notice["id"] not in shown]

    async def _wait_until_spoken(self) -> bool:
        """Waits for the phase to come back to idle; True when the voice really played."""
        spoke = False
        loop = asyncio.get_running_loop()
        deadline = loop.time() + SPEAK_WAIT_SECS
        while loop.time() < deadline:
            phase = self._session.phase
            if phase == "speaking":
                spoke = True
            elif phase == "idle":
                return spoke
            elif phase == "listening":  # the key interrupted it: it was heard in part
                return True
            await asyncio.sleep(0.05)
        return spoke

    async def _send_waiting_count(self, *, force: bool = False) -> int | None:
        try:
            count = len(await self._brain.waiting_notices())
        except Exception:  # noqa: BLE001
            return None
        if force or count != self._last_count:
            self._last_count = count
            await self._bridge.send({"type": "waiting", "count": count})
        return count
