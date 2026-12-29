"""The place plan (owner decision 2026-12-19): what each place of the script holds and what its doors open onto, worked
out from the script and turned into the one spatial record every shot reads (``rc4.world.v1``). Pure: no I/O.

The script is the source of truth. One paid text call (``app/services/rc3_place_plan.py``) answers in simple values: a
room's size, the wall a thing stands on and how far along it, the side a door is hinged on. Everything exact is worked
out here, so the same plan always gives the same place, seen from any side:

- **stated**: the story says it, with its quote. Code checks the quote against the story's own paragraphs; a quote that
  is not there makes it a guess, whatever the model called it.
- **guess**: the story does not say it; the model worked out what fits.
- **user**: the person corrected or added it. No later run changes it, and what they removed stays removed.

The plan (the simple values) is what is kept and edited; the record is made from it again after every change
(``to_world``). Rooms are boxes along the axes: x east, y north, metres. The first room's corner is at 0,0 and each next
room is joined to it door to door. A space no script place names but a door opens onto (the corridor) is a room too, its
key starting with ``X_``: that is what keeps the corridor the same every time a door opens.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any

from app.core import english_quotes, rc3_room_check
from app.core import rc3_step3_facts as facts
from app.core import rc3_world_model as wm

STAGE = "rc3_place_plan"
TASK = "story_reasoning"
FILE_NAME = "place_plan.json"

STATED, GUESS, USER = "stated", "guess", "user"
BASES = (STATED, GUESS)
EXTRA = "X_"  # a space the script names no place for
PLACE = "BG:"  # the record's key of a script place: its background asset
WALLS = ("N", "E", "S", "W")
MIDDLE = "middle"
OPPOSITE = {"N": "S", "S": "N", "E": "W", "W": "E"}
YAW = {"N": 0.0, "E": 90.0, "S": 180.0, "W": 270.0}  # looking at that wall
OPENING_KINDS = ("door", "archway", "window")
OUTDOOR = "outdoor"
CATEGORIES = ("furniture", "structural", "window", "fixture", "light", "small")

MOST_STORY = 60_000  # characters of story sent; past it, only the paragraphs of the places asked about
MOST_PLACES = 12  # script places of one call
MOST_THINGS, MOST_SPOTS = 14, 8  # of one room
MOST_TEXT = 200
SIZE_LIMITS = {"w": (0.8, 30.0), "d": (0.8, 30.0), "h": (2.0, 12.0)}
DEFAULT_SIZE = {"w": 4.0, "d": 4.0, "h": 2.4}
OUTDOOR_HEIGHT = 4.0
DOOR = {"w": 0.9, "h": 2.05}
SHRINK = (1.0, 0.85, 0.7, 0.55, 0.4)  # a guessed room that does not fit beside the others is made smaller
EDGE = 0.05  # metres kept between an opening and the end of its wall
_APART = 100.0


# --- small helpers -------------------------------------------------------------------------------------------------


def _num(value: Any, default: float, low: float, high: float) -> float:
    ok = isinstance(value, int | float) and not isinstance(value, bool) and value == value
    return round(min(max(float(value if ok else default), low), high), 3)


def _words(value: Any, most: int = MOST_TEXT) -> str:
    return " ".join(str(value or "").split())[:most].strip()


def _label(value: Any, fallback: str) -> dict[str, str]:
    value = value if isinstance(value, dict) else {"en": value}
    ko, en = _words(value.get("ko"), 80), _words(value.get("en"), 80)
    return {"ko": ko or en or fallback, "en": en or ko or fallback}


def slug(value: Any, fallback: str = "thing") -> str:
    """An ID made of plain letters, as staging and the record use it."""
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).strip("_")[:40] or fallback


def is_extra(key: Any) -> bool:
    return str(key or "").startswith(EXTRA)


def _same(a: Any, b: Any) -> bool:
    return facts.plain(a).lower() == facts.plain(b).lower()


def room_by(plan: dict[str, Any], key: Any) -> dict[str, Any] | None:
    return next((r for r in plan.get("rooms") or [] if r["key"] == key), None)


# --- what is sent --------------------------------------------------------------------------------------------------


def places_of(glossary: Any, story_pack: Any, script: Any = None) -> list[dict[str, Any]]:
    """Every place the script names: ``[{id, name, notes, refs}]``, in the script's order. ``refs``: the paragraphs the
    story reading cites for it."""
    names: dict[str, str] = {}
    notes: dict[str, list[str]] = {}
    refs: dict[str, list[str]] = {}
    order: list[str] = []

    def add(place: Any, name: Any = None, note: Any = None, cited: Any = None) -> None:
        if not isinstance(place, str) or not place.strip():
            return
        if place not in order:
            order.append(place)
        if _words(name) and place not in names:
            names[place] = _words(name)
        if _words(note, 600) and _words(note, 600) not in notes.setdefault(place, []):
            notes[place].append(_words(note, 600))
        for ref in cited if isinstance(cited, list) else []:
            if isinstance(ref, str) and ref not in refs.setdefault(place, []):
                refs[place].append(ref)

    used = [s.get("location_ref") for s in _scenes(script)]
    for place in used:
        add(place)
    pack = story_pack if isinstance(story_pack, dict) else {}
    for location in pack.get("locations") or []:
        if isinstance(location, dict) and (not used or location.get("location_id") in used):
            add(location.get("location_id"), location.get("name"), location.get("facts"), location.get("source_refs"))
    for entity in glossary if isinstance(glossary, list) else []:
        if not isinstance(entity, dict):
            continue
        for variant in entity.get("variants") or []:
            if isinstance(variant, dict) and variant.get("id") in order:
                add(variant["id"], entity.get("name"), variant.get("description"))
    return [{"id": p, "name": names.get(p) or p, "notes": notes.get(p, []), "refs": refs.get(p, [])} for p in order]


def _scenes(script: Any) -> list[dict[str, Any]]:
    found = (script or {}).get("scenes") if isinstance(script, dict) else None
    return [s for s in found or [] if isinstance(s, dict)]


def scenes_at(script: Any, places: set[str]) -> list[dict[str, Any]]:
    """What happens at the places asked about, beat by beat: what a place must hold is mostly said here."""
    out = []
    for scene in _scenes(script):
        if scene.get("location_ref") not in places:
            continue
        beats = [_words(b.get("text"), 400) for b in scene.get("beats") or [] if isinstance(b, dict)]
        out.append({"scene": scene.get("scene_id"), "place": scene["location_ref"],
                    "time": _words(scene.get("time_context")),
                    "what_happens": [b for b in (_words(scene.get("purpose"), 400), *beats) if b]})
    return out


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:20]


def input_digests(places: list[dict[str, Any]], script: Any, links: dict[str, list[str]]) -> dict[str, str]:
    """What each place's plan was worked out from, in short: a place whose digest is the same is not paid for again."""
    return {p["id"]: digest([p, scenes_at(script, {p["id"]}), sorted(links.get(p["id"]) or [])]) for p in places}


def story_of(paragraphs: list[dict[str, str]], places: list[dict[str, Any]],
             most: int = MOST_STORY) -> list[dict[str, str]]:
    """The story's paragraphs, whole when they fit; else those a place cites or that name one, with their neighbours."""
    if sum(len(p["text"]) for p in paragraphs) <= most:
        return [{"id": p["id"], "text": p["text"]} for p in paragraphs]
    cited = {ref for place in places for ref in place["refs"]}
    names = {facts.plain(place["name"]) for place in places if len(facts.plain(place["name"])) > 1}
    near: set[int] = set()
    for n, paragraph in enumerate(paragraphs):
        if paragraph["id"] in cited or any(name in facts.plain(paragraph["text"]) for name in names):
            near |= {n - 1, n, n + 1}
    out, size = [], 0
    for n, paragraph in enumerate(paragraphs):
        if n in near and size + len(paragraph["text"]) <= most:
            out.append({"id": paragraph["id"], "text": paragraph["text"]})
            size += len(paragraph["text"])
    return out


def payload(places: list[dict[str, Any]], paragraphs: list[dict[str, str]], *, script: Any = None,
            links: dict[str, list[str]] | None = None, heights: dict[str, float] | None = None, style: str = "",
            kept: dict[str, Any] | None = None) -> dict[str, Any]:
    """The call's input. ``links``: the places the person said each place opens onto. ``kept``: what the person decided
    in an earlier plan of these places, for the model to agree with."""
    links = links or {}
    ids = {p["id"] for p in places}
    return {
        "places": [{"key": p["id"], "name": p["name"], "notes": p["notes"],
                    "opens_onto": [x for x in links.get(p["id"]) or []]} for p in places],
        "scenes": scenes_at(script, ids),
        "people_heights_m": sorted({round(h, 2) for h in (heights or {}).values()}),
        "style": _words(style, 400),
        "decided": kept or {},
        "story": story_of(paragraphs, places),
    }


