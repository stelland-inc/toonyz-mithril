"""W-2 of ROOM_BIBLE_ARCHITECTURE_RECOMMENDATION (owner 2026-11-19: "kita ke w2 dulu"): doorway shots get a placed SET.

Direction #7 of 사방신 ep.1: the camera solver (E3) left shots 07-11 unknown, so W-1's placed SET fell back to the plain
list there: 07 and 11 look at Baek Eunho, who stands beyond the door (``target_outside_room``); 08 and 09 look "toward
C_NARIN_PRESENT and C_BAEK_EUNHO_PRESENT" (``target_unrecognised``); 10 is a point of view (``angle_pov``). The solver
stays strict and its record unchanged; for those three codes the placed SET resolves the wall itself from the shot spec
and the place record: someone beyond the door counts at the door's zone, every named character counts, all must agree,
and a camera whose foreground is all beyond the door stands outside and sees only the door.

Offline and $0: no provider is called.
"""

import pytest

from app.core import rc3_places
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests.test_rc3_frame_handler import env  # noqa: F401  (fixture)
from tests.test_rc3_places import RECORD as FIXTURE_RECORD
from tests.test_rc3_places import no_people_calls  # noqa: F401  (fixture)
from tests.test_rc3_room_rules_w1 import NARIN, _keyframe_env

ZONES = {"z_door": "front-door area (room boundary)", "z_bed": "bed area", "z_open_floor": "open floor"}
NARIN_IN = {"entityId": "C_NARIN_PRESENT", "name": "Narin", "zone": "z_door"}
EUNHO_OUT = {"entityId": "C_BAEK_EUNHO_PRESENT", "name": "Baek Eunho", "zone": "ext_z_door"}


def spec(toward, *cast, size="MS"):
    return {"framing": {"toward": toward, "size": size}, "visibleCast": list(cast), "zones": ZONES}


def unknown(code):
    return {"status": "unknown", "shotState": {"unknown": {"code": code, "detail": "d"}, "walls": {}}}


# --- the doorway wall ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("shot,expected", [
    # shot_07: looking up at Eunho beyond the door, Narin in the foreground inside
    (spec("Baek Eunho", {**EUNHO_OUT, "depth": "mid"}, {**NARIN_IN, "depth": "fore"}), {"wall": "far", "outside": False}),
    # shot_08: "toward A and B", both in the middle ground
    (spec("C_NARIN_PRESENT and C_BAEK_EUNHO_PRESENT", {**EUNHO_OUT, "depth": "mid"}, {**NARIN_IN, "depth": "mid"}),
     {"wall": "far", "outside": False}),
    # shot_10: a point of view on the door, one of each side in the foreground
    (spec("obj_door", {**NARIN_IN, "depth": "fore"}, {**EUNHO_OUT, "depth": "fore"}), {"wall": "far", "outside": False}),
    # shot_11: Eunho's eye through the gap, nobody in the foreground
    (spec("Baek Eunho", {**EUNHO_OUT, "depth": "mid"}), {"wall": "far", "outside": False}),
    # over Eunho's shoulder from the hallway: the camera is outside
    (spec("Narin", {**EUNHO_OUT, "depth": "fore"}, {**NARIN_IN, "depth": "mid"}), {"wall": "far", "outside": True}),
    # a target that is the space beyond the door
    (spec("ext_z_door"), {"wall": "far", "outside": False}),
])
def test_a_doorway_shot_faces_the_door_s_wall(shot, expected):
    assert rc3_places.doorway_wall(shot, NARIN) == expected


def test_an_object_target_counts_at_its_wall():
    assert rc3_places.doorway_wall(spec("obj_door"), NARIN) == {"wall": "far", "outside": False}  # nobody in frame
    # a point of view on the bed while the cast stands at the door: two walls, no answer
    assert rc3_places.doorway_wall(spec("obj_bed", {**NARIN_IN, "depth": "fore"}), NARIN) is None


