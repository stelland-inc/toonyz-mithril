"""SA-P4 P4-F.b-1: visual QA's v2 checklists (owner decisions QFB-1 to QFB-8), called directly here. Their dispatch
through ``rc3_visual_qa`` and their explicit registration (F.b-2) are ``test_rc3_state_v2_visual_qa_dispatch``.

``keyframe_checklist_v2`` asks about the shot's verified first frame; ``clip_checklist_v2`` about the change from the
first frame to the verified end of the shot (never the next shot's first frame). Twin parity with v1 where both models
read the same; otherwise the approved v2 rules: doors by name with their holder (QFB-3), carry (QFB-4), STAGING's typed
condition text (QFB-5), a verified cast (QFB-6), applied Foley events with their staged index (QFB-7), and the sheet's
costume exactly when LOOK prints it (QFB-8). No question names an ID. Malformed or unwalked stamps fail closed. v1's own
byte parity is ``test_rc3_visual_qa_golden``. Offline and $0."""

from __future__ import annotations

import ast
import copy
import itertools
from pathlib import Path

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_sound_plan
from app.core import rc3_state_v2 as v2
from app.core import rc3_visual_qa as vq
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_state_v2_compile_staging_fa2 import _ref
from tests.test_rc3_state_v2_readers_b2 import _passthrough
from tests.test_rc3_state_v2_readers_b2_3 import CARDS

ALONE = [{"entity_id": HOST, "screen": "left"}]
BOTH = [{"entity_id": HOST, "screen": "left"}, {"entity_id": VISITOR, "screen": "right"}]
ZONES = {"z_bed": "the narrow bed", "z_hall": "the short hall"}
P = ["P1"]
STRICT = {"sheet_ids": {HOST, VISITOR}, "cards": CARDS, "background": "background: B",
          "place_card": {"door": "a plain door"}, "face_hidden": {VISITOR}, "lasting": True, "abilities": True}
INTERNAL = ("obj_door", "o_door", "o_bare", "p_host_bag", "I_HOST_PHONE", "p_cup", "p_bag", "p_pen", "p_key", "p_bare",
            "p_note", "z_door", "ext_z_door", "z_bed", "z_hall", "z_nowhere")


def _doc(*graphs: tuple[str, dict]) -> dict:
    return {"sceneGraphs": {sid: {"graph": g} for sid, g in graphs}, "sceneGraphDigest": "d", "directionDigest": "d",
            "assets": []}


def _stamp(g: dict, scene_id: str = "S02_MEETING", answers=None, inherited=None, **kw) -> tuple[dict, dict]:
    res = v2.evaluate_scene(s.scene_input(g, scene_id, release=kw.pop("release", "all"), with_room=False,
                                          with_beats=False, **kw), inherited, answers=answers)
    return v2.scene_record(g, res)["graph"], res


def _ref_doc() -> dict:
    s02, s03 = _ref()
    return _doc(("S02_MEETING", s02), ("S03_WARNING", s03))


def _qs(items: list[dict], kind: str | None = None) -> list[tuple[str, str]]:
    return [(i["question"], i["expect"]) for i in items if kind is None or i["kind"] == kind]


def _text(items: list[dict]) -> str:
    return "\n".join(f"{i['question']} {i['correction']}" for i in items)


def _through_visual_qa(monkeypatch, call):
    """``call`` (a v1 checklist on a stamped direction) in the registry that exposed v1's rules over v2 states before
    P4-F.b-2 (``walk`` alone, isolated): it now fails closed. With the two checklists registered too, it returns what
    the dispatch returns (the v2 reader's answer)."""
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers(["walk"])
    with pytest.raises(sg.StampedGraphError):
        call()
    v2.register_readers(["keyframe_checklist", "clip_checklist"])
    return call()


# --- twin parity --------------------------------------------------------------------------------------------------------


