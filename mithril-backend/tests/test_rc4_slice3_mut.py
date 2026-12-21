"""Slice 3 phase end (2026-12-12): behaviour tests for the logic mutants that survived the phase-end mutation run on the
lines Slice 3 changed (``docs/audit/slice3-direction-facts-2026-12-11/phase-end/phase-line-survivors.txt``).

Each test pins one behaviour of the real functions; most drive them on small hand-made records, the rest reuse the
neutral scene of ``tests.test_rc4_fact_gate`` / ``tests.test_rc4_slice3_direction_facts`` (Mina's flat, Jun in the
hallway). Every name, place and text is invented (P6). Offline and $0: no provider is called.
"""

from __future__ import annotations

import copy
import json
import logging

import pytest
from fastapi import HTTPException

from app.core import rc4_direction_facts as dfacts
from app.core import rc4_fact_gate as g
from tests import test_rc3_direction_handler as direction_handler
from tests import test_rc4_slice3_direction_facts as slice3
from tests.test_rc4_fact_gate import SCENE_PACKAGE, use_places
from tests.test_rc4_slice3_direction_facts import (
    SH07,
    _ApprovalService,
    _fake_reads,
    _scene,
    _set,
    _with_viewpoint,
)


@pytest.fixture
def registered(monkeypatch):
    """``tests.test_rc4_slice3_direction_facts.registered``: the v2 readers, the approver, the switch, the places."""
    slice3.registered.__wrapped__(monkeypatch)


@pytest.fixture
def env(monkeypatch):
    """The direction worker's fakes (``tests.test_rc3_direction_handler.env``)."""
    return direction_handler.env.__wrapped__(monkeypatch)


# --- small hand-made records ----------------------------------------------------------------------------------------------


def _doc(**shot_fields) -> dict:
    """A Direction with one shot ``S1`` bound to the place ``BG:R``."""
    return {"direction": {"shots": [{"shot_id": "S1", "scene_id": "SC1", "asset_ids": ["BG:R"], **shot_fields}]}}


def _door(opening_id="door_a", label="front door", design="d_door_a", material="pale wood", **extra) -> tuple:
    opening = {"openingId": opening_id, "objectId": f"obj_{opening_id}", "kind": "door", "label": label, **extra}
    obj = {"objectId": f"obj_{opening_id}", "designId": design}
    des = {"designId": design, "name": label or "door", "category": "structural", "material": material,
           "colour": "light brown"}
    return opening, obj, des


def _rooms(openings=(), objects=(), designs=(), asset="BG:R", key="room_r", **pack) -> dict:
    return {key: {"state": "approved", "name": {"en": "The studio"},
                  "pack": {"bindings": [{"assetId": asset}], "openings": list(openings), "objects": list(objects),
                           "designs": list(designs), **pack}}}


def _one_door(**kw) -> dict:
    opening, obj, des = _door(**kw)
    return _rooms([opening], [obj], [des])


def _codes(found) -> list:
    return [(f["code"], f["step"]) for f in found]


# --- first moment: who starts the shot ---------------------------------------------------------------------------------------


def test_a_staging_cue_that_is_no_text_is_ignored():
    """L115 ifs_true: only string cues are read (a ``None`` cue never reaches the join)."""
    shot = {"shot_id": "S1", "entry_state": "Mina in bed, eyes open."}
    assert [c["id"] for c in dfacts.performed(shot, None, [None, 3, "wakes up gasping"])] == ["waking"]


def test_the_first_moment_message_names_the_step_that_wrote_the_start():
    """L152: the Direction's start is said of the Direction, 05's of the storyboard."""
    shot = {"shot_id": "S1", "entry_state": "Mina in bed, eyes wide open.", "purpose": "Mina wakes from the dream."}
    step4 = dfacts.first_moment(shot, "S1")
    assert step4[0]["step"] == "step4" and step4[0]["message"].startswith("The Direction starts S1")
    calm = {**shot, "entry_state": "Mina asleep in bed."}
    step5 = dfacts.first_moment(calm, "S1", frame={"start_state": "Mina lies in bed, eyes open."})
    assert _codes(step5) == [(g.FIRST_MOMENT, "step5")]
    assert step5[0]["message"].startswith("The storyboard (05) starts S1")


# --- the place pack's doors ----------------------------------------------------------------------------------------------------


def test_only_a_door_of_the_pack_with_an_approved_material_is_a_door():
    """L184, L185, L187, L188: entries that are no records are skipped; a window is no door."""
    door, door_obj, door_design = _door()
    window = {"openingId": "win", "objectId": "obj_win", "kind": "window", "label": "window"}
    rooms = _rooms([door, window, "junk"], [door_obj, {"objectId": "obj_win", "designId": "d_win"}, "junk"],
                   [door_design, {"designId": "d_win", "name": "window", "material": "glass"}, "junk"])
    found = dfacts._pack_doors(rooms, ["room_r"])
    assert [(d["openingId"], d["materials"]) for d in found] == [("door_a", {"wood"})]


def test_a_steel_door_names_the_one_approved_door_and_both_sources():
    """L226, L227, L228, L234: one labelled door is named; the Direction's words are the Direction's."""
    found = dfacts.pack_door_conflicts(_doc(composition="A steel door."), "S1", _one_door())
    assert _codes(found) == [(g.DOOR_CONFLICT, "step4")]
    assert found[0]["message"].startswith("The Direction makes the front door of S1 metal")
    assert [f["source"] for f in found[0]["fields"]] == ["direction", "place_pack"]


def test_a_door_without_a_label_is_the_door():
    """L227 test_true: no label, no 'the None'."""
    found = dfacts.pack_door_conflicts(_doc(composition="A steel door."), "S1", _one_door(label=None))
    assert "makes the door of S1" in found[0]["message"] and "None" not in found[0]["message"]


def test_two_approved_doors_are_never_guessed_between():
    """L226 test_true and cmp, L227 And swapped: with two doors the message names neither."""
    a, a_obj, a_design = _door()
    b, b_obj, b_design = _door("door_b", "back door", "d_door_b", "oak")
    found = dfacts.pack_door_conflicts(_doc(composition="A steel door."), "S1",
                                       _rooms([a, b], [a_obj, b_obj], [a_design, b_design]))
    assert len(found) == 1 and "makes the door of S1" in found[0]["message"]
    assert "front door" not in found[0]["message"] and "back door" not in found[0]["message"]


def test_05_s_steel_door_is_the_storyboard_s_and_its_words_are_the_storyboard_s():
    """L228, L234: a step 5 finding is said of 05, and its own field is the storyboard's."""
    found = dfacts.pack_door_conflicts(_doc(composition="A pale wooden door."), "S1", _one_door(),
                                       frame={"start_state": "A steel door stands shut."})
    assert _codes(found) == [(g.DOOR_CONFLICT, "step5")]
    assert found[0]["message"].startswith("The storyboard (05) makes the front door")
    assert [f["source"] for f in found[0]["fields"]] == ["storyboard", "place_pack"]


def test_no_direction_record_is_no_door_conflict_and_no_object_conflict():
    """L207, L274: a missing Direction is read as an empty one."""
    assert dfacts.pack_door_conflicts(None, "S1", _one_door()) == []
    assert dfacts.object_conflicts(None, "S1", _one_door()) == []


def test_an_acting_line_that_is_no_record_is_skipped():
    """L215: the door check reads only acting records."""
    doc = _doc(acting=["junk", {"instruction": "He kicks the steel door."}])
    found = dfacts.pack_door_conflicts(doc, "S1", _one_door())
    assert [f["path"] for f in found[0]["fields"] if f["source"] == "direction"] == ["direction.acting[1]"]


# --- the place pack's objects --------------------------------------------------------------------------------------------------


