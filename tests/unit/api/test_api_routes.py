"""Unit tests for the FastAPI app surface (``app.py``) and every router endpoint."""

import os
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.exc import SQLAlchemyError
from sse_starlette.sse import EventSourceResponse

from leadgen import config
from leadgen.api import runner as runner_module
from leadgen.api import state as api_state
from leadgen.api import app as app_module
from leadgen.api.routers import admin as admin_router
from leadgen.api.routers import auth as auth_router
from leadgen.api.routers import exports as exports_router
from leadgen.api.routers import health as health_router
from leadgen.api.routers import hunter as hunter_router
from leadgen.api.routers import linkedin as linkedin_router
from leadgen.api.routers import shortlister as shortlister_router
from leadgen.api.routers import ws as ws_router
from leadgen.api.schemas import (
    HunterEmailRequest,
    HunterSmartEnrichRequest,
    LinkedInRequest,
    ShortlisterRequest,
    StoreEmailRequest,
)
from leadgen.auth.csrf import OriginCheckMiddleware
from leadgen.db import repositories as repo
from leadgen.db.models import Run
from leadgen.db.session import session_scope

LINKEDIN_NEEDS_A_RUN = "Run the shortlister first: LinkedIn results are saved under its run."

HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}

EXPECTED_HTTP_SURFACE = {
    ("/auth/setup-status", "get"),
    ("/auth/setup", "post"),
    ("/auth/login", "post"),
    ("/auth/logout", "post"),
    ("/auth/me", "get"),
    ("/auth/password/change", "post"),
    ("/auth/password/reset", "post"),
    ("/auth/recovery-code/regenerate", "post"),
    ("/admin/users", "get"),
    ("/admin/users", "post"),
    ("/admin/users/{user_id}", "patch"),
    ("/admin/users/{user_id}/revoke-sessions", "post"),
    ("/shortlister/run", "post"),
    ("/shortlister/stream", "get"),
    ("/shortlister/status", "get"),
    ("/shortlister/download", "get"),
    ("/linkedin/run", "post"),
    ("/linkedin/stream", "get"),
    ("/linkedin/status", "get"),
    ("/linkedin/files", "get"),
    ("/linkedin/download/{filename}", "get"),
    ("/linkedin/decision-makers", "get"),
    ("/hunter/find-email", "post"),
    ("/hunter/smart-enrich", "post"),
    ("/hunter/store-email", "post"),
    ("/hunter/email-count", "get"),
    ("/export/consolidated", "get"),
    ("/export/list", "get"),
    ("/export/download/{filename}", "get"),
    ("/reset", "post"),
    ("/health", "get"),
}

COMPANY_DICT = {
    "company_name": "Acme Corp",
    "linkedin_url": "https://linkedin.com/company/acme",
    "website": "https://acme.com",
}


def route_pairs(router):
    """(path, method) pairs for every HTTP route, skipping WebSocket routes."""
    return {
        (route.path, method.lower())
        for route in router.routes
        for method in getattr(route, "methods", None) or set()
    }


def included_routers(app):
    """Yield the original APIRouter behind each ``_IncludedRouter`` wrapper."""
    for route in app.routes:
        original = getattr(route, "original_router", None)
        if original is not None:
            yield original


def websocket_paths(app):
    """Collect every WebSocket path, unwrapping FastAPI's lazy ``_IncludedRouter``."""
    found = {}
    for route in app.routes:
        original = getattr(route, "original_router", None)
        for candidate in (original.routes if original is not None else [route]):
            if type(candidate).__name__ == "APIWebSocketRoute":
                found[candidate.path] = candidate.name
    return found


class FakeRequest:
    def __init__(self, disconnected=True):
        self._disconnected = disconnected

    async def is_disconnected(self):
        return self._disconnected


@pytest.fixture
def runtime_dirs(isolated_var):
    """Point every configured artifact directory at tmp_path and create them."""
    for path in (
        config.LINKEDIN_OUTPUT_DIR,
        config.SHORTLISTER_OUTPUT_DIR,
        config.SHORTLISTER_REPORTS_DIR,
        config.EXPORTS_DIR,
        config.LOGS_DIR,
        config.DATA_DIR,
    ):
        path.mkdir(parents=True, exist_ok=True)
    return isolated_var


