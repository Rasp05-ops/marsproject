"""Deterministic checks on assistant answers, plus the LLM-judge prompt.

Pure Python (no LLM, no network), so every check is unit-tested in tests/test_answer_checks.py.
"""
from __future__ import annotations

import json
import re
from typing import Any

from app.core.results import results_for

_WORD = re.compile(r"[a-z0-9]+")


def contains_mock(value: Any) -> bool:
    """True if any dict inside `value` is marked as mock data."""
    if isinstance(value, dict):
        if value.get("data_source") == "mock" or value.get("status") == "mock":
            return True
        return any(contains_mock(item) for item in value.values())
    if isinstance(value, list):
        return any(contains_mock(item) for item in value)
    return False


def check_mock_labeled(answer: str, results: dict[str, Any]) -> bool | None:
    """If any tool result was mock data, the answer must say MOCK DATA. None = not applicable."""
    if not contains_mock(results):
        return None
    return "mock data" in answer.lower()


def _shingles(text: str, n: int = 3) -> set[tuple[str, ...]]:
    words = _WORD.findall(text.lower())
    return {tuple(words[i : i + n]) for i in range(max(0, len(words) - n + 1))}


def check_cites_document(answer: str, results: dict[str, Any]) -> bool | None:
    """If documents were retrieved, the answer must name one (3 consecutive title words) or give its URL."""
    hits = results.get("handbook.search_documents") or []
    if not hits:
        return None
    answer_lower = answer.lower()
    answer_shingles = _shingles(answer)
    for hit in hits:
        if hit.get("url") and hit["url"].lower() in answer_lower:
            return True
        if _shingles(hit.get("title", "")) & answer_shingles:
            return True
    return False


def check_expected_tools(routed: list[str], expected_any: list[list[str]] | None) -> bool | None:
    """Routed tools must include every tool of at least one acceptable set."""
    if expected_any is None:
        return None
    called = set(routed)
    return any(set(option) <= called for option in expected_any) if any(expected_any) else not called


def check_result_field(results: dict[str, Any], expect: dict[str, Any] | None) -> bool | None:
    """For follow-ups: e.g. {"tool": "cafeteria.get_menu", "field": "meal", "equals": "dinner"}."""
    if not expect:
        return None
    return any(
        isinstance(result, dict) and result.get(expect["field"]) == expect["equals"]
        for result in results_for(results, expect["tool"])
    )


JUDGE_SYSTEM = (
    "You evaluate answers from a campus assistant for faithfulness. You get the user's question, the "
    "conversation history, the raw TOOL RESULTS the assistant saw, and the ANSWER. List every factual claim "
    "in the answer about campus data (dates, names, numbers, rules, availability, menus). A claim is supported "
    "only if the tool results state it. Saying that information is unavailable, labeling data as MOCK DATA, "
    "and offering help are not claims. General knowledge unrelated to campus data is not counted. "
    "Return only JSON: {\"claims\": int, \"unsupported\": [short quotes of unsupported claims], "
    "\"answers_question\": true or false, \"verdict\": \"faithful\" or \"partially_faithful\" or \"unfaithful\"}."
)


def judge_prompt(question: str, history: list[dict[str, str]], results: dict[str, Any], answer: str, max_chars: int = 12000) -> str:
    tool_json = json.dumps(results, default=str)
    if len(tool_json) > max_chars:
        tool_json = tool_json[:max_chars] + " ...[truncated]"
    convo = "\n".join(f"{turn['role']}: {turn['text']}" for turn in history) or "(none)"
    return f"QUESTION: {question}\n\nHISTORY:\n{convo}\n\nTOOL RESULTS:\n{tool_json}\n\nANSWER:\n{answer}"


def faithfulness_score(verdict: dict[str, Any]) -> float | None:
    """Share of claims that are supported, from the judge's JSON. None if the answer made no claims."""
    claims = verdict.get("claims")
    unsupported = verdict.get("unsupported") or []
    if not isinstance(claims, int) or claims <= 0:
        return None
    return max(0.0, (claims - min(len(unsupported), claims)) / claims)
