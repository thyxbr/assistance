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


class HangoverVAD(ScriptedVAD):
    """Like Silero: stays SPEAKING for a while (stop_secs) after the speech ends."""

    def __init__(self, hangover_frames: int = 40):
        super().__init__()
        self.hangover_frames = hangover_frames
        self._left = 0

    def set_params(self, params):
        super().set_params(params)
        self._left = 0

    async def analyze_audio(self, buffer: bytes):
        from pipecat.audio.vad.vad_analyzer import VADState

        self.calls += 1
        if any(buffer):
            self._left = self.hangover_frames
            return VADState.SPEAKING
        if self._left > 0:
            self._left -= 1
            return VADState.STOPPING
        return VADState.QUIET


def test_name_said_right_after_the_voice_stops_is_not_lost():
    stt = FakeTranscriber(["Thyx.", "Cheeks.", "Que horas são?"])
    listener = make_listener(stt, phase="speaking", vad=HangoverVAD())

    async def back_to_idle():
        listener.session.phase = "idle"

    # The name starts 0.2 s after idle and ends inside the 0.5 s resume delay.
    frames = silence(0.2) + [wait(0.05), CallFrame(back_to_idle)] + silence(0.2) + speech(0.24)
    frames += silence(1.5) + speech(1.2) + silence(1.5)
    down = run_listener(frames, stt, listener=listener)
    assert transcriptions(down) == ["Que horas são?"] and states(down) == ["listening", "thinking"]
    assert stt.seconds[0] >= 0.2 + 0.24   # the head holds the name from its start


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
    assert wake == {"type": "wake", "enabled": False, "state": "off", "name": "Thyx", "calibrated": False,
                    "conversation": False}


def test_announce_sends_the_current_wake_state():
    stt = FakeTranscriber([])
    listener = make_listener(stt)

    async def announce():
        await listener.announce()

    down = run_listener([CallFrame(announce)], stt, listener=listener)
    assert [m for m in msgs(down) if m["type"] == "wake"] == [
        {"type": "wake", "enabled": True, "state": "waiting", "name": "Thyx", "calibrated": False,
         "conversation": False}
    ]
    assert listener.state == "waiting" and not listener.muted


def test_wake_state_shows_hearing_while_checking():
    stt = FakeTranscriber(["Que horas são?"])
    down = run_listener(speech(1.0) + silence(1.0), stt)
    assert wake_states(down) == ["hearing", "waiting"]


# -- calibration ---------------------------------------------------------------------------

from voice.wake_config import load_wake_settings, save_calibration  # noqa: E402

START = message({"type": "calibrate", "action": "start"})


def calibration(frames):
    return [m for m in msgs(frames) if m["type"] == "calibration"]


def test_calibration_learns_how_whisper_writes_the_name(tmp_path):
    stt = FakeTranscriber(["Thyx.", "Tíquiz."] * 5)
    down = run_listener([START] + (speech(0.4) + silence(1.2)) * 5, stt, data_dir=tmp_path)
    steps = calibration(down)
    assert [m["status"] for m in steps].count("heard") == 5 and steps[-1]["status"] == "done"
    assert steps[-1]["recognized_before"] == 0 and steps[-1]["recognized_after"] == 5 and steps[-1]["variants"] == ["tiquiz"]
    assert steps[-1]["text"] == "Antes eu reconhecia 0 de 5. Agora reconheço 5 de 5."
    assert "tiquiz" in load_wake_settings(tmp_path, "Thyx", env={}).variants
    assert transcriptions(down) == [] and states(down) == []    # nothing went to the brain
    assert stt.prompts == [PROMPT, None] * 5


def test_calibration_steps_report_what_was_heard(tmp_path):
    stt = FakeTranscriber(["Thyx.", "Cheeks."] + ["Thyx.", "Tíquiz."] * 4)
    down = run_listener([START] + (speech(0.4) + silence(1.2)) * 5, stt, data_dir=tmp_path)
    steps = calibration(down)
    assert steps[0] == {"type": "calibration", "status": "listening", "step": 1, "total": 5, "heard": None, "ok": None,
                        "recognized_before": None, "recognized_after": None, "variants": None, "text": None}
    heard = [m for m in steps if m["status"] == "heard"]
    assert [m["step"] for m in heard] == [1, 2, 3, 4, 5]
    assert heard[0]["heard"] == "Thyx." and heard[0]["ok"] is True and heard[1]["ok"] is False
    assert [m["step"] for m in steps if m["status"] == "listening"] == [1, 2, 3, 4, 5]
    assert steps[-1]["recognized_before"] == 1 and steps[-1]["recognized_after"] == 5


