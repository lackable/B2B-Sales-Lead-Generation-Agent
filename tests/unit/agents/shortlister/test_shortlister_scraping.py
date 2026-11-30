"""Hermetic unit tests for the Shortlister scraping helpers."""

import sys
import types

import pytest

from leadgen.agents.shortlister import scraping
from leadgen.agents.shortlister.scraping import (
    _clean_linkedin_url,
    _normalize_website_url,
    extract_linkedin_from_website_selenium,
)

# ── _normalize_website_url ────────────────────────────────────────────────────


def test_normalize_website_url_invalid_values_return_empty():
    assert _normalize_website_url("") == ""
    assert _normalize_website_url("not found") == ""
    assert _normalize_website_url("NONE") == ""
    assert _normalize_website_url("nan") == ""
    assert _normalize_website_url(None) == ""


def test_normalize_website_url_adds_scheme_when_missing():
    assert _normalize_website_url("acme.com") == "https://acme.com"
    assert _normalize_website_url("  acme.com  ") == "https://acme.com"


def test_normalize_website_url_preserves_existing_scheme():
    assert _normalize_website_url("http://acme.com") == "http://acme.com"
    assert _normalize_website_url("https://acme.com") == "https://acme.com"


# ── _clean_linkedin_url ───────────────────────────────────────────────────────


def test_clean_linkedin_url_empty_returns_empty():
    assert _clean_linkedin_url("") == ""


def test_clean_linkedin_url_rebuilds_on_www_host():
    assert (
        _clean_linkedin_url("https://in.linkedin.com/company/acme")
        == "https://www.linkedin.com/company/acme"
    )


def test_clean_linkedin_url_strips_trailing_punctuation():
    assert (
        _clean_linkedin_url("https://www.linkedin.com/company/acme.")
        == "https://www.linkedin.com/company/acme"
    )
    assert (
        _clean_linkedin_url('https://www.linkedin.com/company/acme",')
        == "https://www.linkedin.com/company/acme"
    )


def test_clean_linkedin_url_strips_trailing_slash():
    assert (
        _clean_linkedin_url("https://www.linkedin.com/company/acme/")
        == "https://www.linkedin.com/company/acme"
    )


# ── Selenium extraction with httpx fallback ───────────────────────────────────


class _FakeResponse:
    def __init__(self, status_code, text):
        self.status_code = status_code
        self.text = text


class _FakeClient:
    """Minimal httpx.Client stand-in that records requested URLs."""

    def __init__(self, response=None, exc=None):
        self._response = response
        self._exc = exc
        self.requested = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url):
        self.requested.append(url)
        if self._exc is not None:
            raise self._exc
        return self._response


def _force_selenium_unavailable(monkeypatch):
    """Make ``from selenium import webdriver`` raise so the httpx fallback runs."""
    monkeypatch.setitem(sys.modules, "selenium", None)


def test_extract_returns_none_for_invalid_website():
    assert extract_linkedin_from_website_selenium("") is None
    assert extract_linkedin_from_website_selenium("not found") is None


def test_extract_falls_back_to_httpx_when_selenium_unavailable(monkeypatch):
    _force_selenium_unavailable(monkeypatch)
    html = '<a href="https://www.linkedin.com/company/acme/">Acme on LinkedIn</a>'
    fake = _FakeClient(response=_FakeResponse(200, html))
    monkeypatch.setattr(scraping.httpx, "Client", lambda *args, **kwargs: fake)

    result = extract_linkedin_from_website_selenium("acme.com", company_name="Acme")

    assert result == "https://www.linkedin.com/company/acme"
    assert fake.requested == ["https://acme.com"]


def test_extract_returns_none_when_http_page_has_no_link(monkeypatch):
    _force_selenium_unavailable(monkeypatch)
    fake = _FakeClient(response=_FakeResponse(200, "<html><body>No links here</body></html>"))
    monkeypatch.setattr(scraping.httpx, "Client", lambda *args, **kwargs: fake)

    assert extract_linkedin_from_website_selenium("acme.com") is None


def test_extract_returns_none_when_http_request_raises(monkeypatch):
    _force_selenium_unavailable(monkeypatch)
    fake = _FakeClient(exc=RuntimeError("network unreachable"))
    monkeypatch.setattr(scraping.httpx, "Client", lambda *args, **kwargs: fake)

    assert extract_linkedin_from_website_selenium("acme.com") is None