def test_a_material_word_inside_another_word_or_no_word_before_the_name_is_none():
    """L252, L253, L255, L256."""
    assert dfacts._material_before("steeldesk", "desk") == []
    assert dfacts._material_before("desk by the window", "desk") == []
    assert dfacts._material_before("(desk", "desk") == []
    assert dfacts._material_before("a steel desk", "desk") == [("metal", "steel desk")]


def _object_rooms() -> dict:
    door, door_obj, door_design = _door(material="wood")
    objects = [door_obj, {"objectId": "obj_desk", "designId": "d_desk"}, {"objectId": "obj_rug", "designId": "d_rug"},
               {"objectId": "obj_x", "designId": "d_x"}, "junk"]
    designs = [door_design,
               {"designId": "d_desk", "name": "desk", "category": "furniture", "material": "oak"},
               {"designId": "d_lamp", "name": "lamp", "category": "furniture", "material": "steel"},  # not placed
               {"designId": "d_rug", "name": "rug", "category": "furniture", "material": None},
               {"designId": "d_x", "name": "x", "category": "furniture", "material": "wood"},  # a one-letter name
               "junk"]
    return _rooms([door, "junk"], objects, designs)


@pytest.mark.parametrize("text", [
    "A steel front door.",  # L285, L286: a door is the door check's, never an object's
    "A glass lamp.",  # L289, L290: a design placed nowhere in the place
    "A steel rug.",  # L293, L294: no approved material, nothing to contradict
    "A steel x.",  # L293: a one-letter name is never matched
    "A wood desk.",  # L298: the approved material is no conflict
])
def test_what_is_no_object_conflict(text):
    assert dfacts.object_conflicts(_doc(composition=text), "S1", _object_rooms()) == []


def test_an_object_conflict_is_said_once_per_step_and_names_the_step():
    """L301 (one finding for two fields of one step), L302 (the storyboard's own words)."""
    doc = _doc(composition="A steel desk.", focus="The steel desk again.")
    found = dfacts.object_conflicts(doc, "S1", _object_rooms())
    assert [(f["code"], f["step"], f["subject"]) for f in found] == [(g.OBJECT_CONFLICT, "step4", "S1:d_desk")]
    assert found[0]["message"].startswith("The Direction makes the desk")
    later = dfacts.object_conflicts(_doc(composition="The desk."), "S1", _object_rooms(),
                                    frame={"start_state": "A steel desk."})
    assert _codes(later) == [(g.OBJECT_CONFLICT, "step5")]
    assert later[0]["message"].startswith("The storyboard (05) makes the desk")


# --- the viewpoint ---------------------------------------------------------------------------------------------------------------


def test_the_missing_viewpoint_lists_each_side_with_its_people():
    """L324: a side with people names them; one without a label is 'one side'; a side with nobody has no list."""
    view = {"needed": True, "candidates": [{"label": "the kitchen", "people": ["Ana"]}, {"label": None, "people": []},
                                           {"label": "the porch"}]}
    found = dfacts.viewpoint_findings("S1", view)
    assert "Choose where the camera stands: the kitchen (with Ana); one side; the porch." in found[0]["message"]


VIEW = {"declared": None, "side": "zone_in", "present": [
    {"entityId": "C_A", "name": "Ana", "zone": "zone_in", "label": "the kitchen"},
    {"entityId": "C_B", "name": "Ben", "zone": "zone_out", "label": "the porch"}]}
PACKAGE_KO = {"lookup": {"C_B": {"approved": True, "recordKey": "chr_b"}},
              "entries": {"chr_b": {"display": {"ko": "박서준"}}}}


def test_the_person_names_are_the_staging_s_and_the_record_s_korean_names():
    """L350, L351: the record's Korean names count too; an empty name is no name."""
    view = {"present": [*VIEW["present"], {"entityId": "C_Z", "name": " "}]}
    assert dfacts._person_names(view, PACKAGE_KO) == {"Ana": "C_A", "Ben": "C_B", "박서준": "C_B", "서준": "C_B"}


@pytest.mark.parametrize("text, conflict", [
    ("서준의 시점으로 문을 본다.", True),  # L350: a given name of the approved record
    ("The POV of Ben, through the gap.", True),  # L379: the second form's name
    ("Ana's point of view, toward the porch.", False),  # L383, L384: on the camera's side
    ("Zara's point of view.", False),  # L383 test_false: nobody present by that name
])
def test_a_point_of_view_conflicts_only_with_a_present_person_on_the_other_side(text, conflict):
    found = dfacts.pov_conflicts(_doc(composition=text), "S1", VIEW, PACKAGE_KO)
    assert bool(found) is conflict
    if conflict:
        assert found[0]["code"] == g.VIEWPOINT_CONFLICT and "Ben's place (the porch)" in found[0]["message"]  # L389


def test_the_staging_side_is_labelled_by_whoever_there_has_a_label():
    """L358: the first label found among the people on the camera's side."""
    view = {"side": "zone_in", "present": [{"entityId": "C_A", "name": "Ana", "zone": "zone_in", "label": None},
                                          {"entityId": "C_C", "name": "Cleo", "zone": "zone_in", "label": "the kitchen"},
                                          {"entityId": "C_B", "name": "Ben", "zone": "zone_out", "label": "the porch"}]}
    side = dfacts._side(view)
    assert side["label"] == "the kitchen" and side["people"] == ["Ana", "Cleo"]


# --- shot_findings ------------------------------------------------------------------------------------------------------------


def _bare(doc, **kw):
    args = {"spec": None, "facts": None, "package": None, "sources": None, "rooms": None}
    args.update(kw)
    return dfacts.shot_findings(doc, "S1", **args)


def test_no_direction_no_graph_no_package_are_two_unreadable_sources():
    """L405, L407, L408, L421."""
    assert [(f["code"], f["subject"]) for f in _bare(None)] == [(g.SOURCE_UNAVAILABLE, g.NO_GRAPH),
                                                                 (g.SOURCE_UNAVAILABLE, g.NO_PACKAGE)]


def test_a_shot_without_its_staged_facts_has_no_graph_whatever_its_spec():
    """L407 Or swapped: a spec without facts is still no staged scene."""
    found = _bare(_doc(), spec={"visibleCast": []}, facts=None, package={"lookup": {}})
    assert [(f["code"], f["subject"]) for f in found] == [(g.SOURCE_UNAVAILABLE, g.NO_GRAPH)]


def test_the_door_findings_passed_in_are_kept_and_a_pack_door_already_held_is_not_said_twice():
    """L425, L427, L428."""
    note = g._finding(g.DOOR_CONFLICT, "step4", "S1:door", "CD-109's door finding.")
    doc = _doc(composition="A steel door.")
    kept = _bare(doc, package={"lookup": {}}, rooms=_one_door(), door=[note])
    assert [f for f in kept if f["code"] == g.DOOR_CONFLICT] == [note]
    alone = _bare(doc, package={"lookup": {}}, rooms=_one_door())  # no door findings passed: the pack's own
    assert [f["subject"] for f in alone if f["code"] == g.DOOR_CONFLICT] == ["S1:door_material"]


def test_with_the_package_no_package_finding_and_without_it_no_people_read(registered):
    """L412, L421 on the real scene: the package's checks run only with a package."""
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_shot_spec

    doc = _with_viewpoint(_scene(), "C_MINA")
    spec = rc3_shot_spec.build(doc, "S02_SH01", set())
    facts = carry.facts_for_shot(doc, "S02_SH01", partners=True, viewpoint=True)
    rooms = use_places(doc)
    with_package = dfacts.shot_findings(doc, "S02_SH01", spec=spec, facts=facts, package=SCENE_PACKAGE,
                                        sources=doc["assetSources"], rooms=rooms, door=[])
    assert g.NO_PACKAGE not in {f["subject"] for f in with_package}
    without = dfacts.shot_findings(doc, "S02_SH01", spec=spec, facts=facts, package=None,
                                   sources=doc["assetSources"], rooms=rooms, door=[])
    assert [(f["code"], f["subject"]) for f in without if f["level"] == g.HOLD] == [
        (g.SOURCE_UNAVAILABLE, g.NO_PACKAGE)]


