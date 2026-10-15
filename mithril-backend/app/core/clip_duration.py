"""Deterministic clip-duration assignment + budget rebalancing (Seedance 2.0).

Assigns every adapted clip an `estimatedDurationSeconds` drawn strictly from the
Seedance 2.0 generation grid (5 / 8 / 10 s), then rebalances the whole sequence
toward the project's target duration. Runs in the story-adaptation handler,
where `sceneTier` and the target budget are both known.

Design decisions (locked with PD):
- Grid is Seedance-only: {5, 8, 10}. No other values may be emitted.
- Tier is the floor: `core`/`standard` clips never drop below 8s; `filler`
  floors at 5s. Beat/dialogue need (carried by the model's raw estimate, which
  already reflects the dialogue it saw) can push a clip UP the grid, never below
  its tier floor.
- Action-vs-emotional beat is read from the model's raw estimate as a proxy
  (no beat-type enum exists): a higher raw estimate skews toward 10s.
- Budget rebalancing is deterministic (never an LLM instruction): overshoot
  steps clips down 10->8 then 8->5, lowest tier first; `core` clips are only
  touched as a last resort once every non-core clip is exhausted.

Pure functions only — no I/O, no LLM calls. Mirrors the style of
`camera_choreography.py`.
"""

SEEDANCE_DURATIONS: tuple[int, ...] = (5, 8, 10)
# #667: multi-shot grid slots, reachable only via an explicit shot_count from
# stage 05 (never from the tier/raw heuristic below). 15 (3-shot) is on the
# grid but not yet assignable — capped at 2 shots per #668 until identity
# drift across a cut is measured.
SEEDANCE_MULTI_SHOT_DURATIONS: tuple[int, ...] = (12, 15)
_SHOT_COUNT_TO_DURATION: dict[int, int] = {2: 12, 3: 15}
CORE_TIER = "core"
_VALID_TIERS = ("core", "standard", "filler")


