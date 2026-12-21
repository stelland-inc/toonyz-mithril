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
KINDS = ("room", "openings", "objects", "zones", "bindings", "views", "items", "designs")
# World builder (W2): a design is what an object looks like and how big it is; a placement (``objects``) is where one
# instance of it stands. The categories that define a room's identity need a design with a size and a reference.
DESIGN_CATEGORIES = ("furniture", "fixture", "structural", "prop", "decor")
KEY_CATEGORIES = ("furniture", "fixture", "structural")
ANCHORS = ("floor", "wall", "ceiling")
REFERENCE_KINDS = ("picture", "crop")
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
    "designs": frozenset({"designId", "name", "category", "size", "material", "colour", "look", "front", "back",
                          "reference"}),
    "zones": frozenset({"zoneId", "label", "point", "lying", "leadsTo"}),
    "bindings": frozenset({"assetId"}),
    "views": frozenset({"viewId", "imageRef", "baseImageRef", "role", "faces", "pose", "size", "crops", "lookOnly",
                        "peopleCheck"}),
    "items": frozenset({"objectId", "itemId"}),
}
_KEY_OF = {"openings": "openingId", "objects": "objectId", "zones": "zoneId", "bindings": "assetId",
           "views": "viewId", "items": "objectId", "designs": "designId"}
# World builder: fields an entry may carry beyond its required ones (an entry written before them stays valid).
_OPTIONAL: dict[str, frozenset[str]] = {
    "room": frozenset({"floor", "ceiling"}),
    "objects": frozenset({"designId", "rotation", "anchor", "wall"}),
    "views": frozenset({"basis"}),
}
SIZE_TOLERANCE = 0.02  # metres: a placement's box and its design's size agree within this
# ``back``: how far (m) behind this camera the picture was drawn from, through the wall taken away (``rc3_posed_view``)
_POSE = frozenset({"x", "y", "z", "yaw", "hfov", "pitch", "back"})


class PackError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


def new_pack(frame_id: str) -> dict[str, Any]:
    return {"schema": SCHEMA, "frameId": frame_id, "room": None, "openings": [], "objects": [], "zones": [],
            "bindings": [], "views": [], "items": [], "designs": []}


# --- shape ---------------------------------------------------------------------------------------------------------------


