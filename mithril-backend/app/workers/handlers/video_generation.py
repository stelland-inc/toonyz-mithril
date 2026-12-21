"""Video generation task handler."""

import asyncio
import logging
import os
import tempfile
from datetime import datetime, timezone
from functools import partial

from app.config import get_settings
from app.core.errors import (
    ErrorCode,
    VideoJobError,
    classify_exception,
)
from app.core.judge_sampling import should_sample
from app.core.reference_binding import ordered_references, resolve_placeholders
from app.core.retry import RetryState, get_retry_config
from app.core.state_machine import JobStateMachine
from app.workers.completion_guard import (
    cancel_check,
    complete_job,
    fetch_with_retry,
    mark_paid_output,
    provider_failure,
    resend_if_left_out,
    settle_error,
    skippable_write,
    upload_with_retry,
    write_record,
)
from app.models.job import CharacterRefFormat, JobDocument, JobStatus
from app.models.provider import VideoSubmitRequest
from app.observability import bind_job_context, maybe_raise_smoke_test
from app.providers import get_provider
from app.services.firestore import get_job_queue_service, get_video_clip_service
from app.services.lipsync_media import FfmpegMedia
from app.services.s3 import generate_video_filename, upload_video
from app.workers.handlers import trailer_lipsync
from app.workers.handlers.lipsync_dialogue import RenderOutcome, run_lipsync

logger = logging.getLogger(__name__)
SUBMITTED = "the submitted status"  # CD-102: the skippable write that carries the provider's job id
settings = get_settings()


class CancellationRequested(Exception):
    """Raised when job cancellation is detected."""
    pass


async def check_cancellation(job_id: str) -> None:
    """
    Check if cancellation has been requested for a job.

    Args:
        job_id: The job ID to check

    Raises:
        CancellationRequested: If cancellation was requested
    """
    job_queue_service = get_job_queue_service()
    job = await job_queue_service.get_job(job_id)
    if job and job.cancellation_requested:
        logger.info(f"Cancellation detected for job {job_id}")
        raise CancellationRequested(f"Job {job_id} was cancelled by user")


