"""Real check of the wake name: Piper speaks, the real Silero VAD and whisper-server listen.

    python -m voice.wake_check [--port 18767] [--name Thyx]

Every audio goes through the real WakeListener (the rule of the plan's Contract 1), with the
real SileroVADAnalyzer and the real whisper-server. If no whisper-server answers on the port,
one is started there and stopped at the end. The default port is 18767, never the 8767 of
the running assistant. Audio stays in memory. Exit code 1 on any false alarm, or when the
name followed by a question is recognized less than 90% of the time. Phrases that start with a
real word that is also an accepted spelling ("Tiques nervosos...") are reported apart and do
not fail the check: they are the known cost of accepting those spellings.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

RATE = 16000
FRAME_SAMPLES = 320  # 20 ms
SPEEDS = (0.85, 1.0, 1.2)  # Piper length_scale: faster, normal, slower
LEAD_SECS = 1.5
TAIL_SECS = 2.5
MIN_QUESTION_RATE = 0.9
NOISE_RMS = 250.0


def phrases(name: str) -> dict[str, list[str]]:
    return {
        "alone": [f"{name}.", f"{name}!"],
        "question": [
            f"{name}, que horas são?",
            f"{name}, qual é a previsão do tempo para amanhã?",
            f"{name}, me lembra de treinar às sete.",
            f"{name}, quanto é quinze por cento de duzentos?",
        ],
        "greeting": [f"Oi, {name}, que dia é hoje?", f"Bom dia, {name}. Tudo bem?"],
        "other": [
            "Que horas são?",
            f"Eu acho que o {name} não entendeu.",
            "Ontem eu falei com ele sobre isso.",
            "Vou fazer um café.",
            "Fix, que horas são?",
            "Tia, que horas são?",
            "Pix.",
            "Vixe, que calor.",
            "Xi, esqueci.",
            "Te quis muito bem.",
            "Chique demais esse lugar.",
            "Tique-taque.",
        ],
        # Real words that are also accepted spellings of the name (Piper's "Thyx" is often written
        # "Chiques"): they do wake it. Measured apart, as the known cost of keeping them.
        "words": [
            "Chiques demais esses lugares.",
            "Tiques nervosos são comuns.",
        ],
    }


LABELS = {
    "alone": "Nome sozinho",
    "question": "Nome com pergunta",
    "greeting": "Saudação com nome",
    "other": "Falsos alarmes",
    "words": "Palavras aceitas como nome",
    "noise": "Ruídos (falsos alarmes)",
}


@dataclass
class Result:
    group: str
    text: str
    woke: bool
    question: str | None


@dataclass
class Timer:
    seconds: list[float] = field(default_factory=list)


def to_16k(pcm: bytes, rate: int) -> np.ndarray:
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float64)
    if rate == RATE or samples.size == 0:
        return samples
    duration = samples.size / rate
    target = np.arange(int(duration * RATE)) / RATE
    return np.interp(target, np.arange(samples.size) / rate, samples)


def with_padding(samples: np.ndarray, noise: bool, rng: np.random.Generator) -> bytes:
    lead = np.zeros(int(LEAD_SECS * RATE))
    tail = np.zeros(int(TAIL_SECS * RATE))
    audio = np.concatenate([lead, samples, tail])
    if noise:
        audio = audio + rng.normal(0.0, NOISE_RMS, audio.size)
    return np.clip(audio, -32768, 32767).astype("<i2").tobytes()


def noises(rng: np.random.Generator) -> list[tuple[str, np.ndarray]]:
    t = np.arange(int(2.0 * RATE)) / RATE
    clicks = np.zeros(t.size)
    clicks[:: RATE // 4] = 20000
    beep = np.where((t % 0.5) < 0.15, 8000 * np.sin(2 * np.pi * 1000 * t), 0)
    return [
        ("chiado", rng.normal(0.0, 2000.0, t.size)),
        ("zumbido", 6000 * np.sin(2 * np.pi * 60 * t)),
        ("estalos", clicks),
        ("bipes", beep),
    ]


def synthesize(voice, text: str, speed: float) -> np.ndarray:
    from piper_tts import SynthesisConfig

    chunks = list(voice.synthesize(text, syn_config=SynthesisConfig(length_scale=speed)))
    pcm = b"".join(chunk.audio_int16_bytes for chunk in chunks)
    rate = chunks[0].sample_rate if chunks else voice.config.sample_rate
    return to_16k(pcm, rate)


def make_transcribe(url: str, timer: Timer):
    import aiohttp

    from voice.stt import transcribe_wav

    async def transcribe(wav: bytes, prompt: str | None) -> str:
        started = time.perf_counter()
        for attempt in (1, 2):
            # A fresh connection each time: whisper-server drops idle keep-alive connections.
            try:
                async with aiohttp.ClientSession(trust_env=False) as session:
                    text = await transcribe_wav(url, wav, prompt=prompt, session=session)
                break
            except (aiohttp.ClientOSError, aiohttp.ServerDisconnectedError):
                if attempt == 2:
                    raise
        timer.seconds.append(time.perf_counter() - started)
        return text

    return transcribe


async def listen(pcm: bytes, settings, transcribe) -> tuple[bool, str | None]:
    from pipecat.audio.vad.silero import SileroVADAnalyzer
    from pipecat.frames.frames import InputAudioRawFrame, OutputTransportMessageUrgentFrame, TranscriptionFrame
    from pipecat.tests.utils import SleepFrame, run_test

    from voice.ptt import Session
    from voice.wake_listener import WakeListener

    listener = WakeListener(
        Session(), settings=settings, transcribe=transcribe, vad=SileroVADAnalyzer(sample_rate=RATE)
    )
    step = FRAME_SAMPLES * 2
    frames = [
        InputAudioRawFrame(audio=pcm[i : i + step], sample_rate=RATE, num_channels=1)
        for i in range(0, len(pcm) - step + 1, step)
    ]
    down, _ = await run_test(listener, frames_to_send=frames + [SleepFrame(sleep=1.0)])
    states = [
        f.message.get("state")
        for f in down
        if isinstance(f, OutputTransportMessageUrgentFrame) and f.message.get("type") == "state"
    ]
    texts = [f.text for f in down if isinstance(f, TranscriptionFrame)]
    woke = "listening" in states or bool(texts)
    return woke, (texts[0] if texts else None)


async def run_all(voice, name: str, url: str, timer: Timer) -> list[Result]:
    from voice.wake_config import load_wake_settings

    settings = load_wake_settings(Path(tempfile.gettempdir()) / "wake-check-no-calibration", name, env={})
    transcribe = make_transcribe(url, timer)
    rng = np.random.default_rng(7)
    results: list[Result] = []
    for group, texts in phrases(name).items():
        for text in texts:
            for speed in SPEEDS:
                speech = synthesize(voice, text, speed)
                for noisy in (False, True):
                    woke, question = await listen(with_padding(speech, noisy, rng), settings, transcribe)
                    label = f"{text} (velocidade {speed}{', com chiado' if noisy else ''})"
                    results.append(Result(group, label, woke, question))
    for label, sound in noises(rng):
        woke, question = await listen(with_padding(sound, False, rng), settings, transcribe)
        results.append(Result("noise", label, woke, question))
    return results


def report(results: list[Result], timer: Timer) -> int:
    def count(group: str, ok) -> tuple[int, int]:
        items = [r for r in results if r.group == group]
        return sum(1 for r in items if ok(r)), len(items)

    rows = {
        "alone": count("alone", lambda r: r.woke),
        "question": count("question", lambda r: bool(r.question)),
        "greeting": count("greeting", lambda r: bool(r.question)),
        "other": count("other", lambda r: r.woke),
        "words": count("words", lambda r: r.woke),
        "noise": count("noise", lambda r: r.woke),
    }
    print()
    print(f"{'Caso':<26} {'Resultado':>10}")
    print("-" * 38)
    for key, (hits, total) in rows.items():
        share = f"{100 * hits / total:.0f}%" if total else "-"
        print(f"{LABELS[key]:<26} {hits:>3} de {total:<3} {share:>5}")
    mean = sum(timer.seconds) / len(timer.seconds) if timer.seconds else 0.0
    print(f"{'Conferências no Whisper':<26} {len(timer.seconds):>3}")
    print(f"{'Tempo médio de cada uma':<26} {mean:.2f} s".replace(".", ","))
    misses = [r for r in results if r.group in ("alone", "question", "greeting") and not (r.question or (r.group == "alone" and r.woke))]
    alarms = [r for r in results if r.group in ("other", "noise") and r.woke]
    if misses:
        print("\nNão reconheceu:")
        for r in misses:
            print(f"  - {r.text}")
    if alarms:
        print("\nAcordou sem o nome (falso alarme):")
        for r in alarms:
            print(f"  - {r.text} -> {r.question!r}")
    words = [r for r in results if r.group == "words" and r.woke]
    if words:
        print("\nAcordou com uma palavra de verdade que é grafia aceita do nome (custo conhecido, não reprova):")
        for r in words:
            print(f"  - {r.text} -> {r.question!r}")
    hits, total = rows["question"]
    false_alarms = rows["other"][0] + rows["noise"][0]
    ok = false_alarms == 0 and total > 0 and hits / total >= MIN_QUESTION_RATE
    print("\nResultado: " + ("passou." if ok else "não passou (falso alarme ou nome com pergunta abaixo de 90%)."))
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Conferência do nome de chamada com o Piper e o Whisper de verdade.")
    parser.add_argument("--port", type=int, default=18767, help="porta do whisper-server (padrão 18767)")
    parser.add_argument("--name", default="Thyx", help="nome de chamada (padrão Thyx)")
    args = parser.parse_args(argv)

    from loguru import logger

    logger.remove()
    logger.add(sys.stderr, level="WARNING")

    from piper_tts import PiperVoice

    from brain.config import load_config
    from voice.server import whisper_health
    from voice.settings import DEFAULT_PIPER_VOICE
    from voice.tts import voice_ready, voices_dir
    from voice.whisper_server import WhisperServer, WhisperServerError, default_exe, default_model

    data_dir = load_config().data_dir
    if not voice_ready(data_dir, DEFAULT_PIPER_VOICE):
        print(f"A voz {DEFAULT_PIPER_VOICE} não está instalada. Rode: python -m voice.tts")
        return 1
    url = f"http://127.0.0.1:{args.port}"
    server = None
    if not asyncio.run(whisper_health(url)):
        log = Path(tempfile.mkdtemp(prefix="wake-check-")) / "whisper.log"
        server = WhisperServer(default_exe(data_dir), default_model(data_dir), port=args.port, log_path=log)
        print(f"Ligando um whisper-server na porta {args.port}...", flush=True)
        try:
            server.start()
        except WhisperServerError as e:
            print(f"Erro: {e}")
            return 1
    try:
        print("Carregando a voz do Piper...", flush=True)
        voice = PiperVoice.load(voices_dir(data_dir) / f"{DEFAULT_PIPER_VOICE}.onnx")
        print(f'Conferindo o nome "{args.name}" ({len(SPEEDS)} velocidades, com e sem chiado)...', flush=True)
        timer = Timer()
        started = time.perf_counter()
        results = asyncio.run(run_all(voice, args.name, url, timer))
        print(f"{len(results)} áudios em {time.perf_counter() - started:.0f} s.")
        return report(results, timer)
    finally:
        if server is not None:
            server.stop()
            print("whisper-server desligado.")


if __name__ == "__main__":
    sys.exit(main())
