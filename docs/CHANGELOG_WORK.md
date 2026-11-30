# Work Changelog

## 2026-11-30 — Runs and leads in app.db, audit columns, auth fixes [db, api, agents, auth]

- Actor: Claude Code (deliver workflow), branch `feat/runs-db` from `cloud-test@b1284d7`
- Goal: one production-style SQLite DB that stores runs and leads; audit columns on every table; small auth fixes; Excel export built from the DB.
- Changed: `src/leadgen/db/{base.py,models/*,repositories/*,migrations/versions/0002_audit_columns.py,migrations/versions/0003_create_runs_and_leads_tables.py}`; `src/leadgen/auth/{service.py,dependencies.py,errors.py}`; `src/leadgen/agents/persistence.py` (new), `src/leadgen/agents/{shortlister,linkedin_finder}/cli.py`; `src/leadgen/api/{runner.py,state.py}`, `src/leadgen/api/routers/{shortlister,linkedin,hunter,exports}.py`; `src/leadgen/core/exporters/builder.py` (docstring); tests under `tests/unit/{db,auth,api,agents}` and `tests/integration/test_api_endpoints.py`, `tests/conftest.py`; docs.
- Implementation: see ADR-2026-11-30-1. Checkpoints were left alone at the user's request.
- Why: leads and Hunter emails were only in Excel files and memory; failed saves and run ownership were invisible.
- Verification: `.venv/bin/python -m pytest -q` — 849 passed, 2 failed (Windows-only event-loop tests that also fail on Linux at the base commit); `-m ruff check .` — passed; migration upgrade tested on a database holding 0001 data; export company rows proven equal to the old Excel round trip.
- Follow-up: see `TASKS.md` (Next).
- Commit: see `git log cloud-test..feat/runs-db`

## 2026-09-28 — Local session auth across API, WebSockets and dashboard [auth, security, frontend]

- Actor: Command Code
- Goal: Implement the approved plan in `docs/plans/AUTH_PLAN.md`: username/password accounts in a local SQLite database, session cookies for every endpoint, an admin who creates users, and a recovery-code path for forgotten passwords.
- Changed: new `src/leadgen/db/**` (models, repositories, programmatic Alembic runner, migration `0001`) and `src/leadgen/auth/**` (passwords, recovery codes, tokens, service, dependencies, CSRF, rate limits, schemas, CLI); new `src/leadgen/api/routers/{auth,admin}.py`; `api/app.py` (guarded routers, CORS from settings, `OriginCheckMiddleware`, `AuthError` handler, startup migration + session purge); `api/routers/ws.py` (handshake auth); `config.py`; `pyproject.toml`; `alembic.ini`; `.env.example`; frontend `src/lib/http.js`, `src/auth/**`, `src/pages/**`, `src/components/auth/**`, `App.jsx`, `Header.jsx`, `LogStream.jsx`, the four fetching components, `index.css`; tests `tests/unit/{db,auth,api}/**`, `tests/conftest.py`, `tests/integration/test_api_endpoints.py`.
- Implementation: the layered plan was followed in order — `db` (models → migration → repositories), then `auth` (`AuthService` holds every use-case and owns its transaction), then the API (router-level `dependencies=[Depends(require_user)]`, sync handlers so argon2 and SQLite never block the loop), then the frontend (`apiFetch` everywhere, `AuthContext` boot via `/auth/setup-status` + `/auth/me`, `RequireAuth`/`RequireAdmin`, one-time-credentials dialog). `git mv` could not be used for the App.jsx split (the body moved to `pages/DashboardPage.jsx` while `App.jsx` became the router). Two bugs found and fixed on the way: the recovery-code alphabet was 31 symbols (99 bits, not the specified 100) — replaced with Crockford base32; and the deleted `agent-run-visualizer (2).jsx` left `App.jsx` importing a file that no longer existed, so the frontend could not build at HEAD — restored from `f981452` and moved to `frontend/src/components/AgentRunVisualizer.jsx`.
- Why: the API was completely unauthenticated while it spends paid API credits and starts subprocesses; the plan's requirements (username login, first user = admin, recovery codes, HttpOnly cookie) were confirmed with the user beforehand.
- Verification: `.venv\Scripts\python.exe -m pytest -q` — passed (795 passed, 3 pre-existing warnings); `-m ruff check .` — passed; frontend `npm run lint` (0 errors), `npm test` (3 passed), `npm run build` — passed; API smoke on a scratch database: `/health` 200, `/shortlister/status` 401 → 200 after login, cross-origin POST 403, WebSocket without a cookie closed with 1008; **Selenium walk-through against the live dev servers** (17/17 checks): first run → `/setup` → recovery code dialog → dashboard → logout → case-insensitive login → admin page → create user (temporary password + code) → forced `/change-password` with a rotated code → non-admin bounced from `/admin/users` → recovery-code reset (messy lowercase input) → login with the new password → account page.
- Follow-up: production still serves the dashboard and API from two origins; the plan's open point about a single-origin reverse proxy with `COOKIE_SECURE=true` remains. The `TASKS.md` list of pre-existing defects is untouched.
- Commit: uncommitted

## 2026-09-26 — Add a 642-test hermetic unit/integration suite [testing]

