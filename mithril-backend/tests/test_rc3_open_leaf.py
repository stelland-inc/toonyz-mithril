"""An open door as the camera sees it: which side of the doorway its leaf is fixed to and where its handle is.

Every condition of it: hinges at either end, opening into either room, the camera in either room and at any angle, open,
ajar and closed, a doorway on any wall. What must be true is worked out here from the angles at the camera alone, without
the projection the code uses (demo of 2026-12-19: the request asked for the handle at the wrong end).
"""

import math

import pytest

from app.core import rc3_frame_prompt as fp
from app.core import rc3_world_model as wm

A, B = [2.0, 0.0], [2.9, 0.0]  # the doorway, in the wall between a hall (y > 0) and a corridor (y < 0)
CAMERAS = [(x, y) for x in (0.6, 1.6, 2.45, 3.4, 4.6) for y in (-1.7, -0.9, 0.9, 1.9, 3.2)]


def _turned(p, quarter):
    x, y = p
    for _ in range(quarter):
        x, y = -y, x
    return [round(x, 6), round(y, 6)]


def _record(hinge, into, quarter=0):
    box = lambda x0, y0, x1, y1: [_turned(p, quarter) for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]  # noqa: E731
    return {"rooms": [{"roomId": "hall", "label": "hall", "kind": "indoor", "polygon": box(0, 0, 5, 4)},
                      {"roomId": "corridor", "label": "corridor", "kind": "indoor", "polygon": box(0, -2, 5, 0)}],
            "openings": [{"openingId": "door", "kind": "door", "label": "flat door", "rooms": ["hall", "corridor"], "height": 2.1,
                          "span": [_turned(A, quarter), _turned(B, quarter)], "hinge": _turned(hinge, quarter), "swingInto": into}],
            "objects": []}


def _bearing(camera, p):
    return math.atan2(p[1] - camera[1], p[0] - camera[0])


def _side(camera, start, end):
    """Seen from ``camera``, whether ``end`` is left or right of ``start`` (a turn to the left is counter-clockwise)."""
    turn = (_bearing(camera, end) - _bearing(camera, start) + math.pi) % (2 * math.pi) - math.pi
    return "left" if turn > 0 else "right"


def _tip(hinge, into, angle, quarter):
    """The free end, turned ``angle`` degrees from the closed door into the room it opens into."""
    free = B if hinge == A else A
    length, sign = math.dist(hinge, free), 1 if free[0] > hinge[0] else -1
    up = 1 if into == "hall" else -1
    tip = (hinge[0] + sign * length * math.cos(math.radians(angle)), hinge[1] + up * length * math.sin(math.radians(angle)))
    return _turned(tip, quarter)


@pytest.mark.parametrize("quarter", range(4))
@pytest.mark.parametrize("state,angle", [("open", 80), ("ajar", 30)])
@pytest.mark.parametrize("into", ["hall", "corridor"])
@pytest.mark.parametrize("hinge", [A, B])
def test_the_leaf_hangs_and_stretches_as_the_camera_sees_it(hinge, into, state, angle, quarter):
    record, checked = _record(hinge, into, quarter), 0
    o = record["openings"][0]
    h, free, tip = _turned(hinge, quarter), _turned(B if hinge == A else A, quarter), _tip(hinge, into, angle, quarter)
    for where in CAMERAS:
        cam = _turned(where, quarter)
        middle = _turned([2.45, 0.0], quarter)
        pose = {"x": cam[0], "y": cam[1], "z": 1.4, "pitch": 0.0, "hfov": 70.0, "yaw": 0.0}
        pose["yaw"] = min(range(0, 360), key=lambda y: math.dist(wm._forward(y), [  # noqa: B023
            (middle[0] - cam[0]) / math.dist(cam, middle), (middle[1] - cam[1]) / math.dist(cam, middle)]))  # noqa: B023
        leaf = wm.leaf_seen(record, o, pose, state)
        if leaf is None:
            assert wm.leaf_span(record, o, pose, state) is None
            continue
        assert leaf["edge"] == _side(cam, free, h), (where, "the side of the doorway the hinges are on")
        if not leaf["edgeOn"]:
            assert leaf["way"] == _side(cam, h, tip), (where, "where the handle is")
            checked += 1
    assert checked >= 12


