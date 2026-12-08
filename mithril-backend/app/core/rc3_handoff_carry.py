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


def partner_words(depth: Any, through: Any = False) -> str:
    """F-4b, fix pass R-6: how a close-up's partner is drawn: a foreground one as a shoulder at the frame edge, a
    background one small and blurred (seen through the open doorway when they stand across it)."""
    if depth == "back":
        return f"only small and blurred in the background{', seen through the open doorway' if through else ''}, no face"
    return "only a blurred shoulder at the frame edge, no face"


def facts_for_shot(direction_doc: dict[str, Any] | None, shot_id: str, first_frame: bool = True,
                   shot_facts: bool = False, partners: bool = False) -> dict[str, Any] | None:
    """What the keyframe and the clip carry for ``shot_id``, from its stamped graph's v2 reader ``handoff_facts``
    (``rc3_state_v2.handoff_facts_v2``), or None: no current graph holds the shot, or its graph is unstamped (v1: no
    door positions, no room geometry). With the v2 readers not registered it fails closed (``StampedGraphError``), as
    the shot's STAGING would. ``shot_facts`` (CD-106): with the keys ``shotFacts`` and ``partners`` too; passed to the
    reader only when asked, so CD-105's calls read exactly what they read before. ``partners`` (fix pass R-11, the
    keyframe's read): ``partners`` only."""
    graph = sg._current_graph_with(direction_doc, shot_id)
    if not sg._stamped(graph):
        return None
    return sg._v2("handoff_facts", direction_doc, shot_id, first_frame=first_frame,
                  **({"shot_facts": True} if shot_facts else {}), **({"partners": True} if partners else {}))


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
    # A one-word name ("door", the Bible's) is already short: nothing to shorten.
    short = (set_name or ("door" if _door_like(full) else None)) if full and " " in full.strip() else None
    if short:
        mention = re.compile(r"\b(?:[Tt]he\s+)?" + re.escape(full) + r"\b")

        def say(text: Any) -> Any:
            return mention.sub(f"the {short}", text) if isinstance(text, str) else text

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
    """F-8: the keyframe check's questions (``rc3_visual_qa.keyframe_checklist``) with, for a split shot, one soft
    question per person, "Is {name} {in zone, on side of the door}, not in {the other zone}?", before the place
    questions; and, for a shot whose camera or zone is beyond the place (``facts["set"]``), without the interior
    question. CD-106 F-4b: with ``facts["partners"]`` (only from ``facts_for_shot`` with ``partners`` or
    ``shot_facts``), the head count does not count a partner and each is asked for softly (``_with_partners``). Renumbered (the
    checklist's own numbering, so nothing to change gives the same list). No facts or no items: the list as it was."""
    import app.core.rc3_visual_qa as vq

    if not items or not facts:
        return items
    out = [{k: v for k, v in item.items() if k != "id"} for item in items]
    if facts.get("partners"):
        out = _with_partners(out, facts["partners"])  # CD-106 F-4b
    if facts.get("set"):
        out = [i for i in out if not (i.get("kind") == "place"
                                      and str(i.get("question") or "").startswith(_INTERIOR_QUESTION))]
    sides = [vq._item(SIDE, vq.SOFT, f"Is {s['name']} {s['clause']}, not in {s['other']}?", "yes",
                      f"redraw with {s['name']} {s['clause']}, not in {s['other']}") for s in facts.get("sides") or []]
    at = next((n for n, i in enumerate(out) if i.get("kind") in ("place", "text")), len(out))
    return vq._numbered(out[:at] + sides + out[at:])