def _twin() -> dict:
    """A graph both models read the same way: described door and prop, hand carry only, one condition part (as v1's
    string and as a typed part), every event applied, no cut-time change, a sourced in-shot outfit change, an arrival
    and an exit."""
    host = char(HOST, "z_bed", outfit="pyjamas", conditions=[{"text": "drowsy", "kind": "temporary", "until": "time_skip"}])
    host["condition"] = "drowsy"  # v1 reads the string, v2 the typed part
    g = graph("S02_MEETING", [host, char(VISITOR, None, present=False, outfit="dark coat")], [
        shot("SH1", kind="scene_change", in_frame=ALONE),
        shot("SH2", [ev("sit", HOST, refs=P), ev("pick_up", HOST, target="p_cup", refs=P), ev("stand", HOST, refs=P)],
             in_frame=ALONE),
        shot("SH3", [ev("open", HOST, target="o_door", refs=P), ev("enter", VISITOR, to="z_hall", refs=P)], in_frame=BOTH),
        shot("SH4", [ev("hug", VISITOR, target=HOST, refs=P), ev("put_down", HOST, target="p_cup", refs=P)],
             in_frame=BOTH),
        shot("SH5", [ev("change_outfit", HOST, refs=P, outfit="day clothes")], in_frame=BOTH),
        shot("SH6", [ev("exit", VISITOR, refs=P), ev("sit", HOST, refs=P)], in_frame=BOTH),
        shot("SH7", in_frame=[]),
    ], props=[{"prop_id": "p_cup", "description": "a chipped cup", "zone": "z_bed", "holder": None, "condition": ""}],
        openings=[{"opening_id": "o_door", "state": "closed"}], zones=ZONES)
    g["scene"]["geography"]["openings"] = [{"opening_id": "o_door", "between": ["z_bed", "z_hall"],
                                            "description": "the front door"}]
    for x in g["scene"]["shots"]:
        x["performances"] = [{"entity_id": HOST, "start_nuance": "calm", "end_nuance": "tense", "intensity": "low"}]
    return g


def test_twin_parity_with_v1_across_every_flag():
    twin = _twin()
    stamped, res = _stamp(twin)
    assert res["status"] == "accepted" and not res["findings"]
    plain_doc, v2_doc = _doc(("S02_MEETING", twin)), _doc(("S02_MEETING", stamped))
    kinds = set()
    for x in twin["scene"]["shots"]:
        for flags in itertools.product((False, True), repeat=4):
            conditions, sheet_look, keyframe_fixes, structured = flags
            for extra in ({}, STRICT):
                kw = dict(conditions=conditions, sheet_look=sheet_look, keyframe_fixes=keyframe_fixes,
                          structured=structured, **extra)
                v1_items = vq.keyframe_checklist(plain_doc, x["shot_id"], **kw)
                assert v2.keyframe_checklist_v2(v2_doc, x["shot_id"], **kw) == v1_items, (x["shot_id"], kw)
                kinds |= {i["kind"] for i in v1_items}
        for speaker in (None, HOST):
            for timing, conditions, sheet_look in itertools.product((False, True), repeat=3):
                kw = dict(timing=timing, conditions=conditions, sheet_look=sheet_look, lasting=True, abilities=True)
                v1_items = vq.clip_checklist(plain_doc, x["shot_id"], speaker, **kw)
                assert v2.clip_checklist_v2(v2_doc, x["shot_id"], speaker, **kw) == v1_items, (x["shot_id"], speaker, kw)
                kinds |= {i["kind"] for i in v1_items}
    # Not vacuous: every state-dependent question kind was compared.
    assert {"crowd", "cast", "screen", "outfit", "identity", "holding", "condition", "absent", "opening", "expression",
            "posture", "mouth", "timing", "place", "text", "cut"} <= kinds, kinds


# --- the end of a clip is the shot's own end (Q-B2-3) -------------------------------------------------------------------


def test_the_end_of_a_clip_is_the_shot_s_own_end_not_the_next_shot_s_first_frame(monkeypatch):
    doc = _ref_doc()
    clip = v2.clip_checklist_v2(doc, "SH005", conditions=True)
    assert (f"Does {HOST} wear nightwear throughout the clip?", "yes") in _qs(clip, "outfit")
    assert (f"Does {HOST} visibly show this condition throughout the clip: drowsy?", "yes") in _qs(clip, "condition")
    assert "day clothes" not in _text(clip)  # SH006's time-skip cut changes the outfit, not SH005
    # Before F.b-2, v1's rules over v2 states asked "At the end of the clip, is HOST wearing day clothes?" and lost
    # "drowsy" (the next shot's first frame, after the time skip). Now visual QA asks exactly the v2 questions above.
    assert _through_visual_qa(monkeypatch, lambda: vq.clip_checklist(doc, "SH005", conditions=True)) == clip


