"""Draw and check the last picture of a clip (``app/core/rc4_end_picture.py``): one image call and one Gemini 4 Neon check,
and at most one more of each when the check sees something wrong. For a clip of approved positions a door the shot opens is first
opened in a picture of its own, and a nearly right picture is put right in itself. Nothing here renders a clip."""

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


class UnfinishedError(RuntimeError):
    """No last picture, but something was paid for on the way: ``record`` keeps the opened door for the next try, and what it all cost."""

    def __init__(self, why: str, record: dict[str, Any]):
        super().__init__(why)
        self.record = record


async def make(job: Any, *, before: dict[str, Any] | None, mend_words: Any = None, **how: Any) -> dict[str, Any]:
    """``_make``; for a clip of the approved positions (``mend_words``), one that fails after something was paid raises ``UnfinishedError``."""
    so_far: dict[str, Any] = {}
    try:
        return await _make(job, before=before, mend_words=mend_words, so_far=so_far, **how)
    except Exception as exc:
        if mend_words is None or "spentUsd" not in so_far:  # (written with every paid picture, also one of an unknown price)
            raise
        door = {"wrongKinds": []} if "opened" in so_far else {k: (before or {})[k] for k in ("opened", "wrongKinds") if k in (before or {})}
        raise UnfinishedError(str(exc) or type(exc).__name__, {
            "version": core.VERSION, "imageUrl": None, "imageKey": None, "wrong": [], "checkError": None, "tries": [], **door, **so_far,
            "drawnAt": datetime.now(UTC).isoformat()}) from exc


