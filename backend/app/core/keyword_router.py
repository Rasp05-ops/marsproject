"""Deterministic routing used when no LLM is configured or the LLM call fails.

Also the baseline that the routing evaluation compares the LLM against.
Matching is on whole words (with simple plurals), never substrings, so "weather"
does not trigger the menu and "notebook" does not trigger the library.
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

HELP_ANSWER = (
    "I can search the public MGCL catalog, answer questions from official IIT Roorkee documents "
    "(academic calendars and Senate notifications), show institute dates, and fetch official "
    "academic notices. Where sources are unavailable, I may return clearly labeled MOCK DATA. "
    "Private student records and online reservations are not connected."
)

SMALL_TALK_ANSWERS = {
    "hello": "Hello! Ask me to search the library catalog, look up an academic rule or date, or find official notices.",
    "hi": "Hi! Ask me to search the library catalog, look up an academic rule or date, or find official notices.",
    "hey": "Hey! Ask me to search the library catalog, look up an academic rule or date, or find official notices.",
}

HELP_PHRASES = {"help", "help me", "what can you do", "how can you help", "how can you help me", "what do you do"}

NO_ROUTE_ANSWER = (
    "I can help with library catalog searches, academic rules and dates from official documents, "
    "and official academic notices. If a source is unavailable, any mock fallback will be labeled MOCK DATA."
)


@lru_cache(maxsize=None)
def _term_pattern(term: str) -> re.Pattern[str]:
    # Whole words only, allowing simple plurals: "book" matches "books" but not
    # "bookmark"; "eat" does not match "great"; "fee" does not match "feedback".
    words = r"\s+".join(re.escape(word) for word in term.split())
    return re.compile(rf"\b{words}(?:s|es)?\b")


def contains_any(message: str, terms: list[str]) -> bool:
    return any(_term_pattern(term).search(message) for term in terms)


LIBRARY_TERMS = ["book", "library", "borrow", "reserve", "textbook", "novel", "author", "catalog", "mgcl"]
# Library questions about the service itself, not about a title: answered from documents.
LIBRARY_INFO_TERMS = [
    "timing", "hour", "open", "opening", "close", "closing", "membership", "member", "elibrary",
    "e library", "remote access", "ebook", "e book", "seat", "contact", "fine",
]
CAFETERIA_TERMS = ["food", "menu", "eat", "cafeteria", "breakfast", "lunch", "snack", "dinner", "hungry"]
MEALS = ["breakfast", "lunch", "snacks", "dinner"]
EVENT_TERMS = ["event", "workshop", "fest", "club", "competition", "summit", "meetup", "thomso", "sangram"]
LOW_ATTENDANCE_TERMS = ["short on attendance", "low attendance", "attendance shortage", "below"]
# The mock student record (academics.summary) vs official calendar dates (academics.calendar).
RECORD_TERMS = ["attendance", "cgpa", "gpa", "grade", "course", "marks", "score"]
CALENDAR_TERMS = [
    "exam", "schedule", "timetable", "end sem", "mid sem", "mid term", "end term", "midterm",
    "endterm", "semester", "holiday", "day off", "registration",
]
NOTICE_TERMS = ["notice", "circular", "fee", "payment", "deadline", "scholarship", "hostel", "announcement"]
# Rules and official procedures live in the documents, not in the mock student record.
POLICY_TERMS = ["policy", "rule", "regulation", "guideline", "procedure", "allowed", "penalty", "eligible", "eligibility"]
HANDBOOK_TERMS = POLICY_TERMS + [
    "unfair means", "cheating", "copying", "malpractice", "percentage", "conversion", "convert",
    "moderation", "disclosure", "ai use", "second examination", "re exam", "reexam", "medical ground",
    "academic bank", "credit", "minor", "convocation", "winter vacation", "vacation", "mess",
    "elibrary", "e library", "remote access", "ebook", "e book",
]
# Questions about a rule or procedure are answered from documents, not from the mock
# student record, even when they mention exams, CGPA or attendance.
RULE_TERMS = POLICY_TERMS + [
    "unfair means", "cheating", "copying", "malpractice", "percentage", "conversion", "convert",
    "moderation", "disclosure", "academic bank",
]
MESS_TERMS = ["mess"]
LIBRARY_QUERY_STOPWORDS = (
    r"\b(?:find|search|look up|books?|textbooks?|library|mgcl|available|borrow|reserve|please|for|a|an|the|by|"
    r"author|is|are|there|any|on|about|in|do|does|we|you|have|i|me|my|can|could|show|get|want|"
    r"help|catalog|some|need|anything)\b"
)


def normalize(message: str) -> str:
    return " ".join(message.lower().replace("-", " ").split())


def canned_answer(message: str) -> str:
    text = " ".join(message.lower().strip().split())
    stripped = text.rstrip("?!.,")

    if stripped in SMALL_TALK_ANSWERS:
        return SMALL_TALK_ANSWERS[stripped]

    if stripped in {"how are you", "how is life", "what's up", "whats up"}:
        return "I'm good and ready to help with campus info. Try asking about lunch, attendance rules, events, books, exams, or notices."

    # Exact phrases only, so "help me find a book" still reaches the tools.
    if stripped in HELP_PHRASES:
        return HELP_ANSWER

    return ""


def route_tools(message: str) -> list[tuple[str, dict[str, Any]]]:
    """Pick tools for one message from its words alone."""
    text = normalize(message)
    routes: list[tuple[str, dict[str, Any]]] = []
    policy = contains_any(text, POLICY_TERMS)
    library_word = contains_any(text, LIBRARY_TERMS)
    library_info = library_word and contains_any(text, LIBRARY_INFO_TERMS)
    rules = contains_any(text, RULE_TERMS) or library_info

    # "mess" alone is a menu question; "mess" with a policy word is a rules question.
    if contains_any(text, CAFETERIA_TERMS) or (contains_any(text, MESS_TERMS) and not policy):
        meal = next((candidate for candidate in MEALS if contains_any(text, [candidate.rstrip("s")])), "lunch")
        routes.append(("cafeteria.get_menu", {"meal": meal}))

    if contains_any(text, EVENT_TERMS):
        routes.append(("events.list_upcoming_events", {"limit": 5}))

    if not rules:
        if contains_any(text, LOW_ATTENDANCE_TERMS) and contains_any(text, ["attendance"]):
            threshold = re.search(r"\b(\d{1,3})\s*%", text)
            routes.append(("academics.low_attendance", {"threshold": int(threshold.group(1))} if threshold else {}))
        elif contains_any(text, RECORD_TERMS):
            routes.append(("academics.summary", {}))
        if contains_any(text, CALENDAR_TERMS):
            routes.append(("academics.calendar", {}))

    if contains_any(text, NOTICE_TERMS):
        routes.append(("notices.list_notices", {"limit": 5}))

    handbook = library_info or (contains_any(text, HANDBOOK_TERMS) and not (contains_any(text, MESS_TERMS) and not policy))
    if handbook:
        routes.append(("handbook.search_documents", {"query": message.strip()[:300]}))

    # "available" alone is ambiguous ("is lunch available?"), so it only counts
    # toward the library when nothing else matched.
    if (library_word and not library_info) or (not routes and contains_any(text, ["available"])):
        query = re.sub(LIBRARY_QUERY_STOPWORDS, " ", re.sub(r"[^\w\s]", " ", text))
        query = " ".join(query.split())
        if query:
            routes.insert(0, ("library.search_books", {"query": query}))

    return routes


def route_with_history(message: str, history: list[dict[str, str]] | None = None) -> tuple[list[tuple[str, dict[str, Any]]], bool]:
    """Route a message; if it routes nowhere, retry with the previous user turn prepended.

    Handles short follow-ups such as "and tomorrow?" or "what about Thomso then?".
    Returns (routes, used_history).
    """
    routes = route_tools(message)
    if routes or not history:
        return routes, False
    previous = next((turn.get("text", "") for turn in reversed(history) if turn.get("role") == "user"), "")
    if not previous:
        return routes, False
    contextual = route_tools(f"{previous} {message}")
    return contextual, bool(contextual)
