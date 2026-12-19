"""One look at a drawn picture of a place (``app/core/rc3_room_check.py``, ``rc3_room_check_enabled``): the picture and the
questions the place's plan raises, to Gemini 4 Neon, booked in the name of the person who asked for the picture. A look
that cannot run says so and changes nothing: the picture is paid for and stays."""

from __future__ import annotations

import functools
import logging
import uuid
from typing import Any

from app.core import rc3_room_check as core

logger = logging.getLogger(__name__)


def enabled() -> bool:
    from app.config import get_settings

    return bool(get_settings().rc3_room_check_enabled)


async def look(project_id: str, uid: str, record: dict[str, Any], view_plan: dict[str, Any], image: bytes, *, name: str) -> dict[str, Any]:
    """The picture's check. Never raises."""
    from app.config import get_settings
    from app.core import rc3_visual_qa
    from app.core.model_routing import route_for_call
    from app.prompts.rc3_room_check import ACTIVE_RC3_ROOM_CHECK_PROMPT, schema
    from app.providers.llm import get_llm_provider
    from app.services.credits import get_text_cost
    from app.services.rc3_identity_assets import ledger_job
    from app.workers.handlers.rc3_calls import CallRecorder, call_stage

    settings, calls = get_settings(), []

    async def keep(fields: dict[str, Any]) -> None:
        if "calls" in fields:
            calls[:] = fields["calls"]

    def spent(model: str) -> float:
        usages = [c.get("usage") or {} for c in calls]
        return round(sum(get_text_cost(model, *(u.get(k) or 0 for k in ("inputTokens", "outputTokens", "thinkingTokens"))) or 0 for u in usages), 6)

    model = ""
    try:
        asked = core.questions(record, view_plan)
        route = route_for_call("visual_qa_critical", "gemini", settings.rc3_visual_qa_escalation_model)
        model, run = route.model, uuid.uuid4().hex
        recorder = CallRecorder(f"rc3/{project_id}/room-check/{run}", keep, job=ledger_job(run, uid, project_id, kind=core.STAGE))
        reply = await call_stage(
            recorder, provider=get_llm_provider(route.provider), provider_id=route.provider, model=route.model, task=route.task,
            api_key=settings.gemini_api_key or "", template=ACTIVE_RC3_ROOM_CHECK_PROMPT, stage=core.STAGE, schema_name=core.STAGE,
            file_name=f"{name}.json", payload=core.payload(record, view_plan, asked), schema=schema(),
            validator=functools.partial(core.reply_errors, asked=asked), media=[(image, rc3_visual_qa.image_mime(image))])
        return {**core.judged(asked, reply), "costUsd": spent(model)}
    except Exception as exc:  # noqa: BLE001 - the picture stands; the card says it was not looked at
        logger.warning("[ROOM-CHECK] %s: %s was not looked at", project_id, name, exc_info=True)
        return core.not_looked(str(exc) or type(exc).__name__, spent(model) if model and calls else 0.0)
