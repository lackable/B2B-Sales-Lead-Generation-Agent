"""``python -m leadgen.agents.<agent>`` must reach each agent's ``cli.run`` (no pipeline is started here)."""

import asyncio
import runpy
import warnings

import pytest

from leadgen import config

AGENTS = ["leadgen.agents.shortlister", "leadgen.agents.linkedin_finder"]


@pytest.mark.parametrize("package", AGENTS)
def test_dash_m_entrypoint_calls_cli_run(monkeypatch, package):
    calls = []
    monkeypatch.setattr(f"{package}.cli.run", lambda: calls.append(package))

    runpy.run_module(package, run_name="__main__")

    assert calls == [package]


@pytest.mark.parametrize("package", AGENTS)
def test_running_the_cli_module_directly_starts_main_and_propagates_its_exit_code(monkeypatch, package):
    monkeypatch.setattr(config, "ensure_runtime_dirs", lambda: None)

    def failing_asyncio_run(coro):
        coro.close()  # the pipeline must never actually start here
        return 1

    monkeypatch.setattr(asyncio, "run", failing_asyncio_run)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # runpy: module already imported as a package member
        with pytest.raises(SystemExit) as excinfo:
            runpy.run_module(f"{package}.cli", run_name="__main__")

    assert excinfo.value.code == 1
