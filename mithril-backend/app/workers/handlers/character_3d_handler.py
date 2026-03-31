"""Character 3D generation and rigging task handler."""

import asyncio
import logging
from datetime import datetime, timezone

from app.config import get_settings
from app.core.errors import VideoJobError, classify_exception
from app.core.retry import RetryState
from app.core.state_machine import JobStateMachine
from app.models.job import JobDocument, JobStatus
from app.services import meshy_service
from app.services.firestore import get_job_queue_service
from app.services.s3 import upload_image

logger = logging.getLogger(__name__)
settings = get_settings()

_GEN_MAX_ATTEMPTS = 30   # 30 × 10 s = 5 min
_RIG_MAX_ATTEMPTS = 18   # 18 × 5 s = 90 s


class CancellationRequested(Exception):
    """Raised when job cancellation is detected."""
    pass


async def _check_cancellation(job_id: str) -> None:
    job_queue_service = get_job_queue_service()
    job = await job_queue_service.get_job(job_id)
    if job and job.cancellation_requested:
        logger.info(f"[3D] Cancellation detected for job {job_id}")
        raise CancellationRequested(f"Job {job_id} was cancelled by user")


def _get_api_key() -> str:
    if not settings.meshy_api_key:
        raise VideoJobError.invalid_request("No Meshy API key configured")
    return settings.meshy_api_key


# =============================================================================
# Generation pipeline
# =============================================================================

async def process_character_3d_generation(
    job_id: str,
    worker_id: str = "worker-1",
) -> dict:
    """
    Generation pipeline:
    PENDING → PREPARING → GENERATING → POLLING → QUALITY_GATE

    Polls Meshy every 10 s until SUCCEEDED, stores mesh_glb_url, then pauses
    at QUALITY_GATE awaiting user approval.
    """
    job_queue_service = get_job_queue_service()

    logger.info(f"[{worker_id}] ===== Starting 3D generation for job {job_id} =====")

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[3D-GEN] Job {job_id} not found")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    state_machine = JobStateMachine(job_id, job.status)
    await job_queue_service.update_job(job_id, worker_id=worker_id)

    try:
        await _check_cancellation(job_id)

        api_key = _get_api_key()

        # Stage 1: PREPARING — validate
        logger.info(f"[3D-GEN] {job_id} - Stage 1: PREPARING")
        state_machine.transition_to(JobStatus.PREPARING)
        await job_queue_service.update_job_status(job_id, JobStatus.PREPARING, progress=0.05)

        source_image_url = job.image_url
        if not source_image_url:
            raise VideoJobError.invalid_request("Missing source_image_url (image_url field)")

        # Stage 2: GENERATING — submit to Meshy
        await _check_cancellation(job_id)
        logger.info(f"[3D-GEN] {job_id} - Stage 2: GENERATING — submitting to Meshy")
        state_machine.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job_id, JobStatus.GENERATING, progress=0.1)

        task_id = await meshy_service.submit_image_to_3d(source_image_url, api_key)
        await job_queue_service.update_job(
            job_id,
            meshy_generation_task_id=task_id,
        )

        # Stage 3: POLLING — poll every 10 s
        logger.info(f"[3D-GEN] {job_id} - Stage 3: POLLING task_id={task_id}")
        state_machine.transition_to(JobStatus.POLLING)
        await job_queue_service.update_job_status(job_id, JobStatus.POLLING, progress=0.15)

        mesh_glb_url: str | None = None
        for attempt in range(_GEN_MAX_ATTEMPTS):
            await _check_cancellation(job_id)
            await asyncio.sleep(10)

            result = await meshy_service.poll_image_to_3d(task_id, api_key)
            meshy_status = result.get("status", "")
            raw_progress = result.get("progress", 0)

            # Meshy progress is 0–100
            poll_progress = 0.15 + (raw_progress / 100) * 0.75

            logger.info(
                f"[3D-GEN] {job_id} - Poll {attempt+1}/{_GEN_MAX_ATTEMPTS}: "
                f"status={meshy_status} progress={raw_progress}%"
            )

            if meshy_status == "SUCCEEDED":
                model_urls = result.get("model_urls", {})
                mesh_glb_url = model_urls.get("glb")
                if not mesh_glb_url:
                    raise VideoJobError.provider_error("Meshy SUCCEEDED but no GLB URL returned")
                await job_queue_service.update_job(job_id, progress=0.9)
                break
            elif meshy_status in ("FAILED", "EXPIRED"):
                raise VideoJobError.provider_error(f"Meshy generation {meshy_status}")
            else:
                # Still processing
                await job_queue_service.update_job(job_id, progress=poll_progress)
        else:
            raise VideoJobError.provider_error("Meshy generation timed out after 5 minutes")

        # Stage 4: QUALITY_GATE — store GLB URL, pause
        logger.info(f"[3D-GEN] {job_id} - Stage 4: QUALITY_GATE mesh_glb_url={mesh_glb_url}")
        state_machine.transition_to(JobStatus.QUALITY_GATE)
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.QUALITY_GATE,
            mesh_glb_url=mesh_glb_url,
            progress=1.0,
        )

        logger.info(f"[3D-GEN] {job_id} ===== GENERATION COMPLETE — awaiting quality gate =====")
        return {"job_id": job_id, "status": "quality_gate", "mesh_glb_url": mesh_glb_url}

    except CancellationRequested:
        logger.warning(f"[3D-GEN] {job_id} - Cancelled")
        await _handle_cancellation(job_id, state_machine)
        return {"job_id": job_id, "status": "cancelled"}

    except VideoJobError as e:
        logger.error(f"[3D-GEN] {job_id} - VideoJobError: {e.code.value} - {e.message}")
        return await _handle_error(job, e, state_machine)

    except Exception as e:
        logger.exception(f"[3D-GEN] {job_id} - Unexpected error: {type(e).__name__}: {e}")
        video_error = classify_exception(e)
        return await _handle_error(job, video_error, state_machine)


