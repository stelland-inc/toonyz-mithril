"""Spatial ownership, stage 5: the first picture is drawn from the positions approved in Step 4
(``rc4_picture_from_approved_enabled``, off). What the approved picture is, who may change it, what is held before anything is
paid, and the one value more Direction is asked for. Invented stories and places. Offline and $0."""

from __future__ import annotations

import copy
import json

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_storyboard_jobs as route
from app.config import Settings, get_settings
from app.core import rc3_camera_side as camera_side
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2
from app.core import rc3_world_model as wm
from app.core import rc4_approved_picture as ap
from app.core import rc4_direction_positions as pos
from app.core import rc4_direction_rewrite as rewrite
from app.core import rc4_shot_agreement as ag
from app.prompts import rc4_direction_positions as prompts
from app.prompts import rc4_direction_rewrite as rewrite_prompts
from app.services import rc3_world_model as service
from app.workers.handlers import rc3_direction_generation as direction_handler
from app.workers.handlers import rc3_frame_generation as handler
from tests import test_rc3_storyboard_route as edits
from tests.rc4_e1_support import ev
from tests.test_cd105_handoff_off_baseline import _direction
from tests.test_cd109_off_baseline import run_keyframe
from tests.test_rc3_direction_editor import EDITOR_VERSION, _edited
from tests.test_rc3_direction_handler import _process, env  # noqa: F401 - the fixture
from tests.test_rc3_direction_reading import READING_VERSION, _fixture_extended
from tests.test_rc3_storyboard_route import edit_env  # noqa: F401 - the fixture
from tests.test_rc3_world_model import FLAT
from tests.test_rc4_direction_positions import PLAN, SCRIPT_OF, person, said, with_said
from tests.test_rc4_intent_mismatch import ENTRY, HALL, scene
from tests.test_rc4_shot_agreement import JUN, KO, MINA

SWITCH = "rc4_picture_from_approved_enabled"


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    rc3_state_v2.register_readers()


def stored(start, doors=(), *, camera=None, plan=None, **shot):
    """A Direction with its data for the first shot, staged as ``shot`` says."""
    doc = scene(**shot)
    shots = [{**s, "scene_id": "S1"} for s in doc["direction"]["shots"]]
    doc["direction"]["shots"] = shots
    data = said(start, doors=doors)
    if camera is not None:
        data["start"]["camera_place"] = camera
    return {**doc, pos.KEY: pos.record({"shots": shots}, [data, said()], SCRIPT_OF, plan)}


# --- the approved picture ---------------------------------------------------------------------------------------------------


def test_the_places_are_stagings_and_the_words_change_none():
    start = [person(MINA, side="left", depth="mid"), person(JUN, side="right", depth="mid")]
    plain = ap.of_shot(stored(start, [("front door", "open")], door="open"), "SH1")
    assert {w: p["zone"] for w, p in plain["people"].items()} == {MINA: ENTRY, JUN: HALL}
    assert plain["doors"] == {"front_door": "open"} and plain["later"] == [] and plain["camera"] is None and not plain["cameraTold"]
    others = stored(start, [("front door", "open")], door="open", entry="미나와 준호가 나란히 복도에 앉아 있다.", composition="문이 닫혀 있다.")
    assert ap.of_shot(others, "SH1")["people"] == plain["people"] and ap.of_shot(others, "SH1")["doors"] == plain["doors"]


def test_who_comes_in_later_is_directions():
    doc = stored([person(MINA), person(JUN, seen="later")])
    picture = ap.of_shot(doc, "SH1")
    assert set(picture["people"]) == {MINA} and picture["later"] == [JUN]
    loaded = ag.loaded(doc, {}, KO, approved=True)
    opened = sg._scene(sg._current_graph_with(ap.opened(loaded), "SH1"))["shots"][0]
    assert [i["entity_id"] for i in opened["in_frame"]] == [MINA]
    assert {i["entity_id"] for i in sg._scene(sg._current_graph_with(loaded, "SH1"))["shots"][0]["in_frame"]} == {MINA, JUN}


