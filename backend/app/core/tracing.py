"""Per-request traces for the assistant and rolling metrics over recent requests.

A trace records what one assistant request did: how it was routed, how long the
LLM and each tool took, how many tokens were used, and any LLM error. The trace is
returned with the answer (the UI shows it under each reply) and added to an
in-memory window that GET /api/metrics summarises (p50/p95 latency, token use,
fallback rate, tool error rate).
"""
from __future__ import annotations

import math
import threading
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Trace:
    started: float = field(default_factory=time.perf_counter)
    routing: str = "none"  # llm, keyword, keyword+history, canned, none
    provider: str = "none"
    llm_ms: float = 0.0
    llm_rounds: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    tools: list[dict[str, Any]] = field(default_factory=list)
    llm_error: str | None = None
    rejected_tools: list[str] = field(default_factory=list)
    check: dict[str, Any] | None = None  # the checker agent's outcome; None when it did not run

    def add_llm_call(self, elapsed_ms: float, input_tokens: int = 0, output_tokens: int = 0) -> None:
        self.llm_ms += elapsed_ms
        self.llm_rounds += 1
        self.input_tokens += input_tokens or 0
        self.output_tokens += output_tokens or 0

    def add_tool(self, name: str, elapsed_ms: float, ok: bool, error: str | None = None) -> None:
        entry: dict[str, Any] = {"name": name, "ms": round(elapsed_ms, 1), "ok": ok}
        if error:
            entry["error"] = error[:200]
        self.tools.append(entry)

    def add_check(self, outcome: dict[str, Any], own: "Trace", elapsed_ms: float) -> None:
        """Record what the checker decided and cost. Its LLM calls also count towards the request's totals."""
        self.llm_ms += own.llm_ms
        self.llm_rounds += own.llm_rounds
        self.input_tokens += own.input_tokens
        self.output_tokens += own.output_tokens
        self.check = {
            **outcome,
            "ms": round(elapsed_ms, 1),
            "llm_rounds": own.llm_rounds,
            "tokens": {"input": own.input_tokens, "output": own.output_tokens},
            "error": own.llm_error,
        }

    def finish(self, answer_source: str) -> dict[str, Any]:
        total_ms = (time.perf_counter() - self.started) * 1000
        return {
            "total_ms": round(total_ms, 1),
            "routing": self.routing,
            "answer_source": answer_source,
            "provider": self.provider,
            "llm_ms": round(self.llm_ms, 1),
            "llm_rounds": self.llm_rounds,
            "tokens": {"input": self.input_tokens, "output": self.output_tokens},
            "tools": self.tools,
            "rejected_tools": self.rejected_tools,
            "llm_error": self.llm_error,
            "check": self.check,
        }


def percentile(values: list[float], pct: float) -> float | None:
    """Nearest-rank percentile: the smallest value with at least pct% of values at or below it."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


class MetricsWindow:
    """The last `size` request traces, summarised on demand. Thread-safe."""

    def __init__(self, size: int = 500) -> None:
        self._traces: deque[dict[str, Any]] = deque(maxlen=size)
        self._lock = threading.Lock()

    def record(self, trace: dict[str, Any]) -> None:
        with self._lock:
            self._traces.append(trace)

    def clear(self) -> None:
        with self._lock:
            self._traces.clear()

    def summary(self) -> dict[str, Any]:
        with self._lock:
            traces = list(self._traces)
        n = len(traces)
        totals = [t["total_ms"] for t in traces]
        llm_traces = [t for t in traces if t["llm_rounds"]]
        tool_calls = [tool for t in traces for tool in t["tools"]]
        per_tool: dict[str, list[float]] = {}
        for tool in tool_calls:
            per_tool.setdefault(tool["name"], []).append(tool["ms"])
        return {
            "requests": n,
            "latency_ms": {"p50": percentile(totals, 50), "p95": percentile(totals, 95), "max": max(totals) if totals else None},
            "llm_latency_ms": {
                "p50": percentile([t["llm_ms"] for t in llm_traces], 50),
                "p95": percentile([t["llm_ms"] for t in llm_traces], 95),
            },
            "avg_tokens_per_llm_request": {
                "input": round(sum(t["tokens"]["input"] for t in llm_traces) / len(llm_traces), 1) if llm_traces else None,
                "output": round(sum(t["tokens"]["output"] for t in llm_traces) / len(llm_traces), 1) if llm_traces else None,
            },
            "routing": dict(Counter(t["routing"] for t in traces)),
            "answer_source": dict(Counter(t["answer_source"] for t in traces)),
            "llm_error_rate": round(sum(1 for t in traces if t["llm_error"]) / n, 3) if n else None,
            "checks": dict(Counter(t["check"]["status"] for t in traces if t["check"])),
            "tool_calls": len(tool_calls),
            "tool_error_rate": round(sum(1 for tool in tool_calls if not tool["ok"]) / len(tool_calls), 3) if tool_calls else None,
            "tool_p50_ms": {name: percentile(values, 50) for name, values in sorted(per_tool.items())},
            "hallucinated_tool_names": sum(len(t["rejected_tools"]) for t in traces),
        }


metrics = MetricsWindow()
