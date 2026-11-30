# Learnings

## 2026-11-30 — SQLite upserts and bulk UPDATEs skip ORM hooks; batch migrations can cascade-delete [db]

- Type: quirk
- Finding: `insert(...).on_conflict_do_update(...)` does not apply `onupdate=` and never reaches the session's `before_flush` hook, so `updated_at`/`updated_by` must be set in `set_` explicitly (`db/repositories/leads.py`). A Core `update()` does apply `onupdate`, but not the flush hook, so `revoke_all_for_user` sets `updated_by` itself. Separately, Alembic batch mode rebuilds a SQLite table to add a FK column; with `PRAGMA foreign_keys=ON` the drop of `users` cascades into `auth_sessions`.
- Evidence: `tests/unit/db/test_db_leads.py::test_upserts_stamp_updated_at_and_updated_by`, `tests/unit/db/test_db_audit_columns.py::test_bulk_revoke_stamps_updated_by_and_updated_at` and `::test_upgrade_from_0001_keeps_existing_rows_and_backfills_updated_at`.
- Implication: Keep `migrations/env.py` on its own engine (no FK pragma); any new upsert must stamp the audit columns by hand.
- Related: `src/leadgen/db/base.py`, `src/leadgen/db/migrations/env.py`
## 2026-11-30 — `asyncio.WindowsSelectorEventLoopPolicy` exists only on Windows [testing, ci]

- Type: pitfall
- Finding: Tests that fake `sys.platform = "win32"` make the CLI reach `asyncio.WindowsSelectorEventLoopPolicy`, which is not defined on Linux/macOS builds of CPython, so they raised `AttributeError` on ubuntu CI. Faking the platform string is not enough; the test must also stub the attribute (`monkeypatch.setattr(asyncio, "WindowsSelectorEventLoopPolicy", ..., raising=False)`).
- Evidence: the two `test_run_installs_windows_selector_policy_only_on_win32` tests failed on GitHub Actions; fixed in 220d306 and passing on Linux.
- Implication: Any test that fakes another OS must stub every platform-only symbol it reaches.
- Related: `tests/unit/agents/*/test_*_cli.py`

## 2026-11-30 — `tiktoken.get_encoding` downloads the encoding on a cold machine [testing, ci]

- Type: pitfall
- Finding: `core/telemetry/callbacks.py` calls `tiktoken.get_encoding(...)`, which fetches the encoding file over the network when the cache is empty, so tests that reached it were not hermetic and fail without network. Tests now stub it (`tests/unit/core/telemetry/test_callbacks.py`).
- Evidence: 19e9293. Offline proof: run the suite with an empty `TIKTOKEN_CACHE_DIR` under `unshare -n` (no network) — 928 passed, 1 failed (the db timestamp test).
- Implication: Keep tiktoken stubbed in tests; re-run offline this way after touching telemetry or `llm.py`.
- Related: `src/leadgen/core/telemetry/callbacks.py`, `tests/unit/core/telemetry/test_callbacks.py`

## 2026-11-30 — LangGraph drops state keys that are not in the graph's input schema [agents, bug]

- Type: bug
- Finding: The LinkedIn Finder graph's input schema did not include `session_id`, so the value passed in was silently discarded and every node saw the default; all output files were named `*_default_session`.
- Evidence: the fix adds `session_id` to the state (`agents/linkedin_finder/state.py`) and is pinned in `test_linkedin_graph.py` (19e9293).
- Implication: A new input key must be declared in the state/input schema, or it never reaches the nodes — there is no error.
- Related: `src/leadgen/agents/linkedin_finder/state.py`, `src/leadgen/agents/linkedin_finder/graph.py`

## 2026-11-30 — Location keywords "us"/"uk" matched inside other words [api, bug]

- Status: FIXED 2026-11-30 — "us", "usa" and "uk" must now be whole words (`re.search(r"\b…\b")`); then moot the same day: the India-only decision deleted `extract_location_from_query` (9420656, ADR-2026-11-30-1)
- Finding: `extract_location_from_query` tested `"us" in q_lower` before Germany/Canada, so "Top **indus**trial companies in Germany" and "**Bus**iness software firms in Canada" returned `United States`; "uk" matched "**uk**raine".
- Remaining edges (not fixed): the pronoun "us" ("help us find German firms") still reads as United States; "india" still matches "indiana".
- Related: `src/leadgen/api/parsers.py`, `tests/unit/api/test_api_parsers.py`

