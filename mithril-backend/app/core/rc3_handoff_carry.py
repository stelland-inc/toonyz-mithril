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

CD-106 (the same switch; audit F-6, the 06 half, F-7, F-4b):

- ``shot_facts``: each shot's facts for the storyboard (05) and the video instructions (06), through the same reader
  with ``shot_facts=True``: who is where at the first frame, the doors, what is held, what happens after the first frame
  and the doors at the end;
- ``item_links`` (F-7): which held prop is a Step 3 item with a drawn sheet, by a code-side map (never a staging
  prompt change), so ``rc3_shot_spec.validate`` adds the item's sheet;
- ``checklist`` also counts a close-up's partner at the frame edge (F-4b) and asks for a shoulder, not for nobody.
"""

from __future__ import annotations

import re
from collections import Counter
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
# CD-106 F-4b: the kind of a close-up partner's question in the keyframe check (soft: it never acts).
EDGE_KIND = "edge"
_EXACTLY = re.compile(r"Are there exactly [^?]*\?$")
# CD-106 F-7: an ID's words ("I_NARIN_PHONE" → narin, phone) and a description's.
_ID_SPLIT = re.compile(r"[^a-z0-9]+")
_WORDS = re.compile(r"[a-z0-9]+")
# Fix pass R-3: the only compounds that carry a key word, each a whole word (the whole-word rule alone would miss the
# demo's "smartphone"; an open-ended tail rule linked "microphone", "whiskey", "newsletter", "flowering").
COMPOUNDS: dict[str, tuple[str, ...]] = {"phone": ("smartphone", "cellphone", "handphone")}
# N-4: the words that may follow a key word that names the thing itself ("a phone with its screen lit", "a phone in her
# hand"); any other word after it makes the key word a modifier ("a phone case", "a phone charger"): no link.
_AFTER_A_NOUN = frozenset({
    "with", "in", "on", "of", "from", "that", "which", "and", "or", "at", "to", "for", "by", "near", "under", "over",
    "beside", "against", "while", "as", "is", "was", "the", "a", "an", "its", "his", "her", "their"})
_TOKENS = re.compile(r"[a-z0-9']+|[,.;:()!?]")
# N-2: a door word as a whole word ("outdoor" and "indoor" are none), as the door test reads it.
_DOOR_WORD = re.compile(r"\bdoors?\b|문(?![가-힣])|현관", re.IGNORECASE)

# F-5b (review R-1, spot-check S-1, T-1): words that mention the outside without placing the zone outside the place: a
# window or what it looks at (a view clause, to the end of its clause), a wall, a negation, a Korean view or sound clause
# (from its clause's start to 보이는 / 들리는 / 보인다 / 들린다: "집 밖이 보이는", "문 밖에서 소리가 들리는"), "밖에" not
# tied to a door ("only"), "창밖" / "창문 밖" (outside the window). Removed before the rule reads.
_NOT_A_PLACE = re.compile(
    r"\b(?:not|never|no longer)\s+(?:\w+\s+)?(?:outside|exterior|beyond)\b"
    r"|\b(?:outside|beyond)\s+(?:of\s+)?(?:the\s+|a\s+|an\s+|its\s+|her\s+|his\s+|their\s+|[\w-]+['’]s\s+)?"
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
    r"\binside\s+(?:of\s+)?(?:(?:the\s+)?[\w-]+['’]s\s+|the\s+|a\s+|an\s+|her\s+|his\s+|their\s+)?(?:[\w-]+\s+){0,1}?"
    r"(?:flat|apartment|house|home|unit|studio|dwelling|room|suite)\b"
    r"(?!(?:['’]s)?\s+(?:[\w-]+\s+)?(?:building|complex|block|tower|estate)\b)|집\s*안|실내|방\s*안",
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
    r"\b(outside|beyond)\s+(?:of\s+)?(?:the\s+|a\s+|an\s+|her\s+|his\s+|their\s+|[\w-]+['’]s\s+)?"
    rf"((?:[\w-]+\s+){{0,2}}?)({_DWELLING})\b",
    re.IGNORECASE)
# T-1: "… of the study", "… of the guest bedroom" after the door: an inner room's door.
_OF_ROOM = re.compile(r"\s+of\s+(?:the\s+|a\s+|an\s+|her\s+|his\s+|their\s+|[\w-]+['’]s\s+)?((?:[\w-]+\s+)?[\w-]+)")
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


def without_nobody(facts: Any) -> Any:
    """The shots' facts without "nobody blocks it" said as a null at every door: a frame's text called a door that
    nobody stood at "currently blocked by null" (paid test 2026-12-19). Every other fact is as given."""
    if isinstance(facts, dict):
        return {k: without_nobody(v) for k, v in facts.items() if not (k in ("blocked_by", "held_by") and v is None)}
    return [without_nobody(v) for v in facts] if isinstance(facts, list) else facts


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


def partner_words(depth: Any, through: Any = False) -> str:
    """F-4b, fix pass R-6: how a close-up's partner is drawn: a foreground one as a shoulder at the frame edge, a
    background one small and blurred (seen through the open doorway when they stand across it)."""
    if depth == "back":
        return f"only small and blurred in the background{', seen through the open doorway' if through else ''}, no face"
    return "only a blurred shoulder at the frame edge, no face"


def facts_for_shot(direction_doc: dict[str, Any] | None, shot_id: str, first_frame: bool = True,
                   shot_facts: bool = False, partners: bool = False, consistency: bool = False,
                   performance: bool = False, face_hidden: set[str] | None = None,
                   viewpoint: bool = False) -> dict[str, Any] | None:
    """What the keyframe and the clip carry for ``shot_id``, from its stamped graph's v2 reader ``handoff_facts``
    (``rc3_state_v2.handoff_facts_v2``), or None: no current graph holds the shot, or its graph is unstamped (v1: no
    door positions, no room geometry). With the v2 readers not registered it fails closed (``StampedGraphError``), as
    the shot's STAGING would. ``shot_facts`` (CD-106): with the keys ``shotFacts`` and ``partners`` too; passed to the
    reader only when asked, so CD-105's calls read exactly what they read before. ``partners`` (fix pass R-11, the
    keyframe's read): ``partners`` only. ``consistency`` (CD-109, ``rc3_step45_consistency_enabled``): the keys
    ``threshold``, ``doors`` and ``outfits`` too, and with ``performance`` (G) the first frame's PERFORMANCE block
    (``face_hidden``: C-01's); passed only when asked."""
    graph = sg._current_graph_with(direction_doc, shot_id)
    if not sg._stamped(graph):
        return None
    return sg._v2("handoff_facts", direction_doc, shot_id, first_frame=first_frame,
                  **({"shot_facts": True} if shot_facts else {}), **({"partners": True} if partners else {}),
                  **({"consistency": True} if consistency else {}),
                  **({"performance": True} if consistency and performance else {}),
                  **({"face_hidden": set(face_hidden)} if consistency and performance and face_hidden else {}),
                  **({"viewpoint": True} if viewpoint else {}))


def shot_facts(direction_doc: dict[str, Any] | None, shot_ids: list[Any], keyframe_fixes: bool = True,
               room_sets: dict[str, Any] | None = None, skipped: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """CD-106 F-6 and the 06 half: the facts of each of ``shot_ids`` (``facts_for_shot(..., shot_facts=True)``), in
    that order, leaving out a shot no current stamped graph holds. ``keyframe_fixes`` (``rc3_keyframe_fixes_enabled``):
    the keyframe's own cast rule (who is present at the start; a close-up's subject and its partners), so 05 and 06 are
    told who the keyframe shows. Never first-frame mode: nothing here binds a keyframe as a clip's opening frame.

    Fix pass: a shot of a scene the engine could not walk (``ENGINE_ERROR``, ``ROOM_UNAVAILABLE``) is left out and, when
    ``skipped`` is a list, recorded there as ``{sceneId, reason, shots}`` (R-1); each shot's single door is named once
    in full and then by its short name, the place set's own (``room_sets``, R-5, R-9); its end is left out when it is
    the start. Fails closed with the readers off and on a malformed stamp."""
    out = []
    for shot_id in shot_ids:
        facts = facts_for_shot(direction_doc, shot_id, first_frame=keyframe_fixes, shot_facts=True)
        if not facts:
            continue
        if "unwalked" in facts:
            if skipped is not None:
                entry = next((e for e in skipped if e["sceneId"] == facts["sceneId"]), None)
                if entry is None:
                    entry = {"sceneId": facts["sceneId"], "reason": facts["unwalked"], "shots": []}
                    skipped.append(entry)
                entry["shots"].append(shot_id)
            continue
        out.append(_short_doors(facts["shotFacts"], _set_door(direction_doc, shot_id, room_sets)))
    return out


def _door_like(name: Any) -> bool:
    """N-2: the name holds a door word as a whole word ("front door", "현관"; never "outdoor bench")."""
    return _DOOR_WORD.search(str(name or "")) is not None


def _set_door(direction_doc: dict[str, Any] | None, shot_id: Any, room_sets: dict[str, Any] | None) -> str | None:
    """R-5: the place set's own name for the shot's door: the one fixed element named as a door in the room sets
    (``rc3_room_rules.room_sets``) of the shot's backgrounds, or None (none, or more than one)."""
    shot = next((s for s in ((direction_doc or {}).get("direction") or {}).get("shots") or []
                 if s.get("shot_id") == shot_id), {})
    found: list[str] = []
    for asset_id in shot.get("asset_ids") or []:
        # a room set is keyed by its background's asset ID without "BG:"; no other asset is a key
        for element in ((room_sets or {}).get(str(asset_id).removeprefix("BG:")) or {}).get("fixed_elements") or []:
            if _door_like(element) and element not in found:
                found.append(element)
    return found[0] if len(found) == 1 else None


def _short_doors(facts: dict[str, Any], set_name: str | None) -> dict[str, Any]:
    """R-9 (and R-5): a shot with one named door names it once in full (``looks_like``) and then by its short name,
    the place set's (``set_name``), else "door" for a door; two doors, or an opening that is no door, keep their full
    names. ``doors_at_end_of_shot`` is left out when it is the start. A copy is not made: ``facts`` is the reader's."""
    start = facts["start_frame"]
    end = facts.get("doors_at_end_of_shot")
    names = {d["door"] for d in [*start["doors"], *(end or [])]}
    full = next(iter(names)) if len(names) == 1 else None
    # N-2: the room set's name only for the same opening: its words other than the door word are all in staging's name
    # ("front door" for "… wooden front door of …", never for "glass sliding door to the balcony").
    if set_name and full:
        own = {w for w in _WORDS.findall(_DOOR_WORD.sub(" ", set_name.lower()))}
        set_name = set_name if own <= set(_WORDS.findall(full.lower())) else None
    # The door's short name: the room set's own when it says more than the door word; else STAGING's short name for it
    # (``short_door``, CD-105: "front door"), so the facts and STAGING agree; else "door" for a door. A one-word name
    # ("door", the Bible's) is already short: nothing to shorten.
    if set_name and not _WORDS.findall(_DOOR_WORD.sub(" ", set_name.lower())):
        set_name = None
    staged = short_door({0: full}).get(0, "").removeprefix("the ") if full else ""
    short = (set_name or staged or ("door" if _door_like(full) else None)) if full and " " in full.strip() else None
    if short:
        # every mention of the full name, as STAGING's words put it ("the pale wooden front door …", "the closed …")
        mention = re.compile(r"\b(?:the\s+)?(closed\s+)?" + re.escape(full) + r"\b", re.IGNORECASE)

        def say(text: Any) -> Any:
            return mention.sub(lambda m: f"the {m.group(1) or ''}{short}", text) if isinstance(text, str) else text

        for group in ("in_frame", "partly_in_frame", "not_in_frame", "lying"):
            for entry in start[group]:
                entry["where"] = say(entry["where"])
                if "facing" in entry:
                    entry["facing"] = say(entry["facing"])
        start["camera"] = say(start["camera"])
        facts["during_shot_after_start_frame"] = [say(x) for x in facts["during_shot_after_start_frame"]]
        for doors in (start["doors"], end or []):
            doors[:] = [{"door": short, "looks_like": full, **{k: v for k, v in d.items() if k != "door"}}
                        for d in doors]
    if end == start["doors"]:
        facts.pop("doors_at_end_of_shot")
    return facts


def _id_words(entity: Any) -> list[str]:
    """An ID's words without its one-letter kind: "C_NARIN_PRESENT" → ["narin", "present"], "I_PHONE" → ["phone"]."""
    words = [w for w in _ID_SPLIT.split(str(entity).lower()) if w]
    return words[1:] if len(words) > 1 and len(words[0]) == 1 else words


def _carries(description: Any, key: str, others: set[str] | frozenset[str] = frozenset()) -> bool:
    """F-7, fix pass R-3: ``key`` is a whole word of the description, or its plural, or one of its known compounds
    (``COMPOUNDS``) or theirs; never part of a longer word ("microphone", "whiskey", "newsletter"). N-4: and it names
    the thing itself: what follows it is nothing, a punctuation mark or a word of ``_AFTER_A_NOUN``, never another noun
    ("a phone case", "a phone charger cable": no link; in doubt, no link). Nor is it the second half of a compound
    whose first word is another item's key word (``others``: "a key ring" is neither the key nor the ring)."""
    forms = {f for word in (key, *COMPOUNDS.get(key, ())) for f in (word, f"{word}s", f"{word}es")}
    tokens = _TOKENS.findall(str(description or "").lower())
    for n, token in enumerate(tokens):
        after = tokens[n + 1] if n + 1 < len(tokens) else None
        before = tokens[n - 1] if n else None
        if token in forms and (after is None or not after[0].isalnum() or after in _AFTER_A_NOUN) \
                and before not in others:
            return True
    return False


def _family(character: Any) -> list[str]:
    """R-3: a character's life-stage family, by the character registry's own grouping (``name_part``): the ID's words
    without its kind and its variant markers ("C_NARIN_CHILD" → ["narin"]; "C_MOM_OF_NARIN" → ["mom", "of", "narin"])."""
    from app.core.character_registry import name_part

    part = name_part({"variants": [{"id": str(character)}]})
    return [w for w in _ID_SPLIT.split((part or "").lower()) if w]


def item_links(spec: dict[str, Any] | None, asset_sources: dict[str, Any] | None) -> dict[str, str]:
    """F-7: ``{prop id: item asset id}`` for each prop a visible person holds in the shot spec (``props`` with
    ``heldBy``: in hand or worn, never pocketed) that is a Step 3 item with a drawn sheet (``ITEM:`` with an
    ``imageRef``). By the item's ID (staging reused it), or by its words (fix pass R-3): the item ID opens with its
    owner's life-stage family (``_family``: the longest family of a known character that its words begin with) when it
    names one, and the rest are its key words; every key word is a whole word of the prop's description (``_carries``),
    and an owned item links only in the hands of that family. One to one: a prop two items match, or an item two props
    match, has no link; a wrong mandatory reference is worse than a missing one."""
    if not spec:
        return {}
    families = {tuple(_family(c)) for c in spec.get("knownCharacters") or []} - {()}
    items = {}
    for asset_id, source in (asset_sources or {}).items():
        if str(asset_id).startswith("ITEM:") and (source or {}).get("imageRef"):
            entity = asset_id.split(":", 1)[1]
            words = _id_words(entity)
            owner = max((f for f in families if len(f) < len(words) and tuple(words[:len(f)]) == f), key=len,
                        default=())
            items[asset_id] = (entity, owner, words[len(owner):])
    keys = {k for _entity, _owner, key in items.values() for k in key}
    links: dict[str, str] = {}
    for prop in spec.get("props") or []:
        prop_id, holder = prop.get("entityId"), prop.get("heldBy")
        if not holder:
            continue
        found = [asset_id for asset_id, (entity, owner, key) in items.items()
                 if prop_id == entity or (key and all(_carries(prop.get("description"), k, keys - {k}) for k in key)
                                          and (not owner or tuple(_family(holder)) == owner))]
        if len(found) == 1:
            links[prop_id] = found[0]
    taken = Counter(links.values())
    return {prop_id: asset_id for prop_id, asset_id in links.items() if taken[asset_id] == 1}


def _with_partners(items: list[dict[str, Any]], partners: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """F-4b, fix pass R-2 and R-6: the hard head count is told not to count a partner (its number, ``names`` and
    correction stay the cast's, so a missing shoulder never asks for a full second figure and never acts), and each
    partner's "Is {name} visible? → no" becomes a soft question for a shoulder at the frame edge (a foreground partner)
    or a small blurred figure in the background (a background one)."""
    import app.core.rc3_visual_qa as vq

    absent = {f"Is {p['name']} visible?": p for p in partners}
    kinds = []
    for p in partners:
        # N-3: a background partner by name, so a genuine stray figure in the background is still counted
        kind = f"{p['name']}, small and blurred in the background" if p.get("depth") == "back" else \
            "a blurred shoulder at the frame edge"
        if kind not in kinds:
            kinds.append(kind)
    note = f"Do not count {' or '.join(kinds)}. "
    out = []
    for item in items:
        if item.get("kind") == "crowd" and item.get("count") is not None:
            item = {**item, "question": _EXACTLY.sub(lambda m: note + m.group(0), item["question"])}
        elif item.get("kind") == "absent" and item.get("question") in absent:
            p = absent[item["question"]]
            if p.get("depth") == "back":
                question = f"Is {p['name']} shown only small and blurred in the background, with no face?"
                correction = f"redraw with {p['name']} only small and blurred in the background, no face"
            else:
                side = f"{p['side']} " if p.get("side") in ("left", "right") else ""
                question = f"Is {p['name']} shown only as a blurred shoulder at the frame edge, with no face?"
                correction = f"redraw with {p['name']} only as a blurred shoulder at the {side}frame edge, no face"
            item = vq._item(EDGE_KIND, vq.SOFT, question, "yes", correction)
        out.append(item)
    return out


def checklist(items: list[dict[str, Any]] | None, facts: dict[str, Any] | None) -> list[dict[str, Any]] | None:
    """F-8: the keyframe check's questions (``rc3_visual_qa.keyframe_checklist``) with, for a split shot or a shot of
    the far side alone (``facts["sides"]``), one soft question per named person, "Is {name} {in zone, on side of the
    door}, not in {the other zone}?", before the place questions; and, for a shot whose camera or zone is beyond the
    place or that looks out through its door (``facts["set"]``), without the interior question. CD-106 F-4b: with
    ``facts["partners"]`` (only from ``facts_for_shot`` with ``partners`` or ``shot_facts``), the head count does not
    count a partner and each is asked for softly (``_with_partners``). Renumbered (the checklist's own numbering, so
    nothing to change gives the same list). No facts or no items: the list as it was."""
    import app.core.rc3_visual_qa as vq

    if not items or not facts:
        return items
    out = [{k: v for k, v in item.items() if k != "id"} for item in items]
    if facts.get("partners"):
        out = _with_partners(out, facts["partners"])  # CD-106 F-4b
    if facts.get("set") or facts.get("threshold"):  # CD-109 D: a threshold shot shows no interior either
        out = [i for i in out if not (i.get("kind") == "place"
                                      and str(i.get("question") or "").startswith(_INTERIOR_QUESTION))]
    sides = [vq._item(SIDE, vq.SOFT, f"Is {s['name']} {s['clause']}, not in {s['other']}?", "yes",
                      f"redraw with {s['name']} {s['clause']}, not in {s['other']}") for s in facts.get("sides") or []]
    at = next((n for n, i in enumerate(out) if i.get("kind") in ("place", "text")), len(out))
    return vq._numbered(out[:at] + sides + out[at:])


# --- CD-109 (``rc3_step45_consistency_enabled``; with this module's switch and the scene graph on) ---------------------
# The keyframe request fixes of the Step 4/5 consistency initiative (2026-12-09 demo, Step 5). Each is used only by the
# keyframe worker with the switch on; off, nothing here is called.

# A: an edge partner's LOOK line says only what the frame edge can show.
EDGE_LOOK = "{name} (only at the frame edge, never the face; hair and outfit only)"
# C: the label of the place's interior picture when the camera stands outside its door.
BEHIND_DOOR = "the room behind the door: only what the open doorway shows"
# D: the label of the place's picture at a threshold shot.
THRESHOLD_PICTURE = "the place inside the door: only for the look of its door and entryway"
DEMOTED, OMITTED = "demoted", "omitted"
# E: a shot that stages a door open, ajar, opening or closing with no hinge or swing known.
DOOR_SWING_UNKNOWN = "DOOR_SWING_UNKNOWN"


def _hair_outfit_of_look(look: dict[str, Any]) -> tuple[str | None, str | None]:
    parts = (look or {}).get("parts") or {}
    hair = ", ".join(str(parts[f]) for f in ("hairColour", "hairStyle") if parts.get(f)) or None
    return hair, (str(parts["outfit"]) if parts.get("outfit") else None)


def edge_look_lines(partners: list[dict[str, Any]] | None, *, looks: dict[str, dict[str, Any]] | None = None,
                    cards: dict[str, dict[str, Any]] | None = None, hairs: dict[str, str] | None = None,
                    outfits: dict[str, Any] | None = None) -> list[str]:
    """A (S01_SH02 of the demo: the partner's silver hair drawn black): one LOOK line per close-up partner at the frame
    edge (``facts["partners"]``), limited to hair and outfit, never the face: "{name} (only at the frame edge, never the
    face; hair and outfit only): hair …; wearing …." From the partner's approved look (``looks``, C-06), else its sheet
    card (``cards``), else the hair phrases of its sheet's description (``hairs``: the caller's
    ``rc3_scene_graph.identity_text(description, only=HAIR)``; no outfit there). An outfit
    the first frame has changed (``outfits``, the facts' own) replaces the sheet's. A partner with nothing to say gets
    no line. Pure."""
    lines = []
    for p in partners or []:
        entity, name = p.get("entityId"), p.get("name")
        if not entity or not name:
            continue
        hair: str | None = None
        outfit: str | None = None
        if (looks or {}).get(entity):
            hair, outfit = _hair_outfit_of_look(looks[entity])
        elif (cards or {}).get(entity):
            card = cards[entity]
            hair, outfit = card.get("hair") or None, card.get("costume") or None
        else:
            hair = (hairs or {}).get(entity) or None
        changed = (outfits or {}).get(entity)
        if changed:
            outfit = changed
        said = [x for x in ((f"hair {hair}" if hair else None), (f"wearing {outfit}" if outfit else None)) if x]
        if said:
            lines.append(f"{EDGE_LOOK.format(name=name)}: {'; '.join(said)}.")
    return lines


def with_edge_looks(look: str | None, lines: list[str]) -> str | None:
    """A: the LOOK block with the edge partners' lines after the cast's (a block of its own when the cast had none)."""
    if not lines:
        return look
    if look:
        return "\n".join([look, *lines])
    return "\n".join(["LOOK (keep exactly, as on each character's sheet):", *lines])


def edge_hidden_names(partners: list[dict[str, Any]] | None, face_hidden: set[str] | frozenset[str],
                      names: list[str]) -> list[str]:
    """A: ``names`` (the source constraints' hidden faces in frame) with each edge partner whose face the source hides,
    once each, in order."""
    out = list(names)
    for p in partners or []:
        if p.get("entityId") in face_hidden and p.get("name") and p["name"] not in out:
            out.append(p["name"])
    return out


def outside_picture(facts: dict[str, Any] | None) -> str | None:
    """C: what becomes of the place's interior picture in a shot whose camera or zone is beyond the place
    (``facts["set"]`` without ``doorway``: the camera does not stand inside): ``DEMOTED`` (optional, labelled as the
    room behind the door) when the frame can see into the room (someone in frame stands in a zone not beyond it, or the
    set's door is open or ajar at the start or moves in the shot), else ``OMITTED`` (only the far side is shown); None
    for any other shot."""
    outside = (facts or {}).get("set")
    if not outside or outside.get("doorway"):
        return None
    shown, beyond = set(facts.get("shown") or []), set(facts.get("beyond") or [])
    door = outside.get("door")
    entries = [d for d in facts.get("doors") or [] if d.get("door") == door] if door else list(facts.get("doors") or [])
    open_now = any(d.get("position") in OPEN_POSITIONS or d.get("moves") for d in entries)
    return DEMOTED if (shown - beyond) or open_now else OMITTED


_PRINTED_OBJECT = re.compile(r"([^;:,()\n]+?)\s*\(([^()]*)\)")


# How the world model's WORLD block words a door's hinge and swing (``rc3_world_model.door_words``): a swing stated there
# is stated.
HINGED = "hinged on its"
OPENING_INTO = "opening into the"
SWING_WORDS = (HINGED, OPENING_INTO)


def _swung_names(text: str | None) -> list[str]:
    """The names of the objects ``text`` (an approved room's SET block, ``rc3_approved_room_text.object_text``, or the
    world model's WORLD block) prints with a hinge side or a swing, lower-cased, without "the "."""
    from app.core.rc3_approved_room_text import HINGE_WORDS, OPENS_WORDS

    words = (*HINGE_WORDS.values(), *OPENS_WORDS.values(), *SWING_WORDS)
    out = []
    for name, inner in _PRINTED_OBJECT.findall(text or ""):
        name = name.strip().lstrip("-").strip().lower().removeprefix("the ").strip()
        if name and any(w in inner for w in words):
            out.append(name)
    return out


def doors_swing_unknown(facts: dict[str, Any] | None, printed: str | None) -> list[str]:
    """E (review L4: per door): the doors the shot stages open or ajar at its start, or opens or closes, whose own hinge
    or swing ``printed`` (the approved room's SET block with swings; None: none printed) does not state, in the facts'
    order. A printed door is this door when one name holds the other ("front door" and "pale wooden front door with a
    steel lever handle"); another door's swing never counts."""
    swung = _swung_names(printed)
    out = []
    for d in (facts or {}).get("doors") or []:
        if not (d.get("position") in OPEN_POSITIONS or d.get("moves")):
            continue
        name = str(d.get("door") or "").strip().lower().removeprefix("the ").strip()
        if not name or not any(n == name or n in name or name in n for n in swung):
            out.append(str(d.get("door") or ""))
    return out


def door_swing_unknown(facts: dict[str, Any] | None, printed: str | None) -> bool:
    """E: a door the shot stages open, ajar or moving has no hinge or swing of its own printed
    (``doors_swing_unknown``)."""
    return bool(doors_swing_unknown(facts, printed))
