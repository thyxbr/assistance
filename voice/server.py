"""The voice server (assistente-voz): WebRTC from the screen, Whisper, the brain and Piper.

Per connection of the screen:
  transport.input() -> PushToTalkGate -> WakeListener -> WhisperServerSTT -> AssistantBridge -> Piper
  -> transport.output()
The WakeListener (voice/wake_listener.py) hands a question that starts with the name to the bridge
as a TranscriptionFrame; WhisperServerSTT lets it through untouched (it only transcribes the
segments the push-to-talk gate opens).
Routes (127.0.0.1 only): GET /health, POST /api/offer, POST /api/photo. Everything except /health
needs the brain's token.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import sys
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from loguru import logger
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.request_handler import SmallWebRTCRequest, SmallWebRTCRequestHandler
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
from pipecat.workers.runner import WorkerRunner

from voice.announcer import Announcer
from voice.bridge import AssistantBridge
from voice.ptt import PushToTalkGate, Session
from voice.settings import INSTALL_VOICE_HINT, VoiceSettings, load_voice_settings
from voice.wake_config import WakeSettings, load_wake_settings
from voice.wake_listener import Transcribe, WakeListener

MAX_PHOTO_BYTES = 10 * 1024 * 1024
JPEG_MAGIC = b"\xff\xd8\xff"
AUDIO_IN_RATE = 16000
AUDIO_OUT_RATE = 24000
STOP_TIMEOUT = 5.0


async def whisper_health(url: str) -> bool:
    try:
        async with httpx.AsyncClient(timeout=2.0, trust_env=False) as client:
            return (await client.get(url + "/health")).status_code == 200
    except httpx.HTTPError:
        return False


@dataclass
class SessionParts:
    """The processors of one connection of the screen, between transport.input() and output()."""

    session: Session
    gate: PushToTalkGate
    listener: WakeListener | None
    stt: object
    bridge: AssistantBridge
    tts: object
    announcer: Announcer

    def processors(self) -> list:
        middle = [self.gate] + ([self.listener] if self.listener is not None else [])
        return [*middle, self.stt, self.bridge, self.tts]


def build_session(
    settings: VoiceSettings,
    *,
    stt,
    tts,
    brain,
    vad=None,
    transcribe: Transcribe | None = None,
    wake_settings: WakeSettings | None = None,
) -> SessionParts:
    """One connection's processors. Without a voice detector and a transcribe, only the key works."""
    session = Session()
    listener = None
    if vad is not None and transcribe is not None:
        listener = WakeListener(
            session,
            settings=wake_settings or load_wake_settings(settings.data_dir, settings.assistant_name),
            transcribe=transcribe,
            vad=vad,
            data_dir=settings.data_dir,
        )
    bridge = AssistantBridge(session, brain, assistant_name=settings.assistant_name)
    return SessionParts(
        session=session,
        gate=PushToTalkGate(session),
        listener=listener,
        stt=stt,
        bridge=bridge,
        tts=tts,
        announcer=Announcer(bridge, brain, session, listener=listener),
    )


def ptt_stt(settings: VoiceSettings):
    """The push-to-talk speech-to-text, with the name as a hint so Whisper writes it right."""
    from voice.stt import WhisperServerSTT
    from voice.wake import whisper_prompt

    return WhisperServerSTT(base_url=settings.whisper_url, prompt=whisper_prompt(settings.assistant_name))


async def greet(parts: SessionParts) -> None:
    """The screen connected: hello (protocol version 2), idle, the wake state, the waiting count
    (said aloud when there are notices waiting), then the notices start being announced."""
    await parts.bridge.start_session()
    if parts.listener is not None:
        await parts.listener.announce()
    await parts.announcer.on_connect()
    parts.announcer.start()


class ActiveSession:
    """The one screen connected right now."""

    def __init__(self, connection, worker: PipelineWorker, bridge: AssistantBridge, announcer: Announcer | None = None):
        self.connection = connection
        self.worker = worker
        self.bridge = bridge
        self.announcer = announcer
        self.task: asyncio.Task | None = None


class VoiceSessions:
    def __init__(self):
        self.active: ActiveSession | None = None

    @property
    def bridge(self):
        return self.active.bridge if self.active is not None else None