@pytest.mark.parametrize("staged,told,wanted", [
    ("left", "center", "center"),  # one step: the framing is Direction's
    ("left", "right", "left"),     # across the picture: asked in Step 4, and what was approved there stays
    ("left", None, "left"),
])
def test_one_step_of_framing_is_directions_and_more_is_what_was_approved(staged, told, wanted):
    frame = ({"entity_id": MINA, "screen": staged, "depth": "mid"}, {"entity_id": JUN, "screen": "right", "depth": "mid"})
    assert ap.of_shot(stored([person(MINA, side=told), person(JUN)], in_frame=frame), "SH1")["people"][MINA]["side"] == wanted


def test_a_shot_without_data_or_staging_has_none_and_says_which():
    doc = scene()
    assert ap.of_shot(doc, "SH1") is None and ap.why_not(doc, "SH1") == ap.NO_DATA
    bare = {**stored([person(MINA)]), "sceneGraphs": {}}
    assert ap.of_shot(bare, "SH1") is None and ap.why_not(bare, "SH1") == ap.NO_STAGING


def test_a_later_edit_of_the_storyboards_words_moves_nobody():
    doc = stored([person(MINA, side="left"), person(JUN, side="right")], [("front door", "open")], door="open")
    frames = {"frames": [{"shot_id": "SH1", "start_state": "준호가 미나 옆에 앉아 있고 문은 닫혀 있다.", "visual_instruction": "x"}]}
    board = {"storyboard": frames, "modelStoryboard": {"frames": [{"shot_id": "SH1", "start_state": "미나와 준호가 있다.", "visual_instruction": "x"}]},
             "frameWords": "direction", "edited": True}
    before, after = ag.loaded(doc, {}, KO, approved=True), ag.loaded(doc, board, KO, approved=True)
    assert before[ap.KEY] == after[ap.KEY]

    def state(d):
        g = sg._current_graph_with(d, "SH1")
        return sg._scene(g)["shots"][0]["in_frame"], sg.walk(g)[0][0]["openings"], sg.walk(g)[0][0]["characters"][JUN]["zone"]
    assert state(before) == state(after)


def test_somebody_just_coming_in_is_where_they_arrive():
    doc = stored([person(MINA), person(JUN, place="flat", side="right")], [("front door", "open")], plan=PLAN, door="open", timed=True, absent=(),
                 events=[{**ev("cross", JUN, target="front_door", to=ENTRY), "timing": "under_way"}])
    picture = ap.of_shot(doc, "SH1")  # said to be under way by staging, and there already by Direction
    assert picture["atCut"] == [0] and picture["people"][JUN]["zone"] == ENTRY
    opened = sg._scene(sg._current_graph_with(ap.opened(ag.loaded(doc, {}, KO, approved=True)), "SH1"))["shots"][0]
    assert opened["events"][0]["at_cut"] is True


def test_who_comes_out_of_a_doorway_is_not_in_it_any_more():
    doc = stored([person(MINA), person(JUN, place="flat", side="right")], [("front door", "open")], plan=PLAN, door="open", timed=True,
                 events=[{**ev("move", JUN, to=HALL), "at_cut": True, "doorway": "front_door"},
                         {**ev("cross", JUN, target="front_door", to=ENTRY), "timing": "under_way"}])
    assert ap.of_shot(doc, "SH1")["people"][JUN] | {"zone": ENTRY, "doorway": None} == ap.of_shot(doc, "SH1")["people"][JUN]


def crossing(*ways):
    """Jun through the front door, once for each (to, timing)."""
    return stored([person(MINA), person(JUN, place="flat", side="right")], [("front door", "open")], plan=PLAN, door="open", timed=True,
                  events=[{**ev("cross", JUN, target="front_door", to=to), "timing": when} for to, when in ways])