def _cut_time() -> dict:
    sleepy = {"text": "drowsy", "kind": "temporary", "until": "action"}
    tired = {"text": "tired", "kind": "temporary", "until": "time_skip"}
    return graph("S02_MEETING", [char(HOST, "z_bed", conditions=[sleepy]), char(VISITOR, "z_bed", conditions=[tired])], [
        shot("SH1", kind="scene_change", in_frame=BOTH),
        shot("SH2", [ev("sit", HOST, refs=P)], in_frame=BOTH),
        shot("SH3", [ev("reblock", None, reason="time_passes", refs=P,
                        characters=[{"entity_id": HOST, "zone": "z_hall", "posture": "standing", "movement": "running"}])],
             kind="time_skip", in_frame=BOTH),
        shot("SH4", [ev("stand", VISITOR, refs=P)], in_frame=BOTH),
    ], zones=ZONES)


def test_posture_and_conditions_are_compared_with_the_shot_s_own_end():
    stamped, res = _stamp(_cut_time())
    assert not [f for f in res["findings"] if f["level"] == "integrity"]
    doc = _doc(("S02_MEETING", stamped))
    sh2 = v2.clip_checklist_v2(doc, "SH2", conditions=True)
    # HOST sits in SH2; SH3's reblock stands them up at the cut: SH2 ends sitting.
    assert _qs(sh2, "posture") == [(f"At the end of the clip, is {HOST} sitting?", "yes")]
    # HOST's "drowsy" ends with their own action in SH2; VISITOR's "tired" lasts to the time skip, after SH2's end.
    assert _qs(sh2, "condition") == [(f"Does {VISITOR} visibly show this condition throughout the clip: tired?", "yes")]
    assert ("drowsy" in _text(v2.keyframe_checklist_v2(doc, "SH2", conditions=True)))  # at SH2's first frame
    # SH3 opens running after the reblock: never asked about the movement, and the posture did not change in the shot.
    sh3 = v2.clip_checklist_v2(doc, "SH3", conditions=True)
    assert not _qs(sh3, "posture") and not _qs(sh3, "condition")
    for items in (sh3, v2.keyframe_checklist_v2(doc, "SH3", conditions=True)):
        assert "running" not in _text(items) and "walking" not in _text(items)


def test_the_last_shot_ends_at_the_scene_exit():
    doc = _ref_doc()
    clip = v2.clip_checklist_v2(doc, "SH012")
    assert (f"At the end of the clip, is {HOST} holding the host's phone?", "yes") in _qs(clip, "holding")


# --- the cast: verified arrivals and departures (QFB-6) -----------------------------------------------------------------


def test_a_rejected_arrival_is_not_in_the_cast():
    g = graph("S02_MEETING", [char(HOST, "z_bed"), char(VISITOR, None, present=False)], [
        shot("SH1", kind="scene_change", in_frame=ALONE),
        shot("SH2", [ev("enter", VISITOR, to="z_nowhere", refs=P)], in_frame=BOTH),
    ], zones=ZONES)
    stamped, res = _stamp(g)
    assert "UNKNOWN_ZONE" in [f["rule"] for f in res["findings"]]
    v1_clip = vq.clip_checklist(_doc(("S02_MEETING", g)), "SH2", timing=True)
    assert (f"Is {VISITOR} visible in the clip?", "yes") in _qs(v1_clip, "cast")  # v1 believes staging's arrival
    clip = v2.clip_checklist_v2(_doc(("S02_MEETING", stamped)), "SH2", timing=True)
    assert _qs(clip, "crowd") == [(f"Does anyone appear other than {HOST}?", "no")]
    assert VISITOR not in _text(clip) and not _qs(clip, "timing")


def test_absent_throughout_is_left_out_and_only_someone_the_clip_shows_leaving_is_asked_so():
    g = graph("S02_MEETING", [char(HOST, "z_bed"), char(VISITOR, None, present=False)], [
        shot("SH1", kind="scene_change", in_frame=BOTH),  # the visitor is listed but not there
        shot("SH2", [ev("enter", VISITOR, to="z_hall", refs=P)], in_frame=BOTH),
        shot("SH3", [ev("exit", VISITOR, refs=P)], in_frame=BOTH),
        shot("SH4", [ev("enter", VISITOR, to="z_hall", refs=P), ev("exit", VISITOR, refs=P)], in_frame=BOTH),
        shot("SH5", in_frame=BOTH),
    ], zones=ZONES)
    stamped, _ = _stamp(g)
    doc = _doc(("S02_MEETING", stamped))
    for shot_id in ("SH1", "SH5"):
        clip = v2.clip_checklist_v2(doc, shot_id)
        assert _qs(clip, "crowd") == [(f"Does anyone appear other than {HOST}?", "no")] and VISITOR not in _text(clip)
    assert (f"Is {VISITOR} visible in the clip?", "yes") in _qs(v2.clip_checklist_v2(doc, "SH2"), "cast")
    assert (f"By the end of the clip, has {VISITOR} left?", "yes") in _qs(v2.clip_checklist_v2(doc, "SH3"), "cast")
    sh4 = v2.clip_checklist_v2(doc, "SH4")  # arrives and leaves within the shot
    assert (f"By the end of the clip, has {VISITOR} left?", "yes") in _qs(sh4, "cast")
    assert _qs(sh4, "crowd") == [(f"Does anyone appear other than {HOST}, {VISITOR}?", "no")]
    v1_sh1 = vq.clip_checklist(_doc(("S02_MEETING", g)), "SH1")
    assert (f"By the end of the clip, has {VISITOR} left?", "yes") in _qs(v1_sh1, "cast")  # v1's question for nobody


