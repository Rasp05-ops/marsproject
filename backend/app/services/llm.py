"""LLM integration with native function calling (Gemini and OpenAI).

The tools offered to the model are the ones discovered from the campus MCP
servers at runtime; nothing here hard-codes tool names. Every function call the
model makes is checked against that registry before it runs.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from dotenv import load_dotenv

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

SYSTEM_PROMPT = (
    "You are CampusIQ, a concise campus assistant for IIT Roorkee students. "
    "Use the provided tools to look up library, cafeteria, events, academics, and notice data; "
    "call only the tools needed for the question, and call several when the question spans domains. "
    "If no tool is relevant (small talk, general knowledge, or anything outside campus data), "
    "answer briefly without calling tools and mention what you can help with. "
    "Ground every campus fact in tool results. Any result whose data_source or status is 'mock' "
    "must be explicitly labeled MOCK DATA and never presented as official information. "
    "CampusIQ is shared by everyone and stores no personal records: if asked about CGPA, grades, "
    "attendance or other personal data, say so and point to the institute ERP portal. "
    "Reply in plain text, without markdown."
)

logger = logging.getLogger(__name__)
_last_error: str | None = None


def _remember_error(context: str, exc: Exception) -> None:
    global _last_error
    _last_error = f"{context}: {exc}"
    logger.warning("LLM %s failed: %s", context, exc)


# --- provider selection -------------------------------------------------------

def _has_openai(api_key: str | None = None) -> bool:
    return bool((api_key or OPENAI_KEY) and openai)


def _has_google(api_key: str | None = None) -> bool:
    return bool((api_key or GOOGLE_KEY) and genai)


def _provider_available(provider: str, api_key: str | None = None) -> bool:
    if provider == "google":
        return _has_google(api_key)
    if provider == "openai":
        return _has_openai(api_key)
    return False


def _chosen_provider(provider: str | None = None, api_key: str | None = None) -> str:
    requested = (provider or LLM_PROVIDER or "").strip().lower()
    if requested:
        return requested
    if _has_google(api_key):
        return "google"
    if _has_openai(api_key):
        return "openai"
    return ""


def status(provider: str | None = None, api_key: str | None = None) -> dict[str, Any]:
    chosen = _chosen_provider(provider, api_key)
    requested = (provider or LLM_PROVIDER or "").strip().lower()
    configured = bool(chosen and _provider_available(chosen, api_key))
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
        "last_error": _last_error,
    }


# --- JSON schema conversion ---------------------------------------------------

def _clean_schema(node: Any) -> dict[str, Any]:
    """Reduce an MCP tool's JSON schema to the subset both Gemini and OpenAI accept:
    collapse Optional (anyOf with null) and drop titles/defaults/$schema."""
    if not isinstance(node, dict):
        return {"type": "string"}
    node = dict(node)
    description = node.get("description")

    for key in ("anyOf", "oneOf"):
        if key in node:
            options = [opt for opt in node.pop(key) if isinstance(opt, dict) and opt.get("type") != "null"]
            node = {**(options[0] if len(options) == 1 else {"type": "string"}), **node}
            break

    schema_type = node.get("type")
    if isinstance(schema_type, list):
        schema_type = next((t for t in schema_type if t != "null"), "string")
    if not schema_type:
        schema_type = "object" if "properties" in node else "string"

    out: dict[str, Any] = {"type": schema_type}
    description = node.get("description", description)
    if description:
        out["description"] = description
    if "enum" in node:
        out["enum"] = list(node["enum"])
    if schema_type == "object":
        properties = {name: _clean_schema(prop) for name, prop in (node.get("properties") or {}).items()}
        out["properties"] = properties
        required = [name for name in node.get("required") or [] if name in properties]
        if required:
            out["required"] = required
    elif schema_type == "array":
        out["items"] = _clean_schema(node.get("items") or {"type": "string"})
    return out


def _gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """google-genai's Schema type uses upper-case type names."""
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key == "type":
            out[key] = str(value).upper()
        elif key == "properties":
            out[key] = {name: _gemini_schema(prop) for name, prop in value.items()}
        elif key == "items":
            out[key] = _gemini_schema(value)
        else:
            out[key] = value
    return out


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


