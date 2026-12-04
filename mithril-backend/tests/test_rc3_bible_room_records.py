"""Step 3 M4 (S3-301, B-01): approved place profiles, ``app.core.rc3_bible_room_records``.

Acceptance (master plan §6 M4; Step 3 proposal §13.3 M4): a room record is created and approved before any picture of it
exists; a read of a picture creates only suggestions; a version with two air conditioners and a count constraint of one
cannot be approved; every value shows its origin. And the D8 schema (Option B): slots in adjacent thirds that never go
backwards, an explicit kind, the door and window fields, ``leadsTo`` on the opening, the mount values.

Material: QA-S1 episode 1 (the kitchen of 하윤의 집: "부엌 창문", P0001; "식탁", P0002) and the recorded test room of
``tests.test_rc3_camera``. Offline, $0: no provider, no Firestore.
"""

from __future__ import annotations

import copy
import pathlib

import pytest

from app.core import rc3_bible_room_records as rooms
from app.core import rc3_step3_facts as facts
from app.core.rc3_script import split_paragraphs

AT = "2026-11-30T10:00:00+07:00"
LATER = "2026-11-30T11:00:00+07:00"
OWNER = "owner:uid_owner"
OTHER = "owner:uid_someone"
APPROVERS = frozenset({"uid_owner"})
REF = "k1:" + "a" * 64  # a session reference as Store A's configured_reference makes it
READ = "read:view_kitchen_n"
SCRIPT = "script:rc4_room_import"
MODEL = "model:step3"
KEY = "room_hayun_kitchen"
E1 = split_paragraphs((pathlib.Path(__file__).parent / "fixtures/qa_s1/e1.txt").read_text(encoding="utf-8"))
TEXTS = {"1": E1}


def _add(object_id, kind_key, category, name, **extra):
    return {"op": "add_object", "objectId": object_id, "kindKey": kind_key, "category": category, "name": name,
            **extra}


def _set(object_id, field, value, **extra):
    return {"op": "set", "object": object_id, "field": field, "value": value, **extra}


def kitchen_ops():
    """The QA-S1 kitchen as the owner would enter it: the window from the story, the table, and where they stand."""
    return [
        {"op": "set", "field": "name", "value": {"ko": "하윤의 집 부엌", "en": "Hayun's kitchen"}},
        _add("obj_kitchen_window", "window", "structural", {"ko": "부엌 창문"},
             quote="부엌 창문", paragraph="P0001", episode="1"),
        _set("obj_kitchen_window", "kind", "window", quote="부엌 창문", paragraph="P0001", episode="1"),
        _set("obj_kitchen_window", "wall", "N"),
        _set("obj_kitchen_window", "order", 1),
        _set("obj_kitchen_window", "slot", "centre"),
        _add("obj_dining_table", "dining_table", "furniture", {"ko": "식탁"},
             quote="식탁", paragraph="P0002", episode="1"),
        _set("obj_dining_table", "mount", "floor"),
    ]


def created(ops=None, by=OWNER):
    return rooms.create(KEY, kitchen_ops() if ops is None else ops, by=by, at=AT, reason="the kitchen of episode 1",
                        room_type="kitchen", setting="interior", texts=TEXTS)["history"]


def approve(history, **extra):
    args = {"version": history["head"]["pending"], "decisions": len(history["decisions"]), "by": OWNER, "at": LATER,
            "reason": "checked wall by wall", "approvers": APPROVERS, "session_ref": REF, **extra}
    return rooms.approve(history, **args)["history"]


def change(history, ops, by=OWNER, texts=TEXTS):
    return rooms.change(history, ops, decisions=len(history["decisions"]), by=by, at=LATER, reason="a change",
                        texts=texts)["history"]


def pending(history):
    return next(d for d in history["versions"] if d["number"] == history["head"]["pending"])["content"]


def code(history, object_id, field):
    return rooms.code_of(next(o for o in pending(history)["objects"] if o["objectId"] == object_id)[field])


def refused(code_, fn, *a, **k):
    with pytest.raises(rooms.RoomError) as err:
        fn(*a, **k)
    assert err.value.code == code_, err.value
    return err.value


AC_ONE = {"op": "add_constraint", "constraintId": "cnt_air_conditioner", "type": "count", "kindKey": "air_conditioner",
          "equals": 1, "stated": {"en": "exactly one air conditioner"}}


def two_units():
    return [{"op": "set", "field": "name", "value": {"en": "test room"}},
            _add("obj_air_conditioner", "air_conditioner", "fixture", {"en": "air conditioner"}),
            _add("obj_air_conditioner_2", "air_conditioner", "fixture", {"en": "air conditioner"}), AC_ONE]


