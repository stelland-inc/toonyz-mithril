"""How two clips of the final cut meet (Steps 6-7 audit, 2026-12-19, gaps 5, 9 and 11).

- The sound at a hard cut (``rc4_cut_audio_joins_enabled``): each clip brings its own background sound and its own voice
  level, so every cut jumped. A few hundredths of a second of fade at both sides, the voices brought to one level, and
  each clip's own background a step lower where a shared scene sound runs under it.
- Two scenes (``rc4_scene_joins_enabled``): how they meet follows where and when they play, not the label alone. The same
  place and time is a plain cut, another place or time a short dip through black, into or out of a dream a longer one.
- ``seams``: which joins should look like one picture, so the cut can compare them (warn only).

Pure: no reads, no ffmpeg.
"""

from __future__ import annotations

from dataclasses import replace
from statistics import median
from typing import Any

from app.core import rc3_jl_cuts, story_position, video_cut
from app.core import rc3_scene_graph as sg

EDGE_FADE_SEC = 0.08
MAX_GAIN_DB = 6.0
# A clip's own background under a shared scene sound (about -4 dB), outside its spoken lines.
BACKGROUND_GAIN = 0.6
DIP_SEC = video_cut.DIP_SEC
DREAM_DIP_SEC = 0.6
_DREAMS = frozenset({"dream", "imagined"})
_DREAM_KINDS = frozenset({"dream_enter", "dream_exit"})


# --- the sound at a cut -----------------------------------------------------------------------------------------------


def _goes_on(a: video_cut.CutClip, b: video_cut.CutClip) -> bool:
    """``b`` is the same file going on where ``a`` stops (a clip split in two): nothing is heard to change."""
    end = video_cut.clamp_trim(a.trim_in, a.trim_out, a.source_duration)[1]
    return a.path == b.path and abs((b.trim_in or 0.0) - end) < 0.05


def with_edge_fades(
    clips: list[video_cut.CutClip], shot_ids: list[str], overlaps: list[dict[str, Any]]
) -> list[video_cut.CutClip]:
    """A short sound fade at both sides of every join. A join that carries a line across (``overlaps``, the J and L cuts)
    has its own fade and is left alone."""
    carried = set(rc3_jl_cuts.overlap_positions(shot_ids, overlaps))
    out = list(clips)
    for i in range(len(clips) - 1):
        if i in carried or _goes_on(clips[i], clips[i + 1]):
            continue
        out[i] = replace(out[i], edge_fade_out=EDGE_FADE_SEC)
        out[i + 1] = replace(out[i + 1], edge_fade_in=EDGE_FADE_SEC)
    return out


def gains_db(levels: list[float | None], speaks: list[bool]) -> list[float]:
    """The change that brings each speaking clip to the middle level of them all, at most ``MAX_GAIN_DB`` either way. A
    clip nobody speaks in is only ever lowered, to that same level. ``levels``: measured LUFS, None when unknown."""
    spoken = [level for level, said in zip(levels, speaks, strict=True) if said and level is not None]
    if not spoken:
        return [0.0] * len(levels)
    target = median(spoken)
    out = []
    for level, said in zip(levels, speaks, strict=True):
        gain = 0.0 if level is None else max(-MAX_GAIN_DB, min(MAX_GAIN_DB, target - level))
        out.append(round(gain if said else min(0.0, gain), 2))
    return out


def with_levels(clips: list[video_cut.CutClip], gains: list[float]) -> list[video_cut.CutClip]:
    """The gains on top of the volume the person set. A clip they muted stays muted."""
    return [clip if not gain or clip.volume == 0
            else replace(clip, volume=round(video_cut.clamp_volume((1.0 if clip.volume is None else clip.volume)
                                                                   * 10 ** (gain / 20)), 4))
            for clip, gain in zip(clips, gains, strict=True)]


