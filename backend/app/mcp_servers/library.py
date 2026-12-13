from __future__ import annotations

import re
import logging
from html.parser import HTMLParser
from typing import Literal
from urllib.parse import urljoin

import httpx
from fastmcp import FastMCP

from app.data import MOCK_BOOKS, MOCK_DATA_NOTICE


logger = logging.getLogger(__name__)


class _KohaResultsParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict] = []
        self.record: dict | None = None
        self.div_classes: list[set[str]] = []
        self.title_active = False
        self.author_active = False
        self.availability_active = False
        self.title_parts: list[str] = []
        self.author_parts: list[str] = []
        self.availability_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = set((attributes.get("class") or "").split())

        if tag == "div":
            if "title_summary" in classes:
                self.record = {"href": ""}
                self.title_parts = []
                self.author_parts = []
                self.availability_parts = []
            if self.record is not None:
                self.div_classes.append(classes)
                if {"results_summary", "availability"}.issubset(classes):
                    self.availability_active = True
            return

        if self.record is None:
            return
        if tag == "a" and "title" in classes:
            self.title_active = True
            self.record["href"] = attributes.get("href") or ""
        elif tag == "ul" and {"author", "resource_list"}.issubset(classes):
            self.author_active = True

    def handle_data(self, data: str) -> None:
        if self.record is None:
            return
        if self.title_active:
            self.title_parts.append(data)
        if self.author_active:
            self.author_parts.append(data)
        if self.availability_active:
            self.availability_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self.title_active = False
        elif tag == "ul":
            self.author_active = False
        elif tag == "div" and self.record is not None and self.div_classes:
            classes = self.div_classes.pop()
            if {"results_summary", "availability"}.issubset(classes):
                self.availability_active = False
            if "title_summary" in classes:
                self._finish_record()

    def _finish_record(self) -> None:
        if self.record is None:
            return

        title = " ".join(" ".join(self.title_parts).split())
        if title:
            record_id = re.search(r"[?&]biblionumber=(\d+)", self.record["href"])
            availability = " ".join(" ".join(self.availability_parts).split())
            availability_lower = availability.lower()
            if "items available for loan" in availability_lower:
                status = "available"
            elif "currently on loan" in availability_lower:
                status = "borrowed"
            elif "items on hold" in availability_lower:
                status = "reserved"
            else:
                status = "unknown"
            authors = " ".join(" ".join(self.author_parts).split())
            self.results.append(
                {
                    "id": record_id.group(1) if record_id else f"koha-{len(self.results) + 1}",
                    "title": title,
                    "author": authors or "Author not listed",
                    "status": status,
                    "due": None,
                    "url": urljoin("http://opac.mgcl.iitr.ac.in/", self.record["href"]),
                    "availability": availability or "Availability not listed",
                    "data_source": "live",
                }
            )
        self.record = None
        self.div_classes = []
        self.title_active = False
        self.author_active = False
        self.availability_active = False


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

    def search_books(self, query: str | None = None, status: str | None = None) -> list[dict]:
        if not query or not query.strip():
            return []

        try:
            response = httpx.get(
                self.search_url,
                params={"q": query.strip()},
                headers={"User-Agent": "CampusIQ/1.0 (public catalog search)"},
                timeout=20.0,
                follow_redirects=True,
            )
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
def search_books(
    query: str,
    status: Literal["available", "borrowed", "reserved", "unknown"] | None = None,
) -> list[dict]:
    """Search the MGCL library catalog by book title, author, or topic.

    Use for questions about finding, borrowing, or checking availability of a book.
    `query` should contain only the title, author, or subject words (for example
    "introduction to algorithms" or "thermodynamics"). Optionally filter by status.
    """
    return library_server.search_books(query=query, status=status)


@library_mcp.tool
def stats() -> dict:
    """Return counts of available, borrowed, and reserved books (sample data only)."""
    return library_server.stats()
