"""Pure ffmpeg argument builder for the RC3 final cut (#1017 D15).

One filter graph over every clip: scale/pad to the export canvas, trim, playback rate, fades,
volume, a silent track for clips without audio, and one ``drawtext`` per caption cue with an
``enable`` window. A cut longer than one graph may carry renders in groups of graphs and joins
their outputs without re-encoding (``build_cut_render``). No I/O, no ffmpeg call: the handler
downloads, probes, writes ``text_files``, runs the arguments and uploads.

The clamps mirror ``src/utils/video/exportSpec.ts`` and ``useTimelinePlayback.ts`` (the editor the
PD edited in), and the cue mapping mirrors ``mapCaptionCues`` in
``src/components/Mithril/VideoTimeline/captionCues.ts``. The filter chain follows
``concatClips.ts`` (A's export) so a cut looks like an A export.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace

# --- Limits -------------------------------------------------------------------------------

MIN_CLIP_SEC = 0.5
MIN_PLAYBACK_RATE = 0.5
MAX_PLAYBACK_RATE = 2.0
MIN_CLIP_VOLUME = 0.0
MAX_CLIP_VOLUME = 2.0
MAX_CUE_CHARS = 500
MAX_CUES_PER_CLIP = 50
# One graph decodes all its inputs at once. Sized from the sandbox audit (plan step 1: max 17 clips
# / 45 s): a graph over this many inputs is safe on the shared worker.
MAX_GRAPH_CLIPS = 20
# A cut over MAX_GRAPH_CLIPS renders in graphs of at most that many clips and joins them by stream
# copy, so the worker never holds more inputs than before. One framing per shot plans 24-28 clips
# for a 60 s episode (2026-11-13 batch 1 run), which the old limit of 20 refused.
MAX_CLIPS = 60
MAX_TOTAL_SEC = 600.0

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
    # Audit P2.4 (DUR-12): the output frame rate. 30 forced over 24 fps clips made them judder.
    fps: int = 30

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


_WIDE = re.compile(r"[\u1100-\u11ff\u3000-\u9fff\uac00-\ud7a3\uff00-\uffef]")


def _line_chars(text: str, max_chars: int) -> int:
    """How many characters of this caption go on one line: a Latin letter is about half as wide as a Hangul one, so a wide
    picture takes the usual 42 of them. A square or tall picture has no room to spare for either."""
    return max_chars if _WIDE.search(text) or max_chars < 28 else 42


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


BACKGROUND_FADE_SEC = 0.15


def background_filter(gain: float, speech: list[tuple[float, float]]) -> str:
    """The clip at ``gain`` outside ``speech`` and at its own level inside, ramping over ``BACKGROUND_FADE_SEC``."""
    if gain == 1:
        return ""
    if not speech:
        return f",volume={_num(gain)}"
    fade = BACKGROUND_FADE_SEC
    said = ""
    for start, end in speech:
        term = f"clip(min((t-{_num(start - fade)})/{fade},({_num(end + fade)}-t)/{fade}),0,1)"
        said = f"max({said},{term})" if said else term
    return f",volume='{_num(gain)}+{_num(1 - gain)}*{said}':eval=frame"


def level_steps_filter(clip: CutClip, trim_in: float, rate: float) -> str:
    """The gains of ``clip.level_steps`` over the clip as rendered; nothing without them."""
    if not clip.level_steps:
        return ""
    from app.core import rc4_final_mix as mix

    steps = [(max((at - trim_in) / rate, 0.0), gain) for at, gain in clip.level_steps]
    first = max((i for i, (at, _) in enumerate(steps) if at <= 0), default=0)
    return f",volume='{mix.step_expression(steps[first:], mix.LINE_RAMP)}':eval=frame"


def edge_fade_filter(clip: CutClip, duration: float) -> str:
    """The sound fades of a hard cut; none where the clip already fades at that end."""
    out = ""
    in_d, out_d = clamp_fade(clip.edge_fade_in, duration), clamp_fade(clip.edge_fade_out, duration)
    if in_d > 0 and not clamp_fade(clip.fade_in, duration):
        out += f",afade=t=in:st=0:d={_num(in_d)}"
    if out_d > 0 and not clamp_fade(clip.fade_out, duration):
        out += f",afade=t=out:st={_num(max(0.0, duration - out_d))}:d={_num(out_d)}"
    return out


def pan_filter(pan: float | None) -> str:
    """Audio V7: a stereo balance for a stereo stream; nothing at the centre."""
    value = max(-1.0, min(1.0, float(pan or 0.0)))
    return f",stereotools=balance_out={_num(value)}" if abs(value) > 1e-6 else ""


def space_filter(reverb: str | None, pan: float | None) -> str:
    """Audio V7: the clip's room (an ``aecho`` preset) and its stereo position."""
    from app.core.rc3_vocal_plan import REVERB

    preset = REVERB.get(reverb or "")
    return (f",{preset}" if preset else "") + pan_filter(pan)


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
    # Audio V7: the room of the clip's dialogue (``rc3_vocal_plan.REVERB`` key) and its pan.
    reverb: str | None = None
    pan: float = 0.0
    # Steps 6-7 audit (``rc4_cut_joins``): a short sound fade at a hard cut, the picture untouched; and the clip's own
    # background at ``background_gain`` outside ``speech`` (seconds on the clip's output).
    edge_fade_in: float = 0.0
    edge_fade_out: float = 0.0
    background_gain: float = 1.0
    speech: list[tuple[float, float]] = field(default_factory=list)
    # What each stretch of its sound is turned up or down by (rc4_final_mix): (from second of the file, dB).
    level_steps: list[tuple[float, float]] = field(default_factory=list)


