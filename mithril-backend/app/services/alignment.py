"""ElevenLabs forced alignment (audio V4, intent rc3-line-timing-is-guessed-by-stt).

From the API reference read on 2026-11-14: ``POST /v1/forced-alignment``, multipart ``file`` (any
major audio format, under 1 GB) and ``text`` (the transcript). Returns ``characters[]``,
``words[] {text, start, end, loss}`` and an overall ``loss``. Priced at the STT rate (audit §9).

Unlike STT it is told the words, so the word list always follows the text, and each word carries
a loss: how well the audio fits it. Shares the ``elevenlabs`` rate-limit slot.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import httpx

from app.core.http_retry import send_with_retries
from app.core.rate_limiter import distributed_rate_limit

ALIGNMENT_URL = "https://api.elevenlabs.io/v1/forced-alignment"
TIMEOUT_SECONDS = 180.0


@dataclass
class Alignment:
    words: list[dict]   # [{"text", "start", "end", "loss"}]
    loss: float | None


async def align(audio_bytes: bytes, text: str, api_key: str, filename: str = "audio.wav") -> Alignment:
    """Word times of ``text`` in the audio. Raises RuntimeError on any non-2xx response."""
    async with distributed_rate_limit("elevenlabs"):
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await send_with_retries(
                lambda: client.post(
                    ALIGNMENT_URL,
                    headers={"xi-api-key": api_key},
                    data={"text": text},
                    files={"file": (filename, audio_bytes)},
                ),
                "ElevenLabs forced alignment",
            )
    if response.status_code >= 400:
        raise RuntimeError(f"ElevenLabs forced alignment error {response.status_code}: {response.text[:500]}")
    data = response.json()
    words = [
        {"text": str(w["text"]), "start": float(w["start"]), "end": float(w["end"]),
         "loss": float(w["loss"]) if w.get("loss") is not None else None}
        for w in data.get("words") or []
        if str(w.get("text") or "").strip()
    ]
    loss = data.get("loss")
    return Alignment(words=words, loss=float(loss) if loss is not None else None)


_SPOKEN = re.compile(r"\w", re.UNICODE)


def fit(words: list[dict], text: str) -> list[dict] | None:
    """The aligned words one-for-one with the text's whitespace words, or None when they cannot be
    matched (the caller then keeps STT's words). Tokens with nothing spoken (a dash) are dropped."""
    spoken = [w for w in words if _SPOKEN.search(str(w.get("text") or ""))]
    return spoken if spoken and len(spoken) == len((text or "").split()) else None


def mean_loss(words: list[dict]) -> float | None:
    losses = [w["loss"] for w in words if isinstance(w.get("loss"), (int, float))]
    return round(sum(losses) / len(losses), 4) if losses else None
