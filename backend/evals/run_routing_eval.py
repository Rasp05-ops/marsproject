"""Compare LLM tool routing against the keyword router on labeled questions.

Run from the backend/ directory:

    python -m evals.run_routing_eval                       # all sets, keyword + LLM
    python -m evals.run_routing_eval --set heldout         # only the held-out set
    python -m evals.run_routing_eval --no-llm              # keyword router only (works offline)
    python -m evals.run_routing_eval --provider openai --show-errors

Three question sets:

- routing_questions.jsonl (55): written while the keyword router was being built, so the
  keyword score on it is optimistic (its word lists were tuned with these questions in view).
- routing_heldout.jsonl (30): written afterwards and never used to change either router.
  Report this one as the headline number.
- routing_multi.jsonl (20): questions that ask for two or three things at once, also never used to change
  either router. Kept apart so the scores on the other two sets stay comparable over time.

Only the routing decision is scored: the LLM's first turn of native function calling,
before any tool runs. Greetings and help prompts that the assistant answers without
routing count as "no tools" for both routers. When both routers run, an exact McNemar
test says whether their difference on the same questions is more than chance.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime
from pathlib import Path

from app.core.keyword_router import canned_answer, route_tools
from evals.scoring import RoutingScorer, load_jsonl, mcnemar_exact

HERE = Path(__file__).resolve().parent
SETS = {
    "main": HERE / "routing_questions.jsonl",
    "heldout": HERE / "routing_heldout.jsonl",
    "multi": HERE / "routing_multi.jsonl",
}
RESULTS_DIR = HERE / "results"


def keyword_prediction(question: str) -> set[str]:
    if canned_answer(question):
        return set()
    return {name for name, _ in route_tools(question)}


async def score_llm(questions: list[dict], provider: str | None, delay: float) -> RoutingScorer | None:
    from app.services import llm, mcp_registry  # needs fastmcp and an LLM SDK

    state = llm.status(provider=provider)
    if not state["configured"]:
        print(f"LLM not configured ({state['reason']}); scoring keyword router only.\n")
        return None
    tools = await mcp_registry.discover_tools()
    print(f"Discovered {len(tools)} MCP tools; scoring {state['provider']} routing on {len(questions)} questions...")
    scorer = RoutingScorer(f"llm:{state['provider']}")
    for index, item in enumerate(questions, 1):
        if canned_answer(item["q"]):
            scorer.add(item, set())
            continue
        selected = await llm.select_tools(item["q"], tools, provider=provider)
        if isinstance(selected, str):
            scorer.add(item, set(), error=selected)
        else:
            calls, rejected = selected
            scorer.add(item, {name for name, _ in calls}, rejected)
        print(f"  {index}/{len(questions)}", end="\r", flush=True)
        await asyncio.sleep(delay)
    print()
    return scorer


def print_table(summaries: list[dict]) -> None:
    categories = sorted({cat for s in summaries for cat in s["by_category"]})
    header = f"{'metric':<28}" + "".join(f"{s['router']:>18}" for s in summaries)
    print(header)
    print("-" * len(header))
    for key, label in [
        ("accuracy", "exact tool-set accuracy"),
        ("server_accuracy", "server-level accuracy"),
        ("precision", "precision (micro)"),
        ("recall", "recall (micro)"),
        ("f1", "F1 (micro)"),
    ]:
        print(f"{label:<28}" + "".join(f"{s[key]:>18.1%}" for s in summaries))
    print(f"{'  95% CI (accuracy)':<28}" + "".join(f"{s['accuracy_95ci'][0]:>10.0%}-{s['accuracy_95ci'][1]:<7.0%}" for s in summaries))
    for cat in categories:
        print(f"{'  ' + cat:<28}" + "".join(f"{s['by_category'].get(cat, 0):>18.1%}" for s in summaries))
    print(f"{'hallucinated tool names':<28}" + "".join(f"{s['hallucinated_tool_names']:>18}" for s in summaries))
    print(f"{'LLM call errors':<28}" + "".join(f"{s['errors']:>18}" for s in summaries))


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", choices=[*SETS, "all"], default="all")
    parser.add_argument("--provider", choices=["google", "openai"], default=None)
    parser.add_argument("--no-llm", action="store_true", help="score only the keyword router")
    parser.add_argument("--delay", type=float, default=0.5, help="seconds between LLM calls (rate limits)")
    parser.add_argument("--show-errors", action="store_true", help="print every misrouted question")
    args = parser.parse_args()

    report: dict = {}
    for name in (SETS if args.set == "all" else [args.set]):
        questions = load_jsonl(SETS[name])
        print(f"\n=== {name} set: {SETS[name].name} ({len(questions)} questions) ===")
        scorers = [RoutingScorer("keyword")]
        for item in questions:
            scorers[0].add(item, keyword_prediction(item["q"]))
        if not args.no_llm:
            llm_scorer = await score_llm(questions, args.provider, args.delay)
            if llm_scorer:
                scorers.append(llm_scorer)

        summaries = [scorer.summary() for scorer in scorers]
        print_table(summaries)
        if len(scorers) == 2:
            keyword_rows, llm_rows = scorers[0].rows, scorers[1].rows
            b = sum(1 for k, m in zip(keyword_rows, llm_rows) if m["correct"] and not k["correct"])
            c = sum(1 for k, m in zip(keyword_rows, llm_rows) if k["correct"] and not m["correct"])
            p = mcnemar_exact(b, c)
            print(f"\nLLM right / keyword wrong: {b}   keyword right / LLM wrong: {c}   exact McNemar p = {p:.3f}")
            summaries.append({"paired": {"llm_only_correct": b, "keyword_only_correct": c, "mcnemar_p": p}})

        if args.show_errors:
            for scorer in scorers:
                misses = [row for row in scorer.rows if not row["correct"]]
                print(f"\n{scorer.name}: {len(misses)} misrouted")
                for row in misses:
                    note = f"  [error: {row['error']}]" if row["error"] else ""
                    print(f"  #{row['id']:<3} {row['question']}\n       expected {row['expected']} got {row['predicted']}{note}")
        report[name] = {"summaries": summaries, "rows": {s.name: s.rows for s in scorers}}

    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"routing_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nDetailed results written to {out.relative_to(HERE.parent)}")


if __name__ == "__main__":
    asyncio.run(main())
