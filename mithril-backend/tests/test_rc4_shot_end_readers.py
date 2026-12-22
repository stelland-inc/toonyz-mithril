"""The end of a shot, for the readers of the clip and of its length (2026-12-22).

In a stamped graph ``walk``'s ``states[i + 1]`` is the next shot's first frame, after what changes at the cut into it (a
reblock, another outfit after a skip, a door or a thing the approved words already have elsewhere in the first picture).
Five readers took it for the end of shot i: a clip was then told of a door that only moves in the next one. They walk only
up to their own shot (``rc3_scene_graph.up_to_shot``). Invented data only. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_duration
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.core import rc4_clip_story as cs
from tests.test_cd105_handoff_off_baseline import _direction

DOOR, MINA, JUN, PHONE = "door_front", "C_MINA", "C_JUN", "prop_phone"
OPEN = {"verb": "open", "actor": MINA, "target": DOOR, "to": "open", "source_refs": ["P0084"]}
RECORD = {"rooms": [{"roomId": "flat", "label": "flat"}, {"roomId": "hall", "label": "hall"}], "openings": [{
    "openingId": DOOR, "kind": "door", "label": "Front Door", "rooms": ["flat", "hall"], "span": [[1.0, 0.0], [2.0, 0.0]],
    "height": 2.1, "hinge": [2.0, 0.0], "swingInto": "flat", "look": "pale wooden door"}]}
CAMERA = {"room": "flat", "x": 1.5, "y": 3.0, "z": 1.5, "yaw": 180.0, "hfov": 60.0, "pitch": 0.0}


@pytest.fixture(autouse=True)
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


def _doc(shots, *, door=None, acting=()):
    """``shots``: shot ID to what is put in place of its fields; ``door``: where scene 3 has its door at the start."""
    doc = _direction()
    for scene in ("SCENE_02", "SCENE_03"):
        graph = doc["sceneGraphs"][scene]["graph"]
        for shot in graph["scene"]["shots"]:
            shot.update(copy.deepcopy(shots.get(shot["shot_id"]) or {}))
    if door:
        doc["sceneGraphs"]["SCENE_03"]["graph"]["stamp"]["reader"]["entry"]["openings"][DOOR]["position"] = door
    for shot in doc["direction"]["shots"]:
        shot.update(entry_state="She waits.", acting=[{"actor_ref": MINA, "beat_id": "B1", "instruction": x} for x in acting])
    return doc


def _states(doc, shot_id):
    """``(start, next first frame, true end)`` of a shot, the last one from the engine's own ``_shot_end_state``."""
    graph = sg._current_graph_with(doc, shot_id)
    index = [s["shot_id"] for s in graph["scene"]["shots"]].index(shot_id)
    states = sg.walk(graph)[0]
    return states[index], states[index + 1], v2.project_v1(v2._shot_end_state(graph, index), v2.reader_context(graph)["geo"])


@pytest.mark.parametrize("at_cut", [{"events": [{**OPEN, "at_cut": True}]}, {"events": [OPEN], "door_at_start": {DOOR: "ajar"}}])
def test_a_door_the_next_shot_opens_with_does_not_open_in_this_one(at_cut):
    doc = _doc({"S03_SH08": at_cut})
    start, following, end = _states(doc, "S03_SH07")
    assert (start["openings"][DOOR], end["openings"][DOOR]) == ("ajar", "closed") and following["openings"][DOOR] != "closed"
    assert any("it only closes" in line for line in cs.doors_move(doc, "S03_SH07"))
    fact, = cs.door_facts(doc, "S03_SH07", RECORD, CAMERA)
    assert (fact["state"], fact["way"], fact["gap"]) == ("ajar", "closes", False)


def test_nothing_is_said_of_a_door_or_of_what_is_behind_it_while_it_stays_shut():
    doc = _doc({"S03_SH02": {"events": [{**OPEN, "at_cut": True}]}}, door="closed")
    assert [s["openings"][DOOR] for s in _states(doc, "S03_SH01")] == ["closed", "open", "closed"]
    assert cs.doors_move(doc, "S03_SH01") == []
    assert cs.door_facts(doc, "S03_SH01", RECORD, CAMERA)[0]["way"] is None
    assert "Beyond" not in cs.place_stays(doc, "S03_SH01", RECORD, CAMERA)
    assert "Beyond" in cs.place_stays(doc, "S03_SH02", RECORD, CAMERA)  # there it does stand open


def test_somebody_put_elsewhere_at_the_next_cut_did_not_go_through_this_shot_s_door():
    doc = _doc({"S02_SH01": {"events": [{**OPEN, "source_refs": ["P0036"]}]}})
    start, following, end = _states(doc, "S02_SH01")
    assert cs._passes(start, following) and not cs._passes(start, end)  # the skip moves her from the bed to the door
    assert any(cs.ONE_WAY in line for line in cs.doors_move(doc, "S02_SH01"))


def test_a_thing_taken_out_in_this_shot_is_found_when_the_next_one_has_it_lying_there():
    doc = _doc({"S03_SH07": {"laid_at_start": [PHONE]}}, acting=["Pulls the phone out of her pocket."])
    start, following, end = _states(doc, "S03_SH06")
    assert [(s["props"][PHONE]["holder"], s["props"][PHONE]["carry"]) for s in (start, following, end)] == [
        (MINA, "pocket"), (None, None), (MINA, "hand")]
    assert [i["id"] for i in cs.brought_out(doc, "S03_SH06", {PHONE: "phone"})] == [PHONE]


def test_a_shot_nothing_is_done_in_stays_one_when_somebody_is_turned_at_the_next_cut():
    turned = {"verb": "reblock", "reason": "cut_new_setup", "characters": [{"entity_id": MINA, "facing": "window"}]}
    shots = _direction()["sceneGraphs"]["SCENE_03"]["graph"]["scene"]["shots"]
    doc = _doc({"S03_SH06": {"events": [turned, *shots[5]["events"]]}})
    start, following, end = _states(doc, "S03_SH05")
    assert (start["characters"][MINA]["facing"], following["characters"][MINA]["facing"]) == (DOOR, "window")
    assert end["characters"][MINA]["facing"] == DOOR
    assert not rc3_duration.something_happens(doc, "S03_SH05") and rc3_duration.something_happens(doc, "S03_SH06")


def test_the_cut_graph_ends_where_the_engine_ends_the_shot_and_changes_nothing_before_it():
    doc = _doc({"S03_SH08": {"events": [{**OPEN, "at_cut": True}]}})
    before = copy.deepcopy(doc)
    for entry in doc["sceneGraphs"].values():
        graph = entry["graph"]
        whole = sg.walk(graph)[0]
        for index, shot in enumerate(graph["scene"]["shots"]):
            states = sg.walk(sg.up_to_shot(graph, index))[0]
            assert states[:-1] == whole[:index + 1] and len(states) == index + 2
            assert states[-1] == _states(doc, shot["shot_id"])[2]
    assert doc == before


def test_an_unstamped_graph_ends_its_shots_as_before():
    from tests.test_rc3_staging import open_door, staging_reply

    graph = staging_reply("SC1", ("SH1", "SH2"), events={"SH1": [open_door()]})
    whole = sg.walk(graph)[0]
    assert [sg.walk(sg.up_to_shot(graph, i))[0] for i in (0, 1)] == [whole[:2], whole]
