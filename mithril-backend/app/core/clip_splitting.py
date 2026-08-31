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

# #705 (epic #686): _MAX_SHOTS did two unrelated jobs — one generation's internal
# cut vs. independent per-shot generations — replaced with two caps.
_MAX_MULTI_SHOTS = 2  # same-subject multi-shot path; #668 internal-cut drift unmeasured.
_MAX_SPLIT_SHOTS = 5  # independent generations, own reference image each; a cost bound (#701).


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


def any_subjects_differ(shots: list[dict]) -> bool:
    """True when any consecutive pair of shots declares differing subjects.

    #705: `subjects_differ(shots[0], shots[1])` alone misses a third shot whose
    subject differs from both anchors (e.g. [dragon, dragon, Luan] returns False
    on the fixed-index check) and silently falls into the multi-shot branch.
    """
    return any(subjects_differ(a, b) for a, b in zip(shots, shots[1:]))


def cap_shots(shots: list[dict] | None, max_shots: int) -> list[dict]:
    """Cap at the caller-supplied max and drop non-dict entries defensively."""
    if not isinstance(shots, list):
        return []
    return [s for s in shots if isinstance(s, dict)][:max_shots]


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


def scene_id(scene_index: int) -> str:
    """`S01`-style scene id, keyed on position in `adaptedScenes`.

    Shared with the Episode Video Script projection (`app.core.episode_video_script`),
    which joins to shot-plan entries by this exact string — keep it single-sourced here.
    """
    return f"S{scene_index + 1:02d}"


def build_shot_plan(scenes: list[dict]) -> list[dict]:
    """#705 (C.1): persist the shot structure `expand_clip_shots` otherwise discards.

    #808: one entry per scene that owns any clip, shots ordered by clipIndex —
    was one entry per scene owning *split* clips (`clipSplit: True`). Shot ids are
    the human-facing handle ("regenerate S03-02"), and gating them on the split
    path left almost every clip without one, since `CLIP_SPLITTING_ENABLED`
    defaults OFF. Every clip is now one shot regardless of how it was produced:
    its own shotType/action/transitionOut/estimatedDurationSeconds are the shot's
    data with nothing extra to track. The multi-shot path (#667/#668) still keeps
    its sub-shot breakdown internal to one clip; not persisted here, so a
    `shotCount: 2` clip is one shot-plan entry, not two.

    Numbering is positional over all of the scene's clips. For a scene whose clips
    are all split (the common case — splitting is decided per clip and a scene that
    splits usually splits throughout) the ids are unchanged. For a *mixed* scene
    holding both split and unsplit clips, split clips that sit after an unsplit one
    shift: previously `S03-01, S03-02` counting only the split clips, now numbered
    by full-clip position. Deliberate — the id must address the clip a person sees.

    Call after `apply_clip_durations` so `durationSec` is authoritative, and
    after `renumber_clip_indices` so shotId ordering is stable.
    """
    plan: list[dict] = []
    for scene_idx, scene in enumerate(scenes):
        clips = [c for c in (scene.get("clips") or []) if isinstance(c, dict)]
        if not clips:
            continue
        sid = scene_id(scene_idx)
        shots = [
            {
                "shotId": f"{sid}-{i + 1:02d}",
                "size": clip.get("shotType"),
                "durationSec": clip.get("estimatedDurationSeconds"),
                "content": clip.get("action"),
                "transitionOut": clip.get("transitionOut"),
            }
            for i, clip in enumerate(clips)
        ]
        plan.append({"sceneId": sid, "shots": shots})
    return plan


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
