"""Unit tests for leadgen.core.telemetry.handlers."""

import json
import logging
import logging.handlers
import uuid
from datetime import datetime, timezone

import pytest

from leadgen.core.telemetry import handlers
from leadgen.core.telemetry.handlers import (
    CentralLogHandler,
    StructuredFileHandler,
    _build_envelope,
)

ENVELOPE_KEYS = {
    "schema_version",
    "event_id",
    "sequence",
    "timestamp",
    "level",
    "run_id",
    "agent",
    "component",
    "event_type",
    "correlation_id",
    "parent_run_id",
    "execution_id",
    "parent_execution_id",
    "company",
    "branch",
    "data",
}


def _make_record(**attrs) -> logging.LogRecord:
    record = logging.LogRecord(
        name=attrs.pop("name", "pipeline"),
        level=attrs.pop("level", logging.INFO),
        pathname=__file__,
        lineno=1,
        msg=attrs.pop("msg", "event"),
        args=(),
        exc_info=None,
    )
    for key, value in attrs.items():
        setattr(record, key, value)
    return record


# ── _build_envelope ──────────────────────────────────────────────────────────


def test_build_envelope_has_exact_keys_and_values():
    record = _make_record(
        level=logging.WARNING,
        agent="shortlister",
        run_id="run-1",
        event_type="node_enter",
        data={"node": "query"},
        component="agent.node",
        correlation_id="corr-1",
        parent_run_id="pr",
        execution_id="e1",
        parent_execution_id="pe1",
        company="Acme",
        branch="b1",
    )
    record.created = 0.0

    envelope = _build_envelope(record)

    assert set(envelope) == ENVELOPE_KEYS
    assert envelope["schema_version"] == "1.1"
    assert uuid.UUID(envelope["event_id"])
    assert isinstance(envelope["sequence"], int)
    assert envelope["timestamp"] == datetime.fromtimestamp(0.0, tz=timezone.utc).isoformat()
    assert envelope["level"] == "WARNING"
    assert envelope["run_id"] == "run-1"
    assert envelope["agent"] == "shortlister"
    assert envelope["component"] == "agent.node"
    assert envelope["event_type"] == "node_enter"
    assert envelope["correlation_id"] == "corr-1"
    assert envelope["parent_run_id"] == "pr"
    assert envelope["execution_id"] == "e1"
    assert envelope["parent_execution_id"] == "pe1"
    assert envelope["company"] == "Acme"
    assert envelope["branch"] == "b1"
    assert envelope["data"] == {"node": "query"}


def test_build_envelope_defaults_for_bare_record():
    envelope = _build_envelope(_make_record(name="my.logger"))

    assert envelope["event_type"] == "log"
    assert envelope["agent"] == "unknown"
    assert envelope["run_id"] == "unknown"
    assert envelope["component"] == "my.logger"
    assert envelope["correlation_id"] is None
    assert envelope["parent_run_id"] is None
    assert envelope["execution_id"] is None
    assert envelope["parent_execution_id"] is None
    assert envelope["company"] is None
    assert envelope["branch"] is None
    assert envelope["data"] == {}
    assert envelope["level"] == "INFO"


def test_build_envelope_redacts_data():
    record = _make_record(data={"api_key": "secret", "nested": {"token": "t", "ok": 1}})
    assert _build_envelope(record)["data"] == {"api_key": "***", "nested": {"token": "***", "ok": 1}}


def test_build_envelope_scrubs_secrets_inside_string_values_recursively():
    record = _make_record(data={
        "error": "404 for url: https://serpapi.com/search?q=x&api_key=SECRETKEY123",
        "nested": {"messages": ["token=TOPSECRET failed", {"deep": "fine&secret=HUSH"}]},
        "count": 7,
        "flag": None,
        "total_tokens": 1234,
    })

    data = _build_envelope(record)["data"]

    assert data["error"] == "404 for url: https://serpapi.com/search?q=x&api_key=***"
    assert data["nested"] == {"messages": ["token=*** failed", {"deep": "fine&secret=***"}]}
    assert (data["count"], data["flag"], data["total_tokens"]) == (7, None, 1234)
    assert "SECRETKEY123" not in json.dumps(data)


def test_build_envelope_sequence_is_monotonically_increasing():
    first = _build_envelope(_make_record())
    second = _build_envelope(_make_record())
    assert second["sequence"] - first["sequence"] == 1


