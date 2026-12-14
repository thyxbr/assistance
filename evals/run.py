"""Memory evaluation: 60 made-up facts, 30 questions, real Ollama and Claude.

python -m evals.run                      full run at the configured min_similarity
python -m evals.run --sweep              recall/update at min_similarity 0.30 to 0.60 (no Claude cost)
python -m evals.run --min-similarity 0.4 full run at another threshold
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import tempfile
import time
from pathlib import Path

QUESTIONS = Path(__file__).with_name("questions.json")
TARGETS = {"recall": 18, "abstain": 4, "update": 5, "p95_ms": 200}
SWEEP = [0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60]

# Ways Claude says it doesn't know (accents removed, lowercase).
_ABSTAINS = re.compile(
    r"nao (me )?lembr|nao sei|nao tenho (essa|esse|nenhum|registro|informac|anotad|isso)|nao encontr|"
    r"nao (ha|consta|anotei|guardei|achei)|sem registro|nenhum registro|nao me (disse|contou|falou)|"
    r"voce (ainda )?nao (me )?(disse|contou|falou|mencionou)"
)


def score(results: list[dict]) -> dict:
    """How many questions of each kind passed, and the 95th percentile search time."""
    totals = {kind: sum(1 for r in results if r["kind"] == kind and r["ok"]) for kind in ("recall", "abstain", "update")}
    times = sorted(r["ms"] for r in results if r.get("ms") is not None)
    totals["p95_ms"] = round(times[max(0, math.ceil(0.95 * len(times)) - 1)]) if times else 0
    return totals


def passed(totals: dict) -> bool:
    return (
        totals["recall"] >= TARGETS["recall"]
        and totals["abstain"] >= TARGETS["abstain"]
        and totals["update"] == TARGETS["update"]
        and totals["p95_ms"] <= TARGETS["p95_ms"]
    )


def _seed(db, data: dict) -> tuple[dict[str, int], dict[str, int]]:
    from brain.memory import add_fact, supersede_fact
    from brain.projects import create_project

    project_ids = {p["name"]: create_project(db, p["name"], p["goal"]) for p in data["projects"]}
    fact_ids = {f["key"]: add_fact(db, f["text"], project_ids.get(f["project"])) for f in data["facts"]}
    for f in data["facts"]:
        if f.get("replaced_by"):
            supersede_fact(db, fact_ids[f["key"]], fact_ids[f["replaced_by"]])
    return project_ids, fact_ids


def _search_items(db, embedder, data, project_ids, fact_ids, min_similarity: float, verbose: bool) -> list[dict]:
    from brain.search import search

    keys = {v: k for k, v in fact_ids.items()}
    results = []
    for q in data["questions"]:
        if q["kind"] == "abstain":
            continue
        start = time.perf_counter()
        hits = search(db, embedder, q["question"], project_ids.get(q["project"]), min_similarity=min_similarity)
        ms = (time.perf_counter() - start) * 1000
        found = [keys[h.fact_id] for h in hits]
        ok = any(k in found for k in q["expected"]) and not any(k in found for k in q.get("not", []))
        results.append({"kind": q["kind"], "ok": ok, "ms": ms})
        if verbose:
            mark = "ok " if ok else "ERRO"
            print(f"  [{mark}] {q['kind']:7} {q.get('variant', ''):10} {ms:5.0f} ms  {q['question']}  ->  {found}")
    return results


def _abstain_items(db, llm, embedder, config, data, project_ids) -> list[dict]:
    from brain.chat import ChatEngine
    from brain.memory import start_conversation
    from brain.projects import normalize

    engine = ChatEngine(db, llm, embedder, config)
    results = []
    for q in data["questions"]:
        if q["kind"] != "abstain":
            continue
        conversation = start_conversation(db, project_ids.get(q["project"]))
        reply = engine.send(conversation, q["question"])
        ok = bool(_ABSTAINS.search(normalize(reply.text)))
        results.append({"kind": "abstain", "ok": ok})
        mark = "ok " if ok else "ERRO"
        print(f"  [{mark}] abstain  {q['question']}\n         resposta: {reply.text}")
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prova de memória do assistente")
    parser.add_argument("--min-similarity", type=float, default=None)
    parser.add_argument("--sweep", action="store_true", help="testa várias notas mínimas, sem usar o Claude")
    args = parser.parse_args(argv)

    import anthropic

    from brain.config import get_api_key, load_config
    from brain.db import connect
    from brain.embeddings import Embedder, backfill
    from brain.llm import LLM

    data = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    tmp = Path(tempfile.mkdtemp(prefix="assistente-eval-"))
    config = load_config({"ASSISTENTE_DATA_DIR": str(tmp)})
    db = connect(tmp)
    embedder = Embedder(config.ollama_url, config.embed_model)
    project_ids, fact_ids = _seed(db, data)
    if backfill(db, embedder) != len(fact_ids):
        print("O Ollama não respondeu. Abra o Ollama e rode: ollama pull embeddinggemma")
        return 1
    embedder.query("aquecimento")  # load the model before timing

    if args.sweep:
        print("nota  lembrar  atualizar  p95")
        best = None
        for threshold in SWEEP:
            totals = score(_search_items(db, embedder, data, project_ids, fact_ids, threshold, verbose=False))
            print(f"{threshold:.2f}  {totals['recall']:2}/20    {totals['update']}/5        {totals['p95_ms']} ms")
            key = (totals["update"] == 5, totals["recall"], threshold)
            if best is None or key > best[0]:
                best = (key, threshold)
        print(f"Melhor nota mínima: {best[1]:.2f}")
        return 0

    min_similarity = args.min_similarity if args.min_similarity is not None else config.min_similarity
    key = get_api_key()
    if not key:
        print("Não achei a chave da API. Guarde com: keyring set assistente anthropic")
        return 1
    config = load_config({"ASSISTENTE_DATA_DIR": str(tmp), "ASSISTENTE_MIN_SIMILARITY": str(min_similarity)})
    llm = LLM(anthropic.Anthropic(api_key=key), db, config.model, config.monthly_limit_usd)

    print(f"Nota mínima: {min_similarity:.2f}")
    print("Busca (lembrar e atualizar):")
    results = _search_items(db, embedder, data, project_ids, fact_ids, min_similarity, verbose=True)
    print("Respostas do Claude (não inventar):")
    results += _abstain_items(db, llm, embedder, config, data, project_ids)

    totals = score(results)
    print()
    print(f"Lembrar:     {totals['recall']}/20 (meta: 18)")
    print(f"Não inventar: {totals['abstain']}/5 (meta: 4)")
    print(f"Atualizar:   {totals['update']}/5 (meta: 5)")
    print(f"Busca p95:   {totals['p95_ms']} ms (meta: 200 ms)")
    print(f"Custo desta prova: US$ {llm.month_cost():.4f}".replace(".", ","))
    print("PASSOU" if passed(totals) else "NÃO PASSOU")
    return 0 if passed(totals) else 2


if __name__ == "__main__":
    sys.exit(main())
