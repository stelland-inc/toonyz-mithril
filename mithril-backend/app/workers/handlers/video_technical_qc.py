"""WP6 — video technical QC on the CPU worker (#869, AWS GPU eval lane epic #877).

Decode errors, blank/black frames, resolution, fps and duration on a finished render.
This is ffprobe plus one ffmpeg decode pass; `app/core/video_technical_qc.py` holds the
parsing and the verdict, this module holds the subprocesses and the I/O.

Three deliberate boundaries, all from the issue:

* **CPU worker, not the GPU queue.** It is a container read, not inference. Running frame
  extraction on the g7e would burn the vCPU that should be feeding batched inference —
  48 vCPU across 4 GPUs is 12 per GPU, under the 16/GPU the instance-selection doc calls a
  requirement. So extraction happens here, in Seoul, next to the media.
* **No NVDEC bulk decode.** Not worth building at this volume; do not add one to justify
  GPU spend.
* **It owns the duration check.** `ShotSpec.duration_seconds` vs the container's actual
  duration is a subtraction, and WP5 must not spend VLM seconds on it. Where the render
  carries #867 origin provenance the intent comes from its storyboard clip; otherwise it
  falls back to the job's requested `duration`, which is a weaker claim and is labelled as
  such in `details.expected_duration_source`.

Per the #869 amendment this is also upstream of #876's throughput: the sampled frames are
uploaded as an artifact so the GPU box is handed URLs, and frames are extracted **once**
and reused across every rerun instead of re-pulling media cross-region on each pass.

Warn-only, sampled, default OFF — same `judge_qa.run_judge_gate` contract as every other
gate. A technical failure never fails the render.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import tempfile
from typing import Any

from app.config import get_settings
from app.core.video_technical_qc import (
    TechnicalQCResult,
    VideoProbe,
    evaluate,
    parse_blackdetect,
    parse_decode_errors,
    parse_ffprobe,
)
from app.observability import bind_job_context
from app.workers.handlers.judge_qa import run_judge_gate

logger = logging.getLogger(__name__)

GATE = "wp6_video_technical_qc"

_MODEL = "ffprobe+ffmpeg"
_PROBE_TIMEOUT = 60
_DECODE_TIMEOUT = 300
_FRAME_TIMEOUT = 30
_DOWNLOAD_TIMEOUT = 300.0

# blackdetect defaults: a run must last at least 0.1s to count (single-frame flashes are
# encoder artefacts, not blank output) and a frame is "black" below 10% pixel luminance.
_BLACKDETECT_FILTER = "blackdetect=d=0.1:pix_th=0.10"


def _run_ffprobe(video_path: str) -> VideoProbe:
    cmd = [
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_format", "-show_streams", video_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=_PROBE_TIMEOUT)
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {result.stderr}")
    return parse_ffprobe(json.loads(result.stdout or "{}"))


def _run_decode_pass(video_path: str) -> list[str]:
    """Full decode to null at error verbosity. Empty result = the file decoded end to end.

    A non-zero exit is itself a decode failure, so its stderr is returned rather than
    raised — the point of the pass is to report broken files, not to crash on them.
    """
    cmd = ["ffmpeg", "-v", "error", "-i", video_path, "-f", "null", "-"]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=_DECODE_TIMEOUT)
    errors = parse_decode_errors(result.stderr)
    if result.returncode != 0 and not errors:
        errors = [f"ffmpeg exited {result.returncode} with no error output"]
    return errors


def _run_blackdetect_pass(video_path: str) -> list:
    """Second decode pass — blackdetect logs at info level, which the error-level decode
    pass above suppresses by design (mixing them would make decode faults unparseable)."""
    cmd = [
        "ffmpeg", "-hide_banner", "-v", "info", "-i", video_path,
        "-vf", _BLACKDETECT_FILTER, "-an", "-f", "null", "-",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=_DECODE_TIMEOUT)
    return parse_blackdetect(result.stderr)


def _frame_timestamps(duration: float, count: int) -> list[float]:
    """Evenly spaced sample points, 5% margin off each end so the sample is not dominated
    by a provider's fade-in/fade-out (same margin as gate 10's extractor)."""
    if duration <= 0 or count <= 0:
        return []
    if count == 1:
        return [duration / 2]
    margin = duration * 0.05
    span = max(duration - 2 * margin, 0.01)
    return [margin + span * i / (count - 1) for i in range(count)]


def _extract_frame(video_path: str, timestamp: float, output_path: str) -> None:
    cmd = [
        "ffmpeg", "-y", "-ss", str(timestamp), "-i", video_path,
        "-frames:v", "1", "-q:v", "2", output_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=_FRAME_TIMEOUT)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg frame extraction failed: {result.stderr}")


def _extract_frames(video_path: str, timestamps: list[float]) -> list[bytes]:
    frames: list[bytes] = []
    with tempfile.TemporaryDirectory() as tmpdir:
        for i, ts in enumerate(timestamps):
            out_path = os.path.join(tmpdir, f"frame_{i:02d}.jpg")
            _extract_frame(video_path, ts, out_path)
            with open(out_path, "rb") as fh:
                frames.append(fh.read())
    return frames


async def _download_video(video_url: str, dest_path: str) -> None:
    import httpx

    async with httpx.AsyncClient(timeout=_DOWNLOAD_TIMEOUT) as http:
        resp = await http.get(video_url)
        resp.raise_for_status()
        await asyncio.to_thread(lambda: open(dest_path, "wb").write(resp.content))


async def _upload_frames(
    project_id: str, job_id: str, frames: list[bytes], timestamps: list[float]
) -> list[dict[str, Any]]:
    """Write the sampled frames to the eval staging bucket and return their URLs.

    Never raises: the frames are an artifact for #876's throughput, not part of the
    verdict, and a storage failure must not turn a clean technical QC into an error.
    """
    from app.services.s3 import get_eval_frame_key, upload_binary_object

    settings = get_settings()
    bucket = settings.video_technical_qc_frames_bucket or None

    artifacts: list[dict[str, Any]] = []
    for index, (frame, ts) in enumerate(zip(frames, timestamps)):
        key = get_eval_frame_key(project_id, job_id, index)
        try:
            url = await upload_binary_object(key, frame, content_type="image/jpeg", bucket=bucket)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[WP6-QC] frame upload failed for job %s (%s): %s", job_id, key, exc)
            continue
        artifacts.append({"index": index, "timestamp": round(ts, 3), "url": url})
    return artifacts


async def _resolve_intent_duration(job: Any) -> tuple[float | None, str]:
    """Intended clip length, preferring the storyboard clip's over the job's request.

    Returns `(seconds, source)`. `source` is part of the verdict: a drift measured against
    the job's own requested duration only says the provider ignored the request, while one
    measured against `ShotSpec.duration_seconds` says the render does not match what the
    story asked for. Conflating them would make the calibration pass unreadable.

    Never raises — a failed join degrades to the requested duration.
    """
    requested = float(job.duration) if getattr(job, "duration", None) else None

    if not job.project_id or (job.origin_clip_uid is None and job.origin_clip_index is None):
        return requested, "requested" if requested is not None else "unknown"

    try:
        from app.core.shot_spec import build_shot_spec
        # StoryboardService, not JobQueueService: get_all_clips lives on the former, and
        # the wrong accessor raised AttributeError straight into the `except Exception`
        # below -- so this join silently never ran and every verdict reported
        # expected_duration_source="requested". A drift against `requested` only says the
        # provider ignored the request; only the ShotSpec comparison says the render does
        # not match what the story asked for, which is the check this function exists for.
        from app.services.firestore import get_storyboard_service

        clips = await get_storyboard_service().get_all_clips(
            job.project_id, part_index=job.origin_part_index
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
            return requested, "requested" if requested is not None else "unknown"

        spec = build_shot_spec(clip, variant=job.origin_variant or "a")
        if spec.duration_seconds is not None:
            return float(spec.duration_seconds), "shot_spec"
    except Exception as exc:  # noqa: BLE001
        logger.warning("[WP6-QC] ShotSpec duration join failed for job %s: %s", job.id, exc)

    return requested, "requested" if requested is not None else "unknown"


async def _qc_fn(job_id: str) -> dict[str, Any]:
    from app.services.firestore import get_job_queue_service

    job = await get_job_queue_service().get_job(job_id)
    if job is None:
        return {"verdict": "error", "reason": "job not found", "model": None}

    bind_job_context(job)
    if not job.video_url:
        return {"verdict": "error", "reason": "no video_url on completed job", "model": None}

    settings = get_settings()
    expected_duration, duration_source = await _resolve_intent_duration(job)

    with tempfile.TemporaryDirectory() as tmpdir:
        video_path = os.path.join(tmpdir, "clip.mp4")
        try:
            await _download_video(job.video_url, video_path)
            probe = await asyncio.to_thread(_run_ffprobe, video_path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[WP6-QC] download/probe failed for job %s: %s", job_id, exc)
            return {"verdict": "error", "reason": f"probe failed: {exc}", "model": _MODEL}

        # Both passes are best-effort: `None` means "did not run", which `evaluate` keeps
        # distinct from "ran clean" so a crashed ffmpeg never reads as a clean clip.
        decode_errors: list[str] | None
        try:
            decode_errors = await asyncio.to_thread(_run_decode_pass, video_path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[WP6-QC] decode pass failed for job %s: %s", job_id, exc)
            decode_errors = None

        black_intervals: list | None
        try:
            black_intervals = await asyncio.to_thread(_run_blackdetect_pass, video_path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[WP6-QC] blackdetect pass failed for job %s: %s", job_id, exc)
            black_intervals = None

        result: TechnicalQCResult = evaluate(
            probe,
            decode_errors=decode_errors,
            black_intervals=black_intervals,
            expected_duration_seconds=expected_duration,
            expected_aspect_ratio=job.aspect_ratio,
            black_ratio_threshold=settings.video_technical_qc_black_ratio_threshold,
            min_fps=settings.video_technical_qc_min_fps,
            min_height=settings.video_technical_qc_min_height,
        )

        timestamps = _frame_timestamps(
            probe.duration_seconds or 0.0, settings.video_technical_qc_frame_count
        )
        frame_artifacts: list[dict[str, Any]] = []
        if timestamps:
            try:
                frames = await asyncio.to_thread(_extract_frames, video_path, timestamps)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[WP6-QC] frame extraction failed for job %s: %s", job_id, exc)
                frames = []
            if frames:
                frame_artifacts = await _upload_frames(
                    job.project_id, job_id, frames, timestamps
                )

    return {
        "verdict": result.verdict,
        "reason": "; ".join(result.problems) if result.problems else "technical QC clean",
        "model": _MODEL,
        "details": {
            "probe": probe.model_dump(),
            "checks_run": result.checks_run,
            "problems": result.problems,
            "decode_error_count": None if decode_errors is None else len(decode_errors),
            "decode_errors": decode_errors,
            "black_intervals": (
                None if black_intervals is None else [i.model_dump() for i in black_intervals]
            ),
            "expected_duration_seconds": expected_duration,
            # Which claim the duration drift was measured against — see
            # `_resolve_intent_duration`. Never collapse these two in a rollup.
            "expected_duration_source": duration_source,
            # The reusable artifact (#869 amendment): extracted once here, consumed by the
            # GPU evaluators as URLs so they never re-pull or re-decode this clip.
            "frames": frame_artifacts,
        },
    }


async def run_video_technical_qc(job_id: str) -> None:
    """Entry point dispatched fire-and-forget after a VIDEO job completes."""
    settings = get_settings()

    async def qc_fn() -> dict[str, Any]:
        return await _qc_fn(job_id)

    await run_judge_gate(
        job_id,
        GATE,
        qc_fn,
        enabled=settings.video_technical_qc_enabled,
        sample_rate=settings.video_technical_qc_sample_rate,
    )
