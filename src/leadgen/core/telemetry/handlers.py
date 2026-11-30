"""
Custom logging handlers for the pipeline logging system.

Two handlers are registered by setup_logging():

1. StructuredFileHandler  — writes JSON Lines to one file per run (never rotated, indefinite retention).
2. CentralLogHandler      — HTTP-POSTs batches to a Loki/Elastic endpoint (env-driven).

Both serialise the record using _build_envelope() which enforces the canonical event
envelope and applies API-key redaction before emission.
"""

import json
import logging
import os
import threading
import uuid
from datetime import datetime, timezone
from itertools import count
from typing import Optional

from leadgen.core.telemetry.redact import redact, scrub_secrets

SCHEMA_VERSION = "1.1"
_event_sequence = count(1)
_event_sequence_lock = threading.Lock()


def _scrub_strings(value):
    """Mask credential query parameters in every string inside *value* (dicts and lists included)."""
    if isinstance(value, dict):
        return {k: _scrub_strings(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub_strings(item) for item in value]
    return scrub_secrets(value)


def _build_envelope(record: logging.LogRecord) -> dict:
    """
    Convert a LogRecord into the canonical event envelope dict.

    The LogRecord must carry extra fields set by StructuredLoggerAdapter:
      - agent       : str
      - run_id      : str
      - event_type  : str
      - data        : dict  (event-specific payload, redacted and scrubbed of URL secrets)
      - component   : str   (defaults to record.name)
      - correlation_id : str | None
    """
    cached = getattr(record, "_structured_envelope", None)
    if cached is not None:
        return cached

    raw_data = getattr(record, "data", {}) or {}
    event_type = getattr(record, "event_type", "log")
    agent = getattr(record, "agent", "unknown")
    run_id = getattr(record, "run_id", "unknown")
    component = getattr(record, "component", record.name)
    correlation_id = getattr(record, "correlation_id", None)

    with _event_sequence_lock:
        sequence = next(_event_sequence)

    envelope = {
        "schema_version": SCHEMA_VERSION,
        "event_id": str(uuid.uuid4()),
        "sequence": sequence,
        "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
        "level": record.levelname,
        "run_id": run_id,
        "agent": agent,
        "component": component,
        "event_type": event_type,
        "correlation_id": correlation_id,
        "parent_run_id": getattr(record, "parent_run_id", None),
        "execution_id": getattr(record, "execution_id", None),
        "parent_execution_id": getattr(record, "parent_execution_id", None),
        "company": getattr(record, "company", None),
        "branch": getattr(record, "branch", None),
        "data": _scrub_strings(redact(raw_data)),
    }
    record._structured_envelope = envelope
    return envelope


# ─────────────────────────────────────────────────────────────────────────────
# 1. JSONL file handler
# ─────────────────────────────────────────────────────────────────────────────

class StructuredFileHandler(logging.FileHandler):
    """
    Writes one JSON-encoded envelope per line to the run's log file.

    The file is never rotated: the visualizer broker tails it by byte offset, so a
    rollover would silently break the live view. Every run gets its own file.
    The file is opened on the first event and the stream is kept open afterwards.
    """

    def __init__(self, log_file: str):
        os.makedirs(os.path.dirname(os.path.abspath(log_file)), exist_ok=True)
        super().__init__(filename=log_file, encoding="utf-8", delay=True)

    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(_build_envelope(record), default=str, ensure_ascii=False)


# ─────────────────────────────────────────────────────────────────────────────
# 2. Central log server handler (Loki / Elastic / any HTTP endpoint)
# ─────────────────────────────────────────────────────────────────────────────

class CentralLogHandler(logging.Handler):
    """
    Batches log records and HTTP-POSTs them to CENTRAL_LOG_URL.

    Silently no-ops if CENTRAL_LOG_URL is not set in the environment.
    Batching is controlled by CENTRAL_LOG_BATCH_SIZE (default 50) and
    CENTRAL_LOG_FLUSH_INTERVAL_S (default 5 s).
    Uses a background daemon thread for the flush so the agent is never blocked:
    emit() only buffers (and wakes that thread once a batch is full), so a slow
    or unreachable server cannot stall the logging thread or the exit drain.
    """

    def __init__(self):
        super().__init__()
        self._url: Optional[str] = os.getenv("CENTRAL_LOG_URL", "").strip() or None
        self._batch_size: int = int(os.getenv("CENTRAL_LOG_BATCH_SIZE", "").strip() or "50")
        self._flush_interval: float = float(os.getenv("CENTRAL_LOG_FLUSH_INTERVAL_S", "").strip() or "5")
        self._buffer: list = []
        self._lock = threading.Lock()
        self._wake = threading.Event()

        if self._url:
            t = threading.Thread(target=self._flush_loop, daemon=True)
            t.start()

    def emit(self, record: logging.LogRecord) -> None:
        if not self._url:
            return
        try:
            envelope = _build_envelope(record)
            with self._lock:
                self._buffer.append(envelope)
                batch_full = len(self._buffer) >= self._batch_size
            if batch_full:
                self._wake.set()
        except Exception:
            self.handleError(record)

    def flush(self) -> None:
        """Send whatever is still buffered (also called when logging shuts down)."""
        self._flush()

    def _flush_loop(self) -> None:
        while True:
            self._wake.wait(self._flush_interval)
            self._wake.clear()
            self._flush()

    def _flush(self) -> None:
        if not self._url:
            return
        with self._lock:
            if not self._buffer:
                return
            batch = self._buffer[:]
            self._buffer.clear()

        try:
            import urllib.request
            import urllib.error
            payload = json.dumps({"records": batch}, default=str).encode("utf-8")
            req = urllib.request.Request(
                self._url,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=5)
        except Exception:
            pass  # Central log server is best-effort; never crash the agent