def decided(plan: dict[str, Any] | None) -> dict[str, Any]:
    """What the person changed, added or removed in a plan, in the words the call is told."""
    if not plan:
        return {}
    out = {"things": [{"place": r["key"], "id": t["id"], "label": t["label"]["en"], "wall": t["wall"], "look": t["look"]}
                      for r in plan["rooms"] for t in r["things"] if t["basis"] == USER],
           "openings": [{"id": o["id"], "label": o["label"]["en"], "between": o["between"]}
                        for o in plan["openings"] if o["basis"] == USER],
           "removed": [r["label"] for r in plan.get("removed") or []]}
    return {k: v for k, v in out.items() if v}


# --- what comes back -----------------------------------------------------------------------------------------------


def reply_errors(reply: Any) -> list[str]:
    """What is wrong with the shape of a reply ([]: nothing). What it says is read by ``read_reply``, entry by entry."""
    if not isinstance(reply, dict) or not isinstance(reply.get("rooms"), list) or not reply["rooms"]:
        return ["the reply has no rooms"]
    out = [f"rooms[{n}] has no key" for n, room in enumerate(reply["rooms"])
           if not isinstance(room, dict) or not str(room.get("key") or "").strip()]
    if not isinstance(reply.get("openings"), list):
        out.append("the reply has no openings")
    return out[:20]


def _basis(entry: dict[str, Any], paragraphs: list[dict[str, str]], episode: str) -> dict[str, str]:
    """``basis``, ``quote`` and ``paragraph`` of an entry: stated only with a quote that is in the story."""
    if entry.get("basis") == STATED:
        said = english_quotes.as_printed(entry.get("quote"), entry.get("paragraph"), paragraphs)
        evidence, _ = facts.check_quote(said, entry.get("paragraph"), episode, paragraphs)
        if evidence and len(evidence["quote"]) <= 400:
            return {"basis": STATED, "quote": evidence["quote"], "paragraph": evidence["paragraph"]}
    return {"basis": GUESS, "quote": "", "paragraph": ""}


def thing_of(entry: dict[str, Any], basis: dict[str, str], taken: set[str]) -> dict[str, Any]:
    """One thing of a room, every value inside its limits and its ID its own."""
    label = _label(entry.get("label"), _words(entry.get("id"), 80) or "thing")
    category = entry.get("category") if entry.get("category") in CATEGORIES else "furniture"
    flat = category in ("window", "fixture")
    return {
        "id": _own_id(slug(entry.get("id") or label["en"]), taken), "label": label,
        "wall": entry.get("wall") if entry.get("wall") in WALLS else MIDDLE,
        "along": _num(entry.get("along"), 0.5, 0.0, 1.0),
        "w": _num(entry.get("w"), 0.8, 0.05, 12.0), "d": _num(entry.get("d"), 0.1 if flat else 0.5, 0.03, 12.0),
        "h": _num(entry.get("h"), 0.8, 0.02, 12.0),
        "from_floor": _num(entry.get("from_floor"), 0.0, 0.0, 10.0), "look": _words(entry.get("look")),
        "category": category, "landmark": entry.get("landmark") is not False, **basis}


def _own_id(wanted: str, taken: set[str]) -> str:
    out, n = wanted, 2
    while out in taken:
        out, n = f"{wanted}_{n}", n + 1
    taken.add(out)
    return out


def read_reply(reply: dict[str, Any], places: list[dict[str, Any]], paragraphs: list[dict[str, str]],
               episode: str) -> dict[str, Any]:
    """The plan a reply gives: ``{rooms, openings, removed}`` with clean values. Only the places asked about and ``X_``
    spaces; a place the reply left out gets an empty room, so no place is ever without one."""
    asked = {p["id"]: p for p in places}
    rooms: list[dict[str, Any]] = []
    things: set[str] = set()
    renamed: dict[tuple[str, str], str] = {}
    for entry in reply.get("rooms") or []:
        key = _words(entry.get("key"), 80)
        if not (key in asked or is_extra(key)) or any(r["key"] == key for r in rooms):
            continue
        outdoor = entry.get("kind") == OUTDOOR
        size = entry.get("size") if isinstance(entry.get("size"), dict) else {}
        room = {"key": key, "kind": OUTDOOR if outdoor else "indoor",
                "label": _label(entry.get("label"), (asked.get(key) or {}).get("name") or slug(key[2:]).replace("_", " ")),
                "size": {k: _num(size.get(k), OUTDOOR_HEIGHT if outdoor and k == "h" else DEFAULT_SIZE[k], *SIZE_LIMITS[k])
                         for k in SIZE_LIMITS},
                "light": _words(entry.get("light")), "finishes": _words(entry.get("finishes"), 300),
                **_basis(entry, paragraphs, episode), "things": [], "spots": []}
        for thing in (entry.get("things") or [])[:MOST_THINGS]:
            if isinstance(thing, dict):
                made = thing_of(thing, _basis(thing, paragraphs, episode), things)
                renamed[(key, slug(thing.get("id")))] = made["id"]
                room["things"].append(made)
        rooms.append(room)
    for key, place in asked.items():
        if not any(r["key"] == key for r in rooms):
            rooms.append(_empty_room(key, place["name"]))
    openings: list[dict[str, Any]] = []
    known = {r["key"] for r in rooms}
    for entry in reply.get("openings") or []:
        made = opening_of(entry, _basis(entry, paragraphs, episode), things, known) if isinstance(entry, dict) else None
        if made:
            renamed[("", slug(entry.get("id")))] = made["id"]
            openings.append(made)
    spots: set[str] = set()
    for entry in reply.get("rooms") or []:
        room = next((r for r in rooms if r["key"] == _words(entry.get("key"), 80)), None)
        for spot in (entry.get("spots") or [])[:MOST_SPOTS] if room and not room["spots"] else []:
            if not isinstance(spot, dict):
                continue
            near = slug(spot.get("near"), MIDDLE)
            near = renamed.get((room["key"], near)) or renamed.get(("", near)) or (
                str(spot.get("near")) if spot.get("near") in WALLS else MIDDLE)
            label = _words(spot.get("label"), 80) or slug(spot.get("id"), "spot").replace("_", " ")
            room["spots"].append({"id": _own_id(slug(spot.get("id") or label, "spot"), spots), "label": label,
                                  "near": near, "words": [w for w in (_words(x, 40).lower() for x in
                                                                     (spot.get("words") or [])[:6]) if w]})
    return {"rooms": rooms, "openings": openings, "removed": []}


def _empty_room(key: str, name: str) -> dict[str, Any]:
    return {"key": key, "kind": "indoor", "label": {"ko": name, "en": name}, "size": dict(DEFAULT_SIZE), "light": "",
            "finishes": "", "basis": GUESS, "quote": "", "paragraph": "", "things": [], "spots": []}


def opening_of(entry: dict[str, Any], basis: dict[str, str], taken: set[str], known: set[str]) -> dict[str, Any] | None:
    """One doorway between two rooms of the plan, or None when it does not join two."""
    between = [_words(x, 80) for x in entry.get("between") or [] if isinstance(x, str)]
    if len(between) != 2 or between[0] == between[1] or not set(between) <= known:
        return None
    kind = entry.get("kind") if entry.get("kind") in OPENING_KINDS else "door"
    label = _label(entry.get("label"), _words(entry.get("id"), 80).replace("_", " ") or kind)
    return {"id": _own_id(slug(entry.get("id") or label["en"], kind), taken), "kind": kind, "label": label,
            "between": between, "wall": entry.get("wall") if entry.get("wall") in WALLS else "S",
            "along": _num(entry.get("along"), 0.5, 0.0, 1.0), "w": _num(entry.get("w"), DOOR["w"], 0.5, 8.0),
            "h": _num(entry.get("h"), DOOR["h"], 0.5, 6.0),
            "hinge": entry.get("hinge") if entry.get("hinge") in ("left", "right") else "left",
            "opens_into": entry.get("opens_into") if entry.get("opens_into") in between else between[0],
            "look": _words(entry.get("look")), **basis}


