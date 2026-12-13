from __future__ import annotations

import asyncio
import logging
import re
from datetime import date
from functools import lru_cache
from typing import Any

from app.mcp_servers import SERVERS
from app.services import llm, mcp_registry

logger = logging.getLogger(__name__)


HELP_ANSWER = (
    "I can search the public MGCL catalog, show published institute calendar dates, "
    "and fetch official academic notices. Where sources are unavailable, I may return "
    "clearly labeled MOCK DATA. CampusIQ does not store personal records like grades or attendance."
)

SMALL_TALK_ANSWERS = {
    "hello": "Hello! Ask me to search the public library catalog, check institute calendar dates, or find official academic notices.",
    "hi": "Hi! Ask me to search the public library catalog, check institute calendar dates, or find official academic notices.",
    "hey": "Hey! Ask me to search the public library catalog, check institute calendar dates, or find official academic notices.",
}

HELP_PHRASES = {"help", "help me", "what can you do", "how can you help", "how can you help me", "what do you do"}

NO_ROUTE_ANSWER = (
    "I can help with public library catalog searches, institute calendar dates, and official academic notices. "
    "If a source is unavailable, any mock fallback will be labeled MOCK DATA."
)


# --- keyword routing (fallback when no LLM is configured) ----------------------

@lru_cache(maxsize=None)
def _term_pattern(term: str) -> re.Pattern[str]:
    # Whole words only, allowing simple plurals: "book" matches "books" but not
    # "bookmark"; "eat" does not match "great"; "fee" does not match "feedback".
    words = r"\s+".join(re.escape(word) for word in term.split())
    return re.compile(rf"\b{words}(?:s|es)?\b")


def _contains_any(message: str, terms: list[str]) -> bool:
    return any(_term_pattern(term).search(message) for term in terms)


LIBRARY_TERMS = ["book", "library", "borrow", "reserve", "textbook", "novel", "author", "catalog"]
CAFETERIA_TERMS = ["food", "menu", "eat", "cafeteria", "mess", "breakfast", "lunch", "snack", "dinner", "hungry"]
MEALS = ["breakfast", "lunch", "snacks", "dinner"]
EVENT_TERMS = ["event", "workshop", "fest", "club", "competition", "summit", "meetup", "thomso", "sangram"]
PERSONAL_RECORD_TERMS = ["attendance", "cgpa", "gpa", "grade", "my marks", "my result"]
PERSONAL_RECORD_ANSWER = (
    "CampusIQ is a shared campus app, so it doesn't store personal records like CGPA, grades or "
    "attendance. Check the institute ERP portal for those."
)
ACADEMIC_TERMS = [
    "course", "exam", "schedule", "timetable", "end sem",
    "mid sem", "mid term", "end term", "midterm", "endterm", "semester", "holiday",
]
NOTICE_TERMS = ["notice", "circular", "fee", "payment", "deadline", "scholarship", "hostel", "announcement"]
LIBRARY_QUERY_STOPWORDS = (
    r"\b(?:find|search|look up|books?|textbooks?|library|available|borrow|reserve|please|for|a|an|the|by|"
    r"author|is|are|there|any|on|about|in|do|does|we|you|have|i|me|my|can|could|show|get|want|"
    r"help|catalog|some|need)\b"
)


def canned_answer(message: str) -> str:
    text = " ".join(message.lower().strip().split())
    stripped = text.rstrip("?!.,")

    if stripped in SMALL_TALK_ANSWERS:
        return SMALL_TALK_ANSWERS[stripped]

    if stripped in {"how are you", "how is life", "what's up", "whats up"}:
        return "I'm good and ready to help with campus info. Try asking about lunch, events, books, exams, fees, or notices."

    # Exact phrases only, so "help me find a book" still reaches the tools.
    if stripped in HELP_PHRASES:
        return HELP_ANSWER

    return ""


def route_tools(message: str) -> list[tuple[str, dict[str, Any]]]:
    text = " ".join(message.lower().replace("-", " ").split())
    routes: list[tuple[str, dict[str, Any]]] = []

    if _contains_any(text, CAFETERIA_TERMS):
        meal = next((candidate for candidate in MEALS if _contains_any(text, [candidate.rstrip("s")])), "lunch")
        routes.append(("cafeteria.get_menu", {"meal": meal}))

    if _contains_any(text, EVENT_TERMS):
        routes.append(("events.list_upcoming_events", {"limit": 5}))

    if _contains_any(text, ACADEMIC_TERMS):
        routes.append(("academics.summary", {}))

    if _contains_any(text, NOTICE_TERMS):
        routes.append(("notices.list_notices", {"limit": 5}))

    # "available" alone is ambiguous ("is lunch available?"), so it only counts
    # toward the library when nothing else matched.
    if _contains_any(text, LIBRARY_TERMS) or (not routes and _contains_any(text, ["available"])):
        query = re.sub(LIBRARY_QUERY_STOPWORDS, " ", re.sub(r"[^\w\s]", " ", text))
        query = " ".join(query.split())
        if query:
            routes.insert(0, ("library.search_books", {"query": query}))

    return routes


# --- tool execution --------------------------------------------------------------

async def call_tool(tool_name: str, arguments: dict[str, Any] | None = None) -> Any:
    """Call a tool through its MCP server, or directly if MCP discovery is unavailable."""
    registry = await mcp_registry.discover_tools()
    if mcp_registry.resolve(tool_name, registry) is not None:
        return await mcp_registry.call_tool(tool_name, arguments)
    if tool_name in SERVERS:
        return await asyncio.to_thread(SERVERS[tool_name], **(arguments or {}))
    raise KeyError(f"Unknown tool: {tool_name}")


