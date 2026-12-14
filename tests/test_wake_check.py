from voice.wake import BUILTIN_VARIANTS, match_wake
from voice.wake_check import Result, Timer, phrases, report

WORDS = {"Chiques demais esses lugares.", "Tiques nervosos são comuns."}


def test_real_words_that_are_accepted_spellings_are_measured_on_their_own():
    """Accepted spellings that are real words ("Chiques", "Tiques") are measured, apart from the false alarms."""
    groups = phrases("Thyx")
    assert set(groups["words"]) == WORDS and not WORDS & set(groups["other"])
    assert all(match_wake(p, BUILTIN_VARIANTS).matched for p in groups["words"])


def test_the_known_cost_of_real_words_does_not_fail_the_check(capsys):
    results = [Result("question", "Thyx, que horas são?", True, "que horas são?"),
               Result("words", "Tiques nervosos são comuns.", True, "nervosos são comuns."),
               Result("other", "Vou fazer um café.", False, None)]
    assert report(results, Timer()) == 0
    out = capsys.readouterr().out
    assert "Palavras aceitas como nome" in out and "Tiques nervosos" in out
    assert report(results + [Result("other", "Pix.", True, "")], Timer()) == 1
