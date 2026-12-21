"""Look at the small spots of a drawn picture from close by, and put it right (``app/core/rc4_close_look.py``,
``rc4_close_look_enabled``): one small call finds the hands and the spots where things meet, one Gemini 4 Neon call looks at
them enlarged, and what is wrong is redrawn in that same picture by one image call, which is looked at again. A look that
cannot run says so and changes nothing."""

from __future__ import annotations

import functools
import io
import logging
from typing import Any

from PIL import Image

from app.config import get_settings
from app.core import rc3_visual_qa
from app.core import rc4_close_look as core
from app.core.image_size_qa import repair_image_to_aspect_ratio
from app.core.model_routing import route_for_call
from app.core.validators import validate_image_output
from app.prompts import rc4_close_look as prompts
from app.providers.image import gemini_image_provider
from app.providers.image.base import ImageGenerateRequest
from app.providers.image.openai import draw_provider, draw_provider_id
from app.providers.llm import get_llm_provider
from app.services.credits import get_text_cost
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

TASK = "keyframe_image"  # the same model and price as the picture it puts right
SIDE = 896  # an enlarged part, in pixels


def enlarged(image: bytes, parts: list[dict[str, Any]]) -> list[bytes]:
    whole, out = Image.open(io.BytesIO(image)).convert("RGB"), []
    for p in parts:
        into = io.BytesIO()
        whole.crop(p["crop"]).resize((SIDE, SIDE), Image.Resampling.LANCZOS).save(into, "JPEG", quality=94)
        out.append(into.getvalue())
    return out


async def look(job: Any, image: bytes, *, s3_prefix: str, name: str, must: list[str] | None = None) -> dict[str, Any]:
    """``{problems, parts, costUsd, error}``. Never raises: a look that could not run finds nothing and says why."""
    settings, must = get_settings(), must or []
    key, calls, spent = settings.gemini_api_key or "", [], []

    async def keep(fields: dict[str, Any]) -> None:
        if "calls" in fields:
            calls[:] = fields["calls"]

    recorder = CallRecorder(s3_prefix, keep, job=job)
    out: dict[str, Any] = {"problems": [], "parts": [], "costUsd": 0.0, "error": None}

    async def ask(route: Any, template: Any, stage: str, payload: dict[str, Any], schema: Any, validator: Any, media: list[bytes]) -> Any:
        before = len(calls)
        try:
            return await call_stage(
                recorder, provider=get_llm_provider(route.provider), provider_id=route.provider, model=route.model, task=route.task,
                api_key=key, template=template, stage=stage, schema_name=stage, file_name=f"{name}_{stage}.json", payload=payload,
                schema=prompts.schema(schema), validator=validator, media=[(m, rc3_visual_qa.image_mime(m)) for m in media])
        finally:
            for usage in (c.get("usage") or {} for c in calls[before:]):
                spent.append(get_text_cost(route.model, *(usage.get(k) or 0 for k in ("inputTokens", "outputTokens", "thinkingTokens"))))

    try:
        width, height = Image.open(io.BytesIO(image)).size
        try:
            found = await ask(route_for_call("visual_qa", "gemini", settings.rc3_visual_qa_model), prompts.ACTIVE_RC4_CLOSE_LOOK_FIND_PROMPT,
                              "rc4_close_look_find", {"also": must}, prompts.FIND_SCHEMA, core.find_errors, [image])
            parts = core.areas(found["spots"], width, height)
        except Exception as exc:  # noqa: BLE001 - where to look is not known: the whole picture, part by part
            logger.warning("[CLOSE-LOOK] %s: the spots were not found: %s", job.id, exc)
            parts = core.grid(width, height)
        if not parts and must:
            parts = core.grid(width, height)
        if parts:
            reply = await ask(
                route_for_call("visual_qa_critical", "gemini", settings.rc3_visual_qa_escalation_model), prompts.ACTIVE_RC4_CLOSE_LOOK_PROMPT,
                "rc4_close_look", {"parts": [{"part": n, "what": p["what"]} for n, p in enumerate(parts, 1)], "must": must},
                prompts.LOOK_SCHEMA, functools.partial(core.look_errors, count=len(parts)), [image, *enlarged(image, parts)])
            out["problems"] = core.problems(reply, parts, must)
            out["parts"] = [{**p, "crop": list(p["crop"]), **{k: r[k] for k in ("seen", "problem")}}
                            for p, r in zip(parts, sorted(reply["parts"], key=lambda r: r["part"]), strict=True)]
    except Exception as exc:  # noqa: BLE001 - the picture is paid for: it is used as it is, and the record says it was not looked at
        logger.warning("[CLOSE-LOOK] %s: the close look failed", job.id, exc_info=True)
        out["error"] = (str(exc) or type(exc).__name__)[:300]
    out["costUsd"] = round(sum(x or 0 for x in spent), 6)
    return out


async def mended(job: Any, image: bytes, *, aspect: str, s3_prefix: str, name: str, must: list[str] | None = None) -> tuple[bytes, dict[str, Any]]:
    """The picture as it is kept, and the record of it: ``{looks, mended, left, costUsd, error}``. Put right until nothing is
    wrong, at most ``core.MENDS`` times; the one with the least wrong is kept, the earliest of equals. ``costUsd``: the image
    calls that put it right (the looks book their own)."""
    seen = await look(job, image, s3_prefix=s3_prefix, name=name, must=must)
    record = {"version": core.VERSION, "looks": [seen], "mended": False, "left": seen["problems"], "costUsd": 0.0, "error": seen["error"]}
    kept = now = image
    try:
        for n in range(1, core.MENDS + 1):
            if not seen["problems"]:
                break
            now, cost = await mend(job, now, seen["problems"], must or [], aspect=aspect, call_key=f"close_look_mend_{n}")
            record["costUsd"] = round(record["costUsd"] + cost, 6)
            seen = await look(job, now, s3_prefix=s3_prefix, name=f"{name}_{n + 1}", must=must)
            record["looks"].append(seen)
            if seen["error"]:  # what it looks like now is not known: the one before stands
                record["error"] = seen["error"]
                break
            if len(seen["problems"]) < len(record["left"]):
                kept, record["mended"], record["left"] = now, True, seen["problems"]
    except Exception as exc:  # noqa: BLE001 - the picture kept so far stands, and its problems are said
        logger.warning("[CLOSE-LOOK] %s: could not put the picture right", job.id, exc_info=True)
        record["error"] = (str(exc) or type(exc).__name__)[:300]
    return kept, record


async def mend(job: Any, image: bytes, problems: list[dict[str, Any]], must: list[str], *, aspect: str, call_key: str) -> tuple[bytes, float]:
    """One image call that redraws what is wrong in ``image``, booked; and what it cost."""
    request = ImageGenerateRequest(prompt=core.mend_prompt(problems, must), edit_image=image, aspect_ratio=aspect, allow_fallback=False)
    try:
        again = await draw_provider(gemini_image_provider, task=TASK).generate_image(request, get_settings().gemini_api_key or "")
    except Exception:
        await book_rc3_image_failures(job, draw_provider_id(task=TASK), task=TASK)
        raise
    call = image_call()
    with ledger_scope(image_ledger(job, draw_provider_id(task=TASK), task=TASK, call=call, call_key=call_key)):
        await book_rc3_cost(job, draw_provider_id(task=TASK), call["costUsd"])
    validate_image_output(again)
    again, _ = repair_image_to_aspect_ratio(again, aspect)
    return again, float(call["costUsd"] or 0)
