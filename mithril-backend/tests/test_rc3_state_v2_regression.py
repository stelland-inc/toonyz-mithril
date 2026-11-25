"""RC4 E1 P1: regression checks on real data. The sandbox's stored stagings of run 39edf318 (gate-off, read-only
export), E1d runs 1-2 (constrained, unstamped; v3 replies, so conditions are legacy strings) and the hand-written
REF graphs. Each test names the matrix row it covers (proposal §8)."""

from __future__ import annotations

import copy

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR

STORED = s.load("stored_stagings.json")
SCRIPT = {"scenes": s.load("script_scenes.json")}


def stored(prefix: str) -> dict:
    return next(v for k, v in STORED.items() if k.startswith(prefix))


def against_v1_exit(scenes: dict, prev: str, cur: str, *, with_room=True, with_beats=True):
    inherited = v2.from_v1_state(sg.end_state(scenes[prev]["graph"]))
    scene = s.scene_input(scenes[cur]["graph"], cur, release="none", with_room=with_room, with_beats=with_beats)
    return v2.evaluate_scene(scene, inherited, legacy=True)


def rules(result, level=None):
    return [f["rule"] for f in result["findings"] if level is None or f["level"] == level]


def items(result, entity):
    return [i for i in result["reviewItems"] if i.get("entity") == entity]


# --- run 2, S03 against its S02 exit (M01-M04, M13, M14, M46) ----------------------------------------------------


R2_S03 = against_v1_exit(s.run("run2"), "S02_MEETING", "S03_WARNING")


def test_visitor_staged_into_the_corridor_is_unmapped_and_kept_inside_m01_m13():
    assert "ZONE_UNMAPPED" in rules(R2_S03, "integrity")
    zone_item = next(i for i in items(R2_S03, VISITOR) if i["attribute"] == "zone")
    assert {"ZONE_UNMAPPED", "ENTRY_DEPARTURE"} <= set(zone_item["rules"])
    assert zone_item["inherited"] == "z_door" and zone_item["staged"] == "z_corridor"
    assert R2_S03["states"][0]["characters"][VISITOR]["zone"] == "z_door"
    assert R2_S03["status"] == "review"


def test_the_phone_jump_from_the_bed_is_held_and_sh012_cannot_reach_it_m02():
    phone = next(i for i in items(R2_S03, "I_HOST_PHONE") if "ENTRY_DEPARTURE" in i["rules"])
    assert phone["inherited"]["zone"] == "z_bed" and phone["staged"]["zone"] == "z_door"
    assert R2_S03["states"][0]["props"]["I_HOST_PHONE"]["zone"] == "z_bed"
    reach = [f for f in R2_S03["findings"] if f["rule"] == "NOT_REACHABLE"]
    assert [f["shot"] for f in reach] == ["SH012"]


def test_running_to_standing_across_the_scene_cut_is_not_a_finding_m03():
    assert "CT07" not in rules(R2_S03)
    assert R2_S03["states"][0]["characters"][HOST]["movement"] == "stationary"


def test_the_bag_appearing_at_s03_is_a_new_prop_for_review_never_auto_accepted_m04_m46():
    bag = items(R2_S03, "p_host_bag")
    assert [i["rules"] for i in bag] == [["NEW_PROP_IN_CONTINUOUS_ENTRY"]]
    assert "p_host_bag" not in R2_S03["states"][0]["props"]


def test_status_is_set_by_code_not_by_the_models_issues_m14():
    assert s.run("run2")["S03_WARNING"]["graph"]["scene"].get("issues") in (None, [])
    assert R2_S03["status"] == "review"


# --- doors on run data, against staging's own geography (M05-M07, M37) --------------------------------------------


def test_run2_s03_keeps_ct04_and_already_closed_without_block_m05_m06():
    # M05 is S03 SH011: the foot modelled as a whole-body cross while the data says the door is closed.
    res = against_v1_exit(s.run("run2"), "S02_MEETING", "S03_WARNING", with_room=False, with_beats=False)
    assert ("DOOR_PASSAGE_CLOSED", "SH011") in {(f["rule"], f["shot"]) for f in res["findings"]}
    assert ("ALREADY_CLOSED", "SH011") in {(f["rule"], f["shot"]) for f in res["findings"]}


def test_run1_s03_close_to_ajar_is_not_already_closed_m07():
    res = against_v1_exit(s.run("run1"), "S02_MEETING", "S03_WARNING", with_room=False, with_beats=False)
    assert "ALREADY_CLOSED" not in rules(res)
    positions = [st["openings"] for st in res["states"]]
    assert any(o.get("position") == "ajar" for st in positions for o in st.values())


def _v1_doors(graph):
    states, _ = sg.walk(graph)
    return [dict(st["openings"]) for st in states]


