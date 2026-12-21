"""The approved place records' names for a Direction's staging zones (Guardians ep.1, 2026-12-17). Pure: no I/O.

A staging zone is drawn by the point the approved place record maps it to; its words came from the staging model. Where
the record names the zone, that name is the fact and the model's description is not: requests are built from a loaded
Direction document that carries the names (``rc3_scene_graph.with_place_names``). The stored document never changes."""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_scene_graph as sg
from app.core import rc4_fact_gate as gate

_NOTE = re.compile(r"\s*[(\uff08][^()\uff08\uff09]*[)\uff09]")


def _name(label: Any) -> str:
    """The name in a zone's label: the owner's notes in brackets ("현관문 앞 (은호가 서 있는 곳)", "책상 앞 (staging
    Z_DESK)") say who stands there in some shot, or an ID, and are no part of the place."""
    return " ".join(_NOTE.sub(" ", str(label or "")).split())


def zone_names(direction_doc: dict[str, Any] | None, rooms: dict[str, dict[str, Any]] | None) -> dict[str, dict[str, str]]:
    """``{scene_id: {zone_id: name}}`` from the approved place records of each scene's one layout. A scene in no approved
    layout, or whose shots are bound to more than one, gets none (its shots hold for that), as does a zone two rooms of
    the layout name differently."""
    out: dict[str, dict[str, str]] = {}
    for entry in ((direction_doc or {}).get("sceneGraphs") or {}).values():
        scene = sg._scene((entry or {}).get("graph"))
        if not scene.get("scene_id"):
            continue
        assets = {a for s in scene.get("shots") or [] for a in gate._place_ids(direction_doc, s.get("shot_id"), None)}
        frames = {(rooms[k].get("pack") or {}).get("frameId") for a in assets for k in gate.bound_rooms(rooms, a)}
        if len(frames) != 1:
            continue
        said: dict[str, set[str]] = {}
        for room in (rooms or {}).values():
            pack = room.get("pack") or {}
            if pack.get("frameId") in frames:
                for z in pack.get("zones") or []:
                    if z.get("point") is not None and _name(z.get("label")):
                        said.setdefault(str(z["zoneId"]), set()).add(str(z["label"]))
        # Where only the note tells two zones apart ("안쪽 (현관)", "안쪽 (거실)"), it is part of the name.
        short = {label: _name(label) for labels in said.values() for label in labels}
        shared = {n for n in short.values()
                  if sum(1 for labels in said.values() if n in {short[label] for label in labels}) > 1}
        said = {z: {" ".join(label.split()) if short[label] in shared else short[label] for label in labels}
                for z, labels in said.items()}
        names = {z: next(iter(n)) for z, n in said.items() if len(n) == 1}
        if names:
            out[scene["scene_id"]] = names
    return out


def named(direction_doc: dict[str, Any], rooms: dict[str, dict[str, Any]] | None) -> dict[str, Any]:
    """The loaded document with the names on it (a copy); without any, or with them on it already, the document itself.
    Every reader that is given the approved rooms reads the Direction through this, so a request, the fact check before
    it and a later comparison all say the same. Never store the copy."""
    if not direction_doc or sg.PLACE_NAMES in direction_doc:
        return direction_doc
    names = zone_names(direction_doc, rooms)
    return {**direction_doc, sg.PLACE_NAMES: names} if names else direction_doc
