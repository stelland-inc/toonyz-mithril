"""Video Assemble generation handler.

Waits for all child video_restyle jobs to complete, downloads segments in
shot/segment order, concatenates with ffmpeg, conditionally muxes original
audio (Route A) or uses embedded Seedance audio (Route B), and uploads the
assembled scene video to S3.
"""

import asyncio
import logging
import os
import shutil
import tempfile

import httpx

from app.api.deps import CurrentUser
from app.api.video_job_access import (
    MAX_RESTYLE_JOBS,
    VideoJobRefused,
    check_project,
    check_restyle_job,
    check_source,
    restyle_ids_ok,
    restyle_source,
)
from app.config import get_settings
from app.core.errors import VideoJobError, classify_exception
from app.models.job import JobDocument, JobStatus
from app.services.firestore import get_job_queue_service
from app.services.s3 import upload_video
from app.observability import bind_job_context

logger = logging.getLogger(__name__)
settings = get_settings()

POLL_INTERVAL_SECONDS = 10
ASSEMBLE_TIMEOUT_SECONDS = 30 * 60  # 30 minutes


class CancellationRequested(Exception):
    """Raised when job cancellation is detected."""

    pass


async def _check_cancellation(job_id: str) -> None:
    """Check if cancellation has been requested for a job."""
    svc = get_job_queue_service()
    job = await svc.get_job(job_id)
    if job and job.cancellation_requested:
        logger.info(f"[VIDEO-ASSEMBLE-HANDLER] Cancellation detected for job {job_id}")
        raise CancellationRequested(f"Job {job_id} was cancelled by user")


async def _wait_for_restyle_jobs(
    assemble_job_id: str,
    restyle_job_ids: list[str],
    project_id: str,
) -> list[JobDocument]:
    """Poll until all restyle jobs complete. Returns completed job docs, each a video_restyle job on ``project_id``."""
    svc = get_job_queue_service()
    terminal = {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED}
    elapsed = 0.0

    while elapsed < ASSEMBLE_TIMEOUT_SECONDS:
        await _check_cancellation(assemble_job_id)

        jobs: list[JobDocument] = []
        all_done = True
        for rjid in restyle_job_ids:
            rjob = await svc.get_job(rjid)
            if rjob is None:
                raise RuntimeError(f"Restyle job {rjid} not found in Firestore")
            # SR-13 (P0-4d): only the project's own restyle jobs, on every read of their documents.
            check_restyle_job(rjob, project_id)
            if rjob.status in {JobStatus.FAILED, JobStatus.CANCELLED}:
                raise RuntimeError(
                    f"Restyle job {rjid} ended with status {rjob.status.value}"
                )
            if rjob.status not in terminal:
                all_done = False
            jobs.append(rjob)

        if all_done:
            return jobs

        logger.info(
            f"[VIDEO-ASSEMBLE-HANDLER] {assemble_job_id}: waiting for restyle jobs "
            f"({sum(1 for j in jobs if j.status == JobStatus.COMPLETED)}/"
            f"{len(restyle_job_ids)} done)"
        )
        await asyncio.sleep(POLL_INTERVAL_SECONDS)
        elapsed += POLL_INTERVAL_SECONDS

    raise TimeoutError(
        f"Restyle jobs did not complete within {ASSEMBLE_TIMEOUT_SECONDS}s"
    )


async def _download_file(url: str, dest_path: str) -> None:
    """Stream-download a URL to a local file path."""
    async with httpx.AsyncClient(follow_redirects=True, timeout=300.0) as client:
        async with client.stream("GET", url) as resp:
            resp.raise_for_status()
            with open(dest_path, "wb") as f:
                async for chunk in resp.aiter_bytes(65536):
                    f.write(chunk)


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


