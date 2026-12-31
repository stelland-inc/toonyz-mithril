"""Reads the feeling of each shot once per approved story (``app/core/rc4_music_feelings.py`` has the rules). The answer is kept
under what was asked, so a film exported again does not buy it again. If it cannot be read the music is made as without it."""

from __future__ import annotations

import functools
import hashlib
import json
import logging
from typing import Any

from app.core import rc4_music_feelings as core
from app.prompts import rc4_music_feelings as prompts

logger = logging.getLogger(__name__)

TASK = "story_reasoning"


def folder(project_id: str, sent: dict[str, Any]) -> str:
    asked = json.dumps([core.VERSION, prompts.SYSTEM, sent], sort_keys=True, ensure_ascii=False)
    return f"rc3/{project_id}/music-feelings/{hashlib.sha256(asked.encode()).hexdigest()[:32]}"


async def read(job: Any, project_id: str, direction_doc: dict[str, Any] | None, script: dict[str, Any] | None) -> dict[str, dict[str, Any]] | None:
    """``{shot: {feeling, words}}``, or None."""
    from app.config import get_settings
    from app.core.model_routing import fixed_route
    from app.providers.llm import get_llm_provider
    from app.services import s3
    from app.workers.handlers.rc3_calls import CallRecorder, call_stage

    sent = core.payload(direction_doc, script)
    if sent is None:
        return None
    place = folder(project_id, sent)
    kept = f"{place}/kept.json"
    try:
        reply = json.loads(await s3.download_binary_object(kept))
        if not core.errors(reply, sent):
            return core.taken(reply, sent)
    except Exception:  # noqa: BLE001 - not read before
        pass
    try:
        key = get_settings().gemini_api_key or ""
        if not key:
            raise RuntimeError("no Gemini API key configured")
        route = fixed_route(TASK)

        async def keep(_: dict[str, Any]) -> None:
            return None

        reply = await call_stage(
            CallRecorder(place, keep, job=job), provider=get_llm_provider(route.provider), provider_id=route.provider, model=route.model,
            api_key=key, template=prompts.ACTIVE_RC4_MUSIC_FEELINGS_PROMPT, stage=core.STAGE, schema_name=core.STAGE, file_name="call.json",
            payload=sent, schema=prompts.schema(), validator=functools.partial(core.errors, sent=sent), task=TASK)
        await s3.upload_binary_object(kept, json.dumps(reply, ensure_ascii=False).encode(), content_type="application/json")
        return core.taken(reply, sent)
    except Exception as exc:  # noqa: BLE001 - the film never fails for its music's feeling
        logger.warning(f"[MUSIC-FEELINGS] {getattr(job, 'id', '')}: not read, the music goes by the tension: {exc}")
        return None
