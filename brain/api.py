"""HTTP routes of the brain, and the assistente-cerebro command."""

from __future__ import annotations

import dataclasses
import logging
import secrets
import sqlite3
import sys
import threading
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, Body, Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel

from brain.chat import ChatEngine
from brain.config import Config, get_api_key, load_config
from brain.embeddings import WARM_UP_TEXT, Embedder, backfill
from brain.maintenance import run_due, status
from brain import notices, routines
from brain.memory import end_conversation, start_conversation
from brain.organizer import organize, organize_pending
from brain.projects import find_project, list_projects
from brain.routine_runner import routine_cost_today
from brain.scheduler import RoutineScheduler
from brain.search import search
from brain.tools import apply_pending

log = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 10 * 1024 * 1024
JPEG_MAGIC = b"\xff\xd8\xff"
TOKEN_FILE = "token"
MAINTENANCE_EVERY = 3600.0  # seconds between checks of what is due
IDLE_BEFORE_CLEANUP = 300.0  # no message for 5 minutes


class NewConversation(BaseModel):
    project: str | None = None


class Answer(BaseModel):
    accept: bool


class MaintenanceRun(BaseModel):
    backup: bool = True
    cleanup: bool = False


class Delivered(BaseModel):
    how: Literal["voice", "screen"]


def load_or_create_token(data_dir: Path) -> str:
    """The token every client must send. Created on the first run."""
    path = Path(data_dir) / TOKEN_FILE
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    path.write_text(token, encoding="utf-8")
    return token


