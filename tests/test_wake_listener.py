import json

from pipecat.frames.frames import InputAudioRawFrame, VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame
from wake_fakes import (
    PROMPT,
    CallFrame,
    FakeTranscriber,
    ScriptedVAD,
    make_listener,
    message,
    msgs,
    notices,
    run_listener,
    silence,
    speech,
    states,
    transcriptions,
    wait,
    wake_states,
)


def test_name_and_question_in_one_breath_reaches_the_bridge():
    stt = FakeTranscriber(["Thyx, que horas são?", "Tix, que horas são?"])
    down = run_listener(speech(1.8) + silence(1.0), stt)
    assert transcriptions(down) == ["que horas são?"] and states(down) == ["thinking"]
    assert stt.prompts == [PROMPT, None]                       # with the prompt, then the check without


def test_ordinary_speech_is_dropped_silently():
    stt = FakeTranscriber(["Que horas são?"])
    down = run_listener(speech(1.5) + silence(1.0), stt)
    assert transcriptions(down) == [] and states(down) == [] and stt.calls == 1
    assert "Que horas" not in json.dumps(msgs(down), ensure_ascii=False)


def test_prompt_pulling_a_near_rhyme_does_not_wake():
    stt = FakeTranscriber(["Thyx, que horas são?", "Fix, que horas são?"])
    down = run_listener(speech(1.5) + silence(1.0), stt)
    assert transcriptions(down) == [] and states(down) == [] and stt.calls == 2


def test_confirmation_can_be_turned_off():
    stt = FakeTranscriber(["Thyx, que horas são?"])
    down = run_listener(speech(1.5) + silence(1.0), stt, confirm=False)
    assert transcriptions(down) == ["que horas são?"] and stt.prompts == [PROMPT]


def test_long_speech_is_checked_once_at_two_seconds_and_then_ignored():
    stt = FakeTranscriber(["O jogo de ontem foi muito bom"])
    run_listener(speech(12.0) + silence(1.0), stt)
    assert stt.calls == 1 and stt.seconds[0] <= 1.2 + 2.0 + 0.1


def test_long_question_after_the_name_is_transcribed_whole():
    stt = FakeTranscriber(["Thyx, me conta", "Thyx, me conta", "Thyx, me conta uma história bem comprida."])
    down = run_listener(silence(1.5) + speech(5.0) + silence(1.0), stt)
    assert states(down) == ["listening", "thinking"]
    assert transcriptions(down) == ["me conta uma história bem comprida."]
    assert stt.prompts == [PROMPT, None, PROMPT]
    assert abs(stt.seconds[0] - (1.2 + 2.0)) < 0.1 and stt.seconds[2] >= 1.2 + 5.0 - 0.1


def test_name_alone_opens_a_window_for_the_question():
    stt = FakeTranscriber(["Thyx.", "Cheeks.", "Que horas são?"])
    down = run_listener(speech(0.4) + silence(2.0) + speech(1.2) + silence(1.0), stt)
    assert states(down)[:1] == ["listening"] and transcriptions(down) == ["Que horas são?"]
    assert states(down) == ["listening", "thinking"]


def test_question_that_repeats_the_name_loses_it():
    stt = FakeTranscriber(["Thyx.", "Cheeks.", "Thyx, que dia é hoje?"])
    down = run_listener(speech(0.4) + silence(2.0) + speech(1.2) + silence(1.0), stt)
    assert transcriptions(down) == ["que dia é hoje?"]


def test_window_closes_quietly_without_a_question():
    stt = FakeTranscriber(["Thyx.", "Cheeks."])
    down = run_listener(speech(0.4) + silence(1.5), stt, follow_up_secs=0.5)
    assert states(down) == ["listening", "idle"] and transcriptions(down) == [] and notices(down) == []


def test_awake_but_nothing_understood_sends_an_empty_transcription():
    stt = FakeTranscriber(["Thyx.", "Cheeks.", ""])
    down = run_listener(speech(0.4) + silence(2.0) + speech(1.0) + silence(1.0), stt)
    assert transcriptions(down) == [""] and states(down) == ["listening", "thinking"]


def test_segment_includes_the_audio_from_before_the_detector_fired():
    stt = FakeTranscriber(["Que horas são?"])
    run_listener(silence(2.0) + speech(0.4) + silence(1.0), stt)
    assert 1.2 <= stt.seconds[0] <= 1.2 + 0.4 + 0.8 + 0.1


def test_mute_stops_all_listening():
    stt = FakeTranscriber([])
    vad = ScriptedVAD()
    down = run_listener([message({"type": "mute", "muted": True})] + speech(1.5) + silence(1.0), stt, vad=vad)
    assert stt.calls == 0 and wake_states(down)[-1] == "off" and vad.calls == 0


