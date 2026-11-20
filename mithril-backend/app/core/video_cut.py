"""Pure ffmpeg argument builder for the RC3 final cut (#1017 D15).

One filter graph over every clip: scale/pad to the export canvas, trim, playback rate, fades,
volume, a silent track for clips without audio, and one ``drawtext`` per caption cue with an
``enable`` window. No I/O, no ffmpeg call: the handler downloads, probes, writes ``text_files``,
runs the arguments and uploads.

The clamps mirror ``src/utils/video/exportSpec.ts`` and ``useTimelinePlayback.ts`` (the editor the
PD edited in), and the cue mapping mirrors ``mapCaptionCues`` in
``src/components/Mithril/VideoTimeline/captionCues.ts``. The filter chain follows
``concatClips.ts`` (A's export) so a cut looks like an A export.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

# --- Limits -------------------------------------------------------------------------------

MIN_CLIP_SEC = 0.5
MIN_PLAYBACK_RATE = 0.5
MAX_PLAYBACK_RATE = 2.0
MIN_CLIP_VOLUME = 0.0
MAX_CLIP_VOLUME = 2.0
MAX_CUE_CHARS = 500
MAX_CUES_PER_CLIP = 50
# Sized from the sandbox audit (plan step 1: max 17 clips / 45 s). One graph over this many
# inputs is safe on the shared worker; a bigger request is refused instead of starving it.
MAX_CLIPS = 20
MAX_TOTAL_SEC = 180.0

FORMATS = ("mp4", "mov")
ASPECTS = ("16:9", "9:16", "1:1")
RESOLUTIONS = (720, 1080)
DEFAULT_FORMAT = "mp4"
DEFAULT_ASPECT = "16:9"
DEFAULT_RESOLUTION = 720

_CONTENT_TYPES = {"mp4": "video/mp4", "mov": "video/quicktime"}


class CutLimitError(ValueError):
    """The request is outside what one cut may contain (becomes ``invalid_request``)."""


# --- Options ------------------------------------------------------------------------------


@dataclass(frozen=True)
class ExportOptions:
    format: str = DEFAULT_FORMAT
    aspect: str = DEFAULT_ASPECT
    resolution: int = DEFAULT_RESOLUTION

    @property
    def extension(self) -> str:
        return self.format

    @property
    def content_type(self) -> str:
        return _CONTENT_TYPES[self.format]


def normalize_options(raw: object) -> ExportOptions:
    """Untrusted input in, a valid option set out; each bad field falls back to its default."""
    data = raw if isinstance(raw, dict) else {}
    fmt = data.get("format")
    aspect = data.get("aspect")
    try:
        resolution = int(data.get("resolution"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        resolution = DEFAULT_RESOLUTION
    return ExportOptions(
        format=fmt if fmt in FORMATS else DEFAULT_FORMAT,
        aspect=aspect if aspect in ASPECTS else DEFAULT_ASPECT,
        resolution=resolution if resolution in RESOLUTIONS else DEFAULT_RESOLUTION,
    )


def canvas_size(aspect: str, resolution: int) -> tuple[int, int]:
    """``(width, height)``; ``resolution`` is the short side."""
    long_side = round(resolution * 16 / 9)
    if aspect == "9:16":
        return resolution, long_side
    if aspect == "1:1":
        return resolution, resolution
    return long_side, resolution


# --- Clamps -------------------------------------------------------------------------------


def _finite(value: float | None, default: float) -> float:
    return default if value is None or not math.isfinite(value) else float(value)


def clamp_rate(rate: float | None) -> float:
    return max(MIN_PLAYBACK_RATE, min(MAX_PLAYBACK_RATE, _finite(rate, 1.0)))


def clamp_volume(volume: float | None) -> float:
    return max(MIN_CLIP_VOLUME, min(MAX_CLIP_VOLUME, _finite(volume, 1.0)))


def clamp_fade(fade: float | None, clip_duration: float) -> float:
    """Each fade is at most half the clip, so fade-in and fade-out never overlap."""
    value = _finite(fade, 0.0)
    if value <= 0 or clip_duration <= 0:
        return 0.0
    return min(value, clip_duration / 2)


def clamp_trim(
    trim_in: float | None, trim_out: float | None, source_duration: float
) -> tuple[float, float]:
    """Trim inside the probed source, at least ``MIN_CLIP_SEC`` long (a shorter source keeps all)."""
    source = max(0.0, source_duration)
    if source <= MIN_CLIP_SEC:
        return 0.0, source
    start = max(0.0, min(_finite(trim_in, 0.0), source - MIN_CLIP_SEC))
    end = max(start + MIN_CLIP_SEC, min(_finite(trim_out, source), source))
    return start, end


# --- Captions -----------------------------------------------------------------------------


@dataclass(frozen=True)
class CaptionCue:
    """One caption line in the clip's source seconds (before trim and rate)."""

    start_sec: float
    end_sec: float
    text: str


