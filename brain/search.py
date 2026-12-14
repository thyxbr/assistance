"""Memory search by meaning (sqlite-vec) and by word (FTS5), fused by rank."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

import sqlite_vec

from brain.projects import normalize

CANDIDATES = 20
RRF_K = 60
GENERAL = "Geral"

STOPWORDS = {
    normalize(w)
    for w in """
    aquele aquela aqueles aquelas aquilo isso isto esse essa esses essas este esta estes estas
    qual quais quando onde como quem quanto quanta quantos quantas porque porquê então entao
    sobre para pelo pela pelos pelas com sem entre ainda também tambem mais menos muito muita
    muitos muitas pouco pouca tudo nada algo algum alguma alguns algumas cada outro outra outros
    outras mesmo mesma mesmos mesmas qualquer meu minha meus minhas seu sua seus suas nosso nossa
    dele dela deles delas você voce vocês voces eles elas tenho temos tinha tive está estou estão
    estava foram fazer feito fiz pode posso podia quero queria preciso agora hoje ontem amanhã
    depois antes sempre nunca lembra lembro lembrar lembrei sabe saber disse falei falou coisa
    coisas aqui assim então daquele daquela naquele naquela nesse nessa neste nesta desse dessa
    deste desta tipo vamos vou vai
    """.split()
}

_WORD = re.compile(r"\w+", re.UNICODE)


@dataclass
class Hit:
    fact_id: int
    text: str
    project: str
    date: str
    origin: str
    score: float


def _keyword_query(query: str) -> str | None:
    terms: list[str] = []
    for word in _WORD.findall(query):
        if not (any(c.isdigit() for c in word) or len(word) >= 4):
            continue
        if normalize(word) in STOPWORDS or word.replace("_", "") == "":
            continue
        quoted = '"' + word.replace('"', '""') + '"'
        if quoted not in terms:
            terms.append(quoted)
    return " OR ".join(terms) if terms else None


def _filters(project_ids: list[int | None] | None, include_old: bool, since: str | None, until: str | None):
    """SQL conditions on facts f / projects p, and their parameters."""
    where: list[str] = []
    params: list = []
    if project_ids is not None:
        known = [p for p in project_ids if p is not None]
        parts = []
        if None in project_ids:
            parts.append("f.project_id is null")
        if known:
            parts.append(f"f.project_id in ({','.join('?' * len(known))})")
            params.extend(known)
        where.append("(" + " or ".join(parts) + ")")
    if not include_old:
        where.append("f.valid_to is null")
        where.append("(p.archived is null or p.archived = 0)")
    if since:
        where.append("f.created_at >= ?")
        params.append(since)
    if until:
        where.append("substr(f.created_at, 1, length(?)) <= ?")
        params.extend([until, until])
    return where, params


def _by_meaning(db, embedder, vector, where, params, min_similarity) -> list[int]:
    if vector is None:
        return []
    sql = (
        "select f.id, 1 - vec_distance_cosine(f.embedding, ?) as similarity "
        "from facts f left join projects p on p.id = f.project_id "
        "where f.embedding is not null and f.embed_model = ? "
        + "".join(f" and {w}" for w in where)
        + " order by similarity desc limit ?"
    )
    rows = db.execute(sql, [sqlite_vec.serialize_float32(vector), embedder.model, *params, CANDIDATES])
    return [r["id"] for r in rows if r["similarity"] is not None and r["similarity"] >= min_similarity]


def _by_word(db, query, where, params) -> list[int]:
    match = _keyword_query(query)
    if match is None:
        return []
    sql = (
        "select f.id from facts_fts "
        "join facts f on f.id = facts_fts.rowid "
        "left join projects p on p.id = f.project_id "
        "where facts_fts match ?"
        + "".join(f" and {w}" for w in where)
        + " order by bm25(facts_fts) limit ?"
    )
    try:
        return [r["id"] for r in db.execute(sql, [match, *params, CANDIDATES])]
    except sqlite3.OperationalError:
        return []


def _run(db, embedder, query, vector, project_ids, min_similarity, limit, since, until, include_old) -> list[Hit]:
    where, params = _filters(project_ids, include_old, since, until)
    scores: dict[int, float] = {}
    for ranking in (_by_meaning(db, embedder, vector, where, params, min_similarity), _by_word(db, query, where, params)):
        for position, fact_id in enumerate(ranking, start=1):
            scores[fact_id] = scores.get(fact_id, 0.0) + 1.0 / (RRF_K + position)
    if not scores:
        return []
    marks = ",".join("?" * len(scores))
    rows = {
        r["id"]: r
        for r in db.execute(
            "select f.id, f.text, f.origin, f.created_at, p.name as project "
            f"from facts f left join projects p on p.id = f.project_id where f.id in ({marks})",
            list(scores),
        )
    }
    ordered = sorted(scores, key=lambda i: (scores[i], rows[i]["created_at"], i), reverse=True)
    return [
        Hit(
            fact_id=i,
            text=rows[i]["text"],
            project=rows[i]["project"] or GENERAL,
            date=rows[i]["created_at"][:10],
            origin=rows[i]["origin"],
            score=scores[i],
        )
        for i in ordered[:limit]
    ]


def search(
    db: sqlite3.Connection,
    embedder,
    query: str,
    project_id: int | None,
    *,
    min_similarity: float,
    limit: int = 5,
    scope: str = "auto",
    since: str | None = None,
    until: str | None = None,
    include_old: bool = False,
) -> list[Hit]:
    """scope="auto": open project and Geral first, every project if that finds nothing.
    scope="all": every project."""
    if scope not in ("auto", "all"):
        raise ValueError(f"Unknown scope: {scope}")
    vector = embedder.query(query)  # once, even when the search widens to every project
    args = (min_similarity, limit, since, until, include_old)
    if scope == "auto" and project_id is not None:
        hits = _run(db, embedder, query, vector, [project_id, None], *args)
        if hits:
            return hits
    return _run(db, embedder, query, vector, None, *args)
