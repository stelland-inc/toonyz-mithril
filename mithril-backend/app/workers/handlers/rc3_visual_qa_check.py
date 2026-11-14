"""Batch 6 (intent rc3-frames-and-clips-are-not-checked-against-the-plan): one vision check.

Shared by the frame and clip handlers. Never raises: the check is warn-only, so a failed call is
stored as the check's error and the frame or clip stays done.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.core import rc3_visual_qa
from app.prompts.rc3_visual_qa import ACTIVE_RC3_VISUAL_QA_PROMPT
from app.providers.llm import get_llm_provider
from app.services.credits import get_text_cost
from app.workers.handlers.rc3_calls import CallRecorder, call_stage

logger = logging.getLogger(__name__)
settings = get_settings()


def _entity(asset_id: str) -> str:
    return asset_id.split(":", 1)[1] if ":" in asset_id else asset_id


def character_references(references: list[dict[str, Any]], names: dict[str, str]) -> list[dict[str, Any]]:
    """The references that are sheets of the scene's characters."""
    return [r for r in references if _entity(r.get("assetId") or "") in names]


def sheet_references(
    references: list[dict[str, Any]], images: list[bytes], names: dict[str, str]
) -> list[tuple[str, bytes]]:
    """``(label, bytes)`` for each character sheet: a reference whose entity is in the graph.

    ``images`` is parallel to ``references``; the label is the graph's name for the character.
    """
    out = []
    for reference, image in zip(references, images, strict=False):
        entity_id = _entity(reference.get("assetId") or "")
        if entity_id in names:
            # Audit P1.3: a crop is named by what it shows ("Narin (face)").
            crop = reference.get("crop")
            out.append((f"{names[entity_id]} ({crop})" if crop else names[entity_id], image))
    return out


async def run_check(
    *,
    job: Any,
    media: str,
    items: list[dict[str, Any]],
    target: tuple[bytes, str],
    sheets: list[tuple[str, bytes]],
    s3_prefix: str,
    file_name: str,
) -> dict[str, Any]:
    """Ask the vision model the questions about ``target`` and judge the answers.

    Returns the ``visualQa`` field: the verdict, the questions and answers (for calibration),
    the model, the recorded call and its cost, or ``error`` with ``level`` None.
    """
    model = settings.rc3_visual_qa_model
    base: dict[str, Any] = {
        "media": media,
        "model": model,
        "promptVersion": ACTIVE_RC3_VISUAL_QA_PROMPT.version,
        "checkedAt": datetime.now(UTC).isoformat(),
        "items": items,
        "level": None,
        "error": None,
    }
    size = len(target[0]) + sum(len(image) for _, image in sheets)
    if size > rc3_visual_qa.MAX_INLINE_BYTES:
        return {**base, "error": f"too large to check inline ({size // (1024 * 1024)} MB)"}
    api_key = settings.gemini_api_key or ""
    if not api_key:
        return {**base, "error": "no Gemini API key configured"}

    calls: list[dict[str, Any]] = []

    async def keep_calls(fields: dict[str, Any]) -> None:
        # Only the call list: a failed check must not mark the frame or clip failed.
        if "calls" in fields:
            calls[:] = fields["calls"]

    recorder = CallRecorder(s3_prefix, keep_calls, job=job)
    try:
        reply = await call_stage(
            recorder,
            provider=get_llm_provider("gemini"),
            provider_id="gemini",
            model=model,
            api_key=api_key,
            template=ACTIVE_RC3_VISUAL_QA_PROMPT,
            stage="rc3_visual_qa",
            schema_name="visual_qa",
            file_name=file_name,
            payload=rc3_visual_qa.payload(media, items, [label for label, _ in sheets]),
            schema=rc3_visual_qa.reply_schema(),
            validator=rc3_visual_qa.reply_errors,
            media=[*((image, rc3_visual_qa.image_mime(image)) for _, image in sheets), target],
        )
    except Exception as exc:
        logger.warning(f"[RC3-QA] {media} check failed: {exc}")
        error = str(exc) or type(exc).__name__
        return {**base, "error": error[:300], **_call_fields(calls, model)}
    verdict = rc3_visual_qa.judge(items, reply)
    return {**base, **verdict, "answers": reply.get("answers") or [], **_call_fields(calls, model)}


def _call_fields(calls: list[dict[str, Any]], model: str) -> dict[str, Any]:
    if not calls:
        return {"callKey": None, "costUsd": None}
    usage = calls[-1].get("usage") or {}
    cost = (
        get_text_cost(model, usage.get("inputTokens") or 0, usage.get("outputTokens") or 0)
        if usage
        else None
    )
    return {"callKey": calls[-1].get("s3Key"), "costUsd": cost}