def assign_clip_duration(tier: str | None, raw: object, shot_count: int = 1) -> int:
    """Snap one clip to the Seedance grid from its sceneTier + raw model estimate.

    ``raw`` is the model's `estimated_duration_seconds` (its holistic beat +
    dialogue judgment). Tier sets the floor; ``raw`` can promote a clip upward.

    ``shot_count`` (>=2) bypasses the tier/raw heuristic entirely and pins the
    clip to its multi-shot grid slot (12s for 2 shots) — a multi-shot clip
    needs the extra runtime regardless of tier. Capped at 2; a shot_count of 3
    is treated as 2 until the 3-shot slot is unlocked (see #668).
    """
    if shot_count >= 2:
        return _SHOT_COUNT_TO_DURATION[min(shot_count, 2)]

    try:
        raw_val = float(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raw_val = 5.0

    if tier == "filler":
        if raw_val >= 9:
            return 10
        if raw_val >= 6:
            return 8
        return 5
    if tier == CORE_TIER:
        # Core floors at 8; reaches 10 readily (action/impact beats).
        return 10 if raw_val >= 8 else 8
    # standard (and any unrecognized tier): floor 8, only long beats hit 10.
    return 10 if raw_val >= 9 else 8


def snap_to_grid(seconds: object, shot_count: int = 1) -> int:
    """Snap any numeric value to the nearest Seedance grid duration (5/8/10).

    Ties break toward the shorter duration. Non-numeric input falls back to the
    grid's default middle value (8). Used as a deterministic safety net on
    storyboard output, including the trailer path which authors durations
    directly (no upstream `assign_clip_duration`).

    ``shot_count`` (>=2) snaps against the multi-shot grid (12/15) instead.
    Without it this safety net would clamp a 12s multi-shot clip assigned at
    stage 05 back down to 10s at stage 06, re-creating the very compression the
    multi-shot slots exist to prevent (#667/#668). Defaults to 1 so the trailer
    path and every legacy caller keep the single-shot grid unchanged.
    """
    try:
        val = float(seconds)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return _SHOT_COUNT_TO_DURATION[min(shot_count, 2)] if shot_count >= 2 else 8
    grid = SEEDANCE_MULTI_SHOT_DURATIONS if shot_count >= 2 else SEEDANCE_DURATIONS
    return min(grid, key=lambda g: (abs(g - val), g))


def parse_target_seconds(target_duration: str | None) -> int | None:
    """Parse a target-duration string into total seconds.

    Accepts "MM:SS", Korean "N분"/"N분 M초"/"N초", or a bare number (seconds).
    Returns None when nothing parseable is found.
    """
    if not target_duration:
        return None
    t = str(target_duration).strip()
    if not t:
        return None

    # "MM:SS"
    if ":" in t:
        parts = t.split(":")
        try:
            minutes = int(parts[0])
            seconds = int(parts[1]) if len(parts) > 1 and parts[1] != "" else 0
            return minutes * 60 + seconds
        except ValueError:
            return None

    # Korean "N분 M초" / "N분" / "N초"
    total = 0
    matched = False
    if "분" in t:
        try:
            total += int(t.split("분")[0].strip()) * 60
            matched = True
        except ValueError:
            pass
    if "초" in t:
        seg = t.split("분")[-1] if "분" in t else t
        digits = "".join(ch for ch in seg.split("초")[0] if ch.isdigit())
        if digits:
            total += int(digits)
            matched = True
    if matched:
        return total

    # Bare number = seconds.
    try:
        return int(float(t))
    except ValueError:
        return None


def _eff_tier(tier: str) -> str:
    return tier if tier in _VALID_TIERS else "standard"


def _reduction_order(tiers: list[str], split_flags: list[bool] | None = None) -> list[tuple[int, int, int]]:
    """Ordered (index, step_from, step_to) reduction candidates.

    Priority: exhaust ALL non-core reductions (both 10->8 and 8->5) before
    touching any core clip — core is a genuine last resort, not merely lowest
    priority within each step. Within that, step 10->8 before 8->5, and filler
    before standard. Ties broken by clip index.

    ``split_flags[i]`` True excludes clip i entirely (#687 — a clip split
    because its beat is short is pinned at the grid floor, not a budget lever).
    """
    order: list[tuple[int, int, int]] = []
    for is_core in (False, True):
        for step_from, step_to in ((10, 8), (8, 5)):
            groups = ((CORE_TIER,),) if is_core else (("filler",), ("standard",))
            for group in groups:
                for i, tier in enumerate(tiers):
                    if split_flags and split_flags[i]:
                        continue
                    if _eff_tier(tier) in group:
                        order.append((i, step_from, step_to))
    return order


def _increase_index(
    durations: list[int],
    tiers: list[str],
    step_from: int,
    split_flags: list[bool] | None = None,
) -> int | None:
    """Pick the next non-core clip to step up from ``step_from``, lowest tier
    first. Core is never stepped up (preserve its authored value).

    ``split_flags[i]`` True excludes clip i (#687 — see `_reduction_order`);
    without this a split clip pinned at the 5s floor is eligible to be
    inflated to 8s automatically, exactly backwards from its intent.
    """
    for group in (("filler",), ("standard",)):
        for i, (d, tier) in enumerate(zip(durations, tiers)):
            if split_flags and split_flags[i]:
                continue
            eff_tier = tier if tier in _VALID_TIERS else "standard"
            if d == step_from and eff_tier in group:
                return i
    return None


def _budget_info(
    total: int, target_seconds: int | None, durations: list[int], split_flags: list[bool] | None,
) -> dict:
    """#708 (C.6): target_duration is advisory, not a guarantee — split clips are
    pinned at the grid floor and excluded from rebalancing in both directions, so
    a split-heavy episode can leave the sequence over target with no lever left
    to pull. This is what lets the caller record and WARN on that honestly
    instead of the job completing silently over budget.
    """
    pinned = sum(d for d, is_split in zip(durations, split_flags or []) if is_split)
    return {
        "targetDurationSeconds": target_seconds,
        "totalDurationSeconds": total,
        "budgetOvershoot": max(0, total - target_seconds) if target_seconds is not None else 0,
        "pinnedDurationSeconds": pinned,
        "converged": target_seconds is None or total <= target_seconds,
    }


def rebalance_to_budget(
    durations: list[int],
    tiers: list[str],
    target_seconds: int | None,
    split_flags: list[bool] | None = None,
) -> tuple[list[int], dict]:
    """Adjust grid-snapped durations toward ``target_seconds``.

    Overshoot: step down 10->8 across the sequence, then 8->5, lowest tier
    first, core last. Undershoot: step up non-core 5->8 then 8->10, lowest tier
    first, core untouched. Values stay on the grid throughout. Deterministic:
    ties broken by clip index. No-op when target is None or clips is empty.

    Multi-shot clips (12/15, see #667) are pinned: the step tables only match
    d[idx] == 10/8/5, so a 12s or 15s clip is never a candidate for either
    reduction or increase and always survives rebalancing untouched.

    Split clips (#687, ``split_flags[i]`` True) are pinned explicitly: they sit
    at 5s (the grid floor) precisely because their beat is short, so they must
    never be a reduction OR increase candidate. Overshoot/undershoot correction
    comes entirely from non-split clips.

    Returns ``(durations, budget_info)`` (#708) — ``budget_info`` records
    ``targetDurationSeconds``/``totalDurationSeconds``/``budgetOvershoot`` and
    whether the pass converged, so a run that finishes over budget (all
    non-split clips exhausted while split clips hold the rest pinned) is
    visible to the caller rather than completing silently.
    """
    if target_seconds is None or not durations:
        return list(durations), _budget_info(sum(durations), target_seconds, durations, split_flags)

    d = list(durations)
    total = sum(d)

    if total > target_seconds:
        for idx, step_from, step_to in _reduction_order(tiers, split_flags):
            if total <= target_seconds:
                break
            if d[idx] == step_from:
                total -= step_from - step_to
                d[idx] = step_to
    elif total < target_seconds:
        for step_from, step_to in ((5, 8), (8, 10)):
            while total < target_seconds:
                idx = _increase_index(d, tiers, step_from, split_flags)
                if idx is None:
                    break
                total += step_to - d[idx]
                d[idx] = step_to

    return d, _budget_info(total, target_seconds, d, split_flags)


def _is_one_clip_opening_hook(scene: dict) -> bool:
    """#943: the animation hook is a single flash-forward clip in the first ~10% of the
    video. Its `opening_hook` scene derives as core (8s floor), which would spend a third
    of a 30s budget on it, so it is pinned at the 5s floor like a split clip instead. A
    multi-shot hook clip keeps its multi-shot slot."""
    clips = scene.get("clips") or []
    return (
        scene.get("hookType") == "opening_hook"
        and len(clips) == 1
        and int(clips[0].get("shotCount") or 1) < 2
    )


def apply_clip_durations(
    adapted_scenes: list[dict],
    target_duration: str | None,
) -> dict:
    """Assign every clip a Seedance-grid duration, then rebalance to budget.

    Mutates each clip's `estimatedDurationSeconds` in place. sceneTier is read
    from the scene (already derived by `_derive_scene_tier`). Fail-soft: scenes/
    clips without a tier default to "standard".

    Clips carrying `clipSplit` (#687 — produced by a subject-change split, see
    `app/core/clip_splitting.py`) skip the tier/raw heuristic entirely and are
    pinned at the grid floor (5s) — the split exists because the beat is short,
    so it must survive `rebalance_to_budget` untouched in either direction. The
    one-clip opening hook (#943) is pinned the same way.

    Returns the budget-convergence dict from `rebalance_to_budget` (#708) —
    ``{"targetDurationSeconds": None, "totalDurationSeconds": 0, "budgetOvershoot": 0,
    "pinnedDurationSeconds": 0, "converged": True}`` when there are no clips.
    """
    durations: list[int] = []
    tiers: list[str] = []
    split_flags: list[bool] = []
    clips_ref: list[dict] = []

    for scene in adapted_scenes:
        tier = scene.get("sceneTier") or "standard"
        hook_clip = _is_one_clip_opening_hook(scene)
        for clip in scene.get("clips") or []:
            is_split = bool(clip.get("clipSplit")) or hook_clip
            if is_split:
                dur = SEEDANCE_DURATIONS[0]  # 5s floor — never derived, never rebalanced.
            else:
                shot_count = int(clip.get("shotCount") or 1)
                dur = assign_clip_duration(tier, clip.get("estimatedDurationSeconds", 5), shot_count)
            clip["estimatedDurationSeconds"] = dur
            durations.append(dur)
            tiers.append(tier)
            split_flags.append(is_split)
            clips_ref.append(clip)

    if not clips_ref:
        return _budget_info(0, parse_target_seconds(target_duration), [], [])

    target = parse_target_seconds(target_duration)
    balanced, budget_info = rebalance_to_budget(durations, tiers, target, split_flags)
    for clip, dur in zip(clips_ref, balanced):
        clip["estimatedDurationSeconds"] = dur

    return budget_info