def with_low_background(clip: video_cut.CutClip, lines: list[tuple[float, float]]) -> video_cut.CutClip:
    """The clip's own background a step lower outside ``lines`` (seconds in the clip as rendered)."""
    start, end = video_cut.clamp_trim(clip.trim_in, clip.trim_out, clip.source_duration)
    rate = video_cut.clamp_rate(clip.playback_rate)
    windows = [(round((max(s, start) - start) / rate, 3), round((min(e, end) - start) / rate, 3))
               for s, e in sorted(lines) if min(e, end) > max(s, start)]
    return replace(clip, background_gain=BACKGROUND_GAIN, speech=windows)


# --- two scenes -------------------------------------------------------------------------------------------------------


def _text(value: Any) -> str:
    return " ".join(str(value or "").lower().split()).rstrip(".")


def scene_dips(
    shot_ids: list[str], direction_doc: dict[str, Any], script: dict[str, Any] | None,
    overrides: dict[str, Any] | None = None,
) -> dict[int, float]:
    """``{index of the clip entered: seconds}`` for every join of the cut that dips through black.

    Where the scenes play is the script's ``location_ref``, when it has both, else what the staging calls the place; when,
    the staging's time of day. A time not known is taken as the same one.
    """
    doc = direction_doc or {}
    scene_of = {s.get("shot_id"): s.get("scene_id") for s in (doc.get("direction") or {}).get("shots") or []}
    graphs = (doc.get("sceneGraphs") or {}) if sg.graph_is_current(doc) else {}
    scenes = {s.get("scene_id"): s for s in (script or {}).get("scenes") or []}
    timelines = story_position.scene_timelines(script, graphs, overrides)
    kinds: dict[str, str | None] = {}
    staged: dict[str, dict[str, Any]] = {}
    for scene_id, entry in graphs.items():
        graph = (entry or {}).get("graph")
        if not graph or (entry or {}).get("error"):
            continue
        staged[scene_id] = graph.get("scene") or {}
        for shot in staged[scene_id].get("shots") or []:
            kinds[shot.get("shot_id")] = (shot.get("transition_in") or {}).get("kind")

    def place(scene_id: str) -> str:
        zones = (staged.get(scene_id) or {}).get("geography") or {}
        return "|".join(_text(z.get("description")) for z in zones.get("zones") or [])

    def same_place(a: str, b: str) -> bool:
        refs = [(scenes.get(s) or {}).get("location_ref") for s in (a, b)]
        return refs[0] == refs[1] if all(refs) else place(a) == place(b)

    def same_time(a: str, b: str) -> bool:
        times = [_text(((staged.get(s) or {}).get("look") or {}).get("time_of_day")) for s in (a, b)]
        return not all(times) or times[0] == times[1]

    out: dict[int, float] = {}
    for i in range(1, len(shot_ids)):
        before, shot = shot_ids[i - 1], shot_ids[i]
        if before == shot:
            continue
        a, b, kind = scene_of.get(before), scene_of.get(shot), kinds.get(shot)
        lines = [(timelines.get(s) or {}).get("timeline") for s in (a, b)]
        if kind in _DREAM_KINDS or (a != b and (lines[0] in _DREAMS) != (lines[1] in _DREAMS)):
            out[i] = DREAM_DIP_SEC
        elif kind == "time_skip" or (a != b and a and b and (
                not same_place(a, b) or not same_time(a, b) or lines[0] != lines[1])):
            out[i] = DIP_SEC
    return out


def with_scene_dips(clips: list[video_cut.CutClip], dips: dict[int, float]) -> list[video_cut.CutClip]:
    """The fades of ``scene_dips``. A fade the person set on a clip is kept as it is."""
    out = list(clips)
    for i, sec in dips.items():
        if not out[i].fade_in:
            out[i] = replace(out[i], fade_in=sec)
        if not out[i - 1].fade_out:
            out[i - 1] = replace(out[i - 1], fade_out=sec)
    return out


# --- joins that should look like one picture --------------------------------------------------------------------------


def seams(shot_ids: list[str], direction_doc: dict[str, Any]) -> list[int]:
    """The joins (index of the clip before) where the shot after goes straight on from the one before."""
    out = []
    for i in range(len(shot_ids) - 1):
        into = sg.transition_into(direction_doc, shot_ids[i + 1]) or {}
        if into.get("kind") == "continuous" and into.get("previous") == shot_ids[i]:
            out.append(i)
    return out
