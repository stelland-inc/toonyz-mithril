"""E2E 2026-11-18 (the owner: "pintu ga konsisten, sebenernya pintu ketutup atau pintu ada kaca?"): one door in every
picture.

사방신 ep.1: the approved Bible room (layout v3) describes the front door as "light brown wooden door, glass panel,
silver handle, wooden frame", but that description never reached a picture. STAGING said only "Door is closed at the
start", so each keyframe drew its own door: plain wood (2-4), raised panels (2-6), flat (3-4), frosted glass (3-1).
Now the room geometry carries the door's Bible description and STAGING prints it on the door's line. A stamp made
before keeps printing as before. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s

LOOK = "light brown wooden door, glass panel, silver handle, wooden frame"


def _bible(description: str | None) -> dict:
    room = copy.deepcopy(s.bible_room())
    door = next(o for o in room["version"]["objects"] if o["objectId"] == "obj_door")
    if description is None:
        door.pop("description", None)
    else:
        door["description"] = description
    return room


def _stamped(description: str | None) -> dict:
    """REF S02 evaluated against a Bible room whose door has ``description``."""
    g = s.ref_s02()
    inp = s.scene_input(g, "S02_MEETING", release="all")
    inp["room"] = v2.derive_room(_bible(description))
    return v2.scene_record(g, v2.evaluate_scene(inp, None))["graph"]


def _door_line(text: str) -> str:
    return next(x for x in text.splitlines() if " at the start" in x and x.split(" ", 1)[0].lower().startswith("door"))


# --- the room geometry -------------------------------------------------------------------------------------------------


def test_the_room_geometry_carries_the_door_s_bible_description():
    geo = v2.derive_room(_bible(LOOK + "."))
    assert geo["openings"]["obj_door"] == {"between": ["z_door", "ext_z_door"], "name": "door", "look": LOOK}
    for empty in (None, "", "   "):
        assert "look" not in v2.derive_room(_bible(empty))["openings"]["obj_door"]


# --- STAGING -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("first_frame", [True, False])  # the keyframe and the clip draw the same door
def test_the_door_s_line_says_how_it_looks(first_frame):
    text = v2.compile_staging_v2(_stamped(LOOK), "SH006", {}, first_frame=first_frame)
    assert _door_line(text) == f"Door ({LOOK}) is closed at the start."


def test_only_the_door_s_line_changes():
    for shot_id in ("SH004", "SH006", "SH009"):
        with_look = v2.compile_staging_v2(_stamped(LOOK), shot_id, {}, first_frame=True).splitlines()
        without = v2.compile_staging_v2(_stamped(None), shot_id, {}, first_frame=True).splitlines()
        changed = [(a, b) for a, b in zip(with_look, without, strict=True) if a != b]
        assert len(changed) == 1 and changed[0][0] == changed[0][1].replace("Door is", f"Door ({LOOK}) is")


def test_a_stamp_without_the_look_prints_as_before():
    text = v2.compile_staging_v2(_stamped(None), "SH006", {}, first_frame=True)
    assert _door_line(text) == "Door is closed at the start."


def test_the_look_rides_on_whatever_state_the_door_is_in():
    states = set()
    for shot_id in ("SH004", "SH006", "SH007", "SH008", "SH009"):
        text = v2.compile_staging_v2(_stamped(LOOK), shot_id, {}, first_frame=True)
        line = _door_line(text)
        assert line.startswith(f"Door ({LOOK}) is ") and line.endswith(" at the start.")
        states.add(line.removeprefix(f"Door ({LOOK}) is ").removesuffix(" at the start."))
    assert len(states) > 1  # closed, then open after the host opens it


def test_the_look_is_never_the_name_again_and_never_without_a_geometry():
    geo = {"openings": {"obj_door": {"name": "door", "look": "Door."}}}
    assert v2._door_look("obj_door", "door", geo) is None
    assert v2._door_look("obj_door", "door", {"openings": {"obj_door": {"look": "  "}}}) is None
    assert v2._door_look("obj_door", "door", None) is None
    assert v2._door_look("obj_other", "door", {"openings": {"obj_door": {"look": LOOK}}}) is None
    assert v2._door_look("obj_door", "door", {"openings": {"obj_door": {"look": LOOK + "."}}}) == LOOK
