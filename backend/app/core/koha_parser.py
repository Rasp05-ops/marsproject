"""Parser for Koha OPAC search result pages (the MGCL catalogue).

Kept free of FastAPI/FastMCP imports so it can be unit-tested offline.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import urljoin

OPAC_BASE = "http://opac.mgcl.iitr.ac.in/"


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
                    "url": urljoin(OPAC_BASE, self.record["href"]),
                    "availability": availability or "Availability not listed",
                    "data_source": "live",
                }
            )
        self.record = None
        self.div_classes = []
        self.title_active = False
        self.author_active = False
        self.availability_active = False
