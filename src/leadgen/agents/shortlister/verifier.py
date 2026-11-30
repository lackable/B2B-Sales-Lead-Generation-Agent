"""Researcher subgraph that finds a company's official LinkedIn page from web-search snippets."""

import asyncio
import re
import time
import uuid
from typing import Literal

from langchain_core.messages import (
    HumanMessage,
    SystemMessage,
    ToolMessage,
    filter_messages,
)
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from leadgen.agents.shortlister.configuration import Configuration
from leadgen.agents.shortlister.prompts import (
    compress_verifier_human_message,
    compress_verifier_system_prompt,
    verifier_researcher_prompt,
)
from leadgen.agents.shortlister.state import (
    ResearcherOutputState,
    ResearcherState,
)
from leadgen.core.clients.bright_data import get_search_only_tools
from leadgen.core.llm import (
    get_chat_model,
    invoke_model_with_rate_limit_retry,
    think_tool,
    truncate_tool_output,
)
from leadgen.core.telemetry.redact import scrub_secrets


def _emit(event_type: str, data: dict, component: str = "agents.shortlister.verifier", level: str = "info") -> None:
    """Emit a structured log event via the shared pipeline logger if available."""
    try:
        from leadgen.core.telemetry.registry import emit_event
        emit_event(event_type, data, level=level, component=component)
    except Exception:
        pass


def _extract_company_name_from_research_state(state: dict) -> str:
    topic = state.get("research_topic", "")
    match = re.search(r"Company Name:\s*(.+)", topic)
    if match:
        return match.group(1).strip()
    return ""

def _extract_research_topic_field(state: dict, label: str) -> str:
    match = re.search(rf"{label}:[ \t]*(.+)", state.get("research_topic", ""))
    return match.group(1).strip() if match else ""

async def execute_tool_safely(tool, args, config, company_name: str = "", max_retries: int = 3):
    tool_name = getattr(tool, "name", str(tool))
    tag = f"[Company: {company_name}] " if company_name else ""
    # The frontend pairs tool_start with tool_end/tool_error by callback_run_id (hand-emitted events must carry one).
    run_id = str(uuid.uuid4())
    _emit("tool_start", {"callback_run_id": run_id, "tool_name": tool_name, "company": company_name, "attempt": 1})
    t0 = time.time()
    for attempt in range(1, max_retries + 1):
        try:
            result = await tool.ainvoke(args, config)
            _emit("tool_end", {"callback_run_id": run_id, "tool_name": tool_name, "company": company_name, "latency_ms": int((time.time() - t0) * 1000)})
            return result
        except Exception as e:
            err_str = scrub_secrets(str(e))
            err_lower = err_str.lower()
            is_connection_error = any(kw in err_lower for kw in [
                "remoteprotocolerror", "server disconnected", "connection", "closed", 
                "reset", "timeout", "502", "503", "504", "post_writer", "sse", "httpcore", "httpx"
            ])
            
            if is_connection_error and attempt < max_retries:
                _emit("mcp_error", {"server": "bright_data", "tool": tool_name, "error": err_str, "attempt": attempt, "company": company_name}, level="warning")
                print(f"⚠️ {tag}Tool '{tool_name}' hit network error (attempt {attempt}/{max_retries}): {err_str}")
                from leadgen.core.clients.bright_data import get_search_only_tools, reset_bright_data_tools
                await reset_bright_data_tools()
                try:
                    fresh_tools = await get_search_only_tools(force_refresh=True, initial_backoff=0.1)
                    matching = [t for t in fresh_tools if getattr(t, 'name', '') == tool_name]
                    if matching:
                        tool = matching[0]
                        result = await tool.ainvoke(args, config)
                        _emit("tool_end", {"callback_run_id": run_id, "tool_name": tool_name, "company": company_name, "latency_ms": int((time.time() - t0) * 1000), "reconnected": True})
                        return result
                except Exception as re_err:
                    _emit("mcp_error", {"server": "bright_data", "error": scrub_secrets(str(re_err)), "attempt": attempt, "company": company_name}, level="warning")
            else:
                _emit("tool_error", {"callback_run_id": run_id, "tool_name": tool_name, "error": err_str, "company": company_name, "attempt": attempt}, level="error")
                return f"Error executing tool: {err_str}"
    err_str = f"'{tool_name}' was not run (max_retries={max_retries})"
    _emit("tool_error", {"callback_run_id": run_id, "tool_name": tool_name, "error": err_str, "company": company_name, "attempt": 0}, level="error")
    return f"Error executing tool: {err_str}"

# ----------------
# Researcher Node & Subgraph
# ----------------

