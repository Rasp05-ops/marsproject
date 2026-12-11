from __future__ import annotations

from fastapi import FastAPI, Query

from app.mcp_servers.events import events_mcp, events_server
from microservices._mcp_mount import create_service, mount_mcp

app = create_service("Events MCP Service", events_mcp)


@app.get("/health")
def health():
    return {"status": "ok", "service": "mcp_events"}


@app.get("/list")
def list_events(tag: str | None = None, limit: int | None = Query(default=None, ge=1, le=50)):
    return events_server.list_events(tag=tag, limit=limit)


# MCP endpoint: http://<host>:<port>/mcp
mount_mcp(app)