@dataclass(frozen=True)
class CueWindow:
    """A cue placed on the clip's output: seconds from the clip's start after trim and rate."""

    start_sec: float
    end_sec: float
    text: str


def sanitize_cues(cues: list[CaptionCue]) -> list[CaptionCue]:
    """Cap the cue count and text length (D14); blank cues are dropped."""
    kept = [
        CaptionCue(c.start_sec, c.end_sec, c.text.strip()[:MAX_CUE_CHARS])
        for c in cues
        if c.text.strip()
    ]
    return kept[:MAX_CUES_PER_CLIP]


def map_cue_windows(
    cues: list[CaptionCue], trim_in: float, trim_out: float, rate: float
) -> list[CueWindow]:
    """Cues through trim and rate. Fully outside the trim: dropped; cut by it: clipped."""
    windows: list[CueWindow] = []
    for cue in cues:
        start = max(cue.start_sec, trim_in)
        end = min(cue.end_sec, trim_out)
        if not end > start or not cue.text.strip():
            continue
        windows.append(CueWindow((start - trim_in) / rate, (end - trim_in) / rate, cue.text))
    return windows


def wrap_caption_text(text: str, max_chars: int = 28) -> str:
    """drawtext has no auto-wrap: greedy wrap on spaces by character count (as ``concatClips.ts``)."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}" if current else word
        if len(candidate) > max_chars and current:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return "\n".join(lines)


def _max_chars_per_line(aspect: str) -> int:
    # Portrait canvases are narrower, so wrap earlier to keep the caption inside the frame.
    return 16 if aspect == "9:16" else 22 if aspect == "1:1" else 28


# --- Filters ------------------------------------------------------------------------------


def _num(value: float) -> str:
    return f"{value:.3f}"


def video_fade_filter(fade_in: float | None, fade_out: float | None, duration: float) -> str:
    in_d = clamp_fade(fade_in, duration)
    out_d = clamp_fade(fade_out, duration)
    out = ""
    if in_d > 0:
        out += f",fade=t=in:st=0:d={_num(in_d)}"
    if out_d > 0:
        out += f",fade=t=out:st={_num(max(0.0, duration - out_d))}:d={_num(out_d)}"
    return out


def audio_level_filter(
    volume: float | None, fade_in: float | None, fade_out: float | None, duration: float
) -> str:
    vol = clamp_volume(volume)
    out = f",volume={_num(vol)}" if vol != 1 else ""
    in_d = clamp_fade(fade_in, duration)
    out_d = clamp_fade(fade_out, duration)
    if in_d > 0:
        out += f",afade=t=in:st=0:d={_num(in_d)}"
    if out_d > 0:
        out += f",afade=t=out:st={_num(max(0.0, duration - out_d))}:d={_num(out_d)}"
    return out


# --- The builder --------------------------------------------------------------------------


@dataclass(frozen=True)
class CutClip:
    """One clip as the handler hands it over: a local file, its probe, and the PD's edits."""

    path: str
    source_duration: float
    has_audio: bool
    trim_in: float | None = None
    trim_out: float | None = None
    playback_rate: float | None = None
    volume: float | None = None
    fade_in: float | None = None
    fade_out: float | None = None
    # One caption for the whole clip (a draw with no line timing), or timed cues, not both:
    # cues win when present.
    caption: str | None = None
    cues: list[CaptionCue] = field(default_factory=list)


# --- Music bed (#1044) --------------------------------------------------------------------

