"""Deterministic clip splitting on subject change (#687, epic #686).

Stage 05 may declare 2 `shots` on a clip, each carrying a `subject`. This module
turns that declaration into one of two outcomes, both decided here rather than by
a second model judgment:

- subjects match  -> the caller keeps one clip and sets shotCount on it (the
  existing #667/#668 multi-shot path; nothing in this module does that part).
- subjects differ -> `expand_clip_shots` splits the clip into one clip per shot.

Pure functions only — no I/O, no LLM calls. Mirrors the style of
`clip_duration.py`.
"""

_MAX_SHOTS = 2  # #668: 3-shot slot exists on the grid but is unmeasured.


def _normalize_subject(subject: object) -> str:
    return str(subject).strip().lower() if subject else ""


def subjects_differ(shot_a: dict, shot_b: dict) -> bool:
    """True only when both shots declare a non-empty subject and they differ.

    An empty/missing subject on either side is treated as "not a real subject
    declaration" (not differ), so a clip with a malformed shot never falls into
    the split branch by accident.
    """
    a = _normalize_subject(shot_a.get("subject"))
    b = _normalize_subject(shot_b.get("subject"))
    if not a or not b:
        return False
    return a != b


def cap_shots(shots: list[dict] | None) -> list[dict]:
    """Cap at _MAX_SHOTS (#668) and drop non-dict entries defensively."""
    if not isinstance(shots, list):
        return []
    return [s for s in shots if isinstance(s, dict)][:_MAX_SHOTS]


def expand_clip_shots(base_clip: dict, shots: list[dict]) -> list[dict]:
    """Split ``base_clip`` into one clip per shot (subjects-differ branch only).

    Each output clip is a shallow copy of ``base_clip`` (inherits every
    scene-level/base field — charactersFeatured, environment, lighting, etc.)
    with `action` taken from the shot's `content` and `shotType` from the
    shot's `size` when present. Inner shots get `transitionOut: "cut"`; the
    last shot inherits ``base_clip``'s own transitionOut, per spec. Every
    output clip is single-shot (`shotCount: 1`) and marked `clipSplit: True`
    so `clip_duration.py` pins it at the grid floor instead of rebalancing it.

    `clipIndex` is left as ``base_clip``'s original value — renumbering across
    the whole story happens once, after all scenes are built
    (`renumber_clip_indices`).
    """
    if len(shots) < 2:
        return [dict(base_clip)]

    parent_transition = base_clip.get("transitionOut", "cut")
    out: list[dict] = []
    last_i = len(shots) - 1
    for i, shot in enumerate(shots):
        clip = dict(base_clip)
        content = shot.get("content")
        if content:
            clip["action"] = content
        size = shot.get("size")
        if size:
            clip["shotType"] = size
        clip["shotCount"] = 1
        clip["clipSplit"] = True
        clip["transitionOut"] = parent_transition if i == last_i else "cut"
        out.append(clip)
    return out


def renumber_clip_indices(scenes: list[dict]) -> None:
    """Renumber every clip's `clipIndex` sequentially, globally 1..N, in place.

    Must run exactly once, after all scenes/clips (including split ones) are
    built and before `apply_clip_durations` (spec: "clipIndex renumbered
    globally at exactly one point, before apply_clip_durations"). Downstream
    joins (direction_analysis.py) key on per-scene ordinal position, not the
    literal clipIndex value, so this is cosmetic/contract-preserving rather
    than load-bearing for those joins — but it keeps clipIndex sequential and
    dense after a scene gains clips from a split.
    """
    counter = 1
    for scene in scenes:
        for clip in scene.get("clips") or []:
            clip["clipIndex"] = counter
            counter += 1