def _zones(doc, n):
    return {w: c["zone"] for w, c in sg.walk(sg._current_graph_with(doc, "SH1"))[0][n]["characters"].items()}


def test_an_act_moved_to_the_cut_changes_no_later_shot():
    alone = crossing((HALL, "during"), (ENTRY, "under_way"))
    for doc in (crossing((ENTRY, "during"), (HALL, "during"), (ENTRY, "under_way")), alone):
        opened = ap.opened(ag.loaded(doc, {}, KO, approved=True))
        assert _zones(opened, 1) == _zones(doc, 1), "the shot after it opens where it was approved"


# --- where the camera stands ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("place,wanted", [("hall", HALL), ("flat", ENTRY), ("", None)])
def test_the_side_of_the_door_is_what_direction_says(place, wanted):
    doc = stored([person(MINA), person(JUN)], [("front door", "open")], camera=place, plan=PLAN, door="open",
                 composition="복도에서 문 너머로 미나를 본다.")
    picture = ap.of_shot(doc, "SH1")
    assert picture["cameraTold"] and picture["camera"] == wanted
    loaded = camera_side.with_stands(ag.loaded(doc, {}, KO, approved=True))
    stand = (loaded.get(camera_side.STANDS) or {}).get("SH1")
    assert (stand and stand["stand"]) == wanted, "the words are not read for it"


def test_a_room_no_plan_has_is_dropped_and_said():
    doc = stored([person(MINA)], camera="kitchen", plan=PLAN)
    assert doc[pos.KEY]["shots"]["SH1"]["start"]["camera_place"] is None
    assert {"shot": "SH1", "when": "start", "why": pos.NO_CAMERA_ROOM, "of": "", "value": "kitchen"} in doc[pos.KEY]["dropped"]


def test_the_camera_is_asked_for_only_with_the_switch_and_only_at_the_start():
    base = {"$defs": {"payload": {"properties": {"shots": {"items": {"properties": {}, "required": []}}}}}}
    off, on = (prompts.with_field(copy.deepcopy(base), camera=c)["$defs"]["payload"]["properties"]["shots"]["items"]["properties"]["positions"]["properties"]
               for c in (False, True))
    assert "camera_place" in on["start"]["properties"] and "camera_place" not in on["end"]["properties"]
    del on["start"]["properties"]["camera_place"]
    on["start"]["required"].remove("camera_place")
    assert on == off
    assert prompts.rules() == prompts.RC4_DIRECTION_POSITIONS_RULES and prompts.rules(True).startswith(prompts.rules())
    assert rewrite_prompts.schema() == rewrite_prompts.SCHEMA and "camera_place" not in rewrite_prompts.text() + json.dumps(rewrite_prompts.SCHEMA)


def test_words_written_again_keep_where_the_camera_stands():
    doc = stored([person(MINA)], camera="hall", plan=PLAN)
    assert pos.with_camera(doc) and not pos.with_camera(stored([person(MINA)]))
    assert pos.as_told(pos.of_shot(doc, "SH1"))["start"]["camera_place"] == "hall"
    assert "camera_place" not in pos.as_told(pos.of_shot(stored([person(MINA)]), "SH1"))["start"]
    model = "gemini-3.8-flash"
    payload = {rewrite_prompts.REWRITE: ["SH1"]}
    assert rewrite.price(model, payload, True)["maxUsd"] >= rewrite.price(model, payload)["maxUsd"]


# --- what is held -------------------------------------------------------------------------------------------------------------

S = "S03_SH04"  # Mina in the flat, Jun in the corridor, the front door open between them


