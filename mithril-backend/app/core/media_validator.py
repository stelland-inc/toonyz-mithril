"""Media and export validator for QA (master QA plan INF-2, intent rc3-qa-has-no-known-answer).

Nothing checks an exported RC3 cut today: no ffprobe, decode, black, freeze or silence pass, and the
cut's length is computed, not measured. This module builds the ffmpeg/ffprobe arguments, parses their
output and judges the result against the requested spec and the plan (planned dips and pauses, the
target length, the loudness target). It reuses the parsers of ``video_technical_qc`` (#869) and
``clip_checks`` (batch 2).

Pure apart from ``top_level_atoms``, which reads box headers from an open file. The CLI
(``scripts/qa_validate_media.py``) runs the subprocesses. Rules carried over from
``video_technical_qc``: unknown is ``None``, never a plausible default, and a check that did not run
is not a pass (``checksRun`` lists what ran).
"""

from __future__ import annotations

import re
import struct
from typing import IO, Any

from app.core import video_technical_qc as vtqc

# Thresholds. Planned dips are 0.3 s fades (``video_cut.DIP_SEC``); a black span near one is planned.
BLACK_MIN_SEC = 0.1
FREEZE_NOISE = 0.003
FREEZE_MIN_SEC = 0.5
SILENCE_DB = -45
SILENCE_MIN_SEC = 2.0
PLANNED_SLACK_SEC = 0.25
AV_LENGTH_TOLERANCE_SEC = 0.1
DEFAULT_LUFS = -16.0
DEFAULT_LUFS_TOLERANCE = 1.0
DEFAULT_TRUE_PEAK_MAX = -1.0
DEFAULT_DURATION_TOLERANCE = 0.2  # a fraction of the target
FPS_TOLERANCE = 0.05

ERROR = "error"
WARNING = "warning"

_FREEZE_START = re.compile(r"freeze_start:\s*([0-9.]+)")
_FREEZE_END = re.compile(r"freeze_end:\s*([0-9.]+)")
_SILENCE_START = re.compile(r"silence_start:\s*(-?[0-9.]+)")
_SILENCE_END = re.compile(r"silence_end:\s*([0-9.]+)")
_LUFS = re.compile(r"I:\s*(-?[0-9.]+|-inf)\s*LUFS")
_PEAK = re.compile(r"True peak:\s*Peak:\s*(-?[0-9.]+|-inf)\s*dBFS", re.S)


# --- Arguments ----------------------------------------------------------------------------------------


def probe_args(path: str) -> list[str]:
    """ffprobe arguments (without the binary): streams and format as JSON."""
    return ["-v", "error", "-show_format", "-show_streams", "-of", "json", path]


def decode_args(path: str) -> list[str]:
    """A full decode; anything printed at error level is a real fault."""
    return ["-hide_banner", "-nostats", "-v", "error", "-i", path, "-f", "null", "-"]


def analysis_args(path: str, has_audio: bool) -> list[str]:
    """One pass: black and freeze spans on the picture; silence and loudness on the sound."""
    args = ["-hide_banner", "-nostats", "-i", path,
            "-vf", f"blackdetect=d={BLACK_MIN_SEC}:pix_th=0.10,freezedetect=n={FREEZE_NOISE}:d={FREEZE_MIN_SEC}"]
    if has_audio:
        args += ["-af", f"silencedetect=noise={SILENCE_DB}dB:d={SILENCE_MIN_SEC},ebur128=peak=true"]
    else:
        args += ["-an"]
    return args + ["-f", "null", "-"]