# --- acceptance ----------------------------------------------------------------------------------------------------


def test_a_room_is_created_and_approved_before_any_picture_of_it_exists():
    history = created()
    assert history["head"] == {**history["head"], "approved": None, "pending": 1, "last": 1, "decisions": 1}
    content = pending(history)
    # no field of a record can hold a picture: the record exists on its own, from the story and the owner
    assert not any(word in repr(sorted(content)).lower() for word in ("view", "image", "picture", "sheet"))
    window = content["objects"][0]
    assert window["name"]["origin"] == facts.SOURCE and window["name"]["evidence"]["paragraph"] == "P0001"
    assert window["kind"]["origin"] == facts.SOURCE and rooms.canon_code(window["kind"]) == "window"
    approved = approve(history)
    assert approved["head"]["approved"] == 1 and approved["head"]["pending"] is None
    assert rooms.history_errors(approved) == []
    read = rooms.approved_room(approved, root="projects/p1")
    assert read["state"] == "approved" and read["version"] == 1
    assert [o["objectId"] for o in read["walls"]["N"]["objects"]] == ["obj_kitchen_window"]
    assert [o["objectId"] for o in read["unplaced"]] == ["obj_dining_table"]
    assert read["approval"] == {"by": OWNER, "at": LATER, "identity": "unverified", "session": REF}


def test_two_air_conditioners_and_a_count_of_one_cannot_be_approved():
    history = created(two_units())
    err = refused("NOT_APPROVABLE", approve, history)
    assert err.detail["refused"] == [{"code": "COUNT", "constraintId": "cnt_air_conditioner",
                                      "kindKey": "air_conditioner", "equals": 1, "listed": 2}]
    # one entry per physical object: removing the second unit is the owner's decision, with a reason
    fixed = change(history, [{"op": "remove_object", "object": "obj_air_conditioner_2", "reason": "one unit"}])
    assert approve(fixed)["head"]["approved"] == 1


def test_the_count_gate_holds_for_zero_too_and_is_not_bypassed_by_a_bulk_approval():
    ops = [{"op": "set", "field": "name", "value": {"en": "test room"}},
           {**AC_ONE, "equals": 0, "constraintId": "cnt_air_conditioner"},
           _add("obj_air_conditioner", "air_conditioner", "fixture", {"en": "air conditioner"})]
    assert [r["code"] for r in rooms.approval_errors(pending(created(ops)))] == ["COUNT"]
    none = [{"op": "set", "field": "name", "value": {"en": "test room"}}, AC_ONE]
    assert [r["listed"] for r in rooms.approval_errors(pending(created(none)))] == [0]


def test_a_read_of_a_picture_creates_only_suggestions():
    history = created()
    read = change(history, [
        _add("obj_air_conditioner", "air_conditioner", "fixture", {"en": "air conditioner"}),
        _set("obj_air_conditioner", "colour", {"en": "white"}),
        _set("obj_air_conditioner", "wall", "N"), _set("obj_air_conditioner", "mount", "wall-high"),
        _set("obj_dining_table", "colour", {"en": "light wood"}),
        {**AC_ONE, "constraintId": "cnt_air_conditioner"},
    ], by=READ)
    content = pending(read)
    ac = next(o for o in content["objects"] if o["objectId"] == "obj_air_conditioner")
    made = [ac[f] for f in ("name", "colour", "wall", "mount")] + [
        content["objects"][1]["colour"], content["constraints"][0]["stated"]]
    assert {f["origin"] for f in made} == {facts.SUGGESTED} and {f["by"] for f in made} == {READ}
    assert [r["code"] for r in rooms.approval_errors(content)] == ["OBJECT_NOT_DECIDED", "CONSTRAINT_NOT_DECIDED"]
    # nothing a read does decides anything
    refused("DESIGN_BY_PERSON", change, read, [{"op": "accept", "object": "obj_air_conditioner", "field": "name"}], READ)
    refused("REVIEW_BY_PERSON", change, read, [{"op": "reject", "object": "obj_air_conditioner", "field": "name"}], READ)
    refused("SUGGESTION_ONLY", change, read, [_set("obj_air_conditioner", "look", {"ko": "부엌 창문"},
                                                   quote="부엌 창문", paragraph="P0001", episode="1")], READ)
    for op in ({"op": "remove_object", "object": "obj_dining_table", "reason": "x"},
               {"op": "set_key", "object": "obj_dining_table", "field": "kindKey", "value": "table"},
               {"op": "set_room", "field": "recurring", "value": False},
               {"op": "clear", "object": "obj_dining_table", "field": "mount"},
               {"op": "remove_constraint", "constraint": "cnt_air_conditioner"}):
        refused("OWNER_ONLY", change, read, [op], READ)
    refused("NOT_UNKNOWN", change, read, [_set("obj_dining_table", "mount", "ceiling")], READ)
    refused("NOT_APPROVER", approve, read, by="read:view_kitchen_n")
    # the same holds for a script and a model
    for writer in (SCRIPT, MODEL):
        again = change(history, [_set("obj_dining_table", "colour", {"en": "white"})], by=writer)
        assert pending(again)["objects"][1]["colour"]["origin"] == facts.SUGGESTED


