"""Assistant orchestration: canned replies, LLM tool loop, keyword fallback.

1. Greetings and help prompts get a canned reply (no LLM, no tools).
2. Otherwise the LLM gets the tools discovered from the MCP servers and the recent
   conversation, and calls tools natively until it can answer.
3. If CHECKER_ENABLED, a second agent checks answers that rest on official documents or
   dates, and the first agent revises what it could not support (app/services/checker.py).
4. If no LLM is configured or the call fails, the keyword router picks tools (using
   the previous user turn for short follow-ups) and a template writes the answer.

Every request produces a trace (latency, tool timings, tokens, routing, errors) that
is returned with the answer and recorded for GET /api/metrics.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from app.core.answers import answer_from_results
from app.core.keyword_router import NO_ROUTE_ANSWER, canned_answer, route_with_history
from app.core.tracing import Trace, metrics
from app.mcp_servers import SERVERS
from app.services import checker, llm, mcp_registry

logger = logging.getLogger(__name__)


async def call_tool(tool_name: str, arguments: dict[str, Any] | None = None) -> Any:
    """Call a tool through its MCP server, or directly if MCP discovery is unavailable."""
    registry = await mcp_registry.discover_tools()
    if mcp_registry.resolve(tool_name, registry) is not None:
        return await mcp_registry.call_tool(tool_name, arguments)
    if tool_name in SERVERS:
        return await asyncio.to_thread(SERVERS[tool_name], **(arguments or {}))
    raise KeyError(f"Unknown tool: {tool_name}")


def _traced_executor(trace: Trace):
    async def execute(tool_name: str, arguments: dict[str, Any] | None = None) -> Any:
        started = time.perf_counter()
        try:
            result = await call_tool(tool_name, arguments)
        except Exception as exc:
            trace.add_tool(tool_name, (time.perf_counter() - started) * 1000, ok=False, error=str(exc))
            raise
        trace.add_tool(tool_name, (time.perf_counter() - started) * 1000, ok=True)
        return result

    return execute


def _response(answer: str, routed: list[str], results: dict[str, Any], trace: Trace, answer_source: str, provider: str | None) -> dict[str, Any]:
    finished = trace.finish(answer_source)
    metrics.record(finished)
    llm_status = llm.status(provider=provider)
    llm_status.update(routing=trace.routing, answer_source=answer_source, rejected_tools=trace.rejected_tools)
    if answer_source != "llm" and answer_source != "canned":
        llm_status["mode"] = "fallback"
    if trace.llm_error:
        llm_status["last_error"] = trace.llm_error
    return {"answer": answer, "routed_tools": routed, "results": results, "llm_status": llm_status, "trace": finished}


async def run_assistant(
    message: str,
    provider: str | None = None,
    history: list[dict[str, str]] | None = None,
    check: bool | None = None,
) -> dict[str, Any]:
    """Answer one message. `check` turns the checker agent on or off; None follows CHECKER_ENABLED."""
    trace = Trace()

    direct_answer = canned_answer(message)
    if direct_answer:
        trace.routing = "canned"
        return _response(direct_answer, [], {}, trace, "canned", provider)

    execute = _traced_executor(trace)

    # 1. Native function calling over the tools discovered from the MCP servers.
    tools = await mcp_registry.discover_tools()
    loop = await llm.run_tool_loop(message, tools, execute, provider=provider, history=history, trace=trace)
    if loop is not None:
        trace.routing = "llm"
        trace.rejected_tools = loop.rejected
        # 2. The checker agent verifies answers about rules and official dates.
        if (checker.CHECKER_ENABLED if check is None else check) and loop.answer and checker.needs_check(loop.results):
            loop.answer = await checker.check_answer(message, history, loop, tools, call_tool, provider, trace)
        answer = loop.answer or (answer_from_results(message, loop.results) if loop.results else "")
        if answer:
            return _response(
                answer,
                [name for name, _ in loop.calls],
                loop.results,
                trace,
                "llm" if loop.answer else "fallback",
                provider,
            )

    # 3. Keyword routing when no LLM is configured or the LLM call failed.
    routed, used_history = route_with_history(message, history)
    trace.routing = "keyword+history" if used_history else "keyword"
    if not routed:
        return _response(NO_ROUTE_ANSWER, [], {}, trace, "fallback", provider)

    results: dict[str, Any] = {}
    for tool_name, args in routed:
        try:
            results[tool_name] = await execute(tool_name, args)
        except Exception as exc:
            logger.warning("Tool %s failed: %s", tool_name, exc)

    return _response(answer_from_results(message, results), list(results), results, trace, "fallback", provider)
