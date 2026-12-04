from __future__ import annotations

import re
from datetime import date
from typing import Any


from app.mcp_servers import SERVERS
from app.services import llm


HELP_ANSWER = (
    "I can search the public MGCL catalog, show published institute calendar dates, "
    "and fetch official academic notices. Where sources are unavailable, I may return "
    "clearly labeled MOCK DATA. Private student records and online reservations are not connected."
)

SMALL_TALK_ANSWERS = {
    "hello": "Hello! Ask me to search the public library catalog, check institute calendar dates, or find official academic notices.",
    "hi": "Hi! Ask me to search the public library catalog, check institute calendar dates, or find official academic notices.",
    "hey": "Hey! Ask me to search the public library catalog, check institute calendar dates, or find official academic notices.",
}


def _contains_any(message: str, terms: list[str]) -> bool:
    return any(term in message for term in terms)


def canned_answer(message: str) -> str:
    text = " ".join(message.lower().strip().split())
    stripped = text.rstrip("?!.,")

    if stripped in SMALL_TALK_ANSWERS:
        return SMALL_TALK_ANSWERS[stripped]

    if stripped in {"how are you", "how is life", "what's up", "whats up"}:
        return "I'm good and ready to help with campus info. Try asking about lunch, attendance, events, books, exams, fees, or notices."

    if _contains_any(text, ["what can you do", "how can you help", "help me", "help"]):
        return HELP_ANSWER

    return ""


def route_tools(message: str) -> list[tuple[str, dict[str, Any]]]:
    text = message.lower()
    routes: list[tuple[str, dict[str, Any]]] = []

    if _contains_any(text, ["book", "library", "borrow", "reserve", "available"]):
        query = re.sub(r"\b(?:find|search|look up|books?|library|available|borrow|reserve|please|for|a|the|by|author)\b", " ", text)
        query = " ".join(query.split())
        if query:
            routes.append(("library.search_books", {"query": query}))

    if _contains_any(text, ["food", "menu", "eat", "cafeteria", "breakfast", "lunch", "snacks", "dinner"]):
        meal = "lunch"
        for candidate in ["breakfast", "lunch", "snacks", "dinner"]:
            if candidate in text:
                meal = candidate
                break
        routes.append(("cafeteria.get_menu", {"meal": meal}))

    if _contains_any(text, ["event", "workshop", "fest", "club", "competition", "summit"]):
        routes.append(("events.list_events", {"limit": 5}))

    if _contains_any(text, ["attendance", "cgpa", "grade", "course", "exam", "schedule", "timetable", "end sem"]):
        routes.append(("academics.summary", {}))

    if _contains_any(text, ["notice", "circular", "fee", "payment", "deadline", "scholarship", "hostel"]):
        routes.append(("notices.list_notices", {"limit": 5}))

    if not routes:
        return []

    return routes


def call_tool(tool_name: str, arguments: dict[str, Any] | None = None) -> Any:
    if tool_name not in SERVERS:
        raise KeyError(f"Unknown tool: {tool_name}")
    return SERVERS[tool_name](**(arguments or {}))


def answer_from_results(message: str, results: dict[str, Any]) -> str:
    text = message.lower()
    parts: list[str] = []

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

    if "events.list_events" in results:
        events = results["events.list_events"]
        upcoming = [event for event in events if date.fromisoformat(event["date"]) >= date.today()]
        if upcoming:
            first = upcoming[0]
            source_label = "MOCK DATA: " if first.get("data_source") == "mock" else "Published institute calendar date: "
            parts.append(f"{source_label}{first['name']} on {first['time']} at {first['venue']}.")
        elif events:
            parts.append("The published institute calendar dates in this release have passed.")
        else:
            parts.append("No institute-wide public events calendar is available.")
        if any(event.get("data_source") == "mock" for event in events):
            parts.append("MOCK DATA event examples are included and are not official campus events.")

    if "academics.summary" in results:
        summary = results["academics.summary"]
        if "exam" in text or "schedule" in text or "timetable" in text:
            calendar = summary["public_calendar"]
            parts.append(
                "Public academic calendar: mid-terms "
                f"{calendar['mid_term_exams'][0]} to {calendar['mid_term_exams'][1]}, "
                "end-terms "
                f"{calendar['end_term_exams'][0]} to {calendar['end_term_exams'][1]}. "
                f"Source: {calendar['calendar_url']}"
            )
        elif "attendance" in text:
            courses = summary["courses"]
            detail = ", ".join(f"{course['name']} {course['attendance']}%" for course in courses)
            parts.append(f"MOCK DATA: sample course attendance only: {detail}. This is not a real student record.")
        elif "cgpa" in text or "grade" in text:
            parts.append(
                f"MOCK DATA: the sample CGPA is {summary['cgpa']} and sample course grades are not real student records."
            )
        else:
            parts.append("Student-specific grades, attendance, and timetables are not connected.")

    if "notices.list_notices" in results:
        notices = results["notices.list_notices"]
        titles = "; ".join(notice["title"] for notice in notices[:3])
        label = "MOCK DATA: " if notices and notices[0].get("data_source") == "mock" else "Official notices: "
        parts.append(f"{label}{titles or 'no notices found'}.")

    if parts:
        return " ".join(parts)

    return "I checked the campus sources. Ask me about library books, cafeteria menus, events, academics, or notices."


def run_assistant(message: str, provider: str | None = None, api_key: str | None = None) -> dict[str, Any]:
    direct_answer = canned_answer(message)
    if direct_answer:
        llm_status = llm.status(provider=provider, api_key=api_key)
        llm_status["answer_source"] = "canned"
        return {
            "answer": direct_answer,
            "routed_tools": [],
            "results": {},
            "llm_status": llm_status,
        }

    # Try to get a plan from the LLM first. If LLM is not configured or planning
    # fails, fall back to the existing rule-based router.
    routed = llm.plan_tools(message, provider=provider, api_key=api_key) or route_tools(message)
    if not routed:
        return {
            "answer": "I can help with public library catalog searches, institute calendar dates, and official academic notices. If a source is unavailable, any mock fallback will be labeled MOCK DATA.",
            "routed_tools": [],
            "results": {},
            "llm_status": {"mode": "fallback", "provider": "none", "answer_source": "fallback"},
        }
    results = {tool_name: call_tool(tool_name, args) for tool_name, args in routed}

    # Let the LLM synthesize the final answer from results when available.
    llm_answer = llm.generate_answer(message, results, provider=provider, api_key=api_key)
    answer = llm_answer or answer_from_results(message, results)
    llm_status = llm.status(provider=provider, api_key=api_key)
    llm_status["answer_source"] = "llm" if llm_answer else "fallback"
    if not llm_answer:
        llm_status["mode"] = "fallback"

    return {
        "answer": answer,
        "routed_tools": [tool_name for tool_name, _ in routed],
        "results": results,
        "llm_status": llm_status,
    }
