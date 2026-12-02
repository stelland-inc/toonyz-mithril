"""Audio embed handler — single-clip ElevenLabs TTS + ffmpeg mux (#801).

Auto-chained by the frontend the moment a clip's video generation completes.
Unlike audio_export_generation.py (which packages a whole project into a
zip), this handler embeds dialogue audio directly into ONE clip's video and
is content-hash cached (hash of dialogue text + voiceId) so an unchanged
clip regen only reruns the cheap ffmpeg mux, never re-hits ElevenLabs.

Soft-fail contract: a TTS/mux failure completes the job successfully with a
null `audio_embed_muxed_s3_file_name` — it must never mark the job FAILED,
since that would block the clip. Only genuine setup errors (job missing, no
source video key) are FAILED.
"""

import logging
import os
import shutil
import tempfile

from app.api.deps import CurrentUser
from app.api.video_key_access import AudioJobRefused, check_audio_job
from app.config import get_settings
from app.core.dialogue import spoken_text
from app.core.dialogue_mux import (
    acquire_tts_prewarm_lock,
    await_tts_cache,
    download_s3_object,
    mux_cached_audio,
    record_tts_credit,
    release_tts_prewarm_lock,
    synthesize_and_mux,
    try_download_tts_cache,
    tts_cache_key,
    upload_tts_cache,
)
from app.core.errors import VideoJobError, classify_exception
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.services.firestore import get_job_queue_service
from app.services.s3 import upload_video
from app.services.tts import synthesize_dialogue

logger = logging.getLogger(__name__)
settings = get_settings()


class CancellationRequested(Exception):
    """Raised when job cancellation is detected."""

    pass


async def _check_cancellation(job_id: str) -> None:
    """Check if cancellation has been requested for a job."""
    svc = get_job_queue_service()
    job = await svc.get_job(job_id)
    if job and job.cancellation_requested:
        logger.info(f"[AUDIO-EMBED-HANDLER] Cancellation detected for job {job_id}")
        raise CancellationRequested(f"Job {job_id} was cancelled by user")


async def _synthesize_and_publish(
    *,
    job,
    project_id: str,
    video_path: str,
    output_path: str,
    dialogue: str,
    voice_id: str,
    tts_key: str,
    tmpdir: str,
    label: str,
    dialogue_hash: str,
    publish_to_cache: bool,
) -> str:
    """Synthesize, mux, persist the audio, bill the credit. Returns the audio key.

    `publish_to_cache` mirrors the result into the content-addressed TTS cache,
    which is only correct when this job holds the prewarm claim for
    `dialogue_hash` — otherwise two writers could race on the same key.
    """
    audio_bytes = await synthesize_and_mux(
        video_path=video_path,
        output_path=output_path,
        dialogue=dialogue,
        voice_id=voice_id,
        tts_key=tts_key,
        tmpdir=tmpdir,
        label=label,
    )
    if publish_to_cache and dialogue_hash:
        await upload_tts_cache(project_id, dialogue_hash, audio_bytes)

    result_audio_key = f"projects/{project_id}/audio-embed/{job.id}.mp3"
    await upload_video(audio_bytes, result_audio_key, "audio/mpeg")
    await record_tts_credit(job, len(dialogue))
    return result_audio_key


