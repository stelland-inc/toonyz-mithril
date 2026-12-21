"""SA-P4 P4-F.a-2: ``compile_staging_v2``'s approved v2 rules (D5 V2-4, D6, D7 A6, SA-S5; QF-W).

Doors: position ("ajar" included) named by staging's description, else the Bible object's name, never an ID; ", held by
{name}" while blocked. Movement: "walking" / "running" in place of the posture while active. Carry: "holding" (hand),
worn items joined to "wearing" without repeating the outfit, pocketed items unseen. Lying items: only loose props in
view; nothing contained or pocketed. Conditions: typed parts joined with "; ", neutral parts left out under
``sheet_look``. Plus the REF S02/S03 regressions (SH006, the worn bag, the contained phone). Registered
only explicitly (F.a-4). Offline and $0."""

from __future__ import annotations

import copy
from itertools import product

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot

THIRD = "C_THIRD_PRESENT"
BOTH = [{"entity_id": HOST, "screen": "left"}, {"entity_id": VISITOR, "screen": "right"}]
DOOR_GRAPH_ZONES = {"z_bed": "a narrow bed", "z_hall": "the short hall"}


def _stamp(g: dict, scene_id: str = "S02_MEETING", release: str = "all", inherited=None, **kw) -> dict:
    res = v2.evaluate_scene(s.scene_input(g, scene_id, release=release, with_room=False, with_beats=False, **kw),
                            inherited)
    assert res["reader"]["passthrough"] is None
    return v2.scene_record(g, res)["graph"]


def _line(block: str, who: str) -> str:
    """The character's in-frame line: "In frame: {name} at screen …" or, with no screen or depth, "In frame: {name}, …"."""
    return next(line for line in block.splitlines()
                if line.startswith(f"In frame: {who} ") or line.startswith(f"In frame: {who},"))


def _prop(pid, description, *, zone=None, holder=None, carry=None, contained_in=None, condition=""):
    return {"prop_id": pid, "description": description, "zone": zone, "holder": holder, "carry": carry,
            "contained_in": contained_in, "condition": condition}


def _ref():
    """REF S02 and S03 (stamped, chained on the verified exit) with frames and staging's zone descriptions; no
    geography openings, so the door is named by the Bible's object name."""
    out = []
    inherited = None
    for fn, scene_id, release in ((s.ref_s02, "S02_MEETING", "all"), (s.ref_s03, "S03_WARNING", "none")):
        g = fn()
        for x in g["scene"]["shots"]:
            x["in_frame"] = copy.deepcopy(BOTH)
        g["scene"]["geography"]["zones"] = [{"zone_id": "z_bed", "description": "the bed"},
                                            {"zone_id": "z_door", "description": "inside the front door"},
                                            {"zone_id": "ext_z_door", "description": "outside the front door"}]
        res = v2.evaluate_scene(s.scene_input(g, scene_id, release=release), inherited)
        out.append(v2.scene_record(g, res)["graph"])
        inherited = res["effectiveExit"]
    return out


# --- doors (D5 V2-4) ----------------------------------------------------------------------------------------------------


def _doors():
    g = graph("S02_MEETING", [char(HOST, "z_bed"), char(VISITOR, "z_hall")], [
        shot("SH1", kind="scene_change", in_frame=[{"entity_id": HOST}]),
        shot("SH2", [ev("open", HOST, target="o_door")], in_frame=[{"entity_id": HOST}]),
        shot("SH3", [ev("close", HOST, target="o_door", to="ajar")], in_frame=[{"entity_id": HOST}]),
        shot("SH4", [ev("block", VISITOR, target="o_door")], in_frame=[{"entity_id": HOST}]),
        shot("SH5", [ev("unblock", VISITOR, target="o_door")], in_frame=[{"entity_id": HOST}]),
        shot("SH6", in_frame=[{"entity_id": HOST}]),
    ], openings=[{"opening_id": "o_door", "state": "closed"}], zones=DOOR_GRAPH_ZONES)
    g["scene"]["geography"]["openings"] = [{"opening_id": "o_door", "between": ["z_bed", "z_hall"],
                                            "description": "the front door"}]
    return _stamp(g)


def test_door_positions_closed_open_and_ajar_and_held_by_a_character():
    stamped = _doors()
    expected = {"SH1": "The front door is closed at the start.", "SH2": "The front door is closed at the start.",
                "SH3": "The front door is open at the start.", "SH4": "The front door is ajar at the start.",
                "SH5": f"The front door is ajar at the start, held by {VISITOR}.",
                "SH6": "The front door is ajar at the start."}
    for shot_id, line in expected.items():
        block = v2.compile_staging_v2(stamped, shot_id, {}, first_frame=True).splitlines()
        assert [x for x in block if "front door" in x] == [line], shot_id