async def verifier_researcher(state: ResearcherState, config: RunnableConfig) -> Command[Literal["verifier_researcher_tools"]]:
    configurable = Configuration.from_runnable_config(config)
    researcher_messages = state.get("researcher_messages", [])
    
    # Use search-only tools for verification
    search_tools = await get_search_only_tools()
    all_tools = search_tools + [think_tool]
    
    researcher_prompt = verifier_researcher_prompt.format(
        company_name=_extract_company_name_from_research_state(state),
        website=_extract_research_topic_field(state, "Official Website"),
        description=_extract_research_topic_field(state, "Company Description"),
        mcp_prompt="\n".join(f"- {t.name}: {getattr(t, 'description', '')}" for t in all_tools),
    )
    
    def research_model_fn(dep):
        return get_chat_model(dep).bind_tools(all_tools).with_retry(
            stop_after_attempt=configurable.max_structured_output_retries
        )
    
    messages = [SystemMessage(content=researcher_prompt)] + researcher_messages
    response = await invoke_model_with_rate_limit_retry(research_model_fn, messages)
    
    return Command(
        goto="verifier_researcher_tools",
        update={
            "researcher_messages": [response],
            "tool_call_iterations": state.get("tool_call_iterations", 0) + 1
        }
    )

async def verifier_researcher_tools(state: ResearcherState, config: RunnableConfig) -> Command[Literal["verifier_researcher", "compress_verifier_research"]]:
    configurable = Configuration.from_runnable_config(config)
    researcher_messages = state.get("researcher_messages", [])
    if not researcher_messages:
        return Command(goto="compress_verifier_research")
        
    most_recent_message = researcher_messages[-1]
    tool_calls = getattr(most_recent_message, "tool_calls", None) or []
    
    if not tool_calls:
        return Command(goto="compress_verifier_research")
    
    search_tools = await get_search_only_tools()
    all_tools = search_tools + [think_tool]
    tools_by_name = {
        t.name if hasattr(t, "name") else t.get("name", "web_search"): t 
        for t in all_tools
    }
    
    comp_name = _extract_company_name_from_research_state(state)
    tool_execution_tasks = []
    for tool_call in tool_calls:
        t_name = tool_call.get("name")
        args = tool_call.get("args", {})
        if t_name in tools_by_name:
            tool_execution_tasks.append(execute_tool_safely(tools_by_name[t_name], args, config, company_name=comp_name))
        elif t_name == "ResearchComplete":
            async def _dummy_complete():
                return "Research complete."
            tool_execution_tasks.append(_dummy_complete())
        else:
            async def _dummy_unknown(tn=t_name):
                return f"Executed tool {tn}"
            tool_execution_tasks.append(_dummy_unknown())

    observations = await asyncio.gather(*tool_execution_tasks)
    
    tool_outputs = [
        ToolMessage(
            content=truncate_tool_output(obs),
            name=tool_call.get("name", "unknown"),
            tool_call_id=tool_call["id"]
        ) 
        for obs, tool_call in zip(observations, tool_calls)
    ]
    
    exceeded_iterations = state.get("tool_call_iterations", 0) >= configurable.max_react_tool_calls
    research_complete_called = any(
        tool_call.get("name") == "ResearchComplete" 
        for tool_call in tool_calls
    )
    
    if exceeded_iterations or research_complete_called:
        return Command(
            goto="compress_verifier_research",
            update={"researcher_messages": tool_outputs}
        )
    
    return Command(
        goto="verifier_researcher",
        update={"researcher_messages": tool_outputs}
    )

async def compress_verifier_research(state: ResearcherState, config: RunnableConfig):
    researcher_messages = state.get("researcher_messages", [])
    researcher_messages.append(HumanMessage(content=compress_verifier_human_message))
    
    try:
        compression_prompt = compress_verifier_system_prompt
        messages = [SystemMessage(content=compression_prompt)] + researcher_messages
        response = await invoke_model_with_rate_limit_retry(get_chat_model, messages)
        
        raw_notes_content = "\n".join([
            str(message.content) 
            for message in filter_messages(researcher_messages, include_types=["tool", "ai"])
            if message and getattr(message, "content", None) is not None
        ])
        
        return {
            "compressed_research": str(response.content) if response and response.content else "",
            "raw_notes": [raw_notes_content]
        }
    except Exception as e:
        return {
            "compressed_research": f"Error synthesizing research: {e}",
            "raw_notes": []
        }

# Researcher Subgraph Construction
researcher_builder = StateGraph(
    ResearcherState, 
    output_schema=ResearcherOutputState, 
    context_schema=Configuration
)
researcher_builder.add_node("verifier_researcher", verifier_researcher)
researcher_builder.add_node("verifier_researcher_tools", verifier_researcher_tools)
researcher_builder.add_node("compress_verifier_research", compress_verifier_research)
researcher_builder.add_edge(START, "verifier_researcher")
researcher_builder.add_edge("compress_verifier_research", END)
researcher_subgraph = researcher_builder.compile()
