"""Persistence helpers for ``companies``, ``contacts`` and ``run_results``.

Agents write here when a run finishes; the Hunter routes add emails; the export reads it back.
Company and contact writes are SQLite upserts because up to ten LinkedIn subprocesses write at once.
An upsert skips the ORM flush hook and ``onupdate``, so it sets ``updated_at`` / ``updated_by`` itself.
"""

import math
import re
from datetime import timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import unquote, urlparse

from sqlalchemy import func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from leadgen.db.base import current_actor, utcnow
from leadgen.db.models.company import Company
from leadgen.db.models.contact import Contact
from leadgen.db.models.run_result import RunResult

# The export lists a company's contacts only if some run found them within this many days.
EXPORT_CONTACT_WINDOW_DAYS = 60

_PLACEHOLDERS = {"", "NOT FOUND", "N/A", "NONE", "NAN", "NOT AVAILABLE", "—"}
_LINKEDIN_PROFILE = re.compile(r"linkedin\.com/in/([^/?#\s]+)", re.IGNORECASE)


# ── normalisers ───────────────────────────────────────────────────────────────

def normalize_domain(url: Optional[str]) -> Optional[str]:
    """Bare host of a URL or domain; only a leading "www." is removed (www.wipro.com -> wipro.com).

    Same rule as the domain fix on branch claude/fix-domain-location-ci (commit 3e522c7).
    """
    if not url:
        return None
    url = url.strip()
    try:
        host = urlparse(url if url.startswith("http") else f"https://{url}").hostname or ""
    except ValueError:
        host = url.replace("https://", "").replace("http://", "").split("/")[0]
    return host.removeprefix("www.") or None


def normalize_linkedin_url(url: Optional[str]) -> Optional[str]:
    """"linkedin.com/in/<handle>" (decoded, lower case), or None when it is not a personal profile URL.

    Handles may hold any letters (jörg-müller), written plain or percent-encoded.
    """
    match = _LINKEDIN_PROFILE.search(url or "")
    return f"linkedin.com/in/{unquote(match.group(1)).lower()}" if match else None


def _usable_domain(website: Optional[str]) -> Optional[str]:
    domain = normalize_domain(website)
    if not domain or "." not in domain or any(ch.isspace() for ch in domain):
        return None
    return domain


def _clean(value: Any) -> Optional[str]:
    """Text value, or None for empty cells and the agents' placeholder strings."""
    if value is None:
        return None
    text = str(value).strip()
    return None if text.upper() in _PLACEHOLDERS else text


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or math.isnan(value):
        return None
    return value


# ── upserts ───────────────────────────────────────────────────────────────────

def _upsert_company(db: Session, *, domain: str, name: str, **optional: Optional[str]) -> int:
    """Insert or update a company by domain. Optional facts only replace a value when given."""
    now, actor = utcnow(), current_actor(db)
    stmt = insert(Company).values(
        domain=domain, name=name, created_at=now, updated_at=now, updated_by=actor, **optional
    )
    changes = {key: func.coalesce(stmt.excluded[key], getattr(Company, key)) for key in optional}
    stmt = stmt.on_conflict_do_update(
        index_elements=[Company.domain],
        set_={"name": stmt.excluded.name, "updated_at": now, "updated_by": actor, **changes},
    ).returning(Company.id)
    return db.execute(stmt).scalar_one()


def _upsert_contacts(db: Session, company_id: int, decision_makers: Iterable[Dict[str, Any]]) -> None:
    """Upsert people with a personal LinkedIn URL; the Hunter email fields are never touched."""
    now, actor = utcnow(), current_actor(db)
    for dm in decision_makers:
        normalized = normalize_linkedin_url(dm.get("linkedin_url"))
        name = _clean(dm.get("name"))
        if not normalized or not name:
            continue
        stmt = insert(Contact).values(
            company_id=company_id,
            name=name,
            position=_clean(dm.get("position")),
            linkedin_url=str(dm["linkedin_url"]).strip(),
            linkedin_url_normalized=normalized,
            last_found_at=now,
            created_at=now,
            updated_at=now,
            updated_by=actor,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[Contact.company_id, Contact.linkedin_url_normalized],
            set_={
                "name": stmt.excluded.name,
                "position": func.coalesce(stmt.excluded.position, Contact.position),
                "linkedin_url": stmt.excluded.linkedin_url,
                "last_found_at": now,
                "updated_at": now,
                "updated_by": actor,
            },
        )
        db.execute(stmt)


