"""C-05 (S3-309, S3-305; CD-36 option A): room text from the approved room, wall by wall, with the switch on.

The approved room is built with Stream B's own module (``rc3_bible_room_records``: create, a picture read's suggestion,
approve) and read through K-4 (``approved_room``), then marked with the Bible-faced wall convention the seam expects
from K-4b. The seam (``rc3_approved_rooms.room_key_for``) is replaced in most tests; as shipped it asks K-4b
(``app.services.rc4_room_background``) for an opted-in project only, and K-4b answers None today
(``test_rc4_render_c05_room_off.py`` holds the requests equal to the base, K-4b wired in). The tests at the end run the
real seam and K-4b on the Bible tests' fake Firestore. Offline and $0: no provider is called.
"""

from __future__ import annotations

import copy
import pathlib
import re

import pytest

from app.core import rc3_approved_room_text as text
from app.core import rc3_native_audio as native_core
from app.core import rc3_bible_room_records as rooms
from app.core import rc3_places
from app.prompts.rc3_shot_rules import ONE_CONTINUOUS_SHOT
from app.services import rc3_approved_rooms as service
from tests.test_rc3_bible_room_records import APPROVERS, AT, LATER, OWNER, REF, TEXTS, _add, _set
from tests.test_rc4_render_off_baseline import FIXTURE_PNG

SWITCH = "rc4_approved_room_text_enabled"
# Every clip prompt ends with the one-framing line and native audio's sound line, both always on since #1080
# (intent/1080-rc3-switches-are-too-many-to-set); the set block is what comes right before them.
CLIP_TAIL = f"\n{ONE_CONTINUOUS_SHOT}; {native_core.SOUND_SUFFIX_NO_LINE}"
REAL_SEAM = service.room_key_for  # as shipped, before any test replaces it


def _ops():
    """나린's room as the owner would approve it (designs), on the Bible's walls: the door wall is N (the master
    picture's far wall), the bed wall W, the desk wall E, the wardrobe behind (S); a rug with no wall."""
    return [
        {"op": "set", "field": "name", "value": {"en": "Narin's room"}},
        {"op": "set", "wall": "N", "field": "label", "value": {"en": "door wall"}},
        _add("obj_door", "door", "structural", {"en": "door"}), _set("obj_door", "kind", "door"),
        _set("obj_door", "wall", "N"), _set("obj_door", "order", 1), _set("obj_door", "slot", "left"),
        _set("obj_door", "colour", {"en": "light brown"}), _set("obj_door", "look", {"en": "wooden, glass panel"}),
        _add("obj_window", "window", "structural", {"en": "window"}), _set("obj_window", "kind", "window"),
        _set("obj_window", "wall", "N"), _set("obj_window", "order", 2), _set("obj_window", "slot", "centre right"),
        _add("obj_bed", "bed", "furniture", {"en": "bed", "ko": "침대"}), _set("obj_bed", "wall", "W"),
        _set("obj_bed", "order", 1), _set("obj_bed", "mount", "floor"),
        _add("obj_ac", "air_conditioner", "fixture", {"en": "air conditioner"}), _set("obj_ac", "wall", "W"),
        _set("obj_ac", "order", 2), _set("obj_ac", "mount", "wall-high"), _set("obj_ac", "look", {"en": "white unit"}),
        _add("obj_desk", "desk", "furniture", {"ko": "책상"}), _set("obj_desk", "wall", "E"), _set("obj_desk", "order", 1),
        _add("obj_wardrobe", "wardrobe", "furniture", {"en": "wardrobe"}), _set("obj_wardrobe", "wall", "S"),
        _set("obj_wardrobe", "order", 1),
        _add("obj_rug", "rug", "decor", {"en": "rug"}),
        {"op": "add_constraint", "constraintId": "cnt_ac", "type": "count", "kindKey": "air_conditioner", "equals": 1,
         "stated": {"en": "exactly one air conditioner"}},
    ]


def _history():
    history = rooms.create("room_narin", _ops(), by=OWNER, at=AT, reason="the room of episode 1", room_type="bedroom",
                           setting="interior", texts=TEXTS)["history"]
    # A read of a picture suggests a colour for the desk: shown in K-4, never used.
    history = rooms.change(history, [_set("obj_desk", "colour", {"en": "glass top"})],
                           decisions=len(history["decisions"]), by="read:view_e", at=LATER, reason="a picture read",
                           texts=TEXTS)["history"]
    return rooms.approve(history, version=history["head"]["pending"], decisions=len(history["decisions"]), by=OWNER,
                         at=LATER, reason="checked wall by wall", approvers=APPROVERS, session_ref=REF)["history"]


K4 = rooms.approved_room(_history(), root="projects/p1")
READ = {**K4, text.WALL_CONVENTION_KEY: text.BIBLE_FACED}

FACING_N = [
    "SET (this place's fixed objects, from the approved room, placed for this camera; keep how each looks):",
    "- On the wall the camera faces: door (light brown, wooden, glass panel; at the left); window (from the middle to "
    "the right).",
    "- On the side wall to the right: 책상.",
    "- On the side wall to the left: bed (on the floor); air conditioner (white unit; high on the wall).",
    "- Elsewhere in the room: rug.",
    "- Behind the camera, so not in this picture: wardrobe.",
    "- How many: air conditioner, exactly 1.",
    text.SIDES_NOTE,
    "Draw each fixed object only on the wall this set gives it, nothing that is behind the camera, and no fixed object "
    "the set does not list.",
]


def read(**changes):
    out = copy.deepcopy(READ)
    out.update(changes)
    return out


# --- which reads are used (fail closed) ---------------------------------------------------------------------------------


def test_the_k4_read_is_approved_and_used_only_with_the_bible_faced_convention():
    assert text.READ_SCHEMA == rooms.READ_SCHEMA and set(text.WALLS) == set(rooms.WALLS)
    assert text.SLOT_WORDS.keys() == set(rooms.SLOTS) and text.MOUNT_WORDS.keys() == set(rooms.MOUNTS)
    assert set(text.OPENING_KINDS) <= set(rooms.KINDS)
    assert K4["state"] == "approved" and text.WALL_CONVENTION_KEY not in K4
    assert text.usable(READ) == (READ, None)
    assert text.usable(K4) == (None, "no_wall_convention")


def _no_name():
    out = read()
    out["walls"]["W"]["objects"][0]["name"]["value"] = None
    return out


def _empty():
    out = read(unplaced=[])
    for wall in text.WALLS:
        out["walls"][wall]["objects"] = []
    return out


