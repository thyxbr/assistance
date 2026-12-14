import asyncio

import httpx
import pytest
from fakes import FakeBrain
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    OutputTransportMessageUrgentFrame,
    TTSSpeakFrame,
)
from pipecat.tests.utils import SleepFrame, run_test

from voice.announcer import Announcer
from voice.brain_client import BrainClient, BrainError
from voice.bridge import AssistantBridge
from voice.ptt import Session


def notice(id, text="Hora de treinar.", kind="reminder", panel=None):
    return {"id": id, "routine_id": 1, "kind": kind, "title": "Lembrete", "text": text, "panel": panel,
            "due_at": "2026-12-14T19:30:00", "missed": False, "status": "pending"}


class NoticeBrain(FakeBrain):
    """FakeBrain plus the notice routes of Contract 3."""

    def __init__(self):
        super().__init__()
        self.due = []
        self.waiting = []
        self.status = {"quiet_hours": {"enabled": True, "start": "22:00", "end": "07:00", "now_quiet": False},
                       "waiting": 0}
        self.delivered = []
        self.waited = []
        self.down = False

    def _check_down(self):
        if self.down:
            raise BrainError("Não consegui falar com o cérebro do assistente. Ele está ligado?")

    async def due_notices(self):
        self._check_down()
        return [n for n in self.due if n["id"] not in {d for d, _ in self.delivered} | set(self.waited)]

    async def waiting_notices(self):
        self._check_down()
        return list(self.waiting)

    async def notice_delivered(self, notice_id, how):
        self._check_down()
        self.delivered.append((notice_id, how))

    async def notice_wait(self, notice_id):
        self._check_down()
        self.waited.append(notice_id)
        self.waiting.append(next(n for n in self.due if n["id"] == notice_id))

    async def routines_status(self):
        self._check_down()
        return dict(self.status)


def msgs(frames):
    return [f.message for f in frames if isinstance(f, OutputTransportMessageUrgentFrame)]


def spoken(frames):
    return [f.text for f in frames if isinstance(f, TTSSpeakFrame)]


@pytest.fixture
def brain():
    return NoticeBrain()


def voice_reply(after=0.15, length=0.1):
    """What transport.output() sends back while the TTS speaks."""
    return [SleepFrame(sleep=after), BotStartedSpeakingFrame(), SleepFrame(sleep=length), BotStoppedSpeakingFrame()]


def run(brain, action, frames=(), *, phase="idle", muted=False, settle=0.4, listener=None):
    """Runs the bridge alone; `action(announcer, session)` runs alongside."""
    async def scenario():
        session = Session(phase=phase, conversation_id=7, muted=muted)
        bridge = AssistantBridge(session, brain, assistant_name="Thyx", speak_timeout_secs=1.0)
        announcer = Announcer(bridge, brain, session, every=0.05, listener=listener)

        async def later():
            await asyncio.sleep(0.05)
            await action(announcer, session)

        (down, _), _ = await asyncio.gather(
            run_test(bridge, frames_to_send=[*frames, SleepFrame(sleep=settle)]), later()
        )
        return down

    return asyncio.run(scenario())


async def poll(announcer, session):
    await announcer.poll_once()


def test_due_reminder_is_shown_spoken_and_marked_delivered(brain):
    brain.due = [notice(5)]
    down = run(brain, poll, voice_reply())
    [announcement] = [m for m in msgs(down) if m["type"] == "announcement"]
    assert announcement == {"type": "announcement", "id": 5, "kind": "reminder", "title": "Lembrete",
                            "text": "Hora de treinar.", "panel": None, "spoken": True, "missed": False}
    assert spoken(down) == ["Lembrete: Hora de treinar."]
    assert brain.delivered == [(5, "voice")]


def test_nothing_is_spoken_while_muted_and_the_notice_goes_to_the_list(brain):
    brain.due = [notice(5)]
    down = run(brain, poll, muted=True)
    assert spoken(down) == [] and brain.delivered == [] and brain.waited == [5]
    assert {"type": "waiting", "count": 1} in msgs(down)
    assert not [m for m in msgs(down) if m["type"] == "announcement"]


def test_waits_for_idle_instead_of_interrupting(brain):
    brain.due = [notice(5)]

    async def action(announcer, session):
        await announcer.poll_once()                    # the user's question is being answered
        assert brain.delivered == [] and brain.waited == []
        session.phase = "idle"
        await announcer.poll_once()

    down = run(brain, action, voice_reply(after=0.3), phase="thinking", settle=0.6)
    assert spoken(down) == ["Lembrete: Hora de treinar."] and brain.delivered == [(5, "voice")]


def test_does_not_speak_while_the_name_is_being_checked(brain):
    brain.due = [notice(5)]

    class Hearing:
        state = "hearing"

    down = run(brain, poll, listener=Hearing())
    assert spoken(down) == [] and brain.delivered == [] and brain.waited == []


def test_one_notice_at_a_time(brain):
    brain.due = [notice(5), notice(6, "Beber água.")]
    down = run(brain, poll, voice_reply())
    assert spoken(down) == ["Lembrete: Hora de treinar."] and brain.delivered == [(5, "voice")]


