"""Step 3 M4 (S3-304, task B-02): an existing Background Bible room brought in as suggestions. Pure: no I/O, a dry run.

The Step 3 proposal §7.8: "Existing rooms are brought in as suggestions. Everything read from pictures before this rule,
including the two air conditioners, returns as a question." An existing room (``rc4.room.v1`` and its current layout
version, as ``rc3_background_bible`` stores them) was made from a read of a drawn picture, so nothing in it is a story
fact or the owner's decision. ``plan_import`` turns it into the operations that would create a new room record
(``rc3_bible_room_records``) in the name of ``script:rc4_room_import``:

- every object becomes a **suggested** object (its name, its look from the stored description, its wall and its order),
  keeping its ``objectId`` so later steps can still name it; nothing is accepted for the owner;
- every field D8 added (``slot``, ``mount``, ``kind``, the door and window fields, ``leadsTo``) stays ``unknown``. The
  name test that counts a window as a door (``rc3_bible_drafts.is_door``) is not used: name words never decide a kind;
- **a kind listed more than once is a count question for the PD** (the ``_2`` duplicates of ``objects_from_record``),
  with every entry named. No count constraint is guessed;
- coordinates (``position``, ``size``, ``yaw``), zones and views are left out and listed in ``leftOut``.

**It writes nothing.** The result's ``writes`` is always empty; the existing room, its versions, views and bindings are
read by the caller and never changed. Creating the new record from the plan is a separate ``create`` and needs the
project's opt-in (Question C), which is not built here.
"""

from __future__ import annotations

import copy
import hashlib
import re
from typing import Any

from app.core import rc3_bible_room_records as rooms
from app.core import rc3_step3_facts as facts

IMPORT_SCHEMA = "rc4.room_record.import.v1"
IMPORTER = "script:rc4_room_import"
EXISTING_SCHEMA = "rc4.room.v1"
COORDINATES = ("position", "size", "yaw", "mountHeight")

_HANGUL = re.compile(r"[가-힣ㄱ-ㆎ]")
_SLUG = re.compile(r"[^a-z0-9]+")


class RoomImportError(ValueError):
    """An existing room that cannot be read as one. ``code`` names why."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


def kind_key(name: str) -> str:
    """The key an object is counted by: the slug of its name, or ``k_`` and a digest for a name with no Latin letters
    (two objects with the same name are of one kind)."""
    slug = _SLUG.sub("_", name.strip().lower()).strip("_")[:50]
    if len(slug) >= 3 and slug[0].isalpha():
        return slug
    return "k_" + hashlib.sha1(facts.plain(name).encode("utf-8")).hexdigest()[:8]


def _words(text: str) -> dict[str, str]:
    """Stored words as a text: Korean when they hold Hangul, else English."""
    return {"ko" if _HANGUL.search(text) else "en": text.strip()}


def _room_key(room_id: str) -> str:
    """The existing room's id when it is a room key already, else its slug and a digest of it."""
    if rooms._ROOM_KEY.fullmatch(room_id):
        return room_id
    slug = _SLUG.sub("_", room_id.lower()).strip("_")[:40] or "imported"
    return f"room_{slug}_{hashlib.sha1(room_id.encode('utf-8')).hexdigest()[:6]}"


