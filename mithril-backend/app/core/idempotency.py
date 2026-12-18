"""Server-side replay guard for paid submits (UI/UX handoff §4.2, P0-2).

The browser confirms every paid request once and sends one ``Idempotency-Key`` with it (the
Next proxies pass the header on). The first request with a key claims it with an atomic
``create()``; a second request with the same key, on the same path, is refused with 409
``duplicate_request`` before any route code runs, so a replayed or doubly forwarded request
never makes a second paid job.

A request without the header is passed through unchanged (older pages, scripts, tests). The
claim lives in ``idempotency_keys/{sha256(path|key)}`` with an ``expireAt`` a day ahead, for a
Firestore TTL policy to clean up. If the claim itself cannot be written (Firestore down), the
request goes on: this guard must never be the reason a paid job cannot start.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.firestore_contention import settle

logger = logging.getLogger(__name__)

IDEMPOTENCY_HEADER = "Idempotency-Key"
COLLECTION = "idempotency_keys"
TTL = timedelta(days=1)
MAX_KEY_LENGTH = 200

#: Backend paths that start paid work (see ``enforce_spend`` call sites and the Next proxies).
PAID_PATHS = re.compile(
    r"^/api/v1/("
    r"rc3-(script|direction|storyboard|video-request|clip|music|semantic-review)-jobs/submit"
    r"|rc3-frame-jobs/(submit|start)"
    r"|id-converter-jobs/submit(-batch|-glossary)?"
    r"|story-splitter-jobs/submit"
    r"|rc3-voice-bible/(design|reference)"
    r"|rc3-world/(state-sheets|abilities|background-views)"
    r"|rc3-bible/views/draw"
    r"|rc3-cut-jobs/submit"  # the export lays paid sound when it is on (rc3_sound.lay_sound)
    r"|prop-design-jobs/submit(-batch)?"
    r"|rc4-picture-pins/crops"  # a cut is a paid vision read; deciding is /crops/decision
    r"|audio-tts/preview"
    r"|series-video-guide/regenerate"
    r")$"
)

DUPLICATE_CODE = "duplicate_request"
DUPLICATE_MESSAGE = "This request was already received. It was not started a second time."


def is_paid_path(method: str, path: str) -> bool:
    return method.upper() in ("POST", "PUT") and bool(PAID_PATHS.match(path))


def claim_id(path: str, key: str) -> str:
    return hashlib.sha256(f"{path}|{key}".encode()).hexdigest()


Claimer = Callable[[str, dict[str, Any]], Awaitable[bool]]


async def firestore_claim(doc_id: str, data: dict[str, Any]) -> bool:
    """Create the claim doc. ``False`` when it already exists (``create()`` is atomic)."""
    return await settle(lambda: _claim_once(doc_id, data))


async def _claim_once(doc_id: str, data: dict[str, Any]) -> bool:
    from google.api_core.exceptions import AlreadyExists

    from app.services.firestore import get_db

    ref = get_db().collection(COLLECTION).document(doc_id)
    try:
        await ref.create(data)
        return True
    except AlreadyExists:
        pass
    # Handoff open item: a claim past its expireAt (not deleted yet by the sweep or a TTL policy) is no claim.
    from google.api_core.exceptions import FailedPrecondition, NotFound

    snapshot = await ref.get()
    expire_at = (snapshot.to_dict() or {}).get("expireAt") if snapshot.exists else None
    now = data.get("createdAt")
    if not (isinstance(expire_at, datetime) and isinstance(now, datetime) and expire_at <= now):
        return False
    try:
        await ref.update(data, option=get_db().write_option(last_update_time=snapshot.update_time))
        return True
    except (FailedPrecondition, NotFound):
        return False  # another request took it over (or the sweep deleted it) at the same moment


def duplicate_response() -> Response:
    body = {"detail": {"code": DUPLICATE_CODE, "message": DUPLICATE_MESSAGE}}
    return Response(
        content=json.dumps(body),
        status_code=409,
        media_type="application/json",
        headers={"X-Rc3-Refusal": DUPLICATE_CODE},
    )


class IdempotencyMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, claimer: Claimer | None = None) -> None:
        super().__init__(app)
        self._claim = claimer or firestore_claim

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        key = (request.headers.get(IDEMPOTENCY_HEADER) or "").strip()
        path = request.url.path
        if not key or len(key) > MAX_KEY_LENGTH or not is_paid_path(request.method, path):
            return await call_next(request)
        now = datetime.now(UTC)
        try:
            claimed = await self._claim(
                claim_id(path, key),
                {"path": path, "createdAt": now, "expireAt": now + TTL},
            )
        except Exception:  # noqa: BLE001 - the guard never blocks a submit by failing itself
            logger.warning("Idempotency claim failed for %s; passing the request on", path, exc_info=True)
            return await call_next(request)
        if not claimed:
            logger.info("Refused a repeated paid request on %s", path)
            return duplicate_response()
        return await call_next(request)
