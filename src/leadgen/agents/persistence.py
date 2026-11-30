"""Saving an agent's results into the app database under the run the API started."""

import sys
from typing import Callable, Optional

from sqlalchemy.orm import Session

from leadgen.db import repositories as repo
from leadgen.db.repositories.runs import SAVE_FAILED_EXIT_CODE, SAVE_FAILED_MESSAGE
from leadgen.db.session import session_scope


def save_run_results(run_id: Optional[str], write: Callable[[Session], None]) -> None:
    """Run ``write`` in one transaction, recorded as the run's owner.

    Without a run id (an agent started by hand, not by the API) nothing is stored. When the write
    fails the process exits with ``SAVE_FAILED_EXIT_CODE`` so the API marks the run as failed
    instead of reporting success for leads that were never stored.
    """
    if not run_id:
        print("⚠️  PIPELINE_RUN_ID is not set: results are not saved to the database.", flush=True)
        return
    try:
        with session_scope() as db:
            repo.runs.act_as_owner(db, run_id)
            write(db)
    except Exception as exc:
        print(f"\n❌ {SAVE_FAILED_MESSAGE} {type(exc).__name__}: {exc}", flush=True)
        sys.exit(SAVE_FAILED_EXIT_CODE)
    print(f"💾 Results saved to the database (run {run_id}).", flush=True)
