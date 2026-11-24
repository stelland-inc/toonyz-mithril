"""SA-P4 P4-F.a-1: the ``compile_staging_v2`` foundation (owner decisions Q-B2-1, QF-1, QF-2, QF-6, QF-W).

Served through the dispatch only after an explicit registration (F.a-4). The STAGING block from the shot's verified first frame, with v1's place, light, place condition,
described openings, in-frame lines (name, screen, depth, posture, facing, outfit, condition, hair), ``Not in frame``
and "Nobody else is in the frame." Twin parity: where v1 and v2 read the same state and no v2-specific section is
involved, the text is identical. Sections whose approved v2 rules come in F.a-2 / F.a-3 (carried and lying items,
door hold and fallback names, movement, arrivals and events) are never rendered v1's way in the meantime. A shot a graph
does not hold is ``None`` before the stamp is read (``staging_for_shot`` asks every graph). Offline and $0."""

from __future__ import annotations

import copy
from itertools import product

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_state_v2_readers_b2 import _passthrough

THIRD = "C_THIRD_PRESENT"
FLAGS = list(product([False, True], repeat=3))  # continuity, sheet_look, split_place


def _twin() -> dict:
    """A graph both models read the same way: no prop, no cut-time change, no v4 verb, every event legal in both, every
    opening described; a place condition, light, screen and depth, facing a door and a character, a condition that both
    models carry as the same text, a character off-frame, a shot with nobody in frame, and a split place."""
    host = char(HOST, "z_bed", posture="lying", outfit="pyjamas", facing="o_door")
    host["condition"] = "drowsy"  # v1 reads the string, v2 the typed part: the same text
    host["conditions"] = [{"text": "drowsy", "kind": "temporary", "until": "time_skip"}]
    g = graph("S02_MEETING", [host, char(VISITOR, None, present=False, outfit="dark coat"),
                              char(THIRD, "z_hall", outfit="grey suit", facing=HOST)], [
        shot("SH1", kind="scene_change", in_frame=[{"entity_id": HOST, "screen": "left", "depth": "fore"}]),
        shot("SH2", [ev("stand", HOST), ev("open", HOST, target="o_door")],
             in_frame=[{"entity_id": HOST, "screen": "center"}]),
        shot("SH3", [ev("enter", VISITOR, to="z_hall")], in_frame=[]),
        shot("SH4", in_frame=[{"entity_id": HOST, "screen": "left", "depth": "mid"},
                              {"entity_id": VISITOR, "screen": "right", "depth": "back"}]),
        shot("SH5", in_frame=[{"entity_id": THIRD, "screen": "center", "depth": "fore"}]),
    ], openings=[{"opening_id": "o_door", "state": "closed"}],
        zones={"z_bed": "a narrow bed under the window", "z_hall": "the short hall by the door"})
    g["scene"]["geography"]["openings"] = [{"opening_id": "o_door", "between": ["z_bed", "z_hall"],
                                            "description": "the front door"}]
    g["scene"]["look"] = {"time_of_day": "early morning", "light": "grey light through the curtain"}
    g["scene"]["entry"]["place_condition"] = "rain streaks on the window"
    return g


def _stamp(g: dict) -> dict:
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING", release="all", with_room=False, with_beats=False), None)
    assert res["status"] == "accepted", [f["rule"] for f in res["findings"]]
    return v2.scene_record(g, res)["graph"]


# --- twin parity --------------------------------------------------------------------------------------------------------


def test_twin_parity_on_every_keyframe_with_every_flag():
    twin = _twin()
    stamped = _stamp(twin)
    compared = 0
    for x in twin["scene"]["shots"]:
        for continuity, sheet_look, split_place in FLAGS:
            kw = {"continuity": continuity, "sheet_look": sheet_look, "first_frame": True, "split_place": split_place}
            assert v2.compile_staging_v2(stamped, x["shot_id"], {}, **kw) == \
                sg.compile_staging(twin, x["shot_id"], {}, **kw), (x["shot_id"], kw)
            compared += 1
    assert compared == 40


