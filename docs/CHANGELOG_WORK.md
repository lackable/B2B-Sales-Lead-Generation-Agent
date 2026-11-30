# Work Changelog

## 2026-11-30 — Runs and leads in app.db, audit columns, auth fixes [db, api, agents, auth]

- Actor: Claude Code (deliver workflow), branch `feat/runs-db` from `cloud-test@b1284d7`
- Goal: one production-style SQLite DB that stores runs and leads; audit columns on every table; small auth fixes; Excel export built from the DB.
- Changed: `src/leadgen/db/{base.py,models/*,repositories/*,migrations/versions/0002_audit_columns.py,migrations/versions/0003_create_runs_and_leads_tables.py}`; `src/leadgen/auth/{service.py,dependencies.py,errors.py}`; `src/leadgen/agents/persistence.py` (new), `src/leadgen/agents/{shortlister,linkedin_finder}/cli.py`; `src/leadgen/api/{runner.py,state.py}`, `src/leadgen/api/routers/{shortlister,linkedin,hunter,exports}.py`; `src/leadgen/core/exporters/builder.py` (docstring); tests under `tests/unit/{db,auth,api,agents}` and `tests/integration/test_api_endpoints.py`, `tests/conftest.py`; docs.
- Implementation: see ADR-2026-11-30-2. Checkpoints were left alone at the user's request.
- Why: leads and Hunter emails were only in Excel files and memory; failed saves and run ownership were invisible.
- Verification: `.venv/bin/python -m pytest -q` — 849 passed, 2 failed (Windows-only event-loop tests that also fail on Linux at the base commit); `-m ruff check .` — passed; migration upgrade tested on a database holding 0001 data; export company rows proven equal to the old Excel round trip.
- Follow-up: see `TASKS.md` (Next).
- Commit: see `git log cloud-test..feat/runs-db`
## 2026-11-30 — Review-fix batch: agents, API, telemetry, exporters, scripts, frontend tests, CI [agents, api, frontend, ci, testing]

- Actor: Claude Code
- Goal: act on two code reviews (agents; API/telemetry/exporters/scripts), close their test gaps, add a frontend test suite, and make CI green on Linux.
- Changed: agents (`agents/*/cli.py`, `configuration.py`, `graph.py`, `state.py`, `shortlister/{prompts,verifier}.py`, `core/llm.py`, `core/telemetry/callbacks.py`) — CLIs exit 1 on failure/empty input, `session_id` kept through the LinkedIn Finder graph, India-only market, dead supervisor subgraph and unreachable retry sleeps removed, deprecations fixed; API (`api/{runner,parsers,state,app}.py`, `routers/{exports,hunter,linkedin,shortlister,ws}.py`) — `/reset` 409 during a run, `/ws/logs` removed, India-only location, Hunter errors → 502 and `unchecked_companies`, `.xlsx`-only downloads, report adopted only if written this run; telemetry/exporters (`core/telemetry/{adapter,handlers,redact,__init__}.py`, `ws_broadcaster.py` deleted, `core/exporters/builder.py` dead pivot code removed, `core/clients/bright_data.py`, `config.py`) — no rotation, token counts visible, `scrub_secrets`; scripts/tooling (`scripts/pivot_export.py`, `scripts/print_brightdata_tools.py`, `Makefile`, `pyproject.toml`); frontend (`LinkedInPanel.jsx`, `LogStream.jsx`, `DashboardPage.jsx`, `ExcelExportButton.jsx`, `vite.config.js`, `package.json`, new `*.test.*` files, `src/test/`); CI (`.github/workflows/ci.yml` frontend job); tests under `tests/unit/**`.
- Implementation: three parallel lanes (agents; API/telemetry/exporters/scripts; frontend) plus a lead who fixed the CI win32 tests, added `scrub_secrets`, merged PR #3 (`88680b6`) and ran the final offline verification. Decisions taken with the user are in ADR-2026-11-30-1.
- Why: the reviews found a crashed run reported as done (exit 0), mixed-up output files (`*_default_session`), Hunter 401s logging the user out, unknown email counts treated as "no emails", and a frontend that had no tests; CI was red on Linux.
- Verification: offline full suite (`unshare -n`, empty `TIKTOKEN_CACHE_DIR`) — 928 passed, 1 failed (`test_db_repositories.py::test_create_assigns_an_id_and_defaults`, pre-existing, left to the auth/db session); baseline before the batch was 792 passed, 3 failed; `ruff check .` — clean; frontend `npm test` — 22 files / 312 tests passed; `npx oxlint` — 3 pre-existing warnings; `npm run build` — OK.
- Follow-up: auth/db review findings A1–A18 and the db timestamp CI failure are handed to the auth/db session; `npm audit` reports 3 high-severity advisories in existing vite 8.2.0 / nanoid / source-map-js (untouched).
- Commit: `220d306`, `4be5570`, `f6a453e`, `4e1246e`, `19e9293`, `9420656`, merge `88680b6`

