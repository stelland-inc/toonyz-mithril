"""RC3 approvals applied by the server (audit P0.3, intent rc3-approvals-skip-their-own-checks).

The page used to write ``approval`` straight into Firestore, with Approve enabled while check errors
remained; the backend re-checked the script one stage later and never re-checked the direction.
Approving now goes through these routes: the rule in ``app.core.rc3_workflow`` is applied to the
document as it is now, inside a transaction. Check errors block, unless every one may be overridden
and the PD gives a reason. A direction's approval also checks its sheets, by the rule
every later step applies (S3-007 R-M1): a changed sheet refuses it, and so do sheets that cannot be read.
"""

import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import (
    SeriesCheckedRoute,
    require_project_decider,
    require_project_owner,
    require_series_of_project_access,
)
from app.config import get_settings
from app.core import rc3_continuity_calibration as cal
from app.core import rc3_derived, rc3_ledger, rc3_script, rc3_state_review, rc3_workflow
from app.core import rc3_source_version as sv
from app.core import rc4_direction_facts as dfacts
from app.core import rc4_first_frame_voice as first_frame_voice
from app.core.rc3_workflow import ApprovalRefusedError
from app.services import firestore as firestore_service
from app.services import rc3_derived_inputs
from app.services.firestore import get_rc3_run_service

logger = logging.getLogger(__name__)

# Phase 0 P0-4i (SR-30): a changed series link is the series check's 403 (the state-review answer, P4g-R-SW-1).
router = APIRouter(prefix="/rc3-approvals", tags=["rc3-approvals"], route_class=SeriesCheckedRoute)


class Rc3ScriptApprovalRequest(BaseModel):
    project_id: str
    run_id: str
    script_digest: str
    approver_name: str = Field(default="", max_length=200)
    # Approve anyway: every remaining check error must allow an override (rc3_workflow.REPAIRS).
    reason: str | None = Field(default=None, max_length=500)


class Rc3DirectionApprovalRequest(BaseModel):
    project_id: str
    run_id: str
    direction_id: str
    direction_digest: str
    approver_name: str = Field(default="", max_length=200)
    reason: str | None = Field(default=None, max_length=500)


class Rc3StateReviewAnswerRequest(BaseModel):
    """RC4 SA-P4 P4-D-3 (OD-2): one owner answer to one review item of a v4 direction. The answer's identity and time
    come from the server, never from this body."""

    project_id: str
    run_id: str
    direction_id: str
    direction_digest: str
    scene_id: str
    item_id: str
    answer: Literal["keep_inherited", "restage", "accept_staged"]
    reason: str = Field(default="", max_length=500)
    # The item's latest answer as loaded (None for its first): a later answer supersedes it, never another (D-4).
    supersedes: str | None = None


class Rc3ClipVoiceCheckRequest(BaseModel):
    """CC-13 (owner 2026-12-16): the owner listened to a clip that keeps the voice made with the video and found it
    right. Who and when come from the server, never from this body; ``video_key`` is the render that was listened to."""

    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str
    plan_id: str
    shot_id: str
    video_key: str
    approver_name: str = Field(default="", max_length=200)


def _json(approval: dict[str, Any]) -> dict[str, Any]:
    return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in approval.items()}


def _refused(refused: ApprovalRefusedError) -> HTTPException:
    if refused.code == "not_found":
        code = status.HTTP_404_NOT_FOUND
    elif refused.code in (rc3_workflow.SHEETS_UNREADABLE, rc3_workflow.FACTS_UNREADABLE):
        # S3-007 R-M1: the sheets could not be read; nothing was approved, and trying again may succeed.
        code = status.HTTP_503_SERVICE_UNAVAILABLE
    else:
        code = status.HTTP_409_CONFLICT
    return HTTPException(status_code=code, detail=refused.detail())


def _outdated_script(why: str) -> ApprovalRefusedError:
    """Audit N4: the refusal for a script written from an earlier story (or glossary), worded as the Direction submit's."""
    if why == "glossary_changed":
        return ApprovalRefusedError(
            "script_glossary_outdated",
            "The story's glossary changed after this script was written (glossary_changed), so it can't be approved. "
            "Write the script again with the current glossary.",
        )
    return ApprovalRefusedError(
        "script_source_outdated",
        f"This script was written from an earlier story ({why}), so it can't be approved. Write it again from the "
        "current story.",
    )