# --- Music bed (#1044) --------------------------------------------------------------------

BED_GAIN = 0.5
DUCK_GAIN = 0.25
# Owner review 2026-12-21 (rc4_music_per_clip_enabled): under a line the music was a quarter (-12 dB) and was hardly heard in
# a scene of dialogue; it steps back to half (-6 dB).
CLIP_DUCK_GAIN = 0.5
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
    # Stretches of the cut, in its seconds, where the story says the music stops (rc4_story_music); with two more numbers,
    # how long it takes to go and to come back (rc4_music_sections).
    silent: list[tuple[float, ...]] = field(default_factory=list)
    # How far it steps back while someone speaks.
    duck_gain: float = DUCK_GAIN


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


def _trapezoid(start: float, end: float, ramp: float, ramp_out: float | None = None) -> str:
    """1 inside ``[start, end]``, linear ramps of ``ramp`` s (``ramp_out`` after it) just outside it, 0 elsewhere."""
    after = ramp if ramp_out is None else ramp_out
    return (
        f"clip(min((t-{_num(start - ramp)})/{_num(ramp)},({_num(end + after)}-t)/{_num(after)}),0,1)"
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
    silent: list[tuple[float, ...]] | None = None,
    duck_gain: float = DUCK_GAIN,
) -> str:
    """The bed's gain over output time as one ffmpeg expression in ``t`` (D11).

    ``speech[i]`` are clip ``i``'s spoken windows in seconds from that clip's start.
    """
    total = sum(durations)
    end = min(total, max(track_sec, 0.0))
    gain = f"{BED_GAIN}*clip(t/{FADE_IN_SEC},0,1)*clip(({_num(end)}-t)/{FADE_OUT_SEC},0,1)"

    duck: list[tuple[float, float]] = []
    mute: list[tuple[float, float]] = [(gap[0], gap[1]) for gap in silent or [] if len(gap) == 2]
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
            gain += f"*(1-{1 - duck_gain}*{_max_tree(parts)})"
    timed = [gap for gap in silent or [] if len(gap) == 4]
    if mute or timed:
        gain += f"*(1-{silence_expression([*mute, *timed])})"
    return gain


def silence_expression(silent: list[tuple[float, ...]]) -> str:
    """1 where the music is silent, 0 where it is not: windows of two numbers ramp over ``MUTE_RAMP_SEC``, of four as they
    say (how long it takes to go, and to come back)."""
    plain = _merge_windows([(gap[0], gap[1]) for gap in silent if len(gap) == 2])
    return _max_tree([_trapezoid(a, b, MUTE_RAMP_SEC) for a, b in plain] + [
        _trapezoid(gap[0], gap[1], gap[2], gap[3]) for gap in silent if len(gap) == 4])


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


@dataclass(frozen=True)
class CutRender:
    """Every ffmpeg run for one cut, in order: the graphs, then the join when there is one."""

    segments: list[CutPlan]
    # None when the only graph writes the output itself.
    concat_args: list[str] | None
    text_files: dict[str, str]
    clip_durations: list[float]
    total_sec: float
    # Set when a music bed follows the join (#1044): the concat writes here, ``music_mix_args`` the output.
    joined_path: str | None = None


