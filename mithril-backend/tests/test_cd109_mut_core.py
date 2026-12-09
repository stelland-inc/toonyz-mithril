"""CD-108/CD-109 mutation remediation for ``rc3_state_v2``, ``rc3_handoff_carry`` and ``rc3_places``: the texts the
step added, pinned exactly, and both sides of each branch its targeted mutation campaign (2026-12-09, commit
9ec446682, diff scope since 211b397f9) left untested. Pure functions on synthetic data (Mina, Jun); offline and $0.
"""
from __future__ import annotations

import copy

import pytest

from app.core import rc3_handoff_carry as carry
from app.core import rc3_places as places
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests.test_cd106_shot_facts_off_baseline import scene_doc


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()


# --- rc3_state_v2: canonical_map -----------------------------------------------------------------------------------


def test_canonical_map_orders_the_mappings_inside_lists_at_every_depth():
    out = v2.canonical_map([{"b": 1, "a": {"d": 1, "c": 2}}, {"z": [{"y": 1, "x": 2}]}])
    assert list(out[0]) == ["a", "b"] and list(out[0]["a"]) == ["c", "d"]
    assert list(out[1]["z"][0]) == ["x", "y"]
    nested = v2.canonical_map({"q": [[{"n": 1, "m": 2}]]})
    assert list(nested["q"][0][0]) == ["m", "n"]
    assert v2.canonical_map("text") == "text" and v2.canonical_map(None) is None


# --- rc3_state_v2: the first frame's gaze (CD-109 G) ----------------------------------------------------------------

_STATE = {"openings": {"door_front": "open"},
          "characters": {"C_JUN": {"present": True}, "C_GONE": {"present": False}}}
_NAMES = {"prop_phone": "phone", "C_JUN": "Jun", "door_front": "front door"}


@pytest.mark.parametrize("facing", [None, "", "   ", 3])
def test_start_gaze_keeps_the_gaze_when_the_first_frame_names_no_facing(facing):
    assert v2._start_gaze("C_JUN", facing, _NAMES, _STATE) == "C_JUN"


def test_start_gaze_follows_a_named_or_worded_facing_and_never_an_unknown_id():
    assert v2._start_gaze("C_JUN", "prop_phone", _NAMES, _STATE) == "prop_phone"
    assert v2._start_gaze("C_JUN", "the window", _NAMES, _STATE) == "the window"
    assert v2._start_gaze("C_JUN", "zone_unknown", _NAMES, _STATE) == "C_JUN"  # an ID PERFORMANCE cannot name
    assert v2._start_gaze("prop_phone", "prop_phone", _NAMES, _STATE) == "prop_phone"
    # a door faced while the gaze is on someone present is the body's direction
    assert v2._start_gaze("C_JUN", "door_front", _NAMES, _STATE) == "C_JUN"
    assert v2._start_gaze("C_GONE", "door_front", _NAMES, _STATE) == "door_front"


# --- rc3_state_v2: compile_performance_v2 ---------------------------------------------------------------------------


def _scene2(intent=...):
    graph = copy.deepcopy(scene_doc()["sceneGraphs"]["SCENE_02"]["graph"])
    performance = graph["scene"]["shots"][0]["performances"][0]
    if intent is None:
        performance.pop("intent")
    elif intent is not ...:
        performance["intent"] = intent
    return graph


def test_compile_performance_v2_is_not_in_first_frame_mode_by_default(registered):
    graph = _scene2()
    plain = v2.compile_performance_v2(graph, "S02_SH01", {})
    assert plain == v2.compile_performance_v2(graph, "S02_SH01", {}, first_frame=False)
    assert plain != v2.compile_performance_v2(graph, "S02_SH01", {}, first_frame=True)


