from __future__ import annotations

from fastapi import HTTPException

from app.mcp_servers.cafeteria import UnknownMealError, cafeteria_mcp, cafeteria_server
from microservices._mcp_mount import create_service, mount_mcp

app = create_service("Cafeteria MCP Service", cafeteria_mcp)


@app.get("/health")
def health():
    return {"status": "ok", "service": "mcp_cafeteria"}


@app.get("/menu/{meal}")
def get_menu(meal: str):
    try:
        return cafeteria_server.get_menu(meal)
    except UnknownMealError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/menus")
def all_menus():
    return cafeteria_server.all_menus()


# MCP endpoint: http://<host>:<port>/mcp
mount_mcp(app)
