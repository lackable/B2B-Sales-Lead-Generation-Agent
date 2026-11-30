"""Hermetic unit tests for the Shortlister ``screener_fetch`` node (TradingView query building).

``tradingview_screener`` is replaced by an in-memory fake, so nothing touches the network.
"""

import logging
import sys
import types

import pandas as pd
import pytest

from leadgen.agents.shortlister import graph
from leadgen.agents.shortlister.state import ScreenerQuery
from leadgen.core.telemetry.registry import get_logger, register_logger


class _Col:
    """``col("x") >= 1`` etc. return plain tuples so the tests can compare the filters."""

    def __init__(self, name):
        self.name = name

    def __eq__(self, other):
        return ("eq", self.name, other)

    def __ge__(self, other):
        return ("ge", self.name, other)

    def __le__(self, other):
        return ("le", self.name, other)

    def between(self, low, high):
        return ("between", self.name, low, high)


class _FakeQuery:
    instances = []
    results = []

    def __init__(self):
        self.markets = None
        self.selected = None
        self.conditions = None
        self.order = None
        self.limit_n = None
        _FakeQuery.instances.append(self)

    def set_markets(self, *markets):
        self.markets = markets
        return self

    def select(self, *columns):
        self.selected = columns
        return self

    def where(self, *conditions):
        self.conditions = list(conditions)
        return self

    def order_by(self, column, ascending=True):
        self.order = (column, ascending)
        return self

    def limit(self, count):
        self.limit_n = count
        return self

    def get_scanner_data(self):
        outcome = _FakeQuery.results.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


@pytest.fixture
def tradingview(monkeypatch):
    _FakeQuery.instances = []
    _FakeQuery.results = []
    fake_module = types.ModuleType("tradingview_screener")
    fake_module.Query = _FakeQuery
    fake_module.col = _Col
    monkeypatch.setitem(sys.modules, "tradingview_screener", fake_module)
    return _FakeQuery


class _Capture:
    def __init__(self):
        self.events = []

    def event(self, event_type, data, *, level=None, component=None):
        self.events.append({"event_type": event_type, "data": dict(data), "level": level, "component": component})

    def of(self, event_type):
        return [e["data"] for e in self.events if e["event_type"] == event_type]


@pytest.fixture
def capture_events():
    capture = _Capture()
    previous = get_logger()
    register_logger(capture)
    try:
        yield capture
    finally:
        register_logger(previous)


def _frame(*names):
    return pd.DataFrame(
        {
            "ticker": [f"NSE:{n.upper()}" for n in names],
            "name": list(names),
            "total_revenue_ttm": [100.0 * (i + 1) for i in range(len(names))],
        }
    )


async def _fetch(query, configurable=None):
    return await graph.screener_fetch({"screener_query": query}, {"configurable": configurable or {}})


@pytest.mark.asyncio
async def test_builds_the_query_from_every_filter_and_returns_unique_companies(tradingview, capture_events):
    tradingview.results = [(3, _frame("Acme", "Beta", "Acme"))]
    query = ScreenerQuery(
        sector="Process Industries",
        industry="Chemicals: Specialty",
        revenue_min=1e9,
        revenue_max=5e9,
        profit_min=1e7,
        profit_max=9e8,
    )

    cmd = await _fetch(query)

    assert cmd.goto == "yfinance_enricher"
    assert [c["name"] for c in cmd.update["raw_companies"]] == ["Acme", "Beta"]
    sent = tradingview.instances[0]
    assert sent.markets == ("india",)
    assert sent.limit_n == 60
    assert sent.order == ("total_revenue_ttm", False)
    assert sent.conditions == [
        ("eq", "sector", "Process Industries"),
        ("eq", "industry", "Chemicals: Specialty"),
        ("between", "total_revenue_ttm", 1e9, 5e9),
        ("between", "net_income_ttm", 1e7, 9e8),
    ]
    search = capture_events.of("search_query")[0]
    assert search["source"] == "tradingview"
    assert search["result_count"] == 3
    exit_summary = capture_events.of("node_exit")[0]["output_summary"]
    assert exit_summary["raw_count"] == 2
    assert exit_summary["dedup_removed"] == 1
    assert exit_summary["sample_tickers"] == ["NSE:ACME", "NSE:BETA"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bounds, expected",
    [
        ({"revenue_min": 5.0}, ("ge", "total_revenue_ttm", 5.0)),
        ({"revenue_max": 7.0}, ("le", "total_revenue_ttm", 7.0)),
        ({"profit_min": 1.0}, ("ge", "net_income_ttm", 1.0)),
        # a lone upper profit bound used to be ignored entirely
        ({"profit_max": 2.0}, ("le", "net_income_ttm", 2.0)),
    ],
)
async def test_a_single_sided_bound_becomes_a_comparison_filter(tradingview, bounds, expected):
    tradingview.results = [(1, _frame("Acme"))]

    await _fetch(ScreenerQuery(sector="Finance", **bounds))

    assert tradingview.instances[0].conditions == [("eq", "sector", "Finance"), expected]