def merge(old: dict[str, Any] | None, new: dict[str, Any]) -> dict[str, Any]:
    """A new plan with everything the person decided in the old one: their values kept, what they removed left out."""
    if not old:
        return new
    out = copy.deepcopy(new)
    removed = old.get("removed") or []

    def gone(kind: str, entry: dict[str, Any], room: str | None) -> bool:
        return any(r["kind"] == kind and r.get("room") == room and
                   (r["id"] == entry["id"] or _same(r["label"], entry["label"]["en"]))
                   for r in removed)

    def keep(mine: list[dict[str, Any]], now: list[dict[str, Any]]) -> list[dict[str, Any]]:
        mine = [e for e in mine if e["basis"] == USER]
        ids = {e["id"] for e in mine}
        return [*copy.deepcopy(mine),
                *(e for e in now if e["id"] not in ids and not any(_same(e["label"]["en"], m["label"]["en"]) for m in mine))]

    for room in out["rooms"]:
        before = room_by(old, room["key"])
        if before:
            room["things"] = keep(before["things"], room["things"])
            if before["basis"] == USER:
                room.update({k: copy.deepcopy(before[k]) for k in ("label", "size", "light", "finishes", "basis")})
        room["things"] = [t for t in room["things"] if not gone("thing", t, room["key"])]
    known = {r["key"] for r in out["rooms"]}
    mine = [o for o in old["openings"] if set(o["between"]) <= known]
    out["openings"] = [o for o in keep(mine, out["openings"]) if not gone("opening", o, None)]
    out["removed"] = copy.deepcopy(removed)
    return out


# --- one change by the person --------------------------------------------------------------------------------------

THING_FIELDS = ("label", "wall", "along", "w", "d", "h", "from_floor", "look")
OPENING_FIELDS = ("label", "wall", "along", "w", "h", "hinge", "opens_into", "look")


class ChangeRefused(ValueError):  # noqa: N818 - a refusal, as the other RC3 services name theirs
    """A change the plan cannot take; ``code`` is the page's."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _door_wall(plan: dict[str, Any], key: Any) -> str:
    """The wall of a room its main door is on, in the plan's own words (as ``main_door`` picks it in the record)."""
    mine = [o for o in plan["openings"] if key in o["between"] and o["kind"] != "window"]
    door = min(mine, key=lambda o: (o["kind"] != "door", not any(is_extra(k) for k in o["between"] if k != key)),
               default=None)
    if door is None:
        return "S"
    return door["wall"] if door["between"][0] == key else OPPOSITE[door["wall"]]


def _as_stored(plan: dict[str, Any], room: str | None, values: dict[str, Any], target: str | None) -> dict[str, Any]:
    """The page's words for a place (``where``: far, left, right, door, middle; ``opens``: in, out) as the plan keeps
    them."""
    out = {k: v for k, v in values.items() if k not in ("where", "opens")}
    where = values.get("where")
    if where == MIDDLE:
        out["wall"] = MIDDLE
    elif where:
        ahead = YAW[OPPOSITE[_door_wall(plan, room)]]
        turn = {"far": 0, "right": 90, "door": 180, "left": 270}[where]
        out["wall"] = next(w for w, yaw in YAW.items() if yaw == (ahead + turn) % 360)
    opening = next((o for o in plan["openings"] if o["id"] == target), None)
    if values.get("opens") and opening and room in opening["between"]:
        other = next(k for k in opening["between"] if k != room)
        out["opens_into"] = room if values["opens"] == "in" else other
    return out


def change(plan: dict[str, Any], op: str, *, room: str | None = None, target: str | None = None,
           values: dict[str, Any] | None = None) -> dict[str, Any]:
    """The plan after one change: ``edit`` or ``remove`` a thing or a doorway, or ``add`` a thing to a room. What the
    person wrote is theirs (``user``)."""
    out = copy.deepcopy(plan)
    values = _as_stored(out, room, values or {}, target)
    mine = {"basis": USER, "quote": "", "paragraph": ""}
    taken = {t["id"] for r in out["rooms"] for t in r["things"]} | {o["id"] for o in out["openings"]}
    if op == "add":
        holder = room_by(out, room)
        if holder is None:
            raise ChangeRefused("no_place")
        if not _label(values.get("label"), "")["en"]:
            raise ChangeRefused("no_name")
        holder["things"].append(thing_of(values, mine, taken))
        return out
    for holder, kind, where in [*((r["things"], "thing", r["key"]) for r in out["rooms"]),
                                (out["openings"], "opening", None)]:
        n = next((i for i, e in enumerate(holder) if e["id"] == target), None)
        if n is None:
            continue
        now = holder[n]
        if op == "remove":
            holder.pop(n)
            out.setdefault("removed", []).append({"kind": kind, "room": where, "id": now["id"],
                                                  "label": now["label"]["en"], "between": now.get("between")})
            return out
        allowed = THING_FIELDS if kind == "thing" else OPENING_FIELDS
        entry = {**now, **{k: v for k, v in values.items() if k in allowed}}
        if "label" in values:
            if not any(_words(x) for x in (values["label"] or {}).values()):
                raise ChangeRefused("no_name")
            # a name written in one language names it in both: the old other name would say something else
            entry["label"] = dict(values["label"])
        rest = taken - {now["id"]}
        holder[n] = thing_of(entry, mine, rest) if kind == "thing" else opening_of(
            entry, mine, rest, {r["key"] for r in out["rooms"]})
        return out
    raise ChangeRefused("not_found")


# --- which places belong together ----------------------------------------------------------------------------------


