"""Video Splitter generation task handler.

Given an S3/CloudFront video URL:
1. Download the video to a temp file
2. Probe duration/metadata with ffprobe
3. Detect shot boundaries with PySceneDetect ContentDetector
4. Sub-split shots longer than 10 s into segments snapped to {5, 8, 10} s
5. Cut each segment with ffmpeg and upload to S3
6. Extract audio with ffmpeg and upload to S3
7. Write the shot manifest + audio URL to Firestore and mark COMPLETED
"""

import asyncio
import json
import logging
import os
import subprocess
import tempfile
import uuid

import httpx
from functools import partial

from app.api.deps import CurrentUser
from app.api.video_job_access import VideoJobRefused, check_source
from app.config import get_settings
from app.core.errors import VideoJobError, classify_exception
from app.core.retry import RetryState
from app.core.state_machine import JobStateMachine
from app.workers.completion_guard import complete_job, settle_error
from app.models.job import JobDocument, JobStatus
from app.services.firestore import get_job_queue_service
from app.services.s3 import upload_video
from app.observability import bind_job_context

logger = logging.getLogger(__name__)
settings = get_settings()

# Maximum shot/segment length before sub-splitting
MAX_SEGMENT_SECONDS = 10.0

# Minimum reference-clip length accepted by Seedance r2v (must be >= 1.8s).
# We use a small margin above the hard limit because ffmpeg "-c copy" cuts on
# keyframes and can land slightly short of the requested duration.
MIN_SEGMENT_SECONDS = 2.0

# Allowed snap targets (seconds). Kept at 5/8/10 deliberately (#667): this
# splits *source* video for the restyle pipeline, not Seedance generation
# output — there's no shot_count/multi-shot concept here, so it doesn't take
# the 12/15 grid extension.
SNAP_TARGETS = (5, 8, 10)


class CancellationRequested(Exception):
    """Raised when job cancellation is detected."""
    pass


async def _check_cancellation(job_id: str) -> None:
    """Check if cancellation has been requested for a job."""
    job_queue_service = get_job_queue_service()
    job = await job_queue_service.get_job(job_id)
    if job and job.cancellation_requested:
        logger.info(f"[VIDEO-SPLITTER-HANDLER] Cancellation detected for job {job_id}")
        raise CancellationRequested(f"Job {job_id} was cancelled by user")


def _snap_duration(duration: float) -> float:
    """Round *duration* to the nearest value in SNAP_TARGETS, clamped to MAX_SEGMENT_SECONDS."""
    if duration <= 0:
        return SNAP_TARGETS[0]
    snapped = min(SNAP_TARGETS, key=lambda t: abs(t - duration))
    return float(snapped)


def _sub_split_shot(start_sec: float, end_sec: float) -> list[tuple[float, float]]:
    """
    Split a shot into sub-segments, each at most MAX_SEGMENT_SECONDS long.

    Each sub-segment's duration is snapped to the nearest value in SNAP_TARGETS.
    The last segment may be smaller and is snapped to the nearest target (minimum 5 s).

    Returns:
        List of (sub_start, sub_end) tuples in seconds.
    """
    total = end_sec - start_sec
    if total <= MAX_SEGMENT_SECONDS:
        snapped = _snap_duration(total)
        return [(start_sec, min(start_sec + snapped, end_sec))]

    segments: list[tuple[float, float]] = []
    cursor = start_sec
    while cursor < end_sec:
        remaining = end_sec - cursor
        if remaining <= MAX_SEGMENT_SECONDS:
            # Last (possibly short) segment — snap its duration
            snapped = _snap_duration(remaining)
            seg_end = min(cursor + snapped, end_sec)
        else:
            seg_end = cursor + MAX_SEGMENT_SECONDS
        segments.append((cursor, seg_end))
        cursor = seg_end
    return segments


