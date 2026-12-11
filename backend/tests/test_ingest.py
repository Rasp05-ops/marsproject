import io
import json

import pytest

from app.knowledge import ingest


def test_html_to_text_drops_scripts_and_navigation():
    html = "<html><head><script>x=1</script></head><body><nav>Menu</nav><h1>FAQ</h1><p>Open till midnight.</p></body></html>"
    text = ingest.clean(ingest.html_to_text(html))
    assert "x=1" not in text and "Menu" not in text
    assert "FAQ" in text and "Open till midnight." in text


def test_doc_id_is_stable_and_safe():
    assert ingest.doc_id_for("https://iitr.ac.in/a/General%20Notifications/101.5_Attendance_Policy.pdf") == "doc:101.5_Attendance_Policy.pdf"


def test_build_reports_errors_and_short_documents(monkeypatch):
    page = "<p>" + "Library opens at 8:30 am on weekdays. " * 10 + "</p>"
    responses = {"https://x/faq": (page.encode(), "text/html"), "https://x/tiny": (b"<p>hi</p>", "text/html")}

    def fake_fetch(url, timeout):
        if url not in responses:
            raise ConnectionError("offline")
        return responses[url]

    monkeypatch.setattr(ingest, "fetch", fake_fetch)
    sources = [{"title": "FAQ", "url": "https://x/faq"}, {"title": "Tiny", "url": "https://x/tiny"}, {"title": "Down", "url": "https://x/down"}]
    passages, report = ingest.build(sources, timeout=1)
    statuses = {entry["title"]: entry["status"] for entry in report}
    assert statuses["FAQ"] == "ok" and passages and passages[0].source_type == "official_page"
    assert statuses["Tiny"].startswith("skipped")
    assert statuses["Down"].startswith("error")


def test_pdf_pages_keep_page_numbers():
    reportlab = pytest.importorskip("reportlab")  # only used to make a fixture PDF
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    c = canvas.Canvas(buffer)
    c.drawString(50, 800, "First page text")
    c.showPage()
    c.drawString(50, 800, "Second page text")
    c.showPage()
    c.save()
    pages = ingest.pdf_pages(buffer.getvalue())
    assert [number for number, _ in pages] == [1, 2]
    assert "Second page" in pages[1][1]
