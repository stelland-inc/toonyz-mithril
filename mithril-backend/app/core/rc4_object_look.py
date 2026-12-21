"""One thing looks the same in every picture (Step 6 story audit, 2026-12-19; ``rc4_clip_joins_enabled`` for the pictures,
``rc4_end_picture_enabled`` for a clip in which the thing is taken out).

A phone taken out of a bag during a clip was navy there and pink in the next shot: the clip opens on a picture without it, and
nothing said how it looks. What a thing looks like is the approved Step 3 picture of it; where Step 3 made none (a bag
somebody wears), it is the first picture of the film that shows it. Never a look made up here: with neither, nothing is sent.

Pure: no I/O, no settings, no model call.
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_handoff_carry, rc3_step4_words, rc4_clip_story
from app.core import rc3_scene_graph as sg

_ONLY_A_FACE = ("ECU", "CU")


def label(name: str) -> str:
    return f"how {rc4_clip_story._the(name)} looks"


def only_the_look(name: str) -> str:
    return (f"{label(name)} in this film: take only that from it, the shape, colours and material; nobody's pose, place or "
            "framing")


def without_a_sheet(spec: dict[str, Any] | None, sources: dict[str, Any] | None) -> list[dict[str, str]]:
    """``[{id, name}]``: what somebody in the picture holds or wears that Step 3 has no picture of. Nothing in a picture filled
    by a face, which shows no bag and no hand."""
    if str(((spec or {}).get("framing") or {}).get("size") or "").upper() in _ONLY_A_FACE:
        return []
    linked = rc3_handoff_carry.item_links(spec, sources)
    return [{"id": str(p["entityId"]), "name": _name(p)} for p in (spec or {}).get("props") or []
            if p.get("heldBy") and p.get("entityId") and p["entityId"] not in linked and _name(p)]


def sheet_of(direction_doc: dict[str, Any] | None, shot_id: str, prop_id: str, sources: dict[str, Any] | None) -> str | None:
    """The approved Step 3 picture of a thing somebody holds in this shot (its address), or None."""
    props = [{"entityId": p["id"], "heldBy": p["holder"], "description": p["description"]}
             for p in rc4_clip_story._props_held(direction_doc, shot_id)]
    found = rc3_handoff_carry.item_links(
        {"props": props, "knownCharacters": list(sg.names_for_shot(direction_doc, shot_id))}, sources).get(prop_id)
    return str(((sources or {}).get(found) or {}).get("imageRef") or "") or None if found else None


def shown_in(direction_doc: dict[str, Any] | None, shot_id: str, prop_id: str) -> list[str]:
    """The other shots whose first picture shows the thing with somebody in frame, in the order of the story. Not a shot
    filled by a face, nor one in which it is only taken out later."""
    out = []
    for shot in ((direction_doc or {}).get("direction") or {}).get("shots") or []:
        other = str(shot.get("shot_id"))
        graph = sg._current_graph_with(direction_doc, other) if other != shot_id else None
        if graph is None:
            continue
        shots = sg._scene(graph).get("shots") or []
        index = next(i for i, s in enumerate(shots) if s.get("shot_id") == other)
        prop = (sg.walk(graph)[0][index].get("props") or {}).get(prop_id) or {}
        if not prop.get("holder") or (prop.get("carry") or "hand") not in ("hand", "worn"):
            continue
        if str((shots[index].get("camera") or {}).get("size") or "").upper() in _ONLY_A_FACE and not rc3_step4_words.hands_shown(shot):
            continue
        if str(prop["holder"]) not in (sg.in_frame_of(direction_doc, other) or []):
            continue
        as_spec = {"props": [{"entityId": prop_id, "description": prop.get("description")}]}
        if rc3_step4_words.unnamed_items(direction_doc, other, as_spec):
            continue  # its words know nothing of it, so the picture was asked for without it
        if rc4_clip_story.taken_out_in(direction_doc, other, prop_id):
            continue
        out.append(other)
    return out


def _name(prop: dict[str, Any]) -> str:
    return str(prop.get("description") or "").strip().rstrip(".")