def test_a_closed_door_and_one_without_hinges_have_no_open_leaf():
    record = _record(A, "hall")
    pose = {"x": 2.4, "y": 3.0, "z": 1.4, "pitch": 0.0, "hfov": 70.0, "yaw": 180.0}
    assert wm.leaf_seen(record, record["openings"][0], pose, "closed") is None
    assert wm.leaf_seen(record, {**record["openings"][0], "hinge": None}, pose, "open") is None


@pytest.mark.parametrize("edge,way,words", [
    ("right", "right", ["hinges to the right side", "stretches to the right", "clear of the opening", "handle at the right, free end"]),
    ("left", "left", ["hinges to the left side", "stretches to the left", "clear of the opening", "handle at the left, free end"]),
    ("right", "left", ["hinges to the right side", "stretches to the left", "across part of the opening", "handle at the left, free end"]),
    ("left", "right", ["hinges to the left side", "stretches to the right", "across part of the opening", "handle at the right, free end"]),
])
def test_the_request_says_where_the_handle_is(edge, way, words):
    record = _record(A, "hall")
    plan = {"camera": {"room": "hall", "x": 1, "y": 1}, "view": {"items": []}}
    said = fp._open_leaf(record, plan, record["openings"][0], {"edge": edge, "way": way, "edgeOn": False, "wide": 0.3}, True)
    assert all(w in said for w in words) and "shows it closed" in said and said.endswith("closed")
    thin = fp._open_leaf(record, plan, record["openings"][0], {"edge": edge, "way": way, "edgeOn": True, "wide": 0.01}, False)
    assert "edge-on" in thin and f"{edge} side" in thin and "shows it closed" not in thin


# --- a leaf that runs back into the next room, and words that have the hinges on the other side (shot 3-5, 2026-12-20) ----


def test_an_open_leaf_that_runs_back_is_a_strip_at_its_side_and_never_across_the_doorway():
    """The door swings into the corridor and stands open; the camera is square to the doorway, in the hall and in the corridor."""
    record = _record(A, "corridor")
    o = record["openings"][0]
    mid = [(o["span"][0][i] + o["span"][1][i]) / 2 for i in (0, 1)]
    seen = {}
    for out in (1.3, -1.3):
        pose = {"x": mid[0], "y": mid[1] + out, "z": 0.12, "pitch": 0.0, "hfov": 50.0, "yaw": 180.0 if out > 0 else 0.0}
        seen[wm.room_of(record, (pose["x"], pose["y"]))] = wm.leaf_seen(record, o, pose, "open")
    far, near = seen["hall"], seen["corridor"]
    assert far["runsBack"] and far["wide"] < wm.LEAF_STRIP and not (near or {}).get("runsBack")
    plan = {"camera": {"room": "hall", "x": 1, "y": 1}, "view": {"items": []}}
    said = fp._open_leaf({**record, "madeBy": wm.PLANNED}, plan, o, far, True)
    assert "into the corridor" in said and "at that side" in said and "No leaf stands across the doorway" in said
    assert "across part of the opening" in fp._open_leaf(record, plan, o, far, True)  # a measured place: as before


@pytest.mark.parametrize("text,side", [
    ("현관문이 오른쪽에서 왼쪽 문틀을 향해 빠르게 닫혀 오다 멈춘다.", "right"), ("왼쪽에서 닫혀 오는 문짝 하단.", "left"),
    ("The door swings shut from the right toward the left jamb.", "right"), ("The door is closing in from the left.", "left"),
    ("문이 빠르게 닫힌다.", None), ("The door closes.", None), ("나린이 오른쪽에서 왼쪽으로 걸어간다.", None)])
def test_the_side_the_words_have_a_closing_door_come_from(text, side):
    from app.core import rc3_step4_words as words

    assert words.leaf_side({"entry_state": "x", "composition": text}) == side
