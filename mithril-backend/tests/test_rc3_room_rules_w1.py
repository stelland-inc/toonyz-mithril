"""W-1 of ROOM_BIBLE_ARCHITECTURE_RECOMMENDATION (owner 2026-11-19: "Ya, mulai W-1"): the room's existing data reaches
the prompts.

사방신 ep.1, direction #7 (GLOBAL_ROOM_CONTINUITY_TRACE): the storyboard writer (05) saw only the background's one-line
description and wrote "her smartphone … on a small desk next to the bed" for a camera facing the bed wall; the
keyframe's SET block listed every fixed element of the room with no position, for every camera, so the desk the room
has behind that camera was drawn and the door went on the wrong side; FRAMING printed "eye level on obj_door".

- 05 and 06 get ``room_sets`` (each place's fixed elements, from the place record) and a block that forbids placing or
  adding furniture (``RC3_ROOM_RULES``), behind ``rc3_room_rules_enabled``;
- a keyframe whose camera the solver placed gets its SET block grouped by wall, with what is behind the camera named as
  not in the picture, behind the same gate;
- FRAMING names what the camera looks at in words, never an id.

Offline and $0: no provider is called.
"""

import json

import pytest

from app.core import rc3_places, rc3_shot_spec, rc3_storyboard, rc3_video
from app.prompts import rc3_templates as t
from app.prompts.rc3_neighbour_rules import RC3_NEIGHBOUR_RULES
from app.prompts.rc3_room_rules import RC3_ROOM_RULES, room_sets
from app.prompts.registry import ALL_PROMPT_TEMPLATES
from app.services import rc3_places as places_service
from app.workers.handlers import rc3_frame_generation as frame_handler
from app.workers.handlers import rc3_storyboard_generation as storyboard_handler
from app.workers.handlers import rc3_video_request_generation as request_handler
from tests.test_rc3_direction_reading import same_template
from tests.test_rc3_frame_handler import env  # noqa: F401  (fixture)
from tests.test_rc3_places import RECORD as FIXTURE_RECORD
from tests.test_rc3_places import no_people_calls  # noqa: F401  (fixture)
from tests.test_rc3_storyboard_handler import _process as process_storyboard
from tests.test_rc3_storyboard_handler import env as storyboard_env  # noqa: F401  (fixture)
from tests.test_rc3_storyboard_handler import frames_reply
from tests.test_rc3_video_request_handler import _process as process_request
from tests.test_rc3_video_request_handler import env as request_env  # noqa: F401  (fixture)
from tests.test_rc3_video_request_handler import generation_reply
from tests.test_rc3_visual_qa import doc

# 나린's room as the place record read it (rc3Places, 2026-11-14): two air conditioners, the door on the far wall.
NARIN = {"elements": [
    {"element": "air conditioner", "identity": "white unit", "wall": "left"},
    {"element": "window", "identity": "white frame, two panels", "wall": "far"},
    {"element": "door", "identity": "light brown wooden door, glass panel", "wall": "far"},
    {"element": "air conditioner", "identity": "white unit", "wall": "right"},
    {"element": "bed", "identity": "single wooden bed", "wall": "left"},
    {"element": "nightstand", "identity": "small light wood table", "wall": "far"},
    {"element": "desk", "identity": "light wood desk with a black chair", "wall": "right"},
]}
SOURCES = {
    "BG:L_NARIN": {"sheetType": "background", "docId": "bg-narin", "name": "나린의 자취방"},
    "BG:L_FIELD": {"sheetType": "background", "docId": "bg-field", "name": "Field"},
    "CHAR:C_NARIN": {"sheetType": "character", "docId": "c1"},
}


# --- room_sets ----------------------------------------------------------------------------------------------------------


