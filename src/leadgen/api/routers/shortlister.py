"""Shortlister endpoints: /shortlister/*"""

import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sse_starlette.sse import EventSourceResponse
from starlette.concurrency import run_in_threadpool

from leadgen import config
from leadgen.api.runner import make_sse_generator, run_shortlister_bg
from leadgen.api.schemas import ShortlisterRequest
from leadgen.api.state import shortlister_state, visualizer_broker
from leadgen.auth.dependencies import require_user
from leadgen.db import repositories as repo
from leadgen.db.base import set_actor
from leadgen.db.models import User
from leadgen.db.session import session_scope

router = APIRouter(tags=["shortlister"])


def _create_run(run_id: str, user_id: str, query: str) -> None:
    with session_scope() as db:
        set_actor(db, user_id)
        repo.runs.create(db, run_id=run_id, user_id=user_id, query=query)


@router.post("/shortlister/run")
async def run_shortlister(
    req: ShortlisterRequest, background_tasks: BackgroundTasks, user: User = Depends(require_user)
):
    if shortlister_state.status == "running":
        raise HTTPException(409, "Shortlister is already running")
    shortlister_state.reset()
    run_id = f"session-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    await run_in_threadpool(_create_run, run_id, user.id, req.query)
    shortlister_state.run_id = run_id
    # Agents run with cwd = ROOT_DIR, so resolve a relative LOG_DIR the same way.
    log_path = config.ROOT_DIR / config.LOG_DIR / f"run_{run_id}.jsonl"
    await visualizer_broker.begin_run(run_id, log_path)
    background_tasks.add_task(run_shortlister_bg, req.query, run_id)
    return {"status": "started", "run_id": run_id}


@router.get("/shortlister/stream")
async def shortlister_stream(request: Request):
    return EventSourceResponse(make_sse_generator(shortlister_state, request)())


@router.get("/shortlister/status")
async def shortlister_status():
    return {
        "status": shortlister_state.status,
        "excel_path": shortlister_state.last_excel,
        "companies": shortlister_state.companies,
        "error": shortlister_state.error,
    }


@router.get("/shortlister/download")
async def shortlister_download():
    path = shortlister_state.last_excel
    if not path or not Path(path).exists():
        raise HTTPException(404, "No Excel file available yet")
    p = Path(path)
    return FileResponse(
        str(p),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=p.name,
    )
