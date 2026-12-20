"""Step 6 (video plan) with the beat allocation: shares, fill and trim by narrative importance. Pure.

Read only when ``rc4_beat_shot_allocation_enabled`` is on *and* the direction stored a ``beatAllocation`` (it was
directed with the allocation). Anything else keeps today's Step 6 exactly.

- **Shares.** Each direction shot asks for its scene's allocated seconds split equally among the scene's shots, instead
  of the script's estimate. A scene the allocation does not know keeps its script share.
- **Fill** (total below the target): one allowed length at a time to the shot furthest below its share; ties go to the
  more important shot. As ``rc3_video.fill_to_target``, which this replaces only with the allocation.
- **Trim** (total above the target): one allowed length at a time from the least important shot, then the one furthest
  above its share; never below its floor (the clip's shortest length, or what its spoken line needs), never a shot of
  the climax or resolution scenes, and never below the target (Step 6's own check, ``GENERATED_DURATION_INSUFFICIENT``,
  refuses a plan shorter than the target). What cannot be trimmed stays and is reported.
- **Planner** (``rc3_duration_planner_enabled``): each solver input gets a ``weight`` (its deviation from its share
  costs more for a more important shot, so the solver gives minor shots' seconds first) and, for a protected shot, a
  ``floorSec`` at its whole share, so the climax and resolution are never cut below what the plan gave them.

The final cut concatenates the clips with hard cuts, so the cut's length is the plan's total.
"""

from __future__ import annotations

import math
from typing import Any

# Solver weights by the shot's scene rank (story.IMPORTANCE_RANK); the protected scenes weigh most.
_WEIGHTS = {0: 1.0, 1: 1.5, 2: 2.0, 3: 3.0}
PROTECTED_WEIGHT = 4.0


def usable(record: Any) -> bool:
    """A stored allocation Step 6 can size from (a skipped one, e.g. too many scenes for the target, is not)."""
    return (isinstance(record, dict) and not record.get("skipped") and isinstance(record.get("scenes"), list)
            and bool(record["scenes"]))