# --- provider sessions ---------------------------------------------------------

@dataclass
class _Call:
    id: str
    name: str
    args: dict[str, Any]


class _GeminiSession:
    def __init__(self, tools: dict[str, ToolSpec], api_key: str, model: str) -> None:
        types = genai_types
        self.types = types
        self.client = genai.Client(api_key=api_key)
        self.model = model
        declarations = []
        for spec in tools.values():
            params = _clean_schema(spec.input_schema)
            kwargs: dict[str, Any] = {"name": spec.llm_name, "description": spec.description}
            # Gemini rejects OBJECT schemas with no properties; omit params instead.
            if params.get("properties"):
                kwargs["parameters"] = _gemini_schema(params)
            declarations.append(types.FunctionDeclaration(**kwargs))
        self.config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            temperature=0.0,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            tools=[types.Tool(function_declarations=declarations)],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        self.contents: list[Any] = []

    def add_user(self, text: str) -> None:
        # Each part must be a Part ({"text": ...}), not a bare string.
        self.contents.append(self.types.Content(role="user", parts=[self.types.Part(text=text)]))

    def generate(self) -> tuple[str, list[_Call]]:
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
        return text, calls

    def add_results(self, outputs: list[tuple[_Call, Any]]) -> None:
        parts = [
            self.types.Part.from_function_response(name=call.name, response={"result": _jsonable(output)})
            for call, output in outputs
        ]
        self.contents.append(self.types.Content(role="user", parts=parts))


class _OpenAISession:
    def __init__(self, tools: dict[str, ToolSpec], api_key: str, model: str) -> None:
        self.client = openai.OpenAI(api_key=api_key)
        self.model = model
        self.tools = [
            {
                "type": "function",
                "function": {
                    "name": spec.llm_name,
                    "description": spec.description,
                    "parameters": _clean_schema(spec.input_schema),
                },
            }
            for spec in tools.values()
        ]
        self.messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]

    def add_user(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})

    def generate(self) -> tuple[str, list[_Call]]:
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
        return message.content or "", calls

    def add_results(self, outputs: list[tuple[_Call, Any]]) -> None:
        for call, output in outputs:
            self.messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(output, default=str)})


def _make_session(tools: dict[str, ToolSpec], provider: str | None, api_key: str | None):
    chosen = _chosen_provider(provider, api_key)
    if not tools or not _provider_available(chosen, api_key):
        return None
    if chosen == "google":
        return _GeminiSession(tools, api_key or GOOGLE_KEY, GOOGLE_MODEL)
    if chosen == "openai":
        return _OpenAISession(tools, api_key or OPENAI_KEY, OPENAI_MODEL)
    return None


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
    api_key: str | None = None,
    max_rounds: int = MAX_TOOL_ROUNDS,
) -> ToolLoopResult | None:
    """Let the model call MCP tools natively until it produces an answer.

    Returns None when no LLM is configured or the provider call fails, so the
    caller can fall back to keyword routing.
    """
    try:
        session = _make_session(tools, provider, api_key)
        if session is None:
            return None
        session.add_user(message)
        outcome = ToolLoopResult(answer="")

        for round_index in range(max_rounds + 1):
            text, calls = await asyncio.to_thread(session.generate)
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
        _remember_error("tool calling", exc)
        return None


async def select_tools(
    message: str,
    tools: dict[str, ToolSpec],
    provider: str | None = None,
    api_key: str | None = None,
) -> tuple[list[tuple[str, dict[str, Any]]], list[str]] | None:
    """Return the tools the model chooses on its first turn, without running them.

    Used by the routing evaluation. Returns (valid_calls, rejected_names), or None
    if no LLM is available or the call failed.
    """
    try:
        session = _make_session(tools, provider, api_key)
        if session is None:
            return None
        session.add_user(message)
        _, calls = await asyncio.to_thread(session.generate)
    except Exception as exc:
        _remember_error("tool selection", exc)
        return None

    valid: list[tuple[str, dict[str, Any]]] = []
    rejected: list[str] = []
    for call in calls:
        spec = resolve(call.name, tools)
        if spec is None:
            rejected.append(call.name)
        else:
            valid.append((spec.name, call.args))
    return valid, rejected