def effective_duration(clip: CutClip) -> float:
    start, end = clamp_trim(clip.trim_in, clip.trim_out, clip.source_duration)
    return (end - start) / clamp_rate(clip.playback_rate)


def check_limits(clips: list[CutClip]) -> None:
    """Refuse a cut the worker should not carry (plan step 1 sizing, graphs joined since batch 2)."""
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
    caption_prefix: str = "cap",
    music: MusicBed | None = None,
    measure_only: bool = False,
) -> CutPlan:
    """The ffmpeg arguments for one graph. ``clips`` order is the timeline order.

    ``caption_prefix`` names the caption text files, so the graphs of one cut never share one.

    ``music=None`` yields exactly the pre-#1044 arguments (D14). With music, ``measure_only``
    builds the audio-only pass 1 (mix, ``loudnorm`` JSON, null output) whose readings go into
    ``MusicBed.measured`` for the real render (D12).
    """
    if measure_only and music is None:
        raise ValueError("measure_only needs a music bed.")
    if music is not None and music.muted and len(music.muted) != len(clips):
        raise CutLimitError("music.muted must have one flag per clip.")
    check_limits(clips)
    if len(clips) > MAX_GRAPH_CLIPS:
        raise CutLimitError(f"One render holds at most {MAX_GRAPH_CLIPS} clips, got {len(clips)}.")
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
                    path = f"{work_dir}/{caption_prefix}_{i}_{j}.txt"
                    text_files[path] = wrap_caption_text(window.text, _line_chars(window.text, max_chars))
                    caption_filters += _drawtext(
                        font_path, path, height, (window.start_sec, window.end_sec)
                    )
            elif clip.caption and clip.caption.strip():
                path = f"{work_dir}/{caption_prefix}_{i}.txt"
                text = clip.caption.strip()[:MAX_CUE_CHARS]
                text_files[path] = wrap_caption_text(text, _line_chars(text, max_chars))
                caption_filters += _drawtext(font_path, path, height, None)

        if not measure_only:
            chains.append(
                f"[{i}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={options.fps},format=yuv420p,settb=AVTB"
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
            # Audio V7: the room and pan go before apad + atrim, so the clip keeps its exact length.
            f"{rate_audio}{space_filter(clip.reverb, clip.pan)},apad,atrim=duration={_num(duration)},"
            f"asetpts=PTS-STARTPTS{background_filter(clip.background_gain, clip.speech)}"
            f"{level_steps_filter(clip, trim_in, rate)}"
            f"{audio_level_filter(clip.volume, clip.fade_in, clip.fade_out, duration)}"
            f"{edge_fade_filter(clip, duration)}[a{i}]"
        )

    if music is None:
        joined = "".join(f"[v{i}][a{i}]" for i in range(len(clips)))
        graph = f"{';'.join(chains)};{joined}concat=n={len(clips)}:v=1:a=1[outv][outa]"
    else:
        bed, mix = _music_chains(bed_index, durations, speech, music, measure_only)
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


def _music_chains(
    bed_index: int,
    durations: list[float],
    speech: list[list[tuple[float, float]]],
    music: MusicBed,
    measure_only: bool,
) -> tuple[str, str]:
    """The bed chain (``[bed]``) and the mix of ``[mix]`` with it into ``[outa]`` (D11, D12)."""
    total = sum(durations)
    envelope = music_envelope(durations, speech, list(music.muted), music.duration_sec, list(music.silent),
                              music.duck_gain)
    bed = (
        f"[{bed_index}:a]aresample=async=1,"
        f"aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"atrim=duration={_num(total)},asetpts=PTS-STARTPTS,volume='{envelope}':eval=frame[bed]"
    )
    norm = _loudnorm_filter(music.measured, print_json=measure_only)
    return bed, f"[mix][bed]amix=inputs=2:duration=first:normalize=0,{norm}[outa]"