def test_build_envelope_caches_on_record():
    record = _make_record(event_type="evt")
    first = _build_envelope(record)
    second = _build_envelope(record)
    assert first is second
    assert getattr(record, "_structured_envelope") is first


def test_build_envelope_reuses_cached_envelope_even_after_mutation():
    record = _make_record(event_type="evt", data={"a": 1})
    first = _build_envelope(record)
    record.data = {"a": 2}
    assert _build_envelope(record) is first
    assert _build_envelope(record)["data"] == {"a": 1}


# ── StructuredFileHandler ────────────────────────────────────────────────────


def test_structured_file_handler_never_rotates(tmp_path):
    # The visualizer broker tails the file by byte offset, so a rollover would silently break it.
    handler = StructuredFileHandler(str(tmp_path / "run.jsonl"))
    try:
        assert not isinstance(handler, logging.handlers.RotatingFileHandler)
    finally:
        handler.close()


def test_structured_file_handler_opens_the_file_once_and_keeps_the_stream(tmp_path, monkeypatch):
    opened = []
    real_open = logging.FileHandler._open

    def counting_open(self):
        opened.append(1)
        return real_open(self)

    monkeypatch.setattr(logging.FileHandler, "_open", counting_open)
    log_file = tmp_path / "run.jsonl"
    handler = StructuredFileHandler(str(log_file))
    try:
        assert opened == [] and handler.stream is None  # delay=True: nothing opened until the first event
        handler.emit(_make_record(event_type="one"))
        stream = handler.stream
        handler.emit(_make_record(event_type="two"))
        handler.emit(_make_record(event_type="three"))
        assert handler.stream is stream and stream is not None
        assert opened == [1]
    finally:
        handler.close()

    assert [json.loads(line)["event_type"] for line in log_file.read_text(encoding="utf-8").splitlines()] == [
        "one", "two", "three",
    ]


def test_structured_file_handler_reports_errors_instead_of_raising(tmp_path, monkeypatch):
    handler = StructuredFileHandler(str(tmp_path / "run.jsonl"))
    reported = []
    monkeypatch.setattr(handler, "handleError", reported.append)
    monkeypatch.setattr(handlers, "_build_envelope", lambda record: (_ for _ in ()).throw(ValueError("bad record")))
    try:
        handler.emit(_make_record())
    finally:
        handler.close()

    assert len(reported) == 1


def test_structured_file_handler_writes_one_json_line_per_record(tmp_path):
    log_file = tmp_path / "nested" / "dir" / "run.jsonl"
    handler = StructuredFileHandler(str(log_file))
    try:
        assert log_file.parent.is_dir()
        handler.emit(_make_record(event_type="evt1", agent="a", run_id="r"))
        handler.emit(_make_record(event_type="evt2", agent="a", run_id="r"))
        handler.flush()
    finally:
        handler.close()

    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    parsed = [json.loads(line) for line in lines]
    assert [entry["event_type"] for entry in parsed] == ["evt1", "evt2"]
    assert parsed[0]["schema_version"] == "1.1"
    assert parsed[0]["agent"] == "a"
    assert parsed[0]["run_id"] == "r"


# ── CentralLogHandler ────────────────────────────────────────────────────────


def test_central_log_handler_is_noop_without_url(monkeypatch):
    monkeypatch.delenv("CENTRAL_LOG_URL", raising=False)
    handler = CentralLogHandler()

    assert handler._url is None
    handler.emit(_make_record(event_type="evt"))
    assert handler._buffer == []
    handler._flush()
    assert handler._buffer == []


def test_central_log_handler_treats_blank_url_as_unset(monkeypatch):
    monkeypatch.setenv("CENTRAL_LOG_URL", "   ")
    assert CentralLogHandler()._url is None


@pytest.mark.parametrize("blank", ["", "   "])
def test_central_log_handler_blank_batch_settings_fall_back_to_defaults(monkeypatch, blank):
    monkeypatch.delenv("CENTRAL_LOG_URL", raising=False)
    monkeypatch.setenv("CENTRAL_LOG_BATCH_SIZE", blank)
    monkeypatch.setenv("CENTRAL_LOG_FLUSH_INTERVAL_S", blank)

    handler = CentralLogHandler()

    assert handler._batch_size == 50
    assert handler._flush_interval == 5.0


