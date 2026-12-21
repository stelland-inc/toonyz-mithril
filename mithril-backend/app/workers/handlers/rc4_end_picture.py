"""Draw and check the last picture of a clip (``app/core/rc4_end_picture.py``): one image call and one Gemini 4 Neon check,
and at most one more of each when the check sees something wrong. Nothing here renders a clip."""

from __future__ import annotations

import io
import logging
from datetime import UTC, datetime
from typing import Any

from PIL import Image

from app.config import get_settings
from app.core import rc3_visual_qa, rc4_clip_story, rc4_close_look
from app.core import rc4_end_picture as core
from app.core.image_size_qa import repair_image_to_aspect_ratio
from app.core.model_routing import route_for_call
from app.core.validators import validate_image_output
from app.prompts import rc4_end_picture as prompts
from app.providers.image import gemini_image_provider
from app.providers.image.base import ImageGenerateRequest
from app.providers.image.openai import draw_provider, draw_provider_id
from app.providers.llm import get_llm_provider
from app.services.credits import get_text_cost
from app.services.s3 import download_image, upload_image
from app.workers import completion_guard
from app.workers.handlers import rc3_visual_qa_check
from app.workers.handlers import rc4_close_look as close_look
from app.workers.handlers.rc3_calls import (
    CallRecorder,
    book_rc3_cost,
    book_rc3_image_failures,
    call_stage,
    image_call,
    image_ledger,
    ledger_scope,
)

logger = logging.getLogger(__name__)

TASK = "keyframe_image"  # the same model and price as the picture it changes


def _aim_errors(reply: Any) -> list[str]:
    return rc4_close_look.errors(reply, prompts.AIM_SCHEMA)


async def aim(job: Any, image: bytes, words: str, *, s3_prefix: str, name: str) -> dict[str, Any]:
    """What a camera that moves closer ends on: ``{what, found, box, costUsd, error}``. One small call. Never raises: where
    it could not run, ``box`` is None and the cut is made in the middle, as for a camera that moves straight ahead."""
    settings, calls, spent = get_settings(), [], []

    async def keep(fields: dict[str, Any]) -> None:
        if "calls" in fields:
            calls[:] = fields["calls"]

    out: dict[str, Any] = {"what": None, "found": False, "box": None, "costUsd": 0.0, "error": None}
    route = route_for_call("visual_qa", "gemini", settings.rc3_visual_qa_model)
    try:
        reply = await call_stage(
            CallRecorder(s3_prefix, keep, job=job), provider=get_llm_provider(route.provider), provider_id=route.provider,
            model=route.model, task=route.task, api_key=settings.gemini_api_key or "", template=prompts.ACTIVE_RC4_END_PICTURE_AIM_PROMPT,
            stage="rc4_end_picture_aim", schema_name="rc4_end_picture_aim", file_name=f"{name}_aim.json", payload={"camera": words},
            schema=prompts.schema(), validator=_aim_errors, media=[(image, rc3_visual_qa.image_mime(image))])
        out.update(what=reply["what"], found=bool(reply["found"]), box=list(reply["box"]) if reply["found"] else None)
    except Exception as exc:  # noqa: BLE001 - where it is not known: the middle
        logger.warning("[RC4-END] %s: what the camera moves to was not found: %s", job.id, exc)
        out["error"] = (str(exc) or type(exc).__name__)[:300]
    for usage in (c.get("usage") or {} for c in calls):
        spent.append(get_text_cost(route.model, *(usage.get(k) or 0 for k in ("inputTokens", "outputTokens", "thinkingTokens"))))
    out["costUsd"] = round(sum(x or 0 for x in spent), 6)
    return out


async def closer(job: Any, image: bytes, words: str, *, s3_prefix: str, name: str) -> tuple[bytes, dict[str, Any]]:
    """The picture cut closer around what the camera moves to, at its own size, and the record of it (``cut`` is None where
    the picture was left as it is)."""
    whole = Image.open(io.BytesIO(image))
    width, height = whole.size
    found = await aim(job, image, words, s3_prefix=s3_prefix, name=name)
    by = core.zoom(words)
    box = core.cut(found["box"], width, height, by)
    record = {**found, "zoom": by, "cut": list(box) if box else None}
    if not box:
        return image, record
    into = io.BytesIO()
    whole.convert("RGB").crop(box).resize((width, height), Image.Resampling.LANCZOS).save(into, "PNG")
    return into.getvalue(), record


