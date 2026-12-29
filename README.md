# CampusIQ

CampusIQ is a campus assistant and dashboard for IIT Roorkee students. Each campus data source is an independent [FastMCP](https://gofastmcp.com) server: library, cafeteria, events, academics, notices, and a retrieval server over official IIT Roorkee documents. The assistant discovers their tools at runtime and gives them to an LLM through native function calling. Answers about rules and dates cite the official document they come from, every answer built on sample data says MOCK DATA, and every request is traced (latency, tool calls, tokens).

The project includes three evaluations (tool routing, document retrieval, answer quality with an LLM judge) and an offline test suite.

## Architecture

```text
 React (Vercel) ──JSON──▶ FastAPI orchestrator (Render)
                           │
                           ├─ REST routes ───────────────▶ domain servers (dashboard tabs)
                           │
                           └─ /api/assistant/query
                                1. canned reply (greetings, "help")
                                2. LLM + native function calling over tools discovered via MCP list_tools
                                   (history-aware, ≤3 tool rounds, invented tool names rejected)
                                3. optional checker agent: verifies rule and date answers
                                   against the documents, sends problems back for one revision
                                4. fallback: whole-word keyword router + template answers
                                   │
                    MCP client (in-memory, or streamable HTTP in Docker)
                                   │
   ┌──────────┬───────────┬────────┴───┬────────────┬──────────┬────────────────────┐
 library   cafeteria    events      academics     notices     handbook
 Koha OPAC  mock menus  official +  official      live IITR   BM25 retrieval over
 scrape                 demo dates  calendar +    scrape      official PDFs + notes,
                                    (no personal  (15 min     cited by title/page
                                                  cache)
```

## MCP servers and tools

| Server | Tools | Data |
| --- | --- | --- |
| library | `search_books(query, status?)`, `stats()` | Live search of the MGCL Koha OPAC; labeled mock fallback when unreachable |
| cafeteria | `get_menu(meal)`, `all_menus()` | MOCK DATA (no official mess menu is published) |
| events | `list_upcoming_events(limit)`, `list_events(tag?, limit?)` | Official institute dates (calendar snapshot) plus labeled demo events |
| academics | `calendar()`, `summary()`, `low_attendance(threshold)` | `calendar`: official Autumn 2026-27 dates. `summary`, `low_attendance`: return `not_connected`; no student record is stored |
| notices | `list_notices(urgent?, limit)` | Live scrape of IITR General Notifications, 15-minute cache |
| handbook | `search_documents(query, k)`, `list_documents()` | Retrieval over official PDFs (calendars, Senate notifications) and library notes |

CampusIQ is shared by many students, so it stores and shows no individual record (name, CGPA, courses, attendance, grades). The record tools stay registered so questions such as "what's my CGPA?" still route correctly, but they answer that personal records live in the institute's own portal behind each student's sign-in. `tests/test_no_student_data.py` checks that no endpoint or tool returns personal fields.

## Retrieval over official documents (handbook server)

- **Sources**: `backend/app/knowledge/sources.json` lists 16 official documents: the Autumn and Spring 2026-27 academic calendars, Senate notifications (attendance policy, grading policy, second examinations, medical grounds during MTE, grade moderation, unfair means, CGPA-to-percentage conversion, minor-programme CGPA, AI use disclosure, Academic Bank of Credits, lecture hall booking) and the MGCL FAQ page.
- **Ingest**: `python -m app.knowledge.ingest` downloads them, extracts text page by page with pypdf (HTML pages are reduced to visible text), skips documents with almost no text (scans without OCR), chunks each page into overlapping ~160-word windows that never cross a page boundary, and writes `corpus.jsonl` plus `corpus_manifest.json`.
- **Seed notes**: `app/knowledge/seed/*.md` (calendar summary, library services, campus systems) are always indexed, so retrieval works before any ingest.
- **Ranking**: Okapi BM25 (k1 = 1.5, b = 0.75) over title + passage tokens, with plural folding and query expansion for campus shorthand (mid-sem, re-exam, ETE, ...). At most two passages per document are returned. Each hit has `title`, `page`, `url`, `text`, a query-focused `snippet`, and `data_source` (`official_document` or `project_notes`).
- **Why BM25 and not embeddings**: a few hundred passages of formal text, many exact terms (dates, item numbers, "unfair means"), no extra service or API cost, and fully testable offline. The retrieval evaluation is the place to show whether adding embeddings would help.

## Assistant

- **Native function calling** with Gemini (`google-genai`, pinned) or OpenAI. Tools and their JSON schemas come from MCP `list_tools`; schemas are reduced to the subset both providers accept.
- **Validation**: each function call is resolved against the discovered registry. An invented tool name is not executed; the model gets an error listing the real tools, and the name is reported in the trace.
- **Dates**: the prompt carries today's date in Roorkee, so "what's the next holiday?" and "is it over?" resolve.
- **Parallel lookups**: tool calls the model makes in the same round run at the same time. Repeated calls to one tool are all kept in `results`: lists are merged, other results get a numbered key such as `cafeteria.get_menu#2`.
- **Conversation memory**: the frontend sends the last 8 turns; the LLM receives them, and the keyword fallback retries a message that routes nowhere with the previous user turn prepended ("When is it?" after "Tell me about Thomso").
- **Fallback**: if no key is configured or the provider call fails, a whole-word keyword router picks tools and templates write the answer (with MOCK DATA labels and document citations).
- **Honesty rules**: the system prompt and the templates both require MOCK DATA labels for mock results and citations for document answers; the answer evaluation checks both.
- **Security**: API keys live only in the server environment. The request model forbids unknown fields, so a client cannot send a key.

### Checker agent

With `CHECKER_ENABLED=true`, a second agent reviews every LLM answer that used the official documents or the academic calendar (`app/services/checker.py`). It has its own instructions, its own conversation and only those two tools, so it can search the documents again before it decides.

1. The assistant drafts an answer.
2. The checker compares each rule, number, date and condition in the draft with the evidence and returns a JSON verdict.
3. If it finds problems, they go back to the assistant with any new evidence, and the assistant revises once.

`trace.check` records the outcome (`passed`, `revised`, `flagged` when the revision failed, `unavailable` when the checker failed) with its own time and tokens. A failed check never blocks a reply. The checker is off by default: it adds at least one LLM call to each checked answer, and the comparison below decides whether it is worth that. The other tools skip it because their answers restate one lookup.

## Observability

Every assistant response carries a `trace`:

```json
{"total_ms": 1840.2, "routing": "llm", "answer_source": "llm", "provider": "google",
 "llm_ms": 1612.5, "llm_rounds": 2, "tokens": {"input": 1890, "output": 74},
 "tools": [{"name": "handbook.search_documents", "ms": 12.4, "ok": true}],
 "rejected_tools": [], "llm_error": null, "check": null}
```

The UI shows it under each reply ("LLM · 1.8 s · 1 tool call · 1964 tokens"). `GET /api/metrics` summarises the last 500 requests: latency p50/p95/max, LLM latency, average tokens per LLM request, routing mix, LLM and tool error rates, per-tool median latency, and invented tool names. The settings panel in the UI shows these numbers.

## Evaluation

All runners are in `backend/evals/` and write per-question JSON to `evals/results/`.

### Routing: LLM vs keyword router

```bash
python -m evals.run_routing_eval                 # all question sets, keyword + LLM
python -m evals.run_routing_eval --no-llm        # keyword only, works offline
```

- `routing_questions.jsonl` (55 questions) is the development set; the keyword router's word lists were tuned on it.
- `routing_heldout.jsonl` (30 questions) was written after the router was finished and never used to change it. It is the headline number.
- `routing_multi.jsonl` (20 questions) asks for two or three things at once, and was also never used to change a router. It is separate so the other two scores stay comparable over time.
- Reported: exact tool-set accuracy with a 95% Wilson interval, server-level accuracy, micro precision/recall/F1, per-category accuracy, invented tool names, and an exact McNemar test on the paired LLM vs keyword outcomes.

| Router | Development set (55) | Held-out set (30) | Multi-part set (20) |
| --- | --- | --- | --- |
| Keyword | 94.5% (95% CI 85–98%) | 56.7% (95% CI 39–73%) | 55.0% (95% CI 34–74%) |
| LLM (`gemini-3.1-flash-lite`) | run `python -m evals.run_routing_eval` | run it and record here | run it and record here |

The gap between the two keyword numbers is overfitting to the development set: paraphrases such as "what are they cooking tonight" or "I need something to read on reinforcement learning" contain none of its words. That gap is the case for LLM routing, and the held-out set is how it is measured.

### Retrieval

```bash
python -m evals.run_retrieval_eval --show-misses
```

28 questions, each labeled with the documents that answer it. Reports document-level recall@1/3/5 and MRR, for BM25 with and without query expansion. Questions whose documents are not ingested yet are skipped and counted. Run the ingest first: the seed notes alone answer only 16 of the questions.

All 16 documents ingested (97 passages with the seed notes), 28 questions, measured 29 December 2026:

| Configuration | recall@1 | recall@3 | recall@5 | MRR |
| --- | --- | --- | --- | --- |
| BM25 | 96.4% | 96.4% | 96.4% | 0.964 |
| BM25 + query expansion (used by the app) | 92.9% | 96.4% | 96.4% | 0.946 |

The two differ by one question, so this set does not show that expansion helps. "When will grades be communicated to students?" misses in both.

### Answer quality (end to end, LLM judge)

```bash
python -m evals.run_answer_eval                          # judge = same provider
python -m evals.run_answer_eval --judge-provider openai  # judge from another model family (less self-preference)
python -m evals.run_answer_eval --no-judge               # deterministic checks only
python -m evals.run_answer_eval --compare-checker        # one agent vs. one agent plus the checker
```

36 questions, including three follow-ups that only make sense with their history, three out-of-scope questions, and compound, date-dependent and false-premise questions about the rules. Each answer goes through the real assistant and is scored on: routed tools, resolved follow-up arguments (e.g. `meal = breakfast`), MOCK DATA labeling, document citation, and **faithfulness**: an LLM judge lists the answer's campus claims and those not supported by the tool results (score = supported / total). It also reports p50/p95 latency, tokens per request and the routing mix.

`--compare-checker` answers every question without and with the checker and prints both columns, plus an exact McNemar test on fully faithful answers. Run the document ingest first, and use a judge from another provider if you can, because the checker and a same-model judge can share blind spots. Results are not recorded yet: the checker should stay only if faithfulness rises enough to justify the extra latency and tokens.

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest
```

The suite runs offline (no API keys, no network): keyword router, BM25, chunking and page citation, ingest (HTML and PDF), schema conversion, tracing and metrics, evaluation scoring, answer checks, the Koha parser, request validation, and the assistant orchestration end to end with the real MCP servers and a scripted fake LLM (tool loop, invented-tool rejection, token accounting, history, fallback on provider errors).

`integration_test.py` is a separate smoke test against a running backend (`python integration_test.py`).

## Repository structure

```text
backend/
├── app/
│   ├── main.py               FastAPI orchestrator: REST routes, assistant, documents, metrics
│   ├── models.py             Pydantic request/response models
│   ├── data.py               Static and mock data
│   ├── core/                 Pure Python, no framework imports (unit-tested offline)
│   │   ├── keyword_router.py   fallback router and canned replies
│   │   ├── answers.py          template answers with MOCK DATA labels and citations
│   │   ├── tracing.py          per-request trace and rolling metrics
│   │   ├── schemas.py          MCP JSON schema -> Gemini/OpenAI function schema
│   │   └── koha_parser.py      MGCL OPAC result parser
│   ├── knowledge/            Retrieval: text.py, bm25.py, store.py, ingest.py, sources.json, seed/
│   ├── mcp_servers/          One FastMCP server per domain (+ handbook)
│   └── services/
│       ├── assistant.py        orchestration: canned -> LLM tool loop -> keyword fallback
│       ├── checker.py          second agent: verifies rule and date answers
│       ├── llm.py              Gemini/OpenAI sessions, history, tokens, JSON-mode judge call
│       └── mcp_registry.py     runtime tool discovery and MCP client calls
├── microservices/            One FastAPI app per server: REST routes + MCP at /mcp
├── evals/                    Routing, retrieval and answer-quality evaluations
├── tests/                    pytest suite
├── integration_test.py       Smoke test against a running backend
├── Dockerfile, .dockerignore, requirements.txt, requirements-dev.txt, pytest.ini
frontend/                     React 18 + Vite dashboard and assistant panel
docker-compose.yml            Orchestrator, frontend, and six MCP services with healthchecks
```

## Local setup

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m app.knowledge.ingest            # optional: index the official PDFs (needs internet)
uvicorn app.main:app --reload --port 8000 # http://localhost:8000/docs
```

```bash
cd frontend
npm install
npm run dev                                # http://localhost:5173
```

## Environment variables

Backend (`backend/.env` locally, Render dashboard in production):

| Variable | Default | Purpose |
| --- | --- | --- |
| `FRONTEND_ORIGIN` | `http://localhost:5173` | Comma-separated CORS origins |
| `LLM_PROVIDER` | auto (Google first) | `google` or `openai` |
| `GOOGLE_API_KEY`, `GOOGLE_MODEL` | `gemini-3.1-flash-lite` | Gemini |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | `gpt-4o-mini` | OpenAI |
| `CHECKER_ENABLED` | `false` | Second agent that checks rule and date answers against the documents |
| `USE_MICROSERVICES` | `false` | Call the MCP services over HTTP |
| `MCP_LIBRARY_URL` ... `MCP_HANDBOOK_URL` | Compose service names | Base URL of each service (MCP endpoint is `<base>/mcp`) |
| `KNOWLEDGE_CORPUS` | `app/knowledge/corpus.jsonl` | Path of the ingested corpus |
| `OPAC_RELAY_URL` | unset (fetch the OPAC directly) | MGCL OPAC search through the Vercel relay, for example `https://marsproject-roan.vercel.app/api/opac/search`. Uses `SESSION_SECRET` to sign its requests |
| `GOOGLE_OAUTH_CLIENT_ID` | unset (Google sign-in off) | Web client ID from Google Cloud. With it set, every API route needs a signed-in IITR account |
| `AUTH_ALLOWED_DOMAINS` | `iitr.ac.in` | Email domains allowed to sign in with Google (subdomains included) |
| `AUTH_LOGIN_URL` | unset | Where logins start, for example the Vercel function. With it and `SESSION_SECRET` set, every API route needs a signed-in student |
| `CHANNELI_CLIENT_ID`, `CHANNELI_CLIENT_SECRET` | unset | Only if this server runs the Channel i exchange itself (it must be able to reach channeli.in) |
| `CHANNELI_REDIRECT_URI` | `http://localhost:8000/api/auth/channeli/callback` | Must match a redirect URI registered on Channel i |
| `FRONTEND_URL` | first `FRONTEND_ORIGIN` | Where students land after signing in |
| `SESSION_SECRET` | random per restart | Signs session tokens. Set it in production, or every restart signs everyone out |
| `SESSION_TTL_HOURS` | `12` | How long a sign-in lasts |
| `AUTH_ALLOWED_ROLES` | `Student` | Channel i roles allowed in (comma-separated), or `*` for any role |

Frontend (Vercel): `VITE_API_BASE_URL`, read at build time. The Channel i login functions read `CHANNELI_CLIENT_ID`, `CHANNELI_CLIENT_SECRET`, `CHANNELI_REDIRECT_URI`, `SESSION_SECRET`, and optionally `AUTH_ALLOWED_ROLES` and `SESSION_TTL_HOURS` (see "Sign in with Channel i").

## API

| Method and path | Purpose |
| --- | --- |
| `POST /api/assistant/query` | `{message, provider?, history?: [{role, text}]}` → `{answer, routed_tools, results, llm_status, trace}` |
| `GET /api/metrics` | Latency percentiles, tokens, routing mix, error rates over recent requests |
| `GET /api/documents`, `GET /api/documents/search?q=&k=` | Searchable documents and passage search |
| `GET /api/mcp/tools`, `POST /api/mcp/call` | Tools discovered over MCP (with schemas) and direct tool calls |
| `GET /api/dashboard`, `/api/library/books`, `/api/library/stats`, `/api/cafeteria/menu[/{meal}]`, `/api/events`, `/api/academics`, `/api/academics/low-attendance`, `/api/notices` | Dashboard data |
| `POST /api/library/books/{id}/reserve` | Always 501: reservations need a library login |
| `GET /api/auth/config` | `{enabled, provider}`: whether sign-in is on |
| `GET /api/auth/channeli/login`, `GET /api/auth/channeli/callback` | Channel i OAuth2 login round trip |
| `POST /api/auth/google` | `{credential}` (a Google ID token) → `{session, expires, user}` for IITR addresses |
| `GET /api/auth/me` | The signed-in student's own profile, read from their session token |
| `POST /api/auth/logout` | Sign out (sessions are stateless; the browser drops its token) |
| `GET /health` | Health check |

## Docker (microservice mode)

```bash
docker compose up --build
```

Ports: orchestrator 8000, frontend 5173, MCP services 8001 (library) to 8006 (handbook). Each service has a healthcheck, and the orchestrator starts only when all six are healthy. The orchestrator reads keys from `backend/.env` at run time; `.dockerignore` keeps `.env` out of every image. Point any MCP client (for example MCP Inspector) at `http://localhost:8006/mcp` to inspect a server.

## Deployment

**Render (backend)**: a Docker web service built from `backend/Dockerfile`. The Dockerfile installs the requirements, copies the code, and runs `python -m app.knowledge.ingest` so the official documents are indexed at build time (if the institute site is unreachable, the build continues with the seed notes). The container starts uvicorn on `$PORT`. Set `FRONTEND_ORIGIN`, `LLM_PROVIDER`, `GOOGLE_API_KEY` in the service's Environment. To make the retrieval evaluation reproducible, you can also run the ingest locally and commit `corpus.jsonl`.

**Vercel (frontend)**: root `frontend/`, build `npm run build`, output `dist`, env `VITE_API_BASE_URL`.

**Before a demo**: Render's free tier sleeps after about 15 minutes; the first request takes 30–60 s. Open `/health` a minute early, then send one assistant question so MCP discovery is cached.

## Sign in with Google (IITR emails)

This is the sign-in CampusIQ uses in production. Channel i only answers on IITR's network (campus Wi-Fi or the institute VPN), so neither Render nor Vercel can complete a Channel i login; see the next section.

1. The sign-in screen shows Google's own "Sign in with Google" button (Google Identity Services, popup mode).
2. Google hands the browser an ID token, which the frontend posts to `POST /api/auth/google`.
3. The backend checks the token with Google's public keys (signature, expiry, issuer, and that it was issued for `GOOGLE_OAUTH_CLIENT_ID`), requires a verified email at `iitr.ac.in` or a subdomain such as `me.iitr.ac.in` (`AUTH_ALLOWED_DOMAINS`), and returns a signed CampusIQ session token. Other addresses get a clear message on the sign-in screen.

Only the name, email and photo are kept, inside the signed session token. Nothing is stored on the server, and no Google client secret is needed.

**Setup**

1. In [Google Cloud Console](https://console.cloud.google.com/), create a project, then open **Google Auth Platform** (APIs & Services → OAuth consent screen). Set the app name to CampusIQ, the audience to **External**, and add your support email. The default `openid`, `email` and `profile` scopes are enough, and publishing to production needs no Google review for them.
2. Under **Clients**, create an OAuth client ID of type **Web application**. Under **Authorized JavaScript origins**, add `https://marsproject-roan.vercel.app` and `http://localhost:5173`. No redirect URI is needed. Copy the client ID.
3. On Render, set `GOOGLE_OAUTH_CLIENT_ID` to that client ID and `SESSION_SECRET` to a long random string. Remove `AUTH_LOGIN_URL` and `OPAC_RELAY_URL` while Channel i and the OPAC are unreachable. Nothing changes on Vercel.

Vercel preview URLs are not authorised origins, so Google sign-in only works on the production URL and on localhost.



CampusIQ uses Channel i (Omniport OAuth2) so only IIT Roorkee students can use it, and each student can see their own details (name, branch, degree, department, year, semester, enrolment number, webmail and bhawan) on the Academics page.

**Why part of it runs on Vercel.** IITR does not accept connections from Render's data centres (the token request times out), so the login round trip runs in two Vercel Functions in Mumbai (`frontend/api/auth/channeli/login.js` and `callback.js`; `frontend/vercel.json` pins them to `bom1`). They sign the session token with `SESSION_SECRET`, and the Render backend, which has the same secret, only checks it. The backend has the same routes (`backend/app/auth.py`) for hosts that can reach Channel i, such as a laptop on the campus network.

1. The sign-in button goes to `/api/auth/channeli/login` on the Vercel site, which redirects to `https://channeli.in/oauth/authorise/` with a signed `state` (and a matching nonce in a short-lived cookie, against login CSRF).
2. Channel i returns to `/api/auth/channeli/callback`. The function swaps the code for an access token with the client secret, reads the profile once, keeps only the fields above, revokes the Channel i token, and checks the person has an active `Student` role.
3. It redirects to the site with the signed session token in the URL fragment. The frontend stores it in `localStorage` and sends it to Render as `Authorization: Bearer`.

**No student database.** The session token is signed (HS256), not saved; the profile lives only inside it, and `GET /api/auth/me` returns it only to its owner. Channel i does not share grades, CGPA or attendance, so the app still cannot show those.

**Setup**

1. On Channel i (Developer → CampusIQ), add the redirect URI `https://marsproject-roan.vercel.app/api/auth/channeli/callback`.
2. On Vercel (Settings → Environment Variables, Production): `CHANNELI_CLIENT_ID`, `CHANNELI_CLIENT_SECRET`, `CHANNELI_REDIRECT_URI=https://marsproject-roan.vercel.app/api/auth/channeli/callback`, and `SESSION_SECRET` (a long random string: `python -c "import secrets; print(secrets.token_urlsafe(48))"`). Optional: `AUTH_ALLOWED_ROLES` (default `Student`, `*` for anyone), `SESSION_TTL_HOURS` (default 12). Redeploy.
3. On Render: the same `SESSION_SECRET`, `AUTH_LOGIN_URL=https://marsproject-roan.vercel.app/api/auth/channeli/login`, and `OPAC_RELAY_URL=https://marsproject-roan.vercel.app/api/opac/search` (live library search goes through Mumbai too). Render no longer needs the Channel i client ID or secret.

Until those are set, sign-in stays off and the app works as before. Tests: `cd frontend && npm run test:api` (functions) and `pytest` (backend).

## Data status and limits

- Live at request time: IITR academic notices, MGCL OPAC search (the OPAC refuses connections from Render, so production fetches the results page through the Vercel Function `frontend/api/opac/search.js` in Mumbai when `OPAC_RELAY_URL` is set; if that fails too, search falls back to labeled mock records).
- Official but static: the Autumn 2026-27 calendar dates and institute event dates; the ingested PDFs as of the last ingest.
- MOCK DATA, always labeled: menus, sample books and library counts, demo events, notices fallback.
- Not stored or shown: any individual student's record (CGPA, attendance, grades, courses).
- Student records, library accounts and reservations need authorized access from IMG and MGCL and are not connected (see `integration-inputs-template.md`).
