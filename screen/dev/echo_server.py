"""Development-only voice server stand-in for checking the screen's WebRTC client.

It speaks the screen <-> voice-server contract (protocol version 1) without Whisper,
Piper or the brain: while the push-to-talk key is held it records the microphone; on
release it answers with a canned transcript and reply and plays the recording back as
the assistant's voice, so the orb has real remote audio to react to.

Run with the project's Python (never imports voice/ or brain/):
    %LOCALAPPDATA%\\Assistente\\venv\\Scripts\\python.exe screen\\dev\\echo_server.py [--port 8766]
Token: ASSISTENTE_TOKEN, else <ASSISTENTE_DATA_DIR or %LOCALAPPDATA%\\Assistente>\\token.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import secrets
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Header, HTTPException, Request
from loguru import logger
from pipecat.frames.frames import (
    Frame,
    InputAudioRawFrame,
    InputTransportMessageFrame,
    OutputAudioRawFrame,
    OutputTransportMessageUrgentFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.request_handler import SmallWebRTCRequest, SmallWebRTCRequestHandler
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
from pipecat.workers.runner import WorkerRunner

CHUNK_SECONDS = 0.02


def load_token() -> str:
    token = os.environ.get("ASSISTENTE_TOKEN", "").strip()
    if token:
        return token
    data_dir = Path(os.environ.get("ASSISTENTE_DATA_DIR") or Path(os.environ["LOCALAPPDATA"]) / "Assistente")
    return (data_dir / "token").read_text(encoding="utf-8").strip()


class EchoProtocol(FrameProcessor):
    """Answers ptt/stop/confirm messages and echoes the recorded mic audio as the reply voice."""

    def __init__(self, stats: dict, **kwargs):
        super().__init__(**kwargs)
        self._stats = stats
        self._held = False
        self._recording: list[InputAudioRawFrame] = []
        self._reply_task: asyncio.Task | None = None

    async def send(self, message: dict) -> None:
        self._stats["sent"].append(message.get("type"))
        await self.push_frame(OutputTransportMessageUrgentFrame(message=message))

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            self._stats["audio_frames"] += 1
            self._stats["sample_rate"] = frame.sample_rate
            if self._held:
                self._recording.append(frame)
            return
        if isinstance(frame, InputTransportMessageFrame):
            await self._on_message(frame.message)
            return
        await self.push_frame(frame, direction)

    async def _on_message(self, message) -> None:
        if not isinstance(message, dict):
            return
        self._stats["received"].append(message)
        logger.info(f"mensagem da tela: {message}")
        kind = message.get("type")
        if kind == "ptt" and message.get("state") == "down":
            self._cancel_reply()
            self._held = True
            self._recording = []
            await self.send({"type": "state", "state": "listening"})
        elif kind == "ptt" and message.get("state") == "up" and self._held:
            self._held = False
            self._reply_task = asyncio.create_task(self._reply(list(self._recording)))
        elif kind == "stop":
            self._cancel_reply()
            await self.send({"type": "state", "state": "idle"})
        elif kind == "confirm":
            text = "Confirmado (eco)." if message.get("accept") else "Cancelado (eco)."
            await self.send({"type": "notice", "level": "info", "text": text})

    def _cancel_reply(self) -> None:
        if self._reply_task and not self._reply_task.done():
            self._reply_task.cancel()

    async def _reply(self, recording: list[InputAudioRawFrame]) -> None:
        await asyncio.sleep(0.35)
        await self.send({"type": "state", "state": "thinking"})
        seconds = sum(len(f.audio) / (2 * f.num_channels * f.sample_rate) for f in recording)
        await self.send({"type": "transcript", "text": f"teste de eco com {seconds:.1f} segundos de áudio"})
        await asyncio.sleep(0.5)
        await self.send({
            "type": "reply",
            "text": "Vou repetir o que ouvi.",
            "project": None,
            "panel": {"title": "Teste de eco", "markdown": f"Recebi **{len(recording)}** quadros de áudio."},
            "sources": [],
            "pending": None,
            "needs_photo": False,
            "warning": None,
        })
        await self.send({"type": "state", "state": "speaking"})
        started = time.monotonic()
        for f in recording:
            await self.push_frame(OutputAudioRawFrame(audio=f.audio, sample_rate=f.sample_rate, num_channels=f.num_channels))
        self._stats["echoed_frames"] += len(recording)
        await asyncio.sleep(max(0.5, seconds - (time.monotonic() - started)))
        await self.send({"type": "state", "state": "idle"})


def create_app(token: str, assistant: str = "Assistente") -> FastAPI:
    app = FastAPI()
    handler = SmallWebRTCRequestHandler()
    sessions: dict[str, asyncio.Task] = {}
    stats = {"audio_frames": 0, "echoed_frames": 0, "sample_rate": None, "received": [], "sent": [], "connections": 0}
    app.state.stats = stats

    def check(authorization: str) -> None:
        if not secrets.compare_digest(authorization, f"Bearer {token}"):
            raise HTTPException(status_code=401, detail="token inválido")

    async def run_session(connection) -> None:
        transport = SmallWebRTCTransport(
            webrtc_connection=connection,
            params=TransportParams(audio_in_enabled=True, audio_out_enabled=True),
        )
        proto = EchoProtocol(stats)
        worker = PipelineWorker(
            Pipeline([transport.input(), proto, transport.output()]),
            idle_timeout_secs=None,
            enable_rtvi=False,
        )

        @transport.event_handler("on_client_connected")
        async def on_connected(_transport, _client):
            stats["connections"] += 1
            logger.info("tela conectada")
            await worker.queue_frames([
                OutputTransportMessageUrgentFrame(message={"type": "hello", "version": 1, "assistant": assistant, "project": None}),
                OutputTransportMessageUrgentFrame(message={"type": "state", "state": "idle"}),
            ])

        @transport.event_handler("on_client_disconnected")
        async def on_disconnected(_transport, _client):
            logger.info("tela desconectada")
            await worker.cancel()

        runner = WorkerRunner(handle_sigint=False)
        await runner.add_workers(worker)
        await runner.run()

    @app.get("/health")
    async def health():
        return {"ok": True, "brain": False, "stt": False, "tts": False}

    @app.get("/dev/stats")
    async def dev_stats(authorization: str = Header(default="")):
        check(authorization)
        return stats

    @app.post("/api/offer")
    async def offer(request: Request, authorization: str = Header(default="")):
        check(authorization)
        body = await request.json()
        if not body.get("pc_id"):
            for task in sessions.values():
                task.cancel()
            sessions.clear()
            await handler.close()

        async def on_connection(connection):
            sessions[connection.pc_id] = asyncio.create_task(run_session(connection))

        return await handler.handle_web_request(
            SmallWebRTCRequest(sdp=body["sdp"], type=body["type"], pc_id=body.get("pc_id"),
                               restart_pc=body.get("restart_pc")),
            on_connection,
        )

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Servidor de eco para conferir a tela (só desenvolvimento).")
    parser.add_argument("--port", type=int, default=int(os.environ.get("ASSISTENTE_VOICE_PORT", "8766")))
    args = parser.parse_args()
    app = create_app(load_token())
    print(f"Servidor de eco em http://127.0.0.1:{args.port}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
