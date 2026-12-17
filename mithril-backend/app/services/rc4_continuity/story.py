"""The narrative plan as later stages read it. Pure: no I/O.

Three questions every Stream C part asks of a plan and a Step 2 script:

- **Which beats are on screen, in story order, and for how long?** Kept beats and the members of a compression; a
  dropped beat is off screen (its function lives in its carrier). Seconds are the plan's own, scaled to the run's
  target when the user changed the duration after the plan was written.
- **Which script scene does each beat land in?** The plan's beats are the *source* story's; the script's scenes are
  the adaptation's, with their own ids (a plan ``scene_id`` is a *source* scene and is never compared with a script
  scene id). In order of trust: Stream B's stored mapping (``narrativeCheck.beatScenes``), then shared ``event_refs`` /
  ``source_refs`` between a plan beat and a script beat, and last the order of the story: kept beats laid over the
  script's scenes by their estimated seconds. The record says which method mapped each beat.
- **What does a compressed moment show?** The members of a compression are one moment on screen: they keep the plan's
  seconds (a member the plan gave 0 s stays at 0 s, no phantom second), and a shot that carries them shows the
  compression's ``into`` sentence.
- **Which script name is which plan character?** A script's ``actor_refs`` are StoryPack entity ids; a plan names
  characters by its own id and name. A ref matches when it is the plan id, or when its StoryPack entity's display name
  is the plan character's name or id (case ignored).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from app.services.rc4_narrative.schema import IMPORTANCE_RANK

# How each beat was placed in a script scene, most trusted first.
MAPPED_BY_STORE = "beat_scenes"
MAPPED_BY_REFS = "refs"
MAPPED_BY_ORDER = "order"

PROTECTED_ROLES = ("climax", "resolution")


@dataclass
class OnScreenBeat:
    beat_id: str
    index: int  # story order among all the plan's beats
    role: str
    importance: str
    rank: int
    seconds: float  # scaled to the run's target
    event: str
    impact: str
    characters: list[str]
    causal_dependencies: list[str]
    pays_off: list[str]
    knowledge_changes: list[tuple[str, str]]  # (character id, fact learned)
    climax: bool
    protected: bool  # the climax or a resolution beat: never trimmed
    scene_ids: list[str] = field(default_factory=list)
    mapped_by: str | None = None
    compression: str | None = None  # the ``into`` sentence of the compression the beat belongs to
    group: tuple[str, ...] = ()  # the compression's member beat ids


def _attr(obj: Any, name: str, default: Any = None) -> Any:
    """A plan field, from the pydantic model or from its dict form; additive fields may be absent on older plans."""
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def valid_target(target: Any) -> bool:
    return type(target) in (int, float) and math.isfinite(target) and target > 0


def plan_beats(plan: Any) -> list[Any]:
    return list(_attr(plan, "beats") or [])


def on_screen_ids(plan: Any) -> set[str]:
    adaptation = _attr(plan, "adaptation")
    kept = set(_attr(adaptation, "kept_beat_ids") or [])
    compressed = {bid for c in _attr(adaptation, "compressed") or [] for bid in _attr(c, "beat_ids") or []}
    return kept | compressed


def carried_ids(plan: Any) -> dict[str, str]:
    """Dropped beat id -> the on-screen beat that carries its function (only carriers that are on screen)."""
    shown = on_screen_ids(plan)
    out: dict[str, str] = {}
    for drop in _attr(_attr(plan, "adaptation"), "dropped") or []:
        carrier = _attr(drop, "function_carried_by")
        if carrier and carrier in shown:
            out[_attr(drop, "beat_id")] = carrier
    return out


def compressions(plan: Any) -> dict[str, tuple[str, tuple[str, ...]]]:
    """Beat id -> (the compression's ``into`` sentence, its member ids), for every compressed beat (the first wins)."""
    out: dict[str, tuple[str, tuple[str, ...]]] = {}
    for c in _attr(_attr(plan, "adaptation"), "compressed") or []:
        members = tuple(_attr(c, "beat_ids") or [])
        for bid in members:
            out.setdefault(bid, (_attr(c, "into") or "", members))
    return out


def climax_id(plan: Any) -> str | None:
    return _attr(_attr(plan, "climax"), "beat_id")


def on_screen_beats(plan: Any, target_sec: Any = None) -> list[OnScreenBeat]:
    """The beats on screen, in story order, with seconds scaled to ``target_sec`` (the plan's own without one).

    A kept beat outside any compression that the plan gave no seconds still gets one second of weight, so a shot is
    not planned for nothing; a compressed member keeps its 0 s (its group's seconds carry it). A plan with no seconds at
    all falls back to its section allocation split equally among each section's beats.
    """
    shown = on_screen_ids(plan)
    grouped = compressions(plan)
    climax = climax_id(plan)
    resolution = set(_attr(_attr(plan, "structure"), "resolution") or [])
    beats = [(i, b) for i, b in enumerate(plan_beats(plan)) if _attr(b, "beat_id") in shown]
    seconds = {_attr(b, "beat_id"): float(_attr(b, "estimated_duration_sec") or 0) for _, b in beats}
    if sum(seconds.values()) <= 0:
        for section in _attr(_attr(plan, "adaptation"), "allocation") or []:
            ids = [bid for bid in _attr(section, "beat_ids") or [] if bid in seconds]
            for bid in ids:
                seconds[bid] += float(_attr(section, "seconds") or 0) / len(ids)
    seconds = {bid: (s if s > 0 or bid in grouped else 1.0) for bid, s in seconds.items()}
    total = sum(seconds.values())
    scale = float(target_sec) / total if valid_target(target_sec) and total > 0 else 1.0
    out = []
    for index, beat in beats:
        bid = _attr(beat, "beat_id")
        role = _attr(beat, "narrative_role") or "rising_action"
        importance = _attr(beat, "importance") or "supporting"
        out.append(OnScreenBeat(
            beat_id=bid,
            index=index,
            role=role,
            importance=importance,
            rank=IMPORTANCE_RANK.get(importance, 1),
            seconds=seconds[bid] * scale,
            event=_attr(beat, "event") or "",
            impact=_attr(beat, "emotional_impact") or "medium",
            characters=list(_attr(beat, "characters_involved") or []),
            causal_dependencies=list(_attr(beat, "causal_dependencies") or []),
            pays_off=list(_attr(beat, "pays_off") or []),
            knowledge_changes=[(_attr(k, "character_id"), _attr(k, "learns") or "")
                               for k in _attr(beat, "knowledge_changes") or []],
            climax=bid == climax,
            protected=bid == climax or role in PROTECTED_ROLES or bid in resolution,
            compression=grouped[bid][0] if bid in grouped else None,
            group=grouped[bid][1] if bid in grouped else (),
        ))
    return out


# --------------------------------------------------------------------------------------------- script scenes


def script_scenes(script: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [s for s in (script or {}).get("scenes") or [] if isinstance(s, dict) and s.get("scene_id")]


def _scene_refs(scene: dict[str, Any], key: str) -> set[str]:
    return {ref for beat in scene.get("beats") or [] for ref in beat.get(key) or [] if ref}


def _by_order(beats: list[OnScreenBeat], scenes: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Lay the beats over the scenes in story order: each beat goes to the scene whose share of the script's estimated
    seconds contains the beat's midpoint in the plan's seconds."""
    weights = [max(float(s.get("estimated_duration_sec") or 0), 0.0) or 1.0 for s in scenes]
    total_w = sum(weights)
    edges, run = [], 0.0
    for w in weights:
        run += w / total_w
        edges.append(run)
    total_b = sum(b.seconds for b in beats) or 1.0
    out: dict[str, list[str]] = {}
    cursor = 0.0
    for beat in beats:
        mid = (cursor + beat.seconds / 2) / total_b
        cursor += beat.seconds
        pick = next((i for i, edge in enumerate(edges) if mid <= edge + 1e-9), len(scenes) - 1)
        out[beat.beat_id] = [scenes[pick]["scene_id"]]
    return out


def map_beats(plan: Any, beats: list[OnScreenBeat], script: dict[str, Any] | None,
              beat_scenes: dict[str, list[str]] | None = None) -> str:
    """Fill each beat's ``scene_ids`` and ``mapped_by``; returns the method used overall (``mixed`` when several).

    A beat no method places goes where its story neighbour went (the previous mapped beat, else the next), so every
    on-screen beat lands somewhere; with nothing mapped at all the whole plan is laid out by order.
    """
    scenes = script_scenes(script)
    if not scenes or not beats:
        return MAPPED_BY_ORDER
    known = [s["scene_id"] for s in scenes]
    raw = {_attr(b, "beat_id"): b for b in plan_beats(plan)}
    for beat in beats:
        stored = [s for s in (beat_scenes or {}).get(beat.beat_id) or [] if s in known]
        if stored:
            beat.scene_ids, beat.mapped_by = stored, MAPPED_BY_STORE
            continue
        source = raw.get(beat.beat_id)
        for key in ("event_refs", "source_refs"):
            refs = set(_attr(source, key) or [])
            hits = [s["scene_id"] for s in scenes if refs and refs & _scene_refs(s, key)]
            if hits:
                beat.scene_ids, beat.mapped_by = hits, MAPPED_BY_REFS
                break
    if not any(b.scene_ids for b in beats):
        laid = _by_order(beats, scenes)
        for beat in beats:
            beat.scene_ids, beat.mapped_by = laid[beat.beat_id], MAPPED_BY_ORDER
        return MAPPED_BY_ORDER
    for i, beat in enumerate(beats):
        if beat.scene_ids:
            continue
        before = next((b for b in reversed(beats[:i]) if b.scene_ids), None)
        after = next((b for b in beats[i + 1:] if b.scene_ids), None)
        neighbour = before or after
        beat.scene_ids = [neighbour.scene_ids[-1] if neighbour is before else neighbour.scene_ids[0]]
        beat.mapped_by = MAPPED_BY_ORDER
    methods = {b.mapped_by for b in beats}
    return methods.pop() if len(methods) == 1 else "mixed"


def scene_positions(beats: list[OnScreenBeat]) -> dict[str, tuple[int, int]]:
    """Script scene id -> (first, last) story index of the plan beats in it; scenes with no beat are absent."""
    out: dict[str, tuple[int, int]] = {}
    for beat in beats:
        for scene_id in beat.scene_ids:
            low, high = out.get(scene_id, (beat.index, beat.index))
            out[scene_id] = (min(low, beat.index), max(high, beat.index))
    return out


# --------------------------------------------------------------------------------------------- characters


def character_refs(plan: Any, story_pack: dict[str, Any] | None) -> dict[str, str]:
    """Script actor ref (casefolded) -> plan character id, for every ref that can be matched (see the module doc)."""
    out: dict[str, str] = {}
    names: dict[str, str] = {}
    for person in _attr(plan, "characters") or []:
        pid = _attr(person, "id")
        if not pid:
            continue
        out[pid.casefold()] = pid
        names[pid.casefold()] = pid
        if _attr(person, "name"):
            names[_attr(person, "name").casefold()] = pid
    for entity in (story_pack or {}).get("entities") or []:
        if not isinstance(entity, dict) or not entity.get("entity_id"):
            continue
        display = (entity.get("display_name") or "").casefold()
        if display in names:
            out.setdefault(entity["entity_id"].casefold(), names[display])
    return out


def character_names(plan: Any) -> dict[str, str]:
    """Plan character id -> its name (the id when the plan has no name)."""
    return {_attr(p, "id"): _attr(p, "name") or _attr(p, "id") for p in _attr(plan, "characters") or [] if _attr(p, "id")}


def rank_of(importance: str) -> int:
    return IMPORTANCE_RANK.get(importance, 1)
