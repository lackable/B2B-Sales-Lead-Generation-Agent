"""Hermetic unit tests for the Shortlister verification subgraph (verifier.py)."""

import uuid

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from leadgen.agents.shortlister import verifier
from leadgen.agents.shortlister.verifier import (
    _emit,
    _extract_company_name_from_research_state,
    compress_verifier_research,
    execute_tool_safely,
    verifier_researcher,
    verifier_researcher_tools,
)
from leadgen.core.telemetry.registry import get_logger, register_logger


class CapturingLogger:
    """Minimal structured logger that records every emitted event."""

    def __init__(self):
        self.events = []

    def event(self, event_type, data, *, level=None, component=None):
        self.events.append({"event_type": event_type, "data": dict(data), "level": level, "component": component})


@pytest.fixture
def capture_events():
    capture = CapturingLogger()
    previous = get_logger()
    register_logger(capture)
    try:
        yield capture
    finally:
        register_logger(previous)


class _FakeTool:
    def __init__(self, name, result=None, error=None):
        self.name = name
        self._result = result
        self._error = error
        self.calls = []

    async def ainvoke(self, args, config):
        self.calls.append(args)
        if self._error is not None:
            raise self._error
        return self._result


def _events(capture, event_type):
    return [event["data"] for event in capture.events if event["event_type"] == event_type]


# ── _emit ─────────────────────────────────────────────────────────────────────


def test_emit_swallows_logger_errors():
    class _BoomLogger:
        def event(self, *args, **kwargs):
            raise RuntimeError("logger exploded")

    previous = get_logger()
    register_logger(_BoomLogger())
    try:
        _emit("tool_start", {"tool_name": "x"})  # must not raise
    finally:
        register_logger(previous)