@pytest.mark.parametrize("bad,reason", [
    (None, "not_a_read"), ("approved", "not_a_read"), ({**READ, "schema": "rc4.room.v1"}, "not_a_read"),
    ({**READ, "schema": None}, "not_a_read"),
    ({"schema": rooms.READ_SCHEMA, "state": "not_approved", "roomKey": "room_narin"}, "state:not_approved"),
    ({"schema": rooms.READ_SCHEMA, "state": "gate_closed"}, "state:gate_closed"),
    ({"schema": rooms.READ_SCHEMA, "state": "broken"}, "state:broken"),
    ({**READ, "state": None}, "state:None"),
    ({**READ, text.WALL_CONVENTION_KEY: "room_own"}, "wall_convention:room_own"),
    ({**READ, text.WALL_CONVENTION_KEY: "x" * 99}, "wall_convention:" + "x" * 40),
    ({**READ, "roomKey": ""}, "shape"), ({**READ, "roomKey": None}, "shape"),
    ({**READ, "version": True}, "shape"), ({**READ, "version": "1"}, "shape"),
    ({**READ, "walls": None}, "shape"), ({**READ, "walls": {k: v for k, v in READ["walls"].items() if k != "S"}}, "shape"),
    ({**READ, "walls": {**READ["walls"], "E": {"objects": None}}}, "shape"),
    ({**READ, "walls": {**READ["walls"], "E": []}}, "shape"),
    ({**READ, "unplaced": None}, "shape"), ({**READ, "constraints": {}}, "shape"),
    ({**READ, "unplaced": ["rug"]}, "object_not_decided"),
])
def test_anything_else_is_refused_with_its_reason(bad, reason):
    assert text.usable(bad) == (None, reason)


def test_an_undecided_object_or_an_empty_room_is_refused():
    assert text.usable(_no_name()) == (None, "object_not_decided")
    assert text.usable(_empty()) == (None, "no_objects")
    missing = read()
    del missing["unplaced"], missing["constraints"]
    assert text.usable(missing)[0] is missing  # both lists are optional


# --- what is said (S3-305) ----------------------------------------------------------------------------------------------


def test_a_camera_facing_the_door_wall_gets_each_wall_s_objects_where_they_stand():
    assert text.approved_set_block(READ, "N").splitlines() == FACING_N


@pytest.mark.parametrize("faced,lines", [
    ("W", ["- On the wall the camera faces: bed (on the floor); air conditioner (white unit; high on the wall).",
           "- On the side wall to the right: door (light brown, wooden, glass panel; at the left); window (from the "
           "middle to the right).",
           "- On the side wall to the left: wardrobe.",
           "- Behind the camera, so not in this picture: 책상."]),
    ("E", ["- On the wall the camera faces: 책상.",
           "- On the side wall to the right: wardrobe.",
           "- On the side wall to the left: door (light brown, wooden, glass panel; at the left); window (from the "
           "middle to the right).",
           "- Behind the camera, so not in this picture: bed; air conditioner."]),
    ("S", ["- On the wall the camera faces: wardrobe.",
           "- On the side wall to the right: bed (on the floor); air conditioner (white unit; high on the wall).",
           "- On the side wall to the left: 책상.",
           "- Behind the camera, so not in this picture: door; window."]),
])
def test_every_camera_wall_puts_the_room_on_its_own_sides(faced, lines):
    block = text.approved_set_block(READ, faced).splitlines()
    assert [x for x in block if x.startswith("- On") or x.startswith("- Behind")] == lines


def test_the_place_record_and_a_suggestion_are_never_printed():
    for faced in text.WALLS:
        block = text.approved_set_block(READ, faced)
        assert "glass top" not in block  # the picture read's suggested colour
        assert block.count("air conditioner") == 2  # the object once, and its count constraint
    assert text.approved_set_block(READ, "far") is None and text.approved_set_block(READ, None) is None


def test_the_sides_note_comes_only_with_a_third_in_the_picture():
    assert text.SIDES_NOTE not in text.approved_set_block(READ, "S")  # the door and window are behind this camera
    assert text.SIDES_NOTE in text.approved_set_block(READ, "E")


def test_words_are_english_when_given_else_korean_and_codes_only_when_usable():
    bed = READ["walls"]["W"]["objects"][0]
    assert text.object_text(bed) == "bed (on the floor)"
    korean = copy.deepcopy(bed)
    korean["name"]["value"] = {"ko": " 침대  "}
    assert text.object_text(korean) == "침대 (on the floor)"
    suggested = copy.deepcopy(bed)
    suggested["mount"] = {"value": None, "stated": "floor", "origin": "suggested"}
    assert text.object_text(suggested) == "bed"
    every = copy.deepcopy(bed)
    for slot, words in text.SLOT_WORDS.items():
        every["slot"] = {"value": slot}
        assert text.object_text(every) == f"bed ({words}, on the floor)"
    for mount, words in text.MOUNT_WORDS.items():
        every["mount"] = {"value": mount}
        assert text.object_text(every).endswith(f", {words})")
    assert text.object_text({"name": {"value": {"en": "x" * 300}}}) == "x" * 200


def test_the_count_line_names_each_constrained_kind_by_its_object():
    assert text.count_line(READ) == "- How many: air conditioner, exactly 1."
    more = read(constraints=[*READ["constraints"],
                             {"type": "count", "kindKey": "bed", "equals": 0},
                             {"type": "count", "kindKey": "chair", "equals": 2},  # no such object: left out
                             {"type": "count", "kindKey": "rug", "equals": "1"},  # not a number
                             {"type": "relation", "a": "obj_bed", "b": "obj_ac"}, "junk"])
    assert text.count_line(more) == "- How many: air conditioner, exactly 1; bed, exactly 0."
    assert text.count_line(read(constraints=[])) is None


def test_outside_the_door_only_the_approved_openings_of_that_wall_are_described():
    assert text.approved_outside_block(READ, "N").splitlines() == [
        "SET (the camera is outside this place, facing its door; keep how it looks):",
        "- In front of the camera: door (light brown, wooden, glass panel; at the left).",
        "- Of the room itself, only what the open doorway shows may appear; draw no other part of it.",
    ]
    assert text.approved_outside_block(READ, "W") is None  # no door on the bed wall
    assert text.approved_outside_block(READ, "far") is None


def test_with_no_camera_wall_the_room_is_said_wall_by_wall():
    assert text.approved_walls_block(READ).splitlines() == [
        "SET (this place's fixed objects by wall, from the approved room; keep how each looks, wherever the camera "
        "is):",
        "- On the door wall: door (light brown, wooden, glass panel; at the left); window (from the middle to the "
        "right).",
        "- On wall E: 책상.",
        "- On wall S: wardrobe.",
        "- On wall W: bed (on the floor); air conditioner (white unit; high on the wall).",
        "- Elsewhere in the room: rug.",
        "- How many: air conditioner, exactly 1.",
        text.SIDES_NOTE,
        "Keep each fixed object on its wall, and add no fixed object the set does not list.",
    ]


# --- which camera wall (W-1, W-2) ---------------------------------------------------------------------------------------

