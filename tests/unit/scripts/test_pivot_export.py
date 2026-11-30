"""Unit tests for ``scripts/pivot_export.py`` — the filterable decision-maker export.

The input workbooks come from the production writer (``core/exporters/report.py``), so
the script is exercised against the grouped layout the report really has.
"""

import importlib.util
import sys
from pathlib import Path

import openpyxl
import pytest
from openpyxl import Workbook

from leadgen.core.exporters.report import export_consolidated_excel

_SCRIPT_PATH = Path(__file__).resolve().parents[3] / "scripts" / "pivot_export.py"
_spec = importlib.util.spec_from_file_location("leadgen_cli_pivot_export", _SCRIPT_PATH)
pivot_export = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pivot_export)

PIVOT_HEADERS = [
    "Company Name",
    "Decision Maker Name",
    "Decision Maker Position",
    "Decision Maker LinkedIn",
    "Location",
]
FLAT_HEADERS = [
    "Company Name", "Company Website", "Company LinkedIn", "Location",
    "Decision Maker Position", "Decision Maker Name", "Decision Maker LinkedIn",
]


def _company(name, people):
    return {
        "name": name,
        "website": f"https://{name.lower().replace(' ', '')}.example.com",
        "linkedin_verified": f"https://linkedin.com/company/{name.lower().replace(' ', '-')}",
        "location": "Mumbai",
        "decision_makers": [
            {"name": person, "position": position, "linkedin_url": f"https://linkedin.com/in/{person.split()[0].lower()}"}
            for person, position in people
        ],
    }


def _run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["pivot_export.py", *args])
    pivot_export.main()


def _rows(path):
    sheet = openpyxl.load_workbook(path).active
    return sheet, [[cell.value for cell in row] for row in sheet.iter_rows(min_row=1)]


@pytest.fixture
def grouped_report(isolated_var):
    return export_consolidated_excel(
        [
            _company("Zeta Corp", [("Zed Last", "CEO")]),
            _company("Acme Ltd", [("Jane Doe", "CEO"), ("John Roe", "CFO")]),
            _company("Empty Inc", []),
        ],
        "2026-01-01_00-00-00",
    )


def test_main_flattens_the_grouped_report_into_a_filterable_sheet(grouped_report, tmp_path, monkeypatch, capsys):
    output = tmp_path / "pivot.xlsx"

    _run(monkeypatch, "--input", grouped_report, "--output", str(output))

    sheet, rows = _rows(output)
    assert sheet.title == "Pivot - Filter by Company"
    assert rows == [
        PIVOT_HEADERS,
        ["Acme Ltd", "Jane Doe", "CEO", "https://linkedin.com/in/jane", "Mumbai"],
        ["Acme Ltd", "John Roe", "CFO", "https://linkedin.com/in/john", "Mumbai"],
        ["Zeta Corp", "Zed Last", "CEO", "https://linkedin.com/in/zed", "Mumbai"],
    ]
    assert sheet.auto_filter.ref == "A1:E4"
    assert sheet.freeze_panes == "A2"
    out = capsys.readouterr().out
    assert "3 contacts | 2 companies" in out
    assert str(output) in out


def test_main_defaults_the_output_next_to_the_input(grouped_report, monkeypatch):
    _run(monkeypatch, "--input", grouped_report)

    expected = Path(grouped_report).with_name(Path(grouped_report).stem + "_pivot.xlsx")
    assert expected.is_file()
    _, rows = _rows(expected)
    assert len(rows) == 4


def test_missing_values_render_as_a_dash(isolated_var, tmp_path, monkeypatch):
    report = export_consolidated_excel(
        [{"name": "Acme Ltd", "decision_makers": [{"name": "Jane Doe"}]}], "2026-01-02_00-00-00"
    )
    output = tmp_path / "pivot.xlsx"

    _run(monkeypatch, "--input", report, "--output", str(output))

    _, rows = _rows(output)
    assert rows[1] == ["Acme Ltd", "Jane Doe", "—", "—", "—"]


def test_main_still_reads_the_older_flat_layout(tmp_path, monkeypatch):
    source = tmp_path / "flat.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Decision Maker Contacts"
    ws.append(FLAT_HEADERS)
    ws.append(["Beta Ltd", "https://beta.example.com", "", "Delhi", "CTO", "Bea Tee", "https://linkedin.com/in/bea"])
    ws.append(["Acme Ltd", "https://acme.example.com", "", "Pune", "CEO", "Al Pha", ""])
    wb.save(source)
    output = tmp_path / "pivot.xlsx"

    _run(monkeypatch, "--input", str(source), "--output", str(output))

    _, rows = _rows(output)
    assert rows[1:] == [
        ["Acme Ltd", "Al Pha", "CEO", "—", "Pune"],
        ["Beta Ltd", "Bea Tee", "CTO", "https://linkedin.com/in/bea", "Delhi"],
    ]


def test_custom_sheet_name_is_honoured(tmp_path, monkeypatch):
    source = tmp_path / "custom.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Contacts"
    ws.append(FLAT_HEADERS)
    ws.append(["Acme Ltd", "", "", "Pune", "CEO", "Al Pha", ""])
    wb.save(source)
    output = tmp_path / "pivot.xlsx"

    _run(monkeypatch, "--input", str(source), "--output", str(output), "--sheet", "Contacts")

    _, rows = _rows(output)
    assert rows[1][:2] == ["Acme Ltd", "Al Pha"]


def test_unknown_sheet_is_reported_with_the_available_ones(grouped_report, tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="'Nope' not found.*Decision Maker Contacts"):
        _run(monkeypatch, "--input", grouped_report, "--output", str(tmp_path / "x.xlsx"), "--sheet", "Nope")


def test_missing_input_file_exits_with_a_usage_error(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc_info:
        _run(monkeypatch, "--input", str(tmp_path / "missing.xlsx"))

    assert exc_info.value.code == 2
    assert "input file not found" in capsys.readouterr().err
