from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.data import MOCK_COURSES, MENU, PROFILE
from app.mcp_servers import SERVERS
from app.mcp_servers.academics import academics_server
from app.mcp_servers.cafeteria import UnknownMealError, cafeteria_server
from app.mcp_servers.events import events_server
from app.mcp_servers.handbook import handbook_server
from app.mcp_servers.library import library_server
from app.mcp_servers.notices import notices_server
from app.models import (
    AssistantRequest,
    AssistantResponse,
    Book,
    Course,
    Event,
    McpToolCall,
    McpToolResult,
    MenuResponse,
    Notice,
)
from app.core.tracing import metrics
from app.services import mcp_registry
from app.services.assistant import run_assistant
from fastmcp.exceptions import ToolError
import httpx
import time

def _http_request_with_retries(method: str, url: str, /, retries: int = 3, backoff: float = 0.5, **kwargs):
    """Call a microservice, retrying only failures that a retry can fix.

    Network errors and 5xx responses are retried with exponential backoff (0.5 s, 1 s).
    A 4xx answer is the service's real answer (for example 404 for an unknown meal), so
    it is passed straight through to the client instead of being retried or turned into a 500.
    """
    for attempt in range(1, retries + 1):
        try:
            resp = httpx.request(method, url, timeout=10.0, **kwargs)
        except httpx.TransportError as exc:
            if attempt == retries:
                raise HTTPException(status_code=502, detail=f"Service unreachable: {url}") from exc
        else:
            if resp.status_code < 400:
                return resp
            if resp.status_code < 500:
                try:
                    detail = resp.json().get("detail", resp.text)
                except ValueError:
                    detail = resp.text
                raise HTTPException(status_code=resp.status_code, detail=detail)
            if attempt == retries:
                raise HTTPException(status_code=502, detail=f"Service error {resp.status_code}: {url}")
        time.sleep(backoff * (2 ** (attempt - 1)))
    raise HTTPException(status_code=502, detail=f"Service unreachable: {url}")

USE_MICROSERVICES = os.getenv("USE_MICROSERVICES", "false").lower() in ("1", "true", "yes")
MCP_BASES = {
    "library": os.getenv("MCP_LIBRARY_URL", "http://mcp_library:8001"),
    "cafeteria": os.getenv("MCP_CAFETERIA_URL", "http://mcp_cafeteria:8002"),
    "events": os.getenv("MCP_EVENTS_URL", "http://mcp_events:8003"),
    "academics": os.getenv("MCP_ACADEMICS_URL", "http://mcp_academics:8004"),
    "notices": os.getenv("MCP_NOTICES_URL", "http://mcp_notices:8005"),
    "handbook": os.getenv("MCP_HANDBOOK_URL", "http://mcp_handbook:8006"),
}

app = FastAPI(
    title=os.getenv("APP_NAME", "CampusIQ Backend"),
    description="Unified campus intelligence backend with independent FastMCP data servers.",
    version="0.1.0",
)

@app.exception_handler(UnknownMealError)
async def unknown_meal_handler(request, exc: UnknownMealError):
    return JSONResponse(status_code=404, content={"detail": str(exc)})


