"""
Parsing helpers: URLs out of Excel cells, Shortlister report workbooks, the
consolidated decision-maker table and Hunter domain lookups.
"""

import json
import re
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlparse

import openpyxl

from leadgen import config
from leadgen.api.state import shortlister_state
from leadgen.core.clients.hunter import get_hunter_api_key
from leadgen.core.telemetry.redact import scrub_secrets


# ── URL helpers ────────────────────────────────────────────────────────────────

def extract_url(cell_or_val) -> str:
    """Extract a plain URL from an openpyxl Cell, HYPERLINK formula, or URL string."""
    if cell_or_val is None:
        return ""

    # Check openpyxl Cell hyperlink attribute first
    if hasattr(cell_or_val, "hyperlink") and cell_or_val.hyperlink:
        target = str(getattr(cell_or_val.hyperlink, "target", "") or "").strip()
        if target:
            if not target.startswith("http://") and not target.startswith("https://"):
                target = "https://" + target.lstrip("/")
            return target

    # Get cell value if Cell object
    val_raw = cell_or_val.value if hasattr(cell_or_val, "value") else cell_or_val
    if not val_raw:
        return ""

    s = str(val_raw).strip()

    # Parse =HYPERLINK("url", "label") formula
    if s.startswith("="):
        m = re.search(r'HYPERLINK\(\s*["\']([^"\']+)["\']', s, re.IGNORECASE)
        if m:
            s = m.group(1).strip()

    if s.lower() in ("not available", "n/a", "not found", "none", "—", ""):
        return ""

    # Ensure http prefix if domain or linkedin URL
    if "linkedin.com" in s.lower() or "http" in s.lower() or s.startswith("www."):
        if not s.startswith("http://") and not s.startswith("https://"):
            s = "https://" + s.lstrip("/")
        return s

    return ""


def extract_domain_from_url(url: str) -> str:
    """Extract bare domain (e.g. 'acmecorp.com') from a full URL or domain string."""
    if not url:
        return ""
    url = url.strip()
    try:
        parsed = urlparse(url if url.startswith("http") else f"https://{url}")
        host = parsed.hostname or ""
        return host.removeprefix("www.")
    except Exception:
        return url.replace("https://", "").replace("http://", "").removeprefix("www.").split("/")[0]


# ── Hunter.io ──────────────────────────────────────────────────────────────────

def hunter_email_count(domain: str) -> Optional[int]:
    """
    Calls Hunter.io Email Count API (GET /v2/email-count).
    Returns the total email count for the domain, or None when it is unknown
    (missing domain or API key, request error, or an error reply from Hunter).
    This endpoint is FREE and does NOT consume Hunter credits.
    """
    if not domain:
        return None
    try:
        import requests as _req
        key = get_hunter_api_key()
        if not key:
            return None
        resp = _req.get(
            "https://api.hunter.io/v2/email-count",
            params={"domain": domain, "api_key": key},
            timeout=10,
        )
        data = resp.json()
        total = (data.get("data") or {}).get("total")
        return None if data.get("errors") or total is None else int(total)
    except Exception as exc:
        print(f"[WARN] Hunter email-count error for '{domain}': {scrub_secrets(str(exc))}", flush=True)
        return None


# ── Shortlister report workbooks ───────────────────────────────────────────────

def parse_shortlister_excel(path: str) -> List[Dict]:
    """Read a Shortlister report Excel and return structured company dicts."""
    companies: List[Dict] = []
    try:
        wb = openpyxl.load_workbook(path)
        ws = wb.active
        headers = [str(c.value) if c.value else "" for c in ws[1]]
        for row in ws.iter_rows(min_row=2, values_only=False):
            if not any(c.value for c in row):
                continue
            cells = {headers[i]: row[i] for i in range(min(len(headers), len(row)))}
            raw = {h: c.value for h, c in cells.items()}
            companies.append({
                "company_name": str(raw.get("Company Name", "") or ""),
                "ticker":       str(raw.get("Ticker", "") or ""),
                "industry":     str(raw.get("Industry", "") or ""),
                "revenue":      str(raw.get("Revenue (TTM)", "") or ""),
                "net_income":   str(raw.get("Net Income (TTM)", "") or ""),
                "employees":    str(raw.get("Employee Count", "") or ""),
                "location":     str(raw.get("Location", "") or ""),
                "summary":      str(raw.get("Business Summary", "") or ""),
                "website":      extract_url(cells.get("Website")),
                "linkedin_url": extract_url(cells.get("LinkedIn (Verified)")),
                "linkedin_confirmed": str(raw.get("LinkedIn Confirmed?", "") or ""),
            })
    except Exception as exc:
        print(f"[WARN] Could not parse Excel at {path}: {exc}", flush=True)
    return companies