SOLVED_N = {"status": "solved", "shotState": {"walls": {"faced": "N"}}}
# The place record (Bible convention: far = N); only W-2's doorway rule reads it, for where the camera stands.
PLACE = {"elements": [{"element": "door", "identity": "grey", "wall": "far"},
                      {"element": "desk", "identity": "white", "wall": "left"}], "zones": {}}
ZONES = {"z_door": "front-door area"}


def _unknown(code):
    return {"status": "unknown", "shotState": {"unknown": {"code": code, "detail": "d"}, "walls": {}}}


def _spec(depth):
    return {"framing": {"toward": "Mira", "size": "MS"}, "zones": ZONES,
            "visibleCast": [{"entityId": "P1", "name": "Mira", "zone": "ext_z_door", "depth": depth}]}


def test_the_solver_s_wall_comes_first():
    block, how = text.approved_room_set(READ, SOLVED_N, _spec("fore"), PLACE)
    assert block.splitlines() == FACING_N
    assert how == {"set": "placed", "faced": "N", "source": "solver", "outside": False}


@pytest.mark.parametrize("code", rc3_places.FALLBACK_CODES)
def test_a_doorway_camera_is_placed_by_the_doorway_rule(code):
    block, how = text.approved_room_set(READ, _unknown(code), _spec("mid"), PLACE)
    assert block.splitlines() == FACING_N
    assert how == {"set": "placed", "faced": "N", "source": f"doorway:{code}", "outside": False}
    block, how = text.approved_room_set(READ, _unknown(code), _spec("fore"), PLACE)
    assert block == text.approved_outside_block(READ, "N")
    assert how == {"set": "outside", "faced": "N", "source": f"doorway:{code}", "outside": True}


def test_a_doorway_wall_with_no_approved_door_or_any_other_camera_gets_the_room_by_wall():
    walls = (text.approved_walls_block(READ), {"set": "walls", "faced": None, "source": None, "outside": False})
    left_door = {**PLACE, "elements": [{"element": "door", "identity": "grey", "wall": "left"}]}
    assert text.approved_room_set(READ, _unknown("angle_pov"), _spec("fore"), left_door) == walls  # W: no door
    assert text.approved_room_set(READ, _unknown("walls_disagree"), _spec("mid"), PLACE) == walls
    assert text.approved_room_set(READ, _unknown("angle_pov"), _spec("mid"), None) == walls  # no record, no doorway
    assert text.approved_room_set(READ, None, None, PLACE) == walls
    assert text.approved_room_set(READ, {"status": "solved", "shotState": {"walls": {"faced": "far"}}}, None,
                                  PLACE) == walls
    assert text.approved_room_set(READ, {"status": "error"}, None, PLACE) == walls


# --- the clip (W-3) -----------------------------------------------------------------------------------------------------


def _drawn(how, **changes):
    return {"cameraShadow": SOLVED_N, "shotSpec": _spec("fore"),
            "approvedRoom": {"assetId": "BG:L1", "roomKey": "room_narin", "version": 1, **how, **changes}}


def test_a_clip_rebuilds_the_keyframe_s_approved_block_or_says_why_it_cannot():
    how = {"set": "placed", "faced": "N", "source": "solver", "outside": False}
    assert text.clip_approved_set(READ, _drawn(how), PLACE) == (text.approved_set_block(READ, "N"), None)
    assert text.clip_approved_set(READ, _drawn(how, version=2), PLACE) == (None, "room_changed")
    assert text.clip_approved_set(READ, _drawn(how, roomKey="room_other"), PLACE) == (None, "room_changed")
    assert text.clip_approved_set(READ, _drawn(how, faced="W"), PLACE) == (None, "placed_differently")
    assert text.clip_approved_set(READ, {**_drawn(how), "cameraShadow": None}, PLACE) == (None, "placed_differently")
    assert text.clip_approved_set(READ, None, PLACE) == (None, "room_changed")


# --- the seam -----------------------------------------------------------------------------------------------------------


def _seam(monkeypatch, answer):
    calls = []

    async def seam(project_id, background):
        calls.append((project_id, background))
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(service, "room_key_for", seam)
    return calls


