"""Sentry error monitoring and end-to-end correlation.

Two processes report into the same Sentry project and are told apart by the
`service` tag (`api` vs `worker`). They are initialised separately because the
Taskiq worker never imports `app.main` — a single init in the FastAPI entry
point would miss every handler exception, which is where the failures actually
live.

The link between the two halves is `correlation_id`. The frontend generates it,
sends it as `X-Correlation-ID`, the API persists it on the job document, and the
worker reads it back off that document when it picks the job up. Taskiq carries
no trace context across the Redis hop, so the job doc *is* the propagation
channel — see `bind_job_context`.
"""

from __future__ import annotations

import contextvars
import functools
import logging
import re
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.config import get_settings

if TYPE_CHECKING:
    from app.models.job import JobDocument

logger = logging.getLogger(__name__)
settings = get_settings()

CORRELATION_HEADER = "X-Correlation-ID"

# Bound per request (API) and per job (worker) so log records and Sentry events
# can pick the ID up without every call site threading it through.
correlation_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "correlation_id", default="-"
)

# Bound alongside the correlation ID, worker side only. Lets
# `update_job_status` (the single terminal-write choke point, #784) read
# job_type/provider_id/project_id and the queue-wait/processing clocks for
# free instead of paying a Firestore read per terminal write.
job_context_var: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "job_context", default=None
)

_initialized = False


# ---------------------------------------------------------------------------
# Scrubbing
# ---------------------------------------------------------------------------

# Sentry captures stack-frame locals by default. Handler frames hold provider
# API keys (`process_video_job` takes `api_key` as a task argument) and user
# story text, and 8 of 15 project types are NSFW — none of that should leave
# the box. Matched as a case-insensitive substring against the variable name.
_CREDENTIAL_KEYS = (
    "api_key",
    "apikey",
    "secret",
    "token",
    "password",
    "authorization",
    "credential",
    "service_account",
    # SP-1: a Mithril session ID is the signed-in person's live credential (`X-Mithril-Session-Id`).
    "session_id",
)

# User-generated content. Dropped by default; set SENTRY_SCRUB_CONTENT=false to
# keep it when debugging a prompt-shaped failure on a non-production deploy.
_CONTENT_KEYS = (
    "prompt",
    "story_text",
    "chunk_text",
    "narrative",
    "transcript",
    "caption",
    "adapted_scene",
)

_SCRUBBED = "[scrubbed]"


def _should_scrub(name: str, scrub_content: bool) -> bool:
    lowered = name.lower()
    if any(key in lowered for key in _CREDENTIAL_KEYS):
        return True
    return scrub_content and any(key in lowered for key in _CONTENT_KEYS)


def _scrub_mapping(data: dict[str, Any], scrub_content: bool) -> dict[str, Any]:
    return {
        key: _SCRUBBED if _should_scrub(str(key), scrub_content) else value
        for key, value in data.items()
    }


def _scrub_headers(headers: dict[str, Any]) -> dict[str, Any]:
    """Request headers without credentials. Sentry's own filter (with `send_default_pii=False`) drops only a fixed list
    (Authorization, Cookie, X-Api-Key, ...), so `X-Internal-Secret` and SP-1's `X-Mithril-Session-Id` would be sent as
    they arrived. A header name is matched as a variable name is (`-` read as `_`)."""
    return {
        key: _SCRUBBED if _should_scrub(str(key).replace("-", "_"), False) else value
        for key, value in headers.items()
    }


# A credential value is searched for everywhere in an event (below). Shorter values are not: matching them would scrub
# ordinary text, and no credential this server takes is that short. A copy the SDK cut short is found by its first
# `_CREDENTIAL_SHORTEST` characters.
_CREDENTIAL_SHORTEST = 8
# The SDK serializes an event before `before_send`, and bytes arrive as their repr: an ASGI header is `b'name'`.
_BYTES_REPR = re.compile(r"^b(['\"])(.*)\1$", re.DOTALL)
_HEADER_NAME = re.compile(r"[A-Za-z0-9_-]+")
_CUT = "..."  # what the SDK appends to a string it cut (`sentry_sdk.utils.strip_string`)


def _plain(text: str) -> str:
    match = _BYTES_REPR.match(text)
    return match.group(2) if match else text


def _is_credential_name(name: Any) -> bool:
    return isinstance(name, str) and _should_scrub(_plain(name).replace("-", "_"), False)