def test_each_place_gets_the_names_of_its_fixed_elements_once_in_the_record_s_order():
    out = room_sets(SOURCES, {"bg-narin": NARIN, "bg-field": {"elements": []}, "c1": NARIN})
    assert out == {"L_NARIN": {"name": "나린의 자취방", "fixed_elements": [
        "air conditioner", "window", "door", "bed", "nightstand", "desk"]}}
    assert room_sets(SOURCES, {}) == {} and room_sets(None, {"bg-narin": NARIN}) == {}
    assert room_sets({"BG:L_X": {"docId": "x"}}, {"x": {"elements": [{"element": "  "}, {}]}}) == {}


@pytest.mark.asyncio
async def test_the_records_are_read_once_per_background_and_a_failed_read_is_left_out():
    reads = []

    class Runs:
        async def get_place_record(self, project_id, background_id):
            reads.append(background_id)
            if background_id == "bg-field":
                raise RuntimeError("firestore down")
            return NARIN

    sources = {**SOURCES, "BG:L_NARIN_AGAIN": {"docId": "bg-narin", "name": "again"}}
    out = await places_service.room_sets_for(Runs(), "p", {"assetSources": sources})
    assert sorted(reads) == ["bg-field", "bg-narin"]  # never a character sheet, each background once
    assert set(out) == {"L_NARIN", "L_NARIN_AGAIN"}
    assert await places_service.room_sets_for(Runs(), "p", None) == {}


# --- templates and payloads ---------------------------------------------------------------------------------------------


def test_the_room_block_follows_the_language_block_and_has_its_own_templates():
    assert t.storyboard_template(False) is t.ACTIVE_RC3_STORYBOARD_PROMPT
    room = t.storyboard_template(True).render()
    assert room == t.ACTIVE_RC3_STORYBOARD_PROMPT.render() + "\n\n" + RC3_ROOM_RULES
    assert t.video_request_template(False, False) is t.ACTIVE_RC3_VIDEO_REQUEST_PROMPT
    assert t.video_request_template(True, False) is t.ACTIVE_RC3_VIDEO_REQUEST_NEIGHBOURS_PROMPT
    assert t.video_request_template(False, True).render() == (
        t.ACTIVE_RC3_VIDEO_REQUEST_PROMPT.render() + "\n\n" + RC3_ROOM_RULES)
    both = t.video_request_template(True, True).render()
    assert both == t.ACTIVE_RC3_VIDEO_REQUEST_NEIGHBOURS_PROMPT.render() + "\n\n" + RC3_ROOM_RULES
    assert both.index(RC3_NEIGHBOUR_RULES) < both.index(RC3_ROOM_RULES)
    ids = {x.id: x for x in ALL_PROMPT_TEMPLATES}
    for template in (t.ACTIVE_RC3_STORYBOARD_ROOM_PROMPT, t.ACTIVE_RC3_VIDEO_REQUEST_ROOM_PROMPT,
                     t.ACTIVE_RC3_VIDEO_REQUEST_NEIGHBOURS_ROOM_PROMPT):
        assert same_template(ids[template.id], template) and template.version == "v2"  # L5-14: not `is`
    hashes = {x.content_hash for x in (t.ACTIVE_RC3_STORYBOARD_PROMPT, t.ACTIVE_RC3_STORYBOARD_ROOM_PROMPT,
                                       t.ACTIVE_RC3_VIDEO_REQUEST_PROMPT, t.ACTIVE_RC3_VIDEO_REQUEST_ROOM_PROMPT,
                                       t.ACTIVE_RC3_VIDEO_REQUEST_NEIGHBOURS_ROOM_PROMPT)}
    assert len(hashes) == 5


def test_the_room_rule_forbids_placing_or_adding_furniture():
    assert "room_sets" in RC3_ROOM_RULES
    assert "어디에 있는지 쓰지 않는다" in RC3_ROOM_RULES and "새로 넣지 않는다" in RC3_ROOM_RULES


