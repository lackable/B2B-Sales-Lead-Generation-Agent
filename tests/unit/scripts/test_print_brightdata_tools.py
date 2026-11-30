"""Unit tests for ``scripts/print_brightdata_tools.py`` — no network: the MCP client is faked."""

import importlib.util
from pathlib import Path

import pytest

from leadgen import config

_SCRIPT_PATH = Path(__file__).resolve().parents[3] / "scripts" / "print_brightdata_tools.py"
_spec = importlib.util.spec_from_file_location("leadgen_cli_print_brightdata_tools", _SCRIPT_PATH)
print_tools = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(print_tools)


class _Schema:
    def __init__(self, schema=None, error=None):
        self._schema = schema
        self._error = error

    def model_json_schema(self):
        if self._error:
            raise self._error
        return self._schema


class _Tool:
    def __init__(self, name, description, args_schema=None):
        self.name = name
        self.description = description
        self.args_schema = args_schema


def _install_fake_client(monkeypatch, tools):
    seen = {}

    class FakeClient:
        def __init__(self, servers):
            seen["servers"] = servers

        async def get_tools(self):
            return tools

    monkeypatch.setattr(print_tools, "MultiServerMCPClient", FakeClient)
    return seen


@pytest.mark.asyncio
async def test_main_connects_with_the_configured_url_and_the_shared_transport(monkeypatch, capsys):
    monkeypatch.setattr(config, "BRIGHT_DATA_MCP_URL", "https://mcp.example/sse")
    monkeypatch.setattr(config, "BRIGHT_DATA_API_KEY", "SECRET")
    seen = _install_fake_client(monkeypatch, [])

    await print_tools.main()

    assert seen["servers"] == {
        "bright_data": {
            "url": "https://mcp.example/sse?token=SECRET",
            "transport": "sse",
            "timeout": 600.0,
            "sse_read_timeout": 600.0,
        }
    }
    assert "Found 0 tools" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_main_requires_a_configured_endpoint(monkeypatch):
    monkeypatch.setattr(config, "BRIGHT_DATA_MCP_URL", None)
    monkeypatch.setattr(config, "BRIGHT_DATA_API_KEY", "SECRET")
    _install_fake_client(monkeypatch, [])

    with pytest.raises(RuntimeError, match="BRIGHT_DATA_MCP_URL"):
        await print_tools.main()


@pytest.mark.asyncio
async def test_main_prints_every_tool_with_its_arguments(monkeypatch, capsys):
    monkeypatch.setattr(config, "BRIGHT_DATA_MCP_URL", "https://mcp.example/sse")
    monkeypatch.setattr(config, "BRIGHT_DATA_API_KEY", "SECRET")
    schema = {"properties": {"query": {"type": "string"}, "count": {"type": "integer"}}, "required": ["query"]}
    _install_fake_client(monkeypatch, [
        _Tool("search_engine", "Search the web", _Schema(schema)),
        _Tool("broken_schema", "Bad schema", _Schema(error=ValueError("no schema"))),
        _Tool("no_schema", "No args"),
    ])

    await print_tools.main()

    out = capsys.readouterr().out
    assert "Found 3 tools" in out
    assert "Name        : search_engine" in out
    assert "Description : Search the web" in out
    assert "  \u2022 query (required) : string" in out
    assert "  \u2022 count : integer" in out
    assert "Could not parse schema: no schema" in out
    assert "Name        : no_schema" in out
    assert "Arguments:" in out
