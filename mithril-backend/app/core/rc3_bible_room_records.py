"""Step 3 M4 (S3-301, task B-01): approved place profiles, the new room records of the Background Bible. Pure: no I/O,
and wired into no request.

The Step 3 proposal (revision 3, 2026-11-22) §7.1-7.4, §7.8 and §7.10, with the room schema of decision D8 (Option B,
decided under the owner's delegation, ``DELEGATED_DECISIONS_2026-11-30.md``). A recurring place gets a record **before any
picture of it is drawn**: its objects, how many of each, their colour, the wall each stands against, their order and third
along it, how high they are mounted, the doors and windows, and the count and relation constraints the owner approves.

**Every value is a fact of M1** (``rc3_step3_facts``), so every value carries its origin: ``source`` (the story says it,
with a quote code found in the text), ``design`` (a person decided it), ``suggested`` (a model, a read of a picture or a
script proposed it; shown for review, used by nothing) or ``unknown`` (the default of every field). The fact module's rules
hold here because every fact is made by it: a design only by a person, a read of a picture and a script only suggest, a
story fact is never erased.

**A coded value** (a wall, an order, a third, a mount, a door's hinge, where an opening leads) is an M1 fact whose ``text``
is exactly ``{"en": <code>}``. The code lists are below; anything else is refused. An order is written as its digits.
Words (a name, a colour, a look, a size note, a wall's label or finish) are bilingual text, as in M1.

**What a record holds** (``rc4.room_record.v1``; closed at every level):

- the room: ``roomKey``, ``placeIds`` (the place keys of M1 that name it, once A-06 lands), ``name``, ``roomType``,
  ``setting``, ``recurring``, ``sizeNote``, four ``walls`` (N, E, S, W are the room's own labels, never compass points);
- ``objects``: one entry per physical object. Its key fields are plain (``objectId``, ``kindKey`` for counting,
  ``category``, ``permanence``, ``continuityEssential``, ``itemId``) and take the origin of the object's ``name``, which is
  the fact that the object exists. Its values are facts: ``colour``, ``look``, ``wall``, ``order`` (1 = leftmost, facing the
  wall from inside), ``slot`` (one or more adjacent thirds: ``left``, ``centre``, ``right``), ``mount`` (floor, wall-low,
  wall-high, ceiling). A ``structural`` object also has ``kind`` (door, doorway, window, other: name words never decide
  it, D8-2), the door fields ``glazing``, ``hinge``, ``opens`` (D8-3), the window fields ``opening``, ``covering`` (D8-4)
  and ``leadsTo`` (D8-5), each ``unknown`` until stated;
- ``constraints``: ``count`` (exactly ``equals`` objects of a ``kindKey``) and ``relation`` (``a`` is left of / right of /
  under / above / next to / on ``b``; left and right name the wall one faces). Each has its ``stated`` fact;
- ``questions``: what the PD must answer before the room can be approved. An unclear count is a question (S3-304), never
  a guess.

**Rules kept on every change** (``errors``): the shape; codes from their lists; every object on a known wall at a
distinct order; slots never go backwards along the order of a wall; a slot, an order or a mount needs a wall (a mount on
the floor or the ceiling excepted); door fields only on a door, window fields only on a window, ``leadsTo`` only on a door
or a doorway; one count constraint per kind; a relation names objects of the room.

**Rules kept on approval** (``approval_errors``, the count-constraint gate): every object and every constraint decided
(story or design, never a suggestion); no open question; every count constraint holds. So a version with two air
conditioners and a count constraint of one cannot be approved, and a second unit cannot slip in with a bulk approval.

**Versions** (``create``, ``change``, ``approve``, ``discard``): an append-only decision log, each entry naming the digest of
the one before; at most one ``pending`` version; an ``approved`` or ``discarded`` version never changes again. A change is
a list of operations done here in the name of who asks (``by`` is the server's, never the request's). Every change names the
number of decisions its caller read, else it is ``STALE``.

**Who approves** (decision AR-a): the server's approver allowlist, given by the caller as ``approvers``; never the
browser-set Environment Owner. The guard is Store A's ``rc3_step3_approvers``, never a copy (S3-302): approving and
discarding need the session reference it makes (AR-b, ``"<keyId>:<hex>"``), and every approval carries its marks
(``identity``: ``unverified`` until design A, AR-a condition 3; ``session``: the reference). Nothing marks an approval
``verified`` before design A, so a production read counts none yet.

**What reads it** (contract K-4): ``approved_room``. A series-scoped record is not readable (Q13-b, the series gate is
closed), and "not approved" means today's room text is used. Existing Background Bible rooms (``rc4.room.v1``) are never
written by anything here; ``rc3_bible_room_import`` brings them in as suggestions.

Not here, each with its item: views drawn from the record and their comparison (S3-303), the room page (S3-302),
positions and sizes (S3-310: no field here is called ``size``, ``position`` or ``mountHeight``), room text in prompts built
from an approved version (S3-309), rooms connected by a door (E5).
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections.abc import Iterable
from typing import Any

from app.core import rc3_step3_approvers as guard
from app.core import rc3_step3_facts as facts
from app.core import rc4_place_pack as place_pack

SCHEMA = "rc4.room_record.v1"
# Slice 2 (D2): a version that also holds the place pack (``rc4_place_pack``); stored v1 documents stay v1.
SCHEMA_V2 = "rc4.room_record.v2"
HEAD_SCHEMA = "rc4.room_record.head.v1"
VERSION_SCHEMA = "rc4.room_record.version.v1"
DECISION_SCHEMA = "rc4.room_record.decision.v1"
READ_SCHEMA = "rc4.room_record.read.v1"  # K-4

PENDING, APPROVED, DISCARDED = "pending", "approved", "discarded"
VERIFIED, BEFORE_VERIFIED = "verified", guard.IDENTITY  # only "verified" counts in production; none is, before design A

WALLS = ("N", "E", "S", "W")
THIRDS = ("left", "centre", "right")
SLOTS = ("left", "centre", "right", "left centre", "centre right", "left centre right")
MOUNTS = ("floor", "wall-low", "wall-high", "ceiling")
_OFF_WALL_MOUNTS = ("floor", "ceiling")
CATEGORIES = ("structural", "fixture", "furniture", "decor", "functional", "prop", "unclassified")
PERMANENCE = ("fixed", "movable", "temporary")
DEFAULT_PERMANENCE = {"structural": "fixed", "fixture": "fixed", "furniture": "movable", "decor": "movable",
                      "functional": "movable", "prop": "temporary", "unclassified": "movable"}
ESSENTIAL = frozenset({"structural", "fixture", "furniture"})
KINDS = ("door", "doorway", "window", "other")
GLAZING = ("none", "panel", "full")
HINGES = ("left", "right")
OPENS = ("inward", "outward", "sliding")
OPENINGS = ("fixed", "sliding", "casement")
COVERINGS = ("none", "curtain", "blind")
OUTSIDE = "outside"
SETTINGS = ("interior", "exterior", "unknown")
RELATIONS = ("left_of", "right_of", "under", "above", "next_to", "on")
FACING_RELATIONS = ("left_of", "right_of")
COUNT, RELATION = "count", "relation"

DOOR_FIELDS = ("glazing", "hinge", "opens")
WINDOW_FIELDS = ("opening", "covering")
STRUCTURAL_FIELDS = ("kind", *DOOR_FIELDS, *WINDOW_FIELDS, "leadsTo")
WORD_FIELDS = ("name", "colour", "look")
OBJECT_FACTS = ("name", "colour", "look", "wall", "order", "slot", "mount")
ROOM_FACTS = ("name", "sizeNote")
WALL_FACTS = ("label", "finish")
MAX_ORDER = 99
# The fields whose text is words, never a code: a constraint's ``stated`` too.
_WORDS = frozenset((*WORD_FIELDS, *ROOM_FACTS, *WALL_FACTS, "stated"))

_KEY = re.compile(r"[a-z][a-z0-9_]{0,59}")
_OBJECT_ID = re.compile(r"obj_[a-z0-9_]{1,60}")
_ROOM_KEY = re.compile(r"room_[a-z0-9_]{1,60}")
_CONSTRAINT_ID = re.compile(r"(cnt|rel)_[a-z0-9_]{1,60}")
_QUESTION_ID = re.compile(r"q_[a-z0-9_]{1,60}")
_PLACE_ID = re.compile(r"[A-Za-z0-9_:-]{1,128}")
_ROOM_TYPE = re.compile(r"[a-z][a-z_]{0,39}")

_ROOM_KEYS = frozenset({"schema", "roomKey", "placeIds", "name", "roomType", "setting", "recurring", "sizeNote",
                        "walls", "objects", "constraints", "questions"})
_WALL_KEYS = frozenset({"wallId", *WALL_FACTS})
_OBJECT_KEYS = frozenset({"objectId", "kindKey", "category", "permanence", "continuityEssential", "itemId",
                          *OBJECT_FACTS})
_STRUCTURAL_KEYS = _OBJECT_KEYS | frozenset(STRUCTURAL_FIELDS)
_COUNT_KEYS = frozenset({"constraintId", "type", "kindKey", "equals", "stated"})
_RELATION_KEYS = frozenset({"constraintId", "type", "a", "is", "b", "facing", "stated"})
_QUESTION_KEYS = frozenset({"questionId", "kind", "kindKey", "objects", "note", "askedBy", "askedAt", "state",
                            "answer"})
_ANSWER_KEYS = frozenset({"count", "by", "at"})

# The codes a coded field may hold (``None``: the room keys of other rooms, or ``outside``).
_CODES: dict[str, tuple[str, ...] | None] = {
    "wall": WALLS, "slot": SLOTS, "mount": MOUNTS, "kind": KINDS, "glazing": GLAZING, "hinge": HINGES,
    "opens": OPENS, "opening": OPENINGS, "covering": COVERINGS, "leadsTo": None,
    "order": tuple(str(n) for n in range(1, MAX_ORDER + 1)),
}


class RoomError(ValueError):
    """A refused change. ``code`` names the rule."""

    def __init__(self, code: str, message: str, **detail: Any):
        super().__init__(f"{code}: {message}")
        self.code, self.detail = code, detail


# --- reading a value -----------------------------------------------------------------------------------------------


def code_of(fact: Any) -> str | None:
    """The code a coded fact states, whatever its origin (the override where there is one); None when nothing is
    stated or the text is not a code's form."""
    if not isinstance(fact, dict) or fact.get("origin") == facts.UNKNOWN:
        return None
    text = (fact.get("override") or {}).get("text") or fact.get("text")
    return text.get("en") if isinstance(text, dict) and set(text) == {"en"} else None


