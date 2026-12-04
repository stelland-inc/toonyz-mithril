"""Character Labeling job management API endpoints."""

import logging
import re

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_access, require_series_access
from app.models.job import (
    CharacterLabelingExtractedCharacter,
    CharacterLabelingJobStatusResponse,
    CharacterLabelingProposal,
    CharacterLabelingJobSubmitRequest,
    JobError,
    JobSubmitResponse,
    JobType,
)
from app.services.firestore import get_job_queue_service
from app.workers.tasks import process_character_labeling_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/character-labeling-jobs", tags=["character-labeling-jobs"])


def _require_own_story_key(project_id: str, key: str | None) -> None:
    """422 unless the episode text key is one of the project's own story files, where the page uploads them: the
    original (``mithril/{projectId}/id-converter/source.txt``) or a chapter (``…/id-converter/chapters/{fileId}.txt``),
    as a conversion's sources (``_require_own_sources``). SR-3 (Phase 0, P0-5): the worker reads the key it is given and
    sends what it finds back in the job's result, so it never reads another project's story or any other file."""
    if not key:  # no key (the worker reads none either)
        return
    original = f"mithril/{project_id}/id-converter/source.txt"
    chapter = re.compile(rf"mithril/{re.escape(project_id)}/id-converter/chapters/[A-Za-z0-9_-]{{1,64}}\.txt")
    if key != original and not chapter.fullmatch(key):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "invalid_source", "message": "The episode text must be one of the project's own story files"},
        )


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_character_labeling_job(
    request: CharacterLabelingJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """
    Submit a character labeling job.

    Extracts episode-level character information and returns a review proposal.
    The worker writes results only to the job document, not to characterMasters.
    """
    if not request.episode_text and not request.episode_text_s3_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Either episode_text or episode_text_s3_key is required",
        )

    logger.info(
        "[CHARACTER-LABELING-API] Received job: "
        f"user={user.uid}, project={request.project_id}, series={request.series_id}"
    )

    # SR-3 (Phase 0, P0-5): the result reveals the episode text's characters and the series' master characters, so
    # only the project's owner (or an admin) may start it, on a series of their own, from the project's own story.
    await require_project_access(request.project_id, user)
    await require_series_access(request.series_id, user)
    _require_own_story_key(request.project_id, request.episode_text_s3_key)

    job_queue_service = get_job_queue_service()
    job = await job_queue_service.create_character_labeling_job(request, user.uid)
    logger.info(f"[CHARACTER-LABELING-API] Job created: {job.id}")

    await process_character_labeling_job.kiq(job.id, request.api_key)
    logger.info(f"[CHARACTER-LABELING-API] Job {job.id} queued successfully")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=CharacterLabelingJobStatusResponse)
async def get_character_labeling_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> CharacterLabelingJobStatusResponse:
    """Get the current status of a character labeling job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.type != JobType.CHARACTER_LABELING:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a character labeling job",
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

    extracted = None
    if job.extracted_characters:
        extracted = [
            CharacterLabelingExtractedCharacter(**character)
            for character in job.extracted_characters
        ]

    proposals = None
    if job.proposed_upserts:
        proposals = [
            CharacterLabelingProposal(**proposal)
            for proposal in job.proposed_upserts
        ]

    return CharacterLabelingJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        series_id=job.series_id or "",
        episode_label=job.episode_label,
        extracted_characters=extracted,
        proposed_upserts=proposals,
        extracted_count=len(extracted) if extracted is not None else None,
        proposal_count=len(proposals) if proposals is not None else None,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_character_labeling_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of a character labeling job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.type != JobType.CHARACTER_LABELING:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a character labeling job",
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

    logger.info(f"Cancellation requested for character labeling job {job_id} by user {user.uid}")

    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }
