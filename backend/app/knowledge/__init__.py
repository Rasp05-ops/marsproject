"""Retrieval over official IIT Roorkee documents (the "handbook" MCP server).

- `text.py`   tokenizer, query expansion and chunking
- `bm25.py`   Okapi BM25 ranking
- `store.py`  loads the corpus (ingested PDFs + bundled seed notes) and searches it
- `ingest.py` CLI that downloads the official PDFs/pages and writes `corpus.jsonl`

Nothing here imports FastAPI, FastMCP or an LLM SDK, so it is unit-testable offline.
"""
