"""Mutation triage E (2026-12-17): the survivors of campaign run-3 on ``rc3_world_guide.py`` that are real gaps.

- Where two rooms share a wall, the guide shows the camera's own side of it: whichever way the walls run, whichever
  room the camera stands in, close to the wall or far, and however long and thin the room behind it is.
- A room's walls reach its own height (2.4 m when none is given).
- A doorway with no leaf to draw (an archway, a door with no hinge) is drawn as an opening, never a failure.

Invented data only (P6): three rooms of a small house, and a long thin pantry beside a kitchen.
"""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app.core import rc3_world_guide as wg

SIZE = (320, 180)
HOUSE = {"room_west": [[2, 3], [6, 3], [6, 9], [2, 9]],  # anticlockwise
         "room_east": [[6, 3], [10, 3], [10, 9], [6, 9]],
         "room_north": [[2, 9], [6, 9], [6, 13], [2, 13]]}
# (the camera's room, the other room, where the camera stands and which way it looks; it faces the wall they share)
CASES = [("room_west", "room_east", (3.0, 5.0, 90.0)),  # the shared wall x = 6, seen from the west
         ("room_east", "room_west", (9.0, 7.5, 270.0)),  # the same wall from the east
         ("room_west", "room_north", (4.5, 4.0, 0.0)),  # the shared wall y = 9, seen from the south
         ("room_north", "room_west", (3.0, 12.0, 180.0)),  # the same wall from the north
         ("room_west", "room_east", (5.5, 6.0, 90.0))]  # half a metre from the shared wall


def _record(polygons: dict, order: list[str], clockwise: bool = False) -> dict:
    return {"rooms": [{"roomId": k, "height": 2.4, "polygon": list(reversed(polygons[k])) if clockwise else polygons[k]}
                      for k in order], "openings": [], "objects": []}


def _plan(x: float, y: float, yaw: float) -> dict:
    return {"camera": {"x": x, "y": y, "z": 1.4, "yaw": yaw, "hfov": 60.0, "pitch": 0.0}, "doors": {}, "placed": {}}


def _centre(png: bytes) -> list[tuple[int, int, int]]:
    """The pixels round the middle of the frame, where the shared wall is."""
    image = Image.open(io.BytesIO(png)).convert("RGB")
    w, h = image.size
    return [image.getpixel((w // 2 + dx, h // 2 + dy)) for dx in (-6, 0, 6) for dy in (-6, 0, 6)]


def _own_side_is_drawn(polygons: dict, own: str, other: str, at: tuple[float, float, float], clockwise: bool) -> None:
    plan = _plan(*at)
    both = wg.render(_record(polygons, [other, own], clockwise), plan, SIZE)  # the other room comes first
    alone = wg.render(_record(polygons, [own], clockwise), plan, SIZE)
    behind = wg.render(_record(polygons, [other], clockwise), plan, SIZE)  # the other room's side, from behind
    assert _centre(alone) != _centre(behind)  # the two sides look different, so the check below can tell them apart
    assert _centre(both) == _centre(alone)


@pytest.mark.parametrize("clockwise", [False, True])
@pytest.mark.parametrize(("own", "other", "at"), CASES)
def test_the_camera_s_own_side_of_a_shared_wall_is_the_one_drawn(own, other, at, clockwise):
    _own_side_is_drawn(HOUSE, own, other, at, clockwise)


def test_the_kitchen_s_side_of_the_wall_it_shares_with_a_long_thin_pantry_is_drawn():
    rooms = {"room_pantry": [[0, 0], [20, 0], [20, 0.15], [0, 0.15]], "room_kitchen": [[0, 0.15], [20, 0.15], [20, 5],
                                                                                       [0, 5]]}
    _own_side_is_drawn(rooms, "room_kitchen", "room_pantry", (10.0, 3.0, 180.0), False)


@pytest.mark.parametrize(("height", "top"), [(3.1, 3.1), (None, 2.4)])
def test_a_room_s_walls_reach_its_own_height(height, top):
    room = {"roomId": "room_hall", "polygon": HOUSE["room_west"], **({"height": height} if height else {})}
    faces = wg._quads({"rooms": [room], "openings": [], "objects": []}, _plan(3.0, 5.0, 90.0))
    assert {round(z, 3) for face, _colour in faces for _x, _y, z in face} == {0.0, top}


@pytest.mark.parametrize("opening", [
    {"openingId": "arch_1", "kind": "archway", "rooms": ["room_west", "room_east"], "span": [[6, 5], [6, 6]],
     "height": 2.1},
    {"openingId": "door_1", "kind": "door", "rooms": ["room_west", "room_east"], "span": [[6, 5], [6, 6]],
     "height": 2.1}])  # a door with no hinge has no leaf to turn
def test_a_doorway_with_no_leaf_is_an_opening_in_the_wall(opening):
    record = {**_record(HOUSE, ["room_east", "room_west"]), "openings": [opening]}
    plan = _plan(3.0, 5.5, 90.0)
    assert not any(colour == wg.DOOR for _face, colour in wg._quads(record, plan))
    png = wg.render(record, plan, SIZE)
    assert Image.open(io.BytesIO(png)).size == SIZE
