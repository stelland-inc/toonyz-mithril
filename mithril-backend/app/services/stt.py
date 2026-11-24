"""ElevenLabs speech-to-text with word timestamps (#1009).

Used by the lip-sync stage to (a) check Seedance said the line, (b) get the word timing the
v3 audio is warped onto, and (c) re-measure the audio that ships. Shares the "elevenlabs"
rate-limit slot with `tts.py` so the account-wide concurrency cap holds.
"""

import logging

import httpx

from app.config import get_settings
from app.core.http_retry import send_with_retries
from app.core.rate_limiter import distributed_rate_limit

logger = logging.getLogger(__name__)

ELEVENLABS_STT_URL = "https://api.elevenlabs.io/v1/speech-to-text"
ELEVENLABS_STT_MODEL_ID = "scribe_v1"
STT_TIMEOUT_SECONDS = 180.0


async def transcribe_words(
    audio_bytes: bytes,
    api_key: str,
    language_code: str | None = "kor",
    filename: str = "audio.wav",
    secondary_language_codes: list[str] | None = None,
) -> list[dict]:
    """Word-level transcript: `[{"text", "start", "end"}]`, words only (no spacing/events).

    Raises:
        RuntimeError: on any non-2xx response from ElevenLabs.
    """
    # Audio V0: the model is a setting; ``language_code=None`` lets the model detect the
    # language; secondary languages are sent only to the model that takes them (scribe_v3).
    model_id = get_settings().elevenlabs_stt_model or ELEVENLABS_STT_MODEL_ID
    data: dict[str, object] = {"model_id": model_id, "timestamps_granularity": "word"}
    if language_code:
        data["language_code"] = language_code
    if secondary_language_codes and model_id == "scribe_v3":
        data["secondary_language_codes"] = list(secondary_language_codes)
    async with distributed_rate_limit("elevenlabs"):
        async with httpx.AsyncClient(timeout=STT_TIMEOUT_SECONDS) as client:
            response = await send_with_retries(
                lambda: client.post(
                    ELEVENLABS_STT_URL,
                    headers={"xi-api-key": api_key},
                    data=data,
                    files={"file": (filename, audio_bytes)},
                ),
                "ElevenLabs STT",
            )
    if response.status_code >= 400:
        raise RuntimeError(
            f"ElevenLabs STT error {response.status_code}: {response.text[:500]}"
        )
    return [
        {"text": w["text"], "start": float(w["start"]), "end": float(w["end"])}
        for w in response.json().get("words", [])
        if w.get("type") == "word"
    ]