# --- timing: applied Foley events, staged index (QFB-7) -----------------------------------------------------------------


def _timed() -> dict:
    g = graph("S02_MEETING", [char(HOST, "z_bed", outfit="pyjamas"), char(VISITOR, None, present=False)], [
        shot("SH1", kind="scene_change", in_frame=ALONE),
        shot("SH2", [ev("sit", VISITOR, refs=P),  # 0: rejected (ACTOR_ABSENT), Foley
                     ev("stand", HOST, refs=P),  # 1: applied, Foley
                     ev("set_condition", HOST, refs=P, conditions=[{"text": "soaked", "kind": "temporary"}]),  # 2: not Foley
                     ev("open", HOST, target="o_door", refs=P),  # 3: applied, Foley
                     ev("put_down", HOST, target="p_cup", refs=P),  # 4: rejected (NOT_HOLDING), Foley
                     ev("cross", HOST, target="o_door", to="z_hall", refs=P)], in_frame=ALONE),  # 5: applied, not Foley
        shot("SH3", [ev("reblock", None, reason="time_passes", refs=P, characters=[{"entity_id": HOST, "zone": "z_bed"}]),
                     ev("change_outfit", HOST, refs=P, outfit="day clothes"),  # 0-1: the cut-time head
                     ev("sit", HOST, refs=P)], kind="time_skip", in_frame=ALONE),  # 2: applied, Foley
    ], props=[{"prop_id": "p_cup", "description": "a chipped cup", "zone": "z_bed", "holder": None, "condition": ""}],
        openings=[{"opening_id": "o_door", "state": "closed"}], zones=ZONES)
    g["scene"]["geography"]["openings"] = [{"opening_id": "o_door", "between": ["z_bed", "z_hall"],
                                            "description": "the front door"}]
    return g


def _timing(items: list[dict]) -> list[tuple[str, str]]:
    return [(i["event"], i["question"].removeprefix("Does this happen in the clip: ").split("?")[0])
            for i in items if i["kind"] == "timing"]


def test_timing_asks_only_applied_foley_events_with_their_staged_index():
    g = _timed()
    stamped, res = _stamp(g)
    rules = {(f["rule"], f.get("shot")) for f in res["findings"]}
    assert {("ACTOR_ABSENT", "SH2"), ("NOT_HOLDING", "SH2")} <= rules
    doc = _doc(("S02_MEETING", stamped))
    assert _timing(v2.clip_checklist_v2(doc, "SH2", timing=True)) == [
        ("SH2#1", f"{HOST} stands up"), ("SH2#3", f"{HOST} opens the front door")]
    assert _timing(v2.clip_checklist_v2(doc, "SH3", timing=True)) == [("SH3#2", f"{HOST} sits down")]
    assert not _timing(v2.clip_checklist_v2(doc, "SH2", timing=False))
    v1_keys = [e for e, _ in _timing(vq.clip_checklist(_doc(("S02_MEETING", g)), "SH2", timing=True))]
    assert v1_keys == ["SH2#0", "SH2#1", "SH2#3", "SH2#4"]  # v1 times the rejected events too


def test_timing_keys_are_the_sound_plan_s_keys_for_the_events_that_happened():
    g = _timed()
    stamped, _ = _stamp(g)
    doc = _doc(("S02_MEETING", stamped))
    planned = {f["event"] for f in rc3_sound_plan._foley(stamped["scene"], {})}
    asked = {e for shot_id in ("SH2", "SH3") for e, _ in _timing(v2.clip_checklist_v2(doc, shot_id, timing=True))}
    assert asked == {"SH2#1", "SH2#3", "SH3#2"} and asked <= planned
    assert planned - asked == {"SH2#0", "SH2#4"}  # the sound plan's rejected events stay untimed (its own v2 phase)


