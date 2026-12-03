"""GPU evaluator job management API endpoints (#868, WP2 of the AWS GPU eval lane).

In normal operation nothing calls `/submit` over HTTP — the pipeline handler that owns a
completed job chains the evaluator server-side by writing a PENDING gpu_eval job doc
(`create_gpu_eval_job`), the same way `/direction-analysis-jobs` is chained internally
rather than called by the frontend. This route exists per the standard job-type contract
so a run is queryable/cancellable, and so PD can trigger an eval manually if a future
workflow needs that.

This does NOT enqueue onto a Taskiq queue itself (#868 amendment) — `gpu_poller.py` does,
running colocated with the Redis the GPU workers actually consume. The backend's own
Redis (Seoul) and the GPU box's Redis (us-east-2, local) are different Redises; pushing a
Taskiq message here would target the wrong one on the real deploy. Firestore is the only
channel that crosses that region boundary, same as everywhere else in this architecture.

Phase 0 P0-4j (SR-32): `/submit` checks the request's project (``require_project_access``'s rule: its owner, or an
admin by ``mithrilUsers``) and then that the source job is a job of that project, before it looks for an earlier
evaluation (the 409 answer), writes the job doc or lets the poller queue it. The worker writes its verdict into the
source job named on that doc, so the source job is checked here. A missing, malformed or another project's source job
gets the same refusal as another user's project.

Phase 0 P0-4k (SR-35): `/submit` is an admin's only (``require_admin``: ``mithrilUsers``, never the role the proxy
forwards), checked before anything else, so everyone else gets one answer whatever they name. Nothing in the app calls
it; the render chain writes its evaluation doc server-side. After the project and source-job checks the payload is the
server's, not the request's:

- the evaluator must be a known one, and the payload at most ``MAX_PAYLOAD_BYTES`` as JSON;
- ``intent``: the video the GPU host fetches is the source job's own stored render (its ``s3_file_name`` on the videos
  CDN, as ``video_job_access.source_url`` builds it), never an address from the request, and only when that key is a
  root-level video file or a key of this project; ``frame_count`` is a whole number from 1 to ``MAX_INTENT_FRAMES``;
- ``identity``: at most ``MAX_IDENTITY_ITEMS`` shots and frames; every frame address must be a stored file this project
  may read on the videos CDN (``video_job_access.source_key`` and ``may_use_key``), and the address the GPU host
  fetches is the one the server rebuilds from the checked key;
- a re-evaluation (``replace_existing``) is refused when the source job's verdict for that evaluator already has a human
  review; the worker checks the same again before it writes (``gpu_eval_generation``).
"""

import json
import logging
import re

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AdminUser, AuthenticatedUser, CurrentUser
from app.api.rc3_access import require_project_access
from app.api.video_job_access import VideoJobRefused, may_use_key, source_key, source_url
from app.api.video_key_access import key_access
from app.models.job import (
    GpuEvalJobStatusResponse,
    GpuEvalJobSubmitRequest,
    JobError,
    JobSubmitResponse,
    JobType,
)
from app.services.firestore import DuplicateGpuEvalJob, get_job_queue_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/gpu-eval-jobs", tags=["gpu-eval-jobs"])

# A job ID as the server makes them: one Firestore path segment.
_JOB_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
# Phase 0 P0-4k (SR-35): the largest payload one evaluation may carry, as JSON, and the most shots or frames an identity
# evaluation may name (a scene's worth many times over).
MAX_PAYLOAD_BYTES = 64 * 1024
MAX_IDENTITY_ITEMS = 200
REVIEWED = {"code": "reviewed", "message": "This job's verdict for the evaluator has a human review; it is not replaced"}


def _forbidden() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": "forbidden", "message": "Only the project's owner or an admin can do this"},
    )


async def _require_source_job_of_project(job_queue_service, source_job_id: str, project_id: str):
    """Phase 0 P0-4j (SR-32): 403 unless ``source_job_id`` names a stored job of ``project_id`` (already checked); the
    job as stored (P0-4k: the intent evaluation reads its render from it)."""
    if not (isinstance(source_job_id, str) and _JOB_ID.fullmatch(source_job_id)):
        raise _forbidden()
    source = await job_queue_service.get_job(source_job_id)
    if source is None or source.project_id != project_id:
        raise _forbidden()
    return source


def _invalid(message: str) -> HTTPException:
    return HTTPException(status_code=422,
                         detail={"code": "invalid_payload", "message": message})


def _source_render_url(source, project_id: str) -> str:
    """Phase 0 P0-4k (SR-35): the address of the source job's own stored render on the videos CDN, built by the server
    from the job's ``s3_file_name``: a root-level video file, or a key of this project; anything else is refused."""
    key = getattr(source, "s3_file_name", None)
    if isinstance(key, str):
        kind, value = key_access(key)
        if kind == "video-file" or (kind == "project" and value == project_id):
            try:
                return source_url(key)
            except VideoJobRefused:
                pass
    raise _invalid("The source job has no stored video this evaluation can read")


