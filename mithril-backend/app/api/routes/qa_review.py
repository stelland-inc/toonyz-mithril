"""Human QA review decision endpoint (#682) + regenerate (#696).

Additive-only companion to the Path B judge gates (#672-677): judges write
verdicts to job_queue/{job_id}/eval_scores/judge_{gate}; this module lets a
human reviewer persist their acknowledge/regenerate/release decision to the
mirror-image job_queue/{job_id}/human_review/{gate} subcollection so the
QA Loop review UI has somewhere to write.

/regenerate/preview and /regenerate turn a recorded 'regenerate_requested'
decision into an actual re-run for the two gates wired in
`app.core.qa_regenerate` — see that module's docstring for which gates, why
only those two, and the persist_result=False guard on gate 4.

Phase 0 P0-4h (SR-27): every route here reads the job named in the request (the one read that finds its project) and
checks that project (``require_project_access``'s rule: its owner, or an admin by ``mithrilUsers``) before it reads
anything else of the job, writes, queues or spends. A missing, malformed or project-less job gets the same refusal as
another user's. A job reached through the checked one (the earlier re-run, the re-run to promote) and the source text a
re-run copies must be on the same project. A re-run honours the Pipeline A freeze its submit routes apply.
"""

import logging
import re
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser, CurrentUser
from app.api.pipeline_a import FROZEN_MESSAGE, PIPELINE_A_TYPES
from app.api.rc3_access import accessible_project
from app.api.video_key_access import key_access
from app.config import get_settings
from app.core.qa_regenerate import (
    GATE_JOB_TYPE,
    MAX_REGEN_ATTEMPTS,
    check_eligibility,
    estimate_regen_cost_usd,
)
from app.models.job import (
    HumanReviewResponse,
    HumanReviewSubmitRequest,
    PromoteRegenerationRequest,
    PromoteRegenerationResponse,
    PropDesignSheetJobSubmitRequest,
    RegeneratePreviewRequest,
    RegeneratePreviewResponse,
    RegenerateRequest,
    RegenerateResponse,
    StoryAdaptationJobSubmitRequest,
)
from app.services.firestore import get_job_queue_service
from app.services.s3 import download_text_object

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/qa-review", tags=["qa-review"])

# A job ID as the server makes them: one Firestore path segment.
_JOB_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def _forbidden() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": "forbidden", "message": "Only the project's owner or an admin can do this"},
    )


async def _accessible_job(job_id: str, user: CurrentUser):
    """Phase 0 P0-4h (SR-27): the job and its project as stored, once the caller may use that project; else 403. The
    job is read once and every later step uses this read, so the job checked is the job used."""
    if not (isinstance(job_id, str) and _JOB_ID.fullmatch(job_id)):
        raise _forbidden()
    job = await get_job_queue_service().get_job(job_id)
    if job is None:
        raise _forbidden()
    project = await accessible_project(job.project_id, user)
    return job, project


def _require_same_project(other, job) -> None:
    """403 when a job reached through the checked ``job`` (from its review) is on another project."""
    if other is not None and other.project_id != job.project_id:
        raise _forbidden()


@router.post("/submit", response_model=HumanReviewResponse)
async def submit_human_review(
    request: HumanReviewSubmitRequest,
    user: AuthenticatedUser,
) -> HumanReviewResponse:
    """Persist a human reviewer's decision for one QA gate on a job."""
    await _accessible_job(request.job_id, user)  # Phase 0 P0-4h (SR-27)
    reviewed_at = datetime.now(timezone.utc).isoformat()

    review_doc = {
        "gate": request.gate,
        "decision": request.decision,
        "reviewer_user_id": user.uid,
        "reviewer_note": request.reviewer_note,
        "reviewed_at": reviewed_at,
    }

    try:
        service = get_job_queue_service()
        await service.write_human_review(request.job_id, request.gate, review_doc)
    except Exception as e:
        import traceback
        logger.error(f"Failed to write human review: {type(e).__name__}: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(
            status_code=502,
            detail=f"Failed to write human review: {type(e).__name__}: {e}",
        )

    return HumanReviewResponse(
        job_id=request.job_id,
        gate=request.gate,
        decision=request.decision,
        reviewed_at=reviewed_at,
    )