def _v2_doors(graph):
    inherited = None
    res = v2.evaluate_scene(s.scene_input(graph, "X", release="all", with_room=False, with_beats=False), inherited, legacy=True)
    return [{k: o["position"] for k, o in st["openings"].items()} for st in res["states"]] + \
        [{k: o["position"] for k, o in res["effectiveExit"]["openings"].items()}]


def test_door_states_match_v1_wherever_no_event_asks_for_ajar_m37():
    checked = 0
    for label, scenes in [*((k[:8], v) for k, v in STORED.items()), ("run1", s.run("run1")), ("run2", s.run("run2"))]:
        for sid, entry in scenes.items():
            g = entry.get("graph")
            if not g or not sg._scene(g).get("shots"):
                continue
            events = [e for sh in sg._scene(g)["shots"] for e in sh.get("events") or []]
            if any(e.get("verb") in ("open", "close") and e.get("to") == "ajar" for e in events):
                continue
            if any(e.get("verb") not in sg.VERBS and e.get("verb") not in ("cross", "reblock") for e in events):
                continue
            one, two = _v1_doors(g), _v2_doors(g)
            # v2 refuses some events v1 applies (D3); compare only scenes where v2 refused nothing that touches a door.
            refused = v2.evaluate_scene(s.scene_input(g, "X", release="all", with_room=False, with_beats=False), None, legacy=True)
            door_refusals = [f for f in refused["findings"] if f["level"] == "integrity" and f.get("shot")
                             and any(e.get("verb") in ("open", "close", "cross", "enter", "exit")
                                     for sh in sg._scene(g)["shots"] if sh["shot_id"] == f["shot"] for e in sh.get("events") or [])]
            if door_refusals:
                continue
            assert one == two, (label, sid)
            checked += 1
    assert checked >= 8


# --- the Map step on run 2 (M09, M21) ----------------------------------------------------------------------------


def test_the_invented_corridor_has_three_placements_and_its_opening_is_flagged_m09_m21():
    r2 = s.run("run2")
    out = v2.evaluate_episode([s.scene_input(r2["S02_MEETING"]["graph"], "S02_MEETING", release="all"),
                               s.scene_input(r2["S03_WARNING"]["graph"], "S03_WARNING", release="none")], legacy=True)
    refs = [f for r in out["scenes"] for f in r["findings"] if f.get("attribute") == "reference"]
    corridor = [f for f in refs if f["entity"] == "z_corridor"]
    assert sum(len(f["evidence"]["placements"]) for f in corridor) == 3
    door = [f for f in refs if f["entity"] == "op_front_door"]
    assert door and all(f["rule"] == "OPENING_UNMAPPED" for f in door)
    assert any("z_corridor" in f["evidence"]["betweenUnmapped"] for f in door)


# --- items on stored data and runs (M15-M17, M20, M22, M40, M59-M61, M65) ----------------------------------------


def test_run1_rename_is_one_prop_id_replaced_item_with_a_suggestion_m15_m60():
    res = against_v1_exit(s.run("run1"), "S02_MEETING", "S03_WARNING", with_room=False)
    item = next(i for i in res["reviewItems"] if "PROP_ID_REPLACED" in i["rules"])
    assert item["entity"] == "host_phone" and item["evidence"]["suggestedReplacement"] == "prop_phone_host"
    assert "CT25" in item["rules"]
    assert not any(i.get("entity") == "prop_phone_host" for i in res["reviewItems"])


def test_original_s03_phone_is_one_item_with_ct25_and_the_bag_its_own_item_m16_m60():
    res = against_v1_exit(stored("stored_a"), "S02_MEETING", "S03_WARNING", with_room=False)
    phone = [i for i in res["reviewItems"] if i.get("entity") == "p_host_phone"]
    assert len(phone) == 1 and {"ENTRY_DEPARTURE", "CT25"} <= set(phone[0]["rules"])
    bag = [i for i in res["reviewItems"] if i.get("entity") == "p_host_bag"]
    assert len(bag) == 1 and bag[0]["rules"] == ["NEW_PROP_IN_CONTINUOUS_ENTRY"]


def test_standing_up_ends_lying_on_and_no_interaction_departs_across_runs_m17():
    for label in ("run1", "run2"):
        r = s.run(label)
        res = against_v1_exit(r, "S02_MEETING", "S03_WARNING", with_room=False, with_beats=False)
        assert not [f for f in res["findings"] if f.get("attribute") == "interaction"], label


def test_run2_sh005_put_down_has_no_source_m20_m64():
    r2 = s.run("run2")
    res = v2.evaluate_scene(s.scene_input(r2["S02_MEETING"]["graph"], "S02_MEETING", release="all"), None, legacy=True)
    put = [f for f in res["findings"] if f["rule"] == "CHANGE_WITHOUT_SOURCE"]
    assert [(f["shot"], f["eventIndex"]) for f in put] == [("SH005", 3)]