# --- checkable ----------------------------------------------------------------------------------------------------------------


def test_checkable_reads_only_a_staged_edited_direction_as_stale():
    """L440, L441."""
    assert dfacts.checkable(None) == ({}, False)
    unstaged = {"sceneGraphDigest": "a", "directionDigest": "b"}
    assert dfacts.checkable(unstaged) == (unstaged, False)
    undigested = {"sceneGraphs": {"SC1": {}}, "sceneGraphDigest": "a", "directionDigest": None}
    assert dfacts.checkable(undigested) == (undigested, False)
    current = {"sceneGraphs": {"SC1": {}}, "sceneGraphDigest": "a", "directionDigest": "a"}
    assert dfacts.checkable(current) == (current, False)
    edited = {"sceneGraphs": {"SC1": {}}, "sceneGraphDigest": "a", "directionDigest": "b"}
    assert dfacts.checkable(edited) == ({**edited, "sceneGraphDigest": "b"}, True)


# --- what Direction is told --------------------------------------------------------------------------------------------------


def test_a_design_s_words():
    """L478, L480, L482."""
    assert dfacts._design_words({"designId": "d_desk", "name": "desk", "material": "oak", "colour": "dark",
                                 "look": "worn top"}) == "dark oak desk (worn top)"
    assert dfacts._design_words({"designId": "d_desk", "material": "oak"}) == "oak d_desk"
    assert dfacts._design_words({"name": "desk", "colour": None, "material": ""}) == "desk"


@pytest.mark.parametrize("value, words", [
    ({"value": "The studio"}, "The studio"),  # L487
    ({"value": {"ko": "작업실", "en": "The studio"}}, "작업실 / The studio"),
    ({"ko": "작업실", "en": "The studio"}, "작업실 / The studio"),  # L489
    ({"en": "The studio"}, "The studio"),  # L490: one language only
    ({"ko": "Studio", "en": "Studio"}, "Studio"),
    ({}, None),  # L491
    ("  The studio ", "The studio"),  # L492
    ("   ", None),
    (None, None),
])
def test_a_record_value_as_words(value, words):
    assert dfacts._words_of(value) == words


def test_the_place_facts_are_words_of_the_approved_pack_only():
    """L501, L502, L505, L506, L509, L511, L513, L515, L516, L518, L519."""
    door, door_obj, door_design = _door(swingInto="here", leadsTo="room_hall")
    back, back_obj, back_design = _door("door_b", "back door", "d_door_b", "oak", swingInto="room_yard")
    side, side_obj, side_design = _door("door_c", "side door", "d_door_c", "steel")  # no swing said
    arch = {"openingId": "arch", "kind": "doorway", "label": "archway", "swingInto": "here"}  # no leaf, no design
    rooms = _rooms([door, back, side, arch, "junk"], [door_obj, back_obj, side_obj, "junk"],
                   [door_design, back_design, side_design, {"designId": "d_desk", "name": "desk",
                                                            "category": "furniture", "material": "oak"}, "junk"],
                   bindings=[{"assetId": "BG:R"}, {"assetId": None}, {"x": 1}, "junk"])
    place = dfacts.place_facts(rooms)[0]
    assert place["name"] == "The studio" and place["backgrounds"] == ["BG:R"]
    assert place["doorways"] == [
        {"label": "front door", "kind": "door", "design": "light brown pale wood front door", "opens": "into this room",
         "leadsTo": "room_hall"},
        {"label": "back door", "kind": "door", "design": "light brown oak back door", "opens": "away from this room"},
        {"label": "side door", "kind": "door", "design": "light brown steel side door"},
        {"label": "archway", "kind": "doorway"}]
    assert place["objects"] == ["oak desk"]  # structural designs (the doors) are doorways, not objects


def _fake_looks(monkeypatch, by_scene):
    from app.core import rc4_approved_look as looks_core

    asked = []

    def looks_of(package, ids, scene_id, hidden):
        asked.append((scene_id, list(ids)))
        return ({i: look for i, look in by_scene.get(scene_id, {}).items() if i in ids}, [], [])

    monkeypatch.setattr(looks_core, "looks_of", looks_of)
    return asked


def test_the_people_facts_are_each_scene_s_approved_looks(monkeypatch):
    """L529, L530, L531, L533, L535, L537, L538, L539."""
    asked = _fake_looks(monkeypatch, {
        "SC1": {"C_A": {"parts": {"outfit": "grey hoodie"}}, "C_B": {"parts": {}}},  # C_B: nothing to say
        "SC2": {}})
    package = {"lookup": {"C_A": {"approved": True}, "C_B": {"approved": True}, "C_C": {"approved": False},
                          "C_D": "junk"},
               "scenes": {"SC2": {}, "SC1": {}}}
    assert dfacts.people_facts(package) == [
        {"scene_id": "SC1", "people": [{"ids": ["C_A"], "look": "wearing grey hoodie"}]}]
    assert asked == [("SC1", ["C_A", "C_B"]), ("SC2", ["C_A", "C_B"])]
    assert dfacts.people_facts(None) == [] and dfacts.people_facts({}) == []


# --- the reads (app.services.rc4_fact_gate) ----------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_failed_place_read_for_the_check_is_logged(monkeypatch, caplog):
    """L40: the failed read is recorded (and the check fails, as the M4 test shows)."""
    from app.services import rc4_fact_gate as service

    async def package(runs, project_id, run_id):
        return SCENE_PACKAGE, None

    async def places(project_id, strict=False):
        raise RuntimeError("store down")

    monkeypatch.setattr(service, "package", package)
    monkeypatch.setattr(service, "approved_places", places)
    with caplog.at_level(logging.WARNING, logger=service.logger.name):
        reads = await service.check_reads(None, "p1", "r1")
    assert reads["reads_failed"] is True and reads["rooms"] == {}
    assert "could not be read for the check" in caplog.text


@pytest.mark.asyncio
async def test_an_unreadable_place_store_raises_only_for_a_strict_read(monkeypatch):
    """L65: ``strict`` tells the caller; otherwise no place is approved."""
    from app.services import firestore
    from app.services import rc4_fact_gate as service

    def broken():
        raise RuntimeError("store down")

    monkeypatch.setattr(firestore, "get_db", broken)
    assert await service.approved_places("p1") == {}
    with pytest.raises(RuntimeError):
        await service.approved_places("p1", strict=True)


def _graph_with(monkeypatch, shots):
    from app.core import rc3_scene_graph as sg

    monkeypatch.setattr(sg, "_current_graph_with", lambda doc, shot_id: {"scene": {"shots": shots}})


def test_the_cues_are_the_shot_s_own_nuance_cues(monkeypatch):
    """L126 to L134: the shot's own performances, string cues of step records only."""
    from app.services import rc4_fact_gate as service

    _graph_with(monkeypatch, [
        {"shot_id": "S0", "performances": [{"nuance_path": [{"cue": "falls asleep"}]}]},
        {"shot_id": "S1", "performances": ["junk", {"nuance_path": [{"cue": "wakes with a start"}, {"cue": 5}, "junk"]},
                                           {"nuance_path": None}, {"nuance_path": [{"cue": "sits up"}]}]}])
    assert service._cues({}, "S1") == ["wakes with a start", "sits up"]
    assert service._cues({}, "S9") == []