BED_GAIN = 0.5
DUCK_GAIN = 0.25
DUCK_RAMP_SEC = 0.3
MUTE_RAMP_SEC = 0.5
FADE_IN_SEC = 1.5
FADE_OUT_SEC = 2.0
TARGET_LUFS = -14.0
TARGET_TP = -2.0
TARGET_LRA = 11.0


@dataclass(frozen=True)
class LoudnormMeasure:
    """Pass-1 ``loudnorm`` readings, fed back to pass 2 (D12)."""

    input_i: float
    input_tp: float
    input_lra: float
    input_thresh: float
    target_offset: float


@dataclass(frozen=True)
class MusicBed:
    """A downloaded track laid under the cut. ``muted`` has one flag per clip, timeline order."""

    path: str
    duration_sec: float
    muted: list[bool] = field(default_factory=list)
    measured: LoudnormMeasure | None = None


def parse_loudnorm_json(stderr: str) -> LoudnormMeasure:
    """Read the JSON block ``loudnorm=print_format=json`` prints at the end of ffmpeg's stderr."""
    import json

    start = stderr.rfind("{")
    end = stderr.rfind("}")
    if start < 0 or end < start:
        raise ValueError("No loudnorm JSON in ffmpeg output.")
    data = json.loads(stderr[start : end + 1])
    values = {
        key: float(data[key])
        for key in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
    }
    if not all(math.isfinite(v) for v in values.values()):
        raise ValueError("loudnorm measured a silent or invalid mix.")
    return LoudnormMeasure(**values)


def _merge_windows(windows: list[tuple[float, float]]) -> list[tuple[float, float]]:
    merged: list[tuple[float, float]] = []
    for start, end in sorted(windows):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _trapezoid(start: float, end: float, ramp: float) -> str:
    """1 inside ``[start, end]``, linear ramps of ``ramp`` s just outside it, 0 elsewhere."""
    return (
        f"clip(min((t-{_num(start - ramp)})/{_num(ramp)},({_num(end + ramp)}-t)/{_num(ramp)}),0,1)"
    )


def _max_tree(parts: list[str]) -> str:
    """Balanced ``max`` so a long cue list keeps the expression shallow."""
    if len(parts) == 1:
        return parts[0]
    mid = len(parts) // 2
    return f"max({_max_tree(parts[:mid])},{_max_tree(parts[mid:])})"


def music_envelope(
    durations: list[float],
    speech: list[list[tuple[float, float]]],
    muted: list[bool],
    track_sec: float,
) -> str:
    """The bed's gain over output time as one ffmpeg expression in ``t`` (D11).

    ``speech[i]`` are clip ``i``'s spoken windows in seconds from that clip's start.
    """
    total = sum(durations)
    end = min(total, max(track_sec, 0.0))
    gain = f"{BED_GAIN}*clip(t/{FADE_IN_SEC},0,1)*clip(({_num(end)}-t)/{FADE_OUT_SEC},0,1)"

    duck: list[tuple[float, float]] = []
    mute: list[tuple[float, float]] = []
    offset = 0.0
    for i, length in enumerate(durations):
        for a, b in speech[i] if i < len(speech) else []:
            duck.append((offset + max(a, 0.0), offset + min(b, length)))
        if i < len(muted) and muted[i]:
            mute.append((offset, offset + length))
        offset += length

    if duck:
        parts = [_trapezoid(a, b, DUCK_RAMP_SEC) for a, b in _merge_windows(duck) if b > a]
        if parts:
            gain += f"*(1-{1 - DUCK_GAIN}*{_max_tree(parts)})"
    if mute:
        parts = [_trapezoid(a, b, MUTE_RAMP_SEC) for a, b in _merge_windows(mute)]
        gain += f"*(1-{_max_tree(parts)})"
    return gain


def _clip_speech(clip: CutClip, trim_in: float, trimmed: float, rate: float, duration: float):
    """Spoken windows of one clip on its output (D11); a lone caption counts for the whole clip."""
    if clip.cues:
        windows = map_cue_windows(sanitize_cues(clip.cues), trim_in, trim_in + trimmed, rate)
        return [(w.start_sec, w.end_sec) for w in windows]
    if clip.caption and clip.caption.strip():
        return [(0.0, duration)]
    return []