def test_original_zones_are_unmapped_in_the_v3_room_informational_in_audit_m22():
    out = v2.audit_episode(SCRIPT, {"sceneGraphs": stored("stored_a")}, {"L_HOST_STUDIO_APARTMENT": s.bible_room()})
    refs = {f["entity"] for r in out["scenes"] for f in r["findings"] if f.get("attribute") == "reference" and f["rule"] == "ZONE_UNMAPPED"}
    assert {"z_apt"} <= refs


def test_a_real_posture_jump_is_still_caught_m40():
    res = against_v1_exit(stored("stored_d"), "S02_MEETING", "S03_WARNING", with_room=False, with_beats=False)
    assert "CT07" in rules(res)


def test_stored_e_phone_from_a_zone_into_a_hand_is_a_gained_holder_departure_m59():
    res = against_v1_exit(stored("stored_e"), "S02_MEETING", "S03_WARNING", with_room=False, with_beats=False)
    item = next(i for i in res["reviewItems"] if i.get("entity") == "p_phone")
    assert "ENTRY_DEPARTURE" in item["rules"] and item["evidence"]["label"] == "gained"


def test_stored_d_held_phone_with_a_zone_written_is_no_finding_m61():
    res = against_v1_exit(stored("stored_d"), "S02_MEETING", "S03_WARNING", with_room=False, with_beats=False)
    assert not [i for i in res["reviewItems"] if i.get("entity") == "p_phone"]


def test_a_shot_id_cited_as_a_paragraph_is_no_source_m65():
    res = v2.evaluate_scene(s.scene_input(stored("stored_a")["S02_MEETING"]["graph"], "S02_MEETING", release="all",
                                          with_room=False), None, legacy=True)
    assert ("CHANGE_WITHOUT_SOURCE", "SH005") in {(f["rule"], f["shot"]) for f in res["findings"]}


def test_carry_only_change_and_transfer_are_single_items_m62_m63():
    bag = {"prop_id": "bag", "description": "bag", "zone": None, "holder": HOST, "carry": "hand", "condition": ""}
    start = s.graph("S02_MEETING", [s.char(HOST, "z_door"), s.char(VISITOR, "z_door")], [s.shot("SH1", kind="scene_change")], props=[bag])
    ex = v2.evaluate_scene(s.scene_input(start, "S02_MEETING"), None)["effectiveExit"]
    worn = s.graph("S03_WARNING", [s.char(HOST, "z_door"), s.char(VISITOR, "z_door")], [s.shot("SH9", kind="scene_change")],
                   props=[dict(bag, carry="worn")])
    res = v2.evaluate_scene(s.scene_input(worn, "S03_WARNING", release="none"), ex)
    item = next(i for i in res["reviewItems"] if i["entity"] == "bag")
    assert item["rules"] == ["ENTRY_DEPARTURE"] and item["evidence"]["attributes"] == ["holder"]
    given = s.graph("S03_WARNING", [s.char(HOST, "z_door"), s.char(VISITOR, "z_door")], [s.shot("SH9", kind="scene_change")],
                    props=[dict(bag, holder=VISITOR)])
    res = v2.evaluate_scene(s.scene_input(given, "S03_WARNING", release="none"), ex)
    bag_items = [i for i in res["reviewItems"] if i["entity"] == "bag"]
    assert len(bag_items) == 1 and set(bag_items[0]["rules"]) == {"ENTRY_DEPARTURE", "CT25"}


def test_run_reblocks_at_the_dressing_time_skip_are_accepted_m54():
    r2 = s.run("run2")
    res = v2.evaluate_scene(s.scene_input(r2["S02_MEETING"]["graph"], "S02_MEETING", release="all"), None, legacy=True)
    assert not [f for f in res["findings"] if f["rule"].startswith("REBLOCK") and f.get("shot") == "SH006"]
    r1 = s.run("run1")
    res = v2.evaluate_scene(s.scene_input(r1["S02_MEETING"]["graph"], "S02_MEETING", release="all", with_room=False),
                            None, legacy=True)
    assert not [f for f in res["findings"] if f["rule"].startswith("REBLOCK")]


# --- the REF episode (M12, M25, M50, M67, M69) --------------------------------------------------------------------


def test_ref_s02_to_s03_is_accepted_with_evidence_for_every_change_m25():
    out = s.ref_episode()
    assert [r["status"] for r in out["scenes"]] == ["accepted", "accepted"]
    for r in out["scenes"]:
        assert not set(rules(r)) & {"ENTRY_DEPARTURE", "CT04", "DOOR_PASSAGE_CLOSED", "CT07", "CT10", "CT23", "CT25"}
    s03 = out["scenes"][1]["effectiveExit"]
    assert s03["openings"]["obj_door"]["position"] == "closed"
    assert not s03["characters"][VISITOR]["present"] and s03["characters"][HOST]["zone"] == "z_door"
    prov = out["scenes"][0]["effectiveExit"]["prov"]
    assert prov[f"c:{HOST}:zone"]["provenance"] == "reblock" and prov[f"c:{VISITOR}:presence"]["provenance"] == "event"


