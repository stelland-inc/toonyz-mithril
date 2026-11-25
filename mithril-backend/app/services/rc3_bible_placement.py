"""RC4 E2-4b (R-B; D-1, S-4): the paid provider step of reading an approved Bible view, between the view request's
transactions (``begin_view_request`` and ``finish_view_request``, which the route runs).

One structured vision read of the view's image with the Bible's vision model (``RC3_BIBLE_VISION_MODEL``, D-1:
``gemini-3.5-flash-lite``, no escalation), through RC3's ``call_stage``, with the place-record prompt
(``rc3_place_record``) and its schema and validator (``rc3_places``), all unchanged. What it books goes on the credits
ledger, to the scope's owner, as every Bible view call is booked. Nothing here reads or writes Firestore, and nothing
is written to ``rc3Places``: the route records the request before this step and the read after it. A failure raises
``ViewProviderError`` with what was already paid.
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_places
from app.core.rc3_visual_qa import image_mime
from app.prompts.rc3_place_read import ACTIVE_RC3_PLACE_RECORD_PROMPT
from app.providers.llm import get_llm_provider
from app.services.rc3_bible_views import ViewProviderError, _book, _check_cost
from app.services.s3 import download_image
from app.workers.handlers.rc3_calls import CallRecorder, call_stage

READ_JOB_TYPE = "rc3_bible_view_read"
PROMPT = ACTIVE_RC3_PLACE_RECORD_PROMPT


async def read(plan: dict[str, Any], *, api_key: str, owner_uid: str, root: str, request_id: str) -> dict[str, Any]:
    """Read the planned view (``begin_view_request``'s plan for ``read_view``). Returns ``{reply, costUsd}``."""
    if not api_key:
        raise ViewProviderError("no_key", "no Gemini API key is configured")
    if plan.get("promptVersion") != PROMPT.version:
        raise ViewProviderError("prompt_changed", f"the request was planned for prompt {plan.get('promptVersion')}, "
                                                  f"not {PROMPT.version}")
    try:
        image = await download_image(plan["imageRef"])
    except Exception as exc:
        raise ViewProviderError("view_unreadable", f"the view's image could not be read: {type(exc).__name__}") from exc

    async def keep(_fields: dict[str, Any]) -> None:
        return None

    recorder = CallRecorder(f"rc3-bible/{root}/view-reads/{request_id}", keep, job=None)
    try:
        reply = await call_stage(
            recorder, provider=get_llm_provider("gemini"), provider_id="gemini", model=plan["model"], api_key=api_key,
            template=PROMPT, stage=READ_JOB_TYPE, schema_name=READ_JOB_TYPE, file_name="read.json",
            payload=plan["payload"], schema=rc3_places.record_schema(), validator=rc3_places.record_errors,
            media=[(image, image_mime(image))])
    except Exception as exc:
        cost = _check_cost(recorder, plan["model"])
        if cost:
            await _book(owner_uid, root, request_id, READ_JOB_TYPE, "gemini_text", cost)
        raise ViewProviderError("provider_error", f"{type(exc).__name__}: {exc}"[:300], cost) from exc
    cost = _check_cost(recorder, plan["model"])
    await _book(owner_uid, root, request_id, READ_JOB_TYPE, "gemini_text", cost)
    return {"reply": reply, "costUsd": cost}