## 2026-11-30 — 3 tests fail on Linux, so GitHub CI has been red since 2026-09-28 [testing, ci]

- Type: pitfall
- Finding: `test_run_installs_windows_selector_policy_only_on_win32` (shortlister + linkedin_finder CLI tests) fakes `sys.platform="win32"`, then the CLI touches `asyncio.WindowsSelectorEventLoopPolicy`, which does not exist on Linux. `test_db_repositories.py::test_create_assigns_an_id_and_defaults` asserts `created_at == updated_at`, but `TimestampMixin` calls `utcnow()` twice, so they differ by microseconds on Linux.
- Evidence: every GitHub Actions run on `main`/`saksham`/`cloud-test` failed at "Tests (pytest)" with exactly these 3; reproduced locally on Linux at `b1284d7` before any change.
- Implication: the suite only passes on Windows. Update 2026-11-30: the two CLI tests are fixed (220d306); the db timestamp test is still open — see the entry above.
- Related: `tests/unit/agents/*/test_*_cli.py`, `tests/unit/db/test_db_repositories.py`, `src/leadgen/db/base.py`

## 2026-09-28 — The frontend did not build at HEAD: a deleted file was still imported [frontend, bug]

- Type: bug
- Status: guarded 2026-11-30 — CI now has a `frontend` job (`npm ci`, oxlint, vitest, `vite build`; f6a453e, 4e1246e)
- Finding: commit `9c408e5` ("Removed a few redundant code") deleted the root-level `agent-run-visualizer (2).jsx` (1300 lines) but left `frontend/src/App.jsx` importing it, so `npm run build` failed with `[UNRESOLVED_IMPORT]` from the very next commit onwards. Nothing in the repo builds the frontend — CI only runs pytest and ruff — so it went unnoticed.
- Evidence: `git log --all --name-status -- "*visualizer*"` shows the file added in `f981452` and deleted in `9c408e5`; `npm run build` failed at HEAD with the unresolved import.
- Implication: The component was restored from `f981452` and moved to `frontend/src/components/AgentRunVisualizer.jsx` (inside the Vite root, so no parent-relative import is needed). If the Live Visualizer tab is not wanted, delete the component, the tab in `pages/DashboardPage.jsx`, and the `useAgentTelemetry` wiring together — not the file alone.
- Related: `frontend/src/App.jsx`, `frontend/src/pages/DashboardPage.jsx`, `.github/workflows/ci.yml` (does not build the frontend)

## 2026-09-26 — `str.lstrip("www.")` corrupts domains starting with "w" [api, bug]

