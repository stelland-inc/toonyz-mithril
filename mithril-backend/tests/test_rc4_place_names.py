"""STAGING reads what the owner decided over the staging model's own words (Guardians ep.1 scene 3, 2026-12-17): the
place records' names for the zones, and the camera's stand. Invented data only (P6). Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_handoff_carry as carry
from app.core import rc3_scene_graph as sg
from app.core import rc3_world_model as wm
from app.core import rc4_place_names as place_names
from tests.test_cd105_handoff_off_baseline import _direction

SHOT = "S03_SH02"  # Mina in the foreground inside, Jun in the corridor, the door open


@pytest.fixture(autouse=True)
def registered(monkeypatch):
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


def _doc(**over):
    doc = {**_direction(), **over}
    for shot in doc["direction"]["shots"]:
        shot["asset_ids"] = ["BG:L1"] if shot["shot_id"].startswith("S03") else ["BG:L2"]
    return doc


def _rooms(entry="inside the front door", hall="the apartment corridor outside the front door", frame="frm_a", **over):
    def room(asset, zones):
        return {"pack": {"frameId": frame, "bindings": [{"assetId": asset}] if asset else [], "zones": zones}}

    point = {"point": [1, 1]}
    return {"room_flat": room("BG:L1", [{"zoneId": "zone_entry", "label": entry, **point}]),
            "room_hall": room(None, [{"zoneId": "zone_hallway", "label": hall, **point}]), **over}


def _staging(doc, shot=SHOT):
    return sg.staging_for_shot(doc, shot, {}, first_frame=True, handoff=True, split_place=True)


def test_staging_names_a_zone_as_the_approved_place_record_does():
    doc = _doc()
    before = copy.deepcopy(doc)
    named = place_names.named(doc, _rooms())
    assert named[sg.PLACE_NAMES] == {"SCENE_03": {"zone_entry": "inside the front door",
                                                  "zone_hallway": "the apartment corridor outside the front door"}}
    old, new = _staging(doc), _staging(named)
    assert "iled entryway inside Mina's flat" in old and "iled entryway" not in new
    assert "inside the front door" in new and "the apartment corridor outside the front door" in new
    assert "on the outside of" in new  # the sides of the door still read
    assert doc == before and sg.PLACE_NAMES not in doc  # the stored Direction is never changed
    # every other reader of the same graph says the same
    facts = carry.facts_for_shot(named, SHOT)
    assert "iled entryway" not in str(facts) and "inside the front door" in str(facts["camera"])
    assert {p["zoneLabel"] for p in wm.shot_inputs(named, SHOT)["people"]} == {
        "inside the front door", "the apartment corridor outside the front door"}


def test_a_name_that_would_move_the_zone_across_its_door_is_not_used():
    """The hallway is outside the flat in staging's words; a bare name does not say so."""
    named = place_names.named(_doc(), _rooms(hall="tiled floor"))
    text = _staging(named)
    assert "tiled floor" not in text and "on the outside of" in text and "inside the front door" in text


@pytest.mark.parametrize("rooms", [
    None, {}, _rooms(entry=" ", hall=""),
    {"room_x": {"pack": {"frameId": "frm_x", "bindings": [{"assetId": "BG:L9"}],
                         "zones": [{"zoneId": "zone_entry", "label": "elsewhere", "point": [0, 0]}]}}},  # another place
    {**_rooms(), "room_b": {"pack": {"frameId": "frm_b", "bindings": [{"assetId": "BG:L1"}], "zones": []}}},  # two layouts
])
def test_with_no_one_approved_layout_nothing_changes(rooms):
    doc = _doc()
    assert place_names.named(doc, rooms) is doc


def test_two_rooms_that_name_a_zone_differently_and_an_unplaced_zone_give_no_name():
    rooms = _rooms()
    rooms["room_hall"]["pack"]["zones"] += [{"zoneId": "zone_entry", "label": "the doorway", "point": [1, 1]},
                                            {"zoneId": "zone_x", "label": "nowhere yet", "point": None}]
    assert place_names.zone_names(_doc(), rooms) == {
        "SCENE_03": {"zone_hallway": "the apartment corridor outside the front door"}}