@router.post("/script")
async def approve_rc3_script(request: Rc3ScriptApprovalRequest, user: AuthenticatedUser) -> dict:
    """Approve a run's script."""
    await require_project_decider(request.project_id, user)
    service = get_rc3_run_service()
    # Audit N4: never an approval for a script of an earlier story or glossary, whatever the page showed: the rule the
    # Direction submit applies (RC3-03, F5). A run the check cannot place (no record, unreadable) is approved as before.
    run = await service.get_run(request.project_id, request.run_id)
    if run:
        source, why = await firestore_service._script_source_match(request.project_id, run)
        if source == sv.OUTDATED:
            raise _refused(_outdated_script(why))
    approver = {"id": user.uid, "name": request.approver_name}
    try:
        approval = await service.write_approval(
            service.run_ref(request.project_id, request.run_id),
            lambda run: rc3_workflow.approve_script(
                run, request.script_digest, approver, strict=True, reason=request.reason
            ),
        )
    except ApprovalRefusedError as refused:
        raise _refused(refused) from refused
    logger.info(f"[RC3-APPROVAL] script of run {request.run_id} approved by {user.uid}")
    return {"approval": _json(approval)}


@router.post("/clip-voice-check")
async def check_rc3_clip_voice(request: Rc3ClipVoiceCheckRequest, user: AuthenticatedUser) -> dict:
    """CC-13 (owner 2026-12-16): mark the voice of a clip that needs a listen as checked, so the cut may use it. The
    project's owner or an admin only, as every approval; the backend never marks it by itself."""
    await require_project_decider(request.project_id, user)
    checker = {"id": user.uid, "name": request.approver_name}
    try:
        fields = await get_rc3_run_service().write_clip_voice_check(
            request.project_id, request.run_id, request.direction_id, request.storyboard_id, request.plan_id,
            request.shot_id,
            lambda clip: first_frame_voice.check_voice(clip, request.video_key, checker, datetime.now(UTC)),
        )
    except first_frame_voice.VoiceCheckRefusedError as refused:
        raise HTTPException(status_code=refused.status,
                            detail={"code": refused.code, "message": refused.message}) from refused
    logger.info(f"[RC3-APPROVAL] voice of clip {request.shot_id} (plan {request.plan_id}) checked by {user.uid}")
    return {"voiceChecked": _json(fields[first_frame_voice.CHECKED])}


async def _changed_sheets_for_approval(
    service: Any, project_id: str, direction: dict[str, Any] | None
) -> list[str] | None:
    """S3-007 R-M1 (owner decision of 2026-11-24): the sheets that changed since ``direction`` read them, by the rule
    every later step applies (``changed_sheets``: no stored snapshot is current and costs no reads; the pinned image
    counts only for a marked direction with both switches on). Checked on every approval, whatever the switches.

    ``None`` when the sheets could not be read: the approval then fails closed (503 ``sheets_unreadable``), after the
    direction's own checks, so a direction that would be refused anyway says why. A direction that is gone is left to
    the approval itself (404)."""
    if direction is None:
        return []
    try:
        return await firestore_service.changed_sheets(service, project_id, direction)
    except Exception:  # noqa: BLE001 - any failure to read the sheets refuses the approval
        logger.warning(f"[RC3-APPROVAL] sheets of a direction in project {project_id} could not be read", exc_info=True)
        return None


async def _fact_check_for_approval(service: Any, project_id: str, run_id: str,
                                   direction: dict[str, Any] | None) -> dict[str, Any] | None:
    """Slice 3: the Direction checked against the approved facts now (``rc4_fact_gate.direction_facts``), or None with
    ``rc4_fact_gate_enabled`` off (the approval is then exactly as before). A gone Direction is left to the approval."""
    from app.config import get_settings

    if direction is None or not get_settings().rc4_fact_gate_enabled:
        return None
    from app.services import rc4_fact_gate as fact_gate

    try:
        reads = await fact_gate.check_reads(service, project_id, run_id)
        return fact_gate.direction_facts(direction, **reads, keyframe_fixes=get_settings().rc3_keyframe_fixes_enabled)
    except Exception:  # noqa: BLE001 - fail closed: the approval refuses an unchecked Direction
        logger.warning(f"[RC3-APPROVAL] the fact check of a direction in project {project_id} failed", exc_info=True)
        return {"failed": True}