def test_no_graph_or_an_unreadable_graph_is_no_cue(monkeypatch):
    """L126 test_false and L128: no cue is an empty list, never None."""
    from app.core import rc3_scene_graph as sg
    from app.services import rc4_fact_gate as service

    monkeypatch.setattr(sg, "_current_graph_with", lambda doc, shot_id: None)
    assert service._cues({}, "S1") == []

    def broken(doc, shot_id):
        raise sg.StampedGraphError("unreadable")

    monkeypatch.setattr(sg, "_current_graph_with", broken)
    assert service._cues({}, "S1") == []


def _facts(doc, **kw):
    from app.services import rc4_fact_gate as service

    args = {"built": SCENE_PACKAGE, "refused": None, "rooms": use_places(doc), "keyframe_fixes": True}
    args.update(kw)
    return service.direction_facts(doc, **args)


def test_the_check_reads_only_the_shots_that_have_an_id(registered):
    """L149, L150."""
    doc = _with_viewpoint(_scene(), "C_MINA")
    ids = [s["shot_id"] for s in doc["direction"]["shots"]]
    doc["direction"]["shots"] += ["junk", {"scene_id": "S02"}]
    record = _facts(doc)
    assert list(record["shots"]) == ids and "failed" not in record


def test_cd109_s_door_check_runs_only_for_a_shot_whose_scene_was_read(monkeypatch, registered, caplog):
    """L163, L165: the door finding reaches every readable shot; a shot whose scene could not be read (S02_SH01), or
    that has no staged facts (S02_SH02: an unstamped graph), is only unreadable."""
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_shot_spec
    from app.services import rc4_fact_gate as service

    real_build, real_facts = rc3_shot_spec.build, carry.facts_for_shot

    def build(doc, shot_id, hidden):
        if shot_id == "S02_SH01":
            raise RuntimeError("unreadable scene")
        return real_build(doc, shot_id, hidden)

    monkeypatch.setattr(rc3_shot_spec, "build", build)
    monkeypatch.setattr(carry, "facts_for_shot",
                        lambda doc, shot_id, **kw: None if shot_id == "S02_SH02" else real_facts(doc, shot_id, **kw))
    monkeypatch.setattr(g, "door_conflicts", lambda doc, shot_id, frame, fixes: [
        g._finding(g.DOOR_CONFLICT, "step4", f"{shot_id}:cd109", "CD-109's door finding.")])
    doc = _with_viewpoint(_scene(), "C_MINA")
    with caplog.at_level(logging.WARNING, logger=service.logger.name):
        record = _facts(doc)
    subjects = {s: {f["subject"] for f in v["findings"]} for s, v in record["shots"].items()}
    for unread in ("S02_SH01", "S02_SH02"):
        assert f"{unread}:cd109" not in subjects[unread] and g.NO_GRAPH in subjects[unread]
    assert all(f"{s}:cd109" in found for s, found in subjects.items() if s not in ("S02_SH01", "S02_SH02"))
    assert "the staged scene of S02_SH01 could not be read" in caplog.text


def test_only_shots_with_nothing_unplanned_are_planned(monkeypatch, registered):
    """L169: a shot held for its place, its scene or its camera side is not planned; every other one is."""
    from app.services import rc4_fact_gate as service

    planned = []
    monkeypatch.setattr(service, "plan_shots",
                        lambda doc, rooms, built, ids, **kw: planned.extend(ids) or {})
    record = _facts(_scene())
    expected = [s for s, v in record["shots"].items()
                if not {f["code"] for f in v["findings"]} & service._NOT_PLANNED]
    assert planned == expected and 0 < len(expected) < len(record["shots"])
    assert SH07 not in planned  # its camera side is not decided


def test_the_package_s_refusal_and_staleness_are_recorded_only_when_true(registered):
    """L174, L176."""
    doc = _with_viewpoint(_scene(), "C_MINA")
    record = _facts(doc)
    assert "packageRefused" not in record and "stagingStale" not in record
    refused = _facts(doc, built=None, refused="NOT_OPTED_IN")
    assert refused["packageRefused"] == "NOT_OPTED_IN"


def test_a_check_that_fails_is_logged_and_holds_every_shot(monkeypatch, registered, caplog):
    """L180, L184: every shot of the Direction (or '*' when it has none) holds."""
    from app.services import rc4_fact_gate as service

    monkeypatch.setattr(service, "plan_shots", lambda *a, **k: 1 / 0)
    doc = _scene()
    with caplog.at_level(logging.WARNING, logger=service.logger.name):
        record = _facts(doc)
    assert record["failed"] is True and list(record["shots"]) == [s["shot_id"] for s in doc["direction"]["shots"]]
    assert "the Direction's fact check failed" in caplog.text
    empty = _facts({**doc, "direction": {"shots": []}})
    assert empty["failed"] is True and list(empty["shots"]) == ["*"]


def test_the_check_reads_inside_s2a_s_context_primed_with_the_direction(monkeypatch, registered):
    """L155: with the request fixes on, the scene is read with the Direction it checks primed."""
    from app.config import get_settings
    from app.core import rc3_shot_spec
    from app.core import rc3_step5_request_fixes as fixes

    for name in (fixes.SWITCH, "rc3_step45_consistency_enabled", "rc3_handoff_carry_enabled",
                 "rc3_scene_graph_enabled"):
        monkeypatch.setattr(get_settings(), name, True)
    seen = []
    real_build = rc3_shot_spec.build

    def build(doc, shot_id, hidden):
        seen.append((fixes.ACTIVE.get() or {}).get(fixes._DIRECTION))
        return real_build(doc, shot_id, hidden)

    monkeypatch.setattr(rc3_shot_spec, "build", build)
    doc = _with_viewpoint(_scene(), "C_MINA")
    _facts(doc)
    assert seen and all(d is doc for d in seen)


# --- the worker: what 03 and its editor are told, and the check stored after them --------------------------------------------


FACTS = {"places": [{"place": "room_r", "name": "The studio", "backgrounds": ["BG:R"], "doorways": [], "objects": []}],
         "people_by_scene": []}


@pytest.mark.asyncio
async def test_the_approved_facts_are_read_as_the_gate_reads_them(monkeypatch, caplog):
    """L953, L955."""
    from app.services import rc4_fact_gate as service
    from app.workers.handlers import rc3_direction_generation as handler

    reads = {"built": None, "refused": "NOT_OPTED_IN", "rooms": _one_door(), "reads_failed": False}

    async def check_reads(runs, project_id, run_id):
        return dict(reads)

    monkeypatch.setattr(service, "check_reads", check_reads)
    told = await handler._approved_facts(None, "p1", "r1")
    assert [p["place"] for p in told["places"]] == ["room_r"]
    reads["reads_failed"] = True
    assert await handler._approved_facts(None, "p1", "r1") is None

    async def broken(runs, project_id, run_id):
        raise RuntimeError("store down")

    monkeypatch.setattr(service, "check_reads", broken)
    with caplog.at_level(logging.WARNING, logger=handler.logger.name):
        assert await handler._approved_facts(None, "p1", "r1") is None
    assert "could not be read for 03" in caplog.text


@pytest.mark.asyncio
async def test_a_fact_check_that_cannot_run_or_be_stored_is_logged(monkeypatch, caplog):
    """L973, L980: the job goes on either way."""
    from app.workers.handlers import rc3_direction_generation as handler

    class Runs:
        async def get_direction(self, *ids):
            raise RuntimeError("store down")

    async def update(fields):
        raise RuntimeError("write refused")

    with caplog.at_level(logging.WARNING, logger=handler.logger.name):
        errors = await handler.direction_fact_check(Runs(), "p1", "r1", "d1", ["SCHEMA:x", "FACT:OLD:S1"], update)
    assert errors == ["SCHEMA:x", dfacts.FAILED_CODE]
    assert "the fact check of d1 could not run" in caplog.text and "the fact check of d1 was not stored" in caplog.text