def create_voice_app(
    settings: VoiceSettings,
    *,
    stt_factory: Callable[[], object],
    tts_factory: Callable[[], object],
    brain,
    stt_check: Callable[[], Awaitable[bool]] | None = None,
    tts_check: Callable[[], Awaitable[bool]] | None = None,
    vad_factory: Callable[[], object] | None = None,
    transcribe: Transcribe | None = None,
) -> FastAPI:
    """vad_factory gives each session its own voice detector (one cannot be reused after its
    pipeline ends); with it and transcribe, the session listens for the name."""
    handler = SmallWebRTCRequestHandler()
    wake_available = vad_factory is not None and transcribe is not None
    sessions = VoiceSessions()

    async def default_stt_check() -> bool:
        return await whisper_health(settings.whisper_url)

    async def default_tts_check() -> bool:
        return True  # the voice is loaded before the app is created

    stt_check = stt_check or default_stt_check
    tts_check = tts_check or default_tts_check

    async def stop_active() -> None:
        active, sessions.active = sessions.active, None
        if active is not None:
            await active.worker.cancel()
            if active.task is not None:
                with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError, Exception):
                    await asyncio.wait_for(asyncio.shield(active.task), STOP_TIMEOUT)
        await handler.close()

    async def run_session(active: ActiveSession) -> None:
        runner = WorkerRunner(handle_sigint=False)
        await runner.add_workers(active.worker)
        try:
            await runner.run()
        except Exception:
            logger.exception("Voice session failed")
        finally:
            if active.announcer is not None:
                await active.announcer.stop()
            await active.bridge.end_session()
            if sessions.active is active:
                sessions.active = None
            logger.info("Sessão de voz encerrada")

    async def on_connection(connection) -> None:
        transport = SmallWebRTCTransport(
            webrtc_connection=connection,
            params=TransportParams(audio_in_enabled=True, audio_out_enabled=True),
        )
        parts = build_session(
            settings,
            stt=stt_factory(),
            tts=tts_factory(),
            brain=brain,
            vad=vad_factory() if wake_available else None,
            transcribe=transcribe if wake_available else None,
        )
        bridge = parts.bridge
        pipeline = Pipeline([transport.input(), *parts.processors(), transport.output()])
        worker = PipelineWorker(
            pipeline,
            params=PipelineParams(audio_in_sample_rate=AUDIO_IN_RATE, audio_out_sample_rate=AUDIO_OUT_RATE),
            idle_timeout_secs=None,
            enable_rtvi=False,
        )
        started = asyncio.Event()

        @worker.event_handler("on_pipeline_started")
        async def on_started(_worker, _frame):
            started.set()

        @transport.event_handler("on_client_connected")
        async def on_connected(_transport, _client):
            logger.info("Tela conectada")
            try:
                await asyncio.wait_for(started.wait(), 10)
            except asyncio.TimeoutError:
                logger.warning("Pipeline did not start in time")
            await greet(parts)

        @transport.event_handler("on_client_disconnected")
        async def on_disconnected(_transport, _client):
            logger.info("Tela desconectada")
            await parts.announcer.stop()
            await worker.cancel()

        active = ActiveSession(connection, worker, bridge, parts.announcer)
        sessions.active = active
        active.task = asyncio.create_task(run_session(active))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        await stop_active()
        with contextlib.suppress(Exception):
            await brain.close()
        close = getattr(transcribe, "close", None)
        if close is not None:
            with contextlib.suppress(Exception):
                await close()

    app = FastAPI(title="Servidor de voz do assistente", lifespan=lifespan)
    app.state.voice = sessions
    app.state.settings = settings

    def require_token(authorization: str = Header(default="")) -> None:
        scheme, _, given = authorization.partition(" ")
        ok = bool(settings.token) and scheme.lower() == "bearer"
        if not ok or not secrets.compare_digest(given.encode(), settings.token.encode()):
            raise HTTPException(status_code=401, detail="Token inválido.")

    auth = [Depends(require_token)]

    @app.get("/health")
    async def health():
        brain_ok, stt_ok, tts_ok = await asyncio.gather(brain.health(), stt_check(), tts_check())
        wake = wake_available and load_wake_settings(settings.data_dir, settings.assistant_name).enabled
        return {"ok": True, "brain": bool(brain_ok), "stt": bool(stt_ok), "tts": bool(tts_ok), "wake": bool(wake)}

    @app.post("/api/offer", dependencies=auth)
    async def offer(request: Request):
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict) or not isinstance(body.get("sdp"), str) or body.get("type") != "offer":
            raise HTTPException(status_code=400, detail="Oferta WebRTC inválida.")
        pc_id = body.get("pc_id") or None
        if not pc_id:
            await stop_active()  # one session at a time: a new screen replaces the old one
        answer = await handler.handle_web_request(
            SmallWebRTCRequest(sdp=body["sdp"], type="offer", pc_id=pc_id, restart_pc=bool(body.get("restart_pc"))),
            on_connection,
        )
        return answer

    @app.post("/api/photo", dependencies=auth, status_code=202)
    async def photo(image: UploadFile = File(...), text: str = Form(default="Aqui está a foto.")):
        bridge = sessions.bridge
        if bridge is None:
            raise HTTPException(status_code=409, detail="Nenhuma tela conectada.")
        data = await image.read(MAX_PHOTO_BYTES + 1)
        if len(data) > MAX_PHOTO_BYTES:
            raise HTTPException(status_code=413, detail="Foto maior que 10 MB.")
        if not data.startswith(JPEG_MAGIC):
            raise HTTPException(status_code=415, detail="A foto precisa ser JPEG.")
        await bridge.handle_photo(data, text.strip()[:2000] or "Aqui está a foto.")
        return JSONResponse({"ok": True}, status_code=202)

    return app


