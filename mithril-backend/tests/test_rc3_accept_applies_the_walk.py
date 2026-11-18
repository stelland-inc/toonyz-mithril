"""RC4 O-1 (owner decisions: option A, O1-Q2 to O1-Q4, 2026-11-18): what an accepted event applies.

An accepted event whose walk ran in full (a valid unsourced change, or a sourced side change) keeps **the walk's own
result**, so a ``cross`` with no ``to`` lands on the far side and ``block``/``unblock`` set and clear the interaction.
The attribute provenance it wrote is the answer's (``owner``, or ``demoted``; AM-9). Every accepted event ends its
actor's "until action" conditions, as a valid event does. A rule raised inside a verb (``OUTFIT_WITHOUT_SOURCE``)
still forces the staged result, with the answer's provenance. Synthetic fixtures (generic wording)."""

import copy

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR
from tests.test_rc3_e1_force_path import BAG, DOOR, PHONE, REFS, SHOT, _base, _door, _input, _owner_record, _person, _prop

CWS = "CHANGE_WITHOUT_SOURCE"
STARTLED = {"text": "startled", "kind": "temporary", "until": "action"}


def _scene(setup, events):
    g = setup(_base())
    g["scene"]["shots"][1]["events"] = events
    return g


def _ev(verb, actor, refs, **kw):
    return s.ev(verb, actor, refs=refs, **kw)


def _startled(g, cid=HOST):
    next(c for c in g["scene"]["entry"]["characters"] if c["entity_id"] == cid)["conditions"] = [dict(STARTLED)]
    return g


def _accept(g, demotion=False):
    """Accept every open SH005 event item that offers it: by the owner, or by a demotion of CHANGE_WITHOUT_SOURCE."""
    if demotion:
        return cal.enforce(v2.evaluate_scene, _input(copy.deepcopy(g)), None, answers={}, enforcement={CWS: "S1"})
    first = v2.evaluate_scene(_input(g), None)
    answers = {i["id"]: _owner_record(i) for i in first["reviewItems"]
               if i.get("kind") == "event" and i.get("shot") == SHOT and "accept_staged" in v2.answerable(i)}
    assert answers
    return v2.evaluate_scene(_input(copy.deepcopy(g)), None, answers=answers)


def _prov(result, key):
    return result["effectiveExit"]["prov"].get(key) or {}


def test_a_cross_with_no_to_lands_on_the_far_side_and_reach_is_judged_after_it_f1():
    g = _scene(lambda g: _prop(_person(_door(g, "open"), HOST, "z_door"), PHONE, zone="z_desk"),
               [_ev("cross", HOST, [], target=DOOR)])
    g["scene"]["shots"].append(s.shot("SH006", [_ev("pick_up", HOST, REFS, target=PHONE)], kind="cut_in"))
    result = _accept(g)
    assert result["states"][2]["characters"][HOST]["zone"] == "ext_z_door"  # never "no zone"
    assert "NOT_REACHABLE" in {f["rule"] for f in result["findings"] if f.get("shot") == "SH006"}
    assert result["status"] == "review"
    zone = _prov(result, f"c:{HOST}:zone")
    assert zone["provenance"] == "owner" and zone["evidence"]["shot"] == SHOT and zone["evidence"]["eventIndex"] == 0


def test_an_accepted_block_and_unblock_set_and_clear_the_interaction_f3_f4():
    g = _scene(lambda g: _person(_door(g, "open"), VISITOR, "ext_z_door"), [_ev("block", VISITOR, [], target=DOOR)])
    x = _accept(g)["effectiveExit"]
    assert x["characters"][VISITOR]["interaction"] == {"with": DOOR, "kind": "blocking"}
    assert x["openings"][DOOR] == {"position": "ajar", "blockedBy": VISITOR}
    g = _scene(lambda g: _person(_door(g, "open"), VISITOR, "ext_z_door"),
               [_ev("block", VISITOR, REFS, target=DOOR), _ev("unblock", VISITOR, [], target=DOOR)])
    x = _accept(g)["effectiveExit"]
    assert x["characters"][VISITOR]["interaction"] is None and x["openings"][DOOR]["blockedBy"] is None


