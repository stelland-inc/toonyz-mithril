"""RC4 E-1 (owner decision: option A, E1-Q2 to E1-Q7, 2026-11-18): the source rule (D10 S1) no longer hides the
physical rules from ``accept_staged`` and from demotion.

An event that cites no paragraph of its scene is still never applied on its own, but every rule of the event is
evaluated: an impossible or unmapped change carries its ``NOT_ACCEPTABLE`` rule next to ``CHANGE_WITHOUT_SOURCE``, so
the owner cannot accept it (AM-9, M97) and a demotion never applies it; a side change carries ``SIDE_CHANGE``, which a
demotion never applies (C-3). A valid unsourced change is accepted as before (OD-1).

Each case stages one event in S02's SH005 on the synthetic room (generic wording; no client text)."""

import copy

import pytest

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char

SID, SHOT = "S02_MEETING", "SH005"
PHONE, BAG, DOOR = "I_HOST_PHONE", "p_host_bag", "obj_door"
REFS = ["P0036"]  # a paragraph of S02 in the synthetic beats
CWS = "CHANGE_WITHOUT_SOURCE"
DEMOTED = {CWS: "S1"}
OWNER = {"uid": "owner-1"}


def _base():
    g = s.ref_s02()
    g["scene"]["shots"] = [g["scene"]["shots"][0], s.shot(SHOT, [], kind="cut_in")]
    return g


def _prop(g, pid, **kw):
    p = next(x for x in g["scene"]["entry"]["props"] if x["prop_id"] == pid)
    p.update({"zone": None, "holder": None, "contained_in": None, "carry": None})
    p.update(kw)
    return g


def _person(g, cid, zone, present=True):
    chars = g["scene"]["entry"]["characters"]
    old = next(c for c in chars if c["entity_id"] == cid)
    chars[:] = [c for c in chars if c["entity_id"] != cid] + [char(cid, zone, present=present,
                                                                    outfit=old.get("outfit", ""))]
    return g


def _door(g, state):
    g["scene"]["entry"]["openings"] = [{"opening_id": DOOR, "state": state}]
    return g