def test_ref_host_stays_inside_and_visitor_outside_throughout_m12():
    out = s.ref_episode()
    room = s.room()
    for r in out["scenes"]:
        for st in [*r["states"], r["effectiveExit"]]:
            assert v2.side_of(room, st["characters"][HOST]["zone"]) == "interior"
            if st["characters"][VISITOR]["present"]:
                assert v2.side_of(room, st["characters"][VISITOR]["zone"]) == "exterior"


def test_ref_sh006_starts_at_the_door_dressed_and_no_longer_drowsy_m50_m69():
    out = s.ref_episode()
    sh006 = out["scenes"][0]["states"][2]["characters"][HOST]
    assert sh006["zone"] == "z_door" and sh006["outfit"] == s.OUTFIT_DAY and sh006["conditions"] == []
    assert out["scenes"][0]["states"][1]["characters"][HOST]["conditions"][0]["text"] == "drowsy"


def test_ref_door_closes_cite_a_beat_that_names_only_the_visitor_and_raise_nothing_m67():
    assert s.ref_episode()["scenes"][1]["findings"] == []


# --- the verified repair (M26, M27, M90) --------------------------------------------------------------------------


REPAIR = s.run("run2")  # run2_S03_repair lives beside the runs
PAIR = s.load("e1d_runs.json")["run2_S03_repair"]


def test_run2_s03_repair_reorders_only_named_entities_and_is_accepted_m27():
    # C2, U-1 b (2026-11-18): the entities are the violations' structure (the closing actor and the door at SH011, and
    # the visitor who does not react), never their message text; without it the unnamed SH010 is not authorized.
    sh011 = next(x for x in PAIR["first"]["scene"]["shots"] if x["shot_id"] == "SH011")["events"]
    close = next(i for i, e in enumerate(sh011) if e["verb"] == "close")
    findings = [{"rule": "ALREADY_CLOSED", "shot": "SH011", "eventIndex": close, "entity": HOST},
                {"rule": "MISSING_REACTION", "shot": "SH011", "eventIndex": close, "entity": s.VISITOR}]
    verdict = v2.verify_repair(PAIR["first"], PAIR["second"], PAIR["violations_sent"], s.room(), s.beats("S03_WARNING"),
                               findings=findings)
    assert verdict["ok"], verdict["reasons"]


def test_a_repair_that_changes_an_unnamed_shot_or_adds_a_sourceless_reblock_is_rejected_m26():
    second = copy.deepcopy(PAIR["second"])
    second["scene"]["shots"][2]["events"].append({"verb": "sit", "actor": "C_SOMEONE_ELSE", "source_refs": []})
    verdict = v2.verify_repair(PAIR["first"], second, PAIR["violations_sent"], s.room(), s.beats("S03_WARNING"))
    assert not verdict["ok"] and verdict["findings"][0]["rule"] == "REPAIR_UNSUPPORTED_CHANGE"
    second = copy.deepcopy(PAIR["second"])
    second["scene"]["shots"][1]["events"].insert(0, {"verb": "reblock", "reason": "story_beat", "source_refs": [],
                                                     "characters": [{"entity_id": HOST, "zone": "z_window"}]})
    assert not v2.verify_repair(PAIR["first"], second, PAIR["violations_sent"], s.room(), s.beats("S03_WARNING"))["ok"]


def test_a_repair_that_adds_an_unsourced_lasting_event_is_rejected_m90():
    second = copy.deepcopy(PAIR["second"])
    second["scene"]["shots"][1]["events"].append({"verb": "pick_up", "actor": HOST, "target": "I_HOST_PHONE",
                                                  "source_refs": []})
    verdict = v2.verify_repair(PAIR["first"], second, PAIR["violations_sent"], s.room(), s.beats("S03_WARNING"))
    assert not verdict["ok"] and any("no paragraph" in r for r in verdict["reasons"])


# --- audit mode over every stored staging (M16, M22, M24 harness) -------------------------------------------------


def test_audit_runs_over_every_stored_direction_and_never_raises():
    for direction, scenes in STORED.items():
        out = v2.audit_episode(SCRIPT, {"sceneGraphs": scenes}, {"L_HOST_STUDIO_APARTMENT": s.bible_room()})
        assert out["scenes"] is not None
        assert not [f for r in out["scenes"] for f in r["findings"] if f["rule"] == "ENGINE_ERROR"], direction
