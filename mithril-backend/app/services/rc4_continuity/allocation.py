"""Beat-weighted shot allocation (``rc4_beat_shot_allocation_enabled``): the chosen duration shapes Direction. Pure.

**Before.** Direction was told one flat rule: about ``target / 5`` shots (``rc3_shot_budget``), and every scene got its
script estimate split equally among its shots. A minor beat and the climax cost the same.

**Here.** The narrative plan gives every on-screen beat its seconds by importance (Stream B; e.g. for 60 s: setup 8,
inciting incident 8, rising action 14, climax 20, resolution 10, adapted to each story). This module turns those seconds
into a production plan per script scene:

1. Each beat's seconds go to the script scene it lands in (``story.map_beats``), split by the scenes' estimates when a
   beat spans several. A script scene with no plan beat keeps the shortest clip.
2. Whole seconds per scene by largest remainder, so the scenes add up to the budget exactly. A scene below the
   shortest clip is raised to it; the seconds come from the least important unprotected scene first, never from the
   climax or the resolution while another scene can give.
3. Shots per scene: the scene's seconds over a preferred shot length (5 s; 6 s for the resolution, which lingers; 4 s
   for a scene of minor beats only, which moves quickly), bounded so every shot is a clip length the video provider
   allows, with at least two shots (action and reaction) for the climax when its seconds allow. The episode's count is
   then kept inside the existing budget range (``rc3_shot_budget.shot_budget``) by taking shots from the least
   important scenes first, or giving them to the most important.
4. Shot lengths: the scene's seconds split as evenly as allowed clip lengths permit; a spare second goes to the shot
   that carries the scene's most important beat.
5. Per shot, what happened before, what happens now, what comes next and why the shot is needed, from the plan's beats,
   causal dependencies, pay-offs and knowledge changes, plus the climax marker.

**Clip lengths, transitions, tolerance.** Seedance takes any whole second from 4 to 15 s; the plan uses 4 to 10 s (the
tested range, ``rc3_duration.TESTED_MAX``, and the Step 6 grid without the planner), so every planned shot is a length
both Step 6 paths accept. The final cut concatenates whole clips with hard cuts (``video_cut.build_cut_plan``: concat,
no cross-fade; fades sit inside a clip), so a transition costs 0 s; ``overhead_sec`` takes any fixed overhead (none
today). The platform tolerance is ``max(3 s, 10 %)`` of the target (``rc3_duration.tolerance``, the export check's
``tolerance_sec``); the allocation aims for the target exactly and records the delta.
"""

from __future__ import annotations

import math
from typing import Any

from app.core import rc3_duration
from app.prompts.rc3_shot_budget import BUDGET_REQUEST_DURATIONS_SEC, shot_budget
from app.services.rc4_continuity import story
from app.services.rc4_continuity.story import OnScreenBeat

VERSION = "rc4.beat_alloc.v1"
TRANSITION_KIND = "cut"
TRANSITION_OVERHEAD_SEC = 0.0  # a hard cut: the cut concatenates whole clips
PREFERRED_SHOT_SEC = 5
RESOLUTION_SHOT_SEC = 6
MINOR_SHOT_SEC = 4
CLIMAX_MIN_SHOTS = 2
SKIPPED_TOO_MANY_SCENES = "TOO_MANY_SCENES_FOR_TARGET"
UNMAPPED_RANK = 1  # a script scene no plan beat lands in counts as supporting

_ROLE_WHY = {
    "setup": "introduces who, where and what is at stake",
    "inciting_incident": "starts the conflict",
    "rising_action": "raises the stakes",
    "turning_point": "turns the story",
    "climax": "is the decisive moment",
    "falling_action": "shows what the climax changed",
    "resolution": "closes the story",
}


def clip_grid(durations: list[int] | None) -> list[int]:
    """The clip lengths a planned shot may take: the provider's allowed lengths within 4–10 s."""
    grid = sorted({int(d) for d in (durations or BUDGET_REQUEST_DURATIONS_SEC)
                   if rc3_duration.RENDER_MIN <= int(d) <= rc3_duration.TESTED_MAX})
    return grid or list(BUDGET_REQUEST_DURATIONS_SEC)