def test_an_accepted_event_ends_until_action_conditions_owner_and_demotion_f5():
    g = _scene(lambda g: _startled(_prop(g, PHONE, zone="z_bed")), [_ev("pick_up", HOST, [], target=PHONE)])
    for demotion in (False, True):
        result = _accept(g, demotion=demotion)
        assert result["effectiveExit"]["props"][PHONE]["holder"] == HOST
        assert result["effectiveExit"]["characters"][HOST]["conditions"] == []
        assert _prov(result, f"c:{HOST}:condition:startled")["provenance"] == "condition_end"


def test_an_accepted_sourced_side_change_also_ends_them_and_its_zone_is_the_owners_f10():
    g = _scene(lambda g: _startled(_person(_door(g, "open"), HOST, "z_door")),
               [_ev("cross", HOST, REFS, target=DOOR, to="ext_z_door")])
    result = _accept(g)
    host = result["effectiveExit"]["characters"][HOST]
    assert host["zone"] == "ext_z_door" and host["conditions"] == []
    assert _prov(result, f"c:{HOST}:zone")["provenance"] == "owner"


def test_the_attribute_provenance_is_the_answers_owner_or_demoted_f2_f6_f8():
    cases = [
        (lambda g: _person(_door(g, "open"), HOST, "z_door"), _ev("cross", HOST, [], target=DOOR, to="ext_z_door"),
         f"c:{HOST}:zone", False),
        (lambda g: g, _ev("enter", VISITOR, [], to="z_door"), f"c:{VISITOR}:presence", True),
        (lambda g: _prop(_person(g, VISITOR, "z_bed"), PHONE, holder=HOST, carry="hand"),
         _ev("hand_over", HOST, [], target=PHONE, to=VISITOR), f"p:{PHONE}:holder", True),
    ]
    for setup, event, key, demotable in cases:
        g = _scene(setup, [event])
        owner = _prov(_accept(g), key)
        assert owner["provenance"] == "owner" and owner["evidence"]["answerId"], key
        if demotable:
            demoted = _prov(_accept(g, demotion=True), key)
            assert demoted["provenance"] == "demoted" and demoted["evidence"]["answerId"], key


def test_only_the_accepted_events_own_provenance_is_rewritten():
    # SH005: a sourced valid entrance (event 0), then an unsourced valid put-in the owner accepts (event 1).
    g = _scene(lambda g: _prop(_prop(g, PHONE, holder=HOST, carry="hand"), BAG, zone="z_bed"),
               [_ev("enter", VISITOR, REFS, to="z_door"), _ev("put_down", HOST, [], target=PHONE, to=BAG)])
    result = _accept(g)
    presence = _prov(result, f"c:{VISITOR}:presence")
    assert presence["provenance"] == "event" and presence["evidence"]["eventIndex"] == 0
    assert result["effectiveExit"]["props"][PHONE]["contained_in"] == BAG


def test_a_rule_inside_the_verb_still_forces_the_outfit_with_the_owners_provenance():
    g = _scene(lambda g: g, [_ev("change_outfit", HOST, [], outfit="raincoat")])
    first = v2.evaluate_scene(_input(g), None)
    item = next(i for i in first["reviewItems"] if i.get("shot") == SHOT)
    assert item["rules"] == ["OUTFIT_WITHOUT_SOURCE"]
    result = v2.evaluate_scene(_input(copy.deepcopy(g)), None, answers={item["id"]: _owner_record(item)})
    host = result["effectiveExit"]["characters"][HOST]
    assert host["outfit"] == "raincoat" and host["outfitChanged"] is True
    assert _prov(result, f"c:{HOST}:outfit")["provenance"] == "owner"
    stamped = v2.scene_record(g, result)["graph"]
    assert HOST in v2._outfits_changed_in_scene(stamped, stamped["stamp"]["reader"])
