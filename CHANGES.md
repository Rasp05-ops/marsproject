# Changes: applied-AI upgrade (December 2026)

## Checker agent and assistant fixes
- **Checker agent** (off unless `CHECKER_ENABLED=true`): a second agent checks answers about rules and official dates against the documents, can search them itself, and sends problems back to the assistant for one revision. The reply's trace line shows the outcome.
- **Measuring it**: `python -m evals.run_answer_eval --compare-checker` answers each question without and with the checker. 16 new answer questions and a 20-question multi-part routing set.
- Fixed: the assistant was never told today's date.
- Fixed: two calls to the same tool in one question (breakfast and dinner) kept only the last result.
- Fixed: lookups requested together ran one after another; they now run at the same time.

## Sign in with Google (IITR emails)
- Channel i turned out to be reachable only from IITR's network (campus Wi-Fi or VPN), so production sign-in uses Google instead: Google's button on the sign-in screen, and `POST /api/auth/google`, which verifies the ID token and admits only verified `iitr.ac.in` addresses (subdomains included). Set `GOOGLE_OAUTH_CLIENT_ID` and `SESSION_SECRET` on Render. The Channel i code stays for when IMG offers a way in.
- Clear **Sign out** button: a labelled pill next to your name in the top bar (it was an unlabelled icon), plus a Sign out button on your account card under Academics. Signing out clears the session and returns to the sign-in screen. On phones the refresh icon and brand name are hidden so the button fits.

## Sign in with Channel i
- Students sign in with Channel i (Omniport OAuth2). When `CHANNELI_CLIENT_ID` and `CHANNELI_CLIENT_SECRET` are set, every API route except health and the sign-in flow needs a session; only active `Student` roles get in (`AUTH_ALLOWED_ROLES`).
- Each student sees their own Channel i details on the Academics page and their name in the top bar. Nothing is stored server-side: the profile lives in a signed, expiring session token, and the Channel i access token is revoked right after the profile is read.
- New sign-in screen in the existing peach-card and gradient style; sign-out button in the top bar. Tests in `backend/tests/test_auth.py`.
- Render cannot reach channeli.in (connection timeout), so the login round trip moved to Vercel Functions pinned to Mumbai (`frontend/api/auth/channeli`). They sign the session with the shared `SESSION_SECRET`; Render only verifies it. Channel i failures now show a message on the sign-in screen instead of a 500.
- Live MGCL library search works in production again: the backend fetches OPAC result pages through a Vercel Function in Mumbai (`OPAC_RELAY_URL`), signing each request with `SESSION_SECRET`, and still parses them itself.

## New capabilities
- **Retrieval over official documents**: a sixth MCP server, `handbook`, with BM25 search over 16 official IITR documents (calendars and Senate notifications) and bundled seed notes. Answers cite the document title, page and URL. `python -m app.knowledge.ingest` builds the corpus with pypdf.
- **Conversation memory**: the frontend sends the last 8 turns; the LLM receives them, and the keyword fallback uses the previous user turn for short follow-ups.
- **Tracing and metrics**: every response carries a trace (latency, LLM rounds, tokens, per-tool timings, invented tool names, LLM error). `GET /api/metrics` gives p50/p95 latency, token use, routing mix and error rates; the UI shows the trace under each reply and the metrics in settings.
- **Evaluations**: a held-out routing set (30 questions) alongside the development set, with Wilson intervals and a McNemar test; a retrieval eval (recall@k, MRR, query-expansion ablation); an end-to-end answer eval with an LLM judge for faithfulness plus MOCK DATA and citation checks.
- **Offline tests**: a pytest suite (53 test cases), including the assistant orchestration with a scripted fake LLM.

## Design fixes
- `academics.summary` returned official calendar dates together with mock student data, so the answer eval could not check MOCK DATA labeling. Split into `academics.calendar` (official) and `academics.summary` (mock record).
- The cafeteria domain class no longer imports FastAPI; it raises `UnknownMealError`, which the web layer maps to 404.
- Pure logic (keyword router, answers, tracing, schemas, OPAC parser) moved to `app/core/`, free of framework imports.
- Network-bound MCP tools (library, notices) are async and run their blocking HTTP calls in a worker thread.

## Fixes
- The keyword router sends rule and policy questions to the documents, not to the mock student record, and library-service questions (timings, membership) to the documents, not to catalogue search.
- The microservice retry helper retries only network errors and 5xx responses, and passes 4xx responses through (a 404 used to become a 500).
- The request model forbids unknown fields, so clients cannot send API keys; the provider must be `google` or `openai`.
- LLM errors are reported per request; the global `_last_error` is gone.
- Frontend: the catalogue results are no longer re-filtered on the exact phrase; Enter cannot send while a reply is pending; the greeting follows the time of day; canned replies no longer flip the LLM status badge.
- Docker: dependencies install before the code is copied (layer caching), the container runs as non-root, `.dockerignore` keeps `.env` out of images, Compose passes `backend/.env` at run time, and every service has a healthcheck.

## Measured (keyword router, offline)
- Development set: 94.5% exact tool-set accuracy (95% CI 85–98%).
- Held-out set: 56.7% (95% CI 39–73%). The gap is overfitting to the development set and is the reason for LLM routing. Run `python -m evals.run_routing_eval` with an API key to add the LLM numbers.
