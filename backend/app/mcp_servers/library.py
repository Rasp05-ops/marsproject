from __future__ import annotations

import asyncio
import logging
import os
from typing import Literal

import httpx
from fastmcp import FastMCP

from app.data import MOCK_BOOKS, MOCK_DATA_NOTICE
from app.core.koha_parser import _KohaResultsParser  # re-exported for tests


logger = logging.getLogger(__name__)


class LibraryServer:
    source = "http://opac.mgcl.iitr.ac.in/"
    catalog_url = "http://opac.mgcl.iitr.ac.in/"
    search_url = "http://opac.mgcl.iitr.ac.in/cgi-bin/koha/opac-search.pl"

    def _mock_search(self, query: str, status: str | None) -> list[dict]:
        terms = query.lower().split()
        books = [
            dict(book)
            for book in MOCK_BOOKS
            if all(term in f"{book['title']} {book['author']}".lower() for term in terms)
        ]
        if not books:
            books = [
                {
                    "id": "mock-search-unavailable",
                    "title": f"Mock search result for '{query}'",
                    "author": "CampusIQ demo data",
                    "status": "unknown",
                    "due": None,
                    "url": None,
                    "availability": f"{MOCK_DATA_NOTICE} Live catalog search was unavailable.",
                    "data_source": "mock",
                }
            ]
        if status:
            books = [book for book in books if book["status"] == status]
        return books

    def _fetch_results_page(self, query: str) -> httpx.Response:
        """The OPAC refuses connections from Render, so in production the page is fetched
        through a Vercel Function in Mumbai (OPAC_RELAY_URL). Parsing stays here either way."""
        relay = os.getenv("OPAC_RELAY_URL", "").strip()
        if relay:
            from app.auth import relay_token

            return httpx.get(
                relay,
                params={"q": query},
                headers={"Authorization": f"Bearer {relay_token()}", "User-Agent": "CampusIQ/1.0"},
                timeout=25.0,
            )
        return httpx.get(
            self.search_url,
            params={"q": query},
            headers={"User-Agent": "CampusIQ/1.0 (public catalog search)"},
            timeout=20.0,
            follow_redirects=True,
        )

    def search_books(self, query: str | None = None, status: str | None = None) -> list[dict]:
        if not query or not query.strip():
            return []

        try:
            response = self._fetch_results_page(query.strip())
            response.raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning("MGCL OPAC search failed; returning labeled mock records: %s", exc)
            return self._mock_search(query.strip(), status)

        parser = _KohaResultsParser()
        parser.feed(response.text)
        results = parser.results
        if status:
            results = [book for book in results if book["status"] == status]
        return results

    def stats(self) -> dict[str, int | str]:
        return {
            "available": sum(book["status"] == "available" for book in MOCK_BOOKS),
            "borrowed": sum(book["status"] == "borrowed" for book in MOCK_BOOKS),
            "reserved": sum(book["status"] == "reserved" for book in MOCK_BOOKS),
            "data_source": "mock",
            "message": f"{MOCK_DATA_NOTICE} OPAC does not provide account or total-catalog statistics.",
        }

    def reserve(self, book_id: str) -> dict | None:
        return None


library_server = LibraryServer()


# --- MCP server -------------------------------------------------------------

library_mcp = FastMCP(
    "library",
    instructions="Search the IIT Roorkee Mahatma Gandhi Central Library (MGCL) public OPAC catalog.",
)


@library_mcp.tool
async def search_books(
    query: str,
    status: Literal["available", "borrowed", "reserved", "unknown"] | None = None,
) -> list[dict]:
    """Search the MGCL library catalog by book title, author, or topic.

    Use for questions about finding, borrowing, or checking availability of a book.
    `query` should contain only the title, author, or subject words (for example
    "introduction to algorithms" or "thermodynamics"). Optionally filter by status.
    """
    return await asyncio.to_thread(library_server.search_books, query=query, status=status)


@library_mcp.tool
async def stats() -> dict:
    """Return counts of available, borrowed, and reserved books (sample data only)."""
    return await asyncio.to_thread(library_server.stats)
