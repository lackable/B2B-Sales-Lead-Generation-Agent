# Tasks

## Active
- [ ] Commit the session-auth implementation — the whole working tree; `docs/CHANGELOG_WORK.md` (2026-09-28) lists every touched path — owner: Command Code @ 2026-09-28
  - Done: `leadgen.db` + `leadgen.auth` packages, `/auth/*` and `/admin/users/*` routers, every existing route guarded, CORS/CSRF/WS hardening, frontend login/setup/reset/admin UI, 153 new tests
  - Verification: `.venv\Scripts\python.exe -m pytest -q` — passed (795); `-m ruff check .` — passed; `npm run lint` / `npm test` / `npm run build` — passed; Selenium walk-through 17/17
  - Risk: new dependencies (`sqlalchemy`, `alembic`, `argon2-cffi`, `react-router-dom`) and a new top-level `alembic.ini` must be committed too
  - Next: `git add -A`, review with `git status`, then commit (user must approve)

## Blocked
- (none)

## Next
- Production deployment: serve the dashboard and API from one origin behind a reverse proxy with `COOKIE_SECURE=true` (open point in `docs/plans/AUTH_PLAN.md`). `docker-compose.yml` currently publishes 5173 and 8000 separately, and `CORS_ALLOWED_ORIGINS` must list the dashboard origin for CSRF-protected writes
- CI does not build the frontend (`.github/workflows/ci.yml` runs pytest + ruff only) — a broken `App.jsx` import survived two commits because of it; add `npm ci && npm run build` to the workflow
- `src/leadgen/api/parsers.py:68`: replace `host.lstrip("www.")` (strips a char set — `walmart.com` → `almart.com`) with a `startswith`-based strip; update the pinning test in `tests/unit/api/test_api_parsers.py`
- None guards (behavior change — confirm with user first): `agents/*/configuration.py` `from_runnable_config` → `config.get("configurable") or {}`; `agents/linkedin_finder/graph.py:513` `state.get("session_id") or "default_session"`; `agents/shortlister/cli.py` summary line formats `None` with `:<width` and crashes after a successful run
- `src/leadgen/core/exporters/builder.py:221` `_try_create_pivot` — dead (~120 lines): delete, or wire it in behind a flag
- Deprecations: `agents/linkedin_finder/graph.py:580` `config_schema=`/`input=` → `context_schema=`/`input_schema=`; `agents/shortlister/graph.py:755` `query_info.dict()` → `model_dump()`

## Done
- [x] ~~Commit the restructure + test suite~~ — committed as `f4d57d9` ("Refactored Folder struct for easier dev"); the tree was already clean when the auth work started (@ 2026-09-28)