def approved_doc(shot_id=S, *, camera=None, **told):
    """CD-105's scene as it was staged, with the same positions as Direction's data."""
    doc = _direction()
    data = []
    for s in doc["direction"]["shots"]:
        s.update({"entry_state": "Mina and Jun face each other.", "composition": "Two people.", "exit_state": "They wait.", "focus": "Mina",
                  "acting": s.get("acting") or []})
        g = sg._current_graph_with(doc, s["shot_id"])
        n = [x["shot_id"] for x in sg._scene(g)["shots"]].index(s["shot_id"])
        state = sg.walk(g)[0][n]
        frame = sg._scene(g)["shots"][n]["in_frame"]
        people = [person(i["entity_id"], side=i["screen"], depth=i["depth"], posture=state["characters"][i["entity_id"]]["posture"])
                  for i in frame if state["characters"].get(i["entity_id"], {}).get("present")]
        if s["shot_id"] == shot_id:
            people = [{**p, **told.get(p["who"], {})} for p in people]
        one = said(people)
        if camera is not None:
            one["start"]["camera_place"] = camera
        data.append(one)
    script = {"scenes": [{"scene_id": i, "location_ref": "L1", "beats": [{"beat_id": "B", "actor_refs": [MINA, JUN]}]}
                         for i in ("SCENE_02", "SCENE_03")]}
    return {**doc, pos.KEY: pos.record(doc["direction"], data, script)}


def planned(doc, shot_id=S):
    loaded = ap.opened(ag.loaded(doc, {}, KO, approved=True))
    record = copy.deepcopy(FLAT)
    made = service.plan_only(loaded, shot_id, record, None, "16:9")
    return ap.of(loaded, shot_id), made["plan"], service.as_said(record, loaded, shot_id), wm.shot_inputs(loaded, shot_id)


def codes(picture, plan, record, inputs, spec=None):
    return {f["code"] for f in ap.differs(picture, plan, record, inputs, spec) if f["hold"]}


@pytest.fixture(scope="module")
def laid():
    from _pytest.monkeypatch import MonkeyPatch

    with MonkeyPatch.context() as patch:
        patch.setattr(sg, "_V2_READERS", {})
        rc3_state_v2.register_readers()
        yield planned(approved_doc())


def test_a_picture_laid_out_as_approved_is_not_held(laid):
    assert laid[1]["camera"] and codes(*laid) == set()


def _without(plan, who):
    plan["view"]["items"] = [i for i in plan["view"]["items"] if i["id"] != who]


def _mirrored(plan):
    for i in plan["view"]["items"]:
        i["box"]["uc"] = -i["box"]["uc"] if plan["view"].get("signed") else 1 - i["box"]["uc"]


@pytest.mark.parametrize("fault,code", [
    (lambda p, plan: _without(plan, JUN), ap.MISSING),
    (lambda p, plan: p["people"].pop(JUN), ap.NOT_IN_IT),
    (lambda p, plan: plan["placed"][JUN].update(room="flat", x=1.4, y=2.8), ap.ROOM),
    (lambda p, plan: plan["placed"][JUN].update(y=4.9), ap.FAR),
    (lambda p, plan: p["people"][MINA].update(doorway="door_front"), ap.DOORWAY),
    (lambda p, plan: plan["placed"][MINA].update(x=3.06, y=1.45), ap.IN_NO_DOORWAY),
    (lambda p, plan: plan["doors"].update(door_front="closed"), ap.DOOR),
    (lambda p, plan: p["doors"].update(door_front="closed"), ap.DOOR),
    (lambda p, plan: [p["people"][w].update(side=s) for w, s in ((MINA, "right"), (JUN, "left"))], ap.SWAPPED),
    (lambda p, plan: plan.update(camera=None), ap.UNPLANNED),
])
def test_every_planted_fault_is_held_and_named(laid, fault, code):
    picture, plan, record, inputs = copy.deepcopy(laid)
    fault(picture, plan)
    found = ap.differs(picture, plan, record, inputs)
    assert code in {f["code"] for f in found if f["hold"]}
    text = ap.message(found, {MINA: "Mina", JUN: "Jun", "door_front": "front door"})
    assert text.startswith(ap.HOLD + ": ") and "The picture was not drawn" in text and "C_" not in text and "{" not in text


