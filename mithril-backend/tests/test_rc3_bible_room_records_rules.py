"""Step 3 M4 (S3-301, B-01): the rules of ``app.core.rc3_bible_room_records`` one by one, from the phase-end mutation
campaign on ``e11f4340`` (every survivor analysed in the review packet, ``03-evidence.md`` §4.6).

The acceptance tests are in ``test_rc3_bible_room_records``. This file pins what they leave loose: the stored names and
the D8 code lists, the exact error of every malformed part, every operation's own refusal, the seal of a history, and
the K-4 read field by field. Offline, $0: no provider, no Firestore.
"""

from __future__ import annotations

import copy
import hashlib

import pytest

from app.core import rc3_bible_room_records as rooms
from app.core import rc3_step3_facts as facts
from tests.test_rc3_bible_room_records import (
    APPROVERS,
    AT,
    KEY,
    LATER,
    MODEL,
    OWNER,
    READ,
    REF,
    TEXTS,
    _add,
    _set,
    approve,
    change,
    created,
    pending,
    refused,
)

NAME = {"op": "set", "field": "name", "value": {"en": "test room"}}


def _apply(content, *ops, by=OWNER, texts=TEXTS):
    return rooms.apply_ops(content, list(ops), by=by, at=LATER, texts=texts)


def base():
    """A valid room with one of each part: a door, a lamp, a sofa, a count, a relation and an open question."""
    return rooms.apply_ops(rooms.new_room(KEY), [
        NAME,
        _add("obj_door", "door", "structural", {"en": "door"}),
        _set("obj_door", "kind", "door"), _set("obj_door", "wall", "S"), _set("obj_door", "order", 1),
        _add("obj_lamp", "lamp", "decor", {"en": "lamp"}),
        _add("obj_sofa", "sofa", "furniture", {"en": "sofa"}),
        {"op": "add_constraint", "constraintId": "cnt_sofa", "type": "count", "kindKey": "sofa", "equals": 1,
         "stated": {"en": "one sofa"}},
        {"op": "add_constraint", "constraintId": "rel_lamp_sofa", "type": "relation", "a": "obj_lamp", "is": "next_to",
         "b": "obj_sofa", "stated": {"en": "the lamp stands by the sofa"}},
        {"op": "ask_count", "questionId": "q_count_lamp", "kindKey": "lamp", "objects": ["obj_lamp"],
         "note": "how many lamps?"},
    ], by=OWNER, at=AT)


def obj(content, object_id):
    return next(o for o in content["objects"] if o["objectId"] == object_id)


def shape_errors(content, *ops, by=OWNER):
    return refused("SHAPE", _apply, content, *ops, by=by).detail["errors"]


# --- the stored names and the code lists ---------------------------------------------------------------------------


def test_the_stored_names_and_the_d8_code_lists_are_the_decided_ones():
    assert (rooms.SCHEMA, rooms.HEAD_SCHEMA, rooms.VERSION_SCHEMA, rooms.DECISION_SCHEMA, rooms.READ_SCHEMA) == (
        "rc4.room_record.v1", "rc4.room_record.head.v1", "rc4.room_record.version.v1", "rc4.room_record.decision.v1",
        "rc4.room_record.read.v1")
    assert (rooms.PENDING, rooms.APPROVED, rooms.DISCARDED) == ("pending", "approved", "discarded")
    assert (rooms.VERIFIED, rooms.BEFORE_VERIFIED) == ("verified", "unverified")  # the second is Store A's IDENTITY
    assert rooms.WALLS == ("N", "E", "S", "W")
    assert rooms.SLOTS == ("left", "centre", "right", "left centre", "centre right", "left centre right")  # D8-1
    assert rooms.KINDS == ("door", "doorway", "window", "other")  # D8-2
    assert (rooms.GLAZING, rooms.HINGES, rooms.OPENS) == (  # D8-3
        ("none", "panel", "full"), ("left", "right"), ("inward", "outward", "sliding"))
    assert (rooms.OPENINGS, rooms.COVERINGS) == (("fixed", "sliding", "casement"), ("none", "curtain", "blind"))  # D8-4
    assert rooms.MOUNTS == ("floor", "wall-low", "wall-high", "ceiling")  # D8-6, with unknown as the default
    assert rooms.CATEGORIES == ("structural", "fixture", "furniture", "decor", "functional", "prop", "unclassified")
    assert rooms.PERMANENCE == ("fixed", "movable", "temporary")
    assert rooms.DEFAULT_PERMANENCE == {"structural": "fixed", "fixture": "fixed", "furniture": "movable",
                                        "decor": "movable", "functional": "movable", "prop": "temporary",
                                        "unclassified": "movable"}
    assert rooms.ESSENTIAL == frozenset({"structural", "fixture", "furniture"})
    assert rooms.SETTINGS == ("interior", "exterior", "unknown")
    assert rooms.RELATIONS == ("left_of", "right_of", "under", "above", "next_to", "on")
    assert rooms.FACING_RELATIONS == ("left_of", "right_of")