@contextlib.contextmanager
def _reuse_loaded_voice(loaded_voice):
    """While active, PiperTTSService gets the already loaded voice instead of loading it again."""
    import pipecat.services.piper.tts as piper_module

    original = piper_module.PiperVoice

    class _Loaded:
        @staticmethod
        def load(*args, **kwargs):
            return loaded_voice

    piper_module.PiperVoice = _Loaded
    try:
        yield
    finally:
        piper_module.PiperVoice = original


def shared_tts_factory(data_dir: Path, voice: str) -> Callable[[], object]:
    """Loads the Piper voice once, now, and gives each session its own TTS service with it.
    A pipecat processor cannot be reused after its pipeline is cancelled, but the voice can."""
    from voice.tts import create_tts

    first = create_tts(data_dir, voice=voice)
    loaded = first._voice
    spare = [first]

    def factory():
        if spare:
            return spare.pop()
        with _reuse_loaded_voice(loaded):
            return create_tts(data_dir, voice=voice)

    return factory


def silero_factory(wake: WakeSettings) -> Callable[[], object]:
    """A new Silero voice detector per session (one cannot be reused after its pipeline ends)."""
    from pipecat.audio.vad.silero import SileroVADAnalyzer
    from pipecat.audio.vad.vad_analyzer import VADParams

    params = VADParams(
        confidence=wake.vad_confidence,
        start_secs=wake.vad_start_secs,
        stop_secs=wake.vad_stop_secs,
        min_volume=wake.vad_min_volume,
    )
    return lambda: SileroVADAnalyzer(sample_rate=AUDIO_IN_RATE, params=params)


def _setup_logging(settings: VoiceSettings) -> None:
    logger.remove()
    logger.add(sys.stderr, level="INFO")
    logging.basicConfig(level=logging.WARNING)


def main() -> None:
    """assistente-voz: the voice server on 127.0.0.1 (starts the whisper-server if needed)."""
    import uvicorn

    from voice.brain_client import BrainClient
    from voice.stt import WhisperTranscriber
    from voice.tts import voice_ready
    from voice.whisper_server import WhisperServer, WhisperServerError

    settings = load_voice_settings()
    _setup_logging(settings)
    if not settings.token:
        print("Não achei o token do cérebro. Ligue o cérebro uma vez (assistente-cerebro) e tente de novo.")
        sys.exit(1)
    if not voice_ready(settings.data_dir, settings.piper_voice):
        print(f"A voz {settings.piper_voice} não está instalada. {INSTALL_VOICE_HINT}")
        sys.exit(1)

    whisper = None
    if not asyncio.run(whisper_health(settings.whisper_url)):
        whisper = WhisperServer(
            settings.whisper_exe,
            settings.whisper_model,
            port=settings.whisper_port,
            log_path=settings.logs_dir / "whisper.log",
        )
        print("Ligando o whisper-server...", flush=True)
        try:
            whisper.start()
        except WhisperServerError as e:
            print(f"Erro: {e}")
            sys.exit(1)
    try:
        print("Carregando a voz...", flush=True)
        tts_factory = shared_tts_factory(settings.data_dir, settings.piper_voice)
        brain = BrainClient(settings.brain_url, settings.token)
        wake = load_wake_settings(settings.data_dir, settings.assistant_name)
        transcribe = WhisperTranscriber(settings.whisper_url)
        app = create_voice_app(
            settings,
            stt_factory=lambda: ptt_stt(settings),
            tts_factory=tts_factory,
            brain=brain,
            vad_factory=silero_factory(wake),
            transcribe=transcribe,
        )
        print(f"Servidor de voz em {settings.voice_url}. Para parar, aperte Ctrl+C.", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=settings.voice_port, log_level="warning")
    finally:
        if whisper is not None:
            whisper.stop()


if __name__ == "__main__":
    main()
