"""Persistence helpers for the ``runs`` table."""

from typing import Optional

from sqlalchemy.orm import Session

from leadgen.db.base import set_actor
from leadgen.db.models.run import Run

# Exit code of an agent process whose results could not be written to the database.
SAVE_FAILED_EXIT_CODE = 3
SAVE_FAILED_MESSAGE = "Could not save results to the database."


def create(db: Session, *, run_id: str, user_id: str, query: str) -> Run:
    """Insert a run in the ``running`` state and flush."""
    run = Run(id=run_id, user_id=user_id, query=query, status="running")
    db.add(run)
    db.flush()
    return run


def set_status(db: Session, run_id: str, *, status: str, error: Optional[str] = None) -> None:
    """Move a run to ``running`` / ``done`` / ``error``. Unknown ids are ignored.

    The shortlister and its LinkedIn step report on the same run, so an error stays: a later
    ``done`` or ``running`` from the other step does not replace it, and a second error is appended.
    """
    run = db.get(Run, run_id)
    if run is None or (run.status == "error" and status != "error"):
        return
    if status == "error" and run.status == "error" and run.error and error:
        error = f"{run.error} | {error}"
    run.status = status
    run.error = error
    db.flush()


def act_as_owner(db: Session, run_id: str) -> None:
    """Agent writes are recorded as the user who started the run; unknown runs are an error."""
    run = db.get(Run, run_id)
    if run is None:
        raise LookupError(f"Run {run_id!r} does not exist in the database.")
    set_actor(db, run.user_id)
