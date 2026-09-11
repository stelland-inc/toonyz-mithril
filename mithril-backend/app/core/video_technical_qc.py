"""Technical QC on a rendered clip — pure decision logic (#869, WP6 of the AWS GPU lane).

Decode errors, blank/black frames, resolution, fps and duration are container facts, not
vision problems. They are answered by `ffprobe` and one `ffmpeg` decode pass on the
existing CPU worker; no GPU, no VLM, and explicitly no NVDEC bulk decode (see the issue —
do not build one to justify GPU spend).

This module owns the parsing and the verdict; `workers/handlers/video_technical_qc.py`
owns the subprocesses, the download and the Firestore/S3 I/O. Pure in, pure out, so every
threshold is testable without a video file.

Two rules carried over from `shot_spec.py`, for the same reason:

1. **Unknown is `None`, never a plausible default.** A probe that cannot read a duration
   reports `None`, not `0.0` — `0.0` reads as "the render is empty", which is a guaranteed
   false positive the day this gate gets teeth (#870).
2. **A check that did not run is not a pass.** An empty `decode_errors` list means the
   decode pass ran and found nothing; `None` means it never ran, and `checks_run` on the
   result says which checks actually happened. A calibration pass must read that
   alongside the verdict rather than mixing "checked and clean" with "never checked" into
   one agreeable-looking rate.
"""
from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

# A rendered clip's ratio never lands exactly on 16/9 after encoder rounding (1920x1080 is
# exact, 1920x1088 is not), so the aspect check needs slack. 5% separates "padded by the
# encoder" from "the provider returned the wrong orientation", which is the only aspect
# failure worth a warning.
ASPECT_RATIO_TOLERANCE = 0.05

# Seconds. Matches gate 10's DURATION_TOLERANCE_SECONDS — the same drift, measured the
# same way, must not produce two different answers on two gates.
DURATION_TOLERANCE_SECONDS = 1.5

_ASPECT_RATIOS: dict[str, float] = {"16:9": 16 / 9, "9:16": 9 / 16}

# `black_start:12.3 black_end:13.0 black_duration:0.7`, one line per run, on ffmpeg's
# stderr from the blackdetect filter.
_BLACKDETECT_RE = re.compile(
    r"black_start:\s*(?P<start>[\d.]+)\s+black_end:\s*(?P<end>[\d.]+)\s+"
    r"black_duration:\s*(?P<duration>[\d.]+)"
)


class BlackInterval(BaseModel):
    start: float
    end: float
    duration: float


class VideoProbe(BaseModel):
    """What ffprobe could read off the container. Every field optional — a partially
    readable file is still worth reporting on, and a missing field must not be confused
    with a zero one."""

    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    codec: str | None = None
    pix_fmt: str | None = None
    nb_frames: int | None = None
    has_video_stream: bool = False
    has_audio_stream: bool = False


class TechnicalQCResult(BaseModel):
    verdict: str  # "pass" | "fail" | "not_applicable"
    problems: list[str] = []
    checks_run: list[str] = []