# name: (setup, event fields, the rule the sourced event raises; None = valid)
CASES = {
    "V0_valid_put_in": (lambda g: _prop(_prop(g, PHONE, holder=HOST, carry="hand"), BAG, zone="z_bed"),
                        dict(verb="put_down", actor=HOST, target=PHONE, to=BAG), None),
    "E01_put_in_far_bag": (lambda g: _prop(_prop(g, PHONE, holder=HOST, carry="hand"), BAG, zone="z_door"),
                           dict(verb="put_down", actor=HOST, target=PHONE, to=BAG), "NOT_REACHABLE"),
    "E02_put_in_not_held": (lambda g: _prop(_prop(g, PHONE, zone="z_nightstand"), BAG, zone="z_bed"),
                            dict(verb="put_down", actor=HOST, target=PHONE, to=BAG), "NOT_HOLDING"),
    "E03_pick_up_far": (lambda g: _prop(g, PHONE, zone="z_desk"),
                        dict(verb="pick_up", actor=HOST, target=PHONE), "NOT_REACHABLE"),
    "E04_take_out_far_bag": (lambda g: _prop(_prop(g, BAG, zone="z_door"), PHONE, contained_in=BAG),
                             dict(verb="pick_up", actor=HOST, target=PHONE), "NOT_REACHABLE"),
    "E05_pick_up_held_by_other": (lambda g: _prop(_person(g, VISITOR, "z_bed"), BAG, holder=VISITOR, carry="hand"),
                                  dict(verb="pick_up", actor=HOST, target=BAG), "HELD_BY_OTHER"),
    "E06_hand_over_to_absent": (lambda g: _prop(g, PHONE, holder=HOST, carry="hand"),
                                dict(verb="hand_over", actor=HOST, target=PHONE, to=VISITOR), "ACTOR_ABSENT"),
    "E07_hand_over_not_held": (lambda g: _prop(_person(g, VISITOR, "z_bed"), PHONE, zone="z_nightstand"),
                               dict(verb="hand_over", actor=HOST, target=PHONE, to=VISITOR), "NOT_HOLDING"),
    "E08_hand_over_through_closed_door": (
        lambda g: _prop(_person(_person(_door(g, "closed"), HOST, "z_door"), VISITOR, "ext_z_door"), PHONE,
                        holder=HOST, carry="hand"),
        dict(verb="hand_over", actor=HOST, target=PHONE, to=VISITOR), "CONTACT_NOT_ADJACENT"),
    "E09_cross_closed_door": (lambda g: _person(_door(g, "closed"), HOST, "z_door"),
                              dict(verb="cross", actor=HOST, target=DOOR, to="ext_z_door"), "DOOR_PASSAGE_CLOSED"),
    "E10_cross_from_bed": (lambda g: _person(_door(g, "open"), HOST, "z_bed"),
                           dict(verb="cross", actor=HOST, target=DOOR, to="ext_z_door"), "OPENING_NOT_ADJACENT"),
    "E11_enter_while_present": (lambda g: _person(g, HOST, "z_bed"),
                                dict(verb="enter", actor=HOST, to="z_desk"), "ENTER_WHILE_PRESENT"),
    "E12_enter_unmapped_zone": (lambda g: g, dict(verb="enter", actor=VISITOR, to="z_garden"), "ZONE_UNMAPPED"),
    "E13_block_closed_door": (lambda g: _person(_door(g, "closed"), VISITOR, "ext_z_door"),
                              dict(verb="block", actor=VISITOR, target=DOOR), "BLOCK_CLOSED_DOOR"),
    "E14_open_open_door": (lambda g: _person(_door(g, "open"), HOST, "z_door"),
                           dict(verb="open", actor=HOST, target=DOOR), "ALREADY_OPEN"),
    "E15_container_cycle": (lambda g: _prop(_prop(g, BAG, holder=HOST, carry="hand"), PHONE, contained_in=BAG),
                            dict(verb="put_down", actor=HOST, target=BAG, to=PHONE), "CONTAINER_CYCLE"),
    "E16_valid_side_change": (lambda g: _person(_door(g, "open"), HOST, "z_door"),
                              dict(verb="cross", actor=HOST, target=DOOR, to="ext_z_door"), "SIDE_CHANGE"),
}
IMPOSSIBLE = [k for k, (_s, _e, rule) in CASES.items() if rule not in (None, "SIDE_CHANGE")]
UNSOURCED_GATED = [k for k, (_s, _e, rule) in CASES.items() if rule is not None]


def _graph(name, refs):
    setup, fields, _rule = CASES[name]
    g = setup(_base())
    g["scene"]["shots"][1]["events"] = [s.ev(fields["verb"], fields.get("actor"), target=fields.get("target"),
                                             to=fields.get("to"), refs=refs)]
    return g


def _input(g):
    return s.scene_input(g, SID, release="all")


def _item(result):
    return next((i for i in result.get("reviewItems") or [] if i.get("kind") == "event" and i.get("shot") == SHOT
                 and i.get("eventIndex") == 0), None)


def _where(state):
    return ({cid: (c.get("present"), c.get("zone")) for cid, c in state["characters"].items()},
            {pid: (p.get("zone"), p.get("holder"), p.get("contained_in")) for pid, p in state["props"].items()},
            {oid: (o.get("position"), o.get("blockedBy")) for oid, o in state["openings"].items()})


def _start_and_exit(result):
    return _where(result["states"][1]), _where(result["effectiveExit"])


def _owner_record(item):
    return v2.build_answer_record(item, "accept_staged", reason="the owner checked the staging", by=OWNER,
                                  at="2026-11-18T10:00:00Z", direction_digest="d1")


@pytest.mark.parametrize("name", list(CASES))
def test_a_sourced_event_raises_only_its_own_rule(name):
    item = _item(v2.evaluate_scene(_input(_graph(name, REFS)), None))
    rule = CASES[name][2]
    assert (item["rules"] if item else None) == ([rule] if rule else None)