async def process_video_generation(
    job_id: str,
    worker_id: str = "worker-1",
    custom_api_key: str | None = None,
) -> dict:
    """
    Main video generation pipeline.

    Pipeline stages:
    1. PENDING → SUBMITTED: Validate and submit to provider
    2. SUBMITTED → POLLING: Poll provider for completion
    3. POLLING → UPLOADING: Download video from provider
    4. UPLOADING → COMPLETED: Upload to S3 and update Firestore

    Args:
        job_id: The job ID to process
        worker_id: ID of the worker processing this job
        custom_api_key: Optional custom API key (passed through task queue)

    Returns:
        dict with status and result information
    """
    # Get services (lazy initialization)
    job_queue_service = get_job_queue_service()

    logger.info(f"[{worker_id}] Starting video generation for job {job_id}")

    # Fetch job from Firestore
    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"Job {job_id} not found")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    # Rebind the submitting request's correlation ID onto this worker context.
    # Taskiq carries no trace context over Redis, so the job document is the
    # only channel joining a handler exception back to the request that caused
    # it. Everything logged or reported to Sentry below now carries that ID.
    bind_job_context(job)

    if job.correlation_id:
        logger.info(f"[VIDEO-GEN] correlation_id={job.correlation_id} job_id={job_id} project_id={job.project_id}")

    # Initialize state machine
    state_machine = JobStateMachine(job_id, job.status)

    # Mark job as being processed by this worker
    await job_queue_service.update_job(job_id, worker_id=worker_id)

    try:
        # No-op unless SENTRY_SMOKE_TEST is set. Inside the try on purpose: the
        # point is to exercise this handler's own except clauses, not tasks.py's
        # outer catch-all.
        maybe_raise_smoke_test(f"video job {job_id}")

        # === CHECKPOINT 1: Before submitting to provider ===
        await check_cancellation(job_id)

        # Get provider
        provider = get_provider(job.provider_id)
        if not provider:
            raise VideoJobError.invalid_request(f"Unknown provider: {job.provider_id}")

        # Get API key (custom key from task queue, or fallback to settings)
        api_key = _get_api_key(job, custom_api_key)

        # === Stage 1: Submit to provider ===
        submitted = await _stage_submit(job, provider, api_key, state_machine)
        provider_job_id = submitted["provider_job_id"]

        # === CHECKPOINT 2: Before polling (CD-102: after the paid submit, a failed read is not a cancellation) ===
        await cancel_check(state_machine, lambda: check_cancellation(job_id), job_id=job_id,
                           cancelled=CancellationRequested)

        # === Stage 2: Poll for completion ===
        tokens = await _stage_poll(job_id, provider, provider_job_id, api_key, state_machine)

        # === CHECKPOINT 3: Before download/upload ===
        await cancel_check(state_machine, lambda: check_cancellation(job_id), job_id=job_id,
                           cancelled=CancellationRequested)

        # === Stage 3: Download and upload ===
        if submitted.get("lipsync"):
            # Lip-synced dialogue (#1009): owns the remaining renders, the warp and the upload.
            result = await _stage_lipsync(
                job, provider, provider_job_id, api_key, submitted["request"],
                submitted["lipsync"], tokens, state_machine,
            )
        else:
            result = await _stage_upload(
                job, provider, provider_job_id, api_key, state_machine
            )
            if submitted.get("lipsync_skip"):
                skip = submitted["lipsync_skip"]
                result["job_fields"] = trailer_lipsync.job_fields(
                    status=skip.status, reason=skip.reason
                )

        # === Stage 4: Update Firestore and complete ===
        await _stage_complete(job, result, state_machine)

        # Gate 10 judge (#676) — warn-only, sampled; never gates this job.
        try:
            if (
                job.is_trailer_mode
                and settings.judge_gate10_enabled
                and should_sample(job_id, settings.judge_gate10_sample_rate)
            ):
                from app.workers.tasks import run_gate10_judge_job
                await run_gate10_judge_job.kiq(job_id)
                logger.info(f"[{worker_id}] Job {job_id} - Dispatched Gate 10 judge task")
        except Exception as _judge_exc:
            logger.warning(f"[{worker_id}] Job {job_id} - Failed to dispatch Gate 10 judge task: {_judge_exc}")

        # WP6 technical QC (#869) — warn-only, sampled; never gates this job. Not scoped
        # to trailer mode: decode errors, black frames, resolution, fps and duration are
        # checkable on every render regardless of which stage submitted it. Dispatched to
        # the ordinary CPU queue on purpose — this is ffprobe, not inference.
        try:
            if settings.video_technical_qc_enabled and should_sample(
                job_id, settings.video_technical_qc_sample_rate
            ):
                from app.workers.tasks import run_video_technical_qc_job
                await run_video_technical_qc_job.kiq(job_id)
                logger.info(f"[{worker_id}] Job {job_id} - Dispatched WP6 technical QC task")
        except Exception as _qc_exc:
            logger.warning(f"[{worker_id}] Job {job_id} - Failed to dispatch WP6 technical QC task: {_qc_exc}")

        # WP5 intent evaluator (#868/#875) — warn-only, sampled; never gates this job.
        # Chained here rather than called by the frontend, the same way the storyboard
        # handler kicks DirectionAnalysis. Writes a PENDING gpu_eval doc only; the GPU
        # box's `gpu_poller.py` is what enqueues it, because the backend's Redis (Seoul)
        # and the workers' Redis (us-east-2) are different Redises and Firestore is the
        # only channel that crosses that boundary.
        #
        # Its sibling `identity` is deliberately NOT chained here: it scores consecutive
        # clips WITHIN one scene (`identity_continuity.score_continuity`), so a one-clip
        # payload returns `not_applicable` every time. Its trigger is scene/assembly level.
        try:
            await _dispatch_intent_eval(job, result.get("video_url"), worker_id)
        except Exception as _intent_exc:  # noqa: BLE001 - never affects the render
            logger.warning(
                f"[{worker_id}] Job {job_id} - Failed to dispatch WP5 intent eval: {_intent_exc}"
            )

        logger.info(f"[{worker_id}] Job {job_id} completed successfully")
        return {
            "job_id": job_id,
            "status": "completed",
            "video_url": result["video_url"],
            "s3_file_name": result["s3_file_name"],
        }

    except CancellationRequested:
        await _handle_cancellation(job_id, state_machine)
        return {"job_id": job_id, "status": "cancelled"}

    except VideoJobError as e:
        return await _handle_error(job, e, state_machine, custom_api_key)

    except Exception as e:
        logger.exception(f"Unexpected error processing job {job_id}")
        video_error = classify_exception(e)
        return await _handle_error(job, video_error, state_machine, custom_api_key)


