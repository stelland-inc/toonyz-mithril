"""Mutation triage F (2026-12-17): the world model's behaviour that the run-3 campaign's survivors showed no test held.

Every place, name and size here is invented (P6): Mina's flat and its corridor (``tests/test_rc3_world_model.FLAT``), the
narrow corridor of ``tests/test_rc3_keyframe_information.CORRIDOR``, and a few small places made here (an empty studio,
a studio whose door is in its north wall, an L-shaped hall with an archway to a yard, a loft with a long bench).
Offline and $0; nothing here calls a model, Firestore or S3.
"""

from __future__ import annotations

import copy
import math

import pytest

import tests.test_rc3_keyframe_information as kfi
import tests.test_rc3_world_model as base
import tests.test_rc4_world_builder as wb
from app.core import rc3_world_model as wm
from tests.test_rc3_world_model import registered  # noqa: F401

FLAT, TWO, AT_DOOR, NEW_DOOR, THROUGH = base.FLAT, base.TWO, base.AT_DOOR, base.NEW_DOOR, base.THROUGH
CORRIDOR, BOTH, SIDES = kfi.CORRIDOR, kfi.BOTH, kfi.SIDES
ASPECT = 16 / 9


def _shot(**change):
    shot = {"shotId": "SH", "camera": {"size": "MS", "angle": "eye", "toward": "C_MINA"}, "inFrame": TWO,
            "people": AT_DOOR, "doors": {"door_front": "open"}}
    shot.update(change)
    return shot


def _plan(record=FLAT, **change):
    return wm.shot_plan(copy.deepcopy(record), _shot(**change))


def _at(placed):
    return {e: (round(p["x"], 6), round(p["y"], 6)) for e, p in placed.items()}


def _with_balcony(keep_front=True):
    """FLAT with a balcony west of the flat, through a door the staging calls ``door_b``."""
    record = copy.deepcopy(FLAT)
    record["rooms"].append({"roomId": "balcony", "label": "balcony", "height": 2.4,
                            "polygon": [[-1.5, 0], [-0.12, 0], [-0.12, 4.0], [-1.5, 4.0]]})
    back = {"openingId": "door_back", "kind": "door", "label": "balcony door", "rooms": ["flat", "balcony"],
            "span": [[0.0, 0.4], [0.0, 1.2]], "height": 2.05, "hinge": [0.0, 1.2], "swingInto": "balcony",
            "stagingIds": ["door_b"]}
    record["openings"] = [back, *(record["openings"] if keep_front else [])]
    return record


# --- doorways found from the zones staging says they join ---------------------------------------------------------


def test_a_door_whose_zones_carry_no_label_words_is_found_by_their_ids():
    for entry in ({"between": ["zone_entry", "zone_hallway"]}, {"between": ["zone_entry", "zone_hallway"], "labels": []},
                  {"between": ["zone_entry", "zone_hallway"], "labels": ["entryway"]}):
        shot = {"doors": {"door_x9": "open"}, "doorZones": {"door_x9": entry}}
        assert wm.doors_by_zones(FLAT, shot) == {"door_x9": "door_front"}


def test_a_doorway_is_found_only_between_the_two_rooms_it_joins():
    record = _with_balcony(keep_front=False)  # the flat's only doorway leads to the balcony, not the corridor
    assert wm.validate(record) == []
    assert wm._opening_by_zones(record, ["zone_entry", "zone_hallway"], ["entryway", "corridor"]) is None
    assert wm.doors_by_zones(record, {"doors": {"door_x9": "open"}, "doorZones": NEW_DOOR}) == {}


def test_a_staging_id_that_names_a_doorway_is_never_matched_again_by_its_zones():
    record = _with_balcony()
    # door_b names the balcony door; the zones it is said to join are those of the front door
    shot = {"doors": {"door_b": "open"}, "doorZones": {"door_b": NEW_DOOR["door_x9"]}}
    assert wm.doors_by_zones(record, shot) == {}
    assert wm.doors_by_zones(FLAT, {"doors": {"door_front": "open"}, "doorZones": {"door_front": NEW_DOOR["door_x9"]}}) == {}


def test_a_doorway_named_only_among_the_staged_doors_still_takes_no_other_name():
    shot = {"doors": {"door_front": "closed"}, "doorZones": NEW_DOOR}
    assert wm.doors_by_zones(FLAT, shot) == {}


def test_a_doorway_with_no_approved_far_side_is_named_by_its_staging_id_too():
    record = copy.deepcopy(FLAT)
    record["missing"] = [{"openingId": "door_balcony", "kind": "door", "label": "balcony door", "rooms": ["flat", "hall"],
                          "span": [[0.0, 1.0], [0.0, 1.9]], "hinge": [0.0, 1.9], "stagingIds": ["door_known"],
                          "room": "flat"}]
    shot = {"doors": {"door_known": "open"}, "doorZones": {"door_known": NEW_DOOR["door_x9"]}}
    assert wm.doors_by_zones(record, shot) == {}  # it names the balcony door, never the front door its zones join


def test_entries_of_the_missing_list_that_are_no_doorway_are_passed_over():
    record = copy.deepcopy(FLAT)
    record["missing"] = ["not a doorway", {"kind": "door", "stagingIds": ["door_x9"]}]
    shot = {"doors": {"door_x9": "open"}, "doorZones": NEW_DOOR}
    assert wm.doors_by_zones(record, shot) == {"door_x9": "door_front"}
    assert _plan(record, doors={"door_x9": "open"}, doorZones=NEW_DOOR)["doors"] == {"door_front": "open"}


def _with_store_door():
    """CORRIDOR with a store door in the corridor's own south wall, listed as joining the corridor to itself."""
    record = copy.deepcopy(CORRIDOR)
    record["openings"].append({"openingId": "door_store", "kind": "door", "label": "store door",
                               "rooms": ["room_hall", "room_hall"], "span": [[5.0, 0.2], [5.9, 0.2]], "height": 2.0,
                               "hinge": [5.0, 0.2], "swingInto": "room_hall"})
    record["zones"].append({"zoneId": "zone_store", "label": "by the store door", "room": "room_hall",
                            "at": [5.45, 1.1]})
    return record


def test_a_doorway_listed_from_a_room_into_itself_never_joins_two_zones_or_moves_anyone():
    record = _with_store_door()
    assert wm.validate(record) == []
    assert wm._opening_by_zones(record, ["zone_hall", "zone_store"]) is None  # both zones are in the corridor
    placed, _ = wm.place_people(record, [{"entityId": "C_ABE", "zone": "zone_store"}])
    doors = {"door_front": "closed", "door_store": "ajar"}
    assert wm.gap_positions(record, placed, [{"entity_id": "C_ABE"}], doors, "room_hall") == []
    behind_leaf = {"C_ABE": {**placed["C_ABE"], "x": 5.2, "y": 0.35}}
    assert wm.blocked(record, (5.6, 0.3), (5.2, 0.35), doors)
    assert wm._into_the_gap(record, behind_leaf, [{"entity_id": "C_ABE"}], doors, "room_hall", (5.6, 0.3)) is None


# --- people --------------------------------------------------------------------------------------------------------