def groups(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """The plan split into the groups of rooms its doorways join: each is one record. A group with no script place is
    left out (nobody goes there)."""
    left = [r["key"] for r in plan["rooms"]]
    out = []
    while left:
        group, todo = {left[0]}, [left[0]]
        while todo:
            key = todo.pop()
            for o in plan["openings"]:
                if key in o["between"]:
                    for other in o["between"]:
                        if other not in group:
                            group.add(other)
                            todo.append(other)
        left = [k for k in left if k not in group]
        if all(is_extra(k) for k in group):
            continue
        out.append({"rooms": [r for r in plan["rooms"] if r["key"] in group],
                    "openings": [o for o in plan["openings"] if set(o["between"]) <= group],
                    "removed": [x for x in plan.get("removed") or [] if x.get("room") in group
                                or set(x.get("between") or [""]) <= group]})
    return out


def join(plans: list[dict[str, Any]]) -> dict[str, Any]:
    """Several groups' plans as one."""
    out: dict[str, Any] = {"rooms": [], "openings": [], "removed": []}
    for plan in plans:
        for key in out:
            out[key] += [e for e in copy.deepcopy(plan.get(key) or []) if e not in out[key]]
    return out


def script_places(plan: dict[str, Any]) -> list[str]:
    return [r["key"] for r in plan["rooms"] if not is_extra(r["key"])]


def links_of(plan: dict[str, Any]) -> dict[str, list[str]]:
    """The script places each script place opens onto, straight or through a space the script does not name."""
    joined = [set(o["between"]) for o in plan["openings"]]
    out: dict[str, list[str]] = {}
    for place in script_places(plan):
        near = {k for pair in joined if place in pair for k in pair} - {place}
        near |= {k for x in list(near) if is_extra(x) for pair in joined if x in pair for k in pair}
        out[place] = sorted(k for k in near if k != place and not is_extra(k))
    return out


# --- the plan as a place in metres ---------------------------------------------------------------------------------


def _side(room: dict[str, Any], wall: str) -> tuple[float, float, float]:
    """A wall of a placed room (``x y w d``): where it is, and the ends of it along the axis."""
    x, y, w, d = room["x"], room["y"], room["w"], room["d"]
    return {"N": (y + d, x, x + w), "S": (y, x, x + w), "E": (x + w, y, y + d), "W": (x, y, y + d)}[wall]


def _along(wall: str, along: float, low: float, high: float) -> float:
    """A place along a wall as read facing it from inside the room (0 its left end): left is west facing north, east
    facing south, north facing east, south facing west."""
    share = along if wall in ("N", "W") else 1.0 - along
    return low + share * (high - low)


def _overlaps(a: tuple[float, float, float, float], b: tuple[float, float, float, float], tol: float = 0.01) -> bool:
    return min(a[2], b[2]) - max(a[0], b[0]) > tol and min(a[3], b[3]) - max(a[1], b[1]) > tol


def _rect(room: dict[str, Any]) -> tuple[float, float, float, float]:
    return room["x"], room["y"], room["x"] + room["w"], room["y"] + room["d"]


def _fit(centre: float, width: float, low: float, high: float) -> float | None:
    """``centre`` moved so an opening ``width`` wide stays on the wall, or None where the wall is too short."""
    first, last = low + width / 2 + EDGE, high - width / 2 - EDGE
    return None if last < first - 1e-9 else min(max(centre, first), last)


def _free_on(wall: tuple[float, float, float], width: float, wanted: float, spans: list[tuple[float, float, float]]
             ) -> float | None:
    """The place nearest ``wanted`` on a wall where an opening does not cross another one."""
    at, low, high = wall
    start = _fit(wanted, width, low, high)
    if start is None:
        return None
    steps = [start + s * n * 0.1 for n in range(int((high - low) / 0.1) + 2) for s in ((1, -1) if n else (1,))]
    for centre in steps:
        fitted = _fit(centre, width, low, high)
        if fitted is not None and abs(fitted - centre) < 1e-6 and not any(
                abs(a - at) < 1e-6 and min(hi, centre + width / 2) - max(lo, centre - width / 2) > 1e-6
                for a, lo, hi in spans):
            return centre
    return None


def _place_rooms(plan: dict[str, Any], notes: list[str]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Every room as a box and every opening on the wall two of them share: ``(rooms, openings)``. A room that would
    stand in another one is moved along the door, then, when its size was only worked out, made smaller; a room whose
    size the story states is never made smaller."""
    by_key = {r["key"]: r for r in plan["rooms"]}
    stated = {k for k, r in by_key.items() if r["basis"] in (STATED, USER)}
    count = {k: sum(k in o["between"] for o in plan["openings"]) for k in by_key}
    first = min(by_key, key=lambda k: (is_extra(k), k not in stated, -count[k], list(by_key).index(k)))
    size = {k: (r["size"]["w"], r["size"]["d"]) for k, r in by_key.items()}
    rooms: dict[str, dict[str, Any]] = {first: {"x": 0.0, "y": 0.0, "w": size[first][0], "d": size[first][1]}}
    spans: dict[str, dict[str, Any]] = {}
    came: dict[str, str] = {}  # the room each room was joined to
    moved: set[str] = set()

    def taken(wall_at: float, flat: bool) -> list[tuple[float, float, float]]:
        return [(s["at"], s["low"], s["high"]) for s in spans.values() if s["flat"] == flat and abs(s["at"] - wall_at) < 1e-6]

    def put(o: dict[str, Any], at: float, centre: float, width: float, wall: str) -> None:
        spans[o["id"]] = {"at": at, "low": centre - width / 2, "high": centre + width / 2, "flat": wall in ("N", "S")}

    def attach(o: dict[str, Any], there: str, new: str) -> bool:
        """Join room ``new`` to the placed room ``there`` at opening ``o``."""
        host = rooms[there]
        named = o["between"][0] == there
        wall = o["wall"] if named else OPPOSITE[o["wall"]]
        at, low, high = _side(host, wall)
        flat = wall in ("N", "S")
        wanted = _along(wall, o["along"], low, high) if named else (low + high) / 2
        for scale in SHRINK if new not in stated else (1.0,):
            w, d = max(0.8, size[new][0] * scale), max(0.8, size[new][1] * scale)
            length = w if flat else d
            width = min(o["w"], high - low - 2 * EDGE, length - 2 * EDGE)
            centre = _free_on((at, low, high), width, wanted, taken(at, flat))
            if centre is None:
                continue
            shares = [0.5, 0.35, 0.65, 0.2, 0.8, 0.1, 0.9]
            if not named:  # the opening's place on the new room's own wall is what the plan says
                mine = _along(o["wall"], o["along"], 0.0, 1.0)
                shares = [mine, *shares]
            for share in shares:
                inside = _fit(share * length, width, 0.0, length)
                if inside is None:
                    continue
                start = centre - inside
                box = {"x": start if flat else (at if wall == "E" else at - w),
                       "y": (at if wall == "N" else at - d) if flat else start, "w": w, "d": d}
                if any(_overlaps(_rect(box), _rect(r)) for r in rooms.values()):
                    continue
                if scale < 1.0:
                    notes.append(f"smaller:{new}")
                rooms[new], came[new] = box, there
                put(o, at, centre, width, wall)
                return True
        return False

    for _ in range(4 * len(by_key) + 4):
        waiting = [(o, *((a, b) if a in rooms else (b, a))) for o in plan["openings"]
                   for a, b in [o["between"]] if (a in rooms) != (b in rooms)]
        if not waiting:
            break
        waiting.sort(key=lambda entry: entry[2] not in stated)
        if any(attach(o, there, new) for o, there, new in waiting):
            continue
        # Nothing fits. A room whose size the story states comes before one that was only worked out: that one is taken
        # out (with what was joined to it) and put back after.
        stuck = next(((o, there, new) for o, there, new in waiting if new in stated and new not in moved), None)
        loose = [k for k in rooms if k not in stated and k != first and (stuck is None or k != stuck[1])]
        if stuck is None or not loose:
            break
        moved.add(stuck[2])
        out = {loose[-1]}
        while any(k not in out and came.get(k) in out for k in rooms):
            out |= {k for k in rooms if came.get(k) in out}
        for key in out:
            rooms.pop(key, None)
            came.pop(key, None)
        for o in plan["openings"]:
            if set(o["between"]) & out:
                spans.pop(o["id"], None)
    for n, key in enumerate(k for k in by_key if k not in rooms):
        notes.append(f"apart:{key}")
        rooms[key] = {"x": _APART * (n + 1), "y": 0.0, "w": size[key][0], "d": size[key][1]}
    # A second doorway between two rooms that are already placed: on the wall they share, if they share one.
    for o in plan["openings"]:
        if o["id"] in spans:
            continue
        a, b = (rooms[k] for k in o["between"])
        for wall in (o["wall"], *(w for w in WALLS if w != o["wall"])):
            at, low, high = _side(a, wall)
            other, low_b, high_b = _side(b, OPPOSITE[wall])
            shared = (at, max(low, low_b), min(high, high_b))
            if abs(at - other) > 1e-6 or shared[2] - shared[1] < 0.5 + 2 * EDGE:
                continue
            width = min(o["w"], shared[2] - shared[1] - 2 * EDGE)
            centre = _free_on(shared, width, _along(wall, o["along"], low, high), taken(at, wall in ("N", "S")))
            if centre is not None:
                put(o, at, centre, width, wall)
                break
        else:
            notes.append(f"not_joined:{o['id']}")
    return rooms, spans


def _box_at(room: dict[str, Any], wall: str, along: float, w: float, d: float) -> tuple[float, float, float, float]:
    """A thing's footprint: its back against its wall, centred ``along`` it, kept inside the room."""
    x0, y0, x1, y1 = _rect(room)
    if wall == MIDDLE:
        w, d = min(w, x1 - x0), min(d, y1 - y0)
        cx = min(max(x0 + along * (x1 - x0), x0 + w / 2), x1 - w / 2)
        cy = (y0 + y1) / 2
        return cx - w / 2, cy - d / 2, cx + w / 2, cy + d / 2
    _, low, high = _side(room, wall)
    w, d = min(w, high - low), min(d, (y1 - y0) if wall in ("N", "S") else (x1 - x0))
    c = min(max(_along(wall, along, low, high), low + w / 2), high - w / 2)
    return {"N": (c - w / 2, y1 - d, c + w / 2, y1), "S": (c - w / 2, y0, c + w / 2, y0 + d),
            "E": (x1 - d, c - w / 2, x1, c + w / 2), "W": (x0, c - w / 2, x0 + d, c + w / 2)}[wall]


def _door_space(span: dict[str, Any], room: dict[str, Any], swings: bool) -> tuple[float, float, float, float]:
    """The floor just inside an opening that stays free: where one passes, and where the door turns."""
    deep = max(0.7, span["high"] - span["low"]) if swings else 0.7
    if span["flat"]:
        inner = 1 if abs(span["at"] - room["y"]) < 1e-6 else -1
        ys = sorted((span["at"], span["at"] + inner * deep))
        return span["low"], ys[0], span["high"], ys[1]
    inner = 1 if abs(span["at"] - room["x"]) < 1e-6 else -1
    xs = sorted((span["at"], span["at"] + inner * deep))
    return xs[0], span["low"], xs[1], span["high"]


def _set_things(room_plan: dict[str, Any], room: dict[str, Any], doors: list[tuple[Any, float]],
                notes: list[str]) -> list[dict[str, Any]]:
    """Every thing of a room where the plan says, moved along its wall when something else or a door is already there.
    What the story or the person says comes first; a worked-out thing with no room left is left out, a stated one never
    is."""
    height = room_plan["size"]["h"]
    put: list[dict[str, Any]] = []

    def clear(box: tuple[float, float, float, float], z: list[float]) -> bool:
        return not any(z[0] < top - 1e-6 and _overlaps(box, space) for space, top in doors) and not any(
            min(z[1], o["z"][1]) - max(z[0], o["z"][0]) > 0.02 and _overlaps(box, tuple(o["box"])) for o in put)

    def rank(thing: dict[str, Any]) -> tuple[Any, ...]:
        return thing["basis"] == GUESS, not thing["landmark"], -thing["w"] * thing["d"]

    for thing in sorted(room_plan["things"], key=rank):
        low = min(thing["from_floor"], max(0.0, height - 0.1))
        z = [round(low, 3), round(min(low + thing["h"], height), 3)]
        walls = [thing["wall"], *(w for w in WALLS if w != thing["wall"] and thing["basis"] == GUESS)]
        steps = [0.0, *(s * n * 0.05 for n in range(1, 21) for s in (1, -1))]
        found = None
        for scale in (1.0, 0.8, 0.6):
            for wall in walls:
                for step in steps:
                    along = thing["along"] + step
                    if not 0.0 <= along <= 1.0:
                        continue
                    box = _box_at(room, wall, along, thing["w"] * scale, thing["d"] * scale)
                    if clear(box, z):
                        found = (box, wall)
                        break
                if found:
                    break
            if found:
                break
        if found is None:
            notes.append(f"no_room:{thing['id']}")
            if thing["basis"] == GUESS:
                continue
            found = (_box_at(room, thing["wall"], thing["along"], thing["w"], thing["d"]), thing["wall"])
        box = [round(v, 3) for v in found[0]]
        put.append({
            "objectId": thing["id"], "label": thing["label"]["en"], "labelKo": thing["label"]["ko"],
            "room": room_plan["key"], "box": box, "z": z, "look": thing["look"], "wall": found[1],
            "size": {"w": round(box[2] - box[0], 2), "d": round(box[3] - box[1], 2), "h": round(z[1] - z[0], 2)},
            "category": thing["category"], "landmark": thing["landmark"], "source": _source(thing)})
    return put


def _source(entry: dict[str, Any]) -> dict[str, str]:
    return {"basis": entry["basis"], "quote": entry.get("quote") or "", "paragraph": entry.get("paragraph") or ""}


def _stand(room: dict[str, Any], at: tuple[float, float], things: list[dict[str, Any]]) -> list[float]:
    """The nearest point of a room to ``at`` where a person can stand: inside it and not in a thing."""
    x0, y0, x1, y1 = _rect(room)
    margin = min(0.3, (x1 - x0) / 4, (y1 - y0) / 4)
    at = (min(max(at[0], x0 + margin), x1 - margin), min(max(at[1], y0 + margin), y1 - margin))
    solid = [o["box"] for o in things if o["z"][0] < 1.2 and o["z"][1] > 0.1]

    def free(p: tuple[float, float]) -> bool:
        return not any(b[0] - 0.1 < p[0] < b[2] + 0.1 and b[1] - 0.1 < p[1] < b[3] + 0.1 for b in solid)

    if free(at):
        return [round(at[0], 3), round(at[1], 3)]
    points = [(x0 + margin + i * 0.2, y0 + margin + k * 0.2) for i in range(int((x1 - x0 - 2 * margin) / 0.2) + 1)
              for k in range(int((y1 - y0 - 2 * margin) / 0.2) + 1)]
    best = min((p for p in points if free(p)), key=lambda p: (p[0] - at[0]) ** 2 + (p[1] - at[1]) ** 2, default=at)
    return [round(best[0], 3), round(best[1], 3)]


def _inside_door(span: dict[str, Any], room: dict[str, Any], far: float = 0.9) -> tuple[float, float]:
    """Where a person stands just inside an opening, in ``room``."""
    middle = (span["low"] + span["high"]) / 2
    deep = min(far, (room["d"] if span["flat"] else room["w"]) / 2)
    if span["flat"]:
        return middle, span["at"] + (deep if abs(span["at"] - room["y"]) < 1e-6 else -deep)
    return span["at"] + (deep if abs(span["at"] - room["x"]) < 1e-6 else -deep), middle


def _zones(plan: dict[str, Any], rooms: dict[str, dict[str, Any]], spans: dict[str, dict[str, Any]],
           objects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Where people can stand: the plan's spots, one on each side of every doorway, and the middle of each room."""
    zones: list[dict[str, Any]] = []
    taken: set[str] = set()
    openings = {o["id"]: o for o in plan["openings"]}

    def add(room: str, zone_id: str, label: str, at: list[float], match: list[str], **more: Any) -> None:
        zones.append({"zoneId": _own_id(slug(zone_id, "spot"), taken), "label": label, "room": room, "at": at,
                      "match": [m for m in dict.fromkeys(x.lower().strip() for x in match) if m], **more})

    served: set[tuple[str, str]] = set()
    for entry in plan["rooms"]:
        key, room = entry["key"], rooms[entry["key"]]
        mine = [o for o in objects if o["room"] == key]
        x0, y0, x1, y1 = _rect(room)
        centre = ((x0 + x1) / 2, (y0 + y1) / 2)
        for spot in entry["spots"]:
            near, more, at = spot["near"], {}, centre
            thing = next((o for o in mine if o["objectId"] == near), None)
            if near in spans and key in openings[near]["between"]:
                at = _inside_door(spans[near], room)
                served.add((key, near))
            elif thing:
                b = thing["box"]
                mid = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
                reach = {"N": (mid[0], b[1] - 0.45), "S": (mid[0], b[3] + 0.45), "E": (b[0] - 0.45, mid[1]),
                         "W": (b[2] + 0.45, mid[1])}
                at = reach.get(thing["wall"], (mid[0], b[1] - 0.45))
                if max(thing["size"]["w"], thing["size"]["d"]) >= 1.5 and 0.2 <= thing["z"][1] <= 1.0 \
                        and thing["category"] == "furniture":
                    more["lying"] = [round(mid[0], 3), round(mid[1], 3)]
            elif near in WALLS:
                at = {"N": (centre[0], y1 - 0.6), "S": (centre[0], y0 + 0.6), "E": (x1 - 0.6, centre[1]),
                      "W": (x0 + 0.6, centre[1])}[near]
            add(key, spot["id"], spot["label"], _stand(room, at, mine), [*spot["words"], spot["label"]], **more)
    for entry in plan["rooms"]:
        key, room = entry["key"], rooms[entry["key"]]
        mine = [o for o in objects if o["room"] == key]
        name = entry["label"]["en"]
        for opening_id, span in spans.items():
            o = openings[opening_id]
            if key not in o["between"] or (key, opening_id) in served or o["kind"] == "window":
                continue
            side = "outside" if is_extra(key) else "inside"
            add(key, f"{slug(name, 'room')}_by_{opening_id}", f"{o['label']['en']} side of {wm._the(name)}",
                _stand(room, _inside_door(span, room), mine),
                [f"{side} {o['label']['en']}", f"{name} {o['label']['en']}", *([name] if is_extra(key) else [])])
        x0, y0, x1, y1 = _rect(room)
        add(key, f"{slug(name, 'room')}_middle", f"middle of {wm._the(name)}",
            _stand(room, ((x0 + x1) / 2, (y0 + y1) / 2), mine), [f"middle {name}", f"{name} center", name])
    # Words that name spots of two different rooms name neither.
    rooms_of: dict[str, set[str]] = {}
    for z in zones:
        for m in z["match"]:
            rooms_of.setdefault(m, set()).add(z["room"])
    for z in zones:
        z["match"] = [m for m in z["match"] if len(rooms_of[m]) == 1]
    return zones


_AGE_HEIGHTS = ((2, 0.85), (4, 1.02), (6, 1.15), (8, 1.28), (10, 1.38), (12, 1.5), (14, 1.6))  # by age, boys and girls alike
_BODY_PART = r"(?![- ](?:(?!(?:with|and|but|who)\b)\w+[- ]){0,3}?(?:hair|haired|bob|beard|neck|eyes?|eyed|nose|mouth|ears?|hands?|handed|feet|fingers?|face|faced|legs?|legged|arms?|waist|waisted|head|chin|scars?|moles?|shoulders?|sleeves?))"  # "short black hair"
_SHORT = re.compile(rf"\b(?:petite|short|tiny|small)\b{_BODY_PART}|작은 키|아담|왜소", re.I)
_TALL = re.compile(r"(?<!not )\b(?:tall|towering)\b|큰 키|키가? 큰|훤칠", re.I)


def height_from_words(build: Any, age: Any, gender: Any) -> float | None:
    """About how tall someone is, from what their approved card says in words ("petite", "tall", "about 8 years old"), or
    None when it says nothing of it. Only for the sketch and the camera, where somebody has to be some height: an 8 year
    old and a petite woman stood there as tall as a tall man. Never told as a number, never a fact (``guess``)."""
    build, years = str(build or ""), re.search(r"\d{1,3}", str(age or ""))
    if years and int(years.group(0)) < 16:
        return next((h for upto, h in _AGE_HEIGHTS if int(years.group(0)) <= upto), 1.65)
    short, tall = bool(_SHORT.search(build)), bool(_TALL.search(build))
    if short == tall:
        return None
    usual = 1.62 if re.search(r"\b(?:female|woman|girl)\b|여", str(gender or ""), re.I) else 1.75 if re.search(r"\b(?:male|man|boy)\b|남", str(gender or ""), re.I) else 1.7
    return round(usual + (-0.06 if short else 0.08), 2)


def to_world(plan: dict[str, Any], *, cast: dict[str, dict[str, Any]] | None = None) -> tuple[dict[str, Any], list[str]]:
    """``(record, notes)``: one group's plan as the record every shot of its places reads. ``cast``: ``{script ID:
    {height, name}}``, only people whose height is known. ``notes``: what had to give way (``smaller:<room>``,
    ``no_room:<thing>``, ``not_joined:<opening>``, ``apart:<room>``)."""
    notes: list[str] = []
    rooms, spans = _place_rooms(plan, notes)
    objects: list[dict[str, Any]] = []
    for entry in plan["rooms"]:
        key = entry["key"]
        doors = [(_door_space(spans[o["id"]], rooms[key], o["kind"] == "door" and o["opens_into"] == key),
                  o["h"]) for o in plan["openings"] if o["id"] in spans and key in o["between"] and o["kind"] != "window"]
        objects += _set_things(entry, rooms[key], doors, notes)
    openings = []
    for o in plan["openings"]:
        span = spans.get(o["id"])
        if span is None:
            continue
        ends = [(span["low"], span["at"]), (span["high"], span["at"])] if span["flat"] else \
            [(span["at"], span["low"]), (span["at"], span["high"])]
        first = rooms[o["between"][0]]
        # the wall of the first room the opening is really on (a second doorway may have moved to another one)
        wall = next(w for w in WALLS if (w in ("N", "S")) == span["flat"] and abs(_side(first, w)[0] - span["at"]) < 1e-6
                    and _side(first, w)[1] - 1e-6 <= span["low"] and span["high"] <= _side(first, w)[2] + 1e-6)
        left_is_low = wall in ("N", "W")
        hinge = ends[0] if (o["hinge"] == "left") == left_is_low else ends[1]
        openings.append({
            "openingId": o["id"], "kind": o["kind"], "label": o["label"]["en"], "labelKo": o["label"]["ko"],
            "rooms": list(o["between"]), "span": [[round(v, 3) for v in p] for p in ends], "height": o["h"],
            **({"hinge": [round(v, 3) for v in hinge], "swingInto": o["opens_into"]} if o["kind"] == "door" else {}),
            "wall": wall, "look": o["look"], "sized": True, "source": _source(o)})
    record = {
        "schema": wm.SCHEMA, "units": "m", "madeBy": wm.PLANNED,
        "rooms": [{"roomId": r["key"], "label": r["label"]["en"], "labelKo": r["label"]["ko"], "height": r["size"]["h"],
                   "polygon": [[round(x, 3), round(y, 3)] for x, y in _corners(rooms[r["key"]])],
                   "light": r["light"], "finishes": r["finishes"], "workedOut": is_extra(r["key"]),
                   **({"kind": OUTDOOR} if r["kind"] == OUTDOOR else {}), "source": _source(r)} for r in plan["rooms"]],
        "openings": openings, "objects": objects, "zones": _zones(plan, rooms, spans, objects),
        "cast": [{"entityId": k, "height": v["height"], **({"name": v["name"]} if v.get("name") else {})}
                 for k, v in sorted((cast or {}).items()) if (v.get("height") or 0) > 0],
        "props": [], "pictures": [], "missing": []}
    return record, notes


def _corners(room: dict[str, Any]) -> list[tuple[float, float]]:
    x0, y0, x1, y1 = _rect(room)
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def plain(plan: dict[str, Any]) -> dict[str, Any]:
    """The plan with only what the story or the person says: what is left when a plan cannot be drawn up."""
    out = copy.deepcopy(plan)
    for room in out["rooms"]:
        room["things"] = [t for t in room["things"] if t["basis"] != GUESS]
        room["spots"] = []
        if room["basis"] == GUESS:
            room["size"] = {**DEFAULT_SIZE, "h": room["size"]["h"]}
    return out


def problems(record: dict[str, Any] | None) -> list[str]:
    return wm.validate(record)


def plan_problems(plan: dict[str, Any], links: dict[str, list[str]] | None = None) -> list[str]:
    """What the one repair is told, in words: a doorway that joins nothing, a place the person joined to another that no
    doorway leads to, a place left empty, and whatever keeps the plan from being a place at all."""
    out: list[str] = []
    joined = links_of(plan)
    keys = set(script_places(plan))
    for place, wanted in (links or {}).items():
        out += [f"{place} opens onto {other}: give the opening between them, or the X_ space they share"
                for other in wanted if {place, other} <= keys and other not in joined.get(place, [])]
    out += [f"{r['key']} has nothing in it: give its things" for r in plan["rooms"] if not r["things"]]
    for group in groups(plan):
        record, notes = to_world(group)
        out += problems(record)
        for note in notes:
            kind, _, name = note.partition(":")
            if kind == "not_joined":
                out.append(f"opening {name}: its two rooms do not meet at that wall; correct its wall or its rooms")
            elif kind == "apart":
                out.append(f"room {name}: it does not fit beside the room its door is in; change its size or the wall")
            elif kind == "no_room" and any(t["id"] == name and t["basis"] != GUESS for r in group["rooms"]
                                           for t in r["things"]):
                out.append(f"thing {name}: there is no room for it on that wall; move it, or make the room bigger")
    return list(dict.fromkeys(out))[:20]


def layout_digest(record: dict[str, Any]) -> str:
    """The layout a picture was drawn from: the rooms, doorways and things, not their quotes nor who decided them."""
    def bare(entries: Any) -> list[dict[str, Any]]:
        return [{k: v for k, v in e.items() if k not in ("source", "labelKo")} for e in entries or []]

    return digest([bare(record.get("rooms")), bare(record.get("openings")), bare(record.get("objects"))])


# --- the person's approval -------------------------------------------------------------------------------------------


def card_rooms(record: dict[str, Any], place: str) -> list[str]:
    """The rooms a place's card shows: itself, and the spaces behind its doors that the script never names."""
    worked_out = {r["roomId"] for r in record.get("rooms") or [] if r.get("workedOut")}
    behind = {k for o in record.get("openings") or [] if place in o["rooms"] for k in o["rooms"]} & worked_out
    return [place, *sorted(behind - {place})]


def approval_digest(record: dict[str, Any], place: str) -> str | None:
    """What a person approves on a place's card: what is in its rooms, their doorways and the pictures. None while one of
    the pictures is missing or drawn from an older list: there is nothing whole to say yes to."""
    rooms, now = set(card_rooms(record, place)), layout_digest(record)
    pictures = {p.get("pictureId"): p for p in record.get("pictures") or []}
    shown = []
    for room in sorted(rooms):
        for view in (IN, BACK):
            pic = pictures.get(f"{room}:{view}") or {}
            if not pic.get("imageRef") or pic.get("layoutDigest") != now:
                return None
            shown.append([room, view, pic["imageRef"]])

    def bare(entries: Any) -> list[dict[str, Any]]:
        return [{k: v for k, v in e.items() if k not in ("source", "labelKo")} for e in entries]

    return digest([bare(r for r in record["rooms"] if r["roomId"] in rooms),
                   bare(o for o in record["openings"] if rooms & set(o["rooms"])),
                   bare(o for o in record["objects"] if o["room"] in rooms), shown])


def approval_of(record: dict[str, Any], place: str) -> dict[str, Any] | None:
    """The person's approval of a place as it stands now, or None: anything changed since, and it no longer counts."""
    given = ((record.get("approval") or {}).get("places") or {}).get(place)
    return given if isinstance(given, dict) and given.get("digest") and given["digest"] == approval_digest(record, place) else None


def approved(record: dict[str, Any], place: str, by: str, at: str) -> dict[str, Any]:
    """``record`` with ``place`` approved by a person, as it stands. ``ChangeRefused`` while its pictures are not ready."""
    stamp = approval_digest(record, place)
    if stamp is None:
        raise ChangeRefused("not_drawn")
    kept = (record.get("approval") or {}).get("places") or {}
    return {**record, "approval": {"by": "person", "places": {**kept, place: {"by": by, "at": at, "digest": stamp}}}}


# --- as it is stored -----------------------------------------------------------------------------------------------

_OUTSIDE = ("schema", "placeKey", "version", "status", "madeBy", "approval", "updatedBy")


def packed(record: dict[str, Any]) -> dict[str, Any]:
    """The record as Firestore takes it: lists inside lists (``polygon``, ``span``) are not allowed in a document, so
    all but the few fields one looks at from outside is one JSON text."""
    return {**{k: record[k] for k in _OUTSIDE if k in record},
            "body": json.dumps({k: v for k, v in record.items() if k not in _OUTSIDE and k != "updatedAt"},
                               ensure_ascii=False)}


def unpacked(doc: Any) -> Any:
    """``packed`` undone; a record stored any other way is returned as it is."""
    if not isinstance(doc, dict) or not isinstance(doc.get("body"), str):
        return doc
    return {**json.loads(doc["body"]), **{k: v for k, v in doc.items() if k != "body"}}


def links_are_ours(background: dict[str, Any]) -> bool:
    """Whether a place's ``connectedTo`` is nobody's, or still what a plan wrote (``connectedToPlan``). A person who
    changed it, also to nothing, made it theirs."""
    now = background.get("connectedTo")
    return not isinstance(now, list) or now == background.get("connectedToPlan")


# --- pictures of the place -----------------------------------------------------------------------------------------

IN, BACK = "in", "back"  # looking in from the main door; looking back at it


def main_door(record: dict[str, Any], room_id: str) -> dict[str, Any] | None:
    """The doorway a room is entered by: a door before an archway, one to a space the script does not name first."""
    mine = [o for o in record.get("openings") or [] if room_id in o["rooms"] and o["kind"] != "window"]
    rooms = {r["roomId"]: r for r in record["rooms"]}
    return min(mine, key=lambda o: (o["kind"] != "door", not any(rooms[k].get("workedOut") for k in o["rooms"]
                                                                  if k != room_id)), default=None)


def wall_seen(record: dict[str, Any], room_id: str, opening: dict[str, Any]) -> str:
    """The wall of ``room_id`` an opening is on."""
    return opening["wall"] if opening["rooms"][0] == room_id else OPPOSITE[opening["wall"]]


def poses(record: dict[str, Any], room_id: str) -> dict[str, dict[str, float]]:
    """The two cameras of a room: ``in`` from its main door's wall, ``back`` from the wall across, looking at that door;
    each where along its wall the room is shown best (``_shows``), in front of the door when that is as good."""
    room = next(r for r in record["rooms"] if r["roomId"] == room_id)
    xs, ys = [p[0] for p in room["polygon"]], [p[1] for p in room["polygon"]]
    box = {"x": min(xs), "y": min(ys), "w": max(xs) - min(xs), "d": max(ys) - min(ys)}
    door = main_door(record, room_id)
    wall = wall_seen(record, room_id, door) if door else "S"
    at, low, high = _side(box, wall)
    middle = (door["span"][0][0] + door["span"][1][0]) / 2 if door and wall in ("N", "S") else \
        (door["span"][0][1] + door["span"][1][1]) / 2 if door else (low + high) / 2
    # not flat against a side wall: what hangs there would be seen edge-on
    first, last = low + min(0.9, (high - low) / 2), high - min(0.9, (high - low) / 2)
    side = min(max(middle, first), last)
    inset, deep = 0.2, box["d"] if wall in ("N", "S") else box["w"]
    steps = max(1, min(12, round((last - first) / 0.3)))
    sides = [side, *sorted((first + (last - first) * i / steps for i in range(steps + 1)), key=lambda v: abs(v - side))]

    def stand(off: float, yaw: float, along: float) -> dict[str, float]:
        inner = 1 if wall in ("S", "W") else -1
        x, y = (along, at + inner * off) if wall in ("N", "S") else (at + inner * off, along)
        return {"x": round(x, 3), "y": round(y, 3), "z": 1.5, "yaw": yaw, "hfov": 75.0, "pitch": 0.0}

    def best(off: float, yaw: float, must: str | None = None) -> dict[str, float]:
        # the first is in front of the door; another spot only where it shows clearly more
        tried = [stand(off, yaw, along) for along in sides]
        scores = [_shows(record, room_id, pose, must) for pose in tried]
        return tried[0] if max(scores) < scores[0] + 0.5 else tried[scores.index(max(scores))]

    return {IN: best(inset, YAW[OPPOSITE[wall]]), BACK: best(deep - inset, YAW[wall], door and door["openingId"])}


def _shows(record: dict[str, Any], room_id: str, pose: dict[str, float], must: str | None) -> float:
    """How much of the room a camera shows: each thing by how much of it is inside the frame (a landmark twice), less
    what fills the frame from close by: a wardrobe beside the camera hides the room, and is drawn as something else."""
    from app.core import rc3_posed_view as posed

    marks = {o["objectId"] for o in record.get("objects") or [] if o.get("landmark")}
    score = 0.0
    for it in posed.plan(record, room_id, pose, film_set=True)["view"]["items"]:
        if it["kind"] == "object" and it.get("room") != room_id:
            continue
        box = it["box"]
        wide, high = box["u1"] - box["u0"], box["v1"] - box["v0"]
        in_wide = max(0.0, min(box["u1"], 1.0) - max(box["u0"], 0.0))
        in_high = max(0.0, min(box["v1"], 1.0) - max(box["v0"], 0.0))
        share = (in_wide / wide if wide > 0 else 0.0) * (in_high / high if high > 0 else 0.0)
        score += share * (4.0 if it["id"] == must else 2.0 if it["id"] in marks or it["kind"] == "opening" else 1.0)
        score -= 8.0 * max(0.0, in_wide * in_high - 0.25) if it["kind"] == "object" else 0.0
    return score


def picture_order(record: dict[str, Any], home: str | None = None) -> list[dict[str, Any]]:
    """Every picture the place's record asks for, in the order to draw them: the home place first, then each next room
    by the doors between; in each, the view that can take its look from a picture already made comes first."""
    keys = [r["roomId"] for r in record["rooms"]]
    script = [k for k in keys if not is_extra(k)]
    start = home if home in script else max(script, key=lambda k: sum(k in o["rooms"] for o in record["openings"]))
    order, todo = [], [start]
    while todo:
        key = todo.pop(0)
        order.append(key)
        todo += [k for o in record["openings"] if key in o["rooms"] for k in o["rooms"]
                 if k not in order and k not in todo]
    out: list[dict[str, Any]] = []
    for key in order + [k for k in keys if k not in order]:
        views = (IN, BACK) if key == start else (BACK, IN)  # a next room is first seen facing the door we came by
        for n, view in enumerate(views):
            behind = next((k for o in record["openings"] if key in o["rooms"] for k in o["rooms"]
                           if k != key and order.index(k) < order.index(key)), None) if key in order and key != start else None
            look = f"{key}:{views[0]}" if n else (f"{behind}:{BACK}" if behind else None)
            out.append({"pictureId": f"{key}:{view}", "room": key, "view": view, "look": look})
    return out


def crops_of(record: dict[str, Any], view_plan: dict[str, Any], size: tuple[int, int]) -> dict[str, list[int]]:
    """The box of each thing in a drawn picture: where the same camera puts it."""
    out: dict[str, list[int]] = {}
    for it in view_plan["view"]["items"]:
        box = it.get("box")
        if it["kind"] not in ("object", "opening") or not box:
            continue
        u0, u1 = max(box["u0"], 0.0), min(box["u1"], 1.0)
        v0, v1 = max(box["v0"], 0.0), min(box["v1"], 1.0)
        if u1 - u0 < 0.03 or v1 - v0 < 0.03:
            continue
        out[it["id"]] = [int(u0 * size[0]), int(v0 * size[1]), int(u1 * size[0]), int(v1 * size[1])]
    return out


def with_picture(pictures: list[dict[str, Any]], picture: dict[str, Any]) -> list[dict[str, Any]]:
    """The record's pictures with a new one in place of the old one of the same view."""
    return [*(p for p in pictures if p["pictureId"] != picture["pictureId"]), picture]


def hinges_to_turn(record: dict[str, Any]) -> list[str]:
    """The doors every picture that shows them draws with the handle where the plan has the hinges. Nobody decided that
    side (the script does not say, the plan guessed) while the pictures are what the person sees and approves, so the
    plan follows them. A side the person set stays; pictures that differ from each other are for the person to settle."""
    said: dict[str, set[bool]] = {}
    for pic in record.get("pictures") or []:
        for door, seen in (pic.get("doors") or {}).items():
            if "agrees" in seen and not pic.get("missed") and not pic.get("lookOnly"):
                said.setdefault(door, set()).add(bool(seen["agrees"]))
    mine = {o["id"] for o in (record.get("plan") or {}).get("openings") or [] if o.get("basis") == USER}
    return sorted(door for door, agrees in said.items() if agrees == {False} and door not in mine)


def told_digest(record: dict[str, Any]) -> str:
    """Everything of a place's record a Direction can be told: the rooms, doorways and things with their names in both
    languages, where they stand and how they look; not who decided them, and no picture. Equal before and after a picture
    is drawn again, so it says whether a Direction would read the same place today."""
    def told(entries: Any) -> list[dict[str, Any]]:
        return [{k: v for k, v in e.items() if k != "source"} for e in entries or []]

    return digest([told(record.get("rooms")), told(record.get("openings")), told(record.get("objects")), told(record.get("zones"))])


def as_pictured(record: dict[str, Any], *, cast: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """The record with those doors turned, its pictures still its own: nothing in them moved but the plan's side."""
    doors = hinges_to_turn(record)
    if not doors or not record.get("plan"):
        return record
    plan = copy.deepcopy(record["plan"])
    for o in plan["openings"]:
        if o["id"] in doors:
            o["hinge"] = "left" if o["hinge"] == "right" else "right"
    turned, notes = to_world(plan, cast=cast)
    before, now = layout_digest(record), layout_digest(turned)
    pictures = [{**p, **({"layoutDigest": now} if p.get("layoutDigest") == before else {}),
                 **({"doors": {d: {**seen, **({"agrees": not seen["agrees"]} if d in doors and "agrees" in seen else {})}
                               for d, seen in p["doors"].items()}} if p.get("doors") else {})}
                for p in record.get("pictures") or []]
    return {**record, **turned, "plan": plan, "notes": notes, "pictures": pictures}


def carry_pictures(old: dict[str, Any] | None, record: dict[str, Any]) -> list[dict[str, Any]]:
    """The pictures of an earlier version, for the new one. Drawn from another layout, a picture still says how the room
    looks (walls, floor, light) and nothing about where things are (``lookOnly``, no crops)."""
    rooms = {r["roomId"] for r in record["rooms"]}
    now = layout_digest(record)
    out = []
    for pic in (old or {}).get("pictures") or []:
        if pic.get("room") not in rooms:
            continue
        if pic.get("missed"):
            out.append(pic)  # it never had its camera: only a look, whatever the layout
        elif pic.get("layoutDigest") == now:
            kept = {k: v for k, v in pic.items() if k not in ("lookOnly", "drawnCrops")}
            out.append({**kept, "crops": pic.get("drawnCrops") or pic.get("crops") or {}})
        else:
            out.append({**pic, "lookOnly": True, "drawnCrops": pic.get("drawnCrops") or pic.get("crops") or {},
                        "crops": {}})
    return out


# --- for the page and for the calls --------------------------------------------------------------------------------


def as_sheet(background: dict[str, Any], image: str, words: str, drawn_at: int,
             model: str | None = None) -> dict[str, Any]:
    """What makes a planned picture the place's own main picture, so a place has one look and no second drawing: the
    fields the page writes when it draws a place (``applyBackgroundSheetDraw`` in rc3Sheets.ts). The picture it replaces
    goes to the history, once."""
    def text(value: Any) -> str | None:
        return value.strip() or None if isinstance(value, str) else None

    angles = [a for a in background.get("angles") or [] if isinstance(a, dict)]
    old = next((a for a in angles if a.get("angle") == "medium"), None)
    before = text((old or {}).get("imageRef"))
    history = list(background.get("sheetHistory") or [])
    if before and before != image and not any(isinstance(h, dict) and h.get("imageRef") == before for h in history):
        kept = background.get("sheetDraw")
        history.append(kept if isinstance(kept, dict) and kept.get("imageRef") == before else {
            "imageRef": before, **{k: text(old.get(k)) for k in ("prompt", "promptSourceKo", "promptBasis")},
            "drawnAt": None, "references": [], "description": text(background.get("description"))})
    medium = {"angle": "medium", "imageRef": image, "prompt": words, "sheetDrawnAt": drawn_at}
    draw = {"imageRef": image, "prompt": words, "promptSourceKo": None, "promptBasis": None, "drawnAt": drawn_at,
            "references": [], "description": text(background.get("description")),
            **({"imageModel": model} if model else {})}
    return {"angles": [medium if a is old else a for a in angles] if old else [medium, *angles],
            "referenceImageRef": image, "sheetDraw": draw, "sheetHistory": history}


def _where(record: dict[str, Any], room_id: str, thing: dict[str, Any]) -> str:
    """Which wall a thing is on, as one sees it coming in by the main door: ``far``, ``left``, ``right``, ``door``
    (beside the door) or ``middle``. ``wall`` when the room has no door to come in by."""
    if thing["wall"] not in WALLS:
        return MIDDLE
    door = main_door(record, room_id)
    if door is None:
        return "wall"
    mine = wall_seen(record, room_id, door)
    ahead = YAW[OPPOSITE[mine]]
    return {0: "far", 90: "right", 180: "door", 270: "left"}[int(YAW[thing["wall"]] - ahead) % 360]


def summary(record: dict[str, Any]) -> list[dict[str, Any]]:
    """What the page shows of a record: each room with what is in it by wall and what its doors open onto."""
    rooms = {r["roomId"]: r for r in record["rooms"]}
    now = layout_digest(record)
    mine = set(script_places(record["plan"])) if record.get("plan") else set()
    pictures = {p["pictureId"]: p for p in record.get("pictures") or []}

    def label(entry: dict[str, Any]) -> dict[str, str]:
        return {"ko": entry.get("labelKo") or entry["label"], "en": entry["label"]}

    out = []
    for key, room in rooms.items():
        shown = []
        for view in (IN, BACK):
            pic = pictures.get(f"{key}:{view}")
            shown.append({"view": view, "imageRef": (pic or {}).get("imageRef"),
                          "outOfDate": bool(pic) and pic.get("layoutDigest") != now,
                          "match": (pic or {}).get("match"),
                          # how it stands against the list (``rc3_room_check``), of a picture that was looked at
                          **({"check": check} if (check := rc3_room_check.for_page((pic or {}).get("check"))) else {})})
        out.append({
            "place": key, "workedOut": bool(room.get("workedOut")), "label": label(room), **room["source"],
            "things": [{"id": o["objectId"], "label": label(o), "look": o["look"], "where": _where(record, key, o),
                        **o["source"]} for o in record["objects"] if o["room"] == key],
            "opensOnto": [{"id": o["openingId"], "label": label(o), "kind": o["kind"],
                           "to": next(k for k in o["rooms"] if k != key),
                           "toLabel": label(rooms[next(k for k in o["rooms"] if k != key)]),
                           "opens": None if o["kind"] != "door" else "in" if o["swingInto"] == key else "out",
                           **o["source"]} for o in record["openings"] if key in o["rooms"]],
            "pictures": shown,
            **({"approval": "approved" if approval_of(record, key) else "waiting" if approval_digest(record, key) else "not_drawn"}
               if key in mine else {})})
    return out


def for_staging(record: dict[str, Any], place: str | None = None, *, short: bool = False) -> dict[str, Any]:
    """What directing is told of a place and the places joined to it: rooms, spots, openings and things with their fixed
    IDs, in words, no metres. ``short``: for the shot list, without the spots."""
    rooms = {r["roomId"]: r for r in record["rooms"]}
    order = sorted(rooms, key=lambda k: k != place)
    out: dict[str, Any] = {"rooms": []}
    for key in order:
        things = []
        for o in record["objects"]:
            if o["room"] == key:
                where = {"far": "wall across from the door", "left": "left wall as you come in", "wall": "by a wall",
                         "right": "right wall as you come in", "door": "beside the door", MIDDLE: "middle of the room"}[
                             _where(record, key, o)]
                things.append({"id": o["objectId"], "name": o["label"], "where": where,
                               **({} if short else {"look": o["look"]})})
        out["rooms"].append({"room_id": key, "name": rooms[key]["label"], "things": things,
                             **({} if short else {"spots": [{"zone_id": z["zoneId"], "description": z["label"]}
                                                            for z in record["zones"] if z["room"] == key]})})
    out["openings"] = [{"opening_id": o["openingId"], "name": o["label"], "kind": o["kind"], "joins": list(o["rooms"]),
                        **({"opens_into": o["swingInto"]} if o["kind"] == "door" else {})} for o in record["openings"]]
    return out
