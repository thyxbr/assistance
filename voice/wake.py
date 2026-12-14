"""The wake rule: does a transcript start with the assistant's name?

Pure text functions, no audio and no pipecat. Text is compared normalized: lowercase,
no accents, only letters, digits and apostrophes. The name only counts as the first word,
after at most two greetings ("Oi, Thyx", "E aí, Thyx"); in the middle of a sentence it
never wakes the assistant.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Iterable
from dataclasses import dataclass

# How Whisper (large-v3-turbo) writes "Thyx" said by the Piper voice, with and without the
# prompt (measured on 14/12/2026). Real words seen once were left out on purpose: cheats,
# cheaps, chips, kicks, tick, tique, chique.
BUILTIN_VARIANTS = (
    "thyx", "thix", "tix", "tyx", "tiks", "ticks", "tics", "chix", "chicks", "cheeks",
    "chiques", "tiques", "chikis", "chiquis", "tchikis", "cheekies", "kikis",
)
DEFAULT_NAME = "thyx"
GREETINGS = frozenset({
    "oi", "ola", "ei", "hey", "o", "e", "ai", "opa", "ok", "bom", "boa", "dia", "tarde", "noite",
})
MAX_GREETINGS = 2
# Never learned by the calibration: common words that would make the assistant wake by itself.
DENY_LEARNED = frozenset({
    "que", "oi", "ola", "sim", "nao", "tchau", "isso", "tia", "tio", "fix", "fixe", "pix", "mix",
    "xis", "chi", "seis", "dez", "diz", "fiz", "quis", "tique", "chique", "the", "kiss", "peace",
    "beijo", "see",
})

_WORD = re.compile(r"[\w']+")
_NOT_ALLOWED = re.compile(r"[^a-z0-9']")
_LEADING_PUNCTUATION = " \t\r\n,.;:!?-–—…\"'"


@dataclass(frozen=True)
class WakeMatch:
    matched: bool
    variant: str | None = None
    rest: str = ""  # the original text after the name, without leading punctuation


NO_MATCH = WakeMatch(False, None, "")


def whisper_prompt(name: str) -> str:
    """The hint given to Whisper. It must not end with the name: on pure noise, prompts that
    end with the name make Whisper answer just the name."""
    return f"{name}. Oi, {name}. {name}, pode falar."


def normalize_word(word: str) -> str:
    decomposed = unicodedata.normalize("NFKD", word.lower())
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _NOT_ALLOWED.sub("", plain)


def _words(text: str) -> list[tuple[str, int]]:
    """(normalized word, end offset in the original text) for every word of the text."""
    words = []
    for found in _WORD.finditer(text or ""):
        word = normalize_word(found.group())
        if word.strip("'"):
            words.append((word, found.end()))
    return words


def tokens(text: str) -> list[str]:
    """The normalized words of a text (a hyphen separates words)."""
    return [word for word, _ in _words(text)]


def match_wake(text: str, variants: Collection[str]) -> WakeMatch:
    words = _words(text)
    start = 0
    while start < len(words) and start < MAX_GREETINGS and words[start][0] in GREETINGS:
        if words[start][0] in variants:
            break
        start += 1
    if start >= len(words) or words[start][0] not in variants:
        return NO_MATCH
    variant = words[start][0]
    last = start
    while last + 1 < len(words) and words[last + 1][0] in variants:
        last += 1  # "Thyx, Thyx, que horas são?"
    rest = text[words[last][1]:].lstrip(_LEADING_PUNCTUATION).strip()
    return WakeMatch(True, variant, rest)


def decide(prompted: str, unprompted: str | None, variants: Collection[str]) -> WakeMatch:
    """The prompted transcript must start with the name; when the unprompted one is given,
    it must too (the prompt alone pulls "Fix", "Tia" or "Pix" towards the name)."""
    first = match_wake(prompted, variants)
    if not first.matched or unprompted is None:
        return first
    if not match_wake(unprompted, variants).matched:
        return NO_MATCH
    return first


def strip_name(text: str, variants: Collection[str]) -> str:
    """Drop greetings and the name from the start; a text without the name is kept as it is."""
    match = match_wake(text, variants)
    return match.rest if match.matched else text


def variants_for(name: str, learned: Iterable[str] = (), extra: Iterable[str] = ()) -> frozenset[str]:
    own = "".join(tokens(name))
    found = {own} if own else set()
    if own == DEFAULT_NAME:
        found.update(BUILTIN_VARIANTS)
    for spelling in [*learned, *extra]:
        word = "".join(tokens(spelling or ""))
        if word:
            found.add(word)
    return frozenset(found)


# -- ending a conversation ------------------------------------------------------------------

_END_FILLERS = frozenset({"ok", "okay", "ta", "beleza", "entao", "bom", "certo", "pronto", "tudo", "bem", "e", "era"})
_END_THANKS = frozenset({"obrigado", "obrigada", "valeu", "brigado", "brigada"})
_END_PHRASES = frozenset({
    "encerrar", "encerra", "encerre", "pode encerrar", "encerrar conversa", "encerra conversa",
    "encerrar a conversa", "encerra a conversa", "pode encerrar a conversa", "fim", "fim da conversa",
    "tchau", "tchau tchau", "ate mais", "ate logo", "ate depois",
    "so isso", "e so isso", "era so isso", "por enquanto e so", "por hoje e so",
    "pode parar", "para", "chega", "pode dormir", "vai dormir", "dormir",
})


_END_VERBS = frozenset({
    "encerrar", "encerra", "encerre", "encerramos", "terminar", "termina", "termine", "terminamos",
    "finalizar", "finaliza", "finalize", "finalizamos", "parar", "pare", "paramos", "desligar", "desliga",
    "desligue",
})
_END_SMALL = frozenset({
    "vamos", "pode", "podemos", "podes", "vou", "quero", "queria", "gostaria", "de", "a", "o", "as", "os",
    "conversa", "dialogo", "papo", "assunto", "por", "enquanto", "agora", "hoje", "aqui", "ja", "ta", "bom",
    "entao", "ok", "okay", "beleza", "pronto", "certo", "favor", "isso", "e", "so", "assim", "mesmo",
    "voce", "essa", "esta", "nossa", "tudo", "bem", "era", "eu", "acho", "que", "da", "do", "mais",
})


def is_end_phrase(text: str) -> bool:
    """True when the whole sentence only asks to end the conversation ("pode encerrar",
    "tchau, obrigado", "valeu"). A sentence that goes on to ask something is not one."""
    words = tokens(text)
    while words and words[-1] in _END_THANKS:
        words.pop()
    thanked = len(words) < len(tokens(text))
    while words and words[0] in _END_FILLERS and " ".join(words) not in _END_PHRASES:
        words.pop(0)
    if not words:
        return thanked
    if " ".join(words) in _END_PHRASES:
        return True
    # A free sentence: an ending verb, and nothing else but small words ("vamos encerrar por enquanto").
    return any(w in _END_VERBS for w in words) and all(w in _END_VERBS or w in _END_SMALL for w in words)