def get_current_session_consolidated_excel() -> Optional[Path]:
    """Find the consolidated Excel report generated in the active/latest session."""
    # 1. Check if shortlister_state has last_excel recorded
    if shortlister_state.last_excel:
        p = Path(shortlister_state.last_excel)
        if p.exists() and "consolidated" in p.name.lower():
            return p
        matched = [
            f for f in config.SHORTLISTER_OUTPUT_DIR.glob("report_consolidated_*.xlsx")
            if not f.name.startswith("~$")
        ]
        if matched:
            return max(matched, key=lambda f: f.stat().st_mtime)

    # 2. Fallback: newest report_consolidated_*.xlsx in the shortlister output dir
    candidates = [
        f for f in config.SHORTLISTER_OUTPUT_DIR.glob("report_consolidated_*.xlsx")
        if not f.name.startswith("~$")
    ]
    if candidates:
        return max(candidates, key=lambda f: f.stat().st_mtime)

    return None


def parse_decision_maker_sheet(ws, source_file: str) -> List[Dict]:
    """
    Decision makers from a "Decision Maker Contacts" sheet, in either layout:
    the flat one (header row, one row per contact) or the collapsible grouped one
    (a "▸ Company (N contacts)" banner, a sub-header, then numbered contact rows).
    Placeholder names are skipped; duplicates are left for the caller to resolve.
    """
    dms: List[Dict] = []
    headers = [str(c.value or "").strip() for c in ws[1]] if ws.max_row >= 1 else []

    if "Company Name" in headers and "Decision Maker Name" in headers:
        col_map = {h: i for i, h in enumerate(headers)}
        for row in ws.iter_rows(min_row=2, values_only=False):
            if not any(c.value for c in row):
                continue
            c_n = str(row[col_map.get("Company Name", 0)].value or "").strip() if "Company Name" in col_map else ""
            c_w = extract_url(row[col_map.get("Company Website", 1)].value) if "Company Website" in col_map else ""
            c_l = extract_url(row[col_map.get("Company LinkedIn", 2)].value) if "Company LinkedIn" in col_map else ""
            l_c = str(row[col_map.get("Location", 3)].value or "").strip() if "Location" in col_map else ""
            p_s = str(row[col_map.get("Decision Maker Position", 4)].value or "").strip() if "Decision Maker Position" in col_map else ""
            d_n = str(row[col_map.get("Decision Maker Name", 5)].value or "").strip() if "Decision Maker Name" in col_map else ""
            d_l = extract_url(row[col_map.get("Decision Maker LinkedIn", 6)].value) if "Decision Maker LinkedIn" in col_map else ""

            if d_n and d_n not in ("—", "N/A", "None", ""):
                dms.append({
                    "company_name": c_n,
                    "company_website": c_w,
                    "company_linkedin": c_l,
                    "location": l_c,
                    "name": d_n,
                    "position": p_s,
                    "linkedin_url": d_l,
                    "source_file": source_file,
                })
        return dms

    current_company = ""
    for row in ws.iter_rows(min_row=1, values_only=False):
        row_cells = [c for c in row]
        row_vals = [str(c.value or "").strip() for c in row_cells]
        if not any(row_vals):
            continue

        val0 = row_vals[0]

        # 1. Company Banner Row (e.g. "▸ Reliance Industries  (5 contacts)")
        if val0.startswith("▸") or "contacts)" in val0.lower():
            m = re.search(r'▸\s*(.*?)\s*\(\d+\s*contacts\)', val0, re.IGNORECASE)
            if m:
                current_company = m.group(1).strip()
            else:
                current_company = val0.lstrip("▸").strip().split("(")[0].strip()
            continue

        # 2. Sub-header row
        if val0 in ("#", "Company Name") or "LinkedIn" in str(row_vals[3] if len(row_vals) > 3 else ""):
            continue

        # 3. Data row: [# (digit), Name, Position, LinkedIn (Person), Company LinkedIn, Location]
        if val0.isdigit() or (isinstance(row_cells[0].value, (int, float)) and int(row_cells[0].value) > 0):
            dm_name = row_vals[1] if len(row_vals) > 1 else ""
            pos = row_vals[2] if len(row_vals) > 2 else ""
            dm_li = extract_url(row_cells[3]) if len(row_cells) > 3 else ""
            co_li = extract_url(row_cells[4]) if len(row_cells) > 4 else ""
            loc = row_vals[5] if len(row_vals) > 5 else ""

            if dm_name and dm_name not in ("—", "N/A", "None", ""):
                dms.append({
                    "company_name": current_company,
                    "company_website": "",
                    "company_linkedin": co_li,
                    "location": loc,
                    "name": dm_name,
                    "position": pos,
                    "linkedin_url": dm_li,
                    "source_file": source_file,
                })
    return dms


