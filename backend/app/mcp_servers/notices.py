from __future__ import annotations

import asyncio
import html
import logging
import re
import time
from datetime import datetime

import httpx
from fastmcp import FastMCP

from app.data import MOCK_DATA_NOTICE, MOCK_NOTICES

logger = logging.getLogger(__name__)


class NoticesServer:
    source = "https://iitr.ac.in/Academics/Notifications.html"
    cache_seconds = 900
    _cache: list[dict] | None = None
    _cached_at = 0.0

    def _mock_notices(self, reason: str) -> list[dict]:
        logger.warning("IITR notice source unavailable; using labeled mock notices: %s", reason)
        return [
            {
                **notice,
                "title": f"{notice['title']} - MOCK DATA",
                "data_source": "mock",
            }
            for notice in MOCK_NOTICES
        ]

    def _fetch_public_notices(self) -> list[dict]:
        now = time.time()
        if self._cache is not None and now - self._cached_at < self.cache_seconds:
            return self._cache

        try:
            response = httpx.get(
                "https://iitr.ac.in/Academics/General%20Notifications.html",
                timeout=10.0,
                follow_redirects=True,
            )
            response.raise_for_status()
            pattern = re.compile(
                r'<div class="listItem" onclick="\{window\.location = \'([^\']+)\'\}">\s*<div class="ui intro-text ">\s*(.*?)\s*</div>',
                re.DOTALL,
            )
            notices = []
            for index, match in enumerate(pattern.findall(response.text)):
                url = html.unescape(match[0])
                title = re.sub(r"<[^>]+>", "", html.unescape(match[1]))
                title = re.sub(r"\s+", " ", title).strip()
                if not title:
                    continue
                date_match = re.search(
                    r"\b(\d{1,2})(?:st|nd|rd|th)?\s*,?\s+([A-Za-z]+)\s*,?\s+(\d{4})\b",
                    title,
                )
                notice_date = ""
                if date_match:
                    try:
                        notice_date = datetime.strptime(
                            " ".join(date_match.groups()),
                            "%d %B %Y",
                        ).date().isoformat()
                    except ValueError:
                        pass
                notices.append(
                    {
                        "id": f"iitr-notice-{index + 1}",
                        "title": title,
                        "from": "IIT Roorkee Academic Section",
                        "date": notice_date,
                        "urgent": False,
                        "url": url,
                        "data_source": "live",
                    }
                )
            if notices:
                self._cache = notices
                self._cached_at = now
                return notices
            return self._mock_notices("the public page contained no parseable notices")
        except httpx.HTTPError as exc:
            return self._mock_notices(str(exc))

    def list_notices(self, urgent: bool | None = None, limit: int | None = None) -> list[dict]:
        notices = self._fetch_public_notices()
        if urgent is not None:
            notices = [notice for notice in notices if notice["urgent"] is urgent]
        notices = sorted(notices, key=lambda notice: notice["date"], reverse=True)
        return notices[:limit] if limit else notices


notices_server = NoticesServer()


# --- MCP server -------------------------------------------------------------

notices_mcp = FastMCP(
    "notices",
    instructions="Official notifications from the IIT Roorkee Academic Section, fetched live.",
)


@notices_mcp.tool
async def list_notices(urgent: bool | None = None, limit: int = 5) -> list[dict]:
    """List the latest official academic notices and circulars, newest first.

    Use for notices, circulars, announcements, deadlines, fee payment, scholarships,
    registration, or hostel announcements.
    """
    return await asyncio.to_thread(notices_server.list_notices, urgent=urgent, limit=limit)
