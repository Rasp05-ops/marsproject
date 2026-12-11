"""Runtime discovery of campus MCP tools.

The assistant does not hard-code which tools exist. On first use it connects to
each domain's FastMCP server, calls `list_tools`, and builds a registry keyed by
qualified name (``library.search_books``). Tool calls go back through an MCP
client, so the same code path works for in-process servers and for the
independent HTTP microservices in docker-compose.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from typing import Any

from fastmcp import Client

from app.mcp_servers import MCP_SERVERS

logger = logging.getLogger(__name__)

USE_MICROSERVICES = os.getenv("USE_MICROSERVICES", "false").lower() in ("1", "true", "yes")
MCP_BASES = {
    "library": os.getenv("MCP_LIBRARY_URL", "http://mcp_library:8001"),
    "cafeteria": os.getenv("MCP_CAFETERIA_URL", "http://mcp_cafeteria:8002"),
    "events": os.getenv("MCP_EVENTS_URL", "http://mcp_events:8003"),
    "academics": os.getenv("MCP_ACADEMICS_URL", "http://mcp_academics:8004"),
    "notices": os.getenv("MCP_NOTICES_URL", "http://mcp_notices:8005"),
    "handbook": os.getenv("MCP_HANDBOOK_URL", "http://mcp_handbook:8006"),
}


@dataclass(frozen=True)
class ToolSpec:
    server: str
    tool: str
    description: str
    input_schema: dict[str, Any]

    @property
    def name(self) -> str:
        """Qualified name used in API responses and the UI, e.g. ``library.search_books``."""
        return f"{self.server}.{self.tool}"

    @property
    def llm_name(self) -> str:
        """Function name sent to LLMs. OpenAI does not allow dots, so use ``__``."""
        return f"{self.server}__{self.tool}"

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "server": self.server,
            "description": self.description,
            "input_schema": self.input_schema,
        }


_registry: dict[str, ToolSpec] | None = None


def _target(server: str) -> Any:
    if USE_MICROSERVICES:
        return f"{MCP_BASES[server].rstrip('/')}/mcp"
    return MCP_SERVERS[server]


async def discover_tools(refresh: bool = False) -> dict[str, ToolSpec]:
    """Return every tool exposed by the domain MCP servers, keyed by qualified name.

    The result is cached once every server has answered; if a server is down, the
    tools that were found are returned and discovery is retried on the next call.
    """
    global _registry
    if _registry is not None and not refresh:
        return _registry

    found: dict[str, ToolSpec] = {}
    complete = True
    for server in MCP_SERVERS:
        try:
            async with Client(_target(server)) as client:
                for tool in await client.list_tools():
                    spec = ToolSpec(
                        server=server,
                        tool=tool.name,
                        description=(tool.description or "").strip(),
                        input_schema=dict(tool.inputSchema or {"type": "object", "properties": {}}),
                    )
                    found[spec.name] = spec
        except Exception as exc:  # one unreachable server must not take down the rest
            complete = False
            logger.warning("MCP discovery failed for %s: %s", server, exc)

    if complete:
        _registry = found
    return found


def resolve(name: str, registry: dict[str, ToolSpec]) -> ToolSpec | None:
    """Map a tool name from an LLM or a request (dotted or ``__`` form) to a known tool."""
    if not isinstance(name, str):
        return None
    if name in registry:
        return registry[name]
    for spec in registry.values():
        if spec.llm_name == name:
            return spec
    return None


def _unwrap(result: Any) -> Any:
    structured = getattr(result, "structured_content", None)
    if structured is not None:
        # FastMCP wraps non-object return values (e.g. lists) as {"result": ...}.
        if isinstance(structured, dict) and list(structured) == ["result"]:
            return structured["result"]
        return structured
    texts = [block.text for block in getattr(result, "content", None) or [] if getattr(block, "text", None) is not None]
    joined = "\n".join(texts)
    try:
        return json.loads(joined)
    except (TypeError, ValueError):
        return joined


async def call_tool(name: str, arguments: dict[str, Any] | None = None) -> Any:
    """Call a discovered tool through its MCP server. Raises KeyError for unknown tools
    and fastmcp.exceptions.ToolError when the tool itself fails or the arguments are invalid."""
    registry = await discover_tools()
    spec = resolve(name, registry)
    if spec is None:
        raise KeyError(f"Unknown tool: {name}")
    async with Client(_target(spec.server)) as client:
        result = await client.call_tool(spec.tool, arguments or {})
    return _unwrap(result)