def _editor_env(monkeypatch, fakes, told, *, switch=True):
    from app.prompts.rc3_direction_editor import EDITOR_VERSION
    from app.workers.handlers import rc3_direction_generation as handler

    fakes.runs.doc["directionEditor"] = EDITOR_VERSION
    monkeypatch.setattr(handler.settings, "rc4_fact_gate_enabled", switch)
    reads, checks = [], []

    async def approved_facts(runs, project_id, run_id):
        reads.append(run_id)
        return copy.deepcopy(told)

    async def fact_check(runs, project_id, run_id, direction_id, check_errors, update):
        checks.append(direction_id)
        return check_errors

    monkeypatch.setattr(handler, "_approved_facts", approved_facts)
    monkeypatch.setattr(handler, "direction_fact_check", fact_check)
    return reads, checks


def _edited_reply():
    from tests.test_rc3_direction_handler import direction_reply

    reply = direction_reply()
    reply["review"] = []
    return reply


@pytest.mark.asyncio
async def test_03_and_its_editor_are_told_the_approved_facts(monkeypatch, env):
    """L544, L545, L551, L552, L1097, L1099, L1102, L1103, L1130, L1201, L1376."""
    from app.prompts import rc4_direction_facts as prompts
    from tests.test_rc3_direction_handler import _process, direction_reply

    reads, checks = _editor_env(monkeypatch, env, FACTS)
    result = await _process(env, [direction_reply(), _edited_reply()])
    assert result["status"] == "completed" and reads == ["run-1"] and checks == ["dir-1"]
    first, second = env.provider.calls
    for call in (first, second):
        assert json.loads(call["prompt"])[prompts.FIELD] == FACTS
        assert call["system_instruction"].endswith(prompts.RC4_DIRECTION_FACTS_RULES)
    assert env.runs.doc["approvedFactsSent"] == {"sent": True,
                                                  "chars": len(json.dumps(FACTS, ensure_ascii=False))}


@pytest.mark.asyncio
async def test_with_nothing_approved_03_and_its_editor_are_sent_what_they_were(monkeypatch, env):
    """The same lines with nothing approved: no field, no block, ``sent`` False."""
    from app.prompts import rc4_direction_facts as prompts
    from tests.test_rc3_direction_handler import _process, direction_reply

    reads, checks = _editor_env(monkeypatch, env, None)
    await _process(env, [direction_reply(), _edited_reply()])
    assert reads == ["run-1"] and checks == ["dir-1"]
    for call in env.provider.calls:
        assert prompts.FIELD not in json.loads(call["prompt"])
        assert prompts.RC4_DIRECTION_FACTS_RULES not in call["system_instruction"]
    assert env.runs.doc["approvedFactsSent"] == {"sent": False, "chars": 0}


@pytest.mark.asyncio
async def test_switch_off_nothing_is_read_told_or_checked(monkeypatch, env):
    """L1097, L1376 with the switch off."""
    from app.prompts import rc4_direction_facts as prompts
    from tests.test_rc3_direction_handler import _process, direction_reply

    reads, checks = _editor_env(monkeypatch, env, FACTS, switch=False)
    await _process(env, [direction_reply(), _edited_reply()])
    assert reads == [] and checks == [] and "approvedFactsSent" not in env.runs.doc
    assert all(prompts.FIELD not in json.loads(c["prompt"]) for c in env.provider.calls)


# --- the viewpoint route ----------------------------------------------------------------------------------------------------


class _Directions:
    """The run service as the viewpoint route uses it: the Direction, and the transaction's decision (kept)."""

    def __init__(self, doc):
        self.doc, self.stored, self.decide = doc, {}, None

    async def get_direction(self, *ids):
        return copy.deepcopy(self.doc)

    async def transact_direction(self, *args):
        self.decide = args[-1]
        fields = self.decide(copy.deepcopy(self.doc))
        self.stored.update(fields or {})
        return fields


class _User:
    uid = "owner-1"


async def _viewpoint(monkeypatch, doc, **request):
    from app.api.routes import rc3_direction_jobs as route

    service = _Directions(doc)

    async def access(project_id, user):
        return None

    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    monkeypatch.setattr(route, "require_project_access", access)
    fields = {"project_id": "p1", "run_id": "r1", "direction_id": "d1",
              "base_digest": (doc or {}).get("directionDigest") or "x", "shot_id": SH07, "stand": "C_MINA", **request}
    return await route.set_rc3_viewpoint(route.Rc3ViewpointRequest(**fields), _User()), service


async def _refused(monkeypatch, doc, **request):
    with pytest.raises(HTTPException) as refused:
        await _viewpoint(monkeypatch, doc, **request)
    return refused.value.detail["code"]


@pytest.mark.asyncio
async def test_the_viewpoint_route_refuses_what_it_cannot_place(monkeypatch, registered):
    """L531, L533, L535: no Direction, an older text, a shot it does not have (other shots, and an entry that is no
    record, are skipped)."""
    _fake_reads(monkeypatch)
    doc = _scene()
    assert await _refused(monkeypatch, None) == "direction_not_found"
    # an older text is refused before anything is read from it (not as an unknown stand of its scene)
    assert await _refused(monkeypatch, doc, base_digest="older", stand="zone_nowhere") == "direction_changed"
    doc["direction"]["shots"].append("junk")
    assert await _refused(monkeypatch, doc, shot_id="S09_SH99") == "shot_not_found"


@pytest.mark.asyncio
async def test_clearing_a_stand_removes_it_and_drops_what_is_no_stand(monkeypatch, registered):
    """L538, L539, L542: None clears the shot's stand; an entry that is no record is not written back."""
    _fake_reads(monkeypatch)
    doc = {**_with_viewpoint(_scene(), "C_MINA"), "checkErrors": []}
    doc["viewpoints"]["S02_SH01"] = "junk"
    out, service = await _viewpoint(monkeypatch, doc, stand=None)
    assert service.stored["viewpoints"] == {} == out["viewpoints"]
    assert service.stored["checkErrors"] == [f"FACT:{g.VIEWPOINT_MISSING}:{SH07}"]  # the choice is open again


@pytest.mark.asyncio
async def test_a_shot_without_a_staged_scene_has_no_camera_to_place(monkeypatch, registered, caplog):
    """L547, L550: no facts, or facts that cannot be read, are no staged scene."""
    from app.api.routes import rc3_direction_jobs as route
    from app.core import rc3_handoff_carry as carry

    _fake_reads(monkeypatch)
    monkeypatch.setattr(carry, "facts_for_shot", lambda *a, **k: None)
    assert await _refused(monkeypatch, _scene()) == "no_staged_scene"

    def broken(*a, **k):
        raise RuntimeError("unreadable")

    monkeypatch.setattr(carry, "facts_for_shot", broken)
    with caplog.at_level(logging.WARNING, logger=route.logger.name):
        assert await _refused(monkeypatch, _scene()) == "no_staged_scene"
    assert "the staged scene is unreadable" in caplog.text


@pytest.mark.asyncio
async def test_a_check_that_cannot_run_after_a_stand_is_stored_as_failed(monkeypatch, registered, caplog):
    """L566, L570, L584."""
    from app.api.routes import rc3_direction_jobs as route
    from app.services import rc4_fact_gate as service

    _fake_reads(monkeypatch)

    async def broken(*a, **k):
        raise RuntimeError("store down")

    monkeypatch.setattr(service, "check_reads", broken)
    with caplog.at_level(logging.INFO, logger=route.logger.name):
        out, directions = await _viewpoint(monkeypatch, {**_scene(), "checkErrors": ["SCHEMA:x"]})
    assert directions.stored["checkErrors"] == ["SCHEMA:x", dfacts.FAILED_CODE] == out["checkErrors"]
    assert directions.stored["factCheck"]["failed"] is True
    assert "fact check after a viewpoint of S03_SH07 failed" in caplog.text
    assert "viewpoint of S03_SH07 in d1 set by owner-1" in caplog.text


