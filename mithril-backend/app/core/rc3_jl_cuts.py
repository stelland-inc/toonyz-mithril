"""Batch 18 (intent rc3-cuts-never-overlap-dialogue): J and L cuts at dialogue boundaries.

Each line lives inside its own clip, so an overlap is made by trimming picture and laying the
trimmed audio back across the boundary (design §9.5):
- L cut, into a ``reaction`` shot: the picture cuts to the listener shortly before the speaker's
  line ends; the rest of the line plays over the listener.
- J cut, into a ``shot_reverse_shot`` shot whose speaker talks: the picture of the new speaker
  comes in shortly after their line starts; the start of the line plays over the shot before.

A boundary the PD already trimmed, a clip with a speed change or without audio is left alone.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from app.core import video_cut

L_LEAD_SEC = 0.6
J_LEAD_SEC = 0.4
MIN_LINE_ON_SCREEN_SEC = 0.5
MIN_OVERLAP_SEC = 0.25
MAX_OVERLAP_SEC = 2.0
OVERLAP_FADE_SEC = 0.03


def _plain(clip: video_cut.CutClip) -> bool:
    return clip.has_audio and clip.playback_rate in (None, 1, 1.0)


def plan_overlaps(
    shot_ids: list[str],
    kinds: dict[str, str | None],
    lines: list[list[tuple[float, float]]],
    clips: list[video_cut.CutClip],
) -> list[dict[str, Any]]:
    """``[{after, before, kind: "L"|"J", sec}]``: the overlap at each boundary that gets one.

    ``kinds`` maps a shot to its ``transition_in`` kind; ``lines[i]`` are clip i's spoken
    intervals in source seconds (from ``dialogueTiming``).
    """
    out: list[dict[str, Any]] = []
    for i in range(len(clips) - 1):
        a, b = clips[i], clips[i + 1]
        if not (_plain(a) and _plain(b)):
            continue
        kind = kinds.get(shot_ids[i + 1])
        sec = 0.0
        if kind == "reaction" and lines[i] and a.trim_out is None:
            first = min(s for s, _ in lines[i])
            last = max(e for _, e in lines[i])
            cut_at = max(first + MIN_LINE_ON_SCREEN_SEC, last - L_LEAD_SEC)
            sec = min(MAX_OVERLAP_SEC, a.source_duration - cut_at)
            if lines[i + 1]:
                # The listener's own line must not start under the speaker's.
                sec = min(sec, min(s for s, _ in lines[i + 1]) - 0.1)
            edit = "L"
        elif kind == "shot_reverse_shot" and lines[i + 1] and b.trim_in is None:
            start = min(s for s, _ in lines[i + 1])
            sec = min(MAX_OVERLAP_SEC, start + J_LEAD_SEC, b.source_duration / 2)
            if lines[i]:
                # The new speaker must not talk over the end of the last line.
                a_end = a.trim_out if a.trim_out is not None else a.source_duration
                sec = min(sec, a_end - max(e for _, e in lines[i]))
            edit = "J"
        else:
            continue
        if sec >= MIN_OVERLAP_SEC:
            out.append({"after": shot_ids[i], "before": shot_ids[i + 1], "kind": edit, "sec": round(sec, 3)})
    return out


def apply_overlaps(
    clips: list[video_cut.CutClip], shot_ids: list[str], overlaps: list[dict[str, Any]]
) -> tuple[list[video_cut.CutClip], list[video_cut.SoundLayer]]:
    """The clips with the picture trims, and the audio layers that carry the line across."""
    clips = list(clips)
    index = {shot_id: i for i, shot_id in enumerate(shot_ids)}
    for o in overlaps:
        i = index[o["after"]]
        if o["kind"] == "L":
            clips[i] = replace(clips[i], trim_out=clips[i].source_duration - o["sec"])
        else:
            clips[i + 1] = replace(clips[i + 1], trim_in=o["sec"])
    starts, t = [], 0.0
    for clip in clips:
        starts.append(t)
        t += video_cut.effective_duration(clip)
    layers = []
    for o in overlaps:
        i = index[o["after"]]
        if o["kind"] == "L":
            a = clips[i]
            layers.append(
                video_cut.SoundLayer(
                    a.path, starts[i + 1], o["sec"], a.volume or 1.0, fade=OVERLAP_FADE_SEC,
                    source_start=a.source_duration - o["sec"],
                )
            )
        else:
            b = clips[i + 1]
            layers.append(
                video_cut.SoundLayer(
                    b.path, starts[i + 1] - o["sec"], o["sec"], b.volume or 1.0, fade=OVERLAP_FADE_SEC,
                    source_start=0.0,
                )
            )
    return clips, layers
