# Tasks

## Active
- (none)

## Blocked
- (none)

## Next
- Auth/db review findings A1–A18 + db timestamp CI failure handed to the auth/db session (see CHANGELOG 2026-11-30). The one CI failure left on Linux is `tests/unit/db/test_db_repositories.py::test_create_assigns_an_id_and_defaults` (`db/base.py` calls `utcnow()` once per column, so `created_at != updated_at`)
- Production deployment: serve the dashboard and API from one origin behind a reverse proxy with `COOKIE_SECURE=true` (open point in `docs/plans/AUTH_PLAN.md`). `docker-compose.yml` currently publishes 5173 and 8000 separately, and `CORS_ALLOWED_ORIGINS` must list the dashboard origin for CSRF-protected writes
- `npm audit` reports 3 high-severity advisories in existing frontend deps (vite 8.2.0, nanoid, source-map-js); untouched — decide whether to bump

## Done
- [x] ~~Review-fix batch: agents, API, telemetry, exporters, scripts, frontend tests, CI (win32 tests, frontend job with oxlint + vitest); None guards, dead pivot code, deprecations, Hunter error contract~~ — `220d306`, `4be5570`, `f6a453e`, `4e1246e`, `19e9293`, `9420656`, merge `88680b6` on `fix/ci-review` (@ 2026-11-30)
- [x] ~~Commit the session-auth implementation~~ — committed as `08cdda7` + `b1284d7` (@ 2026-11-30)
- [x] ~~Fix `extract_domain_from_url` (`lstrip("www.")`) and `extract_location_from_query` ("us" inside "industrial"); frontend build in CI~~ — branch `claude/fix-domain-location-ci` (@ 2026-11-30)
- [x] ~~Commit the restructure + test suite~~ — committed as `f4d57d9` ("Refactored Folder struct for easier dev"); the tree was already clean when the auth work started (@ 2026-09-28)
