"""RC3 final-cut handler (#1017).

Orchestration only; the pure logic is `app/core/video_cut.py`. One job cuts one video plan's
clips into a single captioned file: it checks every clip key against the clip docs (D14), downloads
the files by key, probes them, runs one ffmpeg graph, uploads
`projects/{projectId}/rc3/{runId}/cuts/{jobId}.{ext}`, writes the cut doc
`.../videoPlans/{planId}/cuts/{jobId}` and the project's `finalVideoUrl` (D17).

With a music track (#1044, gate `RC3_MUSIC_ENABLED`) the handler checks the track doc first (D10),
downloads its audio, runs an audio-only loudnorm measure pass, then renders with the readings (D12).

The browser sends ids and keys, never URLs. A `video_key` is accepted only if it is that clip's
current `videoKey` or one of its `history[].videoKey`; anything else fails the job with
`invalid_request` before a file is read. Free: no provider call and no credit booking (D19);
`latencyMs` and `renderSec` go to the cut doc and the log.
"""

import asyncio
import json
import logging
import os
import re
import shutil
import tempfile
import time
from dataclasses import replace
from typing import Any

from app.config import get_settings
from app.core import video_cut
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.services import s3
from app.services.firestore import get_job_queue_service, get_rc3_run_service

logger = logging.getLogger(__name__)

RENDER_TIMEOUT_SEC = 900
# How often the render's progress is written (the page shows a bar from it).
PROGRESS_WRITE_EVERY_SEC = 2.0


class CutFailedError(Exception):
    """A cut that cannot be made; ``code`` is the job's error code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class CutCancelledError(Exception):
    pass


# --- Seams the tests replace ----------------------------------------------------------


async def _probe(path: str) -> tuple[float, bool]:
    """``(duration seconds, has audio)`` of a local file via ffprobe."""
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
        "-of", "json", path,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise CutFailedError("internal_error", f"ffprobe failed: {err.decode(errors='replace')[-300:]}")
    data = json.loads(out or b"{}")
    duration = float((data.get("format") or {}).get("duration") or 0)
    has_audio = any(s.get("codec_type") == "audio" for s in data.get("streams") or [])
    return duration, has_audio


async def _run_ffmpeg(args: list[str], total_sec: float, on_progress: Any) -> None:
    """Run ffmpeg; ``on_progress(0..1)`` is called as the render advances."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1", *args,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )

    async def read_progress() -> None:
        assert proc.stdout is not None
        async for raw in proc.stdout:
            match = re.match(r"out_time_(?:us|ms)=(\d+)", raw.decode(errors="replace"))
            if match and total_sec > 0:
                await on_progress(min(1.0, int(match.group(1)) / 1_000_000 / total_sec))

    async def run() -> bytes:
        assert proc.stderr is not None
        _, err = await asyncio.gather(read_progress(), proc.stderr.read())
        await proc.wait()
        return err

    try:
        err = await asyncio.wait_for(run(), timeout=RENDER_TIMEOUT_SEC)
    except TimeoutError:
        proc.kill()
        raise CutFailedError("timeout", f"The render took longer than {RENDER_TIMEOUT_SEC} s") from None
    if proc.returncode != 0:
        raise CutFailedError("internal_error", f"ffmpeg failed: {err.decode(errors='replace')[-500:]}")


async def _measure_loudnorm(args: list[str]) -> video_cut.LoudnormMeasure:
    """Pass 1 of the two-pass loudnorm (D12): run the audio-only graph, read its JSON."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-nostats", "-loglevel", "info", *args,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, err = await asyncio.wait_for(proc.communicate(), timeout=RENDER_TIMEOUT_SEC)
    except TimeoutError:
        proc.kill()
        raise CutFailedError("timeout", f"The loudness pass took longer than {RENDER_TIMEOUT_SEC} s") from None
    text = err.decode(errors="replace")
    if proc.returncode != 0:
        raise CutFailedError("internal_error", f"ffmpeg failed: {text[-500:]}")
    try:
        return video_cut.parse_loudnorm_json(text)
    except ValueError as exc:
        raise CutFailedError("internal_error", str(exc)) from exc


# --- The job --------------------------------------------------------------------------


def _check_clip_keys(requested: list[dict], clips_by_shot: dict[str, dict]) -> None:
    """D14: every ``video_key`` must be that clip's current draw or one of its history."""
    for item in requested:
        shot_id = item["shot_id"]
        doc = clips_by_shot.get(shot_id)
        if not doc:
            raise CutFailedError("invalid_request", f"Shot {shot_id} has no clip in this plan")
        allowed = {doc.get("videoKey")} | {h.get("videoKey") for h in doc.get("history") or []}
        allowed.discard(None)
        if item["video_key"] not in allowed:
            raise CutFailedError("invalid_request", f"The video for shot {shot_id} is not one of its draws")


