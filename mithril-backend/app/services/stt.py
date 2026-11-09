"""ElevenLabs speech-to-text with word timestamps (#1009).

Used by the lip-sync stage to (a) check Seedance said the line, (b) get the word timing the
v3 audio is warped onto, and (c) re-measure the audio that ships. Shares the "elevenlabs"
rate-limit slot with `tts.py` so the account-wide concurrency cap holds.
"""

import logging

import httpx

from app.core.rate_limiter import distributed_rate_limit

logger = logging.getLogger(__name__)

ELEVENLABS_STT_URL = "https://api.elevenlabs.io/v1/speech-to-text"
ELEVENLABS_STT_MODEL_ID = "scribe_v1"
STT_TIMEOUT_SECONDS = 180.0


async def transcribe_words(
    audio_bytes: bytes,
    api_key: str,
    language_code: str = "kor",
    filename: str = "audio.wav",
) -> list[dict]:
    """Word-level transcript: `[{"text", "start", "end"}]`, words only (no spacing/events).

    Raises:
        RuntimeError: on any non-2xx response from ElevenLabs.
    """
    async with distributed_rate_limit("elevenlabs"):
        async with httpx.AsyncClient(timeout=STT_TIMEOUT_SECONDS) as client:
            response = await client.post(
                ELEVENLABS_STT_URL,
                headers={"xi-api-key": api_key},
                data={
                    "model_id": ELEVENLABS_STT_MODEL_ID,
                    "language_code": language_code,
                    "timestamps_granularity": "word",
                },
                files={"file": (filename, audio_bytes)},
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
