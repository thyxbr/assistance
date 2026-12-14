"""Tools Claude can use, and the actions that wait for the user's confirmation."""

from __future__ import annotations

import re
import sqlite3
import uuid
from dataclasses import dataclass, field

from brain import projects
from brain.embeddings import backfill
from brain.memory import add_fact, forget_facts
from brain.projects import normalize
from brain.search import Hit, search

RECALL_LIMIT = 15

# "Lembra disso", "guarda", "anota", "não esquece".
_ASKED_TO_REMEMBER = re.compile(r"lembr|guard|anot|nao esque")


def _string(description: str) -> dict:
    return {"type": "string", "description": description}


TOOLS: list[dict] = [
    {
        "name": "recall",
        "description": (
            "Busca funda na memória do usuário, quando as lembranças da mensagem não bastam. "
            "Devolve até 15 fatos, com número, projeto e data."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": _string("O que procurar, em português."),
                "scope": {
                    "type": "string",
                    "enum": ["auto", "all"],
                    "description": "auto: projeto aberto e Geral primeiro. all: todos os projetos.",
                },
                "since": _string("Data inicial, AAAA-MM-DD."),
                "until": _string("Data final, AAAA-MM-DD."),
                "include_old": {
                    "type": "boolean",
                    "description": "Incluir fatos substituídos e projetos arquivados.",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "remember",
        "description": "Grava um fato na hora. Use só quando o usuário pedir para lembrar ou anotar algo.",
        "input_schema": {
            "type": "object",
            "properties": {
                "text": _string("O fato, curto, em uma frase."),
                "general": {"type": "boolean", "description": "true: vale para tudo (Geral), não só para o projeto."},
            },
            "required": ["text"],
        },
    },
    {
        "name": "open_project",
        "description": "Abre um projeto existente nesta conversa e devolve a ficha dele.",
        "input_schema": {
            "type": "object",
            "properties": {"name": _string("Nome do projeto.")},
            "required": ["name"],
        },
    },
    {
        "name": "set_item",
        "description": "Cria ou atualiza um item com quantidade exata no projeto aberto (por exemplo, peças).",
        "input_schema": {
            "type": "object",
            "properties": {
                "topic": _string("Tópico, por exemplo Peças."),
                "name": _string("Nome do item."),
                "quantity": {"type": ["number", "null"], "description": "Quantidade exata, ou null."},
                "status": _string("Situação, por exemplo 'comprar' ou 'concluída'."),
            },
            "required": ["topic", "name"],
        },
    },
    {
        "name": "list_items",
        "description": "Lista os itens exatos do projeto aberto, de um tópico ou de todos.",
        "input_schema": {
            "type": "object",
            "properties": {"topic": _string("Tópico. Vazio para todos.")},
        },
    },
    {
        "name": "update_progress",
        "description": "Atualiza onde o usuário parou e o próximo passo do projeto aberto.",
        "input_schema": {
            "type": "object",
            "properties": {
                "last_point": _string("Onde parou."),
                "next_step": _string("Próximo passo."),
            },
            "required": ["last_point", "next_step"],
        },
    },
    {
        "name": "create_project",
        "description": "Pede ao usuário a confirmação para criar um projeto.",
        "input_schema": {
            "type": "object",
            "properties": {"name": _string("Nome do projeto."), "goal": _string("Objetivo.")},
            "required": ["name"],
        },
    },
    {
        "name": "archive_project",
        "description": "Pede ao usuário a confirmação para arquivar um projeto.",
        "input_schema": {
            "type": "object",
            "properties": {"name": _string("Nome do projeto.")},
            "required": ["name"],
        },
    },
    {
        "name": "delete_project",
        "description": "Pede ao usuário a confirmação para apagar um projeto e tudo dentro dele.",
        "input_schema": {
            "type": "object",
            "properties": {"name": _string("Nome do projeto.")},
            "required": ["name"],
        },
    },
    {
        "name": "merge_projects",
        "description": (
            "Pede ao usuário a confirmação para juntar um projeto em outro: fatos, tópicos, itens e conversas "
            "da origem passam para o destino, e a origem deixa de existir."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "source": _string("Nome do projeto que será juntado e deixará de existir."),
                "target": _string("Nome do projeto que recebe tudo."),
            },
            "required": ["source", "target"],
        },
    },
    {
        "name": "forget",
        "description": (
            "Pede ao usuário a confirmação para esquecer fatos. Use os números exatos das lembranças "
            "ou do recall, só dos fatos que ele pediu para esquecer."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"fact_ids": {"type": "array", "items": {"type": "integer"}}},
            "required": ["fact_ids"],
        },
    },
    {
        "name": "look",
        "description": "Pede para tirar uma foto da bancada com a webcam. O usuário decide se tira.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "type": "web_search_20260209",
        "name": "web_search",
        "max_uses": 3,
        "user_location": {
            "type": "approximate",
            "city": "Curitiba",
            "region": "Paraná",
            "country": "BR",
            "timezone": "America/Sao_Paulo",
        },
    },
]


