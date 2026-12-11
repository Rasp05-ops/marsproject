"""End-to-end answer-quality evaluation of the assistant.

Run from backend/ (needs an LLM key in .env; the judge uses the same key):

    python -m evals.run_answer_eval
    python -m evals.run_answer_eval --judge-provider openai     # judge with a different model family
    python -m evals.run_answer_eval --no-judge                  # deterministic checks only

Every question in answer_questions.jsonl goes through the real assistant
(`run_assistant`: MCP tool discovery, native function calling, fallbacks), with its
conversation history. Each answer is scored on:

- tools        the routed tools include one acceptable set (in context, after history)
- follow-up    for follow-ups, the tool was called with the resolved argument (e.g. meal=breakfast)
- mock label   if any result was mock data, the answer says MOCK DATA
- citation     if documents were retrieved, the answer names one (title words or URL)
- faithfulness an LLM judge lists the answer's campus claims and which are not supported by
               the tool results; score = supported claims / claims
- answered     the judge says the answer addresses the question

It also reports latency (p50/p95), tokens per request and the routing mix from the traces.
A judge from the same model family tends to favour its own answers, so prefer
--judge-provider with the other provider when both keys are available.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from evals.answer_checks import (
    JUDGE_SYSTEM,
    check_cites_document,
    check_expected_tools,
    check_mock_labeled,
    check_result_field,
    faithfulness_score,
    judge_prompt,
)
from evals.scoring import load_jsonl, percentile

HERE = Path(__file__).resolve().parent
QUESTIONS = HERE / "answer_questions.jsonl"
RESULTS_DIR = HERE / "results"
CHECKS = ["tools", "follow_up", "mock_label", "citation"]


def rate(values: list[bool | None]) -> str:
    applicable = [v for v in values if v is not None]
    if not applicable:
        return "n/a"
    return f"{sum(applicable) / len(applicable):.0%} ({sum(applicable)}/{len(applicable)})"


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--provider", choices=["google", "openai"], default=None, help="assistant model provider")
    parser.add_argument("--judge-provider", choices=["google", "openai"], default=None)
    parser.add_argument("--no-judge", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--delay", type=float, default=1.0, help="seconds between questions (rate limits)")
    args = parser.parse_args()

    from app.services import llm
    from app.services.assistant import run_assistant

    questions = load_jsonl(QUESTIONS)[: args.limit]
    print(f"Assistant LLM: {llm.status(args.provider)}")
    rows = []
    for index, item in enumerate(questions, 1):
        response = await run_assistant(item["q"], provider=args.provider, history=item.get("history") or [])
        answer, results, routed = response["answer"], response["results"], response["routed_tools"]
        row = {
            "id": item["id"],
            "question": item["q"],
            "answer": answer,
            "routed_tools": routed,
            "trace": response["trace"],
            "tools": check_expected_tools(routed, item.get("expected_tools")),
            "follow_up": check_result_field(results, item.get("expect_result")),
            "mock_label": check_mock_labeled(answer, results),
            "citation": check_cites_document(answer, results),
            "faithfulness": None,
            "answered": None,
            "judge": None,
        }
        if not args.no_judge:
            try:
                verdict = await asyncio.to_thread(
                    llm.complete_json,
                    JUDGE_SYSTEM,
                    judge_prompt(item["q"], item.get("history") or [], results, answer),
                    args.judge_provider or args.provider,
                )
                row["judge"] = verdict
                row["faithfulness"] = faithfulness_score(verdict)
                row["answered"] = bool(verdict.get("answers_question"))
            except Exception as exc:
                row["judge"] = {"error": f"{type(exc).__name__}: {exc}"}
        rows.append(row)
        print(f"  {index}/{len(questions)} {row['trace']['routing']:<16} {item['q'][:60]}")
        await asyncio.sleep(args.delay)

    traces = [row["trace"] for row in rows]
    llm_traces = [t for t in traces if t["llm_rounds"]]
    faith = [row["faithfulness"] for row in rows if row["faithfulness"] is not None]
    summary = {
        "questions": len(rows),
        **{check: rate([row[check] for row in rows]) for check in CHECKS},
        "faithfulness_mean": round(sum(faith) / len(faith), 3) if faith else None,
        "fully_faithful": rate([row["faithfulness"] == 1.0 if row["faithfulness"] is not None else None for row in rows]),
        "answered": rate([row["answered"] for row in rows]),
        "judge_errors": sum(1 for row in rows if row["judge"] and "error" in row["judge"]),
        "latency_ms_p50": percentile([t["total_ms"] for t in traces], 50),
        "latency_ms_p95": percentile([t["total_ms"] for t in traces], 95),
        "tokens_per_llm_request": round(sum(t["tokens"]["input"] + t["tokens"]["output"] for t in llm_traces) / len(llm_traces)) if llm_traces else None,
        "routing": dict(Counter(t["routing"] for t in traces)),
        "llm_errors": sum(1 for t in traces if t["llm_error"]),
    }

    print()
    for key, value in summary.items():
        print(f"{key:<24} {value}")
    failures = [row for row in rows if any(row[c] is False for c in CHECKS) or (row["faithfulness"] is not None and row["faithfulness"] < 1)]
    if failures:
        print(f"\n{len(failures)} answers failed a check:")
        for row in failures:
            failed = [c for c in CHECKS if row[c] is False]
            unsupported = (row["judge"] or {}).get("unsupported") or []
            print(f"  #{row['id']} {row['question']}\n     failed={failed} unsupported={unsupported}\n     answer: {row['answer'][:200]}")

    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"answers_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=2, default=str), encoding="utf-8")
    print(f"\nDetailed results written to {out.relative_to(HERE.parent)}")


if __name__ == "__main__":
    asyncio.run(main())