def _is_credential_header(name: Any) -> bool:
    """The name of an ASGI header pair ``[name, value]``: one token, no spaces (so two lines of source context are never
    read as a pair)."""
    return isinstance(name, str) and _HEADER_NAME.fullmatch(_plain(name)) is not None and _is_credential_name(name)


def _credential_values(node: Any, found: set[str]) -> None:
    """Every value the event holds under a credential name: a mapping key (a header, a frame local, at any depth) or an
    ASGI header pair ``[name, value]`` (the `scope` local of every Starlette and FastAPI frame)."""
    if isinstance(node, dict):
        for key, value in node.items():
            if _is_credential_name(key) and isinstance(value, str):
                found.add(_plain(value))
            _credential_values(value, found)
    elif isinstance(node, list | tuple):
        if len(node) == 2 and _is_credential_header(node[0]) and isinstance(node[1], str):
            found.add(_plain(node[1]))
        for item in node:
            _credential_values(item, found)


def _without_values(text: str, values: list[str]) -> str:
    """``text`` with every copy of each value scrubbed. A copy the SDK cut short is scrubbed too: it begins with the
    value's first characters and ends the text, bare or followed by the SDK's ``...``. A shorter run elsewhere is
    ordinary text that happens to share the value's first characters, and stays."""
    for value in values:
        head = value[:_CREDENTIAL_SHORTEST]
        start = text.find(head)
        while start != -1:
            end = start + len(head)
            while end < len(text) and end - start < len(value) and text[end] == value[end - start]:
                end += 1
            if end - start < len(value) and text[end:] not in ("", _CUT):
                start = text.find(head, end)
                continue
            text = text[:start] + _SCRUBBED + text[end:]
            start = text.find(head, start + len(_SCRUBBED))
    return text


def _scrub_deep(node: Any, values: list[str]) -> Any:
    """``node`` with credentials gone at every depth: values under a credential name, ASGI credential header pairs, and
    every copy of a known credential value in any string (a key included)."""
    if isinstance(node, dict):
        return {
            (_without_values(key, values) if isinstance(key, str) else key):
                _SCRUBBED if _is_credential_name(key) else _scrub_deep(value, values)
            for key, value in node.items()
        }
    if isinstance(node, list | tuple):
        if len(node) == 2 and _is_credential_header(node[0]):
            items = [_scrub_deep(node[0], values), _SCRUBBED]
        else:
            items = [_scrub_deep(item, values) for item in node]
        return items if isinstance(node, list) else tuple(items)
    if isinstance(node, str):
        return _without_values(node, values)
    return node


def _before_send(event: dict[str, Any], hint: dict[str, Any]) -> dict[str, Any]:
    """Strip credentials and user content from frame locals, request headers and request data; then strip every copy of
    a credential from the whole event.

    The SDK sends the locals of every frame, the framework's included (review SP-1 H1): Starlette's and FastAPI's
    `scope`, `request` and `conn` hold the request's raw headers, `X-Internal-Secret` and `X-Mithril-Session-Id` among
    them, under names no credential word matches. So the values themselves are taken (the server's internal secret,
    and every value the event holds under a credential name) and removed wherever they appear."""
    scrub_content = settings.sentry_scrub_content
    found: set[str] = set()
    if settings.internal_service_secret:
        found.add(settings.internal_service_secret)
    _credential_values(event, found)
    values = sorted((v for v in found if len(v) >= _CREDENTIAL_SHORTEST and v != _SCRUBBED), key=len, reverse=True)

    for exception in (event.get("exception") or {}).get("values") or []:
        for frame in (exception.get("stacktrace") or {}).get("frames") or []:
            if isinstance(frame.get("vars"), dict):
                frame["vars"] = _scrub_mapping(frame["vars"], scrub_content)

    request = event.get("request")
    if isinstance(request, dict) and isinstance(request.get("headers"), dict):
        request["headers"] = _scrub_headers(request["headers"])
    if isinstance(request, dict) and isinstance(request.get("data"), dict):
        request["data"] = _scrub_mapping(request["data"], scrub_content)

    if isinstance(event.get("extra"), dict):
        event["extra"] = _scrub_mapping(event["extra"], scrub_content)

    return _scrub_deep(event, values)


# ---------------------------------------------------------------------------
# Init
# ---------------------------------------------------------------------------


