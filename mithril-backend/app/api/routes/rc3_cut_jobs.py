"""RC3 final-cut job API endpoints (#1017).

Additive test lane: nothing here touches A's concat route or the video-to-video assemble job.
The result is the cut doc `.../videoPlans/{planId}/cuts/{jobId}`, which the frontend reads
through Firestore.
"""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import (
    SeriesCheckedRoute,
    require_project_access,
    require_project_decider,
    require_series_of_project_access,
)
from app.api.rc3_spend import enforce_spend
from app.config import get_settings
from app.core import rc4_first_viewer as viewer_core
from app.models.job import (
    JobError,
    JobSubmitResponse,
    JobType,
    Rc3CutAcceptRequest,
    Rc3CutJobStatusResponse,
    Rc3CutJobSubmitRequest,
    Rc3TimelineSaveRequest,
)
from app.services import rc4_first_viewer, rc4_step3_staleness
from app.services.firestore import Rc3StoryboardRefused, get_job_queue_service, get_rc3_run_service
from app.workers.tasks import process_rc3_cut_job, process_rc4_first_viewer

logger = logging.getLogger(__name__)

# Phase 0 P0C-SW-2: the job submit checks the project's series too (its job reads that series); a link changed after
# the check is the series' shared 403 (P0-4i, SR-30).
router = APIRouter(prefix="/rc3-cut-jobs", tags=["rc3-cut-jobs"], route_class=SeriesCheckedRoute)


async def _get_project_job(job_id: str):
    """The cut job, whoever made it (#1105 R3). The caller's project access and decider checks come after."""
    job = await get_job_queue_service().get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )
    if job.type != JobType.RC3_CUT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not an RC3 cut job",
        )
    return job


async def _get_owned_job(job_id: str, user: AuthenticatedUser):
    job = await _get_project_job(job_id)
    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )
    return job


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_rc3_cut_job(
    request: Rc3CutJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Submit an RC3 final-cut export."""
    logger.info(
        f"[RC3-CUT-API] Received job for project: {request.project_id}, "
        f"plan: {request.plan_id}, clips: {len(request.clips)}, user: {user.uid}"
    )

    await require_project_access(request.project_id, user)  # Phase 0 P0-4e (SR-16)
    await require_series_of_project_access(request.project_id, user)  # Phase 0 P0C-SW-2: the job reads its series

    try:
        job = await get_job_queue_service().create_rc3_cut_job(request, user.uid)
    except Rc3StoryboardRefused as refused:
        # CC-3: a cut of a direction whose approved Step 3 records changed is a conflict, not a missing plan.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT if refused.reason in ("step3_changed", "storyboard_not_approved")
            else status.HTTP_404_NOT_FOUND,
            detail=rc4_step3_staleness.http_detail(refused.reason, str(refused)),  # Phase A review M-3
        ) from refused

    await process_rc3_cut_job.kiq(job.id)
    logger.info(f"[RC3-CUT-API] Job {job.id} queued")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=Rc3CutJobStatusResponse)
async def get_rc3_cut_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> Rc3CutJobStatusResponse:
    """Get the current status of an RC3 cut job."""
    job = await _get_owned_job(job_id, user)

    error = None
    if job.error_code:
        error = JobError(
            code=job.error_code,
            message=job.error_message or "Unknown error",
            retryable=job.error_retryable or False,
        )

    return Rc3CutJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        run_id=job.rc3_run_id or "",
        direction_id=job.rc3_direction_id or "",
        storyboard_id=job.rc3_storyboard_id or "",
        plan_id=job.rc3_plan_id or "",
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_rc3_cut_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of an RC3 cut job."""
    job = await _get_owned_job(job_id, user)

    cancelled = await get_job_queue_service().mark_cancellation_requested(job_id)
    if not cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {job_id} cannot be cancelled (status: {job.status.value})",
        )

    logger.info(f"Cancellation requested for RC3 cut job {job_id} by user {user.uid}")
    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }


