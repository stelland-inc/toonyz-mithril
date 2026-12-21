"""Mutation follow-up 2026-12-17 (run-1, ``app/core/rc3_scene_graph.py``, diff scope since b1d878b24): the first frame's
cast and place, the graph a shot is read from (stale, failed and unknown graphs), STAGING's switches, and the place
records' names on a graph and on its stamped reader's copy.

Invented data only (P6): the scene fixture the CD-105 baseline uses, and hand-made states of two invented people.
Offline and $0.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_scene_graph as sg
from tests.test_cd105_handoff_off_baseline import SHOTS, _direction

FLAGS = ("continuity", "sheet_look", "first_frame", "split_place", "handoff", "partners")


@pytest.fixture(autouse=True)
def registered(monkeypatch):
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


# --- the first frame's cast and place (pure) -----------------------------------------------------------------------------


def _state(**extra):
    people = {"C_AYO": {"present": True, "zone": "z_inside"}, "C_BEX": {"present": True, "zone": "z_outside"}}
    for who, change in extra.items():
        people[who] = {**people.get(who, {"present": True}), **change}
    return {"characters": people}


ZONES = {"z_inside": {"description": "inside the study"}, "z_outside": {"description": "the landing outside"}}
BOTH = [{"entity_id": "C_AYO"}, {"entity_id": "C_BEX"}]


def _ids(items):
    return [i["entity_id"] for i in items]


@pytest.mark.parametrize("camera, expected", [
    ({"size": "CU", "toward": "C_AYO"}, ["C_AYO"]),  # a close-up of one of them: only that one
    ({"size": "ECU", "toward": "C_BEX"}, ["C_BEX"]),
    ({"size": "MS", "toward": "C_AYO"}, ["C_AYO", "C_BEX"]),  # not a close-up: everyone
    ({"size": "CU", "toward": "C_CAL"}, ["C_AYO", "C_BEX"]),  # a close-up of someone not in frame: everyone
    (None, ["C_AYO", "C_BEX"]),
])
def test_a_close_up_s_first_frame_shows_only_the_one_it_faces(camera, expected):
    shot = {"in_frame": copy.deepcopy(BOTH), **({"camera": camera} if camera else {})}
    assert _ids(sg.first_frame_cast(_state(), shot)) == expected


def test_the_shot_shows_the_first_in_frame_person_s_zone():
    shot = {"in_frame": [{"entity_id": "C_BEX"}, {"entity_id": "C_GHOST"}]}  # someone the state does not know: left out
    in_frame, shown, zone = sg._on_screen(_state(), shot, ZONES, False)
    assert (_ids(in_frame), shown, zone) == (["C_BEX"], ["z_outside"], "z_outside")


def test_a_person_with_no_zone_gives_the_scene_s_first_zone():
    state = _state(C_CAL={"zone": None})
    in_frame, shown, zone = sg._on_screen(state, {"in_frame": [{"entity_id": "C_CAL"}]}, ZONES, False)
    assert (_ids(in_frame), shown, zone) == (["C_CAL"], [], "z_inside")


def test_everyone_hidden_and_a_stand_that_is_neither_a_zone_nor_a_person_gives_the_scene_s_first_zone():
    state = _state(C_BEX={"unseenBehind": "door_landing"})
    shot = {"in_frame": [{"entity_id": "C_BEX"}], "camera": {"stand": "on the roof"}}
    assert sg._on_screen(state, shot, ZONES, True) == ([], [], "z_inside")
    shot["camera"]["stand"] = "z_outside"
    assert sg._on_screen(state, shot, ZONES, True)[2] == "z_outside"


def test_a_scene_with_no_zones_and_nobody_in_frame_shows_no_zone():
    assert sg._on_screen(_state(), {"in_frame": []}, {}, False) == ([], [], None)


# --- the graph a shot is read from ---------------------------------------------------------------------------------------


def _failed(doc, scene="SCENE_03"):
    doc["sceneGraphs"][scene]["error"] = "the staging model failed"
    return doc


def test_a_stale_failed_or_unknown_graph_gives_no_graph_and_no_staging():
    doc = _direction()
    assert sg._current_graph_with(doc, "S03_SH01") is not None and sg.staging_for_shot(doc, "S03_SH01", {})
    stale = {**_direction(), "directionDigest": "a later direction"}
    failed = _failed(_direction())
    for given, shot in ((stale, "S03_SH01"), (failed, "S03_SH01"), (doc, "S99_SH99")):
        assert sg._current_graph_with(given, shot) is None
        assert sg.staging_for_shot(given, shot, {}) is None
    assert sg.staging_for_shot(failed, "S02_SH01", {})  # another scene's graph is still read


def test_the_document_s_place_names_are_read_from_their_own_key():
    doc = {**_direction(), "placeZoneNames": {"SCENE_03": {"zone_entry": "just inside the blue door"}}}
    zones = sg._zones(sg._scene(sg._current_graph_with(doc, "S03_SH01")))
    assert zones["zone_entry"]["description"] == "just inside the blue door"
    assert "just inside the blue door" in sg.staging_for_shot(doc, "S03_SH01", {}, first_frame=True)


# --- STAGING's switches ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("shot_id", SHOTS)
def test_every_switch_is_off_unless_given(shot_id):
    doc = _direction()
    off = dict.fromkeys(FLAGS, False)
    assert sg.staging_for_shot(doc, shot_id, {}) == sg.staging_for_shot(doc, shot_id, {}, **off)
    assert sg.staging_for_shot(doc, shot_id, {}, first_frame=True, handoff=True) == sg.staging_for_shot(
        doc, shot_id, {}, **{**off, "first_frame": True, "handoff": True})


def test_each_switch_changes_some_shot_s_staging():
    """So the test above holds every default: each switch, on alone, changes at least one shot's block."""
    doc = _direction()
    for flag in FLAGS:
        base = {"first_frame": True, "handoff": True} if flag == "partners" else {}
        assert any(sg.staging_for_shot(doc, s, {}, **base) != sg.staging_for_shot(doc, s, {}, **base, **{flag: True})
                   for s in SHOTS), flag


