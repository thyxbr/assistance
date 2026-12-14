"""Turn the assistant's text into something that sounds right when spoken.

This is defence in depth: in voice mode the brain already asks the model for short,
plain sentences, but anything can arrive (markdown, links, units, emojis). Pure
functions only, no pipecat import, so it is fast and easy to test.

Rules that only exist because Piper (espeak-ng, pt-BR) reads them wrong, checked
with PiperVoice.phonemize: units are spelled as letters ("5 V" -> "cinco vê"),
"R$ 10,50" is not read as money, "3.5" loses its decimal point, "&" becomes "é".
Plain integers, decimals with a comma, "%", dates and fractions are read fine by
Piper itself, so they only get minimal handling.
"""

import re

_CODE_PHRASE = "Tem um trecho de código aqui."
_STOP_RE = re.compile(r"""[.!?…:;]["”')\]]*$""")

_PANEL_RE = re.compile(r"<painel\b[^>]*>.*?</painel\s*>", re.I | re.S)
_PANEL_OPEN_RE = re.compile(r"<painel\b.*$", re.I | re.S)
_PANEL_CLOSE_RE = re.compile(r"</painel\s*>", re.I)
_FENCE_RE = re.compile(r"```.*?```", re.S)
_FENCE_OPEN_RE = re.compile(r"```.*$", re.S)
_INLINE_CODE_RE = re.compile(r"`([^`\n]*)`")
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)\s]*\)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)\s]*\)")
_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>]+", re.I)
_URL_TRAIL = ".,;:!?)]}\"'”"

_HR_RE = re.compile(r"^(?:-{3,}|\*{3,}|_{3,})$")
_TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?$")
_HEADING_RE = re.compile(r"^#{1,6}\s+")
_BULLET_RE = re.compile(r"^[-*+•]\s+")
_NUMBERED_RE = re.compile(r"^\d{1,2}[.)]\s+")
_QUOTE_RE = re.compile(r"^>+\s?")

_EMPHASIS_RES = [
    (re.compile(r"\*{3}(?=\S)(.+?)(?<=\S)\*{3}", re.S), r"\1"),
    (re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", re.S), r"\1"),
    (re.compile(r"\*(?=[^\s*])(.+?)(?<=[^\s*])\*", re.S), r"\1"),
    (re.compile(r"(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)", re.S), r"\1"),
    (re.compile(r"(?<!\w)_(?=[^\s_])(.+?)(?<=[^\s_])_(?!\w)", re.S), r"\1"),
    (re.compile(r"~~(.+?)~~", re.S), r"\1"),
]
_STRAY_STARS_RE = re.compile(r"\*{2,}")

_EMOJI_RE = re.compile(
    "[\U0001f000-\U0001faff☀-➿⬀-⯿⌀-⏿"
    "︀-️‍⃣©®™]"
)

_THOUSANDS_RE = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{3})+(?!\.?\d)")
_DECIMAL_DOT_RE = re.compile(r"(?<![\d.])(\d+)\.(\d{1,2}|\d{4,})(?!\.?\d)")

_MONEY_RE = re.compile(
    r"(R\$|US\$)\s?(\d+)(?:,(\d{1,2}))?(?:\s+(mil|milhão|milhões|bilhão|bilhões)\b)?"
)
_CURRENCIES = {"R$": ("real", "reais"), "US$": ("dólar", "dólares")}

_TIME_RE = re.compile(r"(?<![\w:.,])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])")
_HOUR_H_RE = re.compile(r"(?<![\w.,])(\d{1,2})h(\d{2})?(?!\w)")
_PERCENT_RE = re.compile(r"(?<![\w.,])(\d+(?:,\d+)?)\s?%")

# unit -> (singular, plural). Case matters: "V" is volt, "v" is not.
_UNITS = {
    "km/h": ("quilômetro por hora", "quilômetros por hora"),
    "mAh": ("miliampère-hora", "miliampères-hora"),
    "V": ("volt", "volts"),
    "mV": ("milivolt", "milivolts"),
    "kV": ("quilovolt", "quilovolts"),
    "A": ("ampère", "ampères"),
    "mA": ("miliampère", "miliampères"),
    "W": ("watt", "watts"),
    "mW": ("miliwatt", "miliwatts"),
    "kW": ("quilowatt", "quilowatts"),
    "Hz": ("hertz", "hertz"),
    "kHz": ("quilohertz", "quilohertz"),
    "MHz": ("megahertz", "megahertz"),
    "GHz": ("gigahertz", "gigahertz"),
    "Ω": ("ohm", "ohms"),
    "kΩ": ("quilo-ohm", "quilo-ohms"),
    "MΩ": ("megaohm", "megaohms"),
    "°C": ("grau Celsius", "graus Celsius"),
    "°F": ("grau Fahrenheit", "graus Fahrenheit"),
    "mm": ("milímetro", "milímetros"),
    "cm": ("centímetro", "centímetros"),
    "m": ("metro", "metros"),
    "km": ("quilômetro", "quilômetros"),
    "kg": ("quilograma", "quilogramas"),
    "ms": ("milissegundo", "milissegundos"),
    "KB": ("quilobyte", "quilobytes"),
    "kB": ("quilobyte", "quilobytes"),
    "MB": ("megabyte", "megabytes"),
    "GB": ("gigabyte", "gigabytes"),
    "TB": ("terabyte", "terabytes"),
}
_UNIT_RE = re.compile(
    r"(?<![\w.,])(\d+(?:,\d+)?)\s?("
    + "|".join(re.escape(u) for u in sorted(_UNITS, key=len, reverse=True))
    + r")(?!\w)"
)

