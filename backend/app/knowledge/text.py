"""Tokenizing, query expansion and chunking for document retrieval."""
from __future__ import annotations

import re
from dataclasses import dataclass

# Small English stopword list: words that carry no retrieval signal in campus questions.
STOPWORDS = frozenset(
    """
    a an and are as at be been being but by can could did do does for from had has have how
    i if in into is it its me my of on or our shall should so than that the their them then
    there these they this those to was we were what when where which who whom why will with
    would you your yours about any all also am may might must no not only other per such
    tell show give get let want need please know
    """.split()
)

# Query-side expansion for campus shorthand. Keys and values are already tokenized forms.
EXPANSIONS: dict[str, tuple[str, ...]] = {
    "exam": ("examination",),
    "exams": ("examination",),
    "examination": ("exam",),
    "midsem": ("mid", "term", "examination"),
    "mte": ("mid", "term", "examination"),
    "endsem": ("end", "term", "examination"),
    "ete": ("end", "term", "examination"),
    "reexam": ("second", "examination", "re"),
    "vacation": ("holiday", "break"),
    "holiday": ("vacation",),
    "holidays": ("vacation",),
    "cheating": ("unfair", "means"),
    "copying": ("unfair", "means"),
    "malpractice": ("unfair", "means"),
    "ai": ("artificial", "intelligence", "disclosure"),
    "chatgpt": ("ai", "disclosure"),
    "minor": ("minor", "programme", "program"),
    "percentage": ("conversion", "formula"),
    "timing": ("timings", "hours"),
    "timings": ("hours",),
    "hours": ("timings",),
    "fine": ("fines", "dues"),
    "start": ("commencement", "begin"),
    "begin": ("commencement", "start"),
    "starts": ("commencement", "begin"),
    "release": ("communication",),
    "released": ("communication",),
    "result": ("grade", "communication"),
    "results": ("grade", "communication"),
}

_TOKEN = re.compile(r"[a-z0-9]+")


def _stem(word: str) -> str:
    """Strip common plural endings so "exams" matches "exam" and "classes" matches "class"."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("es") and word[:-2].endswith(("ss", "sh", "ch", "x", "z")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    """Lower-case word tokens with stopwords removed and plurals folded."""
    return [_stem(token) for token in _TOKEN.findall(text.lower()) if token not in STOPWORDS]


def expand_query(text: str) -> list[str]:
    """Tokenize a query and add synonyms for campus shorthand (mid-sem, re-exam, ...)."""
    raw = text.lower().replace("-", "")
    words = _TOKEN.findall(raw)
    tokens = [_stem(word) for word in words if word not in STOPWORDS]
    for word in words:
        for extra in EXPANSIONS.get(word, ()):
            tokens.append(_stem(extra))
    return tokens


@dataclass(frozen=True)
class Chunk:
    page: int | None
    text: str


def chunk_pages(pages: list[tuple[int | None, str]], target_words: int = 160, overlap_words: int = 40) -> list[Chunk]:
    """Split each page into overlapping word windows.

    Windows never cross a page boundary, so the page a passage cites is the page its
    text is on. Windows are built from whole lines, so a calendar row or a numbered
    rule is not cut in the middle when it can be avoided.
    """
    if overlap_words >= target_words:
        raise ValueError("overlap_words must be smaller than target_words")
    chunks: list[Chunk] = []
    for page, text in pages:
        lines = [line.split() for line in (text or "").splitlines() if line.split()]
        chunks.extend(Chunk(page=page, text=window) for window in _windows(lines, target_words, overlap_words))
    return chunks


def _windows(lines: list[list[str]], target_words: int, overlap_words: int) -> list[str]:
    windows: list[str] = []
    index = 0
    while index < len(lines):
        words: list[str] = []
        end = index
        while end < len(lines) and (not words or len(words) + len(lines[end]) <= target_words):
            words.extend(lines[end])
            end += 1
        windows.append(" ".join(words))
        if end >= len(lines):
            break
        # step back over whole lines until about `overlap_words` words are repeated
        back, repeated = end, 0
        while back > index + 1 and repeated < overlap_words:
            back -= 1
            repeated += len(lines[back])
        index = back if back > index else end
    return windows