def test_the_intent_loses_its_final_period_in_both_wordings(registered):
    graph = _scene2("She waits.")
    start = v2.compile_performance_v2(graph, "S02_SH01", {}, first_frame=True, start_frame=True)
    assert "; looking at ceiling. Over the shot: She waits; this frame is its start. Not a confident nod." in start
    plain = v2.compile_performance_v2(graph, "S02_SH01", {}, first_frame=True)
    assert "; looking at phone with its screen lit. Intent: She waits. Not a confident nod." in plain


def test_a_performance_without_an_intent_says_none(registered):
    graph = _scene2(None)
    for kw in ({}, {"first_frame": True}, {"first_frame": True, "start_frame": True}):
        text = v2.compile_performance_v2(graph, "S02_SH01", {}, **kw)
        assert "Intent" not in text and "Over the shot" not in text and text.startswith("PERFORMANCE (keep exactly):")


# --- rc3_state_v2: the threshold of a split shot (CD-109 D) ------------------------------------------------------

_ZONES = {"z_in": {"description": "Tiled hall inside the flat."},
          "z_out": {"description": "Building corridor outside the flat."},
          "z_bath": {"description": "Small bathroom."}}
_IN, _OUT = "the tiled hall inside the flat", "the building corridor outside the flat"
_RELEVANT = [("door_a", "z_in", "z_out")]


def _threshold(*, position="open", door="front door", frame=None, relevant=None, zones=None):
    characters = {"C_MINA": {"zone": "z_in"}, "C_JUN": {"zone": "z_out"}, "C_SOO": {"zone": "z_in"},
                  "C_HYE": {"zone": "z_bath"}}
    state = {"characters": characters, "openings": {"door_a": position, "door_b": "open"}}
    in_frame = frame if frame is not None else [{"entity_id": "C_MINA", "screen": "left"},
                                                {"entity_id": "C_JUN", "screen": "right"}]
    names = {"door_a": door, "door_b": "bathroom door"}
    return v2._carry_threshold(state, zones or _ZONES, {}, names.get, {"z_out": {}}, in_frame,
                               _RELEVANT if relevant is None else relevant)


def test_threshold_pins_the_whole_record():
    assert _threshold() == {
        "opening": "door_a", "door": "front door", "position": "open",
        "line": f"Camera: beside the open front door, looking along the threshold; on the left: {_IN}; on the right: "
                f"{_OUT}.",
        "sides": [{"zone": "Tiled hall inside the flat", "screen": "left", "outside": False},
                  {"zone": "Building corridor outside the flat", "screen": "right", "outside": True}]}


def test_threshold_orders_the_sides_by_the_screen_not_the_frame_order():
    flipped = _threshold(frame=[{"entity_id": "C_JUN", "screen": "right"}, {"entity_id": "C_MINA", "screen": "left"}])
    assert flipped == _threshold()


def test_threshold_without_screens_says_one_side_and_the_other():
    for frame in ([{"entity_id": "C_JUN"}, {"entity_id": "C_MINA"}],
                  [{"entity_id": "C_JUN", "screen": "right"}, {"entity_id": "C_MINA"}],  # one side placed only
                  [{"entity_id": "C_JUN", "screen": "left"}, {"entity_id": "C_MINA", "screen": "left"}]):  # same side
        out = _threshold(frame=frame)
        assert out["line"] == (f"Camera: beside the open front door, looking along the threshold; on one side: {_OUT}; "
                               f"on the other: {_IN}.")
        assert [s["screen"] for s in out["sides"]] == [None, None]
        assert [s["outside"] for s in out["sides"]] == [True, False]


def test_threshold_reads_a_side_from_the_people_who_have_a_screen():
    frame = [{"entity_id": "C_MINA", "screen": "left"}, {"entity_id": "C_SOO"}, {"entity_id": "C_JUN", "screen": "right"}]
    assert _threshold(frame=frame)["line"] == _threshold()["line"]
    two = [{"entity_id": "C_MINA", "screen": "left"}, {"entity_id": "C_SOO", "screen": "right"},
           {"entity_id": "C_JUN", "screen": "right"}]
    assert "on one side:" in _threshold(frame=two)["line"]  # one zone on two sides: not placed