def test_every_code_of_every_list_is_accepted_and_the_order_runs_from_1_to_99():
    door = _apply(base(), *(_set("obj_door", f, v) for f, v in (("glazing", "full"), ("hinge", "right"),
                                                                ("opens", "outward"))))
    assert [rooms.code_of(obj(door, "obj_door")[f]) for f in ("glazing", "hinge", "opens")] == ["full", "right",
                                                                                                 "outward"]
    for glazing in ("none", "panel"):
        assert rooms.code_of(obj(_apply(base(), _set("obj_door", "glazing", glazing)), "obj_door")["glazing"]) == glazing
    window = _apply(base(), _add("obj_window", "window", "structural", {"en": "window"}),
                    _set("obj_window", "kind", "window"), _set("obj_window", "opening", "fixed"),
                    _set("obj_window", "covering", "none"))
    assert rooms.code_of(obj(window, "obj_window")["opening"]) == "fixed"
    exterior = _apply(base(), {"op": "set_room", "field": "setting", "value": "exterior"})
    assert exterior["setting"] == "exterior"
    for category, permanence in (("prop", "temporary"), ("functional", "movable"), ("unclassified", "movable")):
        added = _apply(base(), _add("obj_thing", "thing", category, {"en": "thing"}))
        assert (obj(added, "obj_thing")["permanence"], obj(added, "obj_thing")["continuityEssential"]) == (
            permanence, False)
    right_of = {"op": "add_constraint", "constraintId": "rel_sofa_lamp", "type": "relation", "a": "obj_sofa",
                "is": "right_of", "b": "obj_lamp", "facing": "E", "stated": {"en": "the sofa is right of the lamp"}}
    assert _apply(base(), right_of)["constraints"][-1]["is"] == "right_of"
    for relation in ("above", "on", "under"):
        made = _apply(base(), {**right_of, "is": relation, "facing": None})
        assert made["constraints"][-1]["is"] == relation
    last = _apply(base(), _set("obj_lamp", "wall", "N"), _set("obj_lamp", "order", 99))
    assert rooms.code_of(obj(last, "obj_lamp")["order"]) == "99"
    assert shape_errors(base(), _set("obj_lamp", "wall", "N"), _set("obj_lamp", "order", 100)) == [
        "objects.obj_lamp.order: CODE"]


# --- defaults ------------------------------------------------------------------------------------------------------


def test_an_empty_room_and_a_new_object_have_their_defaults():
    room = rooms.new_room("room_x")
    assert (room["roomType"], room["setting"], room["recurring"], room["placeIds"]) == ("unknown", "unknown", True, [])
    for category, (permanence, essential) in {
            "structural": ("fixed", True), "fixture": ("fixed", True), "furniture": ("movable", True),
            "decor": ("movable", False), "functional": ("movable", False), "prop": ("temporary", False),
            "unclassified": ("movable", False)}.items():
        made = rooms.new_object("obj_x", "x_kind", category)
        assert (made["permanence"], made["continuityEssential"], made["itemId"]) == (permanence, essential, None)
        assert ("kind" in made) == (category == "structural")
    chosen = rooms.new_object("obj_x", "sofa", "furniture", permanence="fixed", essential=False)
    assert (chosen["permanence"], chosen["continuityEssential"]) == ("fixed", False)
    refused("CATEGORY", rooms.new_object, "obj_x", "x_kind", "made_up")
    refused("CATEGORY", rooms.new_object, "obj_x", "x_kind", "made_up", permanence="fixed")
    assert refused("SHAPE", rooms.new_room, "kitchen").detail["errors"] == ["ROOM_KEY"]
    made = rooms.create("room_x", [NAME], by=OWNER, at=AT, reason="a room")["history"]
    content = made["versions"][0]["content"]
    assert (content["roomType"], content["setting"], content["recurring"]) == ("unknown", "unknown", True)


def test_add_object_carries_its_key_fields():
    added = _apply(base(), _add("obj_shelf", "shelf", "furniture", {"en": "shelf"}, permanence="fixed",
                                continuityEssential=False))
    assert (obj(added, "obj_shelf")["permanence"], obj(added, "obj_shelf")["continuityEssential"]) == ("fixed", False)


# --- reading a value -----------------------------------------------------------------------------------------------


def test_a_code_is_one_english_code_read_from_a_fact_and_nothing_else():
    design = facts.design({"en": "N"}, by=OWNER, at=AT)
    suggestion = facts.suggested({"en": "N"}, by=READ, at=AT)
    assert (rooms.code_of(design), rooms.canon_code(design)) == ("N", "N")
    assert (rooms.code_of(suggestion), rooms.canon_code(suggestion)) == ("N", None)
    two = facts.design({"en": "N", "ko": "북"}, by=OWNER, at=AT)
    assert rooms.code_of(two) is None and rooms.canon_code(two) is None
    residue = {**facts.unknown(), "text": {"en": "N"}}  # an unknown fact states nothing, whatever it holds
    for odd in (None, "N", ["N"], 5, facts.unknown(), residue, {"origin": facts.DESIGN}):
        assert rooms.code_of(odd) is None, odd
    for odd in (None, "N", ["N"], 5, facts.unknown()):
        assert rooms.canon_code(odd) is None, odd


# --- the exact error of every malformed part -----------------------------------------------------------------------


def _broken(**facts_):
    """A stored fact with several things wrong at once."""
    return {**facts.design({"en": "x"}, by=OWNER, at=AT), **facts_}


