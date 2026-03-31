"""Character 3D generation API endpoints."""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.models.job import (
    Character3dRigRequest,
    Character3dStatusResponse,
    Character3dSubmitRequest,
    JobDocument,
    JobError,
    JobStatus,
    JobSubmitResponse,
    JobType,
)
from app.services.firestore import get_job_queue_service
from app.workers.tasks import process_character_3d_job, process_character_3d_rigging_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/character-3d", tags=["character-3d"])


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_character_3d(
    request: Character3dSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """
    Submit a character 3D generation job.

    The job will be queued for Meshy image-to-3D processing.
    Subscribe to Firestore job_queue/{jobId} for real-time status updates.
    The job pauses at status=quality_gate when the 3D mesh is ready.
    """
    logger.info(
        f"[3D-API] Received character_3d submit — user={user.uid} "
        f"session={request.session_id}"
    )

    job_queue_service = get_job_queue_service()

    job = await job_queue_service.create_character_3d_job(request, user.uid)
    logger.info(f"[3D-API] Job created: {job.id}")

    await process_character_3d_job.kiq(job.id)
    logger.info(f"[3D-API] Job {job.id} queued for generation")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.post("/rig", response_model=JobSubmitResponse)
async def rig_character_3d(
    request: Character3dRigRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """
    Approve the quality gate and start the rigging phase.

    Must be called after the job reaches status=quality_gate.
    The same job_id continues through the rigging pipeline.
    """
    logger.info(
        f"[3D-API] Received character_3d rig — user={user.uid} job={request.job_id}"
    )

    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(request.job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {request.job_id} not found",
        )

    if job.type != JobType.CHARACTER_3D:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {request.job_id} is not a character_3d job",
        )

    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )

    if job.status != JobStatus.QUALITY_GATE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {request.job_id} is not at quality_gate (current: {job.status.value})",
        )

    # Transition back to PENDING so the rigging task can pick it up
    await job_queue_service.update_job(
        request.job_id,
        status=JobStatus.PENDING.value,
        quality_gate_approved=True,
    )

    await process_character_3d_rigging_job.kiq(request.job_id)
    logger.info(f"[3D-API] Job {request.job_id} queued for rigging")

    return JobSubmitResponse(
        job_id=job.id,
        status=JobStatus.PENDING,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=Character3dStatusResponse)
async def get_character_3d_status(
    job_id: str,
    user: AuthenticatedUser,
) -> Character3dStatusResponse:
    """Get the current status of a character 3D job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.type != JobType.CHARACTER_3D:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a character_3d job",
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

    return Character3dStatusResponse(
        job_id=job.id,
        status=job.status,
        pipeline_stage=job.pipeline_stage or "generation",
        progress=job.progress,
        mesh_glb_url=job.mesh_glb_url,
        rigged_glb_url=job.rigged_glb_url,
        final_glb_url=job.final_glb_url,
        s3_file_name=job.s3_file_name,
        animation_ids=job.animation_ids,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_character_3d(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of a character 3D job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.type != JobType.CHARACTER_3D:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a character_3d job",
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

    logger.info(f"[3D-API] Cancellation requested for job {job_id} by user {user.uid}")
    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }
