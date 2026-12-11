"""Load the document corpus and search it with BM25.

Two inputs are merged:

1. `corpus.jsonl`, written by `python -m app.knowledge.ingest` from the official
   PDFs and pages listed in `sources.json` (full text, page numbers).
2. `seed/*.md`, short notes bundled with the repo so retrieval works before any
   ingest has run (calendar summary, library facts, campus systems).

Each search hit carries the document title, page, URL and source type, so the
assistant can cite where an answer came from.
"""
from __future__ import annotations

import json
import logging
import re
import os
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from app.knowledge.bm25 import BM25
from app.knowledge.text import chunk_pages, expand_query, tokenize

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])")

logger = logging.getLogger(__name__)

HERE = Path(__file__).resolve().parent
DEFAULT_CORPUS = HERE / "corpus.jsonl"
SEED_DIR = HERE / "seed"
SNIPPET_CHARS = 700


def best_snippet(text: str, terms: list[str], max_chars: int = 320) -> str:
    """The sentence (plus its neighbour) that shares the most terms with the query."""
    sentences = [part.strip() for part in _SENTENCE.split(text) if part.strip()]
    if not sentences:
        return text[:max_chars]
    wanted = set(terms)
    scores = [len(wanted & set(tokenize(sentence))) for sentence in sentences]
    best = max(range(len(sentences)), key=lambda i: (scores[i], -i))
    snippet = sentences[best]
    if best + 1 < len(sentences) and len(snippet) + len(sentences[best + 1]) < max_chars:
        snippet += " " + sentences[best + 1]
    return snippet if len(snippet) <= max_chars else snippet[:max_chars].rsplit(" ", 1)[0] + " ..."


@dataclass(frozen=True)
class Passage:
    id: str
    doc_id: str
    title: str
    url: str | None
    page: int | None
    text: str
    source_type: str  # official_pdf, official_page, official_summary, project_notes


def _parse_seed(path: Path) -> tuple[dict[str, str], str]:
    """Seed notes start with `key: value` lines, then a line `---`, then the body."""
    meta: dict[str, str] = {}
    raw = path.read_text(encoding="utf-8")
    head, sep, body = raw.partition("\n---\n")
    if not sep:
        return {"title": path.stem.replace("_", " ")}, raw
    for line in head.splitlines():
        key, _, value = line.partition(":")
        if value:
            meta[key.strip()] = value.strip()
    return meta, body


def load_seed_passages(seed_dir: Path = SEED_DIR) -> list[Passage]:
    passages: list[Passage] = []
    for path in sorted(seed_dir.glob("*.md")):
        meta, body = _parse_seed(path)
        doc_id = f"seed:{path.stem}"
        for n, chunk in enumerate(chunk_pages([(None, body)], target_words=80, overlap_words=20)):
            passages.append(
                Passage(
                    id=f"{doc_id}#{n}",
                    doc_id=doc_id,
                    title=meta.get("title", path.stem),
                    url=meta.get("url"),
                    page=None,
                    text=chunk.text,
                    source_type=meta.get("source_type", "project_notes"),
                )
            )
    return passages


def load_corpus_passages(corpus_path: Path = DEFAULT_CORPUS) -> list[Passage]:
    if not corpus_path.exists():
        return []
    passages: list[Passage] = []
    with corpus_path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                row = json.loads(line)
                passages.append(Passage(**{field: row.get(field) for field in Passage.__dataclass_fields__}))
    return passages


class KnowledgeBase:
    def __init__(self, corpus_path: Path | None = None, seed_dir: Path = SEED_DIR) -> None:
        self.corpus_path = Path(corpus_path or os.getenv("KNOWLEDGE_CORPUS", DEFAULT_CORPUS))
        self.seed_dir = seed_dir
        self._lock = threading.Lock()
        self._passages: list[Passage] | None = None
        self._index: BM25 | None = None

    def _load(self) -> None:
        with self._lock:
            if self._passages is not None:
                return
            corpus = load_corpus_passages(self.corpus_path)
            seed = load_seed_passages(self.seed_dir)
            passages = corpus + seed
            # The title is indexed with every passage, so a question that names the
            # document ("attendance policy") finds it even if the page text is OCR-noisy.
            self._index = BM25([tokenize(f"{p.title} {p.text}") for p in passages])
            self._passages = passages
            logger.info("Knowledge base: %d ingested passages, %d seed passages", len(corpus), len(seed))

    def reload(self) -> None:
        with self._lock:
            self._passages = None
            self._index = None
        self._load()

    @property
    def passages(self) -> list[Passage]:
        self._load()
        return self._passages or []

    def search(self, query: str, k: int = 4, max_per_doc: int = 2, expand: bool = True) -> list[dict[str, Any]]:
        """Top passages for `query`, at most `max_per_doc` from any one document.

        `expand=False` turns off the campus-shorthand query expansion (used by the
        retrieval evaluation's ablation)."""
        self._load()
        assert self._index is not None and self._passages is not None
        terms = expand_query(query) if expand else tokenize(query)
        if not terms:
            return []
        hits: list[dict[str, Any]] = []
        per_doc: dict[str, int] = {}
        for index, score in self._index.top_k(terms, k=max(k * 4, 10)):
            passage = self._passages[index]
            if per_doc.get(passage.doc_id, 0) >= max_per_doc:
                continue
            per_doc[passage.doc_id] = per_doc.get(passage.doc_id, 0) + 1
            text = passage.text if len(passage.text) <= SNIPPET_CHARS else passage.text[:SNIPPET_CHARS].rsplit(" ", 1)[0] + " ..."
            hits.append(
                {
                    "title": passage.title,
                    "page": passage.page,
                    "url": passage.url,
                    "text": text,
                    "snippet": best_snippet(passage.text, terms),
                    "score": round(score, 3),
                    "passage_id": passage.id,
                    "doc_id": passage.doc_id,
                    "source_type": passage.source_type,
                    "data_source": "project_notes" if passage.source_type == "project_notes" else "official_document",
                }
            )
            if len(hits) == k:
                break
        return hits

    def documents(self) -> list[dict[str, Any]]:
        seen: dict[str, dict[str, Any]] = {}
        for passage in self.passages:
            entry = seen.setdefault(
                passage.doc_id,
                {"doc_id": passage.doc_id, "title": passage.title, "url": passage.url, "source_type": passage.source_type, "passages": 0},
            )
            entry["passages"] += 1
        return sorted(seen.values(), key=lambda doc: doc["title"])


knowledge_base = KnowledgeBase()


def passage_to_row(passage: Passage) -> dict[str, Any]:
    return asdict(passage)
