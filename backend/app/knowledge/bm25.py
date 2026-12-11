"""Okapi BM25 ranking, implemented directly so it has no dependencies.

score(q, d) = sum over query terms t of
    idf(t) * tf(t, d) * (k1 + 1) / (tf(t, d) + k1 * (1 - b + b * |d| / avgdl))

idf(t) = ln(1 + (N - df(t) + 0.5) / (df(t) + 0.5))   (the "plus one" form, always > 0)

k1 controls term-frequency saturation, b controls document-length normalisation.
"""
from __future__ import annotations

import math
from collections import Counter


class BM25:
    def __init__(self, documents: list[list[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.term_freqs = [Counter(doc) for doc in documents]
        self.lengths = [len(doc) for doc in documents]
        self.n_docs = len(documents)
        self.avgdl = (sum(self.lengths) / self.n_docs) if self.n_docs else 0.0
        doc_freq: Counter[str] = Counter()
        for tf in self.term_freqs:
            doc_freq.update(tf.keys())
        self.idf = {
            term: math.log(1 + (self.n_docs - df + 0.5) / (df + 0.5))
            for term, df in doc_freq.items()
        }

    def score(self, query: list[str], index: int) -> float:
        tf = self.term_freqs[index]
        length_norm = 1 - self.b + self.b * (self.lengths[index] / self.avgdl if self.avgdl else 0.0)
        total = 0.0
        for term in set(query):
            freq = tf.get(term)
            if not freq:
                continue
            total += self.idf.get(term, 0.0) * freq * (self.k1 + 1) / (freq + self.k1 * length_norm)
        return total

    def top_k(self, query: list[str], k: int) -> list[tuple[int, float]]:
        """Indices and scores of the k best documents with a positive score, best first."""
        scored = [(i, self.score(query, i)) for i in range(self.n_docs)]
        scored = [item for item in scored if item[1] > 0]
        scored.sort(key=lambda item: (-item[1], item[0]))
        return scored[:k]
