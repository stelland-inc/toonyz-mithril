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
