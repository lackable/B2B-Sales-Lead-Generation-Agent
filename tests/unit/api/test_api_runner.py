"""Unit tests for ``leadgen.api.runner`` — broadcast/sentinel fan-out, subprocess
streaming, report discovery, the background runners and the SSE generator."""

import asyncio
import os
import subprocess
import sys
import time
from unittest.mock import AsyncMock

import pytest
from openpyxl import Workbook

from leadgen import config
from leadgen.api import runner
from leadgen.api.runner import (
    broadcast,
    make_sse_generator,
    newest_shortlister_report,
    run_linkedin_bg,
    run_shortlister_bg,
    send_sentinel,
    stream_subprocess,
)
from leadgen.api.state import AgentState, linkedin_state, shortlister_state
from leadgen.db.models import Run
from leadgen.db.repositories.runs import SAVE_FAILED_EXIT_CODE, SAVE_FAILED_MESSAGE
from leadgen.db.session import session_scope

SHORTLISTER_HEADERS = [
    "Company Name", "Ticker", "Industry", "Revenue (TTM)", "Net Income (TTM)",
    "Employee Count", "Location", "Business Summary", "Website",
    "LinkedIn (Verified)", "LinkedIn Confirmed?",
]

SHORTLISTER_ROW = [
    "Acme Ltd", "ACME", "Tech", 1000, 100, 50, "Mumbai", "Summary",
    "https://acmecorp.com", "linkedin.com/company/acme", True,
]


class FakeRequest:
    async def is_disconnected(self):
        return False