def test_twin_parity_on_clip_shots_without_events():
    twin = _twin()
    stamped = _stamp(twin)
    for shot_id in ("SH1", "SH4", "SH5"):  # no events: nothing F.a-3 governs
        for continuity, sheet_look, split_place in FLAGS:
            kw = {"continuity": continuity, "sheet_look": sheet_look, "split_place": split_place}
            assert v2.compile_staging_v2(stamped, shot_id, {}, **kw) == sg.compile_staging(twin, shot_id, {}, **kw)


def test_the_parity_text_is_the_full_v1_block():
    stamped = _stamp(_twin())
    assert v2.compile_staging_v2(stamped, "SH1", {}, first_frame=True) == "\n".join([
        "STAGING (keep exactly):",
        "Place: a narrow bed under the window; early morning, grey light through the curtain.",
        "The place is rain streaks on the window.",
        "The front door is closed at the start.",
        f"In frame: {HOST} at screen left, in the foreground, lying, facing the front door, wearing pyjamas, drowsy.",
        f"Not in frame: {THIRD} (the short hall by the door).",
        "Nobody else is in the frame.",
    ])
    split = v2.compile_staging_v2(stamped, "SH4", {}, first_frame=True, split_place=True, sheet_look=True).splitlines()
    assert split[1] == (f"Place: Either side of the front door: {HOST} in a narrow bed under the window; "
                        f"{VISITOR} in the short hall by the door; early morning, grey light through the curtain.")
    assert "The front door is open at the start." in split  # opened in SH2: the verified first frame of SH4
    assert f"In frame: {VISITOR} at screen right, in the background, standing." in split  # sheet look: no outfit
    sh5 = v2.compile_staging_v2(stamped, "SH5", {}, first_frame=True).splitlines()
    assert f"In frame: {THIRD} in the center, in the foreground, standing, facing {HOST}, wearing grey suit." in sh5
    assert [line for line in sh5 if line.startswith("Not in frame:")] == [
        f"Not in frame: {HOST} (a narrow bed under the window).", f"Not in frame: {VISITOR} (the short hall by the door)."]


def test_nobody_in_frame_falls_back_to_the_first_zone_and_says_nobody_else_only_with_someone_in_frame():
    stamped = _stamp(_twin())
    block = v2.compile_staging_v2(stamped, "SH3", {}, first_frame=True).splitlines()
    assert block[1].startswith("Place: a narrow bed under the window;") and "Nobody else is in the frame." not in block
    assert not any(line.startswith("In frame:") for line in block)


def test_a_minimal_graph_gives_the_header_alone_in_both_models():
    bare = graph("S02_MEETING", [char(HOST, None, present=False)], [shot("SH1", kind="scene_change")])
    stamped = _stamp(bare)
    for first_frame in (False, True):
        assert v2.compile_staging_v2(stamped, "SH1", {}, first_frame=first_frame) == \
            sg.compile_staging(bare, "SH1", {}, first_frame=first_frame) == "STAGING (keep exactly):"


def test_the_caller_s_names_merge_where_v1_merges_them():
    twin = _twin()
    stamped = _stamp(twin)
    for extra in ({THIRD: "Caller Name"}, {"o_door": "a caller's door"}, {"C_UNKNOWN": "Nobody"}):
        assert v2.compile_staging_v2(stamped, "SH5", extra, first_frame=True) == \
            sg.compile_staging(twin, "SH5", extra, first_frame=True)


# --- verified state, and what F.a-1 leaves for F.a-2 / F.a-3 ------------------------------------------------------------


def _ref_pair():
    s02 = s.ref_episode()["scenes"][0]
    g03 = s.ref_s03()
    for x in g03["scene"]["shots"]:
        x["in_frame"] = [{"entity_id": HOST, "screen": "left"}, {"entity_id": VISITOR, "screen": "right"}]
    res = v2.evaluate_scene(s.scene_input(g03, "S03_WARNING", release="none"), s02["effectiveExit"])
    return g03, v2.scene_record(g03, res)["graph"]