async def _resolve_eligibility(job_id: str, job, gate: str):
    """Shared I/O for preview + regenerate: for the flagged job (already read and
    checked by ``_accessible_job``), load its human_review doc and (if a prior
    regen exists) that regen job's current status, then run the pure eligibility
    check against them.

    Returns (human_review_doc, eligibility).
    """
    service = get_job_queue_service()

    review_doc = await service.get_human_review(job_id, gate) or {}
    attempt_count = int(review_doc.get("regeneration_attempt_count") or 0)

    in_flight_status = None
    prior_regen_job_id = review_doc.get("regeneration_job_id")
    if prior_regen_job_id:
        prior_job = await service.get_job(prior_regen_job_id)
        _require_same_project(prior_job, job)  # Phase 0 P0-4h (SR-27)
        if prior_job:
            in_flight_status = prior_job.status.value

    eligibility = check_eligibility(
        gate=gate,
        job_type=job.type.value,
        attempt_count=attempt_count,
        in_flight_job_status=in_flight_status,
    )
    return review_doc, eligibility


@router.post("/regenerate/preview", response_model=RegeneratePreviewResponse)
async def preview_regenerate(
    request: RegeneratePreviewRequest,
    user: AuthenticatedUser,
) -> RegeneratePreviewResponse:
    """Read-only: eligibility + estimated cost, shown before the confirm click."""
    job, _project = await _accessible_job(request.job_id, user)  # Phase 0 P0-4h (SR-27)
    _review_doc, eligibility = await _resolve_eligibility(request.job_id, job, request.gate)

    settings = get_settings()
    estimated_cost = estimate_regen_cost_usd(
        gate=request.gate,
        provider_id=job.provider_id,
        story_adaptation_model=settings.story_adaptation_llm_model,
    )

    return RegeneratePreviewResponse(
        job_id=request.job_id,
        gate=request.gate,
        eligible=eligibility.eligible,
        reason=eligibility.reason,
        estimated_cost_usd=estimated_cost,
        cost_is_estimate=request.gate == "gate4_story_adaptation_break",
        attempt_number=eligibility.attempt_number,
        max_attempts=MAX_REGEN_ATTEMPTS,
    )


@router.post("/regenerate", response_model=RegenerateResponse)
async def regenerate(
    request: RegenerateRequest,
    user: AuthenticatedUser,
) -> RegenerateResponse:
    """Enqueue an actual re-run of the flagged unit for one QA gate (#696).

    Only a human hitting this endpoint can trigger it — no judge or gate code
    path calls this. Re-validates eligibility server-side (the preview call is
    advisory only; a second tab or a stale UI can't bypass the in-flight lock
    or attempt cap).
    """
    job, project = await _accessible_job(request.job_id, user)  # Phase 0 P0-4h (SR-27)
    # The Pipeline A freeze the prop-design and story-adaptation submit routes apply (``pipeline_a_guard``), on the
    # project just checked.
    if get_settings().pipeline_a_frozen and project.get("projectType") in PIPELINE_A_TYPES:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail={"code": "pipeline_a_frozen", "message": FROZEN_MESSAGE},
        )
    _review_doc, eligibility = await _resolve_eligibility(request.job_id, job, request.gate)
    if not eligibility.eligible:
        raise HTTPException(status_code=409, detail=eligibility.reason)

    service = get_job_queue_service()
    requested_at = datetime.now(timezone.utc).isoformat()

    try:
        if request.gate == "gate7_prop_style_identity":
            from app.workers.tasks import process_prop_design_sheet_job

            submit_request = PropDesignSheetJobSubmitRequest(
                project_id=job.project_id,
                prop_id=job.prop_id or "",
                prop_name=job.prop_name or "",
                category=job.prop_category or "object",
                prompt=job.prompt,
                reference_urls=job.reference_urls,
                aspect_ratio=job.aspect_ratio or "1:1",
                provider=job.provider_id or "wavespeed_gpt_image_2",
                run_id=job.run_id,
                style_anchor_urls=job.style_anchors_used,
                identity_anchor_urls=job.identity_anchors_used,
                style_rules=job.style_rules,
                max_style_retries=job.max_style_retries,
            )
            new_job = await service.create_prop_design_sheet_job(submit_request, user.uid)
            await process_prop_design_sheet_job.kiq(new_job.id, None)

        elif request.gate == "gate4_story_adaptation_break":
            from app.workers.tasks import process_story_adaptation_job

            if not job.story_adaptation_text_s3_key:
                raise HTTPException(
                    status_code=422,
                    detail="Source text not found for this job (missing "
                    "story_adaptation_text_s3_key)",
                )
            # Phase 0 P0-4h (SR-27): only the checked project's own source text is copied into the re-run.
            if key_access(job.story_adaptation_text_s3_key) != ("project", job.project_id):
                raise _forbidden()
            source_text = await download_text_object(job.story_adaptation_text_s3_key)

            submit_request = StoryAdaptationJobSubmitRequest(
                project_id=job.project_id,
                text=source_text,
                part_index=job.part_index,
                genre_hint=job.genre_hint or "",
                target_duration=job.target_duration or "5분",
                custom_instruction=job.custom_instruction or "",
                adaptation_mode=job.story_adaptation_mode or "animation",
                location_entities=[],  # not persisted on the job doc — best-effort regen
                skip_rag=job.skip_rag or False,
                # Keep the original job's provider so the rerun is comparable (#860)
                llm_provider=job.llm_provider,
                persist_result=False,  # never silently overwrite production output (#566 unbuilt)
            )
            new_job = await service.create_story_adaptation_job(submit_request, user.uid)
            await process_story_adaptation_job.kiq(new_job.id, None)

        else:
            # Unreachable: check_eligibility already rejects unsupported gates.
            raise HTTPException(
                status_code=400, detail=f"Regenerate not wired for gate {request.gate!r}"
            )

    except HTTPException:
        raise
    except Exception as e:
        import traceback
        logger.error(f"Failed to enqueue regeneration: {type(e).__name__}: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(
            status_code=502,
            detail=f"Failed to enqueue regeneration: {type(e).__name__}: {e}",
        )

    await service.write_human_review(
        request.job_id,
        request.gate,
        {
            "regeneration_job_id": new_job.id,
            "regeneration_attempt_count": eligibility.attempt_number,
            "regeneration_requested_at": requested_at,
            "regeneration_requested_by": user.uid,
        },
    )

    logger.info(
        f"[QA_REGENERATE] gate={request.gate} job={request.job_id} "
        f"-> regen job={new_job.id} attempt={eligibility.attempt_number}"
    )

    return RegenerateResponse(
        job_id=request.job_id,
        gate=request.gate,
        regeneration_job_id=new_job.id,
        regeneration_job_type=GATE_JOB_TYPE[request.gate],
        attempt_number=eligibility.attempt_number,
        requested_at=requested_at,
    )


