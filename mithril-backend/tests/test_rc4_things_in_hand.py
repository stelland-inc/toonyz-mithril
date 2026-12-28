"""Spatial ownership, stage 5: what the approved first picture says about the things of the place (paid test 5D, 2026-12-28). Somebody
who touches a thing stands at it and the request never says "leave it out"; a thing somebody outside the picture still lies on is not
drawn alone. Only with ``rc4_picture_from_approved_enabled``. Invented places. Offline and $0."""

from __future__ import annotations

import copy
import math

import pytest

from app.core import rc3_frame_prompt as fp
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2, rc3_world_guide
from app.core import rc3_world_model as wm
from app.core import rc4_approved_picture as ap
from app.core import rc4_direction_positions as pos
from app.core import rc4_shot_agreement as ag
from app.services import rc3_world_model as service
from tests.rc4_e1_support import ev
from tests.test_rc3_world_model import FLAT
from tests.test_rc4_approved_picture import PLANNED, S, approved_doc, codes, draw, stored
from tests.test_rc4_direction_positions import SCRIPT_OF, person, said
from tests.test_rc4_shot_agreement import JUN, KO, MINA


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    rc3_state_v2.register_readers()


def touching(doc, *contacts, shot_id=S):
    """``doc`` with staged contacts ``(who, how, with)`` in the first picture of a shot."""
    out = copy.deepcopy(doc)
    shot = next(s for g in out["sceneGraphs"].values() for s in g["graph"]["scene"]["shots"] if s["shot_id"] == shot_id)
    shot["contacts"] = [{"entity_id": who, "how": how, "with": what} for who, how, what in contacts]
    return out


def planned(doc, record=PLANNED):
    loaded = ap.opened(ag.loaded(doc, {}, KO, approved=True))
    made = service.plan_only(loaded, S, copy.deepcopy(record), None, "16:9")
    return ap.of(loaded, S), made["plan"], service.as_said(copy.deepcopy(record), loaded, S), wm.shot_inputs(loaded, S)


SHELF = {"objectId": "shelf", "label": "tall shelf", "room": "flat", "box": [0.0, 1.2, 0.3, 1.7], "z": [0, 1.6], "landmark": True}
WITH_SHELF = {**PLANNED, "objects": [*FLAT["objects"], SHELF]}  # in line with the open door: from it both sides of the door show


def from_the(thing, at):
    x0, y0, x1, y1 = next(o["box"] for o in WITH_SHELF["objects"] if o["objectId"] == thing)
    return math.hypot(max(x0 - at["x"], 0, at["x"] - x1), max(y0 - at["y"], 0, at["y"] - y1))


# --- where they stand -------------------------------------------------------------------------------------------------------


def test_who_touches_a_thing_stands_at_it_and_that_is_as_approved():
    free, held = planned(approved_doc(), WITH_SHELF), planned(touching(approved_doc(), (MINA, "both hands on", "shelf")), WITH_SHELF)
    assert from_the("shelf", free[1]["placed"][MINA]) > wm.NEAR_ENOUGH >= from_the("shelf", held[1]["placed"][MINA])
    assert held[0]["holding"] == {MINA: [{"id": "shelf", "how": "both hands on"}]}
    assert codes(*held) == set()
    assert "atThings" not in free[1]


def test_where_no_side_of_the_thing_shows_the_picture_as_staged_the_spot_stays():
    free, held = planned(approved_doc()), planned(touching(approved_doc(), (MINA, "both hands on", "desk")))
    assert held[1]["placed"] == free[1]["placed"] and codes(*held) == set()


def test_who_is_put_neither_at_the_spot_nor_at_the_thing_is_held():
    picture, plan, record, inputs = planned(touching(approved_doc(), (MINA, "both hands on", "shelf")), WITH_SHELF)
    plan["placed"][MINA].update(x=1.4, y=3.2)
    assert ap.FAR in codes(picture, plan, record, inputs)


@pytest.mark.parametrize("what", ["prop_phone", "door_front", "no_such_thing"])
def test_what_is_no_thing_of_the_place_moves_nobody(what):
    assert planned(touching(approved_doc(), (MINA, "holding", what)))[1]["placed"] == planned(approved_doc())[1]["placed"]


