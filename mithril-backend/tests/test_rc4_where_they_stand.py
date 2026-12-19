"""Where people stand when a zone is one point of a wide place and the Direction's words say more (shots 1-2, 1-4 and 3-5 of
2026-12-20): by the thing the words name, in the foreground, at the side of a doorway's close-up."""

from __future__ import annotations

import copy
import math

import pytest

from app.core import rc3_frame_prompt as fp
from app.core import rc3_world_model as wm
from app.core import rc4_background

MEADOW = {
    "schema": wm.SCHEMA, "placeKey": "BG:M", "version": 1, "status": "approved", "units": "m", "madeBy": wm.PLANNED,
    "rooms": [{"roomId": "meadow", "label": "meadow", "height": 8.0, "polygon": [[0, 0], [16, 0], [16, 16], [0, 16]]}],
    "openings": [],
    "objects": [
        {"objectId": "tree", "label": "Old Oak Tree", "labelKo": "늙은 참나무", "room": "meadow", "box": [4.0, 12.0, 7.0, 15.0], "z": [0, 6.0], "landmark": True},
        {"objectId": "bench", "label": "Bench", "labelKo": "벤치", "room": "meadow", "box": [0.5, 9.5, 1.0, 11.0], "z": [0, 0.8], "landmark": True}],
    "zones": [{"zoneId": "z_mid", "label": "middle", "room": "meadow", "at": [8.0, 6.0], "match": ["middle"]},
              {"zoneId": "z_edge", "label": "edge", "room": "meadow", "at": [1.0, 8.5], "match": ["edge"]}],
    "cast": [{"entityId": "C_A", "name": "Ana", "height": 1.6}, {"entityId": "C_B", "name": "Ben", "height": 1.3},
             {"entityId": "C_G", "name": "Gia", "height": 1.3}],
    "props": [], "pictures": []}
ANA = {"entityId": "C_A", "name": "Ana", "zone": "z_edge", "posture": "standing"}
BEN = {"entityId": "C_B", "name": "Ben", "zone": "z_mid", "posture": "standing"}
GIA = {"entityId": "C_G", "name": "Gia", "zone": "z_mid", "posture": "standing"}


def f(who, screen, depth="mid"):
    return {"entity_id": who, "screen": screen, "depth": depth}


def plan(in_frame, people, camera=None, previous=None, record=MEADOW, **extra):
    shot = {"shotId": "SH", "camera": camera or {"size": "MS", "angle": "eye", "toward": in_frame[0]["entity_id"]},
            "inFrame": in_frame, "people": people, "doors": {}, **extra}
    made = wm.shot_plan(copy.deepcopy(record), shot, previous=previous)
    assert made["ok"], made
    return made


def box(made, key):
    return next((i["box"] for i in made["view"]["items"] if i["id"] == key), None)


def test_the_record_is_sound():
    assert wm.validate(MEADOW) == []


# --- by the thing the words name -------------------------------------------------------------------------------------

TWO = [f("C_A", "left"), f("C_B", "right", "back")]
NAMED = {"tree": {"side": "right", "first": True}}


def test_somebody_in_front_of_the_tree_stands_there_when_nothing_else_shows_both():
    made = plan(TWO, [ANA, BEN], named=NAMED, stands={"C_B": "tree"})
    x, y = made["placed"]["C_B"]["x"], made["placed"]["C_B"]["y"]
    x0, y0, x1, y1 = MEADOW["objects"][0]["box"]
    assert math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1)) < 1.0
    assert box(made, "C_A")["uc"] < 0.5 < box(made, "C_B")["uc"] and box(made, "tree")["uc"] > 0.45


def test_without_words_about_it_everybody_stays_at_their_zone():
    made = plan(TWO, [ANA, BEN], named=NAMED)
    assert (made["placed"]["C_B"]["x"], made["placed"]["C_B"]["y"]) == (8.0, 6.0)


def test_a_shot_that_already_fits_moves_nobody():
    alone = plan([f("C_B", "center")], [ANA, BEN], stands={"C_B": "tree"})
    assert (alone["placed"]["C_B"]["x"], alone["placed"]["C_B"]["y"]) == (8.0, 6.0)


@pytest.mark.parametrize("change", ["near", "lying", "elsewhere", "unframed", "unknown"])
def test_who_is_not_moved_to_the_thing(change):
    placed, _ = wm.place_people(MEADOW, [ANA, BEN])
    in_frame, stands = TWO, {"C_B": "tree"}
    if change == "near":
        placed["C_B"].update(x=5.5, y=11.0)
    elif change == "lying":
        placed["C_B"]["lying"] = True
    elif change == "elsewhere":
        placed["C_B"]["room"] = "house"
    elif change == "unframed":
        in_frame = TWO[:1]
    else:
        stands = {"C_B": "pond"}
    assert wm.by_the_words(MEADOW, placed, in_frame, {}, stands) == []