async def _store_fact_check(service: Any, request: Any, direction: dict[str, Any] | None,
                            fact_check: dict[str, Any]) -> None:
    """Slice 3 (review H1): a refused approval stores the check that refused it (``factCheck`` and its ``FACT:``
    codes), so the page shows what blocks the Direction and the camera-side choice, also for a Direction made before
    the check existed. A failed write is logged; the refusal stands either way."""
    if direction is None:
        return
    from app.core import rc4_fact_gate as gate

    text, stands = direction.get("directionDigest"), gate.viewpoints_digest(direction)
    found = [*dfacts.codes(fact_check), *([dfacts.FAILED_CODE] if fact_check.get("failed") else [])]

    def decide(current: dict | None) -> dict | None:
        # Review N1: only onto the direction that was checked; its other check errors as they are at the write.
        if not current or current.get("directionDigest") != text or gate.viewpoints_digest(current) != stands:
            return None
        errors = [*(e for e in current.get("checkErrors") or [] if not str(e).startswith("FACT:")), *found]
        return {"factCheck": fact_check, "checkErrors": errors}

    try:
        await service.transact_direction(request.project_id, request.run_id, request.direction_id, decide)
    except Exception:  # noqa: BLE001 - the refusal is answered anyway
        logger.warning(f"[RC3-APPROVAL] the fact check of {request.direction_id} was not stored", exc_info=True)


@router.post("/direction")
async def approve_rc3_direction(request: Rc3DirectionApprovalRequest, user: AuthenticatedUser) -> dict:
    """Approve a direction."""
    await require_project_decider(request.project_id, user)
    service = get_rc3_run_service()
    approver = {"id": user.uid, "name": request.approver_name}
    run = await service.get_run(request.project_id, request.run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "The run is gone", "errors": []})
    try:
        current = await service.get_direction(request.project_id, request.run_id, request.direction_id)
    except Exception as error:  # noqa: BLE001 - S3-007 R-M1: the sheet check needs the direction; fail closed
        logger.warning(f"[RC3-APPROVAL] direction {request.direction_id} could not be read", exc_info=True)
        raise _refused(rc3_workflow.sheets_unreadable_refusal()) from error
    changed = await _changed_sheets_for_approval(service, request.project_id, current)
    if current is not None:
        # CC-3 (rc4_step3_staleness_enabled): a direction made before an approved Step 3 record changed is not approved.
        # Off: nothing is read.
        from app.services import rc4_step3_staleness

        stale = await rc4_step3_staleness.refusal(service, request.project_id, request.run_id, request.direction_id,
                                                  current)
        if stale is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail={"code": rc4_step3_staleness.STEP3_CHANGED, "message": stale, "errors": []})
    # Slice 3 (rc4_fact_gate_enabled): then the Direction checked against the approved facts, fresh.
    fact_check = await _fact_check_for_approval(service, request.project_id, request.run_id, current)
    try:
        approval = await service.write_approval(
            service.direction_ref(request.project_id, request.run_id, request.direction_id),
            lambda doc: rc3_workflow.approve_direction(
                doc, request.direction_digest, approver, strict=True,
                script_current=rc3_script.direction_is_current(run, doc), reason=request.reason,
                changed_sheets=changed or [], sheets_unreadable=changed is None, fact_check=fact_check,
            ),
        )
    except ApprovalRefusedError as refused:
        if fact_check is not None and refused.code in (dfacts.REFUSED, rc3_workflow.FACTS_UNREADABLE):
            await _store_fact_check(service, request, current, fact_check)
        raise _refused(refused) from refused
    logger.info(f"[RC3-APPROVAL] direction {request.direction_id} approved by {user.uid}")
    return {"approval": _json(approval)}


def _id_converter() -> Any:
    """The glossary service, looked up when a reader reaches it (a failure to reach it is a failed read)."""
    from app.services.firestore import get_id_converter_service

    return get_id_converter_service()


async def _may_change_state(request: Rc3StateReviewAnswerRequest, service: Any) -> bool:
    """D2, with P4-E E3b (PE-7, B-1, B-2): whether the answer may change the state, so its derived inputs are read. An
    accept and a change of mind may. So may any answer on a direction whose enforcement snapshot puts a rule at S1: the
    direction is read once, before the transaction, to see (the job writes the snapshot once; the transaction checks the
    direction as it is). A failed read counts as yes: reading the inputs is harmless, and the transaction decides."""
    if request.answer == rc3_state_review.ACCEPT or request.supersedes is not None:
        return True
    try:
        doc = await service.get_direction(request.project_id, request.run_id, request.direction_id)
    except Exception:  # noqa: BLE001 - the transaction reads the direction again and decides
        logger.warning(f"[RC3-APPROVAL] could not read direction {request.direction_id} before its answer",
                       exc_info=True)
        return True
    return rc3_state_review.demotion_active(doc)