def _num(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _point(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 2 and all(_num(v) for v in value)


def _box(value: Any, n: int = 4) -> bool:
    return isinstance(value, list) and len(value) == n and all(_num(v) for v in value) and (
        n != 4 or (value[0] < value[2] and value[1] < value[3]))


def _words(value: Any, limit: int = 80) -> bool:
    """A plain-English name the solver uses in its words to the image model (never an ID): 1 to ``limit`` characters."""
    return isinstance(value, str) and 0 < len(value.strip()) <= limit


def _simple(poly: list[list[float]]) -> bool:
    """World builder: an outline whose edges never cross (an L-shaped room is fine, a figure eight is not)."""
    n = len(poly)
    edges = [(poly[i], poly[(i + 1) % n]) for i in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue  # neighbours share a corner
            if _cross(edges[i], edges[j]):
                return False
    return True


def _cross(a: tuple[Any, Any], b: tuple[Any, Any]) -> bool:
    def turn(p: Any, q: Any, r: Any) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    d1, d2 = turn(b[0], b[1], a[0]), turn(b[0], b[1], a[1])
    d3, d4 = turn(a[0], a[1], b[0]), turn(a[0], a[1], b[1])
    return d1 * d2 < 0 and d3 * d4 < 0


def _target(value: Any) -> bool:
    return value == OUTSIDE or (isinstance(value, str) and bool(_ROOM_KEY.fullmatch(value)))


def _entry_errors(kind: str, entry: Any, object_ids: set[str]) -> list[str]:
    where = f"{kind}.{entry.get(_KEY_OF.get(kind, 'x'), '?') if isinstance(entry, dict) else '?'}"
    if not isinstance(entry, dict) or not (_FIELDS[kind] | _META <= set(entry)
                                           <= _FIELDS[kind] | _META | _OPTIONAL.get(kind, frozenset())):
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
        elif not _simple(poly):
            out.append(f"{where}: GEOMETRY")  # world builder: an outline that crosses itself is no room
        if not all(entry.get(k) is None or _words(entry[k], 200) for k in ("floor", "ceiling")):
            out.append(f"{where}: WORDS")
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
        if not _box(entry["box"]) or not _box(entry["z"], 2) or entry["z"][0] > entry["z"][1] or entry["z"][0] < 0:
            out.append(f"{where}: GEOMETRY")
        rotation = entry.get("rotation")
        if rotation is not None and not (_num(rotation) and 0 <= rotation < 360):
            out.append(f"{where}: ROTATION")
        anchor = entry.get("anchor")
        if anchor is not None and (anchor not in ANCHORS or (anchor == "wall") != (entry.get("wall") is not None)
                                   or (anchor == "floor" and _box(entry["z"], 2) and entry["z"][0] != 0)):
            out.append(f"{where}: ANCHOR")  # a wall-mounted object names its wall; a floor one stands on the floor
        wall = entry.get("wall")
        if wall is not None and not (isinstance(wall, int) and not isinstance(wall, bool) and wall >= 0):
            out.append(f"{where}: WALL")
        if entry.get("designId") is not None and not _ID.fullmatch(str(entry["designId"])):
            out.append(f"{where}: DESIGN")
    elif kind == "designs":
        if not _ID.fullmatch(str(entry["designId"])) or not _words(entry["name"], 80) \
                or entry["category"] not in DESIGN_CATEGORIES:
            out.append(f"{where}: ID")
        size = entry["size"]
        if size is not None and not (isinstance(size, dict) and set(size) == {"w", "d", "h"}
                                     and all(_num(v) and 0 < v <= 30 for v in size.values())):
            out.append(f"{where}: SIZE")
        if not all(entry[k] is None or _words(entry[k], 200)
                   for k in ("material", "colour", "look", "front", "back")):
            out.append(f"{where}: WORDS")
        ref = entry["reference"]
        if ref is not None and not (isinstance(ref, dict) and ref.get("kind") in REFERENCE_KINDS and (
                (ref["kind"] == "picture" and set(ref) == {"kind", "imageRef"} and isinstance(ref["imageRef"], str)
                 and ref["imageRef"])
                or (ref["kind"] == "crop" and set(ref) in ({"kind", "viewId"}, {"kind", "viewId", "objectId"})
                    and _ID.fullmatch(str(ref["viewId"]))
                    and _ID.fullmatch(str(ref.get("objectId", "x")))))):  # review M3: the object the crop cuts
            out.append(f"{where}: REFERENCE")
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
                and all(_num(v) for v in pose.values()) and 10 <= pose["hfov"] <= 150
                and 0 <= pose.get("back", 0) <= 10):
            out.append(f"{where}: POSE")
        if not (entry["size"] is None or (_box(entry["size"], 2) and all(v > 0 for v in entry["size"]))):
            out.append(f"{where}: SIZE")
        if not isinstance(entry["crops"], dict) or not all(isinstance(k, str) and _box(v)
                                                           for k, v in entry["crops"].items()):
            out.append(f"{where}: CROPS")
        basis = entry.get("basis")
        if basis is not None and not (isinstance(basis, dict) and set(basis) == {"layout", "designs"}
                                      and isinstance(basis["layout"], str)
                                      and isinstance(basis["designs"], dict)):
            out.append(f"{where}: BASIS")
    elif kind == "items":
        if entry["objectId"] not in object_ids or not (isinstance(entry["itemId"], str)
                                                       and _ITEM.fullmatch(entry["itemId"])):
            out.append(f"{where}: ITEM")
    return out


def errors(pack: Any, object_ids: set[str] | frozenset[str]) -> list[str]:
    """What is wrong with a pack's shape, or []. ``object_ids``: the room record's objects (a box, a doorway or an
    item names one of them). Never raises."""
    # World builder: a pack written before designs existed has no ``designs`` (read as none)
    if not isinstance(pack, dict) or set(pack) | {"designs"} != {"schema", "frameId", *KINDS}:
        return ["PACK_FIELDS"]
    if pack["schema"] != SCHEMA:
        return ["PACK_SCHEMA"]
    out: list[str] = []
    if not isinstance(pack["frameId"], str) or not _FRAME.fullmatch(pack["frameId"]):
        out.append("FRAME")
    if pack["room"] is not None:
        out += _entry_errors("room", pack["room"], set(object_ids))
    for kind in KINDS[1:]:
        entries = pack.get(kind, [])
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
        for entry in ([pack["room"]] if kind == "room" else pack.get(kind) or []):
            if entry is not None and entry["origin"] != DESIGN:
                out.append({"code": "PACK_NOT_DECIDED", "kind": kind, "id": entry.get(_KEY_OF.get(kind, ""), kind)})
    for view in pack["views"]:
        if view["peopleCheck"] == "fail":
            out.append({"code": "PACK_VIEW_PEOPLE", "id": view["viewId"]})
    out += placement_errors(pack)
    return out + picture_errors(pack)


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
    if kind == "views":
        # Review M2: a picture's basis (the layout it shows) is the server's: never written by a change; the same
        # picture (same ID, same address) keeps the one it has, a new or replaced picture has none until approval.
        entry.pop("basis", None)
        old = next((v for v in out.get("views") or [] if v.get("viewId") == entry.get("viewId")), None)
        if old is not None and old.get("imageRef") == entry.get("imageRef") and old.get("basis") is not None:
            entry["basis"] = copy.deepcopy(old["basis"])
    if kind == "room":
        out["room"] = entry
        return out
    key = _KEY_OF[kind]
    out[kind] = [e for e in out.get(kind) or [] if e.get(key) != entry.get(key)] + [entry]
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
    if key is None or not any(e.get(key) == entry_id for e in out.get(kind) or []):
        raise PackError("NO_ENTRY", f"no {kind} entry {entry_id!r}")
    out[kind] = [e for e in out[kind] if e.get(key) != entry_id]
    return out


def placement_errors(pack: dict[str, Any]) -> list[dict[str, Any]]:
    """World builder: a placement names a design of this pack, and its box and height are that design's size (turned
    by its rotation): one size for every instance, never a second one in a placement."""
    designs = {d["designId"]: d for d in pack.get("designs") or []}
    out: list[dict[str, Any]] = []
    for o in pack.get("objects") or []:
        design_id = o.get("designId")
        if design_id is None:
            continue
        design = designs.get(design_id)
        if design is None:
            out.append({"code": "PACK_NO_DESIGN", "id": o["objectId"]})
            continue
        size = design.get("size")
        if size is None:
            continue  # a missing size is the gate's to hold (FACT_OBJECT_DESIGN_MISSING), not a contradiction
        w, d = footprint_size(o)
        h = o["z"][1] - o["z"][0]
        if abs(w - size["w"]) > SIZE_TOLERANCE or abs(d - size["d"]) > SIZE_TOLERANCE or abs(h - size["h"]) > SIZE_TOLERANCE:
            out.append({"code": "PACK_SIZE_CONFLICT", "id": o["objectId"], "design": design_id})
    return out + wall_errors(pack)


WALL_REACH = 0.15  # metres: a mounted object's footprint comes this close to the wall it names


def wall_errors(pack: dict[str, Any]) -> list[dict[str, Any]]:
    """Review M5: a wall-mounted placement names a wall of the outline (its index) that its turned footprint touches
    (within ``WALL_REACH``): never a wall that is not there, nor one across the room."""
    poly = (pack.get("room") or {}).get("polygon") or []
    out: list[dict[str, Any]] = []
    for o in pack.get("objects") or []:
        wall = o.get("wall")
        if wall is None or not poly:
            continue
        if not (isinstance(wall, int) and 0 <= wall < len(poly)):
            out.append({"code": "PACK_WALL", "id": o["objectId"], "wall": wall})
            continue
        a, b = poly[wall], poly[(wall + 1) % len(poly)]
        if min(_segment_distance(c, a, b) for c in footprint(o)) > WALL_REACH:
            out.append({"code": "PACK_WALL", "id": o["objectId"], "wall": wall})
    return out


def _segment_distance(p: Any, a: Any, b: Any) -> float:
    (px, py), (ax, ay), (bx, by) = (float(v) for v in p), (float(v) for v in a), (float(v) for v in b)
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ((dx * dx + dy * dy) or 1)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def footprint_size(o: dict[str, Any]) -> tuple[float, float]:
    """(width, depth) of a placement: its box is always the design's footprint unturned (width along x, depth along y,
    its front toward +y), centred where the object stands; ``rotation`` turns it."""
    x0, y0, x1, y1 = o["box"]
    return x1 - x0, y1 - y0


def footprint(o: dict[str, Any]) -> list[tuple[float, float]]:
    """The four floor corners of a placement: its unturned box turned clockwise by ``rotation`` (the compass direction
    its front faces: 0 north (+y), 90 east (+x)) about the box's centre."""
    x0, y0, x1, y1 = (float(v) for v in o["box"])
    rotation = float(o.get("rotation") or 0) % 360
    w, d = footprint_size(o)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    a = math.radians(rotation)
    out = []
    for lx, ly in ((-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)):
        out.append((round(cx + lx * math.cos(a) + ly * math.sin(a), 4), round(cy - lx * math.sin(a) + ly * math.cos(a), 4)))
    return out


def layout_digest(read_pack: dict[str, Any] | None) -> str | None:
    """The digest of a read pack's layout: everything but its pictures (the room, doorways, placements, spots, links,
    bindings and designs). The same number for the same layout, whoever reads it."""
    if not isinstance(read_pack, dict):
        return None
    import hashlib
    import json

    # Re-review N3: each list in a fixed order (a rewritten entry moves to the end of its list; the layout is the same)
    canon = lambda e: json.dumps(e, sort_keys=True, default=str)  # noqa: E731
    body = {k: sorted(v, key=canon) if isinstance(v, list) else v for k, v in read_pack.items() if k != "views"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:16]


def design_digest(design: dict[str, Any]) -> str:
    import hashlib
    import json

    body = {k: v for k, v in design.items() if k not in _META}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _basis(read_pack: dict[str, Any] | None) -> dict[str, Any]:
    return {"layout": layout_digest(read_pack),
            "designs": {d["designId"]: design_digest(d) for d in (read_pack or {}).get("designs") or []}}


def whole(pack: dict[str, Any]) -> dict[str, Any]:
    """A pending pack read whole (its suggestions too), without the writing marks: for an approved pack, the same as
    ``read`` (every entry of an approved version is a design), so its digest is the one approval stamps."""
    strip = lambda e: {k: copy.deepcopy(v) for k, v in e.items() if k not in _META}  # noqa: E731
    return {"frameId": pack["frameId"], "room": strip(pack["room"]) if isinstance(pack.get("room"), dict) else None,
            **{kind: [strip(e) for e in pack.get(kind) or [] if isinstance(e, dict)] for kind in KINDS[1:]}}


def stamp_views(pack: dict[str, Any], previous: dict[str, Any] | None = None) -> dict[str, Any]:
    """World builder (W7): on approval, every picture without a basis is stamped. A picture new in this version (or
    confirmed, see ``confirm_view``) shows the layout approved now; a picture the previous approved version (``previous``,
    its pack) already held unstamped (review M2: one approved before pictures were stamped) shows that version's layout,
    so it is stale when the layout changed since. A picture stamped already stays as it was (stale until confirmed)."""
    out = copy.deepcopy(pack)
    now = _basis(read(out))
    before = _basis(read(previous)) if isinstance(previous, dict) and previous.get("schema") == SCHEMA else None
    held = {(v.get("viewId"), v.get("imageRef")) for v in (previous or {}).get("views") or []
            if isinstance(v, dict) and v.get("basis") is None} if before else set()
    for view in out["views"]:
        if view.get("basis") is None:
            view["basis"] = copy.deepcopy(before if (view["viewId"], view["imageRef"]) in held else now)
    return out


def stale_views(read_pack: dict[str, Any]) -> list[str]:
    """The pictures of an approved pack stamped against a layout other than its own (W7): never used as references."""
    digest = layout_digest(read_pack)
    return [v["viewId"] for v in read_pack.get("views") or []
            if isinstance(v.get("basis"), dict) and v["basis"].get("layout") != digest]


def picture_errors(pack: dict[str, Any]) -> list[dict[str, Any]]:
    """Re-review N2: a pack whose only main picture (a story place) or only pictures (a connected space) are stale
    cannot be approved: it would be an approved place the gate can never film. Read whole (a pending version's
    suggestions too), the reading ``confirm_view`` stamps with."""
    current = current_views(whole(pack))
    if pack.get("bindings"):
        if any(v["role"] == "master" for v in pack.get("views") or []) and not any(v["role"] == "master" for v in current):
            return [{"code": "PACK_MASTER_STALE"}]
    elif pack.get("openings") and pack.get("views") and not current:
        return [{"code": "PACK_PICTURES_STALE"}]
    return []


def current_views(read_pack: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Review M1: the pictures of an approved pack that show its layout as approved (every one but the stale ones):
    the only ones that count as a place's pictures (main picture, references, crops)."""
    if not isinstance(read_pack, dict):
        return []
    stale = set(stale_views(read_pack))
    return [v for v in read_pack.get("views") or [] if v.get("viewId") not in stale]


def confirm_view(pack: dict[str, Any], view_id: Any, *, by: str) -> dict[str, Any]:
    """A person says a picture still shows the layout as it is now: its basis is cleared, so the next approval stamps it
    again."""
    if facts.writer_kind(by) != facts.OWNER:
        raise PackError("OWNER_ONLY", "only a person confirms a picture")
    out = copy.deepcopy(pack)
    view = next((v for v in out["views"] if v["viewId"] == view_id), None)
    if view is None:
        raise PackError("NO_ENTRY", f"no views entry {view_id!r}")
    # Review M2: stamped with the layout as it is at this moment (the pending version read whole): a later change of
    # the layout before approval makes it stale again.
    view["basis"] = _basis(whole(out))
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
            **{kind: [strip(e) for e in pack.get(kind) or []] for kind in KINDS[1:]}}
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
            **{kind: [strip(e) for e in pack.get(kind) or [] if keep(e)] for kind in KINDS[1:]}}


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
                     "hinge": copy.deepcopy(o["hinge"]), "swingInto": into, "stagingIds": list(o["stagingIds"]),
                     "sized": True}  # world builder (W8): its size, hinge and swing are approved facts to state
            seen[name] = entry
            if other in packs and packs[other].get("room"):
                openings.append(entry)
            else:
                missing.append({**entry, "room": key, "leadsTo": other})
        words = (objects or {}).get(key) or {}
        mine = {b["objectId"] for b in pack.get("objects") or []}
        # A doorway's own leaf may also be in the object list (its design and crop live there): one door, not two.
        # Only a doorway of this layout draws its leaf: one whose far side has no approved record is in ``missing``, and
        # its leaf stays the object it is (else the closed front door is drawn, named and counted nowhere).
        leaves = {o["objectId"]: o["openingId"] for o in pack.get("openings") or []
                  if o.get("objectId") and (packs.get(o["leadsTo"]) or {}).get("room")}
        designs = {d["designId"]: d for d in pack.get("designs") or []}
        for b in pack.get("objects") or []:
            w = words.get(b["objectId"]) or {}
            design = designs.get(b.get("designId")) if b.get("designId") else None
            # Re-review N-1: an ID is unique in the layout (each room's records name their own objects and views),
            # so no picture or crop of one room is ever read as another's.
            entry = {"objectId": layout_id(key, b["objectId"]),
                     "label": w.get("label") or (design or {}).get("name") or "object", "room": key,
                     "box": list(b["box"]), "z": list(b["z"]), "look": w.get("look") or (design or {}).get("look") or ""}
            if b.get("rotation") is not None or design is not None:
                # World builder (W2): the turned footprint, the design's size and the words for its front and back
                entry["corners"] = [list(c) for c in footprint(b)]
                if b.get("rotation") is not None:
                    entry["rotation"] = float(b["rotation"])
            if b["objectId"] in leaves:
                entry["doorOf"] = leaves[b["objectId"]]
            entry["category"] = (design or {}).get("category")
            entry["referenced"] = _referenced(design, pack, b["objectId"])
            if design is not None:
                entry["designId"] = design["designId"]
                if design.get("size"):
                    entry["size"] = dict(design["size"])
                for word in ("front", "back"):
                    if design.get(word):
                        entry[word] = design[word]
            boxes.append(entry)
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


