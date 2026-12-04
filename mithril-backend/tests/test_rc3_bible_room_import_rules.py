"""Step 3 M4 (S3-304, B-02): the rules of ``app.core.rc3_bible_room_import`` one by one, from the phase-end mutation
campaign on ``e11f4340`` (every survivor analysed in the review packet, ``03-evidence.md`` §4.6).

The acceptance tests are in ``test_rc3_bible_room_import``. This file pins the plan's names, the key of a room and of a
kind, what an object carries, what is left out and why, and the guard that the input is never changed. Synthetic rooms
and the recorded test room of ``tests.test_rc3_camera``. Offline, $0.
"""

from __future__ import annotations

import copy
import hashlib

import pytest

from app.core import rc3_bible_room_import as room_import
from app.core import rc3_bible_room_records as rooms
from app.core import rc3_step3_facts as facts
from tests.test_rc3_camera import narin_room

AT = "2026-11-30T10:00:00+07:00"


def plan(objects=(), *, room=None, walls=(), zones=None, **version):
    room = {"roomId": "room_x", "envId": "env_x", **(room or {})}
    version = {"version": 2, "objects": list(objects), "walls": list(walls), **version}
    if zones is not None:
        version["zones"] = zones
    return room_import.plan_import(room, version, at=AT)


def test_the_plan_names_its_schema_its_importer_and_what_it_read():
    out = plan()
    assert room_import.IMPORT_SCHEMA == "rc4.room_record.import.v1" and out["schema"] == room_import.IMPORT_SCHEMA
    assert out["importer"] == "script:rc4_room_import"
    assert set(out) == {"schema", "importer", "existing", "roomKey", "ops", "draft", "questions", "leftOut",
                        "approvable", "writes"}
    assert out["existing"]["schema"] == "rc4.room.v1"  # what the stored room is, when it does not say
    assert plan(room={"schema": "rc4.room.v2"})["existing"]["schema"] == "rc4.room.v2"
    room = narin_room()
    full = room_import.plan_import(room, room["version"], at=AT)
    assert full["existing"] == {"roomId": room["roomId"], "envId": room.get("envId"),
                                "layoutVersion": room["version"].get("version"), "schema": room.get("schema") or
                                "rc4.room.v1", "digest": rooms.digest({"room": room, "version": room["version"]})}


def test_a_room_key_is_kept_or_made_from_the_id_and_its_digest():
    def sha6(text):
        return hashlib.sha1(text.encode("utf-8")).hexdigest()[:6]

    assert plan(room={"roomId": "room_kitchen"})["roomKey"] == "room_kitchen"
    assert plan(room={"roomId": "Room X!"})["roomKey"] == f"room_room_x_{sha6('Room X!')}"
    assert plan(room={"roomId": "!!!"})["roomKey"] == f"room_imported_{sha6('!!!')}"
    assert plan(room={"roomId": "방 하나"})["roomKey"] == f"room_imported_{sha6('방 하나')}"
    long_id = "a" * 70
    assert plan(room={"roomId": long_id})["roomKey"] == f"room_{'a' * 40}_{sha6(long_id)}"


def test_a_kind_key_is_a_slug_of_three_or_more_or_a_digest():
    assert room_import.kind_key("fan") == "fan"
    assert room_import.kind_key("tv a") == "tv_a"
    assert room_import.kind_key("big-old  sofa") == "big_old_sofa"
    assert room_import.kind_key("x" * 60) == "x" * 50
    assert room_import.kind_key("에어컨") == "k_" + hashlib.sha1("에어컨".encode("utf-8")).hexdigest()[:8]