def create_app(
    config: Config,
    db: sqlite3.Connection,
    llm,
    embedder,
    token: str,
    *,
    run_maintenance: bool = False,
    scheduler: RoutineScheduler | None = None,
    clock: Callable[[], datetime] = datetime.now,
) -> FastAPI:
    """run_maintenance starts the hourly backup/cleanup thread. Only main() turns it on.
    scheduler (the routine thread, with its own connection) starts and stops with the app.
    clock: local time of the user's computer, for the chat and the routine routes."""
    engine = ChatEngine(db, llm, embedder, config, clock=clock)
    lock = threading.Lock()  # one user of the database at a time
    activity = {"at": None}  # time.monotonic() of the last message
    stop = threading.Event()

    def is_idle() -> bool:
        return activity["at"] is None or time.monotonic() - activity["at"] >= IDLE_BEFORE_CLEANUP

    def maintenance_once() -> None:
        try:
            with lock:
                run_due(db, llm, embedder, config, idle=is_idle())
        except Exception:
            log.exception("Maintenance failed")

    def organize_one(conversation_id: int) -> None:
        with lock:
            organize(db, llm, embedder, conversation_id, min_similarity=config.min_similarity)

    def startup_work() -> None:
        try:
            # Load the embedding model with the long deadline before the first question,
            # which only waits QUERY_TIMEOUT. Not database work, so outside the lock.
            embedder.documents([WARM_UP_TEXT])
            with lock:
                backfill(db, embedder)
            with lock:
                organize_pending(db, llm, embedder, min_similarity=config.min_similarity)
        except Exception:
            log.exception("Startup work failed")

    def background_work() -> None:
        startup_work()
        if run_maintenance:
            maintenance_once()
            while not stop.wait(MAINTENANCE_EVERY):
                maintenance_once()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        thread = threading.Thread(target=background_work, daemon=True)
        thread.start()
        app.state.maintenance_thread = thread if run_maintenance else None
        if scheduler is not None:
            scheduler.start()
        try:
            yield
        finally:
            stop.set()
            if scheduler is not None:
                scheduler.stop()

    app = FastAPI(title="Assistente", lifespan=lifespan)
    app.state.engine = engine
    app.state.maintenance_thread = None
    app.state.last_activity = lambda: activity["at"]

    def require_token(authorization: str = Header(default="")) -> None:
        scheme, _, given = authorization.partition(" ")
        if scheme.lower() != "bearer" or not secrets.compare_digest(given.encode(), token.encode()):
            raise HTTPException(status_code=401, detail="Token inválido.")

    auth = [Depends(require_token)]

    def conversation_or_404(conversation_id: int) -> None:
        if db.execute("select 1 from conversations where id = ?", (conversation_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail="Conversa não encontrada.")

    @app.get("/health")
    def health():
        # "voice": this brain knows mode=voice (etapa 2); the launcher checks it
        # "routines": this brain has the routine and notice routes (etapa 4)
        return {"ok": True, "embeddings": embedder.query("teste") is not None, "voice": True, "routines": True}

    @app.post("/conversations", dependencies=auth)
    def new_conversation(body: NewConversation | None = Body(default=None)):
        with lock:
            project_id = None
            if body is not None and body.project:
                project = find_project(db, body.project)
                if project is None:
                    raise HTTPException(status_code=404, detail="Projeto não encontrado.")
                project_id = project["id"]
            return {"id": start_conversation(db, project_id)}

    @app.post("/conversations/{conversation_id}/messages", dependencies=auth)
    def send_message(
        conversation_id: int,
        text: str = Form(...),
        image: UploadFile | None = File(default=None),
        mode: Literal["text", "voice"] = Form(default="text"),
    ):
        activity["at"] = time.monotonic()
        image_bytes = None
        if image is not None:
            image_bytes = image.file.read(MAX_IMAGE_BYTES + 1)
            if len(image_bytes) > MAX_IMAGE_BYTES:
                raise HTTPException(status_code=413, detail="Imagem maior que 10 MB.")
            if not image_bytes.startswith(JPEG_MAGIC):
                raise HTTPException(status_code=415, detail="A imagem precisa ser JPEG.")
        with lock:
            conversation_or_404(conversation_id)
            reply = engine.send(conversation_id, text, image_bytes, mode=mode)
        activity["at"] = time.monotonic()  # the reply can take a while
        return dataclasses.asdict(reply)

    @app.post("/conversations/{conversation_id}/end", status_code=202, dependencies=auth)
    def end(conversation_id: int, background: BackgroundTasks):
        with lock:
            conversation_or_404(conversation_id)
            end_conversation(db, conversation_id)
        background.add_task(organize_one, conversation_id)
        return {"ok": True}

    @app.post("/pending/{pending_id}", dependencies=auth)
    def answer_pending(pending_id: str, answer: Answer):
        with lock:
            action = engine.take_pending(pending_id)
            if action is None:
                raise HTTPException(status_code=404, detail="Pedido não encontrado ou expirado.")
            if not answer.accept:
                engine.record_answer(action, "declined")
                return {"done": False}
            try:
                apply_pending(db, action)
            except ValueError as error:
                engine.record_answer(action, str(error))
                raise HTTPException(status_code=409, detail=str(error)) from error
            engine.record_answer(action, "done")
            return {"done": True}

    @app.get("/projects", dependencies=auth)
    def projects():
        with lock:
            return [
                {"id": p["id"], "name": p["name"], "goal": p["goal"], "last_point": p["last_point"],
                 "next_step": p["next_step"]}
                for p in list_projects(db)
            ]

    @app.get("/facts", dependencies=auth)
    def facts(q: str = ""):
        with lock:
            if q:
                hits = search(db, engine.embedder, q, None, min_similarity=config.min_similarity, limit=20, scope="all")
                return [dataclasses.asdict(h) for h in hits]
            rows = db.execute(
                "select f.id, f.text, f.origin, f.created_at, coalesce(p.name, 'Geral') as project "
                "from facts f left join projects p on p.id = f.project_id "
                "where f.valid_to is null order by f.id desc limit 50"
            ).fetchall()
            return [
                {"fact_id": r["id"], "text": r["text"], "project": r["project"], "date": r["created_at"][:10],
                 "origin": r["origin"]}
                for r in rows
            ]

    @app.get("/usage", dependencies=auth)
    def usage():
        with lock:
            return {"month_usd": round(llm.month_cost(), 4), "limit_usd": config.monthly_limit_usd}

    @app.get("/maintenance", dependencies=auth)
    def maintenance_status():
        with lock:
            return status(db, config)

    @app.post("/maintenance/run", dependencies=auth)
    def maintenance_run(body: MaintenanceRun | None = Body(default=None)):
        body = body or MaintenanceRun()
        with lock:
            return run_due(
                db, llm, embedder, config, idle=True, force_backup=body.backup, force_cleanup=body.cleanup
            )

    # Routines and notices. Same lock and connection as every route; the scheduler never
    # takes this lock. These routes are not "activity" for the cleanup.

    @app.get("/routines", dependencies=auth)
    def list_routines(all: str = ""):
        with lock:
            return routines.list_routines(db, include_finished=all.lower() in ("1", "true"), now=clock())

    @app.get("/routines/status", dependencies=auth)
    def routines_status():
        now = clock()
        with lock:
            window = routines.quiet_window(db, config)
            spent = routine_cost_today(db, now)
            return {
                "quiet_hours": {
                    "enabled": window is not None,
                    "start": window[0].strftime("%H:%M") if window else None,
                    "end": window[1].strftime("%H:%M") if window else None,
                    "now_quiet": routines.is_quiet(db, config, now),
                },
                "spent_today_usd": round(spent, 4),
                "daily_limit_usd": config.routines_daily_limit_usd,
                "limit_reached": spent >= config.routines_daily_limit_usd,
                "active": routines.active_count(db),
                "waiting": notices.waiting_count(db),
            }

    @app.post("/routines/{routine_id}/{action}", dependencies=auth)
    def change_routine(routine_id: int, action: Literal["pause", "resume", "cancel"]):
        with lock:
            try:
                routine = routines.set_status(db, routine_id, action, now=clock())
            except LookupError as error:
                raise HTTPException(status_code=404, detail=str(error)) from error
            except ValueError as error:
                raise HTTPException(status_code=409, detail=str(error)) from error
            return {"ok": True, "routine": routine}

    @app.get("/notices", dependencies=auth)
    def list_notices(status: Literal["waiting", "due"] = "waiting"):
        with lock:
            if status == "due":
                return notices.due_notices(db, clock())
            return notices.waiting_notices(db)

    @app.post("/notices/dismiss-all", dependencies=auth)
    def dismiss_all_notices():
        with lock:
            return {"dismissed": notices.dismiss_all(db)}

    def mark_notice(notice_id: int, status: str, how: str | None = None) -> dict:
        with lock:
            try:
                notices.mark(db, notice_id, status, how)
            except LookupError as error:
                raise HTTPException(status_code=404, detail="Aviso não encontrado.") from error
        return {"ok": True}

    @app.post("/notices/{notice_id}/delivered", dependencies=auth)
    def notice_delivered(notice_id: int, body: Delivered):
        return mark_notice(notice_id, "delivered", body.how)

    @app.post("/notices/{notice_id}/wait", dependencies=auth)
    def notice_wait(notice_id: int):
        return mark_notice(notice_id, "waiting")

    @app.post("/notices/{notice_id}/dismiss", dependencies=auth)
    def notice_dismiss(notice_id: int):
        return mark_notice(notice_id, "dismissed")

    return app


def main() -> None:
    """assistente-cerebro: start the brain on 127.0.0.1."""
    import anthropic
    import uvicorn

    from brain.db import connect
    from brain.llm import LLM

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = load_config()
    key = get_api_key()
    if not key:
        print("Não achei a chave da API. Guarde com: keyring set assistente anthropic")
        sys.exit(1)
    db = connect(config.data_dir)
    client = anthropic.Anthropic(api_key=key)
    llm = LLM(client, db, config.model, config.monthly_limit_usd)
    embedder = Embedder(config.ollama_url, config.embed_model)
    token = load_or_create_token(config.data_dir)
    # The routine thread opens its own connection and its own LLM on it.
    scheduler = RoutineScheduler(
        open_db=lambda: connect(config.data_dir),
        make_llm=lambda conn: LLM(client, conn, config.model, config.monthly_limit_usd),
        embedder=embedder,
        config=config,
    )
    app = create_app(config, db, llm, embedder, token, run_maintenance=True, scheduler=scheduler)
    print(f"Cérebro rodando em http://127.0.0.1:{config.port}. Para parar, aperte Ctrl+C.", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=config.port, log_level="warning")


if __name__ == "__main__":
    main()