def test_unmute_listens_again():
    stt = FakeTranscriber(["Thyx, que horas são?", "Thyx, que horas são?"])
    frames = [message({"type": "mute", "muted": True})] + speech(1.0) + silence(1.0)
    frames += [message({"type": "mute", "muted": False})] + silence(1.0) + speech(1.0) + silence(1.0)
    down = run_listener(frames, stt)
    assert wake_states(down) == ["off", "waiting", "hearing", "waiting"]
    assert transcriptions(down) == ["que horas são?"]


def test_does_not_listen_while_thinking_or_speaking():
    stt = FakeTranscriber([])
    run_listener(speech(1.5) + silence(1.0), stt, phase="speaking")
    assert stt.calls == 0


def test_listens_again_shortly_after_going_back_to_idle():
    stt = FakeTranscriber(["Thyx, que horas são?", "Tix, que horas são?"])
    listener = make_listener(stt, phase="speaking")

    async def back_to_idle():
        listener.session.phase = "idle"

    frames = speech(1.0) + silence(0.2) + [wait(0.05)]
    down_frames = frames + [CallFrame(back_to_idle)] + silence(0.3) + speech(1.0) + silence(1.0)
    down = run_listener(down_frames, stt, listener=listener)
    assert transcriptions(down) == ["que horas são?"]
    assert stt.seconds[0] <= 1.2 + 1.0 + 0.1   # the speech from before idle is not in it


def test_the_key_wins_over_the_name():
    stt = FakeTranscriber(["Thyx, que"])
    down = run_listener(speech(1.0) + [VADUserStartedSpeakingFrame()] + speech(1.0) + silence(1.0), stt)
    assert transcriptions(down) == []


def test_the_key_while_awake_drops_the_window():
    stt = FakeTranscriber(["Thyx.", "Cheeks."])
    frames = speech(0.4) + silence(1.0) + [VADUserStartedSpeakingFrame()] + speech(1.0)
    frames += [VADUserStoppedSpeakingFrame()] + silence(1.0)
    down = run_listener(frames, stt)
    assert transcriptions(down) == [] and stt.calls == 2 and states(down) == ["listening"]


def test_every_frame_is_forwarded_unchanged():
    stt = FakeTranscriber(["Thyx, que horas são?", "Tix, que horas são?"])
    sent = speech(1.0) + silence(1.0)
    down = run_listener(sent, stt)
    forwarded = [f for f in down if isinstance(f, InputAudioRawFrame)]
    assert forwarded == sent
    assert not any("VADUser" in type(f).__name__ for f in down)


def test_vad_gets_the_sample_rate_and_the_settings():
    stt = FakeTranscriber([])
    vad = ScriptedVAD()
    run_listener(silence(0.1), stt, vad=vad)
    assert vad.sample_rates == [16000]
    assert (vad.params.confidence, vad.params.start_secs, vad.params.stop_secs, vad.params.min_volume) == (0.7, 0.2, 0.8, 0.6)


def test_whisper_down_turns_the_name_off_with_one_notice():
    stt = FakeTranscriber([RuntimeError("x")] * 3)
    down = run_listener((speech(1.0) + silence(1.0)) * 3, stt)
    assert wake_states(down)[-1] == "off" and len(notices(down)) == 1
    assert "barra de espaço" in notices(down)[0]


def test_whisper_comes_back_after_a_while(monkeypatch):
    from voice.wake_listener import WakeListener

    monkeypatch.setattr(WakeListener, "RETRY_SECS", 0.05)
    stt = FakeTranscriber([RuntimeError("x")] * 3 + ["Thyx, que horas são?", "Tix, que horas são?"])
    down = run_listener((speech(1.0) + silence(1.0)) * 3 + [wait(0.2)] + speech(1.0) + silence(1.0), stt)
    assert transcriptions(down) == ["que horas são?"]


def test_disabling_the_name_is_saved_and_stops_listening(tmp_path):
    stt = FakeTranscriber([])
    down = run_listener([message({"type": "wake", "enabled": False})] + speech(1.0) + silence(1.0), stt, data_dir=tmp_path)
    assert stt.calls == 0 and wake_states(down)[-1] == "off"
    assert json.loads((tmp_path / "wake.json").read_text(encoding="utf-8"))["enabled"] is False
    wake = [m for m in msgs(down) if m["type"] == "wake"][-1]
    assert wake == {"type": "wake", "enabled": False, "state": "off", "name": "Thyx", "calibrated": False}


def test_announce_sends_the_current_wake_state():
    stt = FakeTranscriber([])
    listener = make_listener(stt)

    async def announce():
        await listener.announce()

    down = run_listener([CallFrame(announce)], stt, listener=listener)
    assert [m for m in msgs(down) if m["type"] == "wake"] == [
        {"type": "wake", "enabled": True, "state": "waiting", "name": "Thyx", "calibrated": False}
    ]
    assert listener.state == "waiting" and not listener.muted


def test_wake_state_shows_hearing_while_checking():
    stt = FakeTranscriber(["Que horas são?"])
    down = run_listener(speech(1.0) + silence(1.0), stt)
    assert wake_states(down) == ["hearing", "waiting"]
