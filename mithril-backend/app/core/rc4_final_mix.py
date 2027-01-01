"""The last mix of a cut: every voice, the music and the sounds of the place at a known loudness (owner, 2026-12-31;
``rc4_final_mix_enabled``).

What it replaces. Each layer was laid at a fixed gain whatever its file measured, so the music lay 4 to 30 LU under the voices
by chance; the voices were brought together per clip, and lines were still 7 LU apart; the film ended at -14 or -16 LUFS
depending on who made the music, and a normaliser that cannot reach its peak turns the quiet parts up. Here:

- A line is measured where it is spoken, and brought to the film's loudness. Half of how much louder or softer it was played
  stays (at most ``KEEP_MAX``), so a shout is still a shout. Where the approved Direction says how loud a line is (its acting
  note, else the staging), that decides instead (``ASKED``): a voice model gives a whisper and a shout much the same level,
  and in 사방신 ep.1 Eunho's whisper came out louder than the shout after the vanishing boy (owner review, 2027-01-01).
- The music, the place and the effects are measured too, and laid a set distance under the voices (``OPEN`` and the ones after
  it); under a line the music steps back. Where the story gives the music sections, a faint or calm one lies lower.
- Under a line the music is measured from *that* line, not from the film: a whisper has more room than a shout
  (``under``). It steps back before the first word and takes ``DUCK_RETURN`` to come back, and under a line it gives way
  where the consonants are (``CLEAR``), so the words stay clear without the music being turned down further.
- Where the place falls silent a little of it stays (``ROOM_TONE``): a track with nothing on it sounds broken.
- The whole is measured, moved by one gain to its target and held under its peak by a limiter: nothing rises and falls by
  itself, and a silence stays a silence.

Loudness is ITU-R BS.1770 (ffmpeg ``ebur128``), all levels are LU from the film's target. Pure: no I/O, no settings.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from statistics import median
from typing import Any

from app.core import video_cut

VERSION = "rc4.final_mix.v2"
KEEP, KEEP_MAX = 0.5, 3.0
ASKED = {"whisper": -3.0, "mutter": -2.5, "soft": -1.5, "loud": 1.5, "shout": 4.0}  # LU from the film's loudness
ASKED_KEEP = 1.0  # what an ordinary line, or one of these, keeps of how it was played
PLAYED_MAX = 4.0
OPEN = -7.0  # the music where nobody speaks
UNDER = -13.0  # and under a line: 6 LU further back (owner review 2026-12-21: at 12 it was hardly heard)
UNDER_PLAYED = 7 / 3  # and lower or higher by this much for each LU the line itself is played softer or louder
UNDER_LEAST = 2.0  # but always this far back from where it is without a line
CLEAR = "equalizer=f=2000:t=o:w=2:g=-3"  # 1 to 4 kHz
PLACE = -18.0  # the sound of the place
ROOM_TONE = -12.0  # and what is left of it in a silence, under that
EFFECT = -8.0  # the loudest moment of an effect or a breath
WORDLESS = -3.0  # a clip nobody speaks in is never louder than this
BETWEEN = -6.0  # nor is what is heard between the lines
BETWEEN_MOST = 6.0  # and it is turned down by no more, so a line a little off its stored time is not lost
SECTION = {1: -3.0, 2: -2.0, 3: -1.0}  # a calm section of the music
FAINT = -5.0
LINE_GAIN_MAX, LAYER_GAIN_MAX = 12.0, 12.0
QUIETEST_LINE = -45.0  # what is measured below this is no line: it is not turned up
LINE_EDGE, LINE_RAMP, DUCK_RAMP = 0.1, 0.2, 0.3
DUCK_RETURN = 1.5  # the music comes back slowly
DUCK_BRIDGE = 2.0  # between two lines this close it stays back
PEAK_MARGIN = 0.5  # the encoder may go over the limit by a little
GATE = -70.0

Window = tuple[float, float]
Steps = list[tuple[float, float]]  # (from second, dB): each level holds until the next


# --- Measuring --------------------------------------------------------------------------------------------------------


def measure_args(path: str) -> list[str]:
    return ["-hide_banner", "-nostats", "-i", path, "-vn", "-af", "ebur128=framelog=info", "-f", "null", "-"]


def parse_rows(stderr: str) -> list[tuple[float, float]]:
    """``(second, momentary LUFS)`` ten times a second; the value covers the 0.4 s before it."""
    return [(float(t), float(m)) for t, m in re.findall(r"\bt:\s*([\d.]+)\s+TARGET:.*?\bM:\s*(-?\d+(?:\.\d+)?)", stderr)]


def _in(rows: list[tuple[float, float]], windows: list[Window] | None) -> list[float]:
    if windows is None:
        return [m for _, m in rows]
    out = [m for t, m in rows if any(a + 0.3 <= t <= b + 0.02 for a, b in windows)]
    return out or [m for t, m in rows if any(a <= t <= b + 0.4 for a, b in windows)]


def loudness(rows: list[tuple[float, float]], windows: list[Window] | None = None) -> float | None:
    """The gated loudness of a file, or of ``windows`` of it (seconds); None where nothing is heard."""
    heard = [m for m in _in(rows, windows) if m > GATE]
    if not heard:
        return None

    def mean(values: list[float]) -> float:
        return 10 * math.log10(sum(10 ** (v / 10) for v in values) / len(values))

    gate = mean(heard) - 10
    return round(mean([m for m in heard if m > gate]), 2)


def loudest(rows: list[tuple[float, float]], windows: list[Window] | None = None) -> float | None:
    heard = [m for m in _in(rows, windows) if m > GATE]
    return max(heard) if heard else None


def _bound(gain: float, most: float) -> float:
    return round(max(-36.0, min(most, gain)), 2)


# --- The voices -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Heard:
    """One clip of the cut as measured: its kept part and its lines, in seconds of its file."""

    rows: list[tuple[float, float]]
    kept: Window
    lines: list[Window]
    asked: tuple[str | None, ...] = ()  # how loud the Direction has each line; none said: as it was played


def line_gains(levels: list[float | None], target: float, asked: list[str | None] | None = None) -> list[float]:
    """What brings each line to ``target``, half of its own distance from the middle line left to it, or to how loud it is
    ``asked`` to be."""
    known = [x for x in levels if x is not None and x > QUIETEST_LINE]
    if not known:
        return [0.0] * len(levels)
    middle = median(known)
    out = []
    for x, how in zip(levels, asked or [None] * len(levels), strict=True):
        own = 0.0 if x is None else (x - middle) * KEEP
        own = max(-KEEP_MAX, min(KEEP_MAX, own)) if how is None else ASKED.get(how, 0.0) + max(-ASKED_KEEP, min(ASKED_KEEP, own))
        out.append(0.0 if x is None or x <= QUIETEST_LINE else _bound(target + max(-PLAYED_MAX, min(PLAYED_MAX, own)) - x, LINE_GAIN_MAX))
    return out


def clip_steps(clips: list[Heard | None], target: float) -> tuple[list[Steps], list[list[dict[str, float | None]]]]:
    """Each clip's gain over its own file, and what was measured of its lines. A None clip (not measured) is left alone.

    What lies between two lines keeps the lower gain of the two, so a place is not turned up and down around each line, and
    is turned down where it is louder than ``BETWEEN``."""
    spans: list[list[Window]] = []
    asked: list[str | None] = []
    for clip in clips:
        how = clip.asked if clip and len(clip.asked) == len(clip.lines) else [None] * len(clip.lines if clip else [])
        found = [(max(a, clip.kept[0]), min(b, clip.kept[1]), k) for (a, b), k in zip(clip.lines, how, strict=True)] if clip else []
        found = sorted((x for x in found if x[1] - x[0] > 0.05), key=lambda x: x[:2])
        spans.append([(a, b) for a, b, _ in found])
        asked += [k for _, _, k in found]
    levels = [[loudness(clip.rows, [w]) for w in own] if clip else [] for clip, own in zip(clips, spans, strict=True)]
    flat = iter(line_gains([x for own in levels for x in own], target, asked))
    steps: list[Steps] = []
    said: list[list[dict[str, float | None]]] = []
    for clip, own, measured in zip(clips, spans, levels, strict=True):
        gains = [next(flat) for _ in own]
        said.append([{"startSec": round(a, 2), "endSec": round(b, 2), "lufs": x, "gainDb": g}
                     for (a, b), x, g in zip(own, measured, gains, strict=True)])
        if clip is None:
            steps.append([])
            continue
        if not own:
            level = loudness(clip.rows, [clip.kept])
            steps.append([(0.0, round(min(0.0, target + WORDLESS - level), 2))] if level is not None else [])
            continue
        out: Steps = []
        since = clip.kept[0]
        for i in range(len(own) + 1):
            until = own[i][0] if i < len(own) else clip.kept[1]
            if until - since > 2 * LINE_EDGE + LINE_RAMP:
                rest = min(gains[max(i - 1, 0):i + 1])
                level = loudness(clip.rows, [(since + 0.2, until - 0.1)]) if until - since > 0.8 else None
                if level is not None:
                    rest = max(min(rest, target + BETWEEN - level), rest - BETWEEN_MOST)
                out.append((since + LINE_EDGE if i else 0.0, round(rest, 2)))
            if i < len(own):
                out.append((max(until - LINE_RAMP, 0.0) if out else 0.0, gains[i]))
                since = max(since, own[i][1])  # a line inside another ends before it
        steps.append(out)
    return steps, said


def gain_at(steps: Steps, second: float) -> float:
    return next((db for since, db in reversed(steps) if since <= second), steps[0][1] if steps else 0.0)


def lifted(steps: Steps, windows: list[tuple[float, float, float]], lines: list[Window], end: float) -> Steps:
    """``steps`` with the clip's own sounds made clear: ``(start, end, dB)`` in seconds of its file, where nobody speaks."""
    clear: list[tuple[float, float, float]] = []
    for a, b, more in windows:
        parts = [(a - LINE_RAMP, b)]
        for s, e in lines:
            s, e = s - LINE_RAMP, e + LINE_EDGE
            parts = [p for x, y in parts for p in ((x, min(y, s)), (max(x, e), y)) if p[1] - p[0] > 1e-3]
        clear += [(round(max(x, 0.0), 3), round(min(y, end), 3), more) for x, y in parts if more > 0 and y > 0 and x < end]
    if not clear:
        return steps
    marks = sorted({0.0, *(max(at, 0.0) for at, _ in steps), *(t for x, y, _ in clear for t in (x, y))})
    out = [(t, round(gain_at(steps, t) + max((more for x, y, more in clear if x <= t < y), default=0.0), 2)) for t in marks]
    return [x for i, x in enumerate(out) if not i or x[1] != out[i - 1][1]]