@pytest.mark.parametrize("change", [{"lying": True}, {"room": "hall"}])
def test_nobody_lying_or_in_another_room_is_moved(change):
    placed = {MINA: {"x": 2.55, "y": 1.45, "room": "flat", "lying": False, "name": "Mina", **change}}
    assert wm.at_their_things(FLAT, placed, {MINA: "desk"}, {"door_front": "closed"}) == (placed, 0)


TABLE = {"objectId": "table", "label": "round table", "room": "flat", "box": [1.0, 1.3, 1.3, 1.6], "z": [0, 0.7]}


def test_the_side_they_were_at_is_kept_from_shot_to_shot():
    record = {**PLANNED, "objects": [TABLE]}
    loaded = ap.opened(ag.loaded(touching(approved_doc(), (MINA, "both hands on", "table")), {}, KO, approved=True))
    start = wm.place_people(record, wm.shot_inputs(loaded, S)["people"])[0]
    sides = [wm.at_their_things(record, start, {MINA: "table"}, {}, n)[0][MINA] for n in range(wm.at_their_things(record, start, {MINA: "table"}, {})[1])]

    def at(what, x, y):
        before = {"ok": False, "placed": {MINA: {"x": x, "y": y}}, "atThings": {"things": {MINA: what}, "sides": 4}}
        plan = service._plan_shot(copy.deepcopy(record), loaded, S, 16 / 9, None, before)
        return plan["placed"][MINA]["x"], plan["placed"][MINA]["y"]
    kept = [(q["x"], q["y"]) for q in sides if at("table", q["x"], q["y"]) == (q["x"], q["y"])]
    assert len(kept) > 1
    assert len({at("bed", *q) for q in kept}) == 1, "at another thing before"


def test_a_side_somebody_else_takes_moves_nobody_from_theirs():
    room = {**PLANNED, "objects": [TABLE]}
    mina = {"x": 2.55, "y": 1.45, "room": "flat", "lying": False, "name": "Mina"}
    free = wm.at_their_things(room, {MINA: mina}, {MINA: "table"}, {}, 2)[0][MINA]
    first = wm.at_their_things(room, {MINA: mina}, {MINA: "table"}, {})[0][MINA]
    jun = {**mina, "x": first["x"], "y": first["y"], "name": "Jun"}
    now = wm.at_their_things(room, {MINA: mina, JUN: jun}, {MINA: "table"}, {}, 0, {MINA: [free["x"], free["y"]]})[0][MINA]
    assert (now["x"], now["y"]) == (free["x"], free["y"])


def test_two_at_one_thing_are_as_approved_on_whatever_side_each_was():
    """The plan sorts the sides by where they were before: what is measured has to know it too."""
    people = {w: {"zone": "zone_a", "doorway": None, "posture": "standing", "partly": False, "side": None} for w in (MINA, JUN)}
    held = {"people": people, "doors": {}, "touching": [], "holding": {w: [{"id": "table", "how": "leaning on"}] for w in people}, "stayedAt": {}, "restingOn": {}}
    room = {**PLANNED, "openings": [], "pictures": [], "objects": [{**TABLE, "room": "hall", "box": [3.0, 3.0, 4.6, 3.8]}],
            "rooms": [{"roomId": "hall", "label": "hall", "height": 3.0, "polygon": [[0, 0], [8, 0], [8, 8], [0, 8]]}],
            "zones": [{"zoneId": z, "label": z, "room": "hall", "at": a, "match": []} for z, a in (("zone_a", [6.5, 6.5]), ("zone_b", [1.0, 6.5]))]}
    shot = {"shotId": "SH", "camera": {"size": "WS", "angle": "eye"}, "inFrame": [{"entity_id": w} for w in people], "doors": {},
            "people": [{"entityId": w, "name": w, "zone": z, "posture": "standing"} for w, z in ((MINA, "zone_a"), (JUN, "zone_b"))]}
    held["people"][JUN] = {**people[JUN], "zone": "zone_b"}
    start, things = wm.place_people(room, shot["people"])[0], {w: "table" for w in people}
    sides = [wm.at_their_things(room, start, {MINA: "table"}, {}, n)[0][MINA] for n in range(wm.at_their_things(room, start, {MINA: "table"}, {})[1])]
    assert len(sides) > 2
    for at in sides:
        plan = wm.shot_plan(copy.deepcopy(room), {**shot, "approved": {"doorways": {}, "things": things, "was": {MINA: [at["x"] + 0.35, at["y"]]}}})
        assert plan["ok"] and plan["atThings"]
        assert ap.FAR not in {f["code"] for f in ap.differs(held, plan, room, shot)}, at


