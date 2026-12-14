"""Find secrets in text and replace them before anything is stored."""

from __future__ import annotations

import re

REMOVED = "[segredo removido]"

_KEYS = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16})"
)

# "senha: x", "password=x", "minha senha é x", "token: x"
_LABELED = re.compile(
    r"(?i)\b(senha|password|token)(\s*[:=]\s*|\s+é\s+)(\"[^\"]*\"|'[^']*'|\S+)"
)

_CPF = re.compile(r"(?<![\d.-])\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?![\d.-])")
_CARD = re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])")


def _cpf_is_valid(candidate: str) -> bool:
    digits = [int(c) for c in candidate if c.isdigit()]
    if len(digits) != 11 or len(set(digits)) == 1:
        return False
    for size in (9, 10):
        total = sum(d * w for d, w in zip(digits[:size], range(size + 1, 1, -1)))
        check = total * 10 % 11 % 10
        if check != digits[size]:
            return False
    return True


def _luhn_is_valid(candidate: str) -> bool:
    digits = [int(c) for c in candidate if c.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def redact(text: str) -> str:
    text = _KEYS.sub(REMOVED, text)
    text = _LABELED.sub(lambda m: m.group(1) + m.group(2) + REMOVED, text)
    text = _CARD.sub(lambda m: REMOVED if _luhn_is_valid(m.group()) else m.group(), text)
    text = _CPF.sub(lambda m: REMOVED if _cpf_is_valid(m.group()) else m.group(), text)
    return text
