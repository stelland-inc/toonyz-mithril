"""ElevenLabs Voice Design (audio V1, intent rc3-voices-have-no-identity). Paid.

Two calls, from the API reference read on 2026-11-14:
- ``POST /v1/text-to-voice/design``: ``voice_description`` (20-1,000 characters), ``model_id``
  (``eleven_multilingual_ttv_v2`` or ``eleven_ttv_v3``), optional ``text`` (100-1,000 characters)
  or ``auto_generate_text``. Returns ``previews[]`` of ``{audio_base_64, generated_voice_id,
  media_type, duration_secs, language}`` and the ``text`` they read.
- ``POST /v1/text-to-voice``: ``voice_name``, ``voice_description``, ``generated_voice_id``,
  optional ``labels`` and ``played_not_selected_voice_ids``. Returns the new ``voice_id``.

Both take the shared ElevenLabs rate-limit slot and retry like TTS. The provider does not publish
a price for design; the caller books an estimate.
"""

from __future__ import annotations

import base64
import logging
from dataclasses import dataclass

import httpx

from app.core.http_retry import send_with_retries
from app.core.rate_limiter import distributed_rate_limit

logger = logging.getLogger(__name__)

DESIGN_URL = "https://api.elevenlabs.io/v1/text-to-voice/design"
CREATE_URL = "https://api.elevenlabs.io/v1/text-to-voice"
DESIGN_TIMEOUT_SECONDS = 180.0
DESIGN_MODELS = ("eleven_multilingual_ttv_v2", "eleven_ttv_v3")


@dataclass
class Preview:
    generated_voice_id: str
    audio: bytes
    media_type: str
    duration_sec: float
    language: str | None


@dataclass
class Design:
    previews: list[Preview]
    text: str


async def _post(url: str, body: dict, api_key: str, label: str) -> dict:
    async with distributed_rate_limit("elevenlabs"):
        async with httpx.AsyncClient(timeout=DESIGN_TIMEOUT_SECONDS) as client:
            response = await send_with_retries(
                lambda: client.post(url, headers={"xi-api-key": api_key, "Content-Type": "application/json"}, json=body),
                label,
            )
    if response.status_code >= 400:
        raise RuntimeError(f"{label} error {response.status_code}: {response.text[:500]}")
    return response.json()


async def design_previews(description: str, api_key: str, *, model: str, text: str | None = None) -> Design:
    """Three previews of a voice from its description (the provider's own text when none fits)."""
    if model not in DESIGN_MODELS:
        raise ValueError(f"Voice Design model must be one of {', '.join(DESIGN_MODELS)}")
    body: dict = {"voice_description": description, "model_id": model}
    if text:
        body["text"] = text
    else:
        body["auto_generate_text"] = True
    data = await _post(DESIGN_URL, body, api_key, "ElevenLabs Voice Design")
    previews = [
        Preview(
            generated_voice_id=str(p["generated_voice_id"]),
            audio=base64.b64decode(p.get("audio_base_64") or ""),
            media_type=str(p.get("media_type") or "audio/mpeg"),
            duration_sec=float(p.get("duration_secs") or 0.0),
            language=p.get("language"),
        )
        for p in data.get("previews") or []
        if isinstance(p, dict) and p.get("generated_voice_id")
    ]
    if not previews:
        raise RuntimeError("ElevenLabs Voice Design returned no previews")
    return Design(previews=previews, text=str(data.get("text") or text or ""))


async def create_voice(
    name: str,
    description: str,
    generated_voice_id: str,
    api_key: str,
    *,
    labels: dict[str, str] | None = None,
    not_selected: list[str] | None = None,
) -> str:
    """Keep a preview as a voice on the account; returns its ``voice_id``."""
    body: dict = {"voice_name": name, "voice_description": description, "generated_voice_id": generated_voice_id}
    if labels:
        body["labels"] = labels
    if not_selected:
        body["played_not_selected_voice_ids"] = not_selected
    data = await _post(CREATE_URL, body, api_key, "ElevenLabs create voice")
    voice_id = data.get("voice_id")
    if not voice_id:
        raise RuntimeError("ElevenLabs create voice returned no voice_id")
    return str(voice_id)