def test_the_payloads_carry_room_sets_only_when_given(monkeypatch):
    monkeypatch.setattr(rc3_video, "_job_context", lambda script, direction, shot_ids, brief: {})
    run = {"script": {"scenes": []}, "brief": {}}
    direction = {"direction": {"shots": []}, "assets": []}
    sets = {"L_NARIN": {"name": "n", "fixed_elements": ["bed"]}}
    assert "room_sets" not in rc3_storyboard.storyboard_payload(run, direction, {})
    assert rc3_storyboard.storyboard_payload(run, direction, {}, sets)["room_sets"] == sets
    plan = {"jobs": []}
    assert "room_sets" not in rc3_video.video_payload(run, direction, {}, {}, plan)
    assert rc3_video.video_payload(run, direction, {}, {}, plan, False, sets)["room_sets"] == sets


# --- the 05 and 06 calls ------------------------------------------------------------------------------------------------


def _with_record(runs, record):
    async def get_place_record(project_id, background_id):
        return record

    runs.get_place_record = get_place_record


@pytest.mark.asyncio
@pytest.mark.parametrize("on,record,expected", [(True, NARIN, True), (False, NARIN, False), (True, None, False)])
async def test_the_storyboard_writer_gets_the_room_with_the_gate_and_a_record(storyboard_env, monkeypatch,  # noqa: F811
                                                                               on, record, expected):
    monkeypatch.setattr(storyboard_handler.settings, "rc3_room_rules_enabled", on)
    _with_record(storyboard_env.runs, record)
    await process_storyboard(storyboard_env, [frames_reply()])
    call = storyboard_env.provider.calls[0]
    payload = json.loads(call["prompt"])
    assert (RC3_ROOM_RULES in call["system_instruction"]) is expected
    assert ("room_sets" in payload) is expected
    if expected:
        assert payload["room_sets"]["L1"]["fixed_elements"][-1] == "desk"


@pytest.mark.asyncio
@pytest.mark.parametrize("neighbours", [False, True])
async def test_the_video_request_writer_gets_the_room_with_the_gate(request_env, monkeypatch, neighbours):  # noqa: F811
    monkeypatch.setattr(request_handler.settings, "rc3_room_rules_enabled", True)
    monkeypatch.setattr(request_handler.settings, "rc3_neighbour_context_enabled", neighbours)
    request_env.runs.direction["assetSources"] = {"BG:L1": {"sheetType": "background", "docId": "b1", "name": "Alley"}}
    _with_record(request_env.runs, NARIN)
    await process_request(request_env, [generation_reply()])
    call = request_env.provider.calls[0]
    assert call["system_instruction"].endswith(RC3_ROOM_RULES)
    assert (RC3_NEIGHBOUR_RULES in call["system_instruction"]) is neighbours
    assert json.loads(call["prompt"])["room_sets"] == {"L1": {"name": "Alley", "fixed_elements": [
        "air conditioner", "window", "door", "bed", "nightstand", "desk"]}}