def canon_code(fact: Any) -> str | None:
    """The code a later step may use: a story fact's or a design's, never a suggestion's (``rc3_step3_facts.value``)."""
    if not isinstance(fact, dict):
        return None
    text = facts.value(fact)
    return text.get("en") if isinstance(text, dict) and set(text) == {"en"} else None


def _thirds(slot: str | None) -> tuple[int, int] | None:
    """The first and last third a slot covers, left = 0."""
    if slot is None:
        return None
    parts = slot.split(" ")
    return THIRDS.index(parts[0]), THIRDS.index(parts[-1])


def _order(fact: Any) -> int | None:
    code = code_of(fact)
    return int(code) if code is not None else None


# --- making a record -----------------------------------------------------------------------------------------------


def new_room(room_key: str, *, room_type: str = "unknown", setting: str = "unknown",
             recurring: bool = True, place_ids: Iterable[str] = ()) -> dict[str, Any]:
    """An empty room: every value unknown, four walls, no object. Its name is set by the first change."""
    content = {"schema": SCHEMA, "roomKey": room_key, "placeIds": list(place_ids), "name": facts.unknown(),
               "roomType": room_type, "setting": setting, "recurring": recurring, "sizeNote": facts.unknown(),
               "walls": [{"wallId": w, "label": facts.unknown(), "finish": facts.unknown()} for w in WALLS],
               "objects": [], "constraints": [], "questions": []}
    _require_valid(content)
    return content


def new_object(object_id: str, kind_key: str, category: str, *, permanence: str | None = None,
               essential: bool | None = None) -> dict[str, Any]:
    """An object with every value unknown. A structural object also gets its kind and its door and window fields."""
    if category not in CATEGORIES:
        raise RoomError("CATEGORY", f"unknown category {category!r}")
    obj: dict[str, Any] = {
        "objectId": object_id, "kindKey": kind_key, "category": category,
        "permanence": permanence or DEFAULT_PERMANENCE[category],
        "continuityEssential": category in ESSENTIAL if essential is None else essential, "itemId": None,
        **{name: facts.unknown() for name in OBJECT_FACTS}}
    if category == "structural":
        obj.update({name: facts.unknown() for name in STRUCTURAL_FIELDS})
    return obj


# --- the shape -----------------------------------------------------------------------------------------------------


def _code_errors(field: str, fact: dict[str, Any], where: str, room_key: str) -> list[str]:
    """A coded fact holds ``{"en": code}`` and nothing else, in its value and in its override."""
    if fact["origin"] == facts.UNKNOWN:
        return []
    texts = [fact["text"], *([fact["override"]["text"]] if fact["override"] else [])]
    allowed = _CODES[field]
    for text in texts:
        code = text.get("en") if set(text) == {"en"} else None
        if code is None:
            return [f"{where}.{field}: CODE_FORM"]
        if allowed is None:
            if code != OUTSIDE and (not _ROOM_KEY.fullmatch(code) or code == room_key):
                return [f"{where}.{field}: LEADS_TO"]
        elif code not in allowed:
            return [f"{where}.{field}: CODE"]
    return []


