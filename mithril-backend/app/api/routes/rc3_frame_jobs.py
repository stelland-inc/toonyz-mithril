"""RC3 frame job API endpoints (#982): draw or redraw one shot first frame.

Additive test lane. The result is the frame doc
`.../storyboards/{storyboardId}/frames/{shotId}`, which the frontend reads through Firestore.
"""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import (
    SeriesCheckedRoute,
    require_project_access,
    require_series_of_project_access,
)
from app.api.rc3_spend import enforce_spend
from app.config import get_settings
from app.core.rc3_storyboard import Rc3FrameRestoreError
from app.models.job import (
    JobError,
    JobSubmitResponse,
    JobType,
    Rc3FrameFactsAcceptRequest,
    Rc3FrameJobStatusResponse,
    Rc3FrameJobSubmitRequest,
    Rc3FrameRestoreRequest,
    Rc3FrameRestoreResponse,
    Rc3FramesReadinessRequest,
    Rc3FramesStartRequest,
)
from app.services import picture_price, rc3_keyframe_start, rc4_cast_gate, rc4_step3_staleness
from app.services.firestore import (
    Rc3StoryboardRefused,
    get_job_queue_service,
    get_rc3_run_service,
)
from app.workers.tasks import process_rc3_frame_job

logger = logging.getLogger(__name__)

# Phase 0 P0C-SW-2: the job submit checks the project's series too (its job reads that series); a link changed after
# the check is the series' shared 403 (P0-4i, SR-30).
router = APIRouter(prefix="/rc3-frame-jobs", tags=["rc3-frame-jobs"], route_class=SeriesCheckedRoute)


async def _get_owned_job(job_id: str, user: AuthenticatedUser):
    job = await get_job_queue_service().get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )
    if job.type != JobType.RC3_FRAME:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not an RC3 frame job",
        )
    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )
    return job