# --- deterministic answer formatting ---------------------------------------------

def answer_from_results(message: str, results: dict[str, Any]) -> str:
    text = message.lower()
    parts: list[str] = []

    if _contains_any(text, PERSONAL_RECORD_TERMS):
        parts.append(PERSONAL_RECORD_ANSWER)

    if "library.search_books" in results:
        books = results["library.search_books"][:3]
        if books:
            matches = "; ".join(
                f"{book['title']} by {book['author']} ({book['status']})"
                for book in books
            )
            source_label = "MOCK DATA: " if books[0].get("data_source") == "mock" else ""
            parts.append(f"{source_label}MGCL catalog results: {matches}.")
        else:
            parts.append("MGCL's public catalog returned no matching records.")

    if "cafeteria.get_menu" in results:
        menu = results["cafeteria.get_menu"]
        if menu["status"] in {"available", "mock"}:
            items = ", ".join(menu["items"])
            source_label = "MOCK DATA: " if menu["status"] == "mock" else ""
            disclaimer = f" {menu['message']}" if menu.get("message") else ""
            parts.append(
                f"{source_label}Cafeteria {menu['meal'].title()} example ({menu['timing']}): {items}.{disclaimer}"
            )

    event_key = next((key for key in ("events.list_upcoming_events", "events.list_events") if key in results), None)
    if event_key:
        events = results[event_key]
        upcoming = [event for event in events if date.fromisoformat(event["date"]) >= date.today()]
        if upcoming:
            first = upcoming[0]
            source_label = "MOCK DATA: " if first.get("data_source") == "mock" else "Published institute calendar date: "
            parts.append(f"{source_label}{first['name']} on {first['date']} ({first['time']}) at {first['venue']}.")
        elif events:
            parts.append("The published institute calendar dates in this release have passed.")
        else:
            parts.append("No upcoming institute events are listed.")
        if any(event.get("data_source") == "mock" for event in events):
            parts.append("MOCK DATA event examples are included and are not official campus events.")

    if "academics.summary" in results:
        summary = results["academics.summary"]
        exam_text = text.replace("-", " ")
        if _contains_any(exam_text, ["exam", "schedule", "timetable", "mid sem", "end sem", "mid term", "end term", "midterm", "endterm"]):
            calendar = summary["public_calendar"]
            parts.append(
                "Public academic calendar: mid-terms "
                f"{calendar['mid_term_exams'][0]} to {calendar['mid_term_exams'][1]}, "
                "end-terms "
                f"{calendar['end_term_exams'][0]} to {calendar['end_term_exams'][1]}. "
                f"Source: {calendar['calendar_url']}"
            )
        else:
            calendar = summary["public_calendar"]
            parts.append(
                f"{calendar['semester']}: classes began {calendar['classes_begin']}, last teaching day "
                f"{calendar['last_teaching_day']}. Source: {calendar['calendar_url']}"
            )

    if "notices.list_notices" in results:
        notices = results["notices.list_notices"]
        titles = "; ".join(notice["title"] for notice in notices[:3])
        label = "MOCK DATA: " if notices and notices[0].get("data_source") == "mock" else "Official notices: "
        parts.append(f"{label}{titles or 'no notices found'}.")

    if parts:
        return " ".join(parts)

    return "I checked the campus sources. Ask me about library books, cafeteria menus, events, academics, or notices."


# --- orchestration ----------------------------------------------------------------

async def run_assistant(message: str, provider: str | None = None, api_key: str | None = None) -> dict[str, Any]:
    llm_status = llm.status(provider=provider, api_key=api_key)

    direct_answer = canned_answer(message)
    if direct_answer:
        llm_status["answer_source"] = "canned"
        return {"answer": direct_answer, "routed_tools": [], "results": {}, "llm_status": llm_status}

    # 1. Native function calling over the tools discovered from the MCP servers.
    tools = await mcp_registry.discover_tools()
    loop = await llm.run_tool_loop(message, tools, call_tool, provider=provider, api_key=api_key)
    if loop is not None:
        answer = loop.answer or (answer_from_results(message, loop.results) if loop.results else "")
        if answer:
            llm_status = llm.status(provider=provider, api_key=api_key)
            llm_status.update(
                routing="llm",
                answer_source="llm" if loop.answer else "fallback",
                rejected_tools=loop.rejected,
            )
            return {
                "answer": answer,
                "routed_tools": [name for name, _ in loop.calls],
                "results": loop.results,
                "llm_status": llm_status,
            }

    # 2. Keyword routing when no LLM is configured or the LLM call failed.
    llm_status = llm.status(provider=provider, api_key=api_key)
    llm_status.update(mode="fallback", routing="keyword", answer_source="fallback")
    routed = route_tools(message)
    if not routed:
        personal = _contains_any(" ".join(message.lower().split()), PERSONAL_RECORD_TERMS)
        return {"answer": PERSONAL_RECORD_ANSWER if personal else NO_ROUTE_ANSWER, "routed_tools": [], "results": {}, "llm_status": llm_status}

    results: dict[str, Any] = {}
    for tool_name, args in routed:
        try:
            results[tool_name] = await call_tool(tool_name, args)
        except Exception as exc:
            logger.warning("Tool %s failed: %s", tool_name, exc)

    return {
        "answer": answer_from_results(message, results),
        "routed_tools": list(results),
        "results": results,
        "llm_status": llm_status,
    }