def test_the_plan_is_measured_against_the_approved_picture_and_not_against_its_own_scene(laid):
    picture, plan, record, inputs = copy.deepcopy(laid)
    here, there = picture["people"][MINA]["zone"], picture["people"][JUN]["zone"]
    spot = wm.place_people(record, [{**p, "zone": here} for p in inputs["people"] if p["entityId"] == JUN])[0][JUN]
    plan["placed"][JUN] = spot  # the scene that was planned has him in her room, and so has the plan
    next(p for p in inputs["people"] if p["entityId"] == JUN)["zone"] = here
    assert ap.ROOM in codes(picture, plan, record, inputs) and there != here


def test_a_zone_the_place_knows_only_by_its_label_does_not_follow_the_scene(laid):
    picture, plan, record, inputs = copy.deepcopy(laid)
    him, her = (next(p for p in inputs["people"] if p["entityId"] == w) for w in (JUN, MINA))
    picture["people"][JUN]["zone"] = "z_nobody_knows"
    him.update(zone=her["zone"], zoneLabel=her.get("zoneLabel"))
    plan["placed"][JUN] = wm.place_people(record, [him])[0][JUN]
    assert codes(picture, plan, record, inputs) & {ap.ROOM, ap.FAR}


def test_two_who_hold_each_other_may_meet_in_the_doorway_between_them_and_nobody_else(laid):
    picture, plan, record, inputs = copy.deepcopy(laid)
    door = next(o for o in record["openings"] if o["openingId"] == "door_front")
    x, y = (sum(p[k] for p in door["span"]) / 2 for k in (0, 1))
    here = plan["placed"][MINA]
    far = {**here, "x": here["x"], "y": y + 2.5}  # her approved spot, with the door well off the way to his
    his = {**plan["placed"][JUN], "y": y + 2.5}
    at = {**here, "x": x - 0.35 if here["x"] < x else x + 0.35, "y": y}
    assert ap._apart(record, at, far, [his]) <= wm.APPROVED_REACH < ap._apart(record, at, far, [])
    picture["touching"], plan["together"] = [[MINA, "C_X"]], True
    plan["placed"][JUN].update(y=4.9)
    assert ap.FAR in codes(picture, plan, record, inputs), "Jun holds nobody"


def test_nobody_is_left_out_of_the_comparison(laid):
    picture, plan, record, inputs = copy.deepcopy(laid)
    plan["placed"][JUN].update(room="flat", x=1.4, y=2.8)
    assert ap.ROOM in codes(picture, plan, record, {**inputs, "stops": {"front_door": JUN}}), "a foot in the door is at the door, not in another room"
    picture, plan, record, inputs = copy.deepcopy(laid)
    picture["touching"], plan["together"] = [["C_A", "C_B"]], True
    plan["placed"][JUN].update(y=4.9)
    assert ap.FAR in codes(picture, plan, record, inputs), "only the two who hold each other may meet between their spots"
    picture, plan, record, inputs = copy.deepcopy(laid)
    inputs["camera"] = {**inputs["camera"], "size": "CU", "toward": MINA}
    assert ap.MISSING in codes(picture, plan, record, inputs, {"visibleCast": [{"entityId": JUN}]}), "a close-up shows whom it is of"
    assert codes(picture, plan, record, inputs, {"visibleCast": [{"entityId": MINA}]}) == set()


def test_who_the_camera_cannot_show_is_not_said_to_stand_wrong(laid):
    picture, plan, record, inputs = copy.deepcopy(laid)
    _without(plan, JUN)
    both = {"visibleCast": [{"entityId": MINA}, {"entityId": JUN}]}
    assert codes(picture, plan, record, inputs, both) == {ap.NOT_SHOWN}
    assert "cannot show Jun" in ap.message(ap.differs(picture, plan, record, inputs, both), {JUN: "Jun"})