def shot_roles(direction: dict[str, Any], record: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Per direction shot: its scene's rank, whether it is protected, and the scene's allocated seconds."""
    scenes = {s["sceneId"]: s for s in record.get("scenes") or []}
    out = {}
    for shot in direction.get("shots") or []:
        scene = scenes.get(shot.get("scene_id"))
        out[shot["shot_id"]] = {
            "rank": scene["rank"] if scene else 1,
            "protected": bool(scene and scene["protected"]),
            "climax": bool(scene and scene["climax"]),
            "known": scene is not None,
        }
    return out


def shares(script: dict[str, Any], direction: dict[str, Any], record: dict[str, Any],
           fallback: dict[str, float]) -> dict[str, float]:
    """Seconds each shot asks for: its scene's allocated seconds split equally (``fallback`` for unknown scenes)."""
    scenes = {s["sceneId"]: s for s in record.get("scenes") or []}
    count: dict[str, int] = {}
    for shot in direction.get("shots") or []:
        count[shot.get("scene_id")] = count.get(shot.get("scene_id"), 0) + 1
    out = {}
    for shot in direction.get("shots") or []:
        scene = scenes.get(shot.get("scene_id"))
        out[shot["shot_id"]] = (scene["seconds"] / count[shot.get("scene_id")] if scene
                                else fallback.get(shot["shot_id"], 0))
    return out


def fit(lengths: dict[str, int], share: dict[str, float], roles: dict[str, dict[str, Any]], target: Any,
        durations: list[int], floors: dict[str, int] | None = None) -> tuple[dict[str, int], dict[str, int],
                                                                        dict[str, int], list[str]]:
    """``(lengths, filled, trimmed, held)``: lengths brought to the target by importance.

    ``filled`` / ``trimmed``: each changed shot's length before. ``held``: shots that were over their share but could
    not be trimmed because they are protected (reported, never cut).
    """
    lengths = dict(lengths)
    filled: dict[str, int] = {}
    trimmed: dict[str, int] = {}
    if type(target) not in (int, float) or not math.isfinite(target) or target <= 0:
        return lengths, filled, trimmed, []
    order = list(lengths)
    grid = sorted(durations)
    longest, shortest = grid[-1], grid[0]
    floor = {sid: max(shortest, (floors or {}).get(sid, shortest)) for sid in order}

    def rank(sid: str) -> tuple[int, int]:
        role = roles.get(sid) or {}
        return (1 if role.get("protected") else 0, int(role.get("rank", 1)))

    while sum(lengths.values()) < target:
        open_ = [sid for sid in order if lengths[sid] < longest]
        if not open_:
            break
        pick = max(open_, key=lambda sid: (share.get(sid, 0) - lengths[sid], rank(sid), -order.index(sid)))
        filled.setdefault(pick, lengths[pick])
        lengths[pick] = min(g for g in grid if g > lengths[pick])
    while sum(lengths.values()) > target:
        total = sum(lengths.values())
        cands = []
        for sid in order:
            role = roles.get(sid) or {}
            lower = [g for g in grid if g < lengths[sid] and g >= floor[sid]]
            if role.get("protected") or not lower or total - (lengths[sid] - max(lower)) < target:
                continue
            cands.append((sid, max(lower)))
        if not cands:
            break
        # Minor before major, then the shot furthest above its share, then the later shot.
        sid, step = min(cands, key=lambda c: (rank(c[0]), -(lengths[c[0]] - share.get(c[0], 0)),
                                             -order.index(c[0])))
        trimmed.setdefault(sid, lengths[sid])
        lengths[sid] = step
    held = [sid for sid in order if (roles.get(sid) or {}).get("protected") and lengths[sid] > share.get(sid, 0) + 1
            and sum(lengths.values()) > target]
    return lengths, filled, trimmed, held


def weigh_needs(needs: list[dict[str, Any]], roles: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """The duration planner's inputs with a ``weight`` per shot and a ``floorSec`` for protected shots."""
    out = []
    for need in needs:
        role = roles.get(need["shotId"]) or {}
        weighted = {**need, "weight": PROTECTED_WEIGHT if role.get("protected")
                    else _WEIGHTS.get(int(role.get("rank", 1)), 1.5)}
        if role.get("protected") and need.get("desiredSec"):
            weighted["floorSec"] = int(math.floor(float(need["desiredSec"])))
        out.append(weighted)
    return out


def speech_floors(measured: dict[str, dict[str, Any]], durations: list[int], stretch_max: float | None,
                  minimums: dict[str, int] | None = None, direction: dict[str, Any] | None = None,
                  script: dict[str, Any] | None = None, action_time: bool = False) -> dict[str, int]:
    """Per shot, the shortest allowed length its spoken line needs, so a trim never cuts a line.

    - a measured line: the shortest length it fits with lip sync (``rc3_dialogue.fits_duration``);
    - the #1030 dialogue minimum (``minimums``);
    - with ``direction`` and ``script``: every dialogue shot's need as the duration planner reads it
      (``rc3_duration.needs``: the measured line where there is one, else an estimate from the text, plus onset and
      tail), so a line nobody measured (speech timing off) is still floored on its estimate.
    The largest of them wins; a need past the longest length floors at the longest.
    """
    from app.core import rc3_dialogue, rc3_duration

    grid = sorted(durations)
    stretch = stretch_max if stretch_max is not None else rc3_dialogue.STRETCH_MAX
    floors = dict(minimums or {})
    if direction is not None and script is not None:
        for need in rc3_duration.needs(direction, script, measured or None, None, stretch_max=stretch_max,
                                       action_time=action_time):
            if need["kind"] != "dialogue":
                continue
            length = next((d for d in grid if d >= need["needSec"]), grid[-1])
            floors[need["shotId"]] = max(floors.get(need["shotId"], 0), length)
    for sid, line in (measured or {}).items():
        seconds = (line or {}).get("lineSec")
        if not seconds:
            continue
        need = next((d for d in grid if rc3_dialogue.fits_duration(seconds, d, stretch)), grid[-1])
        floors[sid] = max(floors.get(sid, 0), need)
    return floors


def fit_record(before_total: int, lengths: dict[str, int], target: Any, filled: dict[str, int],
               trimmed: dict[str, int], held: list[str], roles: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The ``beatFit`` field of the plan doc."""
    from app.core import rc3_duration

    total = sum(lengths.values())
    tolerance = rc3_duration.tolerance(float(target)) if type(target) in (int, float) and target > 0 else None
    return {
        "targetSec": target,
        "beforeSec": before_total,
        "totalSec": total,
        "deltaSec": (total - target) if tolerance is not None else None,
        "toleranceSec": tolerance,
        "withinTolerance": tolerance is not None and abs(total - target) <= tolerance,
        "filled": filled,
        "trimmed": trimmed,
        "protectedShots": [sid for sid, r in roles.items() if r.get("protected")],
        "protectedOverShare": held,
    }