def test_an_unanswered_change_is_timed_only_once_the_owner_accepts_it():
    g = s.ref_s02()
    for x in g["scene"]["shots"]:
        x["in_frame"] = copy.deepcopy(BOTH)
    g["scene"]["shots"][1]["events"][1]["source_refs"] = ["P9999"]  # SH005's pick_up: no paragraph of this scene

    def evaluate(answers=None):
        res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING", release="all"), None, answers=answers)
        return v2.scene_record(g, res)["graph"], res

    stamped, res = evaluate()
    item = next(i for i in res["reviewItems"] if "CHANGE_WITHOUT_SOURCE" in i["rules"] and i.get("shot") == "SH005")
    assert item["open"]
    assert [e for e, _ in _timing(v2.clip_checklist_v2(_doc(("S02_MEETING", stamped)), "SH005", timing=True))] == \
        ["SH005#0", "SH005#2"]
    record = v2.build_answer_record(item, "accept_staged", reason="the owner checked the source", by={"uid": "owner-1"},
                                    at="2026-11-16T10:00:00Z", direction_digest="d")
    accepted, _ = evaluate({record["itemId"]: record})
    assert [e for e, _ in _timing(v2.clip_checklist_v2(_doc(("S02_MEETING", accepted)), "SH005", timing=True))] == \
        ["SH005#0", "SH005#1", "SH005#2"]


def test_ref_timing_skips_the_cut_time_head_and_uses_staging_s_wording():
    doc = _ref_doc()
    assert _timing(v2.clip_checklist_v2(doc, "SH006", timing=True)) == [
        ("SH006#2", f"{HOST} puts on the host's shoulder bag"),
        ("SH006#3", f"{HOST} puts the host's phone in the host's shoulder bag"),
        ("SH006#4", f"{VISITOR} comes in to outside the front door"),
        ("SH006#5", f"{HOST} opens door"),
        ("SH006#6", f"{HOST} bumps into {VISITOR}, staying on their feet"),
    ]
    assert _timing(v2.clip_checklist_v2(doc, "SH012", timing=True)) == [
        ("SH012#0", f"{HOST} takes the host's phone out of the host's shoulder bag")]


# --- carry (QFB-4) ------------------------------------------------------------------------------------------------------


def _carry() -> dict:
    g = graph("S02_MEETING", [char(HOST, "z_bed", outfit="pyjamas")], [
        shot("SH1", kind="scene_change", in_frame=ALONE),
        shot("SH2", [ev("put_down", HOST, target="p_pen", to="p_bag", refs=P),
                     ev("pick_up", HOST, target="p_cup", refs=P)], in_frame=ALONE),
    ], props=[{"prop_id": "p_bag", "description": "a canvas bag", "zone": None, "holder": HOST, "carry": "worn",
               "condition": ""},
              {"prop_id": "p_pen", "description": "a pen", "zone": None, "holder": HOST, "carry": "hand", "condition": ""},
              {"prop_id": "p_key", "description": "a door key", "zone": None, "holder": HOST, "carry": "pocket",
               "condition": ""},
              {"prop_id": "p_bare", "description": "", "zone": None, "holder": HOST, "carry": "hand", "condition": ""},
              {"prop_id": "p_cup", "description": "a chipped cup", "zone": "z_bed", "holder": None, "condition": ""}],
        zones=ZONES)
    stamped, res = _stamp(g)
    assert not [f for f in res["findings"] if f["level"] == "integrity"]
    return stamped


def test_hand_items_are_held_worn_items_are_worn_and_pocketed_or_undescribed_items_are_not_asked():
    doc = _doc(("S02_MEETING", _carry()))
    keyframe = v2.keyframe_checklist_v2(doc, "SH2")
    assert _qs(keyframe, "holding") == [(f"Is {HOST} holding a pen?", "yes"), (f"Is {HOST} wearing a canvas bag?", "yes")]
    clip = v2.clip_checklist_v2(doc, "SH2")
    assert _qs(clip, "holding") == [
        (f"At the end of the clip, is {HOST} holding a pen?", "no"),  # put into the bag
        (f"At the end of the clip, is {HOST} holding a chipped cup?", "yes"),
        (f"At the end of the clip, is {HOST} wearing a canvas bag?", "yes"),
    ]
    for items in (keyframe, clip):
        assert "door key" not in _text(items) and "p_bare" not in _text(items)