def _merge_short_segments(
    segments: list[dict], min_seconds: float = MIN_SEGMENT_SECONDS
) -> list[dict]:
    """
    Merge any segment shorter than *min_seconds* into an adjacent segment.

    Seedance r2v rejects reference clips below ~1.8s. A detected shot can be
    shorter than that (quick cuts), and sub-splitting a long shot can leave a
    short tail (e.g. a 21s shot → 10 + 10 + 1). Because the restyled clips are
    concatenated back together in order, the timeline must stay contiguous —
    so we absorb a too-short segment into a neighbour rather than dropping or
    padding it. The neighbour with the smaller duration is chosen to avoid
    growing a clip well past MAX_SEGMENT_SECONDS.

    The surviving segment keeps the absorbing neighbour's shot_index /
    segment_index identity, so the manifest stays consistent with the restyle
    jobs the frontend creates from it.
    """
    segs = [dict(s) for s in segments]

    while len(segs) > 1:
        # Find the first segment still under the minimum.
        idx = next(
            (i for i, s in enumerate(segs) if s["duration"] < min_seconds), None
        )
        if idx is None:
            break

        prev_i = idx - 1 if idx > 0 else None
        next_i = idx + 1 if idx < len(segs) - 1 else None
        if prev_i is not None and next_i is not None:
            target = prev_i if segs[prev_i]["duration"] <= segs[next_i]["duration"] else next_i
        else:
            target = prev_i if prev_i is not None else next_i

        # Segments are contiguous, so the merged span is the union of the two.
        lo = min(segs[target]["start_sec"], segs[idx]["start_sec"])
        hi = max(segs[target]["end_sec"], segs[idx]["end_sec"])
        segs[target]["start_sec"] = lo
        segs[target]["end_sec"] = hi
        segs[target]["duration"] = hi - lo
        segs.pop(idx)

    if segs and segs[0]["duration"] < min_seconds:
        logger.warning(
            "[VIDEO-SPLITTER-HANDLER] Source too short to satisfy the %.1fs "
            "Seedance r2v minimum (only %.2fs available) — clip may be rejected.",
            min_seconds,
            segs[0]["duration"],
        )

    return segs


