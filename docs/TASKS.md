# Tasks

## Active
- [ ] Review and merge `feat/runs-db` (runs and leads in app.db, ADR-2026-11-30-2; `fix/ci-review` merged in) — owner: user @ 2026-11-30
  - Verification: `.venv/bin/python -m pytest -q` — 987 passed, 0 failed; `-m ruff check .` — passed
  - Risk: migrations run on API start — back up `var/data/app.db`

## Blocked
- (none)

## Next
- Per-user run state: `api/state.py` still holds one global shortlister/LinkedIn state for all users (the run on screen is shared)
- `/linkedin/decision-makers` and `/shortlister/status` still parse Excel; they could read the DB like the export
- `claude/fix-domain-location-ci` is merged: `api/parsers.py::extract_domain_from_url` (same rule) can call `db.repositories.leads.normalize_domain` (same rule) so there is one helper
- `runs` rows stay `running` if the API process dies mid-run; there is no cleanup
- `core/clients/hunter.py::extract_linkedin_handle` only matches ASCII handles (`[a-zA-Z0-9%_-]`), so Hunter gets a cut-off handle for names like jörg-müller; `db/repositories/leads.py::normalize_linkedin_url` already handles them
- The shortlister CLI still exits 0 when the graph itself fails (only DB-save failures exit non-zero), so such runs show `done`
- Auth/db review findings A1–A18 + db timestamp CI failure handed to the auth/db session (see CHANGELOG 2026-11-30). The CI failure it mentions (`tests/unit/db/test_db_repositories.py::test_create_assigns_an_id_and_defaults`, `created_at != updated_at`) is fixed on `feat/runs-db` (`db/base.py`: `updated_at` copies `created_at` on insert)
- Production deployment: serve the dashboard and API from one origin behind a reverse proxy with `COOKIE_SECURE=true` (open point in `docs/plans/AUTH_PLAN.md`). `docker-compose.yml` currently publishes 5173 and 8000 separately, and `CORS_ALLOWED_ORIGINS` must list the dashboard origin for CSRF-protected writes
- `npm audit` reports 3 high-severity advisories in existing frontend deps (vite 8.2.0, nanoid, source-map-js); untouched — decide whether to bump

## Done
- [x] ~~Review-fix batch: agents, API, telemetry, exporters, scripts, frontend tests, CI (win32 tests, frontend job with oxlint + vitest); None guards, dead pivot code, deprecations, Hunter error contract~~ — `220d306`, `4be5570`, `f6a453e`, `4e1246e`, `19e9293`, `9420656`, merge `88680b6` on `fix/ci-review` (@ 2026-11-30)
- [x] ~~Commit the session-auth implementation~~ — committed as `08cdda7` + `b1284d7` (@ 2026-11-30)
- [x] ~~Fix `extract_domain_from_url` (`lstrip("www.")`) and `extract_location_from_query` ("us" inside "industrial"); frontend build in CI~~ — branch `claude/fix-domain-location-ci` (@ 2026-11-30)
- [x] ~~Commit the restructure + test suite~~ — committed as `f4d57d9` ("Refactored Folder struct for easier dev"); the tree was already clean when the auth work started (@ 2026-09-28)