@pytest.mark.asyncio
async def test_market_comes_from_the_agent_configuration_and_the_query_limit_wins(tradingview, capture_events):
    tradingview.results = [(1, _frame("Acme"))]
    query = ScreenerQuery(sector="Finance", market="uk", limit=99)

    await _fetch(query, {"screener_market": "INDIA", "screener_limit": 25})

    sent = tradingview.instances[0]
    assert sent.markets == ("india",)
    assert sent.limit_n == 99


@pytest.mark.asyncio
async def test_configured_limit_is_the_fallback_when_the_query_has_none(tradingview, capture_events):
    tradingview.results = [(1, _frame("Acme"))]

    await _fetch(ScreenerQuery(sector="Finance", limit=0), {"screener_limit": 25})

    assert tradingview.instances[0].limit_n == 25


@pytest.mark.asyncio
async def test_without_any_filter_the_query_is_not_restricted(tradingview):
    tradingview.results = [(1, _frame("Acme"))]

    await _fetch(ScreenerQuery(sector=""))

    assert tradingview.instances[0].conditions is None


@pytest.mark.asyncio
async def test_empty_result_retries_with_a_sector_only_filter(tradingview, capture_events):
    tradingview.results = [(0, _frame()), (2, _frame("Acme", "Beta"))]
    query = ScreenerQuery(
        sector="Finance", industry="Major Banks", revenue_min=10.0, revenue_max=20.0, profit_min=1.0
    )

    cmd = await _fetch(query)

    assert [c["name"] for c in cmd.update["raw_companies"]] == ["Acme", "Beta"]
    assert len(tradingview.instances) == 2
    assert tradingview.instances[1].conditions == [
        ("eq", "sector", "Finance"),
        ("between", "total_revenue_ttm", 10.0, 20.0),
    ]
    assert {"stage": "screener_fetch", "progress_pct": 18, "message": "Fallback: sector-only filter"} in (
        capture_events.of("progress")
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bounds, expected_revenue_filter",
    [
        ({"revenue_min": 10.0}, ("ge", "total_revenue_ttm", 10.0)),
        ({"revenue_max": 20.0}, ("le", "total_revenue_ttm", 20.0)),
    ],
)
async def test_sector_only_retry_keeps_a_single_sided_revenue_bound(tradingview, bounds, expected_revenue_filter):
    tradingview.results = [(0, _frame()), (1, _frame("Acme"))]

    await _fetch(ScreenerQuery(sector="Finance", industry="Major Banks", **bounds))

    assert tradingview.instances[1].conditions == [("eq", "sector", "Finance"), expected_revenue_filter]


@pytest.mark.asyncio
async def test_still_empty_result_relaxes_the_revenue_floor_by_half(tradingview):
    tradingview.results = [(0, _frame()), (0, _frame()), (1, _frame("Acme"))]
    query = ScreenerQuery(sector="Finance", industry="Major Banks", revenue_min=100.0)

    cmd = await _fetch(query)

    assert [c["name"] for c in cmd.update["raw_companies"]] == ["Acme"]
    assert tradingview.instances[2].conditions == [
        ("eq", "sector", "Finance"),
        ("ge", "total_revenue_ttm", 50.0),
    ]


@pytest.mark.asyncio
async def test_relaxed_retry_without_sector_or_revenue_floor_is_unfiltered(tradingview):
    tradingview.results = [(0, _frame()), (0, _frame())]

    cmd = await _fetch(ScreenerQuery(sector=""))

    assert cmd.update["raw_companies"] == []
    assert tradingview.instances[1].conditions is None


@pytest.mark.asyncio
async def test_duplicate_columns_in_the_scanner_frame_are_dropped(tradingview):
    frame = pd.concat([_frame("Acme", "Beta"), _frame("Acme", "Beta")[["name"]]], axis=1)
    tradingview.results = [(2, frame)]

    cmd = await _fetch(ScreenerQuery(sector="Finance"))

    assert [c["name"] for c in cmd.update["raw_companies"]] == ["Acme", "Beta"]


@pytest.mark.asyncio
async def test_a_failing_query_closes_the_node_with_an_error_and_reraises(tradingview, capture_events):
    tradingview.results = [RuntimeError("scanner down")]

    with pytest.raises(RuntimeError, match="scanner down"):
        await _fetch(ScreenerQuery(sector="Finance"))

    node_exit = capture_events.of("node_exit")[0]
    assert node_exit["node_name"] == "screener_fetch"
    assert node_exit["error"] == "scanner down"
    assert capture_events.events[-1]["level"] == logging.ERROR
