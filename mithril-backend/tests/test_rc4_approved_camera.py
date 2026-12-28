"""Spatial ownership, stage 5: the camera, the people who touch and the things of the opening as they were approved (free replays of six
stories, 2026-12-29): one of two people approved as equally far off was planned six times farther; he held the arm of somebody four
metres away; a wide view of the stream was seen from inside the mill; "the mat in the foreground" was told to be left out.
Only with ``rc4_picture_from_approved_enabled``. Invented things and places. Offline and $0."""

from __future__ import annotations

import copy
import math

import pytest

from app.core import provider_text
from app.core import rc3_frame_prompt as fp
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2
from app.core import rc3_step4_words as words
from app.core import rc3_world_model as wm
from app.core import rc4_approved_picture as ap
from tests import test_rc3_frame_prompt as frame
from tests.test_rc4_approved_picture import approved_doc, draw, planned
from tests.test_rc4_where_they_stand import ANA, BEN, FLAT, GIA, INSIDE, MEADOW, f, plan


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    rc3_state_v2.register_readers()


def _off(made, who):
    p, c = made["placed"][who], made["camera"]
    return math.hypot(p["x"] - c["x"], p["y"] - c["y"])


def _between(made, a, b):
    return math.dist(*((made["placed"][e]["x"], made["placed"][e]["y"]) for e in (a, b)))


# --- equally far -----------------------------------------------------------------------------------------------------------


def test_two_approved_as_equally_far_cost_a_camera_that_stands_beside_one_of_them():
    placed = {e: {"x": x, "y": 5.0, "top": 1.7} for e, x in (("C_A", 5.0), ("C_B", 9.0))}
    same, other = [f("C_A", "left"), f("C_B", "right")], [f("C_A", "left", "fore"), f("C_B", "right", "back")]
    def cost(x, y, yaw, who=same):
        return wm._uneven({"x": x, "y": y, "z": 1.6, "yaw": yaw, "hfov": 80.0, "pitch": 0.0}, placed, who, 16 / 9)
    assert cost(7.0, 0.5, 0.0) == 0.0 and cost(4.2, 4.0, 60.0) > 1.0
    assert cost(4.2, 4.0, 60.0, other) == 0.0, "one is approved to be nearer"
    assert cost(4.2, 4.0, 60.0, [f("C_A", "left", None), f("C_B", "right", None)]) == 0.0


def test_only_an_approved_picture_pays_for_it(monkeypatch):
    asked = []
    solve = wm.solve_camera
    monkeypatch.setattr(wm, "solve_camera", lambda *a, **k: asked.append(k.get("even")) or solve(*a, **k))
    two = [f("C_A", "left"), f("C_B", "right")]
    plan(two, [ANA, BEN])
    assert asked and not any(asked)
    asked.clear()
    plan(two, [ANA, BEN], approved={"doorways": {}})
    assert asked and all(asked)


def test_a_high_camera_looks_down_less_steeply(monkeypatch):
    def pitch():
        return plan([f("C_A", "left"), f("C_B", "center")], [ANA, BEN], camera={"size": "MCU", "angle": "high", "toward": "C_B"},
                    approved={"doorways": {}, "touching": [["C_A", "C_B"]]})["camera"]["pitch"]
    now = pitch()
    monkeypatch.setattr(wm, "STEEP", 90.0)
    assert pitch() < now < 0


# --- who touches whom ------------------------------------------------------------------------------------------------------


def test_two_who_touch_stand_together_however_many_are_in_the_picture():
    three = [f("C_A", "left"), f("C_B", "left"), f("C_G", "right")]
    apart = plan(three, [ANA, BEN, GIA], together=True)
    made = plan(three, [ANA, BEN, GIA], together=True, approved={"doorways": {}, "touching": [["C_A", "C_B"]]})
    assert _between(apart, "C_A", "C_B") > 2 and not apart.get("together")
    assert _between(made, "C_A", "C_B") <= wm.ARMS + 0.15 and made["together"] and made["pairs"] == [["C_A", "C_B"]]
    assert _between(made, "C_A", "C_G") > 1.0, "the third is held by nobody"


def test_a_couple_filmed_close_fills_no_picture_with_one_head():
    """The camera was chosen before they stepped together, and stood forty centimetres from him (ko_b S01_SH06)."""
    made = plan([f("C_A", "left"), f("C_B", "right")], [ANA, BEN], camera={"size": "MCU", "angle": "eye", "toward": "C_B"},
                together=True, approved={"doorways": {}, "touching": [["C_A", "C_B"]]})
    assert min(_off(made, "C_A"), _off(made, "C_B")) > 0.9