async def make(job: Any, *, project_id: str, run_id: str, prefix: str, aspect: str, first_url: str, first_key: str,
               sheets: list[dict[str, Any]], text: Any, questions: list[dict[str, Any]],
               before: dict[str, Any] | None, must: list[str] | None = None, moves_closer: str | None = None) -> dict[str, Any]:
    """The record the clip keeps (``endPicture``): ``{imageUrl, imageKey, madeFrom, wrong, tries, ...}``. ``text(wrong)`` gives
    the request's words, told what the draw before got wrong. ``before``: the clip's earlier record, used again while it was
    made from the same things. ``sheets``: ``{name, imageRef}``, with its own ``label``, and ``asked`` when the check compares
    the drawn thing with it. ``wrong`` is what the last try still got wrong ([] for none; a check that could not run finds
    nothing wrong and says so in ``checkError``). With ``rc4_close_look_enabled`` a picture the check finds right is looked at
    from close by too (``must``: what it is held against there), and put right in itself. ``moves_closer``: the approved camera
    words of a camera that moves closer; each drawn picture is then cut closer around what it moves to before it is checked
    (a picture put right in itself is not cut again). Raises when no picture could be drawn."""
    close = get_settings().rc4_close_look_enabled
    words, more = text, f"\n{rc4_close_look.HANDS}" if close else ""

    def text(wrong: list[str] | None) -> str:
        return words(wrong) + more

    made_from = core.digest(first_key, text(None) + (f"\n[closer x{core.zoom(moves_closer)}: {moves_closer}]" if moves_closer else ""),
                            [str(r.get("imageRef")) for r in sheets])
    if core.usable(before, made_from):
        return {**(before or {}), "reused": True}
    first = await download_image(first_url)
    pictures = [await download_image(r["imageRef"]) for r in sheets]
    labels = [r.get("label") or f"how {r['name']} looks; only for the look, not for the pose or the place" for r in sheets]
    objects = [(r["asked"], picture) for r, picture in zip(sheets, pictures, strict=True) if r.get("asked")]
    wrong: list[str] = []
    mend: tuple[bytes, list[dict[str, Any]]] | None = None
    tries: list[dict[str, Any]] = []
    record: dict[str, Any] = {}
    spent = float((before or {}).get("spentUsd") or 0)  # what this clip's last pictures cost in all: counts for the cap
    for attempt in range(1, core.DRAWS + 1 + (rc4_close_look.MENDS if close else 0)):
        drawn_anew = mend is None
        request = ImageGenerateRequest(
            prompt=rc4_close_look.mend_prompt(mend[1], must or []), edit_image=mend[0], aspect_ratio=aspect, allow_fallback=False,
        ) if mend else ImageGenerateRequest(
            prompt=text(wrong or None), edit_image=first, reference_images=pictures, reference_labels=labels,
            reference_label_limit=200, reference_unnumbered=True, aspect_ratio=aspect, allow_fallback=False)
        provider = draw_provider(gemini_image_provider, task=TASK)
        try:
            image = await provider.generate_image(request, get_settings().gemini_api_key or "")
        except Exception:
            await book_rc3_image_failures(job, draw_provider_id(task=TASK), task=TASK)
            raise
        call = image_call()
        spent = round(spent + (call["costUsd"] or 0), 6)
        with ledger_scope(image_ledger(job, draw_provider_id(task=TASK), task=TASK, call=call, call_key=f"end_picture_{attempt}")):
            await book_rc3_cost(job, draw_provider_id(task=TASK), call["costUsd"])
        validate_image_output(image)
        try:
            image, _ = repair_image_to_aspect_ratio(image, aspect)
        except Exception:
            logger.warning(f"[RC4-END] {job.id} aspect-ratio repair failed", exc_info=True)
        moved = None
        if moves_closer and drawn_anew:
            image, moved = await closer(job, image, moves_closer, s3_prefix=f"rc3/{project_id}/{run_id}/qa",
                                        name=f"end_{getattr(job, 'rc3_shot_id', '')}_{job.id}_{attempt}")
        key = f"{prefix}.end{attempt}.png"
        url = await completion_guard.upload_with_retry(
            lambda data=image, name=key: upload_image(data, name, "image/png"), job_id=job.id, what="the clip's last picture")
        checked = await rc3_visual_qa_check.run_check(
            job=job, media="image", items=questions, target=(image, rc3_visual_qa.image_mime(image)),
            sheets=[(rc4_clip_story.FIRST_PICTURE, first), *objects], s3_prefix=f"rc3/{project_id}/{run_id}/qa",
            file_name=f"end_{getattr(job, 'rc3_shot_id', '')}_{job.id}_{attempt}.json", critical=True)
        wrong = [str(f.get("correction")) for f in checked.get("findings") or [] if not f.get("unsure")]
        seen, mend = None, None
        if close and not wrong:
            seen = await close_look.look(job, image, s3_prefix=f"rc3/{project_id}/{run_id}/qa", must=must,
                                         name=f"end_{getattr(job, 'rc3_shot_id', '')}_{job.id}_{attempt}")
            wrong = [p["fix"] for p in seen["problems"]]
            mend = (image, seen["problems"]) if wrong else None
        tries.append({"imageKey": key, "imageUrl": url, "costUsd": call["costUsd"], "checkCostUsd": checked.get("costUsd"),
                      "wrong": wrong, "answers": checked.get("answers") or [], **({"closeLook": seen} if seen else {}),
                      **({"closer": moved} if moved else {})})
        record = {"version": core.VERSION, "imageUrl": url, "imageKey": key, "madeFrom": made_from, "wrong": wrong,
                  "checkError": checked.get("error"), "prompt": request.prompt, "tries": tries, "spentUsd": spent,
                  "drawnAt": datetime.now(UTC).isoformat()}
        if not wrong:
            break
    return record
