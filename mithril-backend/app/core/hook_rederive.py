"""Re-derive what depends on a scene's `hookType` after a manual edit (#945, epic #941).

`hookType` decides `sceneTier` (core = 8s clip floor) and, for a one-clip `opening_hook`,
the 5s pin (#943). A PD relabelling a scene in stage 35 must see both follow, using the
same rules the generation handler runs, never a second copy of them.

Only the edited scenes are re-derived. Every other scene keeps its stored tier and clip
lengths: the stored `estimatedDurationSeconds` is already snapped and rebalanced, so feeding
it back through `apply_clip_durations` as if it were the model's raw estimate moves clips
the PD never touched (a core 8s reads as "raw >= 8" and becomes 10s). An edited scene's
clips are clamped to the new tier's floor instead. If that puts the part over its target
(or over its stored total, when generation already left it over), clips step down the same
way generation does; time freed under the target stays unspent.

Stateless: takes the part's scenes as the editor holds them, returns only the derived
values (tiers, clip durations, budget). The caller merges them into its own copy and saves
through the normal edit path, so nothing here reads or writes Firestore.
"""

from app.core.clip_duration import (
    SEEDANCE_DURATIONS,
    SEEDANCE_MULTI_SHOT_DURATIONS,
    _budget_info,
    is_one_clip_opening_hook,
    rebalance_to_budget,
)
from app.core.scene_tier import derive_scene_tier

_MODEL_TIERS = ("standard", "filler")
_FLOOR = {"core": 8, "standard": 8, "filler": SEEDANCE_DURATIONS[0]}


def _clamp_to_tier(stored: object, tier: str, shot_count: int) -> int:
    """An edited scene's clip under its new tier: keep the stored length when it is on the
    grid and at or above the tier floor, else raise it to the floor. Never re-read as raw."""
    if shot_count >= 2:
        return stored if stored in SEEDANCE_MULTI_SHOT_DURATIONS else SEEDANCE_MULTI_SHOT_DURATIONS[0]
    floor = _FLOOR.get(tier, 8)
    if stored in SEEDANCE_DURATIONS and stored >= floor:
        return stored
    return floor


def rederive_hook_dependents(
    scenes: list[dict], target_seconds: int | None, changed_indexes: list[int]
) -> dict:
    """Return ``{"sceneTiers": [...], "clipDurations": [[...], ...], "budget": {...}}``.

    The stored `sceneTier` is `core` whenever hookType/scenePurpose said so, which hides
    the model's standard-vs-filler call. An edited scene that stops being core therefore
    falls back to `standard`; one that was already standard/filler keeps it.
    """
    changed = {i for i in changed_indexes if 0 <= i < len(scenes)}
    tiers: list[str] = []
    durations: list[list[int]] = []
    flat: list[int] = []
    flat_tiers: list[str] = []
    pinned: list[bool] = []

    for si, scene in enumerate(scenes):
        stored_tier = scene.get("sceneTier") or "standard"
        clips = [c for c in (scene.get("clips") or []) if isinstance(c, dict)]
        hook_pin = is_one_clip_opening_hook(scene)
        if si in changed:
            tier = derive_scene_tier(
                scene.get("hookType"), scene.get("scenePurpose"),
                stored_tier if stored_tier in _MODEL_TIERS else None,
            )
        else:
            tier = stored_tier
        scene_durations = []
        for clip in clips:
            split = bool(clip.get("clipSplit"))
            stored = clip.get("estimatedDurationSeconds")
            if si not in changed:
                dur = int(stored) if isinstance(stored, (int, float)) else _FLOOR.get(tier, 8)
            elif split or hook_pin:
                dur = SEEDANCE_DURATIONS[0]
            else:
                dur = _clamp_to_tier(stored, tier, int(clip.get("shotCount") or 1))
            scene_durations.append(dur)
            flat.append(dur)
            flat_tiers.append(tier)
            pinned.append(split or hook_pin)
        tiers.append(tier)
        durations.append(scene_durations)

    # Generation's undershoot step-up can itself end a few seconds over target, so the cap is
    # the target or the part as it stood, whichever is larger: an edit never makes the budget
    # worse, and never "fixes" an overshoot in scenes the PD didn't touch.
    stored_total = sum(
        int(c.get("estimatedDurationSeconds") or 0)
        for scene in scenes for c in (scene.get("clips") or []) if isinstance(c, dict)
    )
    if target_seconds is not None and sum(flat) > max(target_seconds, stored_total):
        # Overshoot only: step down lowest tier first, never a pinned clip. Undershoot is left
        # alone so an edit never inflates scenes the PD didn't touch.
        flat, _ = rebalance_to_budget(flat, flat_tiers, max(target_seconds, stored_total), pinned)
        it = iter(flat)
        durations = [[next(it) for _ in scene_durations] for scene_durations in durations]
    budget = _budget_info(sum(flat), target_seconds, flat, pinned)

    return {"sceneTiers": tiers, "clipDurations": durations, "budget": budget}