def test_threshold_center_sits_between_left_and_right():
    center_left = _threshold(frame=[{"entity_id": "C_JUN", "screen": "center"}, {"entity_id": "C_MINA", "screen": "left"}])
    assert center_left["line"].endswith(f"; on the left: {_IN}; on the center: {_OUT}.")
    center_right = _threshold(frame=[{"entity_id": "C_JUN", "screen": "right"},
                                     {"entity_id": "C_MINA", "screen": "center"}])
    assert center_right["line"].endswith(f"; on the center: {_IN}; on the right: {_OUT}.")
    assert v2._SCREEN_ORDER == {"left": 0, "center": 1, "right": 2}


def test_threshold_door_wording_open_ajar_short_and_possessive():
    assert _threshold(position="ajar")["line"].startswith(
        "Camera: beside the front door, ajar, looking along the threshold; on the left:")
    assert _threshold(door="pale wooden front door")["line"].startswith("Camera: beside the open front door, looking")
    assert _threshold(door="beaded curtain")["line"].startswith("Camera: beside the open beaded curtain, looking")
    assert _threshold(door="Mina's beaded curtain")["line"].startswith(
        "Camera: beside Mina's beaded curtain (open), looking")
    assert _threshold(door="Mina's beaded curtain", position="ajar")["line"].startswith(
        "Camera: beside Mina's beaded curtain (ajar), looking")
    assert _threshold(door="beaded curtain", position="ajar")["line"].startswith(
        "Camera: beside the beaded curtain, ajar, looking")
    assert _threshold(door="Mina's beaded curtain", position="ajar")["position"] == "ajar"


@pytest.mark.parametrize("kw", [{"position": "closed"}, {"position": None}, {"door": None}, {"door": ""},
                                {"frame": [{"entity_id": "C_MINA", "screen": "left"}]},
                                {"frame": [{"entity_id": "C_MINA"}, {"entity_id": "C_JUN"}, {"entity_id": "C_HYE"}]},
                                {"relevant": []}, {"relevant": [("door_b", "z_in", "z_bath")]}])
def test_threshold_is_none_without_one_open_named_door_between_two_sides(kw):
    assert _threshold(**kw) is None


def test_threshold_finds_the_door_between_the_two_sides_among_others():
    relevant = [("door_b", "z_in", "z_bath"), ("door_a", "z_in", "z_out")]
    assert _threshold(relevant=relevant) == _threshold()


# --- rc3_state_v2: the consistency keys -------------------------------------------------------------------------


def _consistency(events=(), camera=None, outside_set=None, in_frame=()):
    state = {"openings": {"o_b": "closed", "o_a": "open", "o_n": "open"},
             "characters": {"C_B": {"present": True, "outfitChanged": True, "outfit": " red coat. "},
                            "C_A": {"present": True, "outfitChanged": False, "outfit": "blue shirt"},
                            "C_C": {"present": False, "outfitChanged": True, "outfit": "green dress"},
                            "C_D": {"present": True, "outfitChanged": True, "outfit": None},
                            "C_E": {"present": True, "outfitChanged": True, "outfit": "."},
                            "C_MINA": {"present": True, "zone": "z_in"}, "C_JUN": {"present": True, "zone": "z_out"}}}
    names = {"o_a": "front door", "o_b": "bathroom door"}
    return v2._carry_consistency(state, {"events": list(events)}, _ZONES, {}, names.get, {"z_out": {}}, camera,
                                 outside_set, list(in_frame), [("o_a", "z_in", "z_out")])