def test_a_door_staging_does_not_describe_takes_the_bible_object_name_and_staging_s_wins_when_given():
    _, s03 = _ref()
    assert "Door is ajar at the start, held by C_VISITOR_PRESENT." in \
        v2.compile_staging_v2(s03, "SH011", {}, first_frame=True).splitlines()
    described = copy.deepcopy(s03)
    described["scene"]["geography"]["openings"] = [{"opening_id": "obj_door", "between": ["z_door", "ext_z_door"],
                                                    "description": "the front door"}]
    assert "The front door is ajar at the start, held by C_VISITOR_PRESENT." in \
        v2.compile_staging_v2(described, "SH011", {}, first_frame=True).splitlines()


def test_a_door_nothing_names_is_left_out_and_never_printed_as_an_id():
    s02, s03 = _ref()
    for stamped in (s02, s03):
        nameless = copy.deepcopy(stamped)
        nameless["stamp"]["reader"]["geo"]["openings"]["obj_door"]["name"] = None
        for x in nameless["scene"]["shots"]:
            block = v2.compile_staging_v2(nameless, x["shot_id"], {}, first_frame=True)
            assert "obj_door" not in block and "door is" not in block.lower()
    # SH006: HOST faces the door; with no name for it, the facing is left out rather than printed as an ID.
    nameless = copy.deepcopy(s02)
    nameless["stamp"]["reader"]["geo"]["openings"]["obj_door"]["name"] = None
    assert "facing" not in _line(v2.compile_staging_v2(nameless, "SH006", {}, first_frame=True), HOST)
    assert "facing door" in _line(v2.compile_staging_v2(s02, "SH006", {}, first_frame=True), HOST)


def test_no_prop_or_opening_id_ever_prints():
    for stamped in _ref():
        for x in stamped["scene"]["shots"]:
            for first_frame, continuity, sheet_look, split_place in product((False, True), repeat=4):
                block = v2.compile_staging_v2(stamped, x["shot_id"], {}, continuity=continuity, sheet_look=sheet_look,
                                              first_frame=first_frame, split_place=split_place)
                for internal in ("obj_door", "p_host_bag", "I_HOST_PHONE"):
                    assert internal not in block, (x["shot_id"], internal)


# --- movement (D6, M39) -------------------------------------------------------------------------------------------------


def test_running_while_active_then_standing_after_the_cut_m39():
    s02, _ = _ref()
    sh006 = _line(v2.compile_staging_v2(s02, "SH006", {}, first_frame=True), HOST)
    sh007 = _line(v2.compile_staging_v2(s02, "SH007", {}, first_frame=True), HOST)
    assert "running" in sh006 and "standing" not in sh006
    assert "standing" in sh007 and "running" not in sh007


def test_walking_continues_across_a_continuous_cut_and_ends_at_another():
    g = graph("S02_MEETING", [char(HOST, "z_bed", movement="walking")], [
        shot("SH1", kind="scene_change", in_frame=[{"entity_id": HOST}]),
        shot("SH2", kind="continuous", in_frame=[{"entity_id": HOST}]),
        shot("SH3", kind="cut_in", in_frame=[{"entity_id": HOST}]),
    ], zones={"z_bed": "a narrow bed"})
    stamped = _stamp(g)
    lines = {x: _line(v2.compile_staging_v2(stamped, x, {}, first_frame=True), HOST) for x in ("SH1", "SH2", "SH3")}
    assert "walking" in lines["SH1"] and "standing" not in lines["SH1"]
    assert "walking" in lines["SH2"]
    assert "standing" in lines["SH3"] and "walking" not in lines["SH3"]


def test_a_static_posture_prints_when_no_movement_is_active():
    s02, _ = _ref()
    sh005 = _line(v2.compile_staging_v2(s02, "SH005", {}, first_frame=True), HOST)
    assert ", lying," in sh005 and "walking" not in sh005 and "running" not in sh005


# --- carry (D7 A6) ------------------------------------------------------------------------------------------------------


def _carry(outfit="pyjamas", bag="the shoulder bag", pen="a pen", key="a door key"):
    g = graph("S02_MEETING", [char(HOST, "z_bed", outfit=outfit)], [
        shot("SH1", kind="scene_change", in_frame=[{"entity_id": HOST}]),
    ], props=[_prop("p_bag", bag, holder=HOST, carry="worn"), _prop("p_pen", pen, holder=HOST, carry="hand"),
              _prop("p_key", key, holder=HOST, carry="pocket")], zones={"z_bed": "a narrow bed"})
    return _stamp(g)


def test_hand_worn_and_pocketed_items():
    block = v2.compile_staging_v2(_carry(), "SH1", {}, first_frame=True, continuity=True)
    host = _line(block, HOST)
    assert "wearing pyjamas and the shoulder bag" in host and "holding a pen" in host
    assert "door key" not in block and "holding the shoulder bag" not in host and "p_" not in block