def _split(seconds: int, count: int, grid: list[int]) -> list[int]:
    """``count`` allowed lengths adding up to ``seconds``, as even as possible (closest sum when none is exact)."""
    base, extra = divmod(seconds, count)
    even = [base + 1] * extra + [base] * (count - extra)
    if all(length in grid for length in even):
        return even
    # A grid with gaps (5/8/10): the closest reachable sum, then the smallest spread.
    best: dict[int, list[int]] = {0: []}
    for _ in range(count):
        nxt: dict[int, list[int]] = {}
        for total, lengths in best.items():
            for length in grid:
                key, cand = total + length, sorted([*lengths, length], reverse=True)
                if key not in nxt or (cand[0] - cand[-1]) < (nxt[key][0] - nxt[key][-1]):
                    nxt[key] = cand
        best = nxt
    total = min(best, key=lambda t: (abs(t - seconds), t))
    return best[total]


def _preferred(scene: dict[str, Any]) -> int:
    if "resolution" in scene["roles"] and not scene["climax"]:
        return RESOLUTION_SHOT_SEC
    if scene["beats"] and scene["rank"] == 0:
        return MINOR_SHOT_SEC
    return PREFERRED_SHOT_SEC


def _whole_seconds(scenes: list[dict[str, Any]], budget: int, low: int) -> None:
    """``seconds`` per scene: whole, at least ``low``, adding up to ``budget`` when the budget allows."""
    floor_total = low * len(scenes)
    if budget <= floor_total:
        for scene in scenes:
            scene["seconds"] = low
        return
    mapped = [s for s in scenes if s["raw"] > 0]
    avail = budget - low * (len(scenes) - len(mapped))
    raw_total = sum(s["raw"] for s in mapped)
    for scene in scenes:
        scene["want"] = scene["raw"] * avail / raw_total if scene["raw"] > 0 and raw_total > 0 else float(low)
        scene["seconds"] = math.floor(scene["want"])
    left = budget - sum(s["seconds"] for s in scenes)
    order = sorted(range(len(scenes)), key=lambda i: (-(scenes[i]["want"] - scenes[i]["seconds"]),
                                                      -scenes[i]["rank"], i))
    for i in order[:max(0, left)]:
        scenes[i]["seconds"] += 1
    deficit = 0
    for scene in scenes:
        if scene["seconds"] < low:
            deficit += low - scene["seconds"]
            scene["seconds"] = low
    while deficit > 0:
        donors = [i for i, s in enumerate(scenes) if s["seconds"] > low]
        if not donors:
            break
        # Minor before major; the climax and the resolution only when nothing else can give.
        pick = min(donors, key=lambda i: (scenes[i]["protected"], scenes[i]["rank"],
                                          -(scenes[i]["seconds"] - scenes[i]["want"]), -i))
        scenes[pick]["seconds"] -= 1
        deficit -= 1


