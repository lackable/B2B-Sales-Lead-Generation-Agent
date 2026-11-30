"""CLI entry point for the LinkedIn Finder agent.

Interactive by default; the API passes the company details as flags::

    python -m leadgen.agents.linkedin_finder --company_name "Acme Ltd" \
        --company_website https://acme.com --location India
"""

import argparse
import asyncio
import os
import sys
import time
from datetime import datetime

from leadgen import config
from leadgen.agents.linkedin_finder.graph import build_graph
from leadgen.agents.persistence import save_run_results
from leadgen.core.telemetry import (
    PipelineLogger,
    log_print,
    set_logger,
    setup_logging,
)
from leadgen.db import repositories as repo


def _bootstrap_logger(session_id: str):
    """Wire up the shared structured logger for this process."""
    logger = setup_logging(agent="linkedin", run_id=session_id)
    set_logger(logger)
    return logger


async def main() -> int:
    """Run the finder; returns the process exit code (0 on success, 1 on any failure)."""
    session_id = f"session-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    run_start = time.time()
    logger = _bootstrap_logger(session_id)

    log_print("==================================================")
    log_print("        Welcome to Contact Finder Agent           ")
    log_print("==================================================")

    parser = argparse.ArgumentParser(description="Contact Finder Agent")
    parser.add_argument("--company_name", type=str, default="", help="Company Name")
    parser.add_argument("--company_linkedin", type=str, default="", help="Company LinkedIn URL")
    parser.add_argument("--company_website", type=str, default="", help="Company Website URL")
    parser.add_argument("--location", type=str, default="India", help="Target Location")
    parser.add_argument("--session_id", type=str, default="", help="Session ID")

    args, _ = parser.parse_known_args()

    if args.company_name.strip():
        company_name = args.company_name.strip()
        company_linkedin = args.company_linkedin.strip()
        company_website = args.company_website.strip()
        company_location = args.location.strip() or "India"
        session_id = args.session_id.strip() if args.session_id.strip() else session_id
    else:
        company_name = input("Enter Company Name:\n> ").strip()
        if not company_name:
            log_print("Company Name cannot be empty. Exiting.")
            return 1

        company_linkedin = input("Enter Company LinkedIn URL:\n> ").strip()
        company_website = input("Enter Company Website URL:\n> ").strip()
        company_location = input("Enter Company Location (e.g., City, Country):\n> ").strip()

    logger.event("pipeline_start", {
        "company_name": company_name,
        "company_website": company_website,
        "location": company_location,
        "session_id": session_id,
    }, component="main")
    pipeline_logger = PipelineLogger(session_id=session_id)

    log_print(f"\n🚀 Starting pipeline for '{company_name}' [Session: {session_id}]...")

    initial_state = {
        "company_name": company_name,
        "company_linkedin": company_linkedin,
        "company_website": company_website,
        "location": company_location,
        "generated_query": "",
        "serp_raw_response": {},
        "ai_overview": "",
        "decision_makers": [],
        "scrape_calls_used": 0,
        "loop_memory": [],
        "session_id": session_id
    }

    try:
        from langgraph.checkpoint.memory import MemorySaver
        saver = MemorySaver()
        log_print("Building agent graph with in-memory checkpointer...")
        graph = build_graph(checkpointer=saver)

        runnable_config = {
            "configurable": {
                "thread_id": session_id,
            },
            "callbacks": [pipeline_logger]
        }

        result = await graph.ainvoke(
            initial_state,
            config=runnable_config
        )

        log_print("\n==================================================")
        log_print("🎉 Pipeline finished successfully!")
        log_print("==================================================")

        dms = result.get("decision_makers", [])
        # The API runs this agent for the shortlister run on screen; PIPELINE_RUN_ID names that run.
        # It is not this process's session id: that keeps its own log and state files.
        save_run_results(
            os.getenv("PIPELINE_RUN_ID"),
            lambda db: repo.leads.save_linkedin_results(
                db,
                company_name=company_name,
                website=company_website,
                company_linkedin=company_linkedin,
                decision_makers=dms,
            ),
        )
        usage = pipeline_logger.get_token_usage_summary()
        duration_ms = int((time.time() - run_start) * 1000)

        logger.event("pipeline_end", {
            "company_name": company_name,
            "decision_makers_count": len(dms),
            "total_tokens": usage["total_tokens"],
            "total_cost": usage["total_cost"],
            "duration_ms": duration_ms,
        }, component="main")

        log_print(f"\n✅ Extracted {len(dms)} decision makers for {company_name}:")
        for idx, dm in enumerate(dms, 1):
            log_print(f"  {idx}. {dm.get('name')} ({dm.get('position')}) -> {dm.get('linkedin_url')}")

        log_print(f"\n📊 Output Directory: {config.OUTPUT_DIR}")
        log_print(f"📋 Event Log: {pipeline_logger.log_store.log_file}")

        log_print("\n📈 Token Usage & Cost:")
        log_print(f"   Input Tokens:  {usage['total_prompt_tokens']} (${usage['cost_input']:.6f})")
        log_print(f"   Output Tokens: {usage['total_completion_tokens']} (${usage['cost_output']:.6f})")
        log_print(f"   Total Tokens:  {usage['total_tokens']}")
        log_print(f"   Total Cost:    ${usage['total_cost']:.6f}")
        return 0

    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        logger.event("pipeline_error", {"error": str(e), "traceback": tb, "company_name": company_name}, component="main")
        log_print(f"\n❌ An error occurred during execution: {e}")
        traceback.print_exc()
        return 1


def run() -> None:
    """Sync entry point used by ``python -m leadgen.agents.linkedin_finder``."""
    config.ensure_runtime_dirs()

    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    code = asyncio.run(main())
    if code:
        sys.exit(code)


if __name__ == "__main__":
    run()
