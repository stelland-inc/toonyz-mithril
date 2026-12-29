"""Spatial ownership, stage 5: the camera, the people who touch and the things of the opening as they were approved (free replays of six
stories, 2026-12-29): one of two people approved as equally far off was planned six times farther; he held the arm of somebody four
metres away; a wide view of the stream was seen from inside the mill; "the mat in the foreground" was told to be left out.
Only with ``rc4_picture_from_approved_enabled``. Invented things and places. Offline and $0."""

from __future__ import annotations

import copy
import math

import pytest

from app.core import provider_text, rc3_first_picture, rc3_state_v2
from app.core import rc3_frame_prompt as fp
from app.core import rc3_scene_graph as sg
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


HALL = {**MEADOW, "objects": [], "openings": []}


def _at(**where):
    return {e: {"entityId": e, "name": e, "x": float(x), "y": float(y), "room": "meadow", "zoneId": "z", "posture": how, "lying": False, "height": 1.7, "top": 1.7}
            for e, (x, y, how) in where.items()}


def test_two_who_hold_the_same_one_do_not_stand_in_each_other():
    placed = _at(C_A=(4, 6, "standing"), C_G=(3, 6, "standing"), C_B=(8, 6, "sitting"))
    out, held = wm.in_each_others_arms(HALL, placed, [["C_A", "C_B"], ["C_B", "C_G"]], set(), {})
    assert len(held) == 2 and _between({"placed": out}, "C_A", "C_G") >= 2 * wm.BODY and out["C_B"] == placed["C_B"]


@pytest.mark.parametrize("said", ["넓은 구도에 지게가 선명하게 드러난다.", "A wide shot reveals the back-carrier with rice around them."])
def test_the_framing_tells_what_is_in_plain_sight(said):
    shot = {"shot_id": "S1", "scene_id": "A", "entry_state": "Ana waits.", "composition": said, "focus": said, "acting": []}
    assert words.comes_to_light({"shots": [shot]}, "S1", CACHE) == set()


def test_only_who_is_in_the_picture_is_in_the_way_of_two():
    """He hid under the mat, on record right between the two (paid test 5D-4 S01_SH06)."""
    placed = _at(C_A=(4, 6, "standing"), C_G=(4.5, 6, "standing"), C_B=(5, 6, "standing"))
    out, held = wm.in_each_others_arms(HALL, placed, [["C_A", "C_B"]], set(), {}, {"C_A", "C_B"})
    assert held and _between({"placed": out}, "C_A", "C_B") <= 0.46
    out, held = wm.in_each_others_arms(HALL, placed, [["C_A", "C_B"]], set(), {})
    assert held and _between({"placed": out}, "C_A", "C_B") <= wm.HOLDS and min(_between({"placed": out}, e, "C_G") for e in ("C_A", "C_B")) >= 2 * wm.BODY


def test_nobody_is_brought_into_the_furniture():
    table = {"objectId": "table", "label": "Table", "room": "meadow", "box": [6.6, 5.4, 7.7, 6.6], "z": [0.0, 0.8]}
    out, held = wm.in_each_others_arms({**HALL, "objects": [table]}, _at(C_A=(4, 6, "standing"), C_B=(8, 6, "sitting")), [["C_A", "C_B"]], set(), {})
    a = out["C_A"]
    assert held and not (6.6 < a["x"] < 7.7 and 5.4 < a["y"] < 6.6)


def test_who_holds_two_far_apart_stands_still_and_they_come():
    placed = _at(C_A=(2, 3, "standing"), C_B=(8, 3, "standing"), C_G=(5, 8.5, "standing"))
    out, held = wm.in_each_others_arms(HALL, placed, [["C_A", "C_B"], ["C_B", "C_G"]], set(), {})
    assert len(held) == 2 and out["C_B"] == placed["C_B"]
    for e in ("C_A", "C_G"):
        assert wm._point_segment((out[e]["x"], out[e]["y"]), (placed[e]["x"], placed[e]["y"]), (8.0, 3.0)) <= wm.APPROVED_REACH


def test_nobody_leaves_their_room_for_who_sits_deep_in_the_other():
    placed, _ = wm.place_people(FLAT, INSIDE)
    placed["C_B"]["posture"] = "sitting"
    out, held = wm.in_each_others_arms(FLAT, placed, [["C_A", "C_B"]], set(), {"door": "open"})
    assert {e: p["room"] for e, p in out.items()} == {e: p["room"] for e, p in placed.items()}
    assert not held or _between({"placed": out}, "C_A", "C_B") <= wm.HOLDS