# =============================================================================
# Rigging pipeline
# =============================================================================

async def process_character_3d_rigging(
    job_id: str,
    worker_id: str = "worker-1",
) -> dict:
    """
    Rigging pipeline (called after quality gate approval):
    PENDING → RIGGING → POLLING → UPLOADING → COMPLETED

    Downloads rigged GLB from Meshy and uploads to S3.
    """
    job_queue_service = get_job_queue_service()

    logger.info(f"[{worker_id}] ===== Starting 3D rigging for job {job_id} =====")

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[3D-RIG] Job {job_id} not found")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    state_machine = JobStateMachine(job_id, job.status)
    await job_queue_service.update_job(job_id, worker_id=worker_id, pipeline_stage="rigging")

    try:
        await _check_cancellation(job_id)

        api_key = _get_api_key()

        mesh_glb_url = job.mesh_glb_url
        if not mesh_glb_url:
            raise VideoJobError.invalid_request("mesh_glb_url missing — quality gate not completed")

        # Stage 1: RIGGING — submit to Meshy
        logger.info(f"[3D-RIG] {job_id} - Stage 1: RIGGING — submitting to Meshy")
        state_machine.transition_to(JobStatus.RIGGING)
        await job_queue_service.update_job_status(job_id, JobStatus.RIGGING, progress=0.05)

        rig_task_id = await meshy_service.submit_rigging(mesh_glb_url, api_key)
        await job_queue_service.update_job(job_id, meshy_rigging_task_id=rig_task_id)

        # Stage 2: POLLING — poll every 5 s
        logger.info(f"[3D-RIG] {job_id} - Stage 2: POLLING rig task_id={rig_task_id}")
        state_machine.transition_to(JobStatus.POLLING)
        await job_queue_service.update_job_status(job_id, JobStatus.POLLING, progress=0.1)

        rigged_glb_url: str | None = None
        animation_ids: list[str] = []

        for attempt in range(_RIG_MAX_ATTEMPTS):
            await _check_cancellation(job_id)
            await asyncio.sleep(5)

            result = await meshy_service.poll_rigging(rig_task_id, api_key)
            meshy_status = result.get("status", "")

            logger.info(
                f"[3D-RIG] {job_id} - Poll {attempt+1}/{_RIG_MAX_ATTEMPTS}: status={meshy_status}"
            )

            if meshy_status == "SUCCEEDED":
                rigged_glb_url = result.get("model_url")
                animations = result.get("animations", [])
                animation_ids = [a["id"] for a in animations if "id" in a]
                break
            elif meshy_status in ("FAILED", "EXPIRED"):
                raise VideoJobError.provider_error(f"Meshy rigging {meshy_status}")
            else:
                poll_progress = 0.1 + ((attempt + 1) / _RIG_MAX_ATTEMPTS) * 0.6
                await job_queue_service.update_job(job_id, progress=poll_progress)
        else:
            raise VideoJobError.provider_error("Meshy rigging timed out after 90 seconds")

        if not rigged_glb_url:
            raise VideoJobError.provider_error("Meshy rigging SUCCEEDED but no model_url returned")

        await job_queue_service.update_job(
            job_id,
            rigged_glb_url=rigged_glb_url,
            animation_ids=animation_ids,
            progress=0.7,
        )

        # Stage 3: UPLOADING — download GLB from Meshy and upload to S3
        await _check_cancellation(job_id)
        logger.info(f"[3D-RIG] {job_id} - Stage 3: UPLOADING to S3")
        state_machine.transition_to(JobStatus.UPLOADING)
        await job_queue_service.update_job_status(job_id, JobStatus.UPLOADING, progress=0.75)

        logger.info(f"[3D-RIG] {job_id} - Downloading rigged GLB from Meshy...")
        glb_bytes = await meshy_service.download_glb(rigged_glb_url)
        logger.info(f"[3D-RIG] {job_id} - Downloaded {len(glb_bytes)} bytes")

        s3_file_name = f"mithril/character-3d/{job.user_id}/{job_id}/rigged.glb"
        final_glb_url = await upload_image(glb_bytes, s3_file_name, "model/gltf-binary")
        logger.info(f"[3D-RIG] {job_id} - Uploaded to S3: {s3_file_name}")

        # Stage 4: COMPLETED
        state_machine.transition_to(JobStatus.COMPLETED)
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.COMPLETED,
            final_glb_url=final_glb_url,
            s3_file_name=s3_file_name,
            animation_ids=animation_ids,
            progress=1.0,
        )

        logger.info(f"[3D-RIG] {job_id} ===== RIGGING COMPLETE final_glb_url={final_glb_url} =====")
        return {
            "job_id": job_id,
            "status": "completed",
            "final_glb_url": final_glb_url,
            "animation_ids": animation_ids,
        }

    except CancellationRequested:
        logger.warning(f"[3D-RIG] {job_id} - Cancelled")
        await _handle_cancellation(job_id, state_machine)
        return {"job_id": job_id, "status": "cancelled"}

    except VideoJobError as e:
        logger.error(f"[3D-RIG] {job_id} - VideoJobError: {e.code.value} - {e.message}")
        return await _handle_error(job, e, state_machine)

    except Exception as e:
        logger.exception(f"[3D-RIG] {job_id} - Unexpected error: {type(e).__name__}: {e}")
        video_error = classify_exception(e)
        return await _handle_error(job, video_error, state_machine)