def _actor(user: Any) -> dict[str, str]:
    """RC4 SA-P4 N2-3 (Q6-b): who decides a ledger fact, from the authenticated principal only, as the ledger route's
    ``_actor`` (D-3c-1): its UID, and its name, else its email, else its UID. Never a field of the request."""
    return {"uid": user.uid, "name": getattr(user, "name", None) or getattr(user, "email", None) or user.uid}


def _ledger_refused(refused: rc3_ledger.LedgerFactRefused) -> HTTPException:
    """N2-3: a guarded ledger refusal as the route answers it: its own status, code and message, and its whole detail,
    made JSON-safe (as the ledger route answers it, D-3c-3)."""
    return HTTPException(status_code=refused.status, detail=jsonable_encoder(
        {"code": refused.code, "message": refused.message, **refused.detail}))


async def _ledger_path(request: Rc3StateReviewAnswerRequest, service: Any) -> bool:
    """RC4 SA-P4 N2-3: whether the answer takes the guarded ledger path (``rc3_state_review.ledger_operation``): an
    accept of a staged new permanent condition, or an answer that supersedes an accept made through a ledger fact. The
    direction, and the answer ``supersedes`` names, are read once before the transaction to choose; the transaction
    decides again on what it reads and refuses a disagreement (409 ``answer_changed``). A failed read chooses the plain
    path, which refuses an answer that needs the ledger in the same way."""
    if request.answer != rc3_state_review.ACCEPT and request.supersedes is None:
        return False
    try:
        doc = await service.get_direction(request.project_id, request.run_id, request.direction_id)
        superseded = None
        if request.supersedes is not None and request.supersedes and "/" not in request.supersedes:
            ref = service.direction_ref(request.project_id, request.run_id, request.direction_id)
            snapshot = await ref.collection("stateAnswers").document(request.supersedes).get()
            superseded = snapshot.to_dict() if snapshot.exists else None
    except Exception:  # noqa: BLE001 - the transaction reads them again and decides
        logger.warning(f"[RC3-APPROVAL] could not read direction {request.direction_id} before its answer",
                       exc_info=True)
        return False
    return rc3_state_review.ledger_operation(doc or {}, scene_id=request.scene_id, item_id=request.item_id,
                                             answer=request.answer, superseded=superseded)