def _to_float(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result > 0 else None


def _to_int(value: Any) -> int | None:
    try:
        result = int(value)
    except (TypeError, ValueError):
        return None
    return result if result > 0 else None


def parse_fps(rate: Any) -> float | None:
    """Parse ffprobe's `num/den` rational frame rate. `0/0` (unknown) returns None."""
    if rate is None:
        return None
    text = str(rate)
    if "/" in text:
        num, _, den = text.partition("/")
        numerator, denominator = _to_float(num), _to_float(den)
        if numerator is None or denominator is None:
            return None
        return numerator / denominator
    return _to_float(text)


def parse_ffprobe(data: dict) -> VideoProbe:
    """Project `ffprobe -show_format -show_streams` JSON into a VideoProbe."""
    streams = data.get("streams") or []
    fmt = data.get("format") or {}

    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    probe = VideoProbe(
        duration_seconds=_to_float(fmt.get("duration")),
        has_video_stream=video is not None,
        has_audio_stream=audio is not None,
    )
    if video is None:
        return probe

    probe.width = _to_int(video.get("width"))
    probe.height = _to_int(video.get("height"))
    # `avg_frame_rate` is the whole-file average and is what a variable-rate render should
    # be judged on; `r_frame_rate` is the base rate and over-reports on VFR output.
    probe.fps = parse_fps(video.get("avg_frame_rate")) or parse_fps(video.get("r_frame_rate"))
    probe.codec = video.get("codec_name") or None
    probe.pix_fmt = video.get("pix_fmt") or None
    probe.nb_frames = _to_int(video.get("nb_frames"))
    # Some providers write the duration on the stream and not the container.
    if probe.duration_seconds is None:
        probe.duration_seconds = _to_float(video.get("duration"))
    return probe


def parse_blackdetect(stderr: str) -> list[BlackInterval]:
    """Extract the black runs ffmpeg's `blackdetect` filter reported on stderr."""
    return [
        BlackInterval(
            start=float(m.group("start")),
            end=float(m.group("end")),
            duration=float(m.group("duration")),
        )
        for m in _BLACKDETECT_RE.finditer(stderr or "")
    ]


def black_ratio(intervals: list[BlackInterval], duration_seconds: float | None) -> float | None:
    """Fraction of the clip that is black. None when the duration is unknown — a ratio
    against an unknown denominator is not a measurement."""
    if duration_seconds is None or duration_seconds <= 0:
        return None
    return min(sum(i.duration for i in intervals) / duration_seconds, 1.0)


def parse_decode_errors(stderr: str, *, max_lines: int = 10) -> list[str]:
    """Lines from an `ffmpeg -v error -f null -` full decode pass.

    Anything printed at error level during a complete decode is a real decode fault
    (corrupt packet, truncated stream, missing moov). Empty stderr means the file decoded
    end to end.
    """
    lines = [line.strip() for line in (stderr or "").splitlines() if line.strip()]
    return lines[:max_lines]


def evaluate(
    probe: VideoProbe,
    *,
    decode_errors: list[str] | None = None,
    black_intervals: list[BlackInterval] | None = None,
    expected_duration_seconds: float | None = None,
    expected_aspect_ratio: str | None = None,
    duration_tolerance_seconds: float = DURATION_TOLERANCE_SECONDS,
    black_ratio_threshold: float = 0.20,
    min_fps: float = 8.0,
    min_height: int = 480,
) -> TechnicalQCResult:
    """Decide a warn-only technical verdict from an already-run probe.

    `expected_duration_seconds` is `ShotSpec.duration_seconds` where the render can be
    joined back to its storyboard clip, and the job's requested duration otherwise — the
    issue folds this check in here precisely so no VLM second is spent on a subtraction.

    `decode_errors` and `black_intervals` carry the rule-2 distinction in their type: an
    empty list is "the pass ran and found nothing", `None` is "the pass did not run". They
    must not collapse into each other, or a crashed ffmpeg reads as a clean clip.
    """
    problems: list[str] = []
    checks_run: list[str] = []

    if not probe.has_video_stream:
        # Nothing downstream is meaningful without a video stream, and reporting the
        # absent resolution/fps as separate failures would trip four alarms for one fault.
        return TechnicalQCResult(
            verdict="fail",
            problems=["no video stream in container"],
            checks_run=["stream"],
        )
    checks_run.append("stream")

    if decode_errors is not None:
        checks_run.append("decode")
        if decode_errors:
            problems.append(f"decode errors ({len(decode_errors)}): {decode_errors[0]}")

    if black_intervals is not None:
        ratio = black_ratio(black_intervals, probe.duration_seconds)
        if ratio is not None:
            checks_run.append("black_frames")
            if ratio > black_ratio_threshold:
                problems.append(
                    f"{ratio:.0%} of the clip is black ({len(black_intervals)} run(s), "
                    f"threshold {black_ratio_threshold:.0%})"
                )

    if probe.duration_seconds is None:
        problems.append("container reports no duration")
    elif expected_duration_seconds is not None:
        checks_run.append("duration")
        drift = abs(probe.duration_seconds - expected_duration_seconds)
        if drift > duration_tolerance_seconds:
            problems.append(
                f"rendered duration {probe.duration_seconds:.1f}s drifts from intended "
                f"{expected_duration_seconds:.1f}s by {drift:.1f}s"
            )

    if probe.width is None or probe.height is None:
        problems.append("container reports no resolution")
    else:
        checks_run.append("resolution")
        if probe.height < min_height:
            problems.append(f"resolution {probe.width}x{probe.height} below {min_height}p")
        expected_ratio = _ASPECT_RATIOS.get(expected_aspect_ratio or "")
        if expected_ratio is not None:
            checks_run.append("aspect_ratio")
            actual_ratio = probe.width / probe.height
            if abs(actual_ratio - expected_ratio) / expected_ratio > ASPECT_RATIO_TOLERANCE:
                problems.append(
                    f"aspect ratio {actual_ratio:.2f} ({probe.width}x{probe.height}) is not "
                    f"the requested {expected_aspect_ratio}"
                )

    if probe.fps is None:
        problems.append("container reports no frame rate")
    else:
        checks_run.append("fps")
        if probe.fps < min_fps:
            problems.append(f"frame rate {probe.fps:.1f}fps below {min_fps:.1f}fps")

    if problems:
        return TechnicalQCResult(verdict="fail", problems=problems, checks_run=checks_run)
    # A `pass` here always covers at least resolution and fps — a probe missing either
    # reports it as a problem above rather than silently skipping it — so the only way to
    # under-check a clip is a crashed decode/blackdetect pass, and `checks_run` is what
    # says so. Read it alongside the verdict during calibration; "pass" on its own does
    # not mean every check ran (rule 2).
    return TechnicalQCResult(verdict="pass", checks_run=checks_run)