def _loudnorm_filter(measured: LoudnormMeasure | None, *, print_json: bool = False) -> str:
    base = f"loudnorm=I={TARGET_LUFS}:TP={TARGET_TP}:LRA={TARGET_LRA}"
    if print_json:
        return f"{base}:print_format=json"
    if measured is None:
        return base
    return (
        f"{base}:measured_I={measured.input_i}:measured_TP={measured.input_tp}"
        f":measured_LRA={measured.input_lra}:measured_thresh={measured.input_thresh}"
        f":offset={measured.target_offset}:linear=true"
    )


@dataclass(frozen=True)
class CutPlan:
    """ffmpeg arguments (without the binary) and the text files they read."""

    args: list[str]
    text_files: dict[str, str]
    clip_durations: list[float]
    total_sec: float


def effective_duration(clip: CutClip) -> float:
    start, end = clamp_trim(clip.trim_in, clip.trim_out, clip.source_duration)
    return (end - start) / clamp_rate(clip.playback_rate)


def check_limits(clips: list[CutClip]) -> None:
    """Refuse a cut one worker graph should not carry (plan step 1 sizing)."""
    if not clips:
        raise CutLimitError("No clips to cut.")
    if len(clips) > MAX_CLIPS:
        raise CutLimitError(f"A cut holds at most {MAX_CLIPS} clips, got {len(clips)}.")
    total = sum(effective_duration(c) for c in clips)
    if total > MAX_TOTAL_SEC:
        raise CutLimitError(f"A cut runs at most {MAX_TOTAL_SEC:.0f} s, got {total:.0f} s.")


def _drawtext(
    font_path: str,
    text_file: str,
    height: int,
    enable: tuple[float, float] | None,
) -> str:
    size = round(42 * height / 720)
    border = round(14 * height / 720)
    margin = round(60 * height / 720)
    gate = f":enable='between(t,{_num(enable[0])},{_num(enable[1])})'" if enable else ""
    # expansion=none: dialogue may contain % or \ and must be drawn as written.
    return (
        f",drawtext=fontfile={font_path}:textfile={text_file}:expansion=none"
        f":fontsize={size}:fontcolor=white:line_spacing=6:box=1:boxcolor=black@0.55"
        f":boxborderw={border}:x=(w-text_w)/2:y=h-th-{margin}{gate}"
    )


