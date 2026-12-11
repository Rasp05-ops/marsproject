"""Helpers so each microservice serves both its REST routes and its MCP server.

REST routes (used by the dashboard) stay where they were; the domain's FastMCP
server is served over streamable HTTP at ``/mcp`` for the assistant's MCP client.
"""
from __future__ import annotations

from fastapi import FastAPI
from fastmcp import FastMCP


def create_service(title: str, mcp: FastMCP) -> FastAPI:
    mcp_app = mcp.http_app(path="/mcp")
    # The MCP session manager must start with the app, so reuse its lifespan.
    app = FastAPI(title=title, lifespan=mcp_app.lifespan)
    app.state.mcp_app = mcp_app
    return app


def mount_mcp(app: FastAPI) -> None:
    """Call after all REST routes are declared; earlier routes take precedence."""
    app.mount("/", app.state.mcp_app)
