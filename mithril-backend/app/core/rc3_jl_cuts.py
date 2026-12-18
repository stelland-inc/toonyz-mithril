"""Batch 18 (intent rc3-cuts-never-overlap-dialogue): J and L cuts at dialogue boundaries.

Each line lives inside its own clip, so an overlap is made by trimming picture and laying the
trimmed audio back across the boundary (design §9.5):
- L cut, into a ``reaction`` shot: the picture cuts to the listener shortly before the speaker's
  line ends; the rest of the line plays over the listener.
- J cut, into a ``shot_reverse_shot`` shot whose speaker talks: the picture of the new speaker
  comes in shortly after their line starts; the start of the line plays over the shot before.

A boundary the PD already trimmed, a clip with a speed change or without audio is left alone.

The caption of the part laid across goes with it: the cue is copied onto the other clip at the
same moment of the cut. A clip with one caption for the whole clip (no timed cues) is not given
a cue, since timed cues would replace its caption.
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
# Audit P2.4 (DUR-08): the final cut sends every clip with trimIn 0 and trimOut its length, which
# defeated the "untouched" check, so no J/L cut ever fired from the page. A trim within this of the
# clip's own edge is untouched. And after an L cut, the speaker's line plays to its end plus this tail.
UNTOUCHED_SEC = 0.15
L_TAIL_SEC = 0.3


def _untouched_out(clip: video_cut.CutClip, fixes: bool) -> bool:
    if clip.trim_out is None:
        return True
    return fixes and clip.trim_out >= clip.source_duration - UNTOUCHED_SEC


def _untouched_in(clip: video_cut.CutClip, fixes: bool) -> bool:
    if clip.trim_in is None:
        return True
    return fixes and clip.trim_in <= UNTOUCHED_SEC


def _plain(clip: video_cut.CutClip) -> bool:
    return clip.has_audio and clip.playback_rate in (None, 1, 1.0)


def plan_overlaps(
    shot_ids: list[str],
    kinds: dict[str, str | None],
    lines: list[list[tuple[float, float]]],
    clips: list[video_cut.CutClip],
    fixes: bool = False,
) -> list[dict[str, Any]]:
    """``[{after, before, kind: "L"|"J", sec}]``: the overlap at each boundary that gets one.

    ``kinds`` maps a shot to its ``transition_in`` kind; ``lines[i]`` are clip i's spoken
    intervals in source seconds (from ``dialogueTiming``).

    ``fixes`` (audit P2.4): a trim at the clip's own edge is untouched, and an L cut keeps its cut
    inside the line: the picture cuts there (``cutAt``) and only the rest of the line, plus a short
    tail, is laid over the listener. Before, capping the overlap moved the cut after the line.
    """
    out: list[dict[str, Any]] = []
    for i in range(len(clips) - 1):
        a, b = clips[i], clips[i + 1]
        if not (_plain(a) and _plain(b)) or shot_ids[i] == shot_ids[i + 1]:
            # Two entries of one shot (a split clip, a copy) are not a dialogue boundary.
            continue
        kind = kinds.get(shot_ids[i + 1])
        sec = 0.0
        cut_at: float | None = None
        if kind == "reaction" and lines[i] and _untouched_out(a, fixes):
            first = min(s for s, _ in lines[i])
            last = max(e for _, e in lines[i])
            cut_at = max(first + MIN_LINE_ON_SCREEN_SEC, last - L_LEAD_SEC)
            end = min(a.source_duration, last + L_TAIL_SEC) if fixes else a.source_duration
            sec = min(MAX_OVERLAP_SEC, end - cut_at)
            if lines[i + 1]:
                # The listener's own line must not start under the speaker's.
                sec = min(sec, min(s for s, _ in lines[i + 1]) - 0.1)
            if fixes and cut_at + sec < last:
                # The rest of the line no longer fits before the listener speaks: no L cut, rather
                # than a line cut off mid-word.
                continue
            edit = "L"
        elif kind == "shot_reverse_shot" and lines[i + 1] and _untouched_in(b, fixes):
            start = min(s for s, _ in lines[i + 1])
            sec = min(MAX_OVERLAP_SEC, start + J_LEAD_SEC, b.source_duration / 2)
            if lines[i]:
                # The new speaker must not talk over the end of the last line.
                a_end = a.trim_out if a.trim_out is not None and not _untouched_out(a, fixes) else a.source_duration
                sec = min(sec, a_end - max(e for _, e in lines[i]))
            edit = "J"
        else:
            continue
        if sec >= MIN_OVERLAP_SEC:
            entry = {"after": shot_ids[i], "before": shot_ids[i + 1], "kind": edit, "sec": round(sec, 3)}
            if fixes and edit == "L" and cut_at is not None:
                entry["cutAt"] = round(cut_at, 3)
            out.append(entry)
    return out


def _takes_cues(clip: video_cut.CutClip) -> bool:
    return bool(clip.cues) or not (clip.caption and clip.caption.strip())


def _carried(
    cues: list[video_cut.CaptionCue], window: tuple[float, float], shift: float
) -> list[video_cut.CaptionCue]:
    """The parts of ``cues`` inside ``window`` (source seconds), moved by ``shift`` seconds."""
    out = []
    for cue in cues:
        start, end = max(cue.start_sec, window[0]), min(cue.end_sec, window[1])
        if end > start and cue.text.strip():
            out.append(video_cut.CaptionCue(round(start + shift, 3), round(end + shift, 3), cue.text))
    return out


def overlap_positions(shot_ids: list[str], overlaps: list[dict[str, Any]]) -> list[int]:
    """The boundary each overlap is at: the index of its ``after`` clip.

    ``plan_overlaps`` lists the overlaps in timeline order, so each is found at the first boundary
    from ``after`` to ``before`` past the previous one. A shot can be in the cut more than once (a
    split clip, a copy), so a shot id alone does not say where a boundary is.
    """
    positions: list[int] = []
    start = 0
    for o in overlaps:
        i = next(
            j for j in range(start, len(shot_ids) - 1)
            if shot_ids[j] == o["after"] and shot_ids[j + 1] == o["before"]
        )
        positions.append(i)
        start = i + 1
    return positions


def apply_overlaps(
    clips: list[video_cut.CutClip], shot_ids: list[str], overlaps: list[dict[str, Any]]
) -> tuple[list[video_cut.CutClip], list[video_cut.SoundLayer]]:
    """The clips with the picture trims and carried captions, and the audio layers that carry
    the line across. Each overlap gets ``captionCarried`` (a cue was carried with it)."""
    clips = list(clips)
    positions = overlap_positions(shot_ids, overlaps)
    for o, i in zip(overlaps, positions, strict=True):
        a, b = clips[i], clips[i + 1]
        if o["kind"] == "L":
            cut_at = o.get("cutAt", a.source_duration - o["sec"])
            clips[i] = replace(a, trim_out=cut_at)
            # The speaker's caption after the cut shows over the listener, from the listener's
            # first kept frame.
            carried = _carried(a.cues, (cut_at, cut_at + o["sec"]), (b.trim_in or 0.0) - cut_at)
            if carried and _takes_cues(b):
                clips[i + 1] = replace(b, cues=sorted([*b.cues, *carried], key=lambda c: c.start_sec))
            o["captionCarried"] = bool(carried) and _takes_cues(b)
        else:
            clips[i + 1] = replace(b, trim_in=o["sec"])
            # The new speaker's caption before their picture shows over the end of the shot before.
            a_end = video_cut.clamp_trim(a.trim_in, a.trim_out, a.source_duration)[1]
            carried = _carried(b.cues, (0.0, o["sec"]), a_end - o["sec"])
            if carried and _takes_cues(a):
                clips[i] = replace(a, cues=sorted([*a.cues, *carried], key=lambda c: c.start_sec))
            o["captionCarried"] = bool(carried) and _takes_cues(a)
    starts, t = [], 0.0
    for clip in clips:
        starts.append(t)
        t += video_cut.effective_duration(clip)
    layers = []
    for o, i in zip(overlaps, positions, strict=True):
        if o["kind"] == "L":
            a = clips[i]
            layers.append(
                video_cut.SoundLayer(
                    a.path, starts[i + 1], o["sec"], a.volume or 1.0, fade=OVERLAP_FADE_SEC,
                    source_start=o.get("cutAt", a.source_duration - o["sec"]),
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
