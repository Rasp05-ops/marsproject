"""The checker agent and the assistant fixes it builds on, with scripted models and the real MCP servers."""
import asyncio
import json
import time
from datetime import datetime, timezone

import pytest

pytest.importorskip("fastmcp")

from app.core.results import add_result, results_for  # noqa: E402
from app.core.tracing import metrics  # noqa: E402
from app.services import assistant, checker, llm  # noqa: E402

CALENDAR = llm._Call("1", "academics__calendar", {})
SEARCH = llm._Call("2", "handbook__search_documents", {"query": "library timings during exams"})
SUPPORTED = json.dumps({"supported": True, "issues": []})
WRONG_DATE = json.dumps({"supported": False, "issues": ["End-terms start on 13 November, not 20 November."]})


class Script:
    """A model that replays scripted turns; each is reply text, a list of calls, or an exception."""

    def __init__(self, *turns):
        self.turns = list(turns)
        self.sent, self.fed_back = [], []

    def add_history(self, turns):
        pass

    def add_user(self, text):
        self.sent.append(text)

    def add_results(self, outputs):
        self.fed_back.extend(outputs)

    def generate(self):
        turn = self.turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        usage = llm._Usage(input_tokens=100, output_tokens=10)
        return (turn, [], usage) if isinstance(turn, str) else ("", turn, usage)


@pytest.fixture
def agents(monkeypatch):
    """Install scripted models: the assistant's, and the checker's (chosen by its instructions)."""
    offered = {}

    def install(writer, reviewer=None):
        def make(tools, provider, system=llm.SYSTEM_PROMPT):
            role = "checker" if system == checker.CHECKER_PROMPT else "assistant"
            offered[role] = set(tools)
            return reviewer if role == "checker" else writer

        monkeypatch.setattr(llm, "_make_session", make)
        return offered

    metrics.clear()
    return install


def ask(message="When do end-terms start?", check=True):
    return asyncio.run(assistant.run_assistant(message, check=check))


def test_supported_draft_is_sent_unchanged(agents):
    reviewer = Script(SUPPORTED)
    offered = agents(Script([CALENDAR], "End-terms start on 13 November."), reviewer)
    response = ask()
    assert response["answer"] == "End-terms start on 13 November."
    check = response["trace"]["check"]
    assert check["status"] == "passed" and check["llm_rounds"] == 1 and check["tokens"] == {"input": 100, "output": 10}
    assert response["trace"]["tokens"] == {"input": 300, "output": 30}  # the total includes the checker
    assert offered["checker"] == set(checker.CHECKED_TOOLS)
    assert "End-terms start on 13 November." in reviewer.sent[0] and "2026-11-13" in reviewer.sent[0]
    assert metrics.summary()["checks"] == {"passed": 1}


def test_wrong_draft_goes_back_to_the_assistant(agents):
    writer = Script([CALENDAR], "End-terms start on 20 November.", "End-terms start on 13 November.")
    agents(writer, Script(WRONG_DATE))
    response = ask()
    assert response["answer"] == "End-terms start on 13 November."
    assert response["trace"]["check"]["status"] == "revised"
    assert "13 November, not 20" in writer.sent[-1]


def test_evidence_the_checker_finds_reaches_the_assistant_and_the_citations(agents):
    writer = Script([CALENDAR], "Draft.", "Corrected.")
    agents(writer, Script([SEARCH], WRONG_DATE))
    response = ask()
    assert "midnight" in writer.sent[-1]
    assert response["results"]["handbook.search_documents"]
    assert response["routed_tools"] == ["academics.calendar"]  # routing still means the assistant's own choice


@pytest.mark.parametrize("reply", ["not json", '{"supported": false}', RuntimeError("quota exceeded")])
def test_checker_failure_keeps_the_draft(agents, reply):
    agents(Script([CALENDAR], "Draft."), Script(reply))
    response = ask()
    assert response["answer"] == "Draft."
    assert response["trace"]["check"]["status"] == "unavailable"
    assert response["trace"]["routing"] == "llm" and response["trace"]["llm_error"] is None


