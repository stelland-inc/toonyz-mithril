"""Shot record v2 in shadow, mutation follow-up (``app/core/rc4_shot_record_v2.py``, campaign on c6a30f4d7): whole records of
invented scenes kept as golden files, and one behaviour per branch the campaign left unwatched. Invented stories only,
offline and $0.

The golden records live in ``tests/fixtures/shot_record_v2_core/``. After an intended change of the record, write them again
with ``SHOT_RECORD_V2_GOLDEN_WRITE=1 pytest tests/test_rc4_shot_record_v2_mut.py`` and read the diff before committing it.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core import (
    rc3_camera_side,
    rc3_handoff_carry,
    rc3_state_v2,
    rc4_frame_words,
    rc4_shot_record,
    rc4_unseen_face,
)
from app.core import rc3_scene_graph as sg
from app.core import rc3_world_model as wm
from app.core import rc4_shot_record_v2 as v2
from tests import test_rc4_shot_agreement as agreement
from tests.rc4_e1_support import ev
from tests.test_rc4_shot_record import BOTH, DOOR_INPUTS, JUN, MINA, SAID, document, told

GOLDEN = Path(__file__).parent / "fixtures" / "shot_record_v2_core"
WRITE = os.environ.get("SHOT_RECORD_V2_GOLDEN_WRITE") == "1"

ALL = v2.Readers(agree=True, place_plan=True, first_frame=True, story_in_clips=True, shot_spec=True, handoff=True,
                 consistency=True, performance=True, scene_graph=True, hidden_face_rules=True, identity=True)
WORLD = v2.Readers(**{**ALL.as_dict(), "world_model": True})


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # registered for these tests only
    rc3_state_v2.register_readers()


def on(base=ALL, **switches):
    return v2.Readers(**{**base.as_dict(), **switches})


def build(doc, readers=ALL, **extra):
    return v2.build(v2.Inputs(direction=doc, readers=readers, said_names=SAID, **extra))


def shot_of(record, shot_id="SH1"):
    return record["shots"][shot_id]


def board(frames=(), edits=(), digest="sb1"):
    return {"storyboard": {"frames": list(frames)}, "edits": list(edits), rc4_frame_words.MOVEMENT: {},
            "storyboardDigest": digest, rc4_frame_words.MARK: rc4_frame_words.DIRECTION}


def two(composition="미디엄 샷.", entry="미나와 준호가 마주 서 있다.", second="문이 닫혀 있다.", beats=("B1", "B2"), **extra):
    return document([told("SH1", entry=entry, composition=composition, assets=("BG:L_HALL",), primary_beat_ids=list(beats)),
                     told("SH2", entry=second, assets=("BG:L_HALL",), primary_beat_ids=["B3"])], **extra)


def plain(value):
    return json.loads(json.dumps(value, ensure_ascii=False, sort_keys=True, default=repr))


def golden(name, record):
    path = GOLDEN / f"{name}.json"
    got = plain(record)
    if WRITE:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(got, ensure_ascii=False, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    assert got == json.loads(path.read_text(encoding="utf-8")), f"{name}: the record differs from {path.name}"


# --- invented scenes ---------------------------------------------------------------------------------------------------


PLACE = {"placeKey": "BG:L_HALL", "status": "approved", "version": 4, "madeBy": wm.PLANNED,
         "openings": [{"openingId": "obj_door", "label": "door", "labelKo": "문", "kind": "door", "hinge": "left",
                       "swingInto": "hall", "rooms": ["hall", "out"], "ajarAngle": 30.0},
                      {"openingId": "win1", "name": "Window", "kind": "window"}],
         "objects": [{"objectId": "sofa", "label": "sofa", "labelKo": "소파"},
                     {"objectId": "lamp", "label": "lamp", "labelKo": "스탠드"}]}


def plan_for(record, doc, shot_id, carry):
    return {"ok": True, "camera": {"room": "hall", "x": 1.0, "y": 2.0, "z": 1.4, "yaw": 90.0, "pitch": -5.0, "hfov": 60.0,
                                   "distance": 3.0, "roll": 7.0},
            "view": {"items": [{"id": "sofa"}, "junk", {"id": "obj_door"}]}, "doors": {"obj_door": "ajar", "o9": "open"},
            "lookingAt": MINA}


PERFORMANCES = [
    {"entity_id": MINA, "role": "speaker", "intent": "warn", "start_nuance": "fear.dread", "end_nuance": "anger.open",
     "nuance": "anger.open", "nuance_path": ["fear.dread", "anger.open"], "intensity": 3, "gaze": JUN,
     "line": {"addressee": JUN, "loudness": "loud", "pace": "fast", "conceal": False}},
    {"role": "nobody"},  # no entity: not anybody's
    {"entity_id": JUN, "role": "listener", "intent": "listen", "nuance": "smile.warm", "intensity": 2, "gaze": MINA,
     "line": None}]

SCRIPT = {"scenes": [None, {"beats": [
    {"beat_id": "B1", "kind": "dialogue", "text": "가!", "actor_refs": [MINA], "delivery": "shout"},
    {"beat_id": "B2", "kind": "action", "text": "준호가 웃는다.", "actor_refs": [JUN]},
    "not a beat", {"kind": "dialogue", "text": "no id"},
    {"beat_id": "B3", "kind": "dialogue", "text": "싫어.", "actor_refs": [JUN, MINA], "delivery": "whisper"},
    {"beat_id": "B4", "kind": "dialogue", "text": "...", "actor_refs": []}]}]}


def scene_agreement_and_edits():
    edits = [{"kind": "edit", "shotId": "SH1", "field": "start_state", "before": "미나와 준호가 마주 서 있다.",
              "after": "미나와 준호가 문 앞에 마주 서 있다.", "by": {"id": "u1"}, "at": "2026-01-02T03:04:05Z", "reason": "door"},
             {"kind": "edit", "shotId": "SH1", "field": "visual_instruction", "after": "화면 오른쪽에 미나가 서고, 왼쪽에 준호가 선다."},
             {"kind": "edit", "shotId": "SH2", "field": "focus", "after": "문."}, "not an edit", {"shotId": "SH1"}]
    frames = [{"shot_id": "SH1", "start_state": "미나와 준호가 문 앞에 마주 서 있다.",
               "visual_instruction": "화면 오른쪽에 미나가 서고, 왼쪽에 준호가 선다.", "asset_ids": ["BG:L_HALL", "CHAR:C_MINA"]}]
    return two(), {"storyboard": board(frames, edits), "storyboard_id": "b1"}


def scene_place_plan():
    doc = two(entry="반쯤 열린 문 앞에 미나와 준호가 서 있다. 스탠드 옆에 소파가 있다.", door="ajar")
    return doc, {"readers": WORLD, "places": {"BG:L_HALL": PLACE, "BG:L_ROOM": None}, "plan_for": plan_for}


def scene_hidden_face():
    doc = two("미디엄 샷. 준호의 등 뒤에서 쏟아지는 햇살이 가장자리를 하얗게 감싸 준호의 눈동자는 보이지 않고, "
              "준호의 입술이 또렷하게 보인다.", performances=PERFORMANCES)
    return doc, {"face_hidden": frozenset({MINA})}


def scene_door_half_open():
    return two(entry="반쯤 열린 문 앞에 미나와 준호가 서 있다.", door="ajar"), {}


def scene_observed():
    doc = document([told("SH1", entry="미나가 문을 닫는다.", assets=("BG:L_HALL",)), told("SH2", entry="문이 닫혀 있다."),
                    told("SH3", scene="S2", entry="문이 닫혀 있다.")],
                   door="open", events=[ev("close", MINA, target="obj_door", to="closed")])
    seen = {"SH1": {"frame": {"imageKey": "a.png", "drawnAt": "t1", "status": "done",
                              "visualQa": [{"key": "who", "passed": True, "text": "Is Mina there?"}, "junk",
                                           {"id": "light", "verdict": "No", "severity": "soft"}]},
                    "clip": {"chosenVideoKey": "c.mp4", "status": "done",
                             "visualQa": {"items": [{"id": "door", "ok": False, "severity": "hard", "question": "Closed?"},
                                                    {"id": "face", "answer": "PASS"},
                                                    {"id": "hand", "verdict": None, "severity": "critical"}]}}},
            "SH2": {"clip": {"status": "failed", "visualQa": None}}}
    return doc, {"observed": seen}


def scene_dialogue():
    doc = two(performances=PERFORMANCES)
    doc["direction"]["shots"][1]["primary_beat_ids"] = ["B3", "B4", "B9"]  # two lines of two speakers, one beat unknown
    return doc, {"script": SCRIPT}


def scene_faces():
    doc = document([told("SH1", entry="복도 끝으로 멀어지는 준호의 뒷모습이 보인다.", composition="투샷.", assets=("BG:L_HALL",)),
                    told("SH2", entry="준호의 얼굴은 강한 역광에 가려진 채 미나를 바라본다.", composition="투샷.")])
    return doc, {}


def scene_framing():
    return two("와이드 롱 샷, 하이 앵글로 내려다본다.", entry="화면 중앙에 미나가 서 있다."), {}


def scene_embrace_group():
    return two("미디엄 샷. 화면 중앙에 두 사람이 마주 선다.", entry="미나와 준호가 서로 끌어안고 있다."), {}


def scene_later_entry():
    doc = document([told("SH1", entry="미나가 문 앞에 서 있다.", acting=[(JUN, "문을 열고 들어온다.")], assets=("BG:L_HALL",)),
                    told("SH2", entry="문이 닫혀 있다.")])
    return doc, {}


def scene_detail():
    doc = agreement.closeup(entry="미나의 손이 문손잡이를 쥔다.", acting=[(MINA, "손가락에 힘을 준다.")])
    return doc, {"said_names": agreement.KO}


def scene_laid_down():
    return agreement.holding("미나가 자고 있다. 베개 옆에는 랜턴이 놓여 있다."), {"said_names": agreement.KO}


def scene_request_fixes():
    """The agreement and edits again, with S2-A's request fixes and the hands-off wording on."""
    doc, extra = scene_agreement_and_edits()
    return doc, {**extra, "readers": on(request_fixes=True, hands_off=True)}


