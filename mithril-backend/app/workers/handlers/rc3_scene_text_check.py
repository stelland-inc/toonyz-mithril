"""RC3 on-screen text read-back (#1037 D8): did the clip show the exact words?

Three frames of a stored clip (15 / 50 / 85 %), one flash-class Gemini call (``rc3_scene_text.MODEL_NAME``) that only reads the
writing in each frame, and a code compare (``rc3_scene_text.check_result``). Fail-open: any error
or timeout gives ``ok: None`` and never blocks or fails the clip.
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from app.core import rc3_scene_text
from app.prompts.rc3_scene_text import ACTIVE_RC3_SCENE_TEXT_READ_PROMPT as READ_PROMPT
from app.providers.llm.gemini import log_ai_call
from app.services.video_frames import extract_frames

logger = logging.getLogger(__name__)

READ_TIMEOUT = 60.0


def parse_reading(raw: str, frame_count: int) -> list[list[str]]:
    """One list of texts per frame, from the model's JSON; short or odd replies read as empty."""
    data = json.loads(raw)
    by_index: dict[int, list[str]] = {}
    for entry in data.get("frames") or []:
        try:
            index = int(entry.get("index"))
        except (TypeError, ValueError):
            continue
        by_index[index] = [str(t) for t in (entry.get("texts") or []) if isinstance(t, str)]
    return [by_index.get(i + 1, []) for i in range(frame_count)]


async def read_frames(
    frames: list[bytes], api_key: str, book: Callable[[float], Awaitable[None]] | None = None
) -> list[list[str]]:
    """Ask the vision model what is written in each frame. Raises on any provider error.

    ``book`` (#1057 stage 7 follow-up) gets the call's cost from its token usage; the read was
    never booked before."""
    from google import genai
    from google.genai import types

    from app.core.rate_limiter import distributed_rate_limit

    client = genai.Client(api_key=api_key)
    parts: list[Any] = [types.Part.from_text(text=READ_PROMPT.render(frame_count=len(frames)))]
    parts.extend(types.Part.from_bytes(data=f, mime_type="image/jpeg") for f in frames)

    started = time.monotonic()
    async with distributed_rate_limit("gemini"):
        response = await asyncio.to_thread(
            client.models.generate_content,
            model=READ_PROMPT.model,
            contents=parts,
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
    log_ai_call(
        stage=READ_PROMPT.id,
        prompt_version=READ_PROMPT.version,
        model=READ_PROMPT.model,
        latency_ms=(time.monotonic() - started) * 1000,
        status="success",
    )
    if book is not None:
        from app.services.credits import get_text_cost

        usage = getattr(response, "usage_metadata", None)
        await book(
            get_text_cost(
                READ_PROMPT.model,
                getattr(usage, "prompt_token_count", 0) or 0,
                getattr(usage, "candidates_token_count", 0) or 0,
                getattr(usage, "thoughts_token_count", 0) or 0,
            )
        )
    return parse_reading(response.text, len(frames))


async def check_clip(
    video_path: str,
    media: Any,
    expected: list[str],
    api_key: str,
    reader: Any = None,
    book: Callable[[float], Awaitable[None]] | None = None,
) -> dict[str, Any]:
    """``sceneTextCheck`` for one stored clip; ``ok`` is ``None`` when it could not be read."""
    reader = reader or functools.partial(read_frames, book=book)
    result: dict[str, Any] = {"expected": list(expected), "frames": [], "ok": None}
    try:
        duration = await media.video_duration(video_path)
        timestamps = rc3_scene_text.read_timestamps(duration)
        if not timestamps:
            return result
        frames = await asyncio.to_thread(extract_frames, video_path, timestamps)
        readings = await asyncio.wait_for(reader(frames, api_key), timeout=READ_TIMEOUT)
        seen = [
            {"at": fraction, "seen": texts}
            for fraction, texts in zip(rc3_scene_text.READ_FRACTIONS, readings)
        ]
        return rc3_scene_text.check_result(expected, seen)
    except Exception:  # noqa: BLE001 - fail-open: a failed read never blocks the clip
        logger.warning("[RC3-SCENE-TEXT] read-back failed; clip is kept unchecked", exc_info=True)
        return result
