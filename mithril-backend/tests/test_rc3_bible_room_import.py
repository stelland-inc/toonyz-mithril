"""Step 3 M4 (S3-304, B-02): existing rooms brought in as suggestions, ``app.core.rc3_bible_room_import``.

Acceptance: bringing in the stored test room returns both air-conditioner units as a question and writes nothing to any
existing background record. Material: the recorded test room of ``tests.test_rc3_camera`` (layout version 3 as the sandbox
held it, E3-0) and the recorded studio of ``tests/fixtures/rc4_e1/bible_rooms.json``. Offline, $0.
"""

from __future__ import annotations

import copy
import json
import pathlib

import pytest

from app.core import rc3_bible_room_import as room_import
from app.core import rc3_bible_room_records as rooms
from app.core import rc3_step3_facts as facts
from tests.test_rc3_camera import narin_room

AT = "2026-11-30T10:00:00+07:00"
LATER = "2026-11-30T11:00:00+07:00"
OWNER = "owner:uid_owner"
STUDIO = json.loads((pathlib.Path(__file__).parent / "fixtures/rc4_e1/bible_rooms.json").read_text())[
    "L_HOST_STUDIO_APARTMENT"]


def stored():
    room = narin_room()
    return room, room["version"]


def test_the_stored_test_room_returns_both_units_as_one_question_and_writes_nothing():
    room, version = stored()
    before = copy.deepcopy((room, version))
    plan = room_import.plan_import(room, version, at=AT)
    assert (room, version) == before
    assert plan["writes"] == []
    assert plan["questions"] == [{
        "questionId": "q_count_air_conditioner", "kindKey": "air_conditioner",
        "objects": ["obj_air_conditioner", "obj_air_conditioner_2"],
        "note": "The stored room lists 2 of these, read from a picture. How many does this room have?"}]
    draft = plan["draft"]
    assert draft["constraints"] == []  # no count is guessed
    assert [o["objectId"] for o in draft["objects"]] == [o["objectId"] for o in version["objects"]]
    assert plan["approvable"] is False
    codes = [r["code"] for r in rooms.approval_errors(draft)]
    assert codes.count("OBJECT_NOT_DECIDED") == 7 and codes.count("OPEN_QUESTION") == 1
    assert plan["existing"] == {"roomId": room["roomId"], "envId": room["envId"], "layoutVersion": 3,
                                "schema": "rc4.room.v1", "digest": rooms.digest({"room": before[0],
                                                                                 "version": before[1]})}


def test_every_imported_value_is_a_suggestion_and_every_d8_field_stays_unknown():
    room, version = stored()
    draft = room_import.plan_import(room, version, at=AT)["draft"]
    seen = set()
    for obj in draft["objects"]:
        for field in rooms.OBJECT_FACTS + (rooms.STRUCTURAL_FIELDS if obj["category"] == "structural" else ()):
            fact = obj[field]
            seen.add((field, fact["origin"]))
            assert fact["origin"] in (facts.SUGGESTED, facts.UNKNOWN), (obj["objectId"], field)
            if fact["origin"] == facts.SUGGESTED:
                assert fact["by"] == room_import.IMPORTER
        for field in ("slot", "mount", *rooms.STRUCTURAL_FIELDS):
            if field in obj:
                assert obj[field]["origin"] == facts.UNKNOWN, (obj["objectId"], field)
    assert {("name", facts.SUGGESTED), ("wall", facts.SUGGESTED), ("order", facts.SUGGESTED),
            ("look", facts.SUGGESTED)} <= seen
    door = next(o for o in draft["objects"] if o["objectId"] == "obj_door")
    assert door["kind"]["origin"] == facts.UNKNOWN  # the name "door" never decides the kind
    window = next(o for o in draft["objects"] if o["objectId"] == "obj_window")
    assert rooms.code_of(window["wall"]) == "N" and rooms.code_of(window["order"]) == "1"
    assert window["look"]["text"] == {"en": "white sliding window"}
    assert draft["name"]["origin"] == facts.SUGGESTED


def test_the_importer_is_a_script_and_cannot_decide_anything():
    room, version = stored()
    plan = room_import.plan_import(room, version, at=AT)
    assert facts.writer_kind(room_import.IMPORTER) == facts.SCRIPT
    history = rooms.create(plan["roomKey"], plan["ops"], by=room_import.IMPORTER, at=AT, reason="import")["history"]
    with pytest.raises(rooms.RoomError) as err:
        rooms.approve(history, version=1, decisions=1, by=room_import.IMPORTER, at=LATER, reason="x",
                      approvers=frozenset({"uid_owner"}), session_ref="k1:" + "a" * 64)
    assert err.value.code == "NOT_APPROVER"