def scene_no_storyboard():
    doc = document([told("SH1", entry="미나가 서 있다.", assets=("BG:L_HALL",)), {"shot_id": "SH2", "scene_id": "S1"},
                    {"scene_id": "S1"}, "junk"])
    return doc, {"readers": v2.Readers()}


SCENES = {"agreement_and_edits": scene_agreement_and_edits, "place_plan": scene_place_plan,
          "hidden_face": scene_hidden_face, "door_half_open": scene_door_half_open, "observed": scene_observed,
          "dialogue": scene_dialogue, "no_storyboard": scene_no_storyboard, "faces": scene_faces, "framing": scene_framing,
          "embrace_group": scene_embrace_group, "later_entry": scene_later_entry, "detail": scene_detail,
          "laid_down": scene_laid_down, "request_fixes": scene_request_fixes}


def scene(name):
    doc, extra = SCENES[name]()
    extra = {"readers": ALL, "said_names": SAID, **extra}
    return v2.build(v2.Inputs(direction=doc, **extra))


@pytest.mark.parametrize("name", sorted(SCENES))
def test_the_whole_record_of_an_invented_scene_is_the_golden_one(name):
    golden(name, scene(name))


# --- the switches ------------------------------------------------------------------------------------------------------


def test_the_readers_are_read_from_the_settings_as_the_workers_read_them():
    from app.core import rc3_door_hands_off, rc3_step5_request_fixes

    names = ["rc4_shot_agreement_enabled", "rc3_place_plan_enabled", "rc3_keyframe_fixes_enabled", rc3_step5_request_fixes.SWITCH,
             "rc3_step45_consistency_enabled", "rc3_handoff_carry_enabled", "rc3_scene_graph_enabled", rc3_door_hands_off.SWITCH,
             "rc4_story_in_clips_enabled", "rc3_shot_spec_enabled", "rc3_performance_enabled", "rc4_door_in_picture_enabled",
             "rc4_clip_joins_enabled", "rc4_hidden_face_rules_enabled", "rc3_identity_assets_enabled", "rc3_world_model_enabled",
             "rc4_fact_gate_enabled"]
    every = v2.Readers.of(SimpleNamespace(**dict.fromkeys(names, True)))
    assert isinstance(every, v2.Readers) and set(every.as_dict().values()) == {True}
    carry_only = v2.Readers.of(SimpleNamespace(rc4_shot_agreement_enabled=False, rc3_place_plan_enabled=False,
                                               rc3_handoff_carry_enabled=True, rc3_world_model_enabled=1))
    assert carry_only.handoff is False and carry_only.scene_graph is False and carry_only.world_model is True
    assert carry_only.as_dict()["world_model"] is True and carry_only.agree is False


# --- staleness and version 1 -------------------------------------------------------------------------------------------


def test_a_source_only_one_side_knows_makes_the_record_stale():
    record = build(two())
    now = v2.sources_of(v2.Inputs(direction=two(), readers=ALL, said_names=SAID))
    assert v2.stale_reasons(record, now) == []
    assert v2.stale_reasons(record, {**now, "extra": 1}) == ["extra"]
    assert v2.stale_reasons({**record, "sources": {k: v for k, v in now.items() if k != "builder"}}, now) == ["builder"]


def test_version_1_differences_are_counted_class_by_class():
    v1 = {"schema": rc4_shot_record.SCHEMA, "conflicts": [{"outcome": rc4_shot_record.FOLLOWED},
                                                         {"outcome": rc4_shot_record.BOTH}, {"outcome": "other"}]}
    out = v2.from_v1(v1)
    assert [c["class"] for c in out["conflicts"]] == [v2.DERIVED, v2.TRUE_CONFLICT, v2.HUMAN]
    assert out["counts"] == {**dict.fromkeys(v2.CLASSES, 0), v2.DERIVED: 1, v2.TRUE_CONFLICT: 1, v2.HUMAN: 1}


# --- the whole Direction -----------------------------------------------------------------------------------------------


def test_a_direction_staged_for_other_words_or_without_shots_has_no_record():
    doc = two()
    assert v2.build(v2.Inputs(direction={**doc, "sceneGraphDigest": "old"}, readers=ALL)) is None
    assert v2.build(v2.Inputs(direction={**doc, "direction": {"shots": [{"scene_id": "S1"}, "x"]}}, readers=ALL)) is None


def test_a_stored_agreement_is_read_only_where_the_agreement_is_on():
    doc = {**two(), "shotAgreement": {"SH1": [{"what": "on_a_detail"}]}}
    off = build(doc, on(agree=False))
    assert shot_of(off)["state"]["camera"]["detail"] is False and off["conflicts"] == []


def test_the_owner_s_camera_stand_is_read_from_the_stored_direction(walk_camera):
    one = shot_of(build({**door_shot(), "viewpoints": {"SH1": {"stand": "z_door"}}}))
    assert one["provenance"]["camera.stand"]["source"] == v2.PERSON and one["state"]["camera"]["stand"] == "z_door"


def test_what_the_agreement_finds_is_read_from_the_words_as_a_person_edited_them():
    doc = document([told("SH1", entry="미나와 준호가 마주 서 있다.", composition="투샷.", acting=[(MINA, "."), (JUN, ".")]),
                    told("SH2", entry="문이 닫혀 있다.")], in_frame=BOTH[:1], jun_present=False)
    found = build(doc)
    assert [(c["kind"], c["class"]) for c in found["conflicts"] if c["kind"] == "person_not_there"] == [
        ("person_not_there", v2.HUMAN)]
    edit = {"kind": "edit", "shotId": "SH1", "field": "start_state", "after": "미나가 혼자 서 있다."}
    sb = board([{"shot_id": "SH1", "start_state": "미나가 혼자 서 있다.", "visual_instruction": "미나."}], edits=[edit])
    edited = build(doc, storyboard=sb)
    assert [c for c in edited["conflicts"] if c["kind"] == "person_not_there"] == []


def test_a_new_scene_inherits_nothing_from_the_shot_before():
    doc = two()
    doc["direction"]["shots"][1]["scene_id"] = "S2"
    failed = {"SH1": {"clip": {"chosenVideoKey": "c.mp4", "visualQa": [{"id": "door", "ok": False, "severity": "hard"}]}}}
    cont = shot_of(build(doc, observed=failed), "SH2")["state"]["continuity"]
    assert cont["previous"] is None and cont["previousConfirmed"] is None


def test_the_fact_gate_s_keyframe_path_is_a_named_limit():
    record = build(two(), on(fact_gate=True), storyboard=board())
    assert record["limits"] == ["fact_gate_path"] and record["complete"] is False
    assert shot_of(record)["requests"]["keyframe"]["limits"] == ["fact_gate_path"]
    assert build(two(), storyboard=board())["limits"] == []


# --- one shot that cannot be built -------------------------------------------------------------------------------------


def test_a_shot_staging_never_staged_is_unbuilt():
    doc = document([told("SH1", entry="미나가 서 있다."), told("SH9", entry="아무도 없다.")])
    record = build(doc)
    assert record["order"] == ["SH1"] and record["unbuilt"] == [{"shotId": "SH9", "reason": v2.NO_SCENE}]


def test_without_the_v2_readers_every_shot_is_unreadable(monkeypatch):
    doc = two()
    monkeypatch.setattr(sg, "_V2_READERS", {})
    record = build(doc, v2.Readers())
    assert record["order"] == [] and {u["reason"] for u in record["unbuilt"]} == {v2.UNREADABLE}


def test_a_shot_staging_has_no_entry_for_is_unbuilt_even_where_the_walk_reaches_it(monkeypatch):
    real = rc4_shot_record._staged_shot
    monkeypatch.setattr(rc4_shot_record, "_staged_shot", lambda doc, shot_id: None if shot_id == "SH1" else real(doc, shot_id))
    record = build(two())
    assert record["order"] == ["SH2"] and record["unbuilt"] == [{"shotId": "SH1", "reason": v2.NO_SCENE}]


@pytest.mark.parametrize("walked,reason", [(None, v2.NO_SCENE), ({}, v2.NO_SCENE),
                                           ({"unwalked": "loop", "sceneId": "S1"}, v2.UNWALKED)])
def test_a_shot_the_walk_does_not_reach_is_unbuilt_and_the_next_still_built(monkeypatch, walked, reason):
    real = rc3_handoff_carry.facts_for_shot
    monkeypatch.setattr(rc3_handoff_carry, "facts_for_shot",
                        lambda doc, shot_id, **kw: walked if shot_id == "SH1" else real(doc, shot_id, **kw))
    record = build(two(), v2.Readers())
    assert record["order"] == ["SH2"]
    assert record["unbuilt"] == [{"shotId": "SH1", "reason": reason, **({"detail": "loop"} if reason == v2.UNWALKED else {})}]


# --- the walk's start and end ------------------------------------------------------------------------------------------


@pytest.fixture
def extras(monkeypatch):
    """The walk gives somebody partly in the picture beyond a doorway, a thing lying, sides of a threshold, doors that are
    there only at the start or only at the end of the shot, and no room."""
    real = rc3_handoff_carry.facts_for_shot

    def facts(doc, shot_id, **kw):
        out = real(doc, shot_id, **kw)
        if not kw.get("shot_facts") or shot_id != "SH1" or not out:
            return out
        out = copy.deepcopy(out)
        start = out["shotFacts"]["start_frame"]
        start["partly_in_frame"] = [{"ref": "C_SORA", "screen": "right", "depth": "back", "shown_as": "a shoulder",
                                     "where": "beyond the yard door"}]
        start["not_in_frame"] = [{"ref": None, "where": "nowhere"}, {"ref": "C_BORA", "where": "in the yard"}]
        start["lying"] = [{"item": "I_KEY", "where": "floor"}]
        start["doors"] = [*start["doors"], {"door": "side door", "position": "open"}]
        out["camera"] = {**(out.get("camera") or {}), "zone": "z_hall"}
        out["shotFacts"]["doors_at_end_of_shot"] = [*out["shotFacts"]["doors_at_end_of_shot"],
                                                     {"door": "back door", "position": "ajar"}]
        out["sides"] = [{"name": "Mina", "clause": "inside"}, "junk"]
        out["farSide"] = [{"zone": "the yard", "door": "side door"}, "junk"]
        out["roomless"] = True
        return out

    real_walked = v2._walked

    def walked(doc, shot_id):
        began, ended, _zones, openings = real_walked(doc, shot_id)
        if shot_id != "SH1" or began is None:
            return began, ended, _zones, openings
        began = copy.deepcopy(began)
        began["characters"]["C_SORA"] = {"zone": "z_yard"}  # Sora stands in the yard, the far side of the gate
        return began, ended, {"z_yard": {"zone_id": "z_yard", "description": "the yard."},
                              "z_hall": {"zone_id": "z_hall", "description": "the hall."}}, {}

    monkeypatch.setattr(rc3_handoff_carry, "facts_for_shot", facts)
    monkeypatch.setattr(v2, "_walked", walked)