def test_an_object_carries_its_category_permanence_and_essential_only_when_valid():
    out = plan([
        {"objectId": "obj_a", "name": "shelf", "category": "furniture", "permanence": "fixed",
         "continuityEssential": False},
        {"objectId": "obj_b", "name": "rug", "category": "made-up", "permanence": "forever",
         "continuityEssential": "yes"}])
    added = [op for op in out["ops"] if op["op"] == "add_object"]
    assert added == [
        {"op": "add_object", "objectId": "obj_a", "kindKey": "shelf", "category": "furniture", "permanence": "fixed",
         "continuityEssential": False, "name": {"en": "shelf"}},
        {"op": "add_object", "objectId": "obj_b", "kindKey": "rug", "category": "unclassified", "permanence": None,
         "continuityEssential": None, "name": {"en": "rug"}}]
    a, b = out["draft"]["objects"]
    assert (a["permanence"], a["continuityEssential"]) == ("fixed", False)
    assert (b["permanence"], b["continuityEssential"]) == ("movable", False)  # the defaults of unclassified


def test_what_is_left_out_is_listed_with_why_and_nothing_else():
    out = plan([
        {"objectId": "obj_a", "name": "lamp", "position": [1, 2], "yaw": 90, "mountHeight": 1.2},
        {"objectId": "obj_b", "name": "rug"},
        {"objectId": "obj_c"},
        {"objectId": "bad id", "name": "x"},
        "not an object"],
        zones=[{"zoneId": "z1"}, None])
    assert out["leftOut"] == [
        {"what": "position", "objectId": "obj_a", "why": "coordinates arrive with S3-310"},
        {"what": "yaw", "objectId": "obj_a", "why": "coordinates arrive with S3-310"},
        {"what": "mountHeight", "objectId": "obj_a", "why": "coordinates arrive with S3-310"},
        {"what": "object", "objectId": "obj_c", "why": "no usable id or name"},
        {"what": "object", "objectId": "bad id", "why": "no usable id or name"},
        {"what": "object", "objectId": None, "why": "no usable id or name"},
        {"what": "zone", "zoneId": "z1", "why": "zones and connections come later"},
        {"what": "zone", "zoneId": None, "why": "zones and connections come later"}]
    assert room_import.COORDINATES == ("position", "size", "yaw", "mountHeight")
    assert [o["objectId"] for o in out["draft"]["objects"]] == ["obj_a", "obj_b"]


def test_a_count_question_names_its_kind_and_every_object():
    out = plan([{"objectId": f"obj_{i}", "name": "chair"} for i in range(3)])
    assert out["questions"] == [{
        "questionId": "q_count_chair", "kindKey": "chair", "objects": ["obj_0", "obj_1", "obj_2"],
        "note": "The stored room lists 3 of these, read from a picture. How many does this room have?"}]
    assert out["approvable"] is False


def test_a_room_type_is_carried_only_in_its_form():
    for given, expected in (("kitchen", "kitchen"), ("Kitchen!", "unknown"), (None, "unknown"), (5, "unknown")):
        assert plan(room={"roomType": given})["draft"]["roomType"] == expected


def test_a_suggested_name_is_used_only_when_it_is_a_text():
    assert plan()["draft"]["name"]["text"] == {"en": "room_x"}
    assert plan(room={})["draft"]["name"]["origin"] == facts.SUGGESTED
    named = room_import.plan_import({"roomId": "room_x"}, {}, name={"ko": "부엌"}, at=AT)
    assert named["draft"]["name"]["text"] == {"ko": "부엌"}


def test_the_import_refuses_a_plan_that_changed_what_it_read(monkeypatch):
    room, version = {"roomId": "room_x"}, {"objects": [{"objectId": "obj_a", "name": "lamp"}]}
    words = room_import._words

    def changing(text):
        version["objects"][0]["name"] = "changed"
        return words(text)

    monkeypatch.setattr(room_import, "_words", changing)
    with pytest.raises(room_import.RoomImportError) as err:
        room_import.plan_import(room, version, at=AT)
    assert err.value.code == "CHANGED_INPUT"
    assert str(err.value) == "CHANGED_INPUT: the import changed what it read"


def test_a_refusal_names_its_code_first():
    with pytest.raises(room_import.RoomImportError) as err:
        room_import.plan_import(None, {}, at=AT)
    assert str(err.value) == "NOT_A_ROOM: an existing room and its layout version are needed"


def test_the_input_is_never_changed():
    room = narin_room()
    version = room["version"]
    before = copy.deepcopy((room, version))
    room_import.plan_import(room, version, at=AT)
    assert (room, version) == before