# ──────────────────────────────────────────────────────────────────────────────
# HTTP surface
# ──────────────────────────────────────────────────────────────────────────────
class TestAppSurface:
    def test_openapi_http_surface_is_exactly_the_expected_pairs(self):
        paths = app_module.app.openapi()["paths"]

        surface = {(path, method) for path, operations in paths.items() for method in operations if method in HTTP_METHODS}

        assert surface == EXPECTED_HTTP_SURFACE
        assert len(surface) == 31

    def test_same_surface_is_derived_from_the_app_routes(self):
        surface = set()
        for router in included_routers(app_module.app):
            surface |= route_pairs(router)

        assert surface == EXPECTED_HTTP_SURFACE

    @pytest.mark.parametrize(
        "router_module, expected",
        [
            (health_router, {("/health", "get")}),
            (
                auth_router,
                {
                    ("/auth/setup-status", "get"),
                    ("/auth/setup", "post"),
                    ("/auth/login", "post"),
                    ("/auth/logout", "post"),
                    ("/auth/me", "get"),
                    ("/auth/password/change", "post"),
                    ("/auth/password/reset", "post"),
                    ("/auth/recovery-code/regenerate", "post"),
                },
            ),
            (
                admin_router,
                {
                    ("/admin/users", "get"),
                    ("/admin/users", "post"),
                    ("/admin/users/{user_id}", "patch"),
                    ("/admin/users/{user_id}/revoke-sessions", "post"),
                },
            ),
            (
                shortlister_router,
                {
                    ("/shortlister/run", "post"),
                    ("/shortlister/stream", "get"),
                    ("/shortlister/status", "get"),
                    ("/shortlister/download", "get"),
                },
            ),
            (
                linkedin_router,
                {
                    ("/linkedin/run", "post"),
                    ("/linkedin/stream", "get"),
                    ("/linkedin/status", "get"),
                    ("/linkedin/files", "get"),
                    ("/linkedin/download/{filename}", "get"),
                    ("/linkedin/decision-makers", "get"),
                },
            ),
            (
                hunter_router,
                {
                    ("/hunter/find-email", "post"),
                    ("/hunter/smart-enrich", "post"),
                    ("/hunter/store-email", "post"),
                    ("/hunter/email-count", "get"),
                },
            ),
            (
                exports_router,
                {
                    ("/export/consolidated", "get"),
                    ("/export/list", "get"),
                    ("/export/download/{filename}", "get"),
                    ("/reset", "post"),
                },
            ),
        ],
    )
    def test_each_domain_router_exposes_its_own_paths(self, router_module, expected):
        assert route_pairs(router_module.router) == expected

    def test_websocket_paths_are_included_routers(self):
        assert websocket_paths(app_module.app) == {"/ws/visualizer": "ws_visualizer"}
        assert websocket_paths(app_module.create_app()) == {"/ws/visualizer": "ws_visualizer"}
        assert [route.path for route in ws_router.router.routes] == ["/ws/visualizer"]

    def test_openapi_does_not_leak_websocket_paths(self):
        assert "/ws/logs" not in app_module.app.openapi()["paths"]
        assert "/ws/visualizer" not in app_module.app.openapi()["paths"]

    def test_create_app_returns_a_fresh_app_with_cors_configured(self):
        fresh = app_module.create_app()

        assert fresh is not app_module.app
        assert fresh.title == "Agent Pipeline API"
        assert len(fresh.routes) == len(app_module.app.routes)

        cors = [middleware for middleware in fresh.user_middleware if middleware.cls is CORSMiddleware]
        assert len(cors) == 1
        assert cors[0].kwargs == {
            "allow_origins": config.CORS_ALLOWED_ORIGINS,
            "allow_credentials": True,
            "allow_methods": ["*"],
            "allow_headers": ["*"],
            "expose_headers": ["Content-Disposition"],
        }

    def test_module_level_app_has_cors_and_csrf_configured_too(self):
        cors = [middleware for middleware in app_module.app.user_middleware if middleware.cls is CORSMiddleware]

        assert len(cors) == 1
        assert cors[0].kwargs["allow_origins"] == config.CORS_ALLOWED_ORIGINS
        assert any(middleware.cls is OriginCheckMiddleware for middleware in app_module.app.user_middleware)

    @pytest.mark.asyncio
    async def test_lifespan_creates_the_runtime_directories(self, isolated_var):
        created = (
            config.DATA_DIR,
            config.EXPORTS_DIR,
            config.LOGS_DIR,
            config.SHORTLISTER_OUTPUT_DIR,
            config.SHORTLISTER_REPORTS_DIR,
            config.LINKEDIN_OUTPUT_DIR,
        )
        assert [path.exists() for path in created] == [False] * len(created)

        async with app_module.lifespan(app_module.app) as yielded:
            assert yielded is None

        assert [path.is_dir() for path in created] == [True] * len(created)


    @pytest.mark.asyncio
    async def test_lifespan_keeps_serving_when_the_session_purge_fails(self, isolated_var, monkeypatch, capsys):
        def failing_purge(self):
            raise SQLAlchemyError("database is locked")

        monkeypatch.setattr(app_module.AuthService, "purge_sessions", failing_purge)

        async with app_module.lifespan(app_module.app) as yielded:
            assert yielded is None

        assert "[WARN] Could not purge expired sessions: database is locked" in capsys.readouterr().out


# ──────────────────────────────────────────────────────────────────────────────
# Health + reset
# ──────────────────────────────────────────────────────────────────────────────
class TestHealthAndReset:
    @pytest.mark.asyncio
    async def test_health_returns_ok(self):
        assert await health_router.health() == {"status": "ok"}

    @pytest.mark.asyncio
    async def test_reset_clears_both_agent_states(self, api_state_reset):
        api_state.shortlister_state.status = "done"
        api_state.shortlister_state.user_query = "indian it companies"
        api_state.shortlister_state.extracted_location = "India"
        api_state.linkedin_state.status = "error"
        api_state.linkedin_state.error = "boom"
        api_state.linkedin_state.current_company = "Acme Corp"

        assert await exports_router.reset_all() == {"status": "reset"}

        assert api_state.shortlister_state.status == "idle"
        assert api_state.shortlister_state.user_query == ""
        assert api_state.shortlister_state.extracted_location == ""
        assert api_state.linkedin_state.status == "idle"
        assert api_state.linkedin_state.error is None
        assert api_state.linkedin_state.current_company is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("running", ["shortlister", "linkedin"])
    async def test_reset_is_refused_while_a_run_is_in_progress(self, api_state_reset, running):
        busy = getattr(api_state, f"{running}_state")
        busy.status = "running"
        busy.user_query = "keep me"
        busy.log_buffer.append("a line")

        with pytest.raises(HTTPException) as exc_info:
            await exports_router.reset_all()

        assert exc_info.value.status_code == 409
        assert exc_info.value.detail == "A run is in progress. Wait for it to finish before resetting."
        assert busy.status == "running"
        assert busy.user_query == "keep me"
        assert busy.log_buffer == ["a line"]