def test_people_lying_in_one_zone_lie_on_its_lying_point_and_are_never_spread():
    people = [{"entityId": "C_MINA", "zone": "zone_bed", "posture": "lying"},
              {"entityId": "C_JUN", "zone": "zone_bed", "posture": "lying"}]
    placed, _ = wm.place_people(FLAT, people)
    assert _at(placed) == {"C_JUN": (0.55, 3.0), "C_MINA": (0.55, 3.0)}
    mixed, _ = wm.place_people(FLAT, [people[0], {"entityId": "C_JUN", "zone": "zone_bed", "posture": "standing"}])
    assert _at(mixed)["C_MINA"] == (0.55, 3.0)


def test_people_sharing_a_zone_stand_along_its_spread_axis_in_the_order_of_their_ids():
    placed, _ = wm.place_people(FLAT, [{"entityId": "C_MINA", "zone": "zone_entry"},
                                       {"entityId": "C_JUN", "zone": "zone_entry"}])
    assert _at(placed) == {"C_JUN": (2.55, 1.175), "C_MINA": (2.55, 1.725)}  # spread north-south, 0.55 m apart


def test_a_person_with_no_posture_stands_and_one_with_no_recorded_height_says_so():
    placed, _ = wm.place_people(FLAT, [{"entityId": "C_X", "zone": "zone_entry"}, {"entityId": "C_MINA", "zone": "zone_bed"}])
    assert placed["C_X"]["posture"] == "standing" and placed["C_X"]["heightKnown"] is False
    assert placed["C_X"]["height"] == wm.STANDARD_HEIGHT
    assert "heightKnown" not in placed["C_MINA"] and placed["C_MINA"]["height"] == 1.6


# --- room to stand -------------------------------------------------------------------------------------------------

AT_HALL = (3.6, 0.85)


def test_a_door_staging_does_not_list_stands_open_when_finding_room_to_stand():
    near_leaf = (3.6, 1.05)
    assert not wm._room_to_stand(CORRIDOR, "room_hall", AT_HALL, near_leaf, {})
    assert wm._room_to_stand(CORRIDOR, "room_hall", AT_HALL, near_leaf, {"door_front": "closed"})


def test_someone_may_stand_just_in_front_of_a_closed_door_or_an_archway():
    in_front = (3.2, 0.85)  # 0.2 m from the door: clear of the wall's margin, inside the reach of an open leaf
    assert wm._room_to_stand(CORRIDOR, "room_hall", AT_HALL, in_front, {"door_front": "closed"})
    arch = copy.deepcopy(CORRIDOR)
    arch["openings"][0].update(kind="archway", hinge=None, swingInto=None)
    assert wm._room_to_stand(arch, "room_hall", AT_HALL, in_front, {"door_front": "open"})


def test_a_doorway_s_own_leaf_object_is_the_door_not_furniture():
    against = (3.16, 0.85)  # within half a body of the leaf object's box
    assert wm._room_to_stand(CORRIDOR, "room_hall", AT_HALL, against, {"door_front": "closed"})


@pytest.mark.parametrize("p, ok", [
    ((4.5, 0.8), False), ((4.45, 0.8), True),  # west of the crate
    ((5.1, 0.8), False), ((5.15, 0.8), True),  # east
    ((4.8, 0.6), False), ((4.8, 0.55), True),  # south
])
def test_furniture_keeps_half_a_body_of_room_on_every_side(p, ok):
    record = copy.deepcopy(CORRIDOR)
    record["objects"].append({"objectId": "room_hall.obj_crate", "label": "crate", "room": "room_hall",
                              "box": [4.6, 0.7, 5.0, 0.9], "z": [0, 0.8]})
    assert bool(wm._room_to_stand(record, "room_hall", AT_HALL, p, {"door_front": "closed"})) is ok


# --- other ways to stand ---------------------------------------------------------------------------------------------

OPEN = {"schema": wm.SCHEMA, "placeKey": "BG:OPEN", "version": 1, "status": "approved",
        "rooms": [{"roomId": "studio", "label": "studio", "height": 2.6, "polygon": [[0, 0], [6, 0], [6, 6], [0, 6]]}],
        "openings": [], "objects": [],
        "zones": [{"zoneId": "z_mid", "label": "middle", "room": "studio", "at": [3.0, 3.0]}], "cast": [], "pictures": []}
PAIR = [{"entityId": "C_A", "zone": "z_mid"}, {"entityId": "C_B", "zone": "z_mid"}]
PAIR_IN = [{"entity_id": "C_A"}, {"entity_id": "C_B"}]


def _ways(ways):
    """Each way as (B's offset from A, the pair's midpoint), in metres."""
    return [((round(w["C_B"]["x"] - w["C_A"]["x"], 3), round(w["C_B"]["y"] - w["C_A"]["y"], 3)),
             (round((w["C_A"]["x"] + w["C_B"]["x"]) / 2, 3), round((w["C_A"]["y"] + w["C_B"]["y"]) / 2, 3))) for w in ways]


def test_in_a_free_zone_the_other_ways_turn_clockwise_from_east_around_its_point():
    placed, _ = wm.place_people(OPEN, PAIR)
    ways = _ways(wm.arrangements(OPEN, placed, PAIR_IN, {}))
    d = round(wm.SHARED_SPACING / math.sqrt(2), 3)
    t = round(wm.TALKING_SPACING / math.sqrt(2), 3)
    s, w = wm.SHARED_SPACING, wm.TALKING_SPACING
    assert [offset for offset, _mid in ways] == [
        (s, 0.0), (d, -d), (0.0, -s), (-d, -d), (-s, 0.0), (-d, d), (0.0, s), (d, d),
        (w, 0.0), (t, -t), (0.0, -w), (-t, -t), (-w, 0.0), (-t, t), (0.0, w), (t, t)]
    assert {mid for _offset, mid in ways} == {(3.0, 3.0)}  # around the zone's point


def test_a_named_axis_keeps_its_line_in_both_orders():
    named = copy.deepcopy(OPEN)
    named["zones"][0]["spread"] = [1, 0]
    placed, _ = wm.place_people(named, PAIR)
    ways = _ways(wm.arrangements(named, placed, PAIR_IN, {}))
    assert [offset for offset, _mid in ways] == [(0.55, 0.0), (-0.55, 0.0), (0.9, 0.0), (-0.9, 0.0)]


def test_a_pair_with_no_room_at_the_point_steps_aside_by_the_first_clear_direction():
    shelf = copy.deepcopy(OPEN)
    shelf["zones"][0]["spread"] = [1, 0]
    shelf["objects"] = [{"objectId": "shelf", "label": "low shelf", "room": "studio", "box": [1.0, 3.1, 5.0, 3.4],
                         "z": [0, 0.8]}]  # just north of the point, wider than the pair
    placed, _ = wm.place_people(shelf, PAIR)
    ways = _ways(wm.arrangements(shelf, placed, PAIR_IN, {}))
    step = round(0.2 / math.sqrt(2), 3)
    # east alone does not clear the shelf; south-east, the next way round, does
    assert {mid for _offset, mid in ways} == {(round(3.0 + step, 3), round(3.0 - step, 3))}


def test_the_other_ways_read_the_in_frame_list_by_either_id_key():
    placed, _ = wm.place_people(OPEN, PAIR)
    keyed = [{"entityId": "C_A"}, {"entityId": "C_B"}]
    assert wm.arrangements(OPEN, placed, keyed, {}) == wm.arrangements(OPEN, placed, PAIR_IN, {})
    assert len(wm.arrangements(OPEN, placed, keyed, {})) == 16


