"""Measure the local Whisper: python -m voice.bench_stt [--wav FILE] [--cpu].

Starts whisper-server, transcribes the same audio 5 times and prints the load time, the
median and worst transcription time, and the text. Without --wav it makes a Portuguese
sentence with the Windows pt-BR voice (System.Speech), or uses whisper.cpp's jfk.wav.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import shutil
import statistics
import subprocess
import sys
import time
import wave
from pathlib import Path

import aiohttp

from brain.config import load_config
from voice.stt import WHISPER_RATE, clean_transcript, transcribe_wav
from voice.whisper_server import (
    WhisperServer,
    WhisperServerError,
    default_exe,
    default_model,
    default_port,
)

SENTENCE = (
    "Oi, assistente. Qual é a previsão do tempo para amanhã em São Paulo, "
    "e o que eu tenho marcado na agenda?"
)


def make_portuguese_wav(out: Path, text: str = SENTENCE) -> bool:
    """Speak `text` with the Windows pt-BR voice into a 16 kHz mono WAV. False if impossible."""
    if sys.platform != "win32":
        return False
    script = (
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -eq 'pt-BR' } "
        "| Select-Object -First 1;"
        "if (-not $v) { exit 3 };"
        "$s.SelectVoice($v.VoiceInfo.Name);"
        "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, "
        "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, "
        "[System.Speech.AudioFormat.AudioChannel]::Mono);"
        "$s.SetOutputToWaveFile($env:BENCH_WAV, $f);"
        "$s.Speak($env:BENCH_TEXT);"
        "$s.Dispose()"
    )
    env = {**__import__("os").environ, "BENCH_WAV": str(out), "BENCH_TEXT": text}
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        env=env,
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        check=False,
    )
    return result.returncode == 0 and out.exists() and out.stat().st_size > 1000


def to_whisper_wav(path: Path, scratch: Path) -> bytes:
    """Return the file as a 16 kHz mono 16-bit WAV, converting it with ffmpeg if needed."""
    data = path.read_bytes()
    try:
        with wave.open(io.BytesIO(data)) as reader:
            if (reader.getframerate(), reader.getnchannels(), reader.getsampwidth()) == (
                WHISPER_RATE,
                1,
                2,
            ):
                return data
    except wave.Error:
        pass
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("Erro: o áudio não está em WAV 16 kHz mono e o ffmpeg não foi encontrado.")
    out = scratch / "bench-16k.wav"
    subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-i", str(path), "-ar", "16000", "-ac", "1",
         "-c:a", "pcm_s16le", str(out)],
        check=True,
    )
    return out.read_bytes()


def wav_seconds(wav: bytes) -> float:
    with wave.open(io.BytesIO(wav)) as reader:
        return reader.getnframes() / reader.getframerate()


async def run_rounds(url: str, wav: bytes, language: str, rounds: int) -> tuple[list[float], str]:
    times, text = [], ""
    async with aiohttp.ClientSession(trust_env=False) as session:
        for _ in range(rounds):
            start = time.perf_counter()
            text = await transcribe_wav(url, wav, language=language, timeout=120, session=session)
            times.append(time.perf_counter() - start)
    return times, text


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Mede o Whisper local.")
    parser.add_argument("--wav", type=Path, help="áudio para transcrever (padrão: frase gerada)")
    parser.add_argument("--cpu", action="store_true", help="roda sem a GPU")
    parser.add_argument("--rounds", type=int, default=5, help="quantas vezes transcrever")
    parser.add_argument("--language", default=None, help="idioma (padrão: pt)")
    parser.add_argument("--port", type=int, default=None, help="porta do whisper-server")
    args = parser.parse_args(argv)

    data_dir = load_config().data_dir
    scratch = data_dir / "tmp"
    scratch.mkdir(parents=True, exist_ok=True)
    exe = default_exe(data_dir)
    language = args.language or "pt"

    if args.wav:
        source = args.wav
    else:
        source = scratch / "bench-pt.wav"
        if make_portuguese_wav(source):
            print("Áudio: frase em português gerada com a voz do Windows.")
        else:
            source = exe.parent / "jfk.wav"
            language = args.language or "en"
            print("Sem voz pt-BR no Windows; usando o jfk.wav do whisper.cpp (inglês).")
    if not source.exists():
        raise SystemExit(f"Erro: não achei o áudio {source}.")
    wav = to_whisper_wav(source, scratch)
    duration = wav_seconds(wav)

    server = WhisperServer(
        exe,
        default_model(data_dir),
        port=args.port or default_port(),
        language=language,
        use_gpu=not args.cpu,
        log_path=data_dir / "logs" / "whisper.log",
    )
    mode = "CPU" if args.cpu else "GPU (Vulkan)"
    print(f"Ligando o whisper-server em modo {mode}...")
    start = time.perf_counter()
    try:
        server.start(timeout=180)
    except WhisperServerError as e:
        raise SystemExit(f"Erro: {e}") from e
    load = time.perf_counter() - start
    try:
        times, text = asyncio.run(run_rounds(server.url, wav, language, args.rounds))
    finally:
        server.stop()

    median, worst = statistics.median(times), max(times)
    print(f"Modo: {mode}")
    print(f"Áudio: {source} ({duration:.1f} s)")
    print(f"Tempo para ligar (carregar o modelo e aquecer): {load:.2f} s")
    print(f"Transcrições: {args.rounds}; mediana {median:.2f} s; pior {worst:.2f} s")
    print(f"Fator de tempo real (mediana / duração): {median / duration:.3f}")
    print(f"Texto reconhecido: {text}")
    cleaned = clean_transcript(text)
    if cleaned != text:
        print(f"Texto depois da limpeza: {cleaned}")


if __name__ == "__main__":
    main()