def test_sections_awaiting_their_v2_rules_are_never_rendered_v1_s_way():
    """v1 prints the door's ID and every staged event; v2 never prints an ID. (The v2 rules for carried, lying and
    door-hold text, events and arrivals: ``test_rc3_state_v2_compile_staging_fa2`` and ``..._fa3``.)"""
    g03, stamped = _ref_pair()
    v1_clip = sg.compile_staging(g03, "SH010", {}, continuity=True)
    assert "obj_door" in v1_clip and "In this shot:" in v1_clip  # what v1 would print
    for shot_id in ("SH010", "SH011", "SH012"):
        for first_frame in (False, True):
            block = v2.compile_staging_v2(stamped, shot_id, {}, continuity=True, first_frame=first_frame)
            assert "obj_door" not in block, (shot_id, first_frame)


def test_the_first_frame_is_the_verified_one_m50():
    g02 = s.ref_s02()  # SH006 opens a time skip whose cut-time reblock takes HOST to z_door, dressed
    for x in g02["scene"]["shots"]:
        x["in_frame"] = [{"entity_id": HOST, "screen": "left"}]
    g02["scene"]["geography"]["zones"] = [{"zone_id": "z_bed", "description": "the bed"},
                                          {"zone_id": "z_door", "description": "inside the front door"}]
    res = v2.evaluate_scene(s.scene_input(g02, "S02_MEETING", release="all"), None)
    stamped = v2.scene_record(g02, res)["graph"]
    assert sg.compile_staging(g02, "SH006", {}, first_frame=True).splitlines()[1] == "Place: the bed."
    block = v2.compile_staging_v2(stamped, "SH006", {}, first_frame=True).splitlines()
    host = next(line for line in block if line.startswith(f"In frame: {HOST}"))
    assert block[1] == "Place: inside the front door." and "wearing day clothes" in host


def test_a_tampered_graph_entry_changes_nothing():
    _, stamped = _ref_pair()
    tampered = copy.deepcopy(stamped)
    for c in tampered["scene"]["entry"]["characters"]:
        c.update(name="Someone Else", zone="z_bed", outfit="a ball gown")
    for shot_id in ("SH010", "SH011", "SH012"):
        assert v2.compile_staging_v2(tampered, shot_id, {}, first_frame=True) == \
            v2.compile_staging_v2(stamped, shot_id, {}, first_frame=True)


# --- absent shots, fail-closed ------------------------------------------------------------------------------------------


def _unwalked(monkeypatch):
    return [v2.scene_record(s.ref_s03(), _passthrough(kind, s.ref_episode()["scenes"][0]["effectiveExit"],
                                                      monkeypatch))["graph"]
            for kind in ("ROOM_UNAVAILABLE", "ENGINE_ERROR")]


def test_a_shot_this_graph_does_not_hold_is_none_before_the_stamp_is_read(monkeypatch):
    stamped = _stamp(_twin())
    p1_stamp = v2.stamp(_twin())  # no reader context
    corrupt = copy.deepcopy(stamped)
    corrupt["stamp"]["reader"]["entry"] = "broken"
    for g in (stamped, p1_stamp, corrupt, *_unwalked(monkeypatch)):
        for first_frame, (continuity, sheet_look, split_place) in product((False, True), FLAGS):
            assert v2.compile_staging_v2(g, "SH999", {}, continuity=continuity, sheet_look=sheet_look,
                                         first_frame=first_frame, split_place=split_place) is None


