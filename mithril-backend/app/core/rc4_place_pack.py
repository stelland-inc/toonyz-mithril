"""Slice 2 (D2): the place pack, the part of a Step 3 room record (``rc4.room_record.v2``, S3-301's store) that makes
a place drawable from approved facts alone: the room's layout in metres, its doorways and the rooms they lead to
(connected spaces are other room records in the same coordinate frame), the staging zones placed in it, the ``BG:``
assets that are this place, its pictures (master, views, plates, each with the camera it was taken from and the
pixel box of each thing in it) and the Step 3 item each designed object is.

**Origins.** Every entry carries ``origin``: ``design`` (written or accepted by a person, ``owner:<uid>``) or
``suggested`` (written by an import, a model, a read of a picture or a script; shown, never used). An approved version
holds designs only (``approval_errors``): a suggestion becomes a fact only when the owner accepts it, and the record's
approval is the existing one (the Step 3 approver allowlist and a session reference). Nothing here approves anything.

**Pictures are facts of the version.** A view counts with its ``imageRef`` exactly; a redraw is a new entry in a new
pending version. A view with a failed people check cannot be approved.

**Readers** (``read``, ``world``): only an approved version's designs; ``world`` joins the approved packs of connected
rooms of one frame into the solver's ``rc4.world.v1`` shape (``rc3_world_model``), so every shot of the place is solved
from one approved layout. A character's height in metres is not a Step 3 fact: ``world`` takes heights from its caller
(the gate passes none it has not been given; see the gate's SCALE note).

Pure: no I/O, no clock, no settings.
"""

from __future__ import annotations

import copy
import math
import re
from typing import Any

from app.core import rc3_step3_facts as facts

SCHEMA = "rc4.place_pack.v1"
DESIGN, SUGGESTED = "design", "suggested"
KINDS = ("room", "openings", "objects", "zones", "bindings", "views", "items")
ROLES = ("master", "view", "plate")
FACES = ("far", "left", "right", "behind")
PEOPLE = ("pass", "fail")
OUTSIDE = "outside"
HERE = "here"
OPENING_KINDS = ("door", "arch")  # a door has a leaf (open or closed); an arch is always open

_FRAME = re.compile(r"frm_[a-z0-9_]{1,60}")
_ID = re.compile(r"[A-Za-z0-9_:.-]{1,128}")
_ROOM_KEY = re.compile(r"room_[a-z0-9_]{1,60}")
_ITEM = re.compile(r"(itm_[a-z0-9]{1,60}|I_[A-Z0-9_]{1,80})")
_META = frozenset({"origin", "by", "at"})
_FIELDS: dict[str, frozenset[str]] = {
    "room": frozenset({"polygon", "height"}),
    "openings": frozenset({"openingId", "objectId", "kind", "label", "span", "height", "hinge", "swingInto", "leadsTo",
                           "stagingIds"}),
    "objects": frozenset({"objectId", "box", "z"}),
    "zones": frozenset({"zoneId", "label", "point", "lying", "leadsTo"}),
    "bindings": frozenset({"assetId"}),
    "views": frozenset({"viewId", "imageRef", "baseImageRef", "role", "faces", "pose", "size", "crops", "lookOnly",
                        "peopleCheck"}),
    "items": frozenset({"objectId", "itemId"}),
}
_KEY_OF = {"openings": "openingId", "objects": "objectId", "zones": "zoneId", "bindings": "assetId",
           "views": "viewId", "items": "objectId"}
_POSE = frozenset({"x", "y", "z", "yaw", "hfov", "pitch"})


class PackError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


def new_pack(frame_id: str) -> dict[str, Any]:
    return {"schema": SCHEMA, "frameId": frame_id, "room": None, "openings": [], "objects": [], "zones": [],
            "bindings": [], "views": [], "items": []}


# --- shape ---------------------------------------------------------------------------------------------------------------


