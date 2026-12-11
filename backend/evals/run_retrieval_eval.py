"""Evaluate document retrieval (the handbook MCP server) without any LLM.

Run from backend/:

    python -m evals.run_retrieval_eval
    python -m evals.run_retrieval_eval --show-misses

Each question in retrieval_questions.jsonl lists the documents that answer it.
Scores are document-level recall@1/3/5 and mean reciprocal rank (MRR), reported for
two configurations so the effect of query expansion is measured, not assumed:

- bm25            plain BM25 over title + passage tokens
- bm25+expansion  the same, with campus shorthand expanded (mid-sem -> mid term exam, ...)

Questions whose documents are not in the corpus yet (the official PDFs before
`python -m app.knowledge.ingest` has run) are skipped and counted.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from app.knowledge.store import KnowledgeBase
from evals.scoring import load_jsonl, retrieval_metrics

HERE = Path(__file__).resolve().parent
QUESTIONS = HERE / "retrieval_questions.jsonl"
RESULTS_DIR = HERE / "results"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--questions", type=Path, default=QUESTIONS)
    parser.add_argument("--show-misses", action="store_true")
    args = parser.parse_args()

    kb = KnowledgeBase()
    available = {doc["doc_id"] for doc in kb.documents()}
    questions = load_jsonl(args.questions)
    usable = [q for q in questions if available & set(q["expected_docs"])]
    skipped = len(questions) - len(usable)
    print(f"Corpus: {len(kb.passages)} passages from {len(available)} documents.")
    print(f"Scoring {len(usable)} questions ({skipped} skipped: their documents are not ingested yet).\n")

    report = {}
    print(f"{'config':<18}{'recall@1':>10}{'recall@3':>10}{'recall@5':>10}{'MRR':>8}")
    for name, expand in [("bm25", False), ("bm25+expansion", True)]:
        ranked = [[hit["doc_id"] for hit in kb.search(q["q"], k=10, max_per_doc=10, expand=expand)] for q in usable]
        wanted = [set(q["expected_docs"]) for q in usable]
        scores = retrieval_metrics(ranked, wanted)
        report[name] = {"metrics": scores, "rows": [
            {"id": q["id"], "q": q["q"], "expected": q["expected_docs"], "ranked": list(dict.fromkeys(r))[:5]}
            for q, r in zip(usable, ranked)
        ]}
        print(f"{name:<18}{scores['recall@1']:>10.1%}{scores['recall@3']:>10.1%}{scores['recall@5']:>10.1%}{scores['mrr']:>8.3f}")
        if args.show_misses:
            for row in report[name]["rows"]:
                if not set(row["ranked"][:1]) & set(row["expected"]):
                    print(f"    miss@1 #{row['id']} {row['q']}  -> {row['ranked'][:3]}")

    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"retrieval_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps({"skipped": skipped, **report}, indent=2), encoding="utf-8")
    print(f"\nDetailed results written to {out.relative_to(HERE.parent)}")


if __name__ == "__main__":
    main()