def _fact_errors(fact: Any, where: str) -> list[str]:
    found = facts.errors(fact)
    return [f"{where}: {', '.join(found)}"] if found else []


def _object_errors(obj: Any, room_key: str) -> list[str]:
    if not isinstance(obj, dict) or not isinstance(obj.get("objectId"), str):
        return ["objects: NOT_AN_OBJECT"]
    where = f"objects.{obj['objectId']}"
    structural = obj.get("category") == "structural"
    if set(obj) != (_STRUCTURAL_KEYS if structural else _OBJECT_KEYS):
        return [f"{where}: FIELDS"]
    out: list[str] = []
    if obj["category"] not in CATEGORIES:
        out.append(f"{where}: CATEGORY")
    if not _OBJECT_ID.fullmatch(obj["objectId"]):
        out.append(f"{where}: OBJECT_ID")
    if not isinstance(obj["kindKey"], str) or not _KEY.fullmatch(obj["kindKey"]):
        out.append(f"{where}: KIND_KEY")
    if obj["permanence"] not in PERMANENCE:
        out.append(f"{where}: PERMANENCE")
    if type(obj["continuityEssential"]) is not bool:
        out.append(f"{where}: ESSENTIAL")
    if obj["itemId"] is not None and not (isinstance(obj["itemId"], str) and _KEY.fullmatch(obj["itemId"])):
        out.append(f"{where}: ITEM_ID")
    names = (*OBJECT_FACTS, *(STRUCTURAL_FIELDS if structural else ()))
    for name in names:
        out += _fact_errors(obj[name], f"{where}.{name}")
    if out:
        return out
    if obj["name"]["origin"] == facts.UNKNOWN:
        out.append(f"{where}: NAME")  # an object is what its name says it is
    for name in names:
        if name not in WORD_FIELDS:
            out += _code_errors(name, obj[name], where, room_key)
    if out:
        return out
    wall, mount = code_of(obj["wall"]), code_of(obj["mount"])
    if wall is None and (code_of(obj["order"]) or code_of(obj["slot"]) or (mount and mount not in _OFF_WALL_MOUNTS)):
        out.append(f"{where}: NEEDS_WALL")
    if structural:
        kind = code_of(obj["kind"])
        if kind != "door" and any(code_of(obj[f]) for f in DOOR_FIELDS):
            out.append(f"{where}: DOOR_FIELDS")
        if kind != "window" and any(code_of(obj[f]) for f in WINDOW_FIELDS):
            out.append(f"{where}: WINDOW_FIELDS")
        if kind not in ("door", "doorway") and code_of(obj["leadsTo"]):
            out.append(f"{where}: LEADS_TO_NEEDS_OPENING")
    return out


def _wall_order_errors(objects: list[dict[str, Any]]) -> list[str]:
    """On each wall, known orders are distinct, and slots never go backwards along them."""
    out: list[str] = []
    by_wall: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for obj in objects:
        wall, order = code_of(obj["wall"]), _order(obj["order"])
        if wall is not None and order is not None:
            by_wall.setdefault(wall, []).append((order, obj))
    for wall, placed in by_wall.items():
        orders = [o for o, _ in placed]
        if len(set(orders)) != len(orders):
            out.append(f"walls.{wall}: ORDER_TWICE")
            continue
        last: tuple[int, int] | None = None
        for _order_n, obj in sorted(placed, key=lambda p: p[0]):
            span = _thirds(code_of(obj["slot"]))
            if span is None:
                continue
            if last is not None and (span[0] < last[0] or span[1] < last[1]):
                out.append(f"walls.{wall}: SLOT_ORDER {obj['objectId']}")
            last = span
    return out


def _constraint_errors(constraint: Any, object_ids: set[str]) -> list[str]:
    if not isinstance(constraint, dict) or not isinstance(constraint.get("constraintId"), str):
        return ["constraints: NOT_A_CONSTRAINT"]
    where = f"constraints.{constraint['constraintId']}"
    kind = constraint.get("type")
    if set(constraint) != {COUNT: _COUNT_KEYS, RELATION: _RELATION_KEYS}.get(kind, frozenset({None})):
        return [f"{where}: FIELDS"]
    out = _fact_errors(constraint["stated"], f"{where}.stated")
    if not _CONSTRAINT_ID.fullmatch(constraint["constraintId"]) or (
            constraint["constraintId"][:3] != ("cnt" if kind == COUNT else "rel")):
        out.append(f"{where}: CONSTRAINT_ID")
    if constraint["stated"].get("origin") == facts.UNKNOWN:
        out.append(f"{where}: NOT_STATED")
    if kind == COUNT:
        if not isinstance(constraint["kindKey"], str) or not _KEY.fullmatch(constraint["kindKey"]):
            out.append(f"{where}: KIND_KEY")
        if type(constraint["equals"]) is not int or not 0 <= constraint["equals"] <= MAX_ORDER:
            out.append(f"{where}: EQUALS")
    else:
        if constraint["is"] not in RELATIONS:
            out.append(f"{where}: RELATION")
        if constraint["a"] not in object_ids or constraint["b"] not in object_ids or constraint["a"] == constraint["b"]:
            out.append(f"{where}: RELATION_OBJECTS")
        facing = constraint["facing"]
        if (constraint["is"] in FACING_RELATIONS) != (facing is not None) or (facing is not None and facing not in WALLS):
            out.append(f"{where}: FACING")
    return out


def _question_errors(question: Any) -> list[str]:
    if not isinstance(question, dict) or not isinstance(question.get("questionId"), str):
        return ["questions: NOT_A_QUESTION"]
    where = f"questions.{question['questionId']}"
    if set(question) != _QUESTION_KEYS:
        return [f"{where}: FIELDS"]
    out: list[str] = []
    if not _QUESTION_ID.fullmatch(question["questionId"]) or question["kind"] != COUNT:
        out.append(f"{where}: QUESTION")
    if not isinstance(question["kindKey"], str) or not _KEY.fullmatch(question["kindKey"]):
        out.append(f"{where}: KIND_KEY")
    if not isinstance(question["objects"], list) or not all(isinstance(o, str) for o in question["objects"]):
        out.append(f"{where}: OBJECTS")
    if not isinstance(question["note"], str) or not facts.storable(question["note"]):
        out.append(f"{where}: NOTE")
    if facts.writer_kind(question["askedBy"]) == facts.UNKNOWN_WRITER or not facts.is_time(question["askedAt"]):
        out.append(f"{where}: ASKED")
    answer = question["answer"]
    if question["state"] == "open":
        if answer is not None:
            out.append(f"{where}: ANSWER")
    elif question["state"] == "answered":
        if not (isinstance(answer, dict) and set(answer) == _ANSWER_KEYS and type(answer["count"]) is int
                and 0 <= answer["count"] <= MAX_ORDER and facts.writer_kind(answer["by"]) == facts.OWNER
                and facts.is_time(answer["at"])):
            out.append(f"{where}: ANSWER")
    else:
        out.append(f"{where}: STATE")
    return out