def _run_ffprobe(video_path: str) -> dict:
    """Run ffprobe on *video_path* and return parsed JSON output."""
    cmd = [
        "ffprobe",
        "-v", "quiet",
        "-print_format", "json",
        "-show_streams",
        "-show_format",
        video_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {result.stderr}")
    return json.loads(result.stdout)


def _run_ffmpeg_cut(
    input_path: str,
    output_path: str,
    start_sec: float,
    end_sec: float,
) -> None:
    """Cut a segment from *input_path* into *output_path* without re-encoding."""
    duration = end_sec - start_sec
    cmd = [
        "ffmpeg",
        "-y",
        "-ss", str(start_sec),
        "-i", input_path,
        "-t", str(duration),
        "-c", "copy",
        "-avoid_negative_ts", "make_zero",
        output_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg cut failed: {result.stderr}")


def _run_ffmpeg_extract_audio(input_path: str, output_path: str) -> None:
    """Extract audio from *input_path* into *output_path* as AAC (.m4a)."""
    cmd = [
        "ffmpeg",
        "-y",
        "-i", input_path,
        "-vn",
        "-acodec", "aac",
        "-b:a", "192k",
        output_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg audio extraction failed: {result.stderr}")


async def _handle_error(
    job: JobDocument,
    error: VideoJobError,
    state_machine: JobStateMachine,
    s3_video_url: str,
    custom_api_key: str | None = None,
) -> dict:
    """Handle a job error with potential retry."""
    from app.workers.tasks import retry_failed_video_splitter_job

    job_queue_service = get_job_queue_service()
    logger.error(
        f"[VIDEO-SPLITTER-HANDLER] [{job.id}] Error: {error.code.value} - {error.message}"
    )

    # S-1: an error after the job's completed write (keep it completed, mark it), or a completed write that never
    # landed (fail it with its saved output, record as on success): never retried, never raises.
    settled = await settle_error(job_queue_service, job, error, state_machine)
    if settled is not None:
        return settled

    retry_state = RetryState(
        max_retries=job.max_retries,
        retry_count=job.retry_count,
    )
    retry_state.record_failure(error.code.value, error.message)

    if error.retryable and retry_state.can_retry():
        delay = retry_state.get_next_delay(error.code)
        logger.info(
            f"[VIDEO-SPLITTER-HANDLER] [{job.id}] Will retry in {delay:.1f}s "
            f"(attempt {retry_state.retry_count}/{retry_state.max_retries})"
        )

        state_machine.transition_to(JobStatus.FAILED)
        await job_queue_service.update_job(
            job.id,
            status=JobStatus.PENDING.value,
            retry_count=retry_state.retry_count,
            error_code=error.code.value,
            error_message=error.message,
            error_retryable=True,
        )

        await retry_failed_video_splitter_job.kiq(
            job.id, s3_video_url, delay, custom_api_key
        )

        return {
            "job_id": job.id,
            "status": "retry_scheduled",
            "retry_after": delay,
            "attempt": retry_state.retry_count,
        }
    else:
        logger.warning(
            f"[VIDEO-SPLITTER-HANDLER] [{job.id}] Moving to DLQ after {retry_state.retry_count} attempts"
        )

        state_machine.transition_to(JobStatus.FAILED)
        await job_queue_service.update_job_status(
            job.id,
            JobStatus.FAILED,
            error_code=error.code.value,
            error_message=error.message,
            error_retryable=False,
        )

        await job_queue_service.move_to_dlq(
            job.id,
            error.code.value,
            error.message,
            retry_state.failure_history,
        )

        return {
            "job_id": job.id,
            "status": "failed",
            "error_code": error.code.value,
            "error_message": error.message,
            "moved_to_dlq": True,
        }


async def process_video_splitter_generation(
    job_id: str,
    s3_video_url: str,
    api_key: str | None = None,
    worker_id: str = "worker-1",
) -> dict:
    """
    Main entry point for video splitter processing.

    Steps:
    1. PENDING → PREPARING: download video
    2. Probe with ffprobe
    3. Detect shots with PySceneDetect
    4. PREPARING → GENERATING: cut segments and upload to S3
    5. GENERATING → UPLOADING: extract audio and upload to S3
    6. UPLOADING → COMPLETED: update Firestore manifest
    """
    job_queue_service = get_job_queue_service()

    logger.info(
        f"[VIDEO-SPLITTER-HANDLER] ========== Starting video splitter job {job_id} =========="
    )

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[VIDEO-SPLITTER-HANDLER] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    logger.info(
        f"[VIDEO-SPLITTER-HANDLER] Job {job_id}: project={job.project_id}, "
        f"audio_mode={job.audio_mode}"
    )

    state_machine = JobStateMachine(job_id, job.status)
    await job_queue_service.update_job(job_id, worker_id=worker_id)

    # Use a single temp directory for all intermediate files
    with tempfile.TemporaryDirectory() as tmpdir:
        try:
            # ------------------------------------------------------------------ #
            # 1. PREPARING: download source video
            # ------------------------------------------------------------------ #
            state_machine.transition_to(JobStatus.PREPARING)
            await job_queue_service.update_job_status(
                job_id, JobStatus.PREPARING, progress=0.05
            )

            await _check_cancellation(job_id)

            if not s3_video_url:
                raise VideoJobError.invalid_request("No source video URL provided")

            # SR-14 (P0-4d): the job's user must still be allowed the project, and the video must be the one the job
            # stored at submit, a key of the project on the videos CDN; it is fetched from the address built from
            # that key. A refusal is final (lesson P4c-R2-L1).
            try:
                if s3_video_url != getattr(job, "source_video_url", None):
                    raise VideoJobRefused()
                source = await check_source(
                    CurrentUser(uid=job.user_id or ""), job.project_id, job.source_video_url
                )
            except VideoJobRefused as refused:
                raise VideoJobError.invalid_request(str(refused)) from None

            video_path = os.path.join(tmpdir, "source.mp4")
            logger.info(f"[VIDEO-SPLITTER-HANDLER] {job_id} - Downloading the source video")
            async with httpx.AsyncClient(timeout=300.0) as http:
                resp = await http.get(source)
                resp.raise_for_status()
                await asyncio.to_thread(
                    lambda: open(video_path, "wb").write(resp.content)
                )

            logger.info(
                f"[VIDEO-SPLITTER-HANDLER] {job_id} - Downloaded "
                f"{os.path.getsize(video_path) // 1024} KB"
            )

            # ------------------------------------------------------------------ #
            # 2. ffprobe: get duration/metadata
            # ------------------------------------------------------------------ #
            probe_data = await asyncio.to_thread(_run_ffprobe, video_path)
            total_duration: float = float(
                probe_data.get("format", {}).get("duration", 0) or 0
            )
            logger.info(
                f"[VIDEO-SPLITTER-HANDLER] {job_id} - Duration: {total_duration:.2f}s"
            )

            await job_queue_service.update_job_status(
                job_id, JobStatus.PREPARING, progress=0.15
            )

            # ------------------------------------------------------------------ #
            # 3. PySceneDetect: detect shot boundaries
            # ------------------------------------------------------------------ #
            await _check_cancellation(job_id)

            logger.info(f"[VIDEO-SPLITTER-HANDLER] {job_id} - Running shot detection...")

            def _detect_shots() -> list[tuple[float, float]]:
                # Import inside function to avoid startup failures if package missing
                from scenedetect import ContentDetector, detect  # type: ignore[import-untyped]

                scenes = detect(video_path, ContentDetector())
                return [
                    (scene[0].get_seconds(), scene[1].get_seconds())
                    for scene in scenes
                ]

            raw_shots: list[tuple[float, float]] = await asyncio.to_thread(_detect_shots)

            if not raw_shots:
                # Fallback: treat the entire clip as one shot
                raw_shots = [(0.0, total_duration)]

            logger.info(
                f"[VIDEO-SPLITTER-HANDLER] {job_id} - Detected {len(raw_shots)} raw shot(s)"
            )

            await job_queue_service.update_job_status(
                job_id, JobStatus.PREPARING, progress=0.25
            )

            # ------------------------------------------------------------------ #
            # 4. Sub-split shots > 10 s
            # ------------------------------------------------------------------ #
            all_segments: list[dict] = []
            for shot_idx, (shot_start, shot_end) in enumerate(raw_shots):
                sub_segs = _sub_split_shot(shot_start, shot_end)
                for seg_idx, (seg_start, seg_end) in enumerate(sub_segs):
                    all_segments.append(
                        {
                            "shot_index": shot_idx,
                            "segment_index": seg_idx,
                            "start_sec": seg_start,
                            "end_sec": seg_end,
                            "duration": seg_end - seg_start,
                            "s3_clip_url": "",  # filled below
                        }
                    )

            logger.info(
                f"[VIDEO-SPLITTER-HANDLER] {job_id} - Total segments after sub-split: "
                f"{len(all_segments)}"
            )

            # Merge segments below the Seedance r2v minimum into a neighbour so
            # no reference clip is too short to submit.
            all_segments = _merge_short_segments(all_segments)
            logger.info(
                f"[VIDEO-SPLITTER-HANDLER] {job_id} - Segments after short-merge: "
                f"{len(all_segments)}"
            )

            # ------------------------------------------------------------------ #
            # 5. GENERATING: cut segments and upload to S3
            # ------------------------------------------------------------------ #
            state_machine.transition_to(JobStatus.GENERATING)
            await job_queue_service.update_job_status(
                job_id, JobStatus.GENERATING, progress=0.30
            )

            for i, seg in enumerate(all_segments):
                await _check_cancellation(job_id)

                seg_path = os.path.join(
                    tmpdir,
                    f"shot_{seg['shot_index']}_seg_{seg['segment_index']}.mp4",
                )
                await asyncio.to_thread(
                    _run_ffmpeg_cut,
                    video_path,
                    seg_path,
                    seg["start_sec"],
                    seg["end_sec"],
                )

                s3_key = (
                    f"video-splitter/{job.project_id}/{job_id}/"
                    f"shot_{seg['shot_index']}_seg_{seg['segment_index']}.mp4"
                )
                seg_bytes = await asyncio.to_thread(
                    lambda p=seg_path: open(p, "rb").read()
                )
                clip_url = await upload_video(seg_bytes, s3_key, "video/mp4")
                seg["s3_clip_url"] = clip_url

                progress = 0.30 + 0.50 * (i + 1) / len(all_segments)
                await job_queue_service.update_job_status(
                    job_id, JobStatus.GENERATING, progress=progress
                )
                logger.info(
                    f"[VIDEO-SPLITTER-HANDLER] {job_id} - Uploaded segment "
                    f"{i + 1}/{len(all_segments)}: {clip_url}"
                )

            # ------------------------------------------------------------------ #
            # 6. UPLOADING: extract audio and upload to S3
            # ------------------------------------------------------------------ #
            state_machine.transition_to(JobStatus.UPLOADING)
            await job_queue_service.update_job_status(
                job_id, JobStatus.UPLOADING, progress=0.82
            )

            await _check_cancellation(job_id)

            audio_url: str | None = None
            audio_path = os.path.join(tmpdir, "audio.m4a")
            try:
                await asyncio.to_thread(_run_ffmpeg_extract_audio, video_path, audio_path)
                audio_s3_key = (
                    f"video-splitter/{job.project_id}/{job_id}/audio.m4a"
                )
                audio_bytes = await asyncio.to_thread(
                    lambda: open(audio_path, "rb").read()
                )
                audio_url = await upload_video(audio_bytes, audio_s3_key, "audio/mp4")
                logger.info(
                    f"[VIDEO-SPLITTER-HANDLER] {job_id} - Uploaded audio: {audio_url}"
                )
            except Exception as exc:
                logger.warning(
                    f"[VIDEO-SPLITTER-HANDLER] {job_id} - Audio extraction failed "
                    f"(non-fatal): {exc}"
                )

            await job_queue_service.update_job_status(
                job_id, JobStatus.UPLOADING, progress=0.95
            )

            # ------------------------------------------------------------------ #
            # 7. COMPLETED: persist manifest to Firestore
            # ------------------------------------------------------------------ #
            await complete_job(job_id, state_machine, partial(  # S-1: COMPLETED in memory once the write lands
                job_queue_service.update_job_status,
                job_id,
                JobStatus.COMPLETED,
                progress=1.0,
                shot_manifest=all_segments,
                audio_url=audio_url,
            ), output={"segment_urls": [seg["s3_clip_url"] for seg in all_segments], "audio_url": audio_url})

            logger.info(
                f"[VIDEO-SPLITTER-HANDLER] {job_id} ========== JOB COMPLETED "
                f"({len(all_segments)} segments) =========="
            )
            return {
                "job_id": job_id,
                "status": "completed",
                "segment_count": len(all_segments),
                "has_audio": audio_url is not None,
            }

        except CancellationRequested:
            logger.info(f"[VIDEO-SPLITTER-HANDLER] {job_id} - Job was cancelled")
            await job_queue_service.update_job_status(
                job_id, JobStatus.CANCELLED, progress=0.0
            )
            return {"job_id": job_id, "status": "cancelled"}

        except VideoJobError as e:
            logger.error(
                f"[VIDEO-SPLITTER-HANDLER] {job_id} - VideoJobError: "
                f"{e.code.value} - {e.message}"
            )
            return await _handle_error(job, e, state_machine, s3_video_url, api_key)

        except Exception as e:
            logger.exception(
                f"[VIDEO-SPLITTER-HANDLER] {job_id} - Unexpected error: "
                f"{type(e).__name__}: {e}"
            )
            video_error = classify_exception(e)
            return await _handle_error(
                job, video_error, state_machine, s3_video_url, api_key
            )
