"""Download the official documents in sources.json and build corpus.jsonl.

Run from backend/:

    python -m app.knowledge.ingest            # fetch every source, rebuild the corpus
    python -m app.knowledge.ingest --dry-run  # fetch and report, write nothing

PDFs are read with pypdf, one text block per page, so passages keep their page
number. HTML pages are reduced to visible text. A document that yields almost no
text (a scan without an OCR layer) is reported and skipped rather than indexed
as noise. Each run also writes corpus_manifest.json with per-document status.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

from app.knowledge.store import DEFAULT_CORPUS, HERE, Passage, passage_to_row
from app.knowledge.text import chunk_pages

SOURCES = HERE / "sources.json"
MANIFEST = HERE / "corpus_manifest.json"
MIN_CHARS = 200
USER_AGENT = "CampusIQ/1.0 (document indexing for a student campus assistant)"


class _VisibleText(HTMLParser):
    SKIP = {"script", "style", "noscript", "head", "nav", "footer"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skipping = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skipping += 1
        elif tag in {"p", "br", "li", "tr", "h1", "h2", "h3", "h4", "div"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skipping:
            self.skipping -= 1

    def handle_data(self, data):
        if not self.skipping:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _VisibleText()
    parser.feed(html)
    return "".join(parser.parts)


def clean(text: str) -> str:
    text = text.replace(" ", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def pdf_pages(data: bytes) -> list[tuple[int, str]]:
    from pypdf import PdfReader  # imported here so the rest of the package needs no pypdf

    reader = PdfReader(io.BytesIO(data))
    return [(number, clean(page.extract_text() or "")) for number, page in enumerate(reader.pages, 1)]


def doc_id_for(url: str) -> str:
    name = url.rstrip("/").rsplit("/", 1)[-1]
    return "doc:" + re.sub(r"[^A-Za-z0-9._-]+", "_", name)


def fetch(url: str, timeout: float) -> tuple[bytes, str]:
    import httpx

    response = httpx.get(url, timeout=timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT})
    response.raise_for_status()
    return response.content, response.headers.get("content-type", "")


def build(sources: list[dict], timeout: float) -> tuple[list[Passage], list[dict]]:
    passages: list[Passage] = []
    report: list[dict] = []
    for source in sources:
        url, title = source["url"], source["title"]
        entry = {"title": title, "url": url, "status": "ok", "pages": 0, "chars": 0, "passages": 0}
        try:
            data, content_type = fetch(url, timeout)
            is_pdf = url.lower().endswith(".pdf") or "pdf" in content_type
            if is_pdf:
                pages = pdf_pages(data)
                source_type = "official_pdf"
            else:
                pages = [(None, clean(html_to_text(data.decode("utf-8", errors="replace"))))]
                source_type = "official_page"
            chars = sum(len(text) for _, text in pages)
            entry.update(pages=len(pages), chars=chars)
            if chars < MIN_CHARS:
                entry["status"] = "skipped: too little text (a scan without OCR, or an empty page)"
            else:
                doc_id = doc_id_for(url)
                for n, chunk in enumerate(chunk_pages(pages)):
                    passages.append(
                        Passage(
                            id=f"{doc_id}#{n}",
                            doc_id=doc_id,
                            title=title,
                            url=url,
                            page=chunk.page,
                            text=chunk.text,
                            source_type=source_type,
                        )
                    )
                    entry["passages"] += 1
        except Exception as exc:  # one bad source must not stop the rest
            entry["status"] = f"error: {type(exc).__name__}: {exc}"
        report.append(entry)
        print(f"  {entry['status'][:40]:<40} {entry['passages']:>4} passages  {title}", flush=True)
    return passages, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sources", type=Path, default=SOURCES)
    parser.add_argument("--out", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    sources = json.loads(args.sources.read_text(encoding="utf-8"))
    print(f"Ingesting {len(sources)} sources...")
    passages, report = build(sources, args.timeout)
    ok = sum(1 for entry in report if entry["status"] == "ok")
    print(f"{ok}/{len(sources)} documents indexed, {len(passages)} passages.")

    if args.dry_run:
        return 0
    if not passages:
        print("Nothing was fetched; keeping the existing corpus.", file=sys.stderr)
        return 1

    tmp = args.out.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        for passage in passages:
            handle.write(json.dumps(passage_to_row(passage), ensure_ascii=False) + "\n")
    tmp.replace(args.out)  # atomic swap: a failed run never leaves a half-written corpus
    MANIFEST.write_text(
        json.dumps({"built_at": datetime.now(timezone.utc).isoformat(), "documents": report}, indent=2),
        encoding="utf-8",
    )
    print(f"Wrote {args.out.name} and {MANIFEST.name}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
