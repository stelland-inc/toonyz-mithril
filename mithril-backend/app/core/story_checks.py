"""W5 (intent rc3-continuity-is-checked-only-at-the-edges): continuity checks on every scene.

Story world audit §8. Pure and warn-only: findings are for the PD, never resolved by code, and a
fact is never created from a check. They read the lasting facts at each scene's start the way W4's
state sheets do (``rc3_state_refs.asset_facts``: W3's world state plus this episode's earlier
lasting changes), the scene graphs and the script.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_ledger, rc3_state_refs
from app.core import rc3_scene_graph as sg

WARNING = "warning"
BLIND_WORDS = (r"blind(?:ed|ness)?", "lost (?:his|her|their) sight", "cannot see", "can't see", "실명", "눈이 멀", "앞을 못")
SEE_WORDS = (
    r"(?<!let me )(?<!let's )sees?(?!ing)", "saw", r"(?:look|glanc|star|gaz|peer)(?:s|e|es|ed|ing)? (?:at|into|out at|over at)",
    r"watch(?:es|ed|ing)?", r"read(?:s|ing)?", r"scans?",
    "바라보", "쳐다보", "지켜보", "들여다보", "훑어보", "읽",
)
JOYFUL = frozenset({
    "smile.joyful", "smile.warm", "smile.affectionate", "laugh.genuine", "laugh.quiet_amusement",
    "surprise.pleasant", "cry.joy",
})
DISTRESS_WORDS = (
    r"die(?:d|s)?(?! (?:down|out|away))", "dying", "dead", "death", r"kill(?:s|ed|ing)?", "afraid", "scared", "frightened", "terrified", "sorry",
    "help me", "save me", r"hurts?", "in pain", "funeral",
    "죽었", "죽어", "죽을", "죽는", "무서", "슬퍼", "슬프", "아파", "아프", "살려", "미안", "장례",
)


def _finding(code: str, scene_id: Any, message: str, shot_id: Any = None, entity_id: Any = None) -> dict[str, Any]:
    return {"level": WARNING, "code": code, "sceneId": scene_id, "shotId": shot_id, "entityId": entity_id,
            "message": message}


def _text(fact: dict[str, Any]) -> str:
    return f"{fact.get('value') or ''} {fact.get('detail') or ''}".lower()


def _is_blind(facts: list[dict[str, Any]]) -> bool:
    return any(f.get("attribute") == "condition" and _has(_text(f), BLIND_WORDS) for f in facts)


def _has(text: str, words: tuple[str, ...]) -> bool:
    """Korean words as parts of a word, as their endings ask for; English words whole, with the forms of the verb, so
    "I read", "He watched" and "It’s dead." count, and "already", "helpful" and "died down" do not."""
    padded = f" {text.lower()} ".replace("’", "'")
    return any(w in padded for w in words if not w.isascii()) or any(
        re.search(rf"(?<![a-z]){w}(?![a-z])", padded) for w in words if w.isascii())


def _destroyed_before(
    direction: dict[str, Any], scene_graphs: dict[str, Any], world_state: list[dict[str, Any]] | None,
    locations: dict[str, Any] | None, skip: frozenset[str] | set[str],
) -> list[tuple[int, str]]:
    """``(shot index from which it is gone, normalized description)`` for each destroyed object."""
    out = [
        (-1, rc3_ledger._norm(str(row["entityId"]).removeprefix("prop:")))
        for row in world_state or []
        for f in row["facts"]
        if f.get("attribute") == "item_condition" and rc3_ledger._norm(f.get("value")) == "destroyed"
    ]
    at = {s.get("shot_id"): i for i, s in enumerate(direction.get("shots") or [])}
    for p in rc3_ledger.proposals_from_graphs(direction, scene_graphs, {}, skip=skip, world=True, locations=locations):
        if p["attribute"] == "item_condition" and p["value"] == "destroyed" and p["validFrom"].get("shotId") in at:
            out.append((at[p["validFrom"]["shotId"]], str(p["entityId"]).removeprefix("prop:")))
    return out


def world_checks(
    direction: dict[str, Any] | None,
    scene_graphs: dict[str, Any] | None,
    script: dict[str, Any] | None,
    world_state: list[dict[str, Any]] | None,
    locations: dict[str, Any] | None,
    assets: list[dict[str, Any]] | None,
    skip: frozenset[str] | set[str] = frozenset(),
    scene_world: dict[str, list[dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    """The continuity findings of an episode's staging and script, scene by scene. ``scene_world``
    (W6) gives a scene its own world state."""
    direction = direction or {}
    scene_graphs = scene_graphs or {}
    shots = direction.get("shots") or []
    # Every character asset at every shot, not only those the shot references.
    every = [a.get("asset_id") for a in assets or []]
    facts = rc3_state_refs.asset_facts({"shots": [{**s, "asset_ids": every} for s in shots]}, scene_graphs,
                                       world_state, locations, assets, skip, scene_world)
    at = {s.get("shot_id"): i for i, s in enumerate(shots)}
    first: dict[str, str] = {}
    for s in shots:
        first.setdefault(s.get("scene_id"), s.get("shot_id"))
    beats = {b.get("beat_id"): b for scene in (script or {}).get("scenes") or [] for b in scene.get("beats") or []}
    beats_of = {scene.get("scene_id"): scene.get("beats") or [] for scene in (script or {}).get("scenes") or []}
    by_shot = {s.get("shot_id"): s for s in shots}
    destroyed = _destroyed_before(direction, scene_graphs, world_state, locations, skip)

    out: list[dict[str, Any]] = []
    for scene_id, first_shot in first.items():
        entry = scene_graphs.get(scene_id) or {}
        graph = entry.get("graph")
        if scene_id in skip or not graph or entry.get("error"):
            continue
        state = sg.initial_state(graph)
        start = facts.get(first_shot) or {}
        lasting = {a.removeprefix("CHAR:"): fs for a, fs in start.items() if a.startswith("CHAR:")}
        for entity_id, c in state["characters"].items():
            conditions = [f for f in lasting.get(entity_id, []) if f.get("attribute") == "condition"]
            missing = next((f for f in conditions if not rc3_ledger._shows(c["condition"], f)), None)
            if c["present"] and missing:
                what = f"{missing.get('value')} ({missing['detail']})" if missing.get("detail") else missing.get("value")
                out.append(_finding("ENTRY_CONTRADICTS_STATE", scene_id,
                                    f"{c['name'] or entity_id} is {what} from earlier, but {scene_id} starts "
                                    "without it; check whether the source says it changed", entity_id=entity_id))
        gone = {d for i, d in destroyed if i < at[first_shot]}
        for prop_id, p in state["props"].items():
            if rc3_ledger._norm(p["description"]) in gone:
                out.append(_finding("ITEM_DESTROYED", scene_id,
                                    f"{p['description'] or prop_id} was destroyed earlier, but it is in {scene_id}",
                                    entity_id=prop_id))
        blind = {e for e, fs in lasting.items() if _is_blind(fs)}
        seen = set(state["characters"]) | set(state["props"]) | set(state["openings"])
        for shot in (graph.get("scene") or {}).get("shots") or []:
            dialogue = " ".join(
                str((beats.get(b) or {}).get("text") or "")
                for b in (by_shot.get(shot.get("shot_id")) or {}).get("primary_beat_ids") or []
                if (beats.get(b) or {}).get("kind") == "dialogue"
            )
            for p in shot.get("performances") or []:
                who = p.get("entity_id")
                name = (state["characters"].get(who) or {}).get("name") or who
                if who in blind and p.get("gaze") in seen and p.get("gaze") != who:
                    out.append(_finding("ACTS_AGAINST_CONDITION", scene_id,
                                        f"{name} is blind, but looks at {p['gaze']}; check that the source lets "
                                        "them see it", shot.get("shot_id"), who))
                nuance = p.get("end_nuance") or p.get("start_nuance") or p.get("nuance")
                line = p.get("line") or {}
                if p.get("line") and nuance in JOYFUL and not line.get("conceal") and _has(dialogue, DISTRESS_WORDS):
                    out.append(_finding("EXPRESSION_AGAINST_LINE", scene_id,
                                        f"{name} says a distressed line with {nuance} and hides nothing; check the "
                                        "performance", shot.get("shot_id"), who))
        for beat in beats_of.get(scene_id) or []:
            actors = blind & set(beat.get("actor_refs") or [])
            if actors and _has(str(beat.get("text") or ""), SEE_WORDS):
                out.append(_finding("SCRIPT_SEES_WHILE_BLIND", scene_id,
                                    f"{', '.join(sorted(actors))} is blind, but beat {beat.get('beat_id')} has them "
                                    "see or read; check the source", entity_id=sorted(actors)[0]))
    return out