def music_mix_args(
    video_path: str,
    output_path: str,
    clips: list[CutClip],
    music: MusicBed,
    *,
    output_format: str,
    measure_only: bool = False,
) -> list[str]:
    """ffmpeg args laying the bed under an already joined cut (a cut rendered in several graphs).

    Merge of #1044 into rc4: the same bed, envelope and loudnorm as the one-graph path, over the
    whole timeline; the video stream is copied. ``measure_only`` is pass 1 (audio only,
    ``loudnorm`` JSON, null output).
    """
    if music.muted and len(music.muted) != len(clips):
        raise CutLimitError("music.muted must have one flag per clip.")
    durations: list[float] = []
    speech: list[list[tuple[float, float]]] = []
    for clip in clips:
        trim_in, trim_out = clamp_trim(clip.trim_in, clip.trim_out, clip.source_duration)
        rate = clamp_rate(clip.playback_rate)
        trimmed = trim_out - trim_in
        durations.append(trimmed / rate)
        speech.append(_clip_speech(clip, trim_in, trimmed, rate, trimmed / rate))
    bed, mix = _music_chains(1, durations, speech, music, measure_only)
    graph = ";".join(["[0:a]anull[mix]", bed, mix])
    args = ["-y", "-i", video_path, "-t", _num(sum(durations)), "-i", music.path, "-filter_complex", graph]
    if measure_only:
        return [*args, "-map", "[outa]", "-vn", "-f", "null", "-"]
    return [
        *args,
        "-map", "0:v", "-map", "[outa]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
        "-movflags", "+faststart",
        "-f", output_format,
        output_path,
    ]


def build_cut_render(
    clips: list[CutClip],
    output_path: str,
    options: ExportOptions,
    *,
    font_path: str,
    captions_enabled: bool = True,
    work_dir: str = ".",
    music: MusicBed | None = None,
) -> CutRender:
    """Every ffmpeg run for one cut. ``clips`` order is the timeline order.

    Up to ``MAX_GRAPH_CLIPS`` clips this is exactly ``build_cut_plan`` writing the output. A longer
    cut renders groups of ``MAX_GRAPH_CLIPS`` clips to MP4 segments with the same graph, then joins
    them with the concat demuxer by stream copy (every segment has the same codecs, canvas and
    frame rate). Each group is its own timeline, so captions and fades stay clip-local.

    A music bed (#1044) rides in the graph when there is one graph; a longer cut joins to
    ``joined_path`` instead and the handler lays the bed over the whole timeline with
    ``music_mix_args``.
    """
    check_limits(clips)
    common = dict(font_path=font_path, captions_enabled=captions_enabled, work_dir=work_dir)
    if len(clips) <= MAX_GRAPH_CLIPS:
        plan = build_cut_plan(clips, output_path, options, music=music, **common)
        return CutRender([plan], None, dict(plan.text_files), plan.clip_durations, plan.total_sec)

    segment_options = replace(options, format="mp4")
    segments: list[CutPlan] = []
    text_files: dict[str, str] = {}
    durations: list[float] = []
    for k, start in enumerate(range(0, len(clips), MAX_GRAPH_CLIPS)):
        plan = build_cut_plan(
            clips[start : start + MAX_GRAPH_CLIPS],
            f"{work_dir}/segment_{k}.mp4",
            segment_options,
            caption_prefix=f"cap{k}",
            **common,
        )
        segments.append(plan)
        text_files.update(plan.text_files)
        durations += plan.clip_durations

    list_path = f"{work_dir}/segments.txt"
    text_files[list_path] = "".join(f"file '{segment.args[-1]}'\n" for segment in segments)
    joined_path = f"{work_dir}/joined.mp4" if music is not None else None
    concat_args = [
        "-y", "-f", "concat", "-safe", "0", "-i", list_path,
        "-c", "copy", "-movflags", "+faststart",
        "-f", "mp4" if joined_path else options.format,
        joined_path or output_path,
    ]
    return CutRender(segments, concat_args, text_files, durations, sum(durations), joined_path)


# Batch 5 (intent rc3-cuts-have-no-transition-kind): a time skip or a dream exit dips through
# black; every other join stays a hard cut.
DIP_SEC = 0.3


def with_dips(clips: list[CutClip], shot_ids: list[str], dip_into: set[str]) -> list[CutClip]:
    """Fade out the clip before, and fade in the clip of, every shot entered through a dip.

    ``shot_ids`` is parallel to ``clips``. A fade the PD set on a clip is kept as it is. A shot can
    be in the cut more than once (a split clip, a copy): the dip is where the cut enters the shot
    from another one, never between two entries of the same shot that follow each other.
    """
    out = list(clips)
    for i, shot_id in enumerate(shot_ids):
        if shot_id not in dip_into or (i > 0 and shot_ids[i - 1] == shot_id):
            continue
        if not out[i].fade_in:
            out[i] = replace(out[i], fade_in=DIP_SEC)
        if i > 0 and not out[i - 1].fade_out:
            out[i - 1] = replace(out[i - 1], fade_out=DIP_SEC)
    return out


