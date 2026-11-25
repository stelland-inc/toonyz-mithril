"""RC4 E1 P1: OD-1 owner acceptance, the answer record, stale answers and chain revalidation (M88, M92-M98)."""

from __future__ import annotations

import pytest

from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot

DIGEST = "digest-1"
OWNER = {"uid": "owner-1", "role": "owner"}


def answer(item, value="accept_staged", **kw):
    return v2.build_answer_record(item, value, reason="the owner checked the source", by=OWNER, at="2026-11-15T10:00:00Z",
                                  direction_digest=DIGEST, **kw)


def run2_s03_against_s02_exit():
    """Run 2's S03 against the stored S02 exit, as M01/M02/M04 describe (S03's own contested entry)."""
    from app.core import rc3_scene_graph as sg
    r2 = s.run("run2")
    inherited = v2.from_v1_state(sg.end_state(r2["S02_MEETING"]["graph"]))
    return s.scene_input(r2["S03_WARNING"]["graph"], "S03_WARNING", release="none"), inherited


def item_for(result, entity, rule=None):
    return next(i for i in result["reviewItems"] if i.get("entity") == entity and (rule is None or rule in i["rules"]))


def test_accepting_a_new_prop_and_a_prop_location_applies_them_with_owner_provenance_and_a_full_record_m92():
    scene, inherited = run2_s03_against_s02_exit()
    first = v2.evaluate_scene(scene, inherited, legacy=True)
    bag = item_for(first, "p_host_bag", "NEW_PROP_IN_CONTINUOUS_ENTRY")
    phone = item_for(first, "I_HOST_PHONE", "ENTRY_DEPARTURE")
    records = [answer(bag), answer(phone)]
    for record in records:
        for field in ("inheritedValue", "stagedValue", "effectiveValue", "answer", "provenance", "reason", "by", "at",
                      "directionDigest", "sceneId", "itemId"):
            assert field in record, field
        assert record["provenance"] == "owner" and record["mechanism"] == "owner_provenance"
    assert records[1]["inheritedValue"]["zone"] == "z_bed" and records[1]["stagedValue"]["zone"] == "z_door"
    second = v2.evaluate_scene(scene, inherited, answers={r["itemId"]: r for r in records}, legacy=True)
    entry = second["states"][0]
    assert "p_host_bag" in entry["props"] and entry["props"]["I_HOST_PHONE"]["zone"] == "z_door"
    assert entry["prov"]["p:p_host_bag:presence"]["provenance"] == "owner"
    # The inherited value is still on record (OD-1 condition 6).
    phone_again = item_for(second, "I_HOST_PHONE", "ENTRY_DEPARTURE")
    assert phone_again["inherited"]["zone"] == "z_bed" and not phone_again["open"]


def test_a_positional_acceptance_is_an_engine_owner_instruction_reblock_m93():
    inherited = v2.evaluate_scene(s.scene_input(graph("S02_MEETING", [char(HOST, "z_door")], [shot("SH1", kind="scene_change")]),
                                                "S02_MEETING"), None)["effectiveExit"]
    moved = s.scene_input(graph("S03_WARNING", [char(HOST, "z_window")], [shot("SH9", kind="scene_change")]),
                          "S03_WARNING", release="none")
    first = v2.evaluate_scene(moved, inherited)
    zone_item = item_for(first, HOST, "ENTRY_DEPARTURE")
    record = answer(zone_item)
    assert record["provenance"] == "reblock" and record["mechanism"] == "owner_instruction_reblock"
    second = v2.evaluate_scene(moved, inherited, answers={record["itemId"]: record})
    prov = second["states"][0]["prov"][f"c:{HOST}:zone"]
    assert second["states"][0]["characters"][HOST]["zone"] == "z_window"
    assert prov["provenance"] == "reblock" and prov["evidence"]["reason"] == "owner_instruction"


def test_a_permanent_condition_is_accepted_only_through_an_owner_origin_ledger_fact_m94():
    g = graph("S02_MEETING", [char(HOST, "z_door", conditions=[{"text": "blind", "kind": "permanent"}])], [shot("SH1", kind="scene_change")])
    scene = s.scene_input(g, "S02_MEETING")
    first = v2.evaluate_scene(scene, None)
    item = item_for(first, HOST, "PERMANENT_WITHOUT_EVIDENCE")
    with pytest.raises(ValueError):
        answer(item)  # no ledger fact: refused (S5 C5)
    record = answer(item, ledger_entry_id="ledger-entry-1")
    assert record["mechanism"] == "ledger_fact" and record["ledgerEntryId"] == "ledger-entry-1"
    second = v2.evaluate_scene(scene, None, answers={record["itemId"]: record})
    part = second["effectiveExit"]["characters"][HOST]["conditions"][0]
    assert part["kind"] == "permanent" and part["source"]["ledgerEntryId"] == "ledger-entry-1"
    assert "source_refs" not in part["source"]  # no fabricated paragraph