def _company_websites(wb) -> Dict[str, str]:
    """Company websites by lower-cased name: the report's company sheet, overridden by this run's companies."""
    websites: Dict[str, str] = {}
    if "Verified Shortlist" in wb.sheetnames:
        rows = wb["Verified Shortlist"].iter_rows(min_row=1, values_only=False)
        headers = [str(c.value or "").strip() for c in next(rows, [])]
        if "Company Name" in headers and "Website" in headers:
            name_col, site_col = headers.index("Company Name"), headers.index("Website")
            for row in rows:
                name = str(row[name_col].value or "").strip().lower()
                site = extract_url(row[site_col])
                if name and site:
                    websites[name] = site
    for company in shortlister_state.companies:
        name = str(company.get("company_name", "")).strip().lower()
        if name and company.get("website"):
            websites[name] = company["website"]
    return websites


def get_all_decision_makers() -> List[Dict]:
    """
    Parse decision makers strictly from the Consolidated Excel file generated
    in the active/latest session. Supports both collapsible grouped layout and
    legacy flat layout. Cross-references with LinkedIn Agent outputs.
    """
    latest_excel = get_current_session_consolidated_excel()
    dm_map: Dict[tuple, Dict] = {}

    if latest_excel and latest_excel.exists():
        try:
            wb = openpyxl.load_workbook(str(latest_excel), data_only=False)
            if "Decision Maker Contacts" in wb.sheetnames:
                ws = wb["Decision Maker Contacts"]
                websites = _company_websites(wb)
                for dm in parse_decision_maker_sheet(ws, latest_excel.name):
                    if not dm["company_website"]:
                        dm["company_website"] = websites.get(dm["company_name"].lower(), "")
                    dm_map.setdefault((dm["company_name"].lower(), dm["name"].lower()), dm)
        except Exception as exc:
            print(f"[WARN] Error reading session Consolidated Excel {latest_excel.name}: {exc}", flush=True)

    # JSON fallback if dm_map is empty
    if not dm_map:
        json_candidates = []
        for report_dir in (config.SHORTLISTER_OUTPUT_DIR, config.SHORTLISTER_REPORTS_DIR):
            if report_dir.exists():
                json_candidates.extend(
                    f for f in report_dir.glob("report_*.json") if not f.name.startswith("~$")
                )
        if json_candidates:
            latest_json = max(json_candidates, key=lambda f: f.stat().st_mtime)
            try:
                with open(latest_json, "r", encoding="utf-8") as f:
                    jdata = json.load(f)
                    for comp in jdata.get("companies", []):
                        c_n = comp.get("name", "") or comp.get("company_name", "")
                        c_w = comp.get("website", "") or comp.get("company_website", "")
                        c_l = comp.get("linkedin_verified", "") or comp.get("company_linkedin", "")
                        l_c = comp.get("location", "")
                        for dm in comp.get("decision_makers", []):
                            d_n = dm.get("name", "")
                            p_s = dm.get("position") or dm.get("title") or ""
                            d_l = dm.get("linkedin_url") or dm.get("profile_url") or ""
                            if d_n and d_n not in ("—", "N/A", "None", ""):
                                k = (c_n.lower(), d_n.lower())
                                if k not in dm_map:
                                    dm_map[k] = {
                                        "company_name": c_n,
                                        "company_website": c_w,
                                        "company_linkedin": c_l,
                                        "location": l_c,
                                        "name": d_n,
                                        "position": p_s,
                                        "linkedin_url": d_l,
                                        "source_file": latest_json.name
                                    }
            except Exception as exc:
                print(f"[WARN] Error reading JSON report {latest_json.name}: {exc}", flush=True)

    # Cross-reference with the LinkedIn Finder outputs: fill missing LinkedIn URLs and add people the
    # report lacks, but only for companies of the current run (old contacts files stay out).
    current_companies = {key[0] for key in dm_map} | {
        str(c.get("company_name", "")).strip().lower() for c in shortlister_state.companies
    }
    # Contacts files are named after their company (core/exporters/contacts.py):
    # contacts_<safe>_<session>.xlsx, or contacts_<session>-<safe>.xlsx for subgraph runs.
    safe_names = {
        "".join(ch for ch in name if ch.isalnum() or ch in (" ", "-", "_")).strip().replace(" ", "_")
        for name in current_companies if name
    }

    def _is_current_run_file(filename: str) -> bool:
        lower = filename.lower()
        return any(lower.startswith(f"contacts_{s}_") or lower.endswith(f"-{s}.xlsx") for s in safe_names)

    # Every run writes a new file, so read newest first and take each company only from its newest file.
    covered_companies: set = set()
    linkedin_dir = config.LINKEDIN_OUTPUT_DIR
    if linkedin_dir.exists():
        contact_files = sorted(
            (f for f in linkedin_dir.glob("contacts_*.xlsx") if _is_current_run_file(f.name)),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )
        for ef in contact_files:
            file_companies: set = set()
            try:
                wb_link = openpyxl.load_workbook(str(ef), data_only=False)
                ws_link = wb_link.active
                headers_link = [str(c.value or "").strip() for c in ws_link[1]]
                col_map_link = {h: i for i, h in enumerate(headers_link)}
                for row in ws_link.iter_rows(min_row=2, values_only=False):
                    vals = {h: row[i].value for h, i in col_map_link.items() if i < len(row)}
                    c_n = str(vals.get("Company Name") or "").strip()
                    d_n = str(vals.get("Decision Maker Name") or "").strip()
                    d_li = extract_url(vals.get("Decision Maker LinkedIn"))
                    if c_n.lower() in covered_companies:
                        continue  # a newer file already supplied this company
                    file_companies.add(c_n.lower())
                    key = (c_n.lower(), d_n.lower())
                    if key in dm_map:
                        if not dm_map[key]["linkedin_url"] and d_li:
                            dm_map[key]["linkedin_url"] = d_li
                    elif d_n and d_n not in ("—", "N/A", "None") and c_n.lower() in current_companies:
                        dm_map[key] = {
                            "company_name": c_n,
                            "company_website": extract_url(vals.get("Company Website")),
                            "company_linkedin": extract_url(vals.get("Company LinkedIn")),
                            "location": str(vals.get("Location") or "").strip(),
                            "name": d_n,
                            "position": str(vals.get("Decision Maker Position") or "").strip(),
                            "linkedin_url": d_li,
                            "source_file": ef.name,
                        }
            except Exception:
                pass
            covered_companies |= file_companies

    dms: List[Dict] = []
    for idx, item in enumerate(dm_map.values(), 1):
        item["id"] = f"dm-{idx}"
        dms.append(item)

    return dms
