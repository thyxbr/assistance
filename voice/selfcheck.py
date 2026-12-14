"""End-to-end check of the voice path without a microphone: python -m voice.selfcheck.

An aiortc client plays the part of the screen: it connects by WebRTC, holds the push-to-talk
key, plays a question synthesized by Piper as its microphone, releases the key and checks that
the transcript, the reply and audible audio come back. Prints the time from releasing the key
to the first sound of the answer.

  python -m voice.selfcheck                 voice server started here, with a canned brain (no cost)
  python -m voice.selfcheck --real-brain    the running voice server (assistente-tela or assistente-voz)
                                            and the real brain: one real question to Claude
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import fractions
import json
import secrets
import socket
import sys
import time
import wave
from pathlib import Path

import httpx
import numpy as np

QUESTION = "Que dia é hoje?"
LOUD_RMS = 300.0  # 16-bit sample units
RATE = 48000
FRAME_SECS = 0.02
HOLD_EXTRA_SECS = 0.4  # keep the key down a bit after the question, like a person


class CannedBrain:
    """Answers without Claude, for the default (free) check."""

    def __init__(self):
        self.sent = []

    async def health(self):
        return True

    async def start_conversation(self):
        return 1

    async def send(self, conversation_id, text, image=None):
        self.sent.append(text)
        return {
            "text": "Ouvi você direitinho. Este é um teste da voz do assistente.",
            "project": None,
            "panel": {"title": "Teste", "markdown": f"Você disse: **{text}**"},
            "sources": [], "pending": None, "needs_photo": False, "warning": None,
        }

    async def answer_pending(self, pending_id, accept):
        return accept

    async def end_conversation(self, conversation_id):
        pass

    async def close(self):
        pass


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _read_wav_48k(path: Path) -> bytes:
    """16-bit mono PCM at 48 kHz (linear resampling is enough for speech)."""
    with wave.open(str(path)) as w:
        rate, channels = w.getframerate(), w.getnchannels()
        samples = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    samples = samples.astype(np.float64)
    if rate != RATE:
        n = int(len(samples) * RATE / rate)
        samples = np.interp(np.linspace(0, len(samples) - 1, n), np.arange(len(samples)), samples)
    return np.clip(samples, -32768, 32767).astype("<i2").tobytes()


def _make_track():
    import av
    from aiortc import MediaStreamTrack

    class MicTrack(MediaStreamTrack):
        """A microphone that is silent until play() gets some PCM."""

        kind = "audio"

        def __init__(self):
            super().__init__()
            self._pcm = b""
            self._start = None
            self._sent = 0
            self.samples = int(RATE * FRAME_SECS)

        def play(self, pcm: bytes) -> None:
            self._pcm = pcm

        @property
        def playing(self) -> bool:
            return bool(self._pcm)

        async def recv(self):
            if self._start is None:
                self._start = time.monotonic()
            self._sent += self.samples
            delay = self._start + self._sent / RATE - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            size = self.samples * 2
            chunk, self._pcm = self._pcm[:size], self._pcm[size:]
            frame = av.AudioFrame(format="s16", layout="mono", samples=self.samples)
            frame.planes[0].update(chunk.ljust(size, b"\0"))
            frame.sample_rate = RATE
            frame.pts = self._sent
            frame.time_base = fractions.Fraction(1, RATE)
            return frame

    return MicTrack()


async def converse(voice_url: str, token: str, question_pcm: bytes, timeout: float = 90.0) -> dict:
    """Connect like the screen, ask one question, and measure what comes back."""
    from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription

    result = {"messages": [], "first_sound_after_release": None, "loud_frames": 0, "error": None}
    messages: asyncio.Queue = asyncio.Queue()
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    mic = _make_track()
    pc.addTrack(mic)  # first: media line 0
    channel = pc.createDataChannel("assistente", ordered=True)
    opened = asyncio.Event()
    released_at = {"t": None}
    tasks: list[asyncio.Task] = []

    @channel.on("open")
    def on_open():
        opened.set()

    @channel.on("message")
    def on_message(data):
        if isinstance(data, str):
            try:
                message = json.loads(data)
            except ValueError:
                return
            result["messages"].append(message)
            messages.put_nowait(message)

    async def listen(track):
        while True:
            try:
                frame = await track.recv()
            except Exception:  # noqa: BLE001 - the track ended
                return
            samples = frame.to_ndarray().astype(np.float64)
            rms = float(np.sqrt(np.mean(samples**2))) if samples.size else 0.0
            if rms > LOUD_RMS and released_at["t"] is not None:
                result["loud_frames"] += 1
                if result["first_sound_after_release"] is None:
                    result["first_sound_after_release"] = time.monotonic() - released_at["t"]

    @pc.on("track")
    def on_track(track):
        if track.kind == "audio":
            tasks.append(asyncio.ensure_future(listen(track)))

    async def ping():
        while True:
            await asyncio.sleep(1)
            if channel.readyState == "open":
                channel.send("ping")

    async def wait_for(predicate, seconds, start=0):
        """The first message from index `start` on that matches, waiting up to `seconds`."""
        deadline = time.monotonic() + seconds
        while True:
            for message in result["messages"][start:]:
                if predicate(message):
                    return message
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            try:
                await asyncio.wait_for(messages.get(), left)
            except asyncio.TimeoutError:
                return None

    def send(message):
        channel.send(json.dumps(message))

    try:
        await pc.setLocalDescription(await pc.createOffer())  # aiortc gathers ICE here
        async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
            r = await client.post(
                voice_url + "/api/offer",
                json={"sdp": pc.localDescription.sdp, "type": "offer"},
                headers={"Authorization": f"Bearer {token}"},
            )
            r.raise_for_status()
            answer = r.json()
        await pc.setRemoteDescription(RTCSessionDescription(sdp=answer["sdp"], type=answer["type"]))
        await asyncio.wait_for(opened.wait(), 15)
        tasks.append(asyncio.ensure_future(ping()))
        if not await wait_for(lambda m: m.get("type") == "state" and m.get("state") == "idle", 15):
            raise RuntimeError("o servidor não mandou 'hello' e 'idle' depois de conectar")

        asked = len(result["messages"])
        send({"type": "ptt", "state": "down"})
        mic.play(question_pcm)
        while mic.playing:
            await asyncio.sleep(0.05)
        await asyncio.sleep(HOLD_EXTRA_SECS)
        send({"type": "ptt", "state": "up"})
        released_at["t"] = time.monotonic()

        reply = await wait_for(lambda m: m.get("type") in ("reply", "notice"), timeout, asked)
        if reply is None or reply.get("type") == "notice":
            raise RuntimeError(f"sem resposta: {reply}")
        if not await wait_for(lambda m: m.get("state") == "speaking", 30, asked):
            raise RuntimeError("a voz não começou a falar")
        spoke = next(i for i, m in enumerate(result["messages"]) if i >= asked and m.get("state") == "speaking")
        if not await wait_for(lambda m: m.get("state") == "idle", timeout, spoke):
            raise RuntimeError("a fala não terminou")
        await asyncio.sleep(0.3)
    except Exception as e:  # noqa: BLE001
        result["error"] = f"{type(e).__name__}: {e}"
    finally:
        for task in tasks:
            task.cancel()
        await pc.close()
    return result


async def _run_local(settings, question_pcm: bytes) -> dict:
    """A voice server in this process, with the real Whisper and Piper and a canned brain."""
    import uvicorn

    from voice.server import create_voice_app, shared_tts_factory
    from voice.stt import WhisperServerSTT

    token = secrets.token_urlsafe(16)
    port = _free_port()
    local = dataclasses.replace(settings, token=token, voice_port=port)
    brain = CannedBrain()
    app = create_voice_app(
        local,
        stt_factory=lambda: WhisperServerSTT(base_url=local.whisper_url),
        tts_factory=shared_tts_factory(local.data_dir, local.piper_voice),
        brain=brain,
    )
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    serving = asyncio.ensure_future(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    try:
        result = await converse(local.voice_url, token, question_pcm)
    finally:
        server.should_exit = True
        await serving
    result["brain_received"] = brain.sent
    return result


def _report(result: dict, question: str) -> bool:
    types = [m.get("type") for m in result["messages"]]
    transcript = next((m["text"] for m in result["messages"] if m.get("type") == "transcript"), None)
    reply = next((m for m in result["messages"] if m.get("type") == "reply"), None)
    notices = [m["text"] for m in result["messages"] if m.get("type") == "notice"]
    print(f"Pergunta tocada: {question}")
    print(f"Transcrição: {transcript!r}")
    if reply:
        print(f"Resposta falada: {reply['text']!r}")
        if reply.get("panel"):
            print(f"Painel: {reply['panel']['title']!r} ({len(reply['panel']['markdown'])} caracteres)")
    if notices:
        print(f"Avisos: {notices}")
    print(f"Mensagens recebidas: {types}")
    first = result["first_sound_after_release"]
    print(f"Quadros de áudio audível: {result['loud_frames']}")
    if first is not None:
        print(f"Tempo entre soltar a tecla e o primeiro som: {first:.2f} s")
    if result["error"]:
        print(f"Erro: {result['error']}")
    ok = bool(transcript) and reply is not None and bool(reply.get("text")) and first is not None and not result["error"]
    print("RESULTADO: " + ("tudo certo." if ok else "falhou."))
    return ok


def main(argv=None) -> int:
    from voice.settings import INSTALL_VOICE_HINT, load_voice_settings
    from voice.tts import synthesize_wav, voice_ready
    from voice.whisper_server import WhisperServer, WhisperServerError

    parser = argparse.ArgumentParser(description="Conversa de teste com o servidor de voz, sem microfone.")
    parser.add_argument("--real-brain", action="store_true",
                        help="usa o servidor de voz que já está rodando e o cérebro de verdade (gasta uma pergunta)")
    parser.add_argument("--pergunta", default=QUESTION, help=f"frase falada (padrão: {QUESTION!r})")
    args = parser.parse_args(argv)

    settings = load_voice_settings()
    if not voice_ready(settings.data_dir, settings.piper_voice):
        print(f"A voz do Piper não está instalada. {INSTALL_VOICE_HINT}")
        return 1
    wav_path = settings.data_dir / "tmp" / "selfcheck-pergunta.wav"
    synthesize_wav(args.pergunta, settings.data_dir, wav_path, voice=settings.piper_voice)
    pcm = _read_wav_48k(wav_path)

    if args.real_brain:
        if not settings.token:
            print("Não achei o token do cérebro.")
            return 1
        try:
            health = httpx.get(settings.voice_url + "/health", timeout=5, trust_env=False).json()
        except httpx.HTTPError:
            print(f"O servidor de voz não respondeu em {settings.voice_url}. Abra antes: assistente-tela --sem-janela")
            return 1
        print(f"Servidor de voz: {health}")
        result = asyncio.run(converse(settings.voice_url, settings.token, pcm))
        return 0 if _report(result, args.pergunta) else 1

    whisper = None
    from voice.server import whisper_health

    if not asyncio.run(whisper_health(settings.whisper_url)):
        whisper = WhisperServer(settings.whisper_exe, settings.whisper_model, port=settings.whisper_port,
                                log_path=settings.logs_dir / "whisper.log")
        print("Ligando o whisper-server...", flush=True)
        try:
            whisper.start()
        except WhisperServerError as e:
            print(f"Erro: {e}")
            return 1
    try:
        result = asyncio.run(_run_local(settings, pcm))
    finally:
        if whisper is not None:
            whisper.stop()
    print(f"O cérebro de teste recebeu: {result.get('brain_received')}")
    return 0 if _report(result, args.pergunta) else 1


if __name__ == "__main__":
    sys.exit(main())