def errors(content: Any) -> list[str]:
    """What is wrong with a room record's content, or []. Never raises, whatever it is given."""
    if not isinstance(content, dict):
        return ["NOT_AN_OBJECT"]
    v2 = content.get("schema") == SCHEMA_V2
    if set(content) != (_ROOM_KEYS | {"pack"} if v2 else _ROOM_KEYS):
        return ["FIELDS"]
    if content["schema"] not in (SCHEMA, SCHEMA_V2):
        return ["SCHEMA"]
    if v2:
        ids = {o.get("objectId") for o in content.get("objects") or [] if isinstance(o, dict)}
        pack_errors = place_pack.errors(content["pack"], {i for i in ids if isinstance(i, str)})
        if pack_errors:
            return [f"pack: {e}" for e in pack_errors]
    room_key = content["roomKey"]
    out: list[str] = []
    if not isinstance(room_key, str) or not _ROOM_KEY.fullmatch(room_key):
        return ["ROOM_KEY"]
    if not isinstance(content["placeIds"], list) or not all(
            isinstance(p, str) and _PLACE_ID.fullmatch(p) for p in content["placeIds"]) or len(
            set(content["placeIds"])) != len(content["placeIds"]):
        out.append("PLACE_IDS")
    if not isinstance(content["roomType"], str) or not _ROOM_TYPE.fullmatch(content["roomType"]):
        out.append("ROOM_TYPE")
    if content["setting"] not in SETTINGS:
        out.append("SETTING")
    if type(content["recurring"]) is not bool:
        out.append("RECURRING")
    for name in ROOM_FACTS:
        out += _fact_errors(content[name], name)
    walls = content["walls"]
    if not isinstance(walls, list) or [w.get("wallId") if isinstance(w, dict) else None for w in walls] != list(WALLS):
        out.append("WALLS")
    else:
        for wall in walls:
            if set(wall) != _WALL_KEYS:
                out.append(f"walls.{wall['wallId']}: FIELDS")
                continue
            for name in WALL_FACTS:
                out += _fact_errors(wall[name], f"walls.{wall['wallId']}.{name}")
    objects, constraints, questions = content["objects"], content["constraints"], content["questions"]
    if not all(isinstance(x, list) for x in (objects, constraints, questions)):
        return [*out, "LISTS"]
    for obj in objects:
        out += _object_errors(obj, room_key)
    ids = [o.get("objectId") for o in objects if isinstance(o, dict)]
    if len(set(ids)) != len(ids):
        out.append("OBJECT_TWICE")
    if out:
        return out
    out += _wall_order_errors(objects)
    object_ids = set(ids)
    for constraint in constraints:
        out += _constraint_errors(constraint, object_ids)
    if out:
        return out
    if len({c["constraintId"] for c in constraints}) != len(constraints):
        out.append("CONSTRAINT_TWICE")
    counted = [c["kindKey"] for c in constraints if c["type"] == COUNT]
    if len(set(counted)) != len(counted):
        out.append("COUNT_TWICE")
    for question in questions:
        out += _question_errors(question)
    if not out and len({q["questionId"] for q in questions}) != len(questions):
        out.append("QUESTION_TWICE")
    return out


def _require_valid(content: dict[str, Any]) -> None:
    found = errors(content)
    if found:
        raise RoomError("SHAPE", "; ".join(found), errors=found)


# --- the count-constraint gate -------------------------------------------------------------------------------------


def counts(content: dict[str, Any]) -> dict[str, int]:
    """How many objects of each kind the room lists, whatever their origin."""
    out: dict[str, int] = {}
    for obj in content["objects"]:
        out[obj["kindKey"]] = out.get(obj["kindKey"], 0) + 1
    return out


def approval_errors(content: Any) -> list[dict[str, Any]]:
    """Why this content cannot be approved, or []. The shape first; then every object and constraint decided, no open
    question, and every count constraint holding. Never raises."""
    found = errors(content)
    if found:
        return [{"code": "SHAPE", "errors": found}]
    out: list[dict[str, Any]] = []
    if content["schema"] == SCHEMA_V2:  # Slice 2: the place pack is approved with the room, every entry decided
        found = place_pack.approval_errors(content["pack"], {o["objectId"] for o in content["objects"]})
        out += found or place_pack.layout_errors(content["pack"], content["roomKey"])  # review M3
    for obj in content["objects"]:
        if facts.value(obj["name"]) is None:  # a suggestion, or story statements that disagree
            out.append({"code": "OBJECT_NOT_DECIDED", "objectId": obj["objectId"]})
    for constraint in content["constraints"]:
        if not facts.is_canon(constraint["stated"]):
            out.append({"code": "CONSTRAINT_NOT_DECIDED", "constraintId": constraint["constraintId"]})
    for question in content["questions"]:
        if question["state"] == "open":
            out.append({"code": "OPEN_QUESTION", "questionId": question["questionId"]})
    listed = counts(content)
    for constraint in content["constraints"]:
        if constraint["type"] == COUNT and facts.is_canon(constraint["stated"]):
            have = listed.get(constraint["kindKey"], 0)
            if have != constraint["equals"]:
                out.append({"code": "COUNT", "constraintId": constraint["constraintId"],
                            "kindKey": constraint["kindKey"], "equals": constraint["equals"], "listed": have})
    return out


# --- operations ----------------------------------------------------------------------------------------------------


def _text_of(texts: dict[str, list[dict[str, str]]] | None, episode: Any) -> list[dict[str, str]]:
    if not texts or episode not in texts:
        raise RoomError("NO_TEXT", "a quote is checked against the episode's text, which was not given")
    return texts[episode]


def _value_text(field: str, value: Any) -> dict[str, str]:
    """The text a fact of ``field`` is made with: a code as ``{"en": code}``, words as they are."""
    if field in _WORDS:
        return value
    if type(value) is int:
        value = str(value)
    return {"en": value} if isinstance(value, str) else value


def _made(field: str, value: Any, op: dict[str, Any], by: str, at: str,
          texts: dict[str, list[dict[str, str]]] | None) -> dict[str, Any]:
    """The fact ``by`` states: a story fact with its quote, a person's design, else a suggestion."""
    text = _value_text(field, value)
    try:
        if op.get("quote") is not None:
            return facts.source(text, quote=op["quote"], paragraph=op.get("paragraph"), episode=op.get("episode"),
                                paragraphs=_text_of(texts, op.get("episode")), by=by, at=at)
        if facts.writer_kind(by) == facts.OWNER:
            return facts.design(text, by=by, at=at)
        return facts.suggested(text, by=by, at=at)
    except facts.FactError as err:
        raise RoomError(err.code, str(err)) from err