def test_calibration_warns_when_the_name_is_still_hard(tmp_path):
    stt = FakeTranscriber(["Que?", "Tia."] * 5)
    down = run_listener([START] + (speech(0.4) + silence(1.2)) * 5, stt, data_dir=tmp_path)
    done = calibration(down)[-1]
    assert done["status"] == "done" and done["recognized_after"] == 0 and done["variants"] == []
    assert done["text"].endswith("Tente falar um pouco mais devagar, ou use a barra de espaço.")


def test_calibration_uses_the_new_spellings_right_away(tmp_path):
    stt = FakeTranscriber(["Thyx.", "Tíquiz."] * 5 + ["Thyx, que horas são?", "Tíquiz, que horas são?"])
    frames = [START] + (speech(0.4) + silence(1.2)) * 5 + silence(1.0) + speech(1.0) + silence(1.0)
    down = run_listener(frames, stt, data_dir=tmp_path)
    assert transcriptions(down) == ["que horas são?"]


def test_long_sample_repeats_the_step(tmp_path):
    stt = FakeTranscriber(["Thyx.", "Cheeks."] * 5)
    down = run_listener([START] + speech(4.0) + silence(1.2) + (speech(0.4) + silence(1.2)) * 5, stt, data_dir=tmp_path)
    steps = calibration(down)
    assert [m["step"] for m in steps if m["status"] == "listening"] == [1, 1, 2, 3, 4, 5]
    assert steps[-1]["status"] == "done" and stt.calls == 10


def test_calibration_is_refused_when_muted(tmp_path):
    stt = FakeTranscriber([])
    down = run_listener([message({"type": "mute", "muted": True}), START] + speech(0.4) + silence(1.2), stt, data_dir=tmp_path)
    [refusal] = calibration(down)
    assert refusal["status"] == "error" and "Mudo" in refusal["text"] and stt.calls == 0


def test_calibration_is_refused_while_busy(tmp_path):
    stt = FakeTranscriber([])
    down = run_listener([START] + speech(0.4) + silence(1.2), stt, data_dir=tmp_path, phase="thinking")
    [refusal] = calibration(down)
    assert refusal["status"] == "error" and refusal["text"] and stt.calls == 0


def test_calibration_times_out_without_speech(tmp_path):
    stt = FakeTranscriber([])
    down = run_listener([START] + silence(15.2), stt, data_dir=tmp_path)
    last = calibration(down)[-1]
    assert last["status"] == "error" and last["text"] == "Não ouvi nada. Tente de novo." and stt.calls == 0
    assert wake_states(down)[-1] == "waiting"


def test_cancel_keeps_the_old_spellings(tmp_path):
    save_calibration(tmp_path, ["tiquiz"], [], "2026-12-14T15:00:00")
    stt = FakeTranscriber(["Thyx.", "Kikiz."] * 5)
    frames = [START] + (speech(0.4) + silence(1.2)) * 2 + [message({"type": "calibrate", "action": "cancel"})]
    frames += (speech(0.4) + silence(1.2)) * 3
    listener = make_listener(stt, data_dir=tmp_path, **_loaded(tmp_path))
    down = run_listener(frames, stt, listener=listener)
    assert calibration(down)[-1]["status"] == "cancelled"
    assert load_wake_settings(tmp_path, "Thyx", env={}).learned == ("tiquiz",)
    assert "tiquiz" in listener.settings.variants and "kikiz" not in listener.settings.variants


def test_the_key_cancels_the_calibration(tmp_path):
    stt = FakeTranscriber(["Thyx.", "Cheeks."])
    frames = [START] + speech(0.4) + silence(1.2) + [VADUserStartedSpeakingFrame()] + speech(0.4)
    down = run_listener(frames, stt, data_dir=tmp_path)
    assert calibration(down)[-1]["status"] == "cancelled" and stt.calls == 2


def test_wake_state_is_off_while_calibrating(tmp_path):
    stt = FakeTranscriber([])
    listener = make_listener(stt, data_dir=tmp_path)
    down = run_listener([START, wait(0.05)], stt, listener=listener)
    assert listener.state == "calibrating" and wake_states(down)[-1] == "off"


def _loaded(data_dir):
    s = load_wake_settings(data_dir, "Thyx", env={})
    return {"variants": s.variants, "learned": s.learned, "calibrated_at": s.calibrated_at}


# -- conversation: after an answer, keep listening without the name ----------------------

