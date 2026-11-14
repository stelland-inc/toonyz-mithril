"""W4 (intent rc3-lasting-state-never-reaches-the-picture): lasting state in keyframes and clips.

Story world audit §7. Pure. At staging, code works out each shot's *visible lasting* state per
asset (a character's condition and hair, a place's condition, an object's condition) from W3's
resolved world state plus this episode's own lasting changes before the shot. Frames and clips
then swap in a PD-approved state sheet for that state, drop a destroyed object's reference, and
name the lasting states in a short text block. Without an approved sheet the identity sheet is
sent as before.
"""

from __future__ import annotations

import hashlib
from typing import Any

from app.core import rc3_ledger, story_state

VISIBLE = frozenset({"condition", "appearance", "item_condition", "place_condition", "identity_state"})
_BY_KIND = {
    "character": {"condition", "appearance", "identity_state"},
    "background": {"place_condition"},
    "prop": {"item_condition"},
}


def sheet_id(asset_id: str, state_key: str) -> str:
    """One state sheet per asset and state (a redraw replaces it)."""
    return hashlib.sha1(f"{asset_id}|{state_key}".encode()).hexdigest()[:20]


def _world_facts(world_state: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out = []
    for row in world_state or []:
        ids = list(row["currentIds"]) if "currentIds" in row else [row["entityId"]]
        for fact in row["facts"]:
            if fact.get("attribute") in VISIBLE:
                out.append({**fact, "entityId": row["entityId"], "ids": ids})
    return out


# Audit P1.3 (VIS-12): with identity assets on, a sourced outfit change is a character's lasting state
# too, so it gets a state sheet (drawn by edit, approved by the PD) like any other.
OUTFIT = "outfit"


def _matches(asset: dict[str, Any], fact: dict[str, Any], outfits: bool = False) -> bool:
    kinds = _BY_KIND.get(asset.get("kind"), set())
    if outfits and asset.get("kind") == "character":
        kinds = kinds | {OUTFIT}
    if fact.get("attribute") not in kinds:
        return False
    if asset.get("kind") == "prop":
        # Staging props are not linked to glossary items: an object is known by its description.
        wanted = rc3_ledger._norm(str(fact.get("entityId") or "").removeprefix("prop:"))
        return wanted in (rc3_ledger._norm(asset.get("description")), rc3_ledger._norm(asset.get("entity_ref")))
    return asset.get("entity_ref") in fact["ids"]


def _state(asset_id: str, facts: list[dict[str, Any]], labels: dict[str, str] | None = None) -> dict[str, Any]:
    parts, destroyed = [], False
    for fact in sorted(facts, key=lambda f: (str(f.get("attribute")), str(f.get("key") or ""))):
        value = str(fact.get("value") or "").strip()
        if fact.get("attribute") == "item_condition" and rc3_ledger._norm(value) == "destroyed":
            destroyed = True
        text = f"hair: {value}" if fact.get("attribute") == "appearance" else value
        if fact.get("attribute") == OUTFIT:
            text = f"wearing {value}"
        if fact.get("attribute") == "identity_state":
            # W8: the state's label and look, not its id.
            text = (labels or {}).get(value, value)
        detail = str(fact.get("detail") or "").strip()
        parts.append(f"{text} ({detail})" if detail and detail != value else text)
    text = "; ".join(parts)
    return {
        "assetId": asset_id,
        "stateKey": hashlib.sha1(f"{asset_id}|{text}".encode()).hexdigest()[:10],
        "stateText": text,
        "destroyed": destroyed,
        **({"outfit": True} if any(f.get("attribute") == OUTFIT for f in facts) else {}),
    }


def asset_facts(
    direction: dict[str, Any] | None,
    scene_graphs: dict[str, Any] | None,
    world_state: list[dict[str, Any]] | None,
    locations: dict[str, Any] | None,
    assets: list[dict[str, Any]] | None,
    skip: frozenset[str] | set[str] = frozenset(),
    scene_world: dict[str, list[dict[str, Any]]] | None = None,
    outfits: bool = False,
) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """``{shotId: {assetId: [fact]}}``: the visible lasting facts true at each shot's start, for
    the assets the shot references.

    Facts: the world state from earlier episodes, then this episode's lasting changes made in an
    earlier shot (a scene-only fact holds inside its scene; "healed" or "repaired" ends a facet).
    Scenes in ``skip`` (W1: dreams, flashbacks) change nothing. W5's checks read the same facts.
    ``scene_world`` (W6): a scene's own world state (a flashback's, as of its anchor) in place of
    ``world_state``. ``outfits`` (audit P1.3): a sourced outfit change counts as a character's state.
    """
    shots = (direction or {}).get("shots") or []
    at = {s.get("shot_id"): i for i, s in enumerate(shots)}
    changes = []
    for p in rc3_ledger.proposals_from_graphs(direction, scene_graphs, {}, skip=skip, world=True, locations=locations):
        if (p["attribute"] in VISIBLE or (outfits and p["attribute"] == OUTFIT)) and p["validFrom"].get("shotId") in at:
            changes.append({**p, "ids": [p["entityId"]], "at": at[p["validFrom"]["shotId"]],
                            "sceneId": p["validFrom"].get("sceneId")})
    changes.sort(key=lambda p: p["at"])
    default_base = _world_facts(world_state)
    own_base = {scene: _world_facts(state) for scene, state in (scene_world or {}).items()}
    by_asset = {a.get("asset_id"): a for a in assets or []}
    out: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for i, shot in enumerate(shots):
        base = own_base.get(shot.get("scene_id"), default_base)
        found: dict[str, list[dict[str, Any]]] = {}
        for asset_id in shot.get("asset_ids") or []:
            asset = by_asset.get(asset_id)
            if not asset:
                continue
            facets: dict[tuple[Any, Any], dict[str, Any]] = {}
            for fact in base:
                if _matches(asset, fact, outfits):
                    facets[(fact.get("attribute"), fact.get("key"))] = fact
            for fact in changes:
                if fact["at"] >= i or not _matches(asset, fact, outfits):
                    continue
                if fact.get("permanence") == "scene" and fact["sceneId"] != shot.get("scene_id"):
                    continue
                facet = (fact.get("attribute"), fact.get("key"))
                if rc3_ledger._norm(fact.get("value")) in story_state.CLEARING:
                    facets.pop(facet, None)
                else:
                    facets[facet] = fact
            if facets:
                found[asset_id] = list(facets.values())
        if found:
            out[shot.get("shot_id")] = found
    return out


def shot_states(
    direction: dict[str, Any] | None,
    scene_graphs: dict[str, Any] | None,
    world_state: list[dict[str, Any]] | None,
    locations: dict[str, Any] | None,
    assets: list[dict[str, Any]] | None,
    skip: frozenset[str] | set[str] = frozenset(),
    scene_world: dict[str, list[dict[str, Any]]] | None = None,
    labels: dict[str, str] | None = None,
    outfits: bool = False,
) -> dict[str, list[dict[str, Any]]]:
    """``{shotId: [{assetId, stateKey, stateText, destroyed}]}`` for shots whose assets carry a
    visible lasting state at the shot's start (``asset_facts``, as text and key). ``labels`` (W8)
    writes an identity state by its label and look."""
    found = asset_facts(direction, scene_graphs, world_state, locations, assets, skip, scene_world, outfits)
    return {
        shot_id: [_state(asset_id, facts, labels) for asset_id, facts in by_asset.items()]
        for shot_id, by_asset in found.items()
    }


def needed(shot_states_: dict[str, list[dict[str, Any]]] | None) -> list[dict[str, Any]]:
    """Each distinct asset state the shots need, with the shots that show it, in shot order."""
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for shot_id, states in (shot_states_ or {}).items():
        for state in states:
            row = found.setdefault((state["assetId"], state["stateKey"]), {**state, "shots": []})
            row["shots"].append(shot_id)
    return list(found.values())


def sources_for_shot(
    asset_sources: dict[str, dict[str, Any]] | None,
    states: list[dict[str, Any]] | None,
    sheets: list[dict[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    """The direction's asset sources for one shot: an approved state sheet drawn from the asset's
    current sheet replaces its image; a destroyed object has no image, so it is not sent."""
    out = dict(asset_sources or {})
    approved = {(s.get("assetId"), s.get("stateKey")): s for s in sheets or [] if s.get("status") == "approved"}
    for state in states or []:
        source = out.get(state["assetId"])
        if not source:
            continue
        if state.get("destroyed"):
            out[state["assetId"]] = {**source, "imageRef": "", "state": state["stateText"]}
            continue
        sheet = approved.get((state["assetId"], state["stateKey"]))
        if sheet and sheet.get("imageRef") and sheet.get("baseImageRef") == source.get("imageRef"):
            out[state["assetId"]] = {
                **source,
                "imageRef": sheet["imageRef"],
                "name": f"{source.get('name') or state['assetId']} ({state['stateText']})",
                "stateKey": state["stateKey"],
            }
    return out


def lasting_block(states: list[dict[str, Any]] | None, asset_sources: dict[str, dict[str, Any]] | None) -> str | None:
    """The shot's lasting states as one short block for the image or video prompt, or None."""
    lines = []
    for state in states or []:
        name = ((asset_sources or {}).get(state["assetId"]) or {}).get("name") or state["assetId"]
        lines.append(
            f"{name} is destroyed and does not appear." if state.get("destroyed") else f"{name}: {state['stateText']}."
        )
    return "LASTING STATE (keep):\n" + "\n".join(lines) if lines else None


_EDIT = {
    "character": (
        "Redraw this character design sheet with exactly one lasting change: {state}. Keep the same person, "
        "face, body, outfit, colours, poses, layout and art style; change nothing else. No text or lettering."
    ),
    OUTFIT: (
        "Redraw this character design sheet with the character in this outfit and state: {state}. Keep the same "
        "person: face, hair, eye colour, body, proportions, poses, layout and art style. Change only the clothes "
        "and what the state names. No text or lettering."
    ),
    "background": (
        "Redraw this background of the same place with exactly one lasting change: the place is now {state}. "
        "Keep the same layout, architecture, camera angle, light and art style; change nothing else. No people. "
        "No text or lettering."
    ),
    "prop": (
        "Redraw this object design sheet with exactly one lasting change: {state}. Keep the same object, "
        "proportions, colours, layout and art style; change nothing else. No text or lettering."
    ),
}


def edit_prompt(kind: str, state_text: str) -> str:
    """The image-edit instruction that turns an identity sheet or plate into a state sheet."""
    return _EDIT.get(kind, _EDIT["prop"]).format(state=state_text)