def test_the_parts_of_the_start_the_walk_gives_are_kept(extras):
    one = shot_of(build(two()))
    start = one["state"]["start"]
    assert start["partly"] == [{"who": "C_SORA", "screen": "right", "depth": "back", "shownAs": "a shoulder"}]
    assert start["notInFrame"] == [{"who": None, "where": "nowhere"}, {"who": "C_BORA", "where": "in the yard"}]
    assert start["objects"] == [{"item": "I_KEY", "where": "floor"}]
    assert one["state"]["space"]["sides"] == [{"name": "Mina", "clause": "inside"}, "junk"]
    assert one["state"]["space"]["threshold"] == [{"who": "Mina", "side": "inside", "straddle": None}]
    seen = one["state"]["visibility"]
    assert set(seen) == {MINA, JUN, "C_SORA", "C_BORA"}  # nobody without an ID
    assert seen["C_SORA"]["frame"] == v2.PARTLY and seen["C_SORA"]["fragment"] == "a shoulder"
    assert seen["C_SORA"]["throughOpening"] == "side door" and seen["C_SORA"]["throughOpeningUnresolved"] is None
    # Mina's zone is not in the scene's zones: no door, and said so (never inferred from her words)
    assert seen[MINA]["throughOpening"] is None and seen[MINA]["throughOpeningUnresolved"] == {"reason": "no_zone", "doors": []}
    assert seen["C_BORA"]["frame"] == v2.OUT and seen["C_BORA"]["face"]["start"] is None


def test_a_door_there_only_at_the_start_or_only_at_the_end_is_kept_in_its_phase(extras):
    one = shot_of(build(two()))
    doors = {d["door"]: d for d in one["state"]["space"]["doors"]}
    assert set(doors) == {"door", "side door", "back door"}
    assert "start" not in doors["back door"] and "end" not in doors["side door"]
    assert [d["door"] for d in one["state"]["end"]["doors"]] == ["door", "back door"]
    assert one["state"]["continuity"]["inherits"]["doors"] == ["door", "side door"]
    assert "space.doors.back door.width" not in one["provenance"]
    assert one["provenance"]["space.doors.side door.width"]["source"] == v2.STAGING


def test_what_somebody_holds_at_the_end_of_the_shot_is_planned_and_kept(monkeypatch):
    ended = {"characters": {MINA: {"zone": "z_door", "holding": ["I_LAMP", "I_KEY"], "present": True}, JUN: {"holding": None}}}
    monkeypatch.setattr(v2, "_walked", lambda doc, shot_id: ({"characters": {}}, ended, {}, {}))
    end = shot_of(build(two()))["state"]["end"]
    assert end["held"] == [{"item": "I_LAMP", "by": MINA, "planned": True}, {"item": "I_KEY", "by": MINA, "planned": True}]
    assert end["people"][MINA] == {"zone": "z_door", "posture": None, "facing": None, "holding": ["I_LAMP", "I_KEY"],
                                   "present": True}


def test_a_walk_that_cannot_place_the_shot_has_no_start_or_end(monkeypatch):
    doc = two()
    assert v2._walked(doc, "SH9") == (None, None, {}, {})
    began, ended, zones, openings = v2._walked(doc, "SH2")
    assert began is not None and ended is not None  # the scene's end follows its last shot
    assert zones == sg._zones(sg._scene(sg._current_graph_with(doc, "SH2")))
    assert openings == sg._openings(sg._scene(sg._current_graph_with(doc, "SH2")))
    other = {"scene": {"scene_id": "S1", "shots": [{"shot_id": "SHX"}]}}
    monkeypatch.setattr(sg, "_current_graph_with", lambda d, shot_id: other)
    assert v2._walked(doc, "SH1") == (None, None, {}, {})


def test_a_walk_shorter_than_its_scene_gives_no_end_rather_than_an_error(monkeypatch):
    doc = two()
    states, _ = sg.walk(sg._current_graph_with(doc, "SH1"))
    monkeypatch.setattr(sg, "walk", lambda graph, *a: (states[:2], []))
    scene = sg._scene(sg._current_graph_with(doc, "SH2"))
    zones, openings = sg._zones(scene), sg._openings(scene)
    assert v2._walked(doc, "SH2") == (states[1], None, zones, openings)
    monkeypatch.setattr(sg, "walk", lambda graph, *a: (states[:1], []))
    assert v2._walked(doc, "SH2") == (None, None, zones, openings)


def test_what_the_walk_changes_is_listed_person_by_person_and_door_by_door():
    began = {"characters": {MINA: {"zone": "a", "posture": "standing", "present": True}, "C_GONE": {"present": True}},
             "openingsV2": {"d1": {"position": "closed"}, "d2": None}}
    ended = {"characters": {MINA: {"zone": "b", "posture": "standing", "present": True}, "C_NEW": {"present": True}},
             "openingsV2": {"d1": {"position": "open"}, "d3": {"position": "ajar"}}}
    assert v2._changes(began, ended) == [
        {"who": "C_GONE", "what": "present", "from": True, "to": None},
        {"who": MINA, "what": "zone", "from": "a", "to": "b"},
        {"who": "C_NEW", "what": "present", "from": None, "to": True},
        {"who": "d1", "what": "door", "from": "closed", "to": "open"},
        {"who": "d3", "what": "door", "from": None, "to": "ajar"}]
    assert v2._changes(None, None) == [] and v2._changes(began, began) == []


# --- people ------------------------------------------------------------------------------------------------------------


def test_each_person_s_row_keeps_what_they_hold_and_where_the_words_moved_them():
    start = {"in_frame": [{"ref": MINA, "name": "Mina", "screen": "right", "holding": ["I_LAMP"]},
                          {"ref": JUN, "name": "Jun", "screen": "left"}]}
    followed = [{"who": MINA, "what": "moved", "from": "left"}, {"who": JUN, "what": "laid_down", "from": "C_BORA"},
                {"what": "laid_down", "from": MINA}]
    prov = {}
    rows = v2._people_rows(start, {}, followed, prov)
    assert rows[0]["holding"] == [{"item": "I_LAMP", "hand": None}] and rows[1]["holding"] == []
    assert prov[f"start.cast.{MINA}.screen"]["original"] == "left" and prov[f"start.cast.{MINA}.screen"]["source"] == v2.DIRECTION
    assert prov[f"start.cast.{JUN}.screen"] == {"source": v2.STAGING, "original": "left", "final": "left", "transforms": [],
                                                "editedByPerson": False, "derived": False}
    assert prov[f"start.cast.{MINA}.holding"]["transforms"] == ["rc4_shot_agreement.laid_down"]
    assert f"start.cast.{JUN}.holding" not in prov


def test_a_thing_laid_down_by_the_words_leaves_the_hand_in_the_record():
    one = shot_of(scene("laid_down"))
    assert one["provenance"][f"start.cast.{MINA}.holding"]["source"] == v2.DIRECTION
    assert one["state"]["start"]["cast"][0]["holding"] == []


def test_a_face_the_source_never_shows_needs_the_identity_reader():
    off = shot_of(build(two(), on(identity=False), face_hidden=frozenset({MINA})))
    assert off["state"]["visibility"][MINA]["face"]["start"] == v2.SEEN
    assert off["requests"]["keyframe"]["faceHiddenIds"] == []
    assert f"visibility.{MINA}.face" not in off["provenance"]
    one = shot_of(build(two(), face_hidden=frozenset({MINA})))
    assert one["provenance"][f"visibility.{MINA}.face"]["final"] == v2.NEVER


def test_the_visibility_of_each_person_by_frame_face_and_doorway():
    start = {"in_frame": [{"ref": MINA, "where": "inside the hall"}, {"ref": None}],
             "partly_in_frame": [{"ref": JUN, "where": "beyond the yard door", "shown_as": "a shoulder"}],
             "not_in_frame": [{"ref": "C_SORA", "where": "in the yard"}]}
    unseen = {MINA: {rc4_unseen_face.BEHIND: True}}
    clip_unseen = {MINA: {"mouth": True}, JUN: {"words": "역광"}}
    walk = {"farSide": ["junk", {"zone": None, "door": "obj_hatch"}, {"zone": "the yard", "door": "obj_gate"}]}
    zones = {"z_hall": {"description": "the hall."}, "z_yard": {"description": "the yard."}}
    characters = {MINA: {"zone": "z_hall"}, JUN: {"zone": "z_yard"}, "C_SORA": {"zone": "z_yard"}}
    seen = v2._visibility({MINA: "미나"}, start, unseen, clip_unseen, {"C_SORA"}, walk, characters, zones, "z_hall",
                           [{"door": "obj_gate", "start": {"state": "ajar"}}, {"door": "obj_hatch", "end": {"state": "open"}}])
    assert list(seen) == [MINA, JUN, "C_SORA"]
    assert seen[MINA] == {"name": "미나", "frame": v2.IN, "fragment": None, "throughOpening": None,
                          "throughOpeningUnresolved": None, "throughOpeningStatus": "not_through",
                          "face": {"start": v2.BEHIND, "clip": v2.EYES_HIDDEN, "words": None}}
    assert seen[JUN]["face"] == {"start": v2.SEEN, "clip": v2.HIDDEN, "words": "역광"} and seen[JUN]["name"] == JUN
    assert seen[JUN]["throughOpening"] == "obj_gate" and seen[JUN]["frame"] == v2.PARTLY
    assert seen["C_SORA"]["face"] == {"start": None, "clip": None, "words": None}
    assert v2._visibility({}, start, {}, {}, {JUN}, {})[JUN]["face"]["start"] == v2.NEVER
    assert v2._visibility({}, start, {}, {}, set(), {})[JUN]["throughOpening"] is None
    assert v2._visibility({}, start, {}, {}, set(), {})[JUN]["throughOpeningUnresolved"] is None  # no far side: no question
    assert [p["throughOpeningStatus"] for p in seen.values()] == ["not_through", "through", "not_through"]
    assert {p["throughOpeningStatus"] for p in v2._visibility({}, start, {}, {}, set(), {}).values()} == {"not_asked"}