def test_ref_putting_on_and_taking_out_are_asked_as_wearing_and_holding(monkeypatch):
    doc = _ref_doc()
    assert _qs(v2.clip_checklist_v2(doc, "SH006"), "holding") == [
        (f"At the end of the clip, is {HOST} holding the host's phone?", "no"),
        (f"At the end of the clip, is {HOST} wearing the host's shoulder bag?", "yes")]
    keyframe = v2.keyframe_checklist_v2(doc, "SH007")
    assert (f"Is {HOST} wearing the host's shoulder bag?", "yes") in _qs(keyframe, "holding")
    # Before F.b-2, v1's rules over v2 states asked "Is HOST holding the host's shoulder bag?" (it is worn).
    via_qa = _through_visual_qa(monkeypatch, lambda: vq.keyframe_checklist(doc, "SH007"))
    assert via_qa == keyframe and (f"Is {HOST} holding the host's shoulder bag?", "yes") not in _qs(via_qa, "holding")


# --- doors (QFB-3) ------------------------------------------------------------------------------------------------------


def test_door_positions_and_who_holds_the_door():
    doc = _ref_doc()
    sh010 = v2.clip_checklist_v2(doc, "SH010")
    assert _qs(sh010, "opening") == [("At the end of the clip, is door ajar?", "yes"),
                                     (f"At the end of the clip, is {VISITOR} holding door open?", "yes")]
    assert _qs(v2.keyframe_checklist_v2(doc, "SH011"), "opening") == [
        ("Is door ajar?", "yes"), (f"Is {VISITOR} holding door open?", "yes")]
    assert _qs(v2.clip_checklist_v2(doc, "SH011"), "opening") == [
        ("At the end of the clip, is door closed?", "yes"), (f"At the end of the clip, is {VISITOR} holding door open?", "no")]
    assert _qs(v2.keyframe_checklist_v2(doc, "SH012"), "opening") == [("Is door closed?", "yes")]
    assert not _qs(v2.clip_checklist_v2(doc, "SH012"), "opening")


def test_staging_s_description_wins_and_a_door_nothing_names_is_never_asked_about(monkeypatch):
    s02, s03 = _ref()
    described = copy.deepcopy(s03)
    described["scene"]["geography"]["openings"] = [{"opening_id": "obj_door", "between": ["z_door", "ext_z_door"],
                                                    "description": "the front door"}]
    assert _qs(v2.keyframe_checklist_v2(_doc(("S03_WARNING", described)), "SH011"), "opening") == [
        ("Is the front door ajar?", "yes"), (f"Is {VISITOR} holding the front door open?", "yes")]
    nameless = []
    for g in (s02, s03):
        g = copy.deepcopy(g)
        g["stamp"]["reader"]["geo"]["openings"]["obj_door"]["name"] = None
        nameless.append(g)
    doc = _doc(("S02_MEETING", nameless[0]), ("S03_WARNING", nameless[1]))
    for g in nameless:
        for x in g["scene"]["shots"]:
            assert not _qs(v2.keyframe_checklist_v2(doc, x["shot_id"]), "opening")
            assert not _qs(v2.clip_checklist_v2(doc, x["shot_id"]), "opening")
    # Before F.b-2, v1's rules over v2 states asked "Is obj_door ajar?". Now no door question names the ID.
    via_qa = _through_visual_qa(monkeypatch, lambda: vq.keyframe_checklist(doc, "SH011"))
    assert via_qa == v2.keyframe_checklist_v2(doc, "SH011") and not _qs(via_qa, "opening")


# --- conditions: STAGING's typed text (QFB-5) ---------------------------------------------------------------------------


def _conditions() -> dict:
    parts = [{"text": "soaked", "kind": "temporary", "until": "time_skip"},
             {"text": "normal", "kind": "temporary", "until": "time_skip"}]
    g = graph("S02_MEETING", [char(HOST, "z_bed", conditions=parts)], [
        shot("SH1", kind="scene_change", in_frame=ALONE),
        shot("SH2", [ev("set_condition", HOST, refs=P, conditions=[{"text": "soaked", "kind": "temporary"},
                                                                    {"text": "shivering", "kind": "temporary"}])],
             in_frame=ALONE),
        shot("SH3", in_frame=ALONE),
    ], zones=ZONES)
    return _stamp(g)[0]


