"""Ollama client for EmbeddingGemma vectors."""

from __future__ import annotations

import sqlite3

import httpx
import sqlite_vec

QUERY_TIMEOUT = 2.0
DOCUMENTS_TIMEOUT = 30.0
BATCH = 32


class Embedder:
    def __init__(self, url: str, model: str):
        self.url = url.rstrip("/")
        self.model = model
        # One client for every call: opening a new connection costs about 260 ms on Windows.
        self._http = httpx.Client()

    def _embed(self, inputs: list[str], timeout: float) -> list[list[float]] | None:
        try:
            response = self._http.post(
                f"{self.url}/api/embed",
                json={"model": self.model, "input": inputs, "keep_alive": "30m"},
                timeout=timeout,
            )
            response.raise_for_status()
            vectors = response.json()["embeddings"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return None
        if not isinstance(vectors, list) or len(vectors) != len(inputs):
            return None
        return vectors

    def query(self, text: str) -> list[float] | None:
        vectors = self._embed([f"task: search result | query: {text}"], QUERY_TIMEOUT)
        return vectors[0] if vectors else None

    def documents(self, texts: list[str]) -> list[list[float]] | None:
        if not texts:
            return []
        return self._embed([f"title: none | text: {t}" for t in texts], DOCUMENTS_TIMEOUT)


def backfill(db: sqlite3.Connection, embedder) -> int:
    """Embed facts with no vector or with a vector from another model. Returns how many."""
    rows = db.execute(
        "select id, text from facts where embedding is null or embed_model is not ? order by id",
        (embedder.model,),
    ).fetchall()
    done = 0
    for start in range(0, len(rows), BATCH):
        batch = rows[start : start + BATCH]
        vectors = embedder.documents([r["text"] for r in batch])
        if vectors is None:
            break
        with db:
            db.executemany(
                "update facts set embedding = ?, embed_model = ? where id = ?",
                [(sqlite_vec.serialize_float32(v), embedder.model, r["id"]) for r, v in zip(batch, vectors)],
            )
        done += len(batch)
    return done
