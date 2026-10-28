"""Video generation task handler."""

import asyncio
import logging
import os
import tempfile
from datetime import datetime, timezone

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
from app.models.job import CharacterRefFormat, JobDocument, JobStatus
from app.models.provider import VideoSubmitRequest
from app.observability import bind_job_context, maybe_raise_smoke_test
from app.providers import get_provider
from app.services.firestore import get_job_queue_service, get_video_clip_service
from app.services.s3 import generate_video_filename, upload_video

logger = logging.getLogger(__name__)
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
        result = await _stage_submit(job, provider, api_key, state_machine)
        provider_job_id = result["provider_job_id"]

        # === CHECKPOINT 2: Before polling ===
        await check_cancellation(job_id)

        # === Stage 2: Poll for completion ===
        await _stage_poll(job_id, provider, provider_job_id, api_key, state_machine)

        # === CHECKPOINT 3: Before download/upload ===
        await check_cancellation(job_id)

        # === Stage 3: Download and upload ===
        result = await _stage_upload(
            job, provider, provider_job_id, api_key, state_machine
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


# Seedance rejects a reference audio track shorter than this:
#   "the parameter audio duration (seconds) specified in the request must be
#    greater than or equal to 1.8 for model dreamina-seedance-2-0-fast in r2v"
# Short lines are common in dialogue ("응.", "형!"), so rather than skipping them
# we pad with trailing silence up to PAD_TARGET. The padding only ever affects
# the copy handed to Seedance — see _revoice_reference_key.
SEEDANCE_MIN_REFERENCE_AUDIO_SECONDS = 1.8
SEEDANCE_REFERENCE_AUDIO_PAD_TARGET = 2.0


def _revoice_reference_key(project_id: str, dialogue_hash: str) -> str:
    """S3 key for the padded copy handed to Seedance.

    Deliberately NOT the #800 tts-cache key. That object is what
    app/core/dialogue_mux.py embeds, and the mux must keep laying down the exact
    ElevenLabs bytes — padding it in place would silently lengthen every muxed
    clip's audio track.
    """
    return f"projects/{project_id}/audio-embed/revoice-ref/{dialogue_hash}.mp3"


async def _audio_duration_seconds(path: str) -> float | None:
    """Duration of an audio file via ffprobe. None if it cannot be read."""
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, _stderr = await proc.communicate()
    if proc.returncode != 0:
        return None
    try:
        return float(stdout.decode().strip())
    except ValueError:
        return None


async def _try_attach_revoice_audio(job: JobDocument, request) -> bool:
    """Attach the clip's dialogue as a Seedance `reference_audio` input (#799).

    Returns True only if the request was actually modified, which is what tells
    the caller (and, via Firestore, the frontend) that the clip will arrive
    already speaking its line and must NOT also be muxed.

    Every failure path here is soft: we log and return False, and the clip is
    generated silent exactly as it is today. Nothing in this function is allowed
    to fail a video job — the mux in app/core/dialogue_mux.py is the fallback and
    the default, and it produces exact audio at exact timing, which this path
    does not.
    """
    settings_ = get_settings()
    if not settings_.seedance_revoice_enabled:
        return False
    if job.provider_id != "seedance":
        return False

    # The stored line is the raw script line — "C_YOON_TAESEOB_PRESENT
    # [Whispering]: Should I call you Noona?". spoken_text() reduces it to what a
    # voice should actually say; without it ElevenLabs reads the character ID and
    # the stage direction aloud. audio_embed_generation.py does the same before
    # synthesizing, which is what makes the shared TTS cache consistent: the key
    # is hashed from the RAW line (so both paths agree on the key) while the
    # bytes under it are always synthesized from the stripped text.
    from app.core.dialogue import spoken_text

    dialogue = spoken_text(job.revoice_dialogue or "")
    voice_id = job.revoice_voice_id or ""
    dialogue_hash = job.revoice_dialogue_hash or ""
    if not dialogue or not voice_id or not dialogue_hash:
        return False

    # Seedance rejects an audio reference that stands alone, and every trailer
    # clip is image-to-video, so this should always hold — but a text-only clip
    # would 400, and a 400 here would cost the clip.
    if not (request.image_url or request.image_end_url or request.reference_video_url):
        logger.info(
            f"[{job.id}] Skipping re-voice: no companion image reference"
        )
        return False

    try:
        from app.core.dialogue_mux import (
            run_ffmpeg,
            tts_cache_key,
            try_download_tts_cache,
            upload_tts_cache,
        )
        from app.services.s3 import get_video_url, upload_video
        from app.services.tts import synthesize_dialogue

        key = tts_cache_key(job.project_id, dialogue_hash)

        with tempfile.TemporaryDirectory() as tmpdir:
            local_path = os.path.join(tmpdir, "line.mp3")

            # The #800 prewarm fires when the clip is submitted, so by the time
            # this runs the audio is usually already sitting in the content-
            # addressed cache. Probing for it saves an ElevenLabs charge against
            # a 121k credit/mo cap.
            if not await try_download_tts_cache(job.project_id, dialogue_hash, local_path):
                api_key = settings_.elevenlabs_api_key
                if not api_key:
                    logger.warning(f"[{job.id}] Skipping re-voice: no ElevenLabs key")
                    return False
                audio_bytes = await synthesize_dialogue(dialogue, voice_id, api_key)
                await upload_tts_cache(job.project_id, dialogue_hash, audio_bytes)
                with open(local_path, "wb") as f:
                    f.write(audio_bytes)

            duration = await _audio_duration_seconds(local_path)
            if duration is None:
                logger.warning(f"[{job.id}] Skipping re-voice: cannot read audio duration")
                return False

            if duration >= SEEDANCE_MIN_REFERENCE_AUDIO_SECONDS:
                reference_key = key
            else:
                # Too short for r2v. Pad with trailing silence into a separate
                # object so the mux's copy stays byte-exact.
                reference_key = _revoice_reference_key(job.project_id, dialogue_hash)
                padded_path = os.path.join(tmpdir, "padded.mp3")
                await run_ffmpeg(
                    [
                        "-y", "-i", local_path,
                        "-af", f"apad=whole_dur={SEEDANCE_REFERENCE_AUDIO_PAD_TARGET}",
                        padded_path,
                    ],
                    label=f"pad revoice reference {dialogue_hash[:8]}",
                )
                with open(padded_path, "rb") as f:
                    await upload_video(f.read(), reference_key, "audio/mpeg")
                logger.info(
                    f"[{job.id}] Padded re-voice reference "
                    f"{duration:.2f}s -> {SEEDANCE_REFERENCE_AUDIO_PAD_TARGET}s"
                )

        key = reference_key

        # Seedance fetches this server-side, so it must be publicly reachable —
        # the CloudFront domain in front of the videos bucket, not an s3:// key.
        request.reference_audio_url = get_video_url(key)
        request.generate_audio = True
        request.send_reference_audio = True
        logger.info(f"[{job.id}] Re-voicing enabled, reference audio: {key}")
        return True
    except Exception:
        logger.warning(
            f"[{job.id}] Re-voice setup failed, falling back to silent clip + mux",
            exc_info=True,
        )
        request.reference_audio_url = None
        request.generate_audio = False
        return False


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

    # Build request
    request = VideoSubmitRequest(
        prompt=prompt,
        image_url=job.image_url,
        image_end_url=job.image_end_url,
        reference_image_urls=job.video_reference_image_urls or [],
        duration=job.duration,
        aspect_ratio=job.aspect_ratio,
    )

    # Attach reference fields for restyle jobs (Seedance reference-to-video)
    if job.reference_video_url:
        request.reference_video_url = job.reference_video_url
        request.reference_audio_url = job.reference_audio_url
        request.generate_audio = job.generate_audio or False
        request.model_override = job.model_override

    # Seedance dialogue re-voicing (#799), gated and soft-failing.
    revoice_applied = await _try_attach_revoice_audio(job, request)

    # Validate
    validation_error = provider.validate_request(request)
    if validation_error:
        raise VideoJobError.invalid_request(validation_error)

    # Submit to provider
    try:
        result = await provider.submit_job(request, api_key)
    except Exception as e:
        # Re-voicing must never cost us the clip. Seedance moderates the INPUT
        # audio and does so non-deterministically — a line that succeeded eight
        # times running was later refused with "input audio 'content[2]' may
        # contain sensitive information". Drop the audio and submit the ordinary
        # silent clip, which the #801 mux then handles as it always has.
        if not revoice_applied:
            raise classify_exception(e)

        logger.warning(
            f"[{job.id}] Seedance re-voice submit failed, retrying without "
            f"reference audio: {e}"
        )
        request.reference_audio_url = None
        request.generate_audio = False
        request.send_reference_audio = False
        revoice_applied = False
        try:
            result = await provider.submit_job(request, api_key)
        except Exception as retry_error:
            raise classify_exception(retry_error)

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
    await job_queue_service.update_job_status(
        job.id,
        JobStatus.SUBMITTED,
        provider_job_id=result.job_id,
        # The frontend reads this to decide whether the finished clip still needs
        # the audio-embed mux. False (including after a soft-fail above) means
        # the clip is silent and #801 must run, exactly as before.
        revoice_applied=revoice_applied,
    )

    logger.info(f"[{job.id}] Submitted to provider, job_id: {result.job_id}")
    return {"provider_job_id": result.job_id}


async def _stage_poll(
    job_id: str,
    provider,
    provider_job_id: str,
    api_key: str,
    state_machine: JobStateMachine,
) -> None:
    """Stage 2: Poll provider for completion."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[{job_id}] Stage 2: Polling for completion")

    state_machine.transition_to(JobStatus.POLLING)
    await job_queue_service.update_job_status(job_id, JobStatus.POLLING)

    constraints = provider.get_constraints()
    poll_interval = constraints.polling.interval_ms / 1000  # Convert to seconds
    max_attempts = constraints.polling.max_attempts

    for attempt in range(max_attempts):
        # Check for cancellation periodically
        if attempt > 0 and attempt % 5 == 0:
            await check_cancellation(job_id)

        # Check status
        try:
            status_result = await provider.check_status(provider_job_id, api_key)
        except Exception as e:
            raise classify_exception(e)

        logger.debug(
            f"[{job_id}] Poll {attempt + 1}/{max_attempts}: {status_result.status}"
        )

        # Update progress
        progress = min(0.1 + (attempt / max_attempts) * 0.6, 0.7)
        await job_queue_service.update_job(job_id, progress=progress)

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
            return

        if status_result.status == "failed":
            raise VideoJobError.provider_error(
                status_result.error or "Provider job failed"
            )

        # Wait before next poll
        await asyncio.sleep(poll_interval)

    # Max attempts reached
    raise VideoJobError.timeout(
        f"Polling timed out after {max_attempts} attempts"
    )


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
    await job_queue_service.update_job_status(job.id, JobStatus.UPLOADING, progress=0.8)

    # Download video from provider
    try:
        video_bytes = await provider.download_video(provider_job_id, api_key)
    except Exception as e:
        raise classify_exception(e)

    logger.info(f"[{job.id}] Downloaded video: {len(video_bytes)} bytes")

    # Generate S3 filename
    s3_file_name = generate_video_filename(job.provider_id, provider_job_id)

    # Upload to S3
    try:
        video_url = await upload_video(video_bytes, s3_file_name)
    except Exception as e:
        raise VideoJobError.internal(f"S3 upload failed: {e}")

    logger.info(f"[{job.id}] Uploaded to S3: {s3_file_name}")

    return {
        "video_url": video_url,
        "s3_file_name": s3_file_name,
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

    state_machine.transition_to(JobStatus.COMPLETED)

    # Update job queue
    await job_queue_service.update_job_status(
        job.id,
        JobStatus.COMPLETED,
        video_url=result["video_url"],
        s3_file_name=result["s3_file_name"],
        progress=1.0,
    )

    # Update video clip in project Firestore (error="" clears previous errors)
    await video_clip_service.update_clip_status(
        project_id=job.project_id,
        scene_index=job.scene_index,
        clip_index=job.clip_index,
        status="completed",
        videoRef=result["video_url"],
        s3FileName=result["s3_file_name"],
        jobId=job.id,
        providerId=job.provider_id,
        error="",
    )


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