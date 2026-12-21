"""The picture shows the room as planned (demo 2026-12-19, shots 2-1 and 3-1): what a tilted camera really sees, somebody
lying in bed seen the right way up with the wall on the right side, and the side of an open door that faces the camera.
Invented rooms and people only."""
import asyncio
import io
import itertools
import math
import random

import pytest

from app.core import rc3_frame_prompt, rc3_step4_words, rc3_world_guide
from app.core import rc3_world_model as wm
from app.services import rc3_world_model as service

WIDE = 16 / 9


def _bedroom(box, *, w=4.0, d=5.0, door=((1.6, 0.0), (2.5, 0.0)), window=None, **bed):
    """A bedroom with a hall south of it; ``box``: the bed's footprint."""
    things = [{"objectId": "bed", "label": "Oak Bed", "labelKo": "침대", "room": "BED", "box": list(box), "z": [0.0, 0.5],
               "category": "furniture", "landmark": True, **bed}]
    if window:
        things.append({"objectId": "pane", "label": "Round Window", "labelKo": "창문", "room": "BED", "box": list(window),
                       "z": [0.9, 2.1], "category": "window"})
    middle = [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2]
    return {"schema": wm.SCHEMA, "madeBy": wm.PLANNED, "placeKey": "BG:BED", "cast": [{"entityId": "MOA", "name": "Moa", "height": 1.6}],
            "rooms": [{"roomId": "BED", "label": "Bedroom", "height": 2.5, "polygon": [[0, 0], [w, 0], [w, d], [0, d]]},
                      {"roomId": "HALL", "label": "Hall", "height": 2.5, "polygon": [[0, -2], [w, -2], [w, 0], [0, 0]]}],
            "openings": [{"openingId": "door", "label": "Blue Door", "kind": "door", "span": [list(p) for p in door], "height": 2.0,
                          "rooms": ["BED", "HALL"], "hinge": list(door[1]), "swingInto": "BED"}],
            "objects": things, "pictures": [],
            "zones": [{"zoneId": "z_bed", "label": "on the bed", "room": "BED", "at": [w / 2, d / 2], "lying": middle}]}


def _shot(size="MCU", angle="high", **more):
    return {"shotId": "S", "camera": {"toward": "MOA", "size": size, "angle": angle}, "doors": {"door": "closed"},
            "inFrame": [{"entity_id": "MOA", "screen": "center", "depth": "mid"}],
            "people": [{"entityId": "MOA", "name": "Moa", "zone": "z_bed", "posture": "lying", "facing": "up"}], **more}


# name: (the bed's box, the way from feet to head)
BEDS = {"head north, west wall": ((0.0, 3.0, 1.0, 5.0), (0, 1)), "head north, east wall": ((3.0, 3.0, 4.0, 5.0), (0, 1)),
        "head north, free on both sides": ((1.5, 3.0, 2.5, 5.0), (0, 1)), "head east, north wall": ((2.0, 4.0, 4.0, 5.0), (1, 0)),
        "head west, north wall": ((0.0, 4.0, 2.0, 5.0), (-1, 0)), "head west, in the middle": ((0.0, 2.0, 2.0, 3.0), (-1, 0)),
        "head south, east wall": ((3.0, 0.0, 4.0, 2.0), (0, -1))}


# --- what is in the frame -----------------------------------------------------------------------------------------------


def test_a_window_behind_a_camera_that_looks_steeply_down_is_not_in_the_picture():
    record = _bedroom((0.0, 2.8, 1.0, 4.8), window=(1.2, 4.95, 2.8, 5.0))
    pose = {"x": 1.5, "y": 4.6, "z": 2.15, "yaw": 225.0, "pitch": -53.0, "hfov": 50.0}
    seen = {it["id"] for it in wm.view(record, pose, {}, {}, WIDE)["items"]}
    assert "bed" in seen and "pane" not in seen