JOINT = 0.05  # a piece of a laid line is no shorter


def carried(layers: list[video_cut.SoundLayer], clips: list[video_cut.CutClip]) -> list[video_cut.SoundLayer]:
    """The J and L cuts: a line laid over the clip beside it keeps the gains it has in its own, each from where it has it: a line
    that begins late in what is laid is not as soft as the room before it."""
    steps, out = {c.path: c.level_steps for c in clips}, []
    for x in layers:
        own, end = steps.get(x.path) or [], x.source_start + x.length
        marks, gains = [x.source_start], [gain_at(own, min(x.source_start + JOINT, end))]
        for at, gain in own:
            if at - marks[-1] > JOINT and end - at > JOINT and gain != gains[-1]:
                marks.append(at)
                gains.append(gain)
        for i, (a, b, gain) in enumerate(zip(marks, [*marks[1:], end], gains, strict=True)):
            out.append(replace(x, kind="line", start=round(x.start + a - x.source_start, 3), length=round(b - a, 3), source_start=round(a, 3),
                               volume=round(x.volume * db(gain), 4), **({"fade": 0.01} if i else {}), **({"fade_out": 0.01} if b < end else {})))
    return out


# --- The music, the place, the effects --------------------------------------------------------------------------------


def db(value: float) -> float:
    return 10 ** (value / 20)