MALFORMED = [
    # objects
    ("an object that is not one", lambda c: c["objects"].append("x"), ["objects: NOT_AN_OBJECT"]),
    ("an object id that is not a string", lambda c: c["objects"].append({"objectId": 5}), ["objects: NOT_AN_OBJECT"]),
    ("a broken fact stops the object's checks", lambda c: obj(c, "obj_lamp").update(wall={"origin": "design"}),
     ["objects.obj_lamp.wall: FIELDS"]),
    ("every problem of a fact is named", lambda c: obj(c, "obj_lamp").update(colour=_broken(by="nobody", at="noon")),
     ["objects.obj_lamp.colour: WRITER, AT, DESIGN_BY_PERSON"]),
    ("a wrong code stops the object's checks",
     lambda c: obj(c, "obj_lamp").update(order=facts.design({"en": "abc"}, by=OWNER, at=AT)),
     ["objects.obj_lamp.order: CODE"]),
    ("a code with a second language",
     lambda c: obj(c, "obj_lamp").update(wall=facts.design({"en": "N", "ko": "북"}, by=OWNER, at=AT)),
     ["objects.obj_lamp.wall: CODE_FORM"]),
    # the room and its walls
    ("a wall that lacks a field", lambda c: c["walls"][0].pop("finish"), ["walls.N: FIELDS"]),
    ("a wall's broken fact", lambda c: c["walls"][0].update(label={"origin": "design"}), ["walls.N.label: FIELDS"]),
    ("walls that are not walls", lambda c: c.update(walls=["x", "x", "x", "x"]), ["WALLS"]),
    ("a place key that is not one", lambda c: c.update(placeIds=["bad id!"]), ["PLACE_IDS"]),
    ("a place key that is not a string", lambda c: c.update(placeIds=[5]), ["PLACE_IDS"]),
    ("a place key twice", lambda c: c.update(placeIds=["L_ROOM", "L_ROOM"]), ["PLACE_IDS"]),
    # constraints
    ("a constraint that is not one", lambda c: c["constraints"].append("x"), ["constraints: NOT_A_CONSTRAINT"]),
    ("a constraint id that is not a string", lambda c: c["constraints"].append({"constraintId": 5}),
     ["constraints: NOT_A_CONSTRAINT"]),
    ("a count without equals", lambda c: c["constraints"][0].pop("equals"), ["constraints.cnt_sofa: FIELDS"]),
    ("a constraint of no known type", lambda c: c["constraints"][0].update(type="x"), ["constraints.cnt_sofa: FIELDS"]),
    ("a count's kind key that is not one", lambda c: c["constraints"][0].update(kindKey="Bad Key"),
     ["constraints.cnt_sofa: KIND_KEY"]),
    ("a count's kind key that is not a string", lambda c: c["constraints"][0].update(kindKey=5),
     ["constraints.cnt_sofa: KIND_KEY"]),
    ("a count below 0", lambda c: c["constraints"][0].update(equals=-1), ["constraints.cnt_sofa: EQUALS"]),
    ("a count above 99", lambda c: c["constraints"][0].update(equals=100), ["constraints.cnt_sofa: EQUALS"]),
    ("a count in words", lambda c: c["constraints"][0].update(equals="1"), ["constraints.cnt_sofa: EQUALS"]),
    ("a count that is a yes", lambda c: c["constraints"][0].update(equals=True), ["constraints.cnt_sofa: EQUALS"]),
    ("a count named as a relation", lambda c: c["constraints"][0].update(constraintId="rel_sofa"),
     ["constraints.rel_sofa: CONSTRAINT_ID"]),
    ("a constraint id out of form", lambda c: c["constraints"][0].update(constraintId="cnt_Bad"),
     ["constraints.cnt_Bad: CONSTRAINT_ID"]),
    ("a constraint nobody stated", lambda c: c["constraints"][0].update(stated=facts.unknown()),
     ["constraints.cnt_sofa: NOT_STATED"]),
    ("a constraint's broken fact", lambda c: c["constraints"][0].update(stated={"origin": "design"}),
     ["constraints.cnt_sofa.stated: FIELDS"]),
    ("a relation of no known kind", lambda c: c["constraints"][1].update({"is": "beside"}),
     ["constraints.rel_lamp_sofa: RELATION"]),
    ("a relation to an object not in the room", lambda c: c["constraints"][1].update(b="obj_none"),
     ["constraints.rel_lamp_sofa: RELATION_OBJECTS"]),
    ("a relation of an object to itself", lambda c: c["constraints"][1].update(b="obj_lamp"),
     ["constraints.rel_lamp_sofa: RELATION_OBJECTS"]),
    ("left of names the wall faced", lambda c: c["constraints"][1].update({"is": "left_of"}),
     ["constraints.rel_lamp_sofa: FACING"]),
    ("next to faces no wall", lambda c: c["constraints"][1].update(facing="N"), ["constraints.rel_lamp_sofa: FACING"]),
    ("a wall faced that is not one", lambda c: c["constraints"][1].update({"is": "left_of", "facing": "Q"}),
     ["constraints.rel_lamp_sofa: FACING"]),
    ("a constraint id twice", lambda c: c["constraints"].append(copy.deepcopy(c["constraints"][1])),
     ["CONSTRAINT_TWICE"]),
    ("two counts of one kind", lambda c: c["constraints"].append({**copy.deepcopy(c["constraints"][0]),
                                                                  "constraintId": "cnt_sofa_2"}), ["COUNT_TWICE"]),
    # questions
    ("a question that is not one", lambda c: c["questions"].append("x"), ["questions: NOT_A_QUESTION"]),
    ("a question id that is not a string", lambda c: c["questions"].append({"questionId": 5}),
     ["questions: NOT_A_QUESTION"]),
    ("a question that lacks a field", lambda c: c["questions"][0].pop("note"), ["questions.q_count_lamp: FIELDS"]),
    ("a question of another kind", lambda c: c["questions"][0].update(kind="relation"),
     ["questions.q_count_lamp: QUESTION"]),
    ("a question id out of form", lambda c: c["questions"][0].update(questionId="q_Bad"), ["questions.q_Bad: QUESTION"]),
    ("a question's kind key that is not one", lambda c: c["questions"][0].update(kindKey="Bad Key"),
     ["questions.q_count_lamp: KIND_KEY"]),
    ("a question's kind key that is not a string", lambda c: c["questions"][0].update(kindKey=5),
     ["questions.q_count_lamp: KIND_KEY"]),
    ("a question's objects as one string", lambda c: c["questions"][0].update(objects="obj_lamp"),
     ["questions.q_count_lamp: OBJECTS"]),
    ("a question's objects that are not ids", lambda c: c["questions"][0].update(objects=[5]),
     ["questions.q_count_lamp: OBJECTS"]),
    ("a question's objects that are not a list", lambda c: c["questions"][0].update(objects=5),
     ["questions.q_count_lamp: OBJECTS"]),
    ("a note that is not words", lambda c: c["questions"][0].update(note=5), ["questions.q_count_lamp: NOTE"]),
    ("a note that cannot be stored", lambda c: c["questions"][0].update(note="\ud800"),
     ["questions.q_count_lamp: NOTE"]),
    ("a question asked by nobody", lambda c: c["questions"][0].update(askedBy="nobody"),
     ["questions.q_count_lamp: ASKED"]),
    ("a question asked at no time", lambda c: c["questions"][0].update(askedAt="noon"),
     ["questions.q_count_lamp: ASKED"]),
    ("an open question with an answer",
     lambda c: c["questions"][0].update(answer={"count": 1, "by": OWNER, "at": AT}), ["questions.q_count_lamp: ANSWER"]),
    ("an answered question with no answer", lambda c: c["questions"][0].update(state="answered"),
     ["questions.q_count_lamp: ANSWER"]),
    ("an answer by a model", lambda c: c["questions"][0].update(state="answered",
                                                                 answer={"count": 1, "by": MODEL, "at": AT}),
     ["questions.q_count_lamp: ANSWER"]),
    ("an answer above 99", lambda c: c["questions"][0].update(state="answered",
                                                               answer={"count": 100, "by": OWNER, "at": AT}),
     ["questions.q_count_lamp: ANSWER"]),
    ("an answer at no time", lambda c: c["questions"][0].update(state="answered",
                                                                 answer={"count": 1, "by": OWNER, "at": "noon"}),
     ["questions.q_count_lamp: ANSWER"]),
    ("a question in no known state", lambda c: c["questions"][0].update(state="closed"),
     ["questions.q_count_lamp: STATE"]),
    ("a question asked twice", lambda c: c["questions"].append(copy.deepcopy(c["questions"][0])), ["QUESTION_TWICE"]),
]