def test_two_who_hold_each_other_at_a_thing_are_as_approved():
    held = {"people": {w: {"zone": z, "doorway": None, "posture": "standing", "partly": False, "side": None} for w, z in ((MINA, "zone_a"), (JUN, "zone_b"))},
            "doors": {}, "touching": [(MINA, JUN)], "holding": {MINA: [{"id": "shelf", "how": "leaning on"}]}, "stayedAt": {}, "restingOn": {}}
    room = {**PLANNED, "openings": [], "rooms": [{"roomId": "hall", "label": "hall", "height": 3.0, "polygon": [[0, 0], [8, 0], [8, 8], [0, 8]]}],
            "objects": [{**SHELF, "room": "hall"}], "pictures": [],
            "zones": [{"zoneId": z, "label": z, "room": "hall", "at": a, "match": []} for z, a in (("zone_a", [6.0, 1.5]), ("zone_b", [6.0, 6.0]))]}
    shot = {"shotId": "SH", "camera": {"size": "MS", "angle": "eye", "toward": MINA}, "inFrame": [{"entity_id": MINA}, {"entity_id": JUN}],
            "people": [{"entityId": w, "name": w, "zone": z, "posture": "standing"} for w, z in ((MINA, "zone_a"), (JUN, "zone_b"))], "doors": {},
            "together": True, "approved": {"doorways": {}, "things": {MINA: "shelf"}, "touching": [[MINA, JUN]]}}  # as the service gives them
    plan = wm.shot_plan(copy.deepcopy(room), shot)
    assert plan["ok"] and plan["together"] and plan["atThings"]
    assert ap.FAR not in {f["code"] for f in ap.differs(held, plan, room, shot)}


@pytest.mark.parametrize("stayed_shows,at_it", [(True, True), (False, False)])
def test_who_only_stayed_there_goes_back_to_their_spot_when_the_picture_suffers(monkeypatch, stayed_shows, at_it):
    def solved(_record, inputs, _aspect, _previous, **_how):
        things = inputs["approved"].get("things") or {}
        faults = [{"code": wm.OUT_OF_FRAME}] if MINA in things and not stayed_shows else []
        return {"ok": True, "findings": faults, "camera": {"notes": []}, "doors": {}, "things": things, "atThings": {"things": things, "sides": 1} if things else None}
    monkeypatch.setattr(service, "_solved", solved)
    monkeypatch.setattr(wm, "_unnamed_cost", lambda *_a: 0.0)
    inputs = {"approved": {"doorways": {}, "things": {MINA: "desk", JUN: "bed"}, "stayed": [MINA]}}
    plan, _ = service._at_their_things(FLAT, inputs, 16 / 9, None, {})
    assert (MINA in plan["things"]) is at_it and plan["things"][JUN] == "bed"


# --- what the request says --------------------------------------------------------------------------------------------------


def _record(**more):
    return {"madeBy": wm.PLANNED, "rooms": [], "objects": [{"objectId": "wheel", "label": "red wheel", "room": "r"}, {"objectId": "rack", "label": "steel rack", "room": "r"}],
            "openings": [], **more}


def _plan(*seen, **more):
    return {"camera": {"room": "r", "x": 0.0, "y": 0.0}, "doors": {}, "placed": {}, "view": {"items": [{"id": i, "kind": "object"} for i in seen]}, **more}


HELD = [{"name": "Mina", "id": "wheel", "how": "both hands gripping"}]


