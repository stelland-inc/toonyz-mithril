"""Gate 10 — WebnovelTrailer frame-sample camera judge (#676, Path B epic #672).

Warn-only, sampled via the B1 harness (`judge_qa.run_judge_gate`). Scoped to
`is_trailer_mode` VIDEO jobs only (set at submission by the WebnovelTrailer
stage — see `JobSubmitRequest.is_trailer_mode`).

Two components:
- Deterministic (rule-side, may fold into Tier-1 later): rendered video length
  matches the requested `duration`, and the provider completed without error.
- Vision judge: extracts 4-6 frames at regular intervals from the finished
  video (ffmpeg, same subprocess pattern as `video_splitter_generation.py`)
  and asks a vision model whether the instructed camera technique (push_in /
  pull_out / tracking / fixed — `camera_choreography.CAMERA_TECHNIQUES`)
  actually happened across the ordered frames. A single frame can't show
  camera movement — this is why it's a Path B judge and not a Tier-1
  deterministic check.

Mandatory human review for climax/cliffhanger scenes is a SEPARATE,
unconditional surface (frontend issue #685) — this judge never gates, and its
sampled verdict is not what drives that review queue.

Overlap with the refine-prompts alignment check (#676 blocker 1) — RESOLVED, no
overlap:
- `src/app/api/webnovel-trailer/refine-prompts/route.ts` ran PRE-generation on a
  single start frame and asked "does the prompt's subject match the image?",
  rewriting the prompt on mismatch. Gate 10 runs POST-generation over 5 ordered
  frames and asks "did the instructed camera motion actually happen?", warning
  only. Different axis, different timing, different action — complementary, not
  duplicated work.
- Moot in practice: both call sites (bulk `handleRefinePrompts` and per-clip
  `handleRefineClip` in `WebnovelTrailer/index.tsx`) were intentionally dropped
  by `df603fd0`. The route is unreferenced; nothing replaced it.
- If refine-prompts is ever reinstated, note the coupling: it rewrites the same
  `job.prompt` that `_detect_instructed_technique` regexes below. Its rule 3
  ("keep any camera movement instructions… they MUST appear at the start") is a
  soft LLM guarantee, and a rewrite that drops the camera term makes this gate
  silently skip the clip rather than fail loudly.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import tempfile
from typing import Any

from app.config import get_settings
from app.core.camera_choreography import CAMERA_TECHNIQUES
from app.prompts.webnovel_trailer_judge import (
    ACTIVE_WEBNOVEL_TRAILER_JUDGE_FRAMES_INTRO_PROMPT,
    ACTIVE_WEBNOVEL_TRAILER_JUDGE_INSTRUCTION_PROMPT,
)
from app.providers.llm.gemini import log_ai_call
from app.workers.handlers.judge_qa import run_judge_gate
from app.observability import bind_job_context

logger = logging.getLogger(__name__)

GATE = "gate10_webnovel_trailer_camera"

FRAME_COUNT = 5
DURATION_TOLERANCE_SECONDS = 1.5
_SCORING_MODEL = "gemini-3.5-flash-lite"
_SCORING_TIMEOUT = 45.0

# Mirrors storyboard_qa.py's _VARIANT_CAMERA_PATTERN vocabulary (push_in/pull_out/
# tracking/fixed), unified into a single technique->pattern map since a completed
# VIDEO job's `prompt` is one already-selected variant, not lettered A-D. Extended
# to cover the other two entries in camera_choreography.CAMERA_TECHNIQUES
# (dutch_angle, handheld) for completeness — a prompt naming any of the 6 should
# be checkable, even though push/pull/tracking are the ones most often judged.
_CAMERA_TECHNIQUE_PATTERNS: dict[str, re.Pattern] = {
    "push_in": re.compile(r"push.in", re.IGNORECASE),
    "pull_out": re.compile(r"pull.out", re.IGNORECASE),
    "tracking": re.compile(r"tracking", re.IGNORECASE),
    "fixed": re.compile(r"fixed|locked.off", re.IGNORECASE),
    "dutch_angle": re.compile(r"dutch.angle", re.IGNORECASE),
    "handheld": re.compile(r"handheld", re.IGNORECASE),
    "slow_orbit": re.compile(r"orbit", re.IGNORECASE),
    "crane_up": re.compile(r"crane.up", re.IGNORECASE),
    "slow_pan": re.compile(r"slow.pan", re.IGNORECASE),
}

# Soft reconciliation, not an assert: a bare `assert` is stripped under `python -O` and
# would import-crash this handler the day CAMERA_TECHNIQUES gains an entry. An unmapped
# technique only means clips instructing it skip the camera check (and report
# `not_applicable`), which is the warn-only failure mode we want.
_UNMAPPED_TECHNIQUES = set(CAMERA_TECHNIQUES) - set(_CAMERA_TECHNIQUE_PATTERNS)
if _UNMAPPED_TECHNIQUES:
    logger.warning(
        "[GATE10-JUDGE] no regex for camera techniques %s — clips instructing them "
        "will skip the camera check",
        sorted(_UNMAPPED_TECHNIQUES),
    )


def _detect_instructed_technique(prompt: str) -> str | None:
    """Return the first CAMERA_TECHNIQUES keyword found in the clip's prompt, if any."""
    for technique, pattern in _CAMERA_TECHNIQUE_PATTERNS.items():
        if pattern.search(prompt or ""):
            return technique
    return None


