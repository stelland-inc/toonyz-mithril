"""W7 (intent rc3-abilities-have-no-shape): abilities as data, by code.

Story world audit §5.2, §6.2. Pure. A profile is a series' typed ability (owner, name, look,
limits, ...), written and approved by the PD. Staging uses, loses and gains abilities by their id
(``use_ability``, ``lose_ability``, ``gain_ability``); losing or gaining one is a W3 ledger fact
(attribute ``ability``, key = the ability id). Frames and clips show an ability in use with its
look and its approved effect reference.
"""

from __future__ import annotations

import hashlib
from typing import Any

from app.core import rc3_ledger
from app.core import rc3_scene_graph as sg
from app.core.character_registry import name_key
from app.core.rc3_scene_graph import ABILITY_VERBS

__all__ = ["ABILITY_VERBS"]
APPROVED = "approved"
WARNING = "warning"

NOTE = (
    "The abilities of this scene's characters. Show one in use only when the source says so, with an event "
    "{verb: use_ability, actor: the owner, target: null, to: null, outfit: null, detail: the ability_id, "
    "source_refs}, and stage it as its look says. Never use an ability that is not available. lose_ability "
    "and gain_ability (actor: the owner, detail: the ability_id, with source_refs) record when the source "
    "says one is lost or gained again."
)


def ability_id(owner_key: str, name: str) -> str:
    return "abl_" + hashlib.sha1(f"{owner_key}|{name_key(name).lower()}".encode()).hexdigest()[:10]