@pytest.mark.asyncio
async def test_without_the_gate_the_video_request_is_as_before(request_env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(request_handler.settings, "rc3_room_rules_enabled", False)
    request_env.runs.direction["assetSources"] = {"BG:L1": {"sheetType": "background", "docId": "b1"}}
    _with_record(request_env.runs, NARIN)
    await process_request(request_env, [generation_reply()])
    call = request_env.provider.calls[0]
    assert RC3_ROOM_RULES not in call["system_instruction"] and "room_sets" not in json.loads(call["prompt"])


# --- the SET block placed for the camera --------------------------------------------------------------------------------


def test_the_walls_around_a_camera():
    assert rc3_places.camera_walls("W") == {"faced": "W", "right": "N", "behind": "E", "left": "S"}
    assert rc3_places.camera_walls("N") == {"faced": "N", "right": "E", "behind": "S", "left": "W"}
    assert rc3_places.camera_walls("E") == {"faced": "E", "right": "S", "behind": "W", "left": "N"}
    assert rc3_places.camera_walls("S") == {"faced": "S", "right": "W", "behind": "N", "left": "E"}
    assert rc3_places.camera_walls("far") is None and rc3_places.camera_walls(None) is None


def test_only_a_solved_camera_gives_a_wall():
    solved = {"status": "solved", "shotState": {"walls": {"faced": "W"}}}
    assert rc3_places.solved_faced_wall(solved) == "W"
    for shadow in (None, {}, {**solved, "status": "unknown"}, {"status": "solved", "shotState": {"walls": {}}},
                   {"status": "solved", "shotState": {"walls": {"faced": "far"}}}, {"status": "error"}):
        assert rc3_places.solved_faced_wall(shadow) is None


def test_the_bed_wall_shot_names_the_desk_behind_the_camera():
    """shot_05 of direction #7: facing W (the bed wall), N (window, door, nightstand) is on the right."""
    block = rc3_places.placed_set_block(NARIN, "W")
    assert block.splitlines() == [
        "SET (this place's fixed elements, placed for this camera; keep how each looks):",
        "- On the wall the camera faces: air conditioner (white unit); bed (single wooden bed).",
        "- On the side wall to the right: window (white frame, two panels); door (light brown wooden door, glass "
        "panel); nightstand (small light wood table).",
        "- Behind the camera, so not in this picture: air conditioner; desk.",
        "Draw each fixed element only on the wall this set gives it, and nothing that is behind the camera.",
    ]


def test_the_door_wall_shot_puts_the_desk_on_the_right_and_the_bed_on_the_left():
    block = rc3_places.placed_set_block(NARIN, "N")
    assert "- On the wall the camera faces: window (white frame, two panels); door (light brown wooden door, glass " \
           "panel); nightstand (small light wood table)." in block
    assert "- On the side wall to the right: air conditioner (white unit); desk (light wood desk with a black chair)." \
           in block
    assert "- On the side wall to the left: air conditioner (white unit); bed (single wooden bed)." in block
    assert "Behind the camera" not in block  # nothing is recorded on the south wall


def test_an_element_with_no_wall_is_elsewhere_and_bad_inputs_keep_the_plain_block():
    record = {"elements": [{"element": "rug", "identity": "round"}, {"element": "lamp", "wall": "behind"},
                           {"element": "", "wall": "far"}]}
    block = rc3_places.placed_set_block(record, "N")
    assert "- Elsewhere in the room: rug (round)." in block
    assert "- Behind the camera, so not in this picture: lamp." in block
    assert rc3_places.placed_set_block(NARIN, None) is None
    assert rc3_places.placed_set_block(NARIN, "far") is None
    assert rc3_places.placed_set_block({}, "N") is None and rc3_places.placed_set_block(None, "N") is None


def _keyframe_env(env, monkeypatch, shadow, on=True):  # noqa: F811
    env.runs.direction.update(doc())
    for name, value in (("rc3_place_sets_enabled", True), ("rc3_keyframe_fixes_enabled", True),
                        ("rc3_scene_graph_enabled", True), ("rc3_camera_solver_enabled", True),
                        ("rc3_room_rules_enabled", on)):
        monkeypatch.setattr(frame_handler.settings, name, value)

    async def record(project_id, background_id):
        return FIXTURE_RECORD

    async def background(project_id, background_id):
        return {"id": background_id, "angles": [{"angle": "medium", "imageRef": "https://cdn/a.png"}]}

    async def shadow_for_frame(runs, project_id, run_id, direction_doc, shot_id):
        return shadow

    env.runs.get_place_record, env.runs.get_background = record, background
    monkeypatch.setattr(frame_handler.rc3_camera_shadow, "shadow_for_frame", shadow_for_frame)


@pytest.mark.asyncio
async def test_a_keyframe_whose_camera_is_solved_gets_the_placed_set(env, monkeypatch, no_people_calls):  # noqa: F811
    _keyframe_env(env, monkeypatch, {"status": "solved", "shotState": {"walls": {"faced": "N"}}})
    await frame_handler.process_rc3_frame("frame-1")
    prompt = env.provider.requests[-1][0].prompt
    assert "SET (this place's fixed elements, placed for this camera" in prompt
    assert "- On the wall the camera faces: door (grey wood door, glass upper panel)." in prompt
    assert "- On the side wall to the left: desk (white desk with a lamp)." in prompt
    assert "SET (this place's fixed elements; keep how each looks, wherever the camera is)" not in prompt
    assert rc3_places.SET_RULE in prompt


@pytest.mark.asyncio
@pytest.mark.parametrize("shadow,on", [({"status": "unknown", "shotState": {"walls": {}}}, True), (None, True),
                                       ({"status": "solved", "shotState": {"walls": {"faced": "N"}}}, False)])
async def test_otherwise_the_keyframe_keeps_the_plain_set(env, monkeypatch, no_people_calls, shadow, on):  # noqa: F811
    _keyframe_env(env, monkeypatch, shadow, on)
    await frame_handler.process_rc3_frame("frame-1")
    prompt = env.provider.requests[-1][0].prompt
    assert "SET (this place's fixed elements; keep how each looks, wherever the camera is)" in prompt
    assert "placed for this camera" not in prompt


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_the_keyframe_names_framing_only_with_the_gate(env, monkeypatch, no_people_calls, on):  # noqa: F811
    _keyframe_env(env, monkeypatch, None, on)
    seen = []
    real = frame_handler.rc3_shot_spec.framing_line

    def spy(spec, named=False):
        seen.append(named)
        return real(spec, named=named)

    monkeypatch.setattr(frame_handler.rc3_shot_spec, "framing_line", spy)
    await frame_handler.process_rc3_frame("frame-1")
    assert seen == [on]


# --- FRAMING in words ---------------------------------------------------------------------------------------------------


def _framing(toward, zones=None, named=True):
    spec = {"framing": {"size": "MS", "angle": "eye", "toward": toward}, "visibleCast": [], "zones": zones or {}}
    return rc3_shot_spec.framing_line(spec, named=named)


def test_without_the_gate_framing_is_printed_as_before():
    """The v1 downstream golden pins today's line: the id stays until the room rules are on."""
    assert _framing("obj_door", named=False).endswith("medium shot, eye level on obj_door. No character in frame.")


@pytest.mark.parametrize("toward,zones,expected", [
    ("obj_door", None, " on the door."),
    ("obj_air_conditioner_2", None, " on the air conditioner."),
    ("z_door", {"z_door": "front-door area (room boundary)"}, " on the front-door area."),
    ("z_bed", {"z_bed": "The bed area."}, " on The bed area."),
    ("Narin", None, " on Narin."),
    ("window", None, " on window."),
])
def test_framing_names_what_the_camera_looks_at(toward, zones, expected):
    line = _framing(toward, zones)
    assert expected in line and "obj_" not in line and "z_" not in line


def test_words_that_hold_cast_ids_get_their_names():
    """Direction #7 shot_08: staging's camera looked "toward C_NARIN_PRESENT and C_BAEK_EUNHO_PRESENT"."""
    spec = {"framing": {"size": "MS", "angle": "eye", "toward": "C_NARIN_PRESENT and C_BAEK_EUNHO_PRESENT"},
            "visibleCast": [{"entityId": "C_BAEK_EUNHO_PRESENT", "name": "Baek Eunho"},
                            {"entityId": "C_NARIN_PRESENT", "name": "Narin"}], "zones": {}}
    line = rc3_shot_spec.framing_line(spec, named=True)
    assert " on Narin and Baek Eunho. In frame: Baek Eunho; Narin." in line
    spec["framing"]["toward"] = "C_NARIN_PRESENT and C_STRANGER"
    assert " on Narin and C_STRANGER." in rc3_shot_spec.framing_line(spec, named=True)  # provider_text cleans the rest


@pytest.mark.parametrize("toward", ["C_BAEK_EUNHO_PRESENT", "ext_z_door", None, "", "  "])
def test_an_id_it_cannot_name_is_left_out(toward):
    line = _framing(toward)
    assert line.startswith("FRAMING (this shot's camera; it wins over how the background picture is framed): ")
    assert " on " not in line and "ext_" not in line and "C_BAEK" not in line