def test_the_multi_graph_contract_staging_for_shot_relies_on(monkeypatch):
    """``staging_for_shot`` returns the first non-None block of the direction's graphs, in order. Without registering
    the reader (F.a-4), the same loop over a mixed direction: an unstamped scene (v1) and a stamped one (v2), in both
    orders; malformed and unwalked stamped graphs of other scenes never stand in the way."""
    twin, stamped = _twin(), _stamp(_twin())
    other = copy.deepcopy(twin)
    for x in other["scene"]["shots"]:
        x["shot_id"] = "U" + x["shot_id"]
    corrupt = copy.deepcopy(stamped)
    corrupt["stamp"]["reader"]["entry"] = "broken"
    for x in corrupt["scene"]["shots"]:
        x["shot_id"] = "C" + x["shot_id"]

    def staging_for_shot(graphs, shot_id):
        for g in graphs:
            block = (v2.compile_staging_v2 if v2.is_stamped(g) else sg.compile_staging)(g, shot_id, {}, first_frame=True)
            if block:
                return block
        return None

    for graphs in ([stamped, other, corrupt, *_unwalked(monkeypatch)], [other, *_unwalked(monkeypatch), corrupt, stamped]):
        assert staging_for_shot(graphs, "SH4") == v2.compile_staging_v2(stamped, "SH4", {}, first_frame=True)
        assert staging_for_shot(graphs, "USH4") == sg.compile_staging(other, "USH4", {}, first_frame=True)
        assert staging_for_shot(graphs, "SH999") is None


def test_malformed_input_fails_closed_when_the_shot_is_in_the_graph():
    stamped = _stamp(_twin())
    corruptions = [
        lambda g: g.__setitem__("stamp", {"stateModel": "rc4.1", "doorModel": "v2"}),  # no reader context
        lambda g: g["stamp"].__setitem__("stateModel", "rc9"),
        lambda g: g["stamp"]["reader"]["entry"]["characters"].__setitem__(HOST, "x"),
        lambda g: g["stamp"]["reader"]["entry"].__setitem__("openings", []),
        lambda g: g["stamp"]["reader"]["entry"]["characters"][HOST]["conditions"].append({"text": "x", "kind": "mood"}),
        lambda g: g["scene"]["shots"][3].__setitem__("in_frame", HOST),
        lambda g: g["scene"]["shots"][3].__setitem__("in_frame", [{"entity_id": HOST}, VISITOR]),
        lambda g: g["scene"]["shots"][3].__setitem__("events", "stand"),
        lambda g: g["scene"]["shots"][3].__setitem__("events", [{"verb": "stand", "actor": HOST}, "sit"]),
    ]
    for corrupt in corruptions:
        broken = copy.deepcopy(stamped)
        corrupt(broken)
        for first_frame in (False, True):
            with pytest.raises(sg.StampedGraphError):
                v2.compile_staging_v2(broken, "SH4", {}, first_frame=first_frame)


@pytest.mark.parametrize("kind", ["ROOM_UNAVAILABLE", "ENGINE_ERROR"])
def test_an_unwalked_scene_fails_closed_for_its_own_shots(kind, monkeypatch):
    stamped = v2.scene_record(s.ref_s03(), _passthrough(kind, s.ref_episode()["scenes"][0]["effectiveExit"],
                                                        monkeypatch))["graph"]
    for first_frame in (False, True):
        with pytest.raises(sg.StampedGraphError):
            v2.compile_staging_v2(stamped, "SH010", {}, first_frame=first_frame)


# --- registered only explicitly (P4-F.a-4) -----------------------------------------------------------------------------


def test_the_reader_is_served_only_after_an_explicit_registration(monkeypatch):
    assert v2._READERS["compile_staging"] is v2.compile_staging_v2 and sg._V2_READERS == {}
    stamped = _stamp(_twin())
    with pytest.raises(sg.StampedGraphError):
        sg.compile_staging(stamped, "SH1", {})  # importing the engine registered nothing
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    assert v2.register_readers(["compile_staging"]) == ["compile_staging"]
    assert sg.compile_staging(stamped, "SH1", {}) == v2.compile_staging_v2(stamped, "SH1", {})