# --- in the foreground -----------------------------------------------------------------------------------------------

THREE = [f("C_G", "center"), f("C_B", "right"), f("C_A", "left", "fore")]


@pytest.mark.parametrize("side", ["left", "right"])
def test_who_watches_from_the_foreground_is_near_the_camera_at_that_side(side):
    other = "right" if side == "left" else "left"
    before = plan([f("C_G", "left"), f("C_B", "right")], [ANA, BEN, GIA], camera={"size": "MS", "angle": "eye", "toward": "C_G"})
    made = plan([f("C_G", "center"), f("C_B", other), f("C_A", side, "fore")], [ANA, BEN, GIA],
                camera={"size": "MLS", "angle": "eye", "toward": "C_G"}, previous=before)
    ana = box(made, "C_A")
    assert (ana["uc"] < 0.35) if side == "left" else (ana["uc"] > 0.65)
    assert ana["depth"] < min(box(made, "C_G")["depth"], box(made, "C_B")["depth"])
    assert wm._hidden_behind(made["view"], THREE) < 0.5


def test_the_others_stay_where_the_shot_before_had_them():
    before = plan([f("C_G", "left"), f("C_B", "right")], [ANA, BEN, GIA], camera={"size": "MS", "angle": "eye", "toward": "C_G"})
    made = plan(THREE, [ANA, BEN, GIA], camera={"size": "MLS", "angle": "eye", "toward": "C_G"}, previous=before)
    assert not {"C_B", "C_G"} & set(wm.moved_since(made["placed"], before, MEADOW))


def test_who_counts_as_far_in_the_foreground():
    placed, _ = wm.place_people(MEADOW, [ANA, BEN, GIA])
    assert wm.far_in_the_foreground(placed, THREE) == "C_A"
    assert wm.far_in_the_foreground(placed, [*THREE[:2], f("C_A", "left")]) is None  # not in the foreground
    assert wm.far_in_the_foreground(placed, [*THREE[:2], f("C_A", "center", "fore")]) is None  # at no side
    assert wm.far_in_the_foreground(placed, THREE[2:]) is None  # nobody else
    near = {**placed, "C_A": {**placed["C_A"], "x": 6.0, "y": 6.0}}
    assert wm.far_in_the_foreground(near, THREE) is None
    assert wm.far_in_the_foreground({**placed, "C_A": {**placed["C_A"], "lying": True}}, THREE) is None


def test_the_sketch_shows_only_who_is_in_the_picture():
    made = plan([f("C_B", "center")], [ANA, BEN, GIA])
    assert {i["id"] for i in made["view"]["items"] if i["kind"] == "person"} <= {"C_B"}


# --- a close-up of a doorway's floor ---------------------------------------------------------------------------------

FLAT = {
    "schema": wm.SCHEMA, "placeKey": "BG:F", "version": 1, "status": "approved", "units": "m", "madeBy": wm.PLANNED,
    "rooms": [{"roomId": "flat", "label": "flat", "height": 2.4, "polygon": [[0, 0], [3.6, 0], [3.6, 4.6], [0, 4.6]]},
              {"roomId": "hall", "label": "corridor", "height": 2.4, "polygon": [[0, -1.6], [5, -1.6], [5, -0.12], [0, -0.12]]}],
    "openings": [{"openingId": "door", "kind": "door", "label": "Front Door", "rooms": ["flat", "hall"], "span": [[2.2, 0.0], [3.1, 0.0]],
                  "height": 2.05, "leverHeight": 1.0, "hinge": [3.1, 0.0], "swingInto": "hall", "stagingIds": ["door"]}],
    "objects": [{"objectId": "window", "label": "Corridor Window", "room": "hall", "box": [1.8, -1.6, 3.6, -1.45], "z": [0.9, 1.9], "landmark": True}],
    "zones": [{"zoneId": "z_in", "label": "entry", "room": "flat", "at": [2.65, 0.9], "match": ["entry"]},
              {"zoneId": "z_out", "label": "outside", "room": "hall", "at": [2.65, -0.8], "match": ["outside"]}],
    "cast": [{"entityId": "C_A", "name": "Ana", "height": 1.6}, {"entityId": "C_B", "name": "Ben", "height": 1.85}], "props": [], "pictures": []}
INSIDE = [{**ANA, "zone": "z_in"}, {**BEN, "zone": "z_out"}]


def threshold(side="left"):
    return plan([f("C_A", side)], INSIDE, record=FLAT, camera={"size": "CU", "angle": "low", "toward": "door", "detail": True},
                floor=True, doors={"door": "open"})