def test_a_pair_that_ends_apart_is_not_said_to_be_together(monkeypatch):
    real = wm.in_each_others_arms
    monkeypatch.setattr(wm, "in_each_others_arms", lambda record, placed, *a: (placed, real(record, placed, *a)[1]))
    made = plan([f("C_A", "left"), f("C_B", "right")], [ANA, BEN], together=True, approved={"doorways": {}, "touching": [["C_A", "C_B"]]})
    assert _between(made, "C_A", "C_B") > wm.HOLDS and not made.get("together") and not made.get("pairs")


def test_a_camera_spot_the_place_does_not_have_breaks_nothing():
    made = plan([f("C_B", "center")], INSIDE, record=FLAT, doors={"door": "closed"}, cameraZone="z_nowhere", approved={"doorways": {}, "cameraRoom": "flat"})
    assert made["camera"]


def test_only_the_two_who_touch_lose_their_pose_and_distance():
    """With a third in the picture the pose of all three was dropped (review H1)."""
    cast = [{"entityId": e, "name": e[2:]} for e in ("C_ANA", "C_BEN", "C_GIA")]
    staged = "\n".join(f"In frame: {c['name']}, sitting, calm, wearing coat." for c in cast)
    placed = {c["entityId"]: {"x": 1.0 + i, "y": 3.0, "room": "R", "name": c["name"], "top": 1.7} for i, c in enumerate(cast)}
    how = {"look": None, "staging": staged, "performance": None, "looks_at": {}, "feelings": {}, "touching": True}
    made = {"placed": placed, "camera": {"x": 2.0, "y": 0.0, "z": 1.6, "yaw": 0.0, "hfov": 60.0, "pitch": 0.0}, "view": {"items": []}}
    def said(arms):
        return ["sitting" in x.lower() for x in fp.who_lines({"visibleCast": cast, "framing": {"size": "MS"}}, made, arms=arms, **how)]
    assert said(None) == [False] * 3 and said({"C_ANA", "C_BEN"}) == [False, False, True]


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
    assert len(held) == 2 and max(_between({"placed": out}, e, "C_B") for e in ("C_A", "C_G")) <= 0.56 and out["C_B"] == placed["C_B"]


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
    table = {"objectId": "table", "label": "Table"}
    assert gone("basket of vegetables", more=[table]) == gone("toy table", more=[table]) == [], "no table is carried"
    assert gone("wooden back-carrier with two sacks and a red cord") == ["carrier"] and gone("umbrella") == []
    assert gone("bench", more=[{"objectId": "bench2", "label": "Bench"}]) == [], "which of the two nobody knows"


# --- the words ---------------------------------------------------------------------------------------------------------------


def test_a_close_up_whose_focus_is_on_what_the_hands_hold_shows_them():
    shot = {"composition": "Only the face and the paper tag.", "focus": "The eyes, and the tag held in both hands."}
    assert words.hands_shown(shot, focus=True) and not words.hands_shown(shot)
    for no in ("The door 손잡이.", "문 손잡이", "손님의 얼굴", "the second hand of the clock", "Her face; her hands stay out of frame.", "On the other hand, her face.", "Her hands never show.", "손은 화면 밖에"):
        assert not words.hands_shown({"composition": "", "focus": no}, focus=True), no
    assert words.hands_shown({"composition": "얼굴과 꼬리표만.", "focus": "손에 들린 꼬리표"}, focus=True)


def test_a_room_goes_by_its_name_and_a_thing_by_words():
    record = {"rooms": [{"roomId": "L_HALL", "label": "the long hall"}, {"roomId": "L_SHED", "label": ""}]}
    assert wm.room_names(record) == {"L_HALL": "the long hall"}
    assert provider_text.clean("in L_HALL, beyond it L_SHED", wm.room_names(record)) == "in the long hall, beyond it the place"
    ids = provider_text.thing_ids({"objects": [{"objectId": "glove_rack", "label": "not_an_id"}, {"objectId": "bench"}]}, None)
    assert ids == {"glove_rack"}
    names = {**{k: k.replace("_", " ") for k in ids}, **wm.room_names(record)}
    said = provider_text.known_spoken("From the L_HALL, beside glove_rack에, 'jisoo_92', a/glove_rack.png, my_glove_rack, glove_rack.", names)
    assert provider_text.known_spoken("the long hall (L_HALL), BG:L_HALL, L_HALL에서", names, bare=True) == "the long hall (L_HALL), BG:L_HALL, the long hall에서"
    assert said == "From the long hall, beside glove rack에, 'jisoo_92', a/glove_rack.png, my_glove_rack, glove rack."


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_only_an_approved_picture_is_worded_so(monkeypatch, on):
    monkeypatch.setattr(provider_text, "known_spoken", lambda text, _names, bare=False: text + " THINGS")
    monkeypatch.setattr(wm, "room_names", lambda _r: asked_for.append(1) or {})
    asked_for: list[int] = []
    state, asked = await draw(monkeypatch, approved_doc(), on=on)
    assert asked is not None and (" THINGS" in state.runs.frame["sentPrompt"]) is on and bool(asked_for) is on


