"""One set of names for a place: staging uses the place plan's spots and doorways (owner decision 2026-12-19). Pure.

Staging named its zones and doors anew in every scene, so the place's one record could not tell where anyone stood. With a
plan (``rc3_place_plan``) the scene's payload carries the plan's own IDs; after the reply, ``unresolved`` asks the solver's
own rules (``rc3_world_model``) whether each zone and opening means a spot of the plan. What does not goes into the
scene's one repair call. The engine's repair verifier never lets a repair rename a zone (it cannot tell a rename from an
invented place), so of that repair only the names are taken (``adopt``): put in place of the old ones all through the
first reply, whose events, people and cameras stay exactly as they were.
"""

from __future__ import annotations

import copy
import re
from collections import Counter
from typing import Any

from app.core import rc3_place_plan
from app.core import rc3_world_model as wm
from app.core.rc3_handoff_carry import BEHIND_DOOR
from app.core.rc3_reference_budget import BEHIND_DOOR_MARK

FIELD = "place_plan"
CODE = "PLACE_PLAN_UNKNOWN"
MAX_SENT = 12


def by_place(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Each script place's record."""
    return {place: record for record in records for place in rc3_place_plan.script_places(record.get("plan") or {"rooms": []})}


def sent(records: dict[str, dict[str, Any]] | None, scene: dict[str, Any], room_context: Any = None
         ) -> dict[str, Any] | None:
    """The plan's record for a scene, or None: no plan, or the Background Bible already fixes the scene's zones."""
    if isinstance(room_context, dict) and room_context.get("zones"):
        return None
    return (records or {}).get(str(scene.get("location_ref")))


def for_direction(records: dict[str, dict[str, Any]], script: Any) -> list[dict[str, Any]]:
    """What the shot list is told: each planned place the script uses, with the places joined to it, once a group."""
    used = [s.get("location_ref") for s in (script or {}).get("scenes") or [] if isinstance(s, dict)]
    out, told = [], set()
    for place in used:
        record = records.get(str(place))
        if record is None or id(record) in told:
            continue
        told.add(id(record))
        out.append(rc3_place_plan.for_staging(record, str(place), short=True))
    return out


def _scene(graph: Any) -> dict[str, Any]:
    inner = graph.get("scene") if isinstance(graph, dict) else None
    return inner if isinstance(inner, dict) else {}


def _geography(graph: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    geography = _scene(graph).get("geography") or {}
    return ([z for z in geography.get("zones") or [] if isinstance(z, dict)],
            [o for o in geography.get("openings") or [] if isinstance(o, dict)])


def _unknown(record: dict[str, Any], graph: Any) -> tuple[list[str], list[str]]:
    """The zone IDs and the opening IDs of a reply that mean nothing in the plan."""
    zones, openings = _geography(graph)
    labels = {z.get("zone_id"): z.get("description") for z in zones}
    lost = [str(i) for i, label in labels.items() if wm.resolve_zone(record, i, label) is None]
    doors = {str(o.get("opening_id")): {"between": o.get("between"),
                                        "labels": [labels.get(z) for z in o.get("between") or []]} for o in openings}
    named = {i for i in doors if wm._opening_for(record, i)} | set(wm.doors_by_zones(record, {"doorZones": doors}))
    return lost, [i for i in doors if i not in named]


def unresolved(record: dict[str, Any], graph: Any) -> list[dict[str, Any]]:
    """The violations a repair is sent for names the plan does not know, in staging's own violation shape."""
    zones, openings = _unknown(record, graph)
    spots = ", ".join(f"{z['zoneId']} ({z['label']})" for z in record["zones"])
    doors = ", ".join(f"{o['openingId']} ({o['label']})" for o in record["openings"])
    out = [{"level": "error", "code": CODE, "shot_id": None,
            "message": f"zone {z} is no spot of place_plan; use the zone_id of the nearest one everywhere it is named: {spots}"}
           for z in zones]
    out += [{"level": "error", "code": CODE, "shot_id": None,
             "message": f"opening {o} is no opening of place_plan; use the opening_id of the right one: {doors}"}
            for o in openings if doors]
    return out[:MAX_SENT]


def _slots(graph: Any) -> dict[tuple[Any, ...], Any]:
    """Every place of a reply that holds a zone or opening ID, by what it belongs to (never by the ID itself)."""
    scene, out = _scene(graph), {}
    zones, openings = _geography(graph)
    for n, zone in enumerate(zones):
        out["zone", n, len(zones)] = zone.get("zone_id")
    for n, opening in enumerate(openings):
        out["opening", n, len(openings)] = opening.get("opening_id")
    entry = scene.get("entry") or {}
    for who in entry.get("characters") or []:
        out["character", who.get("entity_id")] = who.get("zone")
    for prop in entry.get("props") or []:
        out["prop", prop.get("prop_id")] = prop.get("zone")
    for shot in scene.get("shots") or []:
        events = shot.get("events") or []
        for n, event in enumerate(events):
            for key in ("to", "target"):
                out["event", shot.get("shot_id"), n, len(events), event.get("verb"), event.get("actor"), key] = event.get(key)
        out["toward", shot.get("shot_id")] = (shot.get("camera") or {}).get("toward")
    return out


def _renamed(value: Any, names: dict[str, str]) -> Any:
    if isinstance(value, dict):
        return {k: _renamed(v, names) for k, v in value.items()}
    if isinstance(value, list):
        return [_renamed(v, names) for v in value]
    return names.get(value, value) if isinstance(value, str) else value


def adopt(record: dict[str, Any], graph: Any, repaired: Any) -> tuple[Any, dict[str, str]]:
    """``(the first reply with the repair's names, {old: new})``: only names the plan knows, only for IDs it did not
    know, each where the repair is of one mind, and never two old spots made one (an event from one to the other would
    lose its meaning). ``{}`` when the repair gave no usable name: the reply is then the one given."""
    zones, openings = _unknown(record, graph)
    now, then = _slots(graph), _slots(repaired)
    taken = {i for i in (*(z.get("zone_id") for z in _geography(graph)[0]),
                         *(o.get("opening_id") for o in _geography(graph)[1]))}
    known_zones = {z["zoneId"] for z in record["zones"]}
    known_doors = {o["openingId"] for o in record["openings"]}
    names: dict[str, str] = {}
    for old, known in [*((z, known_zones) for z in zones), *((o, known_doors) for o in openings)]:
        votes = Counter(then[slot] for slot, value in now.items() if value == old and slot in then and then[slot] in known)
        if len(votes) != 1:
            continue
        (new,) = votes
        if new not in taken:
            names[old] = new
            taken.add(new)
    return (_renamed(copy.deepcopy(graph), names), names) if names else (graph, {})


# --- a shot across a door the layout cannot place: the next place's picture and words ---------------------------------------

NEXT = "neighbour"  # the mark of that reference (``world``)
NEXT_PICTURE = "the place on the other side of the open door ({name}): only how it looks, never this frame's layout"
HERE_PICTURE = "{name}, where the camera stands: how it looks, never this frame's layout"
_WORD = re.compile(r"[^\W_]+")
_COMMON = frozenset(("the", "of", "a", "an", "s", "in", "at", "to", "and", "door", "side", "outside", "inside", "area", "place"))


def _words(text: Any) -> set[str]:
    return {w for w in _WORD.findall(str(text or "").lower()) if w not in _COMMON}


def beside(place: str, backgrounds: list[dict[str, Any]], record: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The places one door away: ``[{key, name, imageRef?, description}]``, from the place's plan, else from what each
    place says it opens onto (``connectedTo``, either way round)."""
    docs = {str(b["matchedLocationId"]): b for b in backgrounds if b.get("matchedLocationId")}

    def entry(key: str, name: Any = None, image: Any = None, words: Any = None) -> dict[str, Any]:
        doc = docs.get(key) or {}
        return {"key": key, "name": str(name or doc.get("name") or key), "imageRef": image,
                "description": str(doc.get("description") or words or "").strip()}

    if record is not None:
        rooms = {r["roomId"]: r for r in record["rooms"]}
        keys = dict.fromkeys(k for o in record["openings"] if place in o["rooms"] for k in o["rooms"] if k != place)
        return [entry(k, rooms[k].get("label"),
                      next((p["imageRef"] for p in record.get("pictures") or [] if p.get("room") == k and p.get("imageRef")), None),
                      "; ".join(x for x in (rooms[k].get("finishes"), rooms[k].get("light")) if x)) for k in keys]

    def linked(key: str) -> list[str]:
        links = (docs.get(key) or {}).get("connectedTo")
        return [x for x in links if isinstance(x, str)] if isinstance(links, list) else []

    keys = dict.fromkeys([*linked(place), *(k for k in sorted(docs) if place in linked(k))])
    return [entry(k) for k in keys if k != place]


def across(carry: dict[str, Any] | None, near: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The one place a shot shows across its door: the only one there is, or the only one whose name the shot's own
    words say. None when the shot shows no far side, or when it could be more than one (never guessed)."""
    far = (carry or {}).get("farSide") or []
    if not (far or stands_outside(carry)) or not near:
        return None
    if len(near) == 1:
        return near[0]
    said = _words(" ".join(f"{f.get('zone')} {f.get('door')}" for f in far) + f" {((carry or {}).get('set') or {}).get('door') or ''}")
    hits = [n for n in near if _words(n["name"]) & said]
    return hits[0] if len(hits) == 1 else None


def stands_outside(carry: dict[str, Any] | None) -> bool:
    outside = (carry or {}).get("set") or {}
    return bool(outside.get("camera"))


def with_next(references: list[dict[str, Any]], found: dict[str, Any], outside: bool) -> list[dict[str, Any]]:
    """The request's references with the next place's picture: last, for the look only; or, for a camera that stands there,
    as the shot's own background, with the room behind the door after it (optional)."""
    ref = {"assetId": f"BG:{found['key']}", "role": "background", "imageRef": found["imageRef"], "world": NEXT,
           "name": (HERE_PICTURE if outside else NEXT_PICTURE).format(name=found["name"])}
    rest = [r for r in references if r.get("assetId") != ref["assetId"]]
    if not outside:
        return [*rest, ref]
    behind = [r if r.get(BEHIND_DOOR_MARK) else {**r, BEHIND_DOOR_MARK: True, "name": BEHIND_DOOR}
              for r in rest if r.get("role") == "background"]
    return [ref, *(r for r in rest if r.get("role") != "background"), *behind]


def next_words(found: dict[str, Any], outside: bool) -> str:
    """What the request says of it."""
    head = "AROUND THE CAMERA" if outside else "BEYOND THE DOOR"
    return f"{head}: {found['name']}" + (f": {found['description'].rstrip('.')}." if found["description"] else ".")