def _draw_error(refused: Rc3StoryboardRefused) -> HTTPException:
    """A refused draw: 409 for a state that can change, 404 for something that does not exist."""
    code = (
        status.HTTP_409_CONFLICT
        if refused.reason in (
            "storyboard_not_ready",
            "frame_drawing",
            "frame_drawn",  # a first drawing of a shot that has its picture
            "shot_held",  # the fact gate holds this shot
            "neighbour_drawing",
            "shot_input_changed",
            "script_changed",
            "sheets_changed",
            "step3_changed",  # CC-3
            "staging_not_approved",  # stage 2F
            "direction_changed",
            # R0.2 / R0.3: the draw would lose its staging, or use the wrong background.
            "staging_stale",
            "background_binding",
        )
        else status.HTTP_404_NOT_FOUND
    )
    # Phase A review M-3: CC-3's refusal as {code, message}, every other as before.
    return HTTPException(status_code=code, detail=rc4_step3_staleness.http_detail(refused.reason, str(refused)))


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_rc3_frame_job(
    request: Rc3FrameJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Submit an RC3 frame job (draw or redraw one shot)."""
    logger.info(
        f"[RC3-FRAME-API] Received job for project: {request.project_id}, "
        f"run: {request.run_id}, storyboard: {request.storyboard_id}, "
        f"shot: {request.shot_id}, user: {user.uid}"
    )

    await require_project_access(request.project_id, user)  # Phase 0 P0-4e (SR-16)
    await require_series_of_project_access(request.project_id, user)  # Phase 0 P0C-SW-2: the job reads its series
    await picture_price.use_project_model(request.project_id)

    if get_settings().rc4_fact_gate_enabled or rc4_cast_gate.enabled():
        try:
            await rc3_keyframe_start.refuse_held(get_rc3_run_service(), request.project_id, request.run_id,
                                                 request.direction_id, request.storyboard_id, request.shot_id)
        except Rc3StoryboardRefused as refused:
            raise _draw_error(refused) from refused

    # "Redraw from here" asks for every picture its chain will draw, not for one.
    count = (await rc3_keyframe_start.redraw_count(get_rc3_run_service(), request.project_id, request.run_id,
                                                   request.direction_id, request.storyboard_id, request.shot_id)
             if request.redraw_following and get_settings().rc3_sequential_keyframes_enabled else 1)
    await enforce_spend(user.uid, "rc3_frame", *([{"count": count}] if count > 1 else []))

    try:
        job = await get_job_queue_service().create_rc3_frame_job(request, user.uid)
    except Rc3StoryboardRefused as refused:
        raise _draw_error(refused) from refused

    async def enqueue(job_id: str) -> None:
        await process_rc3_frame_job.kiq(job_id)

    ids = (request.project_id, request.run_id, request.direction_id, request.storyboard_id)
    if await rc3_keyframe_start.enqueue_or_end(get_job_queue_service(), get_rc3_run_service(), ids, request.shot_id,
                                               job.id, enqueue) is not None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="The drawing could not be started. Nothing was drawn or charged; try again.")
    logger.info(f"[RC3-FRAME-API] Job {job.id} queued")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.post("/readiness")
async def rc3_frames_readiness(request: Rc3FramesReadinessRequest, user: AuthenticatedUser) -> dict:
    """Which shots of a storyboard can be drawn now (ready, held with the reasons, drawn, being drawn) and the price of
    drawing the ready ones. Reads only: no job, no model call, no cost."""
    await require_project_access(request.project_id, user)
    await require_series_of_project_access(request.project_id, user)
    await picture_price.use_project_model(request.project_id)
    try:
        return await rc3_keyframe_start.readiness(
            get_job_queue_service(), get_rc3_run_service(), request.project_id, request.run_id, request.direction_id,
            request.storyboard_id)
    except Rc3StoryboardRefused as refused:
        raise _draw_error(refused) from refused


@router.post("/start")
async def start_rc3_frames(request: Rc3FramesStartRequest, user: AuthenticatedUser) -> dict:
    """Draw the first frames of the shots the person confirmed, from the storyboard text they saw. The one way keyframes
    are started for a storyboard: nothing else queues them. 409 ``readiness_changed`` (with the readiness now) when the
    text changed or a confirmed shot is no longer ready; 402 when the balance does not cover them; both before any job.
    A shot that has its picture, or is being drawn, is skipped, so asking twice draws once."""
    await require_project_access(request.project_id, user)
    await require_series_of_project_access(request.project_id, user)
    await picture_price.use_project_model(request.project_id)

    async def pay(count: int) -> None:
        await enforce_spend(user.uid, "rc3_frame", {"count": count})

    async def enqueue(job_id: str) -> None:
        await process_rc3_frame_job.kiq(job_id)

    try:
        result = await rc3_keyframe_start.start(
            get_job_queue_service(), get_rc3_run_service(), user.uid, request.project_id, request.run_id,
            request.direction_id, request.storyboard_id, request.storyboard_digest, request.shot_ids,
            pay=pay, enqueue=enqueue)
    except rc3_keyframe_start.ReadinessChanged as changed:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail={"code": rc3_keyframe_start.READINESS_CHANGED, "message": str(changed),
                                    "readiness": changed.readiness}) from changed
    except Rc3StoryboardRefused as refused:
        raise _draw_error(refused) from refused
    logger.info(f"[RC3-FRAME-API] {user.uid} started {len(result['queued'])} keyframes of storyboard "
                f"{request.storyboard_id}; {len(result['waiting'])} wait their turn, {len(result['skipped'])} skipped, "
                f"{len(result['failed'])} failed")
    return result


_RESTORE_STATUS = {
    "direction_not_found": status.HTTP_404_NOT_FOUND,
    "storyboard_not_found": status.HTTP_404_NOT_FOUND,
    "shot_not_found": status.HTTP_404_NOT_FOUND,
    "storyboard_not_ready": status.HTTP_409_CONFLICT,
    "script_changed": status.HTTP_409_CONFLICT,
    "sheets_changed": status.HTTP_409_CONFLICT,
    "step3_changed": status.HTTP_409_CONFLICT,  # CC-3
    "staging_not_approved": status.HTTP_409_CONFLICT,  # stage 2F
    "direction_changed": status.HTTP_409_CONFLICT,
    "frame_busy": status.HTTP_409_CONFLICT,
    "frame_changed": status.HTTP_409_CONFLICT,
}


def _restore_error(code: str, message: str = "") -> HTTPException:
    """422 unless the code has its own status. ``detail`` is ``{code, message}``."""
    return HTTPException(
        status_code=_RESTORE_STATUS.get(code, 422),
        detail={"code": code, "message": message or code},
    )


@router.post("/restore", response_model=Rc3FrameRestoreResponse)
async def restore_rc3_frame(
    request: Rc3FrameRestoreRequest,
    user: AuthenticatedUser,
) -> Rc3FrameRestoreResponse:
    """Swap an earlier first frame back in for the current one (#1019).

    Synchronous: one Firestore transaction. No job, credits, model call or S3 access.
    """
    await require_project_access(request.project_id, user)  # Phase 0 P0-4e (SR-16)
    logger.info(
        f"[RC3-FRAME-API] Restore {request.image_key} for shot: {request.shot_id}, "
        f"storyboard: {request.storyboard_id}, user: {user.uid}"
    )
    try:
        image_key = await get_rc3_run_service().restore_frame(
            request.project_id,
            request.run_id,
            request.direction_id,
            request.storyboard_id,
            request.shot_id,
            request.image_key,
            request.base_image_key,
        )
    except Rc3StoryboardRefused as refused:
        raise _restore_error(refused.reason, str(refused)) from refused
    except Rc3FrameRestoreError as refused:
        raise _restore_error(refused.code, str(refused)) from refused
    return Rc3FrameRestoreResponse(image_key=image_key)


_ACCEPT_STATUS = {"not_found": status.HTTP_404_NOT_FOUND, "picture_changed": status.HTTP_409_CONFLICT,
                  "not_waiting": status.HTTP_409_CONFLICT, "reason_required": 422}


def _accept_error(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=_ACCEPT_STATUS.get(code, 422),
                         detail={"code": code, "message": message, "errors": []})


@router.post("/accept-facts")
async def accept_rc3_frame_facts(request: Rc3FrameFactsAcceptRequest, user: AuthenticatedUser) -> dict:
    """Fact authority, Slice 5 (S5-5): the owner accepts, with a reason, a keyframe that failed its hard fact checks
    after the redraws allowed (or of a kind not yet calibrated), as it is. Recorded on that very picture and its render
    contract (``visualFacts.ownerAccepted``, with who and why): the clip may then start from it, and a later picture of
    the shot is never covered. The project's owner or an admin (``require_project_access``, as Slice 3's camera side);
    only with ``rc4_visual_facts_enabled`` (404 otherwise). No model call, no cost.
    """
    await require_project_access(request.project_id, user)  # Phase 0 P0-4e (SR-16)
    from app.core import rc4_visual_facts as vf

    service = get_rc3_run_service()
    if not get_settings().rc4_visual_facts_enabled:
        raise _accept_error("not_found", "Fact checks of pictures are not enabled here")
    by = f"user:{user.uid}"  # the owner or an admin (review 8: not labelled owner)
    at = datetime.now(UTC).isoformat()

    def decide(frame: dict | None) -> dict:
        if not frame:
            raise vf.AcceptRefused("not_found", f"Shot {request.shot_id} has no picture")
        return {"visualFacts": {"ownerAccepted": vf.acceptance(frame, image_key=request.image_key,
                                                               reason=request.reason, by=by, at=at)}}

    try:
        written = await service.transact_frame(
            request.project_id, request.run_id, request.direction_id, request.storyboard_id, request.shot_id, decide)
    except vf.AcceptRefused as refused:
        raise _accept_error(refused.code, str(refused)) from refused
    logger.info(f"[RC3-FRAME-API] {request.shot_id}: picture accepted against its fact checks by {user.uid}")
    return {"ownerAccepted": (written or {}).get("visualFacts", {}).get("ownerAccepted")}


@router.get("/{job_id}/status", response_model=Rc3FrameJobStatusResponse)
async def get_rc3_frame_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> Rc3FrameJobStatusResponse:
    """Get the current status of an RC3 frame job."""
    job = await _get_owned_job(job_id, user)

    error = None
    if job.error_code:
        error = JobError(
            code=job.error_code,
            message=job.error_message or "Unknown error",
            retryable=job.error_retryable or False,
        )

    return Rc3FrameJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        run_id=job.rc3_run_id or "",
        direction_id=job.rc3_direction_id or "",
        storyboard_id=job.rc3_storyboard_id or "",
        shot_id=job.rc3_shot_id or "",
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_rc3_frame_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of an RC3 frame job."""
    job = await _get_owned_job(job_id, user)

    cancelled = await get_job_queue_service().mark_cancellation_requested(job_id)
    if not cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {job_id} cannot be cancelled (status: {job.status.value})",
        )

    logger.info(f"Cancellation requested for RC3 frame job {job_id} by user {user.uid}")
    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }
