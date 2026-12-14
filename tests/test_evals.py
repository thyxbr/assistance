import json
from collections import Counter

from evals.run import score


def test_dataset_and_score():
    kinds = Counter(q["kind"] for q in json.load(open("evals/questions.json", encoding="utf8"))["questions"])
    assert kinds == {"recall": 20, "abstain": 5, "update": 5}
    assert score([{"kind": "recall", "ok": True, "ms": 40}] * 20)["recall"] == 20