@pytest.mark.parametrize("side", ["left", "right"])
def test_the_feet_are_at_their_side_and_the_doorway_is_in_the_middle(side):
    made = threshold(side)
    cam, ana = made["camera"], made["placed"]["C_A"]
    assert math.hypot(cam["x"] - ana["x"], cam["y"] - ana["y"]) > 0.35  # the camera does not lie under her
    at = wm.project(wm.pose_of(cam), (2.65, 0.0, 0.2), 16 / 9)
    assert 0.2 <= at[0] <= 0.8
    feet = wm.project(wm.pose_of(cam), (ana["x"], ana["y"], 0.05), 16 / 9)
    assert (feet[0] < 0.4) if side == "left" else (feet[0] > 0.6)


@pytest.mark.parametrize("side", ["left", "right"])
def test_a_floor_camera_shows_both_sides_of_the_doorway_and_no_unit_before_the_feet(side):
    """It lay beside the kitchen unit, which stood before her feet, and only one side of the doorway was in the picture, so
    nobody could tell how far the door was open (shot 3-5, 2026-12-20)."""
    unit = {"objectId": "unit", "label": "Kitchen Unit", "room": "flat", "box": [3.0, 0.95, 3.6, 2.55], "z": [0.0, 0.9]}
    made = plan([f("C_A", side)], INSIDE, record={**FLAT, "objects": [*FLAT["objects"], unit]},
                camera={"size": "CU", "angle": "low", "toward": "door", "detail": True}, floor=True, doors={"door": "open"})
    pose = wm.pose_of(made["camera"])
    assert wm._screened({"objects": [unit]}, pose, 1.4) < 0.15
    ends = [wm.project(pose, (x, 0.0, 0.1), 16 / 9)[0] for x in (2.2, 3.1)]
    assert all(-0.15 <= u <= 1.15 for u in ends), ends
    assert wm._screened({"objects": [unit]}, {**pose, "x": 2.9, "y": 1.4, "yaw": 180.0}, 1.4) > 0.2


def test_who_comes_in_later_hides_nothing_behind_the_doorway():
    made = plan([f("C_A", "left")], INSIDE, record=FLAT, camera={"size": "MS", "angle": "eye", "toward": "door"}, doors={"door": "open"})
    gaps = rc4_background.gaps(FLAT, made)
    assert all("Ben" not in t["behind"] for gap in gaps for t in gap["things"])


def test_what_shows_through_the_doorway_is_not_called_out_of_view():
    words = {"entry_state": "Ana faces the corridor window.", "composition": ""}
    made = plan([f("C_A", "left")], INSIDE, record=FLAT, camera={"size": "MS", "angle": "eye", "toward": "door"}, doors={"door": "open"})
    made = {**made, "gaps": rc4_background.gaps(FLAT, made)}
    told = {t["id"] for gap in made["gaps"] for t in rc4_background.told(gap, {"window"})}
    left = fp.unseen_names(words, FLAT, made)
    seen = {i["id"] for i in made["view"]["items"]}
    assert ("window" in told | seen) == (not any("Corridor Window" in n for n in left))


# --- who stands in the room beyond the door, beside who stands on this side (shot 3-3, 2026-12-20) ----------------


def _two(record, state="open"):
    spec = {"framing": {"size": "MCU"}, "visibleCast": [{"name": "Ana", "entityId": "a", "side": "left"}, {"name": "Ben", "entityId": "b", "side": "right"}]}
    made = {"camera": {"room": "HALL", "x": 0, "y": -2, "z": 1.5, "yaw": 0}, "doors": {"d": state}, "view": {"items": [
        {"kind": "opening", "state": state, "label": "Flat Door", "rooms": ["FLAT", "HALL"]}]},
        "placed": {"a": {"x": 0, "y": 1, "room": "FLAT", "name": "Ana"}, "b": {"x": .5, "y": -1, "room": "HALL", "name": "Ben"}}}
    return fp.who_lines(spec, made, look=None, staging=None, performance=None, looks_at={}, feelings={}, words={"action": "they talk"},
                        beyond_door=fp.behind_doors(record, made), nearer=fp.door_is_nearer(record, made))


def _flat(swing, kind="door"):
    return {"rooms": [{"roomId": "FLAT", "label": "Ana's Flat"}, {"roomId": "HALL", "label": "Hall"}],
            "openings": [{"openingId": "d", "kind": kind, "label": "Flat Door", "rooms": ["FLAT", "HALL"], "swingInto": swing}], "objects": []}


def test_who_stands_beyond_the_open_door_is_behind_its_frame_and_the_other_is_not(monkeypatch):
    monkeypatch.setattr(wm, "in_doorway", lambda *a: False)
    ana, ben = _two(_flat("HALL"))[:2]
    assert "On the far side of the Flat Door, in Ana's Flat" in ana and "its frame is nearer to the camera than Ana" in ana
    assert "not on this side in front of its leaf" in ana
    assert "far side" not in ben and "nearer to the camera" not in ben