@pytest.mark.parametrize(("what", "breaks", "expected"), MALFORMED, ids=[m[0] for m in MALFORMED])
def test_every_malformed_part_is_named_exactly_and_nothing_raises(what, breaks, expected):
    content = base()
    assert rooms.errors(content) == []
    breaks(content)
    assert rooms.errors(content) == expected


def test_an_answer_of_zero_is_an_answer():
    content = base()
    content["questions"][0].update(state="answered", answer={"count": 0, "by": OWNER, "at": AT})
    assert rooms.errors(content) == []


# --- the order and the thirds along a wall -------------------------------------------------------------------------


def _on_n(*placed):
    """Objects on wall N: (id, order or None, slot or None)."""
    ops = []
    for object_id, order, slot in placed:
        ops += [_add(object_id, "thing", "decor", {"en": "thing"}), _set(object_id, "wall", "N")]
        ops += [_set(object_id, "order", order)] if order is not None else []
        ops += [_set(object_id, "slot", slot)] if slot is not None else []
    return ops


def test_an_order_twice_is_one_error_and_its_slots_are_not_read():
    assert shape_errors(base(), *_on_n(("obj_a", 1, "right"), ("obj_b", 1, "left"))) == ["walls.N: ORDER_TWICE"]


def test_an_object_with_no_slot_breaks_no_run_and_a_wider_slot_never_starts_further_left():
    assert rooms.errors(_apply(base(), *_on_n(("obj_a", 1, "left"), ("obj_b", 2, None), ("obj_c", 3, "right")))) == []
    assert rooms.errors(_apply(base(), *_on_n(("obj_a", 1, "left centre right"), ("obj_b", 2, "centre right")))) == []
    assert shape_errors(base(), *_on_n(("obj_a", 1, "centre right"), ("obj_b", 2, "left centre right"))) == [
        "walls.N: SLOT_ORDER obj_b"]


# --- the count-constraint gate -------------------------------------------------------------------------------------


def test_the_gate_names_each_undecided_part_and_counts_only_decided_counts():
    content = rooms.apply_ops(rooms.new_room(KEY), [
        NAME, _add("obj_lamp", "lamp", "decor", {"en": "lamp"}),
        {"op": "add_constraint", "constraintId": "cnt_lamp", "type": "count", "kindKey": "lamp", "equals": 3,
         "stated": {"en": "three lamps"}},
        {"op": "ask_count", "questionId": "q_count_lamp", "kindKey": "lamp"}], by=READ, at=AT)
    assert rooms.approval_errors(content) == [
        {"code": "OBJECT_NOT_DECIDED", "objectId": "obj_lamp"},
        {"code": "CONSTRAINT_NOT_DECIDED", "constraintId": "cnt_lamp"},
        {"code": "OPEN_QUESTION", "questionId": "q_count_lamp"}]  # a suggested count is not counted


def test_a_decided_relation_passes_the_gate():
    content = base()
    content["questions"] = []
    assert rooms.approval_errors(content) == []


def test_an_object_whose_story_statements_disagree_is_not_decided():
    history = change(created(), [_set("obj_kitchen_window", "name", {"ko": "식탁"}, quote="식탁", paragraph="P0002",
                                      episode="1")])
    content = pending(history)
    window = obj(content, "obj_kitchen_window")
    assert window["name"]["origin"] == facts.SOURCE and len(window["name"]["others"]) == 1  # a second statement
    assert {"code": "OBJECT_NOT_DECIDED", "objectId": "obj_kitchen_window"} in rooms.approval_errors(content)


# --- setting a value -----------------------------------------------------------------------------------------------


def test_a_quote_never_replaces_a_design_or_a_suggestion_silently():
    quote = {"quote": "식탁", "paragraph": "P0002", "episode": "1"}
    designed = _apply(base(), _set("obj_sofa", "colour", {"en": "red"}))
    refused("NOT_UNKNOWN", _apply, designed, _set("obj_sofa", "colour", {"ko": "식탁"}, **quote))
    suggested = _apply(base(), _set("obj_sofa", "look", {"en": "worn"}), by=READ)
    refused("NOT_UNKNOWN", _apply, suggested, _set("obj_sofa", "look", {"ko": "식탁"}, **quote))


def test_words_are_bilingual_text_never_a_bare_string():
    refused("TEXT", _apply, base(), _add("obj_shelf", "shelf", "furniture", "shelf"))
    refused("TEXT", _apply, base(), _set("obj_sofa", "colour", "red"))
    refused("TEXT", _apply, base(), {"op": "add_constraint", "constraintId": "cnt_lamp", "type": "count",
                                     "kindKey": "lamp", "equals": 1, "stated": "one lamp"})