# --- L453: who is seen through a doorway, by zone ID (never by words) ------------------------------------------------


HALLS = {"z_hall": {"description": "hall."}, "z_hallway": {"description": "hallway."},
         "z_corridor": {"description": "the narrow corridor."}, "z_room": {"description": "the room."}}


OPEN = [{"door": "obj_door", "start": {"state": "open"}}]


def test_a_far_side_named_hall_never_takes_somebody_in_the_hallway():
    """The defect: ``"hall" in "standing in the hallway"`` was true. Now the person's zone ID decides."""
    far = [{"zone": "hall", "door": "obj_door"}]
    assert v2._beyond_door("z_hallway", far, HALLS) == (None, None)
    assert v2._beyond_door("z_hall", far, HALLS) == ("obj_door", None)
    start = {"in_frame": [{"ref": JUN, "where": "standing in the hallway, beside the hall door"}]}
    seen = v2._visibility({}, start, {}, {}, set(), {"farSide": far}, {JUN: {"zone": "z_hallway"}}, HALLS, "z_room", OPEN)
    assert seen[JUN]["throughOpening"] is None and seen[JUN]["throughOpeningUnresolved"] is None


def test_the_words_about_a_person_never_decide_the_door_their_zone_does():
    """The other half of the defect: words that say the zone another way ("A narrow corridor", the carry's
    ``_carry_mid`` lower-cases and drops the article) missed it. The words are not read at all now: an article, a
    capital letter or a different clause gives the same answer, the one the zone ID gives."""
    far = [{"zone": "the narrow corridor", "door": "obj_door"}]
    for words in ("A narrow corridor", "in the narrow corridor", "THE NARROW CORRIDOR.", "", None):
        start = {"in_frame": [{"ref": JUN, "where": words}]}
        seen = v2._visibility({}, start, {}, {}, set(), {"farSide": far}, {JUN: {"zone": "z_corridor"}}, HALLS, "z_room", OPEN)
        assert seen[JUN]["throughOpening"] == "obj_door", words
    # and words that name the far side do not put somebody there whose zone is elsewhere
    start = {"in_frame": [{"ref": MINA, "where": "looking across the door from the narrow corridor"}]}
    seen = v2._visibility({}, start, {}, {}, set(), {"farSide": far}, {MINA: {"zone": "z_room"}}, HALLS, "z_hall", OPEN)
    assert seen[MINA]["throughOpening"] is None and seen[MINA]["throughOpeningUnresolved"] is None


def test_two_zones_with_one_description_are_never_told_apart_by_choice():
    zones = {**HALLS, "z_corridor_2": {"description": "the narrow corridor"}}  # the same words, without the period
    far = [{"zone": "the narrow corridor", "door": "obj_door"}]
    for who in ("z_corridor", "z_corridor_2"):
        assert v2._beyond_door(who, far, zones) == (
            None, {"reason": "shared_description", "doors": ["obj_door"], "zones": ["z_corridor", "z_corridor_2"]})
    assert v2._beyond_door("z_room", far, zones) == (None, None)  # a zone with its own words is still answered


def test_a_zone_beyond_two_doors_names_both_and_chooses_neither():
    far = [{"zone": "the narrow corridor", "door": "obj_front"}, {"zone": "the narrow corridor", "door": "obj_back"},
           {"zone": "the narrow corridor", "door": "obj_front"}]
    assert v2._beyond_door("z_corridor", far, HALLS) == (None, {"reason": "several_doors", "doors": ["obj_back", "obj_front"]})
    assert v2._beyond_door("z_corridor", far[:1] + far[2:], HALLS) == ("obj_front", None)  # one door, said twice


def test_a_missing_zone_or_description_stays_missing():
    far = [{"zone": "the narrow corridor", "door": "obj_door"}]
    for zone in (None, "", "z_nowhere", 7):  # no zone, an empty one, a zone the scene does not have, not an ID
        assert v2._beyond_door(zone, far, HALLS) == (None, {"reason": "no_zone", "doors": []}), zone
    undescribed = {**HALLS, "z_dark": {"description": "  "}, "z_bare": {}}
    # an undescribed zone beside an undescribed far side: which zone that was is not known
    assert v2._beyond_door("z_dark", [*far, {"zone": None, "door": "obj_hatch"}, {"zone": None, "door": "obj_trap"}],
                               undescribed) == (None, {"reason": "undescribed_zone", "doors": ["obj_hatch", "obj_trap"]})
    assert v2._beyond_door("z_bare", far, undescribed) == (None, None)  # no undescribed far side: not beyond
    # a described zone is never the undescribed far side
    assert v2._beyond_door("z_corridor", [{"zone": None, "door": "obj_hatch"}], undescribed) == (None, None)
    # no far side at all, or only entries without a door: nothing to answer
    assert v2._beyond_door(None, [], HALLS) == (None, None)
    assert v2._beyond_door("z_corridor", ["junk", {"zone": "the narrow corridor", "door": ""}], HALLS) == (None, None)


# --- review M2: a far side says where somebody is; being seen through its door also takes the camera and the door ------

FRONT = [{"zone": "the narrow corridor", "door": "obj_front"}]


def _seen(person, camera, far=FRONT, zones=HALLS, **states):
    return v2._through_opening(person, camera, far, zones, states or {"obj_front": "open"})


def test_somebody_beyond_an_open_door_is_seen_through_it_from_inside_and_the_other_way_round():
    for state in ("open", "ajar"):
        assert _seen("z_corridor", "z_room", obj_front=state) == ("obj_front", None)
        assert _seen("z_room", "z_corridor", obj_front=state) == ("obj_front", None)  # the camera stands outside


def test_nobody_is_seen_through_a_door_from_their_own_side_of_it():
    assert _seen("z_corridor", "z_corridor") == (None, None)  # both in the corridor (demo S03_SH01)
    assert _seen("z_room", "z_room") == (None, None)
    assert _seen("z_room", "z_hall") == (None, None)  # both inside, in two zones
    far = [*FRONT, {"zone": "hall", "door": "obj_front"}]
    assert _seen("z_corridor", "z_hall", far) == (None, None)  # both beyond the same door


def test_nobody_is_seen_through_a_closed_door():
    assert _seen("z_corridor", "z_room", obj_front="closed") == (None, None)
    assert _seen("z_corridor", None, obj_front="closed") == (None, None)  # wherever the camera is (step6 S03_SH01)
    two_ways = [*FRONT, {"zone": "the narrow corridor", "door": "obj_back"}]
    assert _seen("z_corridor", "z_room", two_ways, obj_front="closed", obj_back="open") == ("obj_back", None)


def test_what_the_walk_does_not_say_is_said_never_guessed():
    for camera in (None, "", "z_nowhere", 7):
        assert _seen("z_corridor", camera) == (None, {"reason": "no_camera_zone", "doors": ["obj_front"]}), camera
    assert _seen("z_corridor", "z_room", obj_other="open") == (None, {"reason": "door_state_unknown", "doors": ["obj_front"]})
    assert _seen(None, "z_room") == (None, {"reason": "no_zone", "doors": []})
    both = [*FRONT, {"zone": "hall", "door": "obj_back"}]
    assert _seen("z_corridor", "z_hall", both, obj_front="open", obj_back="open") == (
        None, {"reason": "several_doors", "doors": ["obj_back", "obj_front"]})  # out of one door and in at the other
    twice = [*FRONT, {"zone": "the narrow corridor", "door": "obj_back"}]
    assert _seen("z_room", "z_corridor", twice, obj_front="open", obj_back="open") == (
        None, {"reason": "several_doors", "doors": ["obj_back", "obj_front"]})  # the camera's own zone has two


def test_far_sides_that_are_no_entries_or_name_no_door_ask_nothing():
    assert _seen("z_corridor", None, ["junk", {"zone": "the narrow corridor", "door": ""}]) == (None, None)
    assert _seen(None, None, []) == (None, None)


def test_somebody_out_of_the_frame_is_seen_through_no_door():
    start = {"not_in_frame": [{"ref": JUN}], "partly_in_frame": [{"ref": MINA}]}
    people = {JUN: {"zone": "z_corridor"}, MINA: {"zone": "z_corridor"}}
    doors = [{"door": "obj_front", "start": {"state": "open"}}, {"door": "obj_late", "end": {"state": "open"}}]
    seen = v2._visibility({}, start, {}, {}, set(), {"farSide": FRONT}, people, HALLS, "z_room", doors)
    assert (seen[JUN]["throughOpening"], seen[JUN]["throughOpeningUnresolved"]) == (None, None)
    assert seen[MINA]["throughOpening"] == "obj_front"  # partly in the frame is in it



def test_faces_from_behind_and_hidden_reach_both_requests():
    record = scene("faces")
    assert shot_of(record)["state"]["visibility"][JUN]["face"]["start"] == v2.BEHIND
    assert shot_of(record)["requests"]["keyframe"]["faces"][JUN] == v2.BEHIND
    assert shot_of(record)["requests"]["clip"]["faces"][JUN] == v2.BEHIND
    assert shot_of(record, "SH2")["state"]["visibility"][JUN]["face"]["start"] == v2.HIDDEN
    assert shot_of(record, "SH2")["requests"]["clip"]["faces"][JUN] == v2.HIDDEN


# --- groups ------------------------------------------------------------------------------------------------------------