@dataclass
class PendingAction:
    id: str
    action: str
    args: dict
    description: str
    conversation_id: int | None = None


@dataclass
class ToolContext:
    db: sqlite3.Connection
    embedder: object
    min_similarity: float
    conversation_id: int
    project_id: int | None
    turn_id: str
    user_text: str
    pending: PendingAction | None = None
    needs_photo: bool = False
    extra: dict = field(default_factory=dict)


class ToolError(Exception):
    """Returned to Claude as an error tool_result."""


def format_hit(hit: Hit) -> str:
    origin = ", pesquisa" if hit.origin == "research" else ""
    return f"- (#{hit.fact_id}, {hit.project}, {hit.date}{origin}) {hit.text}"


def _require_project(ctx: ToolContext) -> int:
    if ctx.project_id is None:
        raise ToolError("Nenhum projeto aberto. Abra um projeto antes.")
    return ctx.project_id


def _project_by_name(ctx: ToolContext, name: str):
    row = projects.find_project(ctx.db, name)
    if row is None:
        names = ", ".join(p["name"] for p in projects.list_projects(ctx.db)) or "nenhum"
        raise ToolError(f"Projeto não encontrado: {name}. Projetos: {names}.")
    return row


def _ask(ctx: ToolContext, action: str, args: dict, description: str) -> str:
    ctx.pending = PendingAction(
        id=uuid.uuid4().hex, action=action, args=args, description=description, conversation_id=ctx.conversation_id
    )
    return "Pedido de confirmação mostrado ao usuário. Nada foi feito ainda; espere a resposta dele."