@pytest.mark.parametrize("label, name", [
    ("현관문 앞 (은호가 서 있는 곳)", "현관문 앞"), ("책상 앞 (staging Z_DESK)", "책상 앞"),
    ("현관 안쪽（문 앞）", "현관 안쪽"), ("by the bed (left)  side", "by the bed side"), ("(note only)", ""), (None, ""),
])
def test_the_owner_s_note_in_brackets_is_no_part_of_the_name(label, name):
    """A label may say who stands there in one shot, or staging's ID: a keyframe request said both as the place."""
    assert place_names._name(label) == name


@pytest.mark.parametrize("entry, hall, names", [
    ("안쪽 (현관)", "안쪽  (복도)", ("안쪽 (현관)", "안쪽 (복도)")),  # only the note tells them apart
    ("안쪽 (현관)", "복도 (2층)", ("안쪽", "복도")),
])
def test_two_zones_never_get_one_name(entry, hall, names):
    given = place_names.named(_doc(), _rooms(entry=entry, hall=hall))[sg.PLACE_NAMES]["SCENE_03"]
    assert (given["zone_entry"], given["zone_hallway"]) == names


@pytest.mark.parametrize("change", [{}, {"viewpoints": {SHOT: {"stand": "zone_entry", "by": "owner:x", "at": "t"}}}])
@pytest.mark.parametrize("named", [False, True])
def test_the_camera_gate_reads_the_shot_with_the_owner_s_words_on_it(change, named):
    """The gate looked the shot's graph up by identity: a renamed zone or a chosen stand made a copy, and 05 then got no
    framing and its wrong angle and size were not reported, before paid keyframes."""
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_step45_consistency as consistency

    doc = {**_doc(), **change}
    if named:
        doc = place_names.named(doc, _rooms())
        assert sg.PLACE_NAMES in doc
    path, shot = consistency._staging_shot(doc, SHOT)
    assert path.startswith("sceneGraphs.") and shot["shot_id"] == SHOT
    facts = carry.shot_facts(doc, [SHOT], keyframe_fixes=True)
    assert [f["framing"] is not None for f in consistency.framing(doc, facts)] == [True]
    said = {"frames": [{"shot_id": SHOT, "visual_instruction": "Extreme wide shot, Dutch angle.", "start_state": "x"}]}
    codes = {f["code"] for f in consistency.after_storyboard(said, doc, facts, [])}
    assert {"STEP45_STORYBOARD_CAMERA_ANGLE", "STEP45_STORYBOARD_SHOT_SIZE"} <= codes
    assert consistency._staging_shot(doc, "S99_SH99") is None


def test_staging_looks_from_the_side_the_owner_chose():
    """S03_SH11: WORLD stood the camera inside the flat and STAGING looked from the corridor, in one request."""
    doc = _doc()
    shot = next(s for s in doc["sceneGraphs"]["SCENE_03"]["graph"]["scene"]["shots"] if s["shot_id"] == SHOT)
    shot["in_frame"] = [{"entity_id": "C_JUN", "screen": "center", "depth": "mid"}]
    from_inside = _staging({**doc, "viewpoints": {SHOT: {"stand": "zone_entry", "by": "owner:x", "at": "t"}}})
    from_outside = _staging({**doc, "viewpoints": {SHOT: {"stand": "zone_hallway", "by": "owner:x", "at": "t"}}})

    def through(text):
        return next(line for line in text.split("\n") if line.startswith("Through the "))

    assert "corridor" in through(from_inside) and "entryway" in through(from_outside)
    assert _staging({**doc, "viewpoints": {}}) == _staging(doc)


# --- the names reach the request, and every reader of the facts says the same -------------------------------------------


def _label_every_zone(direction):
    """The approved rooms of the keyframe's environment, every staging zone of theirs named by the record, and the
    Direction's shots bound to their place, as a real Direction's are."""
    from tests import test_rc4_fact_gate as env

    env._bind(direction)
    for room in env.PLACES["rooms"].values():
        for zone in room["pack"]["zones"]:
            zone["label"] = f"RECORD-NAME {zone['zoneId']}"