def test_a_group_in_each_other_s_arms_is_an_embrace_and_its_source_is_the_words():
    one = shot_of(scene("embrace_group"))
    group = one["state"]["composition"]["groups"][0]
    assert group["relation"] == "embrace" and group["ambiguous"] is False and one["state"]["start"]["contact"] == "embrace"
    assert one["provenance"]["composition.groups"]["final"] == ["center"]
    plain_group = shot_of(build(two("미디엄 샷. 화면 중앙에 두 사람이 마주 선다.")))
    assert plain_group["state"]["composition"]["groups"][0]["relation"] is None
    assert plain_group["state"]["start"]["contact"] is None
    assert "composition.groups" not in shot_of(build(two()))["provenance"]


def test_a_group_phrase_for_more_people_than_are_in_the_picture_is_ambiguous(monkeypatch):
    said = {MINA: {"group": True, "screen": "center"}, JUN: {"group": True}, "C_SORA": {"group": True}, "C_BORA": {}}
    monkeypatch.setattr(v2.rc4_shot_agreement, "placed", lambda shot, people: said)
    cast = [{"who": MINA, "screen": "right"}, {"who": JUN, "screen": "left"}]
    group = v2._groups({}, {}, cast)[0]
    assert group["members"] == [JUN, MINA] and group["ambiguous"] is True and group["screen"] == "center"
    assert v2._groups({}, {}, cast[:1]) == []


def test_a_group_at_one_side_holds_the_centre_and_that_side_only():
    assert v2._group_fits({"screen": "right", "order": [{"screen": "right"}, {"screen": "center"}]}) is True
    assert v2._group_fits({"screen": "right", "order": [{"screen": "right"}, {"screen": "left"}]}) is False
    assert v2._group_fits({"screen": None, "order": [{"screen": "left"}]}) is True


# --- doors -------------------------------------------------------------------------------------------------------------


def test_a_door_is_matched_to_its_design_by_name_and_drawn_at_its_own_angle():
    place = {"openings": ["junk", {"openingId": "w1", "label": "window", "ajarAngle": 5.0},
                         {"openingId": "d1", "label": "door", "hinge": "left", "ajarAngle": 30.0}, {"openingId": "n1"}]}
    plan = {"ok": True, "doors": {"d1": "ajar", "zz": "open"}}
    start = [{"door": "Front Door", "position": "ajar"}, {"door": "side", "position": None}]
    doors = v2._doors(start, [{"door": "Front Door", "position": "open"}], True, place, plan, keyframe_half=True)
    front, side = doors
    assert front["design"]["openingId"] == "d1" and front["planned"] == {"state": "ajar", "angle": 30.0}
    assert front["start"]["width"] == {v2.STAGING: "narrow", v2.DIRECTION: "half"} and front["sent"]["keyframe"] == ["half"]
    assert front["end"]["width"] == {v2.STAGING: "open"} and front["end"]["agreed"] is True
    assert "design" not in side and side["start"]["state"] == "closed"
    exact = v2._doors([{"door": "window", "position": "closed"}], [], False, place, None)
    assert exact[0]["design"]["openingId"] == "w1" and "planned" not in exact[0]


def test_a_planned_door_the_words_have_half_open_is_half_only_where_the_place_can_open_it(monkeypatch):
    doc = two(entry="반쯤 열린 문 앞에 미나와 준호가 서 있다.", door="ajar")
    hingeless = {**PLACE, "openings": [{k: v for k, v in PLACE["openings"][0].items() if k not in ("hinge", "ajarAngle")}]}
    record = build(doc, WORLD, places={"BG:L_HALL": hingeless}, plan_for=plan_for)
    assert shot_of(record)["state"]["space"]["doors"][0]["sent"]["keyframe"] == ["narrow"]


def test_a_plan_that_failed_is_said_with_its_reason():
    record = build(two(), WORLD, places={"BG:L_HALL": PLACE}, plan_for=lambda *a: {"ok": False, "reason": "no room"})
    keyframe = shot_of(record)["requests"]["keyframe"]
    assert keyframe["plan"] == {"ok": False, "reason": "no room"} and keyframe["camera"] is None


# --- the keyframe's own steps ------------------------------------------------------------------------------------------


def test_the_storyboard_frame_gets_the_direction_s_places_only_with_the_place_plan():
    sb = board([{"shot_id": "SH1", "start_state": "미나와 준호가 마주 서 있다.", "asset_ids": ["CHAR:C_MINA"]}])
    assert shot_of(build(two(), storyboard=sb))["assets"] == ["CHAR:C_MINA", "BG:L_HALL"]
    off = shot_of(build(two(), on(place_plan=False), storyboard=sb))
    assert off["assets"] == ["CHAR:C_MINA"] and off["state"]["space"]["places"] == []


def test_whoever_comes_in_later_is_left_out_of_the_first_frame_only_with_the_story_in_clips():
    one = shot_of(scene("later_entry"))
    assert one["requests"]["keyframe"]["notYet"] == {"people": [JUN], "items": [], "names": ["Jun"]}
    assert one["requests"]["clip"]["acting"] == ["문을 열고 들어온다."]
    doc, _ = scene_later_entry()
    off = shot_of(build(doc, on(story_in_clips=False)))
    assert off["requests"]["keyframe"]["notYet"] == {"people": [], "items": [], "names": []}


def test_a_hand_held_thing_the_words_never_name_is_left_out_only_with_the_place_plan():
    doc = agreement.holding("미나가 문 앞에 서 있다.")
    one = shot_of(v2.build(v2.Inputs(direction=doc, readers=ALL, said_names=agreement.KO)))
    assert one["requests"]["keyframe"]["unnamedLeftOut"] == ["I_LAMP"] and one["requests"]["keyframe"]["props"] == []
    off = shot_of(v2.build(v2.Inputs(direction=doc, readers=on(place_plan=False), said_names=agreement.KO)))
    assert off["requests"]["keyframe"]["unnamedLeftOut"] == []
    assert off["requests"]["keyframe"]["props"] == [{"item": "I_LAMP", "heldBy": MINA}]


def test_a_thing_taken_out_during_the_shot_is_not_in_the_first_frame_yet():
    doc = agreement.holding("미나가 문 앞에 서 있다.")
    doc["direction"]["shots"][0]["acting"] = [{"actor_ref": MINA, "instruction": "가방에서 놋쇠 랜턴을 꺼내 든다."}]
    one = shot_of(v2.build(v2.Inputs(direction=doc, readers=ALL, said_names=agreement.KO)))
    assert one["requests"]["keyframe"]["notYet"] == {"people": [], "items": ["I_LAMP"], "names": ["a brass lantern"]}


def test_the_shot_s_main_expression_is_drawn_only_with_the_place_plan():
    performances = [{"entity_id": MINA, "start_nuance": "fear.dread", "nuance": "anger.open", "intensity": 2, "gaze": JUN},
                    {"entity_id": JUN, "start_nuance": "smile.warm", "nuance": "smile.warm", "intensity": 2, "gaze": MINA}]
    record = build(two(performances=performances), on(place_plan=False))
    drawn = {p["who"]: p["expression"] for p in shot_of(record)["requests"]["keyframe"]["people"]}
    assert drawn[MINA] == "fear.dread" and [c for c in record["conflicts"] if c["kind"] == "first_frame_expression"] == []


def acting_of(record):
    return {p["who"]: p["acting"] for p in shot_of(record)["requests"]["keyframe"]["people"]}


def test_the_performance_block_is_sent_only_beside_staging_and_with_the_performance_reader():
    doc = two(performances=PERFORMANCES)
    assert acting_of(build(doc))[MINA].startswith("clearly eyes wide")
    assert acting_of(build(doc, on(scene_graph=False))) == {MINA: None, JUN: None}
    assert acting_of(build(doc, on(performance=False))) == {MINA: None, JUN: None}


def test_without_the_consistency_reader_the_performance_is_read_from_staging():
    assert acting_of(build(two(performances=PERFORMANCES), on(consistency=False)))[MINA].startswith("clearly eyes wide")


@pytest.mark.parametrize("switches", [ALL, on(consistency=False), on(handoff=False)])
def test_a_face_never_shown_has_no_expression_only_under_the_hidden_face_rules(switches):
    hidden = frozenset({MINA})
    doc = two(performances=PERFORMANCES)
    assert acting_of(build(doc, switches, face_hidden=hidden))[MINA].startswith("face not shown")
    assert acting_of(build(doc, on(switches, hidden_face_rules=False), face_hidden=hidden))[MINA].startswith("clearly eyes")


def test_approved_acting_replaces_the_stock_cues_only_with_the_story_in_clips():
    doc = document([told("SH1", entry="미나와 준호가 마주 서 있다.", composition="미디엄 샷.", assets=("BG:L_HALL",),
                         acting=[(MINA, "미나가 활짝 웃으며 손을 흔든다."), (JUN, "준호가 고개를 숙인다.")]),
                    told("SH2", entry="문.")], performances=PERFORMANCES)
    assert acting_of(build(doc))[MINA] == "dread; looking at Jun"
    assert acting_of(build(doc, on(story_in_clips=False)))[MINA].startswith("clearly eyes wide")


def test_the_place_plan_gets_the_hand_off_facts_the_worker_gives_it():
    def spy(readers):
        seen = []
        build(two(performances=PERFORMANCES), on(readers, world_model=True), places={"BG:L_HALL": PLACE},
              plan_for=lambda place, doc, shot_id, carry: seen.append(carry) or {"ok": False})
        return seen[0]

    assert "performance" in spy(ALL)  # CD-109: the consistency facts with the performance
    assert spy(on(handoff=False)) is None
    assert spy(on(consistency=False)) is not None and "performance" not in spy(on(consistency=False))
    assert spy(ALL)["partners"] is not None  # the keyframe's read: its partners too


# --- the camera --------------------------------------------------------------------------------------------------------


STAGED = {"shot_id": "SH1", "camera": {"size": "MS", "angle": "eye", "move": "push", "toward": MINA}}
WALK = {"camera": {"zone": "z_door", "opening": "obj_door"}}