@pytest.mark.parametrize("field", ["objectId", "kindKey", "category", "permanence", "continuityEssential", "itemId"])
def test_a_key_field_is_never_set_as_a_value(field):
    refused("FIELD", _apply, base(), _set("obj_sofa", field, "x"))


def test_a_wall_and_the_room_take_only_their_own_values():
    refused("FIELD", _apply, base(), {"op": "set", "wall": "N", "field": "colour", "value": {"en": "red"}})
    refused("FIELD", _apply, base(), {"op": "set", "wall": "Q", "field": "label", "value": {"en": "red"}})
    refused("FIELD", _apply, base(), {"op": "set", "field": "roomType", "value": {"en": "kitchen"}})


# --- every operation's own refusal ---------------------------------------------------------------------------------


OWNER_ONLY = [
    ({"op": "clear", "object": "obj_sofa", "field": "colour"}, "clears a value"),
    ({"op": "remove_object", "object": "obj_sofa", "reason": "x"}, "removes an object"),
    ({"op": "set_key", "object": "obj_sofa", "field": "kindKey", "value": "couch"},
     "changes how an object is counted or classed"),
    ({"op": "remove_constraint", "constraint": "cnt_sofa"}, "removes a constraint"),
    ({"op": "answer_count", "question": "q_count_lamp", "count": 1}, "answers a question"),
    ({"op": "set_room", "field": "setting", "value": "interior"},
     "changes the room's type, setting, recurrence or place keys"),
]


@pytest.mark.parametrize(("op", "what"), OWNER_ONLY, ids=[o["op"] for o, _ in OWNER_ONLY])
def test_only_a_person_does_these_and_the_refusal_says_what(op, what):
    err = refused("OWNER_ONLY", _apply, base(), op, by=READ)
    assert str(err) == f"OWNER_ONLY: only a person {what}; a model, a read of a picture or a script suggests"


def test_an_object_is_added_once_and_removed_only_with_a_reason():
    refused("OBJECT_TWICE", _apply, base(), _add("obj_sofa", "sofa", "furniture", {"en": "sofa"}))
    refused("REASON", _apply, base(), {"op": "remove_object", "object": "obj_lamp"})
    removed = _apply(base(), {"op": "remove_object", "object": "obj_lamp", "reason": "not in this room"},
                     {"op": "remove_constraint", "constraint": "rel_lamp_sofa"})
    assert [o["objectId"] for o in removed["objects"]] == ["obj_door", "obj_sofa"]


def test_a_rejected_suggestion_keeps_its_reason_or_none():
    suggested = _apply(base(), _set("obj_sofa", "look", {"en": "worn"}), _set("obj_lamp", "look", {"en": "tall"}),
                       by=READ)
    out = _apply(suggested, {"op": "reject", "object": "obj_sofa", "field": "look", "reason": "it is new"},
                 {"op": "reject", "object": "obj_lamp", "field": "look"})
    assert obj(out, "obj_sofa")["look"]["others"][-1]["reason"] == "it is new"
    assert obj(out, "obj_lamp")["look"]["others"][-1]["reason"] == ""


def test_key_fields_change_only_by_set_key_and_only_these_four():
    out = _apply(base(), *({"op": "set_key", "object": "obj_sofa", "field": f, "value": v} for f, v in (
        ("kindKey", "couch"), ("permanence", "fixed"), ("continuityEssential", False), ("itemId", "item_sofa"))))
    assert {k: obj(out, "obj_sofa")[k] for k in ("kindKey", "permanence", "continuityEssential", "itemId")} == {
        "kindKey": "couch", "permanence": "fixed", "continuityEssential": False, "itemId": "item_sofa"}
    refused("FIELD", _apply, base(), {"op": "set_key", "object": "obj_sofa", "field": "category", "value": "decor"})


def test_room_fields_change_only_by_set_room_and_only_these_four():
    out = _apply(base(), *({"op": "set_room", "field": f, "value": v} for f, v in (
        ("roomType", "kitchen"), ("setting", "interior"), ("recurring", False), ("placeIds", ["L_KITCHEN"]))))
    assert (out["roomType"], out["setting"], out["recurring"], out["placeIds"]) == (
        "kitchen", "interior", False, ["L_KITCHEN"])
    refused("FIELD", _apply, base(), {"op": "set_room", "field": "name", "value": {"en": "x"}})


def test_constraints_are_added_once_and_of_a_known_type():
    refused("CONSTRAINT", _apply, base(), {"op": "add_constraint", "constraintId": "cnt_x", "type": "colour",
                                           "stated": {"en": "x"}})
    refused("CONSTRAINT_TWICE", _apply, base(), {"op": "add_constraint", "constraintId": "cnt_sofa", "type": "count",
                                                 "kindKey": "lamp", "equals": 1, "stated": {"en": "x"}})


def test_a_suggested_constraint_is_accepted_or_rejected_by_a_person_only():
    proposed = _apply(base(), {"op": "add_constraint", "constraintId": "cnt_lamp", "type": "count", "kindKey": "lamp",
                               "equals": 1, "stated": {"en": "one lamp"}}, by=READ)
    assert proposed["constraints"][-1]["stated"]["origin"] == facts.SUGGESTED
    accepted = _apply(proposed, {"op": "accept_constraint", "constraint": "cnt_lamp"})
    assert accepted["constraints"][-1]["stated"]["origin"] == facts.DESIGN
    assert [c["constraintId"] for c in accepted["constraints"]] == ["cnt_sofa", "rel_lamp_sofa", "cnt_lamp"]
    rejected = _apply(proposed, {"op": "reject_constraint", "constraint": "cnt_lamp", "reason": "two lamps"})
    assert [c["constraintId"] for c in rejected["constraints"]] == ["cnt_sofa", "rel_lamp_sofa"]
    refused("REVIEW_BY_PERSON", _apply, proposed, {"op": "reject_constraint", "constraint": "cnt_lamp"}, by=MODEL)
    refused("NOT_A_SUGGESTION", _apply, base(), {"op": "reject_constraint", "constraint": "cnt_sofa"})
    for kind in ("accept_constraint", "reject_constraint", "remove_constraint"):
        refused("NO_CONSTRAINT", _apply, base(), {"op": kind, "constraint": "cnt_none"})