@pytest.mark.parametrize(("swing", "kind"), [("FLAT", "door"), (None, "opening")])
def test_the_leaf_is_named_only_where_it_opens_toward_the_camera(monkeypatch, swing, kind):
    monkeypatch.setattr(wm, "in_doorway", lambda *a: False)
    ana = _two(_flat(swing, kind))[0]
    assert "its frame is nearer to the camera than Ana" in ana and "leaf" not in ana


def test_a_closed_door_is_seen_through_by_nobody(monkeypatch):
    monkeypatch.setattr(wm, "in_doorway", lambda *a: False)
    assert "far side" not in _two(_flat("HALL"), "closed")[0]


# --- how big two people are beside each other, and a picture from before somebody moved (1-4 and 3-3, 2026-12-20) ------


def _sized(a, b):
    people = {"a": {"entityId": "a", "name": "Ana", "room": "HALL", **a}, "b": {"entityId": "b", "name": "Ben", "room": "HALL", **b}}
    made = {"ok": True, "camera": {"x": 0, "y": 0, "yaw": 0, "room": "HALL"}, "placed": people,
            "view": {"items": [{"id": e, "kind": "person"} for e in people]}}
    return made, fp.sizes_seen(made, {"a", "b"})


def test_who_stands_far_behind_is_said_to_be_small():
    line, = _sized({"x": 0, "y": 2, "height": 1.6, "heightKnown": False}, {"x": 2, "y": 8, "height": 1.4, "heightKnown": False})[1]
    assert line.startswith("Ben stands about 6 m farther from the camera than Ana, not beside Ana") and "about a fifth of Ana's size" in line


@pytest.mark.parametrize(("ben", "says"), [
    ({"height": 1.38, "heightKnown": False}, ["Ana is clearly taller than Ben."]),  # what the card's words make of a child
    ({"height": 1.55, "heightKnown": False}, []),                                    # nearly the same
    ({"height": wm.STANDARD_HEIGHT, "heightKnown": False}, []),                      # nothing known: nothing said
    ({"height": 1.38, "heightKnown": False, "lying": True}, []),
    ({"height": 1.38, "heightKnown": False, "posture": "sitting"}, [])])
def test_of_two_near_each_other_the_taller_is_named_only_where_it_is_known(ben, says):
    assert _sized({"x": 0, "y": 2, "height": 1.6, "heightKnown": True}, {"x": 1, "y": 2, **ben})[1] == says


def test_two_known_heights_are_left_to_the_scale_lines():
    assert _sized({"x": 0, "y": 2, "height": 1.8, "heightKnown": True}, {"x": 1, "y": 2, "height": 1.4, "heightKnown": True})[1] == []


@pytest.mark.parametrize(("ben", "people", "rooms"), [
    ({}, None, None), ({"x": 1.3}, None, None), ({"x": 3}, ["b"], False), ({"room": "FLAT"}, ["b"], True)])
def test_a_view_is_come_back_to_only_while_everybody_stands_where_they_stood(ben, people, rooms):
    two = ({"x": 0, "y": 2, "height": 1.6}, {"x": 1, "y": 2, "height": 1.6})
    before = {**_sized(*two)[0], "shotId": "S1"}
    now = _sized(two[0], {**two[1], **ben})[0]
    again = []
    made = wm.same_view(now, before, lambda c: again.append(c) or now)
    assert made.get("movedSince") == ({"shotId": "S1", "people": people, "rooms": rooms} if people else None)
    assert ("sameViewAs" in made) == (not people) and not (people and again)


@pytest.mark.parametrize("sides", [("left", "right"), ("right", "left")])
@pytest.mark.parametrize("size", ["MCU", "MS", "CU"])
def test_nobodys_back_fills_the_frame_the_other_is_the_subject_of(sides, size):
    pair = [f("C_A", sides[0]), f("C_B", sides[1], "foreground")]
    made = plan(pair, INSIDE, record=FLAT, camera={"size": size, "angle": "eye", "toward": "C_A"}, doors={"door": "open"})
    assert wm._crowds(wm.pose_of(made["camera"]), made["placed"], pair, made["placed"]["C_A"], 16 / 9) < wm.BURIED