@router.put("/timeline")
async def save_rc3_timeline(request: Rc3TimelineSaveRequest, user: AuthenticatedUser) -> dict:
    """Save the PD's Step 7 timeline and/or caption choice on its video plan (free: nothing is drawn, rendered or spoken).

    The export reads the clips the page sends, so this only keeps the edit across a reload. It replaces the whole
    ``timelineEdit`` field and nothing else on the plan.
    """
    await require_project_access(request.project_id, user)
    await require_series_of_project_access(request.project_id, user)
    runs = get_rc3_run_service()
    ids = (request.project_id, request.run_id, request.direction_id, request.storyboard_id, request.plan_id)
    if await runs.get_video_plan(*ids) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "plan_not_found", "message": "This video plan no longer exists. Reload the page."},
        )
    fields: dict = {}
    if request.timeline_edit is not None:
        fields["timelineEdit"] = request.timeline_edit.model_dump(mode="json", exclude_none=True)
    if request.captions_enabled is not None:
        fields["captionsEnabled"] = request.captions_enabled
    await runs.update_video_plan(*ids, fields)
    return {"saved": True}


@router.post("/{job_id}/accept")
async def accept_rc3_cut(job_id: str, request: Rc3CutAcceptRequest, user: AuthenticatedUser) -> dict:
    """Audit P0.4: make a cut the export check blocked the project's final video, with a reason.

    Recorded on the cut's manifest (``override {by, reason, at, codes}``). A cut that passed needs
    no acceptance, and a silent draft can never be the final video.
    """
    job = await _get_project_job(job_id)  # #1105 R3: the owner or an admin may accept a cut another user made
    await require_project_access(job.project_id, user)  # Phase 0 P0-4e (P4e-R-L2)
    await require_project_decider(job.project_id, user)
    runs = get_rc3_run_service()
    ids = (job.project_id, job.rc3_run_id or "", job.rc3_direction_id or "", job.rc3_storyboard_id or "",
           job.rc3_plan_id or "", job_id)
    cut = await runs.get_cut(*ids) or {}
    manifest = cut.get("manifest") or {}
    refusal = (
        "The cut is not finished" if cut.get("status") != "completed" or not cut.get("videoUrl")
        else "This cut has no export check" if not manifest
        else "A silent draft cannot be the final video" if manifest.get("verdict") == "draft"
        else "This cut passed the export check; it is already the final video"
        if manifest.get("verdict") == "pass" else None
    )
    if refusal:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=refusal)
    from app.services import rc4_fact_sync

    if rc4_fact_sync.enabled():
        # Slice 6 (S6-2): a cut whose clips were made before an approved fact changed is not the final video.
        stale = await rc4_fact_sync.accept_refusal(runs, ids[:4], ids[4], job_id, cut)
        if stale:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail={"code": rc4_fact_sync.sync.ACCEPT_REFUSED, "message": stale})
    override = {
        "by": user.uid,
        "reason": request.reason.strip(),
        "at": datetime.now(UTC).isoformat(),
        "codes": list(manifest.get("blocking") or []),
    }
    await runs.update_cut(*ids, {"manifest": {"override": override}})
    logger.info(f"[RC3-CUT-API] {job_id} accepted by {user.uid} despite {override['codes']}")
    return {"job_id": job_id, "accepted": True, "override": override}


@router.post("/{job_id}/first-viewer")
async def start_first_viewer(job_id: str, user: AuthenticatedUser) -> dict:
    """Have a finished cut watched by someone who does not know the story, and compare what they understood with the
    approved one. Paid: the page asked for a yes to the cost before it sent this. Nothing is made again."""
    if not get_settings().rc4_first_viewer_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    job = await _get_project_job(job_id)
    await require_project_access(job.project_id, user)
    await require_series_of_project_access(job.project_id, user)
    runs = get_rc3_run_service()
    ids = rc4_first_viewer.ids_of(job)
    try:
        read = await rc4_first_viewer.read_for(runs, job)  # what cannot be watched is refused before anything is paid
        await enforce_spend(user.uid, viewer_core.SPEND, {"duration_sec": read["length"]})
        look = await rc4_first_viewer.begin(runs, ids, user.uid)
    except rc4_first_viewer.ViewerRefused as err:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": err.code, "message": str(err)}) from err
    try:
        await process_rc4_first_viewer.kiq(job_id, look["id"], user.uid)
    except Exception as err:
        await rc4_first_viewer.finish(runs, ids, look["id"], {"status": rc4_first_viewer.FAILED, "error": "queue_failed"})
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail={"code": "queue_failed", "message": "The first viewer could not be started"}) from err
    return {"job_id": job_id, "look_id": look["id"], "status": rc4_first_viewer.RUNNING}
