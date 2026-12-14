"""Settings of the wake name: the switch and the learned spellings in data_dir/wake.json.

Light on purpose: importing this module does not import pipecat.

wake.json: {"version": 1, "enabled": true, "learned": ["cheeks"],
            "calibrated_at": "2026-12-14T15:00:00", "samples": [{"prompted": "...", "unprompted": "..."}]}
A missing or broken file means the defaults. ASSISTENTE_WAKE=off turns the name off whatever
the file says.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from voice.wake import DENY_LEARNED, GREETINGS, MAX_GREETINGS, tokens, variants_for, whisper_prompt

FILE_NAME = "wake.json"
VERSION = 1
DEFAULT_NAME = "Thyx"
DEFAULT_FOLLOW_UP_SECS = 6.0
DEFAULT_CONVERSATION_SECS = 10.0  # after an answer, how long it keeps listening without the name
OFF_VALUES = {"off", "0", "false", "no", "nao", "não", "desligado"}
MIN_LEARNED_COUNT = 2
MIN_LEARNED_LENGTH = 3


@dataclass(frozen=True)
class WakeSettings:
    enabled: bool
    name: str
    variants: frozenset[str]
    learned: tuple[str, ...]
    calibrated_at: str | None
    prompt: str
    confirm: bool = True
    pre_roll_secs: float = 1.2
    head_secs: float = 2.0
    follow_up_secs: float = DEFAULT_FOLLOW_UP_SECS
    conversation_secs: float = DEFAULT_CONVERSATION_SECS
    max_question_secs: float = 30.0
    resume_delay_secs: float = 0.5
    vad_confidence: float = 0.7
    vad_start_secs: float = 0.2
    vad_stop_secs: float = 0.8
    vad_min_volume: float = 0.6
    calibration_samples: int = 5

    @property
    def calibrated(self) -> bool:
        return self.calibrated_at is not None


def _path(data_dir: Path) -> Path:
    return Path(data_dir) / FILE_NAME


def _read(data_dir: Path) -> dict:
    """The file's fields that have the right type; {} when it is missing or broken."""
    try:
        raw = json.loads(_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    data: dict = {}
    if isinstance(raw.get("enabled"), bool):
        data["enabled"] = raw["enabled"]
    learned = raw.get("learned")
    if isinstance(learned, list) and all(isinstance(item, str) for item in learned):
        data["learned"] = learned
    if isinstance(raw.get("calibrated_at"), str):
        data["calibrated_at"] = raw["calibrated_at"]
    samples = raw.get("samples")
    if isinstance(samples, list) and all(isinstance(item, dict) for item in samples):
        data["samples"] = samples
    return data


def _write(data_dir: Path, data: dict) -> None:
    """Write wake.json atomically: a temporary file in the same folder, then a swap."""
    folder = Path(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": VERSION,
        "enabled": data.get("enabled", True),
        "learned": list(data.get("learned", [])),
        "calibrated_at": data.get("calibrated_at"),
        "samples": list(data.get("samples", [])),
    }
    fd, tmp = tempfile.mkstemp(prefix=".wake-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2)
        os.replace(tmp, _path(folder))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _float(value: str | None, default: float) -> float:
    try:
        number = float(value) if value not in (None, "") else default
    except ValueError:
        return default
    return number if number > 0 else default


def _conversation_secs(value: str | None) -> float:
    """Seconds of silence that end a conversation; "0" or "off" turns conversations off."""
    if value is not None and value.strip().lower() in OFF_VALUES | {"0"}:
        return 0.0
    return _float(value, DEFAULT_CONVERSATION_SECS)


def load_wake_settings(data_dir: Path, assistant_name: str, env: Mapping[str, str] = os.environ) -> WakeSettings:
    data = _read(data_dir)
    name = (assistant_name or "").strip() or DEFAULT_NAME
    switch = (env.get("ASSISTENTE_WAKE") or "").strip().lower()
    enabled = data.get("enabled", True) and switch not in OFF_VALUES
    learned = tuple(data.get("learned", []))
    extra = [part for part in (env.get("ASSISTENTE_WAKE_VARIANTS") or "").split(",") if part.strip()]
    return WakeSettings(
        enabled=enabled,
        name=name,
        variants=variants_for(name, learned, extra),
        learned=learned,
        calibrated_at=data.get("calibrated_at"),
        prompt=whisper_prompt(name),
        follow_up_secs=_float(env.get("ASSISTENTE_WAKE_FOLLOW_UP_SECS"), DEFAULT_FOLLOW_UP_SECS),
        conversation_secs=_conversation_secs(env.get("ASSISTENTE_WAKE_CONVERSATION_SECS")),
    )


def save_enabled(data_dir: Path, enabled: bool) -> None:
    data = _read(data_dir)
    data["enabled"] = bool(enabled)
    _write(data_dir, data)


def save_calibration(data_dir: Path, learned: Sequence[str], samples: Sequence[dict], when: str) -> None:
    data = _read(data_dir)
    data["learned"] = list(learned)
    data["samples"] = [dict(sample) for sample in samples]
    data["calibrated_at"] = when
    _write(data_dir, data)


def _candidate(text: str | None) -> str | None:
    """The word where the name would be: the first one after at most two greetings."""
    words = tokens(text or "")
    start = 0
    while start < len(words) - 1 and start < MAX_GREETINGS and words[start] in GREETINGS:
        start += 1
    return words[start] if words else None


def learn_variants(
    samples: Sequence[tuple[str, str | None]],
    known: Collection[str] | None = None,
) -> list[str]:
    """Spellings Whisper repeated for the name: in at least 2 transcripts, 3 letters or more,
    not already known and not a common word. Most frequent first."""
    known = variants_for(DEFAULT_NAME) if known is None else known
    counts: Counter[str] = Counter()
    for prompted, unprompted in samples:
        for text in (prompted, unprompted):
            word = _candidate(text)
            if word:
                counts[word] += 1
    return [
        word
        for word, count in counts.most_common()
        if count >= MIN_LEARNED_COUNT
        and len(word.replace("'", "")) >= MIN_LEARNED_LENGTH
        and word not in known
        and word not in DENY_LEARNED
    ]
