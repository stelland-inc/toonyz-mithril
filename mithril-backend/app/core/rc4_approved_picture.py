"""The first picture of a shot as it was approved in Step 4 (spatial ownership, stage 5; ``rc4_picture_from_approved_enabled``, off).

Staging and Direction were compared and a person settled what differed; then Step 5 read Direction's sentences once more and moved
people by them. Of 123 stored shots that changed 15, six of them wrongly: "Priya is not in the picture" put her in its middle.
``of_shot`` takes the same facts from what was approved instead:

- who is in the picture: whom staging has in the shot's frame, without those Direction's data has come in later, or staging has not
  there yet. Who is just coming in (``timing`` "under_way") and seen is in it, where staging has them arrive;
- where they are: staging's zone, and the doorway they stand in. A zone whose name only sounds like a doorway is none;
- on which side and how near: staging's, and Direction's where the two are one step apart (they frame one picture; owner, 2026-12-28).
  Two steps apart is a question of Step 4, and what is approved there is staging's;
- the doors, who touches whom or what thing of the place, and in which room the camera stands (Direction's own data; the owner's ``viewpoints`` win over it).

``on_the_graphs`` puts them on the loaded Direction (never stored), so every reader of the scene sees them. ``differs`` compares a
plan with them before anything is paid. A shot without Direction's data or without a staging of its own has no such picture: it is drawn
as before, and says so.

What this cannot vouch for: which way somebody faces and what they hold were never compared; the sentences themselves are sent as they
are, and nothing here reads them.

Pure: no I/O, no settings, no model call.
"""

from __future__ import annotations

import math
import re
from typing import Any

from app.core import rc3_first_picture as first
from app.core import rc3_scene_graph as sg
from app.core import rc3_step4_words
from app.core import rc4_direction_positions as positions
from app.core import rc4_intent_mismatch as compared
from app.core import rc4_position_names

KEY = first.PICTURES  # on the loaded Direction: {shot_id: ``of_shot``}
NO_DATA, NO_STAGING, NO_PLAN = "no_position_data", "no_current_staging", "no_place_plan"

MISSING, NOT_IN_IT, ROOM, FAR, DOORWAY, IN_NO_DOORWAY, DOOR, SWAPPED, SIDE, PARTLY, UNPLANNED, TOUCH, NOT_SHOWN, THING_LEFT_OUT, THING_ALONE = (
    "person_missing", "person_not_in_it", "wrong_room", "far_from_spot", "not_in_doorway", "in_a_doorway", "door_state", "sides_swapped",
    "one_step_aside", "partly_missing", "cannot_be_planned", "not_touching", "not_shown", "thing_left_out", "thing_alone")
#: what no wording can put right: the picture would show another moment than the approved one
HOLDS = frozenset({MISSING, NOT_IN_IT, ROOM, FAR, DOORWAY, IN_NO_DOORWAY, DOOR, SWAPPED, UNPLANNED, NOT_SHOWN})
_SIDES = ("left", "center", "right")


def enabled(settings: Any) -> bool:
    """Only where the positions were compared, answered and approved (stage 4A), and a place plan draws them."""
    from app.core import rc4_position_review, rc4_shot_agreement

    return bool(settings.rc4_picture_from_approved_enabled and rc4_position_review.on() and rc4_shot_agreement.enabled(settings))


def _fact(facts: list[dict[str, Any]], what: str, who: str) -> dict[str, Any]:
    return next((f for f in facts if f["what"] == what and f["when"] == compared.START and f["who"] == who), {})


