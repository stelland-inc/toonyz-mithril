"""Fact authority, Slice 5: hard visual checks of a drawn keyframe against its render contract, and the redraw rule
(``rc4_visual_facts_enabled``, with ``rc4_fact_gate_enabled`` and ``rc4_render_contract_enabled``; off, nothing here
runs). Scoped with CC-9 (hard identity anchors): hair colour and length are the anchors built now.

Every question and every expected answer is computed from the keyframe's ``renderContract`` (Slice 4): its ``facts``
(the solved camera, each doorway with its hinge and swing, what is in view) and its ``qa`` basis (written with the
picture: the approved hair of each person in view, from the approved Step 3 record version the draw was sent, the
approved wall finishes, the Direction's camera angle). Never from 05/06 prose, a card read from a picture, or the scene
graph. A fact the contract does not hold is never asked about.

The vision model answers multiple-choice questions whose options code writes (the expected answer is never shown);
code compares the choice with the allowed set. "unsure", a missing answer or an option the question did not offer is
*unverified*: never a pass and never a failure, and shown.

The checks (register S5-1..S5-4):

- ``fact_door_swing`` / ``fact_door_hinge`` (S5-1): an open or ajar door in view, the camera in one of its rooms: the
  leaf opens toward the camera when it swings into the camera's room, else away; it is hinged on the edge the hinge
  projects to through the contract's camera.
- ``fact_angle`` (S5-2): the picture's vertical angle against the contract's pitch: top-down where the plan is not,
  looking up where it looks down, or the reverse.
- ``fact_hair_colour`` / ``fact_hair_length`` (S5-3, CC-9): the drawn hair against the approved words.
- ``fact_openings`` (S5-4): more doors, windows or archways than the contract has in view (an invented one); fewer is
  occlusion, never a failure.
- ``fact_leaf`` (S5-4): an archway drawn with a door leaf.
- ``fact_finish`` (S5-4): a structural wall finish (tiles, wood panels, brick, stone) no approved wall finish names.
- ``fact_beyond_hidden`` / ``fact_door_ahead`` (story-world audit, 2026-12-17): through an open doorway in view, a key
  thing of the far room that the walls beside the doorway hide from this camera (``facts.beyond``), or a door straight
  ahead where that room's far wall has none (a side wall's door drawn face on: "a door inside the door").

S5-5: ``decide`` turns a verdict into the frame's status. A redraw is a full draw compiled through the same contract
(the facts never change) and is checked against every question again; after ``max_redraws`` automatic redraws, or for a
failure of a kind not yet calibrated, the frame waits for the owner, never passes. ``clip_findings`` holds a clip whose
keyframe did not pass (or was not checked) unless the owner accepted that very picture.

Pure: no reads, no settings, no clock (the caller hands in the time).
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_visual_qa as vq

SCHEMA = "rc4.visual_facts.v1"
BASIS_SCHEMA = "rc4.visual_facts.basis.v1"

DOOR_SWING = "fact_door_swing"
DOOR_HINGE = "fact_door_hinge"
ANGLE = "fact_angle"
HAIR_COLOUR = "fact_hair_colour"
HAIR_LENGTH = "fact_hair_length"
OPENINGS = "fact_openings"
LEAF = "fact_leaf"
FINISH = "fact_finish"
# Story-world audit (2026-12-17): the room behind an open doorway is the one the record puts there, from every camera
BEYOND_HIDDEN = "fact_beyond_hidden"  # a thing of the far room the walls hide from this camera is drawn through the door
DOOR_AHEAD = "fact_door_ahead"  # a door is drawn straight ahead through the doorway where the far wall has none
KINDS = (DOOR_SWING, DOOR_HINGE, ANGLE, HAIR_COLOUR, HAIR_LENGTH, OPENINGS, LEAF, FINISH, BEYOND_HIDDEN, DOOR_AHEAD)
BEYOND_ASKED = 2  # hidden things asked about per doorway, largest first

# The frame's ``visualFacts.status``
PASSED = "passed"
REDRAW = "redraw"  # an automatic redraw was queued with the corrections
OWNER_REVIEW = "owner_review"  # failed after the redraws allowed, or a failure no calibration lets act: the owner's
UNCHECKED = "unchecked"  # the check could not run (an error, no key, too large): never a pass
STATUSES = (PASSED, REDRAW, OWNER_REVIEW, UNCHECKED)

# Codes a clip holds on (levels in ``rc4_fact_gate.LEVEL``)
KEYFRAME_FAILED = "VF_KEYFRAME_FAILED"
KEYFRAME_UNCHECKED = "VF_KEYFRAME_UNCHECKED"
CODES = (KEYFRAME_FAILED, KEYFRAME_UNCHECKED)

UNSURE = "unsure"
MIN_AREA = 0.02  # a doorway covering less of the frame than this is not asked about (too small to judge)

# S5-2: the solver never looks down more steeply than this unless the Direction asked for overhead or bird's-eye
# (S02_SH01 was solved at about 54° down and drawn from straight above twice).
MAX_DOWN = 40.0
OVERHEAD = ("overhead", "birds_eye", "bird's_eye", "top", "top_down")
TOP_DOWN_PLANNED = 60.0  # a plan this steep may be drawn top-down
VERTICAL = 10.0  # a plan this far from level is clearly looking down (or up)

ANGLE_OPTIONS = ("level", "looking_down", "top_down", "looking_up", UNSURE)
SWING_OPTIONS = ("toward_camera", "away_from_camera", "no_leaf_visible", "closed", UNSURE)
SIDE_OPTIONS = ("left", "right", UNSURE)
YES_NO = ("yes", "no", UNSURE)
HAIR_COLOUR_OPTIONS = ("black", "brown", "blonde", "light", "red", "other", UNSURE)
HAIR_LENGTH_OPTIONS = ("long", "medium", "short", UNSURE)
FINISH_OPTIONS = ("plain", "wallpaper", "tiles", "wood_panels", "brick", "stone", "other", UNSURE)
STRUCTURAL = ("tiles", "wood_panels", "brick", "stone")  # finishes that are architecture, judged (L5-3)
COUNT_FIELDS = ("doors", "windows", "archways")
# Review 2: the facts this slice exists for. One of these left unverified (unsure, unanswered, or an escalation that
# could not answer) never passes: the owner decides. The hinge, a leaf and the finish stay listed only.
MUST_VERIFY = ("fact_door_swing", "fact_angle", "fact_openings", "fact_hair_colour", "fact_hair_length")
CHOICES = tuple(dict.fromkeys((*ANGLE_OPTIONS, *SWING_OPTIONS, *SIDE_OPTIONS, *YES_NO, *HAIR_COLOUR_OPTIONS,
                               *HAIR_LENGTH_OPTIONS, *FINISH_OPTIONS)))

_LENGTHS = {
    "long": ("long", "waist", "긴", "장발"),
    "medium": ("shoulder", "medium", "어깨", "중간"),
    # review 6: a bob or chin-length hair may be drawn short (rc3_visual_qa reads a bob as short); "mid" is not a
    # length (mid-back is long)
    "short": ("short", "cropped", "pixie", "buzz", "bob", "chin", "짧은", "단발"),
}
_FINISH_WORDS = {
    "tiles": ("tile", "tiles", "tiled", "타일"),
    "wood_panels": ("wood", "wooden", "panel", "panels", "panelled", "paneled", "timber", "나무", "목재"),
    "brick": ("brick", "bricks", "벽돌"),
    "stone": ("stone", "marble", "concrete", "granite", "돌", "석재", "대리석", "콘크리트"),
}


# --- the basis written with the picture -----------------------------------------------------------------------------


def max_down(angle: Any) -> float | None:
    """S5-2: the steepest downward pitch the solver may use for a shot of this Direction angle, or None (no limit:
    the Direction asked for overhead or bird's-eye)."""
    return None if str(angle or "").strip().lower().replace("-", "_").replace(" ", "_") in OVERHEAD else MAX_DOWN


def angle_line(pitch: Any, z: Any, angle: Any) -> str | None:
    """S5-2: the SHOT line that says the solved camera's angle in degrees (a high or a low angle), or None for a level
    camera or an overhead shot the Direction asked for (its own words say it)."""
    if not isinstance(pitch, int | float) or isinstance(pitch, bool) or max_down(angle) is None:
        return None
    down = -float(pitch)
    where = f" from about {float(z):.1f} m above the floor" if isinstance(z, int | float) else ""
    if down >= VERTICAL:
        return (f"CAMERA ANGLE: a high angle, looking down about {round(down)}°{where}; the walls and the room's layout "
                "stay in view: never seen from straight above.")
    if down <= -VERTICAL:
        return f"CAMERA ANGLE: a low angle, looking up about {round(-down)}°{where}."
    return None


def _words(text: Any) -> tuple[str, set[str]]:
    low = str(text or "").lower()
    return low, set(re.findall(r"[a-z]+", low))


# The L5 boundary rule lives in ``korean_marks`` (no app imports), under its old names here.
from app.core.korean_marks import (  # noqa: E402,F401  (old names; tests read them)
    ENDS_COMPOUNDS as _ENDS_COMPOUNDS,
)
from app.core.korean_marks import (
    HANGUL as _HANGUL,
)
from app.core.korean_marks import (
    HEADS as _HEADS,
)
from app.core.korean_marks import (
    ONLY_PARTICLES as _ONLY_PARTICLES,
)
from app.core.korean_marks import (
    PARTICLES as _PARTICLES,
)
from app.core.korean_marks import korean_pattern as _korean_pattern  # noqa: E402

# Ordinary words that hold a mark and mean something else, masked before any mark is looked for; they name no family
# (스타일, style, holds 타일; 소용돌이, a whirl, and 돌돌, rolled, end in 돌).
_NOT_MARKS = ("소용돌이", "스타일", "돌돌")


def _marks(text: Any, table: dict[str, tuple[str, ...]]) -> set[str]:
    """The keys of ``table`` whose marks ``text`` holds: an ASCII mark as a whole word; a Korean one where
    ``_korean_pattern`` lets it count, once ``_NOT_MARKS`` are masked, longest first, each match masked, so a shorter
    mark inside a longer one never matches on its own (벽돌, brick, holds 돌, stone)."""
    low, words = _words(text)
    found = {k for k, marks in table.items() if any(m in words for m in marks if m.isascii())}
    for word in _NOT_MARKS:  # none holds another, so their order does not matter
        low = low.replace(word, " ")
    korean = sorted(((m, k) for k, marks in table.items() for m in marks if not m.isascii()), key=lambda p: -len(p[0]))
    for mark, key in korean:
        low, n = _korean_pattern(mark).subn(" ", low)
        if n:
            found.add(key)
    return found


def hair_colours(words: Any) -> list[str]:
    """The colour families the approved hair words allow (``rc3_visual_qa``'s table); dark brown also allows black,
    light brown also blonde (the judge cannot tell them apart reliably). Empty: the words state no colour."""
    families = _marks(words, vq._HAIR_COLOURS)
    low, w = _words(words)
    if "brown" in families and ("dark" in w or "어두운" in low or "짙은" in low):
        families.add("black")
    if "brown" in families and ("light" in w or "밝은" in low):
        families.add("blonde")
    return sorted(families)


def hair_lengths(words: Any) -> list[str]:
    """The length families the approved hair words state (shoulder-length is medium). Empty: none stated."""
    return sorted(_marks(words, _LENGTHS))


def finish_families(words: Any) -> list[str]:
    """The structural finishes (``STRUCTURAL``) the approved wall finish words name."""
    return sorted(_marks(words, _FINISH_WORDS))


def basis(*, facts: dict[str, Any], looks: dict[str, dict[str, Any]] | None, sent: list[str] | set[str] | None,
          sources: list[dict[str, Any]] | None, names: dict[str, str] | None, finishes: str,
          rooms: dict[str, str] | None, angle: Any) -> dict[str, Any]:
    """``renderContract.qa``: what the checks may ask beyond ``facts``, all from approved records, recorded with the
    picture. ``people``: each person in view whose approved look (C-06) this draw was sent (``sent``) and states hair,
    with the record version (``sources``, the ``approvedLook`` entries). ``finishes``: the structural finishes of the
    approved walls. ``rooms``: room labels for the corrections. ``angle``: the Direction's camera angle."""
    in_view = [it for it in facts.get("inView") or [] if it.get("kind") == "person"]
    by_id = {str(s.get("id")): s for s in sources or [] if isinstance(s, dict)}
    people = []
    for it in in_view:
        entity = str(it.get("id"))
        look = (looks or {}).get(entity) or {}
        parts = look.get("parts") or {}
        if entity not in set(sent or ()) or not (parts.get("hairColour") or parts.get("hairStyle")):
            continue
        hair = ", ".join(str(parts[f]) for f in ("hairColour", "hairStyle") if parts.get(f))
        src = by_id.get(entity) or {}
        people.append({"entityId": entity, "name": (names or {}).get(entity) or it.get("label") or entity, "hair": hair,
                       "colours": hair_colours(parts.get("hairColour") or hair),
                       "lengths": hair_lengths(parts.get("hairStyle") or hair),
                       "source": {k: src.get(k) for k in ("recordKey", "stateKey", "version", "digest") if src.get(k)}})
    return {"schema": BASIS_SCHEMA, "people": people, "finishes": finish_families(finishes),
            "rooms": dict(sorted((rooms or {}).items())), "angle": str(angle or "") or None}


# --- the questions ---------------------------------------------------------------------------------------------------


def _item(kind: str, subject: str, question: str, options: tuple[str, ...], allowed: list[str] | set[str],
          correction: str, **extra: Any) -> dict[str, Any]:
    return {"kind": kind, "severity": vq.HARD, "subject": subject, "question": question, "options": list(options),
            "expect": sorted(set(allowed)), "correction": correction, **extra}


def _project(cam: dict[str, Any], p: Any) -> tuple[float, float, float] | None:
    from app.core import rc3_world_model as wm

    return wm.project(wm.pose_of(cam), (float(p[0]), float(p[1]), 1.0), 16 / 9)


def hinge_side(cam: dict[str, Any], opening: dict[str, Any]) -> str | None:
    """The edge of the doorway the hinge is on as the contract's camera sees it, or None when either end is behind it."""
    hinge, span = opening.get("hinge"), opening.get("span") or []
    if not hinge or len(span) != 2:
        return None
    other = span[1] if _same(span[0], hinge) else span[0]
    a, b = _project(cam, hinge), _project(cam, other)
    if a is None or b is None:
        return None
    return "left" if a[0] < b[0] else "right"


def _same(p: Any, q: Any) -> bool:
    return abs(float(p[0]) - float(q[0])) < 1e-6 and abs(float(p[1]) - float(q[1])) < 1e-6


def _room(qa: dict[str, Any], room: Any) -> str:
    return str((qa.get("rooms") or {}).get(room) or "other side")


def _angle_item(facts: dict[str, Any], qa: dict[str, Any]) -> dict[str, Any]:
    cam = facts.get("camera") or {}
    down = -float(cam.get("pitch") or 0.0)
    overhead = max_down(qa.get("angle")) is None
    allowed = set(ANGLE_OPTIONS) - {UNSURE}
    if not overhead and down < TOP_DOWN_PLANNED:
        allowed.discard("top_down")
    if down >= VERTICAL:
        allowed.discard("looking_up")
    if down <= -VERTICAL:
        allowed -= {"looking_down", "top_down"}
    if overhead:
        allowed = {"looking_down", "top_down"}
    z = cam.get("z")
    where = f" from about {float(z):.1f} m above the floor" if isinstance(z, int | float) else ""
    if overhead:
        fix = f"the camera looks down on the room from above{where}, as the Direction asks"
    elif down >= VERTICAL:
        fix = (f"the camera looks down about {round(down)}°{where} (a high angle): keep the walls and the room's "
               "layout visible; never draw the room from straight above")
    elif down <= -VERTICAL:
        fix = f"the camera looks up about {round(-down)}°{where} (a low angle)"
    else:
        fix = f"the camera is level{where}, at eye height: not from above"
    return _item(ANGLE, "camera", "How is this picture seen? level: at eye height; looking_down: from above at an "
                 "angle, with the walls still visible; top_down: from almost straight above, looking at the floor; "
                 "looking_up: from below.", ANGLE_OPTIONS, allowed, fix, pitch=round(-down, 1))


# The label's own noun is the door: "the bathroom door", "a door to the roof", never "the intercom by the front door",
# "a wardrobe with sliding doors" or a door of a piece of furniture. One counted wrongly lets an invented door pass.
# "inside" right before "door" names the door ("the inside door"), never where it is (mutation triage, 2026-12-17).
_HEAD_ENDS = re.compile(r"[,;:(/]|(?<![-\w])(?:by|with|near|beside|next\s+to|at|on|of|for|to|into|in|inside(?!\s+doors?\b)|"
                        r"behind|above|below|under|opposite|that|which|from|leading)\b", re.I)
_NOTES = re.compile(r"[(\[][^()\[\]]*[)\]]")
# The label's parts: a place may come before the door ("entrance: front door"), its state or number after ("Door 2").
_PLACE_THEN_THING = re.compile(r":|\s[-–—]\s")
_DOOR_HEAD = re.compile(r"\bdoors?(?:\s+(?:lea(?:f|ves)|panels?|unit|no\.?\s*\d+|\d+\w?|[A-Z]))?$", re.I)
_NOT_A_ROOM_DOOR = re.compile(r"\b(?:fridge|refrigerator|freezer|oven|microwave|washer|washing\s+machine|dishwasher|car|"
                              r"locker|cabinet|cupboard|wardrobe|dresser|drawer|shelf|safe|stove|bookcase|stand)\s+doors?\b|"
                              r"(?:냉장고|냉동고|오븐|전자레인지|세탁기|옷장|장롱|찬장|캐비닛|신발장|서랍장|싱크대|책장|자동차|차)\s*문$", re.I)
_DOOR_KO = re.compile(r"(?:^|\s|현관|방|욕실|화장실|옆|뒷|앞|대|중|쪽|철|유리|나무|출입|미닫이|여닫이|비상|베란다|정|자동|방화)문$")


def is_door(label: Any, object_id: Any) -> bool:
    """An approved object that is a door, by its label (English, or Korean: "욕실 문", "현관문"; 창문 is a window) or its
    ID's words."""
    label = " ".join(_NOTES.sub(" ", str(label or "")).split())
    heads = [next((p for p in _HEAD_ENDS.split(part) if p.strip()), "").strip(" .") for part in _PLACE_THEN_THING.split(label)]
    if re.search(r"\bdoors?\b", label, re.I) or any(_DOOR_KO.search(h) for h in heads):  # the label says it; an ID only
        return any(bool(_DOOR_HEAD.search(h) or _DOOR_KO.search(h)) and not _NOT_A_ROOM_DOOR.search(h) for h in heads)
    words = str(object_id or "").rsplit(".", 1)[-1].replace("_", " ").strip()  # ... where it does not
    return not _NOT_A_ROOM_DOOR.search(words) and bool(re.search(r"(?:^doors?\b(?!\s*(?:mat|handle|knob|"
                                                                  r"bell|lock|stop|step))|\bdoors?(?:\s+\d+)?$)", words, re.I))


_WINDOW_KO = re.compile(r"(?:창문|유리창|통창|전창|(?:^|\s|큰|작은|긴)창)$")


def is_window(label: Any, object_id: Any) -> bool:
    """An approved object that is a window, by its label (English, or Korean: "큰 창문") or its ID's words."""
    return "window" in f"{label or ''} {object_id or ''}".lower() or bool(_WINDOW_KO.search(str(label or "").strip()))


def checklist(contract: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The hard questions of one keyframe, numbered, from its ``renderContract`` (``facts`` and ``qa``) alone; empty
    without a contract or without its basis (the check is then ``unchecked``)."""
    if not isinstance(contract, dict) or not isinstance(contract.get("facts"), dict) or not isinstance(
            contract.get("qa"), dict):
        return []
    facts, qa = contract["facts"], contract["qa"]
    cam = facts.get("camera") or {}
    cam_room = cam.get("room")
    areas = {str(it.get("id")): float(it.get("area") or 0.0) for it in facts.get("inView") or []}
    items: list[dict[str, Any]] = []
    # S5-1: each open door seen from one of its rooms
    for o in facts.get("openings") or []:
        label = str(o.get("label") or "door")
        if (o.get("kind") != "door" or o.get("state") not in ("open", "ajar") or not o.get("hinge")
                or not o.get("swingInto") or cam_room not in (o.get("rooms") or [])
                or areas.get(str(o.get("openingId")), 0.0) < MIN_AREA):
            continue
        toward = o["swingInto"] == cam_room
        side = hinge_side(cam, o)
        into = _room(qa, o["swingInto"])
        hinge_words = f", hinged on its {side} edge as seen here" if side else ""
        fix = (f"the {label}'s leaf opens {'toward' if toward else 'away from'} the camera, into the {into}"
               f"{hinge_words}: draw the open leaf on the {'near' if toward else 'far'} side of the doorway")
        items.append(_item(DOOR_SWING, str(o.get("openingId")),
                           f"Look at the {label}. Which way does its leaf (the door panel) open, as seen from this "
                           "camera?", SWING_OPTIONS, {"toward_camera" if toward else "away_from_camera"}, fix))
        if side:
            items.append(_item(DOOR_HINGE, str(o.get("openingId")),
                               f"Look at the {label}. On which edge of the doorway, as seen in the picture, is its leaf "
                               "attached (hinged)?", SIDE_OPTIONS, {side}, fix))
    # S5-2
    items.append(_angle_item(facts, qa))
    # S5-3 (CC-9): each person in view whose approved hair this draw was sent
    in_view = {str(it.get("id")) for it in facts.get("inView") or [] if it.get("kind") == "person"}
    for p in qa.get("people") or []:
        if str(p.get("entityId")) not in in_view:
            continue
        who, hair = str(p.get("name")), str(p.get("hair") or "")
        fix = f"{who}'s approved hair is {hair}: draw it exactly so, as on {who}'s reference pictures"
        if p.get("colours"):
            items.append(_item(HAIR_COLOUR, str(p["entityId"]),
                               f"What colour is {who}'s hair as drawn in the checked picture? (light: silver, grey or "
                               "white)", HAIR_COLOUR_OPTIONS, set(p["colours"]), fix))
        if p.get("lengths"):
            items.append(_item(HAIR_LENGTH, str(p["entityId"]),
                               f"How long is {who}'s hair as drawn in the checked picture? (medium: about shoulder "
                               "length)", HAIR_LENGTH_OPTIONS, set(p["lengths"]), fix))
    # S5-4: invented openings, a leaf in an archway, an invented structural finish
    kinds = {str(o.get("openingId")): o for o in facts.get("openings") or []}
    counts = {"doors": 0, "windows": 0, "archways": 0}
    named: list[str] = []
    for it in facts.get("inView") or []:
        if it.get("kind") == "opening" and str(it.get("id")) in kinds:
            k = str(kinds[str(it["id"])].get("kind") or "")
            counts["doors" if k == "door" else "windows" if k == "window" else "archways"] += 1
            named.append(str(it.get("label") or it["id"]))
        elif it.get("kind") == "object" and is_window(it.get("label"), it.get("id")):
            counts["windows"] += 1
            named.append(str(it.get("label") or it["id"]))
        elif it.get("kind") == "object" and not it.get("doorOf") and is_door(it.get("label"), it.get("id")):
            # a door that leads nowhere here (the neighbour's, a bathroom's) is an object of the layout, and drawn
            counts["doors"] += 1
            named.append(str(it.get("label") or it["id"]))
    listed = ", ".join(f"the {n}" for n in named) if named else "no door, window or archway"
    items.append(_item(OPENINGS, "room", "Count what is drawn in the checked picture, including anything partly in "
                       "view: how many doors (door leaves or door frames), how many windows, and how many archways "
                       "(open passages with no door)?", (), [],
                       f"in view are only: {listed}; every other wall is plain: add no door, window or archway",
                       report="counts", counts=counts))
    for o in facts.get("openings") or []:
        if o.get("kind") in ("door", "window") or areas.get(str(o.get("openingId")), 0.0) < MIN_AREA:
            continue
        label = str(o.get("label") or "archway")
        items.append(_item(LEAF, str(o.get("openingId")), f"Look at the {label}. Is there a door leaf (a door panel) "
                           "in it?", YES_NO, {"no"}, f"the {label} is an open archway with no door leaf in it"))
    # Story-world audit: what of the far room shows through each open doorway in view, from the snapshot alone
    for b in facts.get("beyond") or []:
        opening = str(b.get("openingId"))
        if areas.get(opening, 0.0) < MIN_AREA:
            continue
        label, room = str(b.get("label") or "doorway"), str(b.get("roomLabel") or "room")
        shown = [t for t in b.get("seen") or [] if isinstance(t, dict)]
        seen_words = ", ".join(f"the {t.get('label')}" + (f" on its {t['wall']}-hand wall" if t.get("wall") in
                                                          ("left", "right") else " on its far wall" if t.get("wall")
                                                          == "far" else "") for t in shown)
        fix = (f"through the {label} this camera sees only {seen_words + ' and ' if seen_words else ''}bare walls and "
               f"floor of the {room}")
        for thing in (b.get("hidden") or [])[:BEYOND_ASKED]:
            items.append(_item(BEYOND_HIDDEN, opening, f"Look through the open {label} into the {room}. Can you see "
                               f"the {thing} through it?", YES_NO, {"no"},
                               f"{fix}; the {thing} is hidden by the walls beside the doorway: leave it out"))
        if not any(t.get("wall") == "far" and (t.get("door") is True or is_door(t.get("label"), t.get("id")))
                   for t in shown):
            items.append(_item(DOOR_AHEAD, opening, f"Look through the open {label}. Is there another door straight "
                               "ahead on the far side, facing the camera (not a door on a side wall seen from its "
                               "edge)?", YES_NO, {"no"},
                               f"{fix}; there is no door straight ahead: a door on a side wall shows only as a narrow "
                               "sliver"))
    approved = set(qa.get("finishes") or [])
    allowed = set(FINISH_OPTIONS) - {UNSURE} - (set(STRUCTURAL) - approved)
    finish = ", ".join(sorted(approved)).replace("_", " ")
    items.append(_item(FINISH, "walls", "What are the walls in the checked picture covered with? (plain: plain paint "
                       "or plaster)", FINISH_OPTIONS, allowed,
                       f"the walls are {'finished in ' + finish if finish else 'plain'}, in the room's own finishes: "
                       "no tiles, wood panels, brick or stone of your own"))
    return vq._numbered(items)


# --- the vision call -------------------------------------------------------------------------------------------------


def payload(items: list[dict[str, Any]], reference_names: list[str]) -> dict[str, Any]:
    """The user message: the questions with their options, never the expected answers."""
    return {
        "media": "keyframe",
        "references": [{"image": i + 1, "name": n} for i, n in enumerate(reference_names)],
        "checked": f"attachment {len(reference_names) + 1}",
        "questions": [{"id": it["id"], "question": it["question"],
                       **({"report": it["report"]} if it.get("report") else {"options": it["options"]})}
                      for it in items],
    }


def reply_schema() -> dict[str, Any]:
    return {
        "type": "object", "additionalProperties": False, "required": ["answers"],
        "properties": {"answers": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["id", "seen"],
            "properties": {
                "id": {"type": "string"},
                "choice": {"type": "string", "enum": list(CHOICES)},
                "seen": {"type": "string"},
                **{f: {"type": "integer", "minimum": 0} for f in COUNT_FIELDS},
            }}}},
    }


def reply_errors(reply: Any) -> list[str]:
    from jsonschema import Draft202012Validator

    return ["SCHEMA:" + str(e.json_path) for e in Draft202012Validator(reply_schema()).iter_errors(reply)]


# --- judging ---------------------------------------------------------------------------------------------------------


def _counts(answer: dict[str, Any]) -> dict[str, int] | None:
    values = {f: answer.get(f) for f in COUNT_FIELDS}
    if not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in values.values()):
        return None
    return values  # type: ignore[return-value]


def judge(items: list[dict[str, Any]], reply: dict[str, Any] | None) -> dict[str, Any]:
    """``{findings, unverified, asked, passed}``. A finding is a choice outside the allowed set (a count above the
    contract's); ``unverified`` lists every question answered unsure, with an option it did not offer, or not at all."""
    answers = {a.get("id"): a for a in (reply or {}).get("answers") or [] if isinstance(a, dict)}
    findings: list[dict[str, Any]] = []
    unverified: list[dict[str, Any]] = []
    passed = 0
    for it in items:
        answer = answers.get(it["id"]) or {}
        seen = str(answer.get("seen") or "").strip()
        base = {"id": it["id"], "kind": it["kind"], "subject": it["subject"], "question": it["question"]}
        if it.get("report") == "counts":
            got = _counts(answer)
            if got is None:
                unverified.append({**base, "seen": seen or "no count"})
                continue
            over = [f for f in COUNT_FIELDS if got[f] > int((it.get("counts") or {}).get(f, 0))]
            if over:
                findings.append({**base, "severity": vq.HARD, "expected": it["counts"], "got": got, "seen": seen,
                                 "over": over, "correction": it["correction"]})
            else:
                passed += 1
            continue
        choice = answer.get("choice")
        if choice not in it["options"] or choice == UNSURE:
            unverified.append({**base, "seen": seen or str(choice or "no answer")})
        elif choice in it["expect"]:
            passed += 1
        else:
            findings.append({**base, "severity": vq.HARD, "expected": it["expect"], "got": choice, "seen": seen,
                             "correction": it["correction"]})
    return {"findings": findings, "unverified": unverified, "asked": len(items), "passed": passed}


def unconfirmed(unverified: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Review 2: the unverified questions of a ``MUST_VERIFY`` kind (not those the escalation model answered as
    planned: ``overruledBy``)."""
    return [u for u in unverified or [] if u.get("kind") in MUST_VERIFY and not u.get("overruledBy")]


# --- 12-18: story severity (``rc4_qa_story_severity_enabled``) -------------------------------------------------------

# Fact kinds → (dimension, impact); ``impact_of`` refines the opening count by what was invented.
KIND_IMPACT: dict[str, tuple[str, str]] = {
    DOOR_SWING: (vq.STORY, vq.CRITICAL),  # an approved architectural fact: the leaf swings the other way
    DOOR_HINGE: (vq.STORY, vq.CRITICAL),  # an approved architectural fact: hinged on the other edge
    HAIR_COLOUR: (vq.STORY, vq.CRITICAL),  # who the person is
    HAIR_LENGTH: (vq.STORY, vq.CRITICAL),
    OPENINGS: (vq.STORY, vq.CRITICAL),  # an invented door: the wrong place (a window or archway alone: major)
    LEAF: (vq.STORY, vq.MAJOR),  # an archway drawn as a door
    DOOR_AHEAD: (vq.STORY, vq.MAJOR),  # a door drawn straight ahead through the doorway ("a door inside the door")
    FINISH: (vq.STORY, vq.MINOR),  # the walls' finish: background
    BEYOND_HIDDEN: (vq.STORY, vq.MINOR),  # a far-room thing seen through the doorway: non-essential placement
    ANGLE: (vq.PICTURE, vq.MAJOR),  # the camera's vertical angle: composition, not the story
}


def impact_of(finding: dict[str, Any]) -> tuple[str, str]:
    """``(dimension, impact)`` of a fact finding: ``KIND_IMPACT``, with the opening count critical only when a door was
    invented (``over`` names doors), else major."""
    kind = str(finding.get("kind") or "")
    if kind == OPENINGS and finding.get("over") and "doors" not in finding["over"]:
        return vq.STORY, vq.MAJOR
    return KIND_IMPACT.get(kind, vq.UNKNOWN_IMPACT)


_SWING_WORDS = {"toward_camera": ("toward the camera", "towards the camera", "near side"),
                "away_from_camera": ("away from the camera", "far side")}


_HAIR_OF = re.compile(r"\b(?:is|colour is) (?P<who>.+?)'s hair\b")


def _who(item: dict[str, Any]) -> str:
    """The person a hair question is about, from its own words ("What colour is Mira's hair …")."""
    m = _HAIR_OF.search(str(item.get("question") or ""))
    return m.group("who").strip() if m else ""


def _contradicts(item: dict[str, Any], text: str | None) -> bool:
    """The instruction already says the opposite of the planned answer, sentence by sentence: a door leaf said to open
    the other way or hinged on the other edge, or another hair colour or length for the person."""
    if not text:
        return False
    sentences = vq._sentences(text)
    expect = list(item.get("expect") or [])
    kind = item.get("kind")
    if kind == DOOR_SWING and len(expect) == 1:
        wrong = _SWING_WORDS["away_from_camera" if expect[0] == "toward_camera" else "toward_camera"]
        right = _SWING_WORDS[expect[0]]
        return any(vq._has(s, ("door", "leaf")) and vq._has(s, wrong) and not vq._has(s, right) for s in sentences)
    if kind == DOOR_HINGE and len(expect) == 1:
        other = "right" if expect[0] == "left" else "left"
        return any(vq._has(s, ("hinge", "hinged")) and vq._has(s, (other,)) and not vq._has(s, (expect[0],))
                   for s in sentences)
    if kind in (HAIR_COLOUR, HAIR_LENGTH):
        who = _who(item)
        table = vq._HAIR_COLOURS if kind == HAIR_COLOUR else _LENGTHS
        for s in sentences:
            if who and who.lower() in s.lower() and "hair" in s.lower():
                got = _marks(s, table)
                if got and not got & set(expect):
                    return True
    return False


def grade(items: list[dict[str, Any]], verdict: dict[str, Any], *, texts: dict[str, str | None] | None = None,
          references: list[str] | None = None) -> dict[str, Any]:
    """12-18: each finding gets ``impact`` and ``dimension`` and, when critical or major, ``likelySource`` (the same
    rules as ``rc3_visual_qa.likely_source``: a hair question about a person no reference picture was sent for is
    ``reference_delivery``; the staging, the storyboard prompt or the sent prompt already saying the opposite is
    ``direction``, ``storyboard`` or ``prompt``; else ``image``). A critical question left unverified is marked
    ``unverified``. Changes ``verdict`` in place and returns it."""
    texts = texts or {}
    by_id = {it["id"]: it for it in items}
    for f in verdict["findings"]:
        item = by_id.get(f["id"]) or {}
        f["dimension"], f["impact"] = impact_of(f)
        if f["impact"] not in (vq.CRITICAL, vq.MAJOR):
            continue
        source = vq.SOURCE_IMAGE
        who = _who(item)
        if references is not None and f.get("kind") in (HAIR_COLOUR, HAIR_LENGTH) and who and not any(
                str(label).lower().startswith(who.lower()) for label in references):
            source = vq.SOURCE_REFERENCE
        else:
            for name in (vq.SOURCE_DIRECTION, vq.SOURCE_STORYBOARD, vq.SOURCE_PROMPT):
                if _contradicts(item, texts.get(name)):
                    source = name
                    break
        f["likelySource"] = source
    for u in verdict["unverified"]:
        dimension, impact = impact_of(u)
        u["dimension"], u["impact"] = dimension, impact
        if dimension == vq.STORY and impact == vq.CRITICAL and not u.get("overruledBy"):
            u["unverified"] = True
    return verdict


def story_summary(verdict: dict[str, Any]) -> dict[str, Any]:
    """The frame's story verdict apart from the picture (``rc3_visual_qa.story_summary``), over the findings and the
    critical questions left unverified."""
    return vq.story_summary([*verdict["findings"], *(
        {**u, "unsure": True} for u in verdict["unverified"] if u.get("unverified"))])


def decide(findings: list[dict[str, Any]], *, error: str | None, acting: set[str], attempt: int,
           max_redraws: int, answered: int | None = None, unverified: list[dict[str, Any]] | None = None,
           story: bool = False) -> str:
    """S5-5: the frame's status. An error, or a reply that verified no question at all (``answered`` 0: every answer
    unsure, missing or off the options), is ``unchecked``: never a pass. A hard finding redraws when one of the failed
    kinds is calibrated to act (``acting``) and fewer than ``max_redraws`` automatic redraws were drawn (``attempt``:
    this draw's number among them, 0 for a draw the owner asked for); otherwise the owner decides. With no hard
    finding, a ``MUST_VERIFY`` question left unverified also waits for the owner (review 2: never a silent pass; no
    redraw, nothing failed); other unverified questions stay listed.

    ``story`` (12-18, ``grade`` run first): a critical question left unverified (``unverified``) waits for the owner
    too, and only a finding whose ``likelySource`` is the picture may redraw: when the instruction itself already says
    the wrong thing, the same draw would fail again, so the owner decides."""
    if error or answered == 0:
        return UNCHECKED
    hard = [f for f in findings if f.get("severity") == vq.HARD]
    if not hard:
        open_ = unconfirmed(unverified) or (story and any(u.get("unverified") for u in unverified or []))
        return OWNER_REVIEW if open_ else PASSED
    redrawable = [f for f in hard if f.get("kind") in acting
                  and not (story and f.get("likelySource") in vq.UPSTREAM_SOURCES)]
    if attempt < max(0, int(max_redraws)) and redrawable:
        return REDRAW
    return OWNER_REVIEW


def corrections(findings: list[dict[str, Any]]) -> list[str]:
    """What the redraw is told: each failed fact's correction once, in question order."""
    return list(dict.fromkeys(f["correction"] for f in findings if f.get("severity") == vq.HARD))


def attempt_of(before: dict[str, Any] | None, automatic: bool) -> int:
    """This draw's number among the automatic redraws: one more than the picture it replaces, when this draw is
    automatic (queued by this check or by Batch 6's plan check: review 3, one count across both, so two checks that
    fail in turn cannot redraw without end) and that picture's record is its own; else 0 (a draw the owner asked for
    starts again). An unreadable count reads as the limit reached (fails closed)."""
    record = (before or {}).get("visualFacts")
    if not automatic or not isinstance(record, dict) or not record.get("imageKey") or record.get(
            "imageKey") != (before or {}).get("imageKey"):
        return 0
    try:
        return int(record.get("attempt") or 0) + 1
    except (TypeError, ValueError):
        return 1_000


def record(*, contract: dict[str, Any] | None, image_key: str, job_id: str, attempt: int, items: list[dict[str, Any]],
           answers: list[dict[str, Any]] | None, verdict: dict[str, Any] | None, status: str, error: str | None,
           acting: set[str], max_redraws: int, stamp: dict[str, Any], calls: dict[str, Any] | None = None,
           escalation: dict[str, Any] | None = None, redraw_job: str | None = None,
           story: bool = False) -> dict[str, Any]:
    """The frame's ``visualFacts``: every key written (a merge never keeps another draw's). ``story`` (12-18): also
    ``storySeverity``, ``storyReview``, ``storyUnverified`` and ``pictureNotes`` (``story_summary``)."""
    verdict = verdict or {"findings": [], "unverified": [], "asked": len(items), "passed": 0}
    summary = ({} if not story else vq.not_checked_summary() if status == UNCHECKED else story_summary(verdict))
    return {
        "schema": SCHEMA, "imageKey": image_key, "jobId": job_id, "attempt": attempt,
        "contractId": (contract or {}).get("contractId"), "factsDigest": (contract or {}).get("factsDigest"),
        "status": status, "error": error, "items": items, "answers": list(answers or []),
        "findings": verdict["findings"], "unverified": verdict["unverified"], "asked": verdict["asked"],
        "passed": verdict["passed"], "acting": sorted(acting), "maxRedraws": max_redraws,
        "corrections": corrections(verdict["findings"]), "redrawJob": redraw_job, "escalation": escalation,
        "ownerAccepted": None, **{k: stamp.get(k) for k in ("model", "promptId", "promptVersion", "checkedAt")},
        **(calls or {"callKey": None, "costUsd": None}), **summary,
    }


# --- downstream ------------------------------------------------------------------------------------------------------


def _record(frame: dict[str, Any] | None) -> dict[str, Any] | None:
    record_ = (frame or {}).get("visualFacts")
    if not isinstance(record_, dict) or not (frame or {}).get("imageKey") or record_.get("imageKey") != frame.get(
            "imageKey"):
        return None
    return record_


def accepted(frame: dict[str, Any] | None) -> bool:
    """The owner accepted this very picture, drawn from this very contract, after it waited for them."""
    record_ = _record(frame)
    owner = (record_ or {}).get("ownerAccepted")
    return (isinstance(owner, dict) and owner.get("imageKey") == (frame or {}).get("imageKey")
            and owner.get("contractId") == record_.get("contractId")  # type: ignore[union-attr]
            and owner.get("contractId") == ((frame or {}).get("renderContract") or {}).get("contractId"))


def passed(frame: dict[str, Any] | None) -> bool:
    """The current picture passed every hard check of its contract, or the owner accepted it: only then is it a
    continuity picture and a clip's start."""
    record_ = _record(frame)
    if record_ is None:
        return False
    if record_.get("contractId") != ((frame or {}).get("renderContract") or {}).get("contractId"):
        return False
    return record_.get("status") == PASSED or accepted(frame)


def clip_findings(frame: dict[str, Any] | None, shot_id: str) -> list[dict[str, Any]]:
    """S5-5: a clip starts only from a keyframe that passed its hard checks (or the owner accepted), before anything
    is paid: ``VF_KEYFRAME_UNCHECKED`` (no check of this picture, or one that could not run) or ``VF_KEYFRAME_FAILED``
    (a redraw is pending, or it waits for the owner)."""
    from app.core import rc4_fact_gate as gate

    if passed(frame):
        return []
    record_ = _record(frame)
    if record_ is None or record_.get("status") == UNCHECKED or record_.get("contractId") != (
            (frame or {}).get("renderContract") or {}).get("contractId"):
        why = (record_ or {}).get("error") or "no check of this picture"
        # review 7: a check of this picture and contract that could not run may be accepted; a missing one may not
        acceptable = record_ is not None and record_.get("status") == UNCHECKED and record_.get("contractId") == (
            (frame or {}).get("renderContract") or {}).get("contractId")
        return [gate._finding(KEYFRAME_UNCHECKED, "step5", shot_id,
                              f"The keyframe of {shot_id} was not checked against its approved facts ({why}). Draw it "
                              "again" + (", or accept it as it is" if acceptable else "") + "; nothing was rendered.")]
    failed = sorted({str(f.get("kind")) for f in record_.get("findings") or []})
    open_ = sorted({str(u.get("kind")) for u in unconfirmed(record_.get("unverified"))})
    pending = record_.get("status") == REDRAW
    what = (f"contradicts its approved facts ({'; '.join(failed)})" if failed else
            f"could not be confirmed against its approved facts ({'; '.join(open_) or 'a hard check'})")
    return [gate._finding(KEYFRAME_FAILED, "step5", shot_id,
                          f"The keyframe of {shot_id} {what}; "
                          + ("it is being drawn again" if pending else "it waits for your decision: redraw it, or "
                             "accept it as it is") + ". Nothing was rendered.", kinds=failed or open_)]


class AcceptRefused(ValueError):  # noqa: N818 - named like Rc3ReviewRefused
    """The owner's acceptance cannot be recorded: ``code`` says why."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def acceptance(frame: dict[str, Any] | None, *, image_key: str, reason: str, by: str, at: str) -> dict[str, Any]:
    """The ``ownerAccepted`` entry for the shot's current keyframe that did not pass: tied to its picture and
    contract, with the failed (or unconfirmed) kinds and the owner's reason. A picture waiting for the owner, one whose
    check could not run, and one whose automatic redraw never came (review 7: a failed redraw job) may be accepted.
    Refuses a picture that is not the current one, one that passed, or an empty reason."""
    record_ = _record(frame)
    if not frame or not frame.get("imageKey") or frame.get("imageKey") != image_key:
        raise AcceptRefused("picture_changed", "This is no longer the shot's current picture")
    if record_ is None or record_.get("status") not in (OWNER_REVIEW, UNCHECKED, REDRAW):
        raise AcceptRefused("not_waiting", "This picture is not waiting for your decision")
    if record_.get("contractId") != (frame.get("renderContract") or {}).get("contractId"):
        raise AcceptRefused("picture_changed", "This picture was checked against another render contract")
    text = str(reason or "").strip()
    if not text:
        raise AcceptRefused("reason_required", "Say why this picture is accepted as it is")
    return {"imageKey": image_key, "contractId": record_.get("contractId"), "reason": text[:500], "by": by, "at": at,
            "kinds": sorted({str(f.get("kind")) for f in record_.get("findings") or []}
                            | {str(u.get("kind")) for u in unconfirmed(record_.get("unverified"))}),
            "status": record_.get("status")}


# --- calibration (the owner labels; ``rc3_visual_qa.score_rows`` scores) ---------------------------------------------


def calibration_rows(shot_id: str, check: dict[str, Any] | None) -> list[dict[str, str]]:
    """One row per question the model answered (not unsure), ``model`` pass or fail, an empty ``pd`` column for the
    owner, stamped with the model and prompt that answered (``rc3_visual_qa.CALIBRATION_STAMP_COLUMNS``)."""
    if not isinstance(check, dict) or not check.get("items"):
        return []
    stamp = {column: str(check.get(field) or "") for column, field in vq.CALIBRATION_STAMP_COLUMNS.items()}
    answers = {a.get("id"): a for a in check.get("answers") or [] if isinstance(a, dict)}
    failed = {f.get("id") for f in check.get("findings") or []}
    unverified = {f.get("id") for f in check.get("unverified") or []}
    rows = []
    for it in check["items"]:
        if it.get("id") in unverified or it.get("id") not in answers:
            continue
        a = answers[it["id"]]
        got = ({f: a.get(f) for f in COUNT_FIELDS} if it.get("report") == "counts" else a.get("choice"))
        rows.append({"media": "keyframe", "shot_id": shot_id, "id": str(it.get("id")), "kind": str(it.get("kind")),
                     "question": str(it.get("question")),
                     "expected": str(it.get("counts") if it.get("report") == "counts" else "|".join(it["expect"])),
                     "answer": str(got), "seen": str(a.get("seen") or ""),
                     "model": "fail" if it["id"] in failed else "pass", "pd": "", **stamp})
    return rows
