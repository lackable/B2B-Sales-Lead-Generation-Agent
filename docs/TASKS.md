# Tasks

## Active
- [ ] Commit the session-auth implementation — the whole working tree; `docs/CHANGELOG_WORK.md` (2026-09-28) lists every touched path — owner: Command Code @ 2026-09-28
  - Done: `leadgen.db` + `leadgen.auth` packages, `/auth/*` and `/admin/users/*` routers, every existing route guarded, CORS/CSRF/WS hardening, frontend login/setup/reset/admin UI, 153 new tests
  - Verification: `.venv\Scripts\python.exe -m pytest -q` — passed (795); `-m ruff check .` — passed; `npm run lint` / `npm test` / `npm run build` — passed; Selenium walk-through 17/17
  - Risk: new dependencies (`sqlalchemy`, `alembic`, `argon2-cffi`, `react-router-dom`) and a new top-level `alembic.ini` must be committed too
  - Next: `git add -A`, review with `git status`, then commit (user must approve)

- [ ] Review and merge `feat/runs-db` (runs and leads in app.db, ADR-2026-11-30-1) — owner: user @ 2026-11-30
  - Verification: `.venv/bin/python -m pytest -q` — 849 passed, 2 failed (the two `test_run_installs_windows_selector_policy_only_on_win32` tests, which fail on Linux at the base commit too); `-m ruff check .` — passed
  - Risk: migrations run on API start — back up `var/data/app.db`; `claude/fix-domain-location-ci` changes `api/parsers.py:68` — this branch does not touch it (its own `normalize_domain` follows the same rule)

## Blocked
- (none)

## Next
- Per-user run state: `api/state.py` still holds one global shortlister/LinkedIn state for all users (the run on screen is shared)
- `/linkedin/decision-makers` and `/shortlister/status` still parse Excel; they could read the DB like the export
- After merging `claude/fix-domain-location-ci`: `api/parsers.py::extract_domain_from_url` can call `db.repositories.leads.normalize_domain` (same rule) so there is one helper
- `runs` rows stay `running` if the API process dies mid-run; there is no cleanup
- `core/clients/hunter.py::extract_linkedin_handle` only matches ASCII handles (`[a-zA-Z0-9%_-]`), so Hunter gets a cut-off handle for names like jörg-müller; `db/repositories/leads.py::normalize_linkedin_url` already handles them
- The shortlister CLI still exits 0 when the graph itself fails (only DB-save failures exit non-zero), so such runs show `done`
- Production deployment: serve the dashboard and API from one origin behind a reverse proxy with `COOKIE_SECURE=true` (open point in `docs/plans/AUTH_PLAN.md`). `docker-compose.yml` currently publishes 5173 and 8000 separately, and `CORS_ALLOWED_ORIGINS` must list the dashboard origin for CSRF-protected writes
- CI does not build the frontend (`.github/workflows/ci.yml` runs pytest + ruff only) — a broken `App.jsx` import survived two commits because of it; add `npm ci && npm run build` to the workflow
- `src/leadgen/api/parsers.py:68`: replace `host.lstrip("www.")` (strips a char set — `walmart.com` → `almart.com`) with a `startswith`-based strip; update the pinning test in `tests/unit/api/test_api_parsers.py`
- None guards (behavior change — confirm with user first): `agents/*/configuration.py` `from_runnable_config` → `config.get("configurable") or {}`; `agents/linkedin_finder/graph.py:513` `state.get("session_id") or "default_session"`; `agents/shortlister/cli.py` summary line formats `None` with `:<width` and crashes after a successful run
- `src/leadgen/core/exporters/builder.py:221` `_try_create_pivot` — dead (~120 lines): delete, or wire it in behind a flag
- Deprecations: `agents/linkedin_finder/graph.py:580` `config_schema=`/`input=` → `context_schema=`/`input_schema=`; `agents/shortlister/graph.py:755` `query_info.dict()` → `model_dump()`

## Done
- [x] ~~Commit the restructure + test suite~~ — committed as `f4d57d9` ("Refactored Folder struct for easier dev"); the tree was already clean when the auth work started (@ 2026-09-28)