def test_the_loop_delivers_them_one_after_the_other(brain):
    brain.due = [notice(5), notice(6, "Beber água.")]

    async def action(announcer, session):
        announcer.start()
        await asyncio.sleep(1.2)
        await announcer.stop()

    down = run(brain, action, voice_reply() + voice_reply(after=0.3), settle=1.5)
    assert spoken(down) == ["Lembrete: Hora de treinar.", "Lembrete: Beber água."]
    assert brain.delivered == [(5, "voice"), (6, "voice")]


def test_a_spoken_notice_is_not_spoken_again_when_marking_it_fails(brain):
    brain.due = [notice(5)]
    real = brain.notice_delivered
    failures = []

    async def busy_once(notice_id, how):
        if not failures:
            failures.append(notice_id)
            raise BrainError("O cérebro demorou demais para responder.")
        await real(notice_id, how)

    brain.notice_delivered = busy_once

    async def action(announcer, session):
        announcer.start()
        await asyncio.sleep(1.0)
        await announcer.stop()

    down = run(brain, action, voice_reply(), settle=1.3)
    assert spoken(down) == ["Lembrete: Hora de treinar."]
    assert failures == [5] and brain.delivered == [(5, "voice")]


def test_brain_down_is_ignored(brain):
    brain.due = [notice(5)]
    brain.down = True
    down = run(brain, poll)
    assert spoken(down) == [] and msgs(down) == []


def test_task_result_opens_its_panel(brain):
    brain.due = [notice(9, "Amanhã chove em Curitiba.", kind="task", panel={"title": "Tempo", "markdown": "- chuva"})]
    down = run(brain, poll, voice_reply())
    assert spoken(down) == ["Amanhã chove em Curitiba."]
    [reply] = [m for m in msgs(down) if m["type"] == "reply"]
    assert reply["panel"] == {"title": "Tempo", "markdown": "- chuva"} and reply["text"] == "Amanhã chove em Curitiba."


def test_on_connect_says_how_many_are_waiting_outside_quiet_hours(brain):
    brain.waiting = [notice(1), notice(2)]

    async def connect(announcer, session):
        await announcer.on_connect()

    down = run(brain, connect, voice_reply())
    assert {"type": "waiting", "count": 2} in msgs(down)
    assert spoken(down) == ["Você tem 2 avisos esperando. Estão em Rotinas."]


def test_on_connect_one_waiting_notice_in_the_singular(brain):
    brain.waiting = [notice(1)]

    async def connect(announcer, session):
        await announcer.on_connect()

    down = run(brain, connect, voice_reply())
    assert spoken(down) == ["Você tem 1 aviso esperando. Está em Rotinas."]


def test_on_connect_in_quiet_hours_only_updates_the_count(brain):
    brain.waiting = [notice(1), notice(2)]
    brain.status["quiet_hours"]["now_quiet"] = True

    async def connect(announcer, session):
        await announcer.on_connect()

    down = run(brain, connect)
    assert {"type": "waiting", "count": 2} in msgs(down) and spoken(down) == []


def test_on_connect_with_nothing_waiting_is_quiet(brain):
    async def connect(announcer, session):
        await announcer.on_connect()

    down = run(brain, connect)
    assert {"type": "waiting", "count": 0} in msgs(down) and spoken(down) == []


def test_announce_refuses_when_not_idle(brain):
    async def scenario():
        session = Session(phase="speaking")
        bridge = AssistantBridge(session, brain, assistant_name="Thyx")
        return await bridge.announce(notice(5))

    assert asyncio.run(scenario()) is False


# BrainClient

def test_brain_client_notice_routes():
    calls = []

    def handler(request: httpx.Request):
        calls.append((request.method, request.url.path, request.url.query.decode(), request.content.decode()))
        if request.url.path == "/notices":
            return httpx.Response(200, json=[notice(5)])
        if request.url.path == "/routines/status":
            return httpx.Response(200, json={"waiting": 0})
        return httpx.Response(200, json={"ok": True})

    async def go():
        client = BrainClient("http://brain", "t", transport=httpx.MockTransport(handler))
        due = await client.due_notices()
        waiting = await client.waiting_notices()
        await client.notice_delivered(5, "voice")
        await client.notice_wait(6)
        status = await client.routines_status()
        await client.close()
        return due, waiting, status

    due, waiting, status = asyncio.run(go())
    assert due[0]["id"] == 5 and waiting[0]["id"] == 5 and status == {"waiting": 0}
    assert calls[0][:3] == ("GET", "/notices", "status=due")
    assert calls[1][:3] == ("GET", "/notices", "status=waiting")
    assert calls[2][:2] == ("POST", "/notices/5/delivered") and '"how":"voice"' in calls[2][3].replace(" ", "")
    assert calls[3][:2] == ("POST", "/notices/6/wait")
    assert calls[4][:2] == ("GET", "/routines/status")


def test_brain_client_notice_errors_are_brain_errors():
    async def go():
        client = BrainClient("http://brain", "t", transport=httpx.MockTransport(lambda r: httpx.Response(500)))
        try:
            await client.due_notices()
        finally:
            await client.close()

    with pytest.raises(BrainError):
        asyncio.run(go())
