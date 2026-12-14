import asyncio

from pipecat.frames.frames import (
    InputTransportMessageFrame,
    InterruptionFrame,
    OutputTransportMessageUrgentFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.tests.utils import SleepFrame, run_test

from voice.ptt import PushToTalkGate, Session


def ptt(state):
    return InputTransportMessageFrame(message={"type": "ptt", "state": state})


def wait(seconds):
    return SleepFrame(sleep=seconds)


def msgs(frames):
    return [f.message for f in frames if isinstance(f, OutputTransportMessageUrgentFrame)]


def states(frames):
    return [m["state"] for m in msgs(frames) if m.get("type") == "state"]


def notices(frames):
    return [m["text"] for m in msgs(frames) if m.get("type") == "notice"]


def vad(frames):
    return [type(f).__name__ for f in frames if "VADUser" in type(f).__name__]


def run_gate(frames, phase="idle", **kwargs):
    session = Session(phase=phase)
    down, _ = asyncio.run(run_test(PushToTalkGate(session, **kwargs), frames_to_send=frames))
    return down


def test_short_tap_is_ignored():
    down = run_gate([ptt("down"), wait(0.05), ptt("up"), wait(0.5)])
    assert not any(isinstance(f, VADUserStartedSpeakingFrame) for f in down)
    assert states(down) == []


def test_hold_and_release_brackets_the_speech_with_a_tail():
    down = run_gate([ptt("down"), wait(0.4), ptt("up"), wait(0.6)], min_hold_secs=0.1, release_tail_secs=0.2)
    assert vad(down) == ["VADUserStartedSpeakingFrame", "VADUserStoppedSpeakingFrame"]
    assert states(down) == ["listening", "thinking"]


def test_segment_stays_open_during_the_tail():
    down = run_gate([ptt("down"), wait(0.3), ptt("up"), wait(0.05)], min_hold_secs=0.1, release_tail_secs=0.3)
    assert vad(down) == ["VADUserStartedSpeakingFrame"]  # the end of the sentence still counts


def test_key_again_during_the_tail_keeps_one_segment():
    down = run_gate(
        [ptt("down"), wait(0.2), ptt("up"), wait(0.05), ptt("down"), wait(0.2), ptt("up"), wait(0.4)],
        min_hold_secs=0.1,
        release_tail_secs=0.15,
    )
    assert vad(down) == ["VADUserStartedSpeakingFrame", "VADUserStoppedSpeakingFrame"]


def test_key_repeat_is_ignored():
    down = run_gate(
        [ptt("down"), wait(0.15), ptt("down"), ptt("down"), wait(0.15), ptt("up"), wait(0.3)],
        min_hold_secs=0.1,
        release_tail_secs=0.1,
    )
    assert vad(down) == ["VADUserStartedSpeakingFrame", "VADUserStoppedSpeakingFrame"]


def test_key_while_thinking_only_warns():
    down = run_gate([ptt("down"), wait(0.3)], phase="thinking", min_hold_secs=0.1)
    assert not any("VADUser" in type(f).__name__ for f in down) and "pensando" in notices(down)[0]


def test_key_while_speaking_interrupts_and_listens():
    down = run_gate([ptt("down"), wait(0.3)], phase="speaking", min_hold_secs=0.1)
    kinds = [type(f).__name__ for f in down if isinstance(f, (InterruptionFrame, VADUserStartedSpeakingFrame))]
    assert kinds == ["InterruptionFrame", "VADUserStartedSpeakingFrame"]
    assert states(down) == ["listening"]


def test_held_too_long_releases_by_itself():
    down = run_gate([ptt("down"), wait(0.5)], min_hold_secs=0.05, release_tail_secs=0.05, max_hold_secs=0.2)
    assert vad(down) == ["VADUserStartedSpeakingFrame", "VADUserStoppedSpeakingFrame"]
    assert states(down) == ["listening", "thinking"]


def test_stop_while_speaking_interrupts_and_goes_idle():
    down = run_gate([InputTransportMessageFrame(message={"type": "stop"}), wait(0.1)], phase="speaking")
    assert any(isinstance(f, InterruptionFrame) for f in down)
    assert states(down) == ["idle"]


def test_stop_while_idle_does_nothing():
    down = run_gate([InputTransportMessageFrame(message={"type": "stop"}), wait(0.1)])
    assert not any(isinstance(f, InterruptionFrame) for f in down) and states(down) == []


def test_messages_still_flow_downstream():
    confirm = {"type": "confirm", "id": "p1", "accept": True}
    down = run_gate([InputTransportMessageFrame(message=confirm), wait(0.05)])
    assert any(isinstance(f, InputTransportMessageFrame) and f.message == confirm for f in down)


def test_stopped_frame_is_sent_after_the_tail():
    down = run_gate([ptt("down"), wait(0.2), ptt("up"), wait(0.4)], min_hold_secs=0.05, release_tail_secs=0.1)
    stops = [f for f in down if isinstance(f, VADUserStoppedSpeakingFrame)]
    assert len(stops) == 1


def mute(muted):
    return InputTransportMessageFrame(message={"type": "mute", "muted": muted})


def test_mute_blocks_the_key():
    session = Session()
    down, _ = asyncio.run(run_test(
        PushToTalkGate(session, min_hold_secs=0.05, release_tail_secs=0.05),
        frames_to_send=[mute(True), ptt("down"), wait(0.2), ptt("up"), wait(0.2)],
    ))
    assert vad(down) == [] and states(down) == [] and session.muted


def test_unmute_lets_the_key_work_again():
    down = run_gate([mute(True), mute(False), ptt("down"), wait(0.2), ptt("up"), wait(0.2)],
                    min_hold_secs=0.05, release_tail_secs=0.05)
    assert vad(down) == ["VADUserStartedSpeakingFrame", "VADUserStoppedSpeakingFrame"]


def test_mute_while_holding_closes_the_segment():
    down = run_gate([ptt("down"), wait(0.2), mute(True), wait(0.2), ptt("up"), wait(0.2)],
                    min_hold_secs=0.05, release_tail_secs=0.05)
    assert vad(down) == ["VADUserStartedSpeakingFrame", "VADUserStoppedSpeakingFrame"]


def test_mute_message_still_reaches_the_listener():
    down = run_gate([mute(True), wait(0.05)])
    assert any(isinstance(f, InputTransportMessageFrame) and f.message.get("type") == "mute" for f in down)