@pytest.mark.parametrize("name", list(CASES))
def test_an_unsourced_event_carries_the_source_rule_first_and_every_physical_rule(name):
    item = _item(v2.evaluate_scene(_input(_graph(name, [])), None))
    rule = CASES[name][2]
    assert item["rules"] == ([CWS, rule] if rule else [CWS])


def test_the_owner_is_told_the_physical_reason_too():
    item = _item(v2.evaluate_scene(_input(_graph("E01_put_in_far_bag", [])), None))
    assert "no paragraph of this scene" in item["message"] and "out of reach" in item["message"]


@pytest.mark.parametrize("name", IMPOSSIBLE)
def test_an_unsourced_impossible_change_cannot_be_accepted(name):
    item = _item(v2.evaluate_scene(_input(_graph(name, [])), None))
    assert v2.answerable(item) == ["keep_inherited", "restage"]
    with pytest.raises(ValueError, match="not offered"):
        _owner_record(item)


@pytest.mark.parametrize("name", IMPOSSIBLE)
def test_a_raw_accept_of_an_unsourced_impossible_change_applies_nothing(name):
    g = _graph(name, [])
    first = v2.evaluate_scene(_input(g), None)
    item = _item(first)
    answer = {"answer": "accept_staged", "answerId": "raw-1", "inheritedValue": item["inherited"],
              "stagedValue": item["staged"]}
    after = v2.evaluate_scene(_input(copy.deepcopy(g)), None, answers={item["id"]: answer})
    start, end = _start_and_exit(after)
    assert start == end and after["status"] == "review"
    assert _start_and_exit(after) == _start_and_exit(first)


@pytest.mark.parametrize("name", UNSOURCED_GATED)
def test_a_demotion_never_applies_an_unsourced_impossible_change_or_side_change(name):
    g = _graph(name, [])
    item = _item(v2.evaluate_scene(_input(g), None))
    assert cal.gates(item, DEMOTED)
    result = cal.enforce(v2.evaluate_scene, _input(copy.deepcopy(g)), None, answers={}, enforcement=DEMOTED)
    start, end = _start_and_exit(result)
    assert start == end and result["status"] == "review"
    assert not _item(result).get("demoted")
    assert "STATE_DEMOTED" not in {f["rule"] for f in result["findings"]}


def test_a_valid_unsourced_change_is_still_accepted_by_the_owner_and_by_a_demotion_v0():
    g = _graph("V0_valid_put_in", [])
    item = _item(v2.evaluate_scene(_input(g), None))
    assert v2.answerable(item) == list(v2.ANSWERS)
    owner = v2.evaluate_scene(_input(copy.deepcopy(g)), None, answers={item["id"]: _owner_record(item)})
    assert owner["status"] == "accepted"
    assert owner["effectiveExit"]["props"][PHONE]["contained_in"] == BAG
    assert owner["effectiveExit"]["prov"][f"event:{SHOT}:0"]["provenance"] == "owner"
    demoted = cal.enforce(v2.evaluate_scene, _input(copy.deepcopy(g)), None, answers={}, enforcement=DEMOTED)
    assert demoted["status"] == "accepted" and _item(demoted)["demoted"]["rules"] == [CWS]
    assert demoted["effectiveExit"]["props"][PHONE]["contained_in"] == BAG


def test_the_owner_may_accept_an_unsourced_side_change_knowingly_e16():
    g = _graph("E16_valid_side_change", [])
    item = _item(v2.evaluate_scene(_input(g), None))
    assert item["rules"] == [CWS, "SIDE_CHANGE"] and v2.answerable(item) == list(v2.ANSWERS)
    after = v2.evaluate_scene(_input(copy.deepcopy(g)), None, answers={item["id"]: _owner_record(item)})
    assert after["status"] == "accepted"
    assert after["effectiveExit"]["characters"][HOST]["zone"] == "ext_z_door"
    # Q2 (b): the accepted event is applied by the force path, with the owner's provenance on the event (AM-9).
    assert after["effectiveExit"]["prov"][f"event:{SHOT}:0"]["provenance"] == "owner"