# ──────────────────────────────────────────────────────────────────────────────
# LinkedIn Finder routes
# ──────────────────────────────────────────────────────────────────────────────
class TestLinkedInRoutes:
    @pytest.mark.asyncio
    async def test_run_rejects_a_second_concurrent_run(self, api_state_reset):
        api_state.linkedin_state.status = "running"
        background = BackgroundTasks()

        with pytest.raises(HTTPException) as exc_info:
            await linkedin_router.run_linkedin(LinkedInRequest(companies=[COMPANY_DICT]), background)

        assert exc_info.value.status_code == 409
        assert exc_info.value.detail == "LinkedIn Finder is already running"
        assert background.tasks == []

    @pytest.mark.asyncio
    async def test_run_needs_a_shortlister_run_on_screen(self, api_state_reset):
        background = BackgroundTasks()

        with pytest.raises(HTTPException) as exc_info:
            await linkedin_router.run_linkedin(LinkedInRequest(companies=[COMPANY_DICT]), background)

        assert exc_info.value.status_code == 409
        assert exc_info.value.detail == LINKEDIN_NEEDS_A_RUN
        assert background.tasks == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("shortlister_status", ["running", "done", "error"])
    async def test_run_resets_state_and_schedules_the_background_task(self, api_state_reset, shortlister_status):
        # The LinkedIn step may run in parallel with the shortlister run on screen.
        api_state.shortlister_state.run_id = "session-1"
        api_state.shortlister_state.status = shortlister_status
        api_state.linkedin_state.status = "done"
        api_state.linkedin_state.error = "old error"
        api_state.linkedin_state.completed_count = 4
        api_state.linkedin_state.current_company = "Old Co"
        background = BackgroundTasks()

        request = LinkedInRequest(companies=[COMPANY_DICT], concurrency=3)
        result = await linkedin_router.run_linkedin(request, background)

        assert result == {"status": "started", "concurrency": 3}
        assert api_state.linkedin_state.status == "idle"
        assert api_state.linkedin_state.error is None
        assert api_state.linkedin_state.completed_count == 0
        assert api_state.linkedin_state.current_company is None

        assert len(background.tasks) == 1
        task = background.tasks[0]
        assert task.func is runner_module.run_linkedin_bg
        assert task.args == ([COMPANY_DICT], "session-1", 3)
        assert task.kwargs == {}

    @pytest.mark.asyncio
    async def test_status_reports_the_current_state(self, api_state_reset):
        api_state.linkedin_state.status = "running"
        api_state.linkedin_state.current_company = "Acme Corp"
        api_state.linkedin_state.active_companies = ["Acme Corp", "Beta Ltd"]
        api_state.linkedin_state.completed_count = 1
        api_state.linkedin_state.total_count = 2
        api_state.linkedin_state.error = None

        assert await linkedin_router.linkedin_status() == {
            "status": "running",
            "current_company": "Acme Corp",
            "active_companies": ["Acme Corp", "Beta Ltd"],
            "completed_count": 1,
            "total_count": 2,
            "error": None,
        }

    @pytest.mark.asyncio
    async def test_stream_returns_an_event_source_response(self, api_state_reset):
        response = await linkedin_router.linkedin_stream(FakeRequest())

        assert isinstance(response, EventSourceResponse)
        assert response.status_code == 200
        assert response.media_type == "text/event-stream"

    @pytest.mark.asyncio
    async def test_files_returns_empty_when_output_dir_is_missing(self, isolated_var):
        assert config.LINKEDIN_OUTPUT_DIR.exists() is False

        assert await linkedin_router.linkedin_files() == {"files": []}

    @pytest.mark.asyncio
    async def test_files_lists_only_xlsx_sorted_by_mtime_desc(self, runtime_dirs):
        output_dir = config.LINKEDIN_OUTPUT_DIR
        older = output_dir / "contacts_Acme.xlsx"
        newer = output_dir / "contacts_Beta.xlsx"
        older.write_bytes(b"a")
        newer.write_bytes(b"bb")
        (output_dir / "~$contacts_Acme.xlsx").write_bytes(b"lock file")
        (output_dir / "notes.txt").write_text("ignored", encoding="utf-8")
        now = time.time()
        os.utime(older, (now - 600, now - 600))
        os.utime(newer, (now, now))

        result = await linkedin_router.linkedin_files()

        assert [entry["filename"] for entry in result["files"]] == ["contacts_Beta.xlsx", "contacts_Acme.xlsx"]
        assert result["files"][0] == {
            "filename": "contacts_Beta.xlsx",
            "size_bytes": 2,
            "mtime": pytest.approx(newer.stat().st_mtime),
            "download_url": "/linkedin/download/contacts_Beta.xlsx",
        }
        assert result["files"][1]["size_bytes"] == 1

    @pytest.mark.asyncio
    async def test_download_returns_the_file_and_sanitizes_the_name(self, runtime_dirs):
        target = config.LINKEDIN_OUTPUT_DIR / "contacts_Acme.xlsx"
        target.write_bytes(b"xlsx-bytes")

        response = await linkedin_router.linkedin_download_file("contacts_Acme.xlsx")

        assert isinstance(response, FileResponse)
        assert Path(response.path) == target
        assert response.filename == "contacts_Acme.xlsx"
        assert response.media_type == linkedin_router.XLSX_MEDIA_TYPE

        traversed = await linkedin_router.linkedin_download_file("../contacts_Acme.xlsx")
        assert Path(traversed.path) == target

    @pytest.mark.asyncio
    @pytest.mark.parametrize("name", ["notes.txt", "agent_state_x.json", "folder.xlsx", ".."])
    async def test_download_refuses_non_xlsx_files_and_directories(self, runtime_dirs, name):
        (config.LINKEDIN_OUTPUT_DIR / "notes.txt").write_text("secret", encoding="utf-8")
        (config.LINKEDIN_OUTPUT_DIR / "agent_state_x.json").write_text("{}", encoding="utf-8")
        (config.LINKEDIN_OUTPUT_DIR / "folder.xlsx").mkdir()

        with pytest.raises(HTTPException) as exc_info:
            await linkedin_router.linkedin_download_file(name)

        assert exc_info.value.status_code == 404

    @pytest.mark.asyncio
    async def test_download_missing_file_raises_404(self, runtime_dirs):
        with pytest.raises(HTTPException) as exc_info:
            await linkedin_router.linkedin_download_file("nope.xlsx")

        assert exc_info.value.status_code == 404
        assert exc_info.value.detail == "File 'nope.xlsx' not found"

    @pytest.mark.asyncio
    async def test_decision_makers_workbook_parsing_runs_off_the_event_loop(self, monkeypatch):
        threads = []
        monkeypatch.setattr(
            linkedin_router, "get_all_decision_makers", lambda: threads.append(threading.get_ident()) or []
        )

        await linkedin_router.get_decision_makers()

        assert threads and threads[0] != threading.get_ident()

    @pytest.mark.asyncio
    async def test_decision_makers_endpoint_wraps_the_parser_output(self, monkeypatch):
        monkeypatch.setattr(linkedin_router, "get_all_decision_makers", lambda: [{"id": "dm-1", "name": "Jane Doe"}])

        assert await linkedin_router.get_decision_makers() == {
            "decision_makers": [{"id": "dm-1", "name": "Jane Doe"}],
            "total": 1,
        }

        monkeypatch.setattr(linkedin_router, "get_all_decision_makers", lambda: [])

        assert await linkedin_router.get_decision_makers() == {"decision_makers": [], "total": 0}