def _answered(listener):
    """Frames for 'the assistant thought, spoke and went back to idle'."""
    async def back_to_idle():
        listener.session.phase = "idle"

    return silence(0.3) + [wait(0.05), CallFrame(back_to_idle)]


def test_conversation_continues_without_the_name():
    stt = FakeTranscriber(["Thyx, que horas são?", "Tix, que horas são?", "E amanhã?"])
    listener = make_listener(stt)
    frames = speech(1.8) + silence(1.0) + _answered(listener) + silence(0.7) + speech(1.2) + silence(1.0)
    down = run_listener(frames, stt, listener=listener)
    assert transcriptions(down) == ["que horas são?", "E amanhã?"]
    assert states(down) == ["thinking", "listening", "thinking"]
    assert stt.prompts == [PROMPT, None, None]   # no hint once in a conversation


def test_conversation_ends_after_the_silence_window():
    stt = FakeTranscriber(["Thyx, que horas são?", "Tix, que horas são?", "E amanhã?"])
    listener = make_listener(stt, conversation_secs=1.0)
    frames = speech(1.8) + silence(1.0) + _answered(listener) + silence(2.0) + speech(1.2) + silence(1.0)
    down = run_listener(frames, stt, listener=listener)
    assert transcriptions(down) == ["que horas são?"]   # back to needing the name
    assert states(down) == ["thinking", "listening", "idle"]
    assert wake_states(down)[-1] == "waiting"


def test_saying_to_stop_ends_the_conversation_quietly():
    stt = FakeTranscriber(["Thyx, que horas são?", "Tix, que horas são?", "Pode encerrar.", "E amanhã?"])
    listener = make_listener(stt)
    frames = speech(1.8) + silence(1.0) + _answered(listener) + silence(0.7) + speech(1.0) + silence(1.0)
    frames += speech(1.2) + silence(1.0)
    down = run_listener(frames, stt, listener=listener)
    assert transcriptions(down) == ["que horas são?"]
    assert states(down) == ["thinking", "listening", "idle"] and notices(down) == []
    assert "encerrar" not in json.dumps(msgs(down), ensure_ascii=False).lower()


def test_noise_in_a_conversation_is_not_sent_and_the_window_stays_open():
    stt = FakeTranscriber(["Thyx, que horas são?", "Tix, que horas são?", "", "E amanhã?"])
    listener = make_listener(stt)
    frames = speech(1.8) + silence(1.0) + _answered(listener) + silence(0.7) + speech(0.5) + silence(1.0)
    frames += speech(1.2) + silence(1.0)
    down = run_listener(frames, stt, listener=listener)
    assert transcriptions(down) == ["que horas são?", "E amanhã?"]


def test_name_with_a_stop_phrase_is_not_sent():
    stt = FakeTranscriber(["Thyx, pode encerrar.", "Tix, pode encerrar."])
    down = run_listener(speech(1.8) + silence(1.0), stt)
    assert transcriptions(down) == [] and states(down) == []


def test_push_to_talk_does_not_start_a_conversation():
    stt = FakeTranscriber(["Thyx, que horas são?", "Tix, que horas são?", "E amanhã?"])
    listener = make_listener(stt)
    frames = speech(1.8) + silence(1.0) + [VADUserStartedSpeakingFrame(), VADUserStoppedSpeakingFrame()]
    frames += _answered(listener) + silence(0.7) + speech(1.2) + silence(1.0)
    down = run_listener(frames, stt, listener=listener)
    assert transcriptions(down) == ["que horas são?"]


def test_wake_message_says_when_a_conversation_is_open():
    stt = FakeTranscriber(["Thyx, que horas são?", "Tix, que horas são?"])
    listener = make_listener(stt)
    frames = speech(1.8) + silence(1.0) + _answered(listener) + silence(0.7)
    down = run_listener(frames, stt, listener=listener)
    last = [m for m in msgs(down) if m["type"] == "wake"][-1]
    assert last["conversation"] is True and last["state"] == "hearing"


def test_conversation_can_be_turned_off():
    stt = FakeTranscriber(["Thyx, que horas são?", "Tix, que horas são?", "E amanhã?"])
    listener = make_listener(stt, conversation_secs=0.0)
    frames = speech(1.8) + silence(1.0) + _answered(listener) + silence(0.7) + speech(1.2) + silence(1.0)
    down = run_listener(frames, stt, listener=listener)
    assert transcriptions(down) == ["que horas são?"] and states(down) == ["thinking"]