def of_shot(direction_doc: dict[str, Any] | None, shot_id: str) -> dict[str, Any] | None:
    """``{people: {id: {zone, doorway, posture, postureSure, side, depth, partly}}, later, hidden, doors, halfOpen, touching, both,
    camera, cameraTold, atCut}`` of the shot's first picture, from the Direction as it is stored: nobody's edit of its words since,
    which would leave its data without the words it is of (``rc4_direction_positions.of_shot``). None without either side."""
    data, graph = positions.of_shot(direction_doc, shot_id), sg._current_graph_with(direction_doc, shot_id)
    if data is None or graph is None:
        return None
    facts = compared.of_shot(direction_doc, shot_id)
    if facts is None:
        return None
    scene = sg._scene(graph)
    index = next(k for k, s in enumerate(scene["shots"]) if str(s.get("shot_id")) == shot_id)
    states = compared.walked(sg.up_to_shot(graph, index))
    staged, state = scene["shots"][index], states[index]
    zones, openings, plan = sg._zones(scene), sg._openings(scene), data["plan"]
    names, there = rc4_position_names.of_graph(direction_doc, graph), compared._present(state)
    told = {p["who"]: p for p in data[compared.START]["people"]}
    held = compared._held_back(direction_doc, scene, shot_id)
    begun = compared._begun(staged, there, openings, held) if first.was_asked(scene) else {}
    people: dict[str, dict[str, Any]] = {}
    later, hidden, at_cut = [], [], []

    def under_way(what: str, who: str) -> bool:
        return _fact(facts, what, who).get("why") == compared.UNDER_WAY

    def doorway(p: dict[str, Any], c: dict[str, Any], who: str) -> str | None:
        """Staging's; else Direction's, where the two were found to say the same doorway."""
        if c.get(first.DOORWAY) or not p.get("doorway"):
            return c.get(first.DOORWAY)
        way = compared._way(p["doorway"], openings, plan, names)
        return way.id if way and (_fact(facts, compared.PLACE, who).get("status") == compared.AGREE
                                  or way.id in begun.get((first.DOORWAY, who), set())) else None

    for i in staged.get("in_frame") or []:
        who, c = str(i.get("entity_id")), there.get(str(i.get("entity_id")))
        if who in people or who in later or who not in (state.get("characters") or {}):
            continue
        p, arrives = told.get(who) or {}, None
        if c is None and under_way(compared.IN_PICTURE, who) or (
                c is not None and p.get("doorway") is None and under_way(compared.PLACE, who)):
            arrives = _event_of(staged, who, held)
        if c is None and arrives is None or p.get("seen") == "later":
            later.append(who)
            continue
        if (c or {}).get("unseenBehind"):
            hidden.append(who)
            continue
        if arrives is not None:
            at_cut.append(arrives)
            # where they arrive; the doorway they come from is behind them
            c = {**(c or (state["characters"][who])), "zone": staged["events"][arrives].get("to") or (c or {}).get("zone"), first.DOORWAY: None}

        def framed(what: str, key: str, own: str, who: str = who, p: dict[str, Any] = p, i: dict[str, Any] = i) -> Any:
            near = _fact(facts, what, who).get("why") == compared.NEAR or i.get(own) is None
            return p[key] if near and p.get(key) else i.get(own)
        people[who] = {"zone": c["zone"], "doorway": doorway(p, c, who), "posture": c.get("posture"),
                       "postureSure": _fact(facts, compared.POSTURE, who).get("status") == compared.AGREE and not under_way(compared.POSTURE, who),
                       "side": framed(compared.SIDE, "side", "screen"), "depth": framed(compared.DEPTH, "depth", "depth"),
                       "partly": p.get("seen") == "partly", "sure": p.get("seen") == "yes"}
    doors = {str(k): str(v or "") for k, v in (state.get("openings") or {}).items()}
    wide = {door for door, said in compared._told_doors(data[compared.START]["doors"], openings, plan, names).items() if said == "open"}
    camera_told = "camera_place" in data[compared.START]
    return {
        "people": people, "later": later, "hidden": hidden, "atCut": at_cut, "doors": doors,
        # staging has one word for a door part open: half open, not a narrow gap, where Direction has it open, somebody stands in it, or
        # the picture is of people on both sides of it
        "halfOpen": sorted(d for d, s in doors.items() if s == "ajar" and (d in wide or any(q["doorway"] == d for q in people.values())
                                                                          or on_both_sides(people, openings.get(d), plan))),
        "touching": sorted({tuple(sorted((str(c.get("entity_id")), str(c.get("with"))))) for c in staged.get(first.CONTACTS) or []
                            if c.get("entity_id") in people and c.get("with") in people and c["entity_id"] != c["with"]}),
        "holding": {who: held_things for who in people if (held_things := _things_of(staged, who, state))},
        "stayedAt": {who: key for who in people if (key := _stayed_at(scene["shots"], states, index, who, people[who]["zone"]))},
        "restingOn": _resting(scene, index, state, {*people, *later, *hidden}, {p["zone"] for p in people.values() if p["posture"] in ("lying", "sitting")}),
        "both": sum(q["sure"] for q in people.values()) > 1,
        "cameraTold": camera_told, "cameraPlace": str(data[compared.START].get("camera_place") or "") or None if camera_told else None,
        "carried": sorted({said for p in (state.get("props") or {}).values() if str(p.get("holder")) in people and (said := str(p.get("description") or "").strip())}),
        "camera": _camera_zone(data[compared.START].get("camera_place"), people, doors, openings, zones, plan, names) if camera_told else None}


def _things_of(staged: dict[str, Any], who: str, state: dict[str, Any]) -> list[dict[str, str]]:
    """``[{"id", "how"}]`` of what somebody touches in a staged first picture that is no person: a thing of the place, or a door."""
    return [{"id": str(c["with"]), "how": "" if sg._ID_LIKE.search(str(c.get("how") or "")) else str(c.get("how") or "").strip()}
            for c in staged.get(first.CONTACTS) or [] if str(c.get("entity_id")) == who and c.get("with")
            and c["with"] not in (state.get("characters") or {})]


