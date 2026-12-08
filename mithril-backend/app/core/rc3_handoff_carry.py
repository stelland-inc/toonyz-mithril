"""CD-105 (audit ``cd105-2026-12-08/00-audit.md``; owner, 2026-12-08: "make sure no information gets lost between
steps"): which side of a door each person is on, what lies beyond an open door, how far "ajar" is open and where the
camera stands, carried from the walked scene graph into the keyframe and the clip. Behind
``rc3_handoff_carry_enabled`` (off: nothing here is called, and no reader gets a new argument).

The 2026-12-07 demo's scene 3 sent the right zones (Narin in the entryway, Eunho in the corridor outside her front
door), and the image model still drew Eunho inside the flat three times: every rule that keeps a person on the far
side of a door assumed a Background Bible room, and the place had none; FRAMING never said where the camera stood; the
storyboard text above STAGING said otherwise and nothing said which wins.

Pure: no I/O, no settings. Zones and doors are named by staging's descriptions (or the Bible's door name), never by
an ID. A stamped scene's state is read only through its registered v2 reader (``sg._v2``; never an import of the
engine): with the readers off, ``facts_for_shot`` fails closed like every stamped read. An unstamped (v1) scene has no
facts.

- ``beyond_zones`` (F-5b): a zone of a roomless place counts as beyond it when staging's own words say so.
- ``side_words`` (F-2): which side of a door a zone is; ``gloss_ajar`` (F-3): the size of "ajar". The sentences
  themselves are built by the engine (``rc3_state_v2``: STAGING's side clause, the through lines, the camera line).
- ``facts_for_shot``: everything the keyframe and the clip need for one shot (the camera line, the outside SET, the
  far side without a picture for F-5a, each person's side for F-8), through the v2 reader ``handoff_facts``.
- ``checklist`` (F-8): the keyframe check's questions, with each person's side asked in a split shot and no interior
  question for a shot beyond the place.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_scene_graph as sg

# F-2: one fixed line after STAGING (and PERFORMANCE). "The text above" is the storyboard's in a keyframe and the video
# instruction's in a clip: both were written by a model that never saw STAGING.
STAGING_WINS = ("Where the text above disagrees with STAGING about who stands where or whether a door is open, STAGING "
                "wins.")
# F-3: "ajar", said once per block.
AJAR_GLOSS = "ajar (open only a narrow gap; the door still covers most of the doorway)"
# F-8: the kind of a side question in the keyframe check (soft: it never redraws or blocks).
SIDE = "side"
OPEN_POSITIONS = ("open", "ajar")
# F-5b: staging's words for a space beyond the place. Whole words only ("outsider" is not "outside").
_OUTSIDE = re.compile(r"\b(?:outside|exterior)\b|밖", re.IGNORECASE)
_AJAR = re.compile(r"\bajar\b")
# The keyframe check's interior question (``keyframe_checklist``, the place record's elements).
_INTERIOR_QUESTION = "This place has these fixed elements:"


def says_outside(text: Any) -> bool:
    """F-5b: the words say the space is outside: ``outside`` or ``exterior`` as a whole word (any case), or ``밖``."""
    return bool(_OUTSIDE.search(str(text or "")))


def described(zones: dict[str, Any], zone_id: Any) -> str | None:
    """Staging's description of a zone without its final period, or None (not a zone, or not described)."""
    if not isinstance(zone_id, str):
        return None
    text = str((zones.get(zone_id) or {}).get("description") or "").strip().rstrip(".")
    return text or None


def relevant_openings(zones: dict[str, Any], openings: dict[str, Any]) -> list[tuple[str, str, str]]:
    """``(opening id, side, other side)`` for each opening between two different zones staging describes, in scene
    order. Only these carry words: a side staging does not describe is the room geometry's (``_outside_places``)."""
    out = []
    for opening_id, opening in openings.items():
        between = opening.get("between") if isinstance(opening, dict) else None
        if not isinstance(between, list) or len(between) != 2:
            continue
        a, b = between
        if a != b and described(zones, a) and described(zones, b):
            out.append((opening_id, a, b))
    return out