def test_failed_revision_is_flagged(agents):
    agents(Script([CALENDAR], "Draft.", RuntimeError("quota exceeded")), Script(WRONG_DATE))
    response = ask()
    assert response["answer"] == "Draft."
    assert response["trace"]["check"]["status"] == "flagged"


def test_slow_checker_times_out(agents, monkeypatch):
    class Slow(Script):
        def generate(self):
            time.sleep(0.3)
            return super().generate()

    monkeypatch.setattr(checker, "STEP_TIMEOUT_SECONDS", 0.05)
    agents(Script([CALENDAR], "Draft."), Slow(SUPPORTED))
    response = ask()
    assert response["answer"] == "Draft." and response["trace"]["check"]["status"] == "unavailable"


def test_checker_only_runs_when_on_and_needed(agents, monkeypatch):
    agents(Script([CALENDAR], "Draft."))
    assert ask(check=False)["trace"]["check"] is None
    agents(Script([CALENDAR], "Draft."))
    monkeypatch.setattr(checker, "CHECKER_ENABLED", False)
    assert ask(check=None)["trace"]["check"] is None
    agents(Script([llm._Call("1", "cafeteria__get_menu", {"meal": "lunch"})], "MOCK DATA: rice."))
    assert ask("What's for lunch?")["trace"]["check"] is None


def test_verdict_inside_prose_or_fences_is_read():
    assert checker.parse_verdict(f"```json\n{SUPPORTED}\n```") == []
    assert checker.parse_verdict('{"supported": false, "issues": ["wrong date"]}') == ["wrong date"]


# --- the assistant fixes ---------------------------------------------------------


def test_two_menus_in_one_question_are_both_kept(agents):
    meals = [llm._Call(meal, "cafeteria__get_menu", {"meal": meal}) for meal in ("breakfast", "dinner")]
    agents(Script(meals, "MOCK DATA: poha, then paneer."))
    results = ask("Breakfast and dinner?")["results"]
    assert [menu["meal"] for menu in results_for(results, "cafeteria.get_menu")] == ["breakfast", "dinner"]


def test_repeated_results_merge_lists_and_skip_duplicates():
    results = {}
    for hits in (["a", "b"], ["b", "c"]):
        add_result(results, "handbook.search_documents", hits)
    for _ in range(2):
        add_result(results, "academics.calendar", {"semester": "Autumn"})
    assert results == {"handbook.search_documents": ["a", "b", "c"], "academics.calendar": {"semester": "Autumn"}}


def test_calls_in_one_round_run_together_and_stay_in_order(agents, monkeypatch):
    running, most = 0, 0

    async def tool(name, arguments=None):
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.02 if arguments else 0)  # the first call finishes last
        running -= 1
        return {"name": name}

    monkeypatch.setattr(assistant, "call_tool", tool)
    writer = Script([SEARCH, CALENDAR], "Done.")
    agents(writer)
    response = ask(check=False)
    assert most == 2
    assert response["routed_tools"] == ["handbook.search_documents", "academics.calendar"]
    assert [output["name"] for _, output in writer.fed_back] == response["routed_tools"]


def test_prompt_carries_the_date_in_india():
    late_evening_utc = datetime(2026, 12, 24, 20, 0, tzinfo=timezone.utc)  # already 01:30 on the 25th in Roorkee
    assert "Friday, 25 December 2026" in llm.with_today("Prompt.", late_evening_utc)


def test_every_real_session_gets_the_date(monkeypatch):
    seen = {}
    monkeypatch.setattr(llm, "_provider_available", lambda provider: True)
    monkeypatch.setattr(llm, "_GeminiSession", lambda tools, model, system: seen.update(system=system))
    llm._make_session({"x": object()}, "google")
    assert "Today is" in seen["system"]
