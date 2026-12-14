import pytest

from voice.wake import (
    BUILTIN_VARIANTS,
    DENY_LEARNED,
    GREETINGS,
    decide,
    match_wake,
    strip_name,
    tokens,
    variants_for,
    whisper_prompt,
)

V = variants_for("Thyx")


@pytest.mark.parametrize("text,rest", [
    ("Thyx, que horas são?", "que horas são?"),
    ("Cheeks.", ""),
    ("Oi, Thyx. Que horas são?", "Que horas são?"),
    ("E aí, Thyx, tudo bem?", "tudo bem?"),
    ("Thyx, Thyx, que horas são?", "que horas são?"),
    ("Chikis para.", "para."),
    ("Thyx quanto é 15% de 200.", "quanto é 15% de 200."),
])
def test_name_at_the_start_wakes(text, rest):
    match = match_wake(text, V)
    assert match.matched and match.rest == rest


@pytest.mark.parametrize("text", [
    "Eu acho que o Thyx não entendeu.", "Ontem eu falei com o Tix sobre isso.", "Que horas são?",
    "Chique demais esse lugar.", "Fix, que horas são?", "Oi, tudo bem, Thyx?", "", "Cheats.",
])
def test_everything_else_does_not(text):
    assert not match_wake(text, V).matched


def test_at_most_two_greetings_before_the_name():
    assert match_wake("Bom dia, Thyx.", V).matched
    assert not match_wake("Oi, oi, oi, Thyx.", V).matched


def test_match_reports_the_variant():
    assert match_wake("Tia? Não. Cheeks, oi.", V).matched is False
    assert match_wake("Cheeks, oi.", V).variant == "cheeks"


def test_confirmation_without_the_prompt_must_agree():
    assert not decide("Thyx, que horas são?", "Fix que horas são.", V).matched   # the prompt pulled "Fix" into "Thyx"
    assert decide("Thyx, que horas são?", "Tix, que horas são?", V).rest == "que horas são?"
    assert decide("Thyx.", None, V).matched                                       # confirmation turned off
    assert not decide("Que horas são?", "Thyx, que horas são?", V).matched


def test_other_names_do_not_get_the_thyx_spellings():
    assert "cheeks" not in variants_for("Lia") and "lia" in variants_for("Lia")


def test_learned_and_extra_spellings_are_normalized():
    variants = variants_for("Thyx", learned=["Tíquiz"], extra=[" Tíkis ", ""])
    assert {"thyx", "tiquiz", "tikis"} <= variants and "" not in variants


def test_prompt_never_ends_with_the_name():
    assert not whisper_prompt("Thyx").rstrip(".!? ").endswith("Thyx")
    assert whisper_prompt("Thyx") == "Thyx. Oi, Thyx. Thyx, pode falar."


def test_tokens_are_normalized():
    assert tokens("Olá, Thyx-Tix! É 15% d'água") == ["ola", "thyx", "tix", "e", "15", "d'agua"]


def test_strip_name_removes_greetings_and_repeated_names():
    assert strip_name("Oi, Thyx, Thyx. Que dia é hoje?", V) == "Que dia é hoje?"
    assert strip_name("Que dia é hoje?", V) == "Que dia é hoje?"


def test_constants_follow_the_contract():
    assert "thyx" in BUILTIN_VARIANTS and "chique" not in BUILTIN_VARIANTS and "cheats" not in BUILTIN_VARIANTS
    assert {"oi", "ola", "bom", "noite"} <= GREETINGS
    assert {"tia", "fix", "pix", "tique"} <= DENY_LEARNED


import pytest as _pytest

from voice.wake import is_end_phrase


@_pytest.mark.parametrize("text", [
    "Encerrar.", "pode encerrar", "Encerra a conversa.", "Tchau!", "Tchau, obrigado.", "Obrigado.",
    "Ok, obrigado!", "Valeu.", "É só isso.", "Era só isso, obrigada.", "Pode parar.", "Chega.",
    "Até mais.", "Pode dormir.", "Beleza, valeu.",
    "Vamos encerrar por enquanto.", "Pode encerrar a conversa, por favor.", "Quero encerrar.",
    "Vamos terminar por hoje.", "Ok, pode desligar.", "Pode finalizar, obrigado.", "Encerrar o diálogo agora.",
    "Já podemos encerrar.", "Por hoje é só.",
])
def test_stop_phrases(text):
    assert is_end_phrase(text)


@_pytest.mark.parametrize("text", [
    "", "Obrigado, e quanto é dois mais dois?", "Para onde eu vou amanhã?", "Encerrar o projeto Casa",
    "Tchau é como se fala adeus?", "Que horas são?", "Chega de chuva amanhã?",
    "Desliga a luz da sala.", "Vamos terminar o circuito?", "Como encerrar um programa travado?",
    "Quero parar de fumar.",
])
def test_not_stop_phrases(text):
    assert not is_end_phrase(text)
