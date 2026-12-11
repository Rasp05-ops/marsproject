import json

from app.knowledge.bm25 import BM25
from app.knowledge.store import KnowledgeBase, best_snippet
from app.knowledge.text import chunk_pages, expand_query, tokenize


def test_tokenize_folds_plurals_and_drops_stopwords():
    assert tokenize("The exams and classes are in the libraries") == ["exam", "class", "library"]


def test_expand_query_adds_campus_synonyms():
    terms = expand_query("when is mid-sem")
    assert {"mid", "term", "examination"} <= set(terms)


def test_chunks_never_cross_pages_and_keep_page_numbers():
    pages = [(1, "a b c\nd e f"), (2, "g h i")]
    chunks = chunk_pages(pages, target_words=100, overlap_words=10)
    assert [(c.page, c.text) for c in chunks] == [(1, "a b c d e f"), (2, "g h i")]


def test_chunks_overlap_within_a_page():
    text = "\n".join(f"w{i} x{i}" for i in range(30))  # 60 words, 2 per line
    chunks = chunk_pages([(1, text)], target_words=20, overlap_words=4)
    assert len(chunks) > 3
    first, second = chunks[0].text.split(), chunks[1].text.split()
    assert first[-4:] == second[:4]  # 4 words repeated across the boundary
    assert chunks[-1].text.endswith("w29 x29")


def test_bm25_prefers_rarer_matching_terms():
    docs = [["library", "timing"], ["library", "book"], ["exam", "date"]]
    index = BM25(docs)
    assert index.top_k(["timing"], 3)[0][0] == 0
    assert index.top_k(["nothing"], 3) == []
    assert index.idf["timing"] > index.idf["library"]


def test_store_search_cites_and_limits_per_document(tmp_path):
    corpus = tmp_path / "corpus.jsonl"
    rows = [
        {"id": f"doc:a#{i}", "doc_id": "doc:a", "title": "Attendance policy", "url": "https://x/a.pdf", "page": i + 1,
         "text": f"Attendance rule {i}. Coordinators may award marks for attendance.", "source_type": "official_pdf"}
        for i in range(3)
    ]
    corpus.write_text("\n".join(json.dumps(r) for r in rows))
    kb = KnowledgeBase(corpus_path=corpus, seed_dir=tmp_path / "no-seed")
    hits = kb.search("marks for attendance", k=5, max_per_doc=2)
    assert len(hits) == 2
    assert all(hit["url"] == "https://x/a.pdf" and hit["page"] for hit in hits)
    assert hits[0]["data_source"] == "official_document"


def test_bundled_seed_notes_answer_calendar_question():
    hits = KnowledgeBase(corpus_path=None).search("when is winter vacation", k=1)
    assert hits and "Winter vacation" in hits[0]["snippet"]


def test_best_snippet_picks_matching_sentence():
    text = "The library has many books. Timings are 8:30 am to 10 pm. Contact the desk."
    assert best_snippet(text, ["timing"]).startswith("Timings are")