def _get_api_key(job: JobDocument, custom_api_key: str | None = None) -> str:
    """Get API key for the job's provider.

    Priority:
    1. Custom API key passed through task queue
    2. Fallback to environment variable settings
    """
    # Use custom API key if provided
    if custom_api_key:
        return custom_api_key

    # Fall back to settings
    if job.provider_id == "sora":
        if not settings.sora_api_key:
            raise VideoJobError.invalid_request("No Sora API key configured")
        return settings.sora_api_key
    elif job.provider_id == "veo3":
        if not settings.gemini_api_key:
            raise VideoJobError.invalid_request("No Gemini API key configured")
        return settings.gemini_api_key
    elif job.provider_id == "grok_i2v":
        if not settings.xai_video_api_key:
            raise VideoJobError.invalid_request("No xAI video API key configured")
        return settings.xai_video_api_key
    elif job.provider_id in ("wan_i2v", "wan22_i2v", "grok_imagine_i2v"):
        if not settings.modelslab_api_key:
            raise VideoJobError.invalid_request("No ModelsLab API key configured")
        return settings.modelslab_api_key
    elif job.provider_id == "seedance":
        if not settings.ark_api_key:
            raise VideoJobError.invalid_request("No Ark API key configured")
        return settings.ark_api_key
    else:
        raise VideoJobError.invalid_request(f"Unknown provider: {job.provider_id}")


async def _resolve_origin_clip(job: JobDocument) -> tuple[dict | None, dict | None]:
    """(storyboard clip, adapted clip) this render came from, via the #867 origin stamp.

    Prefers `origin_clip_uid` — that is the whole point of the positional-drift-safe
    stamp — and falls back to the positional indices. Same resolution order as
    `scripts/build_shotspec_eval_set.py`, so a render joins to the same clip in production
    as it does in the #875 eval set.
    """
    from app.core.shot_spec import find_adapted_clip
    from app.services.firestore import get_job_queue_service, get_storyboard_service

    project_id = job.project_id
    if not project_id:
        return None, None

    clips = await get_storyboard_service().get_all_clips(
        project_id, part_index=job.origin_part_index
    )
    clip = None
    if job.origin_clip_uid:
        clip = next((c for c in clips if c.get("clipUid") == job.origin_clip_uid), None)
    if clip is None and job.origin_clip_index is not None:
        clip = next(
            (
                c
                for c in clips
                if c.get("__clip_index") == job.origin_clip_index
                and (
                    job.origin_scene_index is None
                    or c.get("__scene_index") == job.origin_scene_index
                )
            ),
            None,
        )
    if clip is None:
        return None, None

    scenes = await get_job_queue_service().get_adapted_scenes(
        project_id, job.origin_part_index
    )
    adapted_clip, _scene, _i, _n, _kind = find_adapted_clip(
        scenes, clip.get("clipUid"), job.origin_scene_index, job.origin_clip_index
    )
    return clip, adapted_clip


async def _dispatch_intent_eval(
    job: JobDocument, video_url: str | None, worker_id: str
) -> None:
    """Chain WP5's output-vs-intent evaluator for one completed render.

    The gate is checked BEFORE the Firestore join and before the job doc is written: a
    disabled evaluator must cost nothing, not one storyboard read and one doc per clip.
    """
    from app.core.shot_intent import build_intent_payload
    from app.models.job import GpuEvalJobSubmitRequest
    from app.services.firestore import DuplicateGpuEvalJob, get_job_queue_service
    from app.workers.handlers.gpu_eval_generation import resolve_gate

    enabled, sample_rate = resolve_gate("intent")
    if not enabled or not should_sample(job.id, sample_rate):
        return
    if not video_url:
        return

    clip, adapted_clip = await _resolve_origin_clip(job)
    if clip is None:
        logger.info(
            f"[{worker_id}] Job {job.id} - intent eval skipped: no origin clip joined"
        )
        return

    payload = build_intent_payload(
        video_url, clip, adapted_clip, variant=job.origin_variant or "a"
    )
    if payload is None:
        # Prose names neither a framing nor a move — nothing to compare against.
        logger.info(f"[{worker_id}] Job {job.id} - intent eval skipped: clip is unlabelled")
        return

    try:
        eval_job = await get_job_queue_service().create_gpu_eval_job(
            GpuEvalJobSubmitRequest(
                project_id=job.project_id,
                source_job_id=job.id,
                evaluator="intent",
                payload=payload,
            ),
            job.user_id,
        )
    except DuplicateGpuEvalJob:
        # This render already has an intent verdict. A second one would overwrite the
        # single `eval_scores/judge_intent` doc a human decision joins to, corrupting
        # #870's false-positive rate — so re-running is an explicit act, never automatic.
        logger.info(f"[{worker_id}] Job {job.id} - intent eval already exists, not replacing")
        return

    logger.info(f"[{worker_id}] Job {job.id} - Dispatched WP5 intent eval {eval_job.id}")


