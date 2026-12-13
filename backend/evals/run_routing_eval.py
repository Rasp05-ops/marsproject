"""Compare LLM tool routing against the keyword router on a labeled question set.

Run from the backend/ directory:

    python -m evals.run_routing_eval                    # keyword + LLM (needs an API key in .env)
    python -m evals.run_routing_eval --no-llm           # keyword router only
    python -m evals.run_routing_eval --provider openai --show-errors

Each question lists one or more acceptable tool sets. A prediction is correct
when the set of tools it selects equals one of them exactly. "Server accuracy"
is the same check at the level of MCP servers (library, cafeteria, ...), which
forgives picking a sibling tool on the right server. Precision/recall/F1 are
micro-averaged against the first (preferred) expected set.

Only the routing decision is scored: the LLM's first turn of native function
calling, before any tool runs. Greetings and help prompts that the assistant
answers without routing count as "no tools" for both routers.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from app.services import llm, mcp_registry
from app.services.assistant import canned_answer, route_tools

HERE = Path(__file__).resolve().parent
QUESTIONS = HERE / "routing_questions.jsonl"
RESULTS_DIR = HERE / "results"


def load_questions(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def servers(tools: frozenset[str]) -> frozenset[str]:
    return frozenset(name.split(".", 1)[0] for name in tools)


class Scorer:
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
        return {
            "router": self.name,
            "questions": n,
            "accuracy": sum(row["correct"] for row in self.rows) / n if n else 0.0,
            "server_accuracy": sum(row["server_correct"] for row in self.rows) / n if n else 0.0,
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "hallucinated_tool_names": sum(len(row["rejected"]) for row in self.rows),
            "errors": sum(1 for row in self.rows if row["error"]),
            "by_category": {cat: sum(vals) / len(vals) for cat, vals in sorted(by_category.items())},
        }


def keyword_prediction(question: str) -> set[str]:
    if canned_answer(question):
        return set()
    return {name for name, _ in route_tools(question)}


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--questions", type=Path, default=QUESTIONS)
    parser.add_argument("--provider", choices=["google", "openai"], default=None)
    parser.add_argument("--no-llm", action="store_true", help="score only the keyword router")
    parser.add_argument("--delay", type=float, default=0.5, help="seconds between LLM calls (rate limits)")
    parser.add_argument("--limit", type=int, default=None, help="only the first N questions")
    parser.add_argument("--show-errors", action="store_true", help="print every misrouted question")
    args = parser.parse_args()

    questions = load_questions(args.questions)[: args.limit]
    scorers = [Scorer("keyword")]
    for item in questions:
        scorers[0].add(item, keyword_prediction(item["q"]))

    llm_state = llm.status(provider=args.provider)
    if not args.no_llm:
        if not llm_state["configured"]:
            print(f"LLM not configured ({llm_state['reason']}); scoring keyword router only.\n")
        else:
            tools = await mcp_registry.discover_tools()
            print(f"Discovered {len(tools)} MCP tools; scoring {llm_state['provider']} routing on {len(questions)} questions...")
            scorer = Scorer(f"llm:{llm_state['provider']}")
            for index, item in enumerate(questions, 1):
                if canned_answer(item["q"]):
                    scorer.add(item, set())
                    continue
                selected = await llm.select_tools(item["q"], tools, provider=args.provider)
                if selected is None:
                    scorer.add(item, set(), error=llm.status(provider=args.provider)["last_error"] or "LLM call failed")
                else:
                    calls, rejected = selected
                    scorer.add(item, {name for name, _ in calls}, rejected)
                print(f"  {index}/{len(questions)}", end="\r", flush=True)
                await asyncio.sleep(args.delay)
            print()
            scorers.append(scorer)

    summaries = [scorer.summary() for scorer in scorers]
    categories = sorted({cat for s in summaries for cat in s["by_category"]})
    header = f"{'metric':<26}" + "".join(f"{s['router']:>16}" for s in summaries)
    print(header)
    print("-" * len(header))
    for key, label in [
        ("accuracy", "exact tool-set accuracy"),
        ("server_accuracy", "server-level accuracy"),
        ("precision", "precision (micro)"),
        ("recall", "recall (micro)"),
        ("f1", "F1 (micro)"),
    ]:
        print(f"{label:<26}" + "".join(f"{s[key]:>16.1%}" for s in summaries))
    for cat in categories:
        print(f"{'  ' + cat:<26}" + "".join(f"{s['by_category'].get(cat, 0):>16.1%}" for s in summaries))
    print(f"{'hallucinated tool names':<26}" + "".join(f"{s['hallucinated_tool_names']:>16}" for s in summaries))
    print(f"{'LLM call errors':<26}" + "".join(f"{s['errors']:>16}" for s in summaries))

    if args.show_errors:
        for scorer in scorers:
            misses = [row for row in scorer.rows if not row["correct"]]
            print(f"\n{scorer.name}: {len(misses)} misrouted")
            for row in misses:
                note = f"  [error: {row['error']}]" if row["error"] else ""
                print(f"  #{row['id']:<3} {row['question']}\n       expected {row['expected']} got {row['predicted']}{note}")

    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"routing_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(
        json.dumps({"summaries": summaries, "rows": {s.name: s.rows for s in scorers}}, indent=2),
        encoding="utf-8",
    )
    print(f"\nDetailed results written to {out.relative_to(HERE.parent)}")


if __name__ == "__main__":
    asyncio.run(main())