def test_people_of_a_zone_the_record_does_not_list_are_left_where_they_are():
    placed, _ = wm.place_people(OPEN, PAIR)
    unlisted = {**copy.deepcopy(OPEN), "zones": []}
    assert wm.arrangements(unlisted, placed, PAIR_IN, {}) == []


# --- someone seen through an ajar door ----------------------------------------------------------------------------

# The studio's door is in its north wall (hinged at its east end, swinging into the studio); a landing lies beyond.
NORTH = {"schema": wm.SCHEMA, "placeKey": "BG:NORTH", "version": 1, "status": "approved",
         "rooms": [{"roomId": "flat", "label": "studio", "height": 2.4, "polygon": [[0, 0], [4, 0], [4, 4], [0, 4]]},
                   {"roomId": "hall", "label": "landing", "height": 2.4,
                    "polygon": [[0, 4.12], [4, 4.12], [4, 6], [0, 6]]}],
         "openings": [{"openingId": "door_n", "kind": "door", "label": "studio door", "rooms": ["flat", "hall"],
                       "span": [[1.5, 4.0], [2.4, 4.0]], "height": 2.05, "hinge": [2.4, 4.0], "swingInto": "flat"}],
         "objects": [], "zones": [{"zoneId": "z_in", "label": "inside the door", "room": "flat", "at": [2.0, 3.2]},
                                  {"zoneId": "z_out", "label": "landing", "room": "hall", "at": [2.0, 4.8]}],
         "cast": [{"entityId": "C_MINA", "name": "Mina", "height": 1.6}], "pictures": []}
MINA_IN = [{"entity_id": "C_MINA", "screen": "center", "depth": "mid"}]


def _north(at=(2.0, 3.2), hinge_first=False):
    record = copy.deepcopy(NORTH)
    record["zones"][0]["at"] = list(at)
    if hinge_first:
        record["openings"][0]["span"].reverse()
    placed, _ = wm.place_people(record, [{"entityId": "C_MINA", "zone": "z_in"}])
    return record, placed


def test_the_gap_positions_run_along_the_door_s_wall_away_from_its_hinge():
    record, placed = _north()
    ways = wm.gap_positions(record, placed, MINA_IN, {"door_n": "ajar"}, "hall")
    assert [(round(w["C_MINA"]["x"], 3), w["C_MINA"]["y"]) for w in ways] == [
        (1.9, 3.2), (1.8, 3.2), (1.7, 3.2), (1.6, 3.2), (1.5, 3.2)]
    hinge_first, placed_again = _north(hinge_first=True)
    assert wm.gap_positions(hinge_first, placed_again, MINA_IN, {"door_n": "ajar"}, "hall") == ways


def test_only_an_ajar_door_gives_gap_positions():
    record, placed = _north()
    for state in ("open", "closed"):
        assert wm.gap_positions(record, placed, MINA_IN, {"door_n": state}, "hall") == []


def test_the_gap_positions_read_the_in_frame_list_by_either_id_key_and_pass_over_nobody():
    record, placed = _north()
    want = wm.gap_positions(record, placed, MINA_IN, {"door_n": "ajar"}, "hall")
    keyed = [{"entityId": "C_MINA"}, {"entity_id": "C_NOBODY"}]
    assert wm.gap_positions(record, placed, keyed, {"door_n": "ajar"}, "hall") == want


def test_someone_behind_an_ajar_leaf_steps_along_its_wall_until_the_camera_s_zone_sees_them():
    record, placed = _north(at=(2.0, 3.55))
    assert wm.blocked(record, (2.0, 4.8), (2.0, 3.55), {"door_n": "ajar"})
    moved = wm._into_the_gap(record, placed, MINA_IN, {"door_n": "ajar"}, "hall", (2.0, 4.8))
    assert (round(moved["C_MINA"]["x"], 3), moved["C_MINA"]["y"]) == (1.6, 3.55)
    assert not wm.blocked(record, (2.0, 4.8), (moved["C_MINA"]["x"], 3.55), {"door_n": "ajar"})
    hinge_first, placed_again = _north(at=(2.0, 3.55), hinge_first=True)
    assert wm._into_the_gap(hinge_first, placed_again, MINA_IN, {"door_n": "ajar"}, "hall", (2.0, 4.8)) == moved


def test_the_move_through_the_gap_reads_either_id_key_and_passes_over_nobody():
    record, placed = _north(at=(2.0, 3.55))
    want = wm._into_the_gap(record, placed, MINA_IN, {"door_n": "ajar"}, "hall", (2.0, 4.8))
    keyed = [{"entity_id": "C_NOBODY"}, {"entityId": "C_MINA"}]
    assert wm._into_the_gap(record, placed, keyed, {"door_n": "ajar"}, "hall", (2.0, 4.8)) == want


def test_the_move_through_the_gap_uses_the_ajar_door_between_the_two_rooms_only():
    record = _with_balcony()  # the balcony door is listed first, hinged at the other end from the front door
    record["openings"][0]["hinge"] = [0.0, 0.4]
    assert wm.validate(record) == []
    placed, _ = wm.place_people(record, [AT_DOOR[0]])
    doors = {"door_back": "closed", "door_front": "ajar"}
    moved = wm._into_the_gap(record, placed, THROUGH["in_frame"], doors, "hall", (3.9, 1.45))
    single = wm._into_the_gap(FLAT, wm.place_people(FLAT, [AT_DOOR[0]])[0], THROUGH["in_frame"], {"door_front": "ajar"},
                              "hall", (3.9, 1.45))
    assert moved == single and moved["C_MINA"]["x"] == 2.55 and moved["C_MINA"]["y"] < 1.45


def test_a_camera_that_has_left_its_room_or_hides_someone_cannot_see_the_shot():
    assert wm._cannot_see({"notes": ["C_MINA:blocked"]})
    assert wm._cannot_see({"notes": ["camera_room"]})
    assert not wm._cannot_see({"notes": ["C_MINA:screen", "C_MINA:out", "axis"]})


# --- what a camera sees ----------------------------------------------------------------------------------------------


def test_an_opening_or_object_without_a_label_is_named_by_its_id():
    record = copy.deepcopy(FLAT)
    del record["openings"][0]["label"]
    del record["objects"][0]["label"]
    pose = {"x": 1.0, "y": 0.4, "z": 1.5, "yaw": 45.0, "hfov": 90.0, "pitch": 0.0}
    labels = {it["id"]: it["label"] for it in wm.view(record, pose, {}, {"door_front": "open"}, ASPECT)["items"]}
    assert labels["door_front"] == "door_front" and labels["bed"] == "bed"


def test_an_opening_staging_does_not_list_is_a_closed_door_or_an_open_archway():
    pose = {"x": 1.0, "y": 0.4, "z": 1.5, "yaw": 45.0, "hfov": 90.0, "pitch": 0.0}
    door = next(it for it in wm.view(FLAT, pose, {}, {}, ASPECT)["items"] if it["id"] == "door_front")
    assert door["state"] == "closed"
    arch = copy.deepcopy(FLAT)
    arch["openings"][0].update(kind="archway", hinge=None, swingInto=None)
    seen = wm.view(arch, pose, {}, {}, ASPECT)
    assert next(it for it in seen["items"] if it["id"] == "door_front")["state"] == "open"
    assert seen["rooms"] == ["flat", "hall"]