def test_a_design_constraint_is_removed_and_a_story_constraint_never():
    removed = _apply(base(), {"op": "remove_constraint", "constraint": "cnt_sofa"})
    assert [c["constraintId"] for c in removed["constraints"]] == ["rel_lamp_sofa"]
    story = _apply(base(), {"op": "add_constraint", "constraintId": "cnt_table", "type": "count",
                            "kindKey": "dining_table", "equals": 1, "stated": {"ko": "식탁"}, "quote": "식탁",
                            "paragraph": "P0002", "episode": "1"})
    assert story["constraints"][-1]["stated"]["origin"] == facts.SOURCE
    refused("STORY_CONSTRAINT", _apply, story, {"op": "remove_constraint", "constraint": "cnt_table"})


def test_a_question_is_asked_once_with_its_objects_and_note():
    refused("QUESTION_TWICE", _apply, base(), {"op": "ask_count", "questionId": "q_count_lamp", "kindKey": "lamp"})
    out = _apply(base(), {"op": "ask_count", "questionId": "q_count_sofa", "kindKey": "sofa"},
                 {"op": "ask_count", "questionId": "q_count_door", "kindKey": "door", "objects": ["obj_door"],
                  "note": "one door?"}, by=MODEL)
    assert out["questions"][1:] == [
        {"questionId": "q_count_sofa", "kind": "count", "kindKey": "sofa", "objects": [], "note": "",
         "askedBy": MODEL, "askedAt": LATER, "state": "open", "answer": None},
        {"questionId": "q_count_door", "kind": "count", "kindKey": "door", "objects": ["obj_door"],
         "note": "one door?", "askedBy": MODEL, "askedAt": LATER, "state": "open", "answer": None}]


def test_an_answer_replaces_the_design_count_of_its_kind_and_keeps_every_other_constraint():
    content = _apply(base(),
                     {"op": "add_constraint", "constraintId": "cnt_lamp_one", "type": "count", "kindKey": "lamp",
                      "equals": 1, "stated": {"en": "one lamp"}},
                     {"op": "answer_count", "question": "q_count_lamp", "count": 2})
    assert content["constraints"][:2] == base()["constraints"]  # the sofa's count and the relation stay
    answer = content["constraints"][2]
    assert {k: answer[k] for k in ("constraintId", "type", "kindKey", "equals")} == {
        "constraintId": "cnt_lamp", "type": "count", "kindKey": "lamp", "equals": 2}
    assert answer["stated"]["text"] == {"en": "exactly 2: lamp"} and answer["stated"]["origin"] == facts.DESIGN
    assert len(content["constraints"]) == 3
    refused("NO_QUESTION", _apply, content, {"op": "answer_count", "question": "q_count_lamp", "count": 1})
    refused("NO_QUESTION", _apply, base(), {"op": "answer_count", "question": "q_count_none", "count": 1})


def test_an_answer_never_replaces_a_count_the_story_states():
    story = _apply(base(), {"op": "add_constraint", "constraintId": "cnt_lamp_story", "type": "count",
                            "kindKey": "lamp", "equals": 1, "stated": {"ko": "식탁"}, "quote": "식탁",
                            "paragraph": "P0002", "episode": "1"})
    assert shape_errors(story, {"op": "answer_count", "question": "q_count_lamp", "count": 2}) == ["COUNT_TWICE"]


def test_a_change_names_a_known_writer_a_time_and_at_least_one_operation():
    refused("WRITER", rooms.apply_ops, base(), [NAME], by="nobody", at=AT)
    refused("AT", rooms.apply_ops, base(), [NAME], by=OWNER, at="noon")
    refused("OPS", rooms.apply_ops, base(), [], by=OWNER, at=AT)


def test_a_change_that_makes_no_fact_still_names_a_known_writer_and_its_time():
    # a question makes no fact, so the fact rules cannot catch a bad writer or time: apply_ops does, before any operation
    ask = {"op": "ask_count", "questionId": "q_count_vase", "kindKey": "vase", "objects": [], "note": "how many?"}
    asked = rooms.apply_ops(base(), [ask], by=MODEL, at=AT)["questions"][-1]
    assert (asked["questionId"], asked["askedBy"], asked["askedAt"]) == ("q_count_vase", MODEL, AT)
    refused("WRITER", rooms.apply_ops, base(), [ask], by="nobody", at=AT)
    refused("AT", rooms.apply_ops, base(), [ask], by=MODEL, at="noon")


def test_an_owners_override_of_a_story_code_is_held_to_the_codes():
    err = refused("SHAPE", change, created(), [_set("obj_kitchen_window", "kind", "porthole", reason="not a window")])
    assert err.detail["errors"] == ["objects.obj_kitchen_window.kind: CODE"]
    kind = obj(pending(change(created(), [_set("obj_kitchen_window", "kind", "door", reason="it is a door")])),
               "obj_kitchen_window")["kind"]
    assert kind["origin"] == facts.SOURCE and kind["override"]["text"] == {"en": "door"}
    assert (rooms.code_of(kind), rooms.canon_code(kind)) == ("door", "door")


# --- versions and their decisions ----------------------------------------------------------------------------------


def test_the_digest_is_sha256_of_sorted_compact_utf8_json():
    assert rooms.digest({"b": 1, "a": "부엌"}) == hashlib.sha256('{"a":"부엌","b":1}'.encode("utf-8")).hexdigest()
    with pytest.raises(ValueError):
        rooms.digest({"x": float("nan")})