def _set_fact(current: dict[str, Any], field: str, op: dict[str, Any], by: str, at: str,
              texts: dict[str, list[dict[str, str]]] | None) -> dict[str, Any]:
    """A field gets what ``by`` says. Unknown: filled. A design: the owner changes it. A suggestion: the owner accepts it
    in their words. A story fact: another statement with a quote, or the owner's override with a reason."""
    owner = facts.writer_kind(by) == facts.OWNER
    origin = current["origin"]
    try:
        if op.get("quote") is None and owner and origin == facts.DESIGN:
            return facts.redesign(current, _value_text(field, op["value"]), by=by, at=at)
        if op.get("quote") is None and owner and origin == facts.SUGGESTED:
            return facts.accept(current, by=by, at=at, text=_value_text(field, op["value"]))
        if op.get("quote") is None and owner and origin == facts.SOURCE:
            return facts.override(current, _value_text(field, op["value"]), by=by, at=at,
                                  reason=str(op.get("reason") or ""))
        made = _made(field, op["value"], op, by, at, texts)
        if origin == facts.SOURCE and made["origin"] == facts.SOURCE:
            return facts.add_statement(current, made)
        return facts.fill(current, made)
    except facts.FactError as err:
        raise RoomError(err.code, str(err)) from err


def _object(content: dict[str, Any], object_id: Any) -> dict[str, Any]:
    for obj in content["objects"]:
        if obj["objectId"] == object_id:
            return obj
    raise RoomError("NO_OBJECT", f"no object {object_id!r}")