@pytest.mark.asyncio
async def test_the_keyframe_request_says_the_record_s_names(monkeypatch):
    from app.config import get_settings
    from tests import test_rc4_fact_gate as env

    monkeypatch.setattr(get_settings(), "rc3_step3_approver_uids", "owner-1")
    env._fake_places(monkeypatch)
    plain, *_ = await env._keyframe(monkeypatch, "S02_SH01", (env.SCENE_PACKAGE, None))
    named, _, result, *_ = await env._keyframe(
        monkeypatch, "S02_SH01", (env.SCENE_PACKAGE, None), lambda state: _label_every_zone(state.runs.direction))
    assert result["status"] == "completed", named.queue.failures
    (before, _), = plain.provider.requests
    (after, _), = named.provider.requests
    assert "RECORD-NAME" not in before.prompt and "RECORD-NAME zone_" in after.prompt
    assert sg.PLACE_NAMES not in named.runs.direction  # the stored Direction never carries them


def test_the_contract_compiled_from_the_stored_direction_is_the_keyframe_s(monkeypatch):
    """The keyframe compiles from the named document, a later check from the stored one: one set of facts."""
    from app.services import rc3_world_model as world_service
    from app.services import rc4_fact_gate as gate_service
    from app.services import rc4_render_contract as contract_service

    read = []

    def place_world(rooms, place_ids, heights=None):
        return {"rooms": rooms}

    def plan_only(doc, shot_id, record, handoff, aspect_ratio):
        read.append((doc.get(sg.PLACE_NAMES), handoff))
        raise LookupError("far enough")

    monkeypatch.setattr(gate_service, "place_world", place_world)
    monkeypatch.setattr(world_service, "plan_only", plan_only)
    doc, rooms = _doc(), _rooms()
    for given in (doc, place_names.named(doc, rooms)):
        with pytest.raises(LookupError):
            contract_service.compile_now(given, {}, {}, SHOT, built=None, rooms=rooms, keyframe_fixes=True)
    assert read[0] == read[1] and read[0][0]["SCENE_03"]["zone_entry"] == "inside the front door"


def test_an_already_named_document_and_one_with_nothing_to_name_come_back_as_they_are():
    named = place_names.named(_doc(), _rooms())
    assert place_names.named(named, _rooms(entry="another name")) is named  # named once, never over
    doc = _doc(direction={"shots": []})
    assert place_names.named(doc, _rooms()) is doc


def test_a_graph_with_no_scene_and_a_room_of_another_layout_give_no_name():
    doc = _doc()
    other = {"pack": {"frameId": "frm_b", "bindings": [], "zones": [
        {"zoneId": "zone_entry", "label": "another flat's door", "point": [1, 1]}]}}
    rooms = {"room_other": other, **_rooms()}
    expected = place_names.zone_names(doc, _rooms())
    assert expected and place_names.zone_names(doc, rooms) == expected
    first = copy.deepcopy(next(iter(doc["sceneGraphs"].values())))
    sg._scene(first["graph"]).pop("scene_id")
    doc["sceneGraphs"] = {"S0": None, "S1": first, **doc["sceneGraphs"]}
    assert place_names.zone_names(doc, rooms) == expected


def test_the_camera_check_finds_a_shot_of_a_document_with_names_at_its_stored_path():
    from app.core import rc3_step45_consistency as step45

    doc = _doc()
    named = place_names.named(doc, _rooms())
    shots = {s["shot_id"]: (key, k) for key, e in doc["sceneGraphs"].items() for k, s in
             enumerate(sg._scene(e["graph"])["shots"])}
    assert len(shots) > 1
    for shot_id, (key, k) in shots.items():
        for document in (doc, named):
            path, shot = step45._staging_shot(document, shot_id)
            assert path == f"sceneGraphs.{key}.graph.scene.shots[{k}]" and shot["shot_id"] == shot_id
    assert step45._staging_shot(named, "S99") is None and step45._staging_shot({}, SHOT) is None
    key = shots[SHOT][0]
    # an entry that failed, one that is empty, and one of another scene are never taken for the shot's own
    broken = {"X0": None, "X1": {**copy.deepcopy(doc["sceneGraphs"][key]), "error": "no"}, **doc["sceneGraphs"]}
    assert step45._staging_shot({**doc, "sceneGraphs": broken}, SHOT)[0].startswith(f"sceneGraphs.{key}.")