async def process_audio_embed_generation(
    job_id: str,
    worker_id: str,
    api_key: str | None = None,
) -> dict:
    """
    Embed synthesized dialogue audio into a single clip's video.

    Steps:
    1. GENERATING: download the clip video
    2. Cache hit  -> mux previously-synthesized audio (no ElevenLabs call)
       Cache miss -> synthesize via ElevenLabs, then mux
       No dialogue/voice/key -> no-op, complete with a null result
    3. UPLOADING → COMPLETED: upload the muxed video (and, on a fresh synth,
       the audio) and write audio_embed_* result fields
    """
    svc = get_job_queue_service()
    tmpdir = tempfile.mkdtemp(prefix="audio_embed_")

    logger.info(
        f"[AUDIO-EMBED-HANDLER] ========== Starting audio embed job {job_id} =========="
    )

    job = None
    try:
        await svc.update_job(job_id, worker_id=worker_id)

        job = await svc.get_job(job_id)
        if not job:
            raise RuntimeError(f"Job {job_id} not found")

        bind_job_context(job)
        # SR-12 (P0-4c): the job's user must still be allowed the project, the video and any cached audio, and the
        # dialogue hash must be well formed, before any read (the prewarm path included).
        await check_audio_job(
            CurrentUser(uid=job.user_id or ""),
            job.project_id,
            [job.audio_embed_video_s3_file_name, job.audio_embed_cached_audio_s3_key],
            dialogue_hash=job.audio_embed_dialogue_hash,
        )

        if job.audio_embed_prewarm_only:
            return await _process_prewarm(svc, job, tmpdir, api_key)

        video_key = job.audio_embed_video_s3_file_name or ""
        if not video_key:
            raise RuntimeError(f"Job {job_id} has no audio_embed_video_s3_file_name")

        project_id = job.project_id
        scene_index = job.audio_embed_scene_index
        clip_index = job.audio_embed_clip_index
        label = f"s{scene_index}c{clip_index}"

        await svc.update_job_status(job_id, JobStatus.GENERATING, progress=0.1)

        video_path = os.path.join(tmpdir, "video.mp4")
        await download_s3_object(video_key, video_path)

        await _check_cancellation(job_id)

        # Speaker id / acting note tags are metadata — synthesizing them made
        # the voice read the tags out loud (same fix as audio_export).
        dialogue = spoken_text(job.audio_embed_dialogue or "")
        voice_id = job.audio_embed_voice_id or ""
        tts_key = api_key or settings.elevenlabs_api_key

        if not dialogue or not voice_id or not tts_key:
            logger.info(
                f"[AUDIO-EMBED-HANDLER] {job_id}: {label} has no dialogue/voice/key, "
                f"skipping — clip stays silent"
            )
            await svc.update_job_status(
                job_id,
                JobStatus.COMPLETED,
                progress=1.0,
                audio_embed_muxed_s3_file_name=None,
                audio_embed_cache_hit=False,
            )
            return {"job_id": job_id, "status": "completed", "muxed_s3_file_name": None}

        output_path = os.path.join(tmpdir, "muxed.mp4")
        cache_hit = False
        result_audio_key = job.audio_embed_cached_audio_s3_key

        cached_audio_path = os.path.join(tmpdir, "cached_audio.mp3")
        prewarmed_key = None
        if not job.audio_embed_cached_audio_s3_key and job.audio_embed_dialogue_hash:
            # #800: a prewarm job may have synthesized this same (dialogue,
            # voiceId) concurrently with the video generation that just
            # finished — check the content-addressed cache before hitting
            # ElevenLabs again. Whichever of {TTS, video} finished later,
            # this is the rendezvous point, so briefly wait out a prewarm
            # that is still running rather than paying for the line twice.
            if await await_tts_cache(project_id, job.audio_embed_dialogue_hash, cached_audio_path):
                prewarmed_key = tts_cache_key(project_id, job.audio_embed_dialogue_hash)

        try:
            if job.audio_embed_cached_audio_s3_key:
                # Cache hit — reuse the previously-synthesized audio, no ElevenLabs call.
                await download_s3_object(job.audio_embed_cached_audio_s3_key, cached_audio_path)
                await mux_cached_audio(video_path, cached_audio_path, output_path, label=label)
                cache_hit = True
                result_audio_key = job.audio_embed_cached_audio_s3_key
            elif prewarmed_key:
                await mux_cached_audio(video_path, cached_audio_path, output_path, label=label)
                cache_hit = True
                result_audio_key = prewarmed_key
            else:
                # Nothing cached and no prewarm landed. Take the same claim the
                # prewarm path uses before calling ElevenLabs: variants A-D of one
                # clip share dialogue and voice, so their videos finishing together
                # would otherwise have every mux job synthesize the same line.
                dialogue_hash = job.audio_embed_dialogue_hash or ""
                claimed = (
                    await acquire_tts_prewarm_lock(project_id, dialogue_hash)
                    if dialogue_hash
                    else False
                )

                if claimed or not dialogue_hash:
                    try:
                        result_audio_key = await _synthesize_and_publish(
                            job=job,
                            project_id=project_id,
                            video_path=video_path,
                            output_path=output_path,
                            dialogue=dialogue,
                            voice_id=voice_id,
                            tts_key=tts_key,
                            tmpdir=tmpdir,
                            label=label,
                            dialogue_hash=dialogue_hash,
                            publish_to_cache=claimed,
                        )
                    finally:
                        if claimed:
                            await release_tts_prewarm_lock(project_id, dialogue_hash)
                    cache_hit = False
                elif await await_tts_cache(project_id, dialogue_hash, cached_audio_path):
                    # Lost the claim to a sibling variant — its audio is cached now.
                    await mux_cached_audio(video_path, cached_audio_path, output_path, label=label)
                    cache_hit = True
                    result_audio_key = tts_cache_key(project_id, dialogue_hash)
                else:
                    # Claim holder died without publishing. Synthesize rather than
                    # ship a silent clip.
                    result_audio_key = await _synthesize_and_publish(
                        job=job,
                        project_id=project_id,
                        video_path=video_path,
                        output_path=output_path,
                        dialogue=dialogue,
                        voice_id=voice_id,
                        tts_key=tts_key,
                        tmpdir=tmpdir,
                        label=label,
                        dialogue_hash=dialogue_hash,
                        publish_to_cache=False,
                    )
                    cache_hit = False
        except Exception as exc:
            # A TTS/mux failure must never sink the job — the silent video
            # ships untouched, same soft-fail contract as audio_export.
            logger.warning(
                f"[AUDIO-EMBED-HANDLER] {job_id}: TTS/mux failed for {label}, "
                f"falling back to silent video: {exc}"
            )
            await svc.update_job_status(
                job_id,
                JobStatus.COMPLETED,
                progress=1.0,
                audio_embed_muxed_s3_file_name=None,
                audio_embed_cache_hit=False,
            )
            return {"job_id": job_id, "status": "completed", "muxed_s3_file_name": None}

        await _check_cancellation(job_id)

        await svc.update_job_status(job_id, JobStatus.UPLOADING, progress=0.85)

        with open(output_path, "rb") as f:
            muxed_bytes = f.read()
        muxed_key = f"projects/{project_id}/audio-embed/{job_id}_muxed.mp4"
        await upload_video(muxed_bytes, muxed_key, "video/mp4")

        await svc.update_job_status(
            job_id,
            JobStatus.COMPLETED,
            progress=1.0,
            audio_embed_muxed_s3_file_name=muxed_key,
            audio_embed_result_audio_s3_key=result_audio_key,
            audio_embed_dialogue_hash=job.audio_embed_dialogue_hash,
            audio_embed_cache_hit=cache_hit,
        )

        logger.info(
            f"[AUDIO-EMBED-HANDLER] {job_id}: completed {label} "
            f"cache_hit={cache_hit} → {muxed_key}"
        )
        return {
            "job_id": job_id,
            "status": "completed",
            "muxed_s3_file_name": muxed_key,
            "cache_hit": cache_hit,
        }

    except CancellationRequested:
        logger.info(f"[AUDIO-EMBED-HANDLER] {job_id} - Job was cancelled")
        await svc.update_job_status(job_id, JobStatus.CANCELLED, progress=0.0)
        return {"job_id": job_id, "status": "cancelled"}

    except Exception as exc:
        # Genuine setup errors only (job missing, no source video key, etc.) —
        # TTS/mux failures are caught and soft-failed above, never reach here.
        logger.exception(f"[AUDIO-EMBED-HANDLER] {job_id}: failed — {exc}")
        # A refusal is final: the same job is refused again before any read (P4c-R2-L1).
        err = VideoJobError.invalid_request(str(exc)) if isinstance(exc, AudioJobRefused) else classify_exception(exc)
        await svc.update_job_status(
            job_id,
            JobStatus.FAILED,
            error_code=err.code.value,
            error_message=err.message,
            error_retryable=err.retryable,
        )
        return {"job_id": job_id, "status": "failed", "error": str(exc)}

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