def _run_ffprobe_duration(video_path: str) -> float:
    cmd = ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", video_path]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {result.stderr}")
    data = json.loads(result.stdout)
    return float(data.get("format", {}).get("duration", 0) or 0)


def _run_ffmpeg_extract_frame(video_path: str, timestamp: float, output_path: str) -> None:
    cmd = [
        "ffmpeg", "-y",
        "-ss", str(timestamp),
        "-i", video_path,
        "-frames:v", "1",
        "-q:v", "2",
        output_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg frame extraction failed: {result.stderr}")


def _extract_frames(video_path: str, duration: float, count: int = FRAME_COUNT) -> list[bytes]:
    """Extract `count` frames at regular intervals, ordered chronologically.

    Keeps a 5% margin off each end to avoid black/transition frames at the
    very start/end of a clip.
    """
    if duration <= 0:
        return []

    margin = duration * 0.05
    span = max(duration - 2 * margin, 0.01)
    if count > 1:
        timestamps = [margin + span * i / (count - 1) for i in range(count)]
    else:
        timestamps = [duration / 2]

    frames: list[bytes] = []
    with tempfile.TemporaryDirectory() as tmpdir:
        for i, ts in enumerate(timestamps):
            out_path = os.path.join(tmpdir, f"frame_{i}.jpg")
            _run_ffmpeg_extract_frame(video_path, ts, out_path)
            with open(out_path, "rb") as f:
                frames.append(f.read())
    return frames


async def _download_video(video_url: str, dest_path: str) -> None:
    import httpx

    async with httpx.AsyncClient(timeout=300.0) as http:
        resp = await http.get(video_url)
        resp.raise_for_status()
        await asyncio.to_thread(lambda: open(dest_path, "wb").write(resp.content))


def _deterministic_checks(job: Any, actual_duration: float) -> tuple[bool, list[str]]:
    """Rule-side checks: rendered length matches request, provider reported no error."""
    problems: list[str] = []

    if job.error_code or job.error_message:
        problems.append(f"provider error recorded: {job.error_code or job.error_message}")

    requested_duration = job.duration
    if requested_duration is not None and actual_duration > 0:
        drift = abs(actual_duration - requested_duration)
        if drift > DURATION_TOLERANCE_SECONDS:
            problems.append(
                f"rendered duration {actual_duration:.1f}s drifts from requested "
                f"{requested_duration}s by {drift:.1f}s"
            )

    return (len(problems) == 0, problems)


async def _score_camera_motion(
    frames: list[bytes],
    technique: str,
    api_key: str,
) -> dict[str, Any]:
    """Vision judge: did `technique` actually happen across the ordered frames?

    Fail-open on any error/timeout — mirrors style_scorer.score_style_consistency.
    """
    if not api_key or not frames:
        return {"observed": True, "reason": "scoring_skipped"}

    try:
        return await asyncio.wait_for(
            _score(frames, technique, api_key), timeout=_SCORING_TIMEOUT
        )
    except asyncio.TimeoutError:
        logger.warning("[GATE10-JUDGE] Camera motion scoring timed out — skipping")
        return {"observed": True, "reason": "scoring_skipped"}
    except Exception:
        logger.exception("[GATE10-JUDGE] Camera motion scoring failed — skipping")
        return {"observed": True, "reason": "scoring_skipped"}


async def _score(frames: list[bytes], technique: str, api_key: str) -> dict[str, Any]:
    from google import genai
    from google.genai import types

    from app.core.rate_limiter import distributed_rate_limit

    client = genai.Client(api_key=api_key)

    parts: list[types.Part] = [
        types.Part.from_text(text=ACTIVE_WEBNOVEL_TRAILER_JUDGE_FRAMES_INTRO_PROMPT.render(
            frame_count=len(frames)
        ))
    ]
    for frame_bytes in frames:
        parts.append(types.Part.from_bytes(data=frame_bytes, mime_type="image/jpeg"))

    parts.append(types.Part.from_text(text=ACTIVE_WEBNOVEL_TRAILER_JUDGE_INSTRUCTION_PROMPT.render(
        technique=technique, technique_description=_technique_description(technique)
    )))

    import time as _time
    _started = _time.monotonic()
    async with distributed_rate_limit("gemini"):
        response = await asyncio.to_thread(
            client.models.generate_content,
            model=_SCORING_MODEL,
            contents=parts,
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
    # #717 — prompt_version reaches a structured log line, same convention as
    # app/providers/image/gemini.py.
    log_ai_call(
        stage=ACTIVE_WEBNOVEL_TRAILER_JUDGE_INSTRUCTION_PROMPT.id,
        prompt_version=ACTIVE_WEBNOVEL_TRAILER_JUDGE_INSTRUCTION_PROMPT.version,
        model=_SCORING_MODEL,
        latency_ms=(_time.monotonic() - _started) * 1000,
        status="success",
    )

    data = json.loads(response.text)
    return {
        "observed": bool(data.get("observed", True)),
        "reason": str(data.get("reason", "")),
    }


def _technique_description(technique: str) -> str:
    return {
        "push_in": "camera moves closer to the subject over the clip",
        "pull_out": "camera moves away from the subject over the clip",
        "tracking": "camera follows the subject's movement laterally",
        "fixed": "camera does not move; only the subject moves",
        "dutch_angle": "camera is tilted off-horizontal, horizon line askew",
        "handheld": "camera shakes or drifts continuously as if hand-held",
        "slow_orbit": "camera circles slowly around the subject over the clip",
        "crane_up": "camera rises upward, revealing more of the scene below",
        "slow_pan": "camera pivots slowly in place, sweeping across the scene",
    }.get(technique, technique)


async def _judge_fn(job_id: str) -> dict[str, Any]:
    from app.services.firestore import get_job_queue_service

    job = await get_job_queue_service().get_job(job_id)
    if job is None:
        return {"verdict": "error", "reason": "job not found", "model": None}

    bind_job_context(job)
    if not job.video_url:
        return {"verdict": "error", "reason": "no video_url on completed job", "model": None}

    settings = get_settings()
    api_key = settings.gemini_api_key or ""

    reasons: list[str] = []
    verdict = "pass"
    camera_checked = False
    technique: str | None = None
    actual_duration = 0.0

    with tempfile.TemporaryDirectory() as tmpdir:
        video_path = os.path.join(tmpdir, "clip.mp4")
        try:
            await _download_video(job.video_url, video_path)
            actual_duration = await asyncio.to_thread(_run_ffprobe_duration, video_path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[GATE10-JUDGE] Failed to download/probe video for job %s: %s", job_id, exc)
            return {"verdict": "error", "reason": f"video probe failed: {exc}", "model": None}

        deterministic_ok, problems = _deterministic_checks(job, actual_duration)
        if not deterministic_ok:
            verdict = "fail"
            reasons.extend(problems)

        technique = _detect_instructed_technique(job.prompt)
        if technique is not None and api_key:
            try:
                frames = await asyncio.to_thread(_extract_frames, video_path, actual_duration)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[GATE10-JUDGE] Frame extraction failed for job %s: %s", job_id, exc)
                frames = []

            if frames:
                motion_result = await _score_camera_motion(frames, technique, api_key)
                # A fail-open scoring skip is not evidence the motion happened — it must
                # not count as a completed camera check either.
                camera_checked = motion_result.get("reason") != "scoring_skipped"
                if not motion_result["observed"]:
                    verdict = "fail"
                    reasons.append(
                        f"instructed '{technique}' camera motion not observed across frames: "
                        f"{motion_result['reason']}"
                    )

    # An unjudged clip must never read as a clean pass: during calibration that mixes
    # "judged and clean" with "never judged" into one rate and makes the gate look far
    # more agreeable than it is. Deterministic failures still outrank this.
    if verdict == "pass" and not camera_checked:
        verdict = "not_applicable"
        if technique is None:
            reasons.append("camera check skipped: no camera technique named in the clip prompt")
        elif not api_key:
            reasons.append(f"camera check skipped: no gemini api key (instructed '{technique}')")
        else:
            reasons.append(
                f"camera check skipped: frame extraction or scoring unavailable "
                f"(instructed '{technique}')"
            )

    return {
        "verdict": verdict,
        "reason": "; ".join(reasons) if reasons else "length/error checks and camera motion within tolerance",
        "model": _SCORING_MODEL,
        # Lets the calibration pass separate judged from unjudged clips, and read the
        # deterministic duration drift without re-probing the video.
        "details": {
            "instructed_technique": technique,
            "camera_checked": camera_checked,
            "actual_duration": actual_duration,
            "requested_duration": job.duration,
        },
    }


async def run_gate10_judge(job_id: str) -> None:
    """Entry point dispatched fire-and-forget after a trailer VIDEO job completes."""
    settings = get_settings()

    async def judge_fn() -> dict[str, Any]:
        return await _judge_fn(job_id)

    await run_judge_gate(
        job_id,
        GATE,
        judge_fn,
        enabled=settings.judge_gate10_enabled,
        sample_rate=settings.judge_gate10_sample_rate,
    )