# --- the first picture is the first moment (paid test 5D-4, 2026-12-29) ----------------------------------------------------------


def test_the_opening_has_the_last_word_over_what_the_whole_shot_does():
    shot = {"entry_state": "Ana crouches by the water.", "composition": "They walk home, seen from behind.", "focus": "the door"}
    now, before = words.lines(shot, ["Shelf"], opening_last=True), words.lines(shot, ["Shelf"])
    assert now[0].startswith(words.WHOLE_SHOT) and "walk home" in now[0] and now[2] == f"{words.FIRST_MOMENT} “Ana crouches by the water.”"
    assert before[0] == "“Ana crouches by the water.”" and before[2] == now[1] and "leave it out: Shelf" in now[1]
    assert words.lines({"entry_state": "She waits."}, [], opening_last=True) == ["“She waits.”"]


CACHE = {"objects": [{"objectId": "carrier", "label": "back-carrier with rice", "labelKo": "쌀가마를 얹은 지게"}, {"objectId": "willow", "label": "old willow tree", "labelKo": "버드나무"}]}


@pytest.mark.parametrize("opening,later,hidden", [
    ("오른쪽에 버드나무가 있다.", "가지를 젖히자 지게가 훤히 모습을 드러낸다.", {"carrier"}),
    ("오른쪽에 버드나무가 있다.", "가지가 걷히며 드러난 지게 앞에서 멈춘다.", {"carrier"}),
    ("버드나무 아래 지게가 서 있다.", "가지를 젖히자 지게가 모습을 드러낸다.", set()),
    ("오른쪽에 버드나무가 있다.", "지게를 진 막동이 걷고, 두두리의 얼굴이 드러난다.", set()),
    ("A willow tree stands on the right.", "He parts the branches to reveal the back-carrier with rice.", {"carrier"}),
    ("A willow tree stands on the right.", "The back-carrier with rice comes into view.", {"carrier"}),
    ("A willow tree stands on the right.", "He lifts the back-carrier with rice and his face appears.", set()),
    ("A willow tree stands on the right.", "The moon reveals his face as he passes the back-carrier with rice.", set()),
    # review N1: ordinary words of where things stand
    ("Ana waits.", "The back-carrier with rice appears at the left of the frame, Ana at the right.", set()),
    ("Ana waits.", "The camera turns, revealing her smile near the back-carrier with rice.", set()),
    ("Ana waits.", "From behind the old willow tree appears the edge of the roof.", set()),
    ("Ana waits.", "It never reveals the back-carrier with rice.", set()),
    ("막동이 서 있다.", "지게가 놓인 마당에 드러눕는다.", set()), ("막동이 서 있다.", "나타난 남자가 지게에 앉는다.", set()),
    ("Ana waits.", "The cloth slips, revealing the willow tree branches.", set()), ("막동이 서 있다.", "드러난 지게 끈을 잡는다.", set()),
    ("막동이 서 있다.", "지게가 드러나지 않는다.", set()), ("막동이 서 있다.", "버드나무가 선 길로 남자가 모습을 드러낸다.", set()),
    ("막동이 서 있다.", "드러난 버드나무의 그늘에 남자가 있다.", set())])
def test_what_the_shot_brings_to_light_is_hidden_in_its_first_picture(opening, later, hidden):
    direction = {"shots": [{"shot_id": "S1", "scene_id": "A", "entry_state": opening, "exit_state": later}]}
    assert words.comes_to_light(direction, "S1", CACHE) == hidden
    marked = ap.without_hidden(CACHE, {"direction": direction}, "S1", {"holding": {}, "stayedAt": {}})["objects"]
    assert {o["objectId"] for o in marked if o.get(wm.LEFT_OUT)} == hidden
    assert ap.without_hidden(CACHE, {"direction": direction}, "S1", {"holding": {"C_A": [{"id": "carrier", "how": ""}]}, "stayedAt": {}}) is CACHE
    direction["shots"].insert(0, {"shot_id": "S0", "scene_id": "A", "entry_state": "The back-carrier with rice stands there. 지게가 서 있다."})
    assert words.comes_to_light(direction, "S1", CACHE) == set(), "it was seen before"


def test_a_spot_at_a_door_puts_nobody_in_the_door():
    record = {"openings": [{"label": "plank door of the mill"}], "rooms": [{"label": "Stream by the mill"}, {"label": "Inside the mill"}]}
    said = "In frame: Ana in the plank door of the mill side of Stream by the mill, across the door from the plank door of the mill side of Inside the mill, kneeling"
    assert fp.by_the_door(said, record) == "In frame: Ana in Stream by the mill, beside the plank door of the mill, kneeling"
    assert fp.by_the_door("In frame: Ana in the kitchen", record) == "In frame: Ana in the kitchen" and fp.by_the_door(None, record) is None


