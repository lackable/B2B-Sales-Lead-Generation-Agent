"""Unit tests for ``leadgen.api.parsers`` — URL helpers, Hunter count, Excel parsing,
session consolidation lookup and decision-maker extraction."""

import json
import os
from pathlib import Path

import openpyxl
import pytest
from openpyxl import Workbook

from leadgen import config
from leadgen.api import parsers
from leadgen.api.parsers import (
    extract_domain_from_url,
    extract_url,
    get_all_decision_makers,
    get_current_session_consolidated_excel,
    hunter_email_count,
    parse_shortlister_excel,
)
from leadgen.api.state import shortlister_state

SHORTLISTER_HEADERS = [
    "Company Name", "Ticker", "Industry", "Revenue (TTM)", "Net Income (TTM)",
    "Employee Count", "Location", "Business Summary", "Website",
    "LinkedIn (Verified)", "LinkedIn Confirmed?",
]

FLAT_DM_HEADERS = [
    "Company Name", "Company Website", "Company LinkedIn", "Location",
    "Decision Maker Position", "Decision Maker Name", "Decision Maker LinkedIn",
]


# ── helpers ────────────────────────────────────────────────────────────────────

def _holes_row(**overrides):
    row = {
        "Company Name": "Acme Ltd", "Ticker": "ACME", "Industry": "Tech",
        "Revenue (TTM)": 1000, "Net Income (TTM)": 100, "Employee Count": 50,
        "Location": "Mumbai", "Business Summary": "Great company",
        "Website": "https://acmecorp.com", "LinkedIn (Verified)": "linkedin.com/company/acme",
        "LinkedIn Confirmed?": True,
    }
    row.update(overrides)
    return [row[h] for h in SHORTLISTER_HEADERS]


def _write_shortlister_workbook(path, rows):
    wb = Workbook()
    ws = wb.active
    for ci, header in enumerate(SHORTLISTER_HEADERS, 1):
        ws.cell(row=1, column=ci, value=header)
    for ri, row in enumerate(rows, 2):
        for ci, value in enumerate(row, 1):
            ws.cell(row=ri, column=ci, value=value)
    wb.save(path)
    return path


def _write_consolidated_flat(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Decision Maker Contacts"
    for ci, header in enumerate(FLAT_DM_HEADERS, 1):
        ws.cell(row=1, column=ci, value=header)
    for ri, row in enumerate(rows, 2):
        for ci, value in enumerate(row, 1):
            ws.cell(row=ri, column=ci, value=value)
    wb.save(path)
    return path


def _touch(path, mtime=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


# ── extract_url ────────────────────────────────────────────────────────────────

def test_extract_url_none_and_empty():
    assert extract_url(None) == ""
    assert extract_url("") == ""


def test_extract_url_cell_hyperlink_full_url_unchanged():
    ws = Workbook().active
    cell = ws.cell(row=1, column=1, value="Acme")
    cell.hyperlink = "https://acmecorp.com"
    assert extract_url(cell) == "https://acmecorp.com"


def test_extract_url_cell_hyperlink_bare_domain_prepends_scheme():
    ws = Workbook().active
    cell = ws.cell(row=1, column=1, value=None)
    cell.hyperlink = "linkedin.com/company/acme"
    assert extract_url(cell) == "https://linkedin.com/company/acme"


def test_extract_url_cell_hyperlink_target_wins_over_display_text():
    # A bare domain as the link target must not be lost just because it has no "http" in it.
    ws = Workbook().active
    cell = ws.cell(row=1, column=1, value="unrelated text")
    cell.hyperlink = "acmecorp.com"
    assert extract_url(cell) == "https://acmecorp.com"


def test_extract_url_cell_without_hyperlink_and_plain_text_is_empty():
    ws = Workbook().active
    cell = ws.cell(row=1, column=1, value="unrelated text")
    assert extract_url(cell) == ""


def test_extract_url_plain_url_string():
    assert extract_url("https://acmecorp.com/team") == "https://acmecorp.com/team"


def test_extract_url_linkedin_without_scheme():
    assert extract_url("linkedin.com/in/john-doe") == "https://linkedin.com/in/john-doe"


def test_extract_url_www_value_gets_scheme():
    assert extract_url("www.acmecorp.com") == "https://www.acmecorp.com"


def test_extract_url_hyperlink_formula():
    assert extract_url('=HYPERLINK("https://acmecorp.com","Acme Corp")') == "https://acmecorp.com"


def test_extract_url_unrelated_text():
    assert extract_url("Just some notes here") == ""


@pytest.mark.parametrize("value", ["N/A", "not available", "not found", "none", "—", "", None])
def test_extract_url_placeholders(value):
    assert extract_url(value) == ""


# ── extract_domain_from_url ────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, expected", [
    ("https://www.acmecorp.com/path?q=1", "acmecorp.com"),
    ("acmecorp.com", "acmecorp.com"),
    ("www.acmecorp.com", "acmecorp.com"),
    ("https://acmecorp.com/team/page#frag", "acmecorp.com"),
    # Only the "www." prefix is removed, never leading "w" characters.
    ("https://www.walmart.com", "walmart.com"),
    ("www.wipro.com", "wipro.com"),
    ("https://web.com", "web.com"),
    ("wipro.com", "wipro.com"),
])
def test_extract_domain_from_url(raw, expected):
    assert extract_domain_from_url(raw) == expected