def contact_sheet_args(path: str, output: str, duration: float, every_sec: float = 1.0, columns: int = 6) -> list[str]:
    """One PNG of frames every ``every_sec`` seconds, ``columns`` per row (for the PD's review forms)."""
    frames = max(1, int(duration // every_sec) + 1)
    rows = max(1, -(-frames // columns))
    return ["-hide_banner", "-nostats", "-y", "-i", path,
            "-vf", f"fps=1/{every_sec},scale=320:-2,tile={columns}x{rows}", "-frames:v", "1", output]


_SIMILARITY = "scale=160:90:force_original_aspect_ratio=increase,crop=160:90,gblur=sigma=1,format=gray,setsar=1"


def boundary_ssim_args(video_a: str, video_b: str) -> list[str]:
    """SSIM between the last frame of ``video_a`` and the first frame of ``video_b`` (a chained shot)."""
    graph = (f"[0:v]trim=end_frame=1,{_SIMILARITY}[a];[1:v]trim=end_frame=1,{_SIMILARITY}[b];[a][b]ssim")
    return ["-hide_banner", "-nostats", "-sseof", "-0.1", "-i", video_a, "-i", video_b,
            "-filter_complex", graph, "-an", "-f", "null", "-"]


def thumb_args(path: str, at_sec: float) -> list[str]:
    """An 8x8 grey frame at ``at_sec`` as raw bytes on stdout (for an average hash per segment)."""
    return ["-hide_banner", "-nostats", "-v", "error", "-ss", f"{max(at_sec, 0):.3f}", "-i", path,
            "-frames:v", "1", "-vf", "scale=8:8,format=gray", "-f", "rawvideo", "-"]


# --- Parsing ------------------------------------------------------------------------------------------


def stream_durations(data: dict[str, Any]) -> dict[str, float | None]:
    """The video and audio stream lengths (seconds), from ffprobe JSON."""
    out: dict[str, float | None] = {"video": None, "audio": None}
    for stream in data.get("streams") or []:
        kind = stream.get("codec_type")
        if kind in out and out[kind] is None:
            try:
                out[kind] = float(stream.get("duration"))
            except (TypeError, ValueError):
                out[kind] = None
    return out


def audio_stream(data: dict[str, Any]) -> dict[str, Any] | None:
    return next((s for s in data.get("streams") or [] if s.get("codec_type") == "audio"), None)


def parse_spans(log: str, start: re.Pattern[str], end: re.Pattern[str], duration: float | None) -> list[list[float]]:
    """Pair start and end markers; a span still open at the end of the file ends at ``duration``."""
    events = sorted([(m.start(), "s", float(m.group(1))) for m in start.finditer(log or "")]
                    + [(m.start(), "e", float(m.group(1))) for m in end.finditer(log or "")])
    spans: list[list[float]] = []
    open_at: float | None = None
    for _pos, kind, value in events:
        if kind == "s":
            open_at = max(value, 0.0)
        elif open_at is not None:
            spans.append([round(open_at, 3), round(value, 3)])
            open_at = None
    if open_at is not None and duration is not None:
        spans.append([round(open_at, 3), round(duration, 3)])
    return spans


def parse_freeze(log: str, duration: float | None) -> list[list[float]]:
    return parse_spans(log, _FREEZE_START, _FREEZE_END, duration)


def parse_silence(log: str, duration: float | None) -> list[list[float]]:
    return parse_spans(log, _SILENCE_START, _SILENCE_END, duration)


def parse_black(log: str) -> list[list[float]]:
    return [[round(i.start, 3), round(i.end, 3)] for i in vtqc.parse_blackdetect(log)]


def _db(text: str) -> float | None:
    return None if text == "-inf" else float(text)


def parse_loudness(log: str) -> dict[str, float | None]:
    """Integrated loudness and true peak from ebur128's summary (the last one printed)."""
    lufs = _LUFS.findall(log or "")
    peak = _PEAK.findall(log or "")
    return {"lufs": _db(lufs[-1]) if lufs else None, "truePeak": _db(peak[-1]) if peak else None}


def top_level_atoms(handle: IO[bytes], limit: int = 64) -> list[str]:
    """The MP4/MOV top-level box types in file order (``moov`` before ``mdat`` means faststart)."""
    out: list[str] = []
    handle.seek(0, 2)
    size_total = handle.tell()
    offset = 0
    while offset + 8 <= size_total and len(out) < limit:
        handle.seek(offset)
        header = handle.read(8)
        size, kind = struct.unpack(">I4s", header)
        if size == 1:
            size = struct.unpack(">Q", handle.read(8))[0]
        elif size == 0:
            size = size_total - offset
        out.append(kind.decode("latin-1"))
        if size < 8:
            break
        offset += size
    return out


def average_hash(raw: bytes) -> int | None:
    """64-bit average hash of an 8x8 grey frame."""
    if len(raw) < 64:
        return None
    pixels = raw[:64]
    mean = sum(pixels) / 64
    return sum(1 << i for i, p in enumerate(pixels) if p >= mean)


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def boundaries(durations: list[float]) -> list[float]:
    """Where each segment after the first starts, from the planned segment lengths."""
    out, t = [], 0.0
    for d in durations[:-1]:
        t += d
        out.append(round(t, 3))
    return out


def midpoints(durations: list[float]) -> list[float]:
    out, t = [], 0.0
    for d in durations:
        out.append(round(t + d / 2, 3))
        t += d
    return out


def duplicate_segments(hashes: list[int | None], max_distance: int = 4) -> list[list[int]]:
    """Pairs of segment indices whose middle frames are near-identical."""
    out = []
    for i, a in enumerate(hashes):
        for j in range(i + 1, len(hashes)):
            b = hashes[j]
            if a is not None and b is not None and hamming(a, b) <= max_distance:
                out.append([i, j])
    return out


# --- Judgement ----------------------------------------------------------------------------------------


def _finding(code: str, message: str, level: str = ERROR, **extra: Any) -> dict[str, Any]:
    return {"code": code, "level": level, "message": message, **extra}


def _near(span: list[float], marks: list[float]) -> bool:
    return any(span[0] - PLANNED_SLACK_SEC - 0.3 <= m <= span[1] + PLANNED_SLACK_SEC for m in marks)


def _inside(span: list[float], windows: list[list[float]]) -> bool:
    return any(w[0] - PLANNED_SLACK_SEC <= span[0] and span[1] <= w[1] + PLANNED_SLACK_SEC for w in windows)


def evaluate(
    probe_json: dict[str, Any] | None,
    *,
    decode_log: str | None = None,
    analysis_log: str | None = None,
    atoms: list[str] | None = None,
    spec: dict[str, Any] | None = None,
    planned: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The report for one file. ``spec``: width, height, fps, video_codec, pix_fmt, audio_codec,
    sample_rate, require_audio. ``planned``: dips (seconds), pauses ([start, end]), freezes ([start,
    end]), target_sec, duration_tolerance, lufs, lufs_tolerance, true_peak_max."""
    spec = spec or {}
    planned = planned or {}
    findings: list[dict[str, Any]] = []
    checks: list[str] = []
    measured: dict[str, Any] = {}

    if probe_json is None:
        return {"findings": [_finding("EXPORT_UNREADABLE", "ffprobe could not read the file")],
                "measured": measured, "checksRun": checks}
    checks.append("probe")
    probe = vtqc.parse_ffprobe(probe_json)
    lengths = stream_durations(probe_json)
    audio = audio_stream(probe_json)
    measured.update(duration=probe.duration_seconds, width=probe.width, height=probe.height, fps=probe.fps,
                    videoCodec=probe.codec, pixFmt=probe.pix_fmt, videoSec=lengths["video"], audioSec=lengths["audio"],
                    audioCodec=(audio or {}).get("codec_name"),
                    sampleRate=int(audio["sample_rate"]) if audio and audio.get("sample_rate") else None)
    if not probe.has_video_stream:
        findings.append(_finding("EXPORT_NO_VIDEO", "no video stream"))
    if not probe.has_audio_stream and spec.get("require_audio", True):
        findings.append(_finding("EXPORT_NO_AUDIO", "no audio stream"))

    wanted = {"width": spec.get("width"), "height": spec.get("height"), "videoCodec": spec.get("video_codec"),
              "pixFmt": spec.get("pix_fmt"), "audioCodec": spec.get("audio_codec"), "sampleRate": spec.get("sample_rate")}
    for field, want in wanted.items():
        if want is not None and measured.get(field) != want:
            findings.append(_finding("EXPORT_SPEC_MISMATCH", f"{field} is {measured.get(field)}, expected {want}",
                                     field=field))
    if spec.get("fps") and (probe.fps is None or abs(probe.fps - spec["fps"]) > FPS_TOLERANCE):
        findings.append(_finding("EXPORT_SPEC_MISMATCH", f"fps is {probe.fps}, expected {spec['fps']}", field="fps"))
    if lengths["video"] is not None and lengths["audio"] is not None:
        gap = abs(lengths["video"] - lengths["audio"])
        measured["avLengthGap"] = round(gap, 3)
        if gap > AV_LENGTH_TOLERANCE_SEC:
            findings.append(_finding("EXPORT_AV_LENGTH", f"audio and video lengths differ by {gap:.2f} s"))

    target = planned.get("target_sec")
    if target and probe.duration_seconds is not None:
        tolerance = planned.get("duration_tolerance", DEFAULT_DURATION_TOLERANCE)
        off = abs(probe.duration_seconds - target) / target
        if off > tolerance:
            findings.append(_finding("EXPORT_DURATION", f"{probe.duration_seconds:.1f} s for a {target:.0f} s target",
                                     level=WARNING))

    if decode_log is not None:
        checks.append("decode")
        errors = vtqc.parse_decode_errors(decode_log)
        measured["decodeErrors"] = errors
        if errors:
            findings.append(_finding("EXPORT_DECODE_ERRORS", f"{len(errors)} decode error line(s): {errors[0]}"))

    if analysis_log is not None:
        checks.append("analysis")
        dips = [float(d) for d in planned.get("dips") or []]
        black = parse_black(analysis_log)
        freeze = parse_freeze(analysis_log, probe.duration_seconds)
        measured.update(black=black, freeze=freeze)
        for span in black:
            if not _near(span, dips):
                findings.append(_finding("EXPORT_BLACK", f"black from {span[0]:.2f} to {span[1]:.2f} s", span=span))
        planned_freezes = planned.get("freezes") or []
        for span in freeze:
            # a fade through black also freezes: a freeze inside a planned dip is not reported
            if not _inside(span, planned_freezes) and not _near(span, dips) and not any(
                    b[0] - PLANNED_SLACK_SEC <= span[0] and span[1] <= b[1] + PLANNED_SLACK_SEC for b in black):
                findings.append(_finding("EXPORT_FREEZE", f"frozen from {span[0]:.2f} to {span[1]:.2f} s", span=span))
        if probe.has_audio_stream:
            silence = parse_silence(analysis_log, probe.duration_seconds)
            loud = parse_loudness(analysis_log)
            measured.update(silence=silence, **loud)
            for span in silence:
                if not _inside(span, planned.get("pauses") or []):
                    findings.append(_finding("EXPORT_SILENCE", f"silent from {span[0]:.2f} to {span[1]:.2f} s",
                                             level=WARNING, span=span))
            lufs_target = planned.get("lufs", DEFAULT_LUFS)
            tolerance = planned.get("lufs_tolerance", DEFAULT_LUFS_TOLERANCE)
            if loud["lufs"] is not None and abs(loud["lufs"] - lufs_target) > tolerance:
                findings.append(_finding("EXPORT_LOUDNESS", f"{loud['lufs']:.1f} LUFS, target {lufs_target:.0f} "
                                         f"+-{tolerance:g}", level=WARNING))
            peak_max = planned.get("true_peak_max", DEFAULT_TRUE_PEAK_MAX)
            if loud["truePeak"] is not None and loud["truePeak"] > peak_max:
                findings.append(_finding("EXPORT_TRUE_PEAK", f"true peak {loud['truePeak']:.1f} dBTP, max {peak_max:g}",
                                         level=ERROR if loud["truePeak"] >= 0 else WARNING))

    if atoms is not None:
        checks.append("atoms")
        measured["atoms"] = atoms
        if "moov" in atoms and "mdat" in atoms and atoms.index("moov") > atoms.index("mdat"):
            findings.append(_finding("EXPORT_NOT_FASTSTART", "moov after mdat: playback waits for the whole file",
                                     level=WARNING))

    return {"findings": findings, "measured": measured, "checksRun": checks,
            "verdict": "fail" if any(f["level"] == ERROR for f in findings) else "pass"}
