#!/usr/bin/env python3
"""Simple integration smoke tests for the CampusIQ stack.

Run this after services are up (or while docker compose is running).
"""
import sys
from datetime import date
from urllib.parse import urlparse
import httpx

from app.core.koha_parser import _KohaResultsParser

BASE = "http://localhost:8000"


def is_iitr_url(url: str) -> bool:
    return urlparse(url).hostname == "iitr.ac.in" or (urlparse(url).hostname or "").endswith(".iitr.ac.in")


def expect_ok(path: str, timeout: float = 25.0):
    url = BASE + path
    r = httpx.get(url, timeout=timeout)
    print(path, r.status_code)
    r.raise_for_status()
    return r.json()


def test_assistant():
    url = BASE + "/api/assistant/query"
    payload = {"message": "What's for lunch today?"}
    r = httpx.post(url, json=payload, timeout=30.0)
    print("assistant:", r.status_code)
    r.raise_for_status()
    data = r.json()
    assert "answer" in data
    assert "mock data" in data.get("answer", "").lower()
    assert data["trace"]["total_ms"] >= 0 and data["trace"]["routing"] in {"llm", "keyword"}
    print("assistant answer:", data.get("answer")[:200])
    print("assistant routing:", data["trace"]["routing"], "| llm error:", data["trace"]["llm_error"])

    # A follow-up that only makes sense with the history.
    follow = httpx.post(url, json={"message": "and dinner?", "history": [
        {"role": "user", "text": "What's for lunch today?"}, {"role": "assistant", "text": data["answer"]}]}, timeout=30.0)
    follow.raise_for_status()
    assert any(tool.startswith("cafeteria.") for tool in follow.json()["routed_tools"])

    # Clients cannot send API keys or unknown providers.
    for bad in ({"message": "hi", "api_key": "sk-test"}, {"message": "hi", "provider": "not-a-provider"}):
        assert httpx.post(url, json=bad, timeout=10.0).status_code == 422

    metrics = httpx.get(BASE + "/api/metrics", timeout=10.0).json()
    assert metrics["requests"] >= 2 and metrics["latency_ms"]["p50"] is not None


def test_opac_result_parser():
    parser = _KohaResultsParser()
    parser.feed(
        '<div class="title_summary">'
        '<a href="/cgi-bin/koha/opac-detail.pl?biblionumber=42" class="title">Algorithms</a>'
        '<ul class="author resource_list"><li><a>Author Name</a></li></ul>'
        '<div class="results_summary availability">'
        '<span class="available"><strong>Items available for loan:</strong> (1)</span>'
        "</div></div>"
    )
    assert len(parser.results) == 1
    result = parser.results[0]
    assert result["id"] == "42"
    assert result["title"] == "Algorithms"
    assert result["author"] == "Author Name"
    assert result["status"] == "available"
    assert result["url"].endswith("biblionumber=42")
    assert result["data_source"] == "live"


def main():
    test_opac_result_parser()
    print("OPAC parser fixture: PASS")

    # health endpoints
    try:
        expect_ok("/health")
        dashboard = expect_ok("/api/dashboard")
        assert all(
            date.fromisoformat(event["date"]) >= date.today()
            for event in dashboard["upcoming_events"]
        )
        mcp_tools = {tool["name"]: tool for tool in expect_ok("/api/mcp/tools")["tools"]}
        for expected_tool in ("library.search_books", "cafeteria.get_menu", "events.list_upcoming_events",
                              "academics.summary", "academics.calendar", "notices.list_notices",
                              "handbook.search_documents"):
            assert expected_tool in mcp_tools, f"MCP discovery is missing {expected_tool}"
        assert "query" in mcp_tools["library.search_books"]["input_schema"]["properties"]
        menu_call = httpx.post(BASE + "/api/mcp/call", json={"tool": "cafeteria.get_menu", "arguments": {"meal": "dinner"}}, timeout=15.0)
        menu_call.raise_for_status()
        assert menu_call.json()["result"]["meal"] == "dinner"

        bad_meal = httpx.get(BASE + "/api/cafeteria/menu/brunch", timeout=10.0)
        assert bad_meal.status_code == 404, bad_meal.status_code

        documents = expect_ok("/api/documents")
        assert documents, "no searchable documents"
        hits = expect_ok("/api/documents/search?q=winter%20vacation&k=3")
        assert hits and all(hit["title"] and "text" in hit for hit in hits)

        calendar = expect_ok("/api/academics")
        assert calendar["public_calendar"]["retrieval_mode"] == "static_snapshot"
        assert calendar["personal_record"]["status"] == "not_connected"
        assert not {"courses", "cgpa", "profile", "average_attendance"} & set(calendar)
        assert not {"books_borrowed", "average_attendance"} & set(dashboard["stats"])

        menu = expect_ok("/api/cafeteria/menu")
        assert menu["status"] == "mock"
        assert menu["menus"]["lunch"]
        assert "MOCK DATA" in menu["message"]
        lunch = expect_ok("/api/cafeteria/menu/lunch")
        assert lunch["status"] == "mock" and lunch["data_source"] == "mock"

        events = expect_ok("/api/events")
        assert events and any(event["data_source"] == "official_static" for event in events)
        assert any(event["data_source"] == "mock" for event in events)
        assert all(
            is_iitr_url(event["url"]) if event["data_source"] == "official_static"
            else "DEMO" in event["name"]
            for event in events
        )

        stats = expect_ok("/api/library/stats")
        assert stats["data_source"] == "mock"
        assert all(isinstance(stats[key], int) for key in ("available", "borrowed", "reserved"))

        reservation = httpx.post(BASE + "/api/library/books/unknown/reserve", timeout=10.0)
        assert reservation.status_code == 501

        notices_response = httpx.get(BASE + "/api/notices", timeout=15.0)
        print("/api/notices", notices_response.status_code)
        notices_response.raise_for_status()
        notices = notices_response.json()
        assert notices and all(notice["data_source"] in ("live", "mock") for notice in notices)
        assert all(
            is_iitr_url(notice["url"]) if notice["data_source"] == "live"
            else "MOCK DATA" in notice["title"]
            for notice in notices
        )

        opac_response = httpx.get(BASE + "/api/library/books?query=algorithms", timeout=30.0)
        print("/api/library/books?query=algorithms", opac_response.status_code)
        opac_response.raise_for_status()
        books = opac_response.json()
        assert books and all(book["data_source"] in ("live", "mock") for book in books)
        assert all(
            book["url"].startswith("http://opac.mgcl.iitr.ac.in/")
            if book["data_source"] == "live"
            else "MOCK DATA" in book["availability"]
            for book in books
        )
    except Exception as exc:
        print("Smoke failed during basic endpoints:", exc)
        sys.exit(2)

    try:
        test_assistant()
    except Exception as exc:
        print("Assistant test failed:", exc)
        sys.exit(3)

    print("All smoke tests passed.")


if __name__ == "__main__":
    main()