def test_characters_on_two_walls_or_nothing_to_go_on_give_no_wall():
    bed = {"entityId": "C_NARIN_PRESENT", "name": "Narin", "zone": "z_bed", "depth": "mid"}
    assert rc3_places.doorway_wall(spec("Baek Eunho", bed, {**EUNHO_OUT, "depth": "mid"}), NARIN) is None  # left vs far
    assert rc3_places.doorway_wall(spec("Narin", bed, {**NARIN_IN, "depth": "mid"}), NARIN) is None
    assert rc3_places.doorway_wall(spec("a ceiling fan"), NARIN) is None  # no element shares a word
    assert rc3_places.doorway_wall(spec(None), NARIN) is None  # no target and nobody in frame
    assert rc3_places.doorway_wall(spec("Baek Eunho", {**EUNHO_OUT, "zone": "ext_"}), NARIN) is None
    assert rc3_places.doorway_wall(None, NARIN) is None
    assert rc3_places.doorway_wall(spec("Narin", NARIN_IN), None) is None


def test_the_bare_ext_prefix_and_room_zones_are_placed_as_they_are():
    assert rc3_places._inside_zone("ext_z_door") == "z_door"
    assert rc3_places._inside_zone("z_bed") == "z_bed"
    assert rc3_places._inside_zone("ext_") is None
    assert rc3_places._inside_zone(None) is None and rc3_places._inside_zone("") is None


# --- the SET blocks -----------------------------------------------------------------------------------------------------


def test_outside_the_room_only_the_door_is_described():
    block = rc3_places.outside_set_block(NARIN, "far")
    assert block.splitlines() == [
        "SET (the camera is outside this place, facing its door; keep how it looks):",
        "- In front of the camera: door (light brown wooden door, glass panel).",
        "- Of the room itself, only what the open doorway shows may appear; draw no other part of it.",
    ]
    assert rc3_places.outside_set_block(NARIN, "left") is None  # no door on that wall
    assert rc3_places.outside_set_block(None, "far") is None


def test_the_solver_s_wall_comes_first():
    block, how = rc3_places.room_set(NARIN, {"status": "solved", "shotState": {"walls": {"faced": "W"}}}, None)
    assert how == {"faced": "W", "source": "solver", "outside": False}
    assert block == rc3_places.placed_set_block(NARIN, "W")


@pytest.mark.parametrize("code", rc3_places.FALLBACK_CODES)
def test_a_doorway_unknown_is_placed_by_the_doorway_rule(code):
    shot = spec("Baek Eunho", {**EUNHO_OUT, "depth": "mid"}, {**NARIN_IN, "depth": "fore"})
    block, how = rc3_places.room_set(NARIN, unknown(code), shot)
    assert how == {"faced": "N", "source": f"doorway:{code}", "outside": False}
    assert block == rc3_places.placed_set_block(NARIN, "N")


def test_a_camera_outside_gets_the_door_alone():
    shot = spec("Narin", {**EUNHO_OUT, "depth": "fore"}, {**NARIN_IN, "depth": "mid"})
    block, how = rc3_places.room_set(NARIN, unknown("target_unrecognised"), shot)
    assert how == {"faced": "N", "source": "doorway:target_unrecognised", "outside": True}
    assert block == rc3_places.outside_set_block(NARIN, "far")


@pytest.mark.parametrize("shadow", [
    unknown("walls_disagree"), unknown("room_unavailable"), {"status": "no_room"}, {"status": "error"}, None,
    {"status": "unknown", "shotState": None},
])
def test_any_other_case_keeps_the_plain_block(shadow):
    shot = spec("Baek Eunho", {**EUNHO_OUT, "depth": "mid"}, {**NARIN_IN, "depth": "fore"})
    assert rc3_places.room_set(NARIN, shadow, shot) == (None, None)


