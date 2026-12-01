"""ElevenLabs TTS synthesis — the single provider client for dialogue audio.

Extracted from `workers/handlers/audio_export_generation.py` so the export job
and the per-clip preview endpoint share one implementation, one model id, and
one rate-limit slot. The account-wide concurrency cap (Creator tier: 5) only
holds if every caller goes through `distributed_rate_limit` here.
"""

import logging
import re
from urllib.parse import quote

import httpx

from app.core.http_retry import send_with_retries
from app.core.rate_limiter import distributed_rate_limit

logger = logging.getLogger(__name__)

ELEVENLABS_TTS_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
ELEVENLABS_MODEL_ID = "eleven_multilingual_v2"
ELEVENLABS_V3_MODEL_ID = "eleven_v3"
TTS_TIMEOUT_SECONDS = 120.0
# P4b-L2 (Phase 0, P0-4c): the provider's voice IDs are letters and digits. Anything else is refused before any call,
# so a request's voice ID can never steer the server's key to another path (quoting alone keeps a `..` segment).
_VOICE_ID = re.compile(r"[A-Za-z0-9]{1,64}")


async def synthesize_dialogue(
    text: str,
    voice_id: str,
    api_key: str,
    model_id: str = ELEVENLABS_MODEL_ID,
    *,
    voice_settings: dict | None = None,
    seed: int | None = None,
    language_code: str | None = None,
    pronunciation_dictionary_locators: list[dict] | None = None,
) -> bytes:
    """Synthesize dialogue to MP3 bytes via ElevenLabs TTS.

    `model_id` defaults to `eleven_multilingual_v2`; the lip-sync stage passes
    `ELEVENLABS_V3_MODEL_ID` for the shipped line (#1009).

    Audio V2: `voice_settings` and `seed` are sent only when given, so every other caller's
    request is unchanged.

    Raises:
        ValueError: when ``voice_id`` is not 1 to 64 letters and digits (no call is made).
        RuntimeError: on any non-2xx response from ElevenLabs.
    """
    if not isinstance(voice_id, str) or not _VOICE_ID.fullmatch(voice_id):
        raise ValueError("The voice ID is malformed")
    body: dict = {"text": text, "model_id": model_id}
    if voice_settings:
        body["voice_settings"] = voice_settings
    if seed is not None:
        body["seed"] = seed
    # Audio V3: both only when given (multilingual_v2 takes no language_code; callers know).
    if language_code:
        body["language_code"] = language_code
    if pronunciation_dictionary_locators:
        body["pronunciation_dictionary_locators"] = pronunciation_dictionary_locators[:3]
    async with distributed_rate_limit("elevenlabs"):
        async with httpx.AsyncClient(timeout=TTS_TIMEOUT_SECONDS) as client:
            # Audio V0: a rate limit, server error or timeout is retried before it fails a line.
            response = await send_with_retries(
                lambda: client.post(
                    ELEVENLABS_TTS_URL.format(voice_id=quote(voice_id, safe="")),
                    headers={
                        "xi-api-key": api_key,
                        "Content-Type": "application/json",
                    },
                    json=body,
                ),
                "ElevenLabs TTS",
            )
    if response.status_code >= 400:
        raise RuntimeError(
            f"ElevenLabs TTS error {response.status_code}: "
            f"{response.text[:500]}"
        )
    return response.content
