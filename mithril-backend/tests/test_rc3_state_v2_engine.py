"""RC4 E1 P1: unit tests of the v2 scene-state engine (``rc3_state_v2``), on hand-written fixture graphs in the
approved Bible v3 room. Each test names the decision and the check (M-number) it covers."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_bible_drafts as drafts
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot

PHONE = {"prop_id": "I_HOST_PHONE", "description": "the host's phone", "zone": "z_bed", "holder": None, "condition": ""}
BAG = {"prop_id": "p_host_bag", "description": "the host's shoulder bag", "zone": "z_door", "holder": None,
       "condition": ""}


def one(scene_graph, scene_id="S02_MEETING", inherited=None, **kw):
    return v2.evaluate_scene(s.scene_input(scene_graph, scene_id, **kw), inherited)


def rules(result, level=None):
    return [f["rule"] for f in result["findings"] if level is None or f["level"] == level]


def char_at(result, shot_index, cid):
    return result["states"][shot_index]["characters"][cid] if shot_index is not None else result["effectiveExit"]["characters"][cid]


def host_at_door(events, *, kind="cut_in", props=None, openings=None, extra=None):
    chars = [char(HOST, "z_door")] + (extra or [])
    return graph("S02_MEETING", chars, [shot("SH001", kind="scene_change"), shot("SH002", events, kind=kind)],
                 props=props, openings=openings)


# --- D1 / D2: the room, spaces and the boundary (M29-M31, M33, M34) -----------------------------------------------


def test_bible_v3_derives_exactly_one_outside_space_and_its_opening_m29():
    room = s.room()
    assert set(room["zones"]) == {"z_window", "z_door", "z_bed", "z_nightstand", "z_desk", "z_open_floor"}
    assert room["spaces"] == {"ext_z_door": {"via_zone": "z_door", "opening_id": "obj_door", "modelled": False,
                                             "label": "outside the front door (not modelled)"}}
    assert room["openings"] == {"obj_door": {"between": ["z_door", "ext_z_door"], "name": "door"}}
    assert room["findings"] == []


def test_derived_space_has_no_corridor_words_and_the_bible_is_not_changed_m32_engine_side():
    bible = s.bible_room()
    before = copy.deepcopy(bible)
    room = v2.derive_room(bible)
    assert bible == before
    text = str(room["spaces"]).lower()
    assert not any(w in text for w in ("corridor", "hallway", "stairs", "복도", "계단"))


def test_a_boundary_zone_without_a_door_anchor_derives_nothing_m30():
    bible = copy.deepcopy(s.bible_room())
    for z in bible["version"]["zones"]:
        if z["zoneId"] == "z_window":
            z["boundary"] = True
    room = v2.derive_room(bible)
    assert list(room["spaces"]) == ["ext_z_door"]
    assert [f["rule"] for f in room["findings"]] == ["BOUNDARY_WITHOUT_DOOR"] and room["findings"][0]["entity"] == "z_window"


def test_a_boundary_zone_with_a_connection_derives_nothing_and_reads_old_records_through_the_alias_m31():
    bible = copy.deepcopy(s.bible_room())
    for z in bible["version"]["zones"]:
        if z["zoneId"] == "z_door":
            z["connection"] = {"toRoom": "room_corridor", "toZone": "z_corridor_door"}
    room = v2.derive_room(bible)
    assert room["spaces"] == {} and room["aliases"] == {"ext_z_door": "z_corridor_door"}
    assert v2.resolve_zone(room, "ext_z_door") == ("z_corridor_door", None)


def test_side_is_computed_from_space_and_never_read_from_staging_m33():
    g = graph("S02_MEETING", [dict(char(HOST, "z_door"), side="exterior", boundary_side="exterior")], [shot("SH1", kind="scene_change")])
    res = one(g)
    assert v2.side_of(s.room(), res["effectiveExit"]["characters"][HOST]["zone"]) == "interior"
    assert "side" not in res["effectiveExit"]["characters"][HOST]


def test_z_door_is_interior_and_the_door_is_never_a_character_zone_m34():
    room = s.room()
    assert v2.side_of(room, "z_door") == "interior" and v2.side_of(room, "ext_z_door") == "exterior"
    assert v2.resolve_zone(room, "obj_door") == (None, "UNKNOWN_ZONE")
    res = one(host_at_door([ev("move", HOST, to="obj_door")]))
    assert "UNKNOWN_ZONE" in rules(res) and res["effectiveExit"]["characters"][HOST]["zone"] == "z_door"


def test_unmapped_zone_and_opening_ids_are_reported_never_guessed_m21_m09():
    res = one(host_at_door([ev("move", HOST, to="z_kitchen"), ev("open", HOST, target="op_front_door")]))
    refs = {f["entity"]: f for f in res["findings"] if f.get("attribute") == "reference"}
    assert refs["z_kitchen"]["rule"] == "ZONE_UNMAPPED" and refs["op_front_door"]["rule"] == "OPENING_UNMAPPED"
    assert res["effectiveExit"]["characters"][HOST]["zone"] == "z_door"
    # The engine's own opening and the exact Bible object name are accepted.
    assert v2.resolve_opening(s.room(), "obj_door") == ("obj_door", None)
    assert v2.resolve_opening(s.room(), "door") == ("obj_door", None)


def test_the_door_test_is_shared_and_unchanged_d1_rule_3():
    import re
    old = lambda category, name: category == "structural" and re.search(r"door|문(?![가-힣])|현관", name.lower()) is not None  # noqa: E731
    cases = [("structural", "door"), ("structural", "front door"), ("structural", "현관문"), ("structural", "문"),
             ("structural", "문서"), ("structural", "window"), ("furniture", "door"), ("structural", "Doorway")]
    for category, name in cases:
        assert drafts.is_door(category, name) == old(category, name), (category, name)
    proposal = drafts.zone_proposal(s.bible_room()["version"])
    assert [z["zoneId"] for z in proposal["zones"] if z.get("boundary")] == ["z_door"]


# --- spaces and crossings (D1 condition 4, D10 S2, M10, M18, M19, M66) ----------------------------------------------


def outside_at_open_door(events, refs=("P0054",)):
    chars = [char(HOST, "z_door"), char(VISITOR, "ext_z_door")]
    return graph("S02_MEETING", chars, [shot("SH1", kind="scene_change"), shot("SH2", events)],
                 openings=[{"opening_id": "obj_door", "state": "open"}])


def test_crossing_into_the_room_is_routed_to_review_whatever_it_cites_and_shows_the_beat_m66_m10():
    res = one(outside_at_open_door([ev("cross", VISITOR, target="obj_door", to="z_door", refs=["P0054"],
                                       detail="steps across the threshold into the room")]))
    assert "SIDE_CHANGE" in rules(res) and res["status"] == "review"
    item = next(i for i in res["reviewItems"] if "SIDE_CHANGE" in i["rules"])
    assert any(b.startswith("S02_B07: ") for b in item["evidence"]["citedBeats"])  # the hug beat P0054 belongs to
    assert item["evidence"]["stagingCitation"] == {"source_refs": ["P0054"], "verified": False}
    assert res["effectiveExit"]["characters"][VISITOR]["zone"] == "ext_z_door"  # held until answered (D3)


def test_a_closed_or_ajar_door_cannot_be_crossed_ct04():
    for state in ("closed", "ajar"):
        g = graph("S02_MEETING", [char(HOST, "z_door"), char(VISITOR, "ext_z_door")],
                  [shot("SH1", kind="scene_change"), shot("SH2", [ev("cross", VISITOR, target="obj_door", to="z_door", refs=["P0054"])])],
                  openings=[{"opening_id": "obj_door", "state": state}])
        res = one(g)
        assert "DOOR_PASSAGE_CLOSED" in rules(res), state


def test_moving_to_the_other_side_without_crossing_is_refused_d1_condition_4():
    res = one(outside_at_open_door([ev("move", VISITOR, to="z_door")]))
    assert "SIDE_CHANGE_WITHOUT_CROSSING" in rules(res)


def test_entering_outside_before_the_door_opens_is_fine_m18():
    g = host_at_door([ev("enter", VISITOR, to="ext_z_door", refs=["P0038"]), ev("open", HOST, target="obj_door", refs=["P0038"])],
                      extra=[char(VISITOR, None, present=False)])
    res = one(g)
    assert rules(res, "integrity") == []
    assert res["effectiveExit"]["characters"][VISITOR] | {} and res["effectiveExit"]["characters"][VISITOR]["zone"] == "ext_z_door"


def test_contact_across_the_door_needs_it_open_m19():
    ok = one(outside_at_open_door([ev("hug", VISITOR, target=HOST, refs=["P0054"])]))
    assert rules(ok, "integrity") == []
    g = graph("S02_MEETING", [char(HOST, "z_door"), char(VISITOR, "ext_z_door")],
              [shot("SH1", kind="scene_change"), shot("SH2", [ev("hug", VISITOR, target=HOST, refs=["P0054"])])],
              openings=[{"opening_id": "obj_door", "state": "closed"}])
    assert "CONTACT_NOT_ADJACENT" in rules(one(g))


# --- D5: the door model v2, block/unblock (M05-M07, M36) ------------------------------------------------------------


def test_open_and_close_honour_to_and_ajar_is_real_m07():
    res = one(host_at_door([ev("open", HOST, target="obj_door", refs=["P0038"]),
                             ev("close", HOST, target="obj_door", to="ajar", refs=["P0038"]),
                             ev("close", HOST, target="obj_door", refs=["P0038"])]))
    assert rules(res, "integrity") == []
    assert res["effectiveExit"]["openings"]["obj_door"]["position"] == "closed"


def test_already_errors_only_when_nothing_changes_v2_2():
    res = one(host_at_door([ev("close", HOST, target="obj_door", refs=["P0038"])]))
    assert "ALREADY_CLOSED" in rules(res)
    res = one(host_at_door([ev("open", HOST, target="obj_door", to="ajar", refs=["P0038"]),
                             ev("close", HOST, target="obj_door", refs=["P0038"])]))
    assert "ALREADY_CLOSED" not in rules(res)


def test_a_foot_holds_the_door_ajar_and_moves_nobody_m36():
    g = outside_at_open_door([ev("block", VISITOR, target="obj_door", refs=["P0074"])])
    g["scene"]["shots"].append(shot("SH3", [ev("close", HOST, target="obj_door", refs=["P0074"])]))
    g["scene"]["shots"].append(shot("SH4", [ev("unblock", VISITOR, target="obj_door", refs=["P0084"])]))
    g["scene"]["shots"].append(shot("SH5", [ev("close", HOST, target="obj_door", refs=["P0084"])]))
    res = one(g, "S03_WARNING")
    doors = [st["openings"]["obj_door"]["position"] for st in res["states"]] + [res["effectiveExit"]["openings"]["obj_door"]["position"]]
    assert doors == ["open", "open", "ajar", "ajar", "ajar", "closed"]
    assert res["states"][2]["openings"]["obj_door"]["blockedBy"] == VISITOR
    assert rules(res, "integrity") == ["DOOR_BLOCKED"]  # SH3: she cannot shut it while his foot is there
    assert all(st["characters"][VISITOR]["zone"] == "ext_z_door" for st in res["states"])


def test_a_closed_door_cannot_be_blocked_and_only_the_blocker_unblocks():
    g = graph("S03_WARNING", [char(HOST, "z_door"), char(VISITOR, "ext_z_door")],
              [shot("SH1", kind="scene_change"), shot("SH2", [ev("block", VISITOR, target="obj_door", refs=["P0074"]),
                                                               ev("unblock", HOST, target="obj_door", refs=["P0074"])])],
              openings=[{"opening_id": "obj_door", "state": "closed"}])
    assert {"BLOCK_CLOSED_DOOR", "NOT_BLOCKING"} <= set(rules(one(g, "S03_WARNING")))


# --- D6: posture and movement (M03, M41) ---------------------------------------------------------------------------


def test_movement_ends_at_a_cut_that_is_not_continuous_m41():
    g = graph("S02_MEETING", [char(HOST, "z_bed", posture="running")], [
        shot("SH1", kind="scene_change"), shot("SH2", kind="continuous"), shot("SH3", kind="reaction")])
    res = one(g)
    moves = [st["characters"][HOST]["movement"] for st in res["states"]]
    assert moves == ["running", "running", "stationary"]
    assert [st["characters"][HOST]["posture"] for st in res["states"]] == ["standing"] * 3
    assert res["effectiveExit"]["prov"][f"c:{HOST}:movement"]["provenance"] == "movement_end"


def test_movement_is_not_inherited_across_a_scene_boundary_unless_continuous_m03():
    inherited = one(graph("S02_MEETING", [char(HOST, "z_door", posture="running")], [shot("SH1", kind="scene_change")]))["effectiveExit"]
    nxt = graph("S03_WARNING", [char(HOST, "z_door", posture="running")], [shot("SH9", kind="scene_change")])
    res = one(nxt, "S03_WARNING", inherited, release="none")
    assert res["states"][0]["characters"][HOST]["movement"] == "stationary"
    assert not {"CT07", "ENTRY_DEPARTURE"} & set(rules(res, "integrity"))
    cont = graph("S03_WARNING", [char(HOST, "z_door", posture="running")], [shot("SH9", kind="continuous")])
    assert one(cont, "S03_WARNING", inherited, release="none")["states"][0]["characters"][HOST]["movement"] == "running"


# --- D7: carry and containment (M45, M48, M49) ---------------------------------------------------------------------


def bag_scene(events, *, bag=None, phone=None, extra_chars=None, openings=None):
    props = [dict(bag or BAG), dict(phone or PHONE)]
    chars = [char(HOST, "z_door")] + (extra_chars or [])
    return graph("S02_MEETING", chars, [shot("SH1", kind="scene_change"), shot("SH2", events)], props=props,
                 openings=openings)


def test_wearing_a_bag_and_putting_the_phone_in_it_then_taking_it_out_m45():
    res = one(bag_scene([ev("pick_up", HOST, target="p_host_bag", carry="worn", refs=["P0038"]),
                         ev("pick_up", HOST, target="I_HOST_PHONE", refs=["P0038"])], phone=dict(PHONE, zone="z_door")))
    ex = res["effectiveExit"]
    assert ex["props"]["p_host_bag"]["carry"] == "worn" and ex["props"]["I_HOST_PHONE"]["carry"] == "hand"
    g = bag_scene([ev("put_down", HOST, target="I_HOST_PHONE", to="p_host_bag", refs=["P0038"]),
                   ev("pick_up", HOST, target="I_HOST_PHONE", refs=["P0036"])],
                  bag=dict(BAG, zone=None, holder=HOST, carry="worn"), phone=dict(PHONE, zone=None, holder=HOST))
    res = one(g)
    assert rules(res, "integrity") == []
    assert res["effectiveExit"]["props"]["I_HOST_PHONE"]["holder"] == HOST


def test_taking_out_of_or_putting_into_a_container_out_of_reach_is_refused_m45():
    far_bag = dict(BAG, zone="z_bed")
    inside = dict(PHONE, zone=None, contained_in="p_host_bag")
    assert "NOT_REACHABLE" in rules(one(bag_scene([ev("pick_up", HOST, target="I_HOST_PHONE", refs=["P0036"])],
                                                  bag=far_bag, phone=inside)))
    held = dict(PHONE, zone=None, holder=HOST)
    assert "NOT_REACHABLE" in rules(one(bag_scene([ev("put_down", HOST, target="I_HOST_PHONE", to="p_host_bag", refs=["P0038"])],
                                                  bag=far_bag, phone=held)))


def test_a_contained_item_has_no_holder_and_moves_with_its_container_m48():
    bag = dict(BAG, zone=None, holder=HOST, carry="worn")
    inside = dict(PHONE, zone=None, contained_in="p_host_bag")
    g = bag_scene([ev("hand_over", HOST, target="p_host_bag", to=VISITOR, refs=["P0054"])], bag=bag, phone=inside,
                  extra_chars=[char(VISITOR, "z_door")])
    res = one(g)
    start, ex = res["states"][0], res["effectiveExit"]
    assert v2.carried_by(start, HOST) == ["p_host_bag"]  # never the phone
    assert ex["props"]["I_HOST_PHONE"]["holder"] is None and ex["props"]["I_HOST_PHONE"]["contained_in"] == "p_host_bag"
    assert v2.prop_location(ex, "I_HOST_PHONE")["holder"] == VISITOR and v2.carried_by(ex, VISITOR) == ["p_host_bag"]


def test_no_teleportation_a_contained_phone_stays_until_taken_out_m49():
    bag = dict(BAG, zone=None, holder=HOST, carry="worn")
    inside = dict(PHONE, zone=None, contained_in="p_host_bag")
    g = bag_scene([ev("hand_over", HOST, target="I_HOST_PHONE", to=VISITOR, refs=["P0054"]),
                   ev("put_down", HOST, target="I_HOST_PHONE", to="z_bed", refs=["P0038"])], bag=bag, phone=inside,
                  extra_chars=[char(VISITOR, "z_door")])
    g["scene"]["shots"].append(shot("SH3", kind="reaction"))
    res = one(g)
    assert rules(res, "integrity").count("NOT_HOLDING") == 2
    assert all(st["props"]["I_HOST_PHONE"]["contained_in"] == "p_host_bag" for st in res["states"])
    # Putting the bag down in z_bed: the phone is now in z_bed, still inside.
    g2 = bag_scene([ev("move", HOST, to="z_bed"), ev("put_down", HOST, target="p_host_bag", to="z_bed", refs=["P0038"])],
                   bag=bag, phone=inside)
    ex = one(g2)["effectiveExit"]
    assert v2.prop_location(ex, "I_HOST_PHONE") == {"holder": None, "zone": "z_bed"}
    assert ex["props"]["I_HOST_PHONE"]["contained_in"] == "p_host_bag"
    # A continuous entry that puts it in her hand while the exit had it in the bag is a departure.
    nxt = graph("S03_WARNING", [char(HOST, "z_door")], [shot("SH9", kind="scene_change")],
                props=[dict(bag), dict(PHONE, zone=None, holder=HOST)])
    res3 = one(nxt, "S03_WARNING", one(bag_scene([], bag=bag, phone=inside))["effectiveExit"], release="none")
    item = next(i for i in res3["reviewItems"] if i["entity"] == "I_HOST_PHONE")
    assert "ENTRY_DEPARTURE" in item["rules"]
    assert res3["states"][0]["props"]["I_HOST_PHONE"]["contained_in"] == "p_host_bag"


def test_re_carry_changes_only_the_carry_p08():
    bag = dict(BAG, zone=None, holder=HOST, carry="hand")
    res = one(bag_scene([ev("pick_up", HOST, target="p_host_bag", carry="worn", refs=["P0038"])], bag=bag))
    assert rules(res, "integrity") == [] and res["effectiveExit"]["props"]["p_host_bag"]["carry"] == "worn"


def test_a_container_cannot_go_inside_itself_or_its_contents():
    bag = dict(BAG, zone=None, holder=HOST, carry="hand")
    res = one(bag_scene([ev("put_down", HOST, target="p_host_bag", to="p_host_bag", refs=["P0038"])], bag=bag))
    assert "CONTAINER_CYCLE" in rules(res)


# --- D8: reblocks (M51-M57) --------------------------------------------------------------------------------------


def reblock(reason, *, zone=None, posture=None, facing=None, refs=None, **item):
    return ev("reblock", None, reason=reason, refs=refs or [],
              characters=[dict({"entity_id": HOST, "zone": zone, "posture": posture, "facing": facing}, **item)])


def two_shots(second_events, *, kind="cut_in", camera=None):
    return graph("S02_MEETING", [char(HOST, "z_door")], [
        shot("SH1", kind="scene_change", camera={"size": "MS", "angle": "eye", "toward": HOST}),
        shot("SH2", second_events, kind=kind, camera=camera or {"size": "MS", "angle": "eye", "toward": HOST})])


def test_a_reblock_takes_effect_at_the_cut_before_the_first_frame_r1():
    res = one(two_shots([reblock("story_beat", zone="z_window", refs=["P0042"])]))
    assert res["states"][1]["characters"][HOST]["zone"] == "z_window"
    assert res["effectiveExit"]["prov"][f"c:{HOST}:zone"]["provenance"] == "reblock"


def test_a_reblock_in_a_continuous_shot_or_after_an_event_is_not_at_a_cut_m51():
    res = one(two_shots([reblock("story_beat", zone="z_window", refs=["P0042"])], kind="continuous"))
    assert "REBLOCK_NOT_AT_CUT" in rules(res) and res["effectiveExit"]["characters"][HOST]["zone"] == "z_door"
    res = one(two_shots([ev("turn", HOST, target=VISITOR), reblock("story_beat", zone="z_window", refs=["P0042"])]))
    assert "REBLOCK_NOT_AT_CUT" in rules(res)


def test_cut_new_setup_needs_a_camera_change_and_changes_facing_only_m52():
    turned = one(two_shots([reblock("cut_new_setup", facing="obj_window")], camera={"size": "CU", "angle": "eye", "toward": HOST}))
    assert rules(turned, "integrity") == [] and turned["effectiveExit"]["characters"][HOST]["facing"] == "obj_window"
    same = one(two_shots([reblock("cut_new_setup", facing="obj_window")]))
    assert "REBLOCK_NO_SETUP_CHANGE" in rules(same)
    moved = one(two_shots([reblock("cut_new_setup", zone="z_window")], camera={"size": "CU", "angle": "eye", "toward": HOST}))
    assert "REBLOCK_OUT_OF_SCOPE" in rules(moved) and moved["effectiveExit"]["characters"][HOST]["zone"] == "z_door"


def test_story_beat_needs_this_scenes_paragraphs_m53():
    assert "REBLOCK_UNSOURCED" in rules(one(two_shots([reblock("story_beat", zone="z_window")])))
    assert "REBLOCK_UNSOURCED" in rules(one(two_shots([reblock("story_beat", zone="z_window", refs=["P0084"])])))
    assert rules(one(two_shots([reblock("story_beat", zone="z_window", refs=["P0042"])])), "integrity") == []


def test_time_passes_only_at_a_time_skip_m54():
    assert rules(one(two_shots([reblock("time_passes", zone="z_window")], kind="time_skip")), "integrity") == []
    assert "REBLOCK_REASON_NOT_ALLOWED" in rules(one(two_shots([reblock("time_passes", zone="z_window")], kind="reaction")))


def test_owner_instruction_is_engine_only_m55():
    assert "REBLOCK_REASON_NOT_ALLOWED" in rules(one(two_shots([reblock("owner_instruction", zone="z_window")])))
    engine = reblock("owner_instruction", zone="z_window")
    engine["_engine"] = True
    assert rules(one(two_shots([engine])), "integrity") == []


def test_a_reblock_never_crosses_a_side_a_room_or_its_scope_m56():
    assert "REBLOCK_CROSSES_SIDE" in rules(one(two_shots([reblock("story_beat", zone="ext_z_door", refs=["P0042"])])))
    assert "ZONE_UNMAPPED" in rules(one(two_shots([reblock("story_beat", zone="z_corridor", refs=["P0042"])])))
    scope = reblock("story_beat", zone="z_window", refs=["P0042"], holding=["I_HOST_PHONE"], outfit="coat")
    assert "REBLOCK_OUT_OF_SCOPE" in rules(one(two_shots([scope])))


def test_a_continuous_scene_start_changes_only_through_a_first_shot_reblock_m57():
    inherited = one(graph("S02_MEETING", [char(HOST, "z_door")], [shot("SH1", kind="scene_change")]))["effectiveExit"]
    moved = graph("S03_WARNING", [char(HOST, "z_open_floor")],
                  [shot("SH9", [reblock("story_beat", zone="z_open_floor", refs=["P0086"])], kind="scene_change")])
    res = one(moved, "S03_WARNING", inherited, release="none")
    assert "ENTRY_DEPARTURE" not in rules(res) and res["states"][0]["characters"][HOST]["zone"] == "z_open_floor"
    bare = graph("S03_WARNING", [char(HOST, "z_open_floor")], [shot("SH9", kind="scene_change")])
    res = one(bare, "S03_WARNING", inherited, release="none")
    assert "ENTRY_DEPARTURE" in rules(res) and res["states"][0]["characters"][HOST]["zone"] == "z_door"


def test_an_outfit_change_opening_a_skip_shot_is_at_the_cut_r8():
    g = graph("S02_MEETING", [char(HOST, "z_bed", outfit="nightwear")], [
        shot("SH1", kind="scene_change"),
        shot("SH2", [ev("change_outfit", HOST, refs=["P0038"], outfit="day clothes")], kind="time_skip"),
        shot("SH3", [ev("change_outfit", HOST, refs=["P0038"], outfit="coat")], kind="reaction")])
    res = one(g)
    assert res["states"][1]["characters"][HOST]["outfit"] == "day clothes"   # before SH2's first frame
    assert res["states"][2]["characters"][HOST]["outfit"] == "day clothes"   # an in-shot change shows after
    assert res["effectiveExit"]["characters"][HOST]["outfit"] == "coat"


# --- D10: the source floor (M64, M68) -------------------------------------------------------------------------------


def test_lasting_changes_need_this_scenes_paragraphs_and_are_held_otherwise_m64():
    g = bag_scene([ev("pick_up", HOST, target="p_host_bag", refs=[]),
                   ev("open", HOST, target="obj_door", refs=["SH002"]),
                   ev("enter", VISITOR, to="ext_z_door", refs=["P9999"])], extra_chars=[char(VISITOR, None, present=False)])
    res = one(g)
    assert rules(res, "integrity").count("CHANGE_WITHOUT_SOURCE") == 3
    ex = res["effectiveExit"]
    assert ex["props"]["p_host_bag"]["holder"] is None and ex["openings"]["obj_door"]["position"] == "closed"
    assert not ex["characters"][VISITOR]["present"]


def test_position_posture_and_contact_are_outside_the_floor_m68():
    res = one(host_at_door([ev("move", HOST, to="z_bed"), ev("sit", HOST), ev("turn", HOST, target="obj_door")]))
    assert "CHANGE_WITHOUT_SOURCE" not in rules(res)


def test_without_beats_the_floor_is_not_evaluated():
    res = v2.evaluate_scene(s.scene_input(host_at_door([ev("open", HOST, target="obj_door")]), "S02_MEETING", with_beats=False), None)
    assert "CHANGE_WITHOUT_SOURCE" not in rules(res)


# --- S5: conditions (M69, M74-M79, M81, M84, M85) ------------------------------------------------------------------


def test_asleep_until_action_ends_at_her_first_own_event_m74_m75():
    g = graph("S02_MEETING", [char(HOST, "z_bed", posture="lying",
                                   conditions=[{"text": "asleep", "kind": "temporary", "until": "action"}])], [
        shot("SH1", kind="scene_change"), shot("SH2", [ev("stand", HOST)], kind="continuous"), shot("SH3", kind="continuous")])
    res = one(g)
    texts = [[p["text"] for p in st["characters"][HOST]["conditions"]] for st in res["states"]]
    assert texts == [["asleep"], ["asleep"], []]
    assert res["effectiveExit"]["prov"][f"c:{HOST}:condition:asleep"]["provenance"] == "condition_end"


def test_a_temporary_condition_ends_at_a_time_skip_cut_m69():
    g = graph("S02_MEETING", [char(HOST, "z_bed", conditions=[{"text": "drowsy", "kind": "temporary"}])], [
        shot("SH1", kind="scene_change"), shot("SH2", kind="reaction"), shot("SH3", kind="time_skip")])
    res = one(g)
    assert [len(st["characters"][HOST]["conditions"]) for st in res["states"]] == [1, 1, 0]


def test_temporary_conditions_across_boundaries_m76():
    first = graph("S02_MEETING", [char(HOST, "z_door", conditions=[{"text": "out of breath", "kind": "temporary"}])],
                  [shot("SH1", kind="scene_change")])
    ex = one(first)["effectiveExit"]
    cont = graph("S03_WARNING", [char(HOST, "z_door", conditions=[{"text": "out of breath", "kind": "temporary"}])],
                 [shot("SH9", kind="scene_change")])
    assert [p["text"] for p in one(cont, "S03_WARNING", ex, release="none")["states"][0]["characters"][HOST]["conditions"]] == ["out of breath"]
    later = graph("S03_WARNING", [char(HOST, "z_door")], [shot("SH9", kind="scene_change")])
    assert one(later, "S03_WARNING", ex, release="positions")["states"][0]["characters"][HOST]["conditions"] == []
    dream = graph("S01_DREAM", [char(HOST, "z_door")], [shot("SH0", kind="scene_change")])
    assert v2.evaluate_episode([s.scene_input(first, "S02_MEETING", release="all"),
                                dict(s.scene_input(dream, "S01_DREAM", release="all"), timeline="dream")])["scenes"][1]["states"][0]["characters"][HOST]["conditions"] == []


def test_a_temporary_condition_is_never_promoted_m77():
    cond = [{"text": "tired", "kind": "temporary"}]
    scenes = [s.scene_input(graph(sid, [char(HOST, "z_door", conditions=cond)], [shot(f"{sid}_1", kind="scene_change")]), sid,
                            release="all" if i == 0 else "none") for i, sid in enumerate(("S02_MEETING", "S03_WARNING"))]
    out = v2.evaluate_episode(scenes)
    assert [p["kind"] for p in out["scenes"][-1]["effectiveExit"]["characters"][HOST]["conditions"]] == ["temporary"]


def test_injure_needs_a_source_and_lasts_until_heal_m78():
    unsourced = one(host_at_door([ev("injure", HOST, target=HOST, detail="left arm cut")]))
    assert "CHANGE_WITHOUT_SOURCE" in rules(unsourced) and unsourced["effectiveExit"]["characters"][HOST]["conditions"] == []
    g = graph("S02_MEETING", [char(HOST, "z_door")], [
        shot("SH1", kind="scene_change"), shot("SH2", [ev("injure", HOST, target=HOST, detail="left arm cut", refs=["P0042"])]),
        shot("SH3", kind="time_skip")])
    ex = one(g)["effectiveExit"]
    assert [(p["text"], p["kind"]) for p in ex["characters"][HOST]["conditions"]] == [("left arm cut", "physical")]
    healed = one(graph("S03_WARNING", [char(HOST, "z_door", conditions=[{"text": "left arm cut", "kind": "physical"}])],
                       [shot("SH9", [ev("heal", HOST, target=HOST, detail="left arm cut", refs=["P0086"])], kind="scene_change")]),
                 "S03_WARNING", ex, release="none")
    assert healed["effectiveExit"]["characters"][HOST]["conditions"] == []
    assert "HEAL_WITHOUT_INJURY" in rules(one(host_at_door([ev("heal", HOST, target=HOST, refs=["P0042"])])))


# --- RC4 D8: a heal ends only the physical conditions it names -------------------------------------------------------

ARM = {"text": "left arm cut", "kind": "physical"}
LEG = {"text": "broken leg", "kind": "physical"}
INJURED = {"text": "injured", "kind": "physical"}
BLIND = {"text": "blind in one eye", "kind": "permanent"}
SOAKED = ("soaked", "temporary")
NOTHING_TO_HEAL = f"heal: {HOST} has no physical condition to heal"


def healing(parts, *, soaked=False, **heal):
    """The host, carrying ``parts`` (established by approved facts) and, with ``soaked``, a temporary condition, heals
    in SH002 (a sourced heal with ``heal``'s fields). Returns the scene result and the host's exit conditions."""
    events = [ev("set_condition", HOST, refs=["P0042"], conditions=[{"text": "soaked", "kind": "temporary"}])] \
        if soaked else []
    events.append(ev("heal", HOST, target=HOST, refs=["P0042"], **heal))
    g = graph("S02_MEETING", [char(HOST, "z_door", conditions=copy.deepcopy(parts))],
              [shot("SH001", kind="scene_change"), shot("SH002", events)])
    facts = {HOST: [{"id": f"f{i}", "text": p["text"], "kind": p["kind"]} for i, p in enumerate(parts)]}
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING"), None, facts=facts)
    assert "ENGINE_ERROR" not in rules(res)
    return res, [(p["text"], p["kind"]) for p in res["effectiveExit"]["characters"][HOST]["conditions"]]


def heal_findings(res):
    return [(f["rule"], f["level"], f["message"]) for f in res["findings"] if f["rule"].startswith("HEAL_")]


def as_left(*parts):
    return [(p["text"], p["kind"]) for p in parts]


def test_d8_a_bare_heal_ends_the_only_physical_condition_e1():
    res, left = healing([ARM, BLIND], soaked=True)
    assert left == [*as_left(BLIND), SOAKED] and heal_findings(res) == []


def test_d8_a_bare_heal_with_several_physical_conditions_ends_none_and_is_reviewed_e2():
    res, left = healing([ARM, LEG, BLIND])
    assert left == as_left(ARM, LEG, BLIND)
    assert heal_findings(res) == [("HEAL_TARGET_AMBIGUOUS", "integrity",
                                   f"heal: {HOST} has 2 physical conditions and the heal names none of them")]
    item = next(i for i in res["reviewItems"] if i.get("kind") == "event" and i.get("verb") == "heal")
    assert item["rules"] == ["HEAL_TARGET_AMBIGUOUS"] and item["open"] and res["status"] == "review"
    assert v2.answerable(item) == ["keep_inherited", "restage"]
    with pytest.raises(ValueError):
        v2.build_answer_record(item, "accept_staged", reason="ok", by={"uid": "u"}, at="t", direction_digest="d")
    # An accept the engine never offers changes nothing: the heal stays rejected and its item stays open.
    forged = {"answerId": "a-1", "itemId": item["id"], "answer": "accept_staged", "inheritedValue": item["inherited"],
              "stagedValue": item["staged"], "stale": False}
    g = graph("S02_MEETING", [char(HOST, "z_door", conditions=[copy.deepcopy(ARM), copy.deepcopy(LEG)])],
              [shot("SH001", kind="scene_change"), shot("SH002", [ev("heal", HOST, target=HOST, refs=["P0042"])])])
    facts = {HOST: [{"id": "f0", "text": ARM["text"], "kind": "physical"}, {"id": "f1", "text": LEG["text"],
                                                                             "kind": "physical"}]}
    again = v2.evaluate_scene(s.scene_input(g, "S02_MEETING"), None, answers={item["id"]: forged}, facts=facts)
    assert [(p["text"], p["kind"]) for p in again["effectiveExit"]["characters"][HOST]["conditions"]] == as_left(ARM, LEG)
    assert next(i for i in again["reviewItems"] if i["id"] == item["id"])["open"]
    assert "event:SH002:0" not in again["effectiveExit"].get("prov", {})


def test_d8_the_ambiguity_is_integrity_never_acceptable_and_never_demoted():
    from app.core import rc3_continuity_calibration as cal

    assert "HEAL_TARGET_AMBIGUOUS" in v2.INTEGRITY and "HEAL_TARGET_AMBIGUOUS" in v2.NOT_ACCEPTABLE
    assert "HEAL_TARGET_AMBIGUOUS" in cal.NEVER_ACCEPTABLE and "HEAL_TARGET_AMBIGUOUS" not in cal.DEMOTABLE


@pytest.mark.parametrize(("parts", "detail", "left"), [
    ([INJURED, LEG], "leg", [INJURED]),  # the old "injur" catch-all no longer ends the unrelated injury
    ([ARM, {"text": "old injury scar", "kind": "physical"}], "arm", [{"text": "old injury scar", "kind": "physical"}]),
    ([ARM, {"text": "right arm bruise", "kind": "physical"}, LEG], "arm", [LEG]),  # every condition it names
    ([ARM, LEG], "  LEFT ARM ", [LEG]),  # case-insensitive, the detail's own whitespace trimmed
    ([ARM, LEG], "Broken", [ARM]),
])
def test_d8_a_detail_ends_only_the_physical_conditions_containing_it_e3(parts, detail, left):
    res, after = healing(parts, detail=detail)
    assert after == as_left(*left) and heal_findings(res) == []


@pytest.mark.parametrize("detail", ["head", "broken leg.", "left  arm"])
def test_d8_a_detail_that_names_no_physical_condition_is_heal_without_injury(detail):
    # No new normalization: a trailing period or doubled space is compared as written (D8-3).
    res, left = healing([ARM, LEG, BLIND], detail=detail)
    assert left == as_left(ARM, LEG, BLIND)
    assert heal_findings(res) == [("HEAL_WITHOUT_INJURY", "integrity", NOTHING_TO_HEAL)]


@pytest.mark.parametrize("detail", [None, "", "   "])
def test_d8_a_blank_detail_is_a_bare_heal(detail):
    _, left = healing([ARM, BLIND], detail=detail)
    assert left == as_left(BLIND)
    res, left = healing([ARM, LEG], detail=detail)
    assert left == as_left(ARM, LEG) and [r for r, _, _ in heal_findings(res)] == ["HEAL_TARGET_AMBIGUOUS"]


@pytest.mark.parametrize("detail", [None, "blind", "soaked", "in", "eye"])
def test_d8_permanent_and_temporary_conditions_survive_every_heal_e4(detail):
    res, left = healing([BLIND], soaked=True, detail=detail)
    assert left == [*as_left(BLIND), SOAKED]
    assert heal_findings(res) == [("HEAL_WITHOUT_INJURY", "integrity", NOTHING_TO_HEAL)]
    _, left = healing([ARM, BLIND], soaked=True, detail=detail if detail != "in" else "arm")
    assert as_left(BLIND)[0] in left and SOAKED in left


@pytest.fixture
def registered_readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()


@pytest.mark.parametrize(("injuries", "heal_proposes"), [(["left arm cut"], True),
                                                         (["left arm cut", "broken leg"], False)])
def test_d8_a_rejected_ambiguous_heal_never_reaches_the_ledger(registered_readers, injuries, heal_proposes):
    injure = [ev("injure", HOST, target=HOST, detail=text, refs=["P0042"]) for text in injuries]
    g = graph("S02_MEETING", [char(HOST, "z_door")], [
        shot("SH001", kind="scene_change"), shot("SH002", injure), shot("SH003", [ev("heal", HOST, target=HOST,
                                                                                      refs=["P0042"])])])
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING"), None)
    stamped = v2.scene_record(g, res)["graph"]
    events = v2.ledger_events_v2(stamped)
    assert [e for e in events if e[0] == 1] == [(1, i, None) for i in range(len(injuries))]
    assert ([e for e in events if e[0] == 2] == [(2, 0, None)]) is heal_proposes


def test_d8_the_world_change_function_stays_pure():
    # The function D8 edits imports nothing and does no I/O (the import guard, ``…_m82``, cannot see a builtin call).
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(v2._world))
    io_names = {"open", "print", "input", "exec", "eval", "compile", "__import__", "breakpoint", "os", "sys", "io",
                "pathlib", "subprocess", "socket", "shutil", "tempfile", "logging", "requests", "httpx"}
    io_methods = {"write", "writelines", "write_text", "write_bytes", "unlink", "mkdir", "rmdir", "touch", "flush",
                  "send", "sendall"}
    assert not [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]
    assert not {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} & io_names
    assert not {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)} \
        & io_methods


def test_an_injury_dropped_at_a_boundary_is_a_departure_and_stays_m79():
    hurt = [{"text": "left arm cut", "kind": "physical"}]
    start = graph("S02_MEETING", [char(HOST, "z_door", conditions=hurt)], [shot("SH1", kind="scene_change")])
    # The injury is established (an approved ledger fact), so S02 ends with it.
    ex = v2.evaluate_scene(s.scene_input(start, "S02_MEETING"), None,
                           facts={HOST: [{"id": "f1", "text": "left arm cut", "kind": "physical"}]})["effectiveExit"]
    for release in ("none", "positions"):
        dropped = graph("S03_WARNING", [char(HOST, "z_door")], [shot("SH9", kind="scene_change")])
        res = one(dropped, "S03_WARNING", ex, release=release)
        assert "ENTRY_DEPARTURE" in rules(res, "integrity") and res["status"] == "review", release
        assert [p["text"] for p in res["states"][0]["characters"][HOST]["conditions"]] == ["left arm cut"], release


def test_an_emotion_is_not_a_condition_kind_m81():
    g = graph("S02_MEETING", [char(HOST, "z_door", conditions=[{"text": "alarmed", "kind": "emotional"}])], [shot("SH1", kind="scene_change")])
    res = one(g)
    assert "CONDITION_KIND_INVALID" in rules(res, "record") and res["effectiveExit"]["characters"][HOST]["conditions"] == []


def test_physical_and_permanent_parts_need_evidence_m84():
    g = graph("S02_MEETING", [char(HOST, "z_door", conditions=[{"text": "blind", "kind": "permanent"},
                                                                 {"text": "cast on left arm", "kind": "physical"}])],
              [shot("SH1", kind="scene_change")])
    res = one(g)
    assert {"PERMANENT_WITHOUT_EVIDENCE", "PHYSICAL_WITHOUT_EVIDENCE"} <= set(rules(res, "integrity"))
    assert res["effectiveExit"]["characters"][HOST]["conditions"] == []
    with_fact = v2.evaluate_scene(s.scene_input(g, "S02_MEETING"), None, facts={HOST: [{"id": "canon:1", "text": "blind", "kind": "permanent"}]})
    assert [p["text"] for p in with_fact["effectiveExit"]["characters"][HOST]["conditions"] if p["kind"] == "permanent"] == ["blind"]


def test_a_permanent_fact_contradicted_by_the_entry_is_a_departure_m85():
    fact = {HOST: [{"id": "canon:1", "text": "blind", "kind": "permanent"}]}
    ex = v2.evaluate_scene(s.scene_input(graph("S02_MEETING", [char(HOST, "z_door")], [shot("SH1", kind="scene_change")]),
                                         "S02_MEETING"), None, facts=fact)["effectiveExit"]
    res = one(graph("S03_WARNING", [char(HOST, "z_door")], [shot("SH9", kind="scene_change")]), "S03_WARNING", ex, release="none")
    assert "ENTRY_DEPARTURE" in rules(res, "integrity")
    assert [p["text"] for p in res["states"][0]["characters"][HOST]["conditions"]] == ["blind"]


def test_untyped_conditions_are_integrity_problems_in_stamped_graphs_and_untyped_in_audit():
    g = graph("S02_MEETING", [dict(char(HOST, "z_door"), conditions=None, condition="Drowsy, just woke up.")], [shot("SH1", kind="scene_change")])
    assert "CONDITION_KIND_MISSING" in rules(one(g), "integrity")
    audit = v2.evaluate_scene(s.scene_input(g, "S02_MEETING"), None, legacy=True)
    assert "CONDITION_KIND_MISSING" not in rules(audit)


def test_set_condition_replaces_only_temporary_parts_p07():
    g = graph("S02_MEETING", [char(HOST, "z_door", conditions=[{"text": "drowsy", "kind": "temporary"}])], [
        shot("SH1", kind="scene_change"),
        shot("SH2", [ev("injure", HOST, target=HOST, detail="bruised knee", refs=["P0042"]),
                     ev("set_condition", HOST, refs=["P0042"], conditions=[{"text": "out of breath", "until": "time_skip"},
                                                                         {"text": "furious", "kind": "emotional"}])])])
    res = one(g)
    parts = res["effectiveExit"]["characters"][HOST]["conditions"]
    assert [(p["text"], p["kind"]) for p in parts] == [("bruised knee", "physical"), ("out of breath", "temporary")]
    assert "CONDITION_KIND_INVALID" in rules(res, "record")


# --- unknown IDs and verbs ------------------------------------------------------------------------------------------


def test_a_move_to_no_zone_is_unknown_zone_as_in_v1():
    res = one(host_at_door([ev("move", HOST, to=None)]))
    assert rules(res, "integrity") == ["UNKNOWN_ZONE"]
    res = v2.evaluate_scene(s.scene_input(host_at_door([ev("move", HOST, to=None)]), "S02_MEETING", with_room=False), None)
    assert "SIDE_CHANGE_WITHOUT_CROSSING" not in rules(res)


def test_an_episode_with_no_usable_scene_is_empty_not_accepted():
    assert v2.evaluate_episode([])["status"] == "empty"


def test_unknown_verbs_entities_and_absent_actors_are_refused():
    g = host_at_door([ev("teleport", HOST, to="z_bed"), ev("sit", "C_NOBODY"), ev("sit", VISITOR),
                       ev("pick_up", HOST, target="p_nothing", refs=["P0038"])], extra=[char(VISITOR, None, present=False)])
    assert {"UNKNOWN_VERB", "UNKNOWN_ENTITY", "ACTOR_ABSENT"} <= set(rules(one(g), "integrity"))


def test_every_integrity_finding_has_an_open_item_and_the_scene_is_review():
    res = one(host_at_door([ev("teleport", HOST)]))
    open_items = [i for i in res["reviewItems"] if i["open"]]
    assert res["status"] == "review" and open_items
    for f in res["findings"]:
        if f["level"] == "integrity":
            assert f["evidence"].get("item") in {i["id"] for i in res["reviewItems"]}


# --- the engine never fails open (P-04, ROOM_UNAVAILABLE) ----------------------------------------------------------


def test_an_engine_failure_is_review_never_accepted_m89(monkeypatch):
    def boom(*a, **k):
        raise KeyError("broken")
    monkeypatch.setattr(v2, "_evaluate", boom)
    inherited = {"characters": {}, "props": {}, "openings": {}, "place": {"condition": ""}, "prov": {}}
    res = v2.evaluate_scene(s.scene_input(host_at_door([]), "S02_MEETING"), inherited)
    assert res["status"] == "review" and res["findings"][0]["rule"] == "ENGINE_ERROR"
    assert res["effectiveExit"] == inherited and res["effectiveExit"] is not inherited


def test_an_unreadable_room_is_review_and_a_roomless_place_is_evaluated_p05():
    unreadable = dict(s.scene_input(host_at_door([]), "S02_MEETING"), roomUnavailable=True)
    assert v2.evaluate_scene(unreadable, None)["status"] == "review"
    roomless = graph("S02_MEETING", [char(HOST, "z_apt")], [shot("SH1", kind="scene_change"),
                                                             shot("SH2", [ev("move", HOST, to="z_hall")])],
                     zones={"z_apt": "the flat", "z_hall": "the hall"})
    res = v2.evaluate_scene(s.scene_input(roomless, "S02_MEETING", with_room=False), None)
    assert res["status"] == "accepted" and res["effectiveExit"]["characters"][HOST]["zone"] == "z_hall"


# --- storage contract -----------------------------------------------------------------------------------------------


def test_stamp_lives_in_the_graph_and_the_record_holds_the_verdict_not_per_shot_states():
    res = one(host_at_door([]))
    record = v2.scene_record(host_at_door([]), res, {"model": {"provider": "x"}})
    assert v2.is_stamped(record["graph"]) and record["stateModel"] == "rc4.1" and record["doorModel"] == "v2"
    assert "states" not in record["stateValidation"] and record["stateValidation"]["status"] == "accepted"
    assert not v2.is_stamped(host_at_door([])) and record["model"] == {"provider": "x"}


def test_check_error_codes_name_the_scene_and_rule_of_each_open_item():
    res = one(host_at_door([ev("teleport", HOST)]))
    assert "STATE_REVIEW:S02_MEETING:UNKNOWN_VERB" in v2.check_error_codes([res])


def test_items_are_deterministic_across_runs():
    a = one(host_at_door([ev("teleport", HOST)]))
    b = one(host_at_door([ev("teleport", HOST)]))
    assert [i["id"] for i in a["reviewItems"]] == [i["id"] for i in b["reviewItems"]]


@pytest.mark.parametrize("answer", ["keep_inherited", "restage"])
def test_build_answer_record_requires_reason_identity_time_and_digest(answer):
    item = one(host_at_door([ev("teleport", HOST)]))["reviewItems"][0]
    with pytest.raises(ValueError):
        v2.build_answer_record(item, answer, reason="", by={"uid": "u"}, at="t", direction_digest="d")
    with pytest.raises(ValueError):
        v2.build_answer_record(item, "accept_staged", reason="ok", by={"uid": "u"}, at="t", direction_digest="d")
    record = v2.build_answer_record(item, answer, reason="ok", by={"uid": "u"}, at="t", direction_digest="d")
    assert record["answer"] == answer and record["itemId"] == item["id"]