@pytest.mark.asyncio
async def test_the_seam_as_shipped_has_no_room():
    assert await service.room_key_for("p", {"assetId": "BG:L1"}) is None
    assert await service.approved_room_for("p", "BG:L1", {"docId": "bg"}) == (None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("answer,expected", [
    (READ, (READ, None)),
    (None, (None, None)),
    (K4, (None, {"assetId": "BG:L1", "refused": "no_wall_convention"})),
    (RuntimeError("down"), (None, {"assetId": "BG:L1", "refused": "read_failed"})),
])
async def test_the_seam_s_answer_is_used_refused_or_absent(monkeypatch, answer, expected):
    calls = _seam(monkeypatch, answer)
    assert await service.approved_room_for("p", "BG:L1", {"docId": "bg", "name": "room"}) == expected
    assert calls == [("p", {"assetId": "BG:L1", "docId": "bg", "name": "room"})]


def test_the_keyframe_describes_the_background_of_its_place_record_else_its_first_background():
    sources = {"CHAR:P1": {"sheetType": "character"}, "BG:L1": {"sheetType": "background"},
               "BG:L2": {"sheetType": "background"}}
    assert service.frame_background({"BG:L2": {}, "BG:L1": {}}, sources, ["BG:L1"]) == "BG:L2"
    assert service.frame_background({}, sources, ["CHAR:P1", "BG:L1", "BG:L2"]) == "BG:L1"
    assert service.frame_background({}, sources, ["CHAR:P1", "BG:X"]) is None


# --- the keyframe handler -----------------------------------------------------------------------------------------------


def _keyframe(monkeypatch, answer, *, place=True, shadow=SOLVED_N, spec_depth="mid"):
    from app.services import rc3_places as places_service
    from app.workers.handlers import rc3_frame_generation as handler
    from tests import test_rc3_frame_handler as ft
    from tests.test_rc3_places import RECORD
    from tests.test_rc3_visual_qa import doc

    state = ft.env.__wrapped__(monkeypatch)

    async def download(url):
        return FIXTURE_PNG

    async def people(runs, job, project_id, image_ref, image=None, *, check_now=True, record=None):
        return {"status": "pass"}

    monkeypatch.setattr(handler, "download_image", download)
    monkeypatch.setattr(places_service, "people_check", people)
    state.runs.direction.update(doc())
    for name, value in (("rc3_place_sets_enabled", True), ("rc3_keyframe_fixes_enabled", True),
                        ("rc3_scene_graph_enabled", True), ("rc3_camera_solver_enabled", True),
                        ("rc3_room_rules_enabled", True), ("rc3_shot_spec_enabled", True), (SWITCH, True)):
        monkeypatch.setattr(handler.settings, name, value)

    async def get_record(project_id, background_id):
        return {**RECORD, "zones": {}} if place else None

    async def background(project_id, background_id):
        return {"id": background_id, "angles": [{"angle": "medium", "imageRef": "https://cdn/a.png"}]}

    async def shadow_for_frame(runs, project_id, run_id, direction_doc, shot_id):
        return shadow

    state.runs.get_place_record, state.runs.get_background = get_record, background
    monkeypatch.setattr(handler.rc3_camera_shadow, "shadow_for_frame", shadow_for_frame)
    monkeypatch.setattr(handler.rc3_shot_spec, "build",
                        lambda direction_doc, shot_id, face_hidden=None: _spec(spec_depth))
    monkeypatch.setattr(handler.rc3_shot_spec, "validate",
                        lambda spec, asset_ids, sources: {"assetIds": list(asset_ids), "missing": [], "added": [],
                                                          "dropped": []})
    calls = _seam(monkeypatch, answer)
    return handler, state, calls


@pytest.mark.asyncio
async def test_a_keyframe_in_an_approved_room_is_sent_the_room_by_wall_and_records_it(monkeypatch):
    handler, state, calls = _keyframe(monkeypatch, READ)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    prompt = state.provider.requests[-1][0].prompt
    assert "\n".join(FACING_N) in prompt
    assert "grey wood door" not in prompt and "white desk with a lamp" not in prompt  # the place record's words
    assert "SET (this place's fixed elements" not in prompt
    assert prompt.count("SET (") == 1 and rc3_places.SET_RULE in prompt
    frame = state.runs.frame
    assert frame["approvedRoom"] == {"assetId": "BG:L1", "roomKey": "room_narin", "version": 1, "set": "placed",
                                     "faced": "N", "source": "solver", "outside": False, "refused": None,
                                     "imageKey": frame["imageKey"]}  # tied to this draw (C05-R-M1)
    assert frame["roomSet"] == {"faced": "N", "source": "solver", "outside": False}  # W-1's own record, unchanged
    assert frame["sentPrompt"] == prompt
    assert frame["envTrace"]["set"] == {"kind": "approved", "recordAssetId": "BG:L1", "roomKey": "room_narin",
                                        "roomVersion": 1}
    assert [c[1]["assetId"] for c in calls] == ["BG:L1"]
    assert calls[0][1]["docId"] == state.runs.direction["assetSources"]["BG:L1"]["docId"]  # the direction's source


@pytest.mark.asyncio
async def test_a_doorway_keyframe_outside_gets_the_approved_door(monkeypatch):
    handler, state, _ = _keyframe(monkeypatch, READ, shadow=_unknown("target_outside_room"), spec_depth="fore")
    await handler.process_rc3_frame("frame-1")
    prompt = state.provider.requests[-1][0].prompt
    assert text.approved_outside_block(READ, "N") in prompt
    assert state.runs.frame["approvedRoom"]["set"] == "outside"


@pytest.mark.asyncio
async def test_an_approved_room_with_no_place_record_still_gives_the_set(monkeypatch):
    handler, state, calls = _keyframe(monkeypatch, READ, place=False, shadow=None)
    await handler.process_rc3_frame("frame-1")
    prompt = state.provider.requests[-1][0].prompt
    assert text.approved_walls_block(READ) in prompt
    assert state.runs.frame["approvedRoom"]["set"] == "walls" and [c[1]["assetId"] for c in calls] == ["BG:L1"]
    assert state.runs.frame["envTrace"]["set"]["kind"] == "approved"


@pytest.mark.asyncio
@pytest.mark.parametrize("answer,reason", [(K4, "no_wall_convention"), (RuntimeError("down"), "read_failed")])
async def test_a_refused_room_keeps_today_s_set_and_says_why(monkeypatch, answer, reason):
    handler, state, _ = _keyframe(monkeypatch, answer)
    await handler.process_rc3_frame("frame-1")
    prompt = state.provider.requests[-1][0].prompt
    assert "SET (this place's fixed elements, placed for this camera" in prompt and "approved room" not in prompt
    assert state.runs.frame["approvedRoom"] == {**dict.fromkeys(service.RECORD_KEYS), "assetId": "BG:L1",
                                                "refused": reason, "imageKey": state.runs.frame["imageKey"]}
    assert state.runs.frame["envTrace"]["set"]["kind"] == "placed"


# --- the clip handler ---------------------------------------------------------------------------------------------------


def _clip(monkeypatch, answer, approved):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct

    state = ct.env.__wrapped__(monkeypatch)
    for name in ("rc3_room_rules_enabled", "rc3_place_sets_enabled", SWITCH):
        monkeypatch.setattr(handler.settings, name, True)
    refs = [{"assetId": "CHAR:P1", "role": "sheet", "imageRef": "https://cdn/p1-face.png"},
            {"assetId": "BG:L1", "role": "background", "view": "medium", "imageRef": "https://cdn/l1.png"}]
    state.runs.frames[0].update({
        "inputReferences": None, "references": refs, "placeSet": {"BG:L1": {"wall": "far"}},
        "roomSet": {"faced": "N", "source": "solver", "outside": False}, "cameraShadow": SOLVED_N,
        **({"approvedRoom": approved} if approved else {})})
    state.runs.direction["assetSources"]["BG:L1"].update(sheetType="background", docId="bg-l1")

    async def get_place_record(project_id, background_id):
        return PLACE

    state.runs.get_place_record = get_place_record
    return handler, state, ct, _seam(monkeypatch, answer)


# The keyframe's approvedRoom as the frame handler writes it (``frame_record``), for the picture the frame holds
# (the clip test env's frame SH1: ``imageKey`` "k-SH1").
DRAWN = {"assetId": "BG:L1", "roomKey": "room_narin", "version": 1, "set": "placed", "faced": "N", "source": "solver",
         "outside": False, "refused": None, "imageKey": "k-SH1"}


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_clip_continues_its_keyframe_s_approved_room(monkeypatch):
    handler, state, ct, calls = _clip(monkeypatch, READ, DRAWN)
    assert (await handler.process_rc3_clip("clip-SH1"))["status"] == "completed"
    request, _ = ct.FakeSeedance.instances[0].submits[0]
    assert request.prompt.endswith(f"\n\n{text.approved_set_block(READ, 'N')}\n{rc3_places.CLIP_SET_RULE}{CLIP_TAIL}")
    clip = state.runs.clips["SH1"]
    assert clip["roomSet"] == {"set": "approved", "faced": "N", "source": "solver", "outside": False,
                               "approved": DRAWN, "backgrounds": {"BG:L1": "medium"}}
    assert clip["envTrace"]["set"]["kind"] == "approved"
    assert [c[1]["assetId"] for c in calls] == ["BG:L1"]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("answer,drawn,reason", [
    (READ, {**DRAWN, "version": 2}, "room_changed"),
    (READ, {**DRAWN, "faced": "W"}, "placed_differently"),
    (K4, DRAWN, "no_wall_convention"),
    (None, DRAWN, "no_room"),
    (RuntimeError("down"), DRAWN, "read_failed"),
])
async def test_a_clip_whose_approved_room_changed_keeps_today_s_set_and_says_why(monkeypatch, answer, drawn, reason):
    handler, state, ct, _ = _clip(monkeypatch, answer, drawn)
    await handler.process_rc3_clip("clip-SH1")
    request, _ = ct.FakeSeedance.instances[0].submits[0]
    assert request.prompt.endswith(f"\n\n{rc3_places.placed_set_block(PLACE, 'N')}\n{rc3_places.CLIP_SET_RULE}{CLIP_TAIL}")
    room = state.runs.clips["SH1"]["roomSet"]
    assert room["set"] == "placed" and room["approvedRoom"] == {"refused": reason}


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("drawn", [None, {"assetId": "BG:L1", "refused": "no_wall_convention"},
                                   {**DRAWN, "assetId": "BG:L9"}])
async def test_a_clip_whose_keyframe_used_no_approved_room_never_asks(monkeypatch, drawn):
    handler, state, ct, calls = _clip(monkeypatch, READ, drawn)
    await handler.process_rc3_clip("clip-SH1")
    request, _ = ct.FakeSeedance.instances[0].submits[0]
    assert request.prompt.endswith(f"\n\n{rc3_places.placed_set_block(PLACE, 'N')}\n{rc3_places.CLIP_SET_RULE}{CLIP_TAIL}")
    assert calls == [] and "approvedRoom" not in state.runs.clips["SH1"]["roomSet"]


# --- boundaries ---------------------------------------------------------------------------------------------------------

APP = pathlib.Path(__file__).resolve().parents[1] / "app"
RENDER_PATH = ("core/rc3_approved_room_text.py", "services/rc3_approved_rooms.py",
               "workers/handlers/rc3_frame_generation.py", "workers/handlers/rc3_clip_generation.py")


@pytest.mark.parametrize("path", RENDER_PATH)
def test_the_render_path_imports_no_bible_binding_importer_or_room_record_module(path):
    """CD-36: option B (Bible bindings, importer privates at render time) is rejected; the K-4 read comes only through
    the seam, so no render module imports Stream B's modules (their own guard: ``test_rc3_bible_room_switch``)."""
    import ast

    names = set()
    for node in ast.walk(ast.parse((APP / path).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{a.name}" for a in node.names)
    bible = {n for n in names if re.search(r"rc3_bible_(bindings|room_import|room_records|room_store)", n)}
    assert bible == set(), bible


def test_the_switch_is_off_by_default_in_stream_c_s_block_and_in_no_profile():
    from app.config import Settings
    from app.core.rc3_profiles import PROFILES

    assert Settings.model_fields[SWITCH].default is False
    assert not any(SWITCH in profile for profile in PROFILES.values())
    config = (APP / "config.py").read_text(encoding="utf-8")
    block = config[config.index("# --- Stream C · render hand-off"):config.index("# --- Stream F1")]
    assert f"{SWITCH}: bool = False" in block


@pytest.mark.asyncio
async def test_with_the_request_record_on_its_digests_cover_the_approved_text_sent(monkeypatch):
    """AC-10: C-04's record is made from the request, so it covers the approved block with no change to C-04."""
    import hashlib

    from app.core import rc3_request_record as core
    from app.providers.image import gemini
    from app.services import rc3_request_record as records

    stored = []

    async def store(record, db=None):
        stored.append(record)
        return {"id": record["id"], "written": True}

    monkeypatch.setattr(records, "store", store)
    handler, state, _ = _keyframe(monkeypatch, READ)
    state.provider.model_name = "gemini-image-test"
    monkeypatch.setattr(handler.settings, "rc4_request_record_enabled", True)
    await handler.process_rc3_frame("frame-1")
    (req, _), = state.provider.requests
    (rec,) = stored
    assert text.approved_set_block(READ, "N") in req.prompt
    assert core.matches(rec, gemini.sent_text(req))
    assert rec["promptDigest"] == "sha256:" + hashlib.sha256(state.runs.frame["sentPrompt"].encode()).hexdigest()
    assert SWITCH in rec["switches"]["on"]


# --- mutation pass 1 (targeted campaigns at 90b413f91): the gaps it found ------------------------------------------------


def _v(en=None, ko=None):
    """A K-4 word value: a design, usable."""
    return {"value": {"en": en, "ko": ko}, "stated": True, "origin": "design", "differsFromStory": False}


def _c(code):
    """A K-4 coded value: a design, usable."""
    return {"value": code, "stated": True, "origin": "design", "differsFromStory": False}


def _o(name, **coded):
    return {"name": _v(name), **{k: _c(v) for k, v in coded.items()}}


def _small(**changes):
    """A small approved room, written as K-4 reads it: two doors on N, a lamp on W, E and S bare, no ``unplaced`` key and
    no constraint. The marker is spelled out (OQ-1): a K-4b read carrying exactly these words is used."""
    room = {"schema": "rc4.room_record.read.v1", "state": "approved", "roomKey": "room_small", "version": 2,
            "wallConvention": "bible_faced", "constraints": [],
            "walls": {"N": {"label": _v("door wall"), "objects": [_o("blue door", kind="door", slot="left", mount="floor"),
                                                                 _o("green door", kind="doorway", slot="right")]},
                      "E": {"label": None, "objects": []}, "S": {"label": None, "objects": []},
                      "W": {"label": None, "objects": [_o("lamp", mount="wall-low")]}}}
    room.update(changes)
    return room


RULE_PLACED = ("Draw each fixed object only on the wall this set gives it, nothing that is behind the camera, and no fixed "
               "object the set does not list.")
RULE_WALLS = "Keep each fixed object on its wall, and add no fixed object the set does not list."
HEAD_PLACED = "SET (this place's fixed objects, from the approved room, placed for this camera; keep how each looks):"
HEAD_WALLS = ("SET (this place's fixed objects by wall, from the approved room; keep how each looks, wherever the camera "
              "is):")


def test_the_marker_is_spelled_wall_convention_bible_faced_and_the_bible_walls_are_the_environment_s():
    from app.core.rc3_environments import WALL_TO_COMPASS

    assert (text.WALL_CONVENTION_KEY, text.BIBLE_FACED) == ("wallConvention", "bible_faced")
    assert text.usable(_small()) == (_small(), None)
    assert text._BIBLE_TO_ROOM == WALL_TO_COMPASS


@pytest.mark.parametrize("field,code,words", [
    ("slot", "left", "at the left"), ("slot", "centre", "in the middle"), ("slot", "right", "at the right"),
    ("slot", "left centre", "from the left to the middle"), ("slot", "centre right", "from the middle to the right"),
    ("slot", "left centre right", "across the whole wall"),
    ("mount", "floor", "on the floor"), ("mount", "wall-low", "low on the wall"),
    ("mount", "wall-high", "high on the wall"), ("mount", "ceiling", "on the ceiling"),
])
def test_each_slot_and_mount_has_its_words(field, code, words):
    assert text.object_text(_o("x", **{field: code})) == f"x ({words})"


def test_a_coded_value_that_is_not_a_code_is_not_printed():
    assert text.object_text({"name": _v("x"), "slot": {"value": ["left"]}, "mount": {"value": {"a": 1}}}) == "x"


def test_a_state_is_named_in_its_reason_with_its_spaces_kept_single():
    assert text.usable(_small(state=" not\n approved   yet ")) == (None, "state:not approved yet")


def test_bare_walls_and_no_constraints_add_no_line():
    assert text.approved_set_block(_small(), "N").splitlines() == [
        HEAD_PLACED,
        "- On the wall the camera faces: blue door (at the left, on the floor); green door (at the right).",
        "- On the side wall to the left: lamp (low on the wall).",
        text.SIDES_NOTE, RULE_PLACED]
    assert text.approved_set_block(_small(), "S").splitlines() == [
        HEAD_PLACED,
        "- On the side wall to the right: lamp (low on the wall).",
        "- Behind the camera, so not in this picture: blue door; green door.",
        RULE_PLACED]
    assert text.approved_walls_block(_small()).splitlines() == [
        HEAD_WALLS,
        "- On the door wall: blue door (at the left, on the floor); green door (at the right).",
        "- On wall W: lamp (low on the wall).",
        text.SIDES_NOTE, RULE_WALLS]


def test_objects_with_no_wall_are_listed_and_count_for_the_sides_note():
    room = _small(unplaced=[_o("rug", slot="centre"), _o("plant")])
    room["walls"]["N"]["objects"] = [_o("blue door", kind="door")]
    elsewhere = "- Elsewhere in the room: rug (in the middle); plant."
    assert text.approved_set_block(room, "N").splitlines() == [
        HEAD_PLACED, "- On the wall the camera faces: blue door.", "- On the side wall to the left: lamp (low on the wall).",
        elsewhere, text.SIDES_NOTE, RULE_PLACED]
    assert text.approved_walls_block(room).splitlines() == [
        HEAD_WALLS, "- On the door wall: blue door.", "- On wall W: lamp (low on the wall).", elsewhere, text.SIDES_NOTE,
        RULE_WALLS]


def test_outside_every_approved_opening_of_the_wall_is_listed():
    assert text.approved_outside_block(_small(), "N").splitlines()[1] == (
        "- In front of the camera: blue door (at the left, on the floor); green door (at the right).")
    assert text.approved_outside_block(_small(), "W") is None and text.approved_outside_block(_small(), "far") is None


def test_a_camera_record_that_is_not_a_record_gets_the_room_by_wall():
    walls = (text.approved_walls_block(READ), {"set": "walls", "faced": None, "source": None, "outside": False})
    for shadow in ("unknown", ["x"], {"status": "unknown", "shotState": "x"},
                   {"status": "unknown", "shotState": {"unknown": "angle_pov"}}):
        assert text.approved_room_set(READ, shadow, _spec("fore"), PLACE) == walls


def test_a_clip_of_a_doorway_keyframe_rebuilds_it_from_the_keyframe_s_own_shot():
    how = {"set": "outside", "faced": "N", "source": "doorway:target_outside_room", "outside": True}
    frame = {"cameraShadow": _unknown("target_outside_room"), "shotSpec": _spec("fore"),
             "approvedRoom": {"assetId": "BG:L1", "roomKey": "room_narin", "version": 1, **how}}
    assert text.clip_approved_set(READ, frame, PLACE) == (text.approved_outside_block(READ, "N"), None)
    assert text.clip_approved_set(READ, {**frame, "shotSpec": _spec("mid")}, PLACE) == (None, "placed_differently")


@pytest.mark.asyncio
async def test_the_service_answers_exactly_as_its_contract_says(monkeypatch):
    sources = {"CHAR:P1": {"sheetType": "character"}, "BG:L1": {"sheetType": "background", "docId": "bg"}}
    calls = _seam(monkeypatch, K4)
    assert await service.keyframe_room_text("p", {}, sources, ["CHAR:P1"], SOLVED_N, None) == (None, None)
    assert calls == []  # no background: the seam is never asked
    assert await service.keyframe_room_text("p", {}, sources, ["BG:L1"], SOLVED_N, None) == (
        None, {"assetId": "BG:L1", "refused": "no_wall_convention"})
    _seam(monkeypatch, None)
    assert await service.keyframe_room_text("p", {}, sources, ["BG:L1"], SOLVED_N, None) == (None, None)
    assert await service.clip_room_text("p", {"approvedRoom": DRAWN, "imageKey": "k-SH1"}, sources, ["BG:L1"],
                                        PLACE) == (None, {"refused": "no_room"})
    for stored in (None, {"assetId": "BG:L1", "refused": "x"}, {**DRAWN, "assetId": "BG:L9"}):
        assert await service.clip_room_text("p", {"approvedRoom": stored, "imageKey": "k-SH1"}, sources, ["BG:L1"],
                                            PLACE) == (None, None)
    _seam(monkeypatch, READ)
    frame = {"approvedRoom": {**DRAWN, "version": 2}, "cameraShadow": SOLVED_N, "imageKey": "k-SH1"}
    assert await service.clip_room_text("p", frame, sources, ["BG:L1"], PLACE) == (None, {"refused": "room_changed"})
    frame = {"approvedRoom": DRAWN, "cameraShadow": SOLVED_N, "imageKey": "k-SH1"}
    assert await service.clip_room_text("p", frame, sources, ["BG:L1"], PLACE) == (
        text.approved_set_block(READ, "N"),
        {"set": "approved", "faced": "N", "source": "solver", "outside": False, "approved": DRAWN})


@pytest.mark.asyncio
async def test_a_seam_that_raises_is_logged_with_its_traceback(monkeypatch, caplog):
    _seam(monkeypatch, RuntimeError("down"))
    with caplog.at_level("WARNING", logger=service.__name__):
        await service.approved_room_for("p", "BG:L1", None)
    (entry,) = [r for r in caplog.records if r.name == service.__name__]
    assert entry.levelname == "WARNING"
    assert entry.getMessage() == "[RC4-ROOM] could not read the approved room of BG:L1"
    assert entry.exc_info and entry.exc_info[0] is RuntimeError


@pytest.mark.asyncio
async def test_a_refused_room_keeps_today_s_set_record_in_the_trace(monkeypatch):
    from tests.test_rc3_places import RECORD

    handler, state, _ = _keyframe(monkeypatch, K4)

    async def get_record(project_id, background_id):
        return {**RECORD, "zones": {}, "version": 3}

    state.runs.get_place_record = get_record
    await handler.process_rc3_frame("frame-1")
    assert state.runs.frame["envTrace"]["set"] == {"kind": "placed", "recordAssetId": "BG:L1", "recordVersion": 3}


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_clip_asks_the_seam_about_its_background_with_the_direction_s_source(monkeypatch):
    handler, state, ct, calls = _clip(monkeypatch, READ, DRAWN)
    await handler.process_rc3_clip("clip-SH1")
    assert calls == [("proj-1", {"assetId": "BG:L1", **state.runs.direction["assetSources"]["BG:L1"]})]
    assert calls[0][1]["docId"] == "bg-l1"


@pytest.mark.asyncio
async def test_with_no_place_record_and_no_room_the_trace_names_no_record(monkeypatch):
    handler, state, calls = _keyframe(monkeypatch, None, place=False, shadow=None)
    await handler.process_rc3_frame("frame-1")
    assert state.runs.frame["envTrace"]["set"] == {"kind": None}
    assert "approvedRoom" not in state.runs.frame and [c[1]["assetId"] for c in calls] == ["BG:L1"]


# --- the seam wired to K-4b (integration 0fdda692; K-4b review condition C-3) --------------------------------------------


def _k4b(monkeypatch, *, projects="proj-1", records=True):
    """The room-record store as the server has it: the opt-in list and the room-records switch set here, the approver
    allowlist configured, and the server's Firestore client a fake one."""
    from app.config import get_settings
    from app.core import rc3_step3_approvers as guard
    from app.services import firestore
    from tests.rc3_bible_fake_firestore import FakeFirestore
    from tests.test_rc4_room_background import APPROVERS

    db = FakeFirestore()
    monkeypatch.setattr(guard, "configured", lambda: guard.allowlist(",".join(sorted(APPROVERS))))
    monkeypatch.setattr(firestore, "get_db", lambda: db)
    monkeypatch.setattr(get_settings(), "rc4_room_records_enabled", records)
    monkeypatch.setattr(get_settings(), "rc4_room_records_projects", projects)
    return db


def _spy(monkeypatch, answer=None):
    from app.services import rc4_room_background as k4b

    calls = []

    async def approved_room_for_background(*args, **kwargs):
        calls.append((args, kwargs))
        return answer

    monkeypatch.setattr(k4b, "approved_room_for_background", approved_room_for_background)
    return calls


def test_the_frozen_project_and_the_project_id_rule_are_the_room_page_s():
    from app.api.routes import rc4_room_records as routes
    from app.services import rc3_bible_room_store as store

    assert service.FROZEN_PROJECTS == store.FROZEN
    assert service._PROJECT_ID.pattern == routes._PROJECT_ID.pattern
    assert service.PRODUCTION is True


@pytest.mark.parametrize("projects,project_id,expected", [
    ("", "proj-1", False), ("", "x", False), (None, "x", False),  # the default: no project, whatever its ID
    ("proj-1", "proj-1", True), (" proj-0 , proj-1 ", "proj-1", True), ("proj-0", "proj-1", False),
    ("IvPqLgt2BOLTYtxQHMAu", "IvPqLgt2BOLTYtxQHMAu", False),  # the frozen project, whatever the list says
    ("bad id", "bad id", False), ("p/1", "p/1", False), ("proj-1", None, False), ("proj-1", "", False),
])
def test_only_a_well_formed_opted_in_project_that_is_not_frozen_is_asked(monkeypatch, projects, project_id, expected):
    _k4b(monkeypatch, projects=projects)
    assert service.opted_in(project_id) is expected


@pytest.mark.asyncio
async def test_the_seam_asks_k4b_only_for_an_opted_in_project_and_never_passes_enabled(monkeypatch):
    from app.services import firestore

    _k4b(monkeypatch, projects="proj-1")
    calls = _spy(monkeypatch, answer=READ)
    assert await service.room_key_for("proj-2", {"assetId": "BG:L1"}) is None
    assert await service.room_key_for("IvPqLgt2BOLTYtxQHMAu", {"assetId": "BG:L1"}) is None
    assert calls == []  # refused before anything is read
    assert await service.room_key_for("proj-1", {"assetId": "BG:L1", "docId": "bg"}) is READ
    assert calls == [((firestore.get_db(), "projects/proj-1", "BG:L1"), {"production": True})]


def test_the_seam_s_one_call_to_k4b_names_production_and_never_enabled():
    import ast

    tree = ast.parse((APP / "services/rc3_approved_rooms.py").read_text(encoding="utf-8"))
    k4b_calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                 and isinstance(n.func.value, ast.Name) and n.func.value.id == "rc4_room_background"]
    assert [c.func.attr for c in k4b_calls] == ["approved_room_for_background"]
    assert [k.arg for k in k4b_calls[0].keywords] == ["production"]
    assert len(k4b_calls[0].args) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("records,verified,why", [
    (False, True, "ROOM_RECORDS_OFF"),  # the room-records switch off: nothing is read
    (True, False, "BEFORE_VERIFIED"),  # a production read counts only a verified approval
    (True, True, "WALL_CONVENTION"),  # today: no record states the Bible-faced convention (K4B-Q1)
])
async def test_with_the_real_k4b_the_seam_answers_none_today(monkeypatch, records, verified, why):
    from app.services import rc4_room_background as k4b
    from tests.test_rc4_room_background import stored

    db = _k4b(monkeypatch, records=records)
    await stored(db, place_ids=("L1",), verified=verified, root="projects/proj-1")
    reads = db.reads
    assert await service.room_key_for("proj-1", {"assetId": "BG:L1"}) is None
    assert await service.approved_room_for("proj-1", "BG:L1", None) == (None, None)  # None: nothing recorded
    found = await k4b.lookup_room_for_background(db, "projects/proj-1", "BG:L1", production=True)
    assert found["why"] == why
    if not records:
        assert db.reads == reads


@pytest.mark.asyncio
async def test_once_a_record_states_the_bible_faced_convention_the_keyframe_is_sent_its_room(monkeypatch):
    """K4B-Q1 answered (simulated as K-4b's own tests do, by its convention reader): a verified approved room bound to
    the background reaches the keyframe through the real seam, by its walls."""
    from app.core import rc4_room_background as lookup
    from app.services import rc4_room_background as k4b
    from tests.test_rc4_room_background import stored

    handler, state, _ = _keyframe(monkeypatch, None)
    monkeypatch.setattr(service, "room_key_for", REAL_SEAM)
    db = _k4b(monkeypatch)
    await stored(db, place_ids=("L1",), verified=True, root="projects/proj-1")
    monkeypatch.setattr(lookup, "wall_convention", lambda read: lookup.BIBLE_FACED)
    room = await k4b.approved_room_for_background(db, "projects/proj-1", "BG:L1", production=True)
    assert text.usable(room) == (room, None)
    await handler.process_rc3_frame("frame-1")
    assert text.approved_set_block(room, "N") in state.provider.requests[-1][0].prompt
    assert state.runs.frame["approvedRoom"] == {"assetId": "BG:L1", "roomKey": "room_kitchen", "version": 1,
                                                "set": "placed", "faced": "N", "source": "solver", "outside": False,
                                                "refused": None, "imageKey": state.runs.frame["imageKey"]}


# --- review C05-R-M1 and C05-R-L1 -------------------------------------------------------------------------------------


def _firestore_merge(doc, fields):
    """``set(fields, merge=True)`` as Firestore applies it: nested maps are merged key by key, other values replaced."""
    for key, value in fields.items():
        if isinstance(value, dict) and isinstance(doc.get(key), dict):
            _firestore_merge(doc[key], value)
        else:
            doc[key] = copy.deepcopy(value)


@pytest.mark.asyncio
@pytest.mark.parametrize("redraw", ["refused", "raised", "seam_none", "switch_off", "room_rules_off"])
async def test_a_redraw_never_leaves_another_draw_s_room_for_the_clip(monkeypatch, redraw):
    """M-1: a keyframe drawn in the approved room, then redrawn without it. The frame doc is written as Firestore merges
    it; the clip of the redrawn keyframe must not ask the seam, and the frame doc must not name the earlier room."""
    handler, state, _ = _keyframe(monkeypatch, READ)

    async def upsert_frame(project_id, run_id, direction_id, storyboard_id, shot_id, fields):
        state.runs.writes.append(fields)
        _firestore_merge(state.runs.frame, fields)

    monkeypatch.setattr(state.runs, "upsert_frame", upsert_frame)
    await handler.process_rc3_frame("frame-1")
    first = copy.deepcopy(state.runs.frame)
    assert first["approvedRoom"]["roomKey"] == "room_narin"
    if redraw == "refused":
        _seam(monkeypatch, K4)
    elif redraw == "raised":
        _seam(monkeypatch, RuntimeError("down"))
    elif redraw == "seam_none":
        _seam(monkeypatch, None)
    elif redraw == "switch_off":
        monkeypatch.setattr(handler.settings, SWITCH, False)
    else:
        monkeypatch.setattr(handler.settings, "rc3_room_rules_enabled", False)
    await handler.process_rc3_frame("frame-2")
    frame = state.runs.frame
    assert frame["imageKey"] != first["imageKey"]
    assert text.approved_set_block(READ, "N") not in frame["sentPrompt"]  # drawn with today's text
    if redraw in ("refused", "raised"):
        assert {k: frame["approvedRoom"][k] for k in ("roomKey", "version", "set", "faced")} == dict.fromkeys(
            ("roomKey", "version", "set", "faced"))
        assert frame["approvedRoom"]["refused"] and frame["approvedRoom"]["imageKey"] == frame["imageKey"]
    else:  # nothing written: the earlier draw's record stays, tied to the earlier picture
        assert frame["approvedRoom"] == first["approvedRoom"]
    asked = _seam(monkeypatch, READ)
    sources = state.runs.direction["assetSources"]
    assert await service.clip_room_text("proj-1", frame, sources, ["BG:L1"], PLACE) == (None, None)
    assert asked == []
    # and the same record does continue the draw it belongs to
    assert (await service.clip_room_text("proj-1", first, sources, ["BG:L1"], PLACE))[0] == text.approved_set_block(
        READ, "N")


def test_the_frame_record_writes_every_key_and_the_draw_s_picture():
    assert service.RECORD_KEYS == ("assetId", "roomKey", "version", "set", "faced", "source", "outside", "refused")
    assert service.frame_record({"assetId": "BG:L1", "refused": "x"}, "k-2") == {
        "assetId": "BG:L1", "roomKey": None, "version": None, "set": None, "faced": None, "source": None,
        "outside": None, "refused": "x", "imageKey": "k-2"}


@pytest.mark.asyncio
async def test_a_clip_continues_only_the_draw_whose_picture_the_frame_holds(monkeypatch):
    asked = _seam(monkeypatch, READ)
    sources = {"BG:L1": {"sheetType": "background"}}
    for frame in ({"approvedRoom": DRAWN, "cameraShadow": SOLVED_N, "imageKey": "k-other"},
                  {"approvedRoom": DRAWN, "cameraShadow": SOLVED_N},
                  {"approvedRoom": {**DRAWN, "imageKey": None}, "cameraShadow": SOLVED_N, "imageKey": None},
                  {"approvedRoom": {**DRAWN, "refused": "read_failed"}, "cameraShadow": SOLVED_N, "imageKey": "k-SH1"}):
        assert await service.clip_room_text("p", frame, sources, ["BG:L1"], PLACE) == (None, None)
    assert asked == []


@pytest.mark.asyncio
async def test_a_fault_in_building_the_text_keeps_today_s_text_and_says_so(monkeypatch, caplog):
    _seam(monkeypatch, READ)
    with caplog.at_level("WARNING", logger=service.__name__):
        assert await service.keyframe_room_text("p", {}, {"BG:L1": "not a source"}, ["BG:L1"], SOLVED_N, None) == (
            None, {"assetId": None, "refused": "build_failed"})

        def broken(*args, **kwargs):
            raise KeyError("walls")

        monkeypatch.setattr(text, "approved_room_set", broken)
        assert await service.keyframe_room_text("p", {"BG:L1": PLACE}, {}, ["BG:L1"], SOLVED_N, None) == (
            None, {"assetId": "BG:L1", "refused": "build_failed"})
        monkeypatch.setattr(text, "clip_approved_set", broken)
        frame = {"approvedRoom": DRAWN, "cameraShadow": SOLVED_N, "imageKey": "k-SH1"}
        assert await service.clip_room_text("p", frame, {}, ["BG:L1"], PLACE) == (None, {"refused": "build_failed"})
    logged = [r for r in caplog.records if r.name == service.__name__]
    assert [r.getMessage() for r in logged] == ["[RC4-ROOM] the approved room text of None could not be built"] + [
        "[RC4-ROOM] the approved room text of BG:L1 could not be built"] * 2
    assert all(r.levelname == "WARNING" and r.exc_info for r in logged)


@pytest.mark.asyncio
async def test_a_keyframe_whose_approved_text_cannot_be_built_is_drawn_with_today_s_set(monkeypatch):
    handler, state, _ = _keyframe(monkeypatch, READ)

    def broken(*args, **kwargs):
        raise TypeError("a malformed shot spec")

    monkeypatch.setattr(text, "approved_room_set", broken)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    prompt = state.provider.requests[-1][0].prompt
    assert "SET (this place's fixed elements, placed for this camera" in prompt and "approved room" not in prompt
    assert state.runs.frame["approvedRoom"]["refused"] == "build_failed"
    assert state.runs.frame["envTrace"]["set"]["kind"] == "placed"