@router.post("/direction/state-review")
async def answer_rc3_state_review(request: Rc3StateReviewAnswerRequest, user: AuthenticatedUser) -> dict:
    """RC4 SA-P4 P4-D-3 (OD-2; owner decisions D-1 to D-10): the project's owner answers one review item of a v4
    direction. ``keep_inherited`` closes it; ``restage`` records the intent and leaves it open for a re-run. The answer
    is an immutable record; the scene is re-evaluated with the whole chain, and ``checkErrors`` and the summary are
    recomputed, in one transaction. Sandbox only: it exists only where the v4 path is on.

    RC4 SA-P4 P4-D-4d (owner decisions AS-1 to AS-19, D1 to D4): ``accept_staged``. When the answer accepts a staged
    value or supersedes an answer (a change of mind), and the v2 readers are on in this process, the inputs of the
    direction's derived fields are read once before the transaction (``read_for_answer``, AS-15); inside it they are
    fingerprinted with the transaction's own run and direction and handed to ``answer_item`` (``derivation_for``),
    which takes the full path only for an accept or a change of mind about one. Without them an accept stays 422
    ``answer_not_supported``. Every response adds ``changedScenes``, ``newItems`` and ``staleAnswers``
    (``answer_report``, AS-9).

    P4-E E3b (PE-7, B-1, B-2): on a direction whose enforcement snapshot puts a rule at S1, every answer reads the inputs
    and takes the full path (``_may_change_state``).

    RC4 SA-P4 N2-3 (M94; Q6-a to Q6-g, G2): an accept of a staged new permanent condition, or an answer that supersedes
    an accept made through a ledger fact (``_ledger_path``), takes the guarded ledger path: one transaction writes the
    answer, the direction, the owner-origin ledger fact (or retires the withdrawn one) and the series' condition guard
    (``answer_state_review_with_ledger``), with the fact built on the server from the item (``rc3_ledger.
    answer_ledger_fact``) and decided by the authenticated owner (``_actor``). The request carries no ledger field.
    Every other answer takes the plain transaction, unchanged. A guarded ledger refusal keeps its own status and code."""
    if not get_settings().rc3_constrained_staging_v4_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "State review is not enabled here", "errors": []})
    await require_project_owner(request.project_id, user)
    # Phase 0 P0-4g (P4g-R-SW-1): the answer reads the project's series records and writes its guard; owning the project
    # is not owning the series it points at.
    await require_series_of_project_access(request.project_id, user)
    service = get_rc3_run_service()
    at = datetime.now(UTC).isoformat()
    ids = {"projectId": request.project_id, "runId": request.run_id, "directionId": request.direction_id}
    settings = get_settings()
    flags = rc3_derived.flags_from(settings)
    fresh = None
    if settings.rc3_state_v2_readers_enabled and await _may_change_state(request, service):
        # D2: only an answer that may change the state reads the inputs; a D-3 answer makes no read of its own.
        fresh = await rc3_derived_inputs.read_for_answer(get_rc3_run_service, _id_converter, request.project_id,
                                                         request.run_id, flags)
    report: dict[str, Any] = {}  # this request's own, rewritten by every attempt of the transaction
    guarded = await _ledger_path(request, service)  # N2-3: chosen before the transaction, decided again inside it
    actor = _actor(user)

    def fact(item: dict[str, Any], answer_id: str) -> dict[str, Any]:
        return rc3_ledger.answer_ledger_fact(item, answer_id, project_id=request.project_id, run_id=request.run_id,
                                             direction_id=request.direction_id, actor=actor)

    def decide(doc: dict[str, Any], run: dict[str, Any], answers: list[dict[str, Any]], replaced: bool):
        derived = None if fresh is None else rc3_state_review.Derivation(
            *rc3_derived_inputs.derivation_for(fresh, run=run, doc=doc, flags=flags))
        ledger = rc3_state_review.LedgerAnswer(fact=fact if guarded else None)
        answer, fields = rc3_state_review.answer_item(
            doc, scene_id=request.scene_id, item_id=request.item_id, answer=request.answer, reason=request.reason,
            supersedes=request.supersedes, direction_digest=request.direction_digest,
            beats=rc3_state_review.script_beats(run.get("script")),
            script_current=rc3_script.direction_is_current(run, doc), replaced=replaced, stored_answers=answers,
            by={"uid": user.uid, "role": "owner"}, at=at, ids=ids, derived=derived, ledger=ledger)
        report.clear()
        report.update(rc3_state_review.answer_report(doc, fields))
        return (answer, fields, ledger) if guarded else (answer, fields)

    try:
        if guarded:
            answer, fields = await service.answer_state_review_with_ledger(
                request.project_id, request.run_id, request.direction_id, decide, actor)
        else:
            answer, fields = await service.answer_state_review(
                request.project_id, request.run_id, request.direction_id, decide)
    except rc3_ledger.LedgerFactRefused as refused:
        raise _ledger_refused(refused) from refused
    except rc3_state_review.StateReviewRefusedError as refused:
        if refused.code == "derived_mismatch":
            # AS-13: the stored derived fields are not what their own inputs give (code or inputs drifted).
            logger.error(f"[RC3-APPROVAL] state review of direction {request.direction_id} refused: {refused}")
        raise HTTPException(status_code=refused.status, detail=refused.detail()) from refused
    except rc3_state_review.StateMismatchError as mismatch:
        logger.error(f"[RC3-APPROVAL] state review of direction {request.direction_id} refused: {mismatch}")
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail={"code": "state_mismatch", "message": str(mismatch), "errors": []}) from mismatch
    record = fields["sceneGraphs"][request.scene_id]
    item = next(i for i in record["stateValidation"]["reviewItems"] if i.get("id") == request.item_id)
    logger.info(f"[RC3-APPROVAL] {request.answer} on {request.scene_id}/{request.item_id} of direction "
                f"{request.direction_id} by {user.uid}")
    return {"answer": answer, "item": item, "sceneStatus": record["stateValidation"]["status"],
            "checkErrors": fields["checkErrors"], "stateValidationSummary": fields["stateValidationSummary"],
            **report}