- Status: FIXED 2026-11-30 (PR #3, `removeprefix("www.")`, regression cases in `test_api_parsers.py`)
- Type: bug
- Finding: `src/leadgen/api/parsers.py:68` strips the *character set* `{w, .}` rather than the prefix, so `https://www.walmart.com` → `almart.com` and `https://web.com` → `eb.com`. The corrupted value is used as the domain for Hunter's email-count gate and email-finder calls.
- Evidence: `.venv\Scripts\python.exe -m pytest tests/unit/api/test_api_parsers.py -q` — passed, but the tests deliberately use non-`w` domains; direct check in the same test session reproduced `walmart.com` → `almart.com`.
- Implication: Silent wrong-domain lookups for a large set of real companies. Fix with `host[4:] if host.startswith("www.") else host` and update the pinning test (the agent wrote `test_www_prefix_is_stripped`-style assertions that still hold for non-`w` hosts).
- Related: `src/leadgen/api/parsers.py` (`extract_domain_from_url`), `TASKS.md`

## 2026-09-26 — Excel hyperlink extraction is lossy in two places [api, bug]

- Type: bug
- Status: fixed 2026-11-30 (9420656; hyperlink targets are followed)
- Finding: (a) `extract_url` (`parsers.py:29`) only follows a cell's `hyperlink.target` when it contains `http` or `linkedin.com`, so a bare-domain target (`acmecorp.com`) falls through and returns `""`; (b) `parse_shortlister_excel` (`parsers.py:112`) builds rows from `cell.value`, so a real openpyxl `hyperlink` attribute on the Website / LinkedIn columns is never read at all — only string values or `=HYPERLINK(...)` formulas-as-values survive.
- Evidence: `tests/unit/api/test_api_parsers.py` covers the scheme-less LinkedIn target (the only bare-domain shape the current gate accepts) and passes; bare-domain cases were verified to return `""`.
- Implication: Website/LinkedIn links can be missing from the parsed company list even though the workbook has them. Any fix must pass the *cell* (not `cell.value`) into `extract_url`.
- Related: `src/leadgen/api/parsers.py`, `src/leadgen/agents/shortlister/graph.py` (`linkedin_verifier`)

## 2026-09-26 — Shortlister CLI summary crashes on `None` company fields [agents, bug]

- Type: bug
- Status: fixed 2026-11-30 (19e9293)
- Finding: The final summary line in `agents/shortlister/cli.py` formats `ticker`, `website` and `linkedin_verified` with `:<width`, so a `None` raises `TypeError: unsupported format string passed to NoneType.__format__`. `pipeline_end` is emitted *before* that loop, so a successful run logs `pipeline_end` **and then** a spurious `pipeline_error` (files are already saved).
- Evidence: `tests/unit/agents/shortlister/test_shortlister_cli.py::test_summary_print_breaks_on_incomplete_company_records` pins the exact event order `["pipeline_start", "pipeline_end", "pipeline_error"]`.
- Implication: The pipeline normally fills every field, so this only fires on partially-populated records — but it makes a good run look failed. Fix by defaulting to `"N/A"`/`"NOT FOUND"` and update that test.
- Related: `src/leadgen/agents/shortlister/cli.py`, `TASKS.md`

## 2026-09-26 — `None`-valued inputs break three code paths [agents, bug]

- Type: bug
- Status: fixed 2026-11-30 (19e9293)
- Finding: (a) both `Configuration.from_runnable_config` implementations (`agents/shortlister/configuration.py`, `agents/linkedin_finder/configuration.py`) do `config.get("configurable", {}) if config else {}` — a present-but-`None` `configurable` makes them call `.get` on `None`; (b) `agents/linkedin_finder/graph.py:513` uses `state.get("session_id", "default_session")`, so a `None` session id yields `agent_state_None.json` / `contacts_<Company>_None.xlsx` and a broken download URL; (c) the same `None`-width formatting problem as the CLI summary (see above).
- Evidence: Direct calls reproduced the `AttributeError`; `tests/unit/agents/linkedin_finder/test_linkedin_graph.py` pins the `session_id=None` filename behaviour, and the shortlister configuration test covers `{}`, `None` and `{"configurable": {}}` but not a `None` value on purpose.
- Implication: Use `config.get("configurable") or {}` and `state.get("session_id") or "default_session"`. Fixing these two will fail the pinning tests — update them in the same commit.
- Related: `src/leadgen/agents/*/configuration.py`, `src/leadgen/agents/linkedin_finder/graph.py`, `TASKS.md`

## 2026-09-26 — Hunter fallback dict is unreachable for HTTP error responses [clients, bug]

- Type: bug
- Status: fixed 2026-11-30 (contract decided: the router maps Hunter errors to 502 with Hunter's message, the client is unchanged — 9420656)
- Finding: `core/clients/hunter.py:96` calls `response.raise_for_status()` and only then returns `{"status_code": ..., "raw_response": ...}`. Since `raise_for_status()` raises on any 4xx/5xx, that fallback is only reachable for a 2xx response with a non-JSON body; a real 503 propagates `HTTPError` instead (the API turns it into a 500).
- Evidence: `tests/unit/agents/.../test_hunter.py` exercises the fallback line with a non-raising `raise_for_status` fake; the raising path shows the `HTTPError`.
- Implication: Decide the intended contract before changing it — returning the fallback dict would change `/hunter/find-email` error semantics from 500 to a 200-ish payload.
- Related: `src/leadgen/core/clients/hunter.py`, `src/leadgen/api/routers/hunter.py`

## 2026-09-26 — Dead code inventory found by the new tests [structure, discovery]

- Type: discovery
- Status: fixed 2026-11-30 (19e9293 / 9420656: dead code removed or repaired)
- Finding: (a) `core/exporters/builder.py:221` `_try_create_pivot` (~120 lines, the native PivotTable path the module docstring advertises) is never called — only `_write_grouped_table` runs; (b) `core/telemetry/callbacks.py:123-126` has a `try/except` whose branches are identical (no real fallback for `tiktoken.get_encoding`); (c) `agents/linkedin_finder/graph.py:202-205` has an unreachable retry backoff (`asyncio.sleep` sits after a `return` in the same branch), so connection-error retries fire with no delay; (d) `execute_tool_safely` in the same file returns `None` when `max_retries <= 0`; (e) `cli.py` has a second company-name guard that the interactive branch already makes unreachable.
- Evidence: `grep` for the symbols shows no callers; branch analysis is documented in the pinning tests (`test_bright_data.py`, `test_callbacks.py`, `test_linkedin_graph.py`).
- Implication: Delete (a), simplify (b) and (e), and either restore a delay or drop the dead branch in (c)/(d). None affect the happy path.
- Related: `src/leadgen/core/exporters/builder.py`, `src/leadgen/core/telemetry/callbacks.py`, `src/leadgen/agents/linkedin_finder/graph.py`

## 2026-09-26 — `WebSocketQueueHandler` writes an asyncio.Queue from a non-loop thread [telemetry, bug]

- Type: bug
- Status: moot 2026-11-30 (handler, `ws_queue` and `/ws/logs` removed — 9420656)
- Finding: `core/telemetry/handlers.py` is driven by the `QueueListener` daemon thread, and its `emit` calls `ws_queue.put_nowait(...)` on a module-level `asyncio.Queue`, which is not thread-safe; waking a blocked reader must use `loop.call_soon_threadsafe`.
- Evidence: `tests/unit/core/telemetry/test_handlers.py` monkeypatches `ws_queue` with a per-test queue and shows delivery works inside one thread; the thread hand-off is the untested part.
- Implication: Benign today because agents run as *subprocesses*, so their `ws_queue` is never drained by the API's `/ws/logs` (that endpoint only sees events from the API process itself and from `runner.broadcast`). Fix only if agents ever move in-process.
- Related: `src/leadgen/core/telemetry/handlers.py`, `src/leadgen/core/telemetry/adapter.py`, `src/leadgen/api/runner.py`

## 2026-09-26 — pytest operational notes for this suite [testing, discovery]

- Type: discovery
- Finding: (a) `capsys.out` no longer exists — use `capsys.readouterr().out`; (b) there are no `__init__.py` files under `tests/`, so pytest's prepend import mode requires **globally unique test basenames** (hence `test_shortlister_graph.py` / `test_linkedin_graph.py` rather than two `test_graph.py`); (c) two of the seven original tests (`test_verifier_tools.py`) had never executed because `pytest-asyncio` was missing — they also needed a live Bright Data MCP; they now mock the researcher subgraph and `get_search_only_tools`; (d) `tests/unit/core/exporters/test_report_exporter.py` asserted column 10 while the `LinkedIn Confirmed?` column is 11 — it would have failed had it ever run.
- Evidence: `.venv\Scripts\python.exe -m pytest -q` — 642 passed, 0 skipped; the async tests only collected once `pytest-asyncio` was added.
- Implication: Keep `asyncio_mode = "strict"` and mark every async test; never introduce a duplicate test filename; do not assume a green suite means the tests ran before this date.
- Related: `pyproject.toml`, `tests/conftest.py`

## 2026-09-26 — Bulk data migrations must filter by extension [structure, correction]

- Type: correction
- Finding: The phase-0 migration moved "everything under `<Agent>/output/`" into `var/runs/<agent>/`, which also swept up `excel_exporter.py`, `consolidated_exporter.py`, `report_saver.py` and `TestExport.py` — real code living in a data directory. The staged renames made `git mv` report "bad source" until the files were restored with `git checkout --`.
- Evidence: `git status` showed the `.py` files as unstaged deletions while they sat in `var/`; the recovery was `git checkout -- <path>` followed by normal `git mv`.
- Implication: When separating code from data, drive the move from `git ls-files` filtered by extension, never from a directory glob. `var/` must never contain `.py` files.
- Related: `docs/PROJECT_CONTEXT.md` (Repository Map), `.gitignore`

## 2026-09-26 — Three non-fatal deprecation warnings remain [structure, discovery]

- Type: discovery
- Status: fixed 2026-11-30 (19e9293)
- Finding: `pytest -q` ends with 3 warnings from `src/`: `agents/linkedin_finder/graph.py:580` passes `config_schema=` and `input=` to `StateGraph` (LangGraph wants `context_schema=` / `input_schema=`; the shortlister graph already uses `context_schema`), and `agents/shortlister/graph.py:755` calls `query_info.dict()` (Pydantic v2 wants `model_dump()`).
- Evidence: `pytest -q` output summary, verified with `-W error::RuntimeWarning` that no *test-side* warning remains.
- Implication: Cosmetic today, breaking on the next major bumps. Safe to fix independently; `model_dump()` is exactly equivalent.
- Related: `src/leadgen/agents/linkedin_finder/graph.py`, `src/leadgen/agents/shortlister/graph.py`, `TASKS.md`