# --- a request says one thing (what the 43 pictures of paid test 5D-4 and their requests showed) ---

def test_a_feeling_moves_the_face_and_the_opening_the_arms():
    said = ("PERFORMANCE (keep exactly):\nCorvin: clearly eyes narrowed, lips pressed, arms crossed; looking at lane door. Over the shot: wait with folded hands.\n"
            "Mak: strongly long breath out, hand to the chest; looking at Choi.\nRusk: open anger, hands first; looking at Mak.\nAna: slightly hands fidgeting.")
    assert fp.face_only(said) == (
        "PERFORMANCE (keep exactly):\nCorvin: clearly eyes narrowed, lips pressed; looking at lane door. Over the shot: wait with folded hands.\n"
        "Mak: strongly long breath out; looking at Choi.\nRusk: open anger, hands first; looking at Mak.\nAna: slightly hands fidgeting.")
    assert fp.face_only(None) is None


def test_a_door_is_called_what_the_place_calls_it(monkeypatch):
    said = "wooden front door giving onto the lane, opening inward into the Hall"
    graph = {"geography": {"openings": [{"opening_id": "D1", "description": said}, {"opening_id": "D9", "description": "a hatch"}, {"opening_id": "D2"}]}}
    monkeypatch.setattr(sg, "_current_graph_with", lambda *_a: graph)
    monkeypatch.setattr(sg, "_scene", lambda g: g)
    record = {"openings": [{"openingId": "lane", "stagingIds": ["D1"], "label": "lane door"}, {"openingId": "D2", "label": "back door"}]}
    names = ap.doors_by_name({}, "S1", record)
    assert names == {said: "lane door"}
    line = fp.by_name(f"In frame: Ana at screen right, in the middle of Hall, standing, facing {said}.", names)
    assert fp._staged(line)["people"] == {"Ana": "in the middle of Hall, standing"}
    assert fp.by_name(f"Ana: calm; looking at {said}. Over the shot: wait.", names) == "Ana: calm; looking at lane door. Over the shot: wait."
    assert fp.by_name(None, names) is None and fp.by_name("x", {}) == "x"
    monkeypatch.setattr(sg, "_current_graph_with", lambda *_a: None)
    assert ap.doors_by_name({}, "S1", {}) == {}


def test_deep_to_the_chest_names_no_chest():
    record = {"objects": [{"objectId": "chest", "label": "map chest"}], "openings": []}
    shot = {"entry_state": "Rusk stands on the walk.", "composition": "Rusk plunges chest-deep into the water.", "acting": []}
    assert "chest" in words.named(shot, record) and "chest" not in words.named(words.without_measures(shot), record)
    assert "chest" in words.named(words.without_measures({**shot, "composition": "Rusk opens the map chest."}), record)
    assert words.without_measures(None) is None and shot["composition"].endswith("into the water.")


@pytest.mark.parametrize(("state", "said"), [("closed", "closed"), ("open", "open"), ("ajar", "ajar")])
def test_an_approved_door_out_of_view_is_told_as_it_is(state, said):
    record = frame._record()
    door = record["openings"][0]
    away = frame._plan(record, at=(2.0, 2.5), doors={door["openingId"]: state}, camera={"yaw": 180.0})
    away["view"]["items"] = [it for it in away["view"]["items"] if it["id"] != door["openingId"]]
    def lines(**more):
        return "\n".join(fp.place_lines(record, away, set(), set(), **more))
    line = f"{wm._cap(wm._the(door['label']))} is out of this camera's view, so not drawn; should any of it show after all, it is {said}."
    assert line in lines(from_approved=True)
    assert "should any of it show" not in lines(), "the old way is as it was"
    assert "should any of it show" not in lines(from_approved=True, opening={door["openingId"]}), "the approved opening tells of it"
    for way in ({"inDoorways": {"C_A": door["openingId"]}}, {"gaps": [{"openingId": door["openingId"], "label": door["label"], "state": "open", "room": "HALL", "roomLabel": "Hall",
                                                                                     "inView": False, "leaf": None, "walls": {}, "things": [], "people": [], "wide": 0.1}]}):
        kept = {k: away.pop(k, None) for k in way}
        away.update(way)
        try:
            assert "should any of it show" not in lines(from_approved=True), "somebody stands in it, or the camera looks through it"
        finally:
            away.update(kept)
    away["doors"] = {}
    assert "should any of it show" not in lines(from_approved=True)


