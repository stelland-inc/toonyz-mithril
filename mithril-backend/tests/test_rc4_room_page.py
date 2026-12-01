"""Step 3 M4 (S3-302, B-03): the room page's reading of a room record and the operations its buttons send
(``app.core.rc4_room_page``). Pure; synthetic rooms and the recorded test room. Offline, $0.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_bible_room_import as room_import
from app.core import rc3_bible_room_records as rooms
from app.core import rc3_step3_facts as facts
from app.core import rc4_room_page as room_page
from tests.test_rc3_bible_room_records import APPROVERS, AT, KEY, LATER, OWNER, REF, _add, _set
from tests.test_rc3_camera import narin_room

ROOT = "projects/p1"
NAME = {"op": "set", "field": "name", "value": {"en": "a room"}}


def imported():
    room = narin_room()
    version = room.pop("version")
    plan = room_import.plan_import(room, version, at=AT)
    return rooms.create(plan["roomKey"], plan["ops"], by=room_import.IMPORTER, at=AT, reason="import")["history"]


def change(history, ops, by=OWNER):
    return rooms.change(history, ops, decisions=history["head"]["decisions"], by=by, at=LATER, reason="x")["history"]


def made(ops, by=room_import.IMPORTER):
    return rooms.create(KEY, [NAME, *ops], by=by, at=AT, reason="x")["history"]


def test_a_page_names_its_schema_and_its_state():
    assert room_page.PAGE_SCHEMA == "rc4.room_page.v1"
    assert room_page.page(None, root=ROOT) == {"schema": "rc4.room_page.v1", "state": "none"}
    assert room_page.page(imported(), root="series/s1") == {"schema": "rc4.room_page.v1", "state": "gate_closed"}
    assert room_page.page(None, root=None)["state"] == "gate_closed"
    broken = imported()
    broken["decisions"][0]["reason"] = "rewritten"
    assert room_page.page(broken, root=ROOT) == {"schema": "rc4.room_page.v1", "state": "broken"}


def test_the_test_room_shows_wall_by_wall_with_one_count_question_and_cannot_be_approved():
    page = room_page.page(imported(), root=ROOT)
    assert (page["state"], page["approved"], page["pending"], page["decisions"], page["shown"]) == (
        "ready", None, 1, 1, 1)
    assert [w["wallId"] for w in page["walls"]] == ["N", "E", "S", "W"]
    assert page["questions"] == [{
        "questionId": "q_count_air_conditioner", "kindKey": "air_conditioner",
        "objects": ["obj_air_conditioner", "obj_air_conditioner_2"],
        "note": "The stored room lists 2 of these, read from a picture. How many does this room have?"}]
    shown = [o for w in page["walls"] for o in w["objects"]] + page["unplaced"]
    assert all(o["name"]["origin"] == facts.SUGGESTED and not o["decided"] for o in shown)
    asked = {o["objectId"] for o in shown if o["inQuestion"]}
    assert asked == {"obj_air_conditioner", "obj_air_conditioner_2"}
    assert {"code": "OPEN_QUESTION", "questionId": "q_count_air_conditioner"} in page["blocking"]
    assert page["approvable"] is False
    accepted = {op.get("object") for w in page["walls"] for op in w["accept"]}
    assert accepted.isdisjoint(asked)  # a unit of an open question is never accepted with its wall


def test_a_wall_accepts_its_own_values_and_every_suggested_value_of_what_stands_against_it():
    history = made([_add("obj_door", "door", "structural", {"en": "door"}), _set("obj_door", "wall", "N"),
                    _add("obj_lamp", "lamp", "decor", {"en": "lamp"}), _set("obj_lamp", "wall", "E"),
                    {"op": "set", "wall": "N", "field": "finish", "value": {"en": "plaster"}}])
    content = room_page.shown_content(history)
    ops = room_page.wall_accept_ops(content, "N")
    assert ops == [{"op": "accept", "wall": "N", "field": "finish"},
                   {"op": "accept", "object": "obj_door", "field": "name"},
                   {"op": "accept", "object": "obj_door", "field": "wall"}]
    assert room_page.wall_accept_ops(content, "S") == []
    decided = change(history, ops)
    assert room_page.wall_accept_ops(room_page.shown_content(decided), "N") == []
    page = room_page.page(decided, root=ROOT)
    door = page["walls"][0]["objects"][0]
    assert door["decided"] is True and door["name"]["origin"] == facts.DESIGN and door["kind"]["origin"] == facts.UNKNOWN
    assert page["walls"][1]["objects"][0]["decided"] is False
    with pytest.raises(rooms.RoomError) as err:
        room_page.wall_accept_ops(content, "X")
    assert err.value.code == "WALL"


def test_the_page_names_the_room_and_each_wall_and_object_as_the_record_says():
    history = rooms.create(KEY, [NAME, _add("obj_door", "door", "structural", {"en": "door"}),
                                 _set("obj_door", "wall", "N"),
                                 {"op": "set", "wall": "E", "field": "finish", "value": {"en": "plaster"}},
                                 {"op": "set", "wall": "W", "field": "label", "value": {"en": "window wall"}},
                                 {"op": "add_constraint", "constraintId": "cnt_vase", "type": "count", "kindKey": "vase",
                                  "equals": 2, "stated": {"en": "two vases"}}],
                           by=OWNER, at=AT, reason="x", room_type="kitchen", setting="interior")["history"]
    page = room_page.page(history, root=ROOT)
    assert page["walls"][3]["label"] == {"value": {"en": "window wall"}, "stated": {"en": "window wall"},
                                         "origin": facts.DESIGN, "differsFromStory": False}  # words, never a code
    assert page["name"] == {"value": {"en": "a room"}, "stated": {"en": "a room"}, "origin": facts.DESIGN,
                            "differsFromStory": False}
    assert (page["roomType"], page["setting"]) == ("kitchen", "interior")
    north, east = page["walls"][0], page["walls"][1]
    assert north["label"] == {"value": None, "stated": None, "origin": facts.UNKNOWN, "differsFromStory": False}
    assert east["finish"] == {"value": {"en": "plaster"}, "stated": {"en": "plaster"}, "origin": facts.DESIGN,
                              "differsFromStory": False}
    door = north["objects"][0]
    assert (door["objectId"], door["kindKey"], door["category"], door["inQuestion"]) == (
        "obj_door", "door", "structural", False)
    assert door["wall"] == {"value": "N", "stated": "N", "origin": facts.DESIGN, "differsFromStory": False}
    assert page["unplaced"] == [] and [len(w["objects"]) for w in page["walls"]] == [1, 0, 0, 0]
    assert page["constraints"] == [{"constraintId": "cnt_vase", "type": "count",
                                    "stated": {"value": {"en": "two vases"}, "stated": {"en": "two vases"},
                                               "origin": facts.DESIGN, "differsFromStory": False},
                                    "kindKey": "vase", "equals": 2, "listed": 0}]
    assert {"code": "COUNT", "constraintId": "cnt_vase", "kindKey": "vase", "equals": 2, "listed": 0} in page["blocking"]


def test_a_structural_object_carries_its_opening_fields_and_others_do_not():
    page = room_page.page(made([_add("obj_door", "door", "structural", {"en": "door"}),
                                _add("obj_lamp", "lamp", "decor", {"en": "lamp"})]), root=ROOT)
    door, lamp = page["unplaced"]
    assert set(rooms.STRUCTURAL_FIELDS) <= set(door) and set(rooms.STRUCTURAL_FIELDS).isdisjoint(lamp)
    assert door["wall"] == {"value": None, "stated": None, "origin": facts.UNKNOWN, "differsFromStory": False}


def test_objects_on_a_wall_are_shown_in_their_order_then_without_one():
    history = made([_add(f"obj_{n}", n, "decor", {"en": n}) for n in ("a", "b", "c", "d")]
                   + [_set(f"obj_{n}", "wall", "W") for n in ("a", "b", "c", "d")]
                   + [_set("obj_b", "order", 2), _set("obj_c", "order", 1), _set("obj_d", "order", 10)])
    page = room_page.page(history, root=ROOT)
    assert [o["objectId"] for o in page["walls"][3]["objects"]] == ["obj_c", "obj_b", "obj_d", "obj_a"]


def test_a_count_answer_rejects_every_unit_not_kept_and_leaves_the_kept_to_their_wall():
    history = imported()
    content = room_page.shown_content(history)
    ops = room_page.count_answer_ops(content, "q_count_air_conditioner", ["obj_air_conditioner_2"])
    assert ops == [{"op": "answer_count", "question": "q_count_air_conditioner", "count": 1},
                   {"op": "reject", "object": "obj_air_conditioner", "field": "name",
                    "reason": "the owner's answer to how many there are"}]
    both = room_page.count_answer_ops(content, "q_count_air_conditioner", ["obj_air_conditioner",
                                                                           "obj_air_conditioner_2"])
    assert both == [{"op": "answer_count", "question": "q_count_air_conditioner", "count": 2}]
    answered = change(history, ops)
    page = room_page.page(answered, root=ROOT)
    assert page["questions"] == [] and page["counts"]["air_conditioner"] == 1
    kept = [o for w in page["walls"] for o in w["objects"] if o["objectId"] == "obj_air_conditioner_2"]
    assert kept and kept[0]["inQuestion"] is False
    assert any(op.get("object") == "obj_air_conditioner_2" for w in page["walls"] for op in w["accept"])
    for keep, code in ((["obj_bed"], "KEEP"), (["obj_air_conditioner"] * 2, "KEEP"), ("obj_air_conditioner", "KEEP")):
        with pytest.raises(rooms.RoomError) as err:
            room_page.count_answer_ops(content, "q_count_air_conditioner", keep)
        assert err.value.code == code
    with pytest.raises(rooms.RoomError) as err:
        room_page.count_answer_ops(room_page.shown_content(answered), "q_count_air_conditioner", [])
    assert err.value.code == "QUESTION"  # answered: no longer open
    with pytest.raises(rooms.RoomError) as err:
        room_page.count_answer_ops(content, "q_none", [])
    assert err.value.code == "QUESTION"


def test_the_test_room_becomes_approvable_after_the_count_and_each_wall():
    history = imported()
    content = room_page.shown_content(history)
    history = change(history, room_page.count_answer_ops(content, "q_count_air_conditioner", ["obj_air_conditioner"]))
    for wall in rooms.WALLS:
        ops = room_page.wall_accept_ops(room_page.shown_content(history), wall)
        if ops:
            history = change(history, ops)
    page = room_page.page(history, root=ROOT)
    assert (page["blocking"], page["approvable"]) == ([], True)
    assert page["constraints"] == [{"constraintId": page["constraints"][0]["constraintId"], "type": rooms.COUNT,
                                    "stated": page["constraints"][0]["stated"], "kindKey": "air_conditioner",
                                    "equals": 1, "listed": 1}]
    approved = rooms.approve(history, version=1, decisions=history["head"]["decisions"], by=OWNER, at=LATER,
                             reason="checked", approvers=APPROVERS, session_ref=REF)["history"]
    page = room_page.page(approved, root=ROOT)
    assert (page["approved"], page["pending"], page["shown"], page["blocking"], page["approvable"]) == (
        1, None, 1, [], False)


def test_a_relation_constraint_is_shown_with_its_three_parts():
    history = made([_add("obj_a", "lamp", "decor", {"en": "lamp"}), _add("obj_b", "desk", "furniture", {"en": "desk"}),
                    {"op": "add_constraint", "constraintId": "rel_lamp_desk", "type": "relation", "a": "obj_a",
                     "is": "on", "b": "obj_b", "stated": {"en": "the lamp is on the desk"}}], by=OWNER)
    constraint = room_page.page(history, root=ROOT)["constraints"][0]
    assert {k: constraint[k] for k in ("constraintId", "type", "a", "is", "b")} == {
        "constraintId": "rel_lamp_desk", "type": "relation", "a": "obj_a", "is": "on", "b": "obj_b"}
    assert "equals" not in constraint and constraint["stated"]["origin"] == facts.DESIGN


def test_a_record_with_every_version_discarded_shows_nothing_until_a_change():
    history = made([])
    gone = rooms.discard(history, version=1, decisions=1, by=OWNER, at=LATER, reason="no", approvers=APPROVERS,
                         session_ref=REF)["history"]
    assert room_page.page(gone, root=ROOT) == {"schema": "rc4.room_page.v1", "state": "ready", "roomKey": KEY,
                                               "approved": None, "pending": None, "decisions": 2, "shown": None}
    assert room_page.shown_content(gone) is None


def test_reading_a_page_never_changes_the_history():
    history = imported()
    before = copy.deepcopy(history)
    room_page.page(history, root=ROOT)
    room_page.wall_accept_ops(room_page.shown_content(history), "N")
    assert history == before