def test_a_turned_footprint_is_seen_by_its_own_corners():
    """A diamond 1 m across, 3 m ahead: its widest point is 3 m away, not the near edge of its bounding box."""
    record = copy.deepcopy(OPEN)
    record["objects"] = [{"objectId": "rug", "label": "round table", "room": "studio", "box": [2.5, 2.5, 3.5, 3.5],
                          "z": [0, 0.7], "corners": [[3.0, 2.5], [3.5, 3.0], [3.0, 3.5], [2.5, 3.0]]}]
    pose = {"x": 3.0, "y": 0.0, "z": 1.5, "yaw": 0.0, "hfov": 60.0, "pitch": 0.0}
    box = wm.view(record, pose, {}, {}, ASPECT)["items"][0]["box"]
    half = 0.5 / (3.0 * 2 * math.tan(math.radians(30)))
    assert box["u0"] == round(0.5 - half, 4) and box["u1"] == round(0.5 + half, 4) and box["depth"] == 2.5


def _l_hall(vertical=False, yard_first=False):
    """An L-shaped hall (a 6 x 2 m bar along its south side, a 2 x 5 m wing to the north-west) and an archway 1.6 m
    wide in its south wall, from (2.0, 0) to (3.6, 0), to a yard. ``vertical``: the same place mirrored about x = y."""
    hall = {"roomId": "hall", "label": "hall", "height": 3.0, "polygon": [[0, 0], [6, 0], [6, 2], [2, 2], [2, 5], [0, 5]]}
    yard = {"roomId": "yard", "label": "yard", "height": 3.0, "polygon": [[0, -3], [6, -3], [6, 0], [0, 0]]}
    arch = {"openingId": "arch", "kind": "archway", "label": "archway", "rooms": ["hall", "yard"],
            "span": [[2.0, 0.0], [3.6, 0.0]], "height": 2.2}
    record = {"schema": wm.SCHEMA, "rooms": [yard, hall] if yard_first else [hall, yard], "openings": [arch],
              "objects": [], "zones": [], "cast": [], "pictures": []}
    if vertical:
        for room in record["rooms"]:
            room["polygon"] = [[y, x] for x, y in room["polygon"]]
        arch["span"] = [[y, x] for x, y in arch["span"]]
    return record


@pytest.mark.parametrize("vertical, at, yaw, seen", [
    (False, (0.2, 4.3), 149.0, True),  # from the wing: the archway's middle shows past the corner
    (True, (2.2, 1.9), 292.0, True),
    (True, (2.3, 1.9), 291.0, False),  # a step further: its middle is behind the corner
])
def test_an_opening_is_in_view_when_its_middle_is(vertical, at, yaw, seen):
    record = _l_hall(vertical)
    pose = {"x": at[0], "y": at[1], "z": 1.5, "yaw": yaw, "hfov": 80.0, "pitch": 0.0}
    items = [it["id"] for it in wm.view(record, pose, {}, {"arch": "open"}, ASPECT)["items"]]
    assert items == (["arch"] if seen else [])


def test_a_room_seen_only_through_part_of_an_archway_is_still_a_room_in_view():
    record = _l_hall()
    yard_person = {"C_A": {"entityId": "C_A", "name": "Abe", "x": 2.3, "y": -0.8, "room": "yard", "top": 1.7,
                           "lying": False, "height": 1.7}}
    pose = {"x": 1.0, "y": 4.5, "z": 1.5, "yaw": 166.0, "hfov": 80.0, "pitch": 0.0}
    seen = wm.view(record, pose, yard_person, {"arch": "open"}, ASPECT)
    assert [it["id"] for it in seen["items"]] == ["C_A"]  # the archway's middle is behind the corner
    assert seen["rooms"] == ["hall", "yard"]


# --- the camera ------------------------------------------------------------------------------------------------------

PLACED, _ = wm.place_people(FLAT, AT_DOOR)


def _solve(camera, in_frame, record=FLAT, placed=None, doors=None, **kw):
    return wm.solve_camera(record, PLACED if placed is None else placed, camera, in_frame,
                           {"door_front": "open"} if doors is None else doors, ASPECT, **kw)


def _aim_height(cam, aim):
    return cam["z"] + math.tan(math.radians(cam["pitch"])) * math.hypot(aim[0] - cam["x"], aim[1] - cam["y"])


def test_a_camera_with_no_angle_is_at_eye_level_and_looks_level():
    cam = _solve({"size": "MS", "toward": "C_MINA"}, TWO)
    assert cam == _solve({"size": "MS", "angle": "eye", "toward": "C_MINA"}, TWO) and cam["pitch"] == 0.0


def test_the_camera_reads_the_in_frame_list_by_either_id_key_and_passes_over_whoever_is_not_placed():
    keyed = [{"entityId": "C_MINA", "screen": "left"}, {"entityId": "C_JUN", "screen": "right"}]
    camera = {"size": "MS", "angle": "eye", "toward": "C_MINA"}
    want = _solve(camera, TWO)
    assert _solve(camera, keyed) == want
    assert _solve(camera, [*TWO, {"entity_id": "C_GHOST"}]) == want


def test_with_nobody_named_the_camera_looks_toward_the_first_person_in_frame():
    camera = _solve({"size": "MS", "angle": "eye"}, [TWO[0]])
    assert camera["solved"] is True
    assert camera == _solve({"size": "MS", "angle": "eye", "toward": "C_MINA"}, [TWO[0]])
    assert _solve({"size": "MS", "angle": "eye"}, []) == {"solved": False, "reason": wm.UNPLACED}


def test_an_eye_level_camera_toward_a_door_stands_at_a_standing_person_s_eyes():
    lying, _ = wm.place_people(FLAT, [{"entityId": "C_MINA", "zone": "zone_bed", "posture": "lying"}])
    cam = _solve({"size": "MS", "angle": "eye", "toward": "door_front"}, [{"entity_id": "C_MINA"}], placed=lying)
    assert cam["z"] == round(wm.STANDARD_HEIGHT * wm.EYE_FRACTION, 3) and cam["pitch"] == 0.0


def test_under_a_low_ceiling_the_camera_stays_15_cm_below_it():
    low = copy.deepcopy(FLAT)
    for room in low["rooms"]:
        room["height"] = 2.0
    high = _solve({"size": "MS", "angle": "high", "toward": "C_MINA"}, [TWO[0]], record=low,
                  placed=wm.place_people(low, AT_DOOR)[0])
    assert high["z"] == 1.85
    low["cast"][1]["height"] = 2.1  # Jun's eyes (1.95 m) are above that
    tall, _ = wm.place_people(low, [{"entityId": "C_JUN", "zone": "zone_entry"}])
    eye = _solve({"size": "MS", "angle": "eye", "toward": "C_JUN"}, [{"entity_id": "C_JUN"}], record=low, placed=tall)
    assert eye["z"] == 1.85