def test_extract_ignores_non_ok_http_status(monkeypatch):
    _force_selenium_unavailable(monkeypatch)
    html = '<a href="https://www.linkedin.com/company/acme">Acme</a>'
    fake = _FakeClient(response=_FakeResponse(500, html))
    monkeypatch.setattr(scraping.httpx, "Client", lambda *args, **kwargs: fake)

    assert extract_linkedin_from_website_selenium("acme.com") is None


# ── Selenium extraction with in-memory selenium fakes ─────────────────────────
# ``selenium`` and ``webdriver_manager`` are replaced by fakes (no browser, no driver download, no network).


class _Anchor:
    def __init__(self, href=None, error=None):
        self._href = href
        self._error = error

    def get_attribute(self, name):
        if self._error is not None:
            raise self._error
        return self._href


class _Driver:
    def __init__(self, anchors=(), page_source="", get_error=None, quit_error=None):
        self.anchors = list(anchors)
        self.page_source = page_source
        self.get_error = get_error
        self.quit_error = quit_error
        self.visited = []
        self.quit_called = False
        self.timeouts = []

    def set_page_load_timeout(self, seconds):
        self.timeouts.append(seconds)

    def set_script_timeout(self, seconds):
        self.timeouts.append(seconds)

    def get(self, url):
        self.visited.append(url)
        if self.get_error is not None:
            raise self.get_error

    def find_elements(self, by, value):
        return self.anchors

    def quit(self):
        self.quit_called = True
        if self.quit_error is not None:
            raise self.quit_error


class _Options:
    def __init__(self):
        self.arguments = []

    def add_argument(self, argument):
        self.arguments.append(argument)


class _Service:
    def __init__(self, executable_path=None):
        self.executable_path = executable_path


@pytest.fixture
def selenium_env(monkeypatch):
    """Install fake selenium / webdriver_manager modules; returns a handle to script the browser."""
    env = types.SimpleNamespace(driver=_Driver(), chrome_error=None, built=[], manager_error=None)

    def chrome(service=None, options=None):
        if env.chrome_error is not None:
            raise env.chrome_error
        env.built.append({"service": service, "options": options})
        return env.driver

    class _Manager:
        def install(self):
            if env.manager_error is not None:
                raise env.manager_error
            return "/fake/chromedriver"

    modules = {
        "selenium": types.ModuleType("selenium"),
        "selenium.webdriver": types.ModuleType("selenium.webdriver"),
        "selenium.webdriver.chrome": types.ModuleType("selenium.webdriver.chrome"),
        "selenium.webdriver.chrome.options": types.ModuleType("selenium.webdriver.chrome.options"),
        "selenium.webdriver.chrome.service": types.ModuleType("selenium.webdriver.chrome.service"),
        "selenium.webdriver.common": types.ModuleType("selenium.webdriver.common"),
        "selenium.webdriver.common.by": types.ModuleType("selenium.webdriver.common.by"),
        "webdriver_manager": types.ModuleType("webdriver_manager"),
        "webdriver_manager.chrome": types.ModuleType("webdriver_manager.chrome"),
    }
    modules["selenium"].webdriver = modules["selenium.webdriver"]
    modules["selenium.webdriver"].Chrome = chrome
    modules["selenium.webdriver.chrome.options"].Options = _Options
    modules["selenium.webdriver.chrome.service"].Service = _Service
    modules["selenium.webdriver.common.by"].By = types.SimpleNamespace(TAG_NAME="tag name")
    modules["webdriver_manager.chrome"].ChromeDriverManager = _Manager
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    return env


