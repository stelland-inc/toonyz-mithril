"""Story Adaptation job management API endpoints."""

import logging

from fastapi import APIRouter, HTTPException, status
from pydantic import Field

from app.api.deps import AuthenticatedUser
from app.models.job import (
    CamelCompatModel,
    AdaptedClip,
    AdaptedScene,
    JobError,
    JobStatus,
    JobSubmitResponse,
    JobType,
    StoryAdaptationJobSubmitRequest,
    StoryAdaptationJobStatusResponse,
    StoryAdaptationResult,
)
from app.core.episode_video_script import build_episode_video_script
from app.core.hook_rederive import rederive_hook_dependents
from app.services.firestore import get_job_queue_service
from app.workers.tasks import process_story_adaptation_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/story-adaptation-jobs", tags=["story-adaptation-jobs"])


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_story_adaptation_job(
    request: StoryAdaptationJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """
    Submit a story adaptation job.

    Restructures the provided story text for short-form animation pacing.
    The job will be queued for processing by background workers.
    """
    logger.info(f"[STORY-ADAPTATION-API] Received story adaptation job for project: {request.project_id}")
    logger.info(f"[STORY-ADAPTATION-API] User: {user.uid}, Text length: {len(request.text)} chars")
    logger.info(f"[STORY-ADAPTATION-API] Has custom API key: {bool(request.api_key)}")

    job_queue_service = get_job_queue_service()

    job = await job_queue_service.create_story_adaptation_job(request, user.uid)
    logger.info(f"[STORY-ADAPTATION-API] Job created: {job.id}")

    await process_story_adaptation_job.kiq(job.id, request.api_key)
    logger.info(f"[STORY-ADAPTATION-API] Job {job.id} queued successfully")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=StoryAdaptationJobStatusResponse)
async def get_story_adaptation_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> StoryAdaptationJobStatusResponse:
    """Get the current status of a story adaptation job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.type != JobType.STORY_ADAPTATION:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a story adaptation job",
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

    result = None
    if job.status == JobStatus.COMPLETED and job.story_adaptation_result:
        raw = job.story_adaptation_result
        adapted_scenes = raw.get("adaptedScenes", [])
        episode_goal = raw.get("episodeGoal")
        emotion_curve = raw.get("emotionCurve")
        result = StoryAdaptationResult(
            adapted_scenes=[AdaptedScene(**s) for s in adapted_scenes],
            genre=raw.get("genre", ""),
            adaptation_notes=raw.get("adaptationNotes", ""),
            estimated_total_duration=raw.get("estimatedTotalDuration", ""),
            character_summary=raw.get("characterSummary", []),
            total_clip_count=raw.get("totalClipCount"),
            episode_goal=episode_goal,
            emotion_curve=emotion_curve,
            episode_video_script=build_episode_video_script(
                adapted_scenes,
                part_index=job.part_index,
                episode_goal=episode_goal,
                emotion_curve=emotion_curve,
            ),
            # #909: advisory source-coverage report; absent on jobs from before #909.
            coverage=raw.get("coverage"),
            # #927: warn-only action lint; absent on jobs from before #927.
            action_lint=raw.get("actionLint"),
        )

    return StoryAdaptationJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        result=result,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_story_adaptation_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of a story adaptation job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.type != JobType.STORY_ADAPTATION:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a story adaptation job",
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

    logger.info(f"Cancellation requested for story adaptation job {job_id} by user {user.uid}")

    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }


class RederiveScene(CamelCompatModel):
    hook_type: str | None = None
    scene_purpose: str | None = None
    scene_tier: str | None = None
    clips: list[dict] = Field(default_factory=list)


class RederiveHookRequest(CamelCompatModel):
    scenes: list[RederiveScene]
    target_duration_seconds: int | None = None
    # Scenes whose `hookType` the PD changed; only these are re-derived (#945).
    changed_scene_indexes: list[int] = Field(default_factory=list)


@router.post("/rederive-hook")
async def rederive_hook(request: RederiveHookRequest, user: AuthenticatedUser) -> dict:
    """#945: recompute `sceneTier` and clip durations after a `hookType` edit in stage 35.

    Stateless over the pure Stage 05 functions; the editor saves the result through its
    normal path, so this writes nothing.
    """
    scenes = [s.model_dump(by_alias=True) for s in request.scenes]
    return rederive_hook_dependents(
        scenes, request.target_duration_seconds, request.changed_scene_indexes
    )