def test_an_extreme_close_up_of_a_door_looks_at_its_foot():
    cam = _solve({"size": "ECU", "angle": "eye", "toward": "door_front"}, [])
    assert abs(_aim_height(cam, (3.0, 1.45)) - (wm.SHOT_HEIGHT["ECU"] / 2 + 0.05)) < 0.01


def test_a_low_angle_full_shot_looks_at_the_middle_of_the_person():
    cam = _solve({"size": "LS", "angle": "low", "toward": "C_MINA"}, [TWO[0]])
    assert cam["z"] == wm.ANGLE_HEIGHT["low"]
    mina = PLACED["C_MINA"]
    assert abs(_aim_height(cam, (mina["x"], mina["y"])) - mina["top"] / 2) < 0.01


def test_a_place_with_no_room_for_a_camera_says_so():
    cupboard = {"schema": wm.SCHEMA, "placeKey": "BG:CUP", "version": 1, "status": "approved",
                "rooms": [{"roomId": "cup", "label": "cupboard", "height": 2.2,
                           "polygon": [[0, 0], [0.5, 0], [0.5, 0.5], [0, 0.5]]}],
                "openings": [], "objects": [], "zones": [{"zoneId": "z", "room": "cup", "at": [0.25, 0.25]}], "cast": []}
    placed, _ = wm.place_people(cupboard, [{"entityId": "C_A", "zone": "z"}])
    assert wm.solve_camera(cupboard, placed, {"size": "MS", "toward": "C_A"}, [{"entity_id": "C_A"}], {}, ASPECT) == {
        "solved": False, "reason": "WORLD_NO_CAMERA_ROOM"}
    plan = wm.shot_plan(cupboard, {"shotId": "S", "camera": {"size": "MS", "toward": "C_A"},
                                   "inFrame": [{"entity_id": "C_A"}], "people": [{"entityId": "C_A", "zone": "z"}]})
    assert plan["ok"] is False and plan["reason"] == "WORLD_NO_CAMERA_ROOM" and set(plan["placed"]) == {"C_A"}


def test_a_limit_on_looking_down_lowers_the_camera_until_it_holds():
    high = {"size": "MS", "angle": "high", "toward": "C_MINA"}
    free = _plan(camera=high)
    held = wm.shot_plan(copy.deepcopy(FLAT), _shot(camera=high), max_down=10.0)
    assert free["camera"]["pitch"] < -10.0
    assert held["camera"]["pitch"] == -10.0 and held["camera"]["z"] < free["camera"]["z"]


# --- the pictures' own view --------------------------------------------------------------------------------------------


def _chair():
    record = copy.deepcopy(FLAT)
    record["objects"].append({"objectId": "chair", "label": "chair", "room": "flat", "box": [1.3, 1.3, 1.7, 1.6],
                              "z": [0, 0.9]})
    return record


HALL_PICTURE = {"pictureId": "hallpic", "room": "hall", "pose": {"x": 4.5, "y": 1.45, "z": 1.5, "yaw": 270.0, "hfov": 70.0}}


def test_a_picture_s_camera_sees_through_the_open_doorway():
    assert wm.picture_view(_chair(), HALL_PICTURE, ASPECT) == {"door_front", "chair"}


def test_a_picture_drawn_from_farther_back_sees_its_doors_closed():
    record = _chair()
    del record["openings"][0]["hinge"]  # a door with no hinge recorded: no leaf to stop the line, only its closing
    back = {**HALL_PICTURE, "pose": {**HALL_PICTURE["pose"], "back": 0.5}}
    assert wm.picture_view(record, back, ASPECT) == {"door_front"}


# --- the WORLD block -------------------------------------------------------------------------------------------------


def _hand_plan(room, items, *, pose=None, **extra):
    cam = {"room": room, "x": 1.0, "y": 0.5, "z": 1.5, "yaw": 0.0, "hfov": 60.0, "pitch": 0.0, **(pose or {})}
    rooms = sorted({room, *(r for it in items for r in it.get("rooms") or [])})
    plan = {"camera": cam, "view": {"cameraRoom": room, "items": items, "rooms": rooms}, "references": {"missing": []},
            "scale": []}
    plan.update(extra)
    return plan


def _unlabelled():
    record = copy.deepcopy(FLAT)
    for room in record["rooms"]:
        del room["label"]
    return record


def test_a_block_with_nothing_fixed_in_view_and_no_sizes_is_only_the_camera():
    block = wm.world_block(_unlabelled(), _hand_plan("hall", [], pose={"x": 4.0, "y": 0.0}))
    assert block.split("\n") == [
        "WORLD (one fixed layout for this place, the same in every shot; positions and sizes from its plan):",
        "- Camera: in the hall, about 1.5 m above the floor, looking north."]


def test_a_door_is_named_with_its_state_and_the_room_beyond_it_by_label_or_id():
    record = _unlabelled()
    del record["openings"][0]["hingeWords"]
    door = {"kind": "opening", "id": "door_front", "label": "front door", "state": "open", "rooms": ["flat", "hall"]}
    bed = {"kind": "object", "id": "bed", "label": "single bed", "room": "hall"}
    block = wm.world_block(record, _hand_plan("flat", [door, bed]))
    assert ("- In view, left to right: front door (open); through it: the hall; "
            "single bed (in the hall, seen through the opening).") in block.split("\n")
    shut = wm.world_block(record, _hand_plan("flat", [{**door, "state": "closed"}]))
    assert "- In view, left to right: front door (closed)." in shut.split("\n")


def test_a_sized_doorway_is_described_after_its_state():
    record = copy.deepcopy(FLAT)
    record["openings"][0]["sized"] = True
    door = {"kind": "opening", "id": "door_front", "label": "front door", "state": "open", "rooms": ["flat", "hall"]}
    block = wm.world_block(record, _hand_plan("flat", [door], pose={"yaw": 90.0}))
    assert ("front door (open, hinged on its north edge; 0.90 m wide, 2.05 m tall, hinged on its left edge as seen "
            "here, opening into the one-room flat, toward the camera); through it: the building corridor.") in block


def test_each_object_of_a_built_layout_is_described_in_its_own_words():
    world = wb._world()
    pose = {"x": 3.5, "y": 0.5, "z": 1.6, "yaw": 315.0, "hfov": 75.0, "pitch": 0.0}
    seen = wm.view(world, pose, {}, {}, ASPECT)
    plan = {"camera": {"room": "room_flat", **pose}, "view": seen, "references": {"missing": []}, "scale": []}
    lines = wm.world_block(world, plan).split("\n")
    assert ("- In view, left to right: single bed (1.00 m wide, 2.00 m deep, 0.50 m high, its headboard against the "
            "north wall); air conditioner (0.80 m wide, 0.20 m deep, 0.30 m high, mounted 2.00 m above the floor, its "
            "back against the north wall).") in lines
    where = lines.index("Where things are in THIS frame (from the plan and this camera):")
    assert lines[where + 1].startswith("- single bed: in the ")


def test_a_closed_door_to_a_place_with_no_record_is_named_and_nothing_beyond_it_drawn():
    record = wb.pp.world({"room_hall": wb._two_rooms()["room_hall"]}, objects=wb.WORDS)
    pose = {"x": 7.5, "y": 1.2, "z": 1.4, "yaw": 262.0, "hfov": 60.0, "pitch": 0.0}
    plan = {"camera": {"room": "room_hall", **pose}, "view": wm.view(record, pose, {}, {}, ASPECT),
            "references": {"missing": []}, "scale": [], "doors": {"door_front": "closed"}}
    assert "- The front door is closed; draw nothing beyond it." in wm.world_block(record, plan).split("\n")
    plan["doors"] = {"door_front": "open"}
    assert "draw nothing beyond it" not in wm.world_block(record, plan)


