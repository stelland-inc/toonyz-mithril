"""Cut times of one uploaded finished video (#1186, spec D6-D9).

One job reads one video for one direction: download, probe, detect, pick, then one write of ``finishedVideo`` on the
direction. A failed job writes nothing on it, so an earlier video stays. The cut rules are in
``app/core/finished_video.py``.
"""

import asyncio
import logging
import os
import tempfile
from datetime import UTC, datetime

import httpx

from app.api.deps import CurrentUser
from app.api.video_job_access import VideoJobRefused, check_source
from app.core.finished_video import pick_cuts
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.services.firestore import get_job_queue_service, get_rc3_run_service
from app.workers.handlers.video_splitter_generation import _run_ffprobe

logger = logging.getLogger(__name__)

MAX_BYTES = 512 * 1024 * 1024  # spec D4
_TOO_LARGE = "The video is larger than 512 MB."
_UNREADABLE = "The file is not a readable video."


class FinishedVideoError(Exception):
    """A video that cannot be used; the text is shown on the page."""


async def _download(url: str, path: str) -> None:
    """Stream the video to disk, refusing it by its stated length and again by what actually arrives."""
    async with httpx.AsyncClient(timeout=300.0) as client, client.stream("GET", url) as resp:
        resp.raise_for_status()
        if int(resp.headers.get("content-length") or 0) > MAX_BYTES:
            raise FinishedVideoError(_TOO_LARGE)
        size = 0
        with open(path, "wb") as file:
            async for chunk in resp.aiter_bytes(1024 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise FinishedVideoError(_TOO_LARGE)
                await asyncio.to_thread(file.write, chunk)


def _probe(path: str) -> float:
    """The length in seconds of a file that holds a video stream."""
    try:
        data = _run_ffprobe(path)
        duration = float(data["format"]["duration"])
        if not any(stream.get("codec_type") == "video" for stream in data["streams"]):
            raise FinishedVideoError(_UNREADABLE)
    except (RuntimeError, KeyError, ValueError) as exc:
        raise FinishedVideoError(_UNREADABLE) from exc
    return duration


def _detect(path: str) -> list[tuple[float, float]]:
    """``(time, score)`` of every cut ``ContentDetector`` finds at its defaults."""
    # Imported here so a missing package fails this job, not the worker's start.
    from scenedetect import (
        ContentDetector,
        SceneManager,
        StatsManager,
        VideoOpenFailure,
        open_video,
    )

    stats = StatsManager()
    manager = SceneManager(stats)
    manager.add_detector(ContentDetector())
    try:
        video = open_video(path)
    except VideoOpenFailure as exc:  # ffprobe can read files OpenCV cannot
        raise FinishedVideoError(_UNREADABLE) from exc
    manager.detect_scenes(video)
    # Looked up by the timecode itself: with a variable frame rate, a frame number can name a neighbouring frame.
    return [
        (start.get_seconds(), stats.get_metrics(start, ["content_val"])[0])
        for start, _end in manager.get_scene_list()[1:]
    ]


async def process_rc3_finished_video(job_id: str, s3_video_url: str) -> dict:
    """Find the cuts of one video and save them on its direction."""
    queue = get_job_queue_service()
    job = await queue.get_job(job_id)
    if not job:
        logger.error(f"[RC3-FINISHED-VIDEO] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}
    if job.status != JobStatus.PENDING:  # a second delivery: never rewrite what the first one did
        return {"job_id": job_id, "status": "skipped"}

    bind_job_context(job)
    runs = get_rc3_run_service()
    ids = (job.project_id, job.rc3_run_id or "", job.rc3_direction_id or "")
    state = JobStateMachine(job.id, job.status)
    try:
        state.transition_to(JobStatus.PREPARING)
        await queue.update_job_status(job.id, JobStatus.PREPARING, progress=0.05)

        direction = await runs.get_direction(*ids) or {}
        shots = len((direction.get("direction") or {}).get("shots") or [])
        if not shots:
            raise FinishedVideoError("The direction has no shots.")
        try:
            source = await check_source(CurrentUser(uid=job.user_id or ""), job.project_id, s3_video_url)
        except VideoJobRefused as refused:
            raise FinishedVideoError(str(refused)) from None

        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "source.mp4")
            await _download(source, path)
            duration = await asyncio.to_thread(_probe, path)

            state.transition_to(JobStatus.GENERATING)
            await queue.update_job_status(job.id, JobStatus.GENERATING, progress=0.4)
            scored = await asyncio.to_thread(_detect, path)

        try:
            cuts, guessed = pick_cuts(scored, shots, duration)
        except ValueError as exc:  # too short for this many shots
            raise FinishedVideoError(str(exc)) from None

        await runs.update_direction(*ids, {"finishedVideo": {
            "videoUrl": s3_video_url,
            "durationSec": duration,
            "cuts": cuts,
            "guessedCuts": guessed,
            "detectedCount": len(scored),
            "directionDigest": direction.get("directionDigest"),
            "jobId": job.id,
            "uploadedBy": job.user_id,
            "uploadedAt": datetime.now(UTC).isoformat(),
        }})
        await queue.update_job_status(job.id, JobStatus.COMPLETED, progress=1.0)
        return {"job_id": job.id, "status": "completed"}
    except FinishedVideoError as exc:
        return await _end_failed(queue, job.id, "invalid_request", str(exc))
    except Exception:  # noqa: BLE001 - the page stops loading on every failure
        logger.exception(f"[RC3-FINISHED-VIDEO] {job.id} failed")
        return await _end_failed(queue, job.id, "internal_error", "The video could not be processed.")


async def _end_failed(queue, job_id: str, code: str, message: str) -> dict:
    await queue.fail_job(job_id, code, message, retryable=False)
    return {"job_id": job_id, "status": "failed", "error": message}
