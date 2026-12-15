"""LLM integration with native function calling (Gemini and OpenAI).

The tools offered to the model are the ones discovered from the campus MCP
servers at runtime; nothing here hard-codes tool names. Every function call the
model makes is checked against that registry before it runs.

Also provides `complete_json`, a plain JSON-mode completion used by the
answer-quality evaluation's LLM judge.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from dotenv import load_dotenv

from app.core.schemas import clean_schema, gemini_schema
from app.core.tracing import Trace
from app.services.mcp_registry import ToolSpec, resolve

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

try:
    import openai
except Exception:
    openai = None

try:
    from google import genai
    from google.genai import types as genai_types
except Exception:
    genai = None
    genai_types = None


LLM_PROVIDER = os.getenv("LLM_PROVIDER", "").strip().lower()  # 'google' or 'openai'
OPENAI_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
GOOGLE_KEY = os.getenv("GOOGLE_API_KEY")
GOOGLE_MODEL = os.getenv("GOOGLE_MODEL", "gemini-3.1-flash-lite")

# Thinking models count reasoning tokens against the output budget, so keep this
# well above the length of the visible answer or replies come back empty.
MAX_OUTPUT_TOKENS = 2048
MAX_TOOL_ROUNDS = 3
MAX_HISTORY_TURNS = 8

SYSTEM_PROMPT = (
    "You are CampusIQ, a concise campus assistant for IIT Roorkee students. "
    "Use the provided tools to look up library, cafeteria, events, academics, notices and official documents; "
    "call only the tools needed for the question, and call several when the question spans domains. "
    "For rules, policies, procedures and official dates, search the official documents and answer only from the "
    "returned passages, citing the document title (and page when given). If the passages do not answer the "
    "question, say so instead of guessing. "
    "Use the conversation history to resolve follow-up questions such as 'and dinner?'. "
    "If no tool is relevant (small talk, general knowledge, or anything outside campus data), "
    "answer briefly without calling tools and mention what you can help with. "
    "Ground every campus fact in tool results. Any result whose data_source or status is 'mock' "
    "must be explicitly labeled MOCK DATA and never presented as official or real student information. "
    "CampusIQ is shared by many students and holds no individual student's record: when a tool returns "
    "status 'not_connected', say the record is not available here and never invent CGPA, grades or attendance. "
    "Reply in plain text, without markdown."
)

logger = logging.getLogger(__name__)


# --- provider selection -------------------------------------------------------

def _has_openai() -> bool:
    return bool(OPENAI_KEY and openai)


def _has_google() -> bool:
    return bool(GOOGLE_KEY and genai)


def _provider_available(provider: str) -> bool:
    if provider == "google":
        return _has_google()
    if provider == "openai":
        return _has_openai()
    return False


def chosen_provider(provider: str | None = None) -> str:
    requested = (provider or LLM_PROVIDER or "").strip().lower()
    if requested:
        return requested
    if _has_google():
        return "google"
    if _has_openai():
        return "openai"
    return ""


def status(provider: str | None = None) -> dict[str, Any]:
    """Whether an LLM is configured. It does not test the key: a failed call is reported
    per request in the trace (`llm_error`) instead."""
    chosen = chosen_provider(provider)
    requested = (provider or LLM_PROVIDER or "").strip().lower()
    configured = bool(chosen and _provider_available(chosen))
    reason = ""
    if not configured:
        if requested == "google" and not genai:
            reason = "google-genai is not installed"
        elif requested == "openai" and not openai:
            reason = "openai is not installed"
        elif requested:
            reason = f"missing API key for {requested}"
        else:
            reason = "missing GOOGLE_API_KEY or OPENAI_API_KEY"
    return {
        "provider": chosen or requested or "none",
        "configured": configured,
        "mode": "llm" if configured else "fallback",
        "reason": reason,
    }


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


def _history_turns(history: list[dict[str, str]] | None) -> list[dict[str, str]]:
    turns = [
        {"role": turn.get("role", "user"), "text": str(turn.get("text", ""))[:2000]}
        for turn in (history or [])
        if turn.get("role") in {"user", "assistant"} and str(turn.get("text", "")).strip()
    ]
    return turns[-MAX_HISTORY_TURNS:]


# --- provider sessions ---------------------------------------------------------

@dataclass
class _Call:
    id: str
    name: str
    args: dict[str, Any]


@dataclass
class _Usage:
    input_tokens: int = 0
    output_tokens: int = 0


class _GeminiSession:
    def __init__(self, tools: dict[str, ToolSpec], model: str) -> None:
        types = genai_types
        self.types = types
        self.client = genai.Client(api_key=GOOGLE_KEY)
        self.model = model
        declarations = []
        for spec in tools.values():
            params = clean_schema(spec.input_schema)
            kwargs: dict[str, Any] = {"name": spec.llm_name, "description": spec.description}
            # Gemini rejects OBJECT schemas with no properties; omit params instead.
            if params.get("properties"):
                kwargs["parameters"] = gemini_schema(params)
            declarations.append(types.FunctionDeclaration(**kwargs))
        self.config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            temperature=0.0,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            tools=[types.Tool(function_declarations=declarations)],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        self.contents: list[Any] = []

    def _text_content(self, role: str, text: str) -> Any:
        # Each part must be a Part ({"text": ...}), not a bare string.
        return self.types.Content(role=role, parts=[self.types.Part(text=text)])

    def add_history(self, turns: list[dict[str, str]]) -> None:
        for turn in turns:
            self.contents.append(self._text_content("user" if turn["role"] == "user" else "model", turn["text"]))

    def add_user(self, text: str) -> None:
        self.contents.append(self._text_content("user", text))

    def generate(self) -> tuple[str, list[_Call], _Usage]:
        response = self.client.models.generate_content(model=self.model, contents=self.contents, config=self.config)
        candidate = response.candidates[0] if response.candidates else None
        content = candidate.content if candidate else None
        if content is not None:
            # Append the model turn unchanged so thought signatures are preserved.
            self.contents.append(content)
        parts = (content.parts if content else None) or []
        text = "".join(part.text for part in parts if getattr(part, "text", None) and not getattr(part, "thought", False))
        calls = [
            _Call(id=fc.id or fc.name, name=fc.name, args=dict(fc.args or {}))
            for fc in (response.function_calls or [])
        ]
        meta = getattr(response, "usage_metadata", None)
        usage = _Usage(
            input_tokens=getattr(meta, "prompt_token_count", 0) or 0,
            output_tokens=(getattr(meta, "candidates_token_count", 0) or 0) + (getattr(meta, "thoughts_token_count", 0) or 0),
        )
        return text, calls, usage

    def add_results(self, outputs: list[tuple[_Call, Any]]) -> None:
        parts = [
            self.types.Part.from_function_response(name=call.name, response={"result": _jsonable(output)})
            for call, output in outputs
        ]
        self.contents.append(self.types.Content(role="user", parts=parts))


class _OpenAISession:
    def __init__(self, tools: dict[str, ToolSpec], model: str) -> None:
        self.client = openai.OpenAI(api_key=OPENAI_KEY)
        self.model = model
        self.tools = [
            {
                "type": "function",
                "function": {
                    "name": spec.llm_name,
                    "description": spec.description,
                    "parameters": clean_schema(spec.input_schema),
                },
            }
            for spec in tools.values()
        ]
        self.messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]

    def add_history(self, turns: list[dict[str, str]]) -> None:
        for turn in turns:
            self.messages.append({"role": turn["role"], "content": turn["text"]})

    def add_user(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})

    def generate(self) -> tuple[str, list[_Call], _Usage]:
        response = self.client.chat.completions.create(
            model=self.model,
            messages=self.messages,
            tools=self.tools,
            temperature=0.0,
            max_tokens=MAX_OUTPUT_TOKENS,
        )
        message = response.choices[0].message
        entry: dict[str, Any] = {"role": "assistant", "content": message.content}
        calls: list[_Call] = []
        if message.tool_calls:
            entry["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"},
                }
                for tc in message.tool_calls
            ]
            for tc in message.tool_calls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except ValueError:
                    args = {}
                calls.append(_Call(id=tc.id, name=tc.function.name, args=args if isinstance(args, dict) else {}))
        self.messages.append(entry)
        usage = getattr(response, "usage", None)
        return message.content or "", calls, _Usage(
            input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(usage, "completion_tokens", 0) or 0,
        )

    def add_results(self, outputs: list[tuple[_Call, Any]]) -> None:
        for call, output in outputs:
            self.messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(output, default=str)})


def _make_session(tools: dict[str, ToolSpec], provider: str | None):
    chosen = chosen_provider(provider)
    if not tools or not _provider_available(chosen):
        return None
    if chosen == "google":
        return _GeminiSession(tools, GOOGLE_MODEL)
    if chosen == "openai":
        return _OpenAISession(tools, OPENAI_MODEL)
    return None


async def _timed_generate(session: Any, trace: Trace | None) -> tuple[str, list[_Call]]:
    started = time.perf_counter()
    text, calls, usage = await asyncio.to_thread(session.generate)
    if trace is not None:
        trace.add_llm_call((time.perf_counter() - started) * 1000, usage.input_tokens, usage.output_tokens)
    return text, calls


# --- public API ------------------------------------------------------------------

@dataclass
class ToolLoopResult:
    answer: str
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)  # validated, qualified names
    rejected: list[str] = field(default_factory=list)  # names the model invented
    results: dict[str, Any] = field(default_factory=dict)


Executor = Callable[[str, dict[str, Any]], Awaitable[Any]]


async def run_tool_loop(
    message: str,
    tools: dict[str, ToolSpec],
    execute: Executor,
    provider: str | None = None,
    history: list[dict[str, str]] | None = None,
    trace: Trace | None = None,
    max_rounds: int = MAX_TOOL_ROUNDS,
) -> ToolLoopResult | None:
    """Let the model call MCP tools natively until it produces an answer.

    Returns None when no LLM is configured or the provider call fails (the error is
    stored on `trace.llm_error`), so the caller can fall back to keyword routing.
    """
    try:
        session = _make_session(tools, provider)
        if session is None:
            return None
        if trace is not None:
            trace.provider = chosen_provider(provider)
        session.add_history(_history_turns(history))
        session.add_user(message)
        outcome = ToolLoopResult(answer="")

        for round_index in range(max_rounds + 1):
            text, calls = await _timed_generate(session, trace)
            if not calls or round_index == max_rounds:
                outcome.answer = text.strip()
                return outcome

            outputs: list[tuple[_Call, Any]] = []
            for call in calls:
                spec = resolve(call.name, tools)
                if spec is None:
                    outcome.rejected.append(call.name)
                    known = ", ".join(sorted(t.llm_name for t in tools.values()))
                    outputs.append((call, {"error": f"Unknown tool '{call.name}'. Available tools: {known}"}))
                    continue
                try:
                    output = await execute(spec.name, call.args)
                    outcome.results[spec.name] = output
                except Exception as exc:
                    output = {"error": str(exc)}
                outcome.calls.append((spec.name, call.args))
                outputs.append((call, output))
            session.add_results(outputs)
        return outcome
    except Exception as exc:
        logger.warning("LLM tool calling failed: %s", exc)
        if trace is not None:
            trace.llm_error = f"{type(exc).__name__}: {exc}"[:500]
        return None


async def select_tools(
    message: str,
    tools: dict[str, ToolSpec],
    provider: str | None = None,
) -> tuple[list[tuple[str, dict[str, Any]]], list[str]] | str:
    """Return the tools the model chooses on its first turn, without running them.

    Used by the routing evaluation. Returns (valid_calls, rejected_names), or an
    error string if no LLM is available or the call failed.
    """
    try:
        session = _make_session(tools, provider)
        if session is None:
            return "LLM not configured"
        session.add_user(message)
        _, calls, _ = await asyncio.to_thread(session.generate)
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"

    valid: list[tuple[str, dict[str, Any]]] = []
    rejected: list[str] = []
    for call in calls:
        spec = resolve(call.name, tools)
        if spec is None:
            rejected.append(call.name)
        else:
            valid.append((spec.name, call.args))
    return valid, rejected


def complete_json(system: str, user: str, provider: str | None = None, max_tokens: int = 1024) -> dict[str, Any]:
    """One JSON-mode completion with no tools (used by the LLM judge). Raises on failure."""
    chosen = chosen_provider(provider)
    if not _provider_available(chosen):
        raise RuntimeError(status(provider)["reason"] or "LLM not configured")
    if chosen == "google":
        client = genai.Client(api_key=GOOGLE_KEY)
        response = client.models.generate_content(
            model=GOOGLE_MODEL,
            contents=[genai_types.Content(role="user", parts=[genai_types.Part(text=user)])],
            config=genai_types.GenerateContentConfig(
                system_instruction=system,
                temperature=0.0,
                max_output_tokens=max_tokens,
                response_mime_type="application/json",
            ),
        )
        text = response.text or ""
    else:
        client = openai.OpenAI(api_key=OPENAI_KEY)
        response = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            temperature=0.0,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
        )
        text = response.choices[0].message.content or ""
    return json.loads(text)