def test_accepting_an_unsourced_change_or_a_side_change_adds_no_source_m95():
    # A valid unsourced change: the host puts the phone she holds into the bag beside her (E-1: only a change that is
    # otherwise valid can be accepted; the owner's acceptance adds no source).
    g0 = graph("S02_MEETING", [char(HOST, "z_bed")],
               [shot("SH1", kind="scene_change"),
                shot("SH2", [ev("put_down", HOST, target="I_HOST_PHONE", to="p_host_bag", refs=[])])],
               props=[{"prop_id": "I_HOST_PHONE", "description": "the host's phone", "zone": None, "holder": HOST,
                       "carry": "hand", "condition": ""},
                      {"prop_id": "p_host_bag", "description": "the host's shoulder bag", "zone": "z_bed",
                       "holder": None, "condition": ""}])
    scene = s.scene_input(g0, "S02_MEETING", release="all")
    first = v2.evaluate_scene(scene, None, legacy=True)
    put_down = next(i for i in first["reviewItems"] if i["rules"] == ["CHANGE_WITHOUT_SOURCE"])
    record = answer(put_down)
    assert record["stagingCitation"] == {"source_refs": [], "verified": False}
    second = v2.evaluate_scene(scene, None, answers={record["itemId"]: record}, legacy=True)
    assert not next(i for i in second["reviewItems"] if i["id"] == put_down["id"])["open"]
    assert all(e.get("source_refs") == [] for sh in g0["scene"]["shots"] for e in sh["events"])
    # Run 2's unsourced put-in also breaks NOT_HOLDING (E-1, option A): it is not acceptable.
    r2 = s.run("run2")
    r2_first = v2.evaluate_scene(s.scene_input(r2["S02_MEETING"]["graph"], "S02_MEETING", release="all"), None,
                                 legacy=True)
    r2_put_down = next(i for i in r2_first["reviewItems"] if "CHANGE_WITHOUT_SOURCE" in i["rules"])
    assert r2_put_down["rules"] == ["CHANGE_WITHOUT_SOURCE", "NOT_HOLDING"]
    with pytest.raises(ValueError, match="not offered"):
        answer(r2_put_down)
    # A side change keeps staging's citation, marked unverified.
    g = graph("S02_MEETING", [char(HOST, "z_door"), char(VISITOR, "ext_z_door")],
              [shot("SH1", kind="scene_change"), shot("SH2", [ev("cross", VISITOR, target="obj_door", to="z_door", refs=["P0054"])])],
              openings=[{"opening_id": "obj_door", "state": "open"}])
    side = item_for(v2.evaluate_scene(s.scene_input(g, "S02_MEETING"), None), VISITOR, "SIDE_CHANGE")
    rec = answer(side)
    assert rec["stagingCitation"] == {"source_refs": ["P0054"], "verified": False} and rec["provenance"] == "owner"
    after = v2.evaluate_scene(s.scene_input(g, "S02_MEETING"), None, answers={rec["itemId"]: rec})
    assert after["effectiveExit"]["characters"][VISITOR]["zone"] == "z_door" and after["status"] == "accepted"


def test_later_scenes_inherit_the_accepted_state_and_stale_answers_are_marked_m96():
    s02 = graph("S02_MEETING", [char(HOST, "z_door"), char(VISITOR, "ext_z_door")],
                [shot("SH1", kind="scene_change"), shot("SH2", [ev("cross", VISITOR, target="obj_door", to="z_door", refs=["P0054"])])],
                openings=[{"opening_id": "obj_door", "state": "open"}])
    s03 = graph("S03_WARNING", [char(HOST, "z_door"), char(VISITOR, "z_door")], [shot("SH9", kind="scene_change")],
                openings=[{"opening_id": "obj_door", "state": "open"}])
    scenes = [s.scene_input(s02, "S02_MEETING", release="all"), s.scene_input(s03, "S03_WARNING", release="none")]
    first = v2.evaluate_episode(scenes, digest=DIGEST)
    # Without an answer, S03 inherits him outside: staging's S03 (inside) is a departure, held.
    s03_item = item_for(first["scenes"][1], VISITOR, "ENTRY_DEPARTURE")
    keep = answer(s03_item, "keep_inherited")
    side = answer(item_for(first["scenes"][0], VISITOR, "SIDE_CHANGE"))
    second = v2.reevaluate_chain(scenes, [keep, side], digest=DIGEST)
    # Now he is inside at S02's exit, so S03's entry agrees: no departure, and the S03 answer's basis changed.
    assert second["scenes"][1]["states"][0]["characters"][VISITOR]["zone"] == "z_door"
    assert not any("ENTRY_DEPARTURE" in i["rules"] and i["entity"] == VISITOR for i in second["scenes"][1]["reviewItems"])
    assert second["status"] == "accepted"
    # An answer bound to another digest is ignored (a changed direction invalidates answers).
    third = v2.reevaluate_chain(scenes, [side], digest="digest-2")
    assert third["scenes"][0]["status"] == "review"
    # An answer whose inherited value no longer matches is stale.
    changed = dict(side, inheritedValue={"something": "else"})
    fourth = v2.reevaluate_chain(scenes, [changed], digest=DIGEST)
    assert side["itemId"] in fourth["staleAnswers"]