def test_a_thing_in_somebodys_hands_is_said_once_and_never_left_out():
    words = {"entry_state": "Mina grips the red wheel by the steel rack.", "composition": "", "focus": ""}
    line, = fp.at_their_hands(_record(), _plan(), HELD, {"Mina"})
    assert line["id"] == "wheel" and line["line"].startswith("Mina: both hands gripping the red wheel.")
    assert "red wheel" in " ".join(fp.unseen_names(words, _record(), _plan()))
    after = fp.unseen_names(words, _record(), _plan(), {"wheel"})
    assert "red wheel" not in " ".join(after) and "steel rack" in " ".join(after)


def test_two_who_hold_one_thing_make_one_line():
    line, = fp.at_their_hands(_record(), _plan(), [*HELD, {"name": "Jun", "id": "wheel", "how": ""}], {"Mina", "Jun"})
    assert "Mina: both hands gripping the red wheel." in line["line"] and "Jun: touching the red wheel." in line["line"]
    assert line["line"].count("That is the only red wheel") == 1


@pytest.mark.parametrize("plan,cast", [(_plan("wheel"), {"Mina"}), (_plan(), {"Jun"})])
def test_nothing_is_added_for_a_thing_in_view_or_somebody_not_in_the_picture(plan, cast):
    assert fp.at_their_hands(_record(), plan, HELD, cast) == []


def test_a_thing_wholly_behind_whoever_holds_it_is_in_their_hands():
    assert len(fp.at_their_hands(_record(), _plan("wheel", hiddenBy={"wheel": ["Mina", 1.0]}), HELD, {"Mina"})) == 1


def test_the_check_of_the_picture_does_not_forbid_what_somebody_holds():
    doc = touching(approved_doc(), (MINA, "both hands on", "shelf"), (JUN, "leaning on", "door_front"))
    plan, record = planned(doc, WITH_SHELF)[1:3]
    assert plan["held"] == ["door_front", "shelf"]
    unseen = {**plan, "view": {**plan["view"], "items": [i for i in plan["view"]["items"] if i["kind"] == "person"]}, "doors": {"door_front": "closed"}}
    unseen["camera"] = {**unseen["camera"], "room": "flat", "x": 0.6, "y": 1.45, "yaw": 90.0}
    asked = " ".join(q["question"] + q["correction"] for q in wm.plan_checks(record, unseen))
    bare = " ".join(q["question"] + q["correction"] for q in wm.plan_checks(record, {**unseen, "held": []}))
    assert "tall shelf" in bare and "tall shelf" not in asked
    assert "Draw no door and no window" in bare and "other than the front door" in asked
    assert "tall shelf" not in wm.out_of_frame(record, unseen) and "tall shelf" in wm.out_of_frame(record, {**unseen, "held": []})


def test_a_window_somebody_touches_is_no_extra_one_and_not_denied():
    window = {"objectId": "win", "label": "kitchen window", "room": "flat", "category": "window", "box": [0.0, 0.2, 0.1, 0.9], "z": [1, 2]}
    plan, record = planned(touching(approved_doc(), (MINA, "both hands on", "win")), {**PLANNED, "objects": [*PLANNED["objects"], window]})[1:3]
    unseen = {**plan, "view": {**plan["view"], "items": [i for i in plan["view"]["items"] if i["kind"] == "person"]}, "gaps": []}
    asked = next(q for q in wm.plan_checks(record, unseen) if "any door or window" in q["question"])
    assert "kitchen window" in asked["question"]
    assert "Other walls are plain" in " ".join(fp.place_lines(record, {**unseen, "gaps": None}, set(), set()))
    unnamed = {**record, "objects": [{k: v for k, v in o.items() if k != "label" or o["objectId"] != "win"} for o in record["objects"]]}
    assert wm.plan_checks(unnamed, unseen)
    said = " ".join(fp.place_lines(record, {**unseen, "gaps": None}, set(), set(), at_hand={"win"}))
    assert "Other walls are plain" not in said and "Apart from what is named here" in said