def test_the_box_of_a_thing_is_what_the_frame_really_shows_of_it_from_any_camera():
    rng = random.Random(7)
    shown = 0
    for _ in range(1500):
        x, y, z = rng.uniform(0, 4), rng.uniform(0, 5), rng.uniform(0, 1.5)
        box, heights = [x, y, x + rng.uniform(0.2, 2), y + rng.uniform(0.2, 2)], [z, z + rng.uniform(0.2, 1.2)]
        pose = {"x": rng.uniform(0, 4), "y": rng.uniform(0, 5), "z": rng.uniform(0.1, 2.3), "yaw": rng.uniform(0, 360),
                "pitch": rng.uniform(-65, 40), "hfov": rng.uniform(25, 90)}
        if box[0] - 0.1 < pose["x"] < box[2] + 0.1 and box[1] - 0.1 < pose["y"] < box[3] + 0.1:
            continue
        steps = [k / 14 for k in range(15)]
        inside = []
        for a, b, c in itertools.product(steps, steps, steps):
            if not {a, b, c} & {0.0, 1.0}:
                continue
            p = wm.project(pose, (box[0] + a * (box[2] - box[0]), box[1] + b * (box[3] - box[1]),
                                  heights[0] + c * (heights[1] - heights[0])), WIDE)
            if p and 0 <= p[0] <= 1 and 0 <= p[1] <= 1:
                inside.append(p)
        found = wm.screen_box(pose, wm._box_points(box, heights), WIDE)
        if not inside:
            assert found is None or found["area"] < 0.05, (pose, box, heights)
            continue
        shown += 1
        assert found, (pose, box, heights)
        middle = (min(p[0] for p in inside) + max(p[0] for p in inside)) / 2
        wide = (max(p[0] for p in inside) - min(p[0] for p in inside)) * (max(p[1] for p in inside) - min(p[1] for p in inside))
        assert abs(found["uc"] - middle) < 0.12 and found["area"] >= wide - 0.01, (pose, box, heights)
    assert shown > 150


def test_a_person_wholly_outside_the_frame_is_not_in_the_picture():
    record = _bedroom((0.0, 2.8, 1.0, 4.8))
    placed = {"JUN": {"entityId": "JUN", "name": "Jun", "x": 2.6, "y": 4.7, "top": 1.7, "room": "BED", "lying": False}}
    down = {"x": 2.3, "y": 4.0, "z": 2.2, "yaw": 200.0, "pitch": -60.0, "hfov": 50.0}
    assert "JUN" not in {it["id"] for it in wm.view(record, down, placed, {}, WIDE)["items"]}
    assert "JUN" in {it["id"] for it in wm.view(record, {**down, "yaw": 20.0, "pitch": -20.0}, placed, {}, WIDE)["items"]}


# --- somebody in bed ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", BEDS)
def test_the_head_is_at_the_end_by_the_wall_wherever_the_bed_stands(name):
    box, way = BEDS[name]
    record = _bedroom(box)
    placed, _ = wm.place_people(record, _shot()["people"])
    assert tuple(round(v) for v in wm.lies(record, placed["MOA"])["way"]) == way
    head = wm.lies(record, placed["MOA"])["head"]
    assert math.dist(head, (placed["MOA"]["x"], placed["MOA"]["y"])) == pytest.approx(wm.LYING_CHEST)


@pytest.mark.parametrize("angle", ("high", "eye", "overhead"))
@pytest.mark.parametrize("name", BEDS)
def test_someone_lying_down_is_never_seen_upside_down(name, angle):
    record = _bedroom(BEDS[name][0])
    plan = wm.shot_plan(record, _shot(angle=angle), WIDE, None)
    assert plan["ok"]
    fx, fy = wm._forward(plan["camera"]["yaw"])
    assert BEDS[name][1][0] * fx + BEDS[name][1][1] * fy > -0.2, plan["camera"]
    assert "MOA" in {it["id"] for it in plan["view"]["items"]}


@pytest.mark.parametrize(("name", "wall"), [("head north, west wall", "left"), ("head north, east wall", "right"),
                                            ("head east, north wall", "left"), ("head west, north wall", "right"),
                                            ("head south, east wall", "left"), ("head north, free on both sides", None),
                                            ("head west, in the middle", None)])