def under(played: float = 0.0) -> float:
    """Where the music lies under a line played ``played`` LU over (or under) the film's loudness: 13 LU under an ordinary
    one, 17 under one 3 LU softer."""
    return round(min(UNDER + UNDER_PLAYED * played, OPEN - UNDER_LEAST), 2)


def played(lines: list[dict[str, Any]], window: Window, target: float) -> float:
    """How a line is heard once it has its gain, LU from the film's loudness (``lines``: what ``clip_steps`` measured); 0 when
    that is not known."""
    near = [x for x in lines if x.get("lufs") is not None and x["startSec"] < window[1] and x["endSec"] > window[0]]
    if not near:
        return 0.0
    own = max(near, key=lambda x: min(x["endSec"], window[1]) - max(x["startSec"], window[0]))
    return round(max(-PLAYED_MAX, min(PLAYED_MAX, own["lufs"] + own["gainDb"] - target)), 2)


def bridged(speech: list[Window]) -> list[Window]:
    out: list[Window] = []
    for a, b, *_ in sorted(speech):
        if out and a - out[-1][1] <= DUCK_BRIDGE:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        elif b > a:
            out.append((a, b))
    return out


def section_levels(pieces: list[dict[str, Any]] | None) -> list[tuple[float, float, float]]:
    """``(start, end, LU)`` of the story's sections (``rc4_music_sections``): how far each lies under the music's own level."""
    out = []
    for piece in pieces or []:
        for part in piece["parts"]:
            if not part.get("rest"):
                start = piece["start"] + part["start"]
                own = FAINT if part.get("dynamics") == "faint" else SECTION.get(part.get("tension"), 0.0)
                out.append((start, start + part["length"], own))
    return out


