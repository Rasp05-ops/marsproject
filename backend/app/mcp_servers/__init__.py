from app.mcp_servers.academics import academics_mcp, academics_server
from app.mcp_servers.cafeteria import cafeteria_mcp, cafeteria_server
from app.mcp_servers.events import events_mcp, events_server
from app.mcp_servers.handbook import handbook_mcp, handbook_server
from app.mcp_servers.library import library_mcp, library_server
from app.mcp_servers.notices import notices_mcp, notices_server

# One independent FastMCP server per campus domain. The assistant discovers the
# tools on these servers at runtime (see app/services/mcp_registry.py), either
# in-process or over streamable HTTP when USE_MICROSERVICES=true.
MCP_SERVERS = {
    "library": library_mcp,
    "cafeteria": cafeteria_mcp,
    "events": events_mcp,
    "academics": academics_mcp,
    "notices": notices_mcp,
    "handbook": handbook_mcp,
}

# Direct Python callables, used by the REST dashboard endpoints and as a last-resort
# fallback when MCP discovery is unavailable.
SERVERS = {
    "library.search_books": library_server.search_books,
    "library.stats": library_server.stats,
    "cafeteria.get_menu": cafeteria_server.get_menu,
    "cafeteria.all_menus": cafeteria_server.all_menus,
    "events.list_events": events_server.list_events,
    "events.list_upcoming_events": events_server.list_upcoming_events,
    "academics.summary": academics_server.student_record,
    "academics.calendar": academics_server.calendar,
    "academics.low_attendance": academics_server.low_attendance,
    "notices.list_notices": notices_server.list_notices,
    "handbook.search_documents": handbook_server.search_documents,
    "handbook.list_documents": handbook_server.list_documents,
}