async def process_video_assemble_generation(job_id: str, worker_id: str) -> dict:
    """
    Assemble restyled segments into one scene video.

    Steps:
    1. PREPARING: wait for all child restyle jobs to complete
    2. GENERATING: download segments in order, normalize codecs, ffmpeg concat
    3. GENERATING: conditional audio mux (Route A: original / Route B: Seedance)
    4. UPLOADING → COMPLETED: upload assembled video, write assembled_video_url
    """
    svc = get_job_queue_service()
    tmpdir = tempfile.mkdtemp(prefix="assemble_")

    logger.info(
        f"[VIDEO-ASSEMBLE-HANDLER] ========== Starting video assemble job {job_id} =========="
    )

    try:
        await svc.update_job(job_id, worker_id=worker_id)

        job = await svc.get_job(job_id)
        if not job:
            raise RuntimeError(f"Job {job_id} not found")

        bind_job_context(job)
        restyle_job_ids = job.restyle_job_ids or []
        if not restyle_job_ids:
            raise ValueError("video_assemble job has no restyle_job_ids")

        audio_mode = job.audio_mode or "original"
        project_id = job.project_id

        # SR-13 (P0-4d): the job's user must still be allowed the project, every restyle job ID must be well formed
        # and the audio must be a key of the project on the videos CDN, before any read. The audio is fetched from
        # the address built from the checked key, never from the stored string.
        user = CurrentUser(uid=job.user_id or "")
        if len(restyle_job_ids) > MAX_RESTYLE_JOBS or not restyle_ids_ok(restyle_job_ids):
            raise VideoJobRefused()
        await check_project(user, project_id)
        audio_url = await check_source(user, project_id, job.audio_url) if job.audio_url else None

        logger.info(
            f"[VIDEO-ASSEMBLE-HANDLER] {job_id}: assembling {len(restyle_job_ids)} "
            f"segments audio_mode={audio_mode}"
        )

        # ------------------------------------------------------------------ #
        # 1. PREPARING: wait for child restyle jobs
        # ------------------------------------------------------------------ #
        await svc.update_job_status(job_id, JobStatus.PREPARING, progress=0.05)
        restyle_jobs = await _wait_for_restyle_jobs(job_id, restyle_job_ids, project_id)

        # Sort by shot (scene_index) then segment (clip_index) ascending
        restyle_jobs.sort(key=lambda j: (j.scene_index or 0, j.clip_index or 0))

        await _check_cancellation(job_id)

        # ------------------------------------------------------------------ #
        # 2. GENERATING: download segments
        # ------------------------------------------------------------------ #
        await svc.update_job_status(job_id, JobStatus.GENERATING, progress=0.1)

        segment_paths: list[str] = []
        for i, rjob in enumerate(restyle_jobs):
            # SR-13 (P0-4d): the segment's address is built from the restyle job's own file, not its stored URL.
            segment_url = restyle_source(rjob, project_id)
            raw_path = os.path.join(tmpdir, f"raw_{i:03d}.mp4")
            logger.info(f"[VIDEO-ASSEMBLE-HANDLER] {job_id}: downloading segment {i}")
            await _download_file(segment_url, raw_path)
            segment_paths.append(raw_path)

            progress = 0.1 + (i + 1) / len(restyle_jobs) * 0.3
            await svc.update_job_status(job_id, JobStatus.GENERATING, progress=progress)

        await _check_cancellation(job_id)

        # Normalize codecs to libx264/aac for a clean concat
        normalized_paths: list[str] = []
        for i, raw_path in enumerate(segment_paths):
            norm_path = os.path.join(tmpdir, f"norm_{i:03d}.mp4")
            await _run_ffmpeg(
                [
                    "-y",
                    "-i", raw_path,
                    "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                    "-c:a", "aac", "-b:a", "128k",
                    "-movflags", "+faststart",
                    norm_path,
                ],
                label=f"normalize segment {i}",
            )
            normalized_paths.append(norm_path)

        await svc.update_job_status(job_id, JobStatus.GENERATING, progress=0.5)
        await _check_cancellation(job_id)

        # Write concat list file (ffmpeg concat demuxer)
        concat_list_path = os.path.join(tmpdir, "concat_list.txt")
        with open(concat_list_path, "w") as f:
            for norm_path in normalized_paths:
                escaped = norm_path.replace("'", "'\\''")
                f.write(f"file '{escaped}'\n")

        concat_path = os.path.join(tmpdir, "concat.mp4")
        await _run_ffmpeg(
            [
                "-y",
                "-f", "concat", "-safe", "0",
                "-i", concat_list_path,
                "-c", "copy",
                concat_path,
            ],
            label="concat",
        )

        await svc.update_job_status(job_id, JobStatus.GENERATING, progress=0.7)
        await _check_cancellation(job_id)

        # ------------------------------------------------------------------ #
        # 3. Audio mux
        # ------------------------------------------------------------------ #
        output_path = os.path.join(tmpdir, "assembled.mp4")
        if audio_mode == "original" and audio_url:
            # Route A: mux extracted original audio onto the concat video
            audio_path = os.path.join(tmpdir, "original_audio")
            logger.info(f"[VIDEO-ASSEMBLE-HANDLER] {job_id}: downloading original audio")
            await _download_file(audio_url, audio_path)
            await _run_ffmpeg(
                [
                    "-y",
                    "-i", concat_path,
                    "-i", audio_path,
                    "-c:v", "copy", "-c:a", "aac",
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-shortest",
                    output_path,
                ],
                label="audio mux (Route A)",
            )
        else:
            # Route B: Seedance audio already embedded in the concat
            shutil.copy2(concat_path, output_path)

        await svc.update_job_status(job_id, JobStatus.GENERATING, progress=0.85)
        await _check_cancellation(job_id)

        # ------------------------------------------------------------------ #
        # 4. UPLOADING → COMPLETED
        # ------------------------------------------------------------------ #
        await svc.update_job_status(job_id, JobStatus.UPLOADING, progress=0.9)

        s3_key = f"projects/{project_id}/assembled/{job_id}.mp4"
        video_bytes = await asyncio.to_thread(
            lambda: open(output_path, "rb").read()
        )
        cloudfront_url = await upload_video(video_bytes, s3_key, "video/mp4")

        await svc.update_job_status(
            job_id,
            JobStatus.COMPLETED,
            progress=1.0,
            assembled_video_url=cloudfront_url,
        )

        logger.info(
            f"[VIDEO-ASSEMBLE-HANDLER] {job_id}: completed → {cloudfront_url}"
        )
        return {
            "job_id": job_id,
            "status": "completed",
            "assembled_video_url": cloudfront_url,
        }

    except CancellationRequested:
        logger.info(f"[VIDEO-ASSEMBLE-HANDLER] {job_id} - Job was cancelled")
        await svc.update_job_status(job_id, JobStatus.CANCELLED, progress=0.0)
        return {"job_id": job_id, "status": "cancelled"}

    except Exception as exc:
        logger.exception(f"[VIDEO-ASSEMBLE-HANDLER] {job_id}: failed — {exc}")
        # A refusal is final: the same job is refused again before any read (lesson P4c-R2-L1).
        err = VideoJobError.invalid_request(str(exc)) if isinstance(exc, VideoJobRefused) else classify_exception(exc)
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
