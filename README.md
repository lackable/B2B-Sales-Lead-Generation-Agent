# 🚀 B2B Sales Lead Generation Bot Suite

An enterprise-grade, multi-agent AI system for automated B2B sales lead discovery, LinkedIn profile mining, contact enrichment, deep qualification scoring, and verified email retrieval.

![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.100%2B-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=white)
![Vite](https://img.shields.io/badge/Vite-8.0-646CFF?logo=vite&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph-orange)
![OpenAI Compatible](https://img.shields.io/badge/OpenAI--Compatible-Endpoint-412991?logo=openai&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

---

## 📌 Overview

The **B2B Sales Lead Generation Bot Suite** combines two autonomous **LangGraph AI Agents**, a high-performance **FastAPI orchestrator backend**, and a real-time **Vite/React telemetry dashboard**. It transforms raw ICP (Ideal Customer Profile) requirements into verified, high-converting B2B lead lists complete with verified corporate email addresses and LinkedIn profiles.

```
                  ┌─────────────────────────────────────────────────────────┐
                  │                 Vite / React Dashboard                  │
                  │        (Real-time State Graph & Log Telemetry)          │
                  └────────────────────────────┬────────────────────────────┘
                                               │ (REST / WebSockets / SSE)
                                               ▼
                  ┌─────────────────────────────────────────────────────────┐
                  │                    FastAPI Backend                      │
                  │      (runs each agent as `python -m leadgen.…`)         │
                  └──────────────┬───────────────────────────┬──────────────┘
                                 │                           │
                                 ▼                           ▼
       ┌───────────────────────────────────┐   ┌───────────────────────────────────┐
       │       LinkedIn Finder Agent       │   │         Shortlister Agent         │
       │  (LangGraph + Bright Data MCP +   │   │     (LangGraph + Selenium +       │
       │             SerpAPI)              │   │     Financial Screeners)          │
       └─────────────────┬─────────────────┘   └─────────────────┬─────────────────┘
                         │                                       │
                         └───────────────────┬───────────────────┘
                                             │
                                             ▼
       ┌───────────────────────────────────────────────────────────────────────────┐
       │                   Hunter.io Email Verification & Output                   │
       │            (Excel workbooks, consolidated exports, JSON snapshots)        │
       └───────────────────────────────────────────────────────────────────────────┘
```

---

## ✨ Key Features

### 🔍 1. LinkedIn Finder Agent (`leadgen.agents.linkedin_finder`)
- Built with **LangGraph StateGraph** architecture for resilient, stateful execution.
- Integrates any **OpenAI-compatible endpoint** (`OPENAI_BASE_URL` / `OPENAI_MODEL`) for intelligent query expansion and contact evaluation.
- Leverages **Bright Data MCP** (`sse` transport; the API key is appended as `token=` to `BRIGHT_DATA_MCP_URL`) and **SerpAPI** for stealthy LinkedIn profile discovery and data extraction.
- Saves the company and its decision makers to `var/data/app.db` under the run that started it.
- Run from its CLI it keeps graph state in memory (`MemorySaver`), so nothing is checkpointed to disk; `var/data/linkedin.db` is used only when the graph is built with its default checkpointer.

### 🎯 2. Shortlister Agent (`leadgen.agents.shortlister`)
- Evaluates candidate companies and leads against strict quantitative qualification criteria. **India only**: queries are for Indian NSE/BSE-listed companies (the market is forced to `india` and the location is always `India`).
- Integrates **Selenium WebDriver** for headless page inspection and data harvesting.
- Leverages financial screeners (`tradingview-screener`, `financedatabase`, `yfinance`) for market and revenue qualification.
- Runs the LinkedIn Finder agent as a native in-process subgraph — no module swapping, just an import.
- Performs automatic scoring and shortlists top prospects.

### 📧 3. Hunter.io Email Finder (`leadgen.core.clients.hunter` + `scripts/find_email.py`)
- Resolves verified business email addresses using target LinkedIn profile URLs or handles (`/in/alexisohanian`).
- Provides confidence scoring, verification status, candidate position, company details, and source citations.
- Callable via standalone CLI or programmatically via FastAPI endpoints.

### ⚡ 4. FastAPI Orchestrator Backend (`leadgen.api`)
- Runs agent pipelines in asynchronous subprocesses without blocking the event loop.
- **Teed Logging**: streams agent stdout to the UI over SSE and agent telemetry over the `/ws/visualizer` WebSocket.
- Consolidated export builder turns raw agent output into formatted **Excel (`.xlsx`)** workbooks (Company Overview + Decision Makers).

### 🖥️ 5. React Real-Time Dashboard (`frontend/`)
- Interactive UI featuring `agent-run-visualizer`: a visual representation of agent workflow nodes and state transitions.
- Live stream console with color-coded log levels (INFO, WARN, ERROR, EVENT).
- Filterable lead table with one-click export downloads.

### 🔐 6. Local Authentication (`leadgen.auth` + `leadgen.db`)
- Username/password accounts in local **SQLite** (`var/data/app.db`), migrated by Alembic on startup — no external identity provider, no cloud dependency. The same database stores runs, companies, contacts (with Hunter emails) and per-run results; back it up before upgrading.
- **The first account you create becomes the administrator**; afterwards only admins create users, who receive a temporary password they must change at first sign-in.
- Sessions are opaque tokens in an **HttpOnly, SameSite=Lax cookie**; only their sha256 is stored. Passwords are **argon2id**. Every API, SSE and WebSocket endpoint except `/health` and `/auth/*` requires a session.
- A **recovery code** (100 bits, shown once) is issued at account creation and rotated whenever it is used, so a forgotten password can always be reset.
- Failed logins are counted per account (lockout) and per client address (rate limit); every attempt is written to an `auth_events` audit log.

---

## 📁 Repository Structure

```
B2B-Sales-Lead-Generation-Agent/
├── pyproject.toml                       # deps + ruff + pytest config (pip install -e .)
├── alembic.ini                          # Alembic config for the auth database
├── Makefile                             # install / dev-api / dev-web / test / lint
├── docker-compose.yml                   # api + frontend
├── deploy/Dockerfile                    # API image (includes Chromium for Selenium)
├── .env.example                         # root environment template (all components)
├── start_backend.bat / start_frontend.bat
│
├── src/leadgen/                         # the installable Python package
│   ├── config.py                        # ONE settings module (loads the repo-root .env)
│   ├── db/                              # persistence only (SQLAlchemy 2.0 + Alembic)
│   │   ├── base.py, engine.py, session.py, migrate.py
│   │   ├── models/                      # users, auth_sessions, auth_events, runs,
│   │   │                                #   companies, contacts, run_results
│   │   ├── repositories/                # users, sessions, events, runs, leads queries
│   │   └── migrations/versions/         # 0001 auth, 0002 audit columns, 0003 runs + leads
│   ├── auth/                            # auth domain (no FastAPI routing, no SQL)
│   │   ├── service.py                   # AuthService: setup, login, sessions, admin
│   │   ├── passwords.py, recovery.py, tokens.py, rate_limit.py
│   │   ├── dependencies.py, csrf.py, schemas.py, errors.py
│   │   └── cli.py                       # python -m leadgen.auth <command>
│   ├── core/
│   │   ├── llm.py                       # ChatOpenAI factory, rate-limit fallback, token guards
│   │   ├── memory.py                    # SQLite checkpointer factory
│   │   ├── clients/bright_data.py       # Bright Data MCP tool discovery + reconnect
│   │   ├── clients/hunter.py            # Hunter.io Email Finder API v2
│   │   ├── exporters/contacts.py        # per-company contact workbook
│   │   ├── exporters/report.py          # shortlister reports (Excel + JSON)
│   │   ├── exporters/builder.py         # consolidated 2-sheet API export
│   │   └── telemetry/                   # structured JSONL telemetry
│   │                                    #   adapter, handlers, callbacks, log_store,
│   │                                    #   lifecycle, context, registry, redact,
│   │                                    #   snapshots
│   ├── agents/
│   │   ├── linkedin_finder/             # graph, state, prompts, schemas, cli
│   │   └── shortlister/                 # graph, verifier, state, prompts, ticker,
│   │                                    #   scraping, cli, subgraphs/linkedin_finder
│   └── api/
│       ├── app.py                       # create_app: CORS, CSRF, routers, startup migration
│       ├── state.py                     # AgentState (incl. the run on screen), WS client registry
│       ├── runner.py                    # subprocess runners, log fan-out, SSE
│       ├── parsers.py                   # Excel/URL/Hunter parsing helpers
│       ├── schemas.py                   # Pydantic request models
│       ├── visualizer_broker.py         # JSONL tailing → /ws/visualizer
│       └── routers/                     # auth, admin, shortlister, linkedin,
│                                        #   hunter, exports, ws (/ws/visualizer), health
│
├── frontend/                            # Vite + React dashboard UI
│   └── src/
│       ├── App.jsx                      # router (public + guarded routes)
│       ├── api.js                       # API base URL
│       ├── lib/http.js                  # apiFetch/apiJson (credentials, 401 handling)
│       ├── auth/                        # AuthContext, RequireAuth, RequireAdmin, authApi
│       ├── pages/                       # Login, Setup, ResetPassword, ChangePassword,
│       │                                #   Account, Dashboard, admin/UsersPage
│       ├── components/                  # pipeline panels, AgentRunVisualizer,
│       │                                #   auth/AuthCard, auth/RecoveryCodeDialog
│       └── hooks/                       # useAgentTelemetry
├── scripts/
│   ├── find_email.py                    # Hunter.io CLI
│   ├── print_brightdata_tools.py        # inspect Bright Data MCP tool schemas
│   └── pivot_export.py                  # filterable decision-maker export (reads a consolidated report)
├── tests/
│   ├── conftest.py                      # hermetic fixtures (isolated var/, auth DB, authed client)
│   ├── unit/                            # mirrors src/leadgen: core/, agents/, api/, auth/, db/, scripts/
│   │                                    #   (frontend tests sit beside the code: frontend/src/**/*.test.*)
│   └── integration/                     # API endpoint round-trip, telemetry integrity
├── docs/architecture/                   # solution flow diagrams
├── deploy/                              # Dockerfile
└── var/                                 # GITIGNORED runtime artifacts
    ├── runs/shortlister/                # report_*.xlsx, reports/*.json
    ├── runs/linkedin/                   # contacts_*.xlsx, agent_state_*.json
    ├── exports/                         # consolidated API exports
    ├── logs/                            # run_*.jsonl telemetry
    └── data/                            # app.db (auth, runs, leads), shortlister.db (checkpoints)
```

**Code and data are fully separated:** nothing is written into the source tree at runtime.
Every artifact lands under `var/` (override with `LEADGEN_VAR_DIR`).

---

## ⚙️ Prerequisites

- **Python**: `3.10` or higher
- **Node.js**: `18.0` or higher (with `npm`)
- **Google Chrome**: (Required for the Selenium web-scraping fallback in the Shortlister Agent)
- **Git**: For version control

---

## 🔑 Environment Setup

All components load **one** `.env` file from the repo root (`leadgen/config.py`), and the
Vite frontend reads `VITE_*` variables from the same file.

1. Copy the template:
   ```bash
   cp .env.example .env
   ```

2. Fill in your credentials — variable → consumer map:

   | Variable | Consumed by | Required |
   | :--- | :--- | :--- |
   | `LEADGEN_VAR_DIR` | `leadgen.config` (runtime artifact root, default `var/`) | Optional |
   | `HUNTER_API_KEY` | `leadgen.core.clients.hunter`, `/hunter/*` endpoints | For email finding |
   | `OPENAI_BASE_URL` | both agents, `leadgen.core.llm` | Yes (no default) |
   | `OPENAI_API_KEY` | both agents, `leadgen.core.llm` | Yes |
   | `OPENAI_MODEL` | both agents, `leadgen.core.llm` | Yes |
   | `OPENAI_MODELS` | `leadgen.core.llm` (comma-separated rotation list; overrides `OPENAI_MODEL`) | Optional |
   | `OPENAI_INPUT_COST_PER_M`, `OPENAI_OUTPUT_COST_PER_M` | `leadgen.core.telemetry.callbacks` (USD per million tokens for cost reporting) | Optional |
   | `RATE_LIMIT_CYCLE_WAIT_SECONDS` | `leadgen.core.llm` | Optional (default `65`) |
   | `BRIGHT_DATA_MCP_URL` | `leadgen.core.clients.bright_data` | Yes |
   | `BRIGHT_DATA_API_KEY` | `leadgen.core.clients.bright_data`, `scripts/print_brightdata_tools.py` | Yes |
   | `SERPAPI_API_KEY` | LinkedIn Finder agent | Yes |
   | `LOG_LEVEL`, `LOG_DIR` | `leadgen.core.telemetry` | Optional (defaults `INFO`, `var/logs`) |
   | `CENTRAL_LOG_URL`, `CENTRAL_LOG_BATCH_SIZE`, `CENTRAL_LOG_FLUSH_INTERVAL_S` | `leadgen.core.telemetry.handlers` | Optional |
   | `APP_DB_URL` | `leadgen.db` (auth database; default `<VAR_DIR>/data/app.db`) | Optional |
   | `DB_AUTO_MIGRATE` | `leadgen.api.app` lifespan (runs `alembic upgrade head` on startup) | Optional (default `true`) |
   | `SESSION_COOKIE_NAME`, `SESSION_TTL_HOURS`, `SESSION_IDLE_MINUTES` | `leadgen.auth` + `leadgen.api.routers.auth` | Optional |
   | `COOKIE_SECURE` | cookie flags — set to `true` when serving over HTTPS | Optional (default `false`) |
   | `CORS_ALLOWED_ORIGINS` | `leadgen.api.app` CORS + `leadgen.auth.csrf` (comma-separated) | Optional (default `http://localhost:5173`) |
   | `AUTH_MAX_FAILED_LOGINS`, `AUTH_LOCKOUT_MINUTES`, `PASSWORD_MIN_LENGTH` | `leadgen.auth.service` / `leadgen.auth.passwords` | Optional |
   | `VITE_API_BASE_URL` | `frontend/src/api.js` | Optional (default `http://localhost:8000`) |

   Accepted fallback aliases: `HUNTER_KEY` / `API_KEY` for `HUNTER_API_KEY`,
   and `BRIGHTDATA_TOKEN` for `BRIGHT_DATA_API_KEY`.

   `PIPELINE_RUN_ID` is injected at runtime by the API — do not set it in `.env`.

---

## 🚀 Quick Start Guide

### Step 1 — Install the Python package (from the repo root)

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (source .venv/bin/activate on macOS/Linux)
pip install -e ".[dev]"
```

The editable install is what lets every module be imported as `leadgen.*` — there are no
`sys.path` hacks anywhere in the codebase.

### Option 1: One-Click Windows Launchers (Recommended)

1. Double-click **`start_backend.bat`** to start the FastAPI server on `http://localhost:8000`.
2. Double-click **`start_frontend.bat`** to start the React dashboard on `http://localhost:5173`.
3. Open your browser and navigate to `http://localhost:5173`.

### Option 2: Manual Terminal Setup

```bash
# Backend (repo root)
uvicorn leadgen.api.app:app --host 0.0.0.0 --port 8000 --reload

# Frontend (second terminal)
cd frontend
npm install
npm run dev
```

### Option 3: Docker Compose

```bash
cp .env.example .env      # fill in the API keys
docker compose up --build
```

`var/` is mounted into the api container so reports, exports and telemetry survive restarts.

### First run — create the administrator

The first page the dashboard shows is the setup screen, because the auth database starts
empty. Choose a username and a password (12+ characters), then **store the recovery code
that is displayed** — it is shown exactly once and is the only way back in if the password
is forgotten. That account is the administrator: the **Admin** link in the header creates
further users, and their temporary passwords must be changed at first sign-in (which issues
each user a private recovery code).

Prefer the terminal? The same thing without the UI:

```bash
python -m leadgen.auth create-admin <username>   # migrates, then prints a temporary password + recovery code
python -m leadgen.auth list-users
python -m leadgen.auth reset-password <username> # new temporary password + recovery code
python -m leadgen.auth disable-user <username>   # deactivate and revoke every session
```

### Common Make targets

```bash
make install     # create .venv, then pip install -e ".[dev]" into it
make dev-api     # uvicorn leadgen.api.app:app --reload
make dev-web     # cd frontend && npm run dev
make test        # pytest
make lint        # ruff check .
```

---

## 🛠️ CLI Utilities & Standalone Tools

### Running the agents directly

```bash
# Shortlister: pass the ICP query as an argument (prompts interactively if omitted)
python -m leadgen.agents.shortlister "Indian specialty chemical companies with revenue above 500 Cr"

# LinkedIn Finder: flags for one company (prompts interactively if --company_name is omitted)
python -m leadgen.agents.linkedin_finder --company_name "Acme Ltd" \
    --company_website https://acme.com --location India
```

### Hunter.io LinkedIn Email Finder

```bash
python scripts/find_email.py -l "https://www.linkedin.com/in/alexisohanian/"
```

Options: `-l/--linkedin` (required), `-k/--api-key`, `--first-name`, `--last-name`,
`--full-name`, `--domain`, `--company`, `--json`.

### Bright Data MCP Tools Inspector

```bash
python scripts/print_brightdata_tools.py
```

### Decision-Maker Pivot Export

Build a flat, AutoFilter-able sheet from a consolidated shortlister report (reads the report's "Decision Maker Contacts" sheet in its current grouped layout, plus the older flat one; no pandas needed):

```bash
python scripts/pivot_export.py --input var/runs/shortlister/report_consolidated_<timestamp>.xlsx
```

---

## 📡 API Reference Overview

Every endpoint below except `/health` and `/auth/*` requires a session cookie and answers
`401 {"detail": "Authentication required."}` without one. The dashboard sends it
automatically (`apiFetch` → `credentials: 'include'`).

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/auth/setup-status` | `{needs_setup}` — true while no account exists (public) |
| `POST` | `/auth/setup` | Create the first (admin) account; returns the recovery code (public, one-shot) |
| `POST` | `/auth/login` | Username + password → session cookie (public) |
| `POST` | `/auth/logout` | Revoke the current session |
| `GET` | `/auth/me` | Current user, including `must_change_password` |
| `POST` | `/auth/password/change` | Change the password; revokes other sessions, issues a code on a forced change |
| `POST` | `/auth/password/reset` | Recovery code + new password; rotates the code, revokes all sessions (public) |
| `POST` | `/auth/recovery-code/regenerate` | New recovery code after password confirmation |
| `GET` | `/admin/users` | List users (admin) |
| `POST` | `/admin/users` | Create a user with a temporary password (admin) |
| `PATCH` | `/admin/users/{id}` | Enable/disable an account or change its role (admin) |
| `POST` | `/admin/users/{id}/revoke-sessions` | Force an account to sign out everywhere (admin) |
| `POST` | `/shortlister/run` | Launch the Shortlister Agent with an ICP query |
| `GET` | `/shortlister/stream` | SSE stream of the Shortlister run log |
| `GET` | `/shortlister/status` | Status, parsed companies and latest report path |
| `GET` | `/shortlister/download` | Download the latest consolidated shortlist workbook |
| `POST` | `/linkedin/run` | Launch the LinkedIn Finder for a list of companies (409 until a shortlister run is on screen) |
| `GET` | `/linkedin/stream` | SSE stream of the LinkedIn Finder run log |
| `GET` | `/linkedin/status` | Progress counters and the active companies |
| `GET` | `/linkedin/files` | List per-company contact workbooks |
| `GET` | `/linkedin/download/{filename}` | Download one contact workbook |
| `GET` | `/linkedin/decision-makers` | Parsed decision makers across processed companies |
| `POST` | `/hunter/find-email` | Resolve one LinkedIn handle to an email; Hunter errors come back as `502` with Hunter's message |
| `GET` | `/hunter/email-count` | Hunter indexed-email count for a domain (free); `count` is `null` when unknown |
| `POST` | `/hunter/smart-enrich` | Batched, domain-gated email enrichment (max 3 per company); companies whose count is unknown are listed in `unchecked_companies` and cost no credits |
| `POST` | `/hunter/store-email` | Kept for the dashboard; saves nothing (find-email / smart-enrich save emails) |
| `GET` | `/export/consolidated` | Build + download the 2-sheet export of the run on screen, from the database |
| `GET` | `/export/list` | List previously generated exports |
| `GET` | `/export/download/{filename}` | Re-download a previous export |
| `POST` | `/reset` | Reset both agent states; `409` while a run is in progress |
| `GET` | `/health` | Liveness probe |
| `WS` | `/ws/visualizer` | State-graph visualizer event stream |

---

## 🧪 Testing & Linting

```bash
pytest              # unit + integration suites
ruff check .        # lint
cd frontend && npm run lint && npm test && npm run build   # oxlint, vitest, vite build
```

CI (`.github/workflows/ci.yml`) runs a backend job (ruff + pytest) and a `frontend` job (oxlint, vitest, build) on every push and pull request.

---

## 🛡️ Security & Privacy Best Practices

- **Local Authentication**: accounts live in `var/data/app.db` (gitignored). Passwords are
  hashed with argon2id, session cookies are `HttpOnly` + `SameSite=Lax`, and only the sha256
  of a session token is stored. Successful and failed sign-ins are recorded in `auth_events`.
  Actions that need a clean slate (lost password) use the single-use recovery code.
- **Deploying beyond localhost**: serve the dashboard and the API from **one origin** behind a
  reverse proxy and set `COOKIE_SECURE=true` (adds the `Secure` cookie flag). Set
  `CORS_ALLOWED_ORIGINS` to that origin — unsafe requests are rejected unless their `Origin`
  matches, and `SameSite=Lax` cookies are not sent cross-site. Keep `APP_DB_URL` on a
  filesystem the API user owns: it holds the credential hashes.
- **Never Commit `.env` Files**: `.env` files contain active API keys and are listed in `.gitignore`. Always use the root `.env.example` template for deployment.
- **Redaction**: Telemetry events go through `leadgen/core/telemetry/redact.py` (`redact` masks secret-named fields but keeps token counts; `scrub_secrets` masks `api_key=`/`token=` values in free text). API keys are also scrubbed from subprocess output and error messages.
- **Data Protection**: Ensure lead generation activities strictly follow applicable local data privacy laws (GDPR, CAN-SPAM, CCPA).

---

## 📄 License

This project is licensed under the [MIT License](LICENSE).