def build_cut_plan(
    clips: list[CutClip],
    output_path: str,
    options: ExportOptions,
    *,
    font_path: str,
    captions_enabled: bool = True,
    work_dir: str = ".",
    music: MusicBed | None = None,
    measure_only: bool = False,
) -> CutPlan:
    """The ffmpeg arguments for one cut. ``clips`` order is the timeline order.

    ``music=None`` yields exactly the pre-#1044 arguments (D14). With music, ``measure_only``
    builds the audio-only pass 1 (mix, ``loudnorm`` JSON, null output) whose readings go into
    ``MusicBed.measured`` for the real render (D12).
    """
    if measure_only and music is None:
        raise ValueError("measure_only needs a music bed.")
    if music is not None and music.muted and len(music.muted) != len(clips):
        raise CutLimitError("music.muted must have one flag per clip.")
    check_limits(clips)
    width, height = canvas_size(options.aspect, options.resolution)
    max_chars = _max_chars_per_line(options.aspect)

    args: list[str] = ["-y"]
    text_files: dict[str, str] = {}
    durations: list[float] = []
    spans: list[tuple[float, float, float]] = []  # trim_in, trimmed length, rate

    for clip in clips:
        trim_in, trim_out = clamp_trim(clip.trim_in, clip.trim_out, clip.source_duration)
        rate = clamp_rate(clip.playback_rate)
        trimmed = trim_out - trim_in
        spans.append((trim_in, trimmed, rate))
        durations.append(trimmed / rate)
        # -ss before -i resets the clip's timestamps to 0, so drawtext `t` is clip-local.
        args += ["-ss", _num(trim_in), "-t", _num(trimmed), "-i", clip.path]

    # Silent stand-ins sit after every real input, so clip inputs keep indices 0..n-1.
    silent_index: dict[int, int] = {}
    next_index = len(clips)
    for i, clip in enumerate(clips):
        if clip.has_audio:
            continue
        # Cut to the trimmed (pre-rate) length: atempo below brings it to the clip's length.
        args += [
            "-f", "lavfi", "-t", _num(max(spans[i][1], 0.04)),
            "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
        ]
        silent_index[i] = next_index
        next_index += 1

    bed_index = next_index
    speech: list[list[tuple[float, float]]] = []
    if music is not None:
        args += ["-t", _num(sum(durations)), "-i", music.path]
        speech = [
            _clip_speech(clip, *spans[i], durations[i]) for i, clip in enumerate(clips)
        ]

    chains: list[str] = []
    for i, clip in enumerate(clips):
        trim_in, trimmed, rate = spans[i]
        duration = durations[i]
        rate_video = f",setpts={1 / rate:.6f}*PTS" if rate != 1 else ""

        caption_filters = ""
        if captions_enabled and not measure_only:
            if clip.cues:
                cues = sanitize_cues(clip.cues)
                for j, window in enumerate(map_cue_windows(cues, trim_in, trim_in + trimmed, rate)):
                    path = f"{work_dir}/cap_{i}_{j}.txt"
                    text_files[path] = wrap_caption_text(window.text, max_chars)
                    caption_filters += _drawtext(
                        font_path, path, height, (window.start_sec, window.end_sec)
                    )
            elif clip.caption and clip.caption.strip():
                path = f"{work_dir}/cap_{i}.txt"
                text_files[path] = wrap_caption_text(clip.caption.strip()[:MAX_CUE_CHARS], max_chars)
                caption_filters += _drawtext(font_path, path, height, None)

        if not measure_only:
            chains.append(
                f"[{i}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p,settb=AVTB"
                f"{rate_video}{video_fade_filter(clip.fade_in, clip.fade_out, duration)}"
                f"{caption_filters}[v{i}]"
            )
        audio_in = f"[{i}:a]" if clip.has_audio else f"[{silent_index[i]}:a]"
        rate_audio = f",atempo={rate:.6f}" if rate != 1 else ""
        # apad + atrim pin the audio to the clip's own length, so a short or long audio track
        # cannot shift the clips after it (R7: the cut's length is the sum of the clips').
        chains.append(
            f"{audio_in}aresample=async=1,"
            f"aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,asettb=AVTB"
            f"{rate_audio},apad,atrim=duration={_num(duration)},asetpts=PTS-STARTPTS"
            f"{audio_level_filter(clip.volume, clip.fade_in, clip.fade_out, duration)}[a{i}]"
        )

    if music is None:
        joined = "".join(f"[v{i}][a{i}]" for i in range(len(clips)))
        graph = f"{';'.join(chains)};{joined}concat=n={len(clips)}:v=1:a=1[outv][outa]"
    else:
        total = sum(durations)
        envelope = music_envelope(durations, speech, list(music.muted), music.duration_sec)
        bed = (
            f"[{bed_index}:a]aresample=async=1,"
            f"aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=duration={_num(total)},asetpts=PTS-STARTPTS,volume='{envelope}':eval=frame[bed]"
        )
        norm = _loudnorm_filter(music.measured, print_json=measure_only)
        mix = f"[mix][bed]amix=inputs=2:duration=first:normalize=0,{norm}[outa]"
        if measure_only:
            joined = "".join(f"[a{i}]" for i in range(len(clips)))
            concat = f"{joined}concat=n={len(clips)}:v=0:a=1[mix]"
        else:
            joined = "".join(f"[v{i}][a{i}]" for i in range(len(clips)))
            concat = f"{joined}concat=n={len(clips)}:v=1:a=1[outv][mix]"
        graph = ";".join([*chains, concat, bed, mix])
    if measure_only:
        args += [
            "-filter_complex", graph,
            "-map", "[outa]", "-vn", "-f", "null", "-",
        ]
        return CutPlan(args=args, text_files={}, clip_durations=durations, total_sec=sum(durations))
    args += [
        "-filter_complex", graph,
        "-map", "[outv]", "-map", "[outa]",
        "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
        "-movflags", "+faststart",
        "-f", options.format,
        output_path,
    ]
    return CutPlan(args=args, text_files=text_files, clip_durations=durations, total_sec=sum(durations))