def test_the_outfit_and_worn_items_under_the_sheet_look():
    host = _line(v2.compile_staging_v2(_carry(), "SH1", {}, first_frame=True, sheet_look=True), HOST)
    assert "wearing the shoulder bag" in host and "pyjamas" not in host  # the sheet's costume; the bag is a prop


def test_a_worn_item_the_outfit_already_names_is_not_repeated_m43():
    host = _line(v2.compile_staging_v2(_carry(outfit="a coat and a shoulder bag"), "SH1", {}, first_frame=True), HOST)
    assert host.count("shoulder bag") == 1 and "wearing a coat and a shoulder bag" in host


def test_an_item_with_no_description_never_prints():
    block = v2.compile_staging_v2(_carry(bag="", pen=""), "SH1", {}, first_frame=True, continuity=True)
    assert _line(block, HOST) == f"In frame: {HOST}, standing, wearing pyjamas." and "p_" not in block


# --- lying and contained items (D7 A6) ----------------------------------------------------------------------------------


def _room_items():
    g = graph("S02_MEETING", [char(HOST, "z_bed"), char(THIRD, "z_hall")], [
        shot("SH1", kind="scene_change", in_frame=[{"entity_id": HOST}]),
    ], props=[
        _prop("p_cup", "a chipped cup", zone="z_bed", condition="cracked"),
        _prop("p_book", "a paperback", zone="z_hall"),
        _prop("p_umbrella", "a black umbrella", holder=THIRD, carry="hand"),
        _prop("p_satchel", "a satchel", zone="z_bed"),
        _prop("p_phone", "a phone", contained_in="p_satchel"),
        _prop("p_box", "a shoebox", zone="z_bed"),
        _prop("p_pouch", "a pouch", contained_in="p_box"),
        _prop("p_coin", "a coin", contained_in="p_pouch"),
        _prop("p_key", "a key", holder=HOST, carry="pocket"),
    ], zones={"z_bed": "a narrow bed", "z_hall": "the short hall"})
    return _stamp(g)


def test_only_loose_props_in_view_lie_around():
    block = v2.compile_staging_v2(_room_items(), "SH1", {}, first_frame=True, continuity=True)
    lying = next(line for line in block.splitlines() if line.startswith("Also in the place:"))
    # CD-108: lying props follow their IDs' order (p_box, p_cup, p_satchel), never the stored entry map's key order
    assert lying == ("Also in the place: a shoebox (a narrow bed); a chipped cup, cracked (a narrow bed); "
                     "a satchel (a narrow bed).")
    for unseen in ("paperback", "umbrella", "phone", "pouch", "coin", "a key"):  # out of view, held, contained, pocketed
        assert unseen not in block, unseen


def test_without_continuity_nothing_is_listed():
    assert "Also in the place" not in v2.compile_staging_v2(_room_items(), "SH1", {}, first_frame=True)


def test_twin_parity_for_held_and_lying_items_where_v1_reads_them_the_same_way():
    g = graph("S02_MEETING", [char(HOST, "z_bed", outfit="pyjamas"), char(THIRD, "z_hall")], [
        shot("SH1", kind="scene_change", in_frame=[{"entity_id": HOST, "screen": "left"}]),
        shot("SH2", [ev("move", HOST, to="z_hall")], in_frame=[{"entity_id": HOST}]),
        shot("SH3", in_frame=[{"entity_id": HOST}, {"entity_id": THIRD}]),
    ], props=[_prop("p_pen", "a pen", holder=HOST, condition="leaking"), _prop("p_cup", "a cup", zone="z_bed"),
              _prop("p_book", "a paperback", zone="z_hall", condition="dog-eared")],
        zones={"z_bed": "a narrow bed", "z_hall": "the short hall"})
    stamped = _stamp(g)
    for x in ("SH1", "SH2", "SH3"):
        for continuity, sheet_look, split_place in product((False, True), repeat=3):
            kw = {"continuity": continuity, "sheet_look": sheet_look, "first_frame": True, "split_place": split_place}
            assert v2.compile_staging_v2(stamped, x, {}, **kw) == sg.compile_staging(g, x, {}, **kw), (x, kw)


# --- typed conditions (SA-S5) -------------------------------------------------------------------------------------------


def _conditions(parts):
    g = graph("S02_MEETING", [char(HOST, "z_bed", conditions=parts)], [
        shot("SH1", kind="scene_change", in_frame=[{"entity_id": HOST}]),
    ], zones={"z_bed": "a narrow bed"})
    return _stamp(g)