def camera(staged=STAGED, walk=WALK, stand=None, owner=None, followed=(), plan=None):
    prov = {}
    out = v2._camera(staged, walk, stand, owner or {}, {"composition": "미디엄 샷."}, plan, list(followed), "SH1", prov)
    return out, prov


def test_the_camera_s_stand_says_whose_it_is():
    out, prov = camera(owner={"SH1": {"stand": "z_door"}}, stand={"side": "in"})
    assert prov["camera.stand"] == {"source": v2.PERSON, "original": "z_door", "final": "z_door",
                                    "transforms": ["rc3_camera_side.with_stands"], "editedByPerson": False, "derived": False}
    out, prov = camera(stand={"side": "out"})
    assert out["doorSide"] == "out" and out["door"] == "obj_door"
    assert prov["camera.stand"] == {"source": v2.DIRECTION, "original": "z_door", "final": "z_door",
                                    "transforms": ["rc3_camera_side.with_stands"], "editedByPerson": False, "derived": True,
                                    "parsedBy": "rc3_camera_side"}
    out, prov = camera()
    assert prov["camera.stand"] == {"source": v2.WALKER, "original": "z_door", "final": "z_door", "transforms": [],
                                    "editedByPerson": False, "derived": True}
    out, prov = camera(walk={})
    assert out["stand"] is None and "camera.stand" not in prov


def test_a_close_up_on_a_detail_is_the_words_and_said_so():
    out, prov = camera(staged={**STAGED, "camera": {**STAGED["camera"], "detail": True, "both": 1}})
    assert out["detail"] is True and out["bothSides"] is True
    assert prov["camera.detail"]["transforms"] == ["rc4_shot_agreement.on_a_detail"] and prov["camera.detail"]["original"] is False
    out, prov = camera()
    assert out["detail"] is False and "camera.detail" not in prov
    out, prov = camera(followed=[{"what": "moved"}, {"what": "on_a_detail"}])
    assert out["detail"] is True and "camera.detail" not in prov
    assert shot_of(scene("detail"))["provenance"]["camera.detail"]["source"] == v2.DIRECTION


@pytest.fixture
def walk_camera(monkeypatch):
    """The words' stand is read through the world model's door zones; the walk stands the camera inside unless a stand
    is declared (as ``tests/test_rc4_shot_record.py`` does)."""
    monkeypatch.setattr(wm, "shot_inputs", lambda doc, shot_id, *a: DOOR_INPUTS)
    real = rc3_handoff_carry.facts_for_shot

    def facts(doc, shot_id, **kw):
        out = real(doc, shot_id, **kw)
        zone = ((doc.get(rc3_camera_side.STANDS) or {}).get(shot_id) or {}).get("stand") or "z_door"
        zone = (sg.viewpoint_stands(doc) or {}).get(shot_id, zone)
        return {**out, "camera": {"zone": zone, "opening": "obj_door"}} if out else out

    monkeypatch.setattr(rc3_handoff_carry, "facts_for_shot", facts)


def door_shot(camera_words="복도 쪽 눈높이에 카메라를 고정한다."):
    return document([told("SH1", entry="문이 열려 있고 미나와 준호가 마주 서 있다.", composition="투샷.",
                          camera_movement=camera_words), told("SH2", entry="문이 열려 있다.")], door="open")


def test_the_words_stand_the_camera_only_with_the_place_plan(walk_camera):
    one = shot_of(build(door_shot()))
    assert one["state"]["camera"]["stand"] == "ext_z_door" and one["state"]["camera"]["doorSide"] == "out"
    assert one["provenance"]["camera.stand"]["source"] == v2.DIRECTION
    off = shot_of(build(door_shot(), on(place_plan=False)))
    assert off["state"]["camera"]["stand"] == "z_door" and off["provenance"]["camera.stand"]["source"] == v2.WALKER


# --- conflicts ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("composition,movement,size_class", [
    ("와이드 롱 샷.", "", v2.PARSER), ("롱 샷.", "", v2.TRUE_CONFLICT), ("롱 샷.", "와이드하게 잡는다.", v2.PARSER)])
def test_a_size_read_from_words_that_name_two_sizes_is_the_reading_s(composition, movement, size_class):
    doc = two(composition)
    doc["direction"]["shots"][0]["camera_movement"] = movement
    sizes = [c for c in build(doc)["conflicts"] if c["kind"] == "framing_size"]
    assert [c["class"] for c in sizes] == [size_class] and sizes[0]["sent"] == "both" and sizes[0]["staging"] == "MS"


def test_an_angle_is_never_the_reading_s_even_beside_two_sizes():
    record = scene("framing")
    classes = {c["kind"]: c["class"] for c in record["conflicts"]}
    assert classes["framing_size"] == v2.PARSER and classes["framing_angle"] == v2.TRUE_CONFLICT
    assert [c["kind"] for c in build(two())["conflicts"] if c["kind"].startswith("framing")] == []


def test_two_sizes_are_two_size_words_in_one_phrase():
    assert v2._two_sizes("와이드 미디엄 샷") is True and v2._two_sizes("클로즈 미디엄") is True
    assert v2._two_sizes("풀 미디엄") is True and v2._two_sizes("익스트림 클로즈") is True
    assert v2._two_sizes("미디엄 샷") is False and v2._two_sizes("") is False


def bare(cast=(), groups=(), doors=(), visibility=None, faces=None, people=(), cont=None):
    return {"state": {"camera": {"size": "MS", "angle": "eye", "words": {"size": None, "angle": None}},
                      "composition": {"groups": list(groups)}, "start": {"cast": list(cast)},
                      "space": {"doors": list(doors), "namedNotShown": []}, "visibility": visibility or {},
                      "continuity": cont or {}},
            "requests": {"keyframe": {"faces": faces or {}, "people": list(people)}}}


def conflicts(record, followed=(), said=None, findings=(), edited=()):
    return v2._conflicts("SH1", {}, record, list(followed), said or {}, list(findings), list(edited))


def test_a_side_the_words_give_one_person_and_staging_another_is_a_conflict_unless_settled():
    record = bare(cast=[{"who": MINA, "screen": "left"}])
    assert conflicts(record, said={MINA: {"screen": "center"}}) == [
        {"shotId": "SH1", "kind": "position", "class": v2.TRUE_CONFLICT, "who": MINA, "staging": "left", "words": "center",
         "sent": "both"}]
    assert conflicts(record, said={MINA: {"screen": "left"}}) == []
    assert conflicts(record, said={MINA: {"screen": "center", "group": True}}) == []
    assert conflicts(record, said={MINA: {"depth": "near"}}) == []
    assert conflicts(record, said={JUN: {"screen": "center"}}) == []
    grouped = bare(cast=[{"who": MINA, "screen": "left"}], groups=[{"members": [MINA], "screen": "center", "order": [],
                                                                    "ambiguous": False}])
    assert [c["kind"] for c in conflicts(grouped, said={MINA: {"screen": "right"}})] == ["group_position"]
    moved = [c["kind"] for c in conflicts(record, followed=[{"who": MINA, "what": "moved"}], said={MINA: {"screen": "center"}})]
    assert moved == ["position"]  # the move itself, derived: no second, open conflict
    others = [{"who": JUN, "what": "moved"}, {"who": MINA, "what": "laid_down"}]
    kept = conflicts(record, followed=others, said={MINA: {"screen": "center"}})
    assert [(c["kind"], c["class"]) for c in kept] == [("position", v2.DERIVED), ("holding", v2.DERIVED),
                                                       ("position", v2.TRUE_CONFLICT)]


@pytest.mark.parametrize("code,edited,cls", [
    ("START_STATE", ["entry_state"], v2.NONE), ("start_state", ["composition"], v2.HUMAN),
    ("person_not_there", ["composition"], v2.NONE), ("person_not_there", ["entry_state"], v2.HUMAN),
    ("other", ["entry_state", "composition"], v2.HUMAN), (None, [], v2.HUMAN)])
def test_a_finding_a_person_s_edit_settled_needs_nobody(code, edited, cls):
    found = conflicts(bare(), findings=[{"shotId": "SH1", "code": code, "who": MINA}], edited=edited)
    assert found == [{"shotId": "SH1", "kind": str(code or "").lower(), "class": cls, "who": MINA,
                      **({"resolvedBy": v2.PERSON} if cls == v2.NONE else {})}]


# --- dialogue, clip and continuity -------------------------------------------------------------------------------------


def test_a_line_without_a_speaker_is_nobody_s_and_two_speakers_share_no_delivery():
    lines = shot_of(scene("dialogue"), "SH2")["state"]["audio"]["lines"]
    assert [(r["beat"], r["speaker"], r["onScreen"], r["deliveryShared"]) for r in lines] == [
        ("B3", JUN, True, False), ("B4", None, None, False)]


def test_two_lines_without_a_speaker_share_nobody_s_delivery():
    """Review L2: "no speaker" was counted as one speaker with two lines."""
    beats = {b: {"kind": "dialogue", "actor_refs": refs} for b, refs in
             (("B1", []), ("B2", [None]), ("B3", [MINA]), ("B4", [MINA]), ("B5", [JUN]))}
    rows = v2._lines({"primary_beat_ids": list(beats)}, {}, beats, {MINA, JUN})
    assert [(r["speaker"], r["deliveryShared"]) for r in rows] == [
        (None, False), (None, False), (MINA, True), (MINA, True), (JUN, False)]


def test_the_clip_is_asked_for_with_the_written_acting_only():
    doc = document([told("SH1", entry="미나가 서 있다.", acting=[(MINA, "웃는다.")]), told("SH2", entry="문.")])
    doc["direction"]["shots"][0]["acting"].append("not an action")
    assert shot_of(build(doc))["requests"]["clip"]["acting"] == ["웃는다."]


