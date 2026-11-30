"""Consolidated export endpoints and the global reset: /export/*, /reset"""

import asyncio
import io
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, StreamingResponse

from leadgen import config
from leadgen.api.state import linkedin_state, shortlister_state
from leadgen.core.exporters.builder import build_export_xlsx
from leadgen.db import repositories as repo
from leadgen.db.session import session_scope

router = APIRouter(tags=["exports"])

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _cell_text(value: Any) -> str:
    """A number as the shortlister report showed it after an Excel round trip (0 and empty -> "")."""
    if not value:
        return ""
    text = format(value, ".16g") if isinstance(value, float) else str(value)
    return str(float(text)) if any(ch in text for ch in ".eE") else str(int(text))


def _export_data(run_id: Optional[str]) -> Tuple[List[Dict], List[Dict], Dict[Tuple[str, str], str]]:
    """The builder's inputs for one run, read from the database."""
    if run_id is None:
        return [], [], {}
    with session_scope() as db:
        company_rows, contact_rows = repo.leads.export_rows(db, run_id)
        companies = [
            {
                "company_name": company.name,
                "industry": company.industry or "",
                "revenue": _cell_text(result.revenue),
                "location": company.location or "",
                "website": company.website or "",
                "summary": company.summary or "",
                "employees": _cell_text(result.employees),
                "linkedin_url": company.linkedin_url or "",
            }
            for company, result in company_rows
        ]
        dms = [
            {
                "company_name": company.name,
                "company_website": company.website or "",
                "company_linkedin": company.linkedin_url or "",
                "location": company.location or "",
                "name": contact.name,
                "position": contact.position or "",
                "linkedin_url": contact.linkedin_url,
            }
            for company, contact in contact_rows
        ]
        emails = {
            (company.name.strip().lower(), contact.name.strip().lower()): contact.email
            for company, contact in contact_rows
            if contact.email
        }
    return companies, dms, emails


@router.get("/export/consolidated")
async def export_consolidated():
    """
    Generate and download the 2-sheet consolidated Excel report for the run on screen:
      Sheet 1 — Company Overview
      Sheet 2 — Decision Makers (PivotTable or grouped table)
    Built from the database; also saves a copy to the exports directory.
    """
    location = shortlister_state.extracted_location or "India"

    try:
        companies, dms, emails = await asyncio.to_thread(_export_data, shortlister_state.run_id)
        xlsx_bytes = await asyncio.to_thread(build_export_xlsx, companies, location, dms, emails)
    except Exception as exc:
        raise HTTPException(500, f"Export generation failed: {exc}")

    # Save a copy to disk
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    filename = f"export_{timestamp}.xlsx"
    disk_path = config.EXPORTS_DIR / filename
    try:
        disk_path.write_bytes(xlsx_bytes)
        print(f"[EXPORT] Saved to {disk_path}", flush=True)
    except Exception as save_exc:
        print(f"[WARN] Could not save export to disk: {save_exc}", flush=True)

    return StreamingResponse(
        io.BytesIO(xlsx_bytes),
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/export/list")
async def list_exports():
    """List all previously exported Excel files."""
    exports_dir = config.EXPORTS_DIR
    if not exports_dir.exists():
        return {"files": []}
    files = [
        {
            "filename": f.name,
            "size_bytes": f.stat().st_size,
            "mtime": f.stat().st_mtime,
            "download_url": f"/export/download/{f.name}",
        }
        for f in sorted(exports_dir.glob("export_*.xlsx"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not f.name.startswith("~$")
    ]
    return {"files": files}


@router.get("/export/download/{filename}")
async def download_export(filename: str):
    """Re-download a previously generated export file."""
    safe = Path(filename).name
    path = config.EXPORTS_DIR / safe
    if path.suffix.lower() != ".xlsx" or not path.is_file():
        raise HTTPException(404, f"Export '{safe}' not found")
    return FileResponse(str(path), media_type=XLSX_MEDIA_TYPE, filename=safe)


@router.post("/reset")
async def reset_all():
    """Reset both agent states; refused while a run is in progress (the subprocess would keep running)."""
    if "running" in (shortlister_state.status, linkedin_state.status):
        raise HTTPException(409, "A run is in progress. Wait for it to finish before resetting.")
    shortlister_state.reset()
    linkedin_state.reset()
    return {"status": "reset"}
