"""Direction test submit (#1165): one Seedance clip with sound, from images and a prompt.

An ordinary ``video`` job under the fixed project id ``direction-test``. The browser cannot pick the
project, the provider or sound; the route fixes them. Not behind ``pipeline_a_guard``: there is no
project doc, and the guard keys on the project's type.
"""

import logging

from fastapi import APIRouter

from app.api.deps import AuthenticatedUser
from app.api.rc3_spend import enforce_spend
from app.core import direction_test
from app.models.job import DirectionTestSubmitRequest, JobSubmitRequest, JobSubmitResponse
from app.services.firestore import get_job_queue_service
from app.workers.tasks import process_video_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/direction-test", tags=["direction-test"])


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_direction_test(
    request: DirectionTestSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Check the balance, then create and queue one Seedance job with sound."""
    await enforce_spend(user.uid, "direction_test", {"duration_sec": request.duration})

    job_request = JobSubmitRequest(
        project_id=direction_test.PROJECT_ID,
        scene_index=0,
        clip_index=0,
        provider_id="seedance",
        prompt=request.prompt,
        image_url=request.start_image_url,
        reference_image_urls=request.reference_image_urls,
        duration=request.duration,
        aspect_ratio=request.aspect_ratio,
        generate_audio=True,
    )
    job = await get_job_queue_service().create_job(job_request, user.uid)
    logger.info(f"Direction test job {job.id} submitted by user {user.uid}")

    await process_video_job.kiq(job.id, None)
    return JobSubmitResponse(job_id=job.id, status=job.status, created_at=job.created_at)