def test_only_a_hard_or_critical_failure_leaves_what_was_carried_unconfirmed():
    doc = document([told("SH1", entry="미나가 문을 닫는다.", assets=("BG:L_HALL",)), told("SH2", entry="문이 닫혀 있다.")],
                   door="open", events=[ev("close", MINA, target="obj_door", to="closed")])

    def second(severity):
        seen = {"SH1": {"clip": {"chosenVideoKey": "c.mp4", "visualQa": [{"id": "door", "ok": False, "severity": severity}]}}}
        return build(doc, observed=seen)

    soft = shot_of(second("soft"), "SH2")["state"]["continuity"]
    assert soft["previousConfirmed"] is True and soft["previousUnconfirmed"] == []
    hard = second("critical")
    assert shot_of(hard, "SH2")["state"]["continuity"]["previousUnconfirmed"][0]["severity"] == "critical"
    assert ("SH2", "carried_unconfirmed") in [(c["shotId"], c["kind"]) for c in hard["conflicts"]]


def test_a_failure_on_a_shot_that_changed_nothing_leaves_nothing_unconfirmed():
    seen = {"SH1": {"clip": {"chosenVideoKey": "c.mp4", "visualQa": [{"id": "x", "ok": False, "severity": "hard"}]}}}
    record = build(two(), observed=seen)
    cont = shot_of(record, "SH2")["state"]["continuity"]
    assert cont["previousConfirmed"] is False and cont["previousUnconfirmed"] == []
    assert [c for c in record["conflicts"] if c["kind"] == "carried_unconfirmed"] == []


def test_a_check_s_items_are_read_in_each_shape_they_come_in():
    assert v2._qa({"items": [{"key": "k", "passed": False, "text": "t"}, 3, {"id": "i", "answer": "yes"},
                             {"id": "j", "verdict": "Fail"}, {"id": "n"}]}) == [
        {"id": "k", "ok": False, "severity": None, "question": "t"}, {"id": "i", "ok": True, "severity": None, "question": None},
        {"id": "j", "ok": False, "severity": None, "question": None}, {"id": "n", "ok": None, "severity": None, "question": None}]
    assert v2._qa(None) == [] and v2._qa([{"id": "v", "verdict": "PASSED", "ok": None}]) == [
        {"id": "v", "ok": True, "severity": None, "question": None}]


# --- the stored vocabulary ---------------------------------------------------------------------------------------------


def test_the_stored_vocabulary_is_fixed():
    """What is stored is read later by other code and by people: its words never drift."""
    assert (v2.SCHEMA, v2.BUILDER, v2.AUTHORITY) == ("rc4.shot_record.v2", "2.4.0", "shadow")
    assert (v2.DIRECTION, v2.STAGING, v2.STEP3, v2.PLACE_PLAN, v2.WALKER, v2.SERVER, v2.PERSON, v2.RESULT, v2.SCRIPT) == (
        "direction", "staging", "step3", "place_plan", "walker", "server", "person", "result", "script")
    assert v2.CLASSES == ("TRUE_CONFLICT", "COMPLEMENTARY_INFORMATION", "PARSER_OR_INTERPRETATION_ERROR", "TEMPORAL_MISMATCH",
                          "DIFFERENT_SCOPE", "SERVER_OVERRIDE_OR_DERIVED_DIFFERENCE", "UNRESOLVED_REQUIRES_HUMAN",
                          "NO_MEANINGFUL_DIFFERENCE")
    assert (v2.SEEN, v2.HIDDEN, v2.EYES_HIDDEN, v2.BEHIND, v2.FACE_OUT, v2.NEVER) == (
        "seen", "hidden", "eyes_hidden_mouth_seen", "from_behind", "face_out_of_frame", "never_shown")
    assert (v2.IN, v2.PARTLY, v2.OUT) == ("in_frame", "partly_in_frame", "out_of_frame")
    assert v2.OPENING_STATES == (v2.THROUGH, v2.NOT_THROUGH, v2.UNRESOLVED, v2.NOT_ASKED) == (
        "through", "not_through", "unresolved", "not_asked")
    assert (v2.NO_WORDS, v2.NO_SCENE, v2.UNWALKED, v2.UNREADABLE) == ("no_words", "no_scene", "unwalked", "unreadable")


def test_the_switches_and_inputs_start_off_and_empty_and_never_change():
    assert set(v2.Readers().as_dict().values()) == {False} and len(v2.Readers().as_dict()) == 17
    with pytest.raises(AttributeError):
        v2.Readers().agree = True  # frozen: the record is what the workers saw
    inputs = v2.Inputs(direction={})
    assert (inputs.storyboard, inputs.storyboard_id, inputs.script, inputs.plan_for) == (None, None, None, None)
    assert (inputs.said_names, inputs.face_hidden, inputs.places, inputs.observed) == ({}, frozenset(), {}, {})
    assert v2.from_v1({"schema": rc4_shot_record.SCHEMA})["schema"] == "rc4.shot_record.v1"


def test_a_provenance_entry_s_original_is_its_final_unless_given():
    prov = {}
    v2._set({}, prov, "a", 3, v2.STAGING)
    v2._set({}, prov, "b", 3, v2.STAGING, original=1, transforms=["t"], person=True, derived=True, parsed="p")
    assert prov == {"a": {"source": "staging", "original": 3, "final": 3, "transforms": [], "editedByPerson": False,
                          "derived": False},
                    "b": {"source": "staging", "original": 1, "final": 3, "transforms": ["t"], "editedByPerson": True,
                          "derived": True, "parsedBy": "p"}}


def test_a_group_is_ordered_left_to_right_then_by_id(monkeypatch):
    said = {k: {"group": True, "screen": "center"} for k in ("C_A", "C_M", "C_Z")}
    monkeypatch.setattr(v2.rc4_shot_agreement, "placed", lambda shot, people: said)
    cast = [{"who": "C_A", "screen": "right"}, {"who": "C_Z", "screen": "left"}, {"who": "C_M", "screen": "center"}]
    assert v2._groups({}, {}, cast)[0]["members"] == ["C_Z", "C_M", "C_A"]


def test_a_half_open_door_is_said_narrow_to_the_keyframe_unless_its_text_is_compiled():
    door = v2._doors([{"door": "door", "position": "ajar"}], [], True, None, None)[0]
    assert door["sent"] == {"keyframe": ["narrow"], "clip": ["half", "narrow"]}


def test_the_fields_a_person_s_edit_replaced_are_named_one_by_one():
    fields = ("entry_state", "composition", "focus", "exit_state", "camera_movement", "acting")
    before = {"direction": {"shots": [{"shot_id": "SH1", **dict.fromkeys(fields, "a")}]}}
    for f in fields:
        after = {"direction": {"shots": [{"shot_id": "SH1", **dict.fromkeys(fields, "a"), f: "b"}]}}
        assert v2._edited_fields(before, after, "SH1") == [f]
    assert v2._edited_fields(before, None, "SH1") == list(fields)


def test_a_staged_camera_move_and_the_walk_s_posture_and_facing_are_kept():
    out, prov = camera()
    assert (out["move"], out["toward"], out["size"], out["angle"]) == ("push", MINA, "MS", "eye")
    assert prov["camera.move"]["final"] == "push"
    began = {"characters": {MINA: {"posture": "standing", "facing": "door", "holding": []}}}
    ended = {"characters": {MINA: {"posture": "sitting", "facing": "window", "holding": ["I_KEY"]}}}
    assert [(c["what"], c["to"]) for c in v2._changes(began, ended)] == [
        ("posture", "sitting"), ("facing", "window"), ("holding", ["I_KEY"])]


# --- mutation round 3: the keys no invented scene fed --------------------------------------------------------------------


def test_the_walk_s_start_is_the_shot_s_whole_cast_not_the_keyframe_s():
    """The record's start is the walk's (``first_frame=False``): a close-up toward Mina still has Jun at its start; only the
    keyframe's own spec keeps the subject alone."""
    doc = document([told("SH1", entry="미나와 준호가 마주 서 있다.", composition="클로즈업.", assets=("BG:L_HALL",)),
                    told("SH2", entry="문이 닫혀 있다.")], camera={"size": "CU", "toward": MINA})
    one = shot_of(build(doc))
    assert [c["who"] for c in one["state"]["start"]["cast"]] == [MINA, JUN]
    assert [p["who"] for p in one["requests"]["keyframe"]["people"]] == [MINA]


def test_a_frame_without_places_takes_the_shot_s_and_the_words_exit_and_sound_are_marked():
    sb = board([{"shot_id": "SH1", "start_state": "미나와 준호가 마주 서 있다."}])
    assert shot_of(build(two(), on(place_plan=False), storyboard=sb))["assets"] == ["BG:L_HALL"]
    doc = document([told("SH1", entry="미나가 서 있다.", exit_state="미나가 나간다.", audio_intent="빗소리.",
                         assets=("BG:L_HALL",)), told("SH2", entry="문.")])
    one = shot_of(build(doc))
    assert one["state"]["end"]["exitWords"] is True and one["state"]["audio"]["intent"] is True
    plain_one = shot_of(build(two()))
    assert plain_one["state"]["end"]["exitWords"] is False and plain_one["state"]["audio"]["intent"] is False


def test_a_roomless_walk_is_said_so(extras):
    assert shot_of(build(two()))["state"]["space"]["roomless"] is True
    assert shot_of(build(two()), "SH2")["state"]["space"]["roomless"] is False


