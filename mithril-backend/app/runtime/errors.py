"""One classifier for provider and infrastructure errors (audit P0.2; PERF-05/06/08, STY-14).

Broad ``except`` blocks decided behaviour before: a Seedance submit error was read as audio
moderation, an empty Gemini reply was retried identically, and a 504 or a dropped connection
failed the frame for the PD to redraw. Classes:

- ``transient``: worth retrying later (5xx, timeouts, disconnects, DNS, empty model replies);
- ``rate_limited``: retry after a pause (429, "resource exhausted");
- ``permanent``: retrying will not help (401/403, quota, model not found, bad request);
- ``policy``: the provider refused the content (moderation) — never retried as is.

Pure logic: the classes come from the exception's type, its status code and its text. A stamped
scene-state failure is ``permanent`` by its type alone, before any text is read (SA-P4 P4-C-0).
"""

from __future__ import annotations

import asyncio
import re

TRANSIENT, RATE_LIMITED, PERMANENT, POLICY = "transient", "rate_limited", "permanent", "policy"

# SA-P4 P4-C-0: the job error code for a stamped scene-state failure (``StampedGraphError``: no
# v2 reader registered, an unreadable or tampered stamp, a scene the engine did not walk). Defined
# here, once.
STATE_UNAVAILABLE = "state_unavailable"

# ``StampedGraphError`` by its module and name: the exception type, matched on the whole class
# hierarchy (a subclass too). Never its text, which may name ROOM_UNAVAILABLE. Not imported, so
# this module stays free of the scene-graph engine.
_STAMPED_GRAPH_ERROR = ("app.core.rc3_scene_graph", "StampedGraphError")

_TRANSIENT_TEXT = (
    "timeout", "timed out", "temporarily", "unavailable", "connection reset", "connection aborted",
    "connection refused", "server disconnected", "remote end closed", "remoteprotocolerror",
    "connecterror", "readerror", "name or service not known", "temporary failure in name resolution",
    "empty response", "bad gateway", "gateway timeout", "service unavailable", "internal error",
    "endpoint url", "could not connect", "eof occurred", "broken pipe",
)
_RATE_TEXT = ("rate limit", "too many requests", "resource_exhausted", "resource exhausted", "quota exceeded per")
_PERMANENT_TEXT = (
    "invalid_api_key", "api key not valid", "permission denied", "unauthorized", "forbidden",
    "quota_exceeded", "billing", "not found", "invalid argument", "invalid_request",
)
# "copyright": Seedance's audio filter ("the output audio may be related to copyright restrictions").
_POLICY_TEXT = ("moderation", "safety", "content policy", "blocked by", "sensitive", "prohibited", "copyright")
_STATUS = re.compile(r"\b(?:error|status|http)[ :=]*([1-5]\d\d)\b", re.IGNORECASE)


def status_code(exc: BaseException) -> int | None:
    for attr in ("status_code", "status", "code"):
        value = getattr(exc, attr, None)
        if isinstance(value, int) and 100 <= value <= 599:
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    if isinstance(value, int):
        return value
    match = _STATUS.search(str(exc))
    return int(match.group(1)) if match else None


def _is_stamped_graph_error(exc: BaseException) -> bool:
    return any((c.__module__, c.__qualname__) == _STAMPED_GRAPH_ERROR for c in type(exc).__mro__)


def classify(exc: BaseException) -> str:
    """The class of ``exc``; ``permanent`` when nothing says it is worth retrying. A stamped
    scene-state failure is ``permanent`` by its type, before any other check (SA-P4 P4-C-0)."""
    if _is_stamped_graph_error(exc):
        return PERMANENT
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError, ConnectionError)):
        return TRANSIENT
    text = f"{type(exc).__name__}: {exc}".lower()
    code = status_code(exc)
    if any(word in text for word in _POLICY_TEXT):
        return POLICY
    if code == 429 or any(word in text for word in _RATE_TEXT):
        return RATE_LIMITED
    if code in (401, 403) or any(word in text for word in _PERMANENT_TEXT):
        return PERMANENT
    if code is not None and code >= 500:
        return TRANSIENT
    if any(word in text for word in _TRANSIENT_TEXT):
        return TRANSIENT
    return PERMANENT


def retryable(exc: BaseException) -> bool:
    return classify(exc) in (TRANSIENT, RATE_LIMITED)