# --- where things are in this frame ----------------------------------------------------------------------------------


def _loft(**bench):
    """A loft 8 x 6 m with a long bench, its head (back) end west and its foot (front) end east, a little askew."""
    thing = {"objectId": "bench", "label": "long bench", "room": "loft", "box": [4.0, 3.0, 6.2, 4.1], "z": [0, 0.5],
             "corners": [[4.0, 3.0], [4.2, 4.0], [6.2, 4.1], [6.0, 3.1]], "rotation": 90.0, "front": "foot",
             "back": "head"}
    thing.update(bench)
    return {"schema": wm.SCHEMA, "rooms": [{"roomId": "loft", "label": "loft", "height": 3.2,
                                            "polygon": [[0, 0], [8, 0], [8, 6], [0, 6]]}],
            "openings": [], "objects": [thing], "zones": [], "cast": []}


def _frame(record, pose):
    pose = {"pitch": 0.0, **pose}
    return wm.frame_lines(record, {"camera": {"room": wm.room_of(record, (pose["x"], pose["y"])), **pose},
                                   "view": wm.view(record, pose, {}, {}, ASPECT)})


FROM_SOUTH = {"x": 5.0, "y": 0.5, "z": 1.5, "yaw": 0.0, "hfov": 75.0}


@pytest.mark.parametrize("bench, line", [
    ({}, "long bench: in the bottom of the frame; its head end at the bottom left, its foot end at the bottom right; its "
         "head end is nearer the camera"),
    ({"back": None}, "long bench: in the bottom of the frame; its back end at the bottom left, its foot end at the "
                     "bottom right; its back end is nearer the camera"),
    ({"front": None}, "long bench: in the bottom of the frame; its head end at the bottom left, its front end at the "
                      "bottom right; its head end is nearer the camera"),
    ({"z": [0, 3.0]}, "long bench: in the centre of the frame; its head end at the left, its foot end at the right; its "
                      "head end is nearer the camera"),  # its ends at half its height: level with the camera
])
def test_each_end_of_a_thing_that_faces_a_way_is_placed_in_the_frame(bench, line):
    assert _frame(_loft(**bench), FROM_SOUTH)[0] == line


def test_the_frame_is_16_by_9_unless_said_otherwise():
    """1.2 m up, 1.5 m short of the bench: its ends fall just below a 16:9 frame (inside a taller 16:10 one)."""
    pose = {"x": 5.0, "y": 1.5, "z": 1.2, "yaw": 0.0, "hfov": 75.0}
    line = _frame(_loft(), pose)[0]
    assert line == ("long bench: in the bottom of the frame; its head end at the bottom left (out of frame there), its "
                    "foot end at the bottom right (out of frame there); its head end is nearer the camera")


def test_an_end_is_placed_by_its_middle():
    """A bench along the north-south axis, its foot end 1.5 m straight ahead of the camera: that end is dead centre."""
    record = _loft(box=[4.0, 1.0, 4.6, 3.0], corners=[[4.0, 1.0], [4.6, 1.0], [4.6, 3.0], [4.0, 3.0]], rotation=0.0)
    line = _frame(record, {"x": 4.3, "y": 4.5, "z": 1.5, "yaw": 180.0, "hfov": 60.0})[0]
    assert "its foot end at the bottom (out of frame there);" in line


def test_from_across_the_bench_the_foot_end_is_nearer():
    lines = _frame(_loft(), {"x": 7.5, "y": 5.5, "z": 1.5, "yaw": 225.0, "hfov": 75.0})
    bench = next(line for line in lines if line.startswith("long bench:"))
    assert bench.endswith("its foot end is nearer the camera")


def test_an_end_behind_the_camera_names_neither_end():
    record = _l_builder()
    lines = _frame(record, {"x": 3.2, "y": 0.3, "z": 1.3, "yaw": 85.0, "hfov": 90.0})
    assert "long bench: in the bottom left of the frame" in lines


def _l_builder(yard_first=False):
    record = _l_hall(yard_first=yard_first)
    record["objects"] = [{"objectId": "bench", "label": "long bench", "room": "hall", "box": [3.0, 0.5, 5.1, 1.6],
                          "z": [0, 0.5], "corners": [[3.0, 0.5], [3.1, 1.5], [5.1, 1.6], [5.0, 0.6]],
                          "rotation": 90.0, "front": "foot", "back": "head"}]
    record["openings"][0]["span"] = [[0.5, 0.0], [1.5, 0.0]]
    return record


def test_the_doorways_and_the_corners_of_the_camera_s_own_room_in_view_are_placed():
    """From the hall's east end looking west: the archway, the bench and the two corners the wing does not hide."""
    for yard_first in (False, True):
        lines = _frame(_l_builder(yard_first), {"x": 5.5, "y": 1.0, "z": 1.6, "yaw": 270.0, "hfov": 90.0})
        assert lines == [
            "archway: in the left of the frame",
            "long bench: in the bottom of the frame; its head end at the bottom, its foot end at the bottom right (out of "
            "frame there); its foot end is nearer the camera",
            "a corner of the room (two walls meet, floor to ceiling) at the centre",
            "a corner of the room (two walls meet, floor to ceiling) at the right"]


def test_from_the_wing_the_corners_round_the_bend_are_not_named():
    lines = _frame(_l_builder(), {"x": 1.0, "y": 4.5, "z": 1.6, "yaw": 180.0, "hfov": 90.0})
    assert lines == ["archway: in the centre of the frame",
                     "a corner of the room (two walls meet, floor to ceiling) at the right",
                     "a corner of the room (two walls meet, floor to ceiling) at the left"]


# --- what staging says that this camera does not show ----------------------------------------------------------------


def test_someone_behind_a_closed_door_is_hidden_and_someone_not_placed_is_out_of_frame():
    pose = {"x": 2.0, "y": 3.9, "z": 1.5, "yaw": 180.0, "hfov": 60.0, "pitch": 0.0}
    doors = {"door_front": "closed"}
    seen = wm.view(FLAT, pose, PLACED, doors, ASPECT)
    in_frame = [{"entityId": "C_JUN", "depth": "mid"}, {"entity_id": "C_GHOST"}]
    assert wm._frame_findings(FLAT, pose, PLACED, in_frame, doors, seen) == [
        {"code": wm.BLOCKED, "entityId": "C_JUN", "depth": "mid"},
        {"code": wm.OUT_OF_FRAME, "entityId": "C_GHOST", "depth": None}]


def test_findings_read_the_in_frame_list_by_either_id_key():
    plan = _plan()
    pose = {k: plan["camera"][k] for k in ("x", "y", "z", "yaw", "hfov", "pitch")}
    keyed = [{"entityId": "C_MINA", "screen": "left"}, {"entityId": "C_JUN", "screen": "right"}]
    assert wm._frame_findings(FLAT, pose, plan["placed"], keyed, plan["doors"], plan["view"]) == []