# =============================================================================
# Error / cancellation helpers
# =============================================================================

async def _handle_cancellation(job_id: str, state_machine: JobStateMachine) -> None:
    job_queue_service = get_job_queue_service()
    state_machine.transition_to(JobStatus.CANCELLED)
    await job_queue_service.update_job_status(
        job_id,
        JobStatus.CANCELLED,
        cancelled_at=datetime.now(timezone.utc).isoformat(),
    )


async def _handle_error(
    job: JobDocument,
    error: VideoJobError,
    state_machine: JobStateMachine,
) -> dict:
    job_queue_service = get_job_queue_service()

    logger.error(f"[3D] {job.id} Error: {error.code.value} - {error.message}")

    retry_state = RetryState(max_retries=job.max_retries, retry_count=job.retry_count)
    retry_state.record_failure(error.code.value, error.message)

    # Character 3D jobs do not retry automatically (Meshy calls are expensive)
    state_machine.transition_to(JobStatus.FAILED)
    await job_queue_service.update_job_status(
        job.id,
        JobStatus.FAILED,
        error_code=error.code.value,
        error_message=error.message,
        error_retryable=False,
    )

    await job_queue_service.move_to_dlq(
        job.id,
        error.code.value,
        error.message,
        retry_state.failure_history,
    )

    return {
        "job_id": job.id,
        "status": "failed",
        "error_code": error.code.value,
        "error_message": error.message,
    }
