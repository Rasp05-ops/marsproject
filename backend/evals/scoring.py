"""Scoring shared by the evaluations. Pure Python, unit-tested in tests/test_scoring.py."""
from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path


def load_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def servers(tools: frozenset[str]) -> frozenset[str]:
    return frozenset(name.split(".", 1)[0] for name in tools)


class RoutingScorer:
    """Exact tool-set accuracy, server-level accuracy and micro precision/recall/F1.

    A prediction is correct when its set of tools equals one of the acceptable sets.
    Precision/recall/F1 are micro-averaged against the first (preferred) set.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        self.rows: list[dict] = []

    def add(self, item: dict, predicted: set[str], rejected: list[str] | None = None, error: str | None = None) -> None:
        accepted = [frozenset(option) for option in item["expected"]]
        pred = frozenset(predicted)
        self.rows.append(
            {
                "id": item["id"],
                "category": item["category"],
                "question": item["q"],
                "expected": [sorted(option) for option in accepted],
                "predicted": sorted(pred),
                "rejected": rejected or [],
                "error": error,
                "correct": pred in accepted,
                "server_correct": servers(pred) in {servers(option) for option in accepted},
            }
        )

    def summary(self) -> dict:
        n = len(self.rows)
        tp = fp = fn = 0
        by_category: dict[str, list[bool]] = defaultdict(list)
        for row in self.rows:
            preferred = set(row["expected"][0])
            predicted = set(row["predicted"])
            tp += len(preferred & predicted)
            fp += len(predicted - preferred)
            fn += len(preferred - predicted)
            by_category[row["category"]].append(row["correct"])
        precision = tp / (tp + fp) if tp + fp else 1.0
        recall = tp / (tp + fn) if tp + fn else 1.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        correct = sum(row["correct"] for row in self.rows)
        low, high = wilson_interval(correct, n)
        return {
            "router": self.name,
            "questions": n,
            "accuracy": correct / n if n else 0.0,
            "accuracy_95ci": [low, high],
            "server_accuracy": sum(row["server_correct"] for row in self.rows) / n if n else 0.0,
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "hallucinated_tool_names": sum(len(row["rejected"]) for row in self.rows),
            "errors": sum(1 for row in self.rows if row["error"]),
            "by_category": {cat: sum(vals) / len(vals) for cat, vals in sorted(by_category.items())},
        }


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a proportion. With 30-55 questions the interval is
    wide, which is the honest way to report a small evaluation set."""
    if n == 0:
        return (0.0, 0.0)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value for paired correct/incorrect outcomes.

    b = questions router A got right and B got wrong, c = the reverse. Used to say
    whether the LLM and keyword routers really differ on the same questions.
    """
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return min(1.0, 2 * tail)


def compare_faithful(without: list[dict], with_checker: list[dict]) -> dict:
    """Paired comparison of fully faithful answers (faithfulness 1.0), question by question.

    A pair counts only if the judge scored both answers.
    """
    pairs = [
        (a["faithfulness"] == 1.0, b["faithfulness"] == 1.0)
        for a, b in zip(without, with_checker)
        if a["faithfulness"] is not None and b["faithfulness"] is not None
    ]
    gained = sum(1 for a, b in pairs if b and not a)
    lost = sum(1 for a, b in pairs if a and not b)
    return {"pairs": len(pairs), "only_with_checker": gained, "only_without_checker": lost, "mcnemar_p": mcnemar_exact(gained, lost)}


def retrieval_metrics(ranked_docs: list[list[str]], expected: list[set[str]], ks: tuple[int, ...] = (1, 3, 5)) -> dict:
    """Document-level recall@k and mean reciprocal rank.

    ranked_docs[i] is the ranked list of document ids returned for question i (duplicates
    allowed; the first occurrence counts); expected[i] is the set of acceptable doc ids.
    """
    n = len(ranked_docs)
    if n == 0:
        return {"questions": 0, **{f"recall@{k}": 0.0 for k in ks}, "mrr": 0.0}
    hits = {k: 0 for k in ks}
    reciprocal = 0.0
    for docs, wanted in zip(ranked_docs, expected):
        unique: list[str] = []
        for doc in docs:
            if doc not in unique:
                unique.append(doc)
        rank = next((i + 1 for i, doc in enumerate(unique) if doc in wanted), None)
        if rank is not None:
            reciprocal += 1 / rank
            for k in ks:
                if rank <= k:
                    hits[k] += 1
    return {"questions": n, **{f"recall@{k}": hits[k] / n for k in ks}, "mrr": reciprocal / n}


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(1, math.ceil(pct / 100 * len(ordered))) - 1]