@pytest.mark.parametrize(("notes", "steps_back"), [([], True), (["C_B:screen"], False), (["C_A:out"], False), (["C_B:blocked"], False)])
def test_a_step_back_never_puts_anybody_off_their_side(monkeypatch, notes, steps_back):
    """Shot 3-2, 2026-12-20: more room in the frame was bought with Eunho left of the middle, where the words have him right."""
    solved, crowds = wm.solve_camera, wm._crowds

    def solve(*a, roomy=False, **k):
        made = solved(*a, **k)
        return {**made, "hfov": 71.0, "notes": notes, "roomyOne": True} if roomy else {**made, "notes": []}

    monkeypatch.setattr(wm, "solve_camera", solve)
    monkeypatch.setattr(wm, "_crowds", lambda pose, *a: crowds(pose, *a) * 0 + (0.0 if pose.get("roomyOne") else 4.0))
    made = plan([f("C_A", "left"), f("C_B", "right")], INSIDE, record=FLAT, doors={"door": "open"})
    assert (made["camera"]["hfov"] == 71.0) is steps_back


# --- a foot in the gap of a half open door (shot 3-9, 2026-12-20) --------------------------------------------------------


def _foot_in_the_door(record, blockers):
    return wm.shot_plan(record, {"shotId": "S", "camera": {"size": "MS", "angle": "eye", "toward": "C_A"},
                                 "inFrame": [f("C_A", "left"), f("C_B", "right")], "people": INSIDE, "doors": {"door": "ajar"},
                                 **({"blockers": blockers} if blockers else {})})


@pytest.mark.parametrize("hinge,into", [([3.1, 0.0], "hall"), ([2.2, 0.0], "hall"), ([3.1, 0.0], "flat"), ([2.2, 0.0], "flat")])
def test_whoever_has_a_foot_in_the_gap_stands_at_it(hinge, into):
    flat = {**FLAT, "openings": [{**FLAT["openings"][0], "hinge": hinge, "swingInto": into}]}
    record = wm.half_open(flat, {"doors": {"door": "ajar"}})
    assert record["openings"][0]["ajarAngle"] == wm.HALF_OPEN and "ajarAngle" not in flat["openings"][0]
    far = wm.place_people(record, INSIDE)[0]
    far, near = far["C_B"], wm.at_the_gap(record, far, {"door": "ajar"}, {"door": "C_B"})["C_B"]
    free = 2.2 if hinge[0] > 3 else 3.1
    off = [math.hypot(p["x"] - free, p["y"]) for p in (far, near)]
    assert off[1] < 0.75 and off[1] < off[0] and near["room"] == "hall"
    leaf = wm.door_leaf(record["openings"][0], record, "ajar")
    assert wm._point_segment((near["x"], near["y"]), *leaf) >= wm.BODY  # beside the leaf, never in it


def test_a_foot_in_the_gap_moves_nobody_else_and_only_at_an_ajar_door():
    record = wm.half_open(FLAT, {"doors": {"door": "ajar"}})
    placed, _ = wm.place_people(record, INSIDE)
    moved = wm.at_the_gap(record, placed, {"door": "ajar"}, {"door": "C_B"})
    assert moved["C_A"] == placed["C_A"] and moved["C_B"] != placed["C_B"]
    for doors, who in (({"door": "open"}, "C_B"), ({"door": "closed"}, "C_B"), ({"door": "ajar"}, "C_X")):
        assert wm.at_the_gap(record, placed, doors, {"door": who}) == placed
    assert wm.half_open(FLAT, {"doors": {"door": "open"}}) is FLAT


@pytest.mark.parametrize("entry,half", [
    ("반쯤 열린 현관문 틈을 사이에 두고 서 있다.", True), ("문이 절반쯤 열려 있다.", True), ("She stands behind the half-open door.", True),
    ("The door is open halfway.", True), ("The half opened door.", True), ("문이 살짝 열려 있다.", False), ("The door is ajar.", False),
    ("Half the room is dark; the door is open.", False), ("문이 활짝 열려 있다.", False)])
def test_a_half_open_door_is_read_from_the_first_words(entry, half):
    from app.core import rc3_step4_words as words

    assert words.half_open({"entry_state": entry, "composition": "half-open door"}) is half


def test_the_request_says_half_open_and_not_a_narrow_gap():
    from app.core import rc3_frame_prompt as fp

    record = wm.half_open(FLAT, {"doors": {"door": "ajar"}})
    text = f"Front Door is {fp.AJAR_GLOSS} at the start. Through it a narrow strip of the corridor shows."
    assert fp.half_open(text, record) == "Front Door is half open at the start. Through it part of the corridor shows."
    assert fp.half_open(text, FLAT) == text
    made = _foot_in_the_door(record, {"door": "C_B"})
    line = next(x for x in fp.place_lines(record, made, set(), set()) if x.startswith("- Front Door"))
    assert ("swung toward the camera into the corridor" if made["camera"]["room"] == "hall" else "swung away from the camera into the corridor") in line
    assert ("taller than the hinge edge" in line) is (made["camera"]["room"] == "hall") and ("none of it comes into this room" in line) is (made["camera"]["room"] != "hall")
    assert "half open" in line and "never flat in its frame" in line and ("nearer to" if made["camera"]["room"] == "hall" else "farther from") + " the camera" in line and "narrow" not in line


