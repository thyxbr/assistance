from voice.wake import BUILTIN_VARIANTS, match_wake
from voice.wake_check import phrases


def test_false_alarm_phrases_include_real_words_that_are_accepted_spellings():
    """Accepted spellings that are real words ("Chiques", "Tiques") must be measured as false alarms."""
    other = phrases("Thyx")["other"]
    assert "Chiques demais esses lugares." in other
    assert "Tiques nervosos são comuns." in other
    starts = {p for p in other if match_wake(p, BUILTIN_VARIANTS).matched}
    assert {"Chiques demais esses lugares.", "Tiques nervosos são comuns."} <= starts