- Actor: Command Code
- Goal: Cover every function and logic branch of the restructured package so behavior is pinned before further changes.
- Changed: `tests/conftest.py`; `tests/unit/core/**` (telemetry ×10, config, llm, memory, clients ×2, exporters ×3); `tests/unit/agents/shortlister/**` (9 files); `tests/unit/agents/linkedin_finder/**` (4 files); `tests/unit/api/**` (6 files); `tests/unit/scripts/test_find_email.py`; `tests/integration/test_api_endpoints.py`; `pyproject.toml` (pytest-asyncio, ruff, `[tool.pytest.ini_options]`, `[tool.ruff]`).
- Implementation: Five subagents each owned a disjoint slice and wrote tests against module-mirroring paths; the lead wrote the shared fixtures and the 23 CLI-entry-point tests (the only modules no subagent covered). Existing suites were `git mv`-ed into their new homes and extended. Every external client (httpx, requests, MCP, ChatOpenAI, yfinance, financedatabase, Selenium) is monkeypatched; file writes go to `tmp_path`.
- Why: The plan required `pytest` to pass, but 2 of 7 existing tests never executed (no `pytest-asyncio`) and required a live MCP server; nothing else was covered.
- Verification: `.venv\Scripts\python.exe -m pytest -q` — passed (642 passed, 3 warnings); also passed with `-W error::RuntimeWarning`; timing-sensitive files re-run 3× without flakiness; `.venv\Scripts\python.exe -m ruff check .` — passed.
- Follow-up: The suite surfaced ~12 pre-existing defects; they are recorded in `LEARNINGS.md` and listed in `TASKS.md`. Nothing in `src/` was changed (see ADR-2026-09-26-5).
- Commit: uncommitted

## 2026-09-26 — Restructure into `src/leadgen` with `var/` data separation (phases 0-3) [structure, packaging, api]

- Actor: Command Code
- Goal: Turn a three-root script layout into one readable, installable package with code and runtime data fully separated, without changing behavior.
- Changed: new `src/leadgen/{config.py,core/**,agents/**,api/**}`; `pyproject.toml`; deleted `env_config.py`, `backend/`, `Linkedin Finder Agent/`, `Shortlister Agent/`, `logging_utils/`, all four config modules and `requirements.txt`; `var/` migration; `.gitignore`.
- Implementation: `git mv` throughout (47 renames). Four config modules merged into `src/leadgen/config.py`; `logging_utils/` + both agents' `logging_/` merged into `core/telemetry/` (`config.py` → `adapter.py`); both `bright_data_client.py` copies merged into `core/clients/bright_data.py` (union of both tool helpers); `backend/main.py` (1251 lines) split into `api/{app,state,runner,parsers,schemas,visualizer_broker}.py` + 6 routers; the `sys.modules` stash/swap in the subgraph bridge replaced by a plain import; subprocess launches switched to `python -m leadgen.agents.*` with cwd = repo root; 255 committed runtime files untracked and moved into `var/`.
- Why: Remove every `sys.path`/`sys.modules` hack, deduplicate shared modules, keep artifacts out of the source tree, and make the API readable by domain.
- Verification: `.venv\Scripts\python.exe -m compileall -q src scripts tests` — passed; `-m ruff check .` — passed; `-m pytest -q` — passed (13 tests at that point); live `uvicorn leadgen.api.app:app` served `/health`, both `/status` endpoints, `/linkedin/files` (83 workbooks), `/export/list`, `/linkedin/decision-makers` (68 contacts parsed from migrated data), a workbook download and a freshly built `/export/consolidated` (sheets `Company Overview, _dm_data, Decision Makers`); route table asserted to be exactly the original 19 HTTP + 2 WS endpoints; both `--help` CLIs exit 0.
- Follow-up: `git add -A` + commit the whole tree (see `TASKS.md`); investigate the defects in `LEARNINGS.md`.
- Commit: uncommitted

## 2026-09-26 — Tooling, docs, CI, containers, legacy cleanup (phase 5) [tooling, docs]

- Actor: Command Code
- Goal: Make the repo runnable, lintable and testable by a fresh checkout / CI, and document the new layout.
- Changed: `Makefile`, `deploy/Dockerfile`, `docker-compose.yml`, `.github/workflows/ci.yml`, `start_backend.bat`, `.env.example`, `README.md`, `.gitignore`, `scripts/{find_email.py,print_brightdata_tools.py,pivot_export.py}`, `docs/architecture/`.
- Implementation: Make targets `install/dev-api/dev-web/test/lint/format`; CI runs `ruff check .` + `pytest -q`; the API image installs the package and includes Chromium for Selenium; compose mounts `./var` so artifacts survive restarts; `start_backend.bat` now runs `uvicorn leadgen.api.app:app` from the repo root; README rewritten with the new tree, env-var → consumer map and the real endpoint list; the scratch `TestExport.py` became `scripts/pivot_export.py` with `--input/--output/--sheet` args instead of hardcoded foreign paths; the three solution-flow HTMLs were `git mv`-ed into `docs/architecture/` (the `OLD` one deleted).
- Why: The old launchers/README described directories and commands that no longer existed, and CI had to enforce the new lint/test setup.
- Verification: `.venv\Scripts\python.exe -m ruff check .` — passed; `-m pytest -q` — passed; `scripts/find_email.py --help` and `scripts/pivot_export.py --help` — exit 0; the Docker image itself was not built (not run).
- Follow-up: The compose/frontend path was not smoke-tested (`frontend/node_modules` is not installed locally); `docker compose up --build` remains unverified.
- Commit: uncommitted
