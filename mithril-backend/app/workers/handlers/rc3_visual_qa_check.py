"""Batch 6 (intent rc3-frames-and-clips-are-not-checked-against-the-plan): one vision check.

Shared by the frame and clip handlers. Never raises: the check is warn-only, so a failed call is
stored as the check's error and the frame or clip stays done.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.core import rc3_visual_qa
from app.core.model_routing import Route, route_for_call
from app.prompts.rc3_visual_qa import (
    ACTIVE_RC3_VISUAL_QA_PROMPT,
    ACTIVE_RC3_VISUAL_QA_STRUCTURED_PROMPT,
)
from app.providers.llm import get_llm_provider
from app.services.credits import get_text_cost
from app.workers.handlers.rc3_calls import CallRecorder, call_stage

logger = logging.getLogger(__name__)
settings = get_settings()


CALIBRATION_TTL_SEC = 300.0
# ``at`` is None until the first read (D-03: a process younger than the TTL on the monotonic clock read nothing before).
_calibration: dict[str, Any] = {"at": None, "doc": None, "reason": None}


def check_route(video: bool = False) -> Route:
    """12-17: the first-pass check's route (task ``visual_qa``: Terra on OpenAI, ``rc3_visual_qa_model`` on Gemini).

    A clip (``video``) stays on Gemini: Chat Completions takes no video. Proposed alternative, not built: check frames
    taken from the clip on OpenAI."""
    if video:
        return Route("visual_qa", "gemini", settings.rc3_visual_qa_model, None, None)
    return route_for_call("visual_qa", "gemini", settings.rc3_visual_qa_model)


def escalation_route(video: bool = False) -> Route | None:
    """The escalation's route (task ``visual_qa_critical``: 12-18, always Gemini 4 Neon, clips included), or None when
    escalation is off (``rc3_visual_qa_escalation_model`` empty: the setting is now only the switch; its value no
    longer picks the model)."""
    if not settings.rc3_visual_qa_escalation_model:
        return None
    return route_for_call("visual_qa_critical", "gemini", settings.rc3_visual_qa_escalation_model)


def calibration_expected() -> dict[str, Any]:
    """D-03: what a calibration must have measured to decide for the checks this process makes now. With the
    calibration switch on, ``run_check`` asks the structured prompt of the check's model (``check_route``; 12-17: a
    calibration measured on another model lets no kind act until it is measured again)."""
    template = ACTIVE_RC3_VISUAL_QA_STRUCTURED_PROMPT
    return {"model": check_route().model, "promptId": template.id, "promptVersion": template.version}


async def acting_kinds() -> set[str]:
    """The check kinds allowed to act: the configured redraw kinds and, with the audit P2.3 switch,
    only those the stored calibration marks ready. An unreadable calibration acts on nothing.

    D-03: with the switch on, a calibration that is empty, unstamped, or stamped for another model or prompt version
    lets no kind act; the reason is logged (once per read) and kept in ``_calibration["reason"]``."""
    configured = rc3_visual_qa.redraw_kinds(settings.rc3_visual_qa_redraw_kinds)
    if not settings.rc3_qa_calibration_enabled or not configured:
        return configured
    expected = calibration_expected()
    now = time.monotonic()
    if _calibration["at"] is None or now - _calibration["at"] > CALIBRATION_TTL_SEC:
        try:
            from app.services.firestore import get_rc3_run_service

            _calibration["doc"] = await get_rc3_run_service().get_qa_calibration()
        except Exception:
            logger.warning("[RC3-QA] could not read the calibration; no kind acts", exc_info=True)
            _calibration["doc"] = None
        _calibration["at"] = now
        _calibration["reason"] = rc3_visual_qa.calibration_mismatch(_calibration["doc"], expected)
        if _calibration["reason"]:
            logger.warning("[RC3-QA] calibration not used, no kind acts: %s", _calibration["reason"])
    return rc3_visual_qa.acting_kinds(configured, _calibration["doc"], expected=expected)


async def record_looks(
    runs: Callable[[], Any], project_id: str, run_id: str, direction_doc: Any, shot_id: str, *, job_id: str
) -> tuple[dict[str, dict[str, Any]], dict[str, Any] | None]:
    """D-04 (S3-316): ``(looks by entity ID, the read's record)`` for the record questions of one check, or ``({}, None)``
    with the switch off or without the sheet look (nothing is read; ``runs``, the run service's getter, is not even
    called). The looks are C-06's, read by C-06's reader (``rc4_approved_look.looks_for_shot``: C-07's gated package
    reader, then the identity records), which never raises and says why it found none. Fail open: a fault here too
    leaves the check as it is with the switch off, logged once with its traceback."""
    if not (settings.rc4_record_check_questions_enabled and settings.rc3_sheet_look_enabled):
        return {}, None
    from app.core import rc4_approved_look as looks_core
    from app.services import rc4_approved_look

    try:
        return await rc4_approved_look.looks_for_shot(runs(), project_id, run_id, direction_doc, shot_id, job_id=job_id)
    except Exception:  # noqa: BLE001 - no record questions, the check goes on
        logger.warning(f"[RC3-QA] the approved looks of shot {shot_id} could not be read", exc_info=True)
        return {}, looks_core.record(job_id=job_id, refused=looks_core.BUILD_FAILED)


def record_fields(found: dict[str, Any] | None, items: list[dict[str, Any]] | None,
                  cast: dict[str, Any] | None = None) -> dict[str, Any]:
    """D-04: ``run_check``'s ``record_questions`` argument for a read (``record_looks``'s record), or {} when nothing was
    read (the switch off): the check then stores exactly what it stores today. CC-4 (``cast``, ``record_cast``): the
    record also carries the cast context of the questions."""
    if found is None:
        return {}
    from app.core import rc4_record_check_questions

    record = rc4_record_check_questions.record(found, items)
    return {"record_questions": {**record, "castContext": cast} if cast is not None else record}


async def record_cast(runs: Any, project_id: str, run_id: str, found: dict[str, Any] | None,
                      items: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    """CC-4 slice 3 (``rc4_cast_context_enabled``): the cast context of a check's record questions (D-04), read before
    the check is called: whose approved facts became questions, their records' versions (through the job's one package),
    and a digest of exactly those questions. None with the switch off, without record questions, or when none was
    asked."""
    if not settings.rc4_cast_context_enabled or found is None:
        return None
    from app.core import rc4_record_check_questions
    from app.services import rc4_cast_context

    try:
        asked = [i for i in items or () if isinstance(i, dict) and i.get("kind") in rc4_record_check_questions.KINDS
                 and i.get("about")]
        if not asked:
            return None
        return await rc4_cast_context.for_sent(
            runs(), project_id, run_id, "qa", [i["about"] for i in asked],
            [{k: i.get(k) for k in ("kind", "about", "question")} for i in asked])
    except rc4_cast_context.core.UnknownProfileError:
        raise
    except Exception:  # noqa: BLE001 - review L-3: the record never costs the check
        logger.warning("[RC3-QA] the record questions' cast context could not be built", exc_info=True)
        return None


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
    record_questions: dict[str, Any] | None = None,
    critical: bool = False,
    confirm: bool = False,
) -> dict[str, Any]:
    """Ask the vision model the questions about ``target`` and judge the answers.

    Returns the ``visualQa`` field: the verdict, the questions and answers (for calibration),
    the model, the recorded call and its cost, or ``error`` with ``level`` None.

    ``record_questions`` (D-04): the record of the check's questions from approved Step 3 records, kept as
    ``recordQuestions`` whatever the outcome; None (the switch off) stores exactly what is stored today.

    ``critical``: asked once, on the critical check's own model (always Gemini 4 Neon), with no first pass.

    ``confirm``: a soft finding is asked again on the escalation model too, and left out when that does not see it (the
    first model read spoken words as lettering and a moving door as a cut, paid test 2026-12-19)."""
    video = str(target[1]).startswith("video/")
    route = route_for_call("visual_qa_critical", "gemini", settings.rc3_visual_qa_escalation_model) if critical else (
        check_route(video))
    model = route.model
    structured = settings.rc3_qa_calibration_enabled
    template = ACTIVE_RC3_VISUAL_QA_STRUCTURED_PROMPT if structured else ACTIVE_RC3_VISUAL_QA_PROMPT
    base: dict[str, Any] = {
        "media": media,
        "model": model,
        "promptId": template.id,
        "promptVersion": template.version,
        "checkedAt": datetime.now(UTC).isoformat(),
        "items": items,
        "level": None,
        "error": None,
        **({"recordQuestions": record_questions} if record_questions is not None else {}),
        # review 10: a check that cannot run is "not checked", never OK (replaced by the verdict when it runs)
        **(rc3_visual_qa.not_checked_summary() if settings.rc4_qa_story_severity_enabled else {}),
    }
    size = len(target[0]) + sum(len(image) for _, image in sheets)
    if size > rc3_visual_qa.MAX_INLINE_BYTES:
        return {**base, "error": f"too large to check inline ({size // (1024 * 1024)} MB)"}
    api_key = settings.gemini_api_key or ""
    if route.provider == "gemini" and not api_key:
        return {**base, "error": "no Gemini API key configured"}

    calls: list[dict[str, Any]] = []

    async def keep_calls(fields: dict[str, Any]) -> None:
        # Only the call list: a failed check must not mark the frame or clip failed.
        if "calls" in fields:
            calls[:] = fields["calls"]

    recorder = CallRecorder(s3_prefix, keep_calls, job=job)
    attached = [*((image, rc3_visual_qa.image_mime(image)) for _, image in sheets), target]
    labels = [label for label, _ in sheets]

    async def ask(ask_route: Route, ask_items: list[dict[str, Any]], name: str) -> dict[str, Any]:
        return await call_stage(
            recorder,
            provider=get_llm_provider(ask_route.provider),
            provider_id=ask_route.provider,
            model=ask_route.model,
            task=ask_route.task,
            api_key=api_key,
            template=template,
            stage="rc3_visual_qa",
            schema_name="visual_qa",
            file_name=name,
            payload=rc3_visual_qa.payload(media, ask_items, labels, structured=structured),
            schema=rc3_visual_qa.reply_schema(structured),
            validator=lambda reply: rc3_visual_qa.reply_errors(reply, structured),
            media=attached,
        )

    try:
        reply = await ask(route, items, file_name)
    except Exception as exc:
        logger.warning(f"[RC3-QA] {media} check failed: {exc}")
        error = str(exc) or type(exc).__name__
        return {**base, "error": error[:300], **_call_fields(calls, model)}
    verdict = rc3_visual_qa.judge(items, reply, structured=structured)
    severity = settings.rc4_qa_story_severity_enabled
    if severity:
        # 12-18: impact and dimension of each finding; a critical story finding is shown hard; likely sources.
        texts = await instruction_texts(job) if media == "keyframe" else {}
        rc3_visual_qa.grade(items, verdict, reply, texts=texts,
                            references=[label for label, _ in sheets] if media == "keyframe" else None)
    fields = _call_fields(calls, model)
    escalation = None
    second = escalation_route(video)
    hard = [f for f in verdict["findings"] if f["severity"] == rc3_visual_qa.HARD]
    again = verdict["findings"] if confirm else hard if structured else []
    if again and second is not None and second.model != model:
        # Audit P2.3 (VIS-19): a hard finding stands only if the escalation model sees it too.
        escalation = await _escalate(ask, items, verdict, again, second, file_name, calls, critical_stands=severity,
                                     **({"structured": structured} if confirm else {}))
    return {**base, **verdict, "answers": reply.get("answers") or [], **fields,
            **({"escalation": escalation} if escalation else {}),
            **(rc3_visual_qa.story_summary(verdict["findings"]) if severity else {})}


async def instruction_texts(job: Any) -> dict[str, str | None]:
    """12-18: what the keyframe just checked was told, read from its frame (written before the check): ``direction``
    (the Direction's staging block), ``storyboard`` (the storyboard's shot prompt) and ``prompt`` (the whole text the
    image model got). {} when the frame cannot be read (every likely source is then the picture: fail open)."""
    try:
        from app.services.firestore import get_rc3_run_service

        ids = (getattr(job, "project_id", None), getattr(job, "rc3_run_id", None),
               getattr(job, "rc3_direction_id", None), getattr(job, "rc3_storyboard_id", None),
               getattr(job, "rc3_shot_id", None))
        if not all(isinstance(i, str) and i for i in ids):
            return {}
        frame = await get_rc3_run_service().get_frame(*ids) or {}
    except Exception:  # noqa: BLE001 - no texts: the picture is the likely source, as before
        logger.warning("[RC3-QA] could not read the frame's instructions for the likely source", exc_info=True)
        return {}
    return {"direction": frame.get("stagingBlock"), "storyboard": frame.get("imagePrompt"),
            "prompt": frame.get("sentPrompt")}


async def _escalate(
    ask: Any,
    items: list[dict[str, Any]],
    verdict: dict[str, Any],
    hard: list[dict[str, Any]],
    escalation: Route,
    file_name: str,
    calls: list[dict[str, Any]],
    critical_stands: bool = False,
    structured: bool = True,
) -> dict[str, Any]:
    """Ask the hard findings' questions again on ``escalation`` (its model); a finding it does not confirm
    becomes soft (``overruledBy``). Changes ``verdict`` in place. An error keeps the findings.

    ``critical_stands`` (12-18, ``rc4_qa_story_severity_enabled``): a critical story finding is overruled only when the
    escalation answers that very question as planned (``rc3_visual_qa.overrules``); unsure, missing or another answer
    keeps it hard (``escalationUnsure`` when it was not answered yes or no).

    A soft finding in ``hard`` (``run_check``'s ``confirm``) that the escalation answers as planned is taken out of the
    verdict, and kept under ``dropped``."""
    escalation_model = escalation.model
    ids = {f["id"] for f in hard}
    asked = [it for it in items if it["id"] in ids]
    stem, dot, ext = file_name.rpartition(".")
    try:
        reply = await ask(escalation, asked, f"{stem}_escalated{dot}{ext}" if dot else f"{file_name}_escalated")
    except Exception as exc:
        logger.warning(f"[RC3-QA] escalation failed; the findings stand: {exc}")
        return {"model": escalation_model, "asked": sorted(ids), "confirmed": None,
                "error": (str(exc) or type(exc).__name__)[:300], **_call_fields(calls, escalation_model)}
    again = rc3_visual_qa.judge(asked, reply, structured=structured)
    confirmed = {f["id"] for f in again["findings"] if f["severity"] == rc3_visual_qa.HARD}
    by_item = {it["id"]: it for it in asked}
    answers = {a.get("id"): a for a in reply.get("answers") or [] if isinstance(a, dict)}
    dropped = [f for f in verdict["findings"] if f["id"] in ids and f["severity"] == rc3_visual_qa.SOFT
               and rc3_visual_qa.overrules(by_item[f["id"]], answers.get(f["id"]))]
    soft = {f["id"] for f in verdict["findings"] if f["id"] in ids and f["severity"] == rc3_visual_qa.SOFT}
    verdict["findings"] = [f for f in verdict["findings"] if f not in dropped]
    for finding in verdict["findings"]:
        if finding["id"] in ids - soft and finding["id"] not in confirmed:
            if critical_stands and finding.get("impact") == rc3_visual_qa.CRITICAL and finding.get(
                    "dimension") == rc3_visual_qa.STORY and not rc3_visual_qa.overrules(
                    by_item[finding["id"]], answers.get(finding["id"])):
                confirmed.add(finding["id"])  # not clearly overruled: the critical finding stands
                if (answers.get(finding["id"]) or {}).get("answer") not in ("yes", "no"):
                    finding["escalationUnsure"] = True
                continue
            finding["severity"] = rc3_visual_qa.SOFT
            finding["overruledBy"] = escalation_model
    verdict["level"] = rc3_visual_qa.level_of(verdict["findings"])
    return {"model": escalation_model, "asked": sorted(ids), "confirmed": sorted(confirmed), "error": None,
            **({"dropped": dropped} if dropped else {}),
            "answers": reply.get("answers") or [], **_call_fields(calls, escalation_model)}


def _call_fields(calls: list[dict[str, Any]], model: str) -> dict[str, Any]:
    if not calls:
        return {"callKey": None, "costUsd": None}
    usage = calls[-1].get("usage") or {}
    cost = (
        get_text_cost(
            model,
            usage.get("inputTokens") or 0,
            usage.get("outputTokens") or 0,
            usage.get("thinkingTokens") or 0,  # Gemini thoughts: billed at the output rate
        )
        if usage
        else None
    )
    return {"callKey": calls[-1].get("s3Key"), "costUsd": cost}