async def _process_prewarm(svc, job, tmpdir: str, api_key: str | None) -> dict:
    """#800: TTS-only path — no video, no mux. Warms the content-addressed
    cache so the mux job (fired later, on video completion) finds the audio
    already there instead of synthesizing serially after the video lands.

    Same soft-fail contract as the main mux path: a TTS failure completes the
    job successfully with no cached key — the later mux job just falls back
    to synthesizing inline, same as before #800.
    """
    job_id = job.id
    project_id = job.project_id
    dialogue_hash = job.audio_embed_dialogue_hash or ""
    label = f"s{job.audio_embed_scene_index}c{job.audio_embed_clip_index}"

    dialogue = spoken_text(job.audio_embed_dialogue or "")
    voice_id = job.audio_embed_voice_id or ""
    tts_key = api_key or settings.elevenlabs_api_key

    if not dialogue or not voice_id or not tts_key or not dialogue_hash:
        logger.info(
            f"[AUDIO-EMBED-HANDLER] {job_id}: prewarm {label} has no "
            f"dialogue/voice/key/hash, skipping"
        )
        await svc.update_job_status(job_id, JobStatus.COMPLETED, progress=1.0)
        return {"job_id": job_id, "status": "completed", "prewarmed": False}

    await svc.update_job_status(job_id, JobStatus.GENERATING, progress=0.1)

    probe_path = os.path.join(tmpdir, "probe.mp3")
    if await try_download_tts_cache(project_id, dialogue_hash, probe_path):
        logger.info(
            f"[AUDIO-EMBED-HANDLER] {job_id}: prewarm {label} already cached, no-op"
        )
        await svc.update_job_status(job_id, JobStatus.COMPLETED, progress=1.0)
        return {"job_id": job_id, "status": "completed", "prewarmed": False}

    # Variants A-D of one clip speak the same line in the same voice, so all four
    # prewarm jobs carry the same hash and would each pay ElevenLabs for it. One
    # claim per hash: whoever wins synthesizes, the losers no-op and let the mux
    # jobs read the shared result out of the content-addressed cache.
    if not await acquire_tts_prewarm_lock(project_id, dialogue_hash):
        logger.info(
            f"[AUDIO-EMBED-HANDLER] {job_id}: prewarm {label} already claimed by "
            f"a sibling job, skipping duplicate synth"
        )
        await svc.update_job_status(job_id, JobStatus.COMPLETED, progress=1.0)
        return {"job_id": job_id, "status": "completed", "prewarmed": False}

    try:
        audio_bytes = await synthesize_dialogue(dialogue, voice_id, tts_key)
        cache_key = await upload_tts_cache(project_id, dialogue_hash, audio_bytes)
        await record_tts_credit(job, len(dialogue))
    except Exception as exc:
        logger.warning(
            f"[AUDIO-EMBED-HANDLER] {job_id}: prewarm TTS failed for {label}, "
            f"mux job will synthesize inline: {exc}"
        )
        await svc.update_job_status(job_id, JobStatus.COMPLETED, progress=1.0)
        return {"job_id": job_id, "status": "completed", "prewarmed": False}
    finally:
        # Released either way: on success the cache object is the durable record,
        # on failure a later job must be free to retry the synth.
        await release_tts_prewarm_lock(project_id, dialogue_hash)

    await svc.update_job_status(
        job_id,
        JobStatus.COMPLETED,
        progress=1.0,
        audio_embed_result_audio_s3_key=cache_key,
    )
    logger.info(f"[AUDIO-EMBED-HANDLER] {job_id}: prewarmed {label} -> {cache_key}")
    return {"job_id": job_id, "status": "completed", "prewarmed": True}