def init_sentry(service: str) -> None:
    """Initialise Sentry for one process. No-op when SENTRY_DSN is unset.

    Args:
        service: "api" or "worker" — becomes the `service` tag.
    """
    global _initialized

    if _initialized:
        return

    if not settings.sentry_dsn:
        logger.info("SENTRY_DSN not set — error monitoring disabled (%s)", service)
        return

    try:
        import sentry_sdk
    except ImportError:
        logger.warning("sentry-sdk not installed — error monitoring disabled")
        return

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.sentry_environment,
        release=settings.sentry_release or None,
        traces_sample_rate=settings.sentry_traces_sample_rate,
        send_default_pii=False,
        max_request_body_size="never",
        before_send=_before_send,
        # The SDK runs `before_send` on error events only. A transaction (when tracing is on) carries the request's
        # headers too, so it goes through the same scrubber (review SP-1-rereview-1-M1).
        before_send_transaction=_before_send,
    )
    sentry_sdk.set_tag("service", service)

    _initialized = True
    logger.info("Sentry initialised (service=%s, env=%s)", service, settings.sentry_environment)


def _set_tag(key: str, value: Any) -> None:
    """Tag the current Sentry scope, tolerating Sentry being absent."""
    if not _initialized:
        return
    import sentry_sdk

    sentry_sdk.set_tag(key, value)


# ---------------------------------------------------------------------------
# Correlation binding
# ---------------------------------------------------------------------------


def bind_correlation_id(correlation_id: str | None) -> str:
    """Bind an ID to the current context and to Sentry. Returns what was bound."""
    resolved = correlation_id or "-"
    correlation_id_var.set(resolved)
    _set_tag("correlation_id", resolved)
    return resolved


def isolate_job_scope(fn: "Callable[..., Any]") -> "Callable[..., Any]":
    """Give each Taskiq task its own Sentry isolation scope.

    `sentry_sdk.set_tag` writes to the isolation scope, and asyncio Tasks
    inherit a *reference* to their parent's scope rather than a copy. The
    worker runs many jobs concurrently (taskiq defaults to 100 async tasks),
    so without this every concurrent job writes its tags into one shared
    scope: job B's `bind_job_context` overwrites job A's, and a failure in A
    is then reported under B's correlation_id. Silently wrong attribution.

    Applied under `@broker.task` so the scope is established before the
    handler runs. `functools.wraps` keeps `__module__`/`__name__` intact,
    which is what taskiq derives the registered task name from — without it
    the queue name would change and in-flight tasks would fail to resolve.
    """

    @functools.wraps(fn)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        # Reset first so a task that fails before bind_job_context cannot
        # report under whatever ID happened to be in the parent context.
        correlation_id_var.set("-")
        job_context_var.set(None)

        if not _initialized:
            return await fn(*args, **kwargs)

        import sentry_sdk

        isolation_scope = getattr(sentry_sdk, "isolation_scope", None)
        if isolation_scope is None:  # SDK older than 2.0
            return await fn(*args, **kwargs)

        with isolation_scope():
            return await fn(*args, **kwargs)

    return wrapper


def current_correlation_id() -> str | None:
    """The ID bound to this request, or None outside one.

    Lets job creation stamp the submitting request's ID onto the job document
    without every route having to declare an `X-Correlation-ID` header
    parameter — the middleware already bound it for the whole request.
    """
    value = correlation_id_var.get()
    return value if value and value != "-" else None


def bind_job_context(job: "JobDocument") -> None:
    """Bind a job's identity to the current context, worker side.

    Call this immediately after the handler loads the job document. Every
    exception raised from that point on carries the same `correlation_id` the
    submitting HTTP request did, which is the only thing joining a worker
    stack trace back to the request that caused it.

    Also stashes job_type/provider_id/project_id plus queue-wait and a
    monotonic processing-start clock into `job_context_var` (#784), so
    `update_job_status` can emit health metrics at the terminal write without
    an extra Firestore read.
    """
    bind_correlation_id(getattr(job, "correlation_id", None))
    _set_tag("job_id", getattr(job, "id", None))
    _set_tag("job_type", getattr(job, "type", None))
    _set_tag("project_id", getattr(job, "project_id", None))

    provider_id = getattr(job, "provider_id", None)
    if provider_id:
        _set_tag("provider", provider_id)

    job_type = getattr(job, "type", None)
    created_at = getattr(job, "created_at", None)
    queue_wait_seconds: float | None = None
    if isinstance(created_at, datetime):
        created_at_utc = created_at if created_at.tzinfo else created_at.replace(tzinfo=timezone.utc)
        queue_wait_seconds = max(0.0, (datetime.now(timezone.utc) - created_at_utc).total_seconds())

    job_context_var.set(
        {
            "job_id": getattr(job, "id", None),
            "job_type": job_type.value if hasattr(job_type, "value") else job_type,
            "provider_id": provider_id,
            "project_id": getattr(job, "project_id", None),
            "queue_wait_seconds": queue_wait_seconds,
            "processing_start_monotonic": time.monotonic(),
        }
    )