@pytest.mark.parametrize("change,stays", [({"posture": "sitting"}, True), ({"lying": True}, True), ({"at": True}, True), ({}, False)])
def test_who_sits_lies_or_stands_at_something_is_come_up_to(change, stays):
    placed, _ = wm.place_people(MEADOW, [{**ANA, "zone": "z_edge"}, BEN])
    placed["C_B"].update({k: v for k, v in change.items() if k != "at"})
    out, held = wm.in_each_others_arms(MEADOW, placed, [["C_A", "C_B"]], {"C_B"} if change.get("at") else set(), {})
    moved = (out["C_B"]["x"], out["C_B"]["y"]) != (placed["C_B"]["x"], placed["C_B"]["y"])
    assert held == [("C_A", "C_B")] and moved is not stays and out["C_A"]["room"] == "meadow"
    assert _between({"placed": out}, "C_A", "C_B") <= 0.8 + 0.01


def test_two_who_both_stay_and_two_with_a_closed_door_between_them_are_left_where_they_are():
    placed, _ = wm.place_people(MEADOW, [ANA, BEN])
    assert wm.in_each_others_arms(MEADOW, placed, [["C_A", "C_B"]], {"C_A", "C_B"}, {}) == (placed, [])
    placed, _ = wm.place_people(FLAT, INSIDE)
    for stays in (set(), {"C_B"}):
        assert wm.in_each_others_arms(FLAT, placed, [["C_A", "C_B"]], stays, {"door": "closed"}) == (placed, [])
    assert wm.in_each_others_arms(FLAT, placed, [["C_A", "C_NOBODY"]], set(), {"door": "open"}) == (placed, [])


def test_the_third_who_holds_one_of_two_comes_to_them():
    placed, _ = wm.place_people(MEADOW, [ANA, BEN, {**GIA, "zone": "z_edge"}])
    out, held = wm.in_each_others_arms(MEADOW, placed, [["C_A", "C_B"], ["C_B", "C_G"]], set(), {})
    assert len(held) == 2 and _between({"placed": out}, "C_A", "C_B") <= 0.46 and _between({"placed": out}, "C_B", "C_G") <= 0.56


def test_the_sketch_says_who_touches_whom_only_among_more_than_two():
    two, three = {"Ana": "red", "Ben": "blue"}, {"Ana": "red", "Ben": "blue", "Gia": "green"}
    assert wm.guide_label(two, True, [("Ana", "Ben")]) == wm.guide_label(two, True)
    assert "Ana and Ben touch each other" in wm.guide_label(three, True, [("Ana", "Ben")]) and "two figures" not in wm.guide_label(three, True, [("Ana", "Ben")])


# --- where the camera stands ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("room", ["flat", "hall"])
def test_the_camera_stands_in_the_room_direction_gave_it(room):
    one = [f("C_B", "center")]
    made = plan(one, INSIDE, record=FLAT, doors={"door": "open"}, camera={"size": "MLS", "angle": "eye", "toward": "C_B"},
                approved={"doorways": {}, "cameraRoom": room})
    assert made["camera"]["room"] == room


def test_a_room_the_place_does_not_have_says_nothing():
    one = [f("C_B", "center")]
    as_before, made = (plan(one, INSIDE, record=FLAT, doors={"door": "open"}, approved={"doorways": {}, **more}) for more in ({}, {"cameraRoom": "ROOF"}))
    assert made["camera"] == as_before["camera"]


def test_a_door_hinge_side_from_the_words_alone_breaks_no_plan():
    """The camera's room is then known without a zone of staging's; the plan broke on the zone it does not have."""
    made = wm.shot_plan(copy.deepcopy(FLAT), {"shotId": "SH", "camera": {"size": "MS", "angle": "eye", "toward": "door"}, "inFrame": [f("C_B", "center")],
                                             "people": INSIDE, "doors": {"door": "closed"}, "leafFrom": "left"})
    assert made["ok"]


def test_the_approved_picture_carries_the_cameras_room():
    assert planned(approved_doc(camera="FLAT_X"))[0]["cameraPlace"] == "FLAT_X"
    assert planned(approved_doc())[0]["cameraPlace"] is None


