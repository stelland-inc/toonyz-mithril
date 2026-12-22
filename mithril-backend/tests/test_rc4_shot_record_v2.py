"""Shot record v2 in shadow (``app/core/rc4_shot_record_v2.py``): the shot as the keyframe and clip workers resolve it, with
its phases, composition, faces, doors, continuity, sound, each value's source, the remaining differences classified, and
staleness by digest. Invented stories only, offline and $0.
"""

from __future__ import annotations

import copy
import json

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2, rc4_frame_words, rc4_shot_record
from app.core import rc4_shot_record_v2 as v2
from tests.rc4_e1_support import ev, graph, scene_input, shot
from tests.test_rc4_shot_record import BOTH, JUN, MINA, SAID, document, named, told

ALL = v2.Readers(agree=True, place_plan=True, first_frame=True, request_fixes=False, story_in_clips=True, shot_spec=True,
                 handoff=True, consistency=True, performance=True, hidden_face_rules=True)


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # registered for these tests only
    rc3_state_v2.register_readers()


def two(composition="미디엄 샷.", entry="미나와 준호가 마주 서 있다.", second="문이 닫혀 있다.", **extra):
    return document([told("SH1", entry=entry, composition=composition, assets=("BG:L_HALL",), primary_beat_ids=["B1", "B2"]),
                     told("SH2", entry=second)], **extra)


def build(doc, readers=ALL, **extra):
    return v2.build(v2.Inputs(direction=doc, readers=readers, said_names=SAID, **extra))


def shot_of(record, shot_id="SH1"):
    return record["shots"][shot_id]


def kinds(record, cls=None):
    return sorted((c["shotId"], c["kind"]) for c in record["conflicts"] if cls in (None, c["class"]))


def board(frames=(), edits=(), movement=None, digest="sb1"):
    return {"storyboard": {"frames": list(frames)}, "edits": list(edits), rc4_frame_words.MOVEMENT: movement or {},
            "storyboardDigest": digest, rc4_frame_words.MARK: rc4_frame_words.DIRECTION}


