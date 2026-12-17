"""RC4 E2-6 (V-D): the paid provider step of a Bible view action, between the view request's transactions.

- ``draw``: one image with the Bible's image model (``RC3_BIBLE_IMAGE_MODEL``, V-1: ``gemini-3-pro-image``), passed per
  request (V-8) so no other image workflow changes; the room's master view is the one reference; 16:9 at the model's
  default 1K size (V-12); never a fallback model. The image is stored under the Bible root (V-9), never under a
  project's backgrounds, and no background doc is written.
- ``check``: one structured vision read of a view against the layout with the Bible's vision model
  (``RC3_BIBLE_VISION_MODEL``, V-2: ``gemini-3.5-flash-lite``, no escalation), through RC3's ``call_stage`` (schema,
  validation, the call record).

Each books what the provider billed on the credits ledger, to the scope's owner (V-9), as every RC3 paid call is
booked. Nothing here reads or writes Firestore: the route records the request before this step and the result after
it. A failure raises ``ViewProviderError`` with what was already paid, so the route can record it.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core import rc3_bible_views as bible_views
from app.core.rc3_visual_qa import image_mime
from app.core.validators import validate_image_output
from app.prompts.rc3_bible_view_check import ACTIVE_RC3_BIBLE_VIEW_CHECK_PROMPT
from app.providers.image import gemini_image_provider
from app.providers.image.openai import draw_provider, draw_provider_id
from app.providers.image.base import ImageGenerateRequest
from app.providers.llm import get_llm_provider
from app.services import cost_ledger
from app.services.credits import get_credits_service, get_text_cost
from app.services.s3 import download_image, upload_image
from app.workers.completion_guard import upload_with_retry
from app.workers.handlers.rc3_calls import CallRecorder, call_stage, image_call, image_ledger

logger = logging.getLogger(__name__)

DRAW_JOB_TYPE = "rc3_bible_view_draw"
CHECK_JOB_TYPE = "rc3_bible_view_check"
REFERENCE_LABEL = "the room's master view"


class ViewProviderError(Exception):
    """A provider step that did not finish. ``cost_usd`` is what was already paid (booked) before it stopped."""

    def __init__(self, code: str, message: str, cost_usd: float = 0.0):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.cost_usd = code, message, float(cost_usd or 0.0)


async def _book(owner_uid: str, root: str, request_id: str, job_type: str, provider_id: str, cost: float,
                ledger: Any = None) -> None:
    try:
        with cost_ledger.ledger_scope(ledger):
            await get_credits_service().record_credit(user_id=owner_uid, project_id=root, job_id=request_id,
                                                      job_type=job_type, provider_id=provider_id, cost_usd=cost,
                                                      update_job_doc=False)
    except Exception:  # record-only, like every RC3 booking
        logger.warning(f"[RC3-BIBLE-VIEWS] could not book {job_type} {request_id} for {root}", exc_info=True)


async def draw(plan: dict[str, Any], *, api_key: str, owner_uid: str, root: str, request_id: str) -> dict[str, Any]:
    """Draw the planned view (``begin_view_request``'s plan) and store it. Returns ``{imageRef, costUsd, model}``."""
    if not api_key:
        raise ViewProviderError("no_key", "no Gemini API key is configured")
    try:
        reference = await download_image(plan["referenceImageRef"])
    except Exception as exc:
        raise ViewProviderError("reference_unreadable", f"the master view could not be read: {type(exc).__name__}") from exc
    request = ImageGenerateRequest(
        prompt=plan["prompt"], reference_images=[reference], reference_labels=[REFERENCE_LABEL],
        reference_roles=["background"], aspect_ratio=bible_views.ASPECT_RATIO, allow_fallback=False,
        model=plan["model"], stage=DRAW_JOB_TYPE)
    problem = draw_provider(gemini_image_provider, task="location_image").validate_request(request)
    if problem:
        raise ViewProviderError("invalid_request", problem)
    try:
        image = await draw_provider(gemini_image_provider, task="location_image").generate_image(request, api_key)
    except Exception as exc:
        raise ViewProviderError("provider_error", f"{type(exc).__name__}: {exc}"[:300]) from exc
    call = image_call()
    cost, model = float(call["costUsd"] or 0.0), call["model"]
    # 12-17 (cost ledger): the request id is the paid action's idempotency key, so it keys the operation too.
    ledger = image_ledger(None, draw_provider_id(task="location_image"), task="location_image", call=call, ctx=cost_ledger.CostContext(
        job_id=request_id, project_id=root, user_id=owner_uid, job_type=DRAW_JOB_TYPE, task="location_image",
        call_key=request_id))
    await _book(owner_uid, root, request_id, DRAW_JOB_TYPE, draw_provider_id(task="location_image"), cost, ledger=ledger)
    if model != plan["model"]:
        raise ViewProviderError("model_mismatch", f"the image was drawn by {model}, not {plan['model']}", cost)
    try:
        validate_image_output(image)
        # paid for: a short network failure never costs a second draw
        image_ref = await upload_with_retry(lambda: upload_image(image, plan["imageKey"], "image/png"),
                                            job_id=request_id, what="the view")
    except Exception as exc:
        raise ViewProviderError("store_error", f"{type(exc).__name__}: {exc}"[:300], cost) from exc
    return {"imageRef": image_ref, "costUsd": cost, "model": model}


def _check_cost(recorder: CallRecorder, model: str) -> float:
    usage = recorder.calls[-1].get("usage") if recorder.calls else None
    if not usage:
        return 0.0
    return float(get_text_cost(model, usage.get("inputTokens") or 0, usage.get("outputTokens") or 0,
                               usage.get("thinkingTokens") or 0))


async def check(plan: dict[str, Any], *, api_key: str, owner_uid: str, root: str, request_id: str) -> dict[str, Any]:
    """Read the planned view against its wall's layout. Returns ``{reply, costUsd}``."""
    if not api_key:
        raise ViewProviderError("no_key", "no Gemini API key is configured")
    try:
        image = await download_image(plan["imageRef"])
    except Exception as exc:
        raise ViewProviderError("view_unreadable", f"the view's image could not be read: {type(exc).__name__}") from exc

    async def keep(_fields: dict[str, Any]) -> None:
        return None

    recorder = CallRecorder(f"rc3-bible/{root}/view-checks/{request_id}", keep, job=None)
    try:
        reply = await call_stage(
            recorder, provider=get_llm_provider("gemini"), provider_id="gemini", model=plan["model"], api_key=api_key,
            template=ACTIVE_RC3_BIBLE_VIEW_CHECK_PROMPT, stage=CHECK_JOB_TYPE, schema_name=CHECK_JOB_TYPE,
            file_name="check.json", payload=plan["payload"], schema=bible_views.check_schema(),
            validator=bible_views.check_errors, media=[(image, image_mime(image))])
    except Exception as exc:
        cost = _check_cost(recorder, plan["model"])
        if cost:
            await _book(owner_uid, root, request_id, CHECK_JOB_TYPE, "gemini_text", cost)
        raise ViewProviderError("provider_error", f"{type(exc).__name__}: {exc}"[:300], cost) from exc
    cost = _check_cost(recorder, plan["model"])
    await _book(owner_uid, root, request_id, CHECK_JOB_TYPE, "gemini_text", cost)
    return {"reply": reply, "costUsd": cost}
