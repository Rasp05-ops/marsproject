from __future__ import annotations

from fastapi import FastAPI

from app.mcp_servers.academics import academics_mcp, academics_server
from microservices._mcp_mount import create_service, mount_mcp

app = create_service("Academics MCP Service", academics_mcp)


@app.get("/health")
def health():
    return {"status": "ok", "service": "mcp_academics"}


@app.get("/summary")
def summary():
    return academics_server.summary()


# MCP endpoint: http://<host>:<port>/mcp
mount_mcp(app)