def test_a_foot_in_the_gap_never_costs_the_picture_its_people():
    record = {**wm.half_open(FLAT, {"doors": {"door": "ajar"}}), "madeBy": wm.PLANNED}
    usual, made = _foot_in_the_door(record, None), _foot_in_the_door(record, {"door": "C_B"})
    moved = made["placed"]["C_B"] != usual["placed"]["C_B"]
    assert made["camera"]["room"] == usual["camera"]["room"]
    assert made["camera"]["score"] <= usual["camera"]["score"] + wm.OTHER_ORDER
    assert moved or made["camera"] == usual["camera"]
    measured = {k: v for k, v in FLAT.items() if k != "madeBy"}
    assert _foot_in_the_door(measured, {"door": "C_B"}) == _foot_in_the_door(measured, None)  # a measured place: as before


# --- in each other's arms, a step inside, a face above the picture, far behind (check of the fourteen pictures, 2026-12-20) ---


def _gap(made):
    a, b = made["placed"]["C_A"], made["placed"]["C_B"]
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


def test_two_who_hold_each_other_stand_at_arms_length_and_the_place_stays():
    pair, two = [f("C_A", "left"), f("C_B", "right")], [{**ANA, "zone": "z_mid"}, BEN]
    apart, made = plan(pair, two, named=NAMED), plan(pair, two, named=NAMED, together=True)
    assert _gap(apart) > 0.8 and _gap(made) == pytest.approx(wm.ARMS, abs=0.01) and made["together"] and "together" not in apart
    assert "SCREEN_SIDE_UNSOLVED" not in {x["code"] for x in made["findings"]}
    mid = [sum(p["placed"][e][k] for e in ("C_A", "C_B")) / 2 for p in (apart, made) for k in ("x", "y")]
    assert mid[:2] == pytest.approx(mid[2:], abs=0.01)  # they meet halfway: nothing else of the picture moves
    tree = [box(p, "tree") for p in (apart, made)]
    assert (tree[0] is None) == (tree[1] is None) and (not tree[0] or abs(tree[0]["uc"] - tree[1]["uc"]) < 0.25)


@pytest.mark.parametrize("state,meet", [("open", True), ("closed", False)])
def test_through_a_doorway_they_meet_in_it_and_never_through_a_closed_door(state, meet):
    placed, _ = wm.place_people(FLAT, INSIDE)
    held = wm.held_close(FLAT, placed, [f("C_A", "left"), f("C_B", "right")], {"door": state})
    assert bool(held) is meet
    if held:
        a, b = held["C_A"], held["C_B"]
        assert a["y"] > 0 > b["y"] and (a["room"], b["room"]) == ("flat", "hall") and a["x"] == b["x"] == pytest.approx(2.65)


@pytest.mark.parametrize("change", ["one", "lying", "sitting"])
def test_who_is_not_brought_together(change):
    placed, _ = wm.place_people(MEADOW, [{**ANA, "zone": "z_mid"}, BEN])
    pair = [f("C_A", "left"), f("C_B", "right")]
    if change == "one":
        pair = pair[:1]
    else:
        placed["C_B"].update({"lying": True} if change == "lying" else {"posture": "sitting"})
    assert wm.held_close(MEADOW, placed, pair, {}) is None


def _was_in_the_door(**more):
    return {"ok": True, "record": wm._record_id(FLAT), "inDoorway": {"entityId": "C_A", "openingId": "door"}, **more}


def test_who_stood_in_the_doorway_and_is_now_inside_stands_one_step_inside():
    placed, _ = wm.place_people(FLAT, INSIDE)
    pair = [f("C_A", "left"), f("C_B", "right")]
    here = wm.a_step_back(FLAT, placed, pair, {"door": "open"}, _was_in_the_door())
    assert here["C_A"]["y"] == pytest.approx(wm.INSIDE) and here["C_A"]["room"] == "flat" and here["C_B"] == placed["C_B"]
    for doors, before, who in (({"door": "closed"}, _was_in_the_door(), pair), ({"door": "open"}, None, pair), ({"door": "open"}, _was_in_the_door(record="other"), pair),
                               ({"door": "open"}, _was_in_the_door(), pair[:1])):
        assert wm.a_step_back(FLAT, placed, who, doors, before) is None


def _side_view(**more):
    wide = copy.deepcopy(FLAT)
    wide["zones"] = [{"zoneId": "z_in", "label": "a", "room": "hall", "at": [2.2, -0.7]}, {"zoneId": "z_out", "label": "b", "room": "hall", "at": [3.0, -0.7]}]
    return wide, plan([f("C_A", "left"), f("C_B", "right")], INSIDE, record=wide, doors={"door": "open"}, **more)


