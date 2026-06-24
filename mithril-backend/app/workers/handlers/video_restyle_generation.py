"""Video restyle generation handler.

Delegates to the generic video generation pipeline. Concurrency is already
gated by the semaphore inside the Seedance provider (seedance.py).
The reference_video_url / reference_audio_url / generate_audio / model_override
fields are read directly from the Firestore job document and injected into
VideoSubmitRequest by the patched _stage_submit in video_generation.py.
"""

import logging

from app.workers.handlers.video_generation import process_video_generation

logger = logging.getLogger(__name__)


async def process_video_restyle_generation(
    job_id: str,
    api_key: str | None,
    worker_id: str,
) -> dict:
    """
    Handle a single video restyle job.

    Delegates to the shared process_video_generation pipeline
    (submit → poll → upload → complete). Seedance concurrency is enforced
    by the provider-level semaphore in seedance.py.

    Args:
        job_id: Firestore job document ID
        api_key: Optional custom API key passed through the task queue
        worker_id: Worker identifier for logging

    Returns:
        dict with status and result information
    """
    logger.info(f"[VIDEO-RESTYLE-HANDLER] Starting restyle job {job_id}")
    return await process_video_generation(job_id, worker_id, custom_api_key=api_key)