# --- the plan --------------------------------------------------------------------------------------------------------


def test_an_unusable_record_says_what_is_wrong_with_it():
    plan = wm.shot_plan({**copy.deepcopy(FLAT), "rooms": []}, _shot())
    assert plan["ok"] is False and plan["reason"] == wm.NO_RECORD and "no rooms" in plan["problems"]


def test_someone_in_frame_whose_zone_the_record_does_not_map_is_named_whichever_id_key_staging_used():
    people = [AT_DOOR[0], {**AT_DOOR[1], "zone": "zone_roof"}]
    plan = _plan(people=people, inFrame=[{"entityId": "C_MINA"}, {"entityId": "C_JUN"}])
    assert plan == {"ok": False, "reason": wm.UNPLACED, "unplaced": ["C_JUN"]}


def test_the_camera_s_zone_is_found_by_its_label_words_and_an_unknown_one_leaves_the_camera_free():
    assert _plan()["camera"]["room"] == "flat"
    by_label = _plan(cameraZone="z_unknown", cameraZoneLabel="the corridor outside")
    assert by_label["camera"]["room"] == "hall"
    free = _plan(cameraZone="z_unknown")
    assert free["ok"] and free["camera"] == _plan()["camera"]
    assert not [f for f in free["findings"] if f["code"] == wm.CAMERA_ROOM]


def test_a_camera_staging_puts_on_the_far_side_of_a_closed_door_is_reported():
    plan = _plan(doors={"door_front": "closed"}, camera=THROUGH["camera"], cameraZone="zone_hallway",
                 inFrame=THROUGH["in_frame"])
    assert {"code": wm.CAMERA_ROOM, "want": "hall", "got": "flat"} in plan["findings"]


def test_a_better_way_to_stand_that_sends_the_camera_to_another_room_is_not_taken():
    swapped = {"shotId": "SH", "camera": {"size": "MS", "angle": "eye", "toward": "C_ABE"},
               "inFrame": [{**SIDES[0], "screen": "right"}, {**SIDES[1], "screen": "left"}], "people": BOTH,
               "doors": {"door_front": "open"}}
    plan = wm.shot_plan(copy.deepcopy(CORRIDOR), swapped)
    assert plan["camera"]["room"] == "room_hall"
    assert plan["findings"] == [{"code": wm.NO_PICTURE, "rooms": ["room_flat"]}]
    u = {it["id"]: it["box"]["uc"] for it in plan["view"]["items"] if it["kind"] == "person"}
    assert u["C_ABE"] < 0.4 < 0.6 < u["C_MINA"]


def _moved(record, dx):
    """The same place with every x coordinate moved by ``dx`` metres."""
    out = copy.deepcopy(record)
    for room in out["rooms"]:
        room["polygon"] = [[x + dx, y] for x, y in room["polygon"]]
    for o in [*(out.get("openings") or []), *(out.get("missing") or [])]:
        o["span"] = [[x + dx, y] for x, y in o["span"]]
        if o.get("hinge"):
            o["hinge"] = [o["hinge"][0] + dx, o["hinge"][1]]
    for o in out.get("objects") or []:
        x0, y0, x1, y1 = o["box"]
        o["box"] = [x0 + dx, y0, x1 + dx, y1]
    for z in out.get("zones") or []:
        z["at"] = [z["at"][0] + dx, z["at"][1]]
        if z.get("lying"):
            z["lying"] = [z["lying"][0] + dx, z["lying"][1]]
    for p in out.get("pictures") or []:
        p["pose"] = {**p["pose"], "x": p["pose"]["x"] + dx}
    return out


def _same_plan_moved(record, shot, dx):
    here = wm.shot_plan(copy.deepcopy(record), copy.deepcopy(shot))
    there = wm.shot_plan(_moved(record, dx), copy.deepcopy(shot))
    assert there["ok"] and here["ok"]
    assert {e: (round(p["x"] + dx, 6), round(p["y"], 6)) for e, p in here["placed"].items()} == _at(there["placed"])
    assert there["camera"]["room"] == here["camera"]["room"] and there["findings"] == here["findings"]
    assert abs(there["camera"]["x"] - (here["camera"]["x"] + dx)) < 1e-3
    return here, there


SWAPPED = {"shotId": "SH", "camera": {"size": "MS", "angle": "eye", "toward": "C_ABE"},
           "inFrame": [{**SIDES[0], "screen": "right"}, {**SIDES[1], "screen": "left"}], "people": BOTH,
           "doors": {"door_front": "open"}}


def test_a_place_moved_so_its_camera_stands_on_x_zero_is_planned_the_same():
    """Coordinates are the record's own: where its origin lies changes nothing, also for a camera solved at x = 0."""
    plan = wm.shot_plan(copy.deepcopy(CORRIDOR), SWAPPED)
    _here, there = _same_plan_moved(CORRIDOR, SWAPPED, -plan["camera"]["x"])
    assert there["camera"]["x"] == 0.0


def test_a_place_moved_so_its_usual_camera_stands_on_x_zero_still_tries_the_other_ways_to_stand():
    placed, _ = wm.place_people(CORRIDOR, BOTH)
    usual = wm.solve_camera(CORRIDOR, placed, SWAPPED["camera"], SWAPPED["inFrame"], {"door_front": "open"}, ASPECT)
    _same_plan_moved(CORRIDOR, SWAPPED, -usual["x"])


def test_a_place_moved_so_the_camera_through_the_gap_stands_on_x_zero_still_moves_the_person():
    through = _shot(camera=THROUGH["camera"], cameraZone="zone_hallway", inFrame=THROUGH["in_frame"],
                    doors={"door_front": "ajar"})
    plan = wm.shot_plan(copy.deepcopy(FLAT), through)
    assert plan["placed"]["C_MINA"]["y"] < 1.45  # moved into the gap
    _here, there = _same_plan_moved(FLAT, through, -plan["camera"]["x"])
    assert there["camera"]["x"] == 0.0


HALL = {"schema": wm.SCHEMA, "placeKey": "BG:BIG", "version": 1, "status": "approved",
        "rooms": [{"roomId": "hall", "label": "hall", "height": 4.0, "polygon": [[0, 0], [20, 0], [20, 10], [0, 10]]},
                  {"roomId": "office", "label": "office", "height": 3.0,
                   "polygon": [[0, 10.2], [20, 10.2], [20, 14], [0, 14]]}],
        "openings": [],
        "objects": [{"objectId": "statue", "label": "statue", "room": "hall", "box": [17.8, 4.86, 18.2, 5.26],
                     "z": [0, 2.0], "landmark": True},  # 8 m to the camera's right, 6 cm ahead of it
                    {"objectId": "plant", "room": "hall", "box": [9.8, 1.8, 10.2, 2.2], "z": [0, 1.5],
                     "landmark": True},  # behind the camera, no label
                    {"objectId": "crate", "label": "crate", "room": "hall", "box": [9.8, 0.5, 10.2, 0.9],
                     "z": [0, 0.5]},  # behind, but no landmark
                    {"objectId": "fountain", "label": "fountain", "room": "hall", "box": [9.5, 8.0, 10.5, 9.0],
                     "z": [0, 1.0], "landmark": True},  # in view
                    {"objectId": "desk", "label": "desk", "room": "office", "box": [9.5, 12, 10.5, 13],
                     "z": [0, 0.8], "landmark": True}],  # another room
        "zones": [{"zoneId": "z", "label": "middle", "room": "hall", "at": [10.0, 7.0]}],
        "cast": [{"entityId": "C_A", "name": "Abe", "height": 1.8}, {"entityId": "C_B", "name": "Bo", "height": 1.6},
                 {"entityId": "C_C", "name": "Cy", "height": 1.7}], "pictures": []}


