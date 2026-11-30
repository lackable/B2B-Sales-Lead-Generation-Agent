"""Hermetic tests for the Selenium branch of ``extract_linkedin_from_website_selenium``.

``selenium`` and ``webdriver_manager`` are replaced by in-memory fakes (no browser, no driver download, no network).
"""

import sys
import types

import pytest

from leadgen.agents.shortlister import scraping
from leadgen.agents.shortlister.scraping import extract_linkedin_from_website_selenium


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


class _Response:
    def __init__(self, status_code, text):
        self.status_code = status_code
        self.text = text


def _http_returns(monkeypatch, response):
    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

        def get(self, url):
            return response

    monkeypatch.setattr(scraping.httpx, "Client", _Client)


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
    _http_returns(monkeypatch, _Response(200, '<a href="https://www.linkedin.com/company/acme-http">x</a>'))

    assert extract_linkedin_from_website_selenium("acme.example") == "https://www.linkedin.com/company/acme-http"
    assert selenium_env.driver.quit_called is True


def test_no_link_anywhere_returns_none(selenium_env, monkeypatch):
    selenium_env.driver = _Driver(page_source="<html></html>")
    _http_returns(monkeypatch, _Response(200, "<html></html>"))

    assert extract_linkedin_from_website_selenium("acme.example") is None


def test_browser_start_failure_falls_back_to_the_http_scan(selenium_env, monkeypatch, capsys):
    selenium_env.chrome_error = RuntimeError("chrome not installed")
    _http_returns(monkeypatch, _Response(200, '<a href="https://www.linkedin.com/company/acme-http">x</a>'))

    found = extract_linkedin_from_website_selenium("acme.example", company_name="Acme")

    assert found == "https://www.linkedin.com/company/acme-http"
    assert "Selenium fetch failed (chrome not installed)" in capsys.readouterr().out


def test_page_load_failure_falls_back_to_the_http_scan_and_still_quits(selenium_env, monkeypatch):
    selenium_env.driver = _Driver(get_error=TimeoutError("page load timeout"))
    _http_returns(monkeypatch, _Response(200, '<a href="https://www.linkedin.com/company/acme-http">x</a>'))

    assert extract_linkedin_from_website_selenium("acme.example") == "https://www.linkedin.com/company/acme-http"
    assert selenium_env.driver.quit_called is True