def test_what_somebody_holds_of_a_door_reads_as_a_sentence():
    names = {"iron gate, opening into the yard": "river gate"}
    assert fp.by_name("gripping the bar of iron gate, opening into the yard, standing", names) == "gripping the bar of the river gate, standing"
    assert fp.by_name("beside the iron gate, opening into the yard.", names) == "beside the river gate."
    assert fp.by_name("facing front door, near door", {"front door": "Lane Door", "door": "Back Door"}) == "facing Lane Door, near Back Door"
    assert fp.by_name("beside the wooden door of the closet", {"wooden door": "Front Door"}) == "beside the wooden door of the closet"


def test_a_description_two_doors_share_names_neither(monkeypatch):
    graph = {"geography": {"openings": [{"opening_id": "D1", "description": "wooden door"}, {"opening_id": "D2", "description": "Wooden door"}]}}
    monkeypatch.setattr(sg, "_current_graph_with", lambda *_a: graph)
    monkeypatch.setattr(sg, "_scene", lambda g: g)
    assert ap.doors_by_name({}, "S1", {"openings": [{"openingId": "D1", "label": "Yard Door"}, {"openingId": "D2", "label": "Front Door"}]}) == {}


# --- a thing is described as it is now, not as its scene began (paid test 5D-5, 2026-12-29) ---

@pytest.mark.parametrize(("look", "told", "left"), [
    ("a narrow flat-bottomed boat on a rope", "rope slipped off the iron ring", "a narrow flat-bottomed boat"),
    ("a narrow, flat-bottomed boat on a rope", "boat glides out, its rope slipped off", "a narrow, flat-bottomed boat"),
    ("Round hatbox with a lid, a ribbon and holes punched in the side", "its lid is off", "Round hatbox with a ribbon and holes punched in the side"),
    ("A navy jacket, white basting threads still in it, one sleeve missing", "both sleeves are now attached", "A navy jacket, white basting threads still in it"),
    ("ceramic ink pot filled with black ink", "knocked onto its side spilling black ink", "ceramic ink pot"),
    ("great city map drawn in living ink with glowing sparks", "flooded with ink, putting out every spark", "great city map"),
    ("lit iron lantern", ap.OUT, "iron lantern"), ("lit iron lantern", "hung on a nail", "lit iron lantern"), ("A brass oil lamp, lit", ap.OUT, "A brass oil lamp"),
    ("a well-lit shop window", ap.OUT, "a well-lit shop window"), ("A white silk gown with pearl buttons", "its buttons are torn off", "A white silk gown"),
    ("An old sled with a tow rope", "its rope is cut", "An old sled"), ("wooden single bed with beige bedding", "bedding torn", "wooden single bed"),
    ("A small, leather-bound book with a brass clasp", "the book falls open", "A small, leather-bound book with a brass clasp"),
    ("A coat with three buttons", "one of its three coins falls out", "A coat with three buttons"), ("Large glass, half full of milk", "the milk is spilled", "Large glass"),
    ("Small sack of potatoes", "one potato rolls away", "Small sack of potatoes"), ("oak bucket with iron hoops", "emptied of water", "oak bucket with iron hoops"),
    ("Giant pumpkin as big as an armchair, sitting on a wooden pallet", "split wide open", "Giant pumpkin as big as an armchair, sitting on a wooden pallet"),
    ("a small rowboat tied to a wooden post", "its rope is untied from the post", "a small rowboat"), ("a boat moored to an iron ring", "rope slipped off the ring", "a boat"),
    ("a cart covered by a canvas sheet", "the canvas is pulled off", "a cart"), ("a paper lantern lit from inside", ap.OUT, "a paper lantern"),
    ("a stone lamp hanging from the ceiling", "knocked down", "a stone lamp hanging from the ceiling"), ("A sword sheathed in a leather scabbard", "drawn out of its scabbard", "A sword"),
    ("A gold ring with a red stone", "the stone has fallen out", "A gold ring"), ("An oil painting in a gilt frame", "the frame is cracked", "An oil painting"),
    ("a wooden swing on two ropes", "one of the ropes snaps", "a wooden swing"), ("a flower bed by the wall", "the wall falls on it", "a flower bed by the wall"),
    ("줄에 묶인 배", "rope slipped off", "줄에 묶인 배"), ("with a rope", "rope", "with a rope"), ("", "x", "")])
def test_what_has_changed_is_not_said_the_old_way(look, told, left):
    assert ap.without_told(look, told) == left


def _changing(monkeypatch, notes, *, events=None, states=None, names=("Ana", "Ben")):
    shots = [{"shot_id": f"S{k + 1}", "not_staged": n, "events": (events or {}).get(k) or []} for k, n in enumerate(notes)]
    graph = {"shots": shots, "geography": {"openings": [{"opening_id": "D1"}]}}
    people = {"C_A": {"name": names[0]}, "C_B": {"name": names[1]}}
    walked = [{"characters": people, "props": (states or {}).get(k) or {}} for k in range(len(shots))]
    monkeypatch.setattr(sg, "_current_graph_with", lambda *_a: graph)
    monkeypatch.setattr(sg, "_scene", lambda g: g)
    monkeypatch.setattr(sg, "walk", lambda *_a, **_k: (walked, []))
    return lambda shot, shown=("C_A",): ap.become({}, shot, set(shown))


