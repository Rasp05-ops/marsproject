"""Convert MCP tool JSON schemas into the subset Gemini and OpenAI function calling accept."""
from __future__ import annotations

from typing import Any


def clean_schema(node: Any) -> dict[str, Any]:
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
        properties = {name: clean_schema(prop) for name, prop in (node.get("properties") or {}).items()}
        out["properties"] = properties
        required = [name for name in node.get("required") or [] if name in properties]
        if required:
            out["required"] = required
    elif schema_type == "array":
        out["items"] = clean_schema(node.get("items") or {"type": "string"})
    return out


def gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """google-genai's Schema type uses upper-case type names."""
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key == "type":
            out[key] = str(value).upper()
        elif key == "properties":
            out[key] = {name: gemini_schema(prop) for name, prop in value.items()}
        elif key == "items":
            out[key] = gemini_schema(value)
        else:
            out[key] = value
    return out