async def _make(job: Any, *, project_id: str, run_id: str, prefix: str, aspect: str, first_url: str, first_key: str,
               sheets: list[dict[str, Any]], text: Any, questions: list[dict[str, Any]],
               before: dict[str, Any] | None, must: list[str] | None = None, moves_closer: str | None = None,
               door_first: dict[str, Any] | None = None, mend_words: Any = None, so_far: dict[str, Any]) -> dict[str, Any]:
    """The record the clip keeps (``endPicture``): ``{imageUrl, imageKey, madeFrom, wrong, tries, ...}``. ``text(wrong)`` gives
    the request's words, told what the draw before got wrong. ``before``: the clip's earlier record, used again while it was
    made from the same things. ``sheets``: ``{name, imageRef}``, with its own ``label``, and ``asked`` when the check compares
    the drawn thing with it. ``wrong`` is what the last try still got wrong ([] for none; a check that could not run finds
    nothing wrong and says so in ``checkError``). With ``rc4_close_look_enabled`` a picture the check finds right is looked at
    from close by too (``must``: what it is held against there), and put right in itself. ``moves_closer``: the approved camera
    words of a camera that moves closer; each drawn picture is then cut closer around what it moves to before it is checked
    (a picture put right in itself is not cut again). Raises when no picture could be drawn.

    Stage 6 only: ``door_first`` (``{text, questions}``): the first picture is changed twice, its doors opened alone, checked, and then the
    rest drawn into that picture (kept in the record as ``opened`` and used again while made from the same things and nothing was found wrong with
    it since: ``core.door_again``); where the doors stay wrong nothing more is drawn. ``mend_words(wrong, must)``: a nearly right picture is put
    right in itself, once, told so. ``so_far``: what is paid and kept, for ``make``."""
    close = get_settings().rc4_close_look_enabled
    words, more = text, f"\n{rc4_close_look.HANDS}" if close else ""

    def text(wrong: list[str] | None) -> str:
        return words(wrong) + more

    door_words = door_first["text"](None) if door_first else ""
    made_from = core.digest(first_key, text(None) + (f"\n[closer x{core.zoom(moves_closer)}: {moves_closer}]" if moves_closer else "")
                            + (f"\n[doors first]\n{door_words}" if door_first else ""), [str(r.get("imageRef")) for r in sheets])
    if core.usable(before, made_from):
        return {**(before or {}), "reused": True}
    first = await download_image(first_url)
    pictures = [await download_image(r["imageRef"]) for r in sheets]
    labels = [r.get("label") or f"how {r['name']} looks; only for the look, not for the pose or the place" for r in sheets]
    objects = [(r["asked"], picture) for r, picture in zip(sheets, pictures, strict=True) if r.get("asked")]
    spent = float((before or {}).get("spentUsd") or 0)  # what this clip's last pictures cost in all: counts for the cap
    qa, shot = f"rc3/{project_id}/{run_id}/qa", f"{getattr(job, 'rc3_shot_id', '')}_{job.id}"

    async def drawn(request: ImageGenerateRequest, name: str, call_key: str) -> tuple[bytes, dict[str, Any]]:
        """One picture, paid, booked and of the clip's shape. ``name``: for the log."""
        nonlocal spent
        provider = draw_provider(gemini_image_provider, task=TASK)
        try:
            image = await provider.generate_image(request, get_settings().gemini_api_key or "")
        except Exception:
            await book_rc3_image_failures(job, draw_provider_id(task=TASK), task=TASK)
            raise
        call = image_call()
        spent = round(spent + (call["costUsd"] or 0), 6)
        so_far.update(spentUsd=spent, madeFrom=made_from)
        with ledger_scope(image_ledger(job, draw_provider_id(task=TASK), task=TASK, call=call, call_key=call_key)):
            await book_rc3_cost(job, draw_provider_id(task=TASK), call["costUsd"])
        validate_image_output(image)
        try:
            image, _ = repair_image_to_aspect_ratio(image, aspect)
        except Exception:
            logger.warning(f"[RC4-END] {job.id} aspect-ratio repair failed{name}", exc_info=True)
        return image, call

    async def kept(image: bytes, key: str) -> str:
        return await completion_guard.upload_with_retry(
            lambda data=image, name=key: upload_image(data, name, "image/png"), job_id=job.id, what="the clip's last picture")

    async def check(image: bytes, items: list[dict[str, Any]], name: str, more_sheets: list[Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        checked = await rc3_visual_qa_check.run_check(
            job=job, media="image", items=items, target=(image, rc3_visual_qa.image_mime(image)),
            sheets=[(rc4_clip_story.FIRST_PICTURE, first), *more_sheets], s3_prefix=qa, file_name=f"{name}.json", critical=True)
        return checked, [f for f in checked.get("findings") or [] if not f.get("unsure")]

    def put_right(image: bytes, wrong: list[str], held_to: list[str], base: bytes) -> ImageGenerateRequest:
        return ImageGenerateRequest(
            prompt=mend_words(wrong, held_to), edit_image=image, reference_images=[base], reference_labels=[core.BEFORE],
            reference_label_limit=200, reference_unnumbered=True, aspect_ratio=aspect, allow_fallback=False)

    base, opened = first, None
    if door_first:
        door_from = core.digest(first_key, door_words, [])
        earlier = (before or {}).get("opened")
        if core.usable(earlier, door_from) and not core.door_again(before):
            try:
                base = await download_image(earlier["imageUrl"])
                opened = so_far["opened"] = {**earlier, "reused": True}
            except Exception:
                logger.warning(f"[RC4-END] {job.id}: the opened door could not be read again and is drawn anew", exc_info=True)
        if opened is None:
            tries, wrong, mend = [], [], None
            for attempt in range(1, core.DRAWS + core.MENDS + 1):
                if attempt > core.DRAWS and mend is None and not any("mended" in t for t in tries):
                    break  # the attempt more is for a mend only
                request = mend or ImageGenerateRequest(
                    prompt=door_first["text"](wrong or None), edit_image=first, aspect_ratio=aspect, allow_fallback=False)
                mended = mend is not None
                image, call = await drawn(request, " (door)", f"end_picture_door_{attempt}")
                key = f"{prefix}.door{attempt}.png"
                url = await kept(image, key)
                checked, found = await check(image, door_first["questions"], f"door_{shot}_{attempt}", [])
                wrong = [str(f.get("correction")) for f in found]
                tries.append({"imageKey": key, "imageUrl": url, "costUsd": call["costUsd"], "checkCostUsd": checked.get("costUsd"), "wrong": wrong,
                              "answers": checked.get("answers") or [], **({"mended": True} if mended else {})})
                opened = so_far["opened"] = {"version": core.VERSION, "imageUrl": url, "imageKey": key, "madeFrom": door_from, "wrong": wrong,
                          "checkError": checked.get("error"), "prompt": request.prompt, "tries": tries, "reused": False}
                base = image
                if not wrong:
                    break
                may_mend = mend_words is not None and not any("mended" in t for t in tries)
                mend = put_right(image, wrong, [], first) if may_mend and core.nearly_right(found) else None
        if opened["wrong"]:
            return {"version": core.VERSION, "imageUrl": opened["imageUrl"], "imageKey": opened["imageKey"], "madeFrom": made_from, "wrong": opened["wrong"],
                    "wrongKinds": [], "checkError": opened["checkError"], "prompt": opened["prompt"], "tries": [], "opened": opened, "spentUsd": spent,
                    "drawnAt": datetime.now(UTC).isoformat()}

    wrong: list[str] = []
    mend: ImageGenerateRequest | None = None
    tries: list[dict[str, Any]] = []
    record: dict[str, Any] = {}
    found_wrong: list[list[str]] = []  # the kinds, by try
    draws, spot = core.DRAWS + (rc4_close_look.MENDS if close else 0), False
    for attempt in range(1, draws + 1 + (core.MENDS if mend_words else 0)):
        if attempt > draws and not spot and not any("mended" in t for t in tries):
            break  # the attempt more is for a mend of this kind only
        drawn_anew = mend is None or spot  # (a spot is put right in the picture before it was cut closer)
        request = mend or ImageGenerateRequest(
            prompt=text(wrong or None), edit_image=base, reference_images=pictures, reference_labels=labels,
            reference_label_limit=200, reference_unnumbered=True, aspect_ratio=aspect, allow_fallback=False)
        image, call = await drawn(request, "", f"end_picture_{attempt}")
        moved, uncut = None, image
        if moves_closer and drawn_anew:
            image, moved = await closer(job, image, moves_closer, s3_prefix=qa, name=f"end_{shot}_{attempt}")
        key = f"{prefix}.end{attempt}.png"
        url = await kept(image, key)
        checked, found = await check(image, questions, f"end_{shot}_{attempt}", objects)
        wrong = [str(f.get("correction")) for f in found]
        found_wrong.append([str(f.get("kind")) for f in found])
        so_far["wrongKinds"] = kinds = core.blamed(found_wrong)
        tried = {"mended": True} if spot else {}
        seen, mend, spot = None, None, False
        if mend_words and core.nearly_right(found) and (drawn_anew or not moves_closer) and not tried and not any("mended" in t for t in tries):
            mend, spot = put_right(uncut, wrong, must or [], base), True
        if close and not wrong:
            seen = await close_look.look(job, image, s3_prefix=qa, must=must, name=f"end_{shot}_{attempt}")
            wrong = [p["fix"] for p in seen["problems"]]
            mend = ImageGenerateRequest(prompt=rc4_close_look.mend_prompt(seen["problems"], must or []), edit_image=image, aspect_ratio=aspect,
                                        allow_fallback=False) if wrong else None
        tries.append({"imageKey": key, "imageUrl": url, "costUsd": call["costUsd"], "checkCostUsd": checked.get("costUsd"),
                      "wrong": wrong, "answers": checked.get("answers") or [], **({"closeLook": seen} if seen else {}),
                      **({"closer": moved} if moved else {}), **tried})
        record = {"version": core.VERSION, "imageUrl": url, "imageKey": key, "madeFrom": made_from, "wrong": wrong,
                  "checkError": checked.get("error"), "prompt": request.prompt, "tries": tries, "spentUsd": spent,
                  **({"wrongKinds": kinds} if mend_words else {}), **({"opened": opened} if opened else {}), "drawnAt": datetime.now(UTC).isoformat()}
        if not wrong:
            break
    return record