def test_the_check_asks_whether_what_they_touch_is_there_once():
    plan, record = planned(touching(approved_doc(), (MINA, "both hands on", "shelf")), WITH_SHELF)[1:3]
    picture = _picture(holding={MINA: [{"id": "shelf", "how": "both hands on"}]}, people={})
    asked = [q for q in ap.questions(picture, plan, record, {MINA: "Mina"}) if "tall shelf" in q["question"]]
    assert [(q["severity"], q["expect"]) for q in asked] == [("soft", "yes")]
    both = _picture(holding={w: [{"id": "shelf", "how": "both hands on"}] for w in (MINA, JUN)}, people={})
    one, = (q for q in ap.questions(both, plan, record, {MINA: "Mina", JUN: "Jun"}) if "tall shelf" in q["question"])
    assert "at Mina and Jun" in one["correction"]
    twins = {**record, "objects": [*record["objects"], {**SHELF, "objectId": "other"}]}
    assert not [q for q in ap.questions(picture, plan, twins, {}) if "tall shelf" in q["question"]]


def test_the_only_one_is_said_only_of_the_only_one():
    twins = _record(objects=[{"objectId": i, "label": "red wheel", "room": "r"} for i in ("wheel", "other")])
    line, = fp.at_their_hands(twins, _plan(), HELD, {"Mina"})
    assert "only" not in line["line"] and "nowhere else" not in line["line"]


def test_a_namesake_of_what_is_in_their_hands_is_not_said_to_be_left_out():
    record = {**PLANNED, "objects": [{**SHELF, "objectId": "other"}, *WITH_SHELF["objects"]]}
    plan = planned(approved_doc(), PLANNED)[1]
    words = {"entry_state": "Mina grips the tall shelf."}
    assert fp.unseen_names(words, record, plan) and not fp.unseen_names(words, record, plan, {"shelf"})


# --- a thing somebody outside the picture lies on ---------------------------------------------------------------------------


ALONE = ({"entity_id": MINA, "screen": "center", "depth": "mid"},)


def resting(*, posture="lying", events=(), second=(), both=False):
    """Jun touches the bench in the first shot; the second shows only Mina."""
    doc = stored([person(MINA), person(JUN)], postures={JUN: posture}, events=events, second=second)
    doc["direction"]["shots"][1].update(entry_state="Mina waits.", composition="Mina alone.")
    doc[pos.KEY] = pos.record({"shots": doc["direction"]["shots"]}, [said([person(MINA), person(JUN)]), said([person(MINA), *([person(JUN)] if both else [])])], SCRIPT_OF)
    doc = touching(doc, (JUN, "legs pinned under", "bench"), shot_id="SH1")
    shots = next(iter(doc["sceneGraphs"].values()))["graph"]["scene"]["shots"]
    if not both:
        shots[1]["in_frame"] = [dict(i) for i in ALONE]
    return ap.of_shot(doc, "SH2")


def test_the_thing_somebody_out_of_the_picture_lies_at_is_known():
    assert resting()["restingOn"] == {"bench": [JUN]}


@pytest.mark.parametrize("change", [{"posture": "standing"}, {"events": [ev("move", JUN, to="z_entry")]}])
def test_who_stands_or_has_moved_since_may_have_let_go(change):
    assert resting(**change)["restingOn"] == {}


@pytest.mark.parametrize("change,at", [({}, "bench"), ({"posture": "standing"}, "bench"), ({"events": [ev("move", JUN, to="z_entry")]}, None),
                                       ({"events": [ev("move", MINA, to="z_hall")]}, "bench")])
def test_who_went_nowhere_is_still_at_it_in_the_next_picture(change, at):
    assert resting(both=True, **change)["stayedAt"] == ({JUN: [at]} if at else {})


def test_what_the_first_picture_of_that_shot_showed_already_is_no_act_since():
    assert resting(events=[{**ev("sit", JUN), "at_cut": True}])["restingOn"] == {"bench": [JUN]}


def test_an_act_under_way_in_that_shot_is_over_since():
    assert resting(events=[{**ev("lift", MINA, target=JUN), "timing": "under_way"}])["restingOn"] == {}


def test_no_bed_is_taken_from_under_somebody_who_lies_in_the_picture():
    doc = stored([person(MINA), person(JUN)], postures={JUN: "lying", MINA: "lying"}, zone_of={MINA: "z_hall"})
    doc["direction"]["shots"][1].update(entry_state="Mina waits.", composition="Mina alone.")
    doc[pos.KEY] = pos.record({"shots": doc["direction"]["shots"]}, [said([person(MINA), person(JUN)]), said([person(MINA)])], SCRIPT_OF)
    doc = touching(doc, (JUN, "lying on", "bench"), shot_id="SH1")
    next(iter(doc["sceneGraphs"].values()))["graph"]["scene"]["shots"][1]["in_frame"] = [dict(i) for i in ALONE]
    assert ap.of_shot(doc, "SH2")["restingOn"] == {}