def test_an_archway_is_a_doorway_somebody_may_stand_in():
    record = copy.deepcopy(FLAT)
    way = next(o for o in record["openings"] if o["openingId"] == "door_front")
    way["kind"] = "archway"
    (ax, ay), (bx, by) = way["span"]
    at = {"x": (ax + bx) / 2, "y": (ay + by) / 2, "room": way["rooms"][0]}
    assert wm.stands_in(record, at, "door_front") and not wm.stands_in(record, {**at, "x": at["x"] + 1.5, "y": at["y"] + 1.5}, "door_front")


def test_no_id_reaches_the_page():
    found = [{"code": ap.MISSING, "hold": True, "who": "C_X"}]
    assert ap.named(found, {})[0]["whoName"] == "" and "C_X" not in ap.message(found, {})


def test_the_list_of_people_the_request_is_written_from_is_compared_too(laid):
    both = {"visibleCast": [{"entityId": MINA}, {"entityId": JUN}]}
    assert codes(*laid, both) == set()
    assert codes(*laid, {"visibleCast": [{"entityId": MINA}]}) == {ap.MISSING}
    assert codes(*laid, {"visibleCast": [*both["visibleCast"], {"entityId": "C_BORA"}]}) == {ap.NOT_IN_IT}


def test_one_step_aside_is_told_and_holds_nothing(laid):
    picture, plan, record, inputs = copy.deepcopy(laid)
    picture["people"][MINA]["side"] = "center"
    now = wm._screen_word(next(i for i in plan["view"]["items"] if i["id"] == MINA)["box"]["uc"])
    found = ap.differs(picture, plan, record, inputs)
    assert not ap.held(found) and ([f["code"] for f in found] == [ap.SIDE] if now != "center" else not found)


# --- the job ------------------------------------------------------------------------------------------------------------------


PLANNED = {**FLAT, "madeBy": wm.PLANNED}


async def draw(monkeypatch, doc, *, on=True, record=PLANNED, shot_id=S, prepared=None):
    async def with_cast(project_id, record):
        return record  # the heights are in it already
    monkeypatch.setattr(service, "with_cast", with_cast)

    def prepare(state, _handler):
        async def get_world_record(project_id, place_key):
            return copy.deepcopy(record) if record and place_key == record["placeKey"] else None

        state.runs.get_world_record = get_world_record
        state.runs.direction.update(copy.deepcopy({k: doc[k] for k in ("direction", "sceneGraphs", pos.KEY) if k in doc}))
        run = state.runs.get_run

        async def get_run(*args):
            return {**(await run(*args) or {}), "storyPack": {"entities": [{"entity_id": w, "display_name": n} for w, n in ((MINA, "Mina"), (JUN, "Jun"))]}}
        state.runs.get_run = get_run
        if prepared:
            prepared(state)
    for name in ("rc3_world_model_enabled", "rc3_world_guide_enabled", "rc4_shot_agreement_enabled", "rc3_place_plan_enabled", "rc4_position_review_enabled"):
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.settings, SWITCH, on)
    held: dict = {}
    try:
        state, asked = await run_keyframe(monkeypatch, shot_id, "demo", on=True, prepare=lambda s, h: (held.update(state=s), prepare(s, h)))
    except AssertionError:
        return held["state"], None
    return state, asked


@pytest.mark.asyncio
async def test_a_picture_is_asked_for_as_approved_and_says_so(monkeypatch):
    state, asked = await draw(monkeypatch, approved_doc())
    assert asked is not None, state.queue.failures
    assert state.runs.frame["approvedPicture"]["status"] == ap.AS_APPROVED, state.runs.frame["approvedPicture"]
    assert state.runs.frame["approvedPicture"]["imageKey"] == state.runs.frame["imageKey"]
    assert "who is in the picture, where they stand and how the doors are" in state.runs.frame["sentPrompt"]


