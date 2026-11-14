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
) -> CutPlan:
    """The ffmpeg arguments for one graph. ``clips`` order is the timeline order.

    ``caption_prefix`` names the caption text files, so the graphs of one cut never share one.
    """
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

    chains: list[str] = []
    for i, clip in enumerate(clips):
        trim_in, trimmed, rate = spans[i]
        duration = durations[i]
        rate_video = f",setpts={1 / rate:.6f}*PTS" if rate != 1 else ""

        caption_filters = ""
        if captions_enabled:
            if clip.cues:
                cues = sanitize_cues(clip.cues)
                for j, window in enumerate(map_cue_windows(cues, trim_in, trim_in + trimmed, rate)):
                    path = f"{work_dir}/{caption_prefix}_{i}_{j}.txt"
                    text_files[path] = wrap_caption_text(window.text, max_chars)
                    caption_filters += _drawtext(
                        font_path, path, height, (window.start_sec, window.end_sec)
                    )
            elif clip.caption and clip.caption.strip():
                path = f"{work_dir}/{caption_prefix}_{i}.txt"
                text_files[path] = wrap_caption_text(clip.caption.strip()[:MAX_CUE_CHARS], max_chars)
                caption_filters += _drawtext(font_path, path, height, None)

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
            f"asetpts=PTS-STARTPTS"
            f"{audio_level_filter(clip.volume, clip.fade_in, clip.fade_out, duration)}[a{i}]"
        )

    joined = "".join(f"[v{i}][a{i}]" for i in range(len(clips)))
    graph = f"{';'.join(chains)};{joined}concat=n={len(clips)}:v=1:a=1[outv][outa]"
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


def build_cut_render(
    clips: list[CutClip],
    output_path: str,
    options: ExportOptions,
    *,
    font_path: str,
    captions_enabled: bool = True,
    work_dir: str = ".",
) -> CutRender:
    """Every ffmpeg run for one cut. ``clips`` order is the timeline order.

    Up to ``MAX_GRAPH_CLIPS`` clips this is exactly ``build_cut_plan`` writing the output. A longer
    cut renders groups of ``MAX_GRAPH_CLIPS`` clips to MP4 segments with the same graph, then joins
    them with the concat demuxer by stream copy (every segment has the same codecs, canvas and
    frame rate). Each group is its own timeline, so captions and fades stay clip-local.
    """
    check_limits(clips)
    common = dict(font_path=font_path, captions_enabled=captions_enabled, work_dir=work_dir)
    if len(clips) <= MAX_GRAPH_CLIPS:
        plan = build_cut_plan(clips, output_path, options, **common)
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
    concat_args = [
        "-y", "-f", "concat", "-safe", "0", "-i", list_path,
        "-c", "copy", "-movflags", "+faststart",
        "-f", options.format,
        output_path,
    ]
    return CutRender(segments, concat_args, text_files, durations, sum(durations))


# Batch 5 (intent rc3-cuts-have-no-transition-kind): a time skip or a dream exit dips through
# black; every other join stays a hard cut.
DIP_SEC = 0.3


def with_dips(clips: list[CutClip], shot_ids: list[str], dip_into: set[str]) -> list[CutClip]:
    """Fade out the clip before, and fade in the clip of, every shot entered through a dip.

    ``shot_ids`` is parallel to ``clips``. A fade the PD set on a clip is kept as it is.
    """
    out = list(clips)
    for i, shot_id in enumerate(shot_ids):
        if shot_id not in dip_into:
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
    # Batch 18: where in the file the layer starts (a J/L cut lays part of a clip's own audio).
    source_start: float = 0.0
    # Audio V7: stereo position, -1 (left) to 1 (right).
    pan: float = 0.0


def sound_mix_args(video_path: str, layers: list[SoundLayer], output_path: str) -> list[str]:
    """ffmpeg args: the cut's audio plus every layer, music ducked under it, loudness normalised.

    Each layer fades in and out (at most half its length), so a bed or cue change is never a
    jump. A looping layer (a bed) repeats its file to its length.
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
        delay = int(round(layer.start * 1000))
        parts.append(
            f"[{i + 1}:a]aresample=48000,aformat=channel_layouts=stereo,"
            f"atrim={_num(layer.source_start)}:{_num(layer.source_start + layer.length)},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d={_num(fade)},afade=t=out:st={_num(layer.length - fade)}:d={_num(fade)},"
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
        "loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000[aout]"
    )
    return args + [
        "-filter_complex", ";".join(parts),
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart", "-shortest",
        output_path,
    ]