def _touch(path, mtime=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


def _run_row(run_id="run-1"):
    with session_scope() as db:
        run = db.get(Run, run_id)
        return run.status, run.error


def _write_report(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    for ci, header in enumerate(SHORTLISTER_HEADERS, 1):
        ws.cell(row=1, column=ci, value=header)
    for ci, value in enumerate(SHORTLISTER_ROW, 1):
        ws.cell(row=2, column=ci, value=value)
    wb.save(path)
    return path


async def _collect(agen):
    return [item async for item in agen]


def _drain(queue_):
    items = []
    while not queue_.empty():
        items.append(queue_.get_nowait())
    return items


# ── broadcast ──────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_broadcast_buffers_and_delivers_to_subscribers(api_state_reset):
    state = AgentState()
    q = asyncio.Queue()
    state.log_queues.append(q)

    await broadcast(state, "hello world")

    assert state.log_buffer == ["hello world"]
    assert q.get_nowait() == "hello world"


@pytest.mark.asyncio
async def test_broadcast_removes_full_queue(api_state_reset):
    state = AgentState()
    full = asyncio.Queue(maxsize=1)
    full.put_nowait("occupied")
    state.log_queues.append(full)

    await broadcast(state, "line")

    assert full not in state.log_queues
    assert state.log_buffer == ["line"]


@pytest.mark.asyncio
async def test_broadcast_keeps_only_the_most_recent_lines(api_state_reset, monkeypatch):
    monkeypatch.setattr(runner, "LOG_BUFFER_MAX_LINES", 3)
    state = AgentState()

    for number in range(5):
        await broadcast(state, f"line {number}")

    assert state.log_buffer == ["line 2", "line 3", "line 4"]


# ── send_sentinel ──────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_send_sentinel_puts_none_into_every_queue(api_state_reset):
    state = AgentState()
    q1, q2 = asyncio.Queue(), asyncio.Queue()
    state.log_queues.extend([q1, q2])

    await send_sentinel(state)

    assert q1.get_nowait() is None
    assert q2.get_nowait() is None


@pytest.mark.asyncio
async def test_send_sentinel_ignores_full_queue(api_state_reset):
    state = AgentState()
    full = asyncio.Queue(maxsize=1)
    full.put_nowait("x")
    state.log_queues.append(full)

    await send_sentinel(state)

    assert full.get_nowait() == "x"


# ── stream_subprocess ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_stream_subprocess_collects_lines(api_state_reset):
    state = AgentState()
    rc = await stream_subprocess(
        state,
        [sys.executable, "-u", "-c", "print('alpha'); print('beta')"],
        config.ROOT_DIR,
    )
    assert rc == 0
    assert state.log_buffer == ["alpha", "beta"]


@pytest.mark.asyncio
async def test_stream_subprocess_applies_prefix(api_state_reset):
    state = AgentState()
    rc = await stream_subprocess(
        state,
        [sys.executable, "-u", "-c", "print('alpha'); print('beta')"],
        config.ROOT_DIR,
        prefix="X",
    )
    assert rc == 0
    assert state.log_buffer == ["[X] alpha", "[X] beta"]


@pytest.mark.asyncio
async def test_stream_subprocess_writes_stdin(api_state_reset):
    state = AgentState()
    rc = await stream_subprocess(
        state,
        [sys.executable, "-u", "-c", "import sys; print(sys.stdin.read().strip())"],
        config.ROOT_DIR,
        stdin_input="hello from stdin\n",
    )
    assert rc == 0
    assert state.log_buffer == ["hello from stdin"]


@pytest.mark.asyncio
async def test_stream_subprocess_does_not_inherit_stdin_when_no_input_is_given(api_state_reset, monkeypatch):
    seen = []
    real_popen = subprocess.Popen

    def spy(*args, **kwargs):
        seen.append(kwargs.get("stdin"))
        return real_popen(*args, **kwargs)

    monkeypatch.setattr(runner.subprocess, "Popen", spy)
    state = AgentState()

    rc = await asyncio.wait_for(
        stream_subprocess(
            state,
            [sys.executable, "-u", "-c", "import sys; print('stdin-empty' if sys.stdin.read() == '' else 'stdin-data')"],
            config.ROOT_DIR,
        ),
        timeout=20,
    )

    assert rc == 0
    assert seen == [subprocess.DEVNULL]
    assert state.log_buffer == ["stdin-empty"]


@pytest.mark.asyncio
async def test_stream_subprocess_scrubs_secrets_before_print_and_broadcast(api_state_reset, capsys):
    state = AgentState()
    q = asyncio.Queue()
    state.log_queues.append(q)
    code = "print('GET https://serpapi.com/search?q=x&api_key=SECRETKEY123 failed'); print('token=TOPSECRET ok')"

    rc = await stream_subprocess(state, [sys.executable, "-u", "-c", code], config.ROOT_DIR, prefix="Acme")

    expected = [
        "[Acme] GET https://serpapi.com/search?q=x&api_key=*** failed",
        "[Acme] token=*** ok",
    ]
    assert rc == 0
    assert state.log_buffer == expected
    assert _drain(q) == expected
    printed = capsys.readouterr().out
    assert "SECRETKEY123" not in printed and "TOPSECRET" not in printed
    assert "api_key=***" in printed


# ── newest_shortlister_report ──────────────────────────────────────────────────

def test_newest_shortlister_report_prefers_consolidated(isolated_var):
    out = config.SHORTLISTER_OUTPUT_DIR
    _touch(out / "report_2024.xlsx", mtime=3_000_000)
    consolidated = _touch(out / "report_consolidated_2020.xlsx", mtime=1_000_000)
    assert newest_shortlister_report() == consolidated


def test_newest_shortlister_report_none_for_missing_dir(isolated_var):
    assert newest_shortlister_report() is None


def test_newest_shortlister_report_ignores_temp_files(isolated_var):
    _touch(config.SHORTLISTER_OUTPUT_DIR / "~$report_consolidated_2020.xlsx")
    assert newest_shortlister_report() is None


# ── run_shortlister_bg ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_run_shortlister_bg_success(isolated_var, api_state_reset, monkeypatch, db_run):
    report = config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_run.xlsx"

    async def fake_stream(state, cmd, cwd, stdin_input=None, prefix=None, env_overrides=None):
        _write_report(report)  # the agent writes its report while it runs
        return 0

    monkeypatch.setattr(runner, "stream_subprocess", fake_stream)
    done = AsyncMock()
    monkeypatch.setattr(runner.visualizer_broker, "mark_process_done", done)

    q = asyncio.Queue()
    shortlister_state.log_queues.append(q)

    await run_shortlister_bg("top software companies", db_run.run_id)

    assert shortlister_state.status == "done"
    assert shortlister_state.user_query == "top software companies"
    assert shortlister_state.extracted_location == "India"
    assert shortlister_state.last_excel == str(report)
    assert [c["company_name"] for c in shortlister_state.companies] == ["Acme Ltd"]
    assert shortlister_state.error is None

    done.assert_awaited_once_with("run-1", "done", None)
    assert None in _drain(q)
    assert _run_row() == ("done", None)


@pytest.mark.asyncio
async def test_run_shortlister_bg_ignores_a_stale_report_from_an_earlier_run(isolated_var, api_state_reset, monkeypatch):
    stale = _write_report(config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_old.xlsx")
    an_hour_ago = time.time() - 3600
    os.utime(stale, (an_hour_ago, an_hour_ago))

    async def fake_stream(state, cmd, cwd, stdin_input=None, prefix=None, env_overrides=None):
        return 0  # the run produced nothing new

    monkeypatch.setattr(runner, "stream_subprocess", fake_stream)
    monkeypatch.setattr(runner.visualizer_broker, "mark_process_done", AsyncMock())

    await run_shortlister_bg("query", "run-stale")

    assert shortlister_state.last_excel is None
    assert shortlister_state.companies == []


@pytest.mark.asyncio
async def test_run_shortlister_bg_location_is_always_india(isolated_var, api_state_reset, monkeypatch):
    async def fake_stream(state, cmd, cwd, stdin_input=None, prefix=None, env_overrides=None):
        return 0

    monkeypatch.setattr(runner, "stream_subprocess", fake_stream)
    monkeypatch.setattr(runner.visualizer_broker, "mark_process_done", AsyncMock())

    await run_shortlister_bg("top industrial firms in Ukraine and the US", "run-loc")

    assert shortlister_state.extracted_location == "India"


@pytest.mark.asyncio
async def test_run_shortlister_bg_failure_sets_error(isolated_var, api_state_reset, monkeypatch, db_run):
    async def fake_stream(state, cmd, cwd, stdin_input=None, prefix=None, env_overrides=None):
        return 1

    monkeypatch.setattr(runner, "stream_subprocess", fake_stream)
    done = AsyncMock()
    monkeypatch.setattr(runner.visualizer_broker, "mark_process_done", done)

    await run_shortlister_bg("query", db_run.run_id)

    assert shortlister_state.status == "error"
    assert shortlister_state.error == "Process exited with code 1"
    done.assert_awaited_once_with("run-1", "error", "Process exited with code 1")
    assert _run_row() == ("error", "Process exited with code 1")


@pytest.mark.asyncio
async def test_run_shortlister_bg_reports_a_database_save_failure(isolated_var, api_state_reset, monkeypatch, db_run):
    async def fake_stream(state, cmd, cwd, stdin_input=None, prefix=None, env_overrides=None):
        assert env_overrides == {"PIPELINE_RUN_ID": "run-1"}
        return SAVE_FAILED_EXIT_CODE

    monkeypatch.setattr(runner, "stream_subprocess", fake_stream)
    monkeypatch.setattr(runner.visualizer_broker, "mark_process_done", AsyncMock())

    await run_shortlister_bg("query", db_run.run_id)

    assert shortlister_state.status == "error"
    assert shortlister_state.error == SAVE_FAILED_MESSAGE
    assert _run_row() == ("error", SAVE_FAILED_MESSAGE)


# ── run_linkedin_bg ────────────────────────────────────────────────────────────

def _company(name, linkedin="", website="", location="India"):
    return {"company_name": name, "linkedin_url": linkedin, "website": website, "location": location}


@pytest.mark.asyncio
async def test_run_linkedin_bg_builds_argv(api_state_reset, monkeypatch, db_run):
    calls = []

    async def fake_stream(state, cmd, cwd, stdin_input=None, prefix=None, env_overrides=None):
        assert env_overrides == {"PIPELINE_RUN_ID": "run-1"}  # contacts are saved under the shortlister run
        calls.append(cmd)
        return 0

    monkeypatch.setattr(runner, "stream_subprocess", fake_stream)

    companies = [
        _company("Acme", linkedin="https://linkedin.com/company/acme", website="https://acme.com"),
        _company("Beta", linkedin="NOT FOUND", website="https://beta.com"),
    ]
    await run_linkedin_bg(companies, db_run.run_id, concurrency=2)

    assert _run_row() == ("done", None)
    assert linkedin_state.status == "done"
    assert linkedin_state.total_count == 2
    assert linkedin_state.completed_count == 2
    assert linkedin_state.error is None

    acme = next(cmd for cmd in calls if "Acme" in cmd)
    assert "-m" in acme
    assert "leadgen.agents.linkedin_finder" in acme
    assert acme[acme.index("--company_name") + 1] == "Acme"
    assert acme[acme.index("--company_website") + 1] == "https://acme.com"
    assert acme[acme.index("--location") + 1] == "India"
    assert acme[acme.index("--company_linkedin") + 1] == "https://linkedin.com/company/acme"

    beta = next(cmd for cmd in calls if "Beta" in cmd)
    assert "--company_linkedin" not in beta
    assert beta[beta.index("--company_website") + 1] == "https://beta.com"


@pytest.mark.asyncio
async def test_run_linkedin_bg_uses_shortlister_location_fallback(api_state_reset, monkeypatch, db_run):
    calls = []

    async def fake_stream(state, cmd, cwd, stdin_input=None, prefix=None, env_overrides=None):
        calls.append(cmd)
        return 0

    monkeypatch.setattr(runner, "stream_subprocess", fake_stream)
    shortlister_state.extracted_location = "Canada"

    await run_linkedin_bg([{"company_name": "Acme", "website": ""}], db_run.run_id, concurrency=1)

    acme = next(cmd for cmd in calls if "Acme" in cmd)
    assert acme[acme.index("--location") + 1] == "Canada"


@pytest.mark.asyncio
async def test_run_linkedin_bg_all_failures_set_error(api_state_reset, monkeypatch, db_run):
    async def fake_stream(state, cmd, cwd, stdin_input=None, prefix=None, env_overrides=None):
        return 1

    monkeypatch.setattr(runner, "stream_subprocess", fake_stream)
    companies = [_company("Acme"), _company("Beta")]
    await run_linkedin_bg(companies, db_run.run_id, concurrency=1)

    assert linkedin_state.status == "error"
    assert linkedin_state.error == (
        "Completed with errors in 2 company(ies): 'Acme' (exit code 1), 'Beta' (exit code 1)"
    )
    assert linkedin_state.completed_count == 2


@pytest.mark.asyncio
async def test_run_linkedin_bg_partial_failure_is_done_with_error(api_state_reset, monkeypatch, db_run):
    async def fake_stream(state, cmd, cwd, stdin_input=None, prefix=None, env_overrides=None):
        return 0 if cmd[cmd.index("--company_name") + 1] == "Acme" else 1

    monkeypatch.setattr(runner, "stream_subprocess", fake_stream)
    companies = [_company("Acme"), _company("Beta")]
    await run_linkedin_bg(companies, db_run.run_id, concurrency=1)

    assert linkedin_state.status == "done"
    assert linkedin_state.error == "Completed with errors in 1 company(ies): 'Beta' (exit code 1)"
    assert linkedin_state.completed_count == 2
    assert _run_row() == ("done", linkedin_state.error)


@pytest.mark.asyncio
async def test_run_linkedin_bg_database_save_failure_fails_the_step(api_state_reset, monkeypatch, db_run):
    async def fake_stream(state, cmd, cwd, stdin_input=None, prefix=None, env_overrides=None):
        return 0 if cmd[cmd.index("--company_name") + 1] == "Acme" else SAVE_FAILED_EXIT_CODE

    monkeypatch.setattr(runner, "stream_subprocess", fake_stream)
    await run_linkedin_bg([_company("Acme"), _company("Beta")], db_run.run_id, concurrency=1)

    assert linkedin_state.status == "error"
    assert linkedin_state.error.startswith(f"{SAVE_FAILED_MESSAGE} Companies: Beta.")
    assert _run_row() == ("error", linkedin_state.error)


@pytest.mark.asyncio
async def test_parallel_steps_keep_the_run_running_until_both_finish(isolated_var, api_state_reset, monkeypatch, db_run):
    async def fake_stream(state, cmd, cwd, stdin_input=None, prefix=None, env_overrides=None):
        assert env_overrides == {"PIPELINE_RUN_ID": "run-1"}  # LinkedIn results attach to the running run
        return 0

    monkeypatch.setattr(runner, "stream_subprocess", fake_stream)
    monkeypatch.setattr(runner.visualizer_broker, "mark_process_done", AsyncMock())

    # The LinkedIn step finishes while the shortlister run is still going.
    shortlister_state.run_id, shortlister_state.status = "run-1", "running"
    await run_linkedin_bg([_company("Acme")], db_run.run_id, concurrency=1)
    assert linkedin_state.status == "done"
    assert _run_row() == ("running", None)

    # Then the shortlister finishes; and the other way round, the LinkedIn step outlives it.
    linkedin_state.run_id, linkedin_state.status = "run-1", "running"
    await run_shortlister_bg("query", db_run.run_id)
    assert _run_row() == ("running", None)

    linkedin_state.status = "idle"
    await run_shortlister_bg("query", db_run.run_id)
    assert _run_row() == ("done", None)


@pytest.mark.asyncio
async def test_run_linkedin_bg_respects_concurrency_semaphore(api_state_reset, monkeypatch, db_run):
    active = 0
    max_active = 0

    async def fake_stream(state, cmd, cwd, stdin_input=None, prefix=None, env_overrides=None):
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.02)
        active -= 1
        return 0

    monkeypatch.setattr(runner, "stream_subprocess", fake_stream)
    companies = [_company(f"C{i}") for i in range(4)]
    await run_linkedin_bg(companies, db_run.run_id, concurrency=1)

    assert max_active == 1
    assert linkedin_state.completed_count == 4
    assert linkedin_state.status == "done"
    assert linkedin_state.active_companies == []


# ── make_sse_generator ─────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_make_sse_generator_idle_yields_nothing(api_state_reset):
    state = AgentState()
    state.status = "idle"
    gen = make_sse_generator(state, FakeRequest())()
    assert [item async for item in gen] == []


@pytest.mark.asyncio
async def test_make_sse_generator_done_replays_buffer(api_state_reset):
    state = AgentState()
    state.status = "done"
    state.log_buffer.extend(["a", "b"])
    gen = make_sse_generator(state, FakeRequest())()
    assert [item async for item in gen] == [
        {"event": "log", "data": "a"},
        {"event": "log", "data": "b"},
        {"event": "done", "data": "done"},
    ]


@pytest.mark.asyncio
async def test_make_sse_generator_running_streams_live(api_state_reset):
    state = AgentState()
    state.status = "running"
    gen = make_sse_generator(state, FakeRequest())()

    async def pusher():
        await asyncio.sleep(0.01)
        await broadcast(state, "live-line")
        await send_sentinel(state)

    task = asyncio.create_task(pusher())
    items = [item async for item in gen]
    await task

    assert items == [
        {"event": "log", "data": "live-line"},
        {"event": "done", "data": "running"},
    ]
    with pytest.raises(StopAsyncIteration):
        await gen.__anext__()


@pytest.mark.asyncio
async def test_make_sse_generator_loses_and_duplicates_nothing_while_replaying(api_state_reset):
    state = AgentState()
    state.status = "running"
    state.log_buffer.extend(["a", "b"])
    gen = make_sse_generator(state, FakeRequest())()

    first = await gen.__anext__()
    # A line arriving while the client is still consuming the replay must show up exactly once.
    await broadcast(state, "c")
    await send_sentinel(state)
    rest = await asyncio.wait_for(_collect(gen), timeout=5)  # a lost sentinel would hang here forever

    assert [first] + rest == [
        {"event": "log", "data": "a"},
        {"event": "log", "data": "b"},
        {"event": "log", "data": "c"},
        {"event": "done", "data": "running"},
    ]
    assert state.log_queues == []


@pytest.mark.asyncio
async def test_make_sse_generator_unsubscribes_when_the_client_goes_away_mid_replay(api_state_reset):
    state = AgentState()
    state.status = "running"
    state.log_buffer.extend(["a", "b"])
    gen = make_sse_generator(state, FakeRequest())()

    await gen.__anext__()
    assert len(state.log_queues) == 1
    await gen.aclose()

    assert state.log_queues == []


@pytest.mark.asyncio
async def test_stream_subprocess_applies_env_overrides(api_state_reset):
    state = AgentState()
    code = "import os; print(os.environ['PIPELINE_RUN_ID'], os.environ['PYTHONUNBUFFERED'])"

    rc = await stream_subprocess(
        state, [sys.executable, "-c", code], config.ROOT_DIR, env_overrides={"PIPELINE_RUN_ID": "run-7"}
    )

    assert rc == 0
    assert state.log_buffer == ["run-7 1"]


@pytest.mark.asyncio
async def test_stream_subprocess_survives_a_child_that_never_reads_its_stdin(api_state_reset):
    state = AgentState()

    rc = await asyncio.wait_for(
        stream_subprocess(
            state, [sys.executable, "-c", "print('done')"], config.ROOT_DIR, stdin_input="x" * 5_000_000
        ),
        timeout=30,
    )

    assert rc == 0
    assert state.log_buffer == ["done"]


@pytest.mark.asyncio
async def test_run_shortlister_bg_reports_an_exception_from_the_subprocess_layer(
    isolated_var, api_state_reset, monkeypatch
):
    async def exploding_stream(state, cmd, cwd, stdin_input=None, prefix=None, env_overrides=None):
        raise RuntimeError("cannot spawn")

    monkeypatch.setattr(runner, "stream_subprocess", exploding_stream)
    done = AsyncMock()
    monkeypatch.setattr(runner.visualizer_broker, "mark_process_done", done)

    await run_shortlister_bg("query", "run-boom")

    assert shortlister_state.status == "error"
    assert shortlister_state.error == "cannot spawn"
    assert "[ERROR] cannot spawn" in shortlister_state.log_buffer
    done.assert_awaited_once_with("run-boom", "error", "cannot spawn")


@pytest.mark.asyncio
async def test_run_linkedin_bg_reports_a_worker_that_raises(api_state_reset, monkeypatch, db_run):
    async def exploding_stream(state, cmd, cwd, stdin_input=None, prefix=None, env_overrides=None):
        raise OSError("no such interpreter")

    monkeypatch.setattr(runner, "stream_subprocess", exploding_stream)

    await run_linkedin_bg([_company("Acme")], db_run.run_id, concurrency=1)

    assert linkedin_state.status == "error"
    assert linkedin_state.error == "Completed with errors in 1 company(ies): 'Acme' (no such interpreter)"
    assert "[Acme] ❌ Error: no such interpreter" in linkedin_state.log_buffer
    assert linkedin_state.completed_count == 1


@pytest.mark.asyncio
async def test_make_sse_generator_sends_a_ping_while_waiting(api_state_reset, monkeypatch):
    state = AgentState()
    state.status = "running"

    async def instant_timeout(awaitable, timeout):
        awaitable.close()
        raise asyncio.TimeoutError

    monkeypatch.setattr(runner.asyncio, "wait_for", instant_timeout)
    gen = make_sse_generator(state, FakeRequest())()

    assert await gen.__anext__() == {"event": "ping", "data": ""}
    await gen.aclose()
    assert state.log_queues == []


@pytest.mark.asyncio
async def test_make_sse_generator_stops_when_the_client_disconnects(api_state_reset):
    class Gone:
        async def is_disconnected(self):
            return True

    state = AgentState()
    state.status = "running"
    gen = make_sse_generator(state, Gone())()

    assert [item async for item in gen] == []
    assert state.log_queues == []
