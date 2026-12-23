"""RC3 finished video API endpoints (#1186): find the cuts of an uploaded video, and save the cuts a person fixed.

Only with ``rc3_video_storyboard_enabled`` and for a project that turned it on (``videoStoryboard``); else 404. The
result is ``finishedVideo`` on the direction, and progress is the job, both of which the frontend reads through
Firestore.
"""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import (
    SeriesCheckedRoute,
    accessible_project,
    require_series_of_project_access,
)
from app.api.video_job_access import VideoJobRefused, check_source
from app.config import get_settings
from app.core.finished_video import check_cuts
from app.models.job import (
    JobSubmitResponse,
    Rc3FinishedVideoCutsRequest,
    Rc3FinishedVideoJobSubmitRequest,
)
from app.services.firestore import get_job_queue_service, get_rc3_run_service
from app.services.rc3_running_guard import create_once, refuse_if_running
from app.workers.tasks import process_rc3_finished_video_job

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/rc3-finished-video-jobs", tags=["rc3-finished-video-jobs"], route_class=SeriesCheckedRoute
)


async def _check_project(project_id: str, user: AuthenticatedUser) -> None:
    """404 with the service switch off; 403 unless ``user`` owns the project (or is an admin); 404 unless the project
    turned this on; 403 unless ``user`` may use its series."""
    off = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    if not get_settings().rc3_video_storyboard_enabled:
        raise off
    project = await accessible_project(project_id, user)
    if project.get("videoStoryboard") is not True:
        raise off
    await require_series_of_project_access(project_id, user)


def _refuse(code: int, name: str, message: str) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": name, "message": message})


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_rc3_finished_video_job(
    request: Rc3FinishedVideoJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Find the cuts of one uploaded video for an approved direction. No spend check: CPU only (D5)."""
    await _check_project(request.project_id, user)
    try:
        await check_source(user, request.project_id, request.s3_video_url)
    except VideoJobRefused as refused:
        raise _refuse(status.HTTP_403_FORBIDDEN, "forbidden", str(refused)) from None

    direction = await get_rc3_run_service().get_direction(
        request.project_id, request.run_id, request.direction_id
    ) or {}
    digest = direction.get("directionDigest")
    approved = (direction.get("approval") or {}).get("directionDigest")
    if not direction.get("direction") or not digest or approved != digest:
        raise _refuse(
            status.HTTP_409_CONFLICT, "direction_not_approved", "The direction is not approved (or changed since)"
        )

    target = {"rc3_direction_id": request.direction_id}
    await refuse_if_running(request.project_id, "rc3_finished_video", target)
    job = await create_once(
        request.project_id,
        "rc3_finished_video",
        target,
        lambda: get_job_queue_service().create_rc3_finished_video_job(request, user.uid),
    )
    await process_rc3_finished_video_job.kiq(job.id, request.s3_video_url)
    logger.info(f"[RC3-FINISHED-VIDEO-API] Job {job.id} queued")

    return JobSubmitResponse(job_id=job.id, status=job.status, created_at=job.created_at)


@router.put("/cuts")
async def save_rc3_finished_video_cuts(
    request: Rc3FinishedVideoCutsRequest,
    user: AuthenticatedUser,
) -> dict:
    """Save the cuts (and chosen frames) a person fixed. The last save on the same video wins (D14)."""
    await _check_project(request.project_id, user)

    def decide(direction: dict | None) -> dict:
        video = (direction or {}).get("finishedVideo") or {}
        if video.get("jobId") != request.job_id:
            raise _refuse(status.HTTP_409_CONFLICT, "video_replaced", "The video was replaced. Reload the page.")
        shots = (direction.get("direction") or {}).get("shots") or []
        try:
            check_cuts(request.cuts, len(shots), video["durationSec"])
        except ValueError as exc:
            raise _refuse(status.HTTP_400_BAD_REQUEST, "invalid_cuts", str(exc)) from None
        if not set(request.guessed_cuts) <= set(request.cuts):
            raise _refuse(status.HTTP_400_BAD_REQUEST, "invalid_cuts", "A guessed cut is not one of the cuts.")
        saved = {
            **video,
            "cuts": request.cuts,
            "guessedCuts": request.guessed_cuts,
            "editedAt": datetime.now(UTC).isoformat(),
        }
        if request.picks is not None:  # absent keeps the chosen frames
            if not set(request.picks) <= {shot.get("shot_id") for shot in shots}:
                raise _refuse(status.HTTP_400_BAD_REQUEST, "invalid_picks", "A chosen frame names no shot.")
            saved["picks"] = request.picks
        return {"finishedVideo": saved}

    return await get_rc3_run_service().transact_direction(
        request.project_id, request.run_id, request.direction_id, decide
    )
