"""Deterministic answers built from tool results, used when no LLM answer is available.

Every answer that rests on sample data says MOCK DATA, and every document answer cites
its source, so the fallback keeps the same honesty rules as the LLM path.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.core.keyword_router import contains_any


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

    if "academics.low_attendance" in results:
        courses = results["academics.low_attendance"]
        if courses:
            detail = ", ".join(f"{course['name']} {course['attendance']}%" for course in courses)
            parts.append(f"MOCK DATA: sample courses below the attendance threshold: {detail}. This is not a real student record.")
        else:
            parts.append("MOCK DATA: no sample courses are below the attendance threshold.")

    if "academics.calendar" in results:
        calendar = results["academics.calendar"]
        if contains_any(text, ["holiday", "day off", "vacation"]):
            holidays = ", ".join(f"{h['name']} {h['date']}" for h in calendar.get("holidays", []))
            vacation = calendar.get("ug_winter_vacation")
            extra = f" UG winter vacation: {vacation[0]} to {vacation[1]}." if vacation else ""
            parts.append(f"Holidays in the published calendar: {holidays}.{extra} Source: {calendar['calendar_url']}")
        elif contains_any(text, ["registration", "spring"]):
            parts.append(
                f"Spring registration is {calendar['spring_registration'][0]} to {calendar['spring_registration'][1]} "
                f"and spring classes begin {calendar['spring_classes_begin']}. Source: {calendar['calendar_url']}"
            )
        else:
            parts.append(
                "Published academic calendar: mid-terms "
                f"{calendar['mid_term_exams'][0]} to {calendar['mid_term_exams'][1]}, "
                f"end-terms {calendar['end_term_exams'][0]} to {calendar['end_term_exams'][1]}, "
                f"re-exams {calendar['re_exam'][0]} to {calendar['re_exam'][1]}. "
                f"Source: {calendar['calendar_url']}"
            )

    if "academics.summary" in results:
        summary = results["academics.summary"]
        if contains_any(text, ["attendance"]):
            courses = summary["courses"]
            detail = ", ".join(f"{course['name']} {course['attendance']}%" for course in courses)
            parts.append(f"MOCK DATA: sample course attendance only: {detail}. This is not a real student record.")
        elif contains_any(text, ["cgpa", "gpa"]):
            parts.append(f"MOCK DATA: the sample CGPA is {summary['cgpa']}. This is not a real student record.")
        else:
            grades = ", ".join(f"{course['name']} {course['grade']}" for course in summary["courses"])
            parts.append(f"MOCK DATA: sample CGPA {summary['cgpa']}; sample grades: {grades}. This is not a real student record.")

    if "handbook.search_documents" in results:
        hits = results["handbook.search_documents"] or []
        if hits:
            top = hits[0]
            page = f", page {top['page']}" if top.get("page") else ""
            snippet = top.get("snippet") or top["text"]
            label = "From CampusIQ notes" if top.get("data_source") == "project_notes" else "From the official document"
            parts.append(f"{label} \"{top['title']}\"{page}: {snippet} (Source: {top.get('url') or top['title']})")
        else:
            parts.append("No official document passage matched this question.")

    if "notices.list_notices" in results:
        notices = results["notices.list_notices"]
        titles = "; ".join(notice["title"] for notice in notices[:3])
        label = "MOCK DATA: " if notices and notices[0].get("data_source") == "mock" else "Official notices: "
        parts.append(f"{label}{titles or 'no notices found'}.")

    if parts:
        return " ".join(parts)

    return "I checked the campus sources. Ask me about library books, cafeteria menus, events, academics, or notices."