@pytest.mark.parametrize("sheet_look", [False, True])
def test_conditions_are_asked_with_the_text_staging_prints(sheet_look):
    stamped = _conditions()
    doc = _doc(("S02_MEETING", stamped))
    first = "soaked" if sheet_look else "soaked; normal"  # a neutral part is left out under the sheet look
    for shot_id in ("SH1", "SH2"):
        staging = v2.compile_staging_v2(stamped, shot_id, {}, sheet_look=sheet_look, first_frame=True)
        assert f", {first}." in staging or f", {first}," in staging
        assert _qs(v2.keyframe_checklist_v2(doc, shot_id, conditions=True, sheet_look=sheet_look), "condition") == [
            (f"Does {HOST} visibly show this condition: {first}?", "yes")]
    assert _qs(v2.clip_checklist_v2(doc, "SH2", conditions=True, sheet_look=sheet_look), "condition") == [
        (f"At the end of the clip, does {HOST} visibly show this condition: soaked; shivering?", "yes")]
    assert _qs(v2.clip_checklist_v2(doc, "SH3", conditions=True, sheet_look=sheet_look), "condition") == [
        (f"Does {HOST} visibly show this condition throughout the clip: soaked; shivering?", "yes")]
    assert not _qs(v2.clip_checklist_v2(doc, "SH3", conditions=False, sheet_look=sheet_look), "condition")


# --- the sheet's costume: exactly when LOOK prints it (QFB-8) -----------------------------------------------------------


def test_the_sheet_costume_is_asked_exactly_when_look_prints_it_and_never_beside_staging_s_outfit(monkeypatch):
    s02, s03 = _ref()
    doc = _ref_doc()
    compared = 0
    for scene_id, g in (("S02_MEETING", s02), ("S03_WARNING", s03)):
        for x in g["scene"]["shots"]:
            look = v2.look_for_shot_v2(doc, x["shot_id"], first_frame=True, cards=CARDS) or ""
            staging = v2.compile_staging_v2(g, x["shot_id"], {}, sheet_look=True, first_frame=True)
            items = v2.keyframe_checklist_v2(doc, x["shot_id"], sheet_look=True, keyframe_fixes=True, **STRICT)
            for cid in (HOST, VISITOR):
                line = next((y for y in look.splitlines() if y.startswith(f"{cid}:")), None)
                if line is None:
                    continue
                compared += 1
                asks_costume = any(q.startswith(f"Is {cid} wearing the costume from") for q, _ in _qs(items, "identity"))
                assert asks_costume == ("wearing " in line), (scene_id, x["shot_id"], cid)
                staging_line = next(y for y in staging.splitlines() if y.startswith(f"In frame: {cid} "))
                outfit = v2.walk_v2(g)[0][g["scene"]["shots"].index(x)]["characters"][cid]["outfit"]
                assert not (asks_costume and f"wearing {outfit}" in staging_line), (scene_id, x["shot_id"], cid)
    assert compared >= 12
    s03_kf = v2.keyframe_checklist_v2(doc, "SH010", sheet_look=True, **STRICT)
    assert not any("pyjamas" in q for q, _ in _qs(s03_kf))  # carried over S02's change (QF-6)
    assert (f"Is {HOST} wearing day clothes?", "yes") in _qs(s03_kf, "outfit")
    # Before F.b-2, v1's rules over v2 states asked the hard "Is HOST wearing the costume from HOST's sheet
    # (pyjamas)?" beside "Is HOST wearing day clothes?". Now visual QA asks exactly the v2 questions.
    assert _through_visual_qa(monkeypatch, lambda: vq.keyframe_checklist(doc, "SH010", sheet_look=True, **STRICT)) \
        == s03_kf


# --- no ID ever prints --------------------------------------------------------------------------------------------------


def test_no_question_or_correction_names_a_door_prop_or_zone_by_id():
    doc = _ref_doc()
    for g in doc["sceneGraphs"].values():
        for x in g["graph"]["scene"]["shots"]:
            for conditions, sheet_look in itertools.product((False, True), repeat=2):
                text = _text(v2.keyframe_checklist_v2(doc, x["shot_id"], conditions=conditions, sheet_look=sheet_look,
                                                      keyframe_fixes=True, **STRICT))
                text += _text(v2.clip_checklist_v2(doc, x["shot_id"], HOST, timing=True, conditions=conditions,
                                                   sheet_look=sheet_look))
                for internal in INTERNAL:
                    assert internal not in text, (x["shot_id"], internal)
    carry_doc = _doc(("S02_MEETING", _carry()))
    for shot_id in ("SH1", "SH2"):
        text = _text(v2.keyframe_checklist_v2(carry_doc, shot_id)) + _text(v2.clip_checklist_v2(carry_doc, shot_id))
        assert not any(internal in text for internal in INTERNAL)


# --- fail closed --------------------------------------------------------------------------------------------------------