def current_job_context() -> dict[str, Any] | None:
    """The job metadata bound by `bind_job_context`, or None outside a job.

    Read by `update_job_status` at the terminal branch to emit health
    metrics without a Firestore read (#784).
    """
    return job_context_var.get()


def capture_health_alert(message: str, level: str, tags: dict[str, Any]) -> None:
    """Emit a threshold-breach event to Sentry, tagged for existing alert rules to
    route (health monitoring phase 3, #786). Always logged too, so a breach is
    visible in worker/API logs even when SENTRY_DSN is unset locally.
    """
    log_fn = logger.error if level == "error" else logger.warning
    log_fn("[health-alert] %s | tags=%s", message, tags)

    if not _initialized:
        return

    import sentry_sdk

    with sentry_sdk.push_scope() as scope:
        for key, value in tags.items():
            scope.set_tag(key, value)
        sentry_sdk.capture_message(message, level=level)


# ---------------------------------------------------------------------------
# Smoke test
# ---------------------------------------------------------------------------


def maybe_raise_smoke_test(context: str = "") -> None:
    """Force a failure to verify the Sentry wiring end to end. Normally a no-op.

    The two error paths report differently, so both need proving:

    * `handled`   — raises VideoJobError, which handlers catch and route to
                    `_handle_error`. That logs at ERROR, so Sentry records a
                    *message* event carrying the tags but no stack trace. This
                    is the common real-world failure class.
    * `unhandled` — raises RuntimeError, which falls through to the generic
                    `except Exception` and `logger.exception`, producing a full
                    stack-trace event.

    Driven by SENTRY_SMOKE_TEST so no code has to be edited and reverted around
    a test. Refuses to fire when SENTRY_ENVIRONMENT is production — left on by
    accident there it would fail every job it guards.
    """
    mode = (settings.sentry_smoke_test or "").strip().lower()
    if not mode:
        return

    if settings.sentry_environment.strip().lower() == "production":
        logger.warning(
            "SENTRY_SMOKE_TEST=%s ignored: refusing to force failures in production", mode
        )
        return

    label = f"Sentry smoke test ({mode})" + (f" at {context}" if context else "")

    if mode == "handled":
        from app.core.errors import VideoJobError

        raise VideoJobError.provider_error(label)

    if mode == "unhandled":
        raise RuntimeError(label)

    logger.warning(
        "Unknown SENTRY_SMOKE_TEST value %r — expected 'handled' or 'unhandled'", mode
    )


# ---------------------------------------------------------------------------
# Request middleware + log plumbing
# ---------------------------------------------------------------------------


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    """Read (or mint) the correlation ID and echo it back on the response."""

    async def dispatch(self, request: Request, call_next) -> Response:
        incoming = request.headers.get(CORRELATION_HEADER)
        if not incoming:
            import uuid

            incoming = str(uuid.uuid4())

        resolved = bind_correlation_id(incoming)
        response = await call_next(request)
        response.headers[CORRELATION_HEADER] = resolved
        return response


def install_correlation_log_factory() -> None:
    """Stamp `correlation_id` onto every LogRecord.

    Done through the record factory rather than a handler filter because the
    Taskiq worker CLI configures its own logging after import — a filter
    attached to handlers we happen to see at import time would be dropped, and
    any formatter referencing `%(correlation_id)s` would then raise. The
    factory applies regardless of who owns the handlers.
    """
    existing = logging.getLogRecordFactory()

    if getattr(existing, "_correlation_wrapped", False):
        return

    def factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
        record = existing(*args, **kwargs)
        record.correlation_id = correlation_id_var.get()
        return record

    factory._correlation_wrapped = True  # type: ignore[attr-defined]
    logging.setLogRecordFactory(factory)
