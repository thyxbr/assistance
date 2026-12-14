"""The assistant's voice: Piper (pt-BR) running inside the voice process.

`create_tts` never downloads anything by itself; `python -m voice.tts` does, once.
"""

import struct
import sys
import time
import wave
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from piper_tts import PiperVoice, download_voices
from pipecat.services.piper.tts import PiperTTSService
from pipecat.services.tts_service import TTSService

from voice.settings import VENV_PYTHON
from voice.speech_text import clean_for_speech

DEFAULT_VOICE = "pt_BR-faber-medium"
DEFAULT_PHRASE = "Paramos na escolha da fonte para o servo. Quer continuar de onde parou?"


def voices_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "models" / "piper"


def _voice_files(data_dir: Path, voice: str) -> tuple[Path, Path]:
    folder = voices_dir(data_dir)
    return folder / f"{voice}.onnx", folder / f"{voice}.onnx.json"


def voice_ready(data_dir: Path, voice: str = DEFAULT_VOICE) -> bool:
    return all(p.is_file() for p in _voice_files(data_dir, voice))


def ensure_voice(data_dir: Path, voice: str = DEFAULT_VOICE) -> Path:
    """Return the voice's .onnx path, downloading it (about 63 MB) if it is missing."""
    model, _ = _voice_files(data_dir, voice)
    if voice_ready(data_dir, voice):
        return model
    folder = voices_dir(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        download_voices.download_voice(voice, folder)
    except Exception as exc:
        raise RuntimeError(
            f"Não consegui baixar a voz '{voice}'. Verifique a conexão com a internet "
            f"e rode de novo, na pasta do projeto: {VENV_PYTHON} -m voice.tts ({exc})"
        ) from exc
    if not voice_ready(data_dir, voice):
        raise RuntimeError(
            f"O download da voz '{voice}' terminou, mas os arquivos não estão em {folder}. "
            f"Rode de novo, na pasta do projeto: {VENV_PYTHON} -m voice.tts"
        )
    return model


def _require_voice(data_dir: Path, voice: str) -> None:
    if not voice_ready(data_dir, voice):
        raise RuntimeError(
            f"A voz '{voice}' ainda não foi baixada para {voices_dir(data_dir)}. "
            f"Na pasta do projeto, rode uma vez: {VENV_PYTHON} -m voice.tts"
        )


async def _speakable(text: str, text_type: str) -> str:
    return clean_for_speech(text)


def create_tts(
    data_dir: Path,
    *,
    voice: str = DEFAULT_VOICE,
    length_scale: float | None = None,
    **kwargs,
) -> TTSService:
    """A pipecat TTS service speaking `voice`; all text goes through clean_for_speech."""
    _require_voice(data_dir, voice)
    settings = PiperTTSService.Settings(voice=voice)
    if length_scale is not None:
        settings.length_scale = length_scale
    transforms = list(kwargs.pop("text_transforms", None) or [])
    transforms.append(("*", _speakable))
    return PiperTTSService(
        download_dir=voices_dir(data_dir),
        settings=settings,
        text_transforms=transforms,
        **kwargs,
    )


def _peak(pcm: bytes) -> int:
    samples = struct.unpack(f"<{len(pcm) // 2}h", pcm[: len(pcm) // 2 * 2])
    return max((abs(s) for s in samples), default=0)


def _synthesize(text: str, data_dir: Path, out_path: Path, voice: str) -> dict:
    """Synthesize `text` into a WAV file and measure it."""
    _require_voice(data_dir, voice)
    model, _ = _voice_files(data_dir, voice)
    started = time.perf_counter()
    piper_voice = PiperVoice.load(model)
    loaded = time.perf_counter()
    rate = piper_voice.config.sample_rate
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    first = None
    frames = 0
    peak = 0
    with wave.open(str(out_path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        for chunk in piper_voice.synthesize(clean_for_speech(text)):
            if first is None:
                first = time.perf_counter()
            pcm = chunk.audio_int16_bytes
            wav.writeframes(pcm)
            frames += len(pcm) // 2
            peak = max(peak, _peak(pcm))
    done = time.perf_counter()
    return {
        "load": loaded - started,
        "first": (first if first is not None else done) - loaded,
        "total": done - loaded,
        "audio": frames / rate,
        "peak": peak,
    }


def synthesize_wav(
    text: str, data_dir: Path, out_path: Path, *, voice: str = DEFAULT_VOICE
) -> float:
    """Write `text` spoken to a WAV file; returns the seconds spent synthesizing."""
    return _synthesize(text, data_dir, out_path, voice)["total"]


def main(argv: Sequence[str] | None = None) -> int:
    from brain.config import load_config

    args = list(sys.argv[1:] if argv is None else argv)
    phrase = " ".join(args) or DEFAULT_PHRASE
    data_dir = load_config().data_dir
    try:
        if not voice_ready(data_dir):
            print(f"Baixando a voz {DEFAULT_VOICE} (cerca de 63 MB)...")
        ensure_voice(data_dir)
        out = data_dir / "tmp" / f"tts-{datetime.now():%Y%m%d-%H%M%S}.wav"
        stats = _synthesize(phrase, data_dir, out, DEFAULT_VOICE)
    except RuntimeError as exc:
        print(exc)
        return 1
    print(f"Frase: {phrase}")
    print(f"Carregar a voz: {stats['load']:.2f} s")
    print(f"Tempo até o primeiro áudio: {stats['first']:.2f} s")
    print(f"Tempo total: {stats['total']:.2f} s")
    print(f"Duração do áudio: {stats['audio']:.2f} s")
    print(f"Volume de pico: {stats['peak']} de 32767")
    print(f"Arquivo: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
