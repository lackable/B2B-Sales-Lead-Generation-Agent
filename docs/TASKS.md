# Tasks

## Active
- (none)

## Blocked
- (none)

## Next
- CI is red on Linux for 3 pre-existing tests (see `LEARNINGS.md` 2026-11-30): two Windows-only CLI tests and one same-microsecond timestamp assertion — fix or skip-on-platform (confirm with user)
- Production deployment: serve the dashboard and API from one origin behind a reverse proxy with `COOKIE_SECURE=true` (open point in `docs/plans/AUTH_PLAN.md`). `docker-compose.yml` currently publishes 5173 and 8000 separately, and `CORS_ALLOWED_ORIGINS` must list the dashboard origin for CSRF-protected writes
- None guards (behavior change — confirm with user first): `agents/*/configuration.py` `from_runnable_config` → `config.get("configurable") or {}`; `agents/linkedin_finder/graph.py:513` `state.get("session_id") or "default_session"`; `agents/shortlister/cli.py` summary line formats `None` with `:<width` and crashes after a successful run
- `src/leadgen/core/exporters/builder.py:221` `_try_create_pivot` — dead (~120 lines): delete, or wire it in behind a flag
- Deprecations: `agents/linkedin_finder/graph.py:580` `config_schema=`/`input=` → `context_schema=`/`input_schema=`; `agents/shortlister/graph.py:755` `query_info.dict()` → `model_dump()`

## Done
- [x] ~~Commit the session-auth implementation~~ — committed as `08cdda7` + `b1284d7` (@ 2026-11-30)
- [x] ~~Fix `extract_domain_from_url` (`lstrip("www.")`) and `extract_location_from_query` ("us" inside "industrial"); frontend build in CI~~ — branch `claude/fix-domain-location-ci` (@ 2026-11-30)
- [x] ~~Commit the restructure + test suite~~ — committed as `f4d57d9` ("Refactored Folder struct for easier dev"); the tree was already clean when the auth work started (@ 2026-09-28)
