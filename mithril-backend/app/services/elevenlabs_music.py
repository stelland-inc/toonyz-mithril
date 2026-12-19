"""ElevenLabs Music client (#1044 D4): one instrumental track as mp3 bytes.

Shares the ``elevenlabs`` rate-limit slot with TTS and STT so the account-wide concurrency cap
holds. One retry on a 5xx, a timeout or a transport error; a 4xx is the caller's mistake and
is not retried.
"""

import logging

import httpx

from app.core.rate_limiter import distributed_rate_limit
from app.core.rc3_music import OUTPUT_FORMAT, compose_body

logger = logging.getLogger(__name__)

ELEVENLABS_MUSIC_URL = "https://api.elevenlabs.io/v1/music"
MUSIC_TIMEOUT_SECONDS = 120.0
MAX_ATTEMPTS = 2


async def compose(prompt: str, length_sec: float, api_key: str, composition_plan: dict | None = None) -> bytes:
    """Compose a ``length_sec`` instrumental track from ``prompt``, or from its parts in ``composition_plan``.

    Raises:
        RuntimeError: on a non-2xx response, or when both attempts time out or fail to connect.
    """
    body = compose_body(prompt, length_sec, composition_plan)
    last = "no attempt"
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            async with distributed_rate_limit("elevenlabs"):
                async with httpx.AsyncClient(timeout=MUSIC_TIMEOUT_SECONDS) as client:
                    response = await client.post(
                        ELEVENLABS_MUSIC_URL,
                        params={"output_format": OUTPUT_FORMAT},
                        headers={"xi-api-key": api_key, "Content-Type": "application/json"},
                        json=body,
                    )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last = f"{type(exc).__name__}: {exc}"
            logger.warning(f"ElevenLabs Music attempt {attempt} failed: {last}")
            continue
        if response.status_code < 400:
            return response.content
        last = f"ElevenLabs Music error {response.status_code}: {response.text[:500]}"
        if response.status_code < 500:
            raise RuntimeError(last)
        logger.warning(f"ElevenLabs Music attempt {attempt}: {last}")
    raise RuntimeError(last)
