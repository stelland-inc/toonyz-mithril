"""RC4 E0b (design §4.12, §12.2 M3): draft Background Bible records for one recurring place. Pure: no I/O.

Input: the E0a inventory rows of one place (``scripts/rc3_e0_inventory.py``), all of one scope (a series, or a
project without one). Output: a **draft** environment, room, layout version 1, views, and one **draft
binding** per existing sheet. Nothing here approves, merges or picks a master:

- every distinct picture of the place is its own **evidence group** (A, B, …). Sheets that share an image
  file (project or series copies) share a group, and one view lists all of them;
- objects and zones come from each group's own place record, tagged with that group. None becomes the
  room's default before the owner selects a group (``room.masterSelection.state = "pending"``);
- bindings are ``candidate``, ``draft``, unverified, and carry only stored identity as their basis (U5).

The existing sheets, place records and scenes are referenced by ID and never changed.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from typing import Any

from app.core import rc3_bible_bindings as bindings
from app.core import rc3_environments as env
from app.core.rc3_background_inventory import image_key

PHASE = "E0b"
ENV_SCHEMA = "rc4.environment.v1"
ROOM_SCHEMA = "rc4.room.v1"
VIEW_SCHEMA = "rc4.view.v1"
SHEET_MASTER_ANGLES = ("medium", "master")
VOLATILE = frozenset({"createdAt", "createdBy", "updatedAt", "updatedBy"})
NOTE = "selected by the environment owner (design §4.10, §4.12); every interpretation is kept until then"


def scope_of(row: dict[str, Any]) -> tuple[str, str]:
    return ("series", row["seriesId"]) if row.get("seriesId") else ("project", row["projectId"])


def root_path(scope: tuple[str, str]) -> str:
    kind, scope_id = scope
    return f"series/{scope_id}" if kind == "series" else f"projects/{scope_id}"


def _hash(text: str, n: int) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:n]


def place_doc_id(prefix: str, place_key: str, place_ids: list[str]) -> str:
    """Readable and unique: the slug of the first place ID plus a digest of the place key."""
    slug = re.sub(r"[^a-z0-9]+", "_", (place_ids[0] if place_ids else "").lower()).strip("_")[:40]
    return f"{prefix}_{slug}_{_hash(place_key, 6)}" if slug else f"{prefix}_{_hash(place_key, 12)}"


def _member_key(row: dict[str, Any]) -> str:
    return f"{row['projectId']}/{row['backgroundId']}"


# --- evidence groups -------------------------------------------------------------------------


def evidence_groups(members: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """``(groups, group_of)``. Sheets that share any image file are one interpretation; each other distinct
    picture is another. Groups are lettered by use (scenes, then shots), then by sheet ID. A sheet with no
    picture has no group."""
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    owner_of_image: dict[str, str] = {}
    drawn = [m for m in members if m.get("images")]
    for m in drawn:
        parent[_member_key(m)] = _member_key(m)
    for m in drawn:
        for image in m["images"]:
            k = image_key(image.get("imageRef"))
            if k in owner_of_image:
                a, b = find(owner_of_image[k]), find(_member_key(m))
                if a != b:
                    parent[max(a, b)] = min(a, b)
            else:
                owner_of_image[k] = _member_key(m)
    clusters: dict[str, list[dict[str, Any]]] = {}
    for m in drawn:
        clusters.setdefault(find(_member_key(m)), []).append(m)
    ordered = sorted(clusters.values(), key=lambda ms: (-sum(m.get("scenes") or 0 for m in ms),
                                                        -sum(m.get("shots") or 0 for m in ms),
                                                        min(_member_key(m) for m in ms)))
    groups, group_of = {}, {}
    for i, ms in enumerate(ordered):
        letter = chr(ord("A") + i) if i < 26 else f"G{i + 1}"
        groups[letter] = {
            "backgrounds": sorted(_member_key(m) for m in ms),
            "imageKeys": sorted({image_key(i.get("imageRef")) for m in ms for i in m["images"]}),
            "scenes": sum(m.get("scenes") or 0 for m in ms), "shots": sum(m.get("shots") or 0 for m in ms),
            "hasRecord": any(m.get("record") for m in ms),
        }
        for m in ms:
            group_of[_member_key(m)] = letter
    return groups, group_of


# --- views -----------------------------------------------------------------------------------


def _view_kind(image: dict[str, Any]) -> str:
    if image.get("rc3View"):
        return "plate"
    return "sheet_master" if image.get("angle") in SHEET_MASTER_ANGLES else "angle"


def _faces(image: dict[str, Any], kind: str) -> str | None:
    if kind == "plate":
        return env.WALL_TO_COMPASS.get(str(image.get("faces") or ""))
    return "N" if kind == "sheet_master" else None  # §12.3: a sheet's master looks at the far wall


def views(members: list[dict[str, Any]], group_of: dict[str, str], env_id: str, room_id: str) -> list[dict[str, Any]]:
    """One view per distinct image file, listing every sheet that shows it; a conventional pose where the
    facing is known (``unchecked``), else ``unregistered``."""
    out: dict[str, dict[str, Any]] = {}
    for m in members:
        for image in m.get("images") or []:
            key = image_key(image.get("imageRef"))
            source = {"projectId": m["projectId"], "backgroundId": m["backgroundId"], "angle": image.get("angle")}
            if key in out:
                out[key]["sources"].append(source)
                continue
            kind = _view_kind(image)
            faces = _faces(image, kind)
            stands, yaw = env.FACING_POSE.get(faces, (None, None)) if faces else (None, None)
            out[key] = {
                "viewId": f"view_{_hash(room_id + '|' + key, 12)}", "schema": VIEW_SCHEMA, "envId": env_id,
                "roomId": room_id, "kind": kind, "imageRef": image.get("imageRef"), "imageKey": key,
                "evidenceGroup": group_of.get(_member_key(m)), "faces": faces,
                "cameraPose": {"standsAt": stands, "yaw": yaw, "hfov": env.DEFAULT_HFOV, "confidence": "convention"}
                if faces else None,
                "checkStatus": "unchecked" if faces else "unregistered", "sources": [source],
                "approval": {"state": "draft"},
            }
    return sorted(out.values(), key=lambda v: (v["evidenceGroup"] or "~", v["kind"] != "sheet_master", v["viewId"]))


# --- identity basis (U5) -----------------------------------------------------------------------


def basis_for(member: dict[str, Any], place_key: str) -> list[dict[str, Any]]:
    """The stored identity that puts this sheet in this place. Names and pictures are never basis."""
    out = []
    if not place_key.startswith(("unlinked:", "A:")):
        out.append({"kind": "same_place_key", "detail": place_key})
    if member.get("placeIds"):
        out.append({"kind": "same_place_id", "detail": sorted(member["placeIds"])})
    source = member.get("seriesSource") or {}
    if source.get("projectId") and source.get("docId"):
        out.append({"kind": "series_copy", "detail": f"{source['projectId']}/{source['docId']}"})
    return out


# --- the draft -------------------------------------------------------------------------------


def _name(members: list[dict[str, Any]], place_key: str) -> str:
    names = Counter(m["name"] for m in members if m.get("name") and not re.fullmatch(r"L_[A-Z0-9_]+", m["name"]))
    return names.most_common(1)[0][0] if names else place_key


def draft_place(ranked: dict[str, Any], members: list[dict[str, Any]], by: str, at: str) -> dict[str, Any]:
    """Draft records for one place: ``{scope, root, placeKey, environment, room, version, views, bindings:
    [{binding, entry}], evidenceGroups}``, or ``{placeKey, skipped}``."""
    place_key = ranked["placeKey"]
    scopes = {scope_of(m) for m in members}
    if len(scopes) != 1:
        return {"placeKey": place_key, "skipped": f"members span several scopes: {sorted(scopes)}"}
    if not any(m.get("images") for m in members):
        return {"placeKey": place_key, "skipped": "no drawn background"}
    if place_key.startswith(("unlinked:", "A:")):
        return {"placeKey": place_key, "skipped": "no stored place identity (U5)"}
    scope = scopes.pop()
    place_ids = sorted({i for m in members for i in m.get("placeIds") or []})
    env_id, room_id = place_doc_id("env", place_key, place_ids), place_doc_id("room", place_key, place_ids)
    groups, group_of = evidence_groups(members)
    name = _name(members, place_key)
    kind = env.room_type(name, *(m.get("description") or "" for m in members))
    setting = "exterior" if kind in env._EXTERIOR else "interior" if kind != "unknown" else "unknown"
    all_views = views(members, group_of, env_id, room_id)

    objects, zones, light, record_sources = [], [], {}, {}
    for letter in groups:
        source_member = next((m for m in sorted(members, key=_member_key)
                              if group_of.get(_member_key(m)) == letter and m.get("record")), None)
        if not source_member:
            continue
        record = source_member["record"]
        source = f"rc3Places:{_member_key(source_member)}"
        record_sources[letter] = source
        objects += [{**o, "evidenceGroup": letter, "source": source} for o in env.objects_from_record(record)]
        zones += [{**z, "evidenceGroup": letter, "source": source} for z in env.zones_from_record(record)]
        if record.get("light"):
            light[letter] = record["light"]
    coverage = {letter: {c: ("drafted" if any(v["faces"] == c and v["evidenceGroup"] == letter for v in all_views)
                             else "uncovered") for c in env.COMPASS} for letter in groups}
    migration = {"state": "reconstructed", "phase": PHASE, "rank": ranked.get("rank"), "score": ranked.get("score"),
                 "source": sorted(f"bgSheet:{_member_key(m)}" for m in members) + sorted(record_sources.values())}
    draft_state = {"state": "draft", "by": None, "at": None}
    stamps = {"createdBy": by, "createdAt": at, "updatedBy": by, "updatedAt": at}

    environment = {
        "envId": env_id, "schema": ENV_SCHEMA, "name": name, "kind": env._ENV_KIND.get(kind, "other"),
        "setting": setting, "parentEnvId": None, "placeKey": place_key, "placeIds": place_ids,
        "rooms": [room_id], "version": 1, "approval": draft_state, "recurring": bool(ranked.get("recurring")),
        "scope": {"kind": scope[0], "id": scope[1]}, "migration": migration, "worldTransform": None,
        "representation3d": None, **stamps,
    }
    room = {
        "roomId": room_id, "envId": env_id, "schema": ROOM_SCHEMA, "name": name, "roomType": kind,
        "setting": setting, "transform": None, "floor": None, "currentVersion": 1, "pendingVersion": None,
        "evidenceVersion": 1, "decisionVersion": 0, "placeIds": place_ids,
        "approval": draft_state, "recurring": environment["recurring"],
        "masterSelection": {"state": "pending", "group": None, "viewId": None, "candidates": sorted(groups),
                            "note": NOTE},
        "evidenceGroups": groups, "migration": migration, **stamps,
    }
    version = {
        "version": 1, "basedOn": None, "kind": "initial",
        "reason": "E0b draft from the existing sheets and place records; master not selected",
        "layoutBasis": "pending master selection", "shape": {"type": "unknown"},
        "walls": [{"wallId": c, "finish": None,
                   "seenFrom": [v["viewId"] for v in all_views if v["faces"] == c]} for c in env.COMPASS],
        "objects": objects, "zones": zones, "walkable": None, "look": {"light": light or None},
        "coverage": coverage, "confidence": "inferred", "approval": draft_state, **stamps,
    }
    made = []
    for m in sorted(members, key=_member_key):
        binding, entry = bindings.new_binding(
            project_id=m["projectId"], background_id=m["backgroundId"], env_id=env_id, room_id=room_id,
            evidence_group=group_of.get(_member_key(m)), basis=basis_for(m, place_key), by=by, at=at,
            reason=f"E0b draft: stored identity {place_key}")
        made.append({"binding": binding, "entry": entry})
    return {"scope": {"kind": scope[0], "id": scope[1]}, "root": root_path(scope), "placeKey": place_key,
            "environment": environment, "room": room, "version": version, "views": all_views, "bindings": made,
            "evidenceGroups": groups}


def select(ranking: list[dict[str, Any]], rows: list[dict[str, Any]], top: int,
           places: list[str] | None = None) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
    """The places E0b drafts: recurring RC3 places with a stored identity, in rank order (``top`` of them),
    or exactly the ``places`` named. Pipeline A places wait (E0a report §7.1)."""
    by_key: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_key.setdefault(row["placeKey"], []).append(row)
    chosen = []
    for r in ranking:
        stored = not r["placeKey"].startswith(("unlinked:", "A:"))
        if places is not None:
            if r["placeKey"] in places:
                chosen.append((r, by_key[r["placeKey"]]))
        elif stored and r.get("pipeline") == ["rc3"] and r.get("recurring"):
            chosen.append((r, by_key[r["placeKey"]]))
    return chosen if places is not None else chosen[:top]


def group_evidence(room: dict[str, Any], version: dict[str, Any], views_: list[dict[str, Any]]) -> dict[str, Any]:
    """Per evidence group, what the stored data shows: sheets, use, the place record, objects, plates."""
    out = {}
    for letter, group in sorted((room.get("evidenceGroups") or {}).items()):
        mine = [v for v in views_ if v.get("evidenceGroup") == letter]
        plates = [v for v in mine if v.get("kind") == "plate"]
        objects = [o for o in version.get("objects") or [] if o.get("evidenceGroup") == letter]
        out[letter] = {
            "sheets": group.get("backgrounds") or [], "scenes": group.get("scenes", 0), "shots": group.get("shots", 0),
            "placeRecord": bool(group.get("hasRecord")), "objects": len(objects),
            "objectWalls": sorted({o["against"] for o in objects if o.get("against")}),
            "plates": len(plates), "platesWithFacing": sum(1 for v in plates if v.get("faces")),
            "pictures": len([v for v in mine if v.get("kind") == "sheet_master"]),
        }
    return out


_STANDING_CATEGORIES = {"furniture", "structural"}


_DOOR_NAME = re.compile(r"(?<!in)(?<!out)door(?![- ]?(?:mat|bell|stop|knob|plate))|\b(?:gate|entrance|entryway)s?\b|문(?![가-힣])|현관")


def is_door(category: Any, name: Any) -> bool:
    """Whether a layout object is a physical door: a ``structural`` object named as one ("door", "문", "현관").

    The one door test, shared by the zone proposal and the scene-state engine's derived spaces (RC4 D1 rule 3);
    windows and other structural objects are not doors."""
    return category == "structural" and _DOOR_NAME.search(str(name or "").lower()) is not None


def zone_proposal(version: dict[str, Any]) -> dict[str, Any]:
    """Persistent room zones proposed from a layout version's own objects (design §7.2), for the owner to review.

    Nothing is invented: one zone per piece of furniture or opening a person can stand at, anchored on that
    object and its wall; no polygon (the room has no dimensions); a door is a boundary zone. Wall-mounted fixtures,
    decor and props get no zone. What the objects cannot answer is returned as ``questions``.
    """
    zones, skipped, questions = [], [], []
    for o in version.get("objects") or []:
        name, category = str(o.get("name") or ""), o.get("category")
        if category not in _STANDING_CATEGORIES:
            skipped.append({"objectId": o.get("objectId"), "name": name, "reason": f"{category}: not a place to stand"})
            continue
        door = is_door(category, name)
        opening = category == "structural"
        zones.append({
            "zoneId": f"z_{re.sub(r'[^a-z0-9]+', '_', name.lower()).strip('_') or o.get('objectId')}",
            "label": (f"at the {name}" if opening or name in ("desk", "table") else f"by the {name}"),
            "anchors": [o.get("objectId")], "wall": o.get("against"), "polygon": None,
            **({"boundary": True, "connection": None} if door else {}),
            "confidence": "inferred", "source": f"layout version {version.get('version')}: {o.get('objectId')}",
        })
    seen: dict[str, int] = {}
    for z in zones:  # two objects of one name ("desk", "desk") get distinct zone ids
        seen[z["zoneId"]] = seen.get(z["zoneId"], 0) + 1
        if seen[z["zoneId"]] > 1:
            z["zoneId"] = f"{z['zoneId']}_{seen[z['zoneId']]}"
    if (version.get("shape") or {}).get("type") in (None, "unknown"):
        questions.append({"id": "dimensions", "question": "The room's size and shape are unknown, so no zone has an area. "
                          "Give dimensions (or leave zones as wall anchors only)."})
    walls_with_objects = {o.get("against") for o in version.get("objects") or [] if o.get("against")}
    for wall in ("N", "E", "S", "W"):
        if wall not in walls_with_objects:
            questions.append({"id": f"wall_{wall}", "question": f"Nothing is recorded on the {wall} wall. What is there "
                              "(and should it have a zone), or leave it unknown?"})
    for z in zones:
        if z.get("boundary"):
            questions.append({"id": f"{z['zoneId']}_leads_to", "question": f"{z['zoneId']} is a doorway. Where does it lead "
                              "(another room of this environment, a corridor, outside), and which way does the door open?"})
    questions.append({"id": "whole_room", "question": "Staging often places someone just 'in the room'. Add a general "
                      "zone for the open floor, or make staging always pick one of these zones?"})
    return {"zones": zones, "skipped": skipped, "questions": questions}


def owner_decided(stored_room: dict[str, Any] | None) -> bool:
    """True once the owner has selected a master or approved: migration then leaves the room alone."""
    if not stored_room:
        return False
    return ((stored_room.get("masterSelection") or {}).get("state") or "pending") != "pending" or (
        (stored_room.get("approval") or {}).get("state") or "draft") != "draft"


def carry_decisions(stored: dict[str, Any] | None, drafted: dict[str, Any]) -> dict[str, Any]:
    """A migration re-run never overwrites the room's decision fields (the selection, the recommendation, the
    approval, the version pointers, the decision counter). It refreshes the descriptive note and adds new
    candidates only."""
    if not stored:
        return drafted
    out = dict(drafted)
    for key in ("approval", "currentVersion", "pendingVersion", "evidenceVersion", "decisionVersion"):
        if key in stored:
            out[key] = stored[key]
    if stored.get("masterSelection"):
        kept = dict(stored["masterSelection"])
        kept["candidates"] = sorted(set(kept.get("candidates") or []) | set(drafted["masterSelection"].get("candidates") or []))
        kept["note"] = drafted["masterSelection"].get("note")
        out["masterSelection"] = kept
    return out


def comparable(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    """A doc without who/when stamps, for "did anything change" checks."""
    return None if doc is None else {k: v for k, v in doc.items() if k not in VOLATILE}