def test_consistency_lists_the_named_doors_by_id_and_what_moves_them():
    out = _consistency([{"verb": "close", "target": "o_a"}, {"verb": "walk", "target": "o_b"}])
    assert out["doors"] == [{"door": "front door", "position": "open", "moves": True},
                            {"door": "bathroom door", "position": "closed", "moves": False}]
    opened = _consistency([{"verb": "open", "target": "o_b"}])["doors"]
    assert [d["moves"] for d in opened] == [False, True]


def test_consistency_outfits_only_of_present_people_whose_outfit_changed():
    outfits = _consistency()["outfits"]
    assert outfits == {"C_A": None, "C_B": "red coat", "C_D": None, "C_E": None, "C_JUN": None, "C_MINA": None}
    assert list(outfits) == ["C_A", "C_B", "C_D", "C_E", "C_JUN", "C_MINA"]


def test_consistency_threshold_only_with_no_camera_and_no_outside_set():
    frame = [{"entity_id": "C_MINA", "screen": "left"}, {"entity_id": "C_JUN", "screen": "right"}]
    assert _consistency(in_frame=frame)["threshold"]["opening"] == "o_a"
    assert _consistency(in_frame=frame, camera={"zone": "z_in"})["threshold"] is None
    assert _consistency(in_frame=frame, outside_set={"camera": False})["threshold"] is None


def test_a_consistency_read_failure_carries_its_code_and_is_cut_at_500(monkeypatch, registered):
    def broken(*_a, **_k):
        raise RuntimeError("boom " * 200)

    monkeypatch.setattr(v2, "_carry_consistency", broken)
    with pytest.raises(sg.StampedGraphError) as caught:
        carry.facts_for_shot(scene_doc(), "S03_SH02", partners=True, consistency=True)
    want = f"HANDOFF_CONSISTENCY_UNREADABLE: shot 'S03_SH02': RuntimeError: {'boom ' * 200}"[:500]
    assert str(caught.value) == want and len(want) == 500
    assert v2.CONSISTENCY_UNREADABLE == "HANDOFF_CONSISTENCY_UNREADABLE"


# --- rc3_handoff_carry ------------------------------------------------------------------------------------------------


def test_carry_texts_are_pinned():
    assert carry.EDGE_LOOK == "{name} (only at the frame edge, never the face; hair and outfit only)"
    assert carry.BEHIND_DOOR == "the room behind the door: only what the open doorway shows"
    assert carry.THRESHOLD_PICTURE == "the place inside the door: only for the look of its door and entryway"
    assert (carry.DEMOTED, carry.OMITTED, carry.DOOR_SWING_UNKNOWN) == ("demoted", "omitted", "DOOR_SWING_UNKNOWN")


def test_hair_and_outfit_of_an_approved_look():
    assert carry._hair_outfit_of_look({"parts": {"hairColour": "silver"}}) == ("silver", None)
    assert carry._hair_outfit_of_look({"parts": {"hairStyle": "bob", "outfit": "coat"}}) == ("bob", "coat")
    assert carry._hair_outfit_of_look({"parts": {"hairColour": "", "hairStyle": None, "outfit": ""}}) == (None, None)
    assert carry._hair_outfit_of_look({}) == (None, None) and carry._hair_outfit_of_look(None) == (None, None)


def test_edge_look_lines_need_an_id_and_a_name_and_read_a_cards_costume():
    looks = {"C_A": {"parts": {"hairColour": "silver"}}}
    assert carry.edge_look_lines([{"entityId": "C_A"}], looks=looks) == []
    assert carry.edge_look_lines([{"entityId": "C_A", "name": ""}], looks=looks) == []
    assert carry.edge_look_lines([{"name": "Ann"}], looks=looks, hairs={None: "red hair"}) == []
    cards = {"C_B": {"hair": "", "costume": "blue coat"}}
    assert carry.edge_look_lines([{"entityId": "C_B", "name": "Bo"}], cards=cards) == [
        "Bo (only at the frame edge, never the face; hair and outfit only): wearing blue coat."]


