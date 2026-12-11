from __future__ import annotations

from fastapi import Query

from app.mcp_servers.handbook import handbook_mcp, handbook_server
from microservices._mcp_mount import create_service, mount_mcp

app = create_service("Handbook MCP Service", handbook_mcp)


@app.get("/health")
def health():
    return {"status": "ok", "service": "mcp_handbook"}


@app.get("/search")
def search(q: str = Query(min_length=1, max_length=300), k: int = Query(default=4, ge=1, le=8)):
    return handbook_server.search_documents(q, k)


@app.get("/documents")
def documents():
    return handbook_server.list_documents()


# MCP endpoint: http://<host>:<port>/mcp
mount_mcp(app)
