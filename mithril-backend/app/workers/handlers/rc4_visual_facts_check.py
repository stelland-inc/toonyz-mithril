"""Fact authority, Slice 5: the hard visual fact check of one drawn keyframe, and its redraw (S5-1..S5-5, CC-9).

``check_frame`` asks the questions ``app.core.rc4_visual_facts.checklist`` computes from the keyframe's render contract,
judges the answers in code, lets the escalation model confirm a hard finding, and decides: passed, an automatic redraw
(a calibrated kind failed and redraws remain), the owner's decision, or unchecked. It writes the frame's ``visualFacts``
and never raises: a fault is recorded as ``unchecked``, which a clip treats as not passed (fail closed).

Only with ``enabled()``: ``rc4_visual_facts_enabled`` together with ``rc4_fact_gate_enabled`` and
``rc4_render_contract_enabled``. Off, nothing here is imported by a draw.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.core import rc3_visual_qa
from app.core import rc4_visual_facts as vf
from app.core.model_routing import Route
from app.prompts.rc4_visual_facts import ACTIVE_RC4_VISUAL_FACTS_PROMPT
from app.providers.llm import get_llm_provider
from app.workers.handlers.rc3_calls import CallRecorder, call_stage
from app.workers.handlers.rc3_visual_qa_check import _call_fields, check_route, escalation_route

logger = logging.getLogger(__name__)
settings = get_settings()

CALIBRATION_TTL_SEC = 300.0
_calibration: dict[str, Any] = {"at": None, "doc": None, "reason": None}


def enabled() -> bool:
    return bool(settings.rc4_visual_facts_enabled and settings.rc4_fact_gate_enabled
                and settings.rc4_render_contract_enabled)


def stamp() -> dict[str, Any]:
    """What a calibration must have measured to let a fact kind act: this check's model and prompt version."""
    return {"model": check_route().model, "promptId": ACTIVE_RC4_VISUAL_FACTS_PROMPT.id,
            "promptVersion": ACTIVE_RC4_VISUAL_FACTS_PROMPT.version}


async def acting_kinds(runs: Any) -> set[str]:
    """The fact kinds calibrated to act (redraw automatically): those the ``visualFacts`` calibration record marks
    ready, with numbers that bear it out (≥ 50 owner labels, κ ≥ 0.6), stamped for this check's model and prompt. No
    record, an unreadable one or one for another prompt lets no kind act (a failure then waits for the owner)."""
    now = time.monotonic()
    if _calibration["at"] is None or now - _calibration["at"] > CALIBRATION_TTL_SEC:
        try:
            _calibration["doc"] = await runs.get_visual_facts_calibration()
        except Exception:  # noqa: BLE001 - no calibration: nothing acts, every failure waits for the owner
            logger.warning("[RC4-VF] could not read the calibration; no kind acts", exc_info=True)
            _calibration["doc"] = None
        _calibration["at"] = now
        _calibration["reason"] = rc3_visual_qa.calibration_mismatch(_calibration["doc"], stamp())
        if _calibration["reason"]:
            logger.info("[RC4-VF] calibration not used, no kind redraws: %s", _calibration["reason"])
    if _calibration["reason"]:
        return set()
    scores = (_calibration["doc"] or {}).get("kinds") or {}
    return {k for k in vf.KINDS if rc3_visual_qa.kind_ready(scores.get(k))}


def _entity(asset_id: Any) -> str:
    return str(asset_id or "").split(":", 1)[-1]


def reference_pictures(contract: dict[str, Any], references: list[dict[str, Any]],
                       images: list[bytes]) -> list[tuple[str, bytes]]:
    """``(label, bytes)`` of the pictures the check is shown to recognise who is who: the references of each person
    whose approved hair is asked (their sheet and crops, as this draw sent them: CC-2's approved crops when on)."""
    people = {str(p.get("entityId")): str(p.get("name")) for p in (contract.get("qa") or {}).get("people") or []}
    out = []
    for reference, image in zip(references, images[: len(references)], strict=False):
        entity = _entity(reference.get("assetId"))
        if str(reference.get("assetId") or "").startswith("CHAR:") and entity in people:
            crop = reference.get("crop")
            out.append((f"{people[entity]} ({crop})" if crop else people[entity], image))
    return out


def _route_of(model: str) -> Route:
    """The route whose model ``model`` is (12-17: ``check_route`` = task visual_qa, ``escalation_route`` =
    visual_qa_critical); a model of neither is asked on Gemini, as before."""
    for route in (check_route(), escalation_route()):
        if route is not None and route.model == model:
            return route
    return Route("visual_qa", "gemini", model, None, None)


async def _ask(recorder: Any, model: str, items: list[dict[str, Any]], labels: list[str],
               media: list[tuple[bytes, str]], file_name: str) -> dict[str, Any]:
    """One call on ``model``'s route (``_route_of``)."""
    route = _route_of(model)
    return await call_stage(
        recorder, provider=get_llm_provider(route.provider), provider_id=route.provider, model=route.model,
        task=route.task,
        api_key=settings.gemini_api_key or "", template=ACTIVE_RC4_VISUAL_FACTS_PROMPT, stage="rc4_visual_facts",
        schema_name="visual_facts", file_name=file_name, payload=vf.payload(items, labels),
        schema=vf.reply_schema(), validator=vf.reply_errors, media=media)