def test_the_camera_goes_down_to_cut_a_face_off_and_nobody_grows():
    record, usual = _side_view()
    _, made = _side_view(cutAbove={"C_B"})
    cam, ben, ana = made["camera"], made["placed"]["C_B"], made["placed"]["C_A"]
    assert made["cutAbove"] == ["C_B"] and wm.LOWEST_CUT <= cam["z"] < usual["camera"]["z"] and cam["pitch"] == 0
    assert (cam["x"], cam["y"], cam["yaw"]) == tuple(usual["camera"][k] for k in ("x", "y", "yaw"))
    edge = wm.project(wm.pose_of(cam), (ben["x"], ben["y"], ben["top"] - wm.CHIN), 16 / 9)
    assert edge[1] == pytest.approx(0.0, abs=0.02)  # his chin is at the top edge
    assert wm.project(wm.pose_of(cam), (ana["x"], ana["y"], ana["top"]), 16 / 9)[1] > 0  # her head is whole
    words = fp._cut_words(made)
    assert "not because Ben is bigger" in words and "Ben's shoulders are about as high as the top of Ana's head" in words


def test_no_face_that_is_wanted_is_cut_off_with_it():
    wide, usual = _side_view()
    pair = [f("C_A", "left"), f("C_B", "right")]
    assert wm.under_the_chin(usual["camera"], usual["placed"], pair, {"C_A"}, 16 / 9) is None  # the taller one would lose his too
    assert wm.under_the_chin({**usual["camera"], "pitch": -25.0}, usual["placed"], pair, {"C_B"}, 16 / 9) is None
    assert wm.under_the_chin(usual["camera"], usual["placed"], pair, set(), 16 / 9) is None


CAST = {"C_A": {"names": ["나린", "Narin"], "cast": True, "young": False, "shared": []}, "C_B": {"names": ["백은호", "Baek Eunho"], "cast": True, "young": False, "shared": []}}


@pytest.mark.parametrize("text,who", [
    ("백은호의 얼굴은 화면 상단 밖으로 두어 다음 샷을 기다리게 한다.", {"C_B"}),
    ("백은호의 어깨는 프레임 위쪽으로 얼굴이 잘린 채 선명하게 둔다.", {"C_B"}),
    ("Baek Eunho's head is cropped at the top of the frame.", {"C_B"}), ("Baek Eunho's face stays above the frame.", {"C_B"}),
    ("Narin's face is out of the top of the picture.", {"C_A"}),
    ("백은호의 얼굴이 화면 위쪽 왼편에 또렷하다.", set()), ("Baek Eunho's face is at the top left of the frame.", set()),
    ("Baek Eunho's head is not cropped at the top.", set()), ("백은호의 얼굴이 강한 역광에 가려진다.", set())])
def test_whose_face_the_top_edge_cuts_off_is_read_from_the_words(text, who):
    from app.core import rc4_unseen_face as uf

    assert uf.cut_above({"composition": text}, CAST) == who
    assert uf.cut_above({"end_state": text}, CAST) == set() and uf.cut_above(None, CAST) == set()


def _people_and(depth, width=0.2):
    return {"ok": True, "view": {"items": [{"id": "C_A", "kind": "person", "label": "Ana", "box": {"depth": 2.0, "u0": .1, "u1": .4}}]}}, {
        "id": "bench", "kind": "object", "label": "Bench", "box": {"depth": depth, "u0": .5, "u1": .5 + width}}


@pytest.mark.parametrize("depth,width,far", [(8.0, 0.2, "Ana"), (4.6, 0.2, "Ana"), (4.2, 0.2, None), (3.0, 0.2, None), (8.0, 0.5, None)])
def test_what_stands_far_behind_the_people_is_said_to(depth, width, far):
    assert wm.far_behind(*_people_and(depth, width)) == far
    made, it = _people_and(depth)
    assert wm.far_behind({**made, "view": {"items": []}}, it) is None


def test_the_request_and_the_check_say_small_and_well_behind():
    made = plan([f("C_B", "center")], [ANA, BEN])
    bench = {"id": "bench", "kind": "object", "label": "Bench", "room": "meadow", "box": {
        "area": .03, "u0": .4, "u1": .6, "uc": .5, "v0": .5, "v1": .65, "depth": box(made, "C_B")["depth"] * 4 + 3}}
    made["view"]["items"] = [x for x in made["view"]["items"] if x["id"] == "C_B"] + [bench]
    line = next(x for x in fp.place_lines(MEADOW, made, set(), set()) if x.startswith("- Bench"))
    assert "small, about" in line and "m from the camera and well behind Ben, about 20% of the picture's width" in line
    assert any("small and well behind Ben" in c["question"] for c in wm.plan_checks(MEADOW, made) if "Bench" in c["question"])