def test_the_hand_off_and_partner_switches_are_passed_only_when_on():
    doc = _direction()
    assert sg.staging_for_shot(doc, "S03_SH08", {}, handoff=False) != sg.staging_for_shot(doc, "S03_SH08", {}, handoff=True)
    first = {"first_frame": True, "handoff": True}
    assert sg.staging_for_shot(doc, "S03_SH02", {}, **first, partners=False) != sg.staging_for_shot(
        doc, "S03_SH02", {}, **first, partners=True)


# --- the place records' names on a graph ---------------------------------------------------------------------------------


def _graph(stamp=True):
    graph = {"scene": {"scene_id": "SC_9", "geography": {"zones": [
        {"zone_id": "z_desk", "description": "by the desk"}, {"zone_id": "z_bed", "description": "by the bed"},
        {"zone_id": "z_door", "description": "at the study door"}]}}}
    if stamp:
        graph["stamp"] = {"version": 2, "reader": {"sceneId": "SC_9", "geo": {"boundary": None, "zones": {
            "z_desk": {"label": "by the desk", "anchors": []}, "z_bed": {"label": "by the bed"},
            "z_door": {"anchors": ["door_study"]}}}}}
    return graph


def _descriptions(graph):
    return {z: v["description"] for z, v in sg._zones(sg._scene(graph)).items()}


def test_a_name_renames_its_zone_and_the_stamped_reader_s_copy_of_it_only():
    graph = _graph()
    before = copy.deepcopy(graph)
    out = sg.with_place_names(graph, {"SC_9": {"z_desk": " at the writing desk "}})
    assert graph == before
    assert _descriptions(out) == {"z_desk": "at the writing desk", "z_bed": "by the bed", "z_door": "at the study door"}
    assert out["stamp"] == {"version": 2, "reader": {"sceneId": "SC_9", "geo": {"boundary": None, "zones": {
        "z_desk": {"label": "at the writing desk", "anchors": []}, "z_bed": {"label": "by the bed"},
        "z_door": {"anchors": ["door_study"]}}}}}


def test_a_stamped_zone_without_a_label_gets_none():
    out = sg.with_place_names(_graph(), {"SC_9": {"z_door": "in the study doorway"}})
    assert _descriptions(out)["z_door"] == "in the study doorway"
    assert out["stamp"]["reader"]["geo"]["zones"]["z_door"] == {"anchors": ["door_study"]}


def test_a_graph_with_no_stamp_is_renamed_and_stays_without_one():
    out = sg.with_place_names(_graph(stamp=False), {"SC_9": {"z_bed": "beside the bunk"}})
    assert _descriptions(out)["z_bed"] == "beside the bunk" and "stamp" not in out


@pytest.mark.parametrize("names", [
    None, "SC_9", {}, {"SC_8": {"z_desk": "elsewhere"}},
    {"SC_9": {"z_desk": "by the desk"}},  # the words it has already
    {"SC_9": {"z_desk": None}}, {"SC_9": {"z_desk": ""}}, {"SC_9": {"z_desk": "   "}},  # no name
    {"SC_9": {"z_attic": "in the attic"}},  # a zone the graph does not have
])
def test_names_that_change_nothing_give_the_graph_itself(names):
    graph = _graph()
    assert sg.with_place_names(graph, names) is graph