def _build_video_request(job: JobDocument, prompt: str) -> VideoSubmitRequest:
    """The provider request for ``job``: sound follows the job (#1165), restyle fields on top."""
    request = VideoSubmitRequest(
        prompt=prompt,
        image_url=job.image_url,
        image_end_url=job.image_end_url,
        reference_image_urls=job.video_reference_image_urls or [],
        duration=job.duration,
        aspect_ratio=job.aspect_ratio,
        generate_audio=job.generate_audio or False,
    )

    # Attach reference fields for restyle jobs (Seedance reference-to-video)
    if job.reference_video_url:
        request.reference_video_url = job.reference_video_url
        request.reference_audio_url = job.reference_audio_url
        request.generate_audio = job.generate_audio or False
        request.model_override = job.model_override
    return request


async def _stage_submit(
    job: JobDocument,
    provider,
    api_key: str,
    state_machine: JobStateMachine,
) -> dict:
    """Stage 1: Submit job to provider."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[{job.id}] Stage 1: Submitting to {provider.id}")

    # Resolve `{ID}` placeholders to Seedance "Image N" from the same image order the
    # provider sends (#963). A prompt without placeholders passes through untouched.
    ordered = ordered_references(
        job.image_url,
        job.image_end_url,
        job.video_reference_image_urls,
        job.video_reference_ids,
    )
    prompt = resolve_placeholders(
        job.prompt,
        ordered,
        enabled=settings.seedance_reference_binding_enabled,
        multi_reference=provider.id == "seedance",
        # #978: ID only keeps a subject where the placeholder stood alone.
        subject_noun="the character" if job.character_ref_format == CharacterRefFormat.ID_ONLY else None,
    )
    if prompt != job.prompt:
        await job_queue_service.update_job(job.id, resolved_prompt=prompt)

    request = _build_video_request(job, prompt)

    # Lip-synced dialogue (#1009), gated and soft-failing: the line goes into the prompt, the
    # ElevenLabs line is the reference, and the shipped audio is decided after the render.
    lipsync = await trailer_lipsync.prepare(job, request)
    prepared = lipsync if isinstance(lipsync, trailer_lipsync.Prepared) else None
    lipsync_skip = lipsync if isinstance(lipsync, trailer_lipsync.Skipped) else None

    # Validate
    validation_error = provider.validate_request(request)
    if validation_error:
        raise VideoJobError.invalid_request(validation_error)

    # Submit to provider
    try:
        result = await provider.submit_job(request, api_key)
    except Exception as e:
        # Lip-sync must never cost us the clip. Seedance moderates the INPUT
        # audio and does so non-deterministically — a line that succeeded eight
        # times running was later refused with "input audio 'content[2]' may
        # contain sensitive information". Drop the audio and submit the ordinary
        # silent clip, which the #801 mux then handles as it always has.
        if prepared is None:
            raise classify_exception(e)

        logger.warning(
            f"[{job.id}] Seedance lip-sync submit failed, retrying without "
            f"reference audio: {e}"
        )
        trailer_lipsync.revert(request, prepared)
        prepared = None
        lipsync_skip = trailer_lipsync.Skipped(trailer_lipsync.REASON_MODERATION, "fallback")
        try:
            result = await provider.submit_job(request, api_key)
        except Exception as retry_error:
            raise classify_exception(retry_error)
    # CD-102: the provider took the paid render; from here only a provider failure is retried (a retry submits again).
    mark_paid_output(state_machine, provider=job.provider_id, provider_job_id=result.job_id)

    # Track credit usage (Seedance is token-priced — cost recorded at poll completion)
    if job.provider_id != "seedance":
        try:
            from app.services.credits import get_credits_service, get_video_cost
            _cost = get_video_cost(job.provider_id, job.duration)
            await get_credits_service().record_credit(
                user_id=job.user_id, project_id=job.project_id,
                job_id=job.id, job_type=job.type.value,
                provider_id=job.provider_id, cost_usd=_cost,
            )
        except Exception:
            logger.warning(f"Failed to record credit for job {job.id}", exc_info=True)

    # Update state
    state_machine.transition_to(JobStatus.SUBMITTED)
    # CD-102: a write that never lands is left out (the render goes on); spot-check FP-Medium-2: the render's id then
    # goes with the POLLING and UPLOADING writes (resend_if_left_out), and is in the saved output of any failure.
    await skippable_write(state_machine, lambda: job_queue_service.update_job_status(
        job.id,
        JobStatus.SUBMITTED,
        provider_job_id=result.job_id,
        # The frontend reads this to decide whether the finished clip still needs
        # the audio-embed mux. Always False here: it turns True only at completion,
        # when the lip-sync check passed (#1009 R2).
        revoice_applied=False,
    ), job_id=job.id, what=SUBMITTED)

    logger.info(f"[{job.id}] Submitted to provider, job_id: {result.job_id}")
    return {
        "provider_job_id": result.job_id,
        "request": request,
        "lipsync": prepared,
        "lipsync_skip": lipsync_skip,
    }


async def _stage_poll(
    job_id: str,
    provider,
    provider_job_id: str,
    api_key: str,
    state_machine: JobStateMachine,
) -> int | None:
    """Stage 2: Poll provider for completion. Returns the render's token usage, if reported."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[{job_id}] Stage 2: Polling for completion")

    state_machine.transition_to(JobStatus.POLLING)
    await skippable_write(state_machine, lambda: job_queue_service.update_job_status(
        job_id, JobStatus.POLLING, **resend_if_left_out(state_machine, SUBMITTED, "provider_job_id")),
        job_id=job_id, what="the polling status")

    constraints = provider.get_constraints()
    poll_interval = constraints.polling.interval_ms / 1000  # Convert to seconds
    max_attempts = constraints.polling.max_attempts

    for attempt in range(max_attempts):
        # Check for cancellation periodically
        if attempt > 0 and attempt % 5 == 0:
            await cancel_check(state_machine, lambda: check_cancellation(job_id), job_id=job_id,
                               cancelled=CancellationRequested)

        # Check status (CD-102: the provider's own failure is retried as before)
        try:
            status_result = await provider.check_status(provider_job_id, api_key)
        except Exception as e:
            raise provider_failure(classify_exception(e))

        logger.debug(
            f"[{job_id}] Poll {attempt + 1}/{max_attempts}: {status_result.status}"
        )

        # Update progress
        progress = min(0.1 + (attempt / max_attempts) * 0.6, 0.7)
        await skippable_write(state_machine, lambda: job_queue_service.update_job(job_id, progress=progress),
                              job_id=job_id, what="the progress")

        if status_result.status == "completed":
            logger.info(f"[{job_id}] Provider job completed")
            if status_result.total_tokens is not None:
                try:
                    from app.services.credits import get_credits_service, get_seedance_token_cost
                    job_doc = await get_job_queue_service().get_job(job_id)
                    if job_doc:
                        _cost = get_seedance_token_cost(status_result.total_tokens)
                        logger.info(f"[{job_id}] Seedance tokens={status_result.total_tokens} cost=${_cost:.4f}")
                        await get_credits_service().record_credit(
                            user_id=job_doc.user_id, project_id=job_doc.project_id,
                            job_id=job_id, job_type=job_doc.type.value,
                            provider_id=job_doc.provider_id, cost_usd=_cost,
                        )
                except Exception:
                    logger.warning(f"Failed to record Seedance credit for job {job_id}", exc_info=True)
            return status_result.total_tokens

        if status_result.status == "failed":
            raise provider_failure(VideoJobError.provider_error(
                status_result.error or "Provider job failed"
            ))

        # Wait before next poll
        await asyncio.sleep(poll_interval)

    # Max attempts reached
    raise provider_failure(VideoJobError.timeout(
        f"Polling timed out after {max_attempts} attempts"
    ))