def test_the_documents_of_a_create_a_change_and_an_approval():
    ops = [NAME, _add("obj_sofa", "sofa", "furniture", {"en": "sofa"})]
    made = rooms.create(KEY, ops, by=OWNER, at=AT, reason="a room")
    head, version, decision = (w["data"] for w in made["writes"])
    assert [(w["path"], w["op"]) for w in made["writes"]] == [("", "create"), ("versions/1", "create"),
                                                              ("decisions/1", "create")]
    assert {k: version[k] for k in version if k != "content"} == {
        "schema": "rc4.room_record.version.v1", "roomKey": KEY, "number": 1, "basedOn": None, "state": "pending",
        "approval": None}
    assert decision == {"schema": "rc4.room_record.decision.v1", "n": 1, "kind": "create", "version": 1, "by": OWNER,
                        "at": AT, "reason": "a room", "previous": None, "contentDigest": rooms.digest(version["content"]),
                        "ops": ops}
    assert head == {"schema": "rc4.room_record.head.v1", "roomKey": KEY, "approved": None, "pending": 1, "last": 1,
                    "decisions": 1, "lastDecision": rooms.digest(decision), "approvedIdentity": None}
    rename = [{"op": "set", "field": "name", "value": {"en": "renamed"}}]
    changed = rooms.change(made["history"], rename, decisions=1, by=OWNER, at=LATER, reason="renamed")
    assert [(w["path"], w["op"]) for w in changed["writes"]] == [("", "set"), ("versions/1", "set"),
                                                                 ("decisions/2", "create")]
    assert changed["writes"][2]["data"]["ops"] == rename
    approved = approve(changed["history"])
    reopened = rooms.change(approved, rename, decisions=3, by=OWNER, at=LATER, reason="again")
    assert [(w["path"], w["op"]) for w in reopened["writes"]] == [("", "set"), ("versions/2", "create"),
                                                                  ("decisions/4", "create")]
    assert reopened["writes"][1]["data"]["basedOn"] == 1


def test_a_decision_names_a_known_writer_a_time_and_a_reason():
    refused("REASON", rooms.create, KEY, [NAME], by=OWNER, at=AT, reason=" ")
    history = created()
    args = {"version": 1, "decisions": 1, "by": OWNER, "at": LATER, "reason": "x", "approvers": APPROVERS,
            "session_ref": REF}
    for fn, extra in ((rooms.approve, {}), (rooms.discard, {})):
        refused("WRITER", fn, history, **{**args, **extra, "by": "nobody"})
        refused("AT", fn, history, **{**args, **extra, "at": "noon"})
        refused("REASON", fn, history, **{**args, **extra, "reason": ""})
        refused("STALE", fn, history, **{**args, **extra, "decisions": 0})
        refused("NOT_PENDING", fn, history, **{**args, **extra, "version": 2})
        broken = copy.deepcopy(history)
        broken["decisions"][0]["reason"] = "rewritten"
        refused("HISTORY", fn, broken, **{**args, **extra})


# --- the seal of a history -----------------------------------------------------------------------------------------


def reseal(history):
    """A tampered history with its chain and its head made consistent again, so only the tampering itself shows."""
    previous = None
    for entry in history["decisions"]:
        if isinstance(entry, dict):
            entry["previous"] = previous
            previous = rooms.digest(entry)
    history["head"].update(decisions=len(history["decisions"]), lastDecision=previous)
    return history


def _entry(history, **fields):
    """A copy of the last decision with other fields."""
    return {**copy.deepcopy(history["decisions"][-1]), "n": len(history["decisions"]) + 1, **fields}


def three():
    """Created, approved, and a pending change: versions 1 (approved) and 2 (pending), three decisions."""
    return change(approve(created()), [{"op": "set", "field": "name", "value": {"en": "renamed"}}])


def test_a_production_read_counts_only_an_approval_marked_verified():
    approved = approve(created())
    assert rooms.approved_room(approved, root="projects/p1", production=True) == {
        "schema": rooms.READ_SCHEMA, "kind": "rc4.room_record", "state": "not_approved", "roomKey": KEY,
        "why": "unverified"}
    # nothing marks an approval verified before design A; a history that says so, sealed, is what production counts
    verified = copy.deepcopy(approved)
    verified["decisions"][-1]["approval"]["identity"] = rooms.VERIFIED
    verified["versions"][0]["approval"]["identity"] = rooms.VERIFIED
    verified["head"]["approvedIdentity"] = rooms.VERIFIED
    reseal(verified)
    assert rooms.history_errors(verified) == []
    read = rooms.approved_room(verified, root="projects/p1", production=True)
    assert read["state"] == "approved" and read["approval"]["identity"] == "verified"


def test_an_approved_version_that_no_longer_passes_the_gate_breaks_the_seal():
    """Review-d L-1: the seal re-runs the approval gate on every approved version, not only on the decision."""
    h = approve(created())
    undecided = rooms.change(h, [_add("obj_lamp_x", "lamp", "decor", {"en": "lamp"})], decisions=2, by=MODEL,
                             at=LATER, reason="x")["history"]["versions"][1]["content"]
    assert rooms.approval_errors(undecided) and not rooms.errors(undecided)
    h["versions"][0]["content"] = copy.deepcopy(undecided)
    h["decisions"][1]["contentDigest"] = rooms.digest(undecided)
    assert rooms.history_errors(reseal(h)) == ["versions.1: NOT_APPROVABLE"]
    assert rooms.approved_room(h, root="projects/p1")["state"] == "broken"
    pending = change(approve(created()), [_add("obj_lamp_x", "lamp", "decor", {"en": "lamp"})], by=MODEL)
    assert rooms.history_errors(pending) == []  # a pending version may still have undecided values