def music_steps(rows: list[tuple[float, float]], span: Window, offset: float, target: float, speech: list[Window],
                sections: list[tuple[float, float, float]], silent: list[Window]) -> Steps:
    """The gain of a piece of music over the cut's seconds. ``speech``: each line, with how it is played (LU from the film's
    loudness) where that is known. ``span``: where it is laid; ``offset``: how much earlier in its file
    a moment of the cut lies. Each section is measured where it is heard, so one the music model made too loud or too soft
    lies where the story wants it."""
    parts = [(max(a, span[0]), min(b, span[1]), own) for a, b, own in sections if min(b, span[1]) - max(a, span[0]) > 0.5]
    parts = parts or [(span[0], span[1], 0.0)]

    def heard(a: float, b: float) -> list[Window]:
        out, at = [], a
        for s, e in sorted((x, y) for x, y in silent if x < b and y > a):
            if s > at:
                out.append((at, s))
            at = max(at, e)
        return [(x - offset, y - offset) for x, y in [*out, *([(at, b)] if b > at else [])]]

    whole = loudness(rows, [w for a, b, _ in parts for w in heard(a, b)])
    if whole is None:
        return []
    out: Steps = []
    back = bridged(speech)
    lines = sorted((x[0], x[1], under(x[2] if len(x) > 2 else 0.0)) for x in speech if x[1] > x[0])

    def lies(t: float) -> float:
        """The music at ``t``: under the line there, between two close lines as low as the lower, else open."""
        if not any(s - DUCK_RAMP - 1e-6 <= t < e - 1e-6 for s, e in back):
            return OPEN
        here = [own for s, e, own in lines if s - DUCK_RAMP - 1e-6 <= t < e - 1e-6]
        return min(here or [max((x for x in lines if x[1] <= t + 1e-6), key=lambda x: x[1])[2],
                            min((x for x in lines if x[0] > t), key=lambda x: x[0])[2]])

    for i, (a, b, own) in enumerate(parts):
        windows = heard(a, b)
        level = loudness(rows, windows) if sum(y - x for x, y in windows) >= 2 else None
        level = whole if level is None else max(whole - 8, min(whole + 8, level))
        since, until = (span[0] if not i else a), (parts[i + 1][0] if i + 1 < len(parts) else span[1])
        marks = sorted({since, *(t for s, e, _ in lines for t in (s - DUCK_RAMP, e) if since < t < until)})
        for t in marks:
            out.append((t, _bound(target + lies(t) + own - level, LAYER_GAIN_MAX)))
    return [x for i, x in enumerate(out) if not i or x[1] != out[i - 1][1]]


def layer_gain(layer: video_cut.SoundLayer, rows: list[tuple[float, float]], target: float) -> float | None:
    """The one gain (dB) of a sound of the place or an effect; None when the file has no sound to measure."""
    if layer.loop:
        level, wanted = loudness(rows), PLACE + (ROOM_TONE if layer.kind == "room" else 0.0)
    else:
        level, wanted = loudest(rows, [(layer.source_start, layer.source_start + layer.length)]), EFFECT if layer.level is None else layer.level
    return None if level is None else _bound(target + wanted - level, LAYER_GAIN_MAX)


# --- The filters ------------------------------------------------------------------------------------------------------