def test_a_shot_that_cannot_be_read_is_named_in_the_unbuilt_list(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    assert build(two(), v2.Readers())["unbuilt"] == [{"shotId": "SH1", "reason": v2.UNREADABLE},
                                                    {"shotId": "SH2", "reason": v2.UNREADABLE}]


def test_a_person_put_in_by_the_words_is_placed_by_them_and_faces_as_the_walk_says():
    start = {"in_frame": [{"ref": MINA, "screen": "right", "facing": "door"}]}
    prov = {}
    rows = v2._people_rows(start, {}, [{"who": MINA, "what": "put_in", "from": None}], prov)
    assert rows[0]["facing"] == "door"
    assert prov[f"start.cast.{MINA}.screen"]["source"] == v2.DIRECTION
    assert prov[f"start.cast.{MINA}.screen"]["transforms"] == ["rc4_shot_agreement.put_in"]
    record = bare(cast=[{"who": MINA, "screen": "left"}])
    found = conflicts(record, followed=[{"who": MINA, "what": "put_in"}], said={MINA: {"screen": "center"}})
    assert [c["class"] for c in found] == [v2.DERIVED]  # the move itself only: no open position conflict


def test_an_unknown_side_sorts_as_the_centre_in_a_group(monkeypatch):
    said = {k: {"group": True, "screen": "center"} for k in ("C_A", "C_Z")}
    monkeypatch.setattr(v2.rc4_shot_agreement, "placed", lambda shot, people: said)
    cast = [{"who": "C_A", "screen": "right"}, {"who": "C_Z", "screen": None}]
    assert v2._groups({}, {}, cast)[0]["members"] == ["C_Z", "C_A"]


def test_a_door_row_keeps_its_blocker_and_is_matched_by_name_or_id():
    place = {"openings": [{"openingId": "win1", "name": "Window"}, {"openingId": "n1"}]}
    rows = [{"position": "open"}, {"door": "window", "position": "ajar", "blocked_by": JUN, "blocked_with": "foot"},
            {"door": "N1", "position": "closed"}]
    nameless, window, n1 = v2._doors(rows, [], False, place, None)
    assert nameless["door"] == "" and "design" not in nameless
    assert window["start"]["blockedBy"] == JUN and window["start"]["blockedWith"] == "foot"
    assert window["design"]["openingId"] == "win1" and n1["design"]["openingId"] == "n1"


def test_a_check_that_answers_true_passed():
    assert [q["ok"] for q in v2._qa([{"id": "a", "verdict": "True"}, {"id": "b", "verdict": "false"}])] == [True, False]


def test_the_drawn_expression_conflict_says_why_and_a_finding_s_own_shot_is_not_repeated():
    record = bare(cast=[{"who": MINA, "expression": "fear.dread"}], people=[{"who": MINA, "expression": "anger.open"}])
    assert conflicts(record) == [{"shotId": "SH1", "kind": "first_frame_expression", "class": v2.TEMPORAL, "who": MINA,
                                  "start": "fear.dread", "drawn": "anger.open",
                                  "note": "rc3_frame_prompt.as_drawn draws the shot's main expression"}]
    found = conflicts(bare(), findings=[{"shotId": "SH9", "code": "x", "who": MINA}])
    assert found == [{"shotId": "SH1", "kind": "x", "class": v2.HUMAN, "who": MINA}]


def keyframe_view(spec=None, carry=None):
    doc = two()
    key = {"spec": spec, "acting_doc": doc, "doc": doc, "plan": None, "carry": carry, "unnamed": [], "face_hidden": set(),
           "acting": {}, "later": {"people": [], "items": []}}
    return v2._keyframe_view(key, {}, {"shot_id": "SH1"}, v2.Inputs(direction=doc))


def test_the_keyframe_view_keeps_a_close_up_s_subject_and_only_the_doors_cd109_carries():
    spec = {"visibleCast": [{"entityId": MINA, "subjectOnly": True}, {"entityId": JUN}]}
    assert [p["subjectOnly"] for p in keyframe_view(spec)["people"]] == [True, False]
    cd109 = {"doors": [{"door": "door", "position": "open", "moves": False}]}
    assert keyframe_view(carry=cd109)["doors"] == [{"door": "door", "position": "open"}]
    assert keyframe_view(carry={"partners": []})["doors"] == [] and keyframe_view()["doors"] == []


# --- L272: the keyframe's PERFORMANCE block, CD-109's carry or staging's (owner review 2026-12-22) ---------------------------


def facing_away(facing="the window"):
    """Mina opens the shot facing ``facing`` while her performance looks at Jun: the case where CD-109 G's start-frame
    block (``rc3_state_v2._start_gaze``) and ``sg.performance_for_shot`` say different things."""
    from tests.rc4_e1_support import graph, scene_input, shot
    from tests.test_rc4_shot_record import named
    performances = [{"entity_id": MINA, "start_nuance": "fear.dread", "nuance": "fear.dread", "intensity": 2, "gaze": JUN},
                    {"entity_id": JUN, "nuance": "smile.warm", "intensity": 2, "gaze": MINA}]
    staged = [shot("SH1", [], in_frame=BOTH), shot("SH2", [], in_frame=BOTH)]
    staged[0]["performances"] = performances
    g = graph("S1", [{**named(MINA, "z_door", "Mina"), "facing": facing}, named(JUN, "ext_z_door", "Jun")], staged,
              openings=[{"opening_id": "obj_door", "state": "closed"}])
    walked = rc3_state_v2.evaluate_episode([scene_input(g, "S1", release="all", with_beats=False)])
    shots = [told("SH1", entry="미나와 준호가 마주 서 있다.", composition="미디엄 샷.", assets=("BG:L_HALL",)),
             told("SH2", entry="문이 닫혀 있다.", assets=("BG:L_HALL",))]
    return {"direction": {"shots": shots}, "sceneGraphs": {"S1": rc3_state_v2.scene_record(g, walked["scenes"][0])},
            "assets": [], "sceneGraphDigest": "d1", "directionDigest": "d1"}


def test_with_cd109_the_keyframe_s_acting_is_the_start_frame_block_the_carry_holds_not_staging_s():
    """The two sources differ: CD-109's block follows the first frame's facing, staging's keeps the performance's gaze.
    The record must read the one the worker sends (``rc3_frame_generation``: the carry's, CD-109 on)."""
    doc = facing_away()
    carried = rc3_handoff_carry.facts_for_shot(doc, "SH1", first_frame=True, partners=True, consistency=True,
                                               performance=True, face_hidden=set())["performance"]
    staged = sg.performance_for_shot(doc, "SH1", {}, first_frame=True)
    assert "looking at the window" in carried and "looking at Jun" in staged  # the sources really differ here
    assert "looking at the window" in acting_of(build(doc))[MINA]
    assert "looking at Jun" in acting_of(build(doc, on(consistency=False)))[MINA]


def test_without_the_first_frame_reader_cd109_carries_no_block_and_staging_s_is_read():
    """CD-109 carries a PERFORMANCE block only for a first frame (``rc3_state_v2`` handoff_facts: ``if first_frame else
    None``), so with the keyframe fixes off the record falls back to staging's block, as the worker does."""
    doc = facing_away()
    assert rc3_handoff_carry.facts_for_shot(doc, "SH1", first_frame=False, partners=True, consistency=True,
                                            performance=True, face_hidden=set())["performance"] is None
    assert "looking at Jun" in acting_of(build(doc, on(first_frame=False)))[MINA]


def test_without_cd109_the_carry_never_holds_a_performance_block():
    """The invariant that makes reading the carry only under CD-109 (L272's test) safe: ``facts_for_shot`` adds the key
    ``performance`` only when asked with ``consistency`` (``rc3_state_v2`` handoff_facts, the ``if consistency`` block)."""
    doc = facing_away()
    for first_frame in (True, False):
        carry = rc3_handoff_carry.facts_for_shot(doc, "SH1", first_frame=first_frame, partners=True)
        assert carry is not None and "performance" not in carry


# --- L509 / L513: a line with no speaker looks nobody up -------------------------------------------------------------


def _staged(*performances):
    return {"performances": list(performances)}


SPEAKER = {"entity_id": MINA, "nuance": "anger.open", "line": {"addressee": JUN, "loudness": "loud", "pace": "fast"}}


@pytest.mark.parametrize("refs", [[], None, [None], [""], [7], [None, ""]])
def test_a_line_without_a_speaker_has_no_delivery_and_no_emotion(refs):
    """No speaker ID: no performer is looked up, nothing is borrowed from a performer, and no placeholder ID ("None",
    "") is made from a missing reference."""
    beats = {"B1": {"kind": "dialogue", "actor_refs": refs, "delivery": "spoken"}}
    # performers whose IDs a placeholder could have hit: "None" (str(None)), "7" (str(7)), and a real speaker
    staged = _staged(SPEAKER, {"entity_id": "None", "nuance": "smile.warm", "line": {"loudness": "soft", "addressee": JUN}},
                     {"entity_id": "7", "nuance": "fear.dread", "line": {"pace": "slow"}},
                     {"entity_id": "", "nuance": "sad.low", "line": {"loudness": "whisper"}})
    [row] = v2._lines({"primary_beat_ids": ["B1"]}, staged, beats, {MINA})
    assert row["speaker"] is None and row["onScreen"] is None
    assert (row["to"], row["loudness"], row["pace"], row["conceal"], row["emotion"]) == (None,) * 5
    assert row["delivery"] == "spoken" and row["textFrom"] == v2.SCRIPT  # the script's own facts stay


def test_a_speaker_id_finds_its_own_performer_only():
    beats = {"B1": {"kind": "dialogue", "actor_refs": [None, "", MINA, JUN]}, "B2": {"kind": "dialogue", "actor_refs": [JUN]}}
    staged = _staged({"entity_id": "None", "nuance": "smile.warm", "line": {"loudness": "soft"}}, SPEAKER)
    first, second = v2._lines({"primary_beat_ids": ["B1", "B2"]}, staged, beats, {MINA})
    # the first real ID speaks; the missing references before it are skipped, not turned into IDs
    assert (first["speaker"], first["to"], first["loudness"], first["pace"], first["emotion"], first["onScreen"]) == (
        MINA, JUN, "loud", "fast", "anger.open", True)
    # a speaker staging has no performance for: nothing borrowed from another performer
    assert (second["speaker"], second["to"], second["loudness"], second["emotion"], second["onScreen"]) == (
        JUN, None, None, None, False)
    # a performer without a line still gives its emotion
    [only] = v2._lines({"primary_beat_ids": ["B2"]}, _staged({"entity_id": JUN, "nuance": "smile.warm"}), beats, set())
    assert (only["emotion"], only["loudness"]) == ("smile.warm", None)


def test_staging_performances_are_keyed_by_non_empty_string_ids_only():
    """The invariant ``_lines`` relies on (L542): a performance is found only by a non-empty string ID, so no missing
    speaker (None) and no empty one can ever find one."""
    perf = v2._performances(_staged({"entity_id": None}, {"entity_id": ""}, {"entity_id": 0}, {"entity_id": 7},
                                    {"entity_id": MINA}, "junk", {"role": "nobody"}))
    assert list(perf) == ["7", MINA] and all(isinstance(k, str) and k for k in perf)
    assert perf.get(None) is None and perf.get("") is None