def _note(what, thing="boat", timing="during", **more):
    return {"entity_id": thing, "what": what, "timing": timing, "why": "no_field", **more}


def _over(what):
    return f"What has happened to it before this picture, or is so by now, whatever its picture or the room's shows: {what}. Only what came of it is seen."


def _is(what):
    return f"Now, whatever its picture or the room's shows: {what}."


def test_what_became_of_a_thing_holds_in_the_pictures_after_it(monkeypatch):
    of = _changing(monkeypatch, [[_note("Ben slips its rope.")], [], [_note("rolls over", timing="before")], [_note("the hull rolls back", timing="before")]])
    assert of("S1") == {} and of("S9") == {}, "it happens in this shot, after its first picture"
    assert of("S2") == {"boat": {"now": _over("someone slips its rope"), "told": "Ben slips its rope", "called": ["boat"]}}, "nobody outside the picture is named"
    assert of("S2", ("C_A", "C_B"))["boat"]["now"] == _over("Ben slips its rope")
    assert of("S3")["boat"] == {"now": _over("someone slips its rope; then rolls over"), "told": "Ben slips its rope; rolls over", "called": ["boat"]}
    assert of("S4")["boat"]["now"] == _over("someone slips its rope; then the hull rolls back"), "of the same part of it the last word counts"


def test_what_is_under_way_is_told_once_it_is_over(monkeypatch):
    of = _changing(monkeypatch, [[_note("its rope slips off", timing="under_way")], []])
    assert of("S1") == {}, "the picture's own words tell what is going on in it"
    assert of("S2")["boat"]["now"] == _over("its rope slips off")


@pytest.mark.parametrize("note", [_note("x", thing="C_A"), _note("x", thing="D1"), _note("x", thing=None), _note("x", why="unclear"), _note("x", timing="unclear"),
                                  _note(" "), _note("x", replaces="place"), _note("x", replaces="holder"), _note("x", replaces="presence")])
def test_what_is_no_state_of_a_thing_is_not_told(monkeypatch, note):
    assert _changing(monkeypatch, [[note], []])("S2") == {}


def test_a_later_act_on_a_thing_ends_what_was_told_of_it(monkeypatch):
    act = {"verb": "push", "actor": "C_A", "target": "boat", "timing": "during"}
    of = _changing(monkeypatch, [[_note("its rope is slipped")], [], []], events={1: [act]})
    assert of("S2")["boat"]["now"] == _over("its rope is slipped"), "the act of this shot comes after its first picture"
    assert of("S3") == {"boat": {"now": "", "told": "its rope is slipped", "called": ["boat"]}}, "nothing is claimed, and the old words stay out"
    of = _changing(monkeypatch, [[_note("its lid torn half off", timing="before")], []], events={0: [act]})
    assert of("S1")["boat"]["now"] and not of("S2")["boat"]["now"], "in one shot too"


@pytest.mark.parametrize(("said", "names", "told"), [
    ("knocked over by Ben's heel with a clatter", ("Ana", "Ben"), "knocked over with a clatter"), ("Ana shuts it flat over Ben", ("Ana", "Ben"), "Ana shuts it flat"),
    ("wrenched shut by Ben until it stops", ("Ana", "Ben Hale"), "wrenched shut until it stops"), ("Mr. Pell opens it", ("Ana", "Mr. Pell"), "someone opens it"),
    ("the candle is put out by Ben", ("Ana", "Ben"), "the candle is put out"), ("held up by Ben with a rope", ("Ana", "Ben"), "held up with a rope"),
    ("the old man slips it", ("Ana", "The Old Man"), None), ("knocked over by Ben's left heel", ("Ana", "Ben"), None), ("covered with Ben's grey coat", ("Ana", "Ben"), None), ("Ben's coat lies on it", ("Ana", "Ben"), None),
    ("falls while Ben runs", ("Ana", "Ben"), None), ("pulled out from under Ben", ("Ana", "Ben"), "pulled"), ("the innkeeper wipes it", ("Ana", "Innkeeper"), None),
    ("만수가 연다", ("Ana", "만수"), None), ("Ben and Ana lift it", ("Ana", "Ben"), None), ("benches are stacked on it", ("Ana", "Ben"), "benches are stacked on it")])
def test_nobody_who_is_not_in_the_picture_is_named(monkeypatch, said, names, told):
    assert _changing(monkeypatch, [[_note(said)], []], names=names)("S2")["boat"]["now"] == (_over(told) if told else "")