def test_one_or_several_typed_parts_join_as_condition_of_gives_them():
    one = _conditions([{"text": "drowsy", "kind": "temporary", "until": "time_skip"}])
    several = _conditions([{"text": "drowsy", "kind": "temporary", "until": "time_skip"},
                           {"text": "out of breath", "kind": "temporary", "until": "action"}])
    assert _line(v2.compile_staging_v2(one, "SH1", {}, first_frame=True), HOST).endswith(", drowsy.")
    host = _line(v2.compile_staging_v2(several, "SH1", {}, first_frame=True), HOST)
    doc = {"sceneGraphs": {"S": {"graph": several}}, "sceneGraphDigest": "d", "directionDigest": "d"}
    assert host.endswith(", drowsy; out of breath.")
    assert v2.condition_of_v2(doc, "SH1", HOST) == "drowsy; out of breath"  # the same words B2-2 gives


def test_neutral_parts_are_left_out_only_under_the_sheet_look_and_no_part_means_no_condition():
    mixed = _conditions([{"text": "normal", "kind": "temporary", "until": "time_skip"},
                         {"text": "drowsy", "kind": "temporary", "until": "time_skip"}])
    assert _line(v2.compile_staging_v2(mixed, "SH1", {}, first_frame=True), HOST).endswith(", normal; drowsy.")
    assert _line(v2.compile_staging_v2(mixed, "SH1", {}, first_frame=True, sheet_look=True), HOST).endswith(", drowsy.")
    neutral = _conditions([{"text": "normal", "kind": "temporary", "until": "time_skip"}])
    assert _line(v2.compile_staging_v2(neutral, "SH1", {}, first_frame=True, sheet_look=True), HOST) == \
        f"In frame: {HOST}, standing."
    assert _line(v2.compile_staging_v2(_conditions([]), "SH1", {}, first_frame=True), HOST) == f"In frame: {HOST}, standing."


@pytest.mark.parametrize("part", [{"text": 5, "kind": "temporary"}, {"text": "x", "kind": "emotional"},
                                  {"text": "dizzy", "kind": "temporary", "until": "forever"}, "drowsy"])
def test_invalid_condition_data_fails_closed(part):
    stamped = _conditions([{"text": "drowsy", "kind": "temporary", "until": "time_skip"}])
    stamped["stamp"]["reader"]["entry"]["characters"][HOST]["conditions"].append(part)
    with pytest.raises(sg.StampedGraphError):
        v2.compile_staging_v2(stamped, "SH1", {}, first_frame=True)


# --- REF S02/S03 regressions --------------------------------------------------------------------------------------------


def test_ref_sh006_keyframe_running_dressed_holding_the_phone_with_the_bag_by_the_door():
    s02, _ = _ref()
    assert v2.compile_staging_v2(s02, "SH006", {}, first_frame=True, continuity=True) == "\n".join([
        "STAGING (keep exactly):",
        "Place: inside the front door.",
        "Door is closed at the start.",
        f"In frame: {HOST} at screen left, running, facing door, wearing day clothes, holding the host's phone.",
        "Also in the place: the host's shoulder bag (inside the front door).",
        "Nobody else is in the frame.",
    ])


def test_ref_the_worn_bag_prints_once_and_the_contained_phone_never_lies_around_m43_m44():
    s02, s03 = _ref()
    for stamped, shot_ids in ((s02, ("SH007", "SH008", "SH009")), (s03, ("SH010", "SH011", "SH012"))):
        for shot_id in shot_ids:
            for first_frame, sheet_look in product((False, True), repeat=2):
                block = v2.compile_staging_v2(stamped, shot_id, {}, continuity=True, sheet_look=sheet_look,
                                              first_frame=first_frame)
                if f"In frame: {HOST}" in block:
                    host = _line(block, HOST)
                    assert host.count("the host's shoulder bag") == 1 and "wearing day clothes and the host's shoulder bag" in host
                    assert "holding the host's shoulder bag" not in host
                # The contained phone is never shown as held or lying around; an applied event may still move it
                # ("takes … out of …", F.a-3), so the event line is not part of this check.
                shown = [line for line in block.splitlines() if not line.startswith("In this shot:")]
                assert not any("phone" in line for line in shown), (shot_id, first_frame)


def test_ref_sh011_the_ajar_door_is_held_by_the_visitor():
    _, s03 = _ref()
    assert "Door is ajar at the start, held by C_VISITOR_PRESENT." in \
        v2.compile_staging_v2(s03, "SH011", {}, first_frame=True).splitlines()
    assert "Door is closed at the start." in v2.compile_staging_v2(s03, "SH012", {}, first_frame=True).splitlines()


def test_without_an_explicit_registration_the_dispatch_still_fails_closed():
    assert "compile_staging" in v2._READERS and sg._V2_READERS == {}
    with pytest.raises(sg.StampedGraphError):
        sg.compile_staging(_ref()[0], "SH006", {})