def test_the_request_the_sketch_and_the_check_say_which_side_the_wall_is_on(name, wall):
    record = _bedroom(BEDS[name][0])
    plan = wm.shot_plan(record, _shot(), WIDE, None)
    how = wm.lying_seen(record, plan)
    assert [h["end"] for h in how] == ["far"] and how[0]["wall"] == wall
    assert plan["guide"] is True and rc3_world_guide.render(record, plan)
    text = "\n".join(rc3_frame_prompt.place_lines(record, plan, set(), set()))
    asked = [q for q in plan["questions"] if "Oak Bed" in q["question"] and ("wall" in q["question"] or "head" in q["question"])]
    assert "Moa's head is at the far end of the Oak Bed" in text
    assert ("a wall runs along the" in text) == bool(wall) and len(asked) == (2 if wall else 1)
    assert all(q["kind"] == wm.PLAN_CHECK and q["severity"] == "hard" for q in asked)
    if wall:
        assert f"along the {wall} side of the Oak Bed" in text and f"its {wall} side along a wall" in asked[0]["question"]


def test_the_wall_is_on_the_other_side_from_the_head_end():
    record = _bedroom(BEDS["head north, west wall"][0])
    placed, _ = wm.place_people(record, _shot()["people"])
    side = {yaw: wm.wall_beside(record, placed["MOA"], {"yaw": yaw}) for yaw in (0.0, 180.0, 90.0)}
    assert side == {0.0: "left", 180.0: "right", 90.0: None}


def test_the_window_the_words_name_is_in_the_picture_of_someone_in_bed():
    record = _bedroom((0.0, 2.8, 1.0, 4.8), window=(1.2, 4.95, 2.8, 5.0))
    plan = wm.shot_plan(record, _shot(named={"pane": {"side": None, "first": False}, "bed": {"side": None, "first": True}}), WIDE, None)
    assert {"pane", "bed", "MOA"} <= {it["id"] for it in plan["view"]["items"]}


def test_nothing_is_said_of_how_someone_lies_where_nobody_knows():
    record = _bedroom((1.0, 2.0, 2.0, 3.0))  # as long as wide
    assert wm.lying_seen(record, wm.shot_plan(record, _shot(), WIDE, None)) == []
    floor = _bedroom(BEDS["head north, west wall"][0])
    floor["zones"][0]["lying"] = [2.5, 1.5]  # beside the bed, on the floor
    plan = wm.shot_plan(floor, _shot(), WIDE, None)
    assert plan["ok"] and wm.lying_seen(floor, plan) == [] and plan["guide"] is False


def test_a_place_nobody_planned_is_as_it_was():
    record = {**_bedroom(BEDS["head north, west wall"][0]), "madeBy": "someone"}
    placed, _ = wm.place_people(record, _shot()["people"])
    assert (placed["MOA"]["x"], placed["MOA"]["y"]) == (0.5, 4.0)
    assert wm.lying_seen(record, wm.shot_plan(record, _shot(), WIDE, None)) == []


# --- what the room has and this camera does not see ------------------------------------------------------------------------


def _with_a_desk():
    """A desk and a low shelf behind a camera that looks down at the bed."""
    record = _bedroom((0.0, 2.8, 1.0, 4.8), window=(1.2, 4.95, 2.8, 5.0))
    for key, label, ko, box in (("desk", "Walnut Table and Stool", "탁자와 걸상", [0.0, 0.5, 0.7, 1.7]),
                                ("shelf", "Low Shelf", "낮은 선반", [3.6, 0.2, 4.0, 1.4])):
        record["objects"].append({"objectId": key, "label": label, "labelKo": ko, "room": "BED", "box": box, "z": [0.0, 0.8],
                                  "category": "furniture"})
    return record


def test_what_is_out_of_sight_is_said_where_a_picture_shows_it_and_always_asked_about():
    record = _with_a_desk()
    plan = wm.shot_plan(record, _shot(), WIDE, None)
    assert [o["objectId"] for o in wm.out_of_sight(record, plan)][:2] == ["desk", "shelf"]
    text = "\n".join(rc3_frame_prompt.place_lines(record, plan, {"desk"}, set()))
    assert "out of sight from here, so not drawn: Walnut Table and Stool." in text and "Low Shelf" not in text
    asked = [q for q in plan["questions"] if "Does any part of" in q["question"]]
    assert len(asked) == 1 and "the Walnut Table and Stool or the Low Shelf" in asked[0]["question"] and asked[0]["expect"] == "no"