def _target(content: dict[str, Any], op: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """The dict that holds the field an operation names: the room, a wall or an object."""
    field = op.get("field")
    if "object" in op:
        obj = _object(content, op["object"])
        if field not in obj or field in ("objectId", "kindKey", "category", "permanence", "continuityEssential",
                                         "itemId"):
            raise RoomError("FIELD", f"{field!r} is not a value of this object")
        return obj, field
    if "wall" in op:
        if op["wall"] not in WALLS or field not in WALL_FACTS:
            raise RoomError("FIELD", f"{field!r} is not a value of wall {op.get('wall')!r}")
        return content["walls"][WALLS.index(op["wall"])], field
    if field not in ROOM_FACTS:
        raise RoomError("FIELD", f"{field!r} is not a value of the room")
    return content, field


def _require_owner(by: str, what: str) -> None:
    if facts.writer_kind(by) != facts.OWNER:
        raise RoomError("OWNER_ONLY", f"only a person {what}; a model, a read of a picture or a script suggests")


def _apply(content: dict[str, Any], op: Any, by: str, at: str,
           texts: dict[str, list[dict[str, str]]] | None) -> None:
    if not isinstance(op, dict) or not isinstance(op.get("op"), str):
        raise RoomError("OP", "an operation is an object with its ``op``")
    kind = op["op"]
    if kind == "add_object":
        object_id = op.get("objectId")
        if any(o["objectId"] == object_id for o in content["objects"]):
            raise RoomError("OBJECT_TWICE", f"{object_id!r} is in the room already")
        obj = new_object(object_id, op.get("kindKey"), op.get("category"), permanence=op.get("permanence"),
                         essential=op.get("continuityEssential"))
        obj["name"] = _made("name", op.get("name"), op, by, at, texts)
        content["objects"].append(obj)
    elif kind == "set":
        holder, field = _target(content, op)
        holder[field] = _set_fact(holder[field], field, op, by, at, texts)
    elif kind in ("accept", "reject", "clear"):
        holder, field = _target(content, op)
        try:
            if kind == "accept":
                holder[field] = facts.accept(holder[field], by=by, at=at)
            elif kind == "reject":
                holder[field] = facts.reject(holder[field], by=by, at=at, reason=str(op.get("reason") or ""))
            else:
                _require_owner(by, "clears a value")
                if holder[field]["origin"] != facts.DESIGN:
                    raise RoomError("NOT_A_DESIGN", "only a design is cleared; a story fact is never erased")
                kept = holder[field]["others"]
                holder[field] = facts.unknown()
                holder[field]["others"] = kept
        except facts.FactError as err:
            raise RoomError(err.code, str(err)) from err
        if field == "name" and "object" in op and holder["name"]["origin"] == facts.UNKNOWN:
            content["objects"].remove(holder)  # a rejected object is no longer in the room
    elif kind == "remove_object":
        _require_owner(by, "removes an object")
        obj = _object(content, op.get("object"))
        if obj["name"]["origin"] == facts.SOURCE:
            raise RoomError("STORY_OBJECT", "an object the story states is never removed")
        if not facts.filled(op.get("reason")):
            raise RoomError("REASON", "removing an object needs a reason")
        content["objects"].remove(obj)
    elif kind == "set_key":
        _require_owner(by, "changes how an object is counted or classed")
        obj = _object(content, op.get("object"))
        field = op.get("field")
        if field not in ("kindKey", "permanence", "continuityEssential", "itemId"):
            raise RoomError("FIELD", f"{field!r} is not an object's key field")
        obj[field] = op.get("value")
    elif kind == "add_constraint":
        stated = _made("stated", op.get("stated"), op, by, at, texts)
        base = {"constraintId": op.get("constraintId"), "type": op.get("type"), "stated": stated}
        if op.get("type") == COUNT:
            base.update(kindKey=op.get("kindKey"), equals=op.get("equals"))
        elif op.get("type") == RELATION:
            base.update(a=op.get("a"), b=op.get("b"), facing=op.get("facing"))
            base["is"] = op.get("is")
        else:
            raise RoomError("CONSTRAINT", f"unknown constraint type {op.get('type')!r}")
        if any(c["constraintId"] == base["constraintId"] for c in content["constraints"]):
            raise RoomError("CONSTRAINT_TWICE", f"{base['constraintId']!r} is a constraint already")
        content["constraints"].append(base)
    elif kind in ("accept_constraint", "reject_constraint", "remove_constraint"):
        constraint = next((c for c in content["constraints"] if c["constraintId"] == op.get("constraint")), None)
        if constraint is None:
            raise RoomError("NO_CONSTRAINT", f"no constraint {op.get('constraint')!r}")
        try:
            if kind == "accept_constraint":
                constraint["stated"] = facts.accept(constraint["stated"], by=by, at=at)
                return
            if kind == "reject_constraint":
                # only a person refuses a suggested constraint; the reason stays in the decision's operations
                facts.reject(constraint["stated"], by=by, at=at)
            else:
                _require_owner(by, "removes a constraint")
                if constraint["stated"]["origin"] == facts.SOURCE:
                    raise RoomError("STORY_CONSTRAINT", "a constraint the story states is never removed")
        except facts.FactError as err:
            raise RoomError(err.code, str(err)) from err
        content["constraints"].remove(constraint)
    elif kind == "ask_count":
        question_id = op.get("questionId")
        if any(q["questionId"] == question_id for q in content["questions"]):
            raise RoomError("QUESTION_TWICE", f"{question_id!r} is asked already")
        content["questions"].append({
            "questionId": question_id, "kind": COUNT, "kindKey": op.get("kindKey"), "objects": list(op.get("objects") or []),
            "note": str(op.get("note") or ""), "askedBy": by, "askedAt": at, "state": "open", "answer": None})
    elif kind == "answer_count":
        _require_owner(by, "answers a question")
        question = next((q for q in content["questions"] if q["questionId"] == op.get("question")), None)
        if question is None or question["state"] != "open":
            raise RoomError("NO_QUESTION", f"no open question {op.get('question')!r}")
        count = op.get("count")
        question.update(state="answered", answer={"count": count, "by": by, "at": at})
        constraint_id = f"cnt_{question['kindKey']}"
        content["constraints"] = [c for c in content["constraints"]
                                  if not (c["type"] == COUNT and c["kindKey"] == question["kindKey"]
                                          and c["stated"]["origin"] != facts.SOURCE)]
        content["constraints"].append({
            "constraintId": constraint_id, "type": COUNT, "kindKey": question["kindKey"], "equals": count,
            "stated": facts.design({"en": f"exactly {count}: {question['kindKey']}"}, by=by, at=at)})
    elif kind == "pack_start":
        # Slice 2 (D2): the version gains a place pack (schema v2); the coordinate frame it shares with its connected
        # rooms is named here.
        if content["schema"] == SCHEMA_V2:
            raise RoomError("PACK_TWICE", "this room has its place pack already")
        content["schema"], content["pack"] = SCHEMA_V2, place_pack.new_pack(str(op.get("frameId") or ""))
    elif kind == "pack_confirm":
        if content["schema"] != SCHEMA_V2:
            raise RoomError("NO_PACK", "start the place pack first")
        try:
            content["pack"] = place_pack.confirm_view(content["pack"], op.get("id"), by=by)
        except place_pack.PackError as err:
            raise RoomError(err.code, str(err)) from err
    elif kind in ("pack_set", "pack_accept", "pack_remove"):
        if content["schema"] != SCHEMA_V2:
            raise RoomError("NO_PACK", "start the place pack first")
        try:
            if kind == "pack_set":
                content["pack"] = place_pack.set_entry(content["pack"], op.get("kind"), op.get("value"), by=by, at=at)
            elif kind == "pack_accept":
                content["pack"] = place_pack.accept_entry(content["pack"], op.get("kind"), op.get("id"), by=by, at=at)
            else:
                content["pack"] = place_pack.remove_entry(content["pack"], op.get("kind"), op.get("id"), by=by)
        except place_pack.PackError as err:
            raise RoomError(err.code, str(err)) from err
    elif kind == "set_room":
        _require_owner(by, "changes the room's type, setting, recurrence or place keys")
        field = op.get("field")
        if field not in ("roomType", "setting", "recurring", "placeIds"):
            raise RoomError("FIELD", f"{field!r} is not a room field")
        content[field] = copy.deepcopy(op.get("value"))
    else:
        raise RoomError("OP", f"unknown operation {kind!r}")


def apply_ops(content: dict[str, Any], ops: Any, *, by: str, at: str,
              texts: dict[str, list[dict[str, str]]] | None = None) -> dict[str, Any]:
    """The content after every operation, done in the name of ``by``, or a refusal; the input is left alone. All
    operations are done or none, and the result keeps every rule of ``errors``."""
    if facts.writer_kind(by) == facts.UNKNOWN_WRITER:
        raise RoomError("WRITER", f"unknown writer {by!r}")
    if not facts.is_time(at):
        raise RoomError("AT", "a change records when it was made, with its time zone")
    if not isinstance(ops, list) or not ops:
        raise RoomError("OPS", "a change is a list of operations, at least one")
    out = copy.deepcopy(content)
    for op in ops:
        _apply(out, op, by, at, texts)
    _require_valid(out)
    return out


# --- versions and their decisions ----------------------------------------------------------------------------------


def digest(document: Any) -> str:
    """SHA-256 of a document, the same whatever order its fields were written in."""
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _require_decision(by: Any, at: Any, reason: Any) -> None:
    if facts.writer_kind(by) == facts.UNKNOWN_WRITER:
        raise RoomError("WRITER", f"unknown writer {by!r}")
    if not facts.is_time(at):
        raise RoomError("AT", "a decision records when it was made, with its time zone")
    if not facts.filled(reason):
        raise RoomError("REASON", "every decision carries a reason")


def _entry(history: dict[str, Any] | None, kind: str, version: int, content: dict[str, Any], *, by: str, at: str,
           reason: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    decisions = history["decisions"] if history else []
    n = len(decisions) + 1
    previous = digest(decisions[-1]) if decisions else None
    return {"schema": DECISION_SCHEMA, "n": n, "kind": kind, "version": version, "by": by, "at": at,
            "reason": reason.strip(), "previous": previous, "contentDigest": digest(content), **copy.deepcopy(extra or {})}


def _head(room_key: str, *, approved: int | None, pending: int | None, last: int, decisions: list[dict[str, Any]],
          identity: str | None) -> dict[str, Any]:
    return {"schema": HEAD_SCHEMA, "roomKey": room_key, "approved": approved, "pending": pending, "last": last,
            "decisions": len(decisions), "lastDecision": digest(decisions[-1]),
            "approvedIdentity": identity}


def _version(room_key: str, number: int, based_on: int | None, content: dict[str, Any], state: str,
             approval: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"schema": VERSION_SCHEMA, "roomKey": room_key, "number": number, "basedOn": based_on, "state": state,
            "content": content, "approval": approval}


def _result(history: dict[str, Any] | None, entry: dict[str, Any], head: dict[str, Any],
            version_docs: list[dict[str, Any]], creates: set[int]) -> dict[str, Any]:
    """The documents a decision writes: the head (created with the record, else set), each version (created when new, else set while it was pending),
    and the decision (created, never set)."""
    writes = [{"path": "", "op": "create" if history is None else "set", "data": copy.deepcopy(head)}]
    writes += [{"path": f"versions/{doc['number']}", "op": "create" if doc["number"] in creates else "set",
                "data": copy.deepcopy(doc)} for doc in version_docs]
    writes.append({"path": f"decisions/{entry['n']}", "op": "create", "data": copy.deepcopy(entry)})
    decisions = [*(history["decisions"] if history else []), entry]
    versions_by_n = {d["number"]: d for d in (history["versions"] if history else [])}
    versions_by_n.update({d["number"]: d for d in version_docs})
    return {"writes": writes, "history": {"head": head, "versions": [versions_by_n[n] for n in sorted(versions_by_n)],
                                          "decisions": decisions}}


def create(room_key: str, ops: list[dict[str, Any]], *, by: str, at: str, reason: str,
           room_type: str = "unknown", setting: str = "unknown", recurring: bool = True,
           place_ids: Iterable[str] = (), texts: dict[str, list[dict[str, str]]] | None = None) -> dict[str, Any]:
    """A new room record: version 1, pending, made by ``ops`` on an empty room (its name among them). No picture is
    needed, and none is read."""
    _require_decision(by, at, reason)
    content = apply_ops(new_room(room_key, room_type=room_type, setting=setting, recurring=recurring,
                                 place_ids=place_ids), ops, by=by, at=at, texts=texts)
    if content["name"]["origin"] == facts.UNKNOWN:
        raise RoomError("NAME", "a room is created with its name")
    entry = _entry(None, "create", 1, content, by=by, at=at, reason=reason, extra={"ops": copy.deepcopy(ops)})
    doc = _version(room_key, 1, None, content, PENDING)
    head = _head(room_key, approved=None, pending=1, last=1, decisions=[entry], identity=None)
    return _result(None, entry, head, [doc], {1})


def _require_history(history: Any) -> None:
    found = history_errors(history)
    if found:
        raise RoomError("HISTORY", "; ".join(found), errors=found)


def _version_of(history: dict[str, Any], number: Any) -> dict[str, Any]:
    for doc in history["versions"]:
        if doc["number"] == number:
            return doc
    raise RoomError("NO_VERSION", f"no version {number!r}")


def _require_read(history: dict[str, Any], decisions: Any) -> None:
    if type(decisions) is not int or decisions != len(history["decisions"]):
        raise RoomError("STALE", "the record changed since it was read; read it again",
                        decisions=len(history["decisions"]))


def change(history: dict[str, Any], ops: list[dict[str, Any]], *, decisions: int, by: str, at: str, reason: str,
           texts: dict[str, list[dict[str, str]]] | None = None) -> dict[str, Any]:
    """Operations on the pending version; with none pending, a new pending version opens on the approved one."""
    _require_history(history)
    _require_read(history, decisions)
    _require_decision(by, at, reason)
    head = history["head"]
    if head["pending"] is None and head["approved"] is None:
        raise RoomError("NOTHING_TO_CHANGE", "every version was discarded and none approved: create the room again")
    if head["pending"] is not None:
        doc = copy.deepcopy(_version_of(history, head["pending"]))
        doc["content"] = apply_ops(doc["content"], ops, by=by, at=at, texts=texts)
        creates: set[int] = set()
    else:
        base = _version_of(history, head["approved"])
        number = head["last"] + 1
        doc = _version(head["roomKey"], number, base["number"],
                       apply_ops(base["content"], ops, by=by, at=at, texts=texts), PENDING)
        creates = {number}
    entry = _entry(history, "change", doc["number"], doc["content"], by=by, at=at, reason=reason,
                   extra={"ops": copy.deepcopy(ops)})
    new_head = _head(head["roomKey"], approved=head["approved"], pending=doc["number"],
                     last=max(head["last"], doc["number"]), decisions=[*history["decisions"], entry],
                     identity=head["approvedIdentity"])
    return _result(history, entry, new_head, [doc], creates)


def _require_approver(by: str, approvers: Any) -> None:
    """AR-a: the server's approver allowlist, never the browser-set Environment Owner. With none, nothing is decided."""
    if not isinstance(approvers, (set, frozenset)) or not approvers:
        raise RoomError("NO_APPROVER", "no approver is configured, so nothing is approved or discarded")
    if guard.approver_id(by, frozenset(approvers)) is None:
        raise RoomError("NOT_APPROVER", "only an approver on the server's allowlist decides")


def _marks(session_ref: Any) -> dict[str, str]:
    """AR-b: what an approver's decision carries, from Store A's guard: the identity mark and the session reference (a
    keyed hash of the session, never the session itself). A decision without a reference is refused."""
    try:
        return guard.marks(session_ref)
    except ValueError as err:
        raise RoomError("SESSION_REF", "a decision carries the session reference: a keyed hash, never the session") from err


def approve(history: dict[str, Any], *, version: int, decisions: int, by: str, at: str, reason: str,
            approvers: frozenset[str], session_ref: str) -> dict[str, Any]:
    """The pending version becomes the approved one, when the count-constraint gate lets it. It never changes again."""
    _require_history(history)
    _require_read(history, decisions)
    _require_decision(by, at, reason)
    _require_approver(by, approvers)
    marks = _marks(session_ref)
    head = history["head"]
    if head["pending"] != version:
        raise RoomError("NOT_PENDING", f"version {version!r} is not the pending one")
    doc = copy.deepcopy(_version_of(history, version))
    refused = approval_errors(doc["content"])
    if refused:
        raise RoomError("NOT_APPROVABLE", ", ".join(r["code"] for r in refused), refused=refused)
    if doc["content"].get("schema") == SCHEMA_V2:  # world builder (W7): each new picture names the layout approved
        approved = head.get("approved")
        previous = _version_of(history, approved)["content"].get("pack") if approved is not None else None
        doc["content"] = {**doc["content"], "pack": place_pack.stamp_views(doc["content"]["pack"], previous)}
        stale = place_pack.picture_errors(doc["content"]["pack"])  # re-review N2: a picture approved before stamping
        if stale:
            raise RoomError("NOT_APPROVABLE", ", ".join(r["code"] for r in stale), refused=stale)
    approval = {"by": by, "at": at, **marks}
    identity = marks["identity"]
    doc.update(state=APPROVED, approval=approval)
    entry = _entry(history, "approve", version, doc["content"], by=by, at=at, reason=reason,
                   extra={"approval": approval})
    new_head = _head(head["roomKey"], approved=version, pending=None, last=head["last"],
                     decisions=[*history["decisions"], entry], identity=identity)
    return _result(history, entry, new_head, [doc], set())


def discard(history: dict[str, Any], *, version: int, decisions: int, by: str, at: str, reason: str,
            approvers: frozenset[str], session_ref: str) -> dict[str, Any]:
    """The pending version is given up; its number is never used again. The decision carries the approver's marks."""
    _require_history(history)
    _require_read(history, decisions)
    _require_decision(by, at, reason)
    _require_approver(by, approvers)
    marks = _marks(session_ref)
    head = history["head"]
    if head["pending"] != version:
        raise RoomError("NOT_PENDING", f"version {version!r} is not the pending one")
    doc = copy.deepcopy(_version_of(history, version))
    doc["state"] = DISCARDED
    entry = _entry(history, "discard", version, doc["content"], by=by, at=at, reason=reason, extra={"marks": marks})
    new_head = _head(head["roomKey"], approved=head["approved"], pending=None, last=head["last"],
                     decisions=[*history["decisions"], entry], identity=head["approvedIdentity"])
    return _result(history, entry, new_head, [doc], set())


def history_errors(history: Any) -> list[str]:
    """What is wrong with a stored history, or []. The chain of decisions, the numbers, who approved, and that each
    version holds what its last decision made. Never raises."""
    if not isinstance(history, dict) or set(history) != {"head", "versions", "decisions"}:
        return ["HISTORY"]
    head, docs, decisions = history["head"], history["versions"], history["decisions"]
    if not isinstance(head, dict) or head.get("schema") != HEAD_SCHEMA or not isinstance(docs, list) or not isinstance(
            decisions, list) or not decisions:
        return ["HISTORY"]
    out: list[str] = []
    previous: str | None = None
    last_made: dict[int, dict[str, Any]] = {}
    states: dict[int, str] = {}
    approved: int | None = None
    identity: str | None = None
    for i, entry in enumerate(decisions, start=1):
        if not isinstance(entry, dict) or entry.get("schema") != DECISION_SCHEMA or entry.get("n") != i:
            return [*out, f"decisions.{i}: ENTRY"]
        if entry.get("previous") != previous:
            out.append(f"decisions.{i}: CHAIN")
        previous = digest(entry)
        number, kind = entry.get("version"), entry.get("kind")
        state = states.get(number)
        if kind == "create" and i == 1 and number == 1:
            states[number] = PENDING
        elif kind == "change" and (state == PENDING or (state is None and approved is not None
                                                        and number == max(states) + 1 and PENDING not in states.values())):
            states[number] = PENDING
        elif kind in ("approve", "discard") and state == PENDING:
            if not (facts.writer_kind(entry.get("by")) == facts.OWNER):
                out.append(f"decisions.{i}: BY")
            states[number] = APPROVED if kind == "approve" else DISCARDED
            if kind == "approve":
                approved = number
                identity = (entry.get("approval") or {}).get("identity")
        else:
            out.append(f"decisions.{i}: STEP")
            continue
        last_made[number] = entry
    by_number = {d.get("number"): d for d in docs if isinstance(d, dict)}
    if set(by_number) != set(states) or len(by_number) != len(docs):
        out.append("VERSIONS")
    for number, doc in by_number.items():
        entry = last_made.get(number)
        if entry is None or doc.get("schema") != VERSION_SCHEMA or doc.get("roomKey") != head.get("roomKey"):
            out.append(f"versions.{number}: VERSION")
            continue
        if doc.get("state") != states[number] or digest(doc.get("content")) != entry["contentDigest"]:
            out.append(f"versions.{number}: CONTENT")
        if errors(doc.get("content")):
            out.append(f"versions.{number}: SHAPE")
        elif doc.get("state") == APPROVED and approval_errors(doc.get("content")):
            out.append(f"versions.{number}: NOT_APPROVABLE")  # review-d L-1: an approved version passes the gate again
        if doc.get("state") == APPROVED and doc.get("approval") != entry.get("approval"):
            out.append(f"versions.{number}: APPROVAL")
    pending = next((n for n, s in states.items() if s == PENDING), None)
    expected = _head(head.get("roomKey"), approved=approved, pending=pending, last=max(states, default=0),
                     decisions=decisions, identity=identity)
    if head != expected:
        out.append("HEAD")
    return out


# --- K-4: the approved room ----------------------------------------------------------------------------------------


def _shown(fact: dict[str, Any], coded: bool) -> dict[str, Any]:
    """A value as a reader gets it: what it says, and its origin. A suggestion's words are shown, never used."""
    stated = code_of(fact) if coded else ((fact.get("override") or {}).get("text") or fact.get("text"))
    used = canon_code(fact) if coded else facts.value(fact)
    return {"value": copy.deepcopy(used), "stated": copy.deepcopy(stated), "origin": fact["origin"],
            "differsFromStory": facts.differs_from_story(fact)}


def _read_object(obj: dict[str, Any]) -> dict[str, Any]:
    out = {"objectId": obj["objectId"], "kindKey": obj["kindKey"], "category": obj["category"],
           "permanence": obj["permanence"], "continuityEssential": obj["continuityEssential"], "itemId": obj["itemId"],
           "origin": obj["name"]["origin"]}
    for name in OBJECT_FACTS + (STRUCTURAL_FIELDS if obj["category"] == "structural" else ()):
        out[name] = _shown(obj[name], name not in WORD_FIELDS)
    return out


def approved_room(history: Any, *, root: str, production: bool = False) -> dict[str, Any]:
    """K-4. ``state``: ``approved`` (with the room by wall, counts, openings and constraints, every value with its
    origin), ``not_approved`` (today's room text is used), ``gate_closed`` (a series-scoped record: unreadable until
    the series gate opens, Q13-b) or ``broken`` (a history whose seal fails: read as not approved). A ``production``
    read counts only a version whose approval was made with a verified identity (AR-a conditions 3 and 4): one approved
    before identity was verified reads as ``not_approved`` there until the owner re-confirms it after design A."""
    base = {"schema": READ_SCHEMA, "kind": "rc4.room_record"}
    if not isinstance(root, str) or not root.startswith("projects/"):
        return {**base, "state": "gate_closed"}
    if history is None:
        return {**base, "state": "not_approved"}
    if history_errors(history):
        return {**base, "state": "broken"}
    head = history["head"]
    if head["approved"] is None:
        return {**base, "state": "not_approved", "roomKey": head["roomKey"]}
    doc = _version_of(history, head["approved"])
    if production and doc["approval"]["identity"] != VERIFIED:
        return {**base, "state": "not_approved", "roomKey": head["roomKey"], "why": BEFORE_VERIFIED}
    content = doc["content"]
    walls: dict[str, list[dict[str, Any]]] = {w: [] for w in WALLS}
    unplaced: list[dict[str, Any]] = []
    for obj in content["objects"]:
        wall = canon_code(obj["wall"])
        (walls[wall] if wall else unplaced).append(_read_object(obj))
    for wall in WALLS:
        walls[wall].sort(key=lambda o: (o["order"]["value"] is None, int(o["order"]["value"] or 0)))
    openings = [{"objectId": o["objectId"], "kind": _shown(o["kind"], True), "leadsTo": _shown(o["leadsTo"], True)}
                for o in content["objects"] if o["category"] == "structural"]
    return {**base, "state": "approved", "roomKey": head["roomKey"], "version": doc["number"],
            "approval": copy.deepcopy(doc["approval"]), "placeIds": list(content["placeIds"]),
            "name": _shown(content["name"], False), "sizeNote": _shown(content["sizeNote"], False),
            "roomType": content["roomType"], "setting": content["setting"],
            "walls": {w: {"label": _shown(content["walls"][i]["label"], False),
                          "finish": _shown(content["walls"][i]["finish"], False), "objects": walls[w]}
                      for i, w in enumerate(WALLS)},
            "unplaced": unplaced, "counts": counts(content), "openings": openings,
            "constraints": copy.deepcopy(content["constraints"]),
            # Slice 2: the approved place pack (designs only), with each object's words for its boxes
            **({"pack": place_pack.read(content["pack"]),
                "objectWords": {o["objectId"]: {"label": facts.value(o["name"]), "look": facts.value(o["look"])}
                                for o in content["objects"]}}
               if content["schema"] == SCHEMA_V2 else {})}