@pytest.mark.asyncio
async def test_what_became_of_a_thing_is_in_the_request_that_is_sent(monkeypatch):
    asked_for, labelled = [], []
    monkeypatch.setattr(ap, "become", lambda doc, shot, shown: asked_for.append((shot, shown)) or {
        str(o["objectId"]): {"now": "Now: its rope is slipped.", "told": "its rope is slipped"} for o in FLAT["objects"]})
    as_it_is = handler.rc3_frame_prompt.as_it_is
    monkeypatch.setattr(handler.rc3_frame_prompt, "as_it_is", lambda *a: labelled.append(a[2]) or as_it_is(*a))
    state, asked = await draw(monkeypatch, approved_doc())
    assert asked is not None and "Now: its rope is slipped." in state.runs.frame["sentPrompt"]
    assert asked_for == [(S, {MINA, JUN})] and len(labelled) == 2 and all(labelled), "for the pictures' labels and for the text"


@pytest.mark.asyncio
async def test_a_plan_that_moves_somebody_is_held_before_anything_is_paid(monkeypatch):
    plan_of = wm.shot_plan

    def moving(*args, **kwargs):
        plan = plan_of(*args, **kwargs)
        if plan.get("placed", {}).get(JUN):
            plan["placed"][JUN].update(y=5.2)
        return plan
    monkeypatch.setattr(wm, "shot_plan", moving)
    state, asked = await draw(monkeypatch, approved_doc())
    frame = state.runs.frame
    assert asked is None and state.provider.requests == []
    assert frame["errorCode"] == ap.HOLD and frame["approvedPicture"]["status"] == ap.HELD
    assert [f["whoName"] for f in frame["approvedPicture"]["found"] if f["hold"]] == ["Jun"]


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", [False, True])
async def test_the_request_as_it_is_sent_is_compared_again(monkeypatch, fault):
    """Only the second plan is wrong: somebody moved, or its room's pictures could not be read."""
    prepare = service.prepare

    async def moving(*args, **kwargs):
        made = await prepare(*args, **kwargs)
        made["plan"]["placed"][JUN].update(y=5.2)
        return made

    async def broken(*_a, **_k):
        raise OSError("no answer")
    monkeypatch.setattr(service, *(("_references", broken) if fault else ("prepare", moving)))
    state, asked = await draw(monkeypatch, approved_doc())
    frame = state.runs.frame
    assert asked is None and state.provider.requests == []
    assert frame["errorCode"] == (ap.FAULT if fault else ap.HOLD)
    if fault:
        assert "Step 4" not in frame["error"] and frame["approvedPicture"]["status"] != ap.HELD and not frame["approvedPicture"]["imageKey"]


@pytest.mark.asyncio
@pytest.mark.parametrize("record,why", [(PLANNED, ap.NO_DATA), (None, ap.NO_PLAN), (FLAT, ap.NO_PLAN)])
async def test_a_shot_that_cannot_be_compared_is_drawn_and_says_why(monkeypatch, record, why):
    doc = approved_doc()
    if why == ap.NO_DATA:
        del doc[pos.KEY]
    state, asked = await draw(monkeypatch, doc, record=record)
    assert asked is not None, state.queue.failures
    assert state.runs.frame["approvedPicture"] == {"status": ap.NOT_USED, "why": why, "found": None, "imageKey": state.runs.frame["imageKey"]}


@pytest.mark.asyncio
async def test_off_nothing_of_it_is_read_or_written(monkeypatch):
    def never(*_a, **_k):
        raise AssertionError("read while off")
    doc = approved_doc()
    plain = {k: v for k, v in doc.items() if k != pos.KEY}
    monkeypatch.setattr(ap, "of_shot", never)
    with_data, _ = await draw(monkeypatch, doc, on=False)
    without, _ = await draw(monkeypatch, plain, on=False)
    assert "approvedPicture" not in with_data.runs.frame
    assert with_data.runs.frame["sentPrompt"] == without.runs.frame["sentPrompt"]