def test_nothing_in_the_frame_or_just_past_its_edge_is_called_out_of_sight():
    record = _with_a_desk()
    wide = wm.shot_plan(record, {**_shot("WS", "eye"), "people": [{"entityId": "MOA", "name": "Moa", "zone": "z_bed", "posture": "standing"}]},
                        WIDE, None)
    away, seen = {o["objectId"] for o in wm.out_of_sight(record, wide)}, {it["id"] for it in wide["view"]["items"]}
    assert not away & seen
    near = {**wide, "camera": {**wide["camera"], "hfov": wide["camera"]["hfov"] / wm.OUT_OF_SIGHT}}
    assert not {o["objectId"] for o in wm.out_of_sight(record, near)} & seen


@pytest.mark.parametrize(("words", "named"), [("침대 옆 탁자 위에 컵이 있다.", {"desk", "bed"}), ("걸상이 쓰러져 있다.", {"desk"}),
                                              ("탁자와 걸상이 보인다.", {"desk"}), ("He leans on the table.", {"desk"}),
                                              ("과자를 먹는다.", set())])
def test_either_word_of_a_card_for_two_things_names_it(words, named):
    assert set(rc3_step4_words.named({"entry_state": words}, _with_a_desk())) == named


def test_what_only_the_focus_names_and_the_camera_does_not_see_is_left_out():
    record = _with_a_desk()
    plan = wm.shot_plan(record, _shot(), WIDE, None)
    words = {"entry_state": "모아가 침대에 누워 있다.", "composition": "", "focus": "뒤로 물러나며 침대 옆 탁자를 담아낸다."}
    assert rc3_frame_prompt.unseen_names(words, record, plan) == ["Walnut Table and Stool"] or \
        rc3_frame_prompt.unseen_names(words, record, plan) == ["the Walnut Table and Stool"]


# --- the side of an open door -------------------------------------------------------------------------------------------


def _leaf(into, hinge, state="open"):
    record = _bedroom(BEDS["head north, west wall"][0])
    o = record["openings"][0]
    o.update(swingInto=into, hinge=list(o["span"][hinge]))
    return record, o, state


@pytest.mark.parametrize("hinge", (0, 1))
@pytest.mark.parametrize("into", ("BED", "HALL"))
def test_an_open_leaf_shows_the_side_that_was_turned_to_that_room(into, hinge):
    """Worked out the long way: a dot painted on each side of the closed leaf, turned with it."""
    record, o, _ = _leaf(into, hinge)
    (hx, hy), (tx, ty) = wm.door_leaf(o, record, "open")
    (_, _), (cx, cy) = wm.door_leaf(o, record, "closed")
    turn = math.atan2(ty - hy, tx - hx) - math.atan2(cy - hy, cx - hx)
    for x, y in ((0.6, -1.2), (2.0, -1.0), (3.6, -0.8), (0.8, 1.4), (2.0, 2.0), (3.5, 1.0)):
        near = {}
        for room, dy in (("BED", 0.02), ("HALL", -0.02)):
            px, py = (cx - hx) / 2, (cy - hy) / 2 + dy
            dot = (hx + px * math.cos(turn) - py * math.sin(turn), hy + px * math.sin(turn) + py * math.cos(turn))
            near[room] = math.dist(dot, (x, y))
        if abs(near["BED"] - near["HALL"]) < 1e-3:
            continue
        assert wm.leaf_face(record, o, {"x": x, "y": y}, "open") == min(near, key=near.get)
        assert wm.leaf_face(record, o, {"x": x, "y": y}, "closed") == ("BED" if y > 0 else "HALL")


def _door_record():
    """A door opening into the hall, with a picture of it from each side."""
    record, o, _ = _leaf("HALL", 0)
    for room, yaw, at in (("BED", 180.0, (2.0, 4.5)), ("HALL", 0.0, (0.8, -1.8))):
        record["pictures"].append({"pictureId": f"{room}:p", "room": room, "imageRef": f"https://x/{room}.png", "size": [1600, 900],
                                   "pose": {"x": at[0], "y": at[1], "z": 1.5, "yaw": yaw, "hfov": 70.0}, "crops": {"door": [10, 10, 200, 400]}})
    return record


def _door_shot():
    return {"shotId": "S", "camera": {"toward": "MOA", "size": "MLS", "angle": "eye"}, "doors": {"door": "open"}, "cameraZone": "z_hall",
            "inFrame": [{"entity_id": "MOA", "screen": "center", "depth": "mid"}],
            "people": [{"entityId": "MOA", "name": "Moa", "zone": "z_in", "posture": "standing", "facing": "door"}]}