def approved(profiles: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [p for p in profiles or [] if p.get("status") == APPROVED]


def owners(glossary: list[dict[str, Any]] | None, profiles: list[dict[str, Any]] | None) -> dict[str, list[dict[str, Any]]]:
    """``{characterId: [approved profile]}``: a glossary character owns the profiles whose owner has
    its Korean name (the W2 name key), for every one of its variant ids."""
    by_owner: dict[str, list[dict[str, Any]]] = {}
    for profile in approved(profiles):
        by_owner.setdefault(str(profile.get("ownerKey") or ""), []).append(profile)
    out: dict[str, list[dict[str, Any]]] = {}
    for entity in glossary or []:
        if entity.get("type") != "CHARACTER":
            continue
        mine = by_owner.get(name_key(entity.get("name") or ""))
        for variant in entity.get("variants") or [] if mine else []:
            if isinstance(variant, dict) and variant.get("id"):
                out[variant["id"]] = mine
    return out


def match(detail: Any, profiles: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The profile an event names, by id, else by name."""
    wanted = str(detail or "").strip()
    by_id = next((p for p in profiles if p.get("abilityId") == wanted), None)
    if by_id:
        return by_id
    key = name_key(wanted).lower()
    return next((p for p in profiles if key and name_key(p.get("name") or "").lower() == key), None)


def _ability_facts(world_state: list[dict[str, Any]] | None, character_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for row in world_state or []:
        ids = row["currentIds"] if "currentIds" in row else [row.get("entityId")]
        if character_id not in ids:
            continue
        for fact in row.get("facts") or []:
            if fact.get("attribute") == "ability":
                out[str(fact.get("key"))] = fact
    return out


def available_at_start(profile: dict[str, Any], character_id: str, world_state: list[dict[str, Any]] | None) -> bool:
    """The last ability fact from earlier episodes, else the profile's ``initiallyAvailable``."""
    fact = _ability_facts(world_state, character_id).get(str(profile.get("abilityId")))
    if fact is None:
        return bool(profile.get("initiallyAvailable", True))
    return rc3_ledger._norm(fact.get("value")) != "unavailable"


def staging_abilities(
    scene: dict[str, Any], owners_: dict[str, list[dict[str, Any]]], world_state: list[dict[str, Any]] | None
) -> dict[str, Any] | None:
    """The scene payload's ``abilities``: its characters' abilities, available or not, with the note."""
    actors = sorted({a for beat in scene.get("beats") or [] for a in beat.get("actor_refs") or []})
    rows = [
        {
            "ability_id": p.get("abilityId"),
            "owner": actor,
            "name": p.get("name"),
            "look": p.get("look"),
            "limits": p.get("limits") or "",
            "available": available_at_start(p, actor, world_state),
        }
        for actor in actors
        for p in owners_.get(actor, [])
    ]
    return {"note": NOTE, "abilities": rows} if rows else None


def _scenes_in_order(direction: dict[str, Any] | None) -> list[str]:
    out: list[str] = []
    for shot in (direction or {}).get("shots") or []:
        if shot.get("scene_id") not in out:
            out.append(shot.get("scene_id"))
    return out


def _events(direction: dict[str, Any] | None, scene_graphs: dict[str, Any] | None, skip: frozenset[str] | set[str]):
    """The ability events, in story order. A stamped scene (SA-P4 P4-F.d-3, QFD-7) is read through the registered
    ``ability_events`` reader: a use counts only when the verified walk applied it (QF-2), a loss or a gain only by the
    ledger's rule (Option A); with no reader, or a scene the engine did not walk, it fails closed. Unstamped scenes are
    read as before."""
    for scene_id in _scenes_in_order(direction):
        entry = (scene_graphs or {}).get(scene_id) or {}
        graph = entry.get("graph")
        if scene_id in skip or not graph or entry.get("error"):
            continue
        verified = sg._v2("ability_events", graph) if sg._stamped(graph) else None
        for index, shot in enumerate((graph.get("scene") or {}).get("shots") or []):
            for i, event in enumerate(shot.get("events") or []):
                if event.get("verb") in ABILITY_VERBS:
                    kind = "uses" if event.get("verb") == "use_ability" else "changes"
                    if verified is not None and i not in verified[kind][index]:
                        continue  # not applied by the verified walk (QF-2), or not a change it applies (Option A)
                    yield scene_id, shot.get("shot_id"), event


def uses(
    direction: dict[str, Any] | None,
    scene_graphs: dict[str, Any] | None,
    profiles: list[dict[str, Any]] | None,
    skip: frozenset[str] | set[str] = frozenset(),
) -> dict[str, list[dict[str, Any]]]:
    """``{shotId: [{abilityId, name, look, actor, known}]}`` for each ``use_ability``. The look is
    the profile's at staging, for the text block and the vision question."""
    known = approved(profiles)
    out: dict[str, list[dict[str, Any]]] = {}
    for _, shot_id, event in _events(direction, scene_graphs, skip):
        if event.get("verb") != "use_ability":
            continue
        profile = match(event.get("detail"), known)
        out.setdefault(shot_id, []).append({
            "abilityId": profile.get("abilityId") if profile else None,
            "name": profile.get("name") if profile else str(event.get("detail") or ""),
            "look": profile.get("look") if profile else "",
            "actor": event.get("actor"),
            "known": bool(profile),
        })
    return out


def checks(
    direction: dict[str, Any] | None,
    scene_graphs: dict[str, Any] | None,
    owners_: dict[str, list[dict[str, Any]]],
    world_state: list[dict[str, Any]] | None,
    skip: frozenset[str] | set[str] = frozenset(),
) -> list[dict[str, Any]]:
    """Warnings: an ability used while unavailable (lost in an earlier episode or earlier in this
    one, not regained), or one the actor has no approved profile for."""
    lost: dict[tuple[Any, Any], bool] = {}
    out: list[dict[str, Any]] = []
    for scene_id, shot_id, event in _events(direction, scene_graphs, skip):
        actor = event.get("actor")
        profile = match(event.get("detail"), owners_.get(actor, []))
        if event.get("verb") in ("lose_ability", "gain_ability"):
            if profile:
                lost[(actor, profile.get("abilityId"))] = event.get("verb") == "lose_ability"
            continue
        if not profile:
            out.append({"level": WARNING, "code": "ABILITY_UNKNOWN", "sceneId": scene_id, "shotId": shot_id,
                        "entityId": actor,
                        "message": f"{actor} uses {event.get('detail')!r}, which is not one of their approved abilities"})
            continue
        key = (actor, profile.get("abilityId"))
        available = not lost[key] if key in lost else available_at_start(profile, actor, world_state)
        if not available:
            out.append({"level": WARNING, "code": "ABILITY_UNAVAILABLE", "sceneId": scene_id, "shotId": shot_id,
                        "entityId": actor,
                        "message": f"{actor} uses {profile.get('name')}, which is not available now; check the source"})
    return out


def block(shot_uses: list[dict[str, Any]] | None, profiles: list[dict[str, Any]] | None) -> str | None:
    """The ABILITY IN USE block for a shot, with each ability's current look, or None."""
    by_id = {p.get("abilityId"): p for p in approved(profiles)}
    lines = []
    for use in shot_uses or []:
        profile = by_id.get(use.get("abilityId")) or {}
        look = (profile.get("look") or use.get("look") or "").strip().rstrip(".")
        lines.append(f"{use.get('actor')} uses {use.get('name')}" + (f": {look}." if look else "."))
    return "ABILITY IN USE (keep the look):\n" + "\n".join(lines) if lines else None


def effect_references(shot_uses: list[dict[str, Any]] | None, profiles: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """An approved profile's effect reference for each ability the shot uses, when drawn from its
    current look."""
    by_id = {p.get("abilityId"): p for p in approved(profiles)}
    out, seen = [], set()
    for use in shot_uses or []:
        profile = by_id.get(use.get("abilityId"))
        if not profile or profile["abilityId"] in seen:
            continue
        if profile.get("effectImageRef") and profile.get("effectLook") == profile.get("look"):
            seen.add(profile["abilityId"])
            out.append({"assetId": f"FX:{profile['abilityId']}", "name": f"{profile.get('name')} effect",
                        "role": "sheet", "imageRef": profile["effectImageRef"]})
    return out


def effect_prompt(profile: dict[str, Any]) -> str:
    look = str(profile.get("look") or "").strip().rstrip(".")
    return (
        f"An effect reference sheet for one ability, \"{profile.get('name')}\": {look}. Show only the effect itself, "
        "in three views (forming, at full strength, fading), on a plain neutral background. No people, no hands, "
        "no text or lettering."
    )


_CANDIDATE_WORDS = ("능력", "ability", "power", "skill", "마법", "마력")


def candidates(masters: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Character Bible attributes that read like abilities, for the PD to turn into profiles."""
    out = []
    for master in masters or []:
        for attribute in master.get("fixedAttributes") or []:
            text = f"{attribute.get('category') or ''} {attribute.get('attributeName') or ''}".lower()
            if any(w in text for w in _CANDIDATE_WORDS):
                out.append({
                    "ownerName": master.get("name") or "",
                    "name": attribute.get("attributeName") or attribute.get("category") or "",
                    "description": attribute.get("value") or "",
                    "evidenceStatus": attribute.get("evidenceStatus") or "",
                    "quote": attribute.get("quote") or None,
                })
    return out
