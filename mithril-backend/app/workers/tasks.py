"""Taskiq task definitions."""

import logging
import socket

from app.observability import isolate_job_scope
from app.workers.broker import broker

logger = logging.getLogger(__name__)


def get_worker_id() -> str:
    """Generate a unique worker ID."""
    hostname = socket.gethostname()
    return f"worker-{hostname}"


@broker.task
@isolate_job_scope
async def process_video_job(job_id: str, api_key: str | None = None) -> dict:
    """
    Main video generation task.

    This task handles the full lifecycle:
    1. Validate and prepare request
    2. Submit to provider (Sora/Veo3)
    3. Poll for completion
    4. Upload to S3
    5. Update Firestore

    Args:
        job_id: The job ID in Firestore job_queue collection
        api_key: Optional custom API key (passed through task queue, not stored)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.video_generation import process_video_generation

    worker_id = get_worker_id()
    logger.info(f"[{worker_id}] Processing video job: {job_id} (custom_key: {bool(api_key)})")

    try:
        result = await process_video_generation(job_id, worker_id, api_key)
        logger.info(f"[{worker_id}] Job {job_id} finished with status: {result.get('status')}")
        return result

    except Exception as e:
        logger.exception(f"[{worker_id}] Unhandled error in job {job_id}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_failed_job(
    job_id: str,
    delay_seconds: float = 0,
    api_key: str | None = None,
) -> dict:
    """
    Retry a failed job after a delay.

    Args:
        job_id: The job ID to retry
        delay_seconds: Delay before processing
        api_key: Optional API key (if not provided, uses settings fallback)

    Returns:
        dict with status and result information
    """
    import asyncio

    if delay_seconds > 0:
        logger.info(f"Waiting {delay_seconds}s before retrying job {job_id}")
        await asyncio.sleep(delay_seconds)

    return await process_video_job(job_id, api_key)


# ============================================================================
# Image Generation Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_image_job(job_id: str, api_key: str | None = None) -> dict:
    """
    Main image generation task.

    This task handles the full lifecycle:
    1. Fetch reference images from S3
    2. Call Gemini API to generate image
    3. Upload result to S3
    4. Update Firestore

    Args:
        job_id: The job ID in Firestore job_queue collection
        api_key: Optional custom API key (passed through task queue, not stored)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.image_generation import process_image_generation

    worker_id = get_worker_id()
    logger.info(f"[{worker_id}] Processing image job: {job_id} (custom_key: {bool(api_key)})")

    try:
        result = await process_image_generation(job_id, worker_id, api_key)
        logger.info(f"[{worker_id}] Image job {job_id} finished with status: {result.get('status')}")
        return result

    except Exception as e:
        logger.exception(f"[{worker_id}] Unhandled error in image job {job_id}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_failed_image_job(
    job_id: str,
    delay_seconds: float = 0,
    api_key: str | None = None,
) -> dict:
    """
    Retry a failed image job after a delay.

    Args:
        job_id: The job ID to retry
        delay_seconds: Delay before processing
        api_key: Optional API key (if not provided, uses settings fallback)

    Returns:
        dict with status and result information
    """
    import asyncio

    if delay_seconds > 0:
        logger.info(f"Waiting {delay_seconds}s before retrying image job {job_id}")
        await asyncio.sleep(delay_seconds)

    return await process_image_job(job_id, api_key)


# ============================================================================
# Background Generation Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_bg_job(job_id: str, api_key: str | None = None) -> dict:
    """
    Main background generation task.

    This task handles the full lifecycle:
    1. Validate job
    2. Call Gemini API to generate background image (text-only)
    3. Upload result to S3
    4. Update Firestore

    Args:
        job_id: The job ID in Firestore job_queue collection
        api_key: Optional custom API key (passed through task queue, not stored)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.bg_generation import process_bg_generation

    worker_id = get_worker_id()
    logger.info(f"[{worker_id}] Processing bg job: {job_id} (custom_key: {bool(api_key)})")

    try:
        result = await process_bg_generation(job_id, worker_id, api_key)
        logger.info(f"[{worker_id}] BG job {job_id} finished with status: {result.get('status')}")
        return result

    except Exception as e:
        logger.exception(f"[{worker_id}] Unhandled error in bg job {job_id}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_failed_bg_job(
    job_id: str,
    delay_seconds: float = 0,
    api_key: str | None = None,
) -> dict:
    """
    Retry a failed background job after a delay.

    Args:
        job_id: The job ID to retry
        delay_seconds: Delay before processing
        api_key: Optional API key (if not provided, uses settings fallback)

    Returns:
        dict with status and result information
    """
    import asyncio

    if delay_seconds > 0:
        logger.info(f"Waiting {delay_seconds}s before retrying bg job {job_id}")
        await asyncio.sleep(delay_seconds)

    return await process_bg_job(job_id, api_key)


# ============================================================================
# Prop Design Sheet Generation Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_prop_design_sheet_job(job_id: str, api_key: str | None = None) -> dict:
    """
    Main prop design sheet generation task.

    This task handles the full lifecycle:
    1. Fetch reference images from S3
    2. Call Gemini API to generate design sheet image
    3. Upload result to S3
    4. Update Firestore

    Args:
        job_id: The job ID in Firestore job_queue collection
        api_key: Optional custom API key (passed through task queue, not stored)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.prop_design_sheet_generation import process_prop_design_sheet_generation

    worker_id = get_worker_id()
    logger.info(f"[{worker_id}] Processing prop design sheet job: {job_id} (custom_key: {bool(api_key)})")

    try:
        result = await process_prop_design_sheet_generation(job_id, worker_id, api_key)
        logger.info(f"[{worker_id}] Prop design sheet job {job_id} finished with status: {result.get('status')}")
        return result

    except Exception as e:
        logger.exception(f"[{worker_id}] Unhandled error in prop design sheet job {job_id}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_style_prop_design_sheet_job(
    job_id: str,
    api_key: str | None = None,
) -> dict:
    """
    Re-run prop design sheet generation as a style correction retry.

    The handler has already updated the job doc (prompt, style_retry_count,
    style_attempt, status=pending) before queuing this task. This task is just
    the re-entry point that calls the main processor.

    Args:
        job_id: The job ID to re-process
        api_key: Optional API key (passed through from original job)

    Returns:
        dict with status and result information
    """
    worker_id = get_worker_id()
    logger.info(f"[{worker_id}] Style-correction retry for prop design sheet job: {job_id}")
    return await process_prop_design_sheet_job(job_id, api_key)


@broker.task
@isolate_job_scope
async def retry_failed_prop_design_sheet_job(
    job_id: str,
    delay_seconds: float = 0,
    api_key: str | None = None,
) -> dict:
    """
    Retry a failed prop design sheet job after a delay.

    Args:
        job_id: The job ID to retry
        delay_seconds: Delay before processing
        api_key: Optional API key (if not provided, uses settings fallback)

    Returns:
        dict with status and result information
    """
    import asyncio

    if delay_seconds > 0:
        logger.info(f"Waiting {delay_seconds}s before retrying prop design sheet job {job_id}")
        await asyncio.sleep(delay_seconds)

    return await process_prop_design_sheet_job(job_id, api_key)