def test_with_edge_looks_exactly():
    assert carry.with_edge_looks(None, []) is None
    assert carry.with_edge_looks(None, ["a.", "b."]) == "LOOK (keep exactly, as on each character's sheet):\na.\nb."
    assert carry.with_edge_looks("LOOK:\nJun: x.", ["a."]) == "LOOK:\nJun: x.\na."


def test_outside_picture_reads_only_the_sets_door_or_every_door_when_it_has_no_name():
    base = {"shown": ["out"], "beyond": ["out"]}
    named = {**base, "set": {"camera": True, "door": "D"}}
    other_open = [{"door": "D", "position": "closed", "moves": False}, {"door": "E", "position": "open"}]
    assert carry.outside_picture({**named, "doors": other_open}) == carry.OMITTED
    assert carry.outside_picture({**named, "doors": [{"door": "E", "moves": True}]}) == carry.OMITTED
    assert carry.outside_picture({**named, "doors": [{"door": "D", "position": "ajar"}]}) == carry.DEMOTED
    nameless = {**base, "set": {"camera": True, "door": None}}
    assert carry.outside_picture({**nameless, "doors": other_open}) == carry.DEMOTED
    assert carry.outside_picture({**nameless, "doors": other_open[:1]}) == carry.OMITTED
    for facts in (named, nameless, {**named, "doors": None}, {**nameless, "doors": None}):
        assert carry.outside_picture(facts) == carry.OMITTED


def test_swung_names_and_doors_swing_unknown():
    printed = ("SET:\n- The front door (hinged on the left as seen from inside the room); -the box (slides open), "
               "the window (pale glass)")
    assert carry._swung_names(printed) == ["front door", "box"]
    assert carry._swung_names(None) == [] and carry._swung_names("") == []
    # a nameless open door is unknown, even where a printed name holds an "x"
    assert carry.doors_swing_unknown({"doors": [{"door": None, "position": "open"}]}, "the box (slides open)") == [""]
    # "the door" is the front door printed with its swing
    assert carry.doors_swing_unknown({"doors": [{"door": "the door", "position": "ajar"}]},
                                     "front door (swings into the room)") == []
    assert carry.doors_swing_unknown({"doors": [{"door": "the gate", "position": "ajar"}]},
                                     "front door (swings into the room)") == ["the gate"]


# --- rc3_places -------------------------------------------------------------------------------------------------------


def test_place_rules_are_pinned():
    assert places.OUTSIDE_SET_RULE == (
        "The camera is outside this place: draw the space around the camera as the SET and STAGING give it. Any picture "
        "of the room behind the door shows only what the open doorway reveals; never draw that room around the camera. "
        "Where the camera stands and what is in frame come from FRAMING.")
    assert places.THRESHOLD_SET_RULE == (
        "The camera is at the doorway: draw only the door, its frame and the space on each side of it as the SET gives "
        "them; any picture of the room is for the look of its door and entryway, not a view to copy. Where the camera "
        "stands and what is in frame come from FRAMING.")


_WALLS_HEAD = ("SET (this place's fixed elements and the wall each stands against; the walls never change, wherever the "
               "camera is; keep how each looks):")
_WALLS_TAIL = "Draw each fixed element only on its own wall, as seen from where the camera stands."