# --- the edit route ----------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_edit_whose_check_cannot_run_is_refused_and_logged(monkeypatch, registered, caplog):
    """L342, L344, L345."""
    from app.api.routes import rc3_direction_jobs as route
    from app.services import rc4_fact_gate as service

    async def broken(*a, **k):
        raise RuntimeError("store down")

    monkeypatch.setattr(service, "check_reads", broken)

    class Request:
        project_id, run_id, direction_id = "p1", "r1", "d1"

    doc = _scene()
    with caplog.at_level(logging.WARNING, logger=route.logger.name):
        refusal, record = await route._edit_fact_check(None, Request, {}, doc, doc["direction"])
    assert isinstance(refusal, HTTPException) and refusal.status_code == 503
    assert refusal.detail["code"] == "facts_unreadable" and record == {"failed": True}
    assert "the fact check of an edit of d1 failed" in caplog.text


async def _edit(monkeypatch, *, refusal=None):
    """The real edit route on the scene (as ``test_the_edit_route_stores_the_edited_direction_s_codes_and_check``)."""
    from app.api.routes import rc3_direction_jobs as route
    from app.config import get_settings
    from app.core import rc3_script

    _fake_reads(monkeypatch)
    doc = {**_scene(), "status": "ready", "checkErrors": []}
    doc.pop("stateValidationSummary", None)
    seen = {"applied": 0}

    class Service:
        async def get_run(self, *ids):
            return {"script": {}, "views": {}}

        async def get_direction(self, *ids):
            return copy.deepcopy(doc)

        async def list_storyboards(self, *ids):
            return []

        async def apply_direction_edit(self, *args, check_errors=None, **kw):
            seen["applied"] += 1
            return 1

        async def transact_direction(self, *args):
            seen["keep"] = args[-1]
            return None

    async def allowed(*a):
        return None

    async def unchanged(*a):
        return []

    if refusal is not None:
        async def refuse(*a):
            return refusal, {}

        monkeypatch.setattr(route, "_edit_fact_check", refuse)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: Service())
    monkeypatch.setattr(route, "require_project_access", allowed)
    monkeypatch.setattr(route, "changed_sheets", unchanged)
    monkeypatch.setattr(rc3_script, "direction_is_current", lambda run, d: True)
    monkeypatch.setattr(rc3_script, "validate", lambda *a, **k: [])
    monkeypatch.setattr(route.rc3_direction, "run_check_direction", lambda *a, **k: [])
    monkeypatch.setattr(get_settings(), "rc3_staging_guard_enabled", False)
    request = route.Rc3DirectionEditRequest(project_id="p1", run_id="r1", direction_id="d1",
                                            base_digest=doc["directionDigest"],
                                            shot_id=doc["direction"]["shots"][0]["shot_id"],
                                            fields={"purpose": "A calmer purpose."},
                                            editor={"id": "owner-1", "name": "Owner"})
    return await route.edit_rc3_direction(request, _User()), seen


@pytest.mark.asyncio
async def test_an_edit_the_fact_check_refuses_is_never_written(monkeypatch, registered):
    """L447."""
    refusal = HTTPException(status_code=422, detail={"code": dfacts.REFUSED, "errors": []})
    with pytest.raises(HTTPException) as refused:
        await _edit(monkeypatch, refusal=refusal)
    assert refused.value is refusal


@pytest.mark.asyncio
async def test_the_edit_s_check_is_kept_only_on_the_text_it_was_made_for(monkeypatch, registered):
    """L488."""
    response, seen = await _edit(monkeypatch)
    keep = seen["keep"]
    assert seen["applied"] == 1
    assert keep(None) is None and keep({"directionDigest": "edited meanwhile"}) is None
    assert set(keep({"directionDigest": response.direction_digest})) == {"factCheck"}


# --- the approval route and its refusal record -------------------------------------------------------------------------------


class _Request:
    project_id, run_id, direction_id = "p1", "r1", "d1"


@pytest.mark.asyncio
async def test_an_approval_check_that_cannot_run_is_a_failed_check(monkeypatch, registered, caplog):
    """L166, L167."""
    from app.api.routes import rc3_approvals as route
    from app.services import rc4_fact_gate as service

    async def broken(*a, **k):
        raise RuntimeError("store down")

    monkeypatch.setattr(service, "check_reads", broken)
    with caplog.at_level(logging.WARNING, logger=route.logger.name):
        assert await route._fact_check_for_approval(None, "p1", "r1", _scene()) == {"failed": True}
    assert "the fact check of a direction in project p1 failed" in caplog.text


@pytest.mark.asyncio
async def test_a_refusal_s_check_is_stored_only_onto_the_direction_it_was_made_for(caplog):
    """L175, L180, L184, L186, L192."""
    from app.api.routes import rc3_approvals as route

    direction = {"directionDigest": "dd", "viewpoints": {SH07: {"stand": "C_MINA"}},
                 "checkErrors": ["SCHEMA:x", "FACT:OLD:S9"]}
    service = _Directions(direction)
    await route._store_fact_check(service, _Request, None, {"failed": True})
    assert service.decide is None  # no Direction: nothing to store onto
    await route._store_fact_check(service, _Request, direction, {"failed": True, "blocking": []})
    assert service.stored["checkErrors"] == ["SCHEMA:x", dfacts.FAILED_CODE]
    decide = service.decide
    assert decide(None) is None
    assert decide({**direction, "directionDigest": "edited"}) is None
    assert decide({**direction, "viewpoints": {}}) is None
    assert decide({**direction, "checkErrors": None})["checkErrors"] == [dfacts.FAILED_CODE]

    class Broken:
        async def transact_direction(self, *args):
            raise RuntimeError("write refused")

    with caplog.at_level(logging.WARNING, logger=route.logger.name):
        await route._store_fact_check(Broken(), _Request, direction, {"failed": True})
    assert "the fact check of d1 was not stored" in caplog.text


@pytest.mark.asyncio
async def test_a_refusal_for_another_reason_stores_no_check(monkeypatch, registered):
    """L222: a Direction loaded before a change is refused as changed; its check is not stored."""
    from app.api.routes import rc3_approvals as route
    from app.config import get_settings

    _fake_reads(monkeypatch)
    service = _ApprovalService({**_scene(), "status": "ready", "checkErrors": []})

    async def allowed(*a):
        return None

    async def unchanged(*a):
        return []

    monkeypatch.setattr(get_settings(), "rc3_keyframe_fixes_enabled", True)
    monkeypatch.setattr(route, "require_project_decider", allowed)
    monkeypatch.setattr(route, "_changed_sheets_for_approval", unchanged)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    with pytest.raises(HTTPException) as refused:
        await route.approve_rc3_direction(route.Rc3DirectionApprovalRequest(
            project_id="p1", run_id="r1", direction_id="d1", direction_digest="loaded before"), _User())
    assert refused.value.detail["code"] == "direction_changed" and service.updates == []


def test_a_refusal_names_facts_only_when_there_are_some():
    """L129 (rc3_workflow)."""
    from app.core import rc3_workflow

    assert "facts" not in rc3_workflow.ApprovalRefusedError("direction_changed", "m").detail()
    blocking = [{"code": g.VIEWPOINT_MISSING}]
    assert rc3_workflow.ApprovalRefusedError(dfacts.REFUSED, "m", facts=blocking).detail()["facts"] == blocking


# --- the storyboard's Step 4 holds ------------------------------------------------------------------------------------------


def _held(code, shot_id, subject="x"):
    return g._finding(code, "step4" if code != g.PLACE_NOT_APPROVED else "step3", f"{shot_id}:{subject}", "m")