def step_expression(steps: Steps, ramp: float, rise: float | None = None) -> str:
    """The gain over ``t`` as one ffmpeg expression: each change begins at its second and takes ``ramp`` s (``rise`` s where it
    goes up). A change that has not arrived when the next begins goes on from where it is."""
    now = db(steps[0][1])
    out = f"{now:.4f}"
    for i, (at, gain) in enumerate(steps[1:], 1):
        change = db(gain) - now
        takes = ramp if rise is None or change < 0 else rise
        room = steps[i + 1][0] - at if i + 1 < len(steps) else takes
        if room < takes - 1e-6:
            if room <= 1e-3:
                continue
            change, takes = change * room / takes, round(room, 3)
        now += change
        out += f"{'+' if change >= 0 else '-'}{abs(change):.4f}*clip((t-{at:.3f})/{takes},0,1)"
    return out


@dataclass(frozen=True)
class Laid:
    """One layer of the mix and its gain over the cut (dB steps, or none: its own ``volume``)."""

    layer: video_cut.SoundLayer
    steps: Steps
    silent: list[tuple[float, ...]]
    speech: tuple[Window, ...] = ()  # where it leaves the voices' consonants free


def mix_args(video_path: str, laid: list[Laid], output_path: str | None, *, gain_db: float = 0.0, peak: float = -1.5) -> list[str]:
    """The voices and every layer in one graph. Without ``output_path``: measured only (``ebur128`` at the end)."""
    args = ["-y", "-hide_banner", "-nostats", "-i", video_path]
    for x in laid:
        args += [*(["-stream_loop", "-1"] if x.layer.loop else []), "-i", x.layer.path]
    parts = []
    for i, x in enumerate(laid):
        own = x.layer
        fade = min(video_cut.SOUND_FADE_SEC if own.fade is None else own.fade, own.length / 2)
        gone = fade if own.fade_out is None else min(own.fade_out, own.length / 2)
        volume = f"volume='{step_expression(x.steps, DUCK_RAMP, DUCK_RETURN)}':eval=frame" if x.steps else f"volume={own.volume:.4f}"
        if x.silent:
            volume += f",volume='1-{video_cut.silence_expression(x.silent)}':eval=frame"
        words = [w for w in x.speech if w[0] < own.start + own.length and w[1] > own.start]
        parts.append(
            f"[{i + 1}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"atrim={own.source_start:.3f}:{own.source_start + own.length:.3f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d={fade:.3f},afade=t=out:st={own.length - gone:.3f}:d={gone:.3f}"
            f"{video_cut.pan_filter(own.pan)},adelay={round(own.start * 1000)}:all=1,{volume}[{'m' if words else 's'}{i}]")
        if words:
            said = video_cut.silence_expression([(a, b, DUCK_RAMP, DUCK_RETURN) for a, b in words])
            parts.append(f"[m{i}]asplit[a{i}][b{i}];[a{i}]volume='1-{said}':eval=frame[c{i}];"
                         f"[b{i}]{CLEAR},volume='{said}':eval=frame[d{i}];[c{i}][d{i}]amix=inputs=2:normalize=0[s{i}]")
    labels = "".join(f"[s{i}]" for i in range(len(laid)))
    parts.insert(0, "[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[dlg]")
    joined = f"[dlg]{labels}amix=inputs={len(laid) + 1}:normalize=0:duration=first" if laid else "[dlg]anull"
    if output_path is None:
        parts.append(f"{joined},ebur128=peak=true:framelog=quiet[aout]")
        return [*args, "-filter_complex", ";".join(parts), "-map", "[aout]", "-f", "null", "-"]
    # Four times the rate, so the limiter sees the peaks between the samples.
    parts.append(f"{joined},volume={gain_db:.2f}dB,aresample=192000,alimiter=limit={db(peak - PEAK_MARGIN):.4f}:attack=5:release=80:"
                 "level=0:latency=1,aresample=48000[aout]")
    return [*args, "-filter_complex", ";".join(parts), "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-ar", "48000", "-movflags", "+faststart", "-shortest", output_path]


def final_gain(measured: float | None, target: float) -> float:
    """The one gain that brings the film to its loudness; none for a film with no sound."""
    return 0.0 if measured is None or measured <= GATE else round(max(-20.0, min(20.0, target - measured)), 2)