def run_tool(ctx: ToolContext, name: str, args: dict) -> str:
    """Run one of Claude's tools. Raises ToolError for problems Claude should see."""
    db = ctx.db
    if name == "recall":
        hits = search(
            db,
            ctx.embedder,
            str(args.get("query", "")),
            ctx.project_id,
            min_similarity=ctx.min_similarity,
            limit=RECALL_LIMIT,
            scope=args.get("scope") or "auto",
            since=args.get("since") or None,
            until=args.get("until") or None,
            include_old=bool(args.get("include_old")),
        )
        return "\n".join(format_hit(h) for h in hits) or "Nada encontrado na memória."

    if name == "remember":
        if not _ASKED_TO_REMEMBER.search(normalize(ctx.user_text)):
            raise ToolError("Não gravado: o usuário não pediu para lembrar nesta mensagem.")
        text = str(args.get("text", "")).strip()
        if not text:
            raise ToolError("Texto vazio.")
        project_id = None if args.get("general") else ctx.project_id
        add_fact(db, text, project_id, turn_id=ctx.turn_id)
        backfill(db, ctx.embedder)
        return "Anotado."

    if name == "open_project":
        row = _project_by_name(ctx, str(args.get("name", "")))
        ctx.project_id = row["id"]
        with db:
            db.execute("update conversations set project_id = ? where id = ?", (row["id"], ctx.conversation_id))
        return projects.build_card(db, row["id"])

    if name == "set_item":
        project_id = _require_project(ctx)
        quantity = args.get("quantity")
        projects.set_item(
            db,
            project_id,
            str(args.get("topic", "")),
            str(args.get("name", "")),
            None if quantity is None else float(quantity),
            str(args.get("status") or ""),
        )
        return "Item gravado."

    if name == "list_items":
        project_id = _require_project(ctx)
        rows = projects.list_items(db, project_id, args.get("topic") or None)
        lines = []
        for r in rows:
            quantity = "" if r["quantity"] is None else f"{r['quantity']:g} x "
            status = f" ({r['status']})" if r["status"] else ""
            lines.append(f"- [{r['topic']}] {quantity}{r['name']}{status}")
        return "\n".join(lines) or "Nenhum item."

    if name == "update_progress":
        project_id = _require_project(ctx)
        projects.update_progress(db, project_id, str(args.get("last_point", "")), str(args.get("next_step", "")))
        return "Ficha atualizada."

    if name == "create_project":
        project_name = " ".join(str(args.get("name", "")).split())
        if not project_name:
            raise ToolError("Nome vazio.")
        if projects.find_project(db, project_name) is not None:
            raise ToolError(f"Já existe um projeto chamado {project_name}.")
        goal = str(args.get("goal") or "")
        detail = f", com o objetivo: {goal}" if goal else ""
        return _ask(ctx, "create_project", {"name": project_name, "goal": goal}, f"Criar o projeto {project_name}{detail}.")

    if name == "archive_project":
        row = _project_by_name(ctx, str(args.get("name", "")))
        return _ask(ctx, "archive_project", {"project_id": row["id"]}, f"Arquivar o projeto {row['name']}.")

    if name == "delete_project":
        row = _project_by_name(ctx, str(args.get("name", "")))
        return _ask(
            ctx,
            "delete_project",
            {"project_id": row["id"]},
            f"Apagar o projeto {row['name']} e tudo dentro dele: fatos, tópicos, itens, conversas e fotos. "
            "Não dá para desfazer.",
        )

    if name == "merge_projects":
        source = _project_by_name(ctx, str(args.get("source", "")))
        target = _project_by_name(ctx, str(args.get("target", "")))
        if source["id"] == target["id"]:
            raise ToolError("Origem e destino são o mesmo projeto.")
        return _ask(
            ctx,
            "merge_projects",
            {"source_id": source["id"], "target_id": target["id"]},
            projects.merge_preview(db, source["id"], target["id"]),
        )

    if name == "forget":
        ids = [int(i) for i in args.get("fact_ids") or []]
        if not ids:
            raise ToolError("Nenhum fato indicado.")
        marks = ",".join("?" * len(ids))
        rows = db.execute(f"select id, text from facts where id in ({marks}) order by id", ids).fetchall()
        missing = sorted(set(ids) - {r["id"] for r in rows})
        if missing:
            raise ToolError(f"Fatos inexistentes: {missing}. Use os números do recall.")
        lines = "\n".join(f"- {r['text']}" for r in rows)
        return _ask(
            ctx,
            "forget",
            {"fact_ids": [r["id"] for r in rows]},
            f"Esquecer de verdade estas memórias e as conversas de onde vieram:\n{lines}",
        )

    if name == "look":
        ctx.needs_photo = True
        return "O usuário vai decidir se tira a foto."

    raise ToolError(f"Ferramenta desconhecida: {name}")


def apply_pending(db: sqlite3.Connection, action: PendingAction) -> None:
    """Do what the user confirmed."""
    args = action.args
    if action.action == "create_project":
        projects.create_project(db, args["name"], args.get("goal", ""))
    elif action.action == "archive_project":
        projects.archive_project(db, args["project_id"])
    elif action.action == "delete_project":
        projects.delete_project(db, args["project_id"])
    elif action.action == "merge_projects":
        projects.merge_projects(db, args["source_id"], args["target_id"])
    elif action.action == "forget":
        forget_facts(db, args["fact_ids"])
    else:
        raise ValueError(f"Unknown action: {action.action}")