async def _escalate(recorder: Any, verdict: dict[str, Any], items: list[dict[str, Any]], labels: list[str],
                    media: list[tuple[bytes, str]], file_name: str, calls: list[dict[str, Any]]) -> dict[str, Any] | None:
    """A hard finding is overruled only when the escalation model answers that question as planned (within the
    allowed set or the count): it then moves to ``unverified`` (``overruledBy``). One it confirms, or answers unsure,
    off its options or not at all, stands (review 1: an escalation that cannot see is never a pass). Changes
    ``verdict`` in place. An error keeps the findings (fail closed)."""
    second = escalation_route()
    model = second.model if second is not None else None
    hard = [f for f in verdict["findings"] if f.get("severity") == rc3_visual_qa.HARD]
    if not hard or not model or model == check_route().model:
        return None
    ids = {f["id"] for f in hard}
    asked = [it for it in items if it["id"] in ids]
    stem, dot, ext = file_name.rpartition(".")
    try:
        reply = await _ask(recorder, model, asked, labels, media, f"{stem}_escalated{dot}{ext}")
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[RC4-VF] escalation failed; the findings stand: {exc}")
        return {"model": model, "asked": sorted(ids), "confirmed": None, "overruled": [], "answers": [],
                "error": (str(exc) or type(exc).__name__)[:300], **_call_fields(calls, model)}
    again = vf.judge(asked, reply)
    confirmed = {f["id"] for f in again["findings"]}
    overruled = ids - confirmed - {u.get("id") for u in again["unverified"]}
    kept = []
    for f in verdict["findings"]:
        if f["id"] in overruled:
            verdict["unverified"].append({k: f.get(k) for k in ("id", "kind", "subject", "question", "seen")}
                                         | {"overruledBy": model})
        else:
            kept.append(f)
    verdict["findings"] = kept
    return {"model": model, "asked": sorted(ids), "confirmed": sorted(confirmed), "overruled": sorted(overruled),
            "error": None,
            "answers": reply.get("answers") or [], **_call_fields(calls, model)}


async def _queue_redraw(job: Any, ids: tuple, corrections: list[str]) -> str:
    """The automatic redraw, with the corrections on its job: a full draw through the same contract."""
    from app.models.job import Rc3FrameJobSubmitRequest
    from app.services import rc3_keyframe_start as keyframes
    from app.services.firestore import get_job_queue_service, get_rc3_run_service
    from app.workers.handlers.rc3_frame_generation import enqueue_frame

    project_id, run_id, direction_id, storyboard_id, shot_id = ids
    request = Rc3FrameJobSubmitRequest(
        project_id=project_id, run_id=run_id, direction_id=direction_id, storyboard_id=storyboard_id,
        shot_id=shot_id, chain=bool(getattr(job, "rc3_chain", False)),
        redraw_following=bool(getattr(job, "rc3_chain_redraw", False)))
    queue = get_job_queue_service()
    next_job = await queue.create_rc3_frame_job(
        request, job.user_id, auto_redraw={"of": job.id, "corrections": corrections})
    # Not queued: the frame shows its picture again, and the caller leaves it to the owner.
    error = await keyframes.enqueue_or_end(queue, get_rc3_run_service(), ids[:4], shot_id, next_job.id, enqueue_frame)
    if error is not None:
        raise error
    return str(next_job.id)


async def instruction_texts(runs: Any, ids: tuple) -> dict[str, str | None]:
    """12-18: what the keyframe just checked was told, from its frame (written before the check): the Direction's
    staging block, the storyboard's shot prompt and the whole sent prompt. {} when unreadable (fail open: the picture
    is then every finding's likely source)."""
    try:
        frame = await runs.get_frame(*ids) or {}
    except Exception:  # noqa: BLE001
        logger.warning("[RC4-VF] could not read the frame's instructions for the likely source", exc_info=True)
        return {}
    return {"direction": frame.get("stagingBlock"), "storyboard": frame.get("imagePrompt"),
            "prompt": frame.get("sentPrompt")}


async def write_current(runs: Any, ids: tuple, image_key: str, write_frame: Any, fields: dict[str, Any]) -> bool:
    """Merge ``fields`` onto the frame only while ``image_key`` is its picture, in one transaction (review 4). A store
    without transactions (the test stores) reads, compares and writes. True when written."""
    transact = getattr(runs, "transact_frame", None)
    if transact is None:
        frame = await runs.get_frame(*ids) or {}
        if frame.get("imageKey") != image_key:
            return False
        await write_frame(fields)
        return True
    written = await transact(*ids, lambda frame: fields if (frame or {}).get("imageKey") == image_key else None)
    return bool(written)