def _state_review_config(settings: Any) -> dict[str, Any]:
    """RC4 E4a (owner decision U-E4-3 (d), 2026-11-18): what the page needs to offer review answers: whether the answer
    route is on here (the v4 path), whether ``accept_staged`` can be taken (the v2 readers), and the rules an owner can
    never accept (``rc3_state_v2.NOT_ACCEPTABLE``, OD-1/M97), served from the engine so the page copies no list. The
    list is read through ``rc3_state_review.not_acceptable`` (D-12: the review module is the only way to the engine),
    and only when the route is on, so the engine never loads while it is off."""
    enabled = bool(settings.rc3_constrained_staging_v4_enabled)
    not_acceptable: list[str] = []
    if enabled:
        not_acceptable = rc3_state_review.not_acceptable()
    return {"enabled": enabled, "accept": enabled and bool(settings.rc3_state_v2_readers_enabled),
            "notAcceptable": not_acceptable}


def _age_variants_page_on(settings: Any) -> bool:
    """CC-12: the identity list's rule (``rc4_age_variants.page_on``), read where the config is answered."""
    from app.services import rc4_age_variants

    return rc4_age_variants.page_on(settings)


def _step3_effects(settings: Any) -> dict[str, bool]:
    """CC-14: the character-identity switches that are on (``True`` only; none is listed while off), with the Step 3
    records page on (the foundation and records switches); ``{}`` otherwise. Each is reported as it runs: the page says
    what an approval in Step 3 changes later, never what a switch would do if another were on."""
    if not (settings.rc3_step3_foundation_enabled and settings.rc3_step3_records_enabled):
        return {}
    switches = {
        "staleness": "rc4_step3_staleness_enabled",  # CC-3: later steps refuse a Direction made before a re-approval
        "voices": "rc4_record_voices_enabled",  # CC-7: the approved gender and life stage choose the voice
        "videoPlanLook": "rc4_video_plan_look_enabled",  # CC-6: the video plan describes people by their approved look
        "labels": "rc4_record_names_enabled",  # CC-11: an age word in the picture labels of one person at two ages
        "castIntegrity": "rc4_cast_integrity_enabled",  # CC-8: only the people placed in a shot are drawn in it
    }
    on = {name: True for name, switch in switches.items() if getattr(settings, switch) is True}
    # Review M-3: CC-8 leaves people out of a shot only with the shot spec on (``rc3_frame_generation``); without it the
    # page would say what does not happen.
    if settings.rc3_shot_spec_enabled is not True:
        return {name: True for name in on if name != "castIntegrity"}
    return on