def _begun(shot: dict[str, Any], begun: bool) -> list[dict[str, Any]]:
    """The staged acts of a shot its first picture shows already (done, or under way), or those that end after it: one under way is both."""
    return [e for e in shot.get("events") or [] if (e.get(first.AT_CUT) is not True if not begun else
                                                    e.get(first.AT_CUT) is True or e.get(first.TIMING) == first.UNDER_WAY)]


def _stayed_at(shots: list[dict[str, Any]], states: list[dict[str, Any]], index: int, who: str, zone: Any) -> list[str]:
    """What somebody touched in an earlier picture of the scene, while staging has them go nowhere since (``zone``: where they are now):
    they stand there still, and are not a few metres off in the next picture."""
    def goes(events: list[dict[str, Any]]) -> bool:
        return any(str(e.get("actor")) == who and e.get("to") for e in events)

    since = _begun(shots[index], True)
    for k in range(index - 1, -1, -1):
        if goes(since) or goes(_begun(shots[k], False)) or ((states[k].get("characters") or {}).get(who) or {}).get("zone") != zone:
            return []
        if things := _things_of(shots[k], who, states[k]):
            return [t["id"] for t in things]
        since = _begun(shots[k], True)
    return []


def _resting(scene: dict[str, Any], index: int, state: dict[str, Any], told: set[str], used: set[Any]) -> dict[str, list[str]]:
    """``{thing: [who]}``: the things somebody who is there, but not in this picture, lies, sits or kneels at. A contact is staged only
    for the pictures they are in, so it is the one of the last of those, and it holds while nothing has been staged of them or of that
    thing since. Somebody on their feet may have let go; and where somebody of this picture lies or sits too (``used``), it may be under them."""
    out: dict[str, list[str]] = {}
    shots = scene["shots"]
    for who, c in compared._present(state).items():
        if who in told or str(c.get("posture") or "standing") == "standing" or c.get("zone") in used:
            continue
        last = next((k for k in range(index - 1, -1, -1) if who in {str(i.get("entity_id")) for i in shots[k].get("in_frame") or []}), None)
        if last is None:
            continue
        since = [*_begun(shots[last], False), *(e for k in range(last + 1, index) for e in shots[k].get("events") or []), *_begun(shots[index], True)]
        for thing in _things_of(shots[last], who, state):
            if not any({who, thing["id"]} & {str(e.get("actor")), str(e.get("target"))} for e in since):
                out.setdefault(thing["id"], []).append(who)
    return out


def on_both_sides(people: dict[str, dict[str, Any]], opening: dict[str, Any] | None, plan: dict[str, Any] | None = None) -> bool:
    """Whether the picture is of somebody on either side of this door."""
    rooms = (plan or {}).get("rooms") or {}
    ends = [str(z) for z in (opening or {}).get("between") or []]

    def side(zone: str, end: str, other: str) -> bool:
        return zone == end or bool(rooms.get(zone) and rooms.get(zone) == rooms.get(end) != rooms.get(other))
    return len(ends) == 2 and all(any(side(str(p["zone"]), a, b) for p in people.values()) for a, b in (ends, ends[::-1]))


def _event_of(staged: dict[str, Any], who: str, held: frozenset[int]) -> int | None:
    """The staged act under way by which somebody comes to be where Direction has them."""
    return next((k for k, e in enumerate(staged.get("events") or []) if k not in held and isinstance(e, dict) and e.get("actor") == who
                 and e.get("to") and e.get(first.TIMING) == first.UNDER_WAY and e.get("verb") in ("enter", "appear", "move", "cross")), None)


def _camera_zone(said: Any, people: dict[str, dict[str, Any]], doors: dict[str, str], openings: dict[str, Any], zones: dict[str, Any],
                 plan: dict[str, Any] | None, names: dict[str, Any] | None) -> str | None:
    """The zone on the camera's side of the one open door that has somebody beyond it: only there does the side decide what is seen."""
    if not said:
        return None
    found = set()
    for key, state in doors.items():
        between = [str(z) for z in (openings.get(key) or {}).get("between") or []]
        if len(between) != 2 or state not in ("open", "ajar"):
            continue
        here = [compared._room({"place": said}, z, zones, openings, plan, names)[0] == compared.AGREE for z in between]
        if here[0] != here[1]:
            mine, other = between if here[0] else between[::-1]
            room = (plan or {}).get("rooms") or {}
            if any(p["zone"] == other or (room.get(other) and room.get(str(p["zone"])) == room[other]) for p in people.values()):
                found.add(mine)
    return found.pop() if len(found) == 1 else None