def save_shortlister_results(db: Session, run_id: str, companies: List[Dict[str, Any]]) -> None:
    """Store a finished shortlister run: companies, that run's numbers, and their decision makers."""
    seen: Dict[str, str] = {}
    for company in companies:
        name = _clean(company.get("name") or company.get("company_name")) or "Unknown Company"
        domain = _usable_domain(company.get("website") or company.get("company_website"))
        if domain is None:
            print(f"[DB] Skipping '{name}': no website domain.", flush=True)
            continue
        if domain in seen:
            print(f"[DB] Skipping '{name}': same domain {domain} as '{seen[domain]}' in this run.", flush=True)
            continue
        seen[domain] = name

        company_id = _upsert_company(
            db,
            domain=domain,
            name=name,
            website=_clean(company.get("website") or company.get("company_website")),
            linkedin_url=_clean(company.get("linkedin_verified") or company.get("company_linkedin")),
            industry=_clean(company.get("industry") or company.get("field")),
            location=_clean(company.get("location")),
            summary=_clean(company.get("business_summary") or company.get("summary")),
        )
        employees = _number(company.get("employee_count"))
        db.add(RunResult(
            run_id=run_id,
            company_id=company_id,
            revenue=_number(company.get("revenue_ttm")),
            profit=_number(company.get("net_income_ttm")),
            employees=int(employees) if employees is not None else None,
        ))
        _upsert_contacts(db, company_id, company.get("decision_makers") or [])
    db.flush()


def save_linkedin_results(
    db: Session,
    *,
    company_name: str,
    website: str,
    company_linkedin: str,
    decision_makers: List[Dict[str, Any]],
) -> None:
    """Store one LinkedIn Finder result: the company (by domain) and its decision makers.

    The agent's location is the country it searched in, not where the company is, so it is not stored.
    """
    domain = _usable_domain(website)
    if domain is None:
        print(f"[DB] Skipping '{company_name}': no website domain.", flush=True)
        return
    company_id = _upsert_company(
        db,
        domain=domain,
        name=_clean(company_name) or domain,
        website=_clean(website),
        linkedin_url=_clean(company_linkedin),
    )
    _upsert_contacts(db, company_id, decision_makers)
    db.flush()


def record_email(
    db: Session, *, linkedin_url: str, domain: Optional[str], email: str, verification_status: Optional[str]
) -> int:
    """Save a Hunter email on the matching contact(s); returns how many rows changed."""
    normalized = normalize_linkedin_url(linkedin_url)
    if not normalized or not email:
        return 0
    stmt = (
        update(Contact)
        .where(Contact.linkedin_url_normalized == normalized)
        .values(email=email, email_verification_status=verification_status, updated_by=current_actor(db))
        .execution_options(synchronize_session=False)
    )
    company_domain = _usable_domain(domain)
    if company_domain:
        stmt = stmt.where(Contact.company_id.in_(select(Company.id).where(Company.domain == company_domain)))
    return int(db.execute(stmt).rowcount or 0)


# ── export ────────────────────────────────────────────────────────────────────

def export_rows(
    db: Session, run_id: str
) -> Tuple[List[Tuple[Company, RunResult]], List[Tuple[Company, Contact]]]:
    """A run's companies in shortlist order, and their contacts found in the last 60 days."""
    companies = db.execute(
        select(Company, RunResult)
        .join(RunResult, RunResult.company_id == Company.id)
        .where(RunResult.run_id == run_id)
        .order_by(RunResult.id)
    ).all()
    company_ids = [company.id for company, _ in companies]
    cutoff = utcnow() - timedelta(days=EXPORT_CONTACT_WINDOW_DAYS)
    contacts = db.execute(
        select(Company, Contact)
        .join(Contact, Contact.company_id == Company.id)
        .where(Company.id.in_(company_ids), Contact.last_found_at >= cutoff)
        .order_by(Contact.id)
    ).all()
    return [tuple(row) for row in companies], [tuple(row) for row in contacts]