def _picture(**more):
    return {"people": {MINA: {"doorway": None, "posture": "standing"}}, "holding": {}, "stayedAt": {}, "restingOn": {"desk": [JUN]}, **more}


def test_that_thing_is_marked_for_this_picture_only():
    out = ap.without_alone(FLAT, _picture(), {})
    assert [o["objectId"] for o in out["objects"] if o.get(wm.LEFT_OUT)] == ["desk"]
    assert not any(o.get(wm.LEFT_OUT) for o in FLAT["objects"])


@pytest.mark.parametrize("picture,named", [
    (_picture(holding={MINA: [{"id": "desk", "how": "leaning on"}]}), {}),
    (_picture(stayedAt={MINA: ["phone", "desk"]}), {}),
    (_picture(), {"desk": {"first": True, "side": None}}),
    (_picture(restingOn={"elsewhere": [JUN]}), {})])
def test_what_the_picture_itself_is_about_stays(picture, named):
    assert ap.without_alone(FLAT, picture, named) is FLAT


def test_a_marked_thing_is_neither_seen_nor_sketched_and_is_said_not_to_be_drawn():
    pose = {"x": 1.5, "y": 0.4, "z": 1.5, "yaw": 0.0, "hfov": 90.0, "pitch": 0.0}
    marked = ap.without_alone(PLANNED, _picture(), {})
    yaws = [y for y in range(0, 360, 30) if "desk" in {i["id"] for i in wm.view(FLAT, {**pose, "yaw": float(y)}, {}, {}, 16 / 9)["items"]}]
    assert yaws
    for y in yaws:
        seen = wm.view(marked, {**pose, "yaw": float(y)}, {}, {}, 16 / 9)
        assert "desk" not in {i["id"] for i in seen["items"]}
        plan = {"camera": {**pose, "yaw": float(y), "room": "flat"}, "view": seen, "doors": {"door_front": "closed"}, "placed": {}}
        assert "desk" in {o["objectId"] for o in wm.out_of_sight(marked, plan)}
        assert rc3_world_guide.render(marked, plan, (64, 36)) == rc3_world_guide.render(
            {**FLAT, "objects": [o for o in FLAT["objects"] if o["objectId"] != "desk"]}, plan, (64, 36))


@pytest.mark.parametrize("marked", [True, False])
def test_the_page_is_told_and_nothing_is_held(marked):
    picture, plan, record, inputs = planned(approved_doc())
    picture = {**picture, "restingOn": {"desk": [JUN], "bed": [JUN]}}
    record = {**record, "objects": [{**o, wm.LEFT_OUT: True} if marked else o for o in record["objects"]]}
    there = {i["label"] for i in plan["view"]["items"] if i["id"] in ("desk", "bed")}
    found = [f for f in ap.differs(picture, plan, record, inputs) if f["code"] in (ap.THING_LEFT_OUT, ap.THING_ALONE)]
    assert {f["thingName"] for f in found} == there and there
    assert {f["code"] for f in found} == {ap.THING_LEFT_OUT if marked else ap.THING_ALONE} and not any(f["hold"] for f in found)


# --- the whole way, and the way it was ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_request_as_sent(monkeypatch):
    doc = touching(approved_doc(), (MINA, "both hands on", "desk"))
    state, asked = await draw(monkeypatch, doc)
    assert asked is not None, state.queue.failures
    frame = state.runs.frame
    assert frame["approvedPicture"]["status"] == ap.AS_APPROVED
    assert not [line for line in frame["sentPrompt"].splitlines() if "desk" in line and ("leave it out" in line or "not drawn" in line)]


@pytest.mark.asyncio
async def test_off_a_staged_touch_changes_nothing(monkeypatch):
    sent = [(await draw(monkeypatch, d, on=False))[0].runs.frame["sentPrompt"] for d in (approved_doc(), touching(approved_doc(), (MINA, "both hands on", "desk")))]
    assert sent[0] == sent[1]