async def _stage_upload(
    job: JobDocument,
    provider,
    provider_job_id: str,
    api_key: str,
    state_machine: JobStateMachine,
) -> dict:
    """Stage 3: Download from provider and upload to S3."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[{job.id}] Stage 3: Downloading and uploading")

    state_machine.transition_to(JobStatus.UPLOADING)
    await skippable_write(state_machine, lambda: job_queue_service.update_job_status(
        job.id, JobStatus.UPLOADING, progress=0.8, **resend_if_left_out(state_machine, SUBMITTED, "provider_job_id")),
        job_id=job.id, what="the uploading status")

    # Download video from provider (CD-102: the finished, paid render is fetched again, never made again)
    try:
        video_bytes = await fetch_with_retry(lambda: provider.download_video(provider_job_id, api_key),
                                             job_id=job.id, what="the finished video")
    except Exception as e:
        raise classify_exception(e)

    logger.info(f"[{job.id}] Downloaded video: {len(video_bytes)} bytes")

    # Generate S3 filename
    s3_file_name = generate_video_filename(job.provider_id, provider_job_id)

    # Upload to S3
    try:
        video_url = await upload_with_retry(lambda: upload_video(video_bytes, s3_file_name), job_id=job.id,
                                            what="the video")
    except Exception as e:
        raise VideoJobError.internal(f"S3 upload failed: {e}")
    mark_paid_output(state_machine, video_url=video_url, s3_file_name=s3_file_name)

    logger.info(f"[{job.id}] Uploaded to S3: {s3_file_name}")

    return {
        "video_url": video_url,
        "s3_file_name": s3_file_name,
    }


_MODERATION_WORDS = ("moderation", "sensitive", "content policy", "safety")


def _is_moderation(message: str) -> bool:
    return any(word in message.lower() for word in _MODERATION_WORDS)


async def _transcribe(audio: bytes, filename: str) -> list[dict]:
    from app.services.stt import transcribe_words

    return await transcribe_words(audio, settings.elevenlabs_api_key, filename=filename)


async def _stage_lipsync(
    job: JobDocument,
    provider,
    provider_job_id: str,
    api_key: str,
    request: VideoSubmitRequest,
    prepared: "trailer_lipsync.Prepared",
    first_tokens: int | None,
    state_machine: JobStateMachine,
) -> dict:
    """Stage 3 for a lip-synced clip (#1009): check the first render, regenerate on a miss, upload.

    Replaces `_stage_upload`. Every render's credit is booked by `_stage_poll`. On a pass the
    shipped file is the warped one (`revoice_applied`); otherwise the raw render is shipped with
    its audio stripped so the #801 mux lays the ElevenLabs line over it as it always has.
    """
    from app.services.credits import get_seedance_token_cost
    from app.services.s3 import upload_json_object

    job_queue_service = get_job_queue_service()
    logger.info(f"[{job.id}] Stage 3: Lip-sync check")

    media = FfmpegMedia()
    task_of: dict[str, str] = {}

    def cost_of(tokens: int | None) -> float | None:
        return get_seedance_token_cost(tokens) if tokens is not None else None

    regenerated: list[str] = []  # CD-102 fix pass (CDR Medium-1): every paid regeneration, in the saved output

    with tempfile.TemporaryDirectory() as tmpdir:

        async def download(task_id: str, attempt: int) -> str:
            data = await fetch_with_retry(lambda: provider.download_video(task_id, api_key), job_id=job.id,
                                          what=f"render {attempt}")
            path = os.path.join(tmpdir, f"raw_a{attempt}.mp4")
            with open(path, "wb") as f:
                f.write(data)
            task_of[path] = task_id
            return path

        try:
            first = RenderOutcome(await download(provider_job_id, 1), cost_of(first_tokens))
        except Exception as e:
            raise classify_exception(e)

        async def render(attempt: int) -> RenderOutcome:
            try:
                resubmitted = await provider.submit_job(request, api_key)
            except Exception as e:  # refused at submit: nothing was charged
                return RenderOutcome(None, 0.0, moderation=_is_moderation(str(e)), error=str(e)[:300])
            regenerated.append(resubmitted.job_id)
            mark_paid_output(state_machine, regenerated_provider_job_ids=list(regenerated))
            try:
                tokens = await _stage_poll(
                    job.id, provider, resubmitted.job_id, api_key, state_machine
                )
                return RenderOutcome(
                    await download(resubmitted.job_id, attempt), cost_of(tokens)
                )
            except CancellationRequested:
                raise
            except Exception as e:  # the cost of a half-finished render is unknown
                return RenderOutcome(None, None, moderation=_is_moderation(str(e)), error=str(e)[:300])

        async def before_regen(attempt: int) -> str | None:
            await cancel_check(state_machine, lambda: check_cancellation(job.id), job_id=job.id,
                               cancelled=CancellationRequested)
            return None

        async def archive_render(attempt: int, path: str) -> str:
            name = generate_video_filename(
                job.provider_id, f"{task_of.get(path, provider_job_id)}-a{attempt}-raw"
            )
            with open(path, "rb") as f:
                data = f.read()
            await upload_with_retry(lambda: upload_video(data, name), job_id=job.id, what=f"render {attempt}'s archive")
            return name

        async def report_sink(report: dict) -> str | None:
            key = f"projects/{job.project_id}/lipsync-reports/{job.id}.json"
            await upload_with_retry(lambda: upload_json_object(key, report), job_id=job.id, what="the lip-sync report")
            return key

        result = await run_lipsync(
            trailer_lipsync.params_for(prepared, tmpdir, job.id),
            line=prepared.line,
            render_fn=render,
            transcribe_fn=_transcribe,
            media=media,
            first_render=first,
            before_regen=before_regen,
            report_sink=report_sink,
            archive_render=archive_render,
        )

        state_machine.transition_to(JobStatus.UPLOADING)
        await skippable_write(state_machine, lambda: job_queue_service.update_job_status(
            job.id, JobStatus.UPLOADING, progress=0.8,
            **resend_if_left_out(state_machine, SUBMITTED, "provider_job_id")),
            job_id=job.id, what="the uploading status")

        if not result.raw_video_path:
            raise VideoJobError.provider_error(f"Lip-sync produced no clip ({result.reason})")
        raw_task = task_of.get(result.raw_video_path, provider_job_id)

        raw_name = generate_video_filename(job.provider_id, f"{raw_task}-raw")
        with open(result.raw_video_path, "rb") as f:
            raw_bytes = f.read()
        try:
            raw_url = await upload_with_retry(lambda: upload_video(raw_bytes, raw_name), job_id=job.id,
                                              what="the raw clip")
        except Exception as e:
            raise VideoJobError.internal(f"S3 upload failed: {e}")
        mark_paid_output(state_machine, raw_video_url=raw_url, raw_s3_file_name=raw_name)

        if result.applied:
            ship_path = result.video_path
            ship_name = generate_video_filename(job.provider_id, f"{raw_task}-lipsync")
        else:
            # Seedance rendered with its own voice; never ship that. The mux adds ours.
            ship_path = os.path.join(tmpdir, "silent.mp4")
            await media.run_ffmpeg(
                ["-y", "-v", "error", "-i", result.raw_video_path, "-an", "-c:v", "copy", ship_path],
                "lipsync strip audio",
            )
            ship_name = generate_video_filename(job.provider_id, raw_task)
        with open(ship_path, "rb") as f:
            ship_bytes = f.read()
        try:
            video_url = await upload_with_retry(lambda: upload_video(ship_bytes, ship_name), job_id=job.id,
                                                what="the lip-synced clip")
        except Exception as e:
            raise VideoJobError.internal(f"S3 upload failed: {e}")
        mark_paid_output(state_machine, video_url=video_url, s3_file_name=ship_name)

    logger.info(
        f"[{job.id}] Lip-sync {result.status} ({result.reason}) after {result.renders} render(s)"
    )
    return {
        "video_url": video_url,
        "s3_file_name": ship_name,
        "job_fields": trailer_lipsync.job_fields(
            status=result.status,
            reason=result.reason,
            attempts=result.attempts,
            raw_s3_file_name=raw_name,
            report_key=result.report_key,
        ),
    }


async def _stage_complete(
    job: JobDocument,
    result: dict,
    state_machine: JobStateMachine,
) -> None:
    """Stage 4: Update Firestore and mark complete."""
    job_queue_service = get_job_queue_service()
    video_clip_service = get_video_clip_service()

    logger.info(f"[{job.id}] Stage 4: Completing")

    # S-1: COMPLETED in memory only once the write lands (bounded retry; a write that never lands fails the job, with
    # the saved video's address, and is not retried).
    output = {"video_url": result["video_url"], "s3_file_name": result["s3_file_name"]}

    # The clip as on success (error="" clears previous errors), and its failed form carrying the saved video: if the
    # job's write never lands, the clip still shows the result (S1R-M-2).
    clip = {"project_id": job.project_id, "scene_index": job.scene_index, "clip_index": job.clip_index}
    saved = {"videoRef": result["video_url"], "s3FileName": result["s3_file_name"], "jobId": job.id,
             "providerId": job.provider_id}
    record = partial(video_clip_service.update_clip_status, **clip, status="completed", **saved, error="")
    record_failed = partial(video_clip_service.update_clip_status, **clip, status="failed", **saved)
    what = f"clip {job.scene_index}-{job.clip_index}"

    # Update job queue
    await complete_job(job.id, state_machine, partial(
        job_queue_service.update_job_status,
        job.id,
        JobStatus.COMPLETED,
        video_url=result["video_url"],
        s3_file_name=result["s3_file_name"],
        progress=1.0,
        # Lip-sync outcome (#1009); empty, so unchanged, unless the stage ran or was skipped.
        **result.get("job_fields", {}),
    ), output=output, record=record, record_failed=record_failed, record_what=what)

    # Update video clip in project Firestore
    await write_record(job.id, record, output=output, what=what)


async def _handle_cancellation(
    job_id: str,
    state_machine: JobStateMachine,
) -> None:
    """Handle job cancellation."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[{job_id}] Handling cancellation")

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
    custom_api_key: str | None = None,
) -> dict:
    """Handle job error with potential retry."""
    from app.workers.tasks import retry_failed_job

    job_queue_service = get_job_queue_service()
    video_clip_service = get_video_clip_service()

    logger.error(f"[{job.id}] Error: {error.code.value} - {error.message}")

    # S-1: an error after the job's completed write (keep it completed, mark it), or a completed write that never
    # landed (fail it with its saved output, record as on success): never retried, never raises.
    # CD-102: an error after the paid submit (other than the provider's own) fails the job with it (the clip failed),
    # never retried.
    clip = partial(video_clip_service.update_clip_status, project_id=job.project_id, scene_index=job.scene_index,
                   clip_index=job.clip_index, status="failed")
    settled = await settle_error(job_queue_service, job, error, state_machine, record_failed=clip,
                                 record_fields={"video_url": "videoRef", "s3_file_name": "s3FileName"})
    if settled is not None:
        return settled

    # Create retry state from job
    retry_state = RetryState(
        max_retries=job.max_retries,
        retry_count=job.retry_count,
    )

    # Record this failure
    retry_state.record_failure(error.code.value, error.message)

    # Check if we should retry
    if error.retryable and retry_state.can_retry():
        # Schedule retry
        delay = retry_state.get_next_delay(error.code)
        logger.info(
            f"[{job.id}] Will retry in {delay:.1f}s "
            f"(attempt {retry_state.retry_count}/{retry_state.max_retries})"
        )

        # Update job for retry
        state_machine.transition_to(JobStatus.FAILED)
        await job_queue_service.update_job(
            job.id,
            status=JobStatus.PENDING.value,  # Back to pending for retry
            retry_count=retry_state.retry_count,
            error_code=error.code.value,
            error_message=error.message,
            error_retryable=True,
        )

        # Update video clip status to show error (so frontend can see it)
        await video_clip_service.update_clip_status(
            project_id=job.project_id,
            scene_index=job.scene_index,
            clip_index=job.clip_index,
            status="failed",
            error=f"{error.message} (retrying {retry_state.retry_count}/{retry_state.max_retries})",
        )

        # Queue retry task with delay and API key
        await retry_failed_job.kiq(job.id, delay, custom_api_key)

        return {
            "job_id": job.id,
            "status": "retry_scheduled",
            "retry_after": delay,
            "attempt": retry_state.retry_count,
        }

    else:
        # Move to DLQ
        logger.warning(f"[{job.id}] Moving to DLQ after {retry_state.retry_count} attempts")

        state_machine.transition_to(JobStatus.FAILED)
        await job_queue_service.update_job_status(
            job.id,
            JobStatus.FAILED,
            error_code=error.code.value,
            error_message=error.message,
            error_retryable=False,
        )

        # Move to dead letter queue
        await job_queue_service.move_to_dlq(
            job.id,
            error.code.value,
            error.message,
            retry_state.failure_history,
        )

        # Update video clip status
        await video_clip_service.update_clip_status(
            project_id=job.project_id,
            scene_index=job.scene_index,
            clip_index=job.clip_index,
            status="failed",
            error=error.message,
        )

        return {
            "job_id": job.id,
            "status": "failed",
            "error_code": error.code.value,
            "error_message": error.message,
            "moved_to_dlq": True,
        }