@pytest.mark.asyncio
async def test_only_the_camera_side_holds_are_stored_and_old_fact_codes_replaced(caplog):
    """L230, L232, L242, L240, L249 (rc3_storyboard_generation.store_step4_holds)."""
    from app.workers.handlers import rc3_storyboard_generation as handler

    direction = {"directionDigest": "dd", "checkErrors": ["SCHEMA:x", "FACT:OLD:S9"]}
    gate_record = {"shots": {SH07: {"findings": [_held(g.VIEWPOINT_MISSING, SH07, "viewpoint"),
                                                 _held(g.PLACE_NOT_APPROVED, SH07, "zone_hallway")]},
                             "S2": {"findings": [_held(g.PLACE_NOT_APPROVED, "S2")]}}}
    service = _Directions(direction)
    await handler.store_step4_holds(service, "p1", "r1", "d1", direction, gate_record)
    stored = service.stored
    assert list(stored["factCheck"]["shots"]) == [SH07]
    assert [f["code"] for f in stored["factCheck"]["shots"][SH07]["findings"]] == [g.VIEWPOINT_MISSING]
    assert stored["checkErrors"] == ["SCHEMA:x", f"FACT:{g.VIEWPOINT_MISSING}:{SH07}"]
    decide = service.decide
    assert decide(None) is None and decide({**direction, "directionDigest": "edited"}) is None
    assert decide({**direction, "viewpoints": {SH07: {"stand": "C_MINA"}}}) is None

    class Broken:
        async def transact_direction(self, *args):
            raise RuntimeError("write refused")

    with caplog.at_level(logging.WARNING, logger=handler.logger.name):
        await handler.store_step4_holds(Broken(), "p1", "r1", "d1", direction, gate_record)
    assert "the Step 4 holds were not stored on direction d1" in caplog.text


# --- the scene graph's stands ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("viewpoints, stands", [
    (["S1"], {}),  # L1228: no record of stands
    ({"S1": "C_A", "S2": {"stand": ""}, "S3": {"stand": None}, "S4": {"stand": "zone_a"}}, {"S4": "zone_a"}),  # L1230
])
def test_the_stands_are_only_the_recorded_ones(viewpoints, stands):
    from app.core import rc3_scene_graph as sg

    assert sg.viewpoint_stands({"viewpoints": viewpoints}) == stands


def test_a_stand_is_set_on_its_own_shot_and_keeps_the_camera_s_other_fields():
    """L1239, L1241."""
    from app.core import rc3_scene_graph as sg

    graph = {"scene": {"shots": [{"shot_id": "S1", "camera": {"toward": "C_B"}}, {"shot_id": "S2"}]}}
    assert sg.with_stands(graph, {"S9": "zone_a"}) is graph  # no stand for any of its shots: the graph itself
    shots = sg.with_stands(graph, {"S1": "zone_a"})["scene"]["shots"]
    assert shots == [{"shot_id": "S1", "camera": {"toward": "C_B", "stand": "zone_a"}}, {"shot_id": "S2"}]
    assert graph["scene"]["shots"][0]["camera"] == {"toward": "C_B"}  # the stored graph is never changed


# --- the fact gate's own Slice 3 lines (app.core.rc4_fact_gate) --------------------------------------------------------------


def test_the_viewpoints_digest_is_of_the_recorded_stands_only():
    """L198, L199, L200."""
    clean = g.viewpoints_digest({"viewpoints": {"S3": {"stand": "zone_a", "by": "owner-1"}}})
    assert clean is not None
    assert g.viewpoints_digest({"viewpoints": {"S1": "junk", "S2": {"stand": ""}, "S3": {"stand": "zone_a"}}}) == clean
    assert g.viewpoints_digest("junk") is None and g.viewpoints_digest({"viewpoints": {"S2": {"stand": None}}}) is None


def _gate_check(door):
    from tests.test_rc4_fact_gate import _check as check
    from tests.test_rc4_fact_gate import _direction

    direction = _direction()
    direction["direction"]["shots"][0]["composition"] = "A steel door."
    opening, obj, design = _door()
    return check(direction=direction, rooms=_rooms([opening], [obj], [design], asset="BG:L1"), door=door)


def test_the_gate_says_a_pack_door_once_and_only_beside_cd109_s_own_door_conflict():
    """L979, L980 (check_shot)."""
    def doors(result):
        return [(f["code"], f["subject"]) for f in result["findings"] if f["code"] in (g.DOOR_CONFLICT,
                                                                                      g.DOOR_UNCONFIRMED)]

    assert doors(_gate_check([])) == [(g.DOOR_CONFLICT, "S1:door_material")]
    cd109 = g._finding(g.DOOR_CONFLICT, "step4", "S1:cd109", "CD-109's door finding.")
    assert doors(_gate_check([cd109])) == [(g.DOOR_CONFLICT, "S1:cd109")]
    unconfirmed = g._finding(g.DOOR_UNCONFIRMED, "step4", "S1:cd109", "CD-109's unconfirmed door.")
    assert doors(_gate_check([unconfirmed])) == [(g.DOOR_CONFLICT, "S1:door_material"),
                                                 (g.DOOR_UNCONFIRMED, "S1:cd109")]


# --- where the camera stands (app.core.rc3_state_v2) -----------------------------------------------------------------------


ZONES = {"in": {"description": "Kitchen of the flat"}, "out": {"description": "Back garden"},
         "attic": {"description": "Dusty attic"}, "loft": {"description": ""}, "hall": {"description": "Side hall"}}


def _state(opening="open", **people):
    """``people``: entity → zone (present), or ``(zone, False)`` (known, not present)."""
    characters = {}
    for eid, where in people.items():
        zone, present = where if isinstance(where, tuple) else (where, True)
        characters[eid] = {"present": present, "zone": zone, "name": eid.title()}
    return {"characters": characters, "openings": {"door": opening, "door2": opening}}


def _need(state, in_frame, toward=None, relevant=(("door", "in", "out"),), camera=True):
    from app.core import rc3_state_v2 as v2

    shot = {"in_frame": [{"entity_id": e, "depth": d} for e, d in in_frame]}
    if camera:
        shot["camera"] = {"toward": toward}
    return v2._viewpoint_need(state, shot, ZONES, list(relevant), None, None)


def test_only_present_people_make_a_side():
    """L3391: someone known but absent on the far side is no side."""
    assert _need(_state(ana="in", ben=("out", False)), [("ana", "mid")])["needed"] is False
    assert _need(_state(ana="in", ben="out"), [("ana", "mid")])["needed"] is True


def test_only_present_people_in_frame_show_a_side():
    """L3392, L3393: an absent person listed in frame does not make the far side shown."""
    state = _state(ana="in", ben="out", cleo=("out", False))
    assert _need(state, [("ana", "mid"), ("cleo", "mid")])["needed"] is True


def test_the_person_the_camera_looks_at_shows_their_side():
    """L3394, L3395, L3396: looking at someone across the door shows both sides; no decision is needed."""
    state = _state(ana="in", ben="out")
    assert _need(state, [("ana", "mid")], toward="ben")["needed"] is False
    assert _need(state, [("ana", "mid")], toward="door")["needed"] is True  # the door is no person
    assert _need(state, [("ana", "mid")], camera=False)["needed"] is True


def test_both_sides_of_the_door_must_hold_someone_and_one_be_shown():
    """L3408, L3409: a third place's people are on neither side; a frame showing neither side needs no decision."""
    assert _need(_state(ana="in", jun="hall"), [("ana", "mid")])["needed"] is False
    assert _need(_state(ana="in", ben="out", kai="hall"), [("kai", "mid")])["needed"] is False


