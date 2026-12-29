"""Collect tool results by tool name without losing repeated calls."""
from __future__ import annotations

from typing import Any


def add_result(results: dict[str, Any], name: str, output: Any) -> None:
    """Store `output` under `name`, keeping what an earlier call to the same tool returned.

    Lists (search passages, books, events) are merged without duplicates, so callers still
    find everything under the tool's own name. Other results, such as a second menu, get a
    numbered key: "cafeteria.get_menu", then "cafeteria.get_menu#2". An identical result is
    stored once.
    """
    if name not in results:
        results[name] = output
        return
    first = results[name]
    if isinstance(first, list) and isinstance(output, list):
        results[name] = first + [item for item in output if item not in first]
        return
    if output in results_for(results, name):
        return
    number = 2
    while f"{name}#{number}" in results:
        number += 1
    results[f"{name}#{number}"] = output


def results_for(results: dict[str, Any], name: str) -> list[Any]:
    """Every stored result of one tool, in call order."""
    return [value for key, value in results.items() if key.split("#", 1)[0] == name]