def test_no_record_or_no_wall_keeps_the_plain_block():
    assert rc3_places.room_set(None, {"status": "solved", "shotState": {"walls": {"faced": "N"}}}, None) == (None, None)
    assert rc3_places.room_set(NARIN, unknown("angle_pov"), spec("a ceiling fan")) == (None, None)
    outside_no_door = {"elements": [{"element": "window", "wall": "far"}]}
    shot = spec("Narin", {**EUNHO_OUT, "depth": "fore"}, {**NARIN_IN, "depth": "mid"})
    assert rc3_places.room_set(outside_no_door, unknown("angle_pov"), shot) == (None, None)


# --- the keyframe -------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_doorway_keyframe_gets_the_placed_set_and_says_how(env, monkeypatch, no_people_calls):  # noqa: F811
    _keyframe_env(env, monkeypatch, unknown("target_outside_room"))
    unlinked = {**FIXTURE_RECORD, "zones": {}}  # the fixture links its hallway zone to the behind wall; not here

    async def record(project_id, background_id):
        return unlinked

    env.runs.get_place_record = record
    monkeypatch.setattr(frame_handler.settings, "rc3_shot_spec_enabled", True)
    shot = {**spec("Mira", {"entityId": "P1", "name": "Mira", "zone": "ext_z_door", "depth": "mid"}),
            "zones": {"z_door": "front-door area"}}
    monkeypatch.setattr(frame_handler.rc3_shot_spec, "build", lambda direction_doc, shot_id, face_hidden=None: shot)
    monkeypatch.setattr(frame_handler.rc3_shot_spec, "validate",
                        lambda spec, asset_ids, sources: {"assetIds": list(asset_ids), "missing": [], "added": [],
                                                          "dropped": []})
    await frame_handler.process_rc3_frame("frame-1")
    prompt = env.provider.requests[-1][0].prompt
    # the fixture place: door on the far wall (N), desk on the left (W), window on the right (E)
    assert "- On the wall the camera faces: door (grey wood door, glass upper panel)." in prompt
    assert "- On the side wall to the left: desk (white desk with a lamp)." in prompt
    assert env.runs.frame["roomSet"] == {"faced": "N", "source": "doorway:target_outside_room", "outside": False}


@pytest.mark.asyncio
async def test_a_plain_keyframe_records_no_room_set(env, monkeypatch, no_people_calls):  # noqa: F811
    _keyframe_env(env, monkeypatch, unknown("walls_disagree"))
    await frame_handler.process_rc3_frame("frame-1")
    assert "roomSet" not in env.runs.frame
    assert "SET (this place's fixed elements; keep how each looks, wherever the camera is)" in \
        env.provider.requests[-1][0].prompt


# --- CD-105 F-5b (rc3_handoff_carry_enabled): the outside SET of a roomless shot never overrides these rules --------------


@pytest.mark.parametrize("camera", [True, False])
def test_cd105_the_solver_and_the_doorway_rule_win_over_a_roomless_outside_set(camera):
    beyond = {"camera": camera, "door": "the front door"}
    shot = spec("Narin", {**EUNHO_OUT, "depth": "fore"}, {**NARIN_IN, "depth": "mid"})
    for shadow in ({"status": "solved", "shotState": {"walls": {"faced": "W"}}}, unknown("target_unrecognised")):
        assert rc3_places.room_set(NARIN, shadow, shot, beyond=beyond) == rc3_places.room_set(NARIN, shadow, shot)


@pytest.mark.parametrize("shadow", [{"status": "no_room"}, None, unknown("walls_disagree")])
def test_cd105_where_the_plain_block_stayed_a_roomless_shot_beyond_the_place_gets_the_door(shadow):
    shot = spec("Baek Eunho", {**EUNHO_OUT, "depth": "mid"})
    block, how = rc3_places.room_set(NARIN, shadow, shot, beyond={"camera": True, "door": "the front door"})
    assert how == {"faced": None, "source": "roomless:camera", "outside": True}
    assert block.startswith("SET (the camera is outside this place, facing its door; keep how it looks):")
    assert rc3_places.room_set(NARIN, shadow, shot, beyond=None) == (None, None)