def test_the_owner_decides_what_a_read_suggested():
    history = change(created(), [_add("obj_air_conditioner", "air_conditioner", "fixture", {"en": "air conditioner"}),
                                 _set("obj_air_conditioner", "colour", {"en": "white"})], by=READ)
    decided = change(history, [{"op": "accept", "object": "obj_air_conditioner", "field": "name"},
                               _set("obj_air_conditioner", "colour", {"en": "ivory"})])
    ac = pending(decided)["objects"][2]
    assert ac["name"]["origin"] == ac["colour"]["origin"] == facts.DESIGN
    assert ac["name"]["suggestedBy"] == READ and ac["colour"]["others"][0]["kind"] == facts.EDITED
    assert approve(decided)["head"]["approved"] == 1
    rejected = change(history, [{"op": "reject", "object": "obj_air_conditioner", "field": "name", "reason": "no"}])
    assert [o["objectId"] for o in pending(rejected)["objects"]] == ["obj_kitchen_window", "obj_dining_table"]


def test_origin_is_shown_on_every_value():
    history = approve(change(created(), [_set("obj_dining_table", "colour", {"en": "pale wood"}, )], by=READ))
    read = rooms.approved_room(history, root="projects/p1")

    def values(node, path="$"):
        if isinstance(node, dict):
            if "stated" in node and "value" in node:
                yield path, node
                return
            for k, v in node.items():
                yield from values(v, f"{path}.{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                yield from values(v, f"{path}[{i}]")

    shown = dict(values({k: v for k, v in read.items() if k != "constraints"}))
    assert len(shown) == 2 + 4 * 2 + 2 * len(rooms.OBJECT_FACTS) + len(rooms.STRUCTURAL_FIELDS) + 2
    assert all(v["origin"] in facts.ORIGINS for v in shown.values())
    table = read["unplaced"][0]
    assert table["origin"] == facts.SOURCE and table["colour"] == {
        "value": None, "stated": {"en": "pale wood"}, "origin": facts.SUGGESTED, "differsFromStory": False}
    assert table["mount"]["value"] == "floor" and table["mount"]["origin"] == facts.DESIGN
    window = read["walls"]["N"]["objects"][0]
    assert window["slot"]["origin"] == facts.DESIGN and window["opening"] == {
        "value": None, "stated": None, "origin": facts.UNKNOWN, "differsFromStory": False}
    assert read["openings"] == [{"objectId": "obj_kitchen_window", "kind": window["kind"],
                                 "leadsTo": window["leadsTo"]}]
    assert all(c["stated"]["origin"] for c in read["constraints"])


# --- the D8 schema -------------------------------------------------------------------------------------------------


def _with(*ops):
    return [{"op": "set", "field": "name", "value": {"en": "room"}}, *ops]


def test_slots_are_adjacent_thirds_and_never_go_backwards_along_the_order():
    base = [_add("obj_counter", "counter", "fixture", {"en": "counter"}), _set("obj_counter", "wall", "E"),
            _set("obj_counter", "order", 1), _add("obj_fridge", "fridge", "functional", {"en": "fridge"}),
            _set("obj_fridge", "wall", "E"), _set("obj_fridge", "order", 2)]
    ok = created(_with(*base, _set("obj_counter", "slot", "left centre"), _set("obj_fridge", "slot", "right")))
    assert code(ok, "obj_counter", "slot") == "left centre"
    created(_with(*base, _set("obj_counter", "slot", "left centre"), _set("obj_fridge", "slot", "centre right")))
    for first, second in (("centre", "left"), ("left centre right", "centre"), ("centre right", "left centre")):
        err = refused("SHAPE", created, _with(*base, _set("obj_counter", "slot", first), _set("obj_fridge", "slot", second)))
        assert err.detail["errors"] == ["walls.E: SLOT_ORDER obj_fridge"]
    for bad in ("left right", "middle", "Left", "right left"):
        refused("SHAPE", created, _with(*base, _set("obj_counter", "slot", bad)))
    # an unknown slot never fails: only stated slots are compared
    created(_with(*base, _set("obj_fridge", "slot", "left")))


def test_order_twice_on_a_wall_and_a_place_with_no_wall_are_refused():
    two = [_add("obj_a1", "chair", "furniture", {"en": "chair"}), _add("obj_a2", "chair", "furniture", {"en": "chair"}),
           _set("obj_a1", "wall", "S"), _set("obj_a2", "wall", "S"), _set("obj_a1", "order", 1)]
    assert refused("SHAPE", created, _with(*two, _set("obj_a2", "order", 1))).detail["errors"] == ["walls.S: ORDER_TWICE"]
    created(_with(*two, _set("obj_a2", "order", 2)))
    lone = [_add("obj_lamp", "lamp", "functional", {"en": "lamp"})]
    for field, value in (("order", 1), ("slot", "left"), ("mount", "wall-high"), ("mount", "wall-low")):
        assert refused("SHAPE", created, _with(*lone, _set("obj_lamp", field, value))).detail["errors"] == [
            "objects.obj_lamp: NEEDS_WALL"]
    for value in ("floor", "ceiling"):
        assert code(created(_with(*lone, _set("obj_lamp", "mount", value))), "obj_lamp", "mount") == value
    refused("SHAPE", created, _with(*lone, _set("obj_lamp", "mount", "high")))
    refused("SHAPE", created, _with(*lone, _set("obj_lamp", "wall", "north")))
    refused("SHAPE", created, _with(*lone, _set("obj_lamp", "wall", "N"), _set("obj_lamp", "order", 0)))
    refused("SHAPE", created, _with(*lone, _set("obj_lamp", "wall", "N"), _set("obj_lamp", "order", 100)))


def test_a_coded_value_is_one_code_in_english_and_nothing_else():
    lone = [_add("obj_lamp", "lamp", "functional", {"en": "lamp"})]
    for value in ({"ko": "N"}, {"en": "N", "ko": "북"}, {"en": " N "}):
        if value == {"en": " N "}:  # the fact module trims: the stored code is "N"
            assert code(created(_with(*lone, _set("obj_lamp", "wall", value))), "obj_lamp", "wall") == "N"
            continue
        assert refused("SHAPE", created, _with(*lone, _set("obj_lamp", "wall", value))).detail["errors"] == [
            "objects.obj_lamp.wall: CODE_FORM"]


def test_a_kind_is_explicit_and_name_words_never_decide_it():
    # the window-as-door test of rc3_bible_drafts would call this a door; here it is what is stated, or unknown
    history = created(_with(_add("obj_window", "window", "structural", {"ko": "부엌 창문"})))
    window = pending(history)["objects"][0]
    assert window["kind"]["origin"] == facts.UNKNOWN and set(rooms.STRUCTURAL_FIELDS) <= set(window)
    plain = created(_with(_add("obj_bed", "bed", "furniture", {"en": "bed"})))
    assert not set(rooms.STRUCTURAL_FIELDS) & set(pending(plain)["objects"][0])
    refused("FIELD", created, _with(_add("obj_bed", "bed", "furniture", {"en": "bed"}), _set("obj_bed", "kind", "door")))
    refused("SHAPE", created, _with(_add("obj_window", "window", "structural", {"en": "w"}),
                                    _set("obj_window", "kind", "skylight")))


def test_door_and_window_fields_belong_to_their_kind():
    door = [_add("obj_door", "door", "structural", {"en": "door"}), _set("obj_door", "kind", "door")]
    made = created(_with(*door, _set("obj_door", "glazing", "panel"), _set("obj_door", "hinge", "left"),
                         _set("obj_door", "opens", "inward"), _set("obj_door", "leadsTo", "outside")))
    assert [code(made, "obj_door", f) for f in ("glazing", "hinge", "opens", "leadsTo")] == [
        "panel", "left", "inward", "outside"]
    for field, value, error in (("opening", "sliding", "WINDOW_FIELDS"), ("covering", "curtain", "WINDOW_FIELDS")):
        assert refused("SHAPE", created, _with(*door, _set("obj_door", field, value))).detail["errors"] == [
            f"objects.obj_door: {error}"]
    window = [_add("obj_window", "window", "structural", {"en": "window"}), _set("obj_window", "kind", "window")]
    created(_with(*window, _set("obj_window", "opening", "casement"), _set("obj_window", "covering", "blind")))
    for field, value, error in (("hinge", "left", "DOOR_FIELDS"), ("leadsTo", "outside", "LEADS_TO_NEEDS_OPENING"),
                                ("glazing", "full", "DOOR_FIELDS"), ("opens", "sliding", "DOOR_FIELDS")):
        assert refused("SHAPE", created, _with(*window, _set("obj_window", field, value))).detail["errors"] == [
            f"objects.obj_window: {error}"]
    unknown_kind = [_add("obj_gap", "gap", "structural", {"en": "gap"})]
    refused("SHAPE", created, _with(*unknown_kind, _set("obj_gap", "hinge", "left")))
    doorway = [_add("obj_arch", "arch", "structural", {"en": "arch"}), _set("obj_arch", "kind", "doorway")]
    assert code(created(_with(*doorway, _set("obj_arch", "leadsTo", "room_hall"))), "obj_arch", "leadsTo") == "room_hall"
    refused("SHAPE", created, _with(*doorway, _set("obj_arch", "hinge", "right")))
    for bad in (KEY, "hall", "room_", "Room_hall"):
        assert refused("SHAPE", created, _with(*doorway, _set("obj_arch", "leadsTo", bad))).detail["errors"] == [
            "objects.obj_arch.leadsTo: LEADS_TO"]


def test_changing_a_kind_needs_its_fields_cleared_first():
    door = created(_with(_add("obj_x", "x", "structural", {"en": "x"}), _set("obj_x", "kind", "door"),
                         _set("obj_x", "hinge", "left")))
    refused("SHAPE", change, door, [_set("obj_x", "kind", "window")])
    cleared = change(door, [{"op": "clear", "object": "obj_x", "field": "hinge"}, _set("obj_x", "kind", "window")])
    assert code(cleared, "obj_x", "kind") == "window" and code(cleared, "obj_x", "hinge") is None


# --- constraints and questions -------------------------------------------------------------------------------------


def test_relations_name_objects_of_the_room_and_left_or_right_name_the_wall_faced():
    base = created()
    rel = {"op": "add_constraint", "constraintId": "rel_table_under_window", "type": "relation",
           "a": "obj_dining_table", "is": "under", "b": "obj_kitchen_window", "facing": None,
           "stated": {"en": "the table stands under the window"}}
    with_rel = change(base, [rel])
    assert pending(with_rel)["constraints"][0]["stated"]["origin"] == facts.DESIGN
    refused("SHAPE", change, base, [{**rel, "is": "left_of"}])
    change(base, [{**rel, "is": "left_of", "facing": "N"}])
    refused("SHAPE", change, base, [{**rel, "facing": "N"}])
    refused("SHAPE", change, base, [{**rel, "b": "obj_nothing"}])
    refused("SHAPE", change, base, [{**rel, "b": "obj_dining_table"}])
    refused("SHAPE", change, base, [{**rel, "is": "behind"}])
    refused("SHAPE", change, base, [{**rel, "constraintId": "cnt_wrong_prefix"}])
    chair = change(base, [_add("obj_chair", "chair", "furniture", {"en": "chair"}),
                          {**rel, "constraintId": "rel_chair", "a": "obj_chair"}])
    assert refused("SHAPE", change, chair, [{"op": "remove_object", "object": "obj_chair", "reason": "x"}]).detail[
        "errors"] == ["constraints.rel_chair: RELATION_OBJECTS"]
    refused("STORY_OBJECT", change, base, [{"op": "remove_object", "object": "obj_kitchen_window", "reason": "x"}])


def test_one_count_constraint_per_kind():
    history = created(two_units())
    refused("SHAPE", change, history, [{**AC_ONE, "constraintId": "cnt_air_conditioner_again", "equals": 2}])
    refused("CONSTRAINT_TWICE", change, history, [AC_ONE])
    for bad in (-1, 100, True, "1"):
        refused("SHAPE", created, [*two_units()[:3], {**AC_ONE, "equals": bad}])


def test_an_unclear_count_is_a_question_and_blocks_approval_until_the_pd_answers():
    ops = [*two_units()[:3], {"op": "ask_count", "questionId": "q_count_air_conditioner", "kindKey": "air_conditioner",
                              "objects": ["obj_air_conditioner", "obj_air_conditioner_2"], "note": "how many?"}]
    history = created(ops, by=OWNER)
    assert [r["code"] for r in rooms.approval_errors(pending(history))] == ["OPEN_QUESTION"]
    refused("OWNER_ONLY", change, history, [{"op": "answer_count", "question": "q_count_air_conditioner", "count": 1}],
            SCRIPT)
    answered = change(history, [{"op": "answer_count", "question": "q_count_air_conditioner", "count": 1}])
    content = pending(answered)
    assert content["questions"][0]["state"] == "answered" and content["questions"][0]["answer"]["by"] == OWNER
    assert content["constraints"][0]["equals"] == 1 and content["constraints"][0]["stated"]["origin"] == facts.DESIGN
    assert [r["code"] for r in rooms.approval_errors(content)] == ["COUNT"]
    refused("NO_QUESTION", change, answered, [{"op": "answer_count", "question": "q_count_air_conditioner", "count": 2}])
    done = change(answered, [{"op": "remove_object", "object": "obj_air_conditioner_2", "reason": "the PD: one"}])
    assert approve(done)["head"]["approved"] == 1


# --- versions ------------------------------------------------------------------------------------------------------


def test_an_approved_version_never_changes_and_a_change_opens_the_next():
    first = approve(created())
    approved_doc = copy.deepcopy(first["versions"][0])
    second = change(first, [_set("obj_dining_table", "colour", {"en": "oak"})])
    assert second["head"]["approved"] == 1 and second["head"]["pending"] == 2
    assert second["versions"][0] == approved_doc and second["versions"][1]["basedOn"] == 1
    assert rooms.approved_room(second, root="projects/p1")["version"] == 1
    third = approve(second)
    assert rooms.approved_room(third, root="projects/p1")["version"] == 2
    assert third["versions"][0] == approved_doc
    writes = rooms.change(third, [_set("obj_dining_table", "colour", {"en": "pine"})], decisions=4, by=OWNER, at=LATER,
                          reason="x")["writes"]
    assert [(w["path"], w["op"]) for w in writes] == [("", "set"), ("versions/3", "create"), ("decisions/5", "create")]
    first_writes = rooms.create(KEY, kitchen_ops(), by=OWNER, at=AT, reason="x", texts=TEXTS)["writes"]
    assert [(w["path"], w["op"]) for w in first_writes] == [("", "create"), ("versions/1", "create"),
                                                            ("decisions/1", "create")]


def test_a_discarded_number_is_never_used_again():
    first = approve(created())
    second = change(first, [_set("obj_dining_table", "colour", {"en": "oak"})])
    gone = rooms.discard(second, version=2, decisions=3, by=OWNER, at=LATER, reason="no", approvers=APPROVERS,
                         session_ref=REF)["history"]
    assert gone["head"]["pending"] is None and gone["head"]["last"] == 2
    assert change(gone, [_set("obj_dining_table", "colour", {"en": "oak"})])["head"]["pending"] == 3
    lone = rooms.discard(created(), version=1, decisions=1, by=OWNER, at=LATER, reason="no",
                         approvers=APPROVERS, session_ref=REF)["history"]
    refused("NOTHING_TO_CHANGE", change, lone, [_set("obj_dining_table", "colour", {"en": "oak"})])


def test_every_change_names_what_it_read():
    history = created()
    refused("STALE", rooms.change, history, [_set("obj_dining_table", "colour", {"en": "oak"})], decisions=0, by=OWNER,
            at=LATER, reason="x")
    refused("STALE", rooms.approve, history, version=1, decisions=2, by=OWNER, at=LATER, reason="x",
            approvers=APPROVERS, session_ref=REF)
    refused("STALE", rooms.change, history, [_set("obj_dining_table", "colour", {"en": "oak"})], decisions=True,
            by=OWNER, at=LATER, reason="x")


def test_only_the_servers_allowlist_approves_and_each_decision_carries_store_as_marks():
    history = created()
    refused("NO_APPROVER", approve, history, approvers=frozenset())
    refused("NO_APPROVER", approve, history, approvers=None)
    refused("NOT_APPROVER", approve, history, by=OTHER)
    refused("NOT_APPROVER", approve, history, by="script:uid_owner")
    refused("NOT_APPROVER", rooms.discard, history, version=1, decisions=1, by=OTHER, at=LATER, reason="x",
            approvers=APPROVERS, session_ref=REF)
    refused("NOT_PENDING", approve, history, version=2)
    approved = approve(history)
    assert approved["versions"][0]["approval"] == {"by": OWNER, "at": LATER, "identity": "unverified", "session": REF}
    assert approved["head"]["approvedIdentity"] == rooms.BEFORE_VERIFIED == "unverified"
    gone = rooms.discard(history, version=1, decisions=1, by=OWNER, at=LATER, reason="x", approvers=APPROVERS,
                         session_ref=REF)["history"]
    assert gone["decisions"][-1]["marks"] == {"identity": "unverified", "session": REF}
    for raw in (None, "session-id", "k1:" + "A" * 64, "k1:" + "a" * 63, {"keyId": "k1", "hash": "a" * 64}):
        refused("SESSION_REF", approve, history, session_ref=raw)
        refused("SESSION_REF", rooms.discard, history, version=1, decisions=1, by=OWNER, at=LATER, reason="x",
                approvers=APPROVERS, session_ref=raw)


def test_a_story_fact_is_never_erased():
    history = created()
    refused("NOT_A_DESIGN", change, history, [{"op": "clear", "object": "obj_kitchen_window", "field": "kind"}])
    refused("NOT_A_SUGGESTION", change, history, [{"op": "reject", "object": "obj_kitchen_window", "field": "name"}])
    refused("OVERRIDE_NEEDS_REASON", change, history, [_set("obj_kitchen_window", "kind", "doorway")])
    over = change(history, [_set("obj_kitchen_window", "kind", "other", reason="the PD keeps it a hatch")])
    window = pending(over)["objects"][0]
    assert window["kind"]["origin"] == facts.SOURCE and rooms.code_of(window["kind"]) == "other"
    assert rooms.canon_code(window["kind"]) == "other" and facts.differs_from_story(window["kind"])


def test_a_quote_needs_the_episodes_text():
    refused("NO_TEXT", rooms.create, KEY, kitchen_ops(), by=OWNER, at=AT, reason="x")
    unverified = created([{"op": "set", "field": "name", "value": {"en": "kitchen"}},
                          _add("obj_x", "x", "decor", {"en": "x"}, quote="없는 말", paragraph="P0001", episode="1")])
    assert pending(unverified)["objects"][0]["name"]["unverified"]["code"] == facts.QUOTE_NOT_FOUND
    assert [r["code"] for r in rooms.approval_errors(pending(unverified))] == ["OBJECT_NOT_DECIDED"]


def test_the_seal_catches_a_rewritten_history():
    history = approve(created())
    assert rooms.history_errors(history) == []
    tampered = copy.deepcopy(history)
    tampered["versions"][0]["content"]["objects"][1]["kindKey"] = "table"
    assert rooms.history_errors(tampered) == ["versions.1: CONTENT"]
    assert rooms.approved_room(tampered, root="projects/p1")["state"] == "broken"
    chain = copy.deepcopy(history)
    chain["decisions"][0]["reason"] = "rewritten"
    assert "decisions.2: CHAIN" in rooms.history_errors(chain)
    head = copy.deepcopy(history)
    head["head"]["approved"] = None
    assert rooms.history_errors(head) == ["HEAD"]
    stamp = copy.deepcopy(history)
    stamp["versions"][0]["approval"]["identity"] = rooms.VERIFIED
    assert rooms.history_errors(stamp) == ["versions.1: APPROVAL"]
    refused("HISTORY", change, tampered, [_set("obj_dining_table", "colour", {"en": "oak"})])
    for broken in (None, {}, {"head": {}, "versions": [], "decisions": []}, []):
        assert rooms.history_errors(broken) == ["HISTORY"]


def test_k4_keeps_the_two_kinds_apart_and_the_series_gate_closed():
    history = approve(created())
    assert rooms.approved_room(history, root="series/s1") == {"schema": rooms.READ_SCHEMA, "kind": "rc4.room_record",
                                                              "state": "gate_closed"}
    assert rooms.approved_room(history, root="other/x")["state"] == "gate_closed"
    assert rooms.approved_room(None, root="projects/p1")["state"] == "not_approved"
    assert rooms.approved_room(created(), root="projects/p1") == {
        "schema": rooms.READ_SCHEMA, "kind": "rc4.room_record", "state": "not_approved", "roomKey": KEY}
    read = rooms.approved_room(history, root="projects/p1")
    assert read["kind"] == "rc4.room_record" and read["counts"] == {"window": 1, "dining_table": 1}


def test_the_shape_is_closed():
    content = pending(created())
    assert rooms.errors(content) == []
    for mutate, expected in (
            (lambda c: c.update(extra=1), ["FIELDS"]),
            (lambda c: c.update(schema="rc4.room.v1"), ["SCHEMA"]),
            (lambda c: c.update(roomKey="kitchen"), ["ROOM_KEY"]),
            (lambda c: c["objects"][1].update(size="large"), ["objects.obj_dining_table: FIELDS"]),
            (lambda c: c["objects"][1].update(position=[1, 2]), ["objects.obj_dining_table: FIELDS"]),
            (lambda c: c["objects"][0].update(mountHeight=2.1), ["objects.obj_kitchen_window: FIELDS"]),
            (lambda c: c["objects"][1].update(category="appliance"), ["objects.obj_dining_table: CATEGORY"]),
            (lambda c: c["objects"][1].update(permanence="gone"), ["objects.obj_dining_table: PERMANENCE"]),
            (lambda c: c["objects"][1].update(continuityEssential=1), ["objects.obj_dining_table: ESSENTIAL"]),
            (lambda c: c["objects"][1].update(itemId="Phone!"), ["objects.obj_dining_table: ITEM_ID"]),
            (lambda c: c["objects"][1].update(objectId="table"), ["objects.table: OBJECT_ID"]),
            (lambda c: c["objects"][1].update(kindKey="Dining"), ["objects.obj_dining_table: KIND_KEY"]),
            (lambda c: c["objects"][1].update(name=facts.unknown()), ["objects.obj_dining_table: NAME"]),
            (lambda c: c["objects"].append(copy.deepcopy(c["objects"][1])), ["OBJECT_TWICE"]),
            (lambda c: c["walls"].reverse(), ["WALLS"]),
            (lambda c: c["walls"][0].update(colour=None), ["walls.N: FIELDS"]),
            (lambda c: c.update(placeIds=["L_A", "L_A"]), ["PLACE_IDS"]),
            (lambda c: c.update(roomType="Kitchen!"), ["ROOM_TYPE"]),
            (lambda c: c.update(setting="indoors"), ["SETTING"]),
            (lambda c: c.update(recurring="yes"), ["RECURRING"]),
            (lambda c: c.update(questions={}), ["LISTS"]),
            (lambda c: c["objects"][1]["colour"].update(origin="guess"), ["objects.obj_dining_table.colour: ORIGIN"]),
    ):
        broken = copy.deepcopy(content)
        mutate(broken)
        assert rooms.errors(broken) == expected, expected
    for junk in (None, [], "room", 3):
        assert rooms.errors(junk) == ["NOT_AN_OBJECT"]
    assert rooms.approval_errors(None) == [{"code": "SHAPE", "errors": ["NOT_AN_OBJECT"]}]


def test_operations_are_all_or_nothing_and_leave_their_input_alone():
    history = created()
    before = copy.deepcopy(history)
    refused("NO_OBJECT", change, history, [_set("obj_dining_table", "colour", {"en": "oak"}),
                                           _set("obj_missing", "colour", {"en": "oak"})])
    assert history == before
    refused("OPS", rooms.change, history, [], decisions=1, by=OWNER, at=LATER, reason="x")
    refused("OP", change, history, [{"op": "rewrite"}])
    refused("OP", change, history, ["set"])
    refused("WRITER", rooms.change, history, [_set("obj_dining_table", "colour", {"en": "oak"})], decisions=1,
            by="someone", at=LATER, reason="x")
    refused("REASON", rooms.change, history, [_set("obj_dining_table", "colour", {"en": "oak"})], decisions=1,
            by=OWNER, at=LATER, reason=" ")
    refused("AT", rooms.change, history, [_set("obj_dining_table", "colour", {"en": "oak"})], decisions=1,
            by=OWNER, at="today", reason="x")
    refused("FIELD", change, history, [_set("obj_dining_table", "objectId", "obj_x")])
    refused("FIELD", change, history, [{"op": "set", "wall": "X", "field": "label", "value": {"en": "x"}}])
    refused("FIELD", change, history, [{"op": "set", "field": "roomType", "value": "x"}])
    refused("NAME", rooms.create, KEY, [_add("obj_x", "x", "decor", {"en": "x"})], by=OWNER, at=AT, reason="x")
    walls = change(history, [{"op": "set", "wall": "N", "field": "label", "value": {"en": "window wall"}},
                             {"op": "set_room", "field": "placeIds", "value": ["L_HAYUN_KITCHEN"]},
                             {"op": "set_key", "object": "obj_dining_table", "field": "itemId", "value": "table_prop"}])
    content = pending(walls)
    assert content["walls"][0]["label"]["origin"] == facts.DESIGN and content["placeIds"] == ["L_HAYUN_KITCHEN"]
    assert content["objects"][1]["itemId"] == "table_prop"