def test_the_seal_names_each_tampering_exactly():
    assert rooms.history_errors(three()) == []

    h = three()
    h["decisions"][1] = "x"
    assert rooms.history_errors(h) == ["decisions.2: ENTRY"]

    h = three()
    h["decisions"][1]["n"] = 5
    assert rooms.history_errors(h) == ["decisions.2: ENTRY"]

    h = three()  # a second create, of the pending version
    h["decisions"].append(_entry(h, kind="create", version=2, contentDigest="0" * 64))
    assert rooms.history_errors(reseal(h)) == ["decisions.4: STEP"]

    h = approve(created())  # the approved version approved again
    h["decisions"].append(_entry(h))
    assert rooms.history_errors(reseal(h)) == ["decisions.3: STEP"]

    h = approve(created())
    h["decisions"][1]["by"] = "model:step3"
    assert rooms.history_errors(reseal(h)) == ["decisions.2: BY"]

    h = three()  # the change opens version 3, skipping 2
    h["decisions"][2]["version"] = 3
    errs = rooms.history_errors(reseal(h))
    assert errs[0] == "decisions.3: STEP" and "HEAD" in errs

    h = three()
    h["versions"].append("x")
    assert rooms.history_errors(h) == ["VERSIONS"]

    h = three()
    h["versions"].append(copy.deepcopy(h["versions"][0]))
    assert rooms.history_errors(h) == ["VERSIONS"]

    h = three()
    h["versions"][0]["schema"] = "rc4.room.v1"
    assert rooms.history_errors(h) == ["versions.1: VERSION"]

    h = three()  # a version no decision made, otherwise well formed
    h["versions"].append({**copy.deepcopy(h["versions"][1]), "number": 7})
    assert rooms.history_errors(h) == ["VERSIONS", "versions.7: VERSION"]

    h = three()  # content that breaks the rules, sealed as if a decision made it
    h["versions"][1]["content"] = {"x": 1}
    h["decisions"][2]["contentDigest"] = rooms.digest({"x": 1})
    assert rooms.history_errors(reseal(h)) == ["versions.2: SHAPE"]


def test_a_history_whose_only_decision_is_not_a_create_opens_nothing():
    made = created()
    entry = {**made["decisions"][0], "kind": "change"}
    head = {"schema": "rc4.room_record.head.v1", "roomKey": KEY, "approved": None, "pending": None, "last": 0,
            "decisions": 1, "lastDecision": rooms.digest(entry), "approvedIdentity": None}
    history = {"head": head, "versions": made["versions"], "decisions": [entry]}
    assert rooms.history_errors(history) == ["decisions.1: STEP", "VERSIONS", "versions.1: VERSION"]


# --- K-4, field by field -------------------------------------------------------------------------------------------


def test_the_read_sorts_each_wall_by_order_and_shows_each_value_as_stated():
    history = rooms.create(KEY, [
        NAME, {"op": "set", "field": "sizeNote", "value": {"en": "small"}},
        {"op": "set", "wall": "N", "field": "label", "value": {"en": "the window wall"}},
        {"op": "set", "wall": "N", "field": "finish", "value": {"en": "white paint"}},
        *_on_n(("obj_b", 2, None), ("obj_c", None, None), ("obj_a", 1, None)),
        _add("obj_door", "door", "structural", {"en": "door"}), _set("obj_door", "kind", "door")],
        by=OWNER, at=AT, reason="a room", room_type="kitchen", setting="interior", place_ids=["L_KITCHEN"])["history"]
    read = rooms.approved_room(approve(history), root="projects/p1")
    assert set(read) == {"schema", "kind", "state", "roomKey", "version", "approval", "placeIds", "name", "sizeNote",
                         "roomType", "setting", "walls", "unplaced", "counts", "openings", "constraints"}
    assert (read["roomType"], read["setting"], read["placeIds"]) == ("kitchen", "interior", ["L_KITCHEN"])
    assert read["sizeNote"] == {"value": {"en": "small"}, "stated": {"en": "small"}, "origin": facts.DESIGN,
                                "differsFromStory": False}
    north = read["walls"]["N"]
    assert north["label"]["stated"] == {"en": "the window wall"} and north["finish"]["stated"] == {"en": "white paint"}
    assert [o["objectId"] for o in north["objects"]] == ["obj_a", "obj_b", "obj_c"]
    first = north["objects"][0]
    assert {k: first[k] for k in ("objectId", "kindKey", "category", "permanence", "continuityEssential", "itemId",
                                  "origin")} == {
        "objectId": "obj_a", "kindKey": "thing", "category": "decor", "permanence": "movable",
        "continuityEssential": False, "itemId": None, "origin": facts.DESIGN}
    assert first["wall"] == {"value": "N", "stated": "N", "origin": facts.DESIGN, "differsFromStory": False}
    assert read["openings"] == [{
        "objectId": "obj_door",
        "kind": {"value": "door", "stated": "door", "origin": facts.DESIGN, "differsFromStory": False},
        "leadsTo": {"value": None, "stated": None, "origin": facts.UNKNOWN, "differsFromStory": False}}]


def test_an_openings_leads_to_is_read_as_its_code():
    history = rooms.create(KEY, [NAME, _add("obj_door", "door", "structural", {"en": "door"}),
                                 _set("obj_door", "kind", "door"), _set("obj_door", "leadsTo", rooms.OUTSIDE)],
                           by=OWNER, at=AT, reason="a room")["history"]
    read = rooms.approved_room(approve(history), root="projects/p1")
    assert read["openings"][0]["leadsTo"] == {"value": "outside", "stated": "outside", "origin": facts.DESIGN,
                                              "differsFromStory": False}


def test_the_read_shows_the_owners_override_of_a_story_word():
    history = change(created(), [_set("obj_kitchen_window", "name", {"ko": "큰 창문"}, reason="a wider window")])
    read = rooms.approved_room(approve(history), root="projects/p1")
    window = read["walls"]["N"]["objects"][0]
    assert window["name"] == {"value": {"ko": "큰 창문"}, "stated": {"ko": "큰 창문"}, "origin": facts.SOURCE,
                              "differsFromStory": True}