_FEMININE_HOURS = {1: "uma", 2: "duas"}


def _ensure_stop(piece: str) -> str:
    piece = piece.rstrip()
    if piece and not _STOP_RE.search(piece):
        piece += "."
    return piece


def _url_to_host(match: re.Match) -> str:
    url = match.group(0)
    trail = ""
    while url and url[-1] in _URL_TRAIL:
        trail = url[-1] + trail
        url = url[:-1]
    host = re.sub(r"^https?://", "", url, flags=re.I)
    host = re.split(r"[/?#]", host, maxsplit=1)[0]
    host = host.rsplit("@", 1)[-1]
    host = re.sub(r":\d+$", "", host)
    host = re.sub(r"^www\.", "", host, flags=re.I)
    return host + trail


def _structure(text: str) -> str:
    """Turn headings, bullets, quotes and tables into short sentences."""
    parts: list[str] = []
    for raw in text.split("\n"):
        line = raw.strip()
        if not line or _HR_RE.match(line):
            if parts:
                parts[-1] = _ensure_stop(parts[-1])
            continue
        structural = False
        if line.startswith("|") and line.count("|") >= 2:
            if _TABLE_SEP_RE.match(line):
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            line = ", ".join(c for c in cells if c)
            structural = True
        else:
            for rx in (_HEADING_RE, _BULLET_RE, _NUMBERED_RE, _QUOTE_RE):
                stripped = rx.sub("", line, count=1)
                if stripped != line:
                    line = stripped.strip()
                    structural = True
                    break
        if not line:
            continue
        parts.append(_ensure_stop(line) if structural else line)
    return " ".join(parts)


def _money(match: re.Match) -> str:
    symbol, whole, cents, scale = match.groups()
    singular, plural = _CURRENCIES[symbol]
    amount = int(whole)
    cents_n = int(cents.ljust(2, "0")) if cents else 0
    if scale:
        of = " de" if scale.lower().startswith(("milh", "bilh")) else ""
        return f"{whole} {scale}{of} {plural}"
    out = []
    if amount or not cents_n:
        out.append(f"{amount} {singular if amount == 1 else plural}")
    if cents_n:
        out.append(f"{cents_n} {'centavo' if cents_n == 1 else 'centavos'}")
    return " e ".join(out)


def _hour_word(hour: int) -> str:
    return _FEMININE_HOURS.get(hour, str(hour))


def _clock(hour: int, minute: int) -> str:
    if minute == 0:
        return f"{_hour_word(hour)} {'hora' if hour == 1 else 'horas'}"
    return f"{_hour_word(hour)} e {minute}"


def _time(match: re.Match) -> str:
    return _clock(int(match.group(1)), int(match.group(2)))


def _hour_h(match: re.Match) -> str:
    hour = int(match.group(1))
    if hour > 23:
        return match.group(0)
    return _clock(hour, int(match.group(2) or 0))


def _unit(match: re.Match) -> str:
    number, unit = match.groups()
    singular, plural = _UNITS[unit]
    is_one = re.fullmatch(r"1(?:,0+)?", number) is not None
    return f"{number} {singular if is_one else plural}"


def clean_for_speech(text: str) -> str:
    """Return `text` as plain, speakable Portuguese. Plain sentences come out unchanged."""
    if not text:
        return ""
    # Things that must never be read: the written panel and code.
    text = _PANEL_RE.sub(" ", text)
    text = _PANEL_OPEN_RE.sub(" ", text)
    text = _PANEL_CLOSE_RE.sub(" ", text)
    text = _FENCE_RE.sub(f"\n{_CODE_PHRASE}\n", text)
    text = _FENCE_OPEN_RE.sub(f"\n{_CODE_PHRASE}\n", text)
    text = _INLINE_CODE_RE.sub(r"\1", text).replace("`", "")
    # Links keep their text; bare addresses become the site name.
    text = _IMAGE_RE.sub(r"\1", text)
    text = _LINK_RE.sub(r"\1", text)
    text = _URL_RE.sub(_url_to_host, text)
    # Markdown structure and emphasis.
    text = _structure(text)
    for rx, repl in _EMPHASIS_RES:
        text = rx.sub(repl, text)
    text = _STRAY_STARS_RE.sub("", text)
    text = _EMOJI_RE.sub("", text)
    # What Piper reads wrong.
    text = _THOUSANDS_RE.sub(lambda m: m.group(0).replace(".", ""), text)
    text = _DECIMAL_DOT_RE.sub(r"\1,\2", text)
    text = _MONEY_RE.sub(_money, text)
    text = _TIME_RE.sub(_time, text)
    text = _HOUR_H_RE.sub(_hour_h, text)
    text = _UNIT_RE.sub(_unit, text)
    text = _PERCENT_RE.sub(r"\1 por cento", text)
    text = re.sub(r"\s*&\s*", " e ", text)
    # Whitespace.
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    return text.strip()