# ──────────────────────────────────────────────────────────────────────────────
# Shortlister routes
# ──────────────────────────────────────────────────────────────────────────────
class TestShortlisterRoutes:
    @pytest.mark.asyncio
    async def test_run_rejects_a_second_concurrent_run(self, api_state_reset):
        api_state.shortlister_state.status = "running"
        background = BackgroundTasks()

        with pytest.raises(HTTPException) as exc_info:
            await shortlister_router.run_shortlister(ShortlisterRequest(query="india"), background)

        assert exc_info.value.status_code == 409
        assert exc_info.value.detail == "Shortlister is already running"
        assert background.tasks == []

    @pytest.mark.asyncio
    async def test_run_resets_state_and_starts_a_visualizer_run(self, api_state_reset, monkeypatch, db_run):
        user = SimpleNamespace(id=db_run.user_id)
        api_state.shortlister_state.status = "done"
        api_state.shortlister_state.error = "old error"
        started = {}

        async def fake_begin_run(run_id, log_path):
            started["run_id"] = run_id
            started["log_path"] = log_path

        monkeypatch.setattr(shortlister_router.visualizer_broker, "begin_run", fake_begin_run)
        background = BackgroundTasks()

        result = await shortlister_router.run_shortlister(
            ShortlisterRequest(query="indian it companies"), background, user
        )

        assert result["status"] == "started"
        run_id = result["run_id"]
        assert re.fullmatch(r"session-\d{8}-\d{6}-[0-9a-f]{6}", run_id)
        # The agents write their JSONL to config.LOG_DIR (which LOG_DIR may override), so tail that.
        assert started == {"run_id": run_id, "log_path": Path(config.LOG_DIR) / f"run_{run_id}.jsonl"}
        assert api_state.shortlister_state.status == "idle"
        assert api_state.shortlister_state.error is None
        assert api_state.shortlister_state.run_id == run_id
        with session_scope() as db:
            run = db.get(Run, run_id)
            assert (run.user_id, run.query, run.status) == (user.id, "indian it companies", "running")
            assert run.updated_by == user.id

        assert len(background.tasks) == 1
        task = background.tasks[0]
        assert task.func is runner_module.run_shortlister_bg
        assert task.args == ("indian it companies", run_id)

    @pytest.mark.asyncio
    async def test_run_tails_the_directory_the_agents_actually_write_to(
        self, api_state_reset, monkeypatch, isolated_var, db_run
    ):
        custom = isolated_var / "custom-agent-logs"
        monkeypatch.setattr(config, "LOG_DIR", str(custom))
        started = {}

        async def fake_begin_run(run_id, log_path):
            started["log_path"] = log_path

        monkeypatch.setattr(shortlister_router.visualizer_broker, "begin_run", fake_begin_run)

        result = await shortlister_router.run_shortlister(
            ShortlisterRequest(query="q"), BackgroundTasks(), SimpleNamespace(id=db_run.user_id)
        )

        assert started["log_path"] == custom / f"run_{result['run_id']}.jsonl"

    @pytest.mark.asyncio
    async def test_a_relative_log_dir_resolves_against_the_repo_root_like_the_agents(
        self, api_state_reset, monkeypatch, isolated_var, db_run
    ):
        # Agents run with cwd = ROOT_DIR, so a relative LOG_DIR is relative to the repo root.
        monkeypatch.setattr(config, "LOG_DIR", "rel-logs")
        monkeypatch.setattr(config, "ROOT_DIR", isolated_var)
        started = {}

        async def fake_begin_run(run_id, log_path):
            started["log_path"] = log_path

        monkeypatch.setattr(shortlister_router.visualizer_broker, "begin_run", fake_begin_run)

        result = await shortlister_router.run_shortlister(
            ShortlisterRequest(query="q"), BackgroundTasks(), SimpleNamespace(id=db_run.user_id)
        )

        assert started["log_path"] == isolated_var / "rel-logs" / f"run_{result['run_id']}.jsonl"

    @pytest.mark.asyncio
    async def test_status_reports_the_exact_payload(self, api_state_reset):
        api_state.shortlister_state.status = "done"
        api_state.shortlister_state.last_excel = "C:/tmp/report.xlsx"
        api_state.shortlister_state.companies = [{"company_name": "Acme Corp"}]
        api_state.shortlister_state.error = None

        assert await shortlister_router.shortlister_status() == {
            "status": "done",
            "excel_path": "C:/tmp/report.xlsx",
            "companies": [{"company_name": "Acme Corp"}],
            "error": None,
        }

    @pytest.mark.asyncio
    async def test_stream_returns_an_event_source_response(self, api_state_reset):
        response = await shortlister_router.shortlister_stream(FakeRequest())

        assert isinstance(response, EventSourceResponse)
        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_download_requires_an_existing_excel(self, api_state_reset, runtime_dirs):
        api_state.shortlister_state.last_excel = None

        with pytest.raises(HTTPException) as exc_info:
            await shortlister_router.shortlister_download()

        assert exc_info.value.status_code == 404
        assert exc_info.value.detail == "No Excel file available yet"

        missing = config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_missing.xlsx"
        api_state.shortlister_state.last_excel = str(missing)

        with pytest.raises(HTTPException) as missing_exc:
            await shortlister_router.shortlister_download()

        assert missing_exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_download_serves_the_recorded_excel(self, api_state_reset, runtime_dirs):
        report = config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_2024.xlsx"
        report.write_bytes(b"report-bytes")
        api_state.shortlister_state.last_excel = str(report)

        response = await shortlister_router.shortlister_download()

        assert isinstance(response, FileResponse)
        assert Path(response.path) == report
        assert response.filename == "report_consolidated_2024.xlsx"


