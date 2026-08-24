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

from app.config import get_settings
from app.core.dialogue import spoken_text
from app.core.dialogue_mux import (
    download_s3_object,
    mux_cached_audio,
    record_tts_credit,
    synthesize_and_mux,
)
from app.core.errors import classify_exception
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.services.firestore import get_job_queue_service
from app.services.s3 import upload_video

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

        try:
            if job.audio_embed_cached_audio_s3_key:
                # Cache hit — reuse the previously-synthesized audio, no ElevenLabs call.
                cached_audio_path = os.path.join(tmpdir, "cached_audio.mp3")
                await download_s3_object(job.audio_embed_cached_audio_s3_key, cached_audio_path)
                await mux_cached_audio(video_path, cached_audio_path, output_path, label=label)
                cache_hit = True
                result_audio_key = job.audio_embed_cached_audio_s3_key
            else:
                audio_bytes = await synthesize_and_mux(
                    video_path=video_path,
                    output_path=output_path,
                    dialogue=dialogue,
                    voice_id=voice_id,
                    tts_key=tts_key,
                    tmpdir=tmpdir,
                    label=label,
                )
                result_audio_key = f"projects/{project_id}/audio-embed/{job_id}.mp3"
                await upload_video(audio_bytes, result_audio_key, "audio/mpeg")
                await record_tts_credit(job, len(dialogue))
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
        err = classify_exception(exc)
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