@router.get("/config")
async def rc3_config(user: AuthenticatedUser) -> dict:
    """Audit P0.3 (UX-07): what this deployment runs, so the page reads one server-side switch
    instead of mirroring each one in a NEXT_PUBLIC flag."""
    settings = get_settings()
    return {
        "qualityProfile": settings.rc3_quality_profile,
        "reviewOverride": settings.rc3_review_override_enabled,
        # Always on since intent/1080-rc3-switches-are-too-many-to-set; still sent so an older page reads the same value.
        "workflowContract": True,
        "exportContract": settings.rc3_export_contract_enabled,
        "providerReadiness": settings.rc3_provider_readiness_enabled,
        "fidelityContract": settings.rc3_fidelity_contract_enabled,
        "shotSpec": settings.rc3_shot_spec_enabled,
        "identityAssets": settings.rc3_identity_assets_enabled,
        # Step 3 M0 (S3-001): the foundation switch, and S3-004 b only together with it.
        "step3Foundation": settings.rc3_step3_foundation_enabled,
        "step3SheetPromptGuard": settings.rc3_step3_foundation_enabled and settings.rc3_step3_sheet_prompt_guard_enabled,
        # S3-007 SW-1 (O-10): sheet image pinning is enforced only with the foundation switch on too.
        "step3SheetPin": settings.rc3_step3_foundation_enabled and settings.rc3_step3_sheet_pin_enforcement_enabled,
        # Stream G wave 1 (M1-9, S3-201): the character page on the Step 3 records, only with the foundation switch on too.
        "step3Records": settings.rc3_step3_foundation_enabled and settings.rc3_step3_records_enabled,
        # E-04c (E04B-D3): the Step 3 planning switch, so the page marks a direction started past the character
        # check and a storyboard whose characters changed since its direction. Sent only while on: off, the answer is
        # as before.
        **({"step3Planning": True} if settings.rc3_step3_planning_enabled else {}),
        # Merge of integration/rc4-redesign (owner decision 2026-11-24): sandbox's #1027 per-shot currency, off.
        "perShotCurrency": settings.rc3_per_shot_currency_enabled,
        "placeSets": settings.rc3_place_sets_enabled,
        # S3-302 (B-03): the room page in place of the three room panels.
        "roomRecords": settings.rc4_room_records_enabled,
        # C-12 (S3-202): character sheets drawn from approved Step 3 records, only with the records switch and the
        # foundation switch on too (the route it reads asks the opt-in list and the person as well).
        "sheetFromRecord": (settings.rc3_step3_foundation_enabled and settings.rc3_step3_records_enabled
                            and settings.rc4_sheet_from_record_enabled),
        # CC-1: the owner's picture pins on the character page, only with the records switch, the foundation switch and
        # the fact gate (review L-3: without the gate no shot waits for a pin, so the page would say what is not so).
        **({"picturePins": True} if (settings.rc3_step3_foundation_enabled and settings.rc3_step3_records_enabled
                                     and settings.rc4_picture_pins_enabled and settings.rc4_fact_gate_enabled)
           else {}),
        # CC-2: the owner's crops of a pinned picture, only where the pins show and the identity crops are used.
        **({"approvedCrops": True} if (settings.rc3_step3_foundation_enabled and settings.rc3_step3_records_enabled
                                       and settings.rc4_picture_pins_enabled and settings.rc4_fact_gate_enabled
                                       and settings.rc4_approved_crops_enabled
                                       and settings.rc3_identity_assets_enabled)
           else {}),
        # CC-14: which of the other character-identity switches run, so the Step 3 page says in plain words what an
        # approval there changes later. Only where the Step 3 records page shows, and only the switches that are on; sent
        # only while one is: off, the answer is as before.
        **({"step3Effects": effects} if (effects := _step3_effects(settings)) else {}),
        # CC-5 (D-CC-1): the owner may add outfits to an age on the Step 3 page, and approval asks for the fields a drawing
        # needs. Only where the Step 3 records page shows; sent only while on: off, the answer is as before.
        **({"outfitStates": True} if (settings.rc3_step3_foundation_enabled and settings.rc3_step3_records_enabled
                                      and settings.rc4_step3_outfit_states_enabled) else {}),
        # CC-12 (D-CC-2): a variant's sheet is anchored on its record's base, read with the page's run; only where the
        # Step 3 records can be read (the package); sent only while on, by the identity list's own rule (review L-3).
        **({"ageVariants": True} if _age_variants_page_on(settings) else {}),
        # Slice 4: the render contract (05 rewritten from the Direction), only with the fact gate; sent only while on.
        **({"renderContract": True} if settings.rc4_fact_gate_enabled and settings.rc4_render_contract_enabled
           else {}),
        # Slice 6: fact synchronisation (what was made from an older approved version), only with the fact gate; sent
        # only while on.
        **({"factSync": True} if settings.rc4_fact_gate_enabled and settings.rc4_fact_sync_enabled else {}),
        "durationPlanner": settings.rc3_duration_planner_enabled,
        "voiceIdentity": settings.rc3_voice_bible_enabled and settings.rc3_voice_identity_enabled,
        # VS-8: one Voice Bible profile per life stage.
        "voiceStages": settings.rc3_voice_bible_enabled and settings.rc3_voice_stages_enabled,
        "progress": settings.rc3_progress_enabled,
        "seriesAssets": settings.rc3_series_assets_enabled,
        # #1071: a sheet redraw after a text change edits the current picture.
        "sheetEditRedraw": True,
        "voiceDelivery": settings.rc3_voice_delivery_enabled,
        "stateReview": _state_review_config(settings),
        # #1059: the advisory meaning review beside the script approval.
        "semanticReview": True,
        # #1072: the script editor offers correction-category chips.
        "correctionSignals": True,
        # R-1: the storyboard offers "redraw from here, in order" only where frames are drawn in order.
        "sequentialKeyframes": settings.rc3_sequential_keyframes_enabled,
        # R-2: a redraw is sent its neighbours, so the page holds a redraw while a neighbour is being drawn.
        "neighbourRedraw": settings.rc3_neighbour_redraw_enabled,
        # Owner decision R3: what Make again and Re-voice may cost, from the rates the server books and reserves.
        "clipCost": clip_cost(settings),
    }