def test_two_doors_between_the_same_sides_list_each_side_once():
    """L3417."""
    view = _need(_state(ana="in", ben="out"), [("ana", "mid")],
                 relevant=(("door", "in", "out"), ("door2", "in", "out")))
    assert view["needed"] is True and [c["zone"] for c in view["candidates"]] == ["in", "out"]


def _camera(state, in_frame, declared=None, stand=None):
    from app.core import rc3_state_v2 as v2

    shot = {"in_frame": [{"entity_id": e, "depth": d} for e, d in in_frame],
            "camera": {"toward": None, **({"stand": stand} if stand is not None else {})}}
    openings = {"door": {"between": ["in", "out"]}}
    return v2._carry_camera(state, shot, ZONES, openings, lambda opening_id: "Kitchen door", {}, declared)


def test_a_declared_person_stands_the_camera_and_looks_across_at_the_others():
    """L3332, L3342: the declared stand is used as given; the others in frame decide that it looks across."""
    state = _state(ana="in", ben="out")
    camera = _camera(state, [("ana", "mid"), ("ben", "mid")], declared="ana")
    assert (camera["zone"], camera["opening"], camera["declared"]) == ("in", "door", "ana")


def test_an_empty_stand_on_the_graph_is_no_stand():
    """L3334: the foreground decides."""
    camera = _camera(_state(ana="in", ben="out"), [("ana", "fore"), ("ben", "mid")], stand="")
    assert (camera["zone"], camera["opening"]) == ("in", "door") and "declared" not in camera


def test_a_declared_zone_off_every_door_places_the_camera_in_its_room():
    """L3375: its line only when the zone is described."""
    state = _state(ana="in", ben="out")
    attic = _camera(state, [("ana", "mid")], declared="attic")
    assert attic == {"zone": "attic", "opening": None, "line": "Camera: in the dusty attic.", "declared": "attic"}
    assert _camera(state, [("ana", "mid")], declared="loft")["line"] is None


# --- pack-staging (app.api.routes.rc4_room_records) --------------------------------------------------------------------------


def _pack_staging(monkeypatch, directions, *, gate):
    from app.api.routes import rc4_room_records as route
    from app.services import rc4_fact_gate as service
    from tests.test_rc4_place_pack_routes import _with_suggested_pack, _Worlds

    api, key = _with_suggested_pack(monkeypatch, gate=gate)
    monkeypatch.setattr(api.settings, "rc3_step3_approver_uids", "owner-1")

    class Directions(_Worlds):
        async def list_directions(self, project_id, run_id):
            return copy.deepcopy(directions)

    monkeypatch.setattr(route, "world_reader", lambda: Directions())
    monkeypatch.setattr(service, "staging_lists",
                        lambda doc, places: {"zones": [{"zoneId": f"from {doc['id']}"}], "doors": []})
    return api.get("/pack-staging", room_key=key, run_id="run1").json()


def test_pack_staging_reads_the_newest_direction_with_the_switch_off(monkeypatch):
    """L484."""
    out = _pack_staging(monkeypatch, [{"id": "old", "updatedAt": "1"}, {"id": "new", "updatedAt": "2"}], gate=False)
    assert out["direction"] is True and out["zones"] == [{"zoneId": "from new"}]


def test_pack_staging_says_where_its_lists_come_from(monkeypatch):
    """L491, L492: the newest Direction when none is approved, and nothing when there is none."""
    out = _pack_staging(monkeypatch, [{"id": "new", "updatedAt": "2"}], gate=True)
    assert out["directionSource"] == "newest" and out["zones"] == [{"zoneId": "from new"}]
    none = _pack_staging(monkeypatch, [], gate=True)
    assert none["direction"] is False and none["directionSource"] is None and none["zones"] == []


# --- the hand-off's reader arguments (app.core.rc3_handoff_carry) -----------------------------------------------------------


def test_the_hidden_faces_reach_the_reader_only_with_the_performance_block(monkeypatch, registered):
    """L304."""
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_scene_graph as sg

    asked = []
    monkeypatch.setattr(sg, "_v2", lambda name, *a, **kw: asked.append(kw) or {})
    doc = _scene()
    carry.facts_for_shot(doc, SH07, consistency=True, performance=True, face_hidden={"C_MINA"})
    carry.facts_for_shot(doc, SH07, consistency=False, performance=True, face_hidden={"C_MINA"})
    carry.facts_for_shot(doc, SH07, consistency=True, performance=False, face_hidden={"C_MINA"})
    assert [kw.get("face_hidden") for kw in asked] == [{"C_MINA"}, None, None]


# --- the keyframe and the clip -----------------------------------------------------------------------------------------------


def _waking(state):
    _set(state.runs.direction, "S02_SH01", acting=[{"actor_ref": "C_MINA", "instruction": "잠에서 깬다."}])


@pytest.mark.asyncio
async def test_a_waking_shot_s_keyframe_request_leads_with_the_first_moment(monkeypatch, registered):
    """L797, L805 (rc3_frame_generation): with the gate on, the line goes first; another shot has none."""
    from tests.test_rc4_fact_gate import _keyframe

    state, _asked, result, _reads, _paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), _waking)
    assert result["status"] == "completed", state.queue.failures
    assert state.runs.frame["sentPrompt"].startswith("FIRST MOMENT: this keyframe is the instant before")


@pytest.mark.asyncio
async def test_a_shot_without_a_change_has_no_first_moment_line(monkeypatch, registered):
    from tests.test_rc4_fact_gate import _keyframe

    state, _asked, result, _reads, _paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None))
    assert result["status"] == "completed", state.queue.failures
    sent = state.runs.frame["sentPrompt"]
    assert "FIRST MOMENT" not in sent and not sent.startswith("None")


@pytest.mark.asyncio
async def test_switch_off_a_waking_shot_s_keyframe_is_as_before(monkeypatch, registered):
    """L797 with ``rc4_fact_gate_enabled`` off."""
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_cd105_handoff_carry import _on
    from tests.test_cd105_handoff_off_baseline import keyframe_env

    state, _asked = keyframe_env(monkeypatch, "S02_SH01")
    _on(monkeypatch, handler.settings)
    monkeypatch.setattr(handler.settings, "rc4_fact_gate_enabled", False)
    _waking(state)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed", state.queue.failures
    assert "FIRST MOMENT" not in state.runs.frame["sentPrompt"]


@pytest.mark.asyncio
async def test_the_keyframe_s_framing_carries_the_camera_line(monkeypatch, registered):
    """L787: the hand-off's camera line reaches FRAMING when it has one."""
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_cd105_fix_pass import CAMERA_IN
    from tests.test_cd105_handoff_carry import _on
    from tests.test_cd105_handoff_off_baseline import keyframe_env

    state, _asked = keyframe_env(monkeypatch, "S03_SH02")
    _on(monkeypatch, handler.settings)
    monkeypatch.setattr(handler.settings, "rc4_fact_gate_enabled", False)  # CD-105's line, held or not by the gate
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed", state.queue.failures
    assert CAMERA_IN in state.runs.frame["sentPrompt"]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_clip_whose_shot_has_no_camera_side_adds_no_camera_line(monkeypatch, registered):
    """L1192 (rc3_clip_generation): no camera, no line (and no failure)."""
    from app.workers.handlers import rc3_clip_generation as handler
    from tests.test_cd105_handoff_carry import _on
    from tests.test_cd105_handoff_off_baseline import clip_env

    state = clip_env(monkeypatch, SH07)
    _on(monkeypatch, handler.settings)
    monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", False)
    monkeypatch.setattr(handler.settings, "rc4_fact_gate_enabled", False)  # the line, not the gate's hold
    assert (await handler.process_rc3_clip("clip-SH1"))["status"] == "completed", state.queue.failures
    block = state.runs.clips[SH07]["stagingBlock"]
    assert block and "Camera:" not in block