async def _frame_url(user: CurrentUser, project_id: str, url: object) -> str:
    """Phase 0 P0-4k (SR-35): a frame address the identity evaluation may fetch: a file on the videos CDN this project
    may read, rebuilt by the server from its checked key."""
    key = source_key(url)
    if key is None or not await may_use_key(user, project_id, key):
        raise _invalid("A frame address is not a stored file of this project")
    return source_url(key)


async def _server_payload(request: GpuEvalJobSubmitRequest, source, user: CurrentUser) -> dict:
    """Phase 0 P0-4k (SR-35): the payload the GPU host gets, checked and, where it names something to fetch, built by
    the server. 422 with a fixed message otherwise."""
    from app.workers.handlers.gpu_eval_generation import EVALUATORS, MAX_INTENT_FRAMES

    if request.evaluator not in EVALUATORS:
        raise _invalid("Unknown evaluator")
    payload = dict(request.payload or {})
    try:
        size = len(json.dumps(payload, allow_nan=False).encode("utf-8"))
    except (TypeError, ValueError):
        raise _invalid("The payload is too large or malformed") from None
    if size > MAX_PAYLOAD_BYTES:
        raise _invalid("The payload is too large or malformed")

    if request.evaluator == "intent":
        frame_count = payload.get("frame_count")
        if frame_count is not None and (
            isinstance(frame_count, bool) or not isinstance(frame_count, int) or not 1 <= frame_count <= MAX_INTENT_FRAMES
        ):
            raise _invalid(f"frame_count must be a whole number from 1 to {MAX_INTENT_FRAMES}")
        payload["video_url"] = _source_render_url(source, request.project_id)
    elif request.evaluator == "identity":
        shots, frames = payload.get("shots") or [], payload.get("frames") or {}
        if not isinstance(shots, list) or not isinstance(frames, dict):
            raise _invalid("The payload is too large or malformed")
        if len(shots) > MAX_IDENTITY_ITEMS or len(frames) > MAX_IDENTITY_ITEMS:
            raise _invalid("The payload is too large or malformed")
        payload["frames"] = {
            clip_uid: await _frame_url(user, request.project_id, url) for clip_uid, url in frames.items()
        }
    return payload


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_gpu_eval_job(
    request: GpuEvalJobSubmitRequest,
    user: AdminUser,
) -> JobSubmitResponse:
    """Admin: create a PENDING GPU evaluator job doc. `gpu_poller.py` enqueues it."""
    logger.info(
        f"[GPU-EVAL-API] Received gpu_eval job for project {request.project_id}, "
        f"evaluator={request.evaluator}, source_job_id={request.source_job_id}"
    )

    await require_project_access(request.project_id, user)  # Phase 0 P0-4j (SR-32)
    job_queue_service = get_job_queue_service()
    source = await _require_source_job_of_project(job_queue_service, request.source_job_id, request.project_id)

    # Phase 0 P0-4k (SR-35): the payload is the server's; a reviewed verdict is never replaced.
    payload = await _server_payload(request, source, user)
    if request.replace_existing and await job_queue_service.get_human_review(request.source_job_id, request.evaluator):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=dict(REVIEWED))
    checked = request.model_copy(update={"payload": payload})

    try:
        job = await job_queue_service.create_gpu_eval_job(checked, user.uid)
    except DuplicateGpuEvalJob as exc:
        # 409, not a silent no-op and not a second job. One (source job, evaluator) pair
        # owns exactly one verdict doc, and a human reviewer's decision joins to it by that
        # pair — so a duplicate would replace a data point rather than add one, and could
        # re-point an existing review at a verdict nobody judged (#870's FP rate). Pass
        # replace_existing to re-evaluate deliberately.
        logger.warning(f"[GPU-EVAL-API] duplicate submit rejected: {exc}")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": str(exc),
                "source_job_id": exc.source_job_id,
                "evaluator": exc.evaluator,
                "existing_jobs": [
                    {"job_id": job_id, "status": job_status}
                    for job_id, job_status in exc.existing
                ],
                "hint": "set replace_existing to re-evaluate; the prior verdict is archived",
            },
        ) from exc

    logger.info(f"[GPU-EVAL-API] Job created: {job.id}, awaiting gpu_poller pickup")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=GpuEvalJobStatusResponse)
async def get_gpu_eval_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> GpuEvalJobStatusResponse:
    """Get the current status of a GPU evaluator job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.type != JobType.GPU_EVAL:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a gpu_eval job",
        )

    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )

    error = None
    if job.error_code:
        error = JobError(
            code=job.error_code,
            message=job.error_message or "Unknown error",
            retryable=job.error_retryable or False,
        )

    return GpuEvalJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        verdict=job.gpu_eval_verdict,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_gpu_eval_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of a GPU evaluator job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.type != JobType.GPU_EVAL:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a gpu_eval job",
        )

    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )

    cancelled = await job_queue_service.mark_cancellation_requested(job_id)

    if not cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {job_id} cannot be cancelled (status: {job.status.value})",
        )

    logger.info(f"Cancellation requested for gpu_eval job {job_id} by user {user.uid}")

    return {
        "job_id": job_id,
        "message": "Cancellation requested",
    }
