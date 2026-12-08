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

- ``beyond_zones`` (F-5b): a zone of a roomless place counts as beyond it only when staging's words place it outside
  the door, the dwelling or the building (review R-1); ``unsure_zones``: the zones that only hint at it (the far-side
  warning, nothing else).
- ``side_words`` (F-2): which side of a door a zone is; ``short_door``: "the front door" after the full name (review
  R-6); ``gloss_ajar`` (F-3): the size of "ajar". The sentences themselves are built by the engine (``rc3_state_v2``:
  STAGING's side clause, the through lines, the camera line).
- ``facts_for_shot``: everything the keyframe and the clip need for one shot (the camera line, the outside SET, the
  far side without a picture for F-5a, each person's side for F-8), through the v2 reader ``handoff_facts``.
- ``checklist`` (F-8): the keyframe check's questions, with each person's side asked in a split shot or a shot of the
  far side alone, and no interior question for a shot beyond the place or looking out through its door.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_scene_graph as sg

# F-2: one fixed line after STAGING (and PERFORMANCE). Every other text of a keyframe or clip request that can place
# people or doors (the storyboard's or the video instruction's prose above, the neighbours' continuity notes and the check's
# corrections below) was written without STAGING (review R-6).
STAGING_WINS = ("Where any other text in this request disagrees with STAGING about who stands where or whether a door "
                "is open, STAGING wins.")
# F-3: "ajar", said once per block.
AJAR_GLOSS = "ajar (open only a narrow gap; the door still covers most of the doorway)"
# F-8: the kind of a side question in the keyframe check (soft: it never redraws or blocks).
SIDE = "side"
OPEN_POSITIONS = ("open", "ajar")
_AJAR = re.compile(r"\bajar\b")
# The keyframe check's interior question (``keyframe_checklist``, the place record's elements).
_INTERIOR_QUESTION = "This place has these fixed elements:"

# F-5b (review R-1, spot-check S-1, T-1): words that mention the outside without placing the zone outside the place: a
# window or what it looks at (a view clause, to the end of its clause), a wall, a negation, a Korean view or sound clause
# (from its clause's start to 보이는 / 들리는 / 보인다 / 들린다: "집 밖이 보이는", "문 밖에서 소리가 들리는"), "밖에" not
# tied to a door ("only"), "창밖" / "창문 밖" (outside the window). Removed before the rule reads.
_NOT_A_PLACE = re.compile(
    r"\b(?:not|never|no longer)\s+(?:\w+\s+)?(?:outside|exterior|beyond)\b"
    r"|\b(?:outside|beyond)\s+(?:of\s+)?(?:the\s+|a\s+|an\s+|its\s+|her\s+|his\s+|their\s+|[\w-]+'s\s+)?"
    r"(?:[\w-]+\s+){0,2}?(?:windows?|walls?|view|glass|curtains?)\b"
    r"|\b(?:outside|exterior)\s+(?:walls?|world|light|noise|air|view|windows?)\b"
    r"|\b(?:facing|overlook(?:s|ing)?|look(?:s|ing)?\s+(?:out\s+)?(?:on|onto|over|at|toward|towards)|(?:with\s+)?(?:an?\s+)?"
    r"views?\s+(?:of|over|onto)|windows?\s+(?:over|onto|facing|on|to|looking))\b[^,.;]*"
    r"|[^,.;]*(?:보이는|들리는|보인다|들린다)|창문?\s*밖|(?<![문관집트])\s밖에|^밖에|(?<=[^\s문관집트])밖에",
    re.IGNORECASE)
# An explicit inside phrase: the zone is inside the place, whatever else its words say (spot-check S-1); never inside
# the building, complex or block the place is in ("inside the apartment building", "inside the house's shared
# building": T-2).
_INSIDE = re.compile(
    r"\binside\s+(?:of\s+)?(?:(?:the\s+)?[\w-]+'s\s+|the\s+|a\s+|an\s+|her\s+|his\s+|their\s+)?(?:[\w-]+\s+){0,1}?"
    r"(?:flat|apartment|house|home|unit|studio|dwelling|room|suite)\b"
    r"(?!(?:'s)?\s+(?:[\w-]+\s+)?(?:building|complex|block|tower|estate)\b)|집\s*안|실내|방\s*안",
    re.IGNORECASE)
# A space outside the place's own door, the dwelling or the building.
_DWELLING = (r"(?:front\s+door|main\s+door|entrance(?:\s+door)?|entry\s+door|apartment(?:\s+door)?|flat(?:\s+door)?"
             r"|unit(?:\s+door)?|house(?:\s+door)?|home|building|studio(?:\s+apartment)?|door)")
_INNER_ROOM = frozenset({"bathroom", "bedroom", "kitchen", "closet", "toilet", "study", "nursery", "laundry", "utility",
                         "storage", "wardrobe", "cupboard", "inner", "shower", "pantry", "attic", "loft", "cellar",
                         "basement", "sliding", "room", "suite"})  # "living room", "guest room", "master suite": by their noun
# Groups: the preposition, the words before the door or dwelling, the door or dwelling (T-1: a bare "beyond the door"
# is only a hint).
_ANCHORED = re.compile(
    r"\b(outside|beyond)\s+(?:of\s+)?(?:the\s+|a\s+|an\s+|her\s+|his\s+|their\s+|[\w-]+'s\s+)?"
    rf"((?:[\w-]+\s+){{0,2}}?)({_DWELLING})\b",
    re.IGNORECASE)
# T-1: "… of the study", "… of the guest bedroom" after the door: an inner room's door.
_OF_ROOM = re.compile(r"\s+of\s+(?:the\s+|a\s+|an\s+|her\s+|his\s+|their\s+|[\w-]+'s\s+)?((?:[\w-]+\s+)?[\w-]+)")
# "현관 밖", "문 바깥", "집 밖에": outside that door or the dwelling (never 창문 밖, never an inner room's 방문 밖).
_KO_OUTSIDE = re.compile(r"(?:현관문?|대문|(?<![창방])문|집|아파트)\s*(?:밖|바깥)")
# The zone's own head noun (the last word of its first phrase) when it is a space outside the dwelling: a street, an
# alley, a courtyard (never an inner one: T-1); a corridor, hall, landing, stairwell or lobby of the building
# ("apartment corridor", "hotel corridor"; a stairwell alone may be the flat's own: T-1); 아파트 / 건물 / 공용 복도.
# Anywhere else in the text these nouns describe a view or a neighbour, never the zone (spot-check S-1).
_STREET = frozenset({"street", "alley", "road", "sidewalk", "pavement", "courtyard"})
_SHARED = re.compile(
    r"\b(?:apartment|building|block|common|shared|public|outer|exterior|hotel|motel|office|school)\s+"
    r"(?:[\w-]+\s+){0,2}?(?:corridor|landing|stairwell|stairway|walkway|passage|lobby|stairs)$"
    r"|\b(?:building|common|shared|public|outer|exterior|hotel|motel|school)\s+(?:[\w-]+\s+){0,2}?(?:hallway|hall)$"
    r"|(?:아파트|건물|공용)\s*복도$",
    re.IGNORECASE)
_PHRASE_END = re.compile(
    r"[,;.:]|\s(?:with|by|facing|overlooking|of|in|on|at|near|beside|next|behind|beyond|outside|inside|where|that|"
    r"which|under|over|onto|above|below|from|to|for|and|just|right|directly|leading|between|across|along)\b",
    re.IGNORECASE)
# Words that hint at a space outside the door without placing it there: the far-side warning only (review R-1, T-2).
_HINT = re.compile(r"\b(?:outside|exterior|beyond|corridor|hallway|hall|landing|balcony|stairs|stairwell|stairway|lobby|"
                   r"elevator|porch|yard|rooftop|parking|walkway|street|alley|courtyard)\b|밖|바깥|복도|엘리베이터|문\s*앞|계단",
                   re.IGNORECASE)


def _cleaned(text: Any) -> str:
    return _NOT_A_PLACE.sub(" ", str(text or ""))


def _head_phrase(text: str) -> str:
    """The zone's first phrase, up to its first comma or linking word ("the street" of "the street in front of the
    shop", "a sunny living room" of "a sunny living room facing the street")."""
    match = _PHRASE_END.search(text)
    return (text[:match.start()] if match else text).strip()


def places_outside(text: Any) -> bool:
    """F-5b (review R-1, spot-check S-1, T-1, T-2): the words place the space outside the place's own door, the dwelling or the
    building: "outside / beyond {the front door, the flat, the apartment, the building, the door …}" (never an inner
    room's door), "현관 밖", "문 바깥", "집 밖에" (never the door "of the study"), or a zone whose own head noun is a street, an alley, a courtyard, or the
    building's corridor, hall, landing, stairwell or lobby ("apartment corridor", "hotel corridor", "아파트 복도").
    An explicit inside phrase ("inside the flat", "집 안", "실내"; never "inside the apartment building") always wins. A
    view or sound clause ("facing the street", "looks onto the street", "a view of the courtyard", "…이 보이는",
    "…이 들리는"), a window, a wall, a negation, a "밖에" not tied to a door and "창밖" never count; nor does a bare
    "beyond the door", an inner courtyard or a stairwell with no building word (only hints, T-1)."""
    raw = str(text or "")
    if _INSIDE.search(raw):
        return False
    text = _cleaned(raw)
    if _KO_OUTSIDE.search(text):
        return True
    head = _head_phrase(text)
    words = head.lower().split()
    if (words and words[-1] in _STREET and not set(words[:-1]) & _INNER_ROOM) or _SHARED.search(head):
        return True
    return any(not ({w.lower() for w in m.group(2).split()} & _INNER_ROOM)
               and not (m.group(1).lower() == "beyond" and not m.group(2) and m.group(3).lower() == "door")
               and not ((room := _OF_ROOM.match(text, m.end())) and {w.lower() for w in room.group(1).split()} & _INNER_ROOM)
               for m in _ANCHORED.finditer(text))


def hints_outside(text: Any) -> bool:
    """Review R-1, T-2: the words hint at a space outside (outside, exterior, beyond, a corridor, a hallway or hall, a
    landing, a balcony, stairs, a stairwell or stairway, a lobby, an elevator, a porch, a yard, a rooftop, parking, a
    walkway, a street, an alley, a courtyard, 밖, 바깥, 복도, 엘리베이터, 문 앞, 계단) without placing it there: the far-side warning is raised, nothing else changes. An explicit
    inside phrase gives no hint."""
    raw = str(text or "")
    return not _INSIDE.search(raw) and bool(_HINT.search(_cleaned(raw)))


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
    """F-5b, the conservative rule (review R-1): ``{zone id: {zone_id, description, outside: True}}``
    (``_outside_places``' shape; the description without its final period, review R-10) for each zone of a **roomless**
    place that staging describes, that is one side of an opening between two described zones, whose words place it
    outside the door, the dwelling or the building (``places_outside``), and whose opening's other side is not placed
    outside too (two outside sides: neither is beyond). A place with a room is left to its room's geometry: ``{}``."""
    if not roomless:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for _opening_id, a, b in relevant_openings(zones, openings):
        for zone, other in ((a, b), (b, a)):
            if places_outside(described(zones, zone)) and not places_outside(described(zones, other)):
                out.setdefault(zone, {"zone_id": zone, "description": described(zones, zone), "outside": True})
    return out


def unsure_zones(zones: dict[str, Any], openings: dict[str, Any], roomless: bool) -> set[str]:
    """Review R-1: the zones of a roomless place that may be beyond it but are not placed there (``hints_outside``, not
    ``places_outside``), on one side of an opening whose other side hints at nothing: today's behaviour is kept for
    them, and the far-side warning (F-5a) is raised when a shot shows or looks into one."""
    if not roomless:
        return set()
    out: set[str] = set()
    for _opening_id, a, b in relevant_openings(zones, openings):
        for zone, other in ((a, b), (b, a)):
            text, across = described(zones, zone), described(zones, other)
            if (hints_outside(text) and not places_outside(text)
                    and not hints_outside(across) and not places_outside(across)):
                out.add(zone)
    return out


def side_words(zone: Any, other: Any, beyond: dict[str, Any]) -> str | None:
    """Which side of the door ``zone`` is: "the outside" for a zone beyond the place, "the inside" facing one; None
    for two zones of one place (review R-6: the clause then names the zone across the door instead)."""
    if zone in beyond:
        return "the outside"
    if other in beyond:
        return "the inside"
    return None


_SHORT_DOOR = re.compile(
    r"\b(?:(?:front|back|main|entrance|sliding|kitchen|bathroom|bedroom|fire|glass|metal|steel|wooden|patio|garden|"
    r"balcony|apartment|flat|cellar|side)\s+)?(?:door|gate|doorway|archway)\b", re.IGNORECASE)


def short_door(names: dict[str, str]) -> dict[str, str]:
    """Review R-6: ``{opening id: "the front door"}``, the door's short name (its last word "door", "gate", "doorway" or
    "archway", with at most one kind word before it) for each named door whose short name no other door shares; a bare
    "the door" only when it is the only named door (spot-check S-4); a door with no such word, or one sharing it, is
    absent (its full name is used every time)."""
    found = {oid: m.group(0).lower() for oid, name in names.items() if (m := _SHORT_DOOR.search(str(name or "")))}
    several = sum(1 for name in names.values() if str(name or "").strip()) > 1
    return {oid: f"the {short}" for oid, short in found.items()
            if list(found.values()).count(short) == 1 and short.lower() != str(names[oid]).strip().lower()
            and not (several and " " not in short)}  # spot-check S-4: a bare "the door" only when it is the one door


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
    """F-8: the keyframe check's questions (``rc3_visual_qa.keyframe_checklist``) with, for a split shot or a shot of
    the far side alone (``facts["sides"]``), one soft question per named person, "Is {name} {in zone, on side of the
    door}, not in {the other zone}?", before the place questions; and, for a shot whose camera or zone is beyond the
    place or that looks out through its door (``facts["set"]``), without the interior question. Renumbered (the checklist's own numbering, so nothing to change gives the same list). No facts or no items:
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
