# CampusIQ backend

FastAPI orchestrator, six FastMCP servers (library, cafeteria, events, academics, notices, handbook), the assistant (native LLM function calling over tools discovered via MCP, with a keyword fallback), document retrieval, evaluations and tests. The full documentation is in the [project README](../README.md).

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env                       # add GOOGLE_API_KEY or OPENAI_API_KEY (optional)
python -m app.knowledge.ingest             # optional: index the official IITR PDFs
uvicorn app.main:app --reload --port 8000  # API docs at http://localhost:8000/docs
```

Without an API key the assistant still answers through the keyword router and template answers.

## Common commands

| Command | What it does |
| --- | --- |
| `pytest` | Offline test suite (no keys, no network) |
| `python -m evals.run_routing_eval` | LLM vs keyword routing on the development and held-out sets |
| `python -m evals.run_retrieval_eval` | Document retrieval recall@k and MRR, BM25 with and without query expansion |
| `python -m evals.run_answer_eval` | End-to-end answer quality with an LLM judge (faithfulness, MOCK DATA labels, citations) |
| `python -m app.knowledge.ingest` | Download the official documents in `app/knowledge/sources.json` and rebuild `corpus.jsonl` |
| `python integration_test.py` | Smoke test against a running backend on port 8000 |

## Layout

- `app/core/`: pure Python (keyword router, template answers, tracing and metrics, schema conversion, OPAC parser)
- `app/knowledge/`: tokenizer, BM25, corpus store, ingest, seed notes
- `app/mcp_servers/`: one FastMCP server per domain
- `app/services/`: assistant orchestration, LLM sessions, MCP tool registry
- `microservices/`: one FastAPI app per server, REST routes plus MCP at `/mcp`
- `evals/`, `tests/`