def test_extract_domain_from_url_empty():
    assert extract_domain_from_url("") == ""


def test_extract_domain_from_url_bare_garbage_best_effort():
    assert extract_domain_from_url("not_a_domain") == "not_a_domain"


def test_extract_domain_from_url_garbage_best_effort_except_branch():
    # urlparse() raises ValueError("Invalid IPv6 URL") -> except fallback path.
    assert extract_domain_from_url("https://[::1") == "[::1"


def test_extract_domain_from_url_except_branch_keeps_leading_w():
    assert extract_domain_from_url("www.w[x.com/a") == "w[x.com"


# ── hunter_email_count ─────────────────────────────────────────────────────────

class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


def test_hunter_email_count_returns_total(monkeypatch):
    captured = {}

    def fake_get(url, params=None, timeout=None):
        captured["url"] = url
        captured["params"] = params
        captured["timeout"] = timeout
        return _FakeResponse({"data": {"total": 7}})

    monkeypatch.setattr(parsers, "get_hunter_api_key", lambda *a, **k: "test-key")
    monkeypatch.setattr("requests.get", fake_get)

    assert hunter_email_count("acmecorp.com") == 7
    assert captured["url"] == "https://api.hunter.io/v2/email-count"
    assert captured["params"] == {"domain": "acmecorp.com", "api_key": "test-key"}
    assert captured["timeout"] == 10