def test_a_fire_that_went_out_and_what_was_damaged(monkeypatch):
    states = {0: {"lamp": {"condition": "sooty"}, "vase": {"condition": "chipped"}, "cup": {"condition": "damaged: cracked"}, "fire": {"condition": "burning"}},
              1: {"lamp": {"condition": "sooty; damaged: glass shattered; burned, the fire is out", "description": "lit lamp"}, "vase": {"condition": "chipped"},
                  "cup": {"condition": "damaged: cracked"}, "fire": {"condition": "burning"}, "letter": {"condition": "burned, the fire is out, only ash is left", "description": "a letter"}}}
    of = _changing(monkeypatch, [[], []], states=states, events={0: [{"verb": "damage", "target": "cup", "timing": "before", rc3_first_picture.AT_CUT: True}]})
    assert {k: v["now"] for k, v in of("S1").items()} == {"cup": _is("damaged: cracked")}, "before the scene's first picture; what burned from the start is no change"
    assert {k: v["now"] for k, v in of("S2").items()} == {"lamp": _is(f"damaged: glass shattered; {ap.OUT}"), "cup": _is("damaged: cracked"),
                                                         "letter": _is("burned, the fire is out, only ash is left")}


def test_a_note_that_makes_the_condition_untrue_wins(monkeypatch):
    states = {1: {"map": {"condition": "damaged: every spark is out"}}, 2: {"map": {"condition": "damaged: every spark is out"}}}
    of = _changing(monkeypatch, [[], [_note("every spark glows again", thing="map", replaces="condition")], []], states=states)
    assert of("S2")["map"]["now"] == _is("damaged: every spark is out") and of("S3")["map"]["now"] == _over("every spark glows again")
    again = _changing(monkeypatch, [[], [_note("every spark glows again", thing="map", replaces="condition")], [], []], states={**states, 3: states[2]},
                      events={2: [{"verb": "damage", "target": "map", "timing": "during"}]})
    assert again("S4")["map"]["now"] == _is("damaged: every spark is out"), "damaged anew"


def test_a_lamp_put_out_with_a_detail_and_a_condition_from_the_start(monkeypatch):
    out = "burned, the fire is out: doused in water"
    states = {0: {"lamp": {}, "hearth": {"condition": "burning"}, "boat": {"condition": "tied to a ring"}},
              1: {"lamp": {"condition": out, "description": "lit lamp"}, "hearth": {"condition": out}, "boat": {"condition": "tied to a ring"}}}
    of = _changing(monkeypatch, [[], []], states=states, events={0: [{"verb": "push", "target": "boat", "timing": "before", rc3_first_picture.AT_CUT: True}]})
    assert {k: v["now"] for k, v in of("S2").items()} == {
        "lamp": _is(f"{ap.OUT}: doused in water"), "hearth": _is(f"{ap.NO_LONGER}: doused in water")}, "a push writes no condition"


def test_one_change_does_not_hide_another_that_only_shares_a_name(monkeypatch):
    of = _changing(monkeypatch, [[_note("Ana breaks its left leg")], [_note("Ana paints its left arm")], []])
    assert of("S3")["boat"]["now"] == _over("Ana breaks its left leg; then Ana paints its left arm")


def test_what_the_approved_words_may_call_a_thing():
    doc = {"assets": [{"asset_id": "ITEM:trumpet_case", "description": "검은 트럼펫 가방"}, {"asset_id": "ITEM:I_CAN_2", "description": "Tin can"}]}
    assert ap._called(doc, "trumpet_case") == ["trumpet case", "가방"] and ap._called(doc, "I_CAN_2") == ["can"] and ap._called({}, "P_WATERING_CAN") == ["watering can"]
    assert ap._called({"assets": [{"asset_id": "ITEM:PR_LAMP", "description": "천장에 긴 줄로 매달려 있다."}]}, "PR_LAMP") == ["lamp"], "a sentence ends in a verb"


@pytest.mark.parametrize(("words", "name", "there"), [
    ("Ana kneels by the opened trumpet case.", "trumpet case", True), ("A tipped watering can lies on the path", "watering can", True), ("Ana looks at Ben's map", "map", True),
    ("Ana leans on the map chest", "map", False), ("before the iron river gate", "iron", False), ("They watch the door", "watch", False), ("the glass street door", "glass", False),
    ("both hands can be seen", "can", False), ("열린 검은 가방을 본다", "가방", True), ("손가방을 본다", "가방", False)])
def test_whether_the_approved_words_speak_of_a_thing(words, name, there):
    assert fp._names(words, name) is there