CORRUPTIONS = {
    "no reader context": lambda g: g.__setitem__("stamp", {"stateModel": "rc4.1", "doorModel": "v2"}),
    "unknown state model": lambda g: g["stamp"].__setitem__("stateModel", "rc9"),
    "malformed entry character": lambda g: g["stamp"]["reader"]["entry"]["characters"].__setitem__(HOST, "x"),
    "malformed condition part": lambda g: g["stamp"]["reader"]["entry"]["characters"][HOST]["conditions"].append(
        {"text": "x", "kind": "mood"}),
    "malformed in_frame": lambda g: g["scene"]["shots"][0].__setitem__("in_frame", HOST),
    "malformed events": lambda g: g["scene"]["shots"][0].__setitem__("events", "stand"),
    "malformed performances": lambda g: g["scene"]["shots"][0].__setitem__("performances", [{"entity_id": HOST}, "x"]),
}


@pytest.mark.parametrize("corruption", sorted(CORRUPTIONS))
def test_a_malformed_or_tampered_stamp_fails_closed(corruption):
    _, s03 = _ref()
    broken = copy.deepcopy(s03)
    CORRUPTIONS[corruption](broken)
    doc = _doc(("S03_WARNING", broken))
    with pytest.raises(sg.StampedGraphError):
        v2.keyframe_checklist_v2(doc, "SH010")
    with pytest.raises(sg.StampedGraphError):
        v2.clip_checklist_v2(doc, "SH010")


@pytest.mark.parametrize("kind", ["ROOM_UNAVAILABLE", "ENGINE_ERROR"])
def test_a_scene_the_engine_did_not_walk_fails_closed(kind, monkeypatch):
    unwalked = v2.scene_record(s.ref_s03(), _passthrough(kind, s.ref_episode()["scenes"][0]["effectiveExit"],
                                                         monkeypatch))["graph"]
    doc = _doc(("S03_WARNING", unwalked))
    with pytest.raises(sg.StampedGraphError):
        v2.keyframe_checklist_v2(doc, "SH010")
    with pytest.raises(sg.StampedGraphError):
        v2.clip_checklist_v2(doc, "SH010")


def test_a_direct_call_without_a_current_stamped_graph_for_the_shot_fails_closed():
    doc = _ref_doc()
    stale = {**doc, "directionDigest": "other"}
    plain = _doc(("S02_MEETING", s.ref_s02()))
    for direction, shot_id in ((doc, "SH999"), (stale, "SH010"), (plain, "SH005"), (None, "SH005")):
        with pytest.raises(sg.StampedGraphError):
            v2.keyframe_checklist_v2(direction, shot_id)
        with pytest.raises(sg.StampedGraphError):
            v2.clip_checklist_v2(direction, shot_id)


# --- not registered, imports, and v1 untouched --------------------------------------------------------------------------


def test_the_v2_checklists_are_registrable_only_explicitly_and_v1_fails_closed_until_then(monkeypatch):
    assert v2._READERS["keyframe_checklist"] is v2.keyframe_checklist_v2
    assert v2._READERS["clip_checklist"] is v2.clip_checklist_v2
    assert sg._V2_READERS == {}  # importing the engine registered nothing
    doc = _ref_doc()
    with pytest.raises(sg.StampedGraphError):
        vq.keyframe_checklist(doc, "SH010")
    with pytest.raises(sg.StampedGraphError):
        vq.clip_checklist(doc, "SH010")
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    assert v2.register_readers(["keyframe_checklist", "clip_checklist"]) == ["keyframe_checklist", "clip_checklist"]
    assert vq.keyframe_checklist(doc, "SH010") == v2.keyframe_checklist_v2(doc, "SH010")
    assert vq.clip_checklist(doc, "SH010") == v2.clip_checklist_v2(doc, "SH010")


def test_the_new_imports_are_lazy_and_the_sound_plan_gives_only_its_foley_verbs():
    tree = ast.parse(Path(v2.__file__).read_text())
    lazy = ("app.core.rc3_visual_qa", "app.core.rc3_places", "app.core.rc3_sound_plan")
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    top_names = {n.module for n in top if isinstance(n, ast.ImportFrom)} | \
        {a.name for n in top if isinstance(n, ast.Import) for a in n.names}
    assert not top_names & set(lazy)
    sound = [n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "app.core.rc3_sound_plan"]
    assert sound and all([a.name for a in n.names] == ["FOLEY_VERBS"] for n in sound)
    assert "rc3_state_v2" not in Path(vq.__file__).read_text()  # v2 is reached through the registry, never imported