def test_central_log_handler_reads_batch_settings(monkeypatch):
    monkeypatch.delenv("CENTRAL_LOG_URL", raising=False)
    monkeypatch.setenv("CENTRAL_LOG_BATCH_SIZE", "7")
    monkeypatch.setenv("CENTRAL_LOG_FLUSH_INTERVAL_S", "2.5")

    handler = CentralLogHandler()
    assert handler._batch_size == 7
    assert handler._flush_interval == 2.5


class _FakeThread:
    started = []

    def __init__(self, target=None, daemon=None):
        self.target = target
        self.daemon = daemon

    def start(self):
        _FakeThread.started.append(self)


@pytest.fixture
def central_posts(monkeypatch):
    """A CentralLogHandler factory whose HTTP posts are captured instead of sent."""
    import urllib.request

    posts = []

    def fake_urlopen(request, timeout=None):
        posts.append((request.full_url, request.get_method(), json.loads(request.data), timeout))

    _FakeThread.started = []
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(handlers.threading, "Thread", _FakeThread)
    monkeypatch.setenv("CENTRAL_LOG_URL", "http://central.test/ingest")

    def make(batch_size="3", interval="5"):
        monkeypatch.setenv("CENTRAL_LOG_BATCH_SIZE", batch_size)
        monkeypatch.setenv("CENTRAL_LOG_FLUSH_INTERVAL_S", interval)
        return CentralLogHandler()

    make.posts = posts
    return make


def test_central_log_handler_posts_a_batch_once_the_batch_size_is_reached(central_posts):
    handler = central_posts(batch_size="3")
    assert [t.daemon for t in _FakeThread.started] == [True]  # background flush loop

    handler.emit(_make_record(event_type="one"))
    handler.emit(_make_record(event_type="two"))
    assert central_posts.posts == []

    handler.emit(_make_record(event_type="three"))
    # A full batch only wakes the background sender; emit() itself never posts.
    assert central_posts.posts == []
    assert handler._wake.is_set()

    handler._flush()

    [(url, method, body, timeout)] = central_posts.posts
    assert (url, method, timeout) == ("http://central.test/ingest", "POST", 5)
    assert [r["event_type"] for r in body["records"]] == ["one", "two", "three"]
    assert handler._buffer == []


def test_central_log_handler_emit_never_posts_on_the_logging_thread(central_posts):
    # emit() runs on the QueueListener thread that also drains the queue at exit:
    # a slow central server must not block it once per record.
    handler = central_posts(batch_size="2", interval="0")

    for i in range(10):
        handler.emit(_make_record(event_type=f"e{i}"))

    assert central_posts.posts == []
    assert len(handler._buffer) == 10


def test_central_log_handler_flush_sends_whatever_is_buffered(central_posts):
    handler = central_posts(batch_size="100")
    handler.emit(_make_record(event_type="tail"))
    assert central_posts.posts == []

    handler.flush()

    assert [[r["event_type"] for r in post[2]["records"]] for post in central_posts.posts] == [["tail"]]
    handler.flush()  # nothing left: no empty post
    assert len(central_posts.posts) == 1


def test_central_log_handler_never_raises_when_the_server_is_down(central_posts, monkeypatch):
    import urllib.request

    def refuse(request, timeout=None):
        raise OSError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    handler = central_posts(batch_size="1")
    handler.emit(_make_record(event_type="lost"))

    handler.flush()  # must not raise

    assert handler._buffer == []


def test_central_log_handler_reports_unserialisable_records(central_posts, monkeypatch):
    handler = central_posts()
    reported = []
    monkeypatch.setattr(handler, "handleError", reported.append)
    monkeypatch.setattr(handlers, "_build_envelope", lambda record: (_ for _ in ()).throw(ValueError("bad")))

    handler.emit(_make_record())

    assert len(reported) == 1


def test_central_log_handler_flush_loop_flushes_every_interval(central_posts, monkeypatch):
    handler = central_posts(batch_size="100", interval="2.5")
    handler.emit(_make_record(event_type="queued"))
    waits = []

    def fake_wait(timeout):
        waits.append(timeout)
        if len(waits) == 2:
            raise KeyboardInterrupt  # end the otherwise endless loop
        return False

    monkeypatch.setattr(handler._wake, "wait", fake_wait)

    with pytest.raises(KeyboardInterrupt):
        handler._flush_loop()

    assert waits == [2.5, 2.5]
    assert len(central_posts.posts) == 1