def test_nobody_is_taller_than_the_door_they_stand_at():
    record, made = _side_view()
    if not wm.beside_a_door(record, made):
        made["view"]["items"].append({"id": "door", "kind": "opening", "label": "Front Door", "state": "open", "rooms": ["flat", "hall"], "box": {"area": .1, "u0": .3, "u1": .6, "uc": .45, "depth": 2}})
    here, = wm.beside_a_door(record, made)
    assert here == {"who": "Ben", "label": "Front Door", "height": 2.05, "others": True}
    asked = next(c for c in wm.plan_checks(record, made) if "impossibly big" in c["question"])
    assert asked["expect"] == "no" and "Ben" in asked["question"]
    giant = {**made, "placed": {**made["placed"], "C_B": {**made["placed"]["C_B"], "height": 2.3}}}
    assert [d["who"] for d in wm.beside_a_door(record, giant)] == ["Ana"]  # a real giant is left alone
    assert wm.beside_a_door({**record, "madeBy": None}, made) == [] and wm.beside_a_door(record, {**made, "floor": True}) == []


def test_the_sketch_of_two_in_each_others_arms_says_so():
    assert wm.guide_label({"Ana": "blue"}, True).startswith(wm.guide_label({"Ana": "blue"})) and "hold each other" in wm.guide_label({"Ana": "blue"}, True)


# --- what stands behind somebody, and a neighbour framed otherwise (shots 1-3 and 1-4, 2026-12-20) -----------------------


def _bench_behind(x=8.0, **extra):
    """Ben close to the camera in the middle of the meadow, and the bench straight behind him, or ``x`` along."""
    usual = plan([f("C_B", "center")], [ANA, BEN], camera={"size": "MCU", "angle": "eye", "toward": "C_B"})
    cam, ben = usual["camera"], usual["placed"]["C_B"]
    long = math.hypot(ben["x"] - cam["x"], ben["y"] - cam["y"])
    ux, uy = (ben["x"] - cam["x"]) / long, (ben["y"] - cam["y"]) / long
    bx, by = ben["x"] + ux * 3 + uy * (x - 8.0), ben["y"] + uy * 3 - ux * (x - 8.0)
    bench = {**MEADOW["objects"][1], "box": [bx - .15, by - .15, bx + .15, by + .15], "z": [0.2, 0.7]}
    record = {**MEADOW, "objects": [MEADOW["objects"][0], bench]}
    return record, plan([f("C_B", "center")], [ANA, BEN], camera={"size": "MCU", "angle": "eye", "toward": "C_B"}, record=record, **extra)


def test_what_is_wholly_behind_somebody_is_not_drawn_and_never_brought_out():
    record, made = _bench_behind()
    assert made["hiddenBy"]["bench"][0] == "Ben" and made["hiddenBy"]["bench"][1] >= wm.COVERED
    assert "- Bench: behind Ben from here, so not drawn." in fp.place_lines(record, made, set(), set())
    assert "bench" not in {c["id"] for c in made["references"]["crops"]}
    asked = [c for c in wm.plan_checks(record, made) if "Bench" in c["question"]]
    assert all(c["expect"] == "no" and "out in the open" in c["question"] for c in asked)


def test_what_stands_beside_somebody_or_is_named_by_the_direction_is_shown():
    assert "bench" not in (_bench_behind(x=9.6)[1].get("hiddenBy") or {})
    record, made = _bench_behind(named={"bench": {"side": "center", "first": True}})
    assert "bench" not in (made.get("hiddenBy") or {}) and not any("so not drawn" in x and x.startswith("- Bench:") for x in fp.place_lines(record, made, set(), set()))


def test_a_half_covered_thing_keeps_its_place_and_is_said_to_be_partly_hidden():
    for x in (7.5, 8.5):
        record, made = _bench_behind(x=x)
        who, much = made["partlyBehind"]["bench"]
        assert who == "Ben" and wm.PARTLY <= much < wm.COVERED and "hiddenBy" not in made
        line = next(v for v in fp.place_lines(record, made, set(), set()) if v.startswith("- Bench"))
        made["view"]["items"] = [{**i, "box": {**i["box"], "area": .03}} if i["id"] == "bench" else i for i in made["view"]["items"]]
        assert any("right beside or partly behind Ben" in c["question"] and c["expect"] == "yes" for c in wm.plan_checks(record, made))
        assert "partly hidden by Ben" in line and line.startswith(f"- Bench, {fp._spot(box(made, 'bench'))}")


def test_a_measured_place_hides_nothing_this_way():
    record, made = _bench_behind()
    it = next(i for i in made["view"]["items"] if i["id"] == "bench")
    assert wm.behind_somebody(record, made, it) and wm.behind_somebody({**record, "madeBy": None}, made, it) is None