## 2026-11-30 — Fix domain + location parsing bugs; build the frontend in CI [api, bug, ci]

- Actor: Claude Code
- Goal: fix the two parsing bugs found during feature planning and make CI build the frontend.
- Changed: `src/leadgen/api/parsers.py` (`extract_domain_from_url` uses `removeprefix("www.")`; `extract_location_from_query` matches "us"/"usa"/"uk" as whole words), `tests/unit/api/test_api_parsers.py` (regression cases), `.github/workflows/ci.yml` (new `frontend` job: `npm ci` + `npm run build` on Node 22).
- Why: `lstrip("www.")` sent wrong domains to Hunter (`www.wipro.com` → `ipro.com`) and would corrupt a domain dedup key; "industrial companies in Germany" resolved to United States.
- Verification: `pytest -q` on Linux — 802 passed, 3 failed (pre-existing Linux-only failures, see `LEARNINGS.md`); `ruff check .` — passed; `npm ci && npm run build` — passed locally.
- Commit: see branch `claude/fix-domain-location-ci`

## 2026-09-28 — Local session auth across API, WebSockets and dashboard [auth, security, frontend]

- Actor: Command Code
- Goal: Implement the approved plan in `docs/plans/AUTH_PLAN.md`: username/password accounts in a local SQLite database, session cookies for every endpoint, an admin who creates users, and a recovery-code path for forgotten passwords.
- Changed: new `src/leadgen/db/**` (models, repositories, programmatic Alembic runner, migration `0001`) and `src/leadgen/auth/**` (passwords, recovery codes, tokens, service, dependencies, CSRF, rate limits, schemas, CLI); new `src/leadgen/api/routers/{auth,admin}.py`; `api/app.py` (guarded routers, CORS from settings, `OriginCheckMiddleware`, `AuthError` handler, startup migration + session purge); `api/routers/ws.py` (handshake auth); `config.py`; `pyproject.toml`; `alembic.ini`; `.env.example`; frontend `src/lib/http.js`, `src/auth/**`, `src/pages/**`, `src/components/auth/**`, `App.jsx`, `Header.jsx`, `LogStream.jsx`, the four fetching components, `index.css`; tests `tests/unit/{db,auth,api}/**`, `tests/conftest.py`, `tests/integration/test_api_endpoints.py`.
- Implementation: the layered plan was followed in order — `db` (models → migration → repositories), then `auth` (`AuthService` holds every use-case and owns its transaction), then the API (router-level `dependencies=[Depends(require_user)]`, sync handlers so argon2 and SQLite never block the loop), then the frontend (`apiFetch` everywhere, `AuthContext` boot via `/auth/setup-status` + `/auth/me`, `RequireAuth`/`RequireAdmin`, one-time-credentials dialog). `git mv` could not be used for the App.jsx split (the body moved to `pages/DashboardPage.jsx` while `App.jsx` became the router). Two bugs found and fixed on the way: the recovery-code alphabet was 31 symbols (99 bits, not the specified 100) — replaced with Crockford base32; and the deleted `agent-run-visualizer (2).jsx` left `App.jsx` importing a file that no longer existed, so the frontend could not build at HEAD — restored from `f981452` and moved to `frontend/src/components/AgentRunVisualizer.jsx`.
- Why: the API was completely unauthenticated while it spends paid API credits and starts subprocesses; the plan's requirements (username login, first user = admin, recovery codes, HttpOnly cookie) were confirmed with the user beforehand.
- Verification: `.venv\Scripts\python.exe -m pytest -q` — passed (795 passed, 3 pre-existing warnings); `-m ruff check .` — passed; frontend `npm run lint` (0 errors), `npm test` (3 passed), `npm run build` — passed; API smoke on a scratch database: `/health` 200, `/shortlister/status` 401 → 200 after login, cross-origin POST 403, WebSocket without a cookie closed with 1008; **Selenium walk-through against the live dev servers** (17/17 checks): first run → `/setup` → recovery code dialog → dashboard → logout → case-insensitive login → admin page → create user (temporary password + code) → forced `/change-password` with a rotated code → non-admin bounced from `/admin/users` → recovery-code reset (messy lowercase input) → login with the new password → account page.
- Follow-up: production still serves the dashboard and API from two origins; the plan's open point about a single-origin reverse proxy with `COOKIE_SECURE=true` remains. The `TASKS.md` list of pre-existing defects is untouched.
- Commit: `08cdda7` + `b1284d7`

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