def test_hunter_email_count_empty_domain_makes_no_request(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("requests.get must not be called")

    monkeypatch.setattr("requests.get", boom)
    assert hunter_email_count("") is None


def test_hunter_email_count_missing_api_key(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("requests.get must not be called")

    monkeypatch.setattr("requests.get", boom)
    monkeypatch.setattr(parsers, "get_hunter_api_key", lambda *a, **k: None)
    assert hunter_email_count("acmecorp.com") is None


def test_hunter_email_count_request_error_warns(monkeypatch, capsys):
    def boom(*args, **kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr(parsers, "get_hunter_api_key", lambda *a, **k: "test-key")
    monkeypatch.setattr("requests.get", boom)

    assert hunter_email_count("acmecorp.com") is None
    assert "[WARN] Hunter email-count error for 'acmecorp.com': network down" in capsys.readouterr().out


def test_hunter_email_count_genuine_zero_stays_zero(monkeypatch):
    monkeypatch.setattr(parsers, "get_hunter_api_key", lambda *a, **k: "test-key")
    monkeypatch.setattr("requests.get", lambda *a, **k: _FakeResponse({"data": {"total": 0}}))

    assert hunter_email_count("acmecorp.com") == 0


@pytest.mark.parametrize("payload", [
    {"errors": [{"id": "authentication_failed", "code": 401, "details": "Invalid API key"}]},
    {"status": "weird"},
    {"data": None},
])
def test_hunter_email_count_error_body_is_unknown_not_zero(monkeypatch, payload):
    monkeypatch.setattr(parsers, "get_hunter_api_key", lambda *a, **k: "test-key")
    monkeypatch.setattr("requests.get", lambda *a, **k: _FakeResponse(payload))

    assert hunter_email_count("acmecorp.com") is None


def test_hunter_email_count_never_prints_the_api_key(monkeypatch, capsys):
    def boom(*args, **kwargs):
        raise RuntimeError("404 for url: https://api.hunter.io/v2/email-count?domain=a.com&api_key=SECRETKEY123")

    monkeypatch.setattr(parsers, "get_hunter_api_key", lambda *a, **k: "SECRETKEY123")
    monkeypatch.setattr("requests.get", boom)

    assert hunter_email_count("a.com") is None
    out = capsys.readouterr().out
    assert "SECRETKEY123" not in out
    assert "api_key=***" in out


# ── parse_shortlister_excel ────────────────────────────────────────────────────

def test_parse_shortlister_excel_extracts_rows(tmp_path):
    path = _write_shortlister_workbook(tmp_path / "report.xlsx", [_holes_row()])
    companies = parse_shortlister_excel(str(path))
    assert companies == [{
        "company_name": "Acme Ltd",
        "ticker": "ACME",
        "industry": "Tech",
        "revenue": "1000",
        "net_income": "100",
        "employees": "50",
        "location": "Mumbai",
        "summary": "Great company",
        "website": "https://acmecorp.com",
        "linkedin_url": "https://linkedin.com/company/acme",
        "linkedin_confirmed": "True",
    }]


def test_parse_shortlister_excel_follows_hyperlink_targets_not_display_text(tmp_path):
    path = _write_shortlister_workbook(tmp_path / "report.xlsx", [_holes_row(Website="Visit our site")])
    wb = openpyxl.load_workbook(path)
    ws = wb.active
    ws.cell(row=2, column=SHORTLISTER_HEADERS.index("Website") + 1).hyperlink = "acmecorp.com"
    ws.cell(row=2, column=SHORTLISTER_HEADERS.index("LinkedIn (Verified)") + 1, value="Profile").hyperlink = (
        "https://www.linkedin.com/company/acme"
    )
    wb.save(path)

    [company] = parse_shortlister_excel(str(path))

    assert company["website"] == "https://acmecorp.com"
    assert company["linkedin_url"] == "https://www.linkedin.com/company/acme"


def test_parse_shortlister_excel_skips_empty_rows(tmp_path):
    rows = [
        _holes_row(),
        [None] * len(SHORTLISTER_HEADERS),
        _holes_row(**{"Company Name": "Beta Ltd"}),
    ]
    path = _write_shortlister_workbook(tmp_path / "report.xlsx", rows)
    companies = parse_shortlister_excel(str(path))
    assert [c["company_name"] for c in companies] == ["Acme Ltd", "Beta Ltd"]


def test_parse_shortlister_excel_missing_file_warns(tmp_path, capsys):
    assert parse_shortlister_excel(str(tmp_path / "does-not-exist.xlsx")) == []
    assert "[WARN] Could not parse Excel" in capsys.readouterr().out


def test_parse_shortlister_excel_corrupt_file_warns(tmp_path, capsys):
    bad = tmp_path / "bad.xlsx"
    bad.write_bytes(b"this is not a real workbook")
    assert parse_shortlister_excel(str(bad)) == []
    assert "[WARN] Could not parse Excel" in capsys.readouterr().out


# ── get_current_session_consolidated_excel ─────────────────────────────────────

def test_get_current_session_consolidated_excel_uses_recorded_last_excel(isolated_var, api_state_reset):
    consolidated = _touch(config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_2020.xlsx")
    shortlister_state.last_excel = str(consolidated)
    assert get_current_session_consolidated_excel() == consolidated


def test_get_current_session_consolidated_excel_prefers_newest_when_last_is_plain(isolated_var, api_state_reset):
    plain = _touch(config.SHORTLISTER_OUTPUT_DIR / "report_2020.xlsx")
    _touch(config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_old.xlsx", mtime=1_000_000)
    newer = _touch(config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_new.xlsx", mtime=2_000_000)
    shortlister_state.last_excel = str(plain)
    assert get_current_session_consolidated_excel() == newer


def test_get_current_session_consolidated_excel_none_when_nothing_exists(isolated_var, api_state_reset):
    assert get_current_session_consolidated_excel() is None


def test_get_current_session_consolidated_excel_ignores_temp_files(isolated_var, api_state_reset):
    _touch(config.SHORTLISTER_OUTPUT_DIR / "~$report_consolidated_2020.xlsx")
    assert get_current_session_consolidated_excel() is None


# ── get_all_decision_makers ───────────────────────────────────────────────────

def test_get_all_decision_makers_flat_layout(isolated_var, api_state_reset):
    path = config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_flat.xlsx"
    _write_consolidated_flat(path, [
        ["Acme Ltd", "https://acmecorp.com", "https://linkedin.com/company/acme", "Mumbai",
         "CEO", "Jane Doe", "https://linkedin.com/in/jane"],
        ["Beta Ltd", "https://beta.com", "", "Delhi",
         "CTO", "John Roe", "https://linkedin.com/in/john"],
    ])
    shortlister_state.last_excel = str(path)

    dms = get_all_decision_makers()
    assert dms == [
        {
            "company_name": "Acme Ltd",
            "company_website": "https://acmecorp.com",
            "company_linkedin": "https://linkedin.com/company/acme",
            "location": "Mumbai",
            "name": "Jane Doe",
            "position": "CEO",
            "linkedin_url": "https://linkedin.com/in/jane",
            "source_file": "report_consolidated_flat.xlsx",
            "id": "dm-1",
        },
        {
            "company_name": "Beta Ltd",
            "company_website": "https://beta.com",
            "company_linkedin": "",
            "location": "Delhi",
            "name": "John Roe",
            "position": "CTO",
            "linkedin_url": "https://linkedin.com/in/john",
            "source_file": "report_consolidated_flat.xlsx",
            "id": "dm-2",
        },
    ]


def test_get_all_decision_makers_collapsible_layout(isolated_var, api_state_reset):
    path = config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_grouped.xlsx"
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Decision Maker Contacts"
    ws.append(["  ▸ Acme Ltd  (2 contacts)"])
    ws.append(["#", "Name", "Position", "LinkedIn (Person)", "Company LinkedIn", "Location"])
    ws.append([1, "Jane Doe", "CEO", "https://linkedin.com/in/jane",
               "https://linkedin.com/company/acme", "Mumbai"])
    ws.append([2, "—", "CFO", "https://linkedin.com/in/skipped", None, "Delhi"])
    wb.save(path)
    shortlister_state.last_excel = str(path)
    # The grouped sheet has no website column; it comes from the run's companies, matched case-insensitively.
    shortlister_state.companies = [{"company_name": "ACME LTD", "website": "https://acmecorp.com"}]

    dms = get_all_decision_makers()
    assert dms == [{
        "company_name": "Acme Ltd",
        "company_website": "https://acmecorp.com",
        "company_linkedin": "https://linkedin.com/company/acme",
        "location": "Mumbai",
        "name": "Jane Doe",
        "position": "CEO",
        "linkedin_url": "https://linkedin.com/in/jane",
        "source_file": "report_consolidated_grouped.xlsx",
        "id": "dm-1",
    }]


def _write_real_consolidated_report(companies):
    """Write a consolidated report with the production writer (grouped contacts sheet)."""
    from leadgen.core.exporters.report import export_consolidated_excel

    path = export_consolidated_excel(companies, "2026-01-01_00-00-00")
    shortlister_state.last_excel = path
    return path


def _report_company(name, website, contacts=("Jane Doe",)):
    return {
        "name": name,
        "website": website,
        "linkedin_verified": f"https://linkedin.com/company/{name.lower().replace(' ', '-')}",
        "location": "Mumbai",
        "decision_makers": [
            {"name": person, "position": "CEO", "linkedin_url": f"https://linkedin.com/in/{person.split()[0].lower()}"}
            for person in contacts
        ],
    }


def test_decision_makers_from_grouped_report_get_website_from_the_report_company_sheet(isolated_var, api_state_reset):
    _write_real_consolidated_report([
        _report_company("Acme Ltd", "https://acmecorp.com"),
        _report_company("Beta Ltd", "https://beta.example.com", contacts=("John Roe", "Mary Major")),
        _report_company("No Site Ltd", ""),
    ])
    assert shortlister_state.companies == []  # nothing in memory: the workbook is the only source

    dms = get_all_decision_makers()

    websites = {(d["company_name"], d["name"]): d["company_website"] for d in dms}
    assert websites == {
        ("Acme Ltd", "Jane Doe"): "https://acmecorp.com",
        ("Beta Ltd", "John Roe"): "https://beta.example.com",
        ("Beta Ltd", "Mary Major"): "https://beta.example.com",
        ("No Site Ltd", "Jane Doe"): "",
    }


def test_decision_makers_website_prefers_the_runs_companies_over_the_workbook(isolated_var, api_state_reset):
    _write_real_consolidated_report([_report_company("Acme Ltd", "https://old.example.com")])
    shortlister_state.companies = [{"company_name": "acme ltd", "website": "https://acmecorp.com"}]

    [dm] = get_all_decision_makers()

    assert dm["company_website"] == "https://acmecorp.com"


def test_get_all_decision_makers_dedup_keeps_first(isolated_var, api_state_reset):
    path = config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_dup.xlsx"
    _write_consolidated_flat(path, [
        ["Acme Ltd", "https://acmecorp.com", "", "Mumbai", "CEO", "Jane Doe", "https://linkedin.com/in/first"],
        ["Acme Ltd", "https://acmecorp.com", "", "Mumbai", "COO", "jane doe", "https://linkedin.com/in/second"],
    ])
    shortlister_state.last_excel = str(path)

    dms = get_all_decision_makers()
    assert len(dms) == 1
    assert dms[0]["position"] == "CEO"
    assert dms[0]["linkedin_url"] == "https://linkedin.com/in/first"
    assert dms[0]["id"] == "dm-1"


def test_get_all_decision_makers_json_fallback(isolated_var, api_state_reset):
    reports = config.SHORTLISTER_OUTPUT_DIR
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "report_session.json").write_text(json.dumps({
        "companies": [{
            "name": "Acme Ltd",
            "website": "https://acmecorp.com",
            "linkedin_verified": "https://linkedin.com/company/acme",
            "location": "Mumbai",
            "decision_makers": [
                {"name": "Jane Doe", "position": "CEO", "linkedin_url": "https://linkedin.com/in/jane"},
                {"name": "—", "position": "CFO", "linkedin_url": "https://linkedin.com/in/skip"},
            ],
        }]
    }), encoding="utf-8")

    dms = get_all_decision_makers()
    assert dms == [{
        "company_name": "Acme Ltd",
        "company_website": "https://acmecorp.com",
        "company_linkedin": "https://linkedin.com/company/acme",
        "location": "Mumbai",
        "name": "Jane Doe",
        "position": "CEO",
        "linkedin_url": "https://linkedin.com/in/jane",
        "source_file": "report_session.json",
        "id": "dm-1",
    }]


def test_get_all_decision_makers_cross_references_linkedin_outputs(isolated_var, api_state_reset):
    path = config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_cross.xlsx"
    _write_consolidated_flat(path, [
        ["Acme Ltd", "https://acmecorp.com", "", "Mumbai", "CEO", "Jane Doe", ""],
    ])
    shortlister_state.last_excel = str(path)

    linkedin_dir = config.LINKEDIN_OUTPUT_DIR
    linkedin_dir.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.append(["Company Name", "X", "Y", "Z", "W", "Decision Maker Name", "Decision Maker LinkedIn"])
    ws.append(["Acme Ltd", "", "", "", "", "Jane Doe", "https://linkedin.com/in/from-contacts"])
    wb.save(linkedin_dir / "contacts_Acme_Ltd_session-1.xlsx")

    dms = get_all_decision_makers()
    assert len(dms) == 1
    assert dms[0]["linkedin_url"] == "https://linkedin.com/in/from-contacts"
    assert dms[0]["id"] == "dm-1"


def test_contacts_files_add_new_people_only_for_companies_in_the_current_run(isolated_var, api_state_reset):
    path = config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_run.xlsx"
    _write_consolidated_flat(path, [
        ["Acme Ltd", "https://acmecorp.com", "", "Mumbai", "CEO", "Jane Doe", ""],
    ])
    shortlister_state.last_excel = str(path)
    shortlister_state.companies = [{"company_name": "Beta Ltd"}]
    _write_consolidated_flat(config.LINKEDIN_OUTPUT_DIR / "contacts_Acme_Ltd_session-1.xlsx", [
        ["Acme Ltd", "https://acmecorp.com", "", "Mumbai", "CTO", "Sam New", "https://linkedin.com/in/sam"],
    ])
    _write_consolidated_flat(config.LINKEDIN_OUTPUT_DIR / "contacts_Beta_Ltd_session-1.xlsx", [
        ["beta ltd", "https://beta.example.com", "https://linkedin.com/company/beta", "Delhi",
         "CFO", "Bea Fin", "https://linkedin.com/in/bea"],
    ])
    _write_consolidated_flat(config.LINKEDIN_OUTPUT_DIR / "contacts_Unrelated_Old_Co_session-0.xlsx", [
        ["Unrelated Old Co", "https://old.example.com", "", "Pune", "CEO", "Olga Old", "https://linkedin.com/in/olga"],
    ])

    dms = get_all_decision_makers()

    assert {(d["company_name"], d["name"]) for d in dms} == {
        ("Acme Ltd", "Jane Doe"),
        ("Acme Ltd", "Sam New"),
        ("beta ltd", "Bea Fin"),
    }
    sam = next(d for d in dms if d["name"] == "Sam New")
    assert sam == {
        "company_name": "Acme Ltd",
        "company_website": "https://acmecorp.com",
        "company_linkedin": "",
        "location": "Mumbai",
        "name": "Sam New",
        "position": "CTO",
        "linkedin_url": "https://linkedin.com/in/sam",
        "source_file": "contacts_Acme_Ltd_session-1.xlsx",
        "id": sam["id"],
    }
    assert sorted(d["id"] for d in dms) == ["dm-1", "dm-2", "dm-3"]


def test_contacts_files_use_only_the_newest_file_of_each_company(isolated_var, api_state_reset):
    path = config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_run.xlsx"
    _write_consolidated_flat(path, [["Acme Ltd", "https://acmecorp.com", "", "Mumbai", "CEO", "Jane Doe", ""]])
    shortlister_state.last_excel = str(path)
    old = _write_consolidated_flat(config.LINKEDIN_OUTPUT_DIR / "contacts_Acme_Ltd_session-20260101-000000.xlsx", [
        ["Acme Ltd", "", "", "Mumbai", "COO", "Olly Older", "https://linkedin.com/in/olly"],
    ])
    os.utime(old, (1_000_000, 1_000_000))
    _write_consolidated_flat(config.LINKEDIN_OUTPUT_DIR / "contacts_Acme_Ltd_session-20261130-000000.xlsx", [
        ["Acme Ltd", "", "", "Mumbai", "CTO", "Nina Newer", "https://linkedin.com/in/nina"],
    ])

    assert {d["name"] for d in get_all_decision_makers()} == {"Jane Doe", "Nina Newer"}


def test_contacts_files_of_other_companies_are_not_even_opened(isolated_var, api_state_reset, monkeypatch):
    path = config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_run.xlsx"
    _write_consolidated_flat(path, [["Acme Ltd", "https://acmecorp.com", "", "Mumbai", "CEO", "Jane Doe", ""]])
    shortlister_state.last_excel = str(path)
    _write_consolidated_flat(config.LINKEDIN_OUTPUT_DIR / "contacts_Acme_Ltd_session-1.xlsx", [["Acme Ltd", "", "", "", "CTO", "Sam New", ""]])
    # Subgraph run for a one-word company: the session id already ends with the name.
    shortlister_state.companies = [{"company_name": "Zen"}]
    _write_consolidated_flat(config.LINKEDIN_OUTPUT_DIR / "contacts_session-2-Zen.xlsx", [["Zen", "", "", "", "CFO", "Sub Graph", ""]])
    _write_consolidated_flat(config.LINKEDIN_OUTPUT_DIR / "contacts_Zeta_Corp_session-1.xlsx", [["Zeta Corp", "", "", "", "CEO", "Zed", ""]])
    opened = []
    real_load = parsers.openpyxl.load_workbook
    monkeypatch.setattr(parsers.openpyxl, "load_workbook", lambda p, **kw: opened.append(Path(p).name) or real_load(p, **kw))

    assert {d["name"] for d in get_all_decision_makers()} == {"Jane Doe", "Sam New", "Sub Graph"}
    assert "contacts_Zeta_Corp_session-1.xlsx" not in opened


def test_contacts_files_skip_blank_and_placeholder_names(isolated_var, api_state_reset):
    path = config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_run.xlsx"
    _write_consolidated_flat(path, [["Acme Ltd", "https://acmecorp.com", "", "Mumbai", "CEO", "Jane Doe", ""]])
    shortlister_state.last_excel = str(path)
    _write_consolidated_flat(config.LINKEDIN_OUTPUT_DIR / "contacts_Acme_Ltd_session-1.xlsx", [
        ["Acme Ltd", "", "", "Mumbai", "CTO", "", ""],
        ["Acme Ltd", "", "", "Mumbai", "CTO", "—", ""],
    ])

    assert [d["name"] for d in get_all_decision_makers()] == ["Jane Doe"]


def test_contacts_files_that_are_temp_or_corrupt_are_ignored(isolated_var, api_state_reset):
    path = config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_run.xlsx"
    _write_consolidated_flat(path, [["Acme Ltd", "https://acmecorp.com", "", "Mumbai", "CEO", "Jane Doe", ""]])
    shortlister_state.last_excel = str(path)
    config.LINKEDIN_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (config.LINKEDIN_OUTPUT_DIR / "contacts_Acme_Ltd_session-2.xlsx").write_bytes(b"not a workbook")
    _write_consolidated_flat(config.LINKEDIN_OUTPUT_DIR / "~$contacts_lock.xlsx", [
        ["Acme Ltd", "", "", "Mumbai", "CTO", "Lock Owner", ""],
    ])

    assert [d["name"] for d in get_all_decision_makers()] == ["Jane Doe"]


def test_newest_consolidated_report_is_used_when_no_report_was_recorded(isolated_var, api_state_reset):
    _touch(config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_old.xlsx", mtime=1_000_000)
    newer = _touch(config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_new.xlsx", mtime=2_000_000)
    assert shortlister_state.last_excel is None

    assert get_current_session_consolidated_excel() == newer


def test_flat_layout_skips_blank_rows(isolated_var, api_state_reset):
    path = config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_flat.xlsx"
    _write_consolidated_flat(path, [
        ["Acme Ltd", "https://acmecorp.com", "", "Mumbai", "CEO", "Jane Doe", ""],
        [None] * len(FLAT_DM_HEADERS),
        ["Beta Ltd", "https://beta.com", "", "Delhi", "CTO", "John Roe", ""],
    ])
    shortlister_state.last_excel = str(path)

    assert [d["name"] for d in get_all_decision_makers()] == ["Jane Doe", "John Roe"]


def test_grouped_banner_without_a_contact_count_still_names_the_company(isolated_var, api_state_reset):
    path = config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_banner.xlsx"
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Decision Maker Contacts"
    ws.append(["▸ Plain Co (several contacts)"])
    ws.append([1, "Jane Doe", "CEO", None, None, "Mumbai"])
    wb.save(path)
    shortlister_state.last_excel = str(path)

    [dm] = get_all_decision_makers()

    assert dm["company_name"] == "Plain Co"
    assert dm["name"] == "Jane Doe"


def test_unreadable_consolidated_report_warns_and_yields_nothing(isolated_var, api_state_reset, capsys):
    path = config.SHORTLISTER_OUTPUT_DIR / "report_consolidated_bad.xlsx"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not a workbook")
    shortlister_state.last_excel = str(path)

    assert get_all_decision_makers() == []
    assert "[WARN] Error reading session Consolidated Excel report_consolidated_bad.xlsx" in capsys.readouterr().out


def test_unreadable_json_report_warns_and_yields_nothing(isolated_var, api_state_reset, capsys):
    config.SHORTLISTER_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (config.SHORTLISTER_OUTPUT_DIR / "report_session.json").write_text("{not json", encoding="utf-8")

    assert get_all_decision_makers() == []
    assert "[WARN] Error reading JSON report report_session.json" in capsys.readouterr().out