def test_walls_set_block_exactly():
    record = {"elements": [
        {"element": "bed", "identity": "oak bed", "wall": "far"},
        {"element": "desk", "wall": "left"},
        {"element": "lamp", "identity": "brass lamp", "wall": "left"},
        {"element": "shelf", "identity": "white shelf", "wall": "behind"},
        {"element": "mirror", "wall": "behind"},
        {"element": "rug", "identity": "red rug"},
        {"element": "chair", "identity": "x", "wall": "ceiling"},
        {"element": "  ", "identity": "ghost"},
        {"identity": "no name", "wall": "right"},
    ]}
    assert places.walls_set_block(record).splitlines() == [
        _WALLS_HEAD,
        "- On the far wall (the wall the background picture faces): bed (oak bed).",
        "- On the left wall (as the background picture sees it): desk; lamp (brass lamp).",
        "- On the wall opposite the far wall: shelf (white shelf); mirror.",
        "- Elsewhere in the room: rug (red rug); chair (x).",
        _WALLS_TAIL,
    ]
    assert places.walls_set_block({"elements": [{"element": "bed", "wall": "far"}]}).splitlines() == [
        _WALLS_HEAD, "- On the far wall (the wall the background picture faces): bed.", _WALLS_TAIL]
    assert places.walls_set_block({"elements": [{"element": "", "wall": "far"}]}) is None
    assert places.walls_set_block(None) is None


_THRESHOLD_TAIL = "- Of the room's interior, nothing beyond the space just inside the doorway may appear."


def _head(gap: str) -> str:
    return (f"SET (this shot is at the doorway, the door {gap}: the door and its frame and the space on each side of it, "
            "nothing else; keep how the door looks):")


def test_threshold_set_block_picks_the_best_matching_door_and_words_each_side():
    record = {"elements": [{"element": "door", "identity": "front"}, {"element": "door", "identity": "back"},
                           {"element": "window", "identity": "front"}]}
    threshold = {"door": "front door", "position": "ajar",
                 "sides": [{"zone": "Hall", "outside": False}, {"screen": "right", "zone": "Corridor", "outside": True}]}
    assert places.threshold_set_block(record, threshold).splitlines() == [
        _head("standing ajar"), "- The door and its frame: door (front).", "- On one side of the door (inside this "
        "place): Hall.", "- On the right of the door (outside this place): Corridor.", _THRESHOLD_TAIL]


def test_threshold_set_block_reads_only_door_elements_and_names_none_on_a_tie():
    threshold = {"door": "front door", "position": "open", "sides": []}
    only_door = {"elements": [{"element": "door", "identity": "pale"}, {"element": "window", "identity": "front"}]}
    assert places.threshold_set_block(only_door, threshold).splitlines() == [
        _head("open"), "- The door and its frame: door (pale).", _THRESHOLD_TAIL]
    tie = {"elements": [{"element": "door", "identity": "front"}, {"element": "door", "identity": "front"}]}
    assert places.threshold_set_block(tie, threshold).splitlines() == [_head("open"), _THRESHOLD_TAIL]
    assert places.threshold_set_block({"elements": [{"element": "window"}]}, threshold).splitlines() == [
        _head("open"), _THRESHOLD_TAIL]
    by_name = {"elements": [{"element": "back door", "identity": "pale"}, {"element": "front door", "identity": "pale"}]}
    assert places.threshold_set_block(by_name, threshold).splitlines()[1] == "- The door and its frame: front door (pale)."
    assert places.threshold_set_block({"elements": [{"element": "door"}]}, threshold).splitlines() == [
        _head("open"), "- The door and its frame: door.", _THRESHOLD_TAIL]


def test_clip_room_set_plain_and_changed():
    record = {"elements": [{"element": "bed", "identity": "oak bed", "wall": "far"}]}
    plain = places.set_block(record)
    assert places.clip_room_set(record, None) == (None, None)
    assert places.clip_room_set(record, {"roomSet": {"source": "words"}}) == (None, None)  # drawn before place sets
    assert places.clip_room_set({"elements": []}, {"placeSet": {}}) == (None, None)
    assert places.clip_room_set(record, {"placeSet": {}}) == (plain, {"set": "plain"})
    assert places.clip_room_set(record, {"placeSet": {}, "roomSet": {}}) == (plain, {"set": "plain"})
    changed = {"placeSet": {}, "roomSet": {"faced": "S", "source": "words", "outside": False}, "shotSpec": None}
    assert places.clip_room_set(record, changed) == (plain, {"set": "plain", "reason": "keyframe_set_changed"})