def plan_import(room: dict[str, Any], version: dict[str, Any], *, name: dict[str, str] | None = None,
                at: str) -> dict[str, Any]:
    """The dry run for one existing room: the operations, the draft they make, the count questions, what was left
    out, and ``writes: []``. ``room`` and ``version`` are read as given and never changed."""
    if not isinstance(room, dict) or not isinstance(version, dict) or not isinstance(room.get("roomId"), str):
        raise RoomImportError("NOT_A_ROOM", "an existing room and its layout version are needed")
    before = rooms.digest({"room": room, "version": version})
    room_key = _room_key(room["roomId"])
    # a stored object that is not a dict has no usable id or name: it is listed as left out, never dropped silently
    stored = [o if isinstance(o, dict) else {} for o in version.get("objects") or []]
    ops: list[dict[str, Any]] = [{"op": "set", "field": "name",
                                  "value": dict(name) if facts.is_text(name) else {"en": room["roomId"]}}]
    left_out: list[dict[str, Any]] = []
    by_wall: dict[str, list[int]] = {}
    for obj in stored:
        if obj.get("against") in rooms.WALLS and type(obj.get("order")) is int:
            by_wall.setdefault(obj["against"], []).append(obj["order"])
    distinct = {w for w, orders in by_wall.items() if len(set(orders)) == len(orders)}
    groups: dict[str, list[str]] = {}
    for obj in stored:
        object_id, label = obj.get("objectId"), str(obj.get("name") or "").strip()
        if not isinstance(object_id, str) or not rooms._OBJECT_ID.fullmatch(object_id) or not facts.filled(label):
            left_out.append({"what": "object", "objectId": object_id, "why": "no usable id or name"})
            continue
        key = kind_key(label)
        category = obj.get("category") if obj.get("category") in rooms.CATEGORIES else "unclassified"
        permanence = obj.get("permanence") if obj.get("permanence") in rooms.PERMANENCE else None
        essential = obj.get("continuityEssential") if type(obj.get("continuityEssential")) is bool else None
        ops.append({"op": "add_object", "objectId": object_id, "kindKey": key, "category": category,
                    "permanence": permanence, "continuityEssential": essential, "name": _words(label)})
        description = obj.get("description")
        if facts.filled(description):
            ops.append({"op": "set", "object": object_id, "field": "look", "value": _words(description)})
        wall = obj.get("against")
        if wall in rooms.WALLS:
            ops.append({"op": "set", "object": object_id, "field": "wall", "value": wall})
            if wall in distinct and type(obj.get("order")) is int and 1 <= obj["order"] <= rooms.MAX_ORDER:
                ops.append({"op": "set", "object": object_id, "field": "order", "value": obj["order"]})
        for field in COORDINATES:
            if obj.get(field) is not None:
                left_out.append({"what": field, "objectId": object_id, "why": "coordinates arrive with S3-310"})
        groups.setdefault(key, []).append(object_id)
    for wall in version.get("walls") or []:
        if isinstance(wall, dict) and wall.get("wallId") in rooms.WALLS and facts.filled(wall.get("finish")):
            ops.append({"op": "set", "wall": wall["wallId"], "field": "finish", "value": _words(wall["finish"])})
    questions = []
    for key, ids in groups.items():
        if len(ids) > 1:
            question = {"op": "ask_count", "questionId": f"q_count_{key}", "kindKey": key, "objects": list(ids),
                        "note": f"The stored room lists {len(ids)} of these, read from a picture. How many does this "
                                f"room have?"}
            ops.append(question)
            questions.append({k: v for k, v in question.items() if k != "op"})
    for zone in version.get("zones") or []:
        left_out.append({"what": "zone", "zoneId": (zone or {}).get("zoneId"), "why": "zones and connections come later"})
    room_type = room.get("roomType")
    if not (isinstance(room_type, str) and rooms._ROOM_TYPE.fullmatch(room_type)):
        room_type = "unknown"
    draft = rooms.apply_ops(rooms.new_room(room_key, room_type=room_type), ops, by=IMPORTER, at=at)
    after = rooms.digest({"room": room, "version": version})
    if after != before:  # a defect here, never the room's: nothing is to be changed
        raise RoomImportError("CHANGED_INPUT", "the import changed what it read")
    return {"schema": IMPORT_SCHEMA, "importer": IMPORTER, "existing": {
                "roomId": room["roomId"], "envId": room.get("envId"), "layoutVersion": version.get("version"),
                "schema": room.get("schema") or EXISTING_SCHEMA, "digest": before},
            "roomKey": room_key, "ops": copy.deepcopy(ops), "draft": draft, "questions": questions,
            "leftOut": left_out, "approvable": rooms.approval_errors(draft) == [], "writes": []}
