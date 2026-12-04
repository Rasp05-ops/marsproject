from __future__ import annotations

from fastapi import FastAPI, HTTPException, Query

from app.mcp_servers.library import library_server

app = FastAPI(title="Library MCP Service")


@app.get("/health")
def health():
    return {"status": "ok", "service": "mcp_library"}


@app.get("/search")
def search_books(query: str | None = None, status: str | None = Query(default=None, pattern="^(available|borrowed|reserved|unknown)$")):
    return library_server.search_books(query=query, status=status)


@app.get("/stats")
def stats():
    return library_server.stats()


@app.post("/books/{book_id}/reserve")
def reserve(book_id: str):
    raise HTTPException(
        status_code=501,
        detail="Online reservations are not supported. Sign in to the MGCL OPAC to manage library requests.",
    )
