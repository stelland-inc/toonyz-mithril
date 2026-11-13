"""Batch 8 (intent rc3-episodes-forget-the-episode-before): the episode's end state, by code.

Built from the approved direction's scene graphs, in scene order. It is what RC3 prompt 01 of
the next episode receives as ``previous_state`` (series model §3.3).

Values are what was last seen: scene-scoped states (an occasion outfit, a held object) revert
by default (series model §4 rule 3), so the next episode gets context, not facts to enforce.
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_scene_graph as sg

NOTE = (
    "Built by code from the previous episode's staging. Values are last seen at the end of that "
    "episode: occasion outfits and held objects may revert unless the new source keeps them."
)


def _clean(text: str | None) -> str:
    return (text or "").strip().rstrip(".")


def end_state_from_graphs(
    direction: dict[str, Any] | None,
    scene_graphs: dict[str, Any] | None,
    script: dict[str, Any] | None = None,
    skip: frozenset[str] | set[str] = frozenset(),
) -> dict[str, Any] | None:
    """The end state, or None when no scene has a usable graph.

    ``script`` (W0): each place also gets ``locationRef``, the script's ``location_ref`` of the
    scene where it was last seen, beside the zone description. ``skip`` (W1): scenes off the main
    timeline do not form the end state (an episode that ends in a dream ends where it woke up).
    """
    places = {s.get("scene_id"): s.get("location_ref") for s in script.get("scenes") or []} if script else None
    order: list[str] = []
    for shot in (direction or {}).get("shots") or []:
        if shot.get("scene_id") not in order:
            order.append(shot.get("scene_id"))
    characters: dict[str, dict[str, Any]] = {}
    props: dict[str, dict[str, Any]] = {}
    last_scene = None
    for scene_id in order:
        entry = (scene_graphs or {}).get(scene_id) or {}
        graph = entry.get("graph")
        if not graph or entry.get("error") or scene_id in skip:
            continue
        scene = graph.get("scene") or {}
        zones = {z.get("zone_id"): _clean(z.get("description")) for z in (scene.get("geography") or {}).get("zones") or []}
        time = _clean((scene.get("look") or {}).get("time_of_day"))
        end = sg.end_state(graph) or sg.initial_state(graph)
        for entity_id, c in end["characters"].items():
            if not c["present"]:
                continue
            characters[entity_id] = {
                "entityId": entity_id,
                "name": c.get("name") or "",
                "lastScene": scene_id,
                "place": zones.get(c["zone"]) or "",
                "outfit": _clean(c["outfit"]),
                "condition": _clean(c["condition"]),
                "holding": [_clean(end["props"][p]["description"]) or p for p in c["holding"] if p in end["props"]],
            }
            if places is not None:
                characters[entity_id]["locationRef"] = places.get(scene_id)
        for prop_id, p in end["props"].items():
            props[prop_id] = {
                "propId": prop_id,
                "description": _clean(p["description"]),
                "holder": p["holder"],
                "place": zones.get(p["zone"]) or "",
                "lastScene": scene_id,
            }
            if places is not None:
                props[prop_id]["locationRef"] = places.get(scene_id)
        last_scene = {"sceneId": scene_id, "place": next(iter(zones.values()), ""), "time": time}
        if places is not None:
            last_scene["locationRef"] = places.get(scene_id)
    if last_scene is None:
        return None
    return {
        "version": 1,
        "note": NOTE,
        "lastScene": last_scene,
        "characters": list(characters.values()),
        "props": list(props.values()),
    }


def episode_end_state(
    direction_doc: dict[str, Any] | None,
    script: dict[str, Any] | None = None,
    skip: frozenset[str] | set[str] = frozenset(),
) -> dict[str, Any] | None:
    """The end state from a current direction doc, or None (no graphs, stale, or all failed)."""
    if not sg.graph_is_current(direction_doc):
        return None
    doc = direction_doc or {}
    return end_state_from_graphs(doc.get("direction"), doc.get("sceneGraphs"), script, skip)