def of_direction(direction_doc: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """``{shot_id: of_shot}`` for every shot that has one."""
    out = {}
    for shot in ((direction_doc or {}).get("direction") or {}).get("shots") or []:
        shot_id = str(shot.get("shot_id") or "")
        if picture := of_shot(direction_doc, shot_id):
            out[shot_id] = picture
    return out


def of(direction_doc: dict[str, Any] | None, shot_id: str) -> dict[str, Any] | None:
    """The approved picture the loaded Direction carries for this shot, or None."""
    return ((direction_doc or {}).get(KEY) or {}).get(shot_id)


def why_not(direction_doc: dict[str, Any] | None, shot_id: str) -> str:
    """Why a shot has none."""
    return NO_DATA if positions.of_shot(direction_doc, shot_id) is None else NO_STAGING


# --- on the loaded Direction ------------------------------------------------------------------------------------------


def staged_as(staged: dict[str, Any], picture: dict[str, Any]) -> dict[str, Any]:
    """The staged shot with the approved sides and depths. Everybody of the shot stays in its frame (``opened`` takes out who
    comes later): the approvals of Step 3 are asked for all of them."""
    people = picture["people"]
    frame = [{**i, "screen": q["side"], "depth": q["depth"]} if (q := people.get(str(i.get("entity_id")))) else i
             for i in staged.get("in_frame") or []]
    out = {**staged, "in_frame": frame} if frame != list(staged.get("in_frame") or []) else staged
    return {**out, "camera": {**(staged.get("camera") or {}), "both": True}} if picture["both"] else out


def opened(direction_doc: dict[str, Any]) -> dict[str, Any]:
    """The loaded Direction whose shots open on their approved first pictures: without who comes in later, and with who is
    just coming in where they arrive. For the picture and its plan only; what happens in the shot is read from the other."""
    pictures = direction_doc.get(KEY) or {}
    graphs = dict(direction_doc.get("sceneGraphs") or {})
    changed = False
    for key, entry in graphs.items():
        graph = (entry or {}).get("graph")
        shots = sg._scene(graph).get("shots") if graph else None
        if not shots:
            continue
        new = [_opened(s, p) if (p := pictures.get(str(s.get("shot_id")))) else s for s in shots]
        if any((pictures.get(str(s.get("shot_id"))) or {}).get("atCut") for s in shots):
            new = _in_order(graph, shots, new)
        if any(a is not b for a, b in zip(new, shots, strict=True)):
            graphs[key], changed = {**entry, "graph": {**graph, "scene": {**sg._scene(graph), "shots": new}}}, True
    return {**direction_doc, "sceneGraphs": graphs} if changed else direction_doc


def _in_order(graph: dict[str, Any], shots: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``new`` without the acts moved to a shot's cut where that would leave the scene another way than it was staged: the shots after it
    open where it ends, and theirs are approved too. The shot itself is then held where its first picture is another (``differs``)."""
    def ends(of: list[dict[str, Any]]) -> list[Any]:
        states = sg.walk({**graph, "scene": {**sg._scene(graph), "shots": of}})[0]
        return [({w: (c.get("present"), c.get("zone"), c.get("posture"), c.get(first.DOORWAY)) for w, c in (s.get("characters") or {}).items()},
                 s.get("openings"), {o: (v or {}).get("blockedBy") for o, v in (s.get("openingsV2") or {}).items()},
                 {p: (v or {}).get("holder") for p, v in (s.get("props") or {}).items()}) for s in states]
    was, out = ends(shots), list(new)
    for k, (a, b) in enumerate(zip(shots, new, strict=True)):
        if a.get("events") == b.get("events"):
            continue
        try:
            same = ends([*shots[:k], b, *shots[k + 1:]])[k + 1:] == was[k + 1:]
        except Exception:  # noqa: BLE001 - an order nobody can walk is not taken
            same = False
        if not same:
            out[k] = {**b, "events": a.get("events") or []}
    return out


def _opened(staged: dict[str, Any], picture: dict[str, Any]) -> dict[str, Any]:
    if not picture["later"] and not picture["atCut"]:
        return staged
    frame = [i for i in staged.get("in_frame") or [] if str(i.get("entity_id")) not in picture["later"]]
    camera = dict(staged.get("camera") or {})
    if camera.get("toward") in picture["later"]:  # as ``rc4_shot_agreement``: a shot's subject counts as seen, so they came back as it
        zones = {p["zone"] for p in picture["people"].values()}
        camera["toward"] = next(iter(zones)) if len(zones) == 1 else next(iter(picture["people"]), None)
    # what has happened in the first picture comes before everything that has not: only the leading acts are taken as done
    was = list(staged.get("events") or [])
    head = next((k for k, e in enumerate(was) if e.get("verb") != "reblock" and e.get(first.AT_CUT) is not True), len(was))
    done = [k for k in picture["atCut"] if k >= head]
    events = [*was[:head], *({**was[k], first.AT_CUT: True} for k in done), *(e for k, e in enumerate(was) if k >= head and k not in done)]
    return {**staged, "in_frame": frame, "camera": camera, "events": events}


# --- the things of the place ------------------------------------------------------------------------------------------


def stands_at(picture: dict[str, Any], record: dict[str, Any]) -> dict[str, str]:
    """``{who: the thing of the place they are to stand at}``: the first one staging has them touch, or the one they are still at."""
    things = {str(o["objectId"]) for o in record.get("objects") or []}
    return {who: key for who, p in picture["people"].items() if p["doorway"] is None and p["posture"] != "lying"
            and (key := next((k for k in [*(t["id"] for t in picture["holding"].get(who) or []), *(picture["stayedAt"].get(who) or [])] if k in things), None))}


def held_things(picture: dict[str, Any]) -> set[str]:
    """What somebody of the picture touches, of the place or not."""
    return {t["id"] for things in picture["holding"].values() for t in things}


def without_alone(record: dict[str, Any], picture: dict[str, Any], named: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """``record`` with the things marked that this picture is not to show: somebody rests on them who is not in it, and a rack that had
    pinned a man was drawn with nobody under it (paid test 5D, 2026-12-28). Not what the first picture's own words name (``named``:
    ``rc3_step4_words.named``) or somebody in it touches: that is shown, and said (``differs``)."""
    from app.core import rc3_world_model as wm  # noqa: PLC0415 - as ``enabled``

    theirs = held_things(picture) | {k for keys in picture["stayedAt"].values() for k in keys}
    gone = {k for k in picture["restingOn"] if k not in theirs and not (named.get(k) or {}).get("first")}
    if not gone & {str(o["objectId"]) for o in record.get("objects") or []}:
        return record
    return {**record, "objects": [{**o, wm.LEFT_OUT: True} if str(o["objectId"]) in gone else o for o in record["objects"]]}


def without_hidden(record: dict[str, Any], direction_doc: dict[str, Any], shot_id: str, picture: dict[str, Any]) -> dict[str, Any]:
    """``record`` with the things marked that this very shot brings to light (``rc3_step4_words.comes_to_light``): the stolen rice stood in
    plain sight in the picture that opens the shot in which it is found (paid test 5D-4, 2026-12-29). Not what somebody in it touches."""
    from app.core import rc3_world_model as wm  # noqa: PLC0415 - as ``enabled``

    theirs = held_things(picture) | {k for keys in picture["stayedAt"].values() for k in keys}
    hidden = (rc3_step4_words.comes_to_light((direction_doc or {}).get("direction"), shot_id, record) - theirs) & {str(o["objectId"]) for o in record.get("objects") or []}
    return {**record, "objects": [{**o, wm.LEFT_OUT: True} if str(o["objectId"]) in hidden else o for o in record["objects"]]} if hidden else record


_SMALL = {"a", "an", "the", "of", "with", "and", "in", "on", "to", "its", "his", "her", "their"}


def without_carried(record: dict[str, Any], picture: dict[str, Any]) -> dict[str, Any]:
    """``record`` with the thing marked that somebody of the picture has with them: the back-carrier on his shoulders stood under the
    willow too (free replay ko_b S02_SH06, 2026-12-29). Only where one thing of the place, and no more, may be the carried one."""
    from app.core import rc3_world_model as wm  # noqa: PLC0415 - as ``enabled``
    from app.core import rc4_clip_story  # noqa: PLC0415 - it reads this module

    def of(name: str) -> set[str]:
        return {w for w in re.findall(r"\w+", name.lower()) if w not in _SMALL}

    def it(label: str, said: str) -> bool:  # every word of the place's name for it, and more than a bare "bed": a "doll bed" is no bed (review M1)
        a, b = of(label), of(said)
        return bool(a) and (a == b or (len(a) > 1 and a <= b and rc4_clip_story.same_thing(label, said)))
    gone = set()
    for said in picture["carried"]:
        same = [str(o["objectId"]) for o in record.get("objects") or [] if o.get("label") and not o.get("doorOf") and it(str(o["label"]), said)]
        gone |= set(same) if len(same) == 1 else set()
    return {**record, "objects": [{**o, wm.LEFT_OUT: True} if str(o["objectId"]) in gone else o for o in record["objects"]]} if gone else record


def whole(record: dict[str, Any]) -> dict[str, Any]:
    """``record`` without the marks of one shot's picture (``without_alone``): for another shot's."""
    from app.core import rc3_world_model as wm  # noqa: PLC0415 - as ``enabled``

    if not any(o.get(wm.LEFT_OUT) for o in record.get("objects") or []):
        return record
    return {**record, "objects": [{k: v for k, v in o.items() if k != wm.LEFT_OUT} for o in record["objects"]]}


def contacts(picture: dict[str, Any], names: dict[str, str]) -> list[dict[str, str]]:
    """``[{"name", "id", "how"}]`` for the request: what everybody in the picture touches of the place."""
    return [{"name": names.get(who) or who, **t} for who, things in picture["holding"].items() for t in things]


# --- before anything is paid ------------------------------------------------------------------------------------------


def differs(picture: dict[str, Any], plan: dict[str, Any] | None, record: dict[str, Any], inputs: dict[str, Any] | None,
            spec: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """``[{code, hold, who | door, approved, planned}]``: where the plan, and the list of people the request is written from (``spec``),
    would show something else than was approved. Measured on where the plan really put everybody, never on what it says of itself. One step
    aside in the frame is recorded and holds nothing: Step 4 has no answer for it."""
    from app.core import rc3_world_model as wm  # noqa: PLC0415 - as ``enabled``

    out: list[dict[str, Any]] = []

    def add(code: str, **what: Any) -> None:
        out.append({"code": code, "hold": code in HOLDS, **{k: v for k, v in what.items() if v is not None}})
    if not plan or not plan.get("camera") or not inputs:
        add(UNPLANNED, reason=(plan or {}).get("reason") or ((plan or {}).get("trace") or {}).get("reason"))
        return out
    placed, by_zones, people = plan.get("placed") or {}, wm.doors_by_zones(record, inputs), picture["people"]
    # where the approved picture has them, not where the scene that was planned has them now: a zone is found by its label too, so the
    # label of another zone goes
    given = {str(q.get("entityId")): q for q in inputs.get("people") or []}
    spots = wm.place_people(record, [{**q, "zone": p["zone"], "posture": p["posture"], "zoneLabel": q.get("zoneLabel") if q.get("zone") == p["zone"] else None}
                                     if (p := people.get(who)) else q for who, q in given.items()])[0]
    # ... or beside the thing staging has them touch
    used = plan.get("atThings") or {}
    at_things = {w: k for w, k in stands_at(picture, record).items() if w in spots and (used.get("things") or {}).get(w) == k}
    beside = [wm.at_their_things(record, spots, at_things, plan.get("doors") or {}, n, used.get("was"))[0] for n in range(used.get("sides") or 0)]
    joined = {frozenset(map(str, pair)) for pair in plan.get("pairs") or picture["touching"]} if plan.get("together") else set()
    hugging = {who for pair in joined for who in pair}
    target = (inputs.get("camera") or {}).get("toward")
    shown = {str(it["id"]): it for it in plan["view"]["items"] if it["kind"] == "person"}
    asked = {str(c.get("entityId")) for c in spec.get("visibleCast") or []} if spec else set(shown)
    stopping = {str(w) for w in (inputs.get("blockers") or {}).values()} | {str(w) for w in (inputs.get("stops") or {}).values()}
    alone = len(asked) == 1 and str((inputs.get("camera") or {}).get("size") or "").upper() in sg._CLOSE_UP

    def opening(key: Any) -> dict[str, Any] | None:
        return wm._opening_for(record, key) or wm._opening_for(record, by_zones.get(key))
    for who, p in people.items():
        at = placed.get(who)
        if at is None or who not in shown or who not in asked:
            # a close-up of somebody else has them at its edge or beyond it, by its size; and "partly in the picture" promises no more
            add(PARTLY if p["partly"] or (alone and who not in asked and who != target) else NOT_SHOWN if at is not None and who in asked
                else MISSING, who=who)
        if at is None:
            continue
        there, spot = wm.doorway_of(record, at), spots.get(who)
        if p["doorway"]:
            door = opening(p["doorway"])
            if door is None or not wm.stands_in(record, at, door["openingId"]):
                add(DOORWAY, who=who, door=(door or {}).get("openingId") or p["doorway"])
        elif spot is None:
            add(FAR, who=who)  # the place has no spot for where they were approved
        elif spot["room"] != at["room"]:
            add(ROOM, who=who, approved=spot["room"], planned=at["room"])
        elif who in stopping:
            pass  # a foot in the gap: staging has them at that door
        elif there and there != wm.doorway_of(record, spot) and who not in hugging:
            add(IN_NO_DOORWAY, who=who, door=there)
        elif (far := min(_apart(record, at, way[who], [way[o] for pair in joined if who in pair for o in pair - {who} if o in way])
                          for way in (spots, *beside))) > wm.APPROVED_REACH + 0.01:
            add(FAR, who=who, metres=round(far, 2))
        if who in shown and p["side"] in _SIDES:
            now = wm._screen_word(shown[who]["box"]["uc"])
            if now != p["side"]:  # two who hold each other turn as one: told, and nothing is held for it
                add(SIDE if "center" in (now, p["side"]) or who in hugging else SWAPPED, who=who, approved=p["side"], planned=now)
    for who in sorted((set(shown) | asked) - set(people)):
        add(NOT_IN_IT, who=who)
    for key, state in picture["doors"].items():
        o = opening(key)
        if o is not None and o.get("kind") == "door" and wm.door_state(state) != (now := (plan.get("doors") or {}).get(o["openingId"])):
            add(DOOR, door=o["openingId"], approved=wm.door_state(state), planned=now)
    for pair in [p for p in picture["touching"] if frozenset(p) not in joined][:None if joined else 1]:
        add(TOUCH, who=pair[0])
    if picture["restingOn"]:
        there = {str(it["id"]) for it in wm.view(whole(record), wm.pose_of(plan["camera"]), placed, plan.get("doors") or {}, plan.get("aspect") or 16 / 9)["items"]}
        for o in record.get("objects") or []:
            if (key := str(o["objectId"])) in picture["restingOn"] and key in there:
                add(THING_LEFT_OUT if o.get(wm.LEFT_OUT) else THING_ALONE, who=picture["restingOn"][key][0], thingName=str(o.get("label") or ""))
    return out


def _apart(record: dict[str, Any], at: dict[str, Any], spot: dict[str, Any], partners: list[dict[str, Any]]) -> float:
    """How far somebody is from their approved spot; for two who hold each other, from the way between their two spots, or from the
    doorway between their rooms, where they meet (``wm.held_close``)."""
    from app.core import rc3_world_model as wm  # noqa: PLC0415 - as above

    here, own = (at["x"], at["y"]), (spot["x"], spot["y"])
    doors = [o["span"] for o in record.get("openings") or [] for q in partners
             if q["room"] != spot["room"] and o.get("span") and set(o.get("rooms") or []) == {q["room"], spot["room"]}]
    return min([math.dist(here, own), *(wm._point_segment(here, own, (q["x"], q["y"])) for q in partners),
                *(wm._point_segment(here, *(tuple(p) for p in span)) for span in doors)])


def called(direction_doc: dict[str, Any], shot_id: str, record: dict[str, Any]) -> dict[str, str]:
    """``{ID: name}`` of the people and the doors a finding may name."""
    return {**{str(o["openingId"]): str(o.get("label") or "door") for o in record.get("openings") or []}, **sg.names_for_shot(direction_doc, shot_id)}


def held(found: list[dict[str, Any]]) -> bool:
    return any(f["hold"] for f in found)


AS_APPROVED, HELD, NOT_USED = "as_approved", "held", "not_used"  # the frame's ``approvedPicture``
FAULT = "APPROVED_POSITIONS_FAULT"  # the plan could not be worked out: nobody's position is wrong
FAULT_MESSAGE = f"{FAULT}: a technical fault kept this picture from being laid out as approved. The picture was not drawn. Draw it again."


def faulty(plan: dict[str, Any] | None) -> bool:
    """Whether a plan is missing by a fault of the app's or of the network's, not by where anybody stands."""
    return str((plan or {}).get("reason") or ((plan or {}).get("trace") or {}).get("reason") or "") == "WORLD_ERROR"


def kept(status: str, *, why: str | None = None, found: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """The frame's ``approvedPicture``, whole: a stored one is merged key by key, and nothing of an earlier picture may stay in it."""
    return {"status": status, "why": why, "found": found, "imageKey": None}


HOLD = "APPROVED_POSITIONS"  # leads a held frame's message; the page words what follows from ``differs``
_SAID = {
    MISSING: "{who} would not be in the picture", NOT_IN_IT: "{who} would be in the picture and should not be",
    ROOM: "{who} would stand in another room", FAR: "{who} would stand far from the approved spot",
    DOORWAY: "{who} would not stand in the approved doorway", IN_NO_DOORWAY: "{who} would stand in a doorway",
    DOOR: "{door} would be {planned} and not {approved}", SWAPPED: "{who} would be on the {planned} of the picture and not on the {approved}",
    NOT_SHOWN: "the camera of this shot cannot show {who} from here",
    UNPLANNED: "the approved positions could not be laid out in the approved place"}


def message(found: list[dict[str, Any]], names: dict[str, str]) -> str | None:
    """What holds the drawing, in one sentence for each; None when nothing does."""
    said = list(dict.fromkeys(_SAID[f["code"]].format(**{"approved": "", "planned": "", **f, "who": names.get(f.get("who") or "") or "somebody",
                                                         "door": names.get(f.get("door") or "") or "the door"}) for f in found if f["hold"]))
    return f"{HOLD}: {'; '.join(said)}. The picture was not drawn. Check the positions of this shot in Step 4." if said else None


def named(found: list[dict[str, Any]], names: dict[str, str]) -> list[dict[str, Any]]:
    """``found`` with the names the page shows."""
    return [{**f, **({"whoName": names.get(f["who"]) or ""} if f.get("who") else {}),
             **({"doorName": names.get(f["door"]) or ""} if f.get("door") else {})} for f in found]


# --- the request and the check of the picture ---------------------------------------------------------------------------


def doors_by_name(direction_doc: dict[str, Any] | None, shot_id: str, record: dict[str, Any]) -> dict[str, str]:
    """``{how staging describes a door: its name in the place}``: "facing wooden front door giving onto the wet lane, opening inward into the
    Map Workshop" was cut at its comma, so somebody stood there "opening inward into the Map Workshop", and nobody could be told to look at
    the "lane door" the picture has (paid test 5D-4, 2026-12-29)."""
    from app.core import rc3_scene_graph as sg  # noqa: PLC0415 - as above
    from app.core import rc3_world_model as wm  # noqa: PLC0415 - as above

    graph = sg._current_graph_with(direction_doc, shot_id)
    out: dict[str, str] = {}
    called: dict[str, set[str]] = {}
    for o in ((sg._scene(graph).get("geography") or {}).get("openings") or []) if graph is not None else []:
        said = str(o.get("description") or "").strip().rstrip(".")
        label = str((wm._opening_for(record, o.get("opening_id")) or {}).get("label") or "").strip()
        called.setdefault(said.lower(), set()).add(label)
        if said and label and said != label:
            out[said] = label
    return {said: label for said, label in out.items() if len(called[said.lower()]) == 1}  # "wooden door" for two doors names neither


def wins(picture: dict[str, Any], names: dict[str, str]) -> str:
    """On what Direction's own words win, in a request whose places and doors are approved data."""
    loose = [names.get(who) or who for who, p in picture["people"].items() if not p["postureSure"]]
    return "on expression, hands, touch and what has become of a thing (cut loose, spilled, broken, lit)" + (f", and on the pose of {' and '.join(loose)}," if loose else "") + \
        " it wins; who is in the picture, where they stand and how the doors are is said above and below, and that wins"


_POSED = {"standing": ("standing", "Draw {name} standing."), "sitting": ("sitting", "Draw {name} sitting."), "seated": ("sitting", "Draw {name} sitting."),
          "kneeling": ("kneeling", "Draw {name} kneeling."), "crouching": ("crouching", "Draw {name} crouching."),
          "lying": ("lying down", "Draw {name} lying down.")}
_WHOLE = frozenset({"MS", "MLS", "LS", "WS", "ELS"})  # sizes that show how somebody stands or sits


def questions(picture: dict[str, Any], plan: dict[str, Any], record: dict[str, Any], names: dict[str, str], size: Any = None) -> list[dict[str, Any]]:
    """What the check of the drawn picture is asked besides: the doorway somebody stands in, how each door in view is, and a pose the two
    sides agreed on. Shown to the person when it differs; none of them has the picture drawn again by itself."""
    from app.core import rc3_world_model as wm  # noqa: PLC0415 - as above

    out: list[dict[str, Any]] = []

    def ask(question: str, correction: str) -> None:
        out.append({"kind": "approved", "severity": "soft", "question": question, "expect": "yes", "correction": correction})
    entered = wm.in_doorway(record, plan)
    shown = {str(it["id"]): it for it in plan["view"]["items"]}
    for who, key in (plan.get("inDoorways") or {}).items():
        if who in shown and not entered:
            name, door = names.get(who) or plan["placed"][who]["name"], (wm._opening_for(record, key) or {}).get("label") or "door"
            ask(f"Is {name} standing right in the doorway of the {door}, neither in front of it nor in the room behind it?",
                f"Put {name} right in the doorway of the {door}.")
    for key, it in shown.items():
        o = wm._opening_for(record, key) if it["kind"] == "opening" and it["box"]["area"] >= 0.02 and not entered else None
        if not o or o.get("kind") != "door":
            continue
        state = (plan.get("doors") or {}).get(o["openingId"])
        how = {"open": "open", "ajar": "partly open, neither shut nor wide open", "closed": "shut"}.get(state or "")
        if how:
            ask(f"Is the {o.get('label') or 'door'} {how}?", f"Draw the {o.get('label') or 'door'} {how}.")
    if str(size or "").upper() in _WHOLE:
        for who, p in picture["people"].items():
            if p["postureSure"] and who in shown and (pose := _POSED.get(str(p["posture"] or ""))):
                name = names.get(who) or plan["placed"][who]["name"]
                ask(f"Is {name} {pose[0]}?", pose[1].format(name=name))
    of = {str(o.get("objectId") or o.get("openingId")): str(o.get("label") or "") for o in [*(record.get("objects") or []), *(record.get("openings") or [])]}
    at: dict[str, list[str]] = {}
    for who, things in picture["holding"].items():
        for label in dict.fromkeys(of.get(t["id"]) or "" for t in things):
            if who in shown and label and list(of.values()).count(label) == 1:
                at.setdefault(label, []).append(names.get(who) or plan["placed"][who]["name"])
    for label, whom in at.items():  # a second wheel stood on the wall behind her (paid test 5D, 2026-12-28)
        ask(f"Is there no more than one {label} in the picture?", f"Draw the {label} once, at {' and '.join(whom)}, and nowhere else.")
    return out