@router.post("/regenerate/promote", response_model=PromoteRegenerationResponse)
async def promote_regeneration(
    request: PromoteRegenerationRequest,
    user: AuthenticatedUser,
) -> PromoteRegenerationResponse:
    """Promote a completed gate4 regeneration into the authoritative adaptation (#696).

    Only safe because of the guard below: if any storyboard/i2v_storyboard job
    already exists for this project+part, the old adaptation has already been
    consumed downstream and promoting would silently invalidate it (#566 isn't
    built to handle that) — so promote is refused. Gate 7 doesn't need this
    endpoint: its regen already IS production the moment it completes.
    """
    if request.gate != "gate4_story_adaptation_break":
        raise HTTPException(
            status_code=400, detail=f"Promote is only wired for gate4, got {request.gate!r}"
        )

    job, _project = await _accessible_job(request.job_id, user)  # Phase 0 P0-4h (SR-27)
    service = get_job_queue_service()

    review_doc = await service.get_human_review(request.job_id, request.gate)
    regen_job_id = (review_doc or {}).get("regeneration_job_id")
    if not regen_job_id:
        raise HTTPException(
            status_code=409, detail="No regeneration has been requested for this job/gate"
        )

    regen_job = await service.get_job(regen_job_id)
    _require_same_project(regen_job, job)  # Phase 0 P0-4h (SR-27): never another project's adaptation
    regen_done = (
        regen_job and regen_job.status.value == "completed" and regen_job.story_adaptation_result
    )
    if not regen_done:
        raise HTTPException(
            status_code=409, detail="Regeneration job is not a completed adaptation yet"
        )

    part_index = job.part_index if job.part_index is not None else 0

    downstream_exists = await service.has_downstream_story_adaptation_jobs(
        job.project_id, part_index
    )
    if downstream_exists:
        raise HTTPException(
            status_code=409,
            detail=(
                "Downstream storyboard work already exists for this project/part — "
                "promoting would silently invalidate it. Not supported yet (see #566)."
            ),
        )

    try:
        await service.promote_story_adaptation_result(
            project_id=job.project_id,
            part_index=part_index,
            result=regen_job.story_adaptation_result,
            job_id=regen_job_id,
        )
    except Exception as e:
        import traceback
        logger.error(f"Failed to promote regeneration: {type(e).__name__}: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(
            status_code=502, detail=f"Failed to promote regeneration: {type(e).__name__}: {e}"
        )

    promoted_at = datetime.now(timezone.utc).isoformat()
    await service.write_human_review(
        request.job_id,
        request.gate,
        {
            "promoted_job_id": regen_job_id,
            "promoted_at": promoted_at,
            "promoted_by": user.uid,
        },
    )

    logger.info(
        f"[QA_REGENERATE] promoted gate=gate4 job={request.job_id} "
        f"regen={regen_job_id} part={part_index}"
    )

    return PromoteRegenerationResponse(
        job_id=request.job_id,
        gate=request.gate,
        regeneration_job_id=regen_job_id,
        part_index=part_index,
        promoted_at=promoted_at,
    )