def _num(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _point(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 2 and all(_num(v) for v in value)


def _box(value: Any, n: int = 4) -> bool:
    return isinstance(value, list) and len(value) == n and all(_num(v) for v in value) and (
        n != 4 or (value[0] < value[2] and value[1] < value[3]))


def _words(value: Any) -> bool:
    """A plain-English name the solver uses in its words to the image model (never an ID): 1 to 80 characters."""
    return isinstance(value, str) and 0 < len(value.strip()) <= 80


def _target(value: Any) -> bool:
    return value == OUTSIDE or (isinstance(value, str) and bool(_ROOM_KEY.fullmatch(value)))


def _entry_errors(kind: str, entry: Any, object_ids: set[str]) -> list[str]:
    where = f"{kind}.{entry.get(_KEY_OF.get(kind, 'x'), '?') if isinstance(entry, dict) else '?'}"
    if not isinstance(entry, dict) or set(entry) != _FIELDS[kind] | _META:
        return [f"{where}: FIELDS"]
    out: list[str] = []
    if entry["origin"] not in (DESIGN, SUGGESTED) or facts.writer_kind(entry["by"]) == facts.UNKNOWN_WRITER \
            or not facts.is_time(entry["at"]):
        out.append(f"{where}: META")
    elif entry["origin"] == DESIGN and facts.writer_kind(entry["by"]) != facts.OWNER:
        out.append(f"{where}: DESIGN_BY_PERSON")  # a design is a person's; anything else only suggests
    if kind == "room":
        poly = entry["polygon"]
        if not isinstance(poly, list) or len(poly) < 3 or not all(_point(p) for p in poly) \
                or not _num(entry["height"]) or not 1.5 <= entry["height"] <= 20:
            out.append(f"{where}: GEOMETRY")
    elif kind == "openings":
        if not _ID.fullmatch(str(entry["openingId"])) or not (entry["objectId"] is None or entry["objectId"] in object_ids):
            out.append(f"{where}: ID")
        if not (isinstance(entry["span"], list) and len(entry["span"]) == 2 and all(_point(p) for p in entry["span"])) \
                or not _num(entry["height"]) or not (entry["hinge"] is None or _point(entry["hinge"])):
            out.append(f"{where}: GEOMETRY")
        if not (entry["swingInto"] is None or entry["swingInto"] in (HERE, entry["leadsTo"])) \
                or not _target(entry["leadsTo"]):
            out.append(f"{where}: TARGET")  # review M2: a leaf swings into this room or the doorway's far side
        if not isinstance(entry["stagingIds"], list) or not all(isinstance(s, str) and _ID.fullmatch(s)
                                                                 for s in entry["stagingIds"]):
            out.append(f"{where}: STAGING_IDS")
        if entry["kind"] not in OPENING_KINDS or not _words(entry["label"]) \
                or (entry["kind"] == "arch" and (entry["hinge"] is not None or entry["swingInto"] is not None)):
            out.append(f"{where}: KIND")  # an arch has no leaf to hinge or swing
    elif kind == "objects":
        if entry["objectId"] not in object_ids:
            out.append(f"{where}: NOT_IN_ROOM")  # a box is for an object the record lists
        if not _box(entry["box"]) or not _box(entry["z"], 2) or entry["z"][0] > entry["z"][1]:
            out.append(f"{where}: GEOMETRY")
    elif kind == "zones":
        if not _ID.fullmatch(str(entry["zoneId"])) or not (entry["label"] is None or _words(entry["label"])):
            out.append(f"{where}: ID")
        placed = entry["point"] is not None
        if (placed and not _point(entry["point"])) or not (entry["lying"] is None or _point(entry["lying"])) \
                or not (entry["leadsTo"] is None or _target(entry["leadsTo"])) or placed == (entry["leadsTo"] is not None):
            out.append(f"{where}: PLACE")  # a zone is a point of this room, or another room, never both or neither
    elif kind == "bindings":
        if not isinstance(entry["assetId"], str) or not entry["assetId"].startswith("BG:") \
                or not _ID.fullmatch(entry["assetId"]):
            out.append(f"{where}: ASSET")
    elif kind == "views":
        if not _ID.fullmatch(str(entry["viewId"])) or not (isinstance(entry["imageRef"], str) and entry["imageRef"]):
            out.append(f"{where}: ID")
        if entry["role"] not in ROLES or not (entry["faces"] is None or entry["faces"] in FACES) \
                or type(entry["lookOnly"]) is not bool or not (entry["peopleCheck"] is None
                                                                 or entry["peopleCheck"] in PEOPLE) \
                or not (entry["baseImageRef"] is None or isinstance(entry["baseImageRef"], str)):
            out.append(f"{where}: FIELDS")
        pose = entry["pose"]
        if not (isinstance(pose, dict) and {"x", "y", "z", "yaw", "hfov"} <= set(pose) <= _POSE
                and all(_num(v) for v in pose.values()) and 10 <= pose["hfov"] <= 150):
            out.append(f"{where}: POSE")
        if not (entry["size"] is None or (_box(entry["size"], 2) and all(v > 0 for v in entry["size"]))):
            out.append(f"{where}: SIZE")
        if not isinstance(entry["crops"], dict) or not all(isinstance(k, str) and _box(v)
                                                           for k, v in entry["crops"].items()):
            out.append(f"{where}: CROPS")
    elif kind == "items":
        if entry["objectId"] not in object_ids or not (isinstance(entry["itemId"], str)
                                                       and _ITEM.fullmatch(entry["itemId"])):
            out.append(f"{where}: ITEM")
    return out


def errors(pack: Any, object_ids: set[str] | frozenset[str]) -> list[str]:
    """What is wrong with a pack's shape, or []. ``object_ids``: the room record's objects (a box, a doorway or an
    item names one of them). Never raises."""
    if not isinstance(pack, dict) or set(pack) != {"schema", "frameId", *KINDS}:
        return ["PACK_FIELDS"]
    if pack["schema"] != SCHEMA:
        return ["PACK_SCHEMA"]
    out: list[str] = []
    if not isinstance(pack["frameId"], str) or not _FRAME.fullmatch(pack["frameId"]):
        out.append("FRAME")
    if pack["room"] is not None:
        out += _entry_errors("room", pack["room"], set(object_ids))
    for kind in KINDS[1:]:
        entries = pack[kind]
        if not isinstance(entries, list):
            out.append(f"{kind}: LIST")
            continue
        keys = [e.get(_KEY_OF[kind]) if isinstance(e, dict) else None for e in entries]
        if len(set(map(str, keys))) != len(keys):
            out.append(f"{kind}: TWICE")
        for entry in entries:
            out += _entry_errors(kind, entry, set(object_ids))
    return out


def approval_errors(pack: Any, object_ids: set[str] | frozenset[str]) -> list[dict[str, Any]]:
    """Why a pack cannot be approved, or []: its shape; a layout; a story place (one that binds a background) has a
    main picture; a connected space (no background of its own: a corridor beyond a door) has a doorway and at least one
    picture; every entry a design (a suggestion is never approved in bulk); no picture whose people check failed."""
    found = errors(pack, object_ids)
    if found:
        return [{"code": "PACK_SHAPE", "errors": found}]
    out: list[dict[str, Any]] = []
    if pack["room"] is None:
        out.append({"code": "PACK_NO_LAYOUT"})
    if pack["bindings"]:
        if not any(v["role"] == "master" for v in pack["views"]):
            out.append({"code": "PACK_NO_MASTER"})
    elif not pack["openings"]:
        out.append({"code": "PACK_NO_BINDING"})  # neither a story place nor a space connected to one
    elif not pack["views"]:
        out.append({"code": "PACK_NO_PICTURE"})
    for kind in KINDS:
        for entry in ([pack["room"]] if kind == "room" else pack[kind]):
            if entry is not None and entry["origin"] != DESIGN:
                out.append({"code": "PACK_NOT_DECIDED", "kind": kind, "id": entry.get(_KEY_OF.get(kind, ""), kind)})
    for view in pack["views"]:
        if view["peopleCheck"] == "fail":
            out.append({"code": "PACK_VIEW_PEOPLE", "id": view["viewId"]})
    return out


# --- changes ---------------------------------------------------------------------------------------------------------------


def _meta(by: str, at: str) -> dict[str, str]:
    if facts.writer_kind(by) == facts.UNKNOWN_WRITER or not facts.is_time(at):
        raise PackError("WRITER", "a change names who made it and when")
    return {"origin": DESIGN if facts.writer_kind(by) == facts.OWNER else SUGGESTED, "by": by, "at": at}


def set_entry(pack: dict[str, Any], kind: str, value: Any, *, by: str, at: str) -> dict[str, Any]:
    """The pack with one entry written (replacing the one with the same key): a person's is a design, anyone else's a
    suggestion. The input is left alone."""
    if kind not in KINDS or not isinstance(value, dict):
        raise PackError("KIND", f"unknown pack entry kind {kind!r}")
    if kind == "views" and value.get("peopleCheck") is not None and facts.writer_kind(by) != facts.OWNER:
        raise PackError("PEOPLE_BY_SCRIPT", "only a person says a picture is empty of people")  # review M1
    out = copy.deepcopy(pack)
    entry = {**copy.deepcopy(value), **_meta(by, at)}
    if kind == "room":
        out["room"] = entry
        return out
    key = _KEY_OF[kind]
    out[kind] = [e for e in out[kind] if e.get(key) != entry.get(key)] + [entry]
    return out


def _kind(kind: Any) -> None:
    if kind not in KINDS:  # review L1: never an attribute of the pack that is not a list of entries
        raise PackError("KIND", f"unknown pack entry kind {kind!r}")


def accept_entry(pack: dict[str, Any], kind: str, entry_id: Any, *, by: str, at: str) -> dict[str, Any]:
    """A suggestion accepted by a person: it becomes their design, unchanged otherwise. Accepting a picture is the
    person's word that it shows the place as approved, empty of people (review M1: a picture is never accepted in bulk,
    see ``bulk_accept_ops``)."""
    _kind(kind)
    if facts.writer_kind(by) != facts.OWNER:
        raise PackError("OWNER_ONLY", "only a person accepts a suggestion")
    out = copy.deepcopy(pack)
    found = [out["room"]] if kind == "room" and out["room"] is not None else [
        e for e in out.get(kind) or [] if e.get(_KEY_OF.get(kind, "")) == entry_id]
    if not found:
        raise PackError("NO_ENTRY", f"no {kind} entry {entry_id!r}")
    found[0].update(origin=DESIGN, by=by, at=at)
    return out


def remove_entry(pack: dict[str, Any], kind: str, entry_id: Any, *, by: str) -> dict[str, Any]:
    _kind(kind)
    if facts.writer_kind(by) != facts.OWNER:
        raise PackError("OWNER_ONLY", "only a person removes a pack entry")
    out = copy.deepcopy(pack)
    if kind == "room":
        if out["room"] is None:
            raise PackError("NO_ENTRY", "this pack has no layout")
        out["room"] = None
        return out
    key = _KEY_OF.get(kind)
    if key is None or not any(e.get(key) == entry_id for e in out[kind]):
        raise PackError("NO_ENTRY", f"no {kind} entry {entry_id!r}")
    out[kind] = [e for e in out[kind] if e.get(key) != entry_id]
    return out


def bulk_accept_ops(pack: dict[str, Any]) -> list[dict[str, Any]]:
    """The room-record operations that accept every suggestion except the pictures (review M1: a picture is accepted
    one by one, after the person has looked at it)."""
    ops = [{"op": "pack_accept", "kind": "room", "id": None}] if (pack.get("room") or {}).get("origin") == SUGGESTED \
        else []
    return ops + [{"op": "pack_accept", "kind": kind, "id": e.get(_KEY_OF[kind])}
                  for kind in KINDS[1:] if kind != "views"
                  for e in pack.get(kind) or [] if e.get("origin") == SUGGESTED]


def layout_errors(pack: dict[str, Any], room_key: str) -> list[dict[str, Any]]:
    """Review M3: the layout as the camera solver will read it (``rc3_world_model.validate``): objects and zones inside
    the room, doorways on its walls; and no doorway or zone leading to the room itself. [] when it can be filmed."""
    from app.core import rc3_world_model as wm

    out: list[dict[str, Any]] = []
    for o in pack.get("openings") or []:
        if o.get("leadsTo") == room_key:
            out.append({"code": "PACK_SELF_DOORWAY", "id": o.get("openingId")})
    for z in pack.get("zones") or []:
        if z.get("leadsTo") == room_key:
            out.append({"code": "PACK_SELF_DOORWAY", "id": z.get("zoneId")})
    if pack.get("room") is None or out:
        return out
    strip = lambda e: {k: copy.deepcopy(v) for k, v in e.items() if k not in _META}  # noqa: E731
    flat = {"frameId": pack["frameId"], "room": strip(pack["room"]),
            **{kind: [strip(e) for e in pack[kind]] for kind in KINDS[1:]}}
    problems = wm.validate(world({room_key: flat}))
    return [{"code": "PACK_LAYOUT", "problems": problems}] if problems else []


# --- reading ---------------------------------------------------------------------------------------------------------------


def read(pack: Any) -> dict[str, Any] | None:
    """An approved version's pack as generation reads it: the designs only (an approved version holds nothing else),
    without the writing marks; None for no pack."""
    if not isinstance(pack, dict) or pack.get("schema") != SCHEMA:
        return None
    strip = lambda e: {k: copy.deepcopy(v) for k, v in e.items() if k not in _META}  # noqa: E731
    keep = lambda e: isinstance(e, dict) and e.get("origin") == DESIGN  # noqa: E731
    return {"frameId": pack["frameId"], "room": strip(pack["room"]) if keep(pack["room"]) else None,
            **{kind: [strip(e) for e in pack[kind] if keep(e)] for kind in KINDS[1:]}}


def world(packs: dict[str, dict[str, Any]], *, objects: dict[str, dict[str, dict[str, Any]]] | None = None,
          heights: dict[str, float] | None = None, place_key: str = "",
          names: dict[str, str] | None = None) -> dict[str, Any]:
    """The solver's ``rc4.world.v1`` record from the read packs of connected rooms (``{room key: read pack}``, one
    frame): rooms (named by ``names``, their records' names), doorways (each once, joining the two rooms), boxes with
    the record's object words (``objects``: ``{room key: {objectId: {label, look}}}``), zones, the views as pictures.
    ``heights``: the cast heights the caller has (none is invented). A doorway whose far side is no room here (a place
    with no approved record, or the outside) cannot join two rooms: it goes to ``missing`` with where it is, so the
    gate can hold a shot that looks through it (the solver never sees an unknown far side)."""
    rooms, openings, boxes, zones, pictures, missing, conflicts = [], [], [], [], [], [], []
    seen: dict[tuple[Any, ...], dict[str, Any]] = {}
    for key, pack in sorted(packs.items()):
        if pack.get("room"):
            rooms.append({"roomId": key, "label": (names or {}).get(key) or "room", "height": pack["room"]["height"],
                          "polygon": copy.deepcopy(pack["room"]["polygon"])})
        for o in pack.get("openings") or []:
            other = o["leadsTo"]
            pair = tuple(sorted((key, other)))
            name = (pair, o["openingId"])
            into = None if o["swingInto"] is None else (key if o["swingInto"] == HERE else o["swingInto"])
            if name in seen:  # review M2: both rooms list the doorway; they must agree on it
                first = seen[name]
                if (first["kind"], _pts(first["span"]), first["hinge"], first["swingInto"]) != (
                        o["kind"], _pts(o["span"]), o["hinge"], into):
                    conflicts.append({"openingId": o["openingId"], "rooms": list(pair)})
                continue
            entry = {"openingId": o["openingId"], "kind": o["kind"], "label": o["label"],
                     "rooms": [key, other], "span": copy.deepcopy(o["span"]), "height": o["height"],
                     "hinge": copy.deepcopy(o["hinge"]), "swingInto": into, "stagingIds": list(o["stagingIds"])}
            seen[name] = entry
            if other in packs and packs[other].get("room"):
                openings.append(entry)
            else:
                missing.append({**entry, "room": key, "leadsTo": other})
        words = (objects or {}).get(key) or {}
        mine = {b["objectId"] for b in pack.get("objects") or []}
        for b in pack.get("objects") or []:
            w = words.get(b["objectId"]) or {}
            # Re-review N-1: an ID is unique in the layout (each room's records name their own objects and views),
            # so no picture or crop of one room is ever read as another's.
            boxes.append({"objectId": layout_id(key, b["objectId"]), "label": w.get("label") or "object", "room": key,
                          "box": list(b["box"]), "z": list(b["z"]), "look": w.get("look") or ""})
        for z in pack.get("zones") or []:
            if z["point"] is not None:
                zones.append({"zoneId": z["zoneId"], "label": z["label"] or "", "room": key, "at": list(z["point"]),
                              **({"lying": list(z["lying"])} if z["lying"] else {}), "match": []})
        for v in pack.get("views") or []:
            pictures.append({"pictureId": layout_id(key, v["viewId"]), "room": key, "imageRef": v["imageRef"],
                             "pose": copy.deepcopy(v["pose"]), "size": copy.deepcopy(v["size"]),
                             "crops": {layout_id(key, k) if k in mine else k: copy.deepcopy(c)
                                       for k, c in (v["crops"] or {}).items()},
                             "lookOnly": v["lookOnly"], "role": v["role"]})
    return {"schema": "rc4.world.v1", "placeKey": place_key, "status": "approved", "units": "m", "rooms": rooms,
            "openings": openings, "objects": boxes, "zones": zones,
            "cast": [{"entityId": e, "height": h} for e, h in sorted((heights or {}).items())], "props": [],
            "pictures": pictures, "missing": missing, "conflicts": conflicts}


def layout_id(room_key: str, entry_id: str) -> str:
    """Re-review N-1: a view's or an object's ID in a layout record: its room's key and its own ID (``room.id``)."""
    return f"{room_key}.{entry_id}"


def _pts(span: Any) -> list[tuple[float, float]]:
    return sorted((round(float(p[0]), 3), round(float(p[1]), 3)) for p in span or [])


def zone_room(packs: dict[str, dict[str, Any]], zone_id: str) -> str | None:
    """The room key a staging zone is in (a point of a room), or the room a zone leads to; None when no approved pack
    places it."""
    for key, pack in sorted(packs.items()):
        for z in pack.get("zones") or []:
            if z["zoneId"] == zone_id:
                return key if z["point"] is not None else z["leadsTo"]
    return None


def joined_rooms(record: dict[str, Any], room_id: str) -> list[str]:
    """The world rooms a doorway of ``room_id`` leads to (each needs a room record before an import)."""
    return sorted({r for o in record.get("openings") or [] if room_id in (o.get("rooms") or [])
                   for r in o.get("rooms") or [] if r != room_id})


def from_world(record: dict[str, Any], room_id: str, room_keys: dict[str, str], frame_id: str, *, by: str,
               at: str, object_ids: dict[str, str] | None = None,
               urls: dict[str, str] | None = None) -> dict[str, Any]:
    """A pack of suggestions for one room of a world-model record (``rc4.world.v1``): its layout, the doorways that
    touch it, its zones, its pictures, and a box for each object the room record lists (``object_ids``: world object
    ID -> record object ID; a door's own ID too). ``room_keys``: world room ID -> room record key; every room a doorway
    of this one joins must be named (review L5: never guessed as the outside). ``urls``: a picture's stored key -> its
    address (a picture with neither is refused). Every entry is ``suggested`` (``by`` must not be a person); the owner
    accepts each before the version can be approved."""
    object_ids = object_ids or {}
    if facts.writer_kind(by) == facts.OWNER:
        raise PackError("IMPORT_BY_PERSON", "an import only suggests; a person accepts")
    unmapped = [r for r in joined_rooms(record, room_id) if r not in room_keys]
    if unmapped:
        raise PackError("UNMAPPED", f"say which room record each connected space is: {', '.join(unmapped)}")
    pack = new_pack(frame_id)
    room = next((r for r in record.get("rooms") or [] if r.get("roomId") == room_id), None)
    if room:
        pack = set_entry(pack, "room", {"polygon": room["polygon"], "height": room["height"]}, by=by, at=at)
    for o in record.get("openings") or []:
        if room_id not in (o.get("rooms") or []):
            continue
        other = next((r for r in o["rooms"] if r != room_id), None)
        into = o.get("swingInto")
        pack = set_entry(pack, "openings", {
            "openingId": o["openingId"], "objectId": object_ids.get(o["openingId"]),
            "kind": "arch" if o.get("kind") == "arch" else "door", "label": str(o.get("label") or o.get("kind") or "door"),
            "span": o["span"],
            "height": o.get("height", 2.0),
            "hinge": o.get("hinge"), "swingInto": None if into is None else (HERE if into == room_id
                                                                              else room_keys.get(into)),
            "leadsTo": room_keys[other] if other else OUTSIDE, "stagingIds": list(o.get("stagingIds") or [])}, by=by, at=at)
    for b in record.get("objects") or []:
        if b.get("room") == room_id and b.get("objectId") in object_ids:
            pack = set_entry(pack, "objects", {"objectId": object_ids[b["objectId"]], "box": b["box"], "z": b["z"]},
                             by=by, at=at)
    for z in record.get("zones") or []:
        if z.get("room") == room_id:
            pack = set_entry(pack, "zones", {"zoneId": z["zoneId"], "label": z.get("label"), "point": z["at"],
                                             "lying": z.get("lying"), "leadsTo": None}, by=by, at=at)
        elif z.get("room") in room_keys:
            pass  # placed in its own room's pack
    for p in record.get("pictures") or []:
        if p.get("room") == room_id:
            ref = p.get("imageRef") or (urls or {}).get(str(p.get("imageKey")))
            if not ref:
                raise PackError("PICTURE_URL", f"the picture {p['pictureId']} has no address")
            pack = set_entry(pack, "views", {
                "viewId": p["pictureId"], "imageRef": ref, "baseImageRef": None,
                "role": "master" if p["pictureId"] == "master" else "view", "faces": None,
                "pose": {k: v for k, v in p["pose"].items() if k in _POSE}, "size": p.get("size"),
                "crops": {object_ids.get(k, k): v for k, v in (p.get("crops") or {}).items()},
                "lookOnly": bool(p.get("lookOnly")), "peopleCheck": None},
                by=by, at=at)
    if p_asset := record.get("placeKey"):
        if room_id == (record.get("rooms") or [{}])[0].get("roomId"):
            pack = set_entry(pack, "bindings", {"assetId": p_asset}, by=by, at=at)
    return pack
