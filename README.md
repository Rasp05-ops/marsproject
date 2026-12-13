# CampusIQ

CampusIQ is a full-stack campus dashboard and assistant that anyone on campus can use — it stores no personal student records. It brings together library availability, cafeteria menus, campus events, the academic calendar, exams, and notices into one React interface, backed by a FastAPI service and one independent [FastMCP](https://gofastmcp.com) server per campus data source.

The assistant discovers the tools on those MCP servers at runtime (`list_tools`) and hands them to the LLM through native function calling, so adding a tool to a server makes it available to the assistant with no routing code changes.

The project is built to work in two modes:

- An in-process mode for local development and single-service deployment: the backend talks to the FastMCP servers through FastMCP's in-memory client transport.
- A microservice mode where each campus domain runs as its own service and serves MCP over streamable HTTP at `/mcp`.

## Features

- Shared overview of what's next: upcoming events, the current meal, the next academic milestone, and the latest notices.
- Library book search, availability stats, and reservation flow.
- Cafeteria menus for breakfast, lunch, snacks, and dinner.
- Event listings with tags and upcoming event summaries.
- Public academic calendar: semester milestones, exam windows, and holidays. No personal records (CGPA, grades, attendance) are stored.
- Campus notice board with urgent notice filtering.
- Campus AI assistant that uses native LLM function calling over tools discovered from the MCP servers, with a whole-word keyword router as the no-LLM fallback.
- A routing evaluation (`backend/evals/`) that scores LLM routing against keyword routing on labeled questions.
- LLM fallback visibility so the UI can show whether responses came from an LLM or deterministic campus data.

## Tech Stack

- Frontend: React 18, Vite, plain CSS.
- Backend: FastAPI, Pydantic, HTTPX, FastMCP (MCP servers and client).
- LLM providers: Google Gemini via `google-genai` (pinned), OpenAI via the OpenAI Python SDK. Both use native function calling.
- Deployment: Vercel frontend, Render backend.
- Optional local orchestration: Docker Compose with separate MCP microservices.

## Repository Structure

```text
.
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI orchestrator API
│   │   ├── data.py                  # Demo campus data
│   │   ├── models.py                # Pydantic response/request models
│   │   ├── mcp_servers/             # One FastMCP server per campus domain
│   │   └── services/
│   │       ├── assistant.py          # Orchestration + keyword fallback router
│   │       ├── llm.py                # Gemini/OpenAI native function calling
│   │       └── mcp_registry.py       # Runtime tool discovery and MCP client calls
│   ├── microservices/               # Standalone services (REST + MCP at /mcp)
│   ├── evals/                       # Routing evaluation: questions + runner
│   ├── Dockerfile
│   ├── integration_test.py
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── App.jsx                  # Dashboard and assistant UI
│   │   └── styles.css
│   ├── package.json
│   └── vite.config.js
└── docker-compose.yml
```

## Local Setup

### Backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Useful URLs:

```text
http://localhost:8000/health
http://localhost:8000/docs
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

The frontend defaults to `http://localhost:8000` for the backend. You can override it with:

```env
VITE_API_BASE_URL=http://localhost:8000
```

## Environment Variables

### Backend

Set these in `backend/.env` for local development or in Render for production:

```env
FRONTEND_ORIGIN=http://localhost:5173
LLM_PROVIDER=google
GOOGLE_API_KEY=your_google_api_key
GOOGLE_MODEL=gemini-3.1-flash-lite
```

Supported backend variables:

- `FRONTEND_ORIGIN`: Comma-separated allowed frontend origins. Example: `https://your-app.vercel.app,http://localhost:5173`.
- `LLM_PROVIDER`: Optional provider selection: `google` or `openai`. If omitted, the backend autodetects configured keys and prefers Google.
- `GOOGLE_API_KEY`: Gemini API key.
- `GOOGLE_MODEL`: Gemini model name. Default: `gemini-3.1-flash-lite`.
- `OPENAI_API_KEY`: OpenAI API key.
- `OPENAI_MODEL`: OpenAI model name. Default: `gpt-4o-mini`.
- `USE_MICROSERVICES`: Set to `true` to route domain calls through the standalone MCP services.
- `MCP_LIBRARY_URL`, `MCP_CAFETERIA_URL`, `MCP_EVENTS_URL`, `MCP_ACADEMICS_URL`, `MCP_NOTICES_URL`: Optional MCP service base URLs (the MCP endpoint is `<base>/mcp`).

### Frontend

Set this in Vercel:

```env
VITE_API_BASE_URL=https://your-render-backend.onrender.com
```

## API Overview

Main backend endpoints:

- `GET /health`
- `GET /api/dashboard`
- `GET /api/library/books`
- `GET /api/library/stats`
- `POST /api/library/books/{book_id}/reserve`
- `GET /api/cafeteria/menu`
- `GET /api/cafeteria/menu/{meal}`
- `GET /api/events`
- `GET /api/academics`
- `GET /api/notices`
- `POST /api/assistant/query`
- `GET /api/mcp/tools`: tools discovered from the MCP servers, with descriptions and input schemas
- `POST /api/mcp/call`: call any discovered tool, e.g. `{"tool": "cafeteria.get_menu", "arguments": {"meal": "dinner"}}`

The assistant response includes `llm_status`, so the frontend can distinguish between LLM answers, deterministic fallback answers, and canned small-talk/help responses. `llm_status.routing` is `llm` or `keyword`, and `llm_status.rejected_tools` lists any tool names the model invented.

## Assistant Flow

1. The user sends a message from the React sidebar.
2. The backend answers greetings and exact help prompts directly.
3. The backend discovers the tools on each FastMCP server (`list_tools`, cached after the first call).
4. Those tools are passed to Gemini or OpenAI as native function declarations. The model decides which to call; each call is checked against the discovered registry (unknown names are rejected and reported back to the model), then executed through the MCP client. The loop runs for up to 3 rounds, then the model writes the answer from the results.
5. If no LLM is configured, or the provider call fails, a whole-word keyword router picks the tools and the backend formats a factual answer itself.

This keeps the assistant useful even without an LLM API key.

## Routing Evaluation

`backend/evals/routing_questions.jsonl` holds 45 labeled questions (library, cafeteria, events, academics, notices, multi-domain, and questions that should call no tool). Each lists the acceptable tool sets. To score keyword routing against LLM routing:

```bash
cd backend
python -m evals.run_routing_eval --show-errors      # needs GOOGLE_API_KEY or OPENAI_API_KEY in .env
python -m evals.run_routing_eval --no-llm           # keyword router only
```

It prints exact tool-set accuracy, server-level accuracy, micro precision/recall/F1, per-category accuracy, and how many tool names the LLM made up, and writes per-question results to `backend/evals/results/`.

## Microservice Mode

Run the full local stack with independent MCP services:

```bash
docker compose build
docker compose up
```

Default ports:

- Backend orchestrator: `8000`
- Frontend Vite dev server: `5173`
- Library MCP: `8001`
- Cafeteria MCP: `8002`
- Events MCP: `8003`
- Academics MCP: `8004`
- Notices MCP: `8005`

The Docker Compose backend sets `USE_MICROSERVICES=true`, so the orchestrator forwards domain calls to the services, and the assistant discovers and calls tools over MCP at `http://mcp_<domain>:<port>/mcp`. You can point any MCP client (for example the MCP Inspector) at `http://localhost:8001/mcp` to inspect a server.

## Deployment

### Render Backend

Use the `backend/` directory as the service root.

Typical build command:

```bash
pip install -r requirements.txt
```

Typical start command:

```bash
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

Important Render env vars:

```env
FRONTEND_ORIGIN=https://your-vercel-app.vercel.app
LLM_PROVIDER=google
GOOGLE_API_KEY=your_valid_google_api_key
GOOGLE_MODEL=gemini-3.1-flash-lite
```

### Vercel Frontend

Use the `frontend/` directory as the project root.

Build command:

```bash
npm run build
```

Output directory:

```text
dist
```

Important Vercel env var:

```env
VITE_API_BASE_URL=https://your-render-backend.onrender.com
```

### Before a live demo

Render's free tier puts the backend to sleep after about 15 minutes without traffic, and the first request then takes 30–60 seconds while it wakes. About a minute before presenting, open the backend's `/health` URL (for example `https://marsproject-9ndw.onrender.com/health`) and then the site, so the server is warm and the dashboard loads at once. Send one assistant question as well, so MCP tool discovery is already cached.

## Troubleshooting

- If the UI says the backend is offline, check `VITE_API_BASE_URL` in Vercel and `FRONTEND_ORIGIN` in Render.
- If the assistant gives static-looking campus summaries, check the `llm_status` field in `/api/assistant/query` or the assistant header in the UI.
- If `llm_status.mode` is `fallback`, verify that the provider API key is valid and that the configured model exists. `llm_status.last_error` shows the most recent provider error.
- After changing `requirements.txt`, Render must rebuild; check the build log shows `google-genai==1.33.0` and `fastmcp` installed.
- If Render redeploys but behavior does not change, confirm the latest commit is pushed to GitHub and Render deployed that commit.
- If Vercel still shows old UI text, trigger a fresh Vercel deployment and hard refresh the browser.

## Smoke Tests

With the backend running:

```bash
cd backend
source .venv/bin/activate
python integration_test.py
```

For frontend build validation:

```bash
cd frontend
npm run build
```

## Project Status

CampusIQ fetches official IIT Roorkee academic notifications and MGCL OPAC search results at runtime.
Academic calendar dates are official static snapshots, and no consolidated live institute events feed or public
mess-menu feed was found. Where live data is unavailable, the backend supplies synthetic examples tagged
`MOCK DATA`; the UI and assistant label them explicitly. Mock menus, catalog records, sample events and notices
are for demonstration only and must not be treated as official data.
The OPAC does not expose account circulation counts or authorized reservation access to this app.

Run the end-to-end integration checks after starting the stack with `python integration_test.py` from `backend/`.