def _shot_counts(scenes: list[dict[str, Any]], grid: list[int], target: float) -> None:
    low, high = grid[0], grid[-1]
    budget = shot_budget(target)
    for scene in scenes:
        seconds = scene["seconds"]
        least, most = max(1, math.ceil(seconds / high)), max(1, seconds // low)
        scene["shots"] = min(max(round(seconds / _preferred(scene)), least), most)
        scene["least"], scene["most"] = least, most
    for scene in scenes:
        # The climax's second shot (action and reaction) only while the episode stays within the budget's high.
        extra = CLIMAX_MIN_SHOTS - scene["least"]
        room = budget is None or sum(s["least"] for s in scenes) + extra <= budget[1]
        if scene["climax"] and extra > 0 and scene["most"] >= CLIMAX_MIN_SHOTS and room:
            scene["least"] = CLIMAX_MIN_SHOTS
            scene["shots"] = max(scene["shots"], CLIMAX_MIN_SHOTS)
    if budget is None:
        return
    lowest, highest = budget
    while sum(s["shots"] for s in scenes) > highest:
        open_ = [i for i, s in enumerate(scenes) if s["shots"] > s["least"]]
        if not open_:
            break
        pick = min(open_, key=lambda i: (scenes[i]["protected"], scenes[i]["rank"], -scenes[i]["shots"], -i))
        scenes[pick]["shots"] -= 1
    while sum(s["shots"] for s in scenes) < lowest:
        open_ = [i for i, s in enumerate(scenes) if s["shots"] < s["most"]]
        if not open_:
            break
        pick = max(open_, key=lambda i: (scenes[i]["protected"], scenes[i]["rank"],
                                         scenes[i]["seconds"] / scenes[i]["shots"], -i))
        scenes[pick]["shots"] += 1


def _rebalance(scenes: list[dict[str, Any]], budget: int, grid: list[int]) -> None:
    """With a grid that has gaps (5/8/10) a scene's split can miss its seconds; move the misses onto other scenes until
    the episode is as close to the budget as the grid allows. A contiguous grid is already exact (nothing moves)."""
    for _ in range(4 * len(scenes)):
        total = sum(sum(s["shot_lengths"]) for s in scenes)
        if total == budget:
            return
        best = None
        for i, scene in enumerate(scenes):
            current = sum(scene["shot_lengths"])
            for want in range(current - grid[-1], current + grid[-1] + 1):
                if want <= 0 or want == current:
                    continue
                cand = _split(want, scene["shots"], grid)
                new_total = total - current + sum(cand)
                gain = abs(total - budget) - abs(new_total - budget)
                if gain <= 0:
                    continue
                # Minor scenes change first; the climax and resolution last.
                key = (gain, -scene["protected"], -scene["rank"], -i)
                if best is None or key > best[0]:
                    best = (key, i, cand)
        if best is None:
            return
        scenes[best[1]]["shot_lengths"] = best[2]


def _slot_beats(scene: dict[str, Any], lengths: list[int]) -> list[list[OnScreenBeat]]:
    """The scene's beats each shot carries: beats laid over the shots by their seconds; a long beat spans shots."""
    beats: list[tuple[OnScreenBeat, float]] = scene["beats"]
    if not beats:
        return [[] for _ in lengths]
    total_b = sum(sec for _, sec in beats) or 1.0
    scale = sum(lengths) / total_b
    spans, cursor = [], 0.0
    for beat, sec in beats:
        spans.append((beat, cursor, cursor + sec * scale))
        cursor += sec * scale
    out, start = [], 0.0
    for length in lengths:
        end = start + length
        overlap = [b for b, a, z in spans if min(z, end) - max(a, start) >= 0.5]
        if not overlap:
            mid = (start + end) / 2
            overlap = [min(spans, key=lambda s: abs((s[1] + s[2]) / 2 - mid))[0]]
        # A compressed moment is one moment on screen: its members in this scene travel together (a member with 0 s
        # never overlaps a shot on its own).
        groups = {bid for b in overlap for bid in b.group}
        overlap = [b for b, _, _ in spans if b in overlap or b.beat_id in groups]
        out.append(overlap)
        start = end
    return out


def _why(beats: list[OnScreenBeat], held: bool, lookup: dict[str, OnScreenBeat], dependents: dict[str, list[str]],
         names: dict[str, str], climax: Any) -> str:
    if not beats:
        return "carries the script scene between the story's beats"
    reasons: list[str] = []
    for beat in beats:
        if beat.climax:
            reasons.append(f"the climax ({story._attr(climax, 'kind')}): {story._attr(climax, 'reason') or beat.event}")
        targets = [lookup[t] for t in beat.pays_off if t in lookup]
        if targets:
            reasons.append(f"pays off: {targets[0].event}")
        for who, fact in beat.knowledge_changes:
            reasons.append(f"{names.get(who, who)} learns: {fact}")
        later = [lookup[d] for d in dependents.get(beat.beat_id, []) if d in lookup]
        if later and not targets:
            reasons.append(f"sets up: {later[0].event}")
        if not reasons:
            reasons.append(f"{beat.role.replace('_', ' ')}: {_ROLE_WHY.get(beat.role, 'moves the story on')}")
    text = "; ".join(dict.fromkeys(reasons[:3]))
    if held:
        lead = beats[0]
        text = f"holds on a {lead.importance} moment from a second angle or in a reaction; " + text
    return text


def allocate(plan: Any, script: dict[str, Any] | None, target_sec: Any, durations: list[int] | None = None,
             beat_scenes: dict[str, list[str]] | None = None, overhead_sec: float = 0.0) -> dict[str, Any] | None:
    """The allocation record for a run, or None (no usable target, script scene or on-screen beat): today's budget."""
    if not story.valid_target(target_sec):
        return None
    scenes_in = story.script_scenes(script)
    if not scenes_in:
        return None
    transitions = TRANSITION_OVERHEAD_SEC * max(0, len(scenes_in) - 1)
    budget = int(round(float(target_sec) - overhead_sec - transitions))
    beats = story.on_screen_beats(plan, budget)
    if not beats:
        return None
    grid = clip_grid(durations)
    if len(scenes_in) * grid[0] > budget:
        # Every scene needs at least one shot of the shortest clip, so no allocation can reach the target: today's
        # flat budget is kept, and the reason is recorded.
        return {"version": VERSION, "skipped": SKIPPED_TOO_MANY_SCENES, "targetSec": target_sec,
                "sceneCount": len(scenes_in), "minClipSec": grid[0], "neededSec": len(scenes_in) * grid[0]}
    mapped_by = story.map_beats(plan, beats, script, beat_scenes)
    estimate = {s["scene_id"]: max(float(s.get("estimated_duration_sec") or 0), 0.0) or 1.0 for s in scenes_in}
    scenes = [{"scene_id": s["scene_id"], "purpose": s.get("purpose") or "", "raw": 0.0, "beats": [],
               "rank": UNMAPPED_RANK, "protected": False, "climax": False, "roles": []} for s in scenes_in]
    by_id = {s["scene_id"]: s for s in scenes}
    for beat in beats:
        weight = sum(estimate[sid] for sid in beat.scene_ids) or 1.0
        for sid in beat.scene_ids:
            share = beat.seconds * estimate[sid] / weight
            scene = by_id[sid]
            scene["raw"] += share
            scene["beats"].append((beat, share))
    for scene in scenes:
        if scene["beats"]:
            scene["beats"].sort(key=lambda pair: pair[0].index)
            scene["rank"] = max(b.rank for b, _ in scene["beats"])
            scene["protected"] = any(b.protected for b, _ in scene["beats"])
            scene["climax"] = any(b.climax for b, _ in scene["beats"])
            scene["roles"] = list(dict.fromkeys(b.role for b, _ in scene["beats"]))
    _whole_seconds(scenes, budget, grid[0])
    _shot_counts(scenes, grid, float(target_sec))

    lookup = {b.beat_id: b for b in beats}
    dependents: dict[str, list[str]] = {}
    for beat in beats:
        for dep in beat.causal_dependencies:
            dependents.setdefault(dep, []).append(beat.beat_id)
    names = story.character_names(plan)
    climax = story._attr(plan, "climax")
    for scene in scenes:
        scene["shot_lengths"] = _split(scene["seconds"], scene["shots"], grid)
    _rebalance(scenes, budget, grid)
    slots: list[dict[str, Any]] = []
    for scene in scenes:
        lengths = scene["shot_lengths"]
        carried = _slot_beats(scene, lengths)
        top = max(range(len(lengths)), key=lambda i: (max((b.rank for b in carried[i]), default=-1), -i))
        base = min(lengths)
        if lengths.count(base) != len(lengths) and lengths[top] == base:
            # The spare second goes to the shot with the scene's most important beat.
            spare = next(i for i, length in enumerate(lengths) if length > base)
            lengths[spare], lengths[top] = lengths[top], lengths[spare]
        scene["shot_lengths"] = lengths
        scene["seconds"] = sum(lengths)
        for i, (length, carry) in enumerate(zip(lengths, carried, strict=True)):
            # A shot whose beats all began in the shot before holds on them; otherwise its reason is its new beats.
            earlier = set(slots[-1]["beatIds"]) if i > 0 else set()
            fresh = [b for b in carry if b.beat_id not in earlier]
            held = bool(carry) and not fresh
            slots.append({
                "slot": f"{scene['scene_id']}.{i + 1}", "sceneId": scene["scene_id"], "seconds": length,
                "beatIds": [b.beat_id for b in carry],
                "now": "; ".join(dict.fromkeys(b.compression or b.event for b in carry)) or scene["purpose"],
                "why": _why(fresh or carry, held, lookup, dependents, names, climax),
                "climax": any(b.climax for b in carry),
            })
    for i, slot in enumerate(slots):
        slot["before"] = slots[i - 1]["now"] if i else "the episode opens"
        slot["next"] = slots[i + 1]["now"] if i + 1 < len(slots) else "the episode ends"
        slot["transitionIn"] = TRANSITION_KIND

    total = sum(s["seconds"] for s in scenes) + overhead_sec + transitions
    tolerance = rc3_duration.tolerance(float(target_sec))
    delta = round(total - float(target_sec), 2)
    verdict = "fits" if abs(delta) <= tolerance else ("over" if delta > 0 else "under")
    climax_beat = lookup.get(story.climax_id(plan) or "")
    return {
        "version": VERSION,
        "targetSec": target_sec,
        "planTargetSec": story._attr(story._attr(plan, "adaptation"), "target_duration_sec"),
        "totalSec": total,
        "deltaSec": delta,
        "toleranceSec": tolerance,
        "verdict": verdict,
        "clipLengthsSec": grid,
        "transition": {"kind": TRANSITION_KIND, "overheadSec": TRANSITION_OVERHEAD_SEC, "count": len(slots) - 1},
        "overheadSec": overhead_sec,
        "shotCount": len(slots),
        "budgetRange": list(shot_budget(target_sec) or ()),
        # False when the script has more scenes than the budget's high (each needs a shot): advice, not an error.
        "withinShotBudget": (lambda b: b is None or b[0] <= len(slots) <= b[1])(shot_budget(target_sec)),
        "mappedBy": mapped_by,
        "climax": ({"beatId": climax_beat.beat_id, "sceneIds": climax_beat.scene_ids,
                    "kind": story._attr(climax, "kind"), "reason": story._attr(climax, "reason")}
                   if climax_beat else None),
        "scenes": [{
            "sceneId": s["scene_id"], "beatIds": [b.beat_id for b, _ in s["beats"]], "roles": s["roles"],
            "rank": s["rank"], "protected": s["protected"], "climax": s["climax"], "seconds": s["seconds"],
            "shots": s["shots"], "shotLengthsSec": s["shot_lengths"],
        } for s in scenes],
        "beats": [{"beatId": b.beat_id, "role": b.role, "importance": b.importance, "seconds": round(b.seconds, 2),
                   "sceneIds": b.scene_ids, "mappedBy": b.mapped_by, "event": b.event} for b in beats],
        "shots": slots,
    }


def prompt_view(record: dict[str, Any]) -> dict[str, Any]:
    """What Direction (03) and its editor read as ``beat_plan``: snake_case, the plan's words, no bookkeeping."""
    beats = {b["beatId"]: b for b in record["beats"]}
    climax = record.get("climax")
    return {
        "target_duration_sec": record["targetSec"],
        "total_sec": record["totalSec"],
        "clip_lengths_sec": [record["clipLengthsSec"][0], record["clipLengthsSec"][-1]],
        "transition": "hard cut, 0 s",
        "shot_count": record["shotCount"],
        "climax": ({"beat_id": climax["beatId"], "scene_ids": climax["sceneIds"], "kind": climax["kind"],
                    "reason": climax["reason"]} if climax else None),
        "scenes": [{
            "scene_id": s["sceneId"],
            "importance": ("critical", "major", "supporting", "minor")[3 - s["rank"]],
            "climax": s["climax"],
            "seconds": s["seconds"],
            "shots": s["shots"],
            "shot_lengths_sec": s["shotLengthsSec"],
            "beats": [{"beat_id": bid, "role": beats[bid]["role"], "importance": beats[bid]["importance"],
                       "event": beats[bid]["event"]} for bid in s["beatIds"]],
        } for s in record["scenes"]],
        "shot_slots": [{
            "slot": s["slot"], "scene_id": s["sceneId"], "seconds": s["seconds"], "before": s["before"],
            "now": s["now"], "next": s["next"], "why": s["why"], "climax": s["climax"],
        } for s in record["shots"]],
    }