def _referenced(design: dict[str, Any] | None, pack: dict[str, Any], object_id: str) -> bool:
    """A design's reference that resolves: one of this project's pictures, or a crop of this object in a picture of
    this pack (the picture must still be there and cut this object)."""
    ref = (design or {}).get("reference")
    if not isinstance(ref, dict):
        return False
    if ref.get("kind") == "picture":
        return bool(ref.get("imageRef"))
    # Review M3: the crop names the object it cuts (any placement of the design: one crop serves every instance); an
    # older crop reference without it means this placement's own object.
    cut = ref.get("objectId") or object_id
    return any(v["viewId"] == ref.get("viewId") and cut in (v.get("crops") or {}) for v in pack.get("views") or [])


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


def _nearest_wall(record: dict[str, Any], room_id: str, b: dict[str, Any]) -> int:
    """The polygon edge (its index) nearest a measured box's centre: the wall a mounted object hangs on."""
    room = next(r for r in record.get("rooms") or [] if r.get("roomId") == room_id)
    poly = room["polygon"]
    cx, cy = (b["box"][0] + b["box"][2]) / 2, (b["box"][1] + b["box"][3]) / 2

    def dist(i: int) -> float:
        (ax, ay), (bx, by) = poly[i], poly[(i + 1) % len(poly)]
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((cx - ax) * dx + (cy - ay) * dy) / ((dx * dx + dy * dy) or 1)))
        return math.hypot(cx - (ax + t * dx), cy - (ay + t * dy))

    return min(range(len(poly)), key=dist)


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
            mounted = float((b.get("z") or [0])[0]) > 0.05
            # Review M6: a box measured up to 5 cm off the floor stands on it (its height kept)
            z = list(b["z"]) if mounted else [0, round(float(b["z"][1]) - float(b["z"][0]), 3)]
            pack = set_entry(pack, "objects", {"objectId": object_ids[b["objectId"]], "box": b["box"], "z": z,
                                               "designId": object_ids[b["objectId"]],
                                               **({"anchor": "wall", "wall": _nearest_wall(record, room_id, b)}
                                                  if mounted else {"anchor": "floor"})},
                             by=by, at=at)
    # World builder: each measured object also proposes its design: its size as measured (an estimate, a suggestion
    # until a person accepts it), its look words, and its crop in a picture of this room as the design reference.
    pictured = {k: p["pictureId"] for p in record.get("pictures") or [] if p.get("room") == room_id
                for k in (p.get("crops") or {})}
    for b in record.get("objects") or []:
        if b.get("room") != room_id or b.get("objectId") not in object_ids:
            continue
        mounted = float((b.get("z") or [0])[0]) > 0.05
        pack = set_entry(pack, "designs", {
            "designId": object_ids[b["objectId"]], "name": str(b.get("label") or b["objectId"])[:80],
            "category": "fixture" if mounted else "furniture",
            "size": {"w": round(b["box"][2] - b["box"][0], 3), "d": round(b["box"][3] - b["box"][1], 3),
                     "h": round(b["z"][1] - b["z"][0], 3)},
            "material": None, "colour": None, "look": (str(b["look"])[:200] or None) if b.get("look") else None,
            "front": None, "back": None,
            "reference": {"kind": "crop", "viewId": pictured[b["objectId"]], "objectId": object_ids[b["objectId"]]}
            if b["objectId"] in pictured else None},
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
