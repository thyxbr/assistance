import json
import subprocess
import sys

from voice.wake import whisper_prompt
from voice.wake_config import (
    WakeSettings,
    learn_variants,
    load_wake_settings,
    save_calibration,
    save_enabled,
)


def test_defaults_without_a_file(tmp_path):
    s = load_wake_settings(tmp_path, "Thyx", env={})
    assert s.enabled and "cheeks" in s.variants and s.learned == () and s.prompt == whisper_prompt("Thyx")
    assert s.name == "Thyx" and s.calibrated_at is None and s.confirm and s.follow_up_secs == 6.0
    assert (s.pre_roll_secs, s.head_secs, s.vad_stop_secs, s.calibration_samples) == (1.2, 2.0, 0.8, 5)


def test_env_off_beats_the_file(tmp_path):
    save_enabled(tmp_path, True)
    assert not load_wake_settings(tmp_path, "Thyx", env={"ASSISTENTE_WAKE": "off"}).enabled


def test_disabled_in_the_file_stays_disabled(tmp_path):
    save_enabled(tmp_path, False)
    assert not load_wake_settings(tmp_path, "Thyx", env={}).enabled
    save_enabled(tmp_path, True)
    assert load_wake_settings(tmp_path, "Thyx", env={}).enabled


def test_broken_file_falls_back_to_defaults(tmp_path):
    (tmp_path / "wake.json").write_text("{nope", encoding="utf-8")
    assert load_wake_settings(tmp_path, "Thyx", env={}).enabled


def test_file_with_wrong_types_falls_back_to_defaults(tmp_path):
    (tmp_path / "wake.json").write_text('{"enabled": "yes", "learned": "cheeks", "calibrated_at": 3}', encoding="utf-8")
    s = load_wake_settings(tmp_path, "Thyx", env={})
    assert s.enabled and s.learned == () and s.calibrated_at is None


def test_follow_up_window_from_the_environment(tmp_path):
    assert load_wake_settings(tmp_path, "Thyx", env={"ASSISTENTE_WAKE_FOLLOW_UP_SECS": "4.5"}).follow_up_secs == 4.5
    assert load_wake_settings(tmp_path, "Thyx", env={"ASSISTENTE_WAKE_FOLLOW_UP_SECS": "x"}).follow_up_secs == 6.0


def test_learns_what_whisper_repeats_and_skips_common_words():
    samples = [("Thyx.", "Tíquiz."), ("Thyx.", "Tíquiz!"), ("Que?", "Tia."), ("Tia.", "Tia."), ("Zyx.", "Kicks.")]
    assert learn_variants(samples) == ["tiquiz"]          # "tia" is denied; "kicks" appeared only once


def test_learning_skips_short_words_and_missing_transcripts():
    samples = [("Ti.", None), ("Ti.", None), ("Oi, Tíquis.", None), ("Tiquis", "")]
    assert learn_variants(samples) == ["tiquis"]


def test_calibration_round_trip(tmp_path):
    save_calibration(tmp_path, ["tiquiz"], [{"prompted": "Thyx.", "unprompted": "Tíquiz."}], "2026-12-14T15:00:00")
    s = load_wake_settings(tmp_path, "Thyx", env={"ASSISTENTE_WAKE_VARIANTS": "tiquis, Tíkis"})
    assert {"tiquiz", "tiquis", "tikis"} <= s.variants and s.calibrated_at == "2026-12-14T15:00:00"
    assert s.learned == ("tiquiz",)
    data = json.loads((tmp_path / "wake.json").read_text(encoding="utf-8"))
    assert data["version"] == 1 and data["enabled"] is True and data["samples"][0]["unprompted"] == "Tíquiz."
    assert [p.name for p in tmp_path.iterdir()] == ["wake.json"]   # no temporary file left behind


def test_calibration_keeps_the_switch_and_the_switch_keeps_the_calibration(tmp_path):
    save_enabled(tmp_path, False)
    save_calibration(tmp_path, ["tiquiz"], [], "2026-12-14T15:00:00")
    save_enabled(tmp_path, False)
    s = load_wake_settings(tmp_path, "Thyx", env={})
    assert not s.enabled and "tiquiz" in s.variants


def test_settings_are_frozen(tmp_path):
    s = load_wake_settings(tmp_path, "Thyx", env={})
    assert isinstance(s, WakeSettings)
    try:
        s.enabled = False  # type: ignore[misc]
    except Exception:
        return
    raise AssertionError("WakeSettings must be frozen")


def test_importing_does_not_import_pipecat():
    code = "import sys, voice.wake_config; print('pipecat' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def test_conversation_window_defaults_to_ten_seconds_and_can_be_turned_off(tmp_path):
    assert load_wake_settings(tmp_path, "Thyx", env={}).conversation_secs == 10.0
    assert load_wake_settings(tmp_path, "Thyx", env={"ASSISTENTE_WAKE_CONVERSATION_SECS": "15"}).conversation_secs == 15.0
    assert load_wake_settings(tmp_path, "Thyx", env={"ASSISTENTE_WAKE_CONVERSATION_SECS": "0"}).conversation_secs == 0.0
    assert load_wake_settings(tmp_path, "Thyx", env={"ASSISTENTE_WAKE_CONVERSATION_SECS": "off"}).conversation_secs == 0.0
