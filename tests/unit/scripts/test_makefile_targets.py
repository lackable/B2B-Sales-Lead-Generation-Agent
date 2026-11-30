"""The Makefile's ``install`` target must build the project virtualenv before installing into it."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.skipif(shutil.which("make") is None, reason="make is not installed")


def _dry_run(target, *args):
    completed = subprocess.run(
        ["make", "-n", "--no-print-directory", "-C", str(ROOT), target, *args],
        capture_output=True, text=True, timeout=30, check=True,
    )
    return [line for line in completed.stdout.splitlines() if line.strip()]


def test_install_creates_the_venv_then_installs_into_it():
    commands = _dry_run("install", "PY=mypython", "VENV=.venv-test", "OS=")

    assert commands == [
        "mypython -m venv .venv-test",
        '.venv-test/bin/python -m pip install -e ".[dev]"',
    ]


def test_install_follows_the_venv_override():
    commands = _dry_run("install", "VENV=custom-env", "OS=")

    assert commands[0].endswith("-m venv custom-env")
    assert commands[1].startswith("custom-env/bin/python -m pip install")