async def _check_music_track(runs: Any, ids: tuple[str, ...], plan_id: str, track_id: str) -> dict:
    """D10: the track must be a completed doc under this plan; returns the doc."""
    track = await runs.get_music_track(*ids, plan_id, track_id)
    if not track or track.get("status") != "completed" or not track.get("audioKey"):
        raise CutFailedError("invalid_request", f"Music track {track_id} is not a finished track of this plan")
    return track


def _to_cut_clip(item: dict, path: str, duration: float, has_audio: bool) -> video_cut.CutClip:
    return video_cut.CutClip(
        path=path,
        source_duration=duration,
        has_audio=has_audio,
        trim_in=item.get("trim_in"),
        trim_out=item.get("trim_out"),
        playback_rate=item.get("playback_rate"),
        volume=item.get("volume"),
        fade_in=item.get("fade_in"),
        fade_out=item.get("fade_out"),
        caption=item.get("caption"),
        cues=[
            video_cut.CaptionCue(c["start_sec"], c["end_sec"], c["text"])
            for c in item.get("caption_cues") or []
        ],
    )


async def process_rc3_cut(job_id: str) -> dict:
    """Cut one plan's clips into a single video and upload it."""
    job_queue_service = get_job_queue_service()
    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[RC3-CUT] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    runs = get_rc3_run_service()
    ids = (
        job.project_id,
        job.rc3_run_id or "",
        job.rc3_direction_id or "",
        job.rc3_storyboard_id or "",
    )
    plan_id = job.rc3_plan_id or ""
    started = time.monotonic()

    async def update_cut(fields: dict[str, Any]) -> None:
        await runs.update_cut(*ids, plan_id, job_id, fields)

    async def check_cancelled() -> None:
        current = await job_queue_service.get_job(job_id)
        if current and current.cancellation_requested:
            raise CutCancelledError()

    state = JobStateMachine(job.id, job.status)
    tmpdir = tempfile.mkdtemp(prefix=f"rc3cut_{job_id}_")
    try:
        state.transition_to(JobStatus.PREPARING)
        await job_queue_service.update_job_status(job.id, JobStatus.PREPARING)
        await update_cut({"status": "running", "progress": 0.0})

        requested = job.rc3_cut_clips or []
        plan_doc = await runs.get_video_plan(*ids, plan_id) or {}
        plan_shots = [j["shot_ids"][0] for j in (plan_doc.get("plan") or {}).get("jobs", [])]
        clips_by_shot = {c["shotId"]: c for c in await runs.list_clips(*ids, plan_id)}
        _check_clip_keys(requested, clips_by_shot)
        # R1: with the gate off the music request is ignored and the cut is made as before.
        music_request = job.rc3_cut_music if get_settings().rc3_music_enabled else None
        track: dict = {}
        if music_request:  # D10: refused before any file is read
            track = await _check_music_track(runs, ids, plan_id, music_request["track_id"])
        left_out = [s for s in plan_shots if s not in {r["shot_id"] for r in requested}]

        options = video_cut.normalize_options(job.rc3_cut_options)
        font_path = get_settings().rc3_cut_font_path
        if job.rc3_cut_captions_enabled and not os.path.isfile(font_path):
            raise CutFailedError("internal_error", "The caption font is missing on the worker")

        cut_clips: list[video_cut.CutClip] = []
        for index, item in enumerate(requested):
            await check_cancelled()
            local = os.path.join(tmpdir, f"clip_{index}.mp4")
            data = await s3.download_binary_object(item["video_key"])
            await asyncio.to_thread(_write_file, local, data)
            duration, has_audio = await _probe(local)
            if duration <= 0:
                raise CutFailedError("invalid_request", f"The video for shot {item['shot_id']} has no length")
            cut_clips.append(_to_cut_clip(item, local, duration, has_audio))

        music: video_cut.MusicBed | None = None
        music_doc: dict | None = None
        if music_request:
            await check_cancelled()
            bed_path = os.path.join(tmpdir, "bed.mp3")
            await asyncio.to_thread(_write_file, bed_path, await s3.download_binary_object(track["audioKey"]))
            bed_duration, _ = await _probe(bed_path)
            if bed_duration <= 0:
                raise CutFailedError("invalid_request", "The music track has no length")
            muted_ids = set(music_request.get("muted_shot_ids") or [])
            music = video_cut.MusicBed(
                path=bed_path,
                duration_sec=bed_duration,
                muted=[item["shot_id"] in muted_ids for item in requested],
            )
            music_doc = {
                "trackId": music_request["track_id"],
                "mutedShotIds": sorted(muted_ids),
            }

        output_path = os.path.join(tmpdir, f"cut.{options.extension}")

        def build(bed: video_cut.MusicBed | None, measure_only: bool = False) -> video_cut.CutPlan:
            try:
                return video_cut.build_cut_plan(
                    cut_clips,
                    output_path,
                    options,
                    font_path=font_path,
                    captions_enabled=job.rc3_cut_captions_enabled,
                    work_dir=tmpdir,
                    music=bed,
                    measure_only=measure_only,
                )
            except video_cut.CutLimitError as exc:
                raise CutFailedError("invalid_request", str(exc)) from exc

        plan = build(music)
        if music is not None:
            measure_plan = build(music, measure_only=True)
            await check_cancelled()
            measured = await _measure_loudnorm(measure_plan.args)
            music = replace(music, measured=measured)
            plan = build(music)
        for path, text in plan.text_files.items():
            await asyncio.to_thread(_write_file, path, text.encode("utf-8"))

        await check_cancelled()
        state.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job.id, JobStatus.GENERATING)
        last_write = 0.0

        async def on_progress(fraction: float) -> None:
            nonlocal last_write
            now = time.monotonic()
            if now - last_write < PROGRESS_WRITE_EVERY_SEC:
                return
            last_write = now
            await update_cut({"progress": round(fraction, 3)})
            await job_queue_service.update_job(job.id, progress=round(fraction, 3))

        render_started = time.monotonic()
        await _run_ffmpeg(plan.args, plan.total_sec, on_progress)
        render_sec = round(time.monotonic() - render_started, 2)

        await check_cancelled()
        state.transition_to(JobStatus.UPLOADING)
        await job_queue_service.update_job_status(job.id, JobStatus.UPLOADING)
        key = f"projects/{job.project_id}/rc3/{ids[1]}/cuts/{job.id}.{options.extension}"
        body = await asyncio.to_thread(_read_file, output_path)
        url = await s3.upload_binary_object(key, body, content_type=options.content_type)

        latency_ms = int((time.monotonic() - started) * 1000)
        completed: dict[str, Any] = {
                "status": "completed",
                "progress": 1.0,
                "videoKey": key,
                "videoUrl": url,
                "downloadFileName": f"rc3-cut-{job.id[:8]}.{options.extension}",
                "durationSec": round(plan.total_sec, 2),
                "leftOut": left_out,
                "latencyMs": latency_ms,
                "renderSec": render_sec,
                "error": None,
        }
        if music_doc:
            completed["music"] = music_doc
        await update_cut(completed)
        await runs.set_project_final_video(job.project_id, url)
        await job_queue_service.update_job_status(job.id, JobStatus.COMPLETED, progress=1.0)
        logger.info(
            f"[RC3-CUT] {job.id} done: {len(requested)} clips, {plan.total_sec:.1f}s, "
            f"left out {left_out}, renderSec={render_sec}, latencyMs={latency_ms}"
        )
        return {"job_id": job.id, "status": "completed", "video_key": key}
    except CutCancelledError:
        await update_cut({"status": "cancelled", "error": None})
        await job_queue_service.update_job_status(job.id, JobStatus.CANCELLED)
        return {"job_id": job.id, "status": "cancelled"}
    except CutFailedError as exc:
        return await _fail(job_queue_service, update_cut, job.id, exc.code, str(exc))
    except Exception as exc:  # noqa: BLE001 - every failure must reach the cut doc
        logger.exception(f"[RC3-CUT] {job.id} failed")
        return await _fail(
            job_queue_service, update_cut, job.id, "internal_error", f"{type(exc).__name__}: {exc}"
        )
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


async def _fail(service: Any, update_cut: Any, job_id: str, code: str, message: str) -> dict:
    await update_cut({"status": "failed", "error": {"code": code, "message": message}})
    await service.fail_job(job_id, code, message, retryable=False)
    return {"job_id": job_id, "status": "failed", "error": message}


def _write_file(path: str, data: bytes) -> None:
    with open(path, "wb") as f:
        f.write(data)


def _read_file(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()
