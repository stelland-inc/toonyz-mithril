"""Who stops a door only later in a shot stands where its leaf does not reach (shot 3-5, 2026-12-20: the shoe that was to
come at the last moment stood in the door's path from the start)."""

import math

import pytest

from app.core import rc3_world_model as wm
from app.core import rc4_clip_story as cs

A, B = (2.0, 0.0), (2.9, 0.0)  # the doorway, between a hall (y > 0) and a corridor (y < 0); the leaf is 0.9 m wide


def _record(into="hall"):
    box = lambda x0, y0, x1, y1: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]  # noqa: E731
    return {"rooms": [{"roomId": "hall", "label": "hall", "kind": "indoor", "polygon": box(0, 0, 5, 4)},
                      {"roomId": "corridor", "label": "corridor", "kind": "indoor", "polygon": box(0, -2, 5, 0)}],
            "openings": [{"openingId": "door", "kind": "door", "label": "door", "rooms": ["hall", "corridor"], "height": 2.1,
                          "span": [list(A), list(B)], "hinge": list(A), "swingInto": into}],
            "objects": []}


def _me(x, y, room="hall", lying=False):
    return {"jun": {"x": x, "y": y, "room": room, "lying": lying}}


@pytest.mark.parametrize("state", ["open", "ajar"])
def test_who_stands_in_the_leafs_path_steps_straight_out_past_its_reach(state):
    out = wm.clear_of_the_leaf(_record(), _me(2.4, 0.5), {"door": state}, {"door": "jun"})["jun"]
    reach = math.dist(A, B) + wm.PAST_THE_LEAF
    assert out["x"] == pytest.approx(2.45) and out["y"] > 0
    assert math.dist(A, (out["x"], out["y"])) == pytest.approx(reach, abs=0.01)
    assert out["room"] == "hall"


@pytest.mark.parametrize("why,record,placed,doors", [
    ("already clear", _record(), _me(2.45, 2.5), {"door": "open"}),
    ("on the other side", _record(), _me(2.4, -0.5, room="corridor"), {"door": "open"}),
    ("the door is shut", _record(), _me(2.4, 0.5), {"door": "closed"}),
    ("lying down", _record(), _me(2.4, 0.5, lying=True), {"door": "open"}),
    ("no hinge", {**_record(), "openings": [{**_record()["openings"][0], "hinge": None}]}, _me(2.4, 0.5), {"door": "open"}),
])
def test_nobody_else_is_moved(why, record, placed, doors):
    assert wm.clear_of_the_leaf(record, placed, doors, {"door": "jun"}) == placed, why


def test_nobody_is_put_where_there_is_no_room_to_stand():
    record = _record()
    record["rooms"][0]["polygon"] = [[0, 0], [5, 0], [5, 1.0], [0, 1.0]]  # the hall ends before the leaf's reach
    placed = _me(2.4, 0.5)
    assert wm.clear_of_the_leaf(record, placed, {"door": "open"}, {"door": "jun"}) == placed


def test_the_picture_request_says_who_will_stop_the_door_stands_back():
    line = cs.left_for_later({"people": [], "items": [], cs.WAITS: [{"id": "jun", "name": "Jun", "stops": True}]})
    assert cs.WAITING.format(name="Jun") in line and cs.CLEAR.format(name="Jun") in line
    plain = cs.left_for_later({"people": [], "items": [], cs.WAITS: [{"id": "jun", "name": "Jun"}]})
    assert cs.CLEAR.format(name="Jun") not in plain
