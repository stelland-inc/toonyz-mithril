"""S2-A fix pass mutation remediation for ``app/core/rc3_state_v2.py``'s fix-pass lines (campaign on 0c903f897):
``transient_carry_v2``'s guards, ``reader_context`` on a scene with no entry, a nameless door's unblock, and the clip
check with the fixes on and off. Neutral synthetic scenes (``tests/test_s2a_request_fixes.py``'s garden) and CD-106's
neutral fixture. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.core import rc3_step5_request_fixes as fx
from app.core import rc3_visual_qa as vq
from tests import test_s2a_request_fixes as t
from tests.rc4_e1_support import ev


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


ALL = {"p_can": "", "p_mug": "", "p_phone": "", "p_radio": "", "p_sign": ""}


def _entry(doc: dict, scene: str) -> dict:
    return doc["sceneGraphs"][scene]["graph"]["stamp"]["reader"]["entry"]


# --- transient_carry_v2 -----------------------------------------------------------------------------------------------


def test_the_chain_skips_odd_links_and_scenes_without_a_parent(registered):
    doc = t.garden()["doc"]
    doc["stateChain"] = ["junk", {"sceneId": "SC_A", "inheritsFrom": None}, {"sceneId": "SC_B"},
                         {"sceneId": "SC_B", "inheritsFrom": "SC_A"}]
    assert v2.transient_carry_v2(doc) == {"SC_B": ALL}


def test_a_link_to_a_missing_or_unstamped_scene_carries_nothing(registered):
    doc = t.garden()["doc"]
    assert v2.transient_carry_v2({**doc, "stateChain": [{"sceneId": "SC_B", "inheritsFrom": "SC_X"}]}) == {}
    assert v2.transient_carry_v2({**doc, "stateChain": [{"sceneId": "SC_X", "inheritsFrom": "SC_A"}]}) == {}
    unstamped = copy.deepcopy(doc)
    unstamped["sceneGraphs"]["SC_A"]["graph"].pop("stamp")
    assert v2.transient_carry_v2(unstamped) == {}


def test_a_release_all_scene_carries_nothing_whatever_its_link(registered):
    doc = t.garden()["doc"]
    assert v2.transient_carry_v2({**doc, "stateChain": [{"sceneId": "SC_A", "inheritsFrom": "SC_B"}]}) == {}


def test_an_unreadable_previous_stamp_carries_nothing(registered):
    doc = copy.deepcopy(t.garden()["doc"])
    del doc["sceneGraphs"]["SC_A"]["graph"]["stamp"]["reader"]["entry"]
    assert v2.transient_carry_v2(doc) == {}


def test_only_a_described_prop_the_owner_did_not_add_is_carried(registered):
    doc = copy.deepcopy(t.garden()["doc"])
    entry = _entry(doc, "SC_B")
    entry["props"]["p_can"]["description"] = ""
    _entry(doc, "SC_A")["props"]["p_can"]["description"] = ""
    entry["prov"]["p:p_mug:presence"] = {"provenance": "owner", "evidence": {}}
    entry["prov"]["p:p_sign:presence"] = {"provenance": "demoted", "evidence": {}}
    assert v2.transient_carry_v2(doc) == {"SC_B": {"p_phone": "", "p_radio": ""}}


def test_a_scene_with_nothing_carried_has_no_key(registered):
    doc = copy.deepcopy(t.garden()["doc"])
    for prop in _entry(doc, "SC_B")["props"].values():
        prop["description"] = prop["description"] + " (restaged)"
    assert v2.transient_carry_v2(doc) == {}


def test_a_scene_with_no_entry_reads_with_the_fixes_on(registered, monkeypatch):
    from tests.test_rc3_state_v2_readers_b2 import _passthrough

    res = _passthrough("ENGINE_ERROR", None, monkeypatch)
    graph = v2.scene_record(t.s.ref_s03(), res)["graph"]
    with fx.applied(True) as record:
        record["_carry"] = {res["sceneId"]: {"p": ""}}
        assert v2.reader_context(graph)["entry"] is None


# --- a nameless door's unblock; the clip check ------------------------------------------------------------------------


def test_a_nameless_doors_unblock_gets_no_sentence(registered):
    gate = {"o_gate": ("z_garden", "z_street", "")}
    g = t._scene("SC_A", t.GARDEN, gate, t._garden_cast(), [
        t._shot("A1", [{"entity_id": t.IDA, "screen": "center", "depth": "mid"}], t.IDA, kind="scene_change",
                events=[ev("block", t.IDA, target="o_gate", refs=["P1"])]),
        t._shot("A2", [{"entity_id": t.IDA, "screen": "center", "depth": "mid"}], t.IDA,
                events=[ev("unblock", t.IDA, target="o_gate", refs=["P1"])]),
    ], doors={"o_gate": "open"})
    stamped, _res = t._stamp(g, "SC_A", "all")
    doc = t._doc(("SC_A", stamped))
    for on in (False, True):
        with fx.applied(on):
            facts = t._facts(doc)
        assert facts["A2"]["during_shot_after_start_frame"] == [], on


def _clip_openings(doc: dict, shot: str) -> list[tuple[str, str, str]]:
    return [(i["question"], i["expect"], i["correction"]) for i in vq.clip_checklist(doc, shot, None)
            if i.get("kind") == "opening"]


def test_the_clip_check_on_a_door_blocked_throughout_asks_no_blocker_question(registered):
    doc = t.garden()["doc"]
    with t._on(doc):
        items, control = _clip_openings(doc, "B3"), _clip_openings(doc, "B2")
    assert not any("blocking" in q or "holding" in q for q, _e, _c in items), items
    assert any(e == "yes" and "blocking" in q for q, e, _c in control), control  # B2 starts the block


def test_the_clip_check_with_the_fixes_off_is_cd106s(registered):
    from tests.test_cd106_shot_facts_off_baseline import scene_doc
    from tests.test_s2a_request_fixes import chain

    doc = chain(scene_doc())
    door = "Pale wooden front door of Mina's flat with a steel lever handle"
    assert (f"At the end of the clip, is Jun holding {door} open?", "yes",
            f"regenerate; Jun holds {door} open at the end of the shot") in _clip_openings(doc, "S03_SH06")
    assert (f"At the end of the clip, is Jun holding {door} open?", "no",
            f"regenerate; Jun lets go of {door} during the shot") in _clip_openings(doc, "S03_SH07")
    with t._on(doc):
        on6, on7 = _clip_openings(doc, "S03_SH06"), _clip_openings(doc, "S03_SH07")
    assert (f"At the end of the clip, is Jun blocking {door} from closing?", "yes",
            f"regenerate; Jun keeps {door} from closing at the end of the shot") in on6
    assert (f"At the end of the clip, is Jun blocking {door} from closing?", "no",
            f"regenerate; Jun stops blocking {door} during the shot") in on7