# ──────────────────────────────────────────────────────────────────────────────
# Hunter routes
# ──────────────────────────────────────────────────────────────────────────────
class TestHunterRoutes:
    @pytest.mark.asyncio
    async def test_find_email_rejects_a_blank_linkedin_url(self):
        for blank in ("", "   "):
            with pytest.raises(HTTPException) as exc_info:
                await hunter_router.hunter_find_email(HunterEmailRequest(linkedin_url=blank))

            assert exc_info.value.status_code == 400
            assert exc_info.value.detail == "LinkedIn URL or handle is required"

    @pytest.mark.asyncio
    async def test_find_email_delegates_to_hunter_with_stripped_input(self, monkeypatch):
        calls = []
        saved = []
        payload = {"data": {"email": "jane@acme.com", "score": 95, "verification": {"status": "valid"}}}
        monkeypatch.setattr(hunter_router, "_save_emails", lambda user_id, found: saved.append((user_id, found)))

        def fake_find_email_by_linkedin(**kwargs):
            calls.append(kwargs)
            return payload

        monkeypatch.setattr(hunter_router, "find_email_by_linkedin", fake_find_email_by_linkedin)

        request = HunterEmailRequest(
            linkedin_url="  https://linkedin.com/in/janedoe  ",
            first_name="Jane",
            last_name="Doe",
            full_name="Jane Doe",
            domain="acme.com",
            company="Acme Corp",
        )

        assert await hunter_router.hunter_find_email(request, SimpleNamespace(id="user-1")) == payload
        assert saved == [("user-1", [("https://linkedin.com/in/janedoe", "acme.com", "jane@acme.com", "valid")])]
        assert calls == [
            {
                "linkedin_input": "https://linkedin.com/in/janedoe",
                "first_name": "Jane",
                "last_name": "Doe",
                "full_name": "Jane Doe",
                "domain": "acme.com",
                "company": "Acme Corp",
            }
        ]

    @pytest.mark.asyncio
    async def test_find_email_maps_value_error_to_400_and_others_to_500(self, monkeypatch):
        def raising(error):
            def _raise(**kwargs):
                raise error

            return _raise

        monkeypatch.setattr(hunter_router, "find_email_by_linkedin", raising(ValueError("bad handle")))
        with pytest.raises(HTTPException) as value_exc:
            await hunter_router.hunter_find_email(HunterEmailRequest(linkedin_url="handle"))

        assert value_exc.value.status_code == 400
        assert value_exc.value.detail == "bad handle"

        monkeypatch.setattr(hunter_router, "find_email_by_linkedin", raising(RuntimeError("hunter exploded")))
        with pytest.raises(HTTPException) as runtime_exc:
            await hunter_router.hunter_find_email(HunterEmailRequest(linkedin_url="handle"))

        assert runtime_exc.value.status_code == 500
        assert runtime_exc.value.detail == "Hunter API error: hunter exploded"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "hunter_reply, expected_detail",
        [
            ({"errors": [{"id": "authentication_failed", "code": 401, "details": "Invalid API key"}]}, "Invalid API key"),
            ({"errors": [{"id": "too_many_requests", "code": 429}]}, "too_many_requests"),
            ({"errors": "plain text failure"}, "plain text failure"),
        ],
    )
    async def test_find_email_turns_hunter_errors_into_502_never_401(self, monkeypatch, hunter_reply, expected_detail):
        monkeypatch.setattr(hunter_router, "find_email_by_linkedin", lambda **kwargs: hunter_reply)

        with pytest.raises(HTTPException) as exc_info:
            await hunter_router.hunter_find_email(HunterEmailRequest(linkedin_url="janedoe"))

        assert exc_info.value.status_code == 502
        assert exc_info.value.detail == expected_detail

    @pytest.mark.asyncio
    async def test_find_email_passes_through_a_successful_non_error_body(self, monkeypatch):
        reply = {"status_code": 200, "data": {"email": None}}
        monkeypatch.setattr(hunter_router, "find_email_by_linkedin", lambda **kwargs: reply)

        assert await hunter_router.hunter_find_email(HunterEmailRequest(linkedin_url="janedoe")) == reply

    @pytest.mark.asyncio
    async def test_find_email_passes_through_a_reply_that_is_not_an_object(self, monkeypatch):
        monkeypatch.setattr(hunter_router, "find_email_by_linkedin", lambda **kwargs: ["unexpected", "list"])

        assert await hunter_router.hunter_find_email(HunterEmailRequest(linkedin_url="janedoe")) == [
            "unexpected",
            "list",
        ]

    @pytest.mark.asyncio
    async def test_find_email_scrubs_api_keys_out_of_the_500_detail(self, monkeypatch):
        def raising(**kwargs):
            raise RuntimeError("404 for url: https://api.hunter.io/v2/email-finder?linkedin_handle=x&api_key=SECRETKEY123")

        monkeypatch.setattr(hunter_router, "find_email_by_linkedin", raising)

        with pytest.raises(HTTPException) as exc_info:
            await hunter_router.hunter_find_email(HunterEmailRequest(linkedin_url="janedoe"))

        assert exc_info.value.status_code == 500
        assert "SECRETKEY123" not in exc_info.value.detail
        assert "api_key=***" in exc_info.value.detail

    @pytest.mark.asyncio
    async def test_email_count_endpoint_reports_an_unknown_count_as_null(self, monkeypatch):
        monkeypatch.setattr(hunter_router, "hunter_email_count", lambda domain: None)

        assert await hunter_router.hunter_email_count_endpoint("acme.com") == {"domain": "acme.com", "count": None}

    @pytest.mark.asyncio
    async def test_smart_enrich_does_not_call_an_unknown_count_empty(self, monkeypatch, api_state_reset):
        finder_calls = []
        counts = {"acme.com": 5, "down.com": None, "": None}
        monkeypatch.setattr(hunter_router, "hunter_email_count", lambda domain: counts[domain])
        monkeypatch.setattr(
            hunter_router,
            "find_email_by_linkedin",
            lambda **kwargs: finder_calls.append(kwargs["full_name"]) or {"data": {"email": "a@acme.com", "score": 9}},
        )
        monkeypatch.setattr(hunter_router, "_save_emails", lambda *args: None)
        request = HunterSmartEnrichRequest(
            decision_makers=[
                {"id": "dm-1", "name": "Jane", "linkedin_url": "https://linkedin.com/in/jane",
                 "company_name": "Acme", "company_website": "https://acme.com"},
                {"id": "dm-2", "name": "Down Person", "linkedin_url": "https://linkedin.com/in/down",
                 "company_name": "Down Co", "company_website": "https://down.com"},
                {"id": "dm-3", "name": "Nowebsite Person", "linkedin_url": "https://linkedin.com/in/nw",
                 "company_name": "Nowebsite Co", "company_website": ""},
            ]
        )

        result = await hunter_router.hunter_smart_enrich(request, SimpleNamespace(id="user-1"))

        assert finder_calls == ["Jane"]
        assert [entry["id"] for entry in result["enriched"]] == ["dm-1"]
        assert result["no_indexed_dm_ids"] == []
        assert result["skipped_companies"] == []
        assert result["unchecked_companies"] == ["Down Co", "Nowebsite Co"]

    @pytest.mark.asyncio
    async def test_smart_enrich_lists_every_company_without_a_website(self, monkeypatch, api_state_reset):
        monkeypatch.setattr(hunter_router, "hunter_email_count", lambda domain: None)
        request = HunterSmartEnrichRequest(
            decision_makers=[
                {"id": f"dm-{i}", "name": f"P{i}", "linkedin_url": "", "company_name": name, "company_website": ""}
                for i, name in enumerate(["Alpha Ltd", "Beta Ltd", "Alpha Ltd", "Gamma Ltd"])
            ]
        )

        result = await hunter_router.hunter_smart_enrich(request)

        assert result["unchecked_companies"] == ["Alpha Ltd", "Beta Ltd", "Gamma Ltd"]

    @pytest.mark.asyncio
    async def test_smart_enrich_never_prints_the_api_key_from_a_finder_error(self, monkeypatch, capsys, api_state_reset):
        monkeypatch.setattr(hunter_router, "hunter_email_count", lambda domain: 5)

        def raising(**kwargs):
            raise RuntimeError("Max retries exceeded with url: /v2/email-finder?linkedin_handle=x&api_key=SECRETKEY123")

        monkeypatch.setattr(hunter_router, "find_email_by_linkedin", raising)
        request = HunterSmartEnrichRequest(
            decision_makers=[{"id": "dm-1", "name": "Jane", "linkedin_url": "https://linkedin.com/in/jane",
                              "company_name": "Acme", "company_website": "https://acme.com"}]
        )

        await hunter_router.hunter_smart_enrich(request)

        out = capsys.readouterr().out
        assert "Error for Jane" in out
        assert "SECRETKEY123" not in out

    @pytest.mark.asyncio
    async def test_email_count_endpoint_returns_the_domain_and_count(self, monkeypatch):
        seen = []

        def fake_count(domain):
            seen.append(domain)
            return 42

        monkeypatch.setattr(hunter_router, "hunter_email_count", fake_count)

        assert await hunter_router.hunter_email_count_endpoint("acme.com") == {"domain": "acme.com", "count": 42}
        assert seen == ["acme.com"]

    @pytest.mark.asyncio
    async def test_store_email_rejects_blanks_and_stores_trimmed_keys(self, api_state_reset):
        with pytest.raises(HTTPException) as exc_info:
            await hunter_router.store_email(StoreEmailRequest(company_name="Acme", dm_name="Jane", email="   "))

        assert exc_info.value.status_code == 400
        assert exc_info.value.detail == "email must not be empty"

        # The response is unchanged for the dashboard; find-email / smart-enrich already saved the email.
        stored = await hunter_router.store_email(
            StoreEmailRequest(company_name="  Acme Corp ", dm_name=" Jane Doe ", email=" jane@acme.com ")
        )

        assert stored == {"stored": True, "key": "  Acme Corp  /  Jane Doe "}

    @pytest.mark.asyncio
    async def test_smart_enrich_groups_skips_caps_and_reports_metadata(self, monkeypatch, api_state_reset):
        counts = {"acme.com": 12, "zero.com": 0, "cap.com": 30, "boom.com": 4}
        emails = {
            "Jane Doe": "jane@acme.com",
            "Joe Roe": "joe@acme.com",
            "Cap One": "one@cap.com",
            "Cap Two": "two@cap.com",
            "Cap Three": "three@cap.com",
            "Cap Four": "four@cap.com",
            "Explode": RuntimeError("hunter blew up"),
        }

        def fake_email_count(domain):
            return counts.get(domain, 0)

        def fake_find_email_by_linkedin(**kwargs):
            match = emails.get(kwargs.get("full_name"))
            if isinstance(match, Exception):
                raise match
            if match is None:
                return {"data": None}
            return {"data": {"email": match, "score": 90}}

        monkeypatch.setattr(hunter_router, "hunter_email_count", fake_email_count)
        monkeypatch.setattr(hunter_router, "find_email_by_linkedin", fake_find_email_by_linkedin)
        monkeypatch.setattr(hunter_router, "_save_emails", lambda *args: None)

        request = HunterSmartEnrichRequest(
            decision_makers=[
                {
                    "id": "dm-1",
                    "name": "Jane Doe",
                    "linkedin_url": "https://linkedin.com/in/janedoe",
                    "company_name": "Acme Corp",
                    "company_website": "https://acme.com",
                },
                {
                    "id": "dm-2",
                    "name": "Joe Roe",
                    "linkedin_url": "https://linkedin.com/in/joeroe",
                    "company_name": "Acme Corp",
                    "company_website": "https://acme.com/about",
                },
                {
                    "id": "dm-3",
                    "name": "No LinkedIn",
                    "company_name": "Acme Corp",
                    "company_website": "https://acme.com",
                },
                {
                    "id": "dm-4",
                    "name": "Skipped Person",
                    "linkedin_url": "https://linkedin.com/in/skipped",
                    "company_name": "Zero Co",
                    "company_website": "https://zero.com",
                },
                {
                    "id": "dm-5",
                    "name": "Cap One",
                    "linkedin_url": "https://linkedin.com/in/capone",
                    "company_name": "Cap Co",
                    "company_website": "https://cap.com",
                },
                {
                    "id": "dm-6",
                    "name": "Cap Two",
                    "linkedin_url": "https://linkedin.com/in/captwo",
                    "company_name": "Cap Co",
                    "company_website": "https://cap.com",
                },
                {
                    "id": "dm-7",
                    "name": "Cap Three",
                    "linkedin_url": "https://linkedin.com/in/capthree",
                    "company_name": "Cap Co",
                    "company_website": "https://cap.com",
                },
                {
                    "id": "dm-8",
                    "name": "Cap Four",
                    "linkedin_url": "https://linkedin.com/in/capfour",
                    "company_name": "Cap Co",
                    "company_website": "https://cap.com",
                },
                {
                    "id": "dm-9",
                    "name": "Explode",
                    "linkedin_url": "https://linkedin.com/in/explode",
                    "company_name": "Boom Co",
                    "company_website": "https://boom.com",
                },
                {
                    "id": "dm-10",
                    "name": "No Email Person",
                    "linkedin_url": "https://linkedin.com/in/noemail",
                    "company_name": "Boom Co",
                    "company_website": "https://boom.com",
                },
            ]
        )

        result = await hunter_router.hunter_smart_enrich(request, SimpleNamespace(id="user-1"))

        assert [entry["id"] for entry in result["enriched"]] == ["dm-1", "dm-2", "dm-5", "dm-6", "dm-7"]
        assert result["enriched"][0] == {
            "id": "dm-1",
            "email": "jane@acme.com",
            "score": 90,
            "raw": {"data": {"email": "jane@acme.com", "score": 90}},
        }
        assert result["no_indexed_dm_ids"] == ["dm-4"]
        assert result["skipped_companies"] == ["Zero Co"]
        assert result["stopped_at_cap_companies"] == ["Cap Co"]
        assert result["total_emails_found"] == 5