def test_a_changed_thing_is_named_by_what_it_still_is():
    spec = {"props": [{"entityId": "boat", "heldBy": None, "description": "flat boat on a rope"}, {"entityId": "lamp", "heldBy": "C_A", "description": "lit lamp."},
                      {"entityId": "cup", "heldBy": "C_A", "description": "cup with a handle"}]}
    record = {"objects": [{"objectId": "boat", "label": "small boat", "look": "a flat boat on a rope"}, {"objectId": "box", "look": "a box on a rope"}]}
    became = {"boat": {"now": "", "told": "rope slipped"}, "lamp": {"now": "x", "told": ap.OUT}}
    new, place, staging, acting = fp.as_it_is(spec, record, became, "Ana, holding lit lamp, cup; Ben beside the hall lit lamp, holding lit lamp oil; near lit lamp (wet)", "Ana: calm; looking at flat boat on a rope. Over the shot: wait.")
    assert [p["description"] for p in new["props"]] == ["flat boat", "lamp", "cup with a handle"] and spec["props"][0]["description"] == "flat boat on a rope"
    assert [o["look"] for o in place["objects"]] == ["a flat boat", "a box on a rope"] and record["objects"][0]["look"] == "a flat boat on a rope"
    assert staging == "Ana, holding lamp, cup; Ben beside the hall lit lamp, holding lit lamp oil; near lamp (wet)", "no part of another thing's name"
    assert acting == "Ana: calm; looking at flat boat. Over the shot: wait."
    assert fp.as_it_is(spec, record, {}, None, "x")[1:] == (record, None, "x")


def test_the_whole_request_tells_a_changed_thing_once_and_as_it_is():
    record = frame._record()
    plan = frame._plan(record)
    item = next(it for it in plan["view"]["items"] if it["kind"] == "object" and not it.get("doorOf"))
    record = {**record, "objects": [{**o, "look": "a low thing on a rope"} if o["objectId"] == item["id"] else o for o in record["objects"]]}
    spec = {**frame._spec("MS"), "props": [{"entityId": "lamp", "heldBy": "C_NARIN", "description": "lit lamp"}, {"entityId": "pot", "heldBy": None, "description": "clay pot with ink"},
                                          {"entityId": "cup", "heldBy": None, "description": "cup"}]}
    words = {"entry_state": "Narin stands by the clay pot, and the cupboard.", "composition": "Narin and the cup."}
    became = {item["id"]: {"now": _over("its rope is slipped"), "told": "its rope is slipped"}, "lamp": {"now": _is(ap.OUT), "told": ap.OUT},
              "pot": {"now": _over("ink spilled"), "told": "ink spilled", "called": ["clay pot", "항아리"]}, "cup": {"now": _over("cracked"), "told": "cracked", "called": ["cup"]}}
    def lines(**more):
        return frame._compile(record=record, plan=plan, spec=spec, words=words, contacts=[], **more)["text"].split("\n")
    was, now = lines(), lines(became=became)
    assert any(x.startswith(f"- {item['label']}") and "on a rope" in x for x in was) and "lit lamp" in "\n".join(was) and "Before this picture" not in "\n".join(was)
    assert next(x for x in now if x.startswith(f"- {item['label']}")).endswith(_over("its rope is slipped")) and "on a rope" not in "\n".join(now)
    assert f"The lamp, where it shows. {_is(ap.OUT)}" in now and "lit lamp" not in "\n".join(now)
    assert f"The clay pot, where it shows. {_over('ink spilled')}" in now, "the opening names it"
    assert "cracked" not in "\n".join(now), "nobody has it, and the first picture's words do not name it"
    assert lines(became={}) == was
    words["entry_state"] = "나린이 젖은 항아리를 본다."
    assert f"The clay pot, where it shows. {_over('ink spilled')}" in lines(became=became), "in the story's own language"


def test_a_changed_thing_beyond_a_doorway_is_not_shown_the_old_way(monkeypatch):
    record, seen = frame._record(), []
    gap = {"openingId": "front_door", "label": "Front Door", "room": "HALL", "roomLabel": "Hall", "state": "open", "people": [], "things": [{"id": "boat", "label": "small boat", "look": "a boat on a rope"}, {"id": "box", "label": "box", "look": "a box on a rope"}]}
    monkeypatch.setattr(fp.rc4_background, "lines", lambda _record, plan, *_a, **_k: seen.append([t["look"] for t in plan["gaps"][0]["things"]]) or [])
    for name in ("told", "beyond"):
        if hasattr(fp.rc4_background, name):
            monkeypatch.setattr(fp.rc4_background, name, lambda *_a, **_k: [])
    frame._compile(record=record, plan={**frame._plan(record), "gaps": [gap]}, became={"boat": {"now": "", "told": "rope slipped"}})
    assert seen and all(x == ["a boat", "a box on a rope"] for x in seen) and gap["things"][0]["look"] == "a boat on a rope"