def test_emit_swallows_failures_of_the_event_pipeline(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("event pipeline down")

    monkeypatch.setattr("leadgen.core.telemetry.registry.emit_event", boom)

    _emit("tool_start", {"tool_name": "x"})  # must not raise


def test_extract_research_topic_field_does_not_read_the_next_line_for_an_empty_value():
    state = {"research_topic": "Company Name: Acme\nOfficial Website:\nCompany Description: Widgets"}

    assert verifier._extract_research_topic_field(state, "Official Website") == ""
    assert verifier._extract_research_topic_field(state, "Company Description") == "Widgets"


# ── _extract_company_name_from_research_state ─────────────────────────────────


def test_extract_company_name_from_research_state_present():
    state = {"research_topic": "Company Name: Acme Corp\nOfficial Website: https://acme.com"}

    assert _extract_company_name_from_research_state(state) == "Acme Corp"


def test_extract_company_name_from_research_state_absent():
    assert _extract_company_name_from_research_state({"research_topic": "no name here"}) == ""
    assert _extract_company_name_from_research_state({}) == ""


# ── execute_tool_safely ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_execute_tool_safely_success_returns_tool_result():
    tool = _FakeTool("search", result="TOOL-RESULT")

    result = await execute_tool_safely(tool, {"q": "acme"}, {"configurable": {}}, company_name="Acme")

    assert result == "TOOL-RESULT"
    assert tool.calls == [{"q": "acme"}]


@pytest.mark.asyncio
async def test_execute_tool_safely_non_connection_error_returns_error_string():
    tool = _FakeTool("search", error=ValueError("bad arguments"))

    result = await execute_tool_safely(tool, {}, {"configurable": {}})

    assert result == "Error executing tool: bad arguments"
    assert len(tool.calls) == 1


@pytest.mark.asyncio
async def test_execute_tool_safely_error_text_never_carries_the_mcp_token(capture_events):
    tool = _FakeTool("search", error=ValueError("400 Bad Request for url 'https://mcp.example.com/mcp?token=BD-SECRET'"))

    result = await execute_tool_safely(tool, {}, {"configurable": {}})

    assert "BD-SECRET" not in result
    assert capture_events.events, "expected tool events to be emitted"
    assert "BD-SECRET" not in str(capture_events.events)


@pytest.mark.asyncio
async def test_execute_tool_safely_connection_error_reconnects(monkeypatch):
    from leadgen.core.clients import bright_data

    reset_calls = []

    async def fake_reset():
        reset_calls.append(True)

    fresh_tool = _FakeTool("search", result="FRESH-RESULT")
    refresh_kwargs = {}

    async def fake_get_search_only_tools(*args, **kwargs):
        refresh_kwargs.update(kwargs)
        return [fresh_tool]

    monkeypatch.setattr(bright_data, "reset_bright_data_tools", fake_reset)
    monkeypatch.setattr(bright_data, "get_search_only_tools", fake_get_search_only_tools)

    tool = _FakeTool("search", error=ConnectionError("connection reset by peer"))

    result = await execute_tool_safely(tool, {"a": 1}, {"configurable": {}}, company_name="Acme")

    assert result == "FRESH-RESULT"
    assert reset_calls == [True]
    assert refresh_kwargs.get("force_refresh") is True
    assert refresh_kwargs.get("initial_backoff") == 0.1
    assert fresh_tool.calls == [{"a": 1}]


@pytest.mark.asyncio
async def test_execute_tool_safely_exhausted_retries_returns_error(monkeypatch):
    from leadgen.core.clients import bright_data

    async def fake_reset():
        return None

    async def fake_get_search_only_tools(*args, **kwargs):
        return []

    monkeypatch.setattr(bright_data, "reset_bright_data_tools", fake_reset)
    monkeypatch.setattr(bright_data, "get_search_only_tools", fake_get_search_only_tools)

    tool = _FakeTool("search", error=Exception("connection timed out"))

    result = await execute_tool_safely(tool, {}, {"configurable": {}}, max_retries=2)

    assert result == "Error executing tool: connection timed out"
    assert len(tool.calls) == 2


@pytest.mark.asyncio
async def test_execute_tool_safely_pairs_tool_start_and_tool_end_by_callback_run_id(capture_events):
    tool = _FakeTool("search", result="TOOL-RESULT")

    await execute_tool_safely(tool, {}, {"configurable": {}}, company_name="Acme")

    start = _events(capture_events, "tool_start")[0]
    end = _events(capture_events, "tool_end")[0]
    assert uuid.UUID(start["callback_run_id"])
    assert end["callback_run_id"] == start["callback_run_id"]


@pytest.mark.asyncio
async def test_execute_tool_safely_tool_error_carries_the_same_callback_run_id(capture_events):
    tool = _FakeTool("search", error=ValueError("bad arguments"))

    await execute_tool_safely(tool, {}, {"configurable": {}}, company_name="Acme")

    start = _events(capture_events, "tool_start")[0]
    error = _events(capture_events, "tool_error")[0]
    assert error["callback_run_id"] == start["callback_run_id"]
    assert _events(capture_events, "tool_end") == []


@pytest.mark.asyncio
async def test_execute_tool_safely_reconnected_tool_end_keeps_the_callback_run_id(monkeypatch, capture_events):
    from leadgen.core.clients import bright_data

    async def fake_reset():
        return None

    async def fake_get_search_only_tools(*args, **kwargs):
        return [_FakeTool("search", result="FRESH-RESULT")]

    monkeypatch.setattr(bright_data, "reset_bright_data_tools", fake_reset)
    monkeypatch.setattr(bright_data, "get_search_only_tools", fake_get_search_only_tools)

    await execute_tool_safely(
        _FakeTool("search", error=ConnectionError("connection reset")), {}, {"configurable": {}}, company_name="Acme"
    )

    start = _events(capture_events, "tool_start")[0]
    end = _events(capture_events, "tool_end")[0]
    assert end["reconnected"] is True
    assert end["callback_run_id"] == start["callback_run_id"]


@pytest.mark.asyncio
async def test_execute_tool_safely_reconnect_failure_is_reported_and_retried(monkeypatch, capture_events):
    from leadgen.core.clients import bright_data

    async def fake_reset():
        return None

    async def failing_get_search_only_tools(*args, **kwargs):
        raise RuntimeError("MCP still down")

    monkeypatch.setattr(bright_data, "reset_bright_data_tools", fake_reset)
    monkeypatch.setattr(bright_data, "get_search_only_tools", failing_get_search_only_tools)
    tool = _FakeTool("search", error=ConnectionError("connection reset"))

    result = await execute_tool_safely(tool, {}, {"configurable": {}}, max_retries=2)

    assert result == "Error executing tool: connection reset"
    assert len(tool.calls) == 2
    mcp_errors = [data["error"] for data in _events(capture_events, "mcp_error")]
    assert "MCP still down" in mcp_errors


@pytest.mark.asyncio
@pytest.mark.parametrize("max_retries", [0, -1])
async def test_execute_tool_safely_without_attempts_returns_the_error_string_shape(capture_events, max_retries):
    tool = _FakeTool("search", result="never reached")

    result = await execute_tool_safely(tool, {}, {"configurable": {}}, max_retries=max_retries)

    assert isinstance(result, str)
    assert result.startswith("Error executing tool: ")
    assert tool.calls == []
    # the tool_start that was emitted is closed, not left dangling
    start = _events(capture_events, "tool_start")[0]
    assert _events(capture_events, "tool_error")[0]["callback_run_id"] == start["callback_run_id"]


@pytest.mark.asyncio
async def test_execute_tool_safely_tool_without_name_is_handled():
    class _NoNameTool:
        async def ainvoke(self, args, config):
            return "OK"

    result = await execute_tool_safely(_NoNameTool(), {}, {"configurable": {}})

    assert result == "OK"


# ── verifier_researcher ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_verifier_researcher_appends_response_and_increments(monkeypatch):
    async def fake_search_tools(*args, **kwargs):
        return []

    monkeypatch.setattr(verifier, "get_search_only_tools", fake_search_tools)

    response = AIMessage(content="researcher response")
    captured = {}

    async def fake_invoke(model_or_factory, input_data, *args, **kwargs):
        captured["messages"] = input_data
        return response

    monkeypatch.setattr(verifier, "invoke_model_with_rate_limit_retry", fake_invoke)

    state = {"researcher_messages": [HumanMessage(content="hi")], "tool_call_iterations": 2}

    cmd = await verifier_researcher(state, {"configurable": {}})

    assert cmd.goto == "verifier_researcher_tools"
    assert cmd.update["researcher_messages"] == [response]
    assert cmd.update["tool_call_iterations"] == 3
    assert captured["messages"][0].type == "system"
    assert captured["messages"][-1].content == "hi"


@pytest.mark.asyncio
async def test_verifier_researcher_fills_every_prompt_placeholder(monkeypatch):
    class _SearchTool:
        name = "search_engine"
        description = "Search the web and return result snippets."

    async def fake_search_tools(*args, **kwargs):
        return [_SearchTool()]

    monkeypatch.setattr(verifier, "get_search_only_tools", fake_search_tools)
    captured = {}

    async def fake_invoke(model_or_factory, input_data, *args, **kwargs):
        captured["messages"] = input_data
        return AIMessage(content="r")

    monkeypatch.setattr(verifier, "invoke_model_with_rate_limit_retry", fake_invoke)
    state = {
        "researcher_messages": [HumanMessage(content="hi")],
        "research_topic": (
            "Search Official LinkedIn for Candidate Company (1 Company Per Run):\n"
            "- Company Name: Acme Corp\n"
            "- Official Website: https://acme.example\n"
            "- Company Description: We make anvils.\n\n"
            "Instructions: do it"
        ),
    }

    await verifier_researcher(state, {"configurable": {"verifier_model": "my-secret-model-name"}})

    prompt = captured["messages"][0].content
    assert "- Company Name: Acme Corp" in prompt
    assert "- Company Website: https://acme.example" in prompt
    assert "- Company Description: We make anvils." in prompt
    # the tools section lists the tools, not the model name
    assert "search_engine: Search the web and return result snippets." in prompt
    assert "think_tool" in prompt
    assert "my-secret-model-name" not in prompt
    assert "{company_name}" not in prompt and "{website}" not in prompt and "{description}" not in prompt
    assert "{mcp_prompt}" not in prompt


@pytest.mark.asyncio
async def test_verifier_researcher_model_factory_binds_tools_for_the_given_deployment(monkeypatch):
    async def fake_search_tools(*args, **kwargs):
        return []

    monkeypatch.setattr(verifier, "get_search_only_tools", fake_search_tools)
    built = []

    class _Model:
        def bind_tools(self, tools):
            built.append(("bind_tools", [t.name for t in tools]))
            return self

        def with_retry(self, **kwargs):
            built.append(("with_retry", kwargs))
            return self

    def fake_get_chat_model(deployment_name=None, **kwargs):
        built.append(("get_chat_model", deployment_name))
        return _Model()

    monkeypatch.setattr(verifier, "get_chat_model", fake_get_chat_model)

    async def fake_invoke(model_or_factory, input_data, *args, **kwargs):
        model_or_factory("dep-Z")
        return AIMessage(content="r")

    monkeypatch.setattr(verifier, "invoke_model_with_rate_limit_retry", fake_invoke)

    await verifier_researcher({"researcher_messages": []}, {"configurable": {"max_structured_output_retries": 4}})

    assert built == [
        ("get_chat_model", "dep-Z"),
        ("bind_tools", ["think_tool"]),
        ("with_retry", {"stop_after_attempt": 4}),
    ]


# ── verifier_researcher_tools ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_verifier_researcher_tools_handles_all_tool_call_ids(monkeypatch):
    async def _no_search_tools(*args, **kwargs):
        # Bright Data MCP is not needed to exercise the tool_call_id bookkeeping
        return []

    monkeypatch.setattr(verifier, "get_search_only_tools", _no_search_tools)
    ai_msg = AIMessage(
        content="",
        tool_calls=[
            {"name": "think_tool", "args": {"reflection": "evaluating site..."}, "id": "call_think_res_1"},
            {"name": "unknown_tool", "args": {}, "id": "call_unk_res_1"},
        ]
    )

    state = {
        "researcher_messages": [ai_msg],
        "tool_call_iterations": 0,
        "research_topic": "test topic",
        "compressed_research": "",
        "raw_notes": []
    }

    config = {
        "configurable": {
            "max_react_tool_calls": 5
        }
    }

    cmd = await verifier_researcher_tools(state, config)

    researcher_msgs = cmd.update.get("researcher_messages", [])
    returned_ids = {msg.tool_call_id for msg in researcher_msgs if isinstance(msg, ToolMessage)}

    expected_ids = {"call_think_res_1", "call_unk_res_1"}
    assert returned_ids == expected_ids, f"Expected {expected_ids}, got {returned_ids}"


@pytest.mark.asyncio
async def test_verifier_researcher_tools_runs_search_tools_and_loops_back(monkeypatch):
    search = _FakeTool("web_search", result="SNIPPETS")

    async def fake_search_tools(*args, **kwargs):
        return [search]

    monkeypatch.setattr(verifier, "get_search_only_tools", fake_search_tools)
    ai_msg = AIMessage(content="", tool_calls=[{"name": "web_search", "args": {"q": "acme"}, "id": "s1"}])
    state = {
        "researcher_messages": [ai_msg],
        "tool_call_iterations": 0,
        "research_topic": "Company Name: Acme Corp",
    }

    cmd = await verifier_researcher_tools(state, {"configurable": {"max_react_tool_calls": 10}})

    assert cmd.goto == "verifier_researcher"
    assert search.calls == [{"q": "acme"}]
    assert cmd.update["researcher_messages"][0].content == "SNIPPETS"


@pytest.mark.asyncio
async def test_verifier_researcher_tools_no_messages_goes_to_compress():
    cmd = await verifier_researcher_tools({"researcher_messages": []}, {"configurable": {}})

    assert cmd.goto == "compress_verifier_research"


@pytest.mark.asyncio
async def test_verifier_researcher_tools_no_tool_calls_goes_to_compress():
    ai_msg = AIMessage(content="no tools requested", tool_calls=[])

    cmd = await verifier_researcher_tools({"researcher_messages": [ai_msg]}, {"configurable": {}})

    assert cmd.goto == "compress_verifier_research"


@pytest.mark.asyncio
async def test_verifier_researcher_tools_exceeded_max_react_goes_to_compress(monkeypatch):
    async def fake_search_tools(*args, **kwargs):
        return []

    monkeypatch.setattr(verifier, "get_search_only_tools", fake_search_tools)
    ai_msg = AIMessage(content="", tool_calls=[{"name": "think_tool", "args": {"reflection": "r"}, "id": "c1"}])
    state = {"researcher_messages": [ai_msg], "tool_call_iterations": 5}

    cmd = await verifier_researcher_tools(state, {"configurable": {"max_react_tool_calls": 5}})

    assert cmd.goto == "compress_verifier_research"
    msgs = cmd.update["researcher_messages"]
    assert isinstance(msgs[0], ToolMessage)
    assert msgs[0].tool_call_id == "c1"
    assert msgs[0].content == "Reflection recorded: r"


@pytest.mark.asyncio
async def test_verifier_researcher_tools_research_complete_goes_to_compress(monkeypatch):
    async def fake_search_tools(*args, **kwargs):
        return []

    monkeypatch.setattr(verifier, "get_search_only_tools", fake_search_tools)
    ai_msg = AIMessage(content="", tool_calls=[{"name": "ResearchComplete", "args": {}, "id": "rc1"}])
    state = {"researcher_messages": [ai_msg], "tool_call_iterations": 0}

    cmd = await verifier_researcher_tools(state, {"configurable": {"max_react_tool_calls": 10}})

    assert cmd.goto == "compress_verifier_research"
    msgs = cmd.update["researcher_messages"]
    assert msgs[0].content == "Research complete."
    assert msgs[0].tool_call_id == "rc1"


@pytest.mark.asyncio
async def test_verifier_researcher_tools_unknown_tool_placeholder_content(monkeypatch):
    async def fake_search_tools(*args, **kwargs):
        return []

    monkeypatch.setattr(verifier, "get_search_only_tools", fake_search_tools)
    ai_msg = AIMessage(content="", tool_calls=[{"name": "mystery_tool", "args": {}, "id": "u1"}])
    state = {"researcher_messages": [ai_msg], "tool_call_iterations": 0}

    cmd = await verifier_researcher_tools(state, {"configurable": {"max_react_tool_calls": 10}})

    assert cmd.goto == "verifier_researcher"
    msgs = cmd.update["researcher_messages"]
    assert msgs[0].content == "Executed tool mystery_tool"
    assert msgs[0].name == "mystery_tool"
    assert msgs[0].tool_call_id == "u1"


# ── compress_verifier_research ────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_compress_verifier_research_returns_compressed_and_raw_notes(monkeypatch):
    class _Response:
        content = "COMPRESSED"

    async def fake_invoke(model_or_factory, messages, *args, **kwargs):
        return _Response()

    monkeypatch.setattr(verifier, "invoke_model_with_rate_limit_retry", fake_invoke)

    state = {
        "researcher_messages": [
            AIMessage(content="ai note"),
            ToolMessage(content="tool note", tool_call_id="1"),
        ],
    }

    result = await compress_verifier_research(state, {"configurable": {}})

    assert result["compressed_research"] == "COMPRESSED"
    assert result["raw_notes"] == ["ai note\ntool note"]


@pytest.mark.asyncio
async def test_compress_verifier_research_model_error_returns_error_string(monkeypatch):
    async def fake_invoke(model_or_factory, messages, *args, **kwargs):
        raise RuntimeError("llm down")

    monkeypatch.setattr(verifier, "invoke_model_with_rate_limit_retry", fake_invoke)

    state = {"researcher_messages": [AIMessage(content="ai note")]}

    result = await compress_verifier_research(state, {"configurable": {}})

    assert result["compressed_research"] == "Error synthesizing research: llm down"
    assert result["raw_notes"] == []