def other_side(a: str, b: str, zone: Any) -> str:
    """The side of the opening ``(a, b)`` that ``zone`` is not on."""
    return b if zone == a else a


def beyond_zones(zones: dict[str, Any], openings: dict[str, Any], roomless: bool) -> dict[str, dict[str, Any]]:
    """F-5b, the conservative rule: ``{zone id: {zone_id, description, outside: True}}`` (``_outside_places``' shape)
    for each zone of a **roomless** place that staging describes, that is one side of an opening between two described
    zones, whose words say outside (``says_outside``), and whose opening's other side does not say outside too (two
    outside sides: neither is beyond). A place with a room is left to its room's geometry: ``{}``."""
    if not roomless:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for _opening_id, a, b in relevant_openings(zones, openings):
        for zone, other in ((a, b), (b, a)):
            if says_outside(described(zones, zone)) and not says_outside(described(zones, other)):
                out.setdefault(zone, {"zone_id": zone, "description": zones[zone]["description"], "outside": True})
    return out


def side_words(zone: Any, other: Any, beyond: dict[str, Any]) -> str:
    """Which side of the door ``zone`` is: "the outside" for a zone beyond the place, "the inside" facing one, else
    "that side" (two zones of one place)."""
    if zone in beyond:
        return "the outside"
    if other in beyond:
        return "the inside"
    return "that side"


def gloss_ajar(lines: list[str], indices: set[int] | frozenset[int]) -> list[str]:
    """F-3: ``lines`` with the first "ajar" among the lines at ``indices`` (STAGING passes its door lines: never a
    place description; an event sentence never says a door's position) glossed as ``AJAR_GLOSS``; the rest unchanged.
    A copy."""
    out = list(lines)
    for index in sorted(indices):
        if _AJAR.search(out[index]):
            out[index] = _AJAR.sub(AJAR_GLOSS, out[index], count=1)
            break
    return out


def facts_for_shot(direction_doc: dict[str, Any] | None, shot_id: str, first_frame: bool = True) -> dict[str, Any] | None:
    """What the keyframe and the clip carry for ``shot_id``, from its stamped graph's v2 reader ``handoff_facts``
    (``rc3_state_v2.handoff_facts_v2``), or None: no current graph holds the shot, or its graph is unstamped (v1: no
    door positions, no room geometry). With the v2 readers not registered it fails closed (``StampedGraphError``), as
    the shot's STAGING would."""
    graph = sg._current_graph_with(direction_doc, shot_id)
    if not sg._stamped(graph):
        return None
    return sg._v2("handoff_facts", direction_doc, shot_id, first_frame=first_frame)


def checklist(items: list[dict[str, Any]] | None, facts: dict[str, Any] | None) -> list[dict[str, Any]] | None:
    """F-8: the keyframe check's questions (``rc3_visual_qa.keyframe_checklist``) with, for a split shot, one soft
    question per person, "Is {name} {in zone, on side of the door}, not in {the other zone}?", before the place
    questions; and, for a shot whose camera or zone is beyond the place (``facts["set"]``), without the interior
    question. Renumbered (the checklist's own numbering, so nothing to change gives the same list). No facts or no items:
    the list as it was."""
    import app.core.rc3_visual_qa as vq

    if not items or not facts:
        return items
    out = [{k: v for k, v in item.items() if k != "id"} for item in items]
    if facts.get("set"):
        out = [i for i in out if not (i.get("kind") == "place"
                                      and str(i.get("question") or "").startswith(_INTERIOR_QUESTION))]
    sides = [vq._item(SIDE, vq.SOFT, f"Is {s['name']} {s['clause']}, not in {s['other']}?", "yes",
                      f"redraw with {s['name']} {s['clause']}, not in {s['other']}") for s in facts.get("sides") or []]
    at = next((n for n, i in enumerate(out) if i.get("kind") in ("place", "text")), len(out))
    return vq._numbered(out[:at] + sides + out[at:])
