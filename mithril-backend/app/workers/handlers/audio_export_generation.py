"""Audio export handler — ElevenLabs TTS + ffmpeg mux + zip (#795).

Moved off the blocking Next.js route (`/api/audio/export-with-audio`), which
ran the whole multi-clip pipeline inside one 300s request. One job document per
export click; progress is written to Firestore after each clip.
"""

import asyncio
import logging
import os
import shutil
import tempfile
import zipfile

import httpx

from app.config import get_settings
from app.core.errors import classify_exception
from app.core.rate_limiter import distributed_rate_limit
from app.models.job import JobDocument, JobStatus
from app.observability import bind_job_context
from app.services.firestore import get_job_queue_service
from app.services.s3 import get_s3_client, upload_video

logger = logging.getLogger(__name__)
settings = get_settings()

ELEVENLABS_TTS_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
ELEVENLABS_MODEL_ID = "eleven_multilingual_v2"
TTS_TIMEOUT_SECONDS = 120.0


class CancellationRequested(Exception):
    """Raised when job cancellation is detected."""

    pass


async def _check_cancellation(job_id: str) -> None:
    """Check if cancellation has been requested for a job."""
    svc = get_job_queue_service()
    job = await svc.get_job(job_id)
    if job and job.cancellation_requested:
        logger.info(f"[AUDIO-EXPORT-HANDLER] Cancellation detected for job {job_id}")
        raise CancellationRequested(f"Job {job_id} was cancelled by user")


async def _download_s3_object(s3_key: str, dest_path: str) -> None:
    """Download an object from the videos bucket to a local path."""

    def _fetch() -> bytes:
        client = get_s3_client()
        response = client.get_object(Bucket=settings.videos_bucket, Key=s3_key)
        return response["Body"].read()

    data = await asyncio.to_thread(_fetch)
    with open(dest_path, "wb") as f:
        f.write(data)


async def _synthesize_dialogue(text: str, voice_id: str, api_key: str) -> bytes:
    """Synthesize dialogue to MP3 bytes via ElevenLabs TTS."""
    async with distributed_rate_limit("elevenlabs"):
        async with httpx.AsyncClient(timeout=TTS_TIMEOUT_SECONDS) as client:
            response = await client.post(
                ELEVENLABS_TTS_URL.format(voice_id=voice_id),
                headers={
                    "xi-api-key": api_key,
                    "Content-Type": "application/json",
                },
                json={"text": text, "model_id": ELEVENLABS_MODEL_ID},
            )
    if response.status_code >= 400:
        raise RuntimeError(
            f"ElevenLabs TTS error {response.status_code}: "
            f"{response.text[:500]}"
        )
    return response.content