def _png():
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (1600, 900), "white").save(out, "PNG")
    return out.getvalue()


def test_an_open_doors_cut_is_the_side_this_camera_sees_and_no_picture_gives_the_other():
    record = _door_record()
    record["zones"] = [{"zoneId": "z_in", "room": "BED", "at": [2.0, 1.2]}, {"zoneId": "z_hall", "room": "HALL", "at": [2.0, -1.4]}]
    plan = wm.shot_plan(record, _door_shot(), WIDE, None)
    assert plan["camera"]["room"] == "HALL"
    want = wm.leaf_face(record, record["openings"][0], wm.pose_of(plan["camera"]), "open")
    cut = next(c for c in plan["references"]["crops"] if c["id"] == "door")
    assert want == "BED" and plan["turnedDoors"] == {"door": "BED"} and cut["pictureId"] == "BED:p"

    async def download(_):
        return _png()

    refs, inline = asyncio.run(service._references(record, plan, [], download, WIDE, True, False, {}))
    way = wm.leaf_seen(record, record["openings"][0], wm.pose_of(plan["camera"]), "open")["way"]
    assert any(f"the handle at the leaf's {way}, free end" in r["name"] for r in refs if r.get("world") == "crop")
    for r in refs:
        if r.get("world") not in ("crop", "guide") and "HALL" in r["assetId"]:
            assert r["imageRef"] in inline or "copy nothing of that door" in r["name"]


def test_a_closed_door_and_one_seen_from_the_room_it_shows_are_as_before():
    record = _door_record()
    record["zones"] = [{"zoneId": "z_in", "room": "HALL", "at": [2.0, -1.0]}, {"zoneId": "z_hall", "room": "HALL", "at": [0.5, -1.4]}]
    plan = wm.shot_plan(record, {**_door_shot(), "doors": {"door": "closed"}}, WIDE, None)
    assert "turnedDoors" not in plan


def test_a_room_picture_keeps_its_widest_part_without_the_door():
    record = _door_record()
    hall = record["pictures"][1]
    left, right = wm.without_doors(record, hall, {"door"}, WIDE)
    box = wm.screen_box({**hall["pose"], "pitch": 0.0}, wm._opening_points(record["openings"][0], 2.0), WIDE)
    assert (right <= box["u0"] or left >= box["u1"]) and right - left >= wm.STRIP
    assert wm.without_doors(record, hall, {"other"}, WIDE) == (0.0, 1.0)
    close = {**hall, "pose": {**hall["pose"], "x": 2.0, "y": -0.8}}
    assert wm.without_doors(record, close, {"door"}, WIDE) is None


# --- two questions that called a right picture wrong ------------------------------------------------------------------------


def _ask(*items, entry=""):
    made = [{"id": f"q{i}", "kind": k, "severity": "soft", "question": q, "expect": e, "correction": "x"} for i, (k, q, e) in enumerate(items)]
    return [(it["kind"], it["question"]) for it in service.qa_items(made, [], None, {"entry_state": entry})]


@pytest.mark.parametrize(("here", "gone", "changed"), [("Little Moa", "Moa", True), ("Moa", "Little Moa", True), ("어린 모아", "모아", True),
                                                       ("Annette", "Ann", False), ("Jun", "Moa", False)])
def test_someone_absent_with_the_name_of_someone_present_is_asked_about_apart_from_them(here, gone, changed):
    _, (_, question) = _ask(("cast", f"Is {here} visible?", "yes"), ("absent", f"Is {gone} visible?", "no"))
    assert question == (f"Apart from {here}, is there another person in the picture who is {gone}?" if changed else f"Is {gone} visible?")


def test_no_one_on_the_threshold_is_asked_to_be_on_one_side_of_it():
    side = ("side", "Is Moa inside the hall, not in the doorway threshold?", "yes")
    other = ("side", "Is Moa in the garden, not in the kitchen?", "yes")
    assert _ask(side, other, entry="모아가 문턱에 서 있다.") == [other[:2]]
    assert _ask(side, other, entry="모아가 복도에 서 있다.") == [side[:2], other[:2]]
