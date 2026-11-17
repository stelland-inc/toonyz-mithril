"""Audio V0: retry a provider HTTP call on rate limits, server errors and timeouts."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

import httpx

logger = logging.getLogger(__name__)

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
ATTEMPTS = 3
RETRY_BASE_SEC = 1.0


async def send_with_retries(send: Callable[[], Awaitable[httpx.Response]], label: str) -> httpx.Response:
    """``send()`` up to ``ATTEMPTS`` times, waiting 1 s then 3 s between tries.

    A 429 or 5xx answer, a timeout or a transport error is retried; any other answer is returned
    at once (the caller decides what a 4xx means). The last answer, or the last error, is final.
    """
    for attempt in range(1, ATTEMPTS + 1):
        try:
            response = await send()
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            if attempt == ATTEMPTS:
                raise
            logger.warning("%s: %s, retrying (%d/%d)", label, type(exc).__name__, attempt, ATTEMPTS)
        else:
            if response.status_code not in RETRY_STATUSES or attempt == ATTEMPTS:
                return response
            logger.warning("%s: HTTP %s, retrying (%d/%d)", label, response.status_code, attempt, ATTEMPTS)
        await asyncio.sleep(RETRY_BASE_SEC * 3 ** (attempt - 1))
    raise AssertionError("unreachable")