# --- the things of the opening ---------------------------------------------------------------------------------------------


def test_what_the_opening_names_weighs_more_and_never_a_persons_side():
    tree = {"tree": {"side": None, "first": True}}
    away = {"x": 8.0, "y": 2.0, "z": 1.6, "yaw": 180.0, "hfov": 50.0, "pitch": 0.0}
    usual, more = (wm._unnamed_cost(MEADOW, away, {"tree": {**tree["tree"], **w}}, {}, 16 / 9) for w in ({}, {"weight": 2.7}))
    assert usual == wm.NAMED_UNSEEN and 1.0 < more < 1.5
    left = {"tree": {"side": "right", "first": True, "weight": 2.7}}
    toward = {"x": 12.0, "y": 5.0, "z": 1.6, "yaw": 330.0, "hfov": 90.0, "pitch": 0.0}
    seen_wrong = wm._unnamed_cost(MEADOW, toward, left, {}, 16 / 9)
    assert seen_wrong >= more, "on the wrong side is no better than not at all"


def _sent(contacts, opening="Narin stands by the Shelf.", **how):
    record = frame._record()
    record["objects"].append({"objectId": "shelf", "label": "Shelf", "room": "FLAT", "box": [1.8, 0.05, 2.2, 0.3], "z": [0.0, 2.0], "category": "furniture"})
    return frame._compile(record=record, contacts=contacts, references=[{"assetId": "BG:FLAT"}],
                          words={"entry_state": opening, "composition": "One person.", "focus": "Narin"}, **how)["text"]


def test_what_the_opening_has_in_the_picture_is_never_told_to_be_left_out():
    before, now = _sent(None), _sent([])
    assert "leave it out: Shelf" in before
    assert "leave it out" not in now and "Shelf" not in "".join(x for x in now.split("\n") if x.startswith(fp.NOT_DRAWN))
    assert "Apart from what is named here and what the approved words above have in the picture" in now
    assert f"{fp.NOT_DRAWN}Shelf." in _sent([], opening="Narin stands there."), "nobody's words have it here"


def test_what_somebody_carries_does_not_stand_in_its_place_too():
    record = {"objects": [{"objectId": "carrier", "label": "wooden back-carrier with two sacks"}, {"objectId": "bench", "label": "Bench"}]}
    def gone(*carried, more=()):
        out = ap.without_carried({"objects": [*record["objects"], *more]}, {"carried": list(carried)})
        return [o["objectId"] for o in out["objects"] if o.get(wm.LEFT_OUT)]
    assert gone("wooden back-carrier with two sacks and a red cord") == ["carrier"] and gone("umbrella") == []
    assert gone("bench", more=[{"objectId": "bench2", "label": "Bench"}]) == [], "which of the two nobody knows"


# --- the words ---------------------------------------------------------------------------------------------------------------


def test_a_close_up_whose_focus_is_on_what_the_hands_hold_shows_them():
    shot = {"composition": "Only the face and the paper tag.", "focus": "The eyes, and the tag held in both hands."}
    assert words.hands_shown(shot, focus=True) and not words.hands_shown(shot)
    assert words.hands_shown({"composition": "얼굴과 꼬리표만.", "focus": "손에 들린 꼬리표"}, focus=True)


def test_a_room_goes_by_its_name_and_a_thing_by_words():
    record = {"rooms": [{"roomId": "L_HALL", "label": "the long hall"}, {"roomId": "L_SHED", "label": ""}]}
    assert wm.room_names(record) == {"L_HALL": "the long hall"}
    assert provider_text.clean("in L_HALL, beyond it L_SHED", wm.room_names(record)) == "in the long hall, beyond it the place"
    assert provider_text.things_spoken("beside glove_rack at 2.35:1, C_MINA, a _x_ and Well_done") == "beside glove rack at 2.35:1, C_MINA, a _x_ and Well_done"


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_only_an_approved_picture_is_worded_so(monkeypatch, on):
    monkeypatch.setattr(provider_text, "things_spoken", lambda text: text + " THINGS")
    monkeypatch.setattr(wm, "room_names", lambda _r: asked_for.append(1) or {})
    asked_for: list[int] = []
    state, asked = await draw(monkeypatch, approved_doc(), on=on)
    assert asked is not None and (" THINGS" in state.runs.frame["sentPrompt"]) is on and bool(asked_for) is on
