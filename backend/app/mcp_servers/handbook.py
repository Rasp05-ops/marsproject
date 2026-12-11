from __future__ import annotations

import asyncio

from fastmcp import FastMCP

from app.knowledge.store import knowledge_base


class HandbookServer:
    """Retrieval over official IIT Roorkee documents (calendars, Senate notifications, library FAQs)."""

    def search_documents(self, query: str, k: int = 4) -> list[dict]:
        return knowledge_base.search(query, k=max(1, min(int(k), 8)))

    def list_documents(self) -> list[dict]:
        return knowledge_base.documents()


handbook_server = HandbookServer()


# --- MCP server -------------------------------------------------------------

handbook_mcp = FastMCP(
    "handbook",
    instructions=(
        "Search official IIT Roorkee academic documents: academic calendars, Senate notifications "
        "(attendance, grading, second examinations, unfair means, CGPA conversion, minor programme, "
        "AI use disclosure, Academic Bank of Credits) and library information. Results are passages "
        "with document title, page and URL; cite them."
    ),
)


@handbook_mcp.tool
async def search_documents(query: str, k: int = 4) -> list[dict]:
    """Search official IIT Roorkee documents and return the most relevant passages.

    Use for questions about rules, policies, procedures and official dates: attendance
    policy, grading, re-exams / second examinations, unfair means, CGPA to percentage
    conversion, the minor programme, AI use disclosure, academic credits, library timings
    and access, or semester dates. Each result has `title`, `page`, `url` and `text`;
    answer only from the text and cite the title (and page when present). `k` is the
    number of passages, 1 to 8.
    """
    return await asyncio.to_thread(handbook_server.search_documents, query, k)


@handbook_mcp.tool
async def list_documents() -> list[dict]:
    """List the documents that `search_documents` can search, with their URLs."""
    return await asyncio.to_thread(handbook_server.list_documents)
