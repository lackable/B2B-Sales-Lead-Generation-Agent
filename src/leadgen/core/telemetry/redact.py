"""
Redaction utilities.

``redact`` walks a dict recursively and replaces the *values* of any key whose
name matches the API-key / secret pattern with "***".

Pattern matches (case-insensitive):
  api_key  api-key  apikey  token  secret
``token`` does not match ``tokens``, so token *counts* (``total_tokens``) stay visible.

``scrub_secrets`` masks credential query parameters (``api_key=``, ``token=`` ...)
inside free text such as exception messages that quote a request URL.
"""

import re
from typing import Any

_SENSITIVE_KEY_RE = re.compile(r"api[_-]?key|apikey|token(?!s)|secret", re.IGNORECASE)

_SECRET_QUERY_RE = re.compile(r"((?:api[_-]?key|token|secret)=)[^&\s'\"]+", re.IGNORECASE)


def redact(data: Any) -> Any:
    """Return a deep copy of *data* with sensitive values replaced by '***' and URL secrets scrubbed from strings."""
    if isinstance(data, dict):
        return {k: ("***" if _SENSITIVE_KEY_RE.search(str(k)) else redact(v)) for k, v in data.items()}
    if isinstance(data, list):
        return [redact(item) for item in data]
    return scrub_secrets(data)


def scrub_secrets(text: Any) -> Any:
    """Mask the values of credential query parameters in *text*; non-strings pass through."""
    if not isinstance(text, str):
        return text
    return _SECRET_QUERY_RE.sub(r"\1***", text)
