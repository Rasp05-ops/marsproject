"""Assistant orchestration with the real MCP servers in memory and a scripted fake LLM.

Needs fastmcp installed (it is in requirements.txt); skipped otherwise.
"""
import asyncio

import pytest

pytest.importorskip("fastmcp")

from app.core.tracing import metrics  # noqa: E402
from app.services import assistant, llm, mcp_registry  # noqa: E402


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    # No network: library search falls back to labeled mock records, notices to mock notices.
    monkeypatch.setattr(llm, "_make_session", lambda tools, provider: None)
    import app.mcp_servers.library as library
    import app.mcp_servers.notices as notices
    import httpx

    def refuse(*args, **kwargs):
        raise httpx.ConnectError("offline in tests")

    monkeypatch.setattr(library.httpx, "get", refuse)
    monkeypatch.setattr(notices.httpx, "get", refuse)
    metrics.clear()


def test_tools_are_discovered_from_mcp_servers():
    tools = run(mcp_registry.discover_tools(refresh=True))
    assert {"library.search_books", "cafeteria.get_menu", "handbook.search_documents", "academics.low_attendance"} <= set(tools)
    assert "query" in tools["handbook.search_documents"].input_schema["properties"]


def test_keyword_fallback_answers_and_traces():
    response = run(assistant.run_assistant("What's for dinner?"))
    assert response["routed_tools"] == ["cafeteria.get_menu"]
    assert "MOCK DATA" in response["answer"]
    trace = response["trace"]
    assert trace["routing"] == "keyword" and trace["tools"][0]["ok"] and trace["total_ms"] >= 0
    assert metrics.summary()["requests"] == 1


def test_follow_up_uses_history_in_fallback():
    history = [{"role": "user", "text": "Tell me about Thomso"}, {"role": "assistant", "text": "It is the cultural fest."}]
    response = run(assistant.run_assistant("when is it?", history=history))
    assert response["trace"]["routing"] == "keyword+history"
    assert response["routed_tools"] == ["events.list_upcoming_events"]


def test_document_answer_cites_source():
    response = run(assistant.run_assistant("What are the library timings during exams?"))
    assert response["routed_tools"] == ["handbook.search_documents"]
    assert "Source:" in response["answer"] and "midnight" in response["answer"]


class FakeSession:
    """Scripted model: first asks for one real and one invented tool, then answers."""

    def __init__(self):
        self.turn = 0
        self.history = []
        self.fed_back = []

    def add_history(self, turns):
        self.history = turns

    def add_user(self, text):
        self.user = text

    def generate(self):
        self.turn += 1
        usage = llm._Usage(input_tokens=100, output_tokens=20)
        if self.turn == 1:
            return "", [llm._Call("1", "cafeteria__get_menu", {"meal": "dinner"}), llm._Call("2", "weather__today", {})], usage
        return "MOCK DATA: dinner is paneer curry.", [], usage

    def add_results(self, outputs):
        self.fed_back.extend(outputs)


def test_llm_tool_loop_rejects_invented_tools_and_counts_tokens(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(llm, "_make_session", lambda tools, provider: session)
    history = [{"role": "user", "text": "What's for lunch?"}, {"role": "assistant", "text": "MOCK DATA: rice."}]
    response = run(assistant.run_assistant("and dinner?", history=history))
    assert response["answer"].startswith("MOCK DATA")
    assert response["routed_tools"] == ["cafeteria.get_menu"]
    assert response["results"]["cafeteria.get_menu"]["meal"] == "dinner"
    trace = response["trace"]
    assert trace["routing"] == "llm" and trace["rejected_tools"] == ["weather__today"]
    assert trace["llm_rounds"] == 2 and trace["tokens"] == {"input": 200, "output": 40}
    assert session.history == history  # conversation reached the model
    invented = [output for call, output in session.fed_back if call.name == "weather__today"][0]
    assert "Unknown tool" in invented["error"]  # the model is told which tools exist


def test_llm_failure_falls_back_and_reports_error(monkeypatch):
    class Broken(FakeSession):
        def generate(self):
            raise RuntimeError("quota exceeded")

    monkeypatch.setattr(llm, "_make_session", lambda tools, provider: Broken())
    response = run(assistant.run_assistant("What's for lunch?"))
    assert response["trace"]["routing"] == "keyword"
    assert "quota exceeded" in response["trace"]["llm_error"]
    assert response["llm_status"]["mode"] == "fallback"