def test_an_edited_sentence_wins_only_on_what_was_not_approved():
    from tests.test_rc3_step4_words import WORDS, _compile

    asked = {"words": WORDS, "own": ["She holds a red cup."]}
    made = _compile("Narin waits. She holds a red cup.", **asked, wins="where they stand is approved")["text"]
    assert "ASKED FOR THIS PICTURE (where they stand is approved): She holds a red cup." in made and "win over any line above" not in made


@pytest.mark.asyncio
@pytest.mark.parametrize("used", [False, True])
async def test_directions_request_asks_for_the_camera_only_where_the_picture_is_used(env, monkeypatch, used):  # noqa: F811
    """The switch without the approval and the place plan changes no request (review L1)."""
    monkeypatch.setattr(direction_handler.settings, "rc4_direction_positions_enabled", True)
    monkeypatch.setattr(direction_handler.settings, SWITCH, True)
    for name in ("rc4_position_review_enabled", "rc4_shot_agreement_enabled", "rc3_place_plan_enabled") if used else ():
        monkeypatch.setattr(direction_handler.settings, name, True)
    env.runs.doc.update({"directionEditor": EDITOR_VERSION, "directionReading": READING_VERSION})
    told = said([person("P1", side="left")])
    if used:
        told["start"]["camera_place"] = ""
    await _process(env, [with_said(_fixture_extended(), told), with_said(_edited(takes=True), told)])
    assert len(env.provider.calls) == 2  # the reading and the editor
    for call in env.provider.calls:
        assert (prompts.RC4_CAMERA_PLACE_RULE in call["system_instruction"]) is used
        assert (prompts.CAMERA_PLACE in json.dumps(call["schema"])) is used


def test_the_switch_is_off_and_needs_the_approval_and_the_place_plan(monkeypatch):
    assert Settings.model_fields[SWITCH].default is False
    needs = ("rc4_position_review_enabled", "rc4_shot_agreement_enabled", "rc3_place_plan_enabled")
    for name in (SWITCH, *needs):
        monkeypatch.setattr(get_settings(), name, True)
    assert ap.enabled(get_settings())
    for name in (SWITCH, *needs):
        with monkeypatch.context() as patch:
            patch.setattr(get_settings(), name, False)
            assert not ap.enabled(get_settings()), name


# --- a person's edit of the storyboard's words ----------------------------------------------------------------------------------


@pytest.mark.usefixtures("rc3_project_access_allowed")
@pytest.mark.asyncio
async def test_a_sentence_of_the_first_picture_is_changed_only_after_the_question(edit_env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ap, "enabled", lambda settings: True)
    monkeypatch.setattr(ap, "of_shot", lambda doc, shot_id: {"people": {}})
    refused = await edits._refusal(edit_env)
    assert refused.status_code == 409 and refused.detail["code"] == "positions_asked" and edit_env.calls == []
    await route.edit_rc3_storyboard(edits._edit_request(edit_env, positions_stay=True), edits.USER)
    assert [(r["field"], r["positionsStay"]) for r in edit_env.calls[0][7]] == [("start_state", True)]


@pytest.mark.usefixtures("rc3_project_access_allowed")
@pytest.mark.asyncio
@pytest.mark.parametrize("on,picture", [(False, {"people": {}}), (True, None)])
async def test_nobody_is_asked_where_the_words_still_decide(edit_env, monkeypatch, on, picture):  # noqa: F811
    monkeypatch.setattr(ap, "enabled", lambda settings: on)
    monkeypatch.setattr(ap, "of_shot", lambda doc, shot_id: picture)
    try:
        await route.edit_rc3_storyboard(edits._edit_request(edit_env), edits.USER)
    except HTTPException as exc:
        pytest.fail(str(exc.detail))
    assert "positionsStay" not in edit_env.calls[0][7][0]