def test_accept_is_not_offered_for_unmapped_geography_or_impossible_states_m97():
    scene, inherited = run2_s03_against_s02_exit()
    res = v2.evaluate_scene(scene, inherited, legacy=True)
    corridor = item_for(res, "z_corridor", "ZONE_UNMAPPED")
    assert v2.answerable(corridor) == ["keep_inherited", "restage"]
    with pytest.raises(ValueError):
        answer(corridor)
    reach = next(i for i in res["reviewItems"] if "NOT_REACHABLE" in i["rules"])
    assert "accept_staged" not in v2.answerable(reach)
    held_and_inside = graph("S02_MEETING", [char(HOST, "z_door")], [shot("SH1", kind="scene_change")],
                            props=[{"prop_id": "b", "description": "bag", "zone": "z_door", "holder": None, "condition": ""},
                                   {"prop_id": "p", "description": "phone", "zone": None, "holder": HOST, "contained_in": "b",
                                    "condition": ""}])
    conflict = v2.evaluate_scene(s.scene_input(held_and_inside, "S02_MEETING"), None)
    item = next(i for i in conflict["reviewItems"] if "HOLDER_CONFLICT" in i["rules"])
    assert "accept_staged" not in v2.answerable(item)
    assert conflict["effectiveExit"]["props"]["p"]["holder"] is None  # a contained item never has a holder


def test_an_accepted_physical_condition_stays_physical_and_creates_no_ledger_proposal_m98():
    g = graph("S02_MEETING", [char(HOST, "z_door", conditions=[{"text": "cast on left arm", "kind": "physical"}])],
              [shot("SH1", kind="scene_change"), shot("SH2", kind="time_skip")])
    scene = s.scene_input(g, "S02_MEETING")
    item = item_for(v2.evaluate_scene(scene, None), HOST, "PHYSICAL_WITHOUT_EVIDENCE")
    record = answer(item)
    assert record["mechanism"] == "owner_provenance" and record["ledgerEntryId"] is None
    res = v2.evaluate_scene(scene, None, answers={record["itemId"]: record})
    parts = res["effectiveExit"]["characters"][HOST]["conditions"]
    assert [(p["text"], p["kind"]) for p in parts] == [("cast on left arm", "physical")]  # survived the time skip
    assert "ledger" not in str(res).lower().replace("ledgerentryid", "")


def test_answers_are_immutable_records_and_a_later_one_supersedes_m88():
    scene, inherited = run2_s03_against_s02_exit()
    res = v2.evaluate_scene(scene, inherited, legacy=True)
    bag = item_for(res, "p_host_bag", "NEW_PROP_IN_CONTINUOUS_ENTRY")
    first = answer(bag, "keep_inherited")
    later = v2.build_answer_record(bag, "accept_staged", reason="changed my mind", by=OWNER, at="2026-11-15T11:00:00Z",
                                   direction_digest=DIGEST, supersedes=first["answerId"])
    assert first["answerId"] != later["answerId"] and later["supersedes"] == first["answerId"]
    out = v2.evaluate_episode([dict(scene, opening=inherited)], answers=[first, later], digest=DIGEST, legacy=True)
    assert "p_host_bag" in out["scenes"][0]["states"][0]["props"]


def test_restage_keeps_the_item_open():
    scene, inherited = run2_s03_against_s02_exit()
    res = v2.evaluate_scene(scene, inherited, legacy=True)
    bag = item_for(res, "p_host_bag", "NEW_PROP_IN_CONTINUOUS_ENTRY")
    record = answer(bag, "restage")
    again = v2.evaluate_scene(scene, inherited, answers={record["itemId"]: record}, legacy=True)
    assert item_for(again, "p_host_bag")["open"] and again["status"] == "review"