# ──────────────────────────────────────────────────────────────────────────────
# Export routes
# ──────────────────────────────────────────────────────────────────────────────
class TestExportRoutes:
    @pytest.mark.asyncio
    async def test_list_exports_returns_empty_when_the_dir_is_missing(self, isolated_var):
        assert config.EXPORTS_DIR.exists() is False

        assert await exports_router.list_exports() == {"files": []}

    @pytest.mark.asyncio
    async def test_list_exports_returns_sorted_metadata(self, runtime_dirs):
        export = config.EXPORTS_DIR / "export_2024-05-01_10-00-00.xlsx"
        export.write_bytes(b"xy")
        (config.EXPORTS_DIR / "not_an_export.xlsx").write_bytes(b"x")
        (config.EXPORTS_DIR / "~$export_2024-05-01_10-00-00.xlsx").write_bytes(b"x")

        result = await exports_router.list_exports()

        assert [entry["filename"] for entry in result["files"]] == ["export_2024-05-01_10-00-00.xlsx"]
        assert result["files"][0] == {
            "filename": "export_2024-05-01_10-00-00.xlsx",
            "size_bytes": 2,
            "mtime": pytest.approx(export.stat().st_mtime),
            "download_url": "/export/download/export_2024-05-01_10-00-00.xlsx",
        }

    @pytest.mark.asyncio
    async def test_download_export_404s_and_then_serves_the_file(self, runtime_dirs):
        with pytest.raises(HTTPException) as exc_info:
            await exports_router.download_export("missing.xlsx")

        assert exc_info.value.status_code == 404
        assert exc_info.value.detail == "Export 'missing.xlsx' not found"

        export = config.EXPORTS_DIR / "export_2024-05-01_10-00-00.xlsx"
        export.write_bytes(b"bytes")

        response = await exports_router.download_export("export_2024-05-01_10-00-00.xlsx")

        assert isinstance(response, FileResponse)
        assert Path(response.path) == export
        assert response.media_type == exports_router.XLSX_MEDIA_TYPE

    @pytest.mark.asyncio
    @pytest.mark.parametrize("name", ["..", ".", "notes.txt", "folder.xlsx"])
    async def test_download_export_refuses_directories_and_non_xlsx_files(self, runtime_dirs, name):
        (config.EXPORTS_DIR / "notes.txt").write_text("secret", encoding="utf-8")
        (config.EXPORTS_DIR / "folder.xlsx").mkdir()

        with pytest.raises(HTTPException) as exc_info:
            await exports_router.download_export(name)

        assert exc_info.value.status_code == 404

    @pytest.mark.asyncio
    async def test_consolidated_export_reads_the_database_off_the_event_loop(
        self, api_state_reset, runtime_dirs, monkeypatch
    ):
        threads = []
        monkeypatch.setattr(
            exports_router, "_export_data", lambda run_id: threads.append(threading.get_ident()) or ([], [], {})
        )
        monkeypatch.setattr(exports_router, "build_export_xlsx", lambda *args: b"x")

        await exports_router.export_consolidated()

        assert threads and threads[0] != threading.get_ident()

    @pytest.mark.asyncio
    async def test_consolidated_export_defaults_the_location_to_india(self, api_state_reset, runtime_dirs, monkeypatch):
        api_state.shortlister_state.extracted_location = ""
        seen = []
        monkeypatch.setattr(
            exports_router, "build_export_xlsx", lambda companies, location, dms, emails: seen.append(location) or b"x"
        )

        await exports_router.export_consolidated()

        assert seen == ["India"]

    @pytest.mark.asyncio
    async def test_consolidated_export_streams_the_workbook_and_saves_a_copy(
        self, api_state_reset, db_run, monkeypatch
    ):
        config.EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        with session_scope() as db:
            repo.leads.save_shortlister_results(db, "run-1", [{
                "name": "Acme Corp", "website": "https://acme.com", "industry": "Tech",
                "revenue_ttm": 5000000000.0, "employee_count": 120, "location": "",
                "decision_makers": [
                    {"name": "Jane Doe", "position": "CEO", "linkedin_url": "https://linkedin.com/in/jane"},
                ],
            }])
            repo.leads.record_email(
                db, linkedin_url="https://linkedin.com/in/jane", domain="acme.com",
                email="jane@acme.com", verification_status="valid",
            )
        api_state.shortlister_state.run_id = "run-1"
        api_state.shortlister_state.extracted_location = "India"

        calls = []

        def fake_build_export_xlsx(companies, location, decision_makers, email_store):
            calls.append((companies, location, decision_makers, email_store))
            return b"xlsx-payload"

        monkeypatch.setattr(exports_router, "build_export_xlsx", fake_build_export_xlsx)

        response = await exports_router.export_consolidated()

        assert isinstance(response, StreamingResponse)
        assert response.media_type == exports_router.XLSX_MEDIA_TYPE
        disposition = response.headers["content-disposition"]
        assert re.fullmatch(r'attachment; filename="export_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.xlsx"', disposition)

        assert calls == [
            (
                [{
                    "company_name": "Acme Corp", "industry": "Tech", "revenue": "5000000000", "location": "",
                    "website": "https://acme.com", "summary": "", "employees": "120", "linkedin_url": "",
                }],
                "India",
                [{
                    "company_name": "Acme Corp", "company_website": "https://acme.com", "company_linkedin": "",
                    "location": "", "name": "Jane Doe", "position": "CEO",
                    "linkedin_url": "https://linkedin.com/in/jane",
                }],
                {("acme corp", "jane doe"): "jane@acme.com"},
            )
        ]

        saved = list(config.EXPORTS_DIR.glob("export_*.xlsx"))
        assert len(saved) == 1
        assert saved[0].read_bytes() == b"xlsx-payload"
        assert disposition.endswith(f'filename="{saved[0].name}"')

    @pytest.mark.asyncio
    async def test_consolidated_export_survives_a_disk_write_failure(
        self, api_state_reset, runtime_dirs, monkeypatch
    ):
        def exploding_write_bytes(self, data):
            raise OSError("read-only filesystem")

        monkeypatch.setattr(exports_router, "build_export_xlsx", lambda *args, **kwargs: b"payload")
        monkeypatch.setattr(Path, "write_bytes", exploding_write_bytes)

        response = await exports_router.export_consolidated()

        assert isinstance(response, StreamingResponse)
        assert list(config.EXPORTS_DIR.glob("export_*.xlsx")) == []

    @pytest.mark.asyncio
    async def test_consolidated_export_maps_failures_to_500(self, api_state_reset, runtime_dirs, monkeypatch):
        def exploding_build(*args, **kwargs):
            raise RuntimeError("openpyxl exploded")

        monkeypatch.setattr(exports_router, "build_export_xlsx", exploding_build)

        with pytest.raises(HTTPException) as exc_info:
            await exports_router.export_consolidated()

        assert exc_info.value.status_code == 500
        assert exc_info.value.detail == "Export generation failed: openpyxl exploded"

    @pytest.mark.asyncio
    async def test_consolidated_export_without_a_run_on_screen_is_empty(self, api_state_reset, runtime_dirs, monkeypatch):
        calls = []
        monkeypatch.setattr(exports_router, "build_export_xlsx", lambda *args: calls.append(args) or b"x")

        await exports_router.export_consolidated()

        assert calls == [([], "India", [], {})]

    def test_db_company_rows_match_the_old_excel_round_trip(self, db_run, api_state_reset):
        """Same company cells as reading the shortlister's own report back (numbers stay text)."""
        from leadgen.api.parsers import parse_shortlister_excel
        from leadgen.core.exporters.report import export_excel

        verified = [
            {"name": "Acme", "industry": "Tech", "revenue_ttm": 123456789.12, "employee_count": 1200,
             "location": "Mumbai", "business_summary": "Makes things.", "website": "https://www.acme.com",
             "linkedin_verified": "https://www.linkedin.com/company/acme", "linkedin_confirmed": True},
            {"name": "Beta", "industry": "Chem", "revenue_ttm": 5000000000.0, "employee_count": None,
             "location": "", "business_summary": "", "website": "https://beta.in",
             "linkedin_verified": "NOT FOUND", "linkedin_confirmed": False},
            {"name": "Gamma", "industry": "Pharma", "revenue_ttm": 0, "employee_count": 0,
             "location": "Pune", "business_summary": "Medicines.", "website": "https://gamma.co.in/",
             "linkedin_verified": "https://www.linkedin.com/company/gamma", "linkedin_confirmed": True},
            {"name": "Delta", "industry": "Banks", "revenue_ttm": 1.2345678901234567e18, "employee_count": 77,
             "location": "Delhi", "business_summary": "Loans.", "website": "https://delta.com",
             "linkedin_verified": "https://www.linkedin.com/company/delta", "linkedin_confirmed": True},
        ]
        old = parse_shortlister_excel(export_excel(verified, "roundtrip"))
        with session_scope() as db:
            repo.leads.save_shortlister_results(db, "run-1", verified)

        new, _, _ = exports_router._export_data("run-1")

        keys = list(new[0])
        assert [{key: company[key] for key in keys} for company in old] == new