frontend_origins = [
    origin.strip()
    for origin in os.getenv("FRONTEND_ORIGIN", "http://localhost:5173").split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=[*frontend_origins, "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "campus-iq-backend"}


@app.get("/api/dashboard")
def dashboard() -> dict[str, Any]:
    academics = academics_server.summary()
    library = library_server.stats()
    return {
        "profile": PROFILE,
        "stats": {
            "books_borrowed": library["borrowed"],
            "events_this_week": events_server.count_this_week(),
            "average_attendance": academics["average_attendance"],
            "pending_notices": 0,
            "data_source": "mock",
        },
        "library": library,
        "lunch": cafeteria_server.get_menu("lunch") if MENU.get("lunch") else None,
        "upcoming_events": events_server.list_upcoming_events(limit=3),
        "academics": academics,
    }


@app.get("/api/library/books", response_model=list[Book])
def list_books(
    query: str | None = Query(default=None),
    status: str | None = Query(default=None, pattern="^(available|borrowed|reserved|unknown)$"),
) -> list[dict]:
    if USE_MICROSERVICES:
        url = f"{MCP_BASES['library']}/search"
        params = {}
        if query is not None:
            params["query"] = query
        if status is not None:
            params["status"] = status
        resp = _http_request_with_retries("GET", url, params=params)
        return resp.json()
    return library_server.search_books(query=query, status=status)


@app.get("/api/library/stats")
def library_stats() -> dict[str, int | str]:
    if USE_MICROSERVICES:
        url = f"{MCP_BASES['library']}/stats"
        resp = _http_request_with_retries("GET", url)
        return resp.json()
    return library_server.stats()


@app.post("/api/library/books/{book_id}/reserve")
def reserve_book(book_id: str) -> dict[str, Any]:
    raise HTTPException(
        status_code=501,
        detail="Online reservations are not supported. Sign in to the MGCL OPAC to manage library requests.",
    )


@app.get("/api/cafeteria/menu/{meal}", response_model=MenuResponse)
def get_menu(meal: str) -> dict:
    if USE_MICROSERVICES:
        url = f"{MCP_BASES['cafeteria']}/menu/{meal}"
        resp = _http_request_with_retries("GET", url)
        return resp.json()
    return cafeteria_server.get_menu(meal)


@app.get("/api/cafeteria/menu")
def get_all_menus() -> dict:
    if USE_MICROSERVICES:
        url = f"{MCP_BASES['cafeteria']}/menus"
        resp = _http_request_with_retries("GET", url)
        return resp.json()
    return cafeteria_server.all_menus()


@app.get("/api/events", response_model=list[Event])
def list_events(tag: str | None = None, limit: int | None = Query(default=None, ge=1, le=20)) -> list[dict]:
    if USE_MICROSERVICES:
        url = f"{MCP_BASES['events']}/list"
        params = {}
        if tag is not None:
            params["tag"] = tag
        if limit is not None:
            params["limit"] = limit
        resp = _http_request_with_retries("GET", url, params=params)
        return resp.json()
    return events_server.list_events(tag=tag, limit=limit)


@app.get("/api/academics", response_model=dict)
def academics_summary() -> dict:
    if USE_MICROSERVICES:
        url = f"{MCP_BASES['academics']}/summary"
        resp = _http_request_with_retries("GET", url)
        return resp.json()
    return academics_server.summary()


@app.get("/api/academics/courses", response_model=list[Course])
def list_courses() -> list[dict]:
    return MOCK_COURSES


@app.get("/api/academics/low-attendance", response_model=list[Course])
def low_attendance(threshold: int = Query(default=75, ge=0, le=100)) -> list[dict]:
    if USE_MICROSERVICES:
        url = f"{MCP_BASES['academics']}/low-attendance"
        resp = _http_request_with_retries("GET", url, params={"threshold": threshold})
        return resp.json()
    return academics_server.low_attendance(threshold=threshold)


@app.get("/api/notices", response_model=list[Notice])
def list_notices(urgent: bool | None = None, limit: int | None = Query(default=None, ge=1, le=20)) -> list[dict]:
    if USE_MICROSERVICES:
        url = f"{MCP_BASES['notices']}/list"
        params = {}
        if urgent is not None:
            params["urgent"] = urgent
        if limit is not None:
            params["limit"] = limit
        resp = _http_request_with_retries("GET", url, params=params)
        return resp.json()
    return notices_server.list_notices(urgent=urgent, limit=limit)


@app.get("/api/documents")
def list_documents() -> list[dict]:
    """Documents the handbook server can search (ingested official PDFs plus bundled notes)."""
    if USE_MICROSERVICES:
        return _http_request_with_retries("GET", f"{MCP_BASES['handbook']}/documents").json()
    return handbook_server.list_documents()


@app.get("/api/documents/search")
def search_documents(q: str = Query(min_length=1, max_length=300), k: int = Query(default=4, ge=1, le=8)) -> list[dict]:
    if USE_MICROSERVICES:
        return _http_request_with_retries("GET", f"{MCP_BASES['handbook']}/search", params={"q": q, "k": k}).json()
    return handbook_server.search_documents(q, k)


@app.post("/api/assistant/query", response_model=AssistantResponse)
async def assistant_query(payload: AssistantRequest) -> dict[str, Any]:
    history = [turn.model_dump() for turn in payload.history]
    return await run_assistant(payload.message, provider=payload.provider, history=history)


@app.get("/api/metrics")
def assistant_metrics() -> dict[str, Any]:
    """Latency percentiles, token use, routing mix and error rates over recent assistant requests."""
    return metrics.summary()


@app.get("/api/mcp/library/search")
def mcp_library_search(query: str | None = None, status: str | None = Query(default=None, pattern="^(available|borrowed|reserved|unknown)$")) -> list[dict]:
    return SERVERS["library.search_books"](query=query, status=status)


@app.get("/api/mcp/cafeteria/menu")
def mcp_cafeteria_menu(meal: str = "lunch") -> dict:
    return SERVERS["cafeteria.get_menu"](meal=meal)


@app.get("/api/mcp/events")
def mcp_events(limit: int | None = Query(default=None, ge=1, le=50)) -> list[dict]:
    return SERVERS["events.list_events"](limit=limit)


@app.get("/api/mcp/academics/summary")
def mcp_academics_summary() -> dict:
    return SERVERS["academics.summary"]()


@app.get("/api/mcp/notices")
def mcp_notices(limit: int | None = Query(default=None, ge=1, le=50)) -> list[dict]:
    return SERVERS["notices.list_notices"](limit=limit)


@app.get("/api/mcp/tools")
async def list_mcp_tools() -> dict[str, list[dict[str, Any]]]:
    """Tools discovered at runtime from the domain MCP servers (list_tools)."""
    tools = await mcp_registry.discover_tools()
    return {"tools": [spec.as_dict() for _, spec in sorted(tools.items())]}


@app.post("/api/mcp/call", response_model=McpToolResult)
async def call_mcp_tool(payload: McpToolCall) -> dict[str, Any]:
    tools = await mcp_registry.discover_tools()
    spec = mcp_registry.resolve(payload.tool, tools)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"Unknown MCP tool '{payload.tool}'.")
    try:
        result = await mcp_registry.call_tool(spec.name, payload.arguments)
    except ToolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"tool": spec.name, "result": result}