async def _run_ffmpeg(args: list[str], label: str) -> None:
    """Run ffmpeg as an async subprocess, raising on non-zero exit."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _stdout, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(
            f"ffmpeg {label} failed (rc={proc.returncode}): "
            f"{stderr.decode(errors='replace')[-2000:]}"
        )


async def _record_tts_credit(job: JobDocument, character_count: int) -> None:
    try:
        from app.services.credits import get_credits_service, get_tts_cost

        await get_credits_service().record_credit(
            user_id=job.user_id,
            project_id=job.project_id,
            job_id=job.id,
            job_type=job.type.value,
            provider_id="elevenlabs",
            cost_usd=get_tts_cost(character_count),
        )
    except Exception:
        logger.warning(f"Failed to record TTS credit for job {job.id}", exc_info=True)


async def process_audio_export_generation(
    job_id: str,
    worker_id: str,
    api_key: str | None = None,
) -> dict:
    """
    Export a project's clips as a zip, muxing synthesized dialogue where present.

    Steps:
    1. GENERATING: per clip — TTS, ffmpeg mux, stage the mp4 (progress per clip)
    2. UPLOADING → COMPLETED: zip the staged clips, upload, write audio_export_url
    """
    svc = get_job_queue_service()
    tmpdir = tempfile.mkdtemp(prefix="audio_export_")

    logger.info(
        f"[AUDIO-EXPORT-HANDLER] ========== Starting audio export job {job_id} =========="
    )

    try:
        await svc.update_job(job_id, worker_id=worker_id)

        job = await svc.get_job(job_id)
        if not job:
            raise RuntimeError(f"Job {job_id} not found")

        bind_job_context(job)
        clips = job.audio_export_clips or []
        if not clips:
            raise ValueError("audio_export job has no clips")

        project_id = job.project_id
        tts_key = api_key or settings.elevenlabs_api_key

        await svc.update_job_status(job_id, JobStatus.GENERATING, progress=0.05)

        staged_dir = os.path.join(tmpdir, "staged")
        os.makedirs(staged_dir, exist_ok=True)

        staged: list[tuple[str, str]] = []  # (archive_name, local_path)
        completed = 0

        for i, clip in enumerate(clips):
            await _check_cancellation(job_id)

            scene_index = int(clip.get("sceneIndex", 0))
            clip_index = int(clip.get("clipIndex", 0))
            video_key = clip.get("videoS3FileName") or ""
            dialogue = (clip.get("dialogueEn") or "").strip()
            voice_id = clip.get("voiceId") or ""

            if not video_key:
                logger.warning(
                    f"[AUDIO-EXPORT-HANDLER] {job_id}: clip "
                    f"s{scene_index}c{clip_index} has no video, skipping"
                )
                continue

            video_path = os.path.join(tmpdir, f"video_{i:03d}.mp4")
            await _download_s3_object(video_key, video_path)
            output_path = os.path.join(staged_dir, f"out_{i:03d}.mp4")

            if dialogue and voice_id and tts_key:
                try:
                    audio_bytes = await _synthesize_dialogue(dialogue, voice_id, tts_key)
                    audio_path = os.path.join(tmpdir, f"audio_{i:03d}.mp3")
                    with open(audio_path, "wb") as f:
                        f.write(audio_bytes)

                    await _run_ffmpeg(
                        [
                            "-y",
                            "-i", video_path,
                            "-i", audio_path,
                            "-c:v", "copy", "-c:a", "aac",
                            "-shortest",
                            "-movflags", "+faststart",
                            output_path,
                        ],
                        label=f"mux s{scene_index}c{clip_index}",
                    )
                    await _record_tts_credit(job, len(dialogue))
                except Exception as exc:
                    # A single clip's TTS/mux failure must not sink the export —
                    # the original video ships instead, same as the old route.
                    logger.warning(
                        f"[AUDIO-EXPORT-HANDLER] {job_id}: TTS/mux failed for "
                        f"s{scene_index}c{clip_index}, falling back to original: {exc}"
                    )
                    shutil.copy2(video_path, output_path)
            else:
                shutil.copy2(video_path, output_path)

            staged.append(
                (f"scene_{scene_index + 1}_clip_{clip_index + 1}.mp4", output_path)
            )
            completed += 1

            progress = 0.05 + (i + 1) / len(clips) * 0.8
            await svc.update_job_status(job_id, JobStatus.GENERATING, progress=progress)
            await svc.update_audio_export_job(job_id, completed_count=completed)

        await _check_cancellation(job_id)

        if not staged:
            raise ValueError("No clips could be exported")

        await svc.update_job_status(job_id, JobStatus.UPLOADING, progress=0.9)

        zip_path = os.path.join(tmpdir, f"{project_id}_audio_export.zip")

        def _write_zip() -> bytes:
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as zf:
                for archive_name, local_path in staged:
                    zf.write(local_path, arcname=archive_name)
            with open(zip_path, "rb") as f:
                return f.read()

        zip_bytes = await asyncio.to_thread(_write_zip)

        s3_key = f"projects/{project_id}/audio-export/{job_id}.zip"
        cloudfront_url = await upload_video(zip_bytes, s3_key, "application/zip")

        await svc.update_job_status(
            job_id,
            JobStatus.COMPLETED,
            progress=1.0,
            audio_export_url=cloudfront_url,
            audio_export_completed_count=completed,
        )

        logger.info(
            f"[AUDIO-EXPORT-HANDLER] {job_id}: completed {completed}/{len(clips)} "
            f"clips → {cloudfront_url}"
        )
        return {
            "job_id": job_id,
            "status": "completed",
            "audio_export_url": cloudfront_url,
        }

    except CancellationRequested:
        logger.info(f"[AUDIO-EXPORT-HANDLER] {job_id} - Job was cancelled")
        await svc.update_job_status(job_id, JobStatus.CANCELLED, progress=0.0)
        return {"job_id": job_id, "status": "cancelled"}

    except Exception as exc:
        logger.exception(f"[AUDIO-EXPORT-HANDLER] {job_id}: failed — {exc}")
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