# Batch 7 (intent rc3-episodes-are-silent-between-lines): ambience beds and music cues mixed
# under the cut's own audio (the dialogue) in one extra pass; the video stream is copied.
SOUND_FADE_SEC = 1.0
BED_VOLUME = 0.3
MUSIC_VOLUME = 0.22
FOLEY_VOLUME = 0.7
FOLEY_FADE_SEC = 0.02


@dataclass(frozen=True)
class SoundLayer:
    """One rendered sound: a local file laid from ``start`` for ``length`` seconds."""

    path: str
    start: float
    length: float
    volume: float
    music: bool = False
    loop: bool = False
    # Batch 17: a short sound (Foley) keeps its attack: a fade of a few milliseconds, not 1 s.
    fade: float | None = None
    # Its fade at the end where that is another one (rc4_music_sections: a stop the story calls sudden).
    fade_out: float | None = None
    # Batch 18: where in the file the layer starts (a J/L cut lays part of a clip's own audio).
    source_start: float = 0.0
    # Audio V7: stereo position, -1 (left) to 1 (right).
    pan: float = 0.0
    # What it is where the last mix needs to know (rc4_final_mix): "line" is a voice carried over a cut.
    kind: str | None = None
    # Its loudest moment, LU from the film's loudness, where the sound plan says (rc4_sound_plan); None: rc4_final_mix.EFFECT.
    level: float | None = None


def sound_mix_args(
    video_path: str, layers: list[SoundLayer], output_path: str, *, loudnorm: bool = True
) -> list[str]:
    """ffmpeg args: the cut's audio plus every layer, music ducked under it, loudness normalised.

    Each layer fades in and out (at most half its length), so a bed or cue change is never a
    jump. A looping layer (a bed) repeats its file to its length. ``loudnorm=False`` when the #1044
    music pass follows and sets the loudness (#1057 owner decision).
    """
    if not layers:
        raise ValueError("no sound layers to mix")
    args = ["-y", "-hide_banner", "-i", video_path]
    for layer in layers:
        if layer.loop:
            args += ["-stream_loop", "-1"]
        args += ["-i", layer.path]
    parts: list[str] = []
    beds: list[str] = []
    music: list[str] = []
    for i, layer in enumerate(layers):
        fade = min(SOUND_FADE_SEC if layer.fade is None else layer.fade, layer.length / 2)
        gone = fade if layer.fade_out is None else min(layer.fade_out, layer.length / 2)
        delay = int(round(layer.start * 1000))
        parts.append(
            f"[{i + 1}:a]aresample=48000,aformat=channel_layouts=stereo,"
            f"atrim={_num(layer.source_start)}:{_num(layer.source_start + layer.length)},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d={_num(fade)},afade=t=out:st={_num(layer.length - gone)}:d={_num(gone)},"
            f"volume={_num(layer.volume)}{pan_filter(layer.pan)},adelay={delay}:all=1[s{i}]"
        )
        (music if layer.music else beds).append(f"[s{i}]")

    def joined(labels: list[str], out: str) -> str:
        if len(labels) == 1:
            return f"{labels[0]}anull[{out}]"
        return f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=longest[{out}]"

    final = ["[dlg]"]
    if music:
        parts.insert(0, "[0:a]asplit=2[dlg][key]")
        parts.append(joined(music, "mus"))
        parts.append("[mus][key]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=400[duck]")
    else:
        parts.insert(0, "[0:a]anull[dlg]")
    if beds:
        parts.append(joined(beds, "bed"))
        final.append("[bed]")
    if music:
        final.append("[duck]")
    parts.append(
        f"{''.join(final)}amix=inputs={len(final)}:normalize=0:duration=first,"
        f"{'loudnorm=I=-16:TP=-1.5:LRA=11,' if loudnorm else ''}aresample=48000[aout]"
    )
    return args + [
        "-filter_complex", ";".join(parts),
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart", "-shortest",
        output_path,
    ]
