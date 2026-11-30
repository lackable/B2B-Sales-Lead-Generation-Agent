# Project Context

Last verified: 88680b6 (2026-11-30)

## Purpose
B2B sales lead generation suite. Two autonomous LangGraph agents (Shortlister: screen companies and shortlist them; LinkedIn Finder: discover decision makers and their LinkedIn profiles) run behind a FastAPI orchestrator with a real-time React dashboard. Output is Excel workbooks of verified companies plus contacts enriched with Hunter.io emails. Multi-user access is gated by a local session-auth system (SQLite + argon2id + HttpOnly cookie).

## Repository Map
- `AGENTS.md` — tells agents that project memory lives in `docs/`
- `pyproject.toml`, `alembic.ini`, `Makefile`, `docker-compose.yml`, `deploy/Dockerfile`, `.github/workflows/ci.yml` — packaging, migrations, tasks, containers, CI
- `src/leadgen/config.py` — the only module that reads env / calls `load_dotenv`
- `src/leadgen/db/` — persistence only: `base.py` (DeclarativeBase, naming convention, `utcnow`, `AuditMixin`, `set_actor` + the `before_flush` hook that fills `updated_by`), `engine.py` (engine cache + SQLite PRAGMAs: WAL, busy timeout, FKs), `session.py` (`get_db`, `session_scope`), `models/{user,auth_session,auth_event,run,company,contact,run_result}.py`, `repositories/{users,sessions,events,runs,leads}.py` (`leads`: domain + LinkedIn URL normalisers, upserts, Hunter email save, export query), `migrate.py` (programmatic Alembic), `migrations/` (`versions/0001` auth tables, `0002` audit columns, `0003` runs and leads)
- `src/leadgen/auth/` — auth domain, no FastAPI routing and no SQL: `passwords.py` (argon2id + policy), `recovery.py` (Crockford base32 codes), `tokens.py`, `service.py` (`AuthService`: setup, login, lockout, sessions, password change/reset, admin ops), `dependencies.py` (`require_user`, `require_admin`, `authenticate_websocket`), `csrf.py` (`OriginCheckMiddleware`), `rate_limit.py`, `schemas.py`, `errors.py`, `cli.py` + `__main__.py`
- `src/leadgen/core/` — `llm.py` (ChatOpenAI factory + rate-limit rotation), `memory.py` (SQLite checkpointer), `clients/{bright_data,hunter}.py`, `exporters/{contacts,report,builder}.py`, `telemetry/` (adapter, handlers, callbacks, log_store, registry, lifecycle, context, redact (`redact` + `scrub_secrets`), snapshots)
- `src/leadgen/agents/persistence.py` — `save_run_results`: an agent's DB write under `PIPELINE_RUN_ID`, exit code 3 on failure
- `src/leadgen/agents/shortlister/` — `graph.py` (6 nodes), `verifier.py` (researcher subgraph only), `state.py`, `prompts.py`, `ticker.py`, `scraping.py`, `cli.py`, `subgraphs/linkedin_finder.py`
- `src/leadgen/agents/linkedin_finder/` — `graph.py` (4 nodes), `state.py`, `prompts.py`, `schemas.py`, `cli.py`
- `src/leadgen/api/` — `app.py` (`create_app`: CORS + CSRF + routers + startup migration), `runner.py`, `parsers.py`, `state.py`, `schemas.py`, `visualizer_broker.py`, `routers/{auth,admin,shortlister,linkedin,hunter,exports,ws,health}.py`
- `frontend/` — Vite + React 19 dashboard: `src/App.jsx` (router), `src/auth/` (`AuthContext`, `RequireAuth`, `RequireAdmin`, `authApi`), `src/lib/http.js` (`apiFetch`/`apiJson`), `src/pages/` (`LoginPage`, `SetupPage`, `ResetPasswordPage`, `ChangePasswordPage`, `AccountPage`, `DashboardPage`, `admin/UsersPage`), `src/components/` (pipeline panels + `AgentRunVisualizer.jsx` + `auth/`)
- `scripts/` — `find_email.py` (Hunter CLI), `print_brightdata_tools.py` (lists Bright Data MCP tools via the configured URL), `pivot_export.py` (flat decision-maker sheet from a `report_consolidated_*.xlsx`, current grouped layout, no pandas)
- `tests/conftest.py`, `tests/unit/{core,agents,api,auth,db,scripts}/`, `tests/integration/`; frontend tests live beside the code as `frontend/src/**/*.test.{js,jsx}` (+ `frontend/src/test/{setup,fakes}.js`)
- `docs/architecture/*.html` — solution-flow diagrams
- `var/` — GITIGNORED runtime artifacts: `runs/{shortlister,linkedin}/`, `runs/shortlister/reports/`, `exports/`, `logs/` (`LOG_DIR`, where agents write `run_<id>.jsonl` and the visualizer reads), `data/` (`app.db` — users, auth, runs and leads — plus the shortlister's LangGraph checkpoint DB `shortlister.db`)

## Architecture
Request flow: React dashboard → FastAPI (REST + SSE + the `/ws/visualizer` WebSocket) → each agent is launched as a **subprocess** `python -m leadgen.agents.<agent>` from the repo root (env `PIPELINE_RUN_ID` injected).

- **Auth**: every route except `/health` and `/auth/*` depends on `require_user` (router-level `dependencies=[Depends(...)]` in `app.py`); `/admin/*` additionally requires the admin role. The session cookie is resolved by `AuthService.authenticate` (sha256 lookup → expiry → idle timeout → active user), which touches `last_seen_at` at most once a minute. WebSockets check Origin + cookie and close with **1008**; SSE works through the cookie because `EventSource` is created with `withCredentials: true`. `AuthError` subclasses are mapped to HTTP by a single exception handler. The API runs `alembic upgrade head` on startup (`DB_AUTO_MIGRATE`) and purges stale sessions.
- Agents write results straight into `var/runs/<agent>/` (served by the API) and emit JSONL telemetry to `var/logs/run_<id>.jsonl`, which `api/visualizer_broker.py` tails to `/ws/visualizer`; stdout is teed to the browser over SSE (`/<agent>/stream`); there is no `/ws/logs` any more. The telemetry JSONL file is never rotated (the broker tails it by byte offset), and API keys are scrubbed (`scrub_secrets`) from subprocess output, telemetry and error text.
- **India only:** the Shortlister market is forced to `india` and the API location is always `India` (no location extraction). `POST /reset` returns 409 while a run is active; agent CLIs exit 1 on failure or empty input.
- Shortlister node chain: `query_formulator` (LLM → ScreenerQuery) → `screener_fetch` (TradingView) → `yfinance_enricher` → `cleaner` (drop has no website, top N) → `linkedin_verifier` (per company in parallel: Selenium homepage extraction + LLM researcher subgraph, alongside the LinkedIn Finder graph invoked **in-process** via `subgraphs/linkedin_finder.py`) → `excel_exporter_node` (`core/exporters/report.py::save_all`).
- LinkedIn Finder chain: `llm_query_generator` (SerpAPI query) → `serp_search` → `research_loop` (Bright Data MCP; limits `MAX_DECISION_MAKERS=5`, `MAX_SCRAPE_CALLS=10`) → `output_node` (contacts xlsx + `agent_state_*.json`).
- Runs and leads (ADR-2026-11-30-2): `POST /shortlister/run` creates a `runs` row for the signed-in user; the shortlister CLI saves `companies`, `run_results` and `contacts` right after its graph finishes; each LinkedIn Finder subprocess (started by `POST /linkedin/run` for the run on screen) saves its company and contacts; the API writes the run's status/error at the end. Agent writes are attributed to the run's owner; a failed write exits with code 3 and fails the run. Hunter routes save emails + verification status on contacts.
- `GET /export/consolidated` builds the 2-sheet workbook (Company Overview / Decision Makers) from the DB for the run on screen (`shortlister_state.run_id`; contacts found in the last 60 days) via `core/exporters/builder.py`.

## Runtime / Tooling
- Python 3.12.10 in `.venv` (`requires-python >=3.10`); dependencies in `pyproject.toml`; install with `pip install -e ".[dev]"` (or `make install`, which creates `.venv` first).
- API: `uvicorn leadgen.api.app:app --host 0.0.0.0 --port 8000 --reload` from the repo root (or `start_backend.bat`).
- Frontend: `cd frontend && npm install && npm run dev` → http://localhost:5173 (or `start_frontend.bat`). Vite reads `VITE_*` from the root `.env` (`envDir: '..'`).
- Agents directly: `python -m leadgen.agents.shortlister "<query>"`; `python -m leadgen.agents.linkedin_finder --company_name "X" --company_website URL --location India`.
- Auth CLI (migrates first, no server needed): `python -m leadgen.auth create-admin <username>` | `reset-password <username>` | `list-users` | `disable-user <username>`.
- Containers: `docker compose up --build` (api + web; `var/` mounted into the api container).
- Make targets: `install`, `dev-api`, `dev-web`, `test`, `lint`, `format`.

## Important Integrations
- OpenAI-compatible LLM — both agents, telemetry cost summary — `OPENAI_BASE_URL` / `OPENAI_API_KEY` / `OPENAI_MODEL` / `OPENAI_MODELS`
- Bright Data MCP (`sse` transport via `bright_data_connection()`; the API key is appended as `token=` to the URL) — scraping/search tool provider — `BRIGHT_DATA_MCP_URL` / `BRIGHT_DATA_API_KEY`
- SerpAPI — LinkedIn Finder query step — `SERPAPI_API_KEY`
- Hunter.io — email finder + domain email-count — `HUNTER_API_KEY`
- TradingView screener, yfinance, financedatabase — company screening/enrichment (no credentials)
- Selenium + Chrome/ChromeDriver — deterministic company LinkedIn URL extraction (requires Chrome installed)

## Conventions
- Everything is imported as `leadgen.*`; there are **no `sys.path` hacks** — the editable install is what makes imports work.
- Only `src/leadgen/config.py` touches env/`.env`; other modules import `from leadgen import config`.
- Runtime data is never written into the source tree — always under `var/` (override with `LEADGEN_VAR_DIR`).
- Structured telemetry goes through `leadgen.core.telemetry` (`logger.event(...)` / `emit_event(...)`); `print`/`log_print` are for human-readable agent output.
- Agent entry points are `cli.py` + `__main__.py` per agent package.
- Layering: `auth` imports `db`, `db` never imports `auth`; HTTP routes live in `api/routers/`, domain logic does not.
- Schema changes go through Alembic: edit the models, then `python -m alembic revision --autogenerate -m "..."` and review the generated revision.
- FastAPI handlers are **sync** (`def`) when they touch the database or argon2, so the work runs in the threadpool instead of blocking the event loop.
- Every frontend API call goes through `frontend/src/lib/http.js` (`apiFetch`/`apiJson`) — it sets `credentials: 'include'` and routes 401s back to `/login`. Never call `fetch()` directly.
- Tests: pytest with `pytest-asyncio` in strict mode (mark every async test), hermetic (no network; use the `isolated_var` / `auth_db` / `db_session` / `api_state_reset` / `authed_client` fixtures in `tests/conftest.py`), and test file basenames must be unique across the suite.
- Lint: ruff, `line-length = 120`, `select = ["E4", "E7", "E9", "F"]`, excluding `var/`, `docs/`, `frontend/`.
- Use `git mv` when moving files so history follows.

## Constraints
- The HTTP/WS endpoint paths and response shapes are a contract with `frontend/` — see `tests/unit/api/test_api_routes.py` and `tests/integration/test_api_endpoints.py`. There are 31 HTTP operation pairs plus 1 WebSocket (`/ws/visualizer`).
- **Auth is a contract change:** every endpoint except `/health` and `/auth/*` returns `401 {"detail": "Authentication required."}` without a session cookie. `tests/unit/api/test_auth_routes.py` walks the whole OpenAPI surface and fails if a new route forgets the dependency.
- The restructure was explicitly **behavior-preserving**: known bugs were documented in `LEARNINGS.md` and deliberately not fixed. Do not "fix" them silently — update the pinning test and record it.
- One `.env` at the repo root only (frontend included).
- API and agents must share one interpreter: subprocesses are launched with `sys.executable`, so the editable install must be present in that venv.
- `PIPELINE_RUN_ID` is runtime-injected by the API — never set it in `.env`. The LinkedIn Finder uses it only to save results; its own session id (log + state files) stays separate.
- Back up `var/data/app.db` before upgrading: the API runs Alembic migrations on startup. Alembic's SQLite batch mode rebuilds tables; it is safe because `migrations/env.py` uses its own engine without `PRAGMA foreign_keys=ON` (with FKs on, rebuilding `users` would cascade-delete `auth_sessions`).
- The dev pair (`localhost:5173` → `localhost:8000`) is same-site, so `SameSite=Lax` cookies work without TLS; `CORS_ALLOWED_ORIGINS` must list the dashboard origin for CSRF-protected writes.

## Verification Commands
- Tests: `.venv\Scripts\python.exe -m pytest -q` (928 passed + 1 known failure, `tests/unit/db/test_db_repositories.py::test_create_assigns_an_id_and_defaults`; run offline with an empty `TIKTOKEN_CACHE_DIR` under `unshare -n` to prove hermeticity)
- Lint: `.venv\Scripts\python.exe -m ruff check .`
- Import sanity: `.venv\Scripts\python.exe -m compileall -q src scripts tests`
- Frontend: `cd frontend && npm run lint && npm test && npm run build` (`npm test` = `vitest run`: 22 files / 312 tests; oxlint reports 3 pre-existing warnings). CI runs the same in its `frontend` job
- API smoke: start uvicorn, then GET `/health` (200) and `/shortlister/status` (401 without a session, 200 with one)
- CLI smoke: `python -m leadgen.agents.shortlister --help`, `python -m leadgen.agents.linkedin_finder --help`, `python -m leadgen.auth list-users` (all exit 0)

## Authoritative References
- `AGENTS.md` — entry point for agents; points at `docs/` memory
- `README.md` — user-facing overview, env-var → consumer map, API reference, run commands
- `docs/plans/AUTH_PLAN.md` — the approved auth design this implementation follows
- `docs/architecture/*.html` — solution-flow diagrams (3 files; `shortlister_solution_flow_legacy.html` is the older agent-level one)
- `tests/` — executable specification of behavior
- `docs/LEARNINGS.md` — pre-existing bugs and quirks found while writing the tests