def no_nested_lists(value, path="$"):
    """Firestore keeps no list directly inside a list, and no empty field name."""
    if isinstance(value, dict):
        for k, v in value.items():
            assert isinstance(k, str) and k, f"{path}: empty key"
            no_nested_lists(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            assert not isinstance(v, list), f"{path}[{i}] is a list in a list"
            no_nested_lists(v, f"{path}[{i}]")


# --- 1. v1 compatibility -----------------------------------------------------------------------------------------------


def test_v1_is_untouched_and_kept_apart():
    doc = two("화면 오른쪽에 미나가 서고, 왼쪽에 준호가 선다.")
    before = rc4_shot_record.build(copy.deepcopy(doc), SAID)
    record = build(doc)
    assert rc4_shot_record.build(copy.deepcopy(doc), SAID) == before  # v1 means the same
    assert before["schema"] == "rc4.shot_record.v1" and record["schema"] == v2.SCHEMA == "rc4.shot_record.v2"
    assert rc4_shot_record.FIELD == "shotRecord" and "shotRecord" not in record  # v2 is never stored in v1's field
    old = v2.from_v1(before)
    assert old["counts"][v2.DERIVED] == before["counts"][rc4_shot_record.FOLLOWED] == 2
    moved = [c for c in record["conflicts"] if c["kind"] == "position"]
    assert len(moved) == 2 and all(c["class"] == v2.DERIVED for c in moved)
    assert v2.from_v1(None) is None and v2.from_v1(record) is None


def test_the_record_never_changes_its_inputs():
    doc, sb = two("화면 오른쪽에 미나가 선다."), board([{"shot_id": "SH1", "start_state": "미나가 문 앞에 서 있다."}])
    doc_copy, sb_copy = copy.deepcopy(doc), copy.deepcopy(sb)
    build(doc, storyboard=sb)
    assert doc == doc_copy and sb == sb_copy


# --- 2. group and individual composition -------------------------------------------------------------------------------


def test_a_group_in_the_centre_and_the_people_at_its_sides_are_both_kept():
    record = build(two("미디엄 샷. 화면 중앙에 두 사람이 마주 선다."))
    comp = shot_of(record)["state"]["composition"]
    assert comp["people"] == {MINA: {"screen": "left", "depth": "mid"}, JUN: {"screen": "right", "depth": "mid"}}
    assert [(g["members"], g["screen"]) for g in comp["groups"]] == [([MINA, JUN], "center")]
    assert [o["who"] for o in comp["groups"][0]["order"]] == [MINA, JUN]  # left to right
    assert kinds(record, v2.TRUE_CONFLICT) == [] and ("SH1", "group_position") in kinds(record, v2.COMPLEMENTARY)


def test_a_group_on_one_side_with_a_member_on_the_other_is_a_conflict():
    record = build(two("미디엄 샷. 화면 오른쪽에 두 사람이 마주 선다."))
    assert ("SH1", "group_position") in kinds(record, v2.TRUE_CONFLICT)


def test_no_group_is_assumed_when_the_words_place_people_one_by_one():
    assert shot_of(build(two("미디엄 샷. 화면 왼쪽에 미나, 오른쪽에 준호가 선다.")))["state"]["composition"]["groups"] == []


# --- 3. partial face ---------------------------------------------------------------------------------------------------


def test_eyes_hidden_with_the_mouth_seen_is_not_a_boolean():
    record = build(two("미디엄 샷. 준호의 등 뒤에서 쏟아지는 햇살이 가장자리를 하얗게 감싸 준호의 눈동자는 보이지 않고, "
                       "준호의 입술이 또렷하게 보인다."))
    face = shot_of(record)["state"]["visibility"][JUN]["face"]
    assert face["start"] == face["clip"] == v2.EYES_HIDDEN and "눈동자" in face["words"]
    assert shot_of(record)["state"]["visibility"][MINA]["face"]["start"] == v2.SEEN
    assert shot_of(record)["requests"]["keyframe"]["faces"][JUN] == "hidden"  # the spec has one flag
    partial = [c for c in record["conflicts"] if c["kind"] == "partial_face" and c["shotId"] == "SH1"]
    assert partial and partial[0]["class"] == v2.DERIVED and partial[0]["who"] == JUN
    assert shot_of(record)["provenance"][f"visibility.{JUN}.face"]["derived"] is True


def test_a_face_the_source_never_shows_is_never_shown():
    record = build(two(), readers=v2.Readers(**{**ALL.as_dict(), "identity": True}), face_hidden=frozenset({JUN}))
    assert shot_of(record)["state"]["visibility"][JUN]["face"]["start"] == v2.NEVER
    assert JUN in shot_of(record)["requests"]["keyframe"]["faceHiddenIds"]


# --- 4. start / during / end -------------------------------------------------------------------------------------------


def test_the_phases_hold_start_during_and_end():
    performances = [{"entity_id": MINA, "role": "speaker", "intent": "ask", "start_nuance": "fear.dread",
                     "end_nuance": "anger.open", "nuance": "fear.dread", "intensity": 3, "gaze": JUN,
                     "line": {"addressee": JUN, "loudness": "loud", "pace": "fast", "conceal": None}},
                    {"entity_id": JUN, "role": "listener", "intent": "listen", "start_nuance": "smile.warm",
                     "nuance": "smile.warm", "intensity": 2, "gaze": MINA, "line": None}]
    record = build(two(performances=performances))
    state = shot_of(record)["state"]
    mina = next(c for c in state["start"]["cast"] if c["who"] == MINA)
    assert mina["expression"] == "fear.dread" and mina["gaze"] == JUN
    assert state["end"]["expressions"][MINA] == "anger.open" and state["during"]["expressions"][MINA] == "fear.dread"
    assert state["end"]["doors"][0]["state"] == "closed" and state["start"]["contact"] is None
    assert state["during"]["gazeOverTime"] is False  # staging keeps one gaze per shot: recorded as such


def test_what_the_walk_changes_during_the_shot_is_its_end():
    doc = document([told("SH1", entry="미나가 문 앞에 서 있다.", assets=("BG:L_HALL",)), told("SH2", entry="문이 열려 있다.")],
                   events=[ev("open", MINA, target="obj_door", to="open")])
    state = shot_of(build(doc))["state"]
    assert state["space"]["doors"][0]["start"]["state"] == "closed" and state["end"]["doors"][0]["state"] == "open"
    assert {"who": "obj_door", "what": "door", "from": "closed", "to": "open"} in state["during"]["changes"]
    assert shot_of(build(doc), "SH2")["state"]["space"]["doors"][0]["start"]["state"] == "open"  # inherited start


def between_shots(second_events, first_events=(), kind="time_skip"):
    """Two shots of one scene, the second opening with what happens at the cut before it."""
    doc = document([told("SH1", entry="미나가 서 있다."), told("SH2", entry="미나가 서 있다.")])
    staged = [shot("SH1", list(first_events), in_frame=BOTH),
              shot("SH2", list(second_events), in_frame=BOTH, kind=kind, camera={"size": "WS", "angle": "low", "toward": MINA})]
    g = graph("S1", [named(MINA, "z_bed", "Mina"), named(JUN, "ext_z_door", "Jun")], staged,
              openings=[{"opening_id": "obj_door", "state": "closed"}])
    walked = rc3_state_v2.evaluate_episode([scene_input(g, "S1", release="all", with_beats=False)])
    return {**doc, "sceneGraphs": {"S1": rc3_state_v2.scene_record(g, walked["scenes"][0])}}


def moved_at_the_cut():
    return ev("reblock", None, reason="time_passes", characters=[
        {"entity_id": MINA, "zone": "z_door", "posture": "standing", "facing": "obj_door"}])


def test_what_the_next_cut_moves_is_not_the_end_of_the_shot():
    # A woman gets up; the next shot, after a time skip, finds her at the door. Getting up is all the first shot does.
    record = build(between_shots([moved_at_the_cut()], [ev("sit", MINA)]))
    first, second = shot_of(record)["state"], shot_of(record, "SH2")["state"]
    assert first["end"]["people"][MINA]["zone"] == "z_bed" and first["end"]["people"][MINA]["posture"] == "sitting"
    assert [(c["who"], c["what"], c["to"]) for c in first["during"]["changes"]] == [(MINA, "posture", "sitting")]
    assert second["end"]["people"][MINA]["zone"] == "z_door" and second["during"]["changes"] == []


def test_a_shot_where_nothing_happens_changes_nothing_whatever_the_next_cut_does():
    first = shot_of(build(between_shots([moved_at_the_cut()])))["state"]
    assert first["during"]["changes"] == [] and first["end"]["people"][MINA]["zone"] == "z_bed"


def test_a_door_open_at_the_next_cut_is_not_opened_by_the_shot_before():
    # rc4_shot_agreement marks a door the words already have open in the first picture ("at_cut", never stored)
    doc = between_shots([ev("open", MINA, target="obj_door", to="open", at_cut=True)])
    first, second = shot_of(build(doc))["state"], shot_of(build(doc), "SH2")["state"]
    assert first["during"]["changes"] == [] and first["end"]["doors"][0]["state"] == "closed"
    assert second["space"]["doors"][0]["start"]["state"] == "open" and second["during"]["changes"] == []


def test_the_end_of_every_shot_is_the_engines_own_end_of_shot():
    doc = between_shots([moved_at_the_cut(), ev("open", MINA, target="obj_door", to="open")], [ev("sit", MINA)])
    scene_graph = sg._current_graph_with(doc, "SH1")
    for i, shot_id in enumerate(("SH1", "SH2")):
        end = rc3_state_v2._shot_end_state(scene_graph, i)
        said = shot_of(build(doc), shot_id)["state"]["end"]["people"]
        assert {w: (c["zone"], c["posture"], c["present"]) for w, c in said.items()} == {
            w: (c["zone"], c["posture"], c["present"]) for w, c in end["characters"].items()}


# --- 5. door width and hinge -------------------------------------------------------------------------------------------


def test_a_half_open_door_keeps_both_widths_and_says_what_each_request_got():
    record = build(two("미디엄 샷.", entry="반쯤 열린 문 앞에 미나와 준호가 서 있다.", door="ajar"))
    door = shot_of(record)["state"]["space"]["doors"][0]
    assert door["start"]["width"] == {"staging": "narrow", "direction": "half"} and door["start"]["agreed"] is False
    assert door["sent"] == {"keyframe": ["narrow"], "clip": ["half", "narrow"]}  # no planned place: the keyframe says narrow
    conflict = next(c for c in record["conflicts"] if c["kind"] == "door_width")
    assert conflict["class"] == v2.TRUE_CONFLICT and conflict["clip"] == ["half", "narrow"]


def test_the_keyframe_is_said_to_get_half_open_only_where_the_worker_compiles_it(monkeypatch):
    monkeypatch.setattr(v2.wm, "planned", lambda record: True)
    monkeypatch.setattr(v2.wm, "shot_inputs", lambda doc, shot_id, handoff: {"shot": shot_id})
    monkeypatch.setattr(v2.wm, "half_open", lambda record, said: {**record, "openings": [{"ajarAngle": 45}]})
    place = {"placeKey": "BG:L_HALL", "status": "approved", "version": 1, "openings": []}
    doc = two("미디엄 샷.", entry="반쯤 열린 문 앞에 미나와 준호가 서 있다.", door="ajar")
    on = v2.Readers(**{**ALL.as_dict(), "world_model": True})

    def sent(readers, ok):
        record = build(copy.deepcopy(doc), readers=readers, places={"BG:L_HALL": place},
                       plan_for=lambda *a: {"ok": ok, "camera": {}, "view": {"items": []}, "doors": {}})
        return shot_of(record)["state"]["space"]["doors"][0]["sent"]["keyframe"]

    assert sent(on, True) == ["half"]  # place plan on, planned, a spec: compile_frame writes "half open"
    assert sent(on, False) == ["narrow"]  # a plan that failed: the worker draws as before, "ajar"
    assert sent(v2.Readers(**{**on.as_dict(), "shot_spec": False}), True) == ["narrow"]  # no spec, no compile_frame
    assert sent(v2.Readers(**{**on.as_dict(), "world_model": False}), True) == ["narrow"]  # no plan at all


def test_a_door_s_hinge_and_swing_come_from_the_approved_place():
    place = {"placeKey": "BG:L_HALL", "status": "approved", "version": 3,
             "openings": [{"openingId": "o1", "label": "door", "kind": "door", "hinge": [0, 1], "swingInto": "hall",
                           "rooms": ["hall", "out"]}]}
    record = build(two(), places={"BG:L_HALL": place})
    design = shot_of(record)["state"]["space"]["doors"][0]["design"]
    assert design == {"openingId": "o1", "hinge": [0, 1], "swingInto": "hall", "rooms": ["hall", "out"], "kind": "door",
                      "source": v2.STEP3}
    assert shot_of(record)["state"]["space"]["placeRecord"] == {"key": "BG:L_HALL", "version": 3, "status": "approved"}


# --- 6. human edits ----------------------------------------------------------------------------------------------------


def test_a_person_s_card_edit_is_in_the_record_with_who_and_what_it_replaced():
    edit = {"kind": "edit", "shotId": "SH1", "field": "start_state", "before": "미나와 준호가 마주 서 있다.",
            "after": "미나가 문 앞에 혼자 서 있다.", "by": {"id": "u1", "name": "editor"}, "at": "2026-01-02T03:04:05Z",
            "reason": "only Mina at the start"}
    sb = board([{"shot_id": "SH1", "start_state": "미나가 문 앞에 혼자 서 있다."}], edits=[edit])
    one = shot_of(build(two(), storyboard=sb))
    assert "entry_state" in one["editedFields"]
    assert one["edits"][0] == {"field": "entry_state", "before": edit["before"], "after": edit["after"], "by": "u1",
                               "at": edit["at"], "reason": edit["reason"], "kind": "edit"}
    prov = one["provenance"]["words.entry_state"]
    assert prov["source"] == v2.PERSON and prov["editedByPerson"] is True and prov["original"] == "미나와 준호가 마주 서 있다."
    assert prov["final"] == "미나가 문 앞에 혼자 서 있다." and prov["transforms"] == ["rc4_frame_words.with_edits"]
    assert one["requests"]["clip"]["words"]["entry_state"] == "미나가 문 앞에 혼자 서 있다."


def test_without_the_agreement_an_edit_is_recorded_but_not_applied():
    sb = board([{"shot_id": "SH1", "start_state": "미나가 문 앞에 혼자 서 있다."}],
               edits=[{"kind": "edit", "shotId": "SH1", "field": "start_state", "after": "미나가 문 앞에 혼자 서 있다."}])
    one = shot_of(build(two(), readers=v2.Readers(**{**ALL.as_dict(), "agree": False}), storyboard=sb))
    assert one["edits"] and one["requests"]["clip"]["words"]["entry_state"] == "미나와 준호가 마주 서 있다."
    assert one["editedFields"] == [] and one["editsInForce"] is False


# --- 7. agreement and render-time changes ------------------------------------------------------------------------------


def test_the_agreement_s_moves_are_derived_and_sourced():
    record = build(two("화면 오른쪽에 미나가 서고, 왼쪽에 준호가 선다."))
    one = shot_of(record)
    assert {c["who"]: c["screen"] for c in one["state"]["start"]["cast"]} == {MINA: "right", JUN: "left"}
    prov = one["provenance"][f"start.cast.{MINA}.screen"]
    assert prov["source"] == v2.DIRECTION and prov["derived"] is True and prov["original"] == "left"
    assert prov["transforms"] == ["rc4_shot_agreement.moved"]
    assert {p["who"]: p["screen"] for p in one["requests"]["keyframe"]["people"]} == {MINA: "right", JUN: "left"}


def test_the_keyframe_s_own_steps_are_kept_apart_from_the_shot():
    performances = [{"entity_id": MINA, "start_nuance": "fear.dread", "nuance": "anger.open", "intensity": 2, "gaze": JUN},
                    {"entity_id": JUN, "start_nuance": "smile.warm", "nuance": "smile.warm", "intensity": 2, "gaze": MINA}]
    record = build(two(performances=performances))
    one = shot_of(record)
    drawn = {p["who"]: p["expression"] for p in one["requests"]["keyframe"]["people"]}
    assert one["state"]["start"]["cast"][0]["expression"] == "fear.dread"
    assert drawn[MINA] != "fear.dread"  # as_drawn draws the shot's main expression
    assert ("SH1", "first_frame_expression") in kinds(record, v2.TEMPORAL)


# --- 8. place-plan camera ----------------------------------------------------------------------------------------------


def test_the_place_plan_s_camera_is_recorded_with_its_source():
    place = {"placeKey": "BG:L_HALL", "status": "approved", "version": 2, "openings": []}
    seen = []

    def plan_for(record, doc, shot_id, carry):
        seen.append((record["version"], shot_id, bool(carry)))
        return {"ok": True, "camera": {"room": "hall", "x": 1.0, "y": 2.0, "z": 1.5, "yaw": 90.0, "pitch": -5.0,
                                       "hfov": 60.0, "distance": 3.0}, "view": {"items": [{"id": "sofa"}]},
                "doors": {}, "lookingAt": None}

    readers = v2.Readers(**{**ALL.as_dict(), "world_model": True})
    one = shot_of(build(two(), readers=readers, places={"BG:L_HALL": place}, plan_for=plan_for))
    assert seen and seen[0][:2] == (2, "SH1") and seen[0][2] is True
    assert one["state"]["camera"]["position"]["z"] == 1.5 and one["state"]["camera"]["height"] == 1.5
    assert one["provenance"]["camera.position"]["source"] == v2.PLACE_PLAN
    assert one["requests"]["keyframe"]["camera"]["room"] == "hall" and one["state"]["space"]["inView"] == ["sofa"]


def test_no_plan_is_made_with_the_world_model_off_or_an_unapproved_place():
    calls = []
    place = {"placeKey": "BG:L_HALL", "status": "draft", "openings": []}
    build(two(), readers=v2.Readers(**{**ALL.as_dict(), "world_model": True}), places={"BG:L_HALL": place},
          plan_for=lambda *a: calls.append(a))
    build(two(), places={"BG:L_HALL": {**place, "status": "approved"}}, plan_for=lambda *a: calls.append(a))
    assert calls == []


# --- 9. provenance -----------------------------------------------------------------------------------------------------


def test_every_provenance_entry_says_source_original_transforms_final_person_and_derived():
    one = shot_of(build(two("화면 오른쪽에 미나가 서고, 왼쪽에 준호가 선다.")))
    assert one["provenance"]
    for path, entry in one["provenance"].items():
        assert set(entry) >= {"source", "original", "final", "transforms", "editedByPerson", "derived"}, path
        assert entry["source"] in (v2.DIRECTION, v2.STAGING, v2.STEP3, v2.PLACE_PLAN, v2.WALKER, v2.SERVER, v2.PERSON,
                                   v2.RESULT, v2.SCRIPT)
    assert one["provenance"]["camera.size"]["source"] == v2.STAGING


# --- 10. staleness -----------------------------------------------------------------------------------------------------


def test_a_record_is_current_only_while_every_source_is_the_same():
    doc, sb = two(), board(digest="sb1")
    inputs = v2.Inputs(direction=doc, readers=ALL, said_names=SAID, storyboard=sb, storyboard_id="b1")
    record = v2.build(inputs)
    assert v2.current(record, v2.sources_of(inputs))
    changes = {
        "storyboardDigest": v2.Inputs(direction=doc, readers=ALL, said_names=SAID, storyboard=board(digest="sb2"), storyboard_id="b1"),
        "readers": v2.Inputs(direction=doc, readers=v2.Readers(), said_names=SAID, storyboard=sb, storyboard_id="b1"),
        "places": v2.Inputs(direction=doc, readers=ALL, said_names=SAID, storyboard=sb, storyboard_id="b1",
                            places={"BG:L_HALL": {"version": 2, "status": "approved"}}),
        "directionDigest": v2.Inputs(direction={**doc, "directionDigest": "d2"}, readers=ALL, said_names=SAID,
                                     storyboard=sb, storyboard_id="b1"),
        "names": v2.Inputs(direction=doc, readers=ALL, said_names={MINA: "민아"}, storyboard=sb, storyboard_id="b1"),
        "document": v2.Inputs(direction={**doc, "viewpoints": {"SH1": {"stand": "z_hall"}}}, readers=ALL,
                              said_names=SAID, storyboard=sb, storyboard_id="b1"),  # an owner's camera stand
    }
    for key, now in changes.items():
        assert key in v2.stale_reasons(record, v2.sources_of(now)), key
    assert v2.stale_reasons(None, v2.sources_of(inputs)) == ["schema"]
    assert v2.stale_reasons({**record, "schema": "rc4.shot_record.v1"}, v2.sources_of(inputs)) == ["schema"]


def test_a_new_picture_or_its_check_makes_the_record_stale():
    doc = two()
    seen = {"SH1": {"frame": {"imageKey": "a.png", "drawnAt": "t1", "visualQa": {"items": []}}}}
    record = v2.build(v2.Inputs(direction=doc, readers=ALL, said_names=SAID, observed=seen))
    later = {"SH1": {"frame": {"imageKey": "b.png", "drawnAt": "t2", "visualQa": {"items": []}}}}
    assert v2.stale_reasons(record, v2.sources_of(v2.Inputs(direction=doc, readers=ALL, said_names=SAID,
                                                            observed=later))) == ["observed"]


def test_the_same_inputs_give_the_same_digest():
    assert build(two())["digest"] == build(two())["digest"]
    assert build(two())["digest"] != build(two("화면 오른쪽에 미나가 선다."))["digest"]


# --- 11. a planned action that failed ----------------------------------------------------------------------------------


def test_a_failed_check_leaves_what_was_planned_unconfirmed():
    doc = document([told("SH1", entry="미나가 문을 닫는다.", assets=("BG:L_HALL",)), told("SH2", entry="문이 닫혀 있다.")],
                   door="open", events=[ev("close", MINA, target="obj_door", to="closed")])
    failed = {"SH1": {"clip": {"chosenVideoKey": "c.mp4", "status": "done",
                               "visualQa": {"items": [{"id": "door", "ok": False, "severity": "hard",
                                                       "question": "Is the door closed?"}]}}}}
    record = build(doc, observed=failed)
    second = shot_of(record, "SH2")["state"]["continuity"]
    assert second["previous"] == "SH1" and second["previousConfirmed"] is False
    assert shot_of(record, "SH1")["observed"]["clip"]["failed"][0]["question"] == "Is the door closed?"
    # what the walker planned is still the plan: the failure is kept beside it, never written into it
    assert shot_of(record, "SH2")["state"]["start"]["cast"] == shot_of(build(doc), "SH2")["state"]["start"]["cast"]


def test_a_passed_check_confirms_and_no_clip_confirms_nothing():
    ok = {"SH1": {"clip": {"chosenVideoKey": "c.mp4", "visualQa": {"items": [{"id": "x", "ok": True}]}}}}
    assert shot_of(build(two(), observed=ok), "SH2")["state"]["continuity"]["previousConfirmed"] is True
    assert shot_of(build(two()), "SH2")["state"]["continuity"]["previousConfirmed"] is None


# --- 12. missing data --------------------------------------------------------------------------------------------------


def test_missing_inputs_are_said_never_filled_in():
    assert v2.build(v2.Inputs(direction={"direction": {"shots": []}})) is None
    assert v2.build(v2.Inputs(direction=None)) is None
    doc = document([told("SH1", entry="미나가 서 있다."), {"shot_id": "SH2", "scene_id": "S1"}])
    record = build(doc)
    assert record["unbuilt"] == [{"shotId": "SH2", "reason": v2.NO_WORDS}] and record["complete"] is False
    assert "no_storyboard" in record["limits"]
    one = shot_of(record)
    assert one["requests"]["keyframe"]["camera"] is None and one["observed"] == {"frame": None, "clip": None}
    assert one["state"]["space"]["placeRecord"] is None


def test_dialogue_comes_from_the_script_by_beat_one_entry_per_line():
    script = {"scenes": [{"beats": [
        {"beat_id": "B1", "kind": "dialogue", "text": "가!", "actor_refs": [MINA], "delivery": "spoken"},
        {"beat_id": "B2", "kind": "dialogue", "text": "싫어.", "actor_refs": [MINA], "delivery": "spoken"}]}]}
    lines = shot_of(build(two(), script=script))["state"]["audio"]["lines"]
    assert [(r["beat"], r["speaker"], r["textFrom"]) for r in lines] == [("B1", MINA, v2.SCRIPT), ("B2", MINA, v2.SCRIPT)]
    assert all(r["deliveryShared"] for r in lines)  # one staging line for two lines: said, not split


# --- storage shape -----------------------------------------------------------------------------------------------------


def test_the_record_can_be_stored_as_one_document():
    record = build(two("미디엄 샷. 화면 중앙에 두 사람이 마주 선다."), storyboard=board())
    no_nested_lists(record)
    assert record["authority"] == "shadow" and len(json.dumps(record, ensure_ascii=False).encode()) < 1_000_000
