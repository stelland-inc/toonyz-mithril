"""Reading and caching sheet cards (intent rc3-keyframes-drift-from-their-sheets).

One structured vision call per sheet or background image, the first time a keyframe uses it, booked
on the credits ledger like every RC3 call. The card is cached in ``projects/{p}/rc3SheetCards`` by
the image it was read from. Fail-open: a failed read gives no card, and the frame is drawn as before.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core import rc3_sheet_cards as cards
from app.core import rc3_visual_qa

logger = logging.getLogger(__name__)


async def card_for(
    runs: Any, job: Any, project_id: str, kind: str, name: str, notes: str, image_ref: str, image: bytes
) -> dict[str, str] | None:
    """The card of one image: the cached one, or one read now (one paid call), or None."""
    from app.config import get_settings
    from app.prompts.rc3_sheet_card import ACTIVE_RC3_SHEET_CARD_PROMPT
    from app.providers.llm import get_llm_provider
    from app.workers.handlers.rc3_calls import CallRecorder, call_stage

    key = cards.card_key(kind, image_ref)
    try:
        cached = await runs.get_sheet_card(project_id, key)
    except Exception:
        logger.warning(f"[RC3-CARD] could not read the card cache of {project_id}", exc_info=True)
        cached = None
    if cached and isinstance(cached.get("card"), dict):
        return cached["card"]
    from app.core.model_routing import route_for_call

    settings = get_settings()
    # 12-17: task visual_qa_character (Terra on OpenAI; today's rc3_visual_qa_model on Gemini).
    route = route_for_call("visual_qa_character", "gemini", settings.rc3_visual_qa_model)
    api_key = settings.gemini_api_key or ""
    if route.provider == "gemini" and not api_key:
        return None

    async def keep(_: dict[str, Any]) -> None:
        return None

    recorder = CallRecorder(f"rc3/{project_id}/sheet-cards", keep, job=job)
    try:
        reply = await call_stage(
            recorder,
            provider=get_llm_provider(route.provider),
            provider_id=route.provider,
            model=route.model,
            task=route.task,
            api_key=api_key,
            template=ACTIVE_RC3_SHEET_CARD_PROMPT,
            stage="rc3_sheet_card",
            schema_name="sheet_card",
            file_name=f"{key}.json",
            payload=cards.payload(kind, name, notes),
            schema=cards.reply_schema(kind),
            validator=cards.reply_errors(kind),
            media=[(image, rc3_visual_qa.image_mime(image))],
        )
    except Exception as exc:
        logger.warning(f"[RC3-CARD] {kind} card for {name} failed: {exc}")
        return None
    card = cards.clean(reply, kind)
    try:
        await runs.set_sheet_card(project_id, key, {
            "kind": kind, "name": name, "imageRef": image_ref, "card": card,
            "promptVersion": ACTIVE_RC3_SHEET_CARD_PROMPT.version, "model": settings.rc3_visual_qa_model,
        })
    except Exception:
        logger.warning(f"[RC3-CARD] could not cache the card of {name}", exc_info=True)
    return card