async def check_frame(*, runs: Any, job: Any, ids: tuple, contract: dict[str, Any], image_key: str, image_bytes: bytes,
                      references: list[dict[str, Any]], images: list[bytes], write_frame: Any,
                      before: dict[str, Any] | None) -> bool:
    """Check the keyframe just drawn; write ``visualFacts``; True when an automatic redraw was queued. Never raises."""
    shot_id = ids[-1]
    attempt = vf.attempt_of(before, bool(getattr(job, "rc3_auto_redraw_of", None)))
    max_redraws = int(settings.rc4_visual_facts_max_redraws)
    story = bool(settings.rc4_qa_story_severity_enabled)  # 12-18: story severity, apart from the picture
    base = {**stamp(), "checkedAt": datetime.now(UTC).isoformat()}
    items: list[dict[str, Any]] = []

    async def write(status: str, *, error: str | None = None, answers: Any = None, verdict: Any = None,
                    acting: set[str] | None = None, calls_fields: Any = None, escalation: Any = None,
                    redraw_job: str | None = None) -> bool:
        return await write_current(runs, ids, image_key, write_frame, {"visualFacts": vf.record(
            contract=contract, image_key=image_key, job_id=job.id, attempt=attempt, items=items, answers=answers,
            verdict=verdict, status=status, error=error, acting=acting or set(), max_redraws=max_redraws, stamp=base,
            calls=calls_fields, escalation=escalation, redraw_job=redraw_job, story=story)})

    try:
        items = vf.checklist(contract)
        if not items:
            await write(vf.UNCHECKED, error="the render contract has no basis to check against")
            return False
        pictures = reference_pictures(contract, references, images)
        size = len(image_bytes) + sum(len(b) for _, b in pictures)
        if size > rc3_visual_qa.MAX_INLINE_BYTES:
            await write(vf.UNCHECKED, error=f"too large to check inline ({size // (1024 * 1024)} MB)")
            return False
        route = check_route()
        if route.provider == "gemini" and not settings.gemini_api_key:
            await write(vf.UNCHECKED, error="no Gemini API key configured")
            return False
        calls: list[dict[str, Any]] = []

        async def keep_calls(fields: dict[str, Any]) -> None:
            if "calls" in fields:
                calls[:] = fields["calls"]

        project_id, run_id = ids[0], ids[1]
        recorder = CallRecorder(f"rc3/{project_id}/{run_id}/qa", keep_calls, job=job)
        labels = [label for label, _ in pictures]
        media = [*((b, rc3_visual_qa.image_mime(b)) for _, b in pictures),
                 (image_bytes, rc3_visual_qa.image_mime(image_bytes))]
        file_name = f"visual_facts_{shot_id}_{job.id}.json"
        model = route.model
        try:
            reply = await _ask(recorder, model, items, labels, media, file_name)
        except Exception as exc:  # noqa: BLE001 - the check could not run: unchecked, never a pass
            logger.warning(f"[RC4-VF] {shot_id}: the check failed: {exc}")
            await write(vf.UNCHECKED, error=(str(exc) or type(exc).__name__)[:300],
                        calls_fields=_call_fields(calls, model))
            return False
        verdict = vf.judge(items, reply)
        calls_fields = _call_fields(calls, model)
        escalation = await _escalate(recorder, verdict, items, labels, media, file_name, calls)
        if story:
            vf.grade(items, verdict, texts=await instruction_texts(runs, ids), references=labels)
        acting = await acting_kinds(runs)
        answered = verdict["passed"] + len(verdict["findings"])
        status = vf.decide(verdict["findings"], error=None, acting=acting, attempt=attempt, max_redraws=max_redraws,
                           answered=answered, unverified=verdict["unverified"], story=story)
        done = dict(error="the check verified no question (every answer unsure or missing)" if not answered
                    else None, answers=reply.get("answers") or [], verdict=verdict, acting=acting,
                    calls_fields=calls_fields, escalation=escalation)
        # Review 4: the record is written only while this picture is still the frame's (an owner's draw may have
        # landed while the check ran); the redraw is queued only after that write, so it never replaces a newer one.
        if not await write(status, **done):
            logger.info(f"[RC4-VF] {shot_id}: the picture changed while it was checked; nothing written or queued")
            return False
        if status != vf.REDRAW:
            return False
        try:
            redraw_job = await _queue_redraw(job, ids, vf.corrections(verdict["findings"]))
        except Exception:  # noqa: BLE001 - no redraw could be queued: the owner decides
            logger.warning(f"[RC4-VF] {shot_id}: the redraw could not be queued", exc_info=True)
            await write(vf.OWNER_REVIEW, **done)
            return False
        await write(vf.REDRAW, redraw_job=redraw_job, **done)
        return True
    except Exception as exc:  # noqa: BLE001 - never stops the draw; recorded as unchecked
        logger.warning(f"[RC4-VF] {shot_id}: the fact check crashed", exc_info=True)
        try:
            await write(vf.UNCHECKED, error=f"{type(exc).__name__}: {exc}"[:300])
        except Exception:  # noqa: BLE001
            logger.warning(f"[RC4-VF] {shot_id}: could not record the failed check", exc_info=True)
        return False
