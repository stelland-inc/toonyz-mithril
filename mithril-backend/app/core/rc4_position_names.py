"""Which zones and which door of the staging the names in Direction's positions are (``rc4_position_names_enabled``, off).

Where a place has no plan, Direction calls a room or a door by a short name ("지하실", "the side gate") and staging makes its own
zones and openings. Whether two names are one place cannot be told from a list of words: it depends on the scene. So staging, which
reads the scene and makes the zones, says it, in the reply it writes anyway. It is sent the names only, never who is where.

What it says is a link and no position: nothing of it moves anybody. Code takes a link only to zones and openings the kept staging
has, a door only to one opening that is no window, and never against what both names plainly say ("욕실 문" is no front door, a
corridor is not inside the flat). Nor where every name is said to be every zone: that tells nothing apart, and everybody would agree
everywhere. Without a link the names are compared by their words, and where those do not tell either, that is said.

The same switch keeps the app itself from making staging contradict Direction: its presence check, which asks for every acting person
in every shot, asks for nobody whom Direction's positions say the shot does not show (``unseen``), and takes nobody for a witness of a
shot whom Direction does not have in it (``told_of``).

Pure: no I/O, no settings, no model call.
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_handoff_carry, rc4_direction_positions, rc4_doorway_path
from app.core import rc3_scene_graph as sg
from app.core import rc4_doorway_words as words

FIELD = "direction_names"  # in a staging request
ANSWER = "named_places"  # in its reply's scene
KEY = "positionNames"  # beside the scene's kept graph
ROOMS, DOORS = "rooms", "doors"
_MOST = 30


def asked(positions: dict[str, Any] | None, direction: dict[str, Any]) -> dict[str, dict[str, list[str]]]:
    """``{scene_id: {rooms, doors}}``: every name the settled positions of a scene without a place plan use, once, in order."""
    kept, plans = (positions or {}).get("shots") or {}, (positions or {}).get("plans") or {}
    out: dict[str, dict[str, list[str]]] = {}
    for shot in direction.get("shots") or []:
        scene_id, data = str(shot.get("scene_id")), kept.get(str(shot.get("shot_id")))
        if not data or scene_id in plans:
            continue
        names = out.setdefault(scene_id, {ROOMS: [], DOORS: []})
        for when in (rc4_direction_positions.START, rc4_direction_positions.END):
            people = data[when]["people"]
            names[ROOMS] += [p["place"] for p in people if p["place"]]
            names[DOORS] += [p["doorway"] for p in people if p["doorway"]] + [d["door"] for d in data[when]["doors"]]
    settled = {s: {k: list(dict.fromkeys(v))[:_MOST] for k, v in n.items()} for s, n in out.items()}
    return {s: n for s, n in settled.items() if n[ROOMS] or n[DOORS]}


def unseen(positions: dict[str, Any] | None, direction: dict[str, Any]) -> dict[str, frozenset[str]]:
    """``{shot_id: who}``: whom the settled positions say the shot does not show, with or without a place plan."""
    kept = (positions or {}).get("shots") or {}
    out = {}
    for shot in direction.get("shots") or []:
        people = (kept.get(str(shot.get("shot_id"))) or {}).get(rc4_direction_positions.START, {}).get("people") or []
        if who := frozenset(p["who"] for p in people if p.get("seen") == "no"):
            out[str(shot.get("shot_id"))] = who
    return out


def told_of(positions: dict[str, Any] | None, direction: dict[str, Any]) -> dict[str, frozenset[str]]:
    """``{shot_id: who}``: whom Direction has in the shot at its start or its end, less whom it says is not there at either. Its positions
    list whoever is there, seen, coming in or heard; whoever its acting tells to do something, or whose picture the shot is given, counts
    as well, should they have been forgotten there. Nothing for a shot that lists nobody, or in which a name was not one of the story's
    people: such a list is not whole."""
    kept = (positions or {}).get("shots") or {}
    broken = {d.get("shot") for d in (positions or {}).get("dropped") or [] if d.get("why") == rc4_direction_positions.NOBODY}
    out = {}
    for shot in direction.get("shots") or []:
        shot_id = str(shot.get("shot_id"))
        data = kept.get(shot_id) or {}
        here = [(p["who"], p.get("here")) for when in (rc4_direction_positions.START, rc4_direction_positions.END) for p in (data.get(when) or {}).get("people") or []]
        if not here or shot_id in broken:
            continue
        meant = {str(a.get("actor_ref")) for a in shot.get("acting") or []} | {
            str(a)[5:] for a in shot.get("asset_ids") or [] if str(a).startswith("CHAR:")}
        there = {who for who, is_ in here if is_ is not False}
        out[shot_id] = frozenset(there | (meant - {who for who, _ in here}))
    return out


def taken_off(reply: Any) -> tuple[Any, list[Any] | None]:
    """``(the reply without the links, the links)``; the input is not changed. Every later step sees the reply it always saw."""
    scene = reply.get("scene") if isinstance(reply, dict) else None
    if not isinstance(scene, dict) or ANSWER not in scene:
        return reply, None
    said = scene[ANSWER]
    return {**reply, "scene": {k: v for k, v in scene.items() if k != ANSWER}}, said if isinstance(said, list) else []


def by_words(said: str, zone: Any, zones: dict[str, Any], openings: dict[str, Any]) -> bool | None:
    """Whether a zone is in the room a name says, by the words of both alone; None where they do not tell. Only in and out of a door
    are two places for sure: a dining area is in the kitchen, and a street and a corridor are both outside."""
    kind = words.kind_of(said) or next(iter(words.rooms(said)), None)
    ways, own = rc4_doorway_path.ways(openings), words.kind_of(rc3_handoff_carry.described(zones, zone) or str(zone))
    if kind and kind == own and kind not in (words.OUTSIDE, words.INSIDE):
        return True
    if kind and any(w.door for w in ways) and words.OUTSIDE in (kind, own):
        read = rc4_doorway_path.Doorways(ways=ways, zones=zones, camera=None, states={}, staged={}, said=[],
                                         threshold=[], places=[(frozenset({"them"}), kind)], widths={})
        if read._put_elsewhere("them", zone):
            return False
    return None


def links(said: list[Any] | None, names: dict[str, list[str]], graph: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """``{rooms: {name: [zone_id]}, doors: {name: opening_id}}`` of what staging said, as far as the kept graph bears it out. A name
    answered twice in two ways, or with nothing, has no link."""
    out: dict[str, dict[str, Any]] = {ROOMS: {}, DOORS: {}}
    if not graph:
        return out
    scene = sg._scene(graph)
    zones, openings = sg._zones(scene), sg._openings(scene)
    ways = {w.id: w for w in rc4_doorway_path.ways(openings)}
    answers: dict[tuple[str, str], list[list[str]]] = {}
    for x in said or []:
        if isinstance(x, dict) and isinstance(x.get("ids"), list) and str(x.get("kind")) in ("room", "door"):
            ids = list(dict.fromkeys(i for i in x["ids"] if isinstance(i, str) and i))
            answers.setdefault((ROOMS if x["kind"] == "room" else DOORS, str(x.get("name") or "").strip()), []).append(ids)
    for (kind, name), given in answers.items():
        if name not in names.get(kind, []) or any(sorted(g) != sorted(given[0]) for g in given) or not given[0]:
            continue
        ids = given[0]
        if kind == ROOMS and all(i in zones and by_words(name, i, zones, openings) is not False for i in ids):
            out[ROOMS][name] = ids
        elif kind == DOORS and len(ids) == 1 and ids[0] in ways and words.means(words.kinds(name), ways[ids[0]].name):
            out[DOORS][name] = ids[0]
    if len(out[ROOMS]) > 1 and len(zones) > 1 and all(set(ids) == set(zones) for ids in out[ROOMS].values()):
        out[ROOMS] = {}
    return out


def of_graph(direction_doc: dict[str, Any] | None, graph: dict[str, Any]) -> dict[str, dict[str, Any]] | None:
    """The links kept beside this scene's graph; None for a scene staged without them."""
    entry = ((direction_doc or {}).get("sceneGraphs") or {}).get(str(sg._scene(graph).get("scene_id")))
    return (entry or {}).get(KEY)