def test_the_pd_answers_the_count_and_then_the_room_can_be_approved():
    room, version = stored()
    plan = room_import.plan_import(room, version, name={"ko": "나린의 자취방"}, at=AT)
    history = rooms.create(plan["roomKey"], plan["ops"], by=room_import.IMPORTER, at=AT, reason="import")["history"]
    accept = [{"op": "accept", "object": o["objectId"], "field": "name"}
              for o in plan["draft"]["objects"] if o["objectId"] != "obj_air_conditioner_2"]
    ops = [{"op": "answer_count", "question": "q_count_air_conditioner", "count": 1},
           {"op": "reject", "object": "obj_air_conditioner_2", "field": "name", "reason": "the PD: one unit"},
           *accept, {"op": "accept", "field": "name"}]
    decided = rooms.change(history, ops, decisions=1, by=OWNER, at=LATER, reason="the PD's answers")["history"]
    approved = rooms.approve(decided, version=1, decisions=2, by=OWNER, at=LATER, reason="checked",
                             approvers=frozenset({"uid_owner"}), session_ref="k1:" + "a" * 64)["history"]
    read = rooms.approved_room(approved, root="projects/p1")
    assert read["counts"]["air_conditioner"] == 1 and read["name"]["value"] == {"ko": "나린의 자취방"}
    # the wall and order the picture suggested stay suggestions until the owner decides them
    assert all(not w["objects"] for w in read["walls"].values()) and len(read["unplaced"]) == 6
    assert {o["wall"]["origin"] for o in read["unplaced"]} == {facts.SUGGESTED}


def test_coordinates_zones_and_unusable_entries_are_left_out_and_listed():
    room, version = stored()
    version = copy.deepcopy(version)
    version["objects"][0].update(position=[1.0, 2.0], size={"w": 1})
    version["objects"].append({"objectId": "bad id", "name": "x"})
    version["objects"].append({"objectId": "obj_blank", "name": "  "})
    plan = room_import.plan_import(room, version, at=AT)
    left = [(e["what"], e.get("objectId") or e.get("zoneId")) for e in plan["leftOut"]]
    assert ("position", "obj_window") in left and ("size", "obj_window") in left
    assert ("object", "bad id") in left and ("object", "obj_blank") in left
    assert sum(1 for what, _ in left if what == "zone") == len(version["zones"])
    assert "position" not in json.dumps(plan["draft"])


def test_orders_that_repeat_on_a_wall_are_not_carried():
    room, version = stored()
    version = copy.deepcopy(version)
    version["objects"][1]["order"] = 1  # the nightstand now shares the window's order on N
    draft = room_import.plan_import(room, version, at=AT)["draft"]
    on_n = [o for o in draft["objects"] if rooms.code_of(o["wall"]) == "N"]
    assert on_n and all(o["order"]["origin"] == facts.UNKNOWN for o in on_n)
    on_w = [o for o in draft["objects"] if rooms.code_of(o["wall"]) == "W"]
    assert all(o["order"]["origin"] == facts.SUGGESTED for o in on_w)


def test_the_recorded_studio_and_korean_names():
    plan = room_import.plan_import(STUDIO, STUDIO["version"], at=AT)
    assert plan["questions"] == [] and plan["roomKey"] == "room_test_studio"
    korean = {"roomId": "방 하나", "envId": "env_x"}
    version = {"version": 1, "objects": [
        {"objectId": "obj_a", "name": "창문", "category": "structural", "against": "N", "order": 1},
        {"objectId": "obj_b", "name": "창문", "category": "structural", "against": "S", "order": 1},
        {"objectId": "obj_c", "name": "식탁", "category": "made-up", "against": "up", "order": "1"}],
        "walls": [{"wallId": "N", "finish": "흰 벽지"}, {"wallId": "E", "finish": None}]}
    out = room_import.plan_import(korean, version, at=AT)
    assert out["roomKey"].startswith("room_") and rooms.errors(out["draft"]) == []
    a, b, c = out["draft"]["objects"]
    assert a["name"]["text"] == {"ko": "창문"} and a["kindKey"] == b["kindKey"] == room_import.kind_key("창문")
    assert a["kind"]["origin"] == facts.UNKNOWN  # 창문 ends in 문: still never a door by its name
    assert c["category"] == "unclassified" and c["wall"]["origin"] == facts.UNKNOWN
    assert [q["objects"] for q in out["questions"]] == [["obj_a", "obj_b"]]
    assert out["draft"]["walls"][0]["finish"]["text"] == {"ko": "흰 벽지"}
    assert out["draft"]["walls"][1]["finish"]["origin"] == facts.UNKNOWN


def test_kind_keys():
    assert room_import.kind_key("air conditioner") == "air_conditioner"
    assert room_import.kind_key(" Air-Conditioner ") == "air_conditioner"
    assert room_import.kind_key("tv") == room_import.kind_key("tv") != "tv"
    assert room_import.kind_key("3d printer").startswith("k_")
    assert room_import.kind_key("창문") == room_import.kind_key(" 창문 ")


def test_what_is_not_a_room_is_refused():
    for room, version in ((None, {}), ({}, {}), ({"roomId": 3}, {}), ({"roomId": "r"}, None)):
        with pytest.raises(room_import.RoomImportError) as err:
            room_import.plan_import(room, version, at=AT)
        assert err.value.code == "NOT_A_ROOM"