# ============================================================================
# Panel Editor Generation Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_panel_job(
    job_id: str,
    image_base64: str,
    api_key: str | None = None,
    inpaint_mask_base64: str = "",
) -> dict:
    """
    Main panel editor generation task.

    This task handles the full lifecycle:
    1. Load source image and build prompt
    2. Call Gemini API to generate transformed panel
    3. Upload result to S3
    4. Update Firestore

    Args:
        job_id: The job ID in Firestore job_queue collection
        image_base64: Base64 encoded image (passed through task queue to avoid Firestore 1MB limit)
        api_key: Optional custom API key (passed through task queue, not stored)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.panel_generation import process_panel_generation

    worker_id = get_worker_id()
    logger.info(f"[{worker_id}] Processing panel job: {job_id} (custom_key: {bool(api_key)})")

    try:
        result = await process_panel_generation(job_id, image_base64, worker_id, api_key, inpaint_mask_base64)
        logger.info(f"[{worker_id}] Panel job {job_id} finished with status: {result.get('status')}")
        return result

    except Exception as e:
        logger.exception(f"[{worker_id}] Unhandled error in panel job {job_id}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_failed_panel_job(
    job_id: str,
    delay_seconds: float = 0,
    image_base64: str = "",
    api_key: str | None = None,
    inpaint_mask_base64: str = "",
) -> dict:
    """
    Retry a failed panel job after a delay.

    Args:
        job_id: The job ID to retry
        delay_seconds: Delay before processing
        image_base64: Base64 encoded image (passed through task queue to avoid Firestore 1MB limit)
        api_key: Optional API key (if not provided, uses settings fallback)
        inpaint_mask_base64: Mask base64 for inpaint jobs (passed through task queue)

    Returns:
        dict with status and result information
    """
    import asyncio

    if delay_seconds > 0:
        logger.info(f"Waiting {delay_seconds}s before retrying panel job {job_id}")
        await asyncio.sleep(delay_seconds)

    return await process_panel_job(job_id, image_base64, api_key, inpaint_mask_base64)


# ============================================================================
# Style Converter (PixAI) Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_style_converter_job(
    job_id: str,
    image_base64: str,
    api_key: str | None = None,
) -> dict:
    """
    Main style converter task (pixAI img2img).

    Pipeline:
    1. Upload source image to S3
    2. Submit pixAI img2img task
    3. Poll until completed
    4. Fetch result image bytes
    5. Upload result to S3
    6. Update Firestore with CloudFront URL

    Args:
        job_id: The job ID in Firestore job_queue collection
        image_base64: Base64 encoded image (not stored in Firestore to avoid 1 MB limit)
        api_key: Optional custom PixAI key (falls back to PIXAI_API_KEY env var)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.style_converter_generation import process_style_converter_generation

    worker_id = get_worker_id()
    logger.info(f"[{worker_id}] Processing style converter job: {job_id} (custom_key: {bool(api_key)})")

    try:
        result = await process_style_converter_generation(job_id, image_base64, worker_id, api_key)
        logger.info(f"[{worker_id}] Style converter job {job_id} finished with status: {result.get('status')}")
        return result
    except Exception as e:
        logger.exception(f"[{worker_id}] Unhandled error in style converter job {job_id}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


@broker.task
@isolate_job_scope
async def retry_failed_style_converter_job(
    job_id: str,
    delay_seconds: float = 0,
    image_base64: str = "",
    api_key: str | None = None,
) -> dict:
    import asyncio
    if delay_seconds > 0:
        await asyncio.sleep(delay_seconds)
    return await process_style_converter_job(job_id, image_base64, api_key)


# ============================================================================
# Krea Style Converter Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_krea_style_converter_job(
    job_id: str,
    image_base64: str,
    api_key: str | None = None,
) -> dict:
    """
    Main Krea AI style converter task (img2img).

    Pipeline:
    1. Submit Krea AI img2img task with base64 image
    2. Poll until completed
    3. Download result image
    4. Upload result to S3
    5. Update Firestore with CloudFront URL

    Args:
        job_id: The job ID in Firestore job_queue collection
        image_base64: Base64 encoded image (not stored in Firestore to avoid 1 MB limit)
        api_key: Optional custom Krea key (falls back to KREA_API_KEY env var)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.krea_style_converter_generation import process_krea_style_converter_generation

    worker_id = get_worker_id()
    logger.info(f"[{worker_id}] Processing Krea style converter job: {job_id} (custom_key: {bool(api_key)})")

    try:
        result = await process_krea_style_converter_generation(job_id, image_base64, worker_id, api_key)
        logger.info(f"[{worker_id}] Krea style converter job {job_id} finished with status: {result.get('status')}")
        return result
    except Exception as e:
        logger.exception(f"[{worker_id}] Unhandled error in Krea style converter job {job_id}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


@broker.task
@isolate_job_scope
async def retry_failed_krea_style_converter_job(
    job_id: str,
    delay_seconds: float = 0,
    image_base64: str = "",
    api_key: str | None = None,
) -> dict:
    import asyncio
    if delay_seconds > 0:
        await asyncio.sleep(delay_seconds)
    return await process_krea_style_converter_job(job_id, image_base64, api_key)


# ============================================================================
# ModelsLab Style Converter Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_modelslab_style_converter_job(
    job_id: str,
    image_base64: str,
    api_key: str | None = None,
) -> dict:
    """
    Main ModelsLab style converter task (img2img via flux-klien-9B).

    Pipeline:
    1. Upload source image to S3 (ModelsLab requires a public URL)
    2. Submit ModelsLab img2img task
    3. Poll until completed
    4. Download result image
    5. Upload result to S3
    6. Update Firestore with CloudFront URL

    Args:
        job_id: The job ID in Firestore job_queue collection
        image_base64: Base64 encoded image (not stored in Firestore to avoid 1 MB limit)
        api_key: Optional custom ModelsLab key (falls back to MODELSLAB_API_KEY env var)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.modelslab_style_converter_generation import process_modelslab_style_converter_generation

    worker_id = get_worker_id()
    logger.info(f"[{worker_id}] Processing ModelsLab style converter job: {job_id} (custom_key: {bool(api_key)})")

    try:
        result = await process_modelslab_style_converter_generation(job_id, image_base64, worker_id, api_key)
        logger.info(f"[{worker_id}] ModelsLab style converter job {job_id} finished with status: {result.get('status')}")
        return result
    except Exception as e:
        logger.exception(f"[{worker_id}] Unhandled error in ModelsLab style converter job {job_id}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


@broker.task
@isolate_job_scope
async def retry_failed_modelslab_style_converter_job(
    job_id: str,
    delay_seconds: float = 0,
    image_base64: str = "",
    api_key: str | None = None,
) -> dict:
    import asyncio
    if delay_seconds > 0:
        await asyncio.sleep(delay_seconds)
    return await process_modelslab_style_converter_job(job_id, image_base64, api_key)


# ============================================================================
# ID Converter Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_id_converter_glossary_job(job_id: str, api_key: str | None = None) -> dict:
    """
    ID Converter glossary analysis task.

    Extracts entities (characters, items, locations) from webnovel text.

    Pipeline:
    1. PENDING -> GENERATING: Call Gemini to analyze text
    2. GENERATING -> COMPLETED: Update Firestore with entities

    Args:
        job_id: The job ID in Firestore job_queue collection
        api_key: Optional custom API key (passed through task queue, not stored)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.id_converter_generation import process_glossary_analysis

    worker_id = get_worker_id()
    logger.info(f"[{worker_id}] Processing ID converter glossary job: {job_id} (custom_key: {bool(api_key)})")

    try:
        result = await process_glossary_analysis(job_id, worker_id, api_key)
        logger.info(f"[{worker_id}] ID converter glossary job {job_id} finished with status: {result.get('status')}")
        return result

    except Exception as e:
        logger.exception(f"[{worker_id}] Unhandled error in ID converter glossary job {job_id}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def process_id_converter_batch_job(job_id: str, api_key: str | None = None) -> dict:
    """
    ID Converter batch chunk conversion task.

    Converts all text chunks sequentially using the glossary.
    Each chunk is processed with context from the previous chunk.

    Pipeline:
    1. PENDING -> GENERATING: Process chunks one by one
    2. For each chunk: Update progress in Firestore
    3. GENERATING -> COMPLETED: All chunks done

    The worker maintains state in Firestore so it can resume after restart.

    Args:
        job_id: The job ID in Firestore job_queue collection
        api_key: Optional custom API key (passed through task queue, not stored)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.id_converter_generation import process_batch_conversion

    worker_id = get_worker_id()
    logger.info(f"[{worker_id}] Processing ID converter batch job: {job_id} (custom_key: {bool(api_key)})")

    try:
        result = await process_batch_conversion(job_id, worker_id, api_key)
        logger.info(f"[{worker_id}] ID converter batch job {job_id} finished with status: {result.get('status')}")
        return result

    except Exception as e:
        logger.exception(f"[{worker_id}] Unhandled error in ID converter batch job {job_id}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_failed_id_converter_job(
    job_id: str,
    delay_seconds: float = 0,
    api_key: str | None = None,
) -> dict:
    """
    Retry a failed ID converter job after a delay.

    Automatically determines job type (glossary or batch) and routes
    to the appropriate handler.

    Args:
        job_id: The job ID to retry
        delay_seconds: Delay before processing
        api_key: Optional API key (if not provided, uses settings fallback)

    Returns:
        dict with status and result information
    """
    import asyncio
    from app.models.job import JobType
    from app.services.firestore import get_job_queue_service

    if delay_seconds > 0:
        logger.info(f"Waiting {delay_seconds}s before retrying ID converter job {job_id}")
        await asyncio.sleep(delay_seconds)

    # Determine job type and route to correct handler
    job_queue_service = get_job_queue_service()
    job = await job_queue_service.get_job(job_id)

    if not job:
        logger.error(f"Cannot retry ID converter job {job_id}: job not found")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    if job.type == JobType.ID_CONVERTER_GLOSSARY:
        return await process_id_converter_glossary_job(job_id, api_key)
    elif job.type == JobType.ID_CONVERTER_BATCH:
        return await process_id_converter_batch_job(job_id, api_key)
    else:
        logger.error(f"Cannot retry job {job_id}: unexpected type {job.type}")
        return {"job_id": job_id, "status": "error", "error": f"Unexpected job type: {job.type}"}


# ============================================================================
# Story Splitter Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_story_splitter_job(job_id: str, api_key: str | None = None) -> dict:
    """
    Story splitter task.

    Splits a story into multiple parts with cliffhanger analysis.

    Pipeline:
    1. PENDING -> GENERATING: Call Gemini to analyze and split text
    2. GENERATING -> COMPLETED: Update Firestore with split parts

    Args:
        job_id: The job ID in Firestore job_queue collection
        api_key: Optional custom API key (passed through task queue, not stored)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.story_splitter_generation import process_story_splitter

    logger.info(f"[STORY-SPLITTER-TASK] ========== Starting story splitter job {job_id} ==========")
    logger.info(f"[STORY-SPLITTER-TASK] Has custom API key: {bool(api_key)}")

    try:
        result = await process_story_splitter(job_id, api_key)
        logger.info(f"[STORY-SPLITTER-TASK] Job {job_id} completed: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[STORY-SPLITTER-TASK] Job {job_id} failed with exception: {e}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_failed_story_splitter_job(
    job_id: str,
    delay_seconds: int = 0,
    api_key: str | None = None,
) -> dict:
    """
    Retry a failed story splitter job after a delay.

    This task is scheduled when a transient error occurs and the job
    should be retried after some backoff period.
    """
    import asyncio

    if delay_seconds > 0:
        logger.info(f"Waiting {delay_seconds}s before retrying story splitter job {job_id}")
        await asyncio.sleep(delay_seconds)

    return await process_story_splitter_job(job_id, api_key)


# ============================================================================
# Character Labeling Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_character_labeling_job(job_id: str, api_key: str | None = None) -> dict:
    """
    Character labeling task.

    Extracts episode characters and stores a review-only proposal payload.
    It does not write to the character master collections.
    """
    from app.workers.handlers.character_labeling import process_character_labeling

    worker_id = get_worker_id()
    logger.info(f"[{worker_id}] Processing character labeling job: {job_id} (custom_key: {bool(api_key)})")

    try:
        result = await process_character_labeling(job_id, worker_id, api_key)
        logger.info(f"[{worker_id}] Character labeling job {job_id} finished with status: {result.get('status')}")
        return result

    except Exception as e:
        logger.exception(f"[{worker_id}] Unhandled error in character labeling job {job_id}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_failed_character_labeling_job(
    job_id: str,
    delay_seconds: float = 0,
    api_key: str | None = None,
) -> dict:
    """Retry a failed character labeling job after a delay."""
    import asyncio

    if delay_seconds > 0:
        logger.info(f"Waiting {delay_seconds}s before retrying character labeling job {job_id}")
        await asyncio.sleep(delay_seconds)

    return await process_character_labeling_job(job_id, api_key)


# ============================================================================
# Storyboard Generation Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_storyboard_job(job_id: str, api_key: str | None = None) -> dict:
    """
    Storyboard generation task.

    Generates scenes, clips, and voice prompts from source text.

    Pipeline:
    1. PENDING -> GENERATING: Call Gemini to generate storyboard
    2. GENERATING -> COMPLETED: Update Firestore with scenes and clips

    Args:
        job_id: The job ID in Firestore job_queue collection
        api_key: Optional custom API key (passed through task queue, not stored)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.storyboard_generation import process_storyboard

    logger.info(f"[STORYBOARD-TASK] ========== Starting storyboard job {job_id} ==========")
    logger.info(f"[STORYBOARD-TASK] Has custom API key: {bool(api_key)}")

    try:
        result = await process_storyboard(job_id, api_key)
        logger.info(f"[STORYBOARD-TASK] Job {job_id} completed: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[STORYBOARD-TASK] Job {job_id} failed with exception: {e}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def process_storyboard_reference_job(job_id: str, api_key: str | None = None) -> dict:
    """
    Storyboard generation task (reference-style prompt variant).

    Uses a separate handler entrypoint so A/B comparison can be done safely
    without changing the default storyboard task behavior.
    """
    from app.workers.handlers.storyboard_generation import process_storyboard_reference

    logger.info(f"[STORYBOARD-REF-TASK] ========== Starting storyboard job {job_id} ==========")
    logger.info(f"[STORYBOARD-REF-TASK] Has custom API key: {bool(api_key)}")

    try:
        result = await process_storyboard_reference(job_id, api_key)
        logger.info(f"[STORYBOARD-REF-TASK] Job {job_id} completed: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[STORYBOARD-REF-TASK] Job {job_id} failed with exception: {e}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_failed_storyboard_job(
    job_id: str,
    delay_seconds: int = 0,
    api_key: str | None = None,
) -> dict:
    """
    Retry a failed storyboard job after a delay.

    This task is scheduled when a transient error occurs and the job
    should be retried after some backoff period.
    """
    import asyncio

    if delay_seconds > 0:
        logger.info(f"Waiting {delay_seconds}s before retrying storyboard job {job_id}")
        await asyncio.sleep(delay_seconds)

    return await process_storyboard_job(job_id, api_key)


# ============================================================================
# I2V Storyboard Generation Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_i2v_storyboard_job(job_id: str, api_key: str | None = None) -> dict:
    """
    I2V storyboard generation task.

    Generates scenes, clips, and voice prompts from manga panel images.

    Pipeline:
    1. PENDING -> PREPARING: Download panel images from S3
    2. PREPARING -> GENERATING: Call Gemini with images + prompt
    3. GENERATING -> COMPLETED: Update Firestore with scenes and clips

    Args:
        job_id: The job ID in Firestore job_queue collection
        api_key: Optional custom API key (passed through task queue, not stored)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.i2v_storyboard_generation import process_i2v_storyboard

    worker_id = get_worker_id()
    logger.info(f"[I2V-STORYBOARD-TASK] ========== Starting I2V storyboard job {job_id} ==========")
    logger.info(f"[I2V-STORYBOARD-TASK] Has custom API key: {bool(api_key)}")

    try:
        result = await process_i2v_storyboard(job_id, api_key, worker_id)
        logger.info(f"[I2V-STORYBOARD-TASK] Job {job_id} completed: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[I2V-STORYBOARD-TASK] Job {job_id} failed with exception: {e}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_failed_i2v_storyboard_job(
    job_id: str,
    delay_seconds: int = 0,
    api_key: str | None = None,
) -> dict:
    """
    Retry a failed I2V storyboard job after a delay.
    """
    import asyncio

    if delay_seconds > 0:
        logger.info(f"Waiting {delay_seconds}s before retrying I2V storyboard job {job_id}")
        await asyncio.sleep(delay_seconds)

    return await process_i2v_storyboard_job(job_id, api_key)


# ============================================================================
# Panel Splitter Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_panel_splitter_job(
    job_id: str,
    image_url: str,
    api_key: str | None = None,
) -> dict:
    """
    Panel splitter task.

    Detects panels in manga/comic page and crops them.

    Pipeline:
    1. PENDING -> GENERATING: Call Gemini to detect panels
    2. GENERATING -> UPLOADING: Crop panels and upload to S3
    3. UPLOADING -> COMPLETED: Update Firestore with panel URLs

    Args:
        job_id: The job ID in Firestore job_queue collection
        image_url: S3/CloudFront URL of the page image (uploaded by frontend)
        api_key: Optional custom API key (passed through task queue, not stored)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.panel_splitter_generation import process_panel_splitter

    logger.info(f"[PANEL-SPLITTER-TASK] ========== Starting panel splitter job {job_id} ==========")
    logger.info(f"[PANEL-SPLITTER-TASK] Has custom API key: {bool(api_key)}")
    logger.info(f"[PANEL-SPLITTER-TASK] Image URL: {image_url[:80] if image_url else 'None'}...")

    try:
        result = await process_panel_splitter(job_id, image_url, api_key)
        logger.info(f"[PANEL-SPLITTER-TASK] Job {job_id} completed: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[PANEL-SPLITTER-TASK] Job {job_id} failed with exception: {e}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_failed_panel_splitter_job(
    job_id: str,
    image_url: str,
    delay_seconds: int = 0,
    api_key: str | None = None,
) -> dict:
    """
    Retry a failed panel splitter job after a delay.

    This task is scheduled when a transient error occurs and the job
    should be retried after some backoff period.
    """
    import asyncio

    if delay_seconds > 0:
        logger.info(f"Waiting {delay_seconds}s before retrying panel splitter job {job_id}")
        await asyncio.sleep(delay_seconds)

    return await process_panel_splitter_job(job_id, image_url, api_key)


# ============================================================================
# Video Splitter Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_video_splitter_job(
    job_id: str,
    s3_video_url: str,
    api_key: str | None = None,
) -> dict:
    """
    Video splitter task.

    Probes a video, detects shots via PySceneDetect, sub-splits shots > 10s,
    uploads clip segments and extracted audio to S3, and writes a shot manifest
    to Firestore.

    Pipeline:
    1. PENDING -> PREPARING: download video, probe metadata, detect shots
    2. PREPARING -> GENERATING: cut segments and upload to S3
    3. GENERATING -> UPLOADING: extract audio and upload to S3
    4. UPLOADING -> COMPLETED: persist manifest to Firestore

    Args:
        job_id: The job ID in Firestore job_queue collection
        s3_video_url: S3/CloudFront URL of the source video
        api_key: Optional custom API key (passed through task queue, not stored)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.video_splitter_generation import (
        process_video_splitter_generation,
    )

    logger.info(
        f"[VIDEO-SPLITTER-TASK] ========== Starting video splitter job {job_id} =========="
    )
    logger.info(f"[VIDEO-SPLITTER-TASK] Has custom API key: {bool(api_key)}")
    logger.info(
        f"[VIDEO-SPLITTER-TASK] Video URL: {s3_video_url[:80] if s3_video_url else 'None'}..."
    )

    try:
        result = await process_video_splitter_generation(job_id, s3_video_url, api_key)
        logger.info(
            f"[VIDEO-SPLITTER-TASK] Job {job_id} completed: {result.get('status', 'unknown')}"
        )
        return result
    except Exception as e:
        logger.exception(f"[VIDEO-SPLITTER-TASK] Job {job_id} failed with exception: {e}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_failed_video_splitter_job(
    job_id: str,
    s3_video_url: str,
    delay_seconds: int = 0,
    api_key: str | None = None,
) -> dict:
    """
    Retry a failed video splitter job after a delay.

    Scheduled when a transient error occurs and the job should be retried
    after some backoff period.
    """
    import asyncio

    if delay_seconds > 0:
        logger.info(
            f"[VIDEO-SPLITTER-TASK] Waiting {delay_seconds}s before retrying job {job_id}"
        )
        await asyncio.sleep(delay_seconds)

    return await process_video_splitter_job(job_id, s3_video_url, api_key)


# ============================================================================
# Panel Colorizer Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_panel_colorizer_job(
    job_id: str,
    image_base64: str,
    reference_images: list[dict] | None = None,
    api_key: str | None = None,
    inpaint_mask_base64: str = "",
    cascade_image_base64: str = "",
    user_characters: list[dict] | None = None,
) -> dict:
    """
    Main panel colorizer generation task.

    Colorizes B&W manga panels into full-color anime-style images.

    Args:
        job_id: The job ID in Firestore job_queue collection
        image_base64: Base64 encoded image (passed through task queue)
        reference_images: List of {base64, mime_type} dicts for color references
        api_key: Optional custom API key
        inpaint_mask_base64: Base64 PNG mask for inpaint mode (white=edit, black=keep)
        cascade_image_base64: Base64 of nearest preceding colorized panel (pixelated before Gemini)
        user_characters: Per-character colour assignments [{name, description, reference_base64, reference_mime_type, colors: [{role, hex}]}]

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.panel_colorizer_generation import process_panel_colorizer_generation

    worker_id = get_worker_id()
    logger.info(f"[{worker_id}] Processing panel colorizer job: {job_id} (custom_key: {bool(api_key)})")

    try:
        result = await process_panel_colorizer_generation(
            job_id, image_base64, reference_images or [], worker_id, api_key,
            inpaint_mask_base64, cascade_image_base64, user_characters or [],
        )
        logger.info(f"[{worker_id}] Panel colorizer job {job_id} finished: {result.get('status')}")
        return result

    except Exception as e:
        logger.exception(f"[{worker_id}] Unhandled error in panel colorizer job {job_id}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_failed_panel_colorizer_job(
    job_id: str,
    delay_seconds: float = 0,
    image_base64: str = "",
    reference_images: list[dict] | None = None,
    api_key: str | None = None,
    inpaint_mask_base64: str = "",
    cascade_image_base64: str = "",
    user_characters: list[dict] | None = None,
) -> dict:
    """Retry a failed panel colorizer job after a delay."""
    import asyncio

    if delay_seconds > 0:
        logger.info(f"Waiting {delay_seconds}s before retrying panel colorizer job {job_id}")
        await asyncio.sleep(delay_seconds)

    return await process_panel_colorizer_job(
        job_id, image_base64, reference_images, api_key,
        inpaint_mask_base64, cascade_image_base64, user_characters,
    )


# ============================================================================
# Storyboard Editor Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_storyboard_editor_job(job_id: str, api_key: str | None = None) -> dict:
    """
    Storyboard editor generation/remix task.

    Generates or remixes anime frames from manga panels using Gemini.

    Pipeline:
    1. PENDING -> PREPARING: Fetch reference/asset images from S3
    2. PREPARING -> GENERATING: Call Gemini API (generate or remix)
    3. GENERATING -> UPLOADING: Upload result to S3
    4. UPLOADING -> COMPLETED: Update Firestore with image URL

    Args:
        job_id: The job ID in Firestore job_queue collection
        api_key: Optional custom API key (passed through task queue, not stored)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.storyboard_editor_generation import process_storyboard_editor_generation

    worker_id = get_worker_id()
    logger.info(f"[STORYBOARD-EDITOR-TASK] ========== Starting job {job_id} ==========")
    logger.info(f"[STORYBOARD-EDITOR-TASK] Has custom API key: {bool(api_key)}")

    try:
        result = await process_storyboard_editor_generation(job_id, worker_id, api_key)
        logger.info(f"[STORYBOARD-EDITOR-TASK] Job {job_id} completed: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[STORYBOARD-EDITOR-TASK] Job {job_id} failed with exception: {e}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_failed_storyboard_editor_job(
    job_id: str,
    delay_seconds: float = 0,
    api_key: str | None = None,
) -> dict:
    """Retry a failed storyboard editor job after a delay."""
    import asyncio

    if delay_seconds > 0:
        logger.info(f"Waiting {delay_seconds}s before retrying storyboard editor job {job_id}")
        await asyncio.sleep(delay_seconds)

    return await process_storyboard_editor_job(job_id, api_key)


# ============================================================================
# Video Inpaint Tasks

@broker.task
@isolate_job_scope
async def process_video_inpaint_job(job_id: str) -> dict:
    """
    Video inpainting (object insertion) task using Vertex AI Veo 2.

    Pipeline:
    1. PENDING → SUBMITTED: Submit to Vertex AI predictLongRunning
    2. SUBMITTED → POLLING: Poll fetchPredictOperation for completion
    3. POLLING → UPLOADING: Download output video from GCS
    4. UPLOADING → COMPLETED: Upload to S3, update Firestore

    Args:
        job_id: The job ID in Firestore job_queue collection

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.video_inpaint_generation import process_video_inpaint_generation

    worker_id = get_worker_id()
    logger.info(f"[{worker_id}] Processing video inpaint job: {job_id}")

    try:
        result = await process_video_inpaint_generation(job_id, worker_id)
        logger.info(f"[{worker_id}] Video inpaint job {job_id} finished: {result.get('status')}")
        return result

    except Exception as e:
        logger.exception(f"[{worker_id}] Unhandled error in video inpaint job {job_id}")

@broker.task
@isolate_job_scope
async def retry_failed_video_inpaint_job(
    job_id: str,
    delay_seconds: float = 0,
) -> dict:
    """Retry a failed video inpaint job after a delay."""
    import asyncio

    if delay_seconds > 0:
        logger.info(f"Waiting {delay_seconds}s before retrying video inpaint job {job_id}")
        await asyncio.sleep(delay_seconds)

    return await process_video_inpaint_job(job_id)


# ============================================================================
# Video Restyle Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_video_restyle_job(job_id: str, api_key: str | None = None) -> dict:
    """
    Video restyle (style-transfer) task using Seedance reference-to-video.

    Pipeline:
    1. PENDING → SUBMITTED: Submit to Seedance with reference_video_url
    2. SUBMITTED → POLLING: Poll Seedance for completion
    3. POLLING → UPLOADING: Download restyled clip
    4. UPLOADING → COMPLETED: Upload to S3, update Firestore

    Args:
        job_id: The job ID in Firestore job_queue collection
        api_key: Optional custom API key (passed through task queue, not stored)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.video_restyle_generation import process_video_restyle_generation

    worker_id = get_worker_id()
    logger.info(
        f"[VIDEO-RESTYLE-TASK] ========== Starting video restyle job {job_id} =========="
    )
    logger.info(f"[VIDEO-RESTYLE-TASK] Has custom API key: {bool(api_key)}")

    try:
        result = await process_video_restyle_generation(job_id, api_key, worker_id)
        logger.info(
            f"[VIDEO-RESTYLE-TASK] Job {job_id} completed: {result.get('status', 'unknown')}"
        )
        return result
    except Exception as e:
        logger.exception(f"[VIDEO-RESTYLE-TASK] Job {job_id} failed with exception: {e}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_failed_video_restyle_job(
    job_id: str,
    delay_seconds: float = 0,
    api_key: str | None = None,
) -> dict:
    """Retry a failed video restyle job after a delay."""
    import asyncio

    if delay_seconds > 0:
        logger.info(
            f"[VIDEO-RESTYLE-TASK] Waiting {delay_seconds}s before retrying job {job_id}"
        )
        await asyncio.sleep(delay_seconds)

    return await process_video_restyle_job(job_id, api_key)


# ============================================================================
# Video Assemble Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_video_assemble_job(job_id: str) -> dict:
    """
    Video assemble task: concat restyled segments + conditional audio mux.

    Pipeline:
    1. PENDING → PREPARING: gather restyle_job_ids from Firestore
    2. PREPARING: poll until all child restyle jobs are completed
    3. PREPARING → GENERATING: download segments, normalize codecs, ffmpeg concat
    4. GENERATING → UPLOADING: conditional audio mux (Route A or B)
    5. UPLOADING → COMPLETED: upload assembled video, write assembled_video_url

    Args:
        job_id: The job ID in Firestore job_queue collection

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.video_assemble_generation import (
        process_video_assemble_generation,
    )

    worker_id = get_worker_id()
    logger.info(f"[VIDEO-ASSEMBLE-TASK] Starting video assemble job {job_id}")

    try:
        result = await process_video_assemble_generation(job_id, worker_id)
        logger.info(
            f"[VIDEO-ASSEMBLE-TASK] Job {job_id} completed: "
            f"{result.get('status', 'unknown')}"
        )
        return result
    except Exception as e:
        logger.exception(f"[VIDEO-ASSEMBLE-TASK] Job {job_id} failed: {e}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


@broker.task
@isolate_job_scope
async def retry_failed_video_assemble_job(
    job_id: str,
    delay_seconds: float = 0,
) -> dict:
    """Retry a failed video assemble job after a delay."""
    import asyncio

    if delay_seconds > 0:
        await asyncio.sleep(delay_seconds)

    return await process_video_assemble_job(job_id)


# ============================================================================
# Audio Export Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_audio_export_job(job_id: str, api_key: str | None = None) -> dict:
    """
    Audio export task: per-clip ElevenLabs TTS + ffmpeg mux, zipped and uploaded.

    Args:
        job_id: The job ID in Firestore job_queue collection
        api_key: Optional ElevenLabs key override (falls back to settings)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.audio_export_generation import (
        process_audio_export_generation,
    )

    worker_id = get_worker_id()
    logger.info(f"[AUDIO-EXPORT-TASK] Starting audio export job {job_id}")

    try:
        result = await process_audio_export_generation(job_id, worker_id, api_key)
        logger.info(
            f"[AUDIO-EXPORT-TASK] Job {job_id} completed: "
            f"{result.get('status', 'unknown')}"
        )
        return result
    except Exception as e:
        logger.exception(f"[AUDIO-EXPORT-TASK] Job {job_id} failed: {e}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


# ============================================================================
# Audio Embed Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_audio_embed_job(job_id: str, api_key: str | None = None) -> dict:
    """
    Audio embed task: single-clip ElevenLabs TTS (or cache reuse) + ffmpeg mux.

    Args:
        job_id: The job ID in Firestore job_queue collection
        api_key: Optional ElevenLabs key override (falls back to settings)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.audio_embed_generation import (
        process_audio_embed_generation,
    )

    worker_id = get_worker_id()
    logger.info(f"[AUDIO-EMBED-TASK] Starting audio embed job {job_id}")

    try:
        result = await process_audio_embed_generation(job_id, worker_id, api_key)
        logger.info(
            f"[AUDIO-EMBED-TASK] Job {job_id} completed: "
            f"{result.get('status', 'unknown')}"
        )
        return result
    except Exception as e:
        logger.exception(f"[AUDIO-EMBED-TASK] Job {job_id} failed: {e}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


# ============================================================================
# RC3 Script Tasks (#980)
# ============================================================================

@broker.task
@isolate_job_scope
async def process_rc3_script_job(job_id: str) -> dict:
    """RC3 task: story understanding (01) then adaptation script (02) on one source text."""
    from app.workers.handlers.rc3_script_generation import process_rc3_script

    logger.info(f"[RC3-SCRIPT-TASK] Starting RC3 script job {job_id}")

    try:
        # Phase 0 P0-4e (SR-16): the job's user may use its project, checked before the handler reads anything.
        from app.workers import rc3_job_access

        if not await rc3_job_access.may_run(job_id):
            return rc3_job_access.refused(job_id)

        # Audit P0.2: a lease the reaper can see expire if this worker dies.
        from app.runtime.lease import job_lease

        async with job_lease(job_id):
            result = await process_rc3_script(job_id)
        logger.info(f"[RC3-SCRIPT-TASK] Job {job_id} finished: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[RC3-SCRIPT-TASK] Job {job_id} failed with exception: {e}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


# ============================================================================
# RC3 Direction Tasks (#981)
# ============================================================================

@broker.task
@isolate_job_scope
async def process_rc3_direction_job(job_id: str) -> dict:
    """RC3 task: direction (03) on a run's approved script."""
    from app.workers.handlers.rc3_direction_generation import process_rc3_direction

    logger.info(f"[RC3-DIRECTION-TASK] Starting RC3 direction job {job_id}")

    try:
        # Phase 0 P0-4e (SR-16): the job's user may use its project, checked before the handler reads anything.
        from app.workers import rc3_job_access

        if not await rc3_job_access.may_run(job_id):
            return rc3_job_access.refused(job_id)

        # Audit P0.2: a lease the reaper can see expire if this worker dies.
        from app.runtime.lease import job_lease

        async with job_lease(job_id):
            result = await process_rc3_direction(job_id)
        logger.info(f"[RC3-DIRECTION-TASK] Job {job_id} finished: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[RC3-DIRECTION-TASK] Job {job_id} failed with exception: {e}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


# ============================================================================
# RC3 Storyboard Tasks (#982)
# ============================================================================

@broker.task
@isolate_job_scope
async def process_rc3_storyboard_job(job_id: str) -> dict:
    """RC3 task: storyboard (05) on an approved direction, then one frame job per shot."""
    from app.workers.handlers.rc3_storyboard_generation import process_rc3_storyboard

    logger.info(f"[RC3-STORYBOARD-TASK] Starting RC3 storyboard job {job_id}")

    try:
        # Phase 0 P0-4e (SR-16): the job's user may use its project, checked before the handler reads anything.
        from app.workers import rc3_job_access

        if not await rc3_job_access.may_run(job_id):
            return rc3_job_access.refused(job_id)

        # Audit P0.2: a lease the reaper can see expire if this worker dies.
        from app.runtime.lease import job_lease

        # CC-4 (rc4_cast_context_enabled): the job builds the Step 3 package once, for every reader of the job.
        from app.services import rc4_cast_context

        with rc4_cast_context.job_scope():
            async with job_lease(job_id):
                result = await process_rc3_storyboard(job_id)
        logger.info(f"[RC3-STORYBOARD-TASK] Job {job_id} finished: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[RC3-STORYBOARD-TASK] Job {job_id} failed with exception: {e}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


@broker.task
@isolate_job_scope
async def process_rc3_frame_job(job_id: str) -> dict:
    """RC3 task: draw one shot's first frame."""
    from app.workers.handlers.rc3_frame_generation import go_on_after_frame, process_rc3_frame

    logger.info(f"[RC3-FRAME-TASK] Starting RC3 frame job {job_id}")

    try:
        # Phase 0 P0-4e (SR-16): the job's user may use its project, checked before the handler reads anything.
        from app.workers import rc3_job_access

        if not await rc3_job_access.may_run(job_id):
            return rc3_job_access.refused(job_id)

        # Audit P0.2: a lease the reaper can see expire if this worker dies.
        from app.runtime.lease import job_lease

        # CC-4 (rc4_cast_context_enabled): the job builds the Step 3 package once, for every reader of the job.
        from app.services import rc4_cast_context

        # Each run is a paid picture: a message delivered twice, or a job that ended or lost its shot, is not run.
        from app.services.firestore import JobQueueService, get_job_queue_service

        taken = await get_job_queue_service().begin_frame_job(job_id)
        if taken == JobQueueService.FRAME_DRAWN:
            await go_on_after_frame(job_id)
        if taken != JobQueueService.FRAME_RUN:
            return {"job_id": job_id, "status": "skipped"}
        with rc4_cast_context.job_scope():
            async with job_lease(job_id):
                result = await process_rc3_frame(job_id)
        logger.info(f"[RC3-FRAME-TASK] Job {job_id} finished: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[RC3-FRAME-TASK] Job {job_id} failed with exception: {e}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


# ============================================================================
# RC3 Video Tasks (#983)
# ============================================================================

@broker.task
@isolate_job_scope
async def process_rc3_video_request_job(job_id: str) -> dict:
    """RC3 task: build the generation plan on an approved storyboard, then run 06."""
    from app.workers.handlers.rc3_video_request_generation import process_rc3_video_request

    logger.info(f"[RC3-VIDEO-TASK] Starting RC3 video request job {job_id}")

    try:
        # Phase 0 P0-4e (SR-16): the job's user may use its project, checked before the handler reads anything.
        from app.workers import rc3_job_access

        if not await rc3_job_access.may_run(job_id):
            return rc3_job_access.refused(job_id)

        # Audit P0.2: a lease the reaper can see expire if this worker dies.
        from app.runtime.lease import job_lease

        # CC-4 (rc4_cast_context_enabled): the job builds the Step 3 package once, for every reader of the job.
        from app.services import rc4_cast_context

        with rc4_cast_context.job_scope():
            async with job_lease(job_id):
                result = await process_rc3_video_request(job_id)
        logger.info(f"[RC3-VIDEO-TASK] Job {job_id} finished: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[RC3-VIDEO-TASK] Job {job_id} failed with exception: {e}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


@broker.task
@isolate_job_scope
async def process_rc3_clip_job(job_id: str) -> dict:
    """RC3 task: generate one shot's silent Seedance clip, then chain to the next queued shot."""
    from app.workers.handlers.rc3_clip_generation import process_rc3_clip

    logger.info(f"[RC3-CLIP-TASK] Starting RC3 clip job {job_id}")

    try:
        # Phase 0 P0-4e (SR-16): the job's user may use its project, checked before the handler reads anything.
        from app.workers import rc3_job_access

        if not await rc3_job_access.may_run(job_id):
            return rc3_job_access.refused(job_id)

        # Audit P0.2: a lease the reaper can see expire if this worker dies.
        from app.runtime.lease import job_lease

        # CC-4 (rc4_cast_context_enabled): the job builds the Step 3 package once, for every reader of the job.
        from app.services import rc4_cast_context

        with rc4_cast_context.job_scope():
            async with job_lease(job_id):
                result = await process_rc3_clip(job_id)
        logger.info(f"[RC3-CLIP-TASK] Job {job_id} finished: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[RC3-CLIP-TASK] Job {job_id} failed with exception: {e}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


@broker.task
@isolate_job_scope
async def process_rc3_cut_job(job_id: str) -> dict:
    """RC3 task: cut one plan's clips into a single captioned video (#1017)."""
    from app.workers.handlers.rc3_cut_generation import process_rc3_cut

    logger.info(f"[RC3-CUT-TASK] Starting RC3 cut job {job_id}")

    try:
        # Phase 0 P0-4e (SR-16): the job's user may use its project, checked before the handler reads anything.
        from app.workers import rc3_job_access

        if not await rc3_job_access.may_run(job_id):
            return rc3_job_access.refused(job_id)

        # Audit P0.2: a lease the reaper can see expire if this worker dies.
        from app.runtime.lease import job_lease

        async with job_lease(job_id):
            result = await process_rc3_cut(job_id)
        logger.info(f"[RC3-CUT-TASK] Job {job_id} finished: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[RC3-CUT-TASK] Job {job_id} failed with exception: {e}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


@broker.task
@isolate_job_scope
async def process_rc3_semantic_review_job(job_id: str) -> dict:
    """RC3 task: compare a ready script's meaning with its source (07, #1059)."""
    from app.workers.handlers.rc3_semantic_review_generation import process_rc3_semantic_review

    logger.info(f"[RC3-REVIEW-TASK] Starting RC3 semantic review job {job_id}")

    try:
        # Phase 0 P0-4e (SR-16): the job's user may use its project, checked before the handler reads anything.
        from app.workers import rc3_job_access

        if not await rc3_job_access.may_run(job_id):
            return rc3_job_access.refused(job_id)

        from app.runtime.lease import job_lease

        async with job_lease(job_id):
            result = await process_rc3_semantic_review(job_id)
        logger.info(f"[RC3-REVIEW-TASK] Job {job_id} finished: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[RC3-REVIEW-TASK] Job {job_id} failed with exception: {e}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


@broker.task
@isolate_job_scope
async def process_rc3_character_cards(project_id: str, fill_id: str, uid: str) -> dict:
    """Step 3 task (owner decision 2026-12-19): fill the character cards from the story. Its document, not a job, says how
    it stands (``projects/{id}/rc3Step3/fill``); a task delivered twice pays once (``rc3_step3_fill.run_fill``)."""
    from app.api.deps import CurrentUser
    from app.api.video_key_access import has_project_access
    from app.services import rc3_step3_fill
    from app.services.firestore import get_db
    from app.services.rc3_step3_store import Rc3Step3Store

    if not await has_project_access(project_id, CurrentUser(uid=uid)):
        logger.warning(f"[STEP3-FILL-TASK] {project_id}: refused, its user may not use the project")
        await rc3_step3_fill.finish(get_db(), project_id, fill_id, {"status": "failed", "error": "forbidden"})
        return {"status": "failed", "error": "forbidden"}
    result = await rc3_step3_fill.run_fill(get_db(), Rc3Step3Store(get_db()), project_id, fill_id, uid)
    logger.info(f"[STEP3-FILL-TASK] {project_id}/{fill_id}: {result}")
    return result


@broker.task
@isolate_job_scope
async def process_rc4_first_viewer(cut_id: str, look_id: str, uid: str) -> dict:
    """Step 7 task (Step 6 story audit, part 4): a first viewer watches a finished cut. The cut's own document says how it
    stands (``firstViewer``); a task delivered twice pays once (``rc4_first_viewer.take``)."""
    from fastapi import HTTPException

    from app.api.deps import CurrentUser
    from app.api.rc3_access import require_series_of_project_access
    from app.api.video_key_access import has_project_access
    from app.services import rc4_first_viewer
    from app.services.firestore import get_job_queue_service, get_rc3_run_service

    job = await get_job_queue_service().get_job(cut_id)
    if job is None:
        return {"status": "failed", "error": "not_found"}
    runs = get_rc3_run_service()
    allowed = await has_project_access(job.project_id, CurrentUser(uid=uid))
    if allowed:
        try:  # as ``rc3_job_access.may_run``: the series the project names now, for who asked
            await require_series_of_project_access(job.project_id, CurrentUser(uid=uid))
        except HTTPException:
            allowed = False
    if not allowed:
        logger.warning(f"[FIRST-VIEWER-TASK] {cut_id}: refused, its user may not use the project")
        await rc4_first_viewer.finish(runs, rc4_first_viewer.ids_of(job), look_id, {"status": "failed", "error": "forbidden"})
        return {"status": "failed", "error": "forbidden"}
    result = await rc4_first_viewer.run(runs, job, look_id, uid)
    logger.info(f"[FIRST-VIEWER-TASK] {cut_id}/{look_id}: {result}")
    return result


@broker.task
@isolate_job_scope
async def process_rc4_scene_restage(project_id: str, run_id: str, direction_id: str, restaging_id: str, uid: str) -> dict:
    """Step 4 task (stage 4B): one scene staged again with a person's decisions, or (4C) words of its shots written again. Its document says how it stands
    (``directions/{d}/sceneRestagings/{id}``); a task delivered twice pays once (``rc4_scene_restage.take``)."""
    from fastapi import HTTPException

    from app.api.deps import CurrentUser
    from app.api.rc3_access import require_series_of_project_access
    from app.api.video_key_access import has_project_access
    from app.core import rc4_scene_restage as core
    from app.services import rc4_scene_restage
    from app.services.firestore import get_rc3_run_service

    runs, ids = get_rc3_run_service(), (project_id, run_id, direction_id)
    refused = None if core.on() else "switched_off"
    if refused is None:
        try:
            allowed = await has_project_access(project_id, CurrentUser(uid=uid))
            if allowed:
                await require_series_of_project_access(project_id, CurrentUser(uid=uid))
        except HTTPException:
            allowed = False
        refused = None if allowed else "forbidden"
    if refused:
        logger.warning(f"[SCENE-RESTAGE-TASK] {restaging_id}: {refused}")
        await rc4_scene_restage.finish(runs, ids, restaging_id, core.FAILED, refused, untaken=True)  # another delivery may be at work
        return {"status": core.FAILED, "error": refused}
    result = await rc4_scene_restage.run(runs, ids, restaging_id, uid)
    logger.info(f"[SCENE-RESTAGE-TASK] {direction_id}/{restaging_id}: {result}")
    return result


@broker.task
@isolate_job_scope
async def process_rc3_place_plan(project_id: str, kind: str, run_id: str, uid: str) -> dict:
    """Step 3 task (owner decision 2026-12-19): work out the places from the script (``kind`` "plan"), or draw their
    pictures ("pictures"). Its document says how it stands (``projects/{id}/rc3PlacePlan/{kind}``); a task delivered
    twice pays once."""
    from app.api.deps import CurrentUser
    from app.api.video_key_access import has_project_access
    from app.services import rc3_place_plan
    from app.services.firestore import get_db

    if not await has_project_access(project_id, CurrentUser(uid=uid)):
        logger.warning(f"[PLACE-PLAN-TASK] {project_id}: refused, its user may not use the project")
        await rc3_place_plan.finish(get_db(), project_id, kind, run_id, {"status": "failed", "error": "forbidden"})
        return {"status": "failed", "error": "forbidden"}
    work = rc3_place_plan.run_pictures if kind == rc3_place_plan.PICTURES else rc3_place_plan.run_plan
    result = await work(get_db(), project_id, run_id, uid)
    logger.info(f"[PLACE-PLAN-TASK] {project_id}/{kind}/{run_id}: {result}")
    return result


@broker.task
@isolate_job_scope
async def process_rc3_music_job(job_id: str) -> dict:
    """RC3 task: make one instrumental music track for a video plan (#1044)."""
    from app.workers.handlers.rc3_music_generation import process_rc3_music

    logger.info(f"[RC3-MUSIC-TASK] Starting RC3 music job {job_id}")

    try:
        # Phase 0 P0-4e (SR-16): the job's user may use its project, checked before the handler reads anything.
        from app.workers import rc3_job_access

        if not await rc3_job_access.may_run(job_id):
            return rc3_job_access.refused(job_id)

        result = await process_rc3_music(job_id)
        logger.info(f"[RC3-MUSIC-TASK] Job {job_id} finished: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[RC3-MUSIC-TASK] Job {job_id} failed with exception: {e}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


@broker.task
@isolate_job_scope
async def process_rc3_finished_video_job(job_id: str, s3_video_url: str = "") -> dict:
    """RC3 task: find the cuts of an uploaded finished video (#1186). An empty address is refused by the handler."""
    from app.workers.handlers.rc3_finished_video import process_rc3_finished_video

    logger.info(f"[RC3-FINISHED-VIDEO-TASK] Starting job {job_id}")

    try:
        # Phase 0 P0-4e (SR-16): the job's user may use its project, checked before the handler reads anything.
        from app.workers import rc3_job_access

        if not await rc3_job_access.may_run(job_id):
            return rc3_job_access.refused(job_id)

        result = await process_rc3_finished_video(job_id, s3_video_url)
        logger.info(f"[RC3-FINISHED-VIDEO-TASK] Job {job_id} finished: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[RC3-FINISHED-VIDEO-TASK] Job {job_id} failed with exception: {e}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


# ============================================================================
# Story Adaptation Tasks
# ============================================================================

@broker.task
@isolate_job_scope
async def process_story_adaptation_job(job_id: str, api_key: str | None = None) -> dict:
    """Story adaptation task: restructures story for short-form animation pacing."""
    from app.workers.handlers.story_adaptation_generation import process_story_adaptation

    logger.info(f"[STORY-ADAPTATION-TASK] Starting story adaptation job {job_id}")

    try:
        result = await process_story_adaptation(job_id, api_key)
        logger.info(f"[STORY-ADAPTATION-TASK] Job {job_id} completed: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[STORY-ADAPTATION-TASK] Job {job_id} failed with exception: {e}")
        return {"job_id": job_id, "status": "error", "error": str(e)}

@broker.task
@isolate_job_scope
async def retry_failed_story_adaptation_job(
    job_id: str,
    delay_seconds: int = 0,
    api_key: str | None = None,
) -> dict:
    """Retry a failed story adaptation job after a delay."""
    import asyncio

    if delay_seconds > 0:
        await asyncio.sleep(delay_seconds)

    return await process_story_adaptation_job(job_id, api_key)


@broker.task
@isolate_job_scope
async def process_story_adaptation_enrichment_job(job_id: str, api_key: str | None = None) -> dict:
    """Post-hoc enrichment follow-up, chained by process_story_adaptation_job right
    after the main adaptation completes — reasoning/emotion/action-script/direction
    + QA/live-eval/Gate 4, merged onto the same already-completed job/Firestore doc."""
    from app.workers.handlers.story_adaptation_generation import process_story_adaptation_enrichment

    logger.info(f"[STORY-ADAPTATION-ENRICH-TASK] Starting enrichment for job {job_id}")

    try:
        result = await process_story_adaptation_enrichment(job_id, api_key)
        logger.info(f"[STORY-ADAPTATION-ENRICH-TASK] Job {job_id} enrichment finished: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[STORY-ADAPTATION-ENRICH-TASK] Job {job_id} enrichment raised unexpectedly: {e}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


# ============================================================================
# Direction Analysis Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_direction_analysis_job(job_id: str, api_key: str | None = None) -> dict:
    """Direction analysis task: classifies archetypes and generates Seedance-style video prompts."""
    from app.workers.handlers.direction_analysis_generation import process_direction_analysis

    logger.info(f"[DIRECTION-ANALYSIS-TASK] Starting direction analysis job {job_id}")

    try:
        result = await process_direction_analysis(job_id, api_key)
        logger.info(f"[DIRECTION-ANALYSIS-TASK] Job {job_id} completed: {result.get('status', 'unknown')}")
        return result
    except Exception as e:
        logger.exception(f"[DIRECTION-ANALYSIS-TASK] Job {job_id} failed with exception: {e}")
        return {"job_id": job_id, "status": "error", "error": str(e)}


@broker.task
@isolate_job_scope
async def retry_failed_direction_analysis_job(
    job_id: str,
    delay_seconds: int = 0,
    api_key: str | None = None,
) -> dict:
    """Retry a failed direction analysis job after a delay."""
    import asyncio

    if delay_seconds > 0:
        await asyncio.sleep(delay_seconds)

    return await process_direction_analysis_job(job_id, api_key)


# ============================================================================
# Webtoon Bubble Detect Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_webtoon_bubble_detect_job(
    job_id: str,
    api_key: str | None = None,
) -> dict:
    """
    Main webtoon bubble detect task.

    Detects speech/thought bubbles on a full manga page, assigns each bubble to an
    owner panel by max-overlap, crops and uploads each bubble to S3, and writes the
    result metadata to Firestore.

    Args:
        job_id: The job ID in Firestore job_queue collection
        api_key: Optional custom Gemini API key (passed through task queue, not stored)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.webtoon_bubble_detect_generation import process_webtoon_bubble_detect

    worker_id = get_worker_id()
    logger.info(f"[{worker_id}] Processing bubble detect job: {job_id} (custom_key: {bool(api_key)})")

    try:
        result = await process_webtoon_bubble_detect(job_id, api_key, worker_id)
        logger.info(f"[{worker_id}] Bubble detect job {job_id} finished: {result.get('status')}")
        return result

    except Exception as e:
        logger.exception(f"[{worker_id}] Unhandled error in bubble detect job {job_id}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_webtoon_bubble_detect_job(
    job_id: str,
    delay_seconds: float = 0,
    api_key: str | None = None,
) -> dict:
    """Retry a failed webtoon bubble detect job after a delay."""
    import asyncio

    if delay_seconds > 0:
        logger.info(f"Waiting {delay_seconds}s before retrying bubble detect job {job_id}")
        await asyncio.sleep(delay_seconds)

    return await process_webtoon_bubble_detect_job(job_id, api_key)


# ============================================================================
# Webtoon Reframe Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def process_webtoon_reframe_job(
    job_id: str,
    api_key: str | None = None,
) -> dict:
    """
    Main webtoon panel reframe task.

    Two-step pipeline:
    1. PENDING -> PREPARING: Download source colorized panel from S3
    2. PREPARING -> GENERATING: Step 1 clean (remove text/bubbles) via Gemini,
                                Step 2 scale the cleaned panel to the target column
                                width at its native aspect (deterministic, no outpaint)
    3. GENERATING -> UPLOADING: Upload result to S3
    4. UPLOADING -> COMPLETED: Write result S3 key to Firestore + project subcollection

    Args:
        job_id: The job ID in Firestore job_queue collection
        api_key: Optional custom Gemini API key (passed through task queue, not stored)

    Returns:
        dict with status and result information
    """
    from app.workers.handlers.webtoon_reframe_generation import process_webtoon_reframe_generation

    worker_id = get_worker_id()
    logger.info(f"[{worker_id}] Processing webtoon reframe job: {job_id} (custom_key: {bool(api_key)})")

    try:
        result = await process_webtoon_reframe_generation(job_id, worker_id, api_key)
        logger.info(f"[{worker_id}] Webtoon reframe job {job_id} finished: {result.get('status')}")
        return result

    except Exception as e:
        logger.exception(f"[{worker_id}] Unhandled error in webtoon reframe job {job_id}")
        return {
            "job_id": job_id,
            "status": "error",
            "error": str(e),
        }


@broker.task
@isolate_job_scope
async def retry_webtoon_reframe_job(
    job_id: str,
    delay_seconds: float = 0,
    api_key: str | None = None,
) -> dict:
    """Retry a failed webtoon reframe job after a delay."""
    import asyncio

    if delay_seconds > 0:
        logger.info(f"Waiting {delay_seconds}s before retrying webtoon reframe job {job_id}")
        await asyncio.sleep(delay_seconds)

    return await process_webtoon_reframe_job(job_id, api_key)


# ============================================================================
# Maintenance Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def cleanup_stale_jobs() -> dict:
    """
    Periodic task to clean up stale jobs.

    Finds jobs stuck in active states for too long and moves them to failed/DLQ.
    """
    from datetime import datetime, timezone, timedelta
    from app.models.job import JobStatus
    from app.services.firestore import get_job_queue_service

    logger.info("Running stale job cleanup")
    from app.config import get_settings
    from app.services import expiry_sweep

    # Handoff open item: replay keys and start claims past their expireAt are deleted on every run.
    await expiry_sweep.sweep()

    if get_settings().rc3_durable_runtime_enabled:
        # Audit P0.2: the RC3 reaper (app/runtime/reaper.py). Other job types: not yet.
        from app.runtime import reaper

        counts = await reaper.reap()
        return {"cleaned": sum(counts.values()), **counts}

    # Without the durable runtime this task does nothing, as before (audit PERF-03).
    _ = datetime.now(timezone.utc) - timedelta(minutes=30), JobStatus, get_job_queue_service
    logger.info("Stale job cleanup completed: 0 jobs cleaned (the durable runtime is off)")
    return {"cleaned": 0}


@broker.task
@isolate_job_scope
async def process_dlq_job(dlq_id: str) -> dict:
    """
    Process a job from the dead letter queue.

    This allows manual retry of failed jobs.

    Args:
        dlq_id: The DLQ entry ID

    Returns:
        dict with status information
    """
    logger.info(f"Processing DLQ entry: {dlq_id}")

    # TODO: Implement DLQ processing
    # 1. Fetch DLQ entry
    # 2. Recreate job in job_queue
    # 3. Process the job
    # 4. Update DLQ entry status

    return {"dlq_id": dlq_id, "status": "not_implemented"}


# ============================================================================
# Live Eval Tasks
# ============================================================================


@broker.task
@isolate_job_scope
async def run_live_eval_job(job_id: str, job_type: str, result_dict: dict) -> dict:
    """
    Fire-and-forget live eval task.

    Calls run_eval_for_job and swallows all exceptions so that eval failures
    never surface as DLQ entries or affect the parent job's completed status.

    This task is NOT part of the frontend JobType union and does NOT appear
    in any Firestore onSnapshot subscription.

    Args:
        job_id: The completed job's Firestore ID
        job_type: The completed job's type string
        result_dict: The handler's result dict for the completed job

    Returns:
        dict with eval result or {"status": "eval_error", ...} on failure
    """
    from app.workers.handlers.eval_generation import run_eval_for_job

    try:
        await run_eval_for_job(job_id, job_type, result_dict)
        logger.info(f"[LIVE-EVAL-TASK] Eval for job {job_id} ({job_type}) completed")
        return {"job_id": job_id, "job_type": job_type, "status": "eval_ok"}
    except Exception as e:
        logger.exception(f"[LIVE-EVAL-TASK] Eval for job {job_id} ({job_type}) raised unexpectedly")
        return {
            "job_id": job_id,
            "job_type": job_type,
            "status": "eval_error",
            "error": str(e),
        }


# ============================================================================
# Path B Judge Gate Tasks (#672)
# ============================================================================


@broker.task
@isolate_job_scope
async def run_gate7_judge_job(job_id: str) -> dict:
    """
    Fire-and-forget Gate 7 PropDesigner style/identity judge task (#674).

    Swallows all exceptions so judge failures never surface as DLQ entries or
    affect the parent PropDesigner job's completed status.

    Args:
        job_id: The completed prop_design_sheet job's Firestore ID

    Returns:
        dict with judge result or {"status": "judge_error", ...} on failure
    """
    from app.workers.handlers.prop_design_judge import run_gate7_judge

    try:
        await run_gate7_judge(job_id)
        logger.info(f"[GATE7-JUDGE-TASK] Judge for job {job_id} completed")
        return {"job_id": job_id, "status": "judge_ok"}
    except Exception as e:
        logger.exception(f"[GATE7-JUDGE-TASK] Judge for job {job_id} raised unexpectedly")
        return {"job_id": job_id, "status": "judge_error", "error": str(e)}


@broker.task
@isolate_job_scope
async def run_hard_scene_tagging_job(job_id: str) -> dict:
    """
    Fire-and-forget hard-scene tagging task (#971).

    Swallows all exceptions so a tagger failure never surfaces as a DLQ entry or
    affects the parent Direction Analysis job's completed status.

    Args:
        job_id: The completed direction_analysis job's Firestore ID

    Returns:
        dict with tagging counts or {"status": "tagging_error", ...} on failure
    """
    from app.workers.handlers.hard_scene_tagging import run_hard_scene_tagging

    try:
        result = await run_hard_scene_tagging(job_id)
        logger.info(f"[HARD-SCENE-TASK] Tagging for job {job_id} finished: {result.get('status')}")
        return result
    except Exception as e:
        logger.exception(f"[HARD-SCENE-TASK] Tagging for job {job_id} raised unexpectedly")
        return {"job_id": job_id, "status": "tagging_error", "error": str(e)}


@broker.task
@isolate_job_scope
async def run_gate2_judge_job(job_id: str) -> dict:
    """
    Fire-and-forget Gate 2 episode-ending curiosity judge task (#679).

    Swallows all exceptions so judge failures never surface as DLQ entries or
    affect the parent StorySplitter job's completed status.

    Args:
        job_id: The completed story_splitter job's Firestore ID

    Returns:
        dict with judge result or {"status": "judge_error", ...} on failure
    """
    from app.workers.handlers.episode_split_judge import run_gate2_judge

    try:
        await run_gate2_judge(job_id)
        logger.info(f"[GATE2-JUDGE-TASK] Judge for job {job_id} completed")
        return {"job_id": job_id, "status": "judge_ok"}
    except Exception as e:
        logger.exception(f"[GATE2-JUDGE-TASK] Judge for job {job_id} raised unexpectedly")
        return {"job_id": job_id, "status": "judge_error", "error": str(e)}


@broker.task
@isolate_job_scope
async def run_gate3_judge_job(job_id: str) -> dict:
    """
    Fire-and-forget Gate 3 CharacterLabeling role-classification judge task (#675).

    Swallows all exceptions so judge failures never surface as DLQ entries or
    affect the parent CharacterLabeling job's completed status.

    Args:
        job_id: The completed character_labeling job's Firestore ID

    Returns:
        dict with judge result or {"status": "judge_error", ...} on failure
    """
    from app.workers.handlers.character_labeling_judge import run_gate3_judge

    try:
        await run_gate3_judge(job_id)
        logger.info(f"[GATE3-JUDGE-TASK] Judge for job {job_id} completed")
        return {"job_id": job_id, "status": "judge_ok"}
    except Exception as e:
        logger.exception(f"[GATE3-JUDGE-TASK] Judge for job {job_id} raised unexpectedly")
        return {"job_id": job_id, "status": "judge_error", "error": str(e)}


@broker.task
@isolate_job_scope
async def run_gate10_judge_job(job_id: str) -> dict:
    """
    Fire-and-forget Gate 10 WebnovelTrailer frame-sample camera judge task (#676).

    Swallows all exceptions so judge failures never surface as DLQ entries or
    affect the parent VIDEO job's completed status.

    Args:
        job_id: The completed trailer VIDEO job's Firestore ID

    Returns:
        dict with judge result or {"status": "judge_error", ...} on failure
    """
    from app.workers.handlers.webnovel_trailer_judge import run_gate10_judge

    try:
        await run_gate10_judge(job_id)
        logger.info(f"[GATE10-JUDGE-TASK] Judge for job {job_id} completed")
        return {"job_id": job_id, "status": "judge_ok"}
    except Exception as e:
        logger.exception(f"[GATE10-JUDGE-TASK] Judge for job {job_id} raised unexpectedly")
        return {"job_id": job_id, "status": "judge_error", "error": str(e)}


@broker.task
@isolate_job_scope
async def run_video_technical_qc_job(job_id: str) -> dict:
    """
    Fire-and-forget WP6 video technical QC task (#869).

    Runs on the ordinary CPU queue (ffprobe + ffmpeg, no GPU by design). Swallows all
    exceptions so QC failures never surface as DLQ entries or affect the parent VIDEO
    job's completed status.

    Args:
        job_id: The completed VIDEO job's Firestore ID

    Returns:
        dict with QC result or {"status": "qc_error", ...} on failure
    """
    from app.workers.handlers.video_technical_qc import run_video_technical_qc

    try:
        await run_video_technical_qc(job_id)
        logger.info(f"[WP6-QC-TASK] Technical QC for job {job_id} completed")
        return {"job_id": job_id, "status": "qc_ok"}
    except Exception as e:
        logger.exception(f"[WP6-QC-TASK] Technical QC for job {job_id} raised unexpectedly")
        return {"job_id": job_id, "status": "qc_error", "error": str(e)}


@broker.task
@isolate_job_scope
async def run_gate4_judge_job(job_id: str) -> dict:
    """
    Fire-and-forget Gate 4 StoryAdaptation dual-model story-break judge task (#677 B5b).

    Swallows all exceptions so judge failures never surface as DLQ entries or
    affect the parent StoryAdaptation job's completed status.

    Args:
        job_id: The completed story_adaptation job's Firestore ID

    Returns:
        dict with judge result or {"status": "judge_error", ...} on failure
    """
    from app.workers.handlers.story_adaptation_judge import run_gate4_judge

    try:
        await run_gate4_judge(job_id)
        logger.info(f"[GATE4-JUDGE-TASK] Judge for job {job_id} completed")
        return {"job_id": job_id, "status": "judge_ok"}
    except Exception as e:
        logger.exception(f"[GATE4-JUDGE-TASK] Judge for job {job_id} raised unexpectedly")
        return {"job_id": job_id, "status": "judge_error", "error": str(e)}