def clip_cost(settings: Any) -> dict[str, Any]:
    """Owner decision R3 (2026-11-18): the rates the page estimates a clip action with.

    ``usdPerSec`` is the per-second rate the budget reserves for a Seedance render. A shot with a lip-synced line
    takes up to ``dialogueRenders`` renders (the first, the regenerations, and the closed-mouth render when that
    fallback is on). Voice is ``ttsUsdPerChar`` per character of a new take and ``sttUsdPerHour`` for the checks."""
    renders = 1 + settings.lipsync_max_regenerations
    if settings.rc3_closed_mouth_fallback_enabled:
        renders += 1
    return {
        "usdPerSec": settings.rc3_clip_reserve_usd_per_sec,
        "dialogueRenders": renders,
        "ttsUsdPerChar": settings.elevenlabs_cost_per_char,
        "sttUsdPerHour": settings.elevenlabs_stt_usd_per_hour,
    }


# --- RC4 E4c: the continuity rules, read only (owner decisions U-E4c-1 to U-E4c-7, 2026-11-18) ------------------------

CONTINUITY_HISTORY_LIMIT = 20
_AGGREGATE_VIEW = ("labelled", "falseAlarms", "rate", "readyFor", "sources", "countFrom")


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def continuity_rules_view(record: Any, aggregates: Mapping[str, Any], history: list[Any]) -> dict[str, Any]:
    """RC4 E4c: what the admin's "Continuity rules" tab shows, from the stored enforcement record, the stored per-rule
    aggregates and the record's history. Read only: nothing is written, and a record that cannot be read in full is
    reported ``invalid`` and never passed through or repaired (every rule then shows at S2, as a direction job treats it,
    PE-10). Only the demotable rules are listed, each with its stage; the rules that always need an answer are listed
    by ID. No label, operator name, digest or project ID is returned."""
    status_, revision, updated, stages, entries = "missing", None, None, {}, {}
    if record is not None:
        try:
            stages = cal.validate_record(record)
            status_, revision, updated, entries = "ok", record["revision"], record["updatedAt"], record["rules"]
        except cal.EnforcementError:
            status_ = "invalid"
            stored = record.get("revision") if isinstance(record, Mapping) else None
            revision = stored if isinstance(stored, int) and not isinstance(stored, bool) else None
    rules = []
    for rule in sorted(cal.DEMOTABLE):
        entry = entries.get(rule) if isinstance(entries.get(rule), Mapping) else {}
        aggregate = aggregates.get(rule)
        rules.append({
            "ruleId": rule, "stage": stages.get(rule, cal.S2),
            "since": _text(entry.get("since")), "reason": _text(entry.get("reason")),
            "countFrom": _text(entry.get("countFrom")),
            "aggregate": {k: aggregate.get(k) for k in _AGGREGATE_VIEW} if isinstance(aggregate, Mapping) else None,
        })
    entries_out = []
    for entry in history[:CONTINUITY_HISTORY_LIMIT]:
        if not isinstance(entry, Mapping):
            continue
        by = entry.get("by") if isinstance(entry.get("by"), Mapping) else {}
        changes = [{"rule": _text(c.get("rule")), "from": _text(c.get("from")), "to": _text(c.get("to"))}
                   for c in entry.get("changes") or [] if isinstance(c, Mapping)]
        revision_ = entry.get("revision")
        entries_out.append({"revision": revision_ if isinstance(revision_, int) and not isinstance(revision_, bool) else None,
                            "at": _text(entry.get("at")), "command": _text(entry.get("command")),
                            "by": {"uid": _text(by.get("uid"))}, "changes": changes})
    return {"record": {"status": status_, "revision": revision, "updatedAt": _text(updated)},
            "threshold": {"rate": float(cal.THRESHOLD), "strictlyAbove": True, "minLabels": cal.MIN_LABELS},
            "rules": rules, "alwaysGating": sorted(cal.NEVER_DEMOTED),
            "lastChange": entries_out[0]["at"] if entries_out else None, "history": entries_out}


@router.get("/continuity-rules")
async def rc3_continuity_rules(user: AuthenticatedUser) -> dict:
    """RC4 E4c (U-E4c-1, U-E4c-3, U-E4c-6): the continuity rules' stages and calibration, for admins, read only. It
    exists only where the v4 path is on (404 ``not_found`` otherwise, and the tab hides). The calibration script stays
    the only writer."""
    if (getattr(user, "role", None) or "") != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail={"code": "forbidden", "message": "Only an admin can see the continuity rules"})
    if not get_settings().rc3_constrained_staging_v4_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "Continuity rules are not enabled here",
                                    "errors": []})
    service = get_rc3_run_service()
    record = await service.get_continuity_enforcement()
    aggregates = await service.list_continuity_aggregates()
    history = await service.list_continuity_history(CONTINUITY_HISTORY_LIMIT)
    return continuity_rules_view(record, aggregates, history)