def _fixed_camera(monkeypatch):
    pose = {"solved": True, "x": 10.0, "y": 5.0, "z": 1.5, "yaw": 0.0, "hfov": 50.0, "pitch": 0.0, "room": "hall",
            "distance": 2.0, "score": 0.0, "notes": []}
    monkeypatch.setattr(wm, "solve_camera", lambda *_a, **_k: dict(pose))


def test_big_fixed_things_behind_the_camera_are_named_so_the_model_adds_none(monkeypatch):
    _fixed_camera(monkeypatch)
    plan = wm.shot_plan(copy.deepcopy(HALL), {"shotId": "S", "camera": {"size": "WS", "toward": "C_A"},
                                              "inFrame": [{"entity_id": "C_A"}], "people": [{"entityId": "C_A", "zone": "z"}]})
    assert plan["behind"] == ["statue", "plant"]
    assert "fountain" in {it["id"] for it in plan["view"]["items"]}


def test_the_axis_is_the_first_two_people_in_frame_by_id_whichever_key_staging_used(monkeypatch):
    _fixed_camera(monkeypatch)
    people = [{"entityId": e, "zone": "z"} for e in ("C_C", "C_A", "C_B")]
    plan = wm.shot_plan(copy.deepcopy(HALL), {"shotId": "S", "camera": {"size": "WS", "toward": "C_A"},
                                              "inFrame": [{"entityId": "C_C"}, {"entity_id": "C_B"}, {"entityId": "C_A"}],
                                              "people": people})
    assert plan["axis"] == ["C_A", "C_B"]
    a, b = plan["placed"]["C_A"], plan["placed"]["C_B"]  # A west of B; the camera south of them: on their right
    assert a["x"] < b["x"] and plan["side"] == -1


def test_what_the_camera_looks_at_is_named_for_the_model():
    assert _plan()["lookingAt"] == "Mina"
    assert _plan(camera={"size": "MS", "angle": "eye"})["lookingAt"] is None
    door = _plan(camera={"size": "CU", "angle": "low", "toward": "door_front"}, inFrame=[])
    assert door["lookingAt"] == "the front door"


def test_a_shot_with_no_size_is_planned_as_a_medium_shot_with_its_layout_guide():
    assert _plan(camera={"angle": "eye", "toward": "C_MINA"})["guide"] is True
    assert _plan(camera={"size": "CU", "angle": "eye", "toward": "C_MINA"})["guide"] is False


# --- small words -----------------------------------------------------------------------------------------------------


def test_without_a_layout_guide_the_rule_names_only_world_and_scale():
    assert wm.world_rule(False) == ("The room pictures show how the place looks, never where the camera is; where each "
                                    "thing stands and how big it is come from WORLD and SCALE.")


def test_a_korean_window_label_ending_with_a_full_stop_is_still_a_window():
    assert wm._only_window("미닫이 창.") and wm._only_window("작은 창문 .")


# --- reading a shot from the verified walk -------------------------------------------------------------------------


def _direction():
    from tests.test_cd105_handoff_off_baseline import _direction as direction

    return direction()


def _walk_changed(monkeypatch, change):
    from app.core import rc3_scene_graph as sg

    real = sg.walk

    def walk(graph):
        states, rest = real(graph)
        states = copy.deepcopy(states)
        for state in states:
            change(state)
        return states, rest

    monkeypatch.setattr(sg, "walk", walk)


def test_a_graph_that_was_never_stamped_gives_no_shot(registered):  # noqa: F811
    doc = _direction()
    for entry in doc["sceneGraphs"].values():
        entry["graph"].pop("stamp", None)
    assert wm.shot_inputs(doc, "S03_SH03") is None


def test_a_zone_is_named_by_its_description_else_its_label(monkeypatch, registered):  # noqa: F811
    from app.core import rc3_scene_graph as sg

    real = sg._zones

    def zones(scene):
        out = copy.deepcopy(real(scene))
        out["zone_entry"] = {"label": "doorstep"}
        out["zone_hallway"] = {"description": "outside corridor", "label": "landing"}
        return out

    monkeypatch.setattr(sg, "_zones", zones)
    shot = wm.shot_inputs(_direction(), "S03_SH03")
    assert {p["entityId"]: p["zoneLabel"] for p in shot["people"]} == {"C_JUN": "outside corridor", "C_MINA": "doorstep"}
    assert shot["doorZones"]["door_front"]["labels"] == ["doorstep", "outside corridor"]


def test_only_people_present_in_a_zone_are_in_the_shot(monkeypatch, registered):  # noqa: F811
    def change(state):
        chars = state["characters"]
        chars["C_JUN"]["present"] = False
        chars.get("C_MINA", {}).pop("present", None)
        chars["C_GHOST"] = {"name": "Ghost", "present": True, "zone": None, "posture": "standing"}

    _walk_changed(monkeypatch, change)
    shot = wm.shot_inputs(_direction(), "S03_SH03")
    assert [p["entityId"] for p in shot["people"]] == ["C_MINA"]


def test_the_doors_are_the_walk_s_door_positions_else_its_older_door_states(monkeypatch, registered):  # noqa: F811
    def both(state):
        state["openingsV2"] = {"door_front": {"position": "ajar", "blockedBy": None}}
        state["openings"] = {"door_front": "closed"}

    _walk_changed(monkeypatch, both)
    assert wm.shot_inputs(_direction(), "S03_SH03")["doors"] == {"door_front": "ajar"}


def test_without_door_positions_the_older_door_states_are_read(monkeypatch, registered):  # noqa: F811
    def older(state):
        state.pop("openingsV2", None)
        state["openings"] = {"door_front": "closed"}

    _walk_changed(monkeypatch, older)
    assert wm.shot_inputs(_direction(), "S03_SH03")["doors"] == {"door_front": "closed"}


def test_the_camera_s_zone_comes_from_the_hand_off(registered):  # noqa: F811
    shot = wm.shot_inputs(_direction(), "S03_SH03", {"camera": {"zone": "zone_hallway"}})
    assert shot["cameraZone"] == "zone_hallway" and shot["cameraZoneLabel"] == "Building corridor outside Mina's front door"
    assert wm.shot_inputs(_direction(), "S03_SH03")["cameraZone"] is None


def test_a_low_shot_toward_a_door_keeps_the_door_in_its_own_view():
    """Triage F-1: from a grazing angle the doorway's own wall counted as a wall between, and the view lost the door."""
    plan = wm.shot_plan(copy.deepcopy(FLAT), {"shotId": "SH", "camera": {"size": "CU", "angle": "low", "toward": "door_x9"},
                                              "inFrame": [], "people": AT_DOOR, "doors": {"door_x9": "ajar"},
                                              "doorZones": NEW_DOOR})
    assert plan.get("ok") and "door_front" in {it["id"] for it in plan["view"]["items"]}
