"""U2-O1 option B (owner decisions U2O1-D1 to D5, 2026-11-18): a carried-over object keeps its description. A prop the
scene inherits (release ``none`` or ``positions``, or an episode opening's carried objects) and stages under the same ID
takes its inherited description when that one is non-empty; a reply that wrote another one is recorded as a
``DESCRIPTION_KEPT`` record finding, never a review item. An empty inherited description takes the reply's. It runs
after every item of the entry composition, so items and answers are as before (C-1); the reply is never edited (D5).
Offline and $0; REF S02 to S03 (S03 inherits the phone in the worn bag) and a synthetic episode opening."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.test_rc3_state_v2_episode_entry import BAG_WORN, PHONE_IN_BAG, _host, _open, _visitor

M02, M03 = "S02_MEETING", "S03_WARNING"
PHONE, BAG = "I_HOST_PHONE", "p_host_bag"
EARLIER = "the host's phone"
NEW_TEXT = "a phone with a cracked screen"


def prop(g, pid):
    return next(p for p in g["scene"]["entry"]["props"] if p["prop_id"] == pid)


def s02(edit=None):
    g = s.ref_s02()
    if edit:
        edit(g)
    return v2.evaluate_scene(s.scene_input(g, M02, release="all"), None)


def s03(previous, edit=None, release="none", answers=None):
    g = s.ref_s03()
    if edit:
        edit(g)
    res = v2.evaluate_scene(s.scene_input(g, M03, release=release), previous["effectiveExit"], answers=answers)
    return res, g


def redescribe(text, pid=PHONE):
    return lambda g: prop(g, pid).update(description=text)


def kept(res):
    return [f for f in res["findings"] if f["rule"] == v2.DESCRIPTION_KEPT]


def entry_text(res, pid=PHONE):
    return res["reader"]["entry"]["props"][pid]["description"]


def exit_text(res, pid=PHONE):
    return res["effectiveExit"]["props"][pid]["description"]


def test_a_carried_over_object_keeps_its_description_and_the_difference_is_recorded():
    base, _ = s03(s02())
    res, g = s03(s02(), redescribe(NEW_TEXT))
    assert entry_text(res) == EARLIER and exit_text(res) == EARLIER
    [finding] = kept(res)
    assert finding["level"] == "record" and finding["entity"] == PHONE and finding["attribute"] == "description"
    assert finding["evidence"] == {"inherited": EARLIER, "staged": NEW_TEXT}
    # Never a review item, never a gate: the scene's items and status are those of the unchanged reply.
    assert res["reviewItems"] == base["reviewItems"] and res["status"] == base["status"]
    assert prop(g, PHONE)["description"] == NEW_TEXT  # the reply itself is not edited (D5)


def test_the_same_text_records_nothing_and_changes_nothing():
    base, _ = s03(s02())
    assert kept(base) == []
    assert entry_text(base) == EARLIER


def test_an_emptied_description_takes_the_earlier_one():
    res, _ = s03(s02(), redescribe(""))
    assert entry_text(res) == EARLIER
    assert [f["evidence"] for f in kept(res)] == [{"inherited": EARLIER, "staged": None}]


def _held_and_redescribed(g):
    """A next scene staged where S03 ended (the phone in the host's hand, SH012), with the phone re-described."""
    prop(g, PHONE).update(holder=s.HOST, carry="hand", contained_in=None, zone=None, description=NEW_TEXT)


@pytest.mark.parametrize("blank", ["", "   "])
def test_an_empty_earlier_description_takes_the_reply_s_and_keeps_it_from_then_on_d4(blank):
    first, _ = s03(s02(redescribe(blank)))
    assert entry_text(first) == EARLIER and kept(first) == []  # S03's reply fills the gap
    later, _ = s03(first, _held_and_redescribed)  # the next scene inherits S03's text and keeps it
    assert exit_text(first) == EARLIER and entry_text(later) == EARLIER
    assert [f["evidence"] for f in kept(later)] == [{"inherited": EARLIER, "staged": NEW_TEXT}]


def test_release_positions_keeps_it_and_release_all_starts_from_the_reply():
    positions, _ = s03(s02(), redescribe(NEW_TEXT), release="positions")
    assert entry_text(positions) == EARLIER and len(kept(positions)) == 1
    fresh, _ = s03(s02(), redescribe(NEW_TEXT), release="all")
    assert entry_text(fresh) == NEW_TEXT and kept(fresh) == []


def test_an_episode_opening_s_carried_object_keeps_its_description():
    res, _opening, _scene = _open([_host(), _visitor()], props=(BAG_WORN, {**PHONE_IN_BAG, "description": NEW_TEXT}))
    assert res["reader"]["entry"]["props"][PHONE]["description"] == EARLIER
    assert [(f["entity"], f["level"]) for f in kept(res)] == [(PHONE, "record")]
    same, _opening, _scene = _open([_host(), _visitor()])
    assert kept(same) == []


def _moved(g):
    prop(g, PHONE).update(contained_in=None, zone="z_door")


def test_a_refused_location_change_restores_the_object_whole_and_records_nothing_new():
    res, _ = s03(s02(), lambda g: (_moved(g), redescribe(NEW_TEXT)(g)))
    [item] = [i for i in res["reviewItems"] if i["entity"] == PHONE]
    assert entry_text(res) == EARLIER and kept(res) == []  # restored by the location rule, as before
    assert item["staged"]["description"] == NEW_TEXT  # C-1: the item holds the reply's values, as before


def test_an_accepted_location_change_keeps_the_staged_place_and_the_earlier_description():
    edit = lambda g: (_moved(g), redescribe(NEW_TEXT)(g))  # noqa: E731
    first, _ = s03(s02(), edit)
    [item] = [i for i in first["reviewItems"] if i["entity"] == PHONE]
    answer = v2.build_answer_record(item, "accept_staged", reason="the story moves it", by={"uid": "owner"},
                                    at="2026-11-18T00:00:00Z", direction_digest="d")
    res, _ = s03(s02(), edit, answers={item["id"]: answer})
    accepted = res["reader"]["entry"]["props"][PHONE]
    assert accepted["contained_in"] is None and accepted["zone"] == "z_door"
    assert accepted["description"] == EARLIER
    [after] = [i for i in res["reviewItems"] if i["entity"] == PHONE]
    assert after["staged"] == item["staged"] and after["inherited"] == item["inherited"]  # C-1
    assert not after["open"] and len(kept(res)) == 1


def test_another_id_is_never_touched():
    def renamed(g):
        p = prop(g, PHONE)
        p.update(prop_id="I_HOST_PHONE_2", description=NEW_TEXT)

    res, _ = s03(s02(), renamed)
    assert kept(res) == []
    assert all(f.get("entity") != "I_HOST_PHONE_2" or f["rule"] != v2.DESCRIPTION_KEPT for f in res["findings"])


def test_it_is_never_an_integrity_rule_only_a_warning_like_every_record_finding():
    assert v2.DESCRIPTION_KEPT not in v2.INTEGRITY
    res, _ = s03(s02(), redescribe(NEW_TEXT))
    assert [v["level"] for v in res["violations"] if v["code"] == v2.DESCRIPTION_KEPT] == ["warning"]


def test_the_inherited_state_is_not_mutated():
    previous = s02()
    snapshot = copy.deepcopy(previous["effectiveExit"])
    s03(previous, redescribe(NEW_TEXT))
    assert previous["effectiveExit"] == snapshot