def _no_http(monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError("the HTTP fallback must not run when Selenium found the link")

    monkeypatch.setattr(scraping.httpx, "Client", unexpected)


def _http_returns(monkeypatch, response):
    fake = _FakeClient(response=response)
    monkeypatch.setattr(scraping.httpx, "Client", lambda *args, **kwargs: fake)


def test_anchor_href_is_found_cleaned_and_the_browser_is_closed(selenium_env, monkeypatch):
    _no_http(monkeypatch)
    selenium_env.driver = _Driver(
        anchors=[_Anchor("https://acme.example/about"), _Anchor("https://in.linkedin.com/company/acme-india/")]
    )

    found = extract_linkedin_from_website_selenium("acme.example", company_name="Acme", timeout=7)

    assert found == "https://www.linkedin.com/company/acme-india"
    assert selenium_env.driver.visited == ["https://acme.example"]
    assert selenium_env.driver.timeouts == [7, 7]
    assert selenium_env.driver.quit_called is True
    options = selenium_env.built[0]["options"]
    assert "--headless=new" in options.arguments
    assert selenium_env.built[0]["service"].executable_path == "/fake/chromedriver"


def test_school_pages_count_as_company_pages(selenium_env, monkeypatch):
    _no_http(monkeypatch)
    selenium_env.driver = _Driver(anchors=[_Anchor("https://www.linkedin.com/school/acme-institute")])

    assert extract_linkedin_from_website_selenium("acme.example") == "https://www.linkedin.com/school/acme-institute"


def test_rendered_page_source_is_searched_when_no_anchor_matches(selenium_env, monkeypatch):
    _no_http(monkeypatch)
    selenium_env.driver = _Driver(
        anchors=[_Anchor("https://acme.example/contact"), _Anchor(None)],
        page_source='<script>{"url":"https://www.linkedin.com/company/acme-corp"}</script>',
    )

    assert extract_linkedin_from_website_selenium("acme.example") == "https://www.linkedin.com/company/acme-corp"


def test_an_unreadable_anchor_is_skipped(selenium_env, monkeypatch):
    _no_http(monkeypatch)
    selenium_env.driver = _Driver(
        anchors=[_Anchor(error=RuntimeError("stale element")), _Anchor("https://www.linkedin.com/company/acme")]
    )

    assert extract_linkedin_from_website_selenium("acme.example") == "https://www.linkedin.com/company/acme"


def test_a_failing_quit_does_not_hide_the_result(selenium_env, monkeypatch):
    _no_http(monkeypatch)
    selenium_env.driver = _Driver(
        anchors=[_Anchor("https://www.linkedin.com/company/acme")], quit_error=RuntimeError("already closed")
    )

    assert extract_linkedin_from_website_selenium("acme.example") == "https://www.linkedin.com/company/acme"
    assert selenium_env.driver.quit_called is True


def test_driver_download_failure_falls_back_to_the_default_service(selenium_env, monkeypatch):
    _no_http(monkeypatch)
    selenium_env.manager_error = RuntimeError("offline")
    selenium_env.driver = _Driver(anchors=[_Anchor("https://www.linkedin.com/company/acme")])

    extract_linkedin_from_website_selenium("acme.example")

    assert selenium_env.built[0]["service"].executable_path is None


def test_page_without_a_link_falls_through_to_the_http_scan(selenium_env, monkeypatch):
    selenium_env.driver = _Driver(anchors=[_Anchor("https://acme.example/x")], page_source="<html></html>")
    _http_returns(monkeypatch, _FakeResponse(200, '<a href="https://www.linkedin.com/company/acme-http">x</a>'))

    assert extract_linkedin_from_website_selenium("acme.example") == "https://www.linkedin.com/company/acme-http"
    assert selenium_env.driver.quit_called is True


def test_no_link_anywhere_returns_none(selenium_env, monkeypatch):
    selenium_env.driver = _Driver(page_source="<html></html>")
    _http_returns(monkeypatch, _FakeResponse(200, "<html></html>"))

    assert extract_linkedin_from_website_selenium("acme.example") is None


def test_browser_start_failure_falls_back_to_the_http_scan(selenium_env, monkeypatch, capsys):
    selenium_env.chrome_error = RuntimeError("chrome not installed")
    _http_returns(monkeypatch, _FakeResponse(200, '<a href="https://www.linkedin.com/company/acme-http">x</a>'))

    found = extract_linkedin_from_website_selenium("acme.example", company_name="Acme")

    assert found == "https://www.linkedin.com/company/acme-http"
    assert "Selenium fetch failed (chrome not installed)" in capsys.readouterr().out


def test_page_load_failure_falls_back_to_the_http_scan_and_still_quits(selenium_env, monkeypatch):
    selenium_env.driver = _Driver(get_error=TimeoutError("page load timeout"))
    _http_returns(monkeypatch, _FakeResponse(200, '<a href="https://www.linkedin.com/company/acme-http">x</a>'))

    assert extract_linkedin_from_website_selenium("acme.example") == "https://www.linkedin.com/company/acme-http"
    assert selenium_env.driver.quit_called is True
