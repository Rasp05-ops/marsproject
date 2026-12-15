"""The MGCL OPAC is reached through the Vercel relay when OPAC_RELAY_URL is set."""

import httpx
import jwt

from app import auth
from app.mcp_servers import library
from tests.test_koha_parser import PAGE


def test_search_goes_through_the_relay_with_a_signed_token(monkeypatch):
    monkeypatch.setenv("OPAC_RELAY_URL", "https://campusiq.example/api/opac/search")
    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    seen = {}

    def fake_get(url, params=None, headers=None, **kwargs):
        seen.update(url=url, params=params, headers=headers)
        return httpx.Response(200, text=PAGE, request=httpx.Request("GET", url))

    monkeypatch.setattr(library.httpx, "get", fake_get)
    books = library.library_server.search_books("algorithms")

    assert seen["url"] == "https://campusiq.example/api/opac/search"
    assert seen["params"] == {"q": "algorithms"}
    token = seen["headers"]["Authorization"].removeprefix("Bearer ")
    assert jwt.decode(token, "test-secret", algorithms=["HS256"])["purpose"] == "opac-relay"
    assert [book["title"] for book in books] == ["Algorithms", "Thermo & Heat"]
    assert all(book.get("data_source") != "mock" for book in books)


def test_relay_failure_falls_back_to_labeled_mock_records(monkeypatch):
    monkeypatch.setenv("OPAC_RELAY_URL", "https://campusiq.example/api/opac/search")
    monkeypatch.setattr(
        library.httpx, "get",
        lambda url, **kw: httpx.Response(502, text="unreachable", request=httpx.Request("GET", url)),
    )
    books = library.library_server.search_books("algorithms")
    assert books and all(book["data_source"] == "mock" for book in books)


def test_relay_token_is_not_a_session(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    try:
        auth.read_session(auth.relay_token())
    except auth.HTTPException as exc:
        assert exc.status_code == 401
    else:
        raise AssertionError("a relay token must not work as a student session")
