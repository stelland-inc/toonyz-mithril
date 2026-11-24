"""RC4 E3-2 (E3_2_PROPOSAL.md; Q-1..Q-5 and the owner's terms 1-6, 2026-11-18): the camera's keyframe-check questions,
``rc3_camera.camera_questions`` and ``rc3_camera.with_camera_questions``.

They are appended after the checklist ``rc3_visual_qa.keyframe_checklist`` makes, which stays byte-identical; E1's
readers are not touched. Both kinds are soft, so nothing about a frame's anchoring, escalation or redraw changes.
Offline, $0."""

from __future__ import annotations

import copy
import json
import random
import re

import pytest

from app.core import rc3_camera as cam
from app.core import rc3_visual_qa as qa
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests.rc4_p4f_inventory import inventory
from tests.test_rc3_camera import (
    NARIN,
    UNKNOWN_CASES,
    _obj,
    f1_room,
    frame,
    narin_room,
    narin_views,
    sh004,
    sh006,
    solve,
    vis,
)
from tests.test_rc3_visual_qa import doc as qa_doc


def _q(kind, name, ids):
    if kind == "layout_visible":
        expect, fix = "yes", f"redraw with the {name} against the wall the camera faces, as the set describes it"
    else:
        expect, fix = "no", f"redraw without the {name}: it is behind the camera in this shot"
    return {"kind": kind, "severity": "soft", "question": f"Does the picture show the {name}?", "expect": expect,
            "correction": fix, "objectIds": ids}


def _f1(size="MS"):
    return cam.solve(frame("C_HOST", size=size, cast=["C_HOST"], zones={"C_HOST": "z_desk"}), f1_room(), [])


def _checklist():
    items = qa.keyframe_checklist(qa_doc(), "SH1")
    assert [i["id"] for i in items] == [f"q{n}" for n in range(1, 10)]  # today's nine questions
    return items


# --- what is asked (E3-D6, A-3, Q-3, Q-4) ----------------------------------------------------------------------------


def test_cq1_the_bed_shot_asks_the_bed_in_and_the_desk_out_but_never_the_air_conditioner():
    assert cam.camera_questions(solve(sh004())) == [
        _q("layout_visible", "bed", ["obj_bed"]), _q("layout_out_of_frame", "desk", ["obj_desk"])]


def test_cq2_the_wide_far_wall_asks_its_three_objects_and_nothing_out_of_frame():
    st = solve(frame("z_window", size="WS", cast=[], zones={}))
    assert cam.camera_questions(st) == [_q("layout_visible", "window", ["obj_window"]),
                                        _q("layout_visible", "nightstand", ["obj_nightstand"]),
                                        _q("layout_visible", "door", ["obj_door"])]


def test_cq3_f1_at_the_desk_asks_the_wardrobe_and_door_out_of_frame():
    assert cam.camera_questions(_f1()) == [_q("layout_visible", "desk", ["obj_desk"]),
                                           _q("layout_out_of_frame", "wardrobe", ["obj_wardrobe"]),
                                           _q("layout_out_of_frame", "door", ["obj_bedroom_door"])]


def test_cq4_one_name_on_two_visible_objects_is_one_question_with_both_ids():
    room = narin_room()
    room["version"]["objects"][5].update(against="W", order=3)
    st = cam.solve(sh004(size="WS"), room, narin_views())
    assert cam.camera_questions(st)[0] == _q("layout_visible", "air conditioner",
                                             ["obj_air_conditioner", "obj_air_conditioner_2"])


def test_cq4_one_name_on_two_out_of_frame_objects_is_one_question_with_both_ids():
    room = narin_room()
    room["version"]["objects"][3].update(against="E", order=3)  # both air conditioners behind the camera
    st = cam.solve(sh004(), room, narin_views())
    assert _q("layout_out_of_frame", "air conditioner", ["obj_air_conditioner_2", "obj_air_conditioner"]) in \
        cam.camera_questions(st)


def test_cq4_a3_an_out_of_frame_name_that_shows_is_never_asked():
    room = narin_room()
    room["version"]["objects"][5].update(against="W", order=3)  # an air conditioner in frame...
    room["version"]["objects"].append(_obj("obj_air_conditioner_3", "air conditioner", "fixture", "fixed", "E", 3))
    st = cam.solve(sh004(size="WS"), room, narin_views())  # ...and another behind the camera
    asked_out = [q["question"] for q in cam.camera_questions(st) if q["kind"] == "layout_out_of_frame"]
    assert "obj_air_conditioner_3" in st["asserted"]["outOfFrame"]
    assert asked_out == ["Does the picture show the desk?"]


@pytest.mark.parametrize("code", sorted(UNKNOWN_CASES))
def test_cq5_an_unknown_state_asks_nothing(code):
    room, f = UNKNOWN_CASES[code]
    assert cam.camera_questions(cam.solve(f, room, narin_views())) == []


def test_cq5_a_close_shot_asks_nothing_and_a_top_down_shot_asks_only_what_shows():
    close = solve(frame(NARIN, size="CU", angle="low", cast=[NARIN], zones={NARIN: "z_door"}))
    assert close["status"] == "solved" and cam.camera_questions(close) == []
    assert cam.camera_questions(solve(sh004(angle="top"))) == [_q("layout_visible", "bed", ["obj_bed"])]


def test_cq6_only_fixed_or_essential_objects_are_asked():
    questions = cam.camera_questions(_f1(size="WS"))
    assert [q["question"] for q in questions if q["kind"] == "layout_visible"] == [
        "Does the picture show the desk?", "Does the picture show the air conditioner?",
        "Does the picture show the window?"]
    assert not any("curtains" in q["question"] for q in questions)


def test_cq7_at_most_six_per_kind_in_wall_order():
    objects = ([_obj(f"obj_w{i}", f"shelf {i}", "furniture", "movable", "W", i) for i in range(1, 9)]
               + [_obj(f"obj_e{i}", f"cabinet {i}", "furniture", "movable", "E", i) for i in range(1, 9)])
    room = {"envId": "env", "roomId": "room", "layoutVersion": 1, "approval": "approved",
            "version": {"objects": objects, "zones": []}}
    questions = cam.camera_questions(cam.solve(frame("obj_w1", size="WS", cast=[], zones={}), room, []))
    assert [q["question"] for q in questions if q["kind"] == "layout_visible"] == [
        f"Does the picture show the shelf {i}?" for i in range(1, 7)]
    assert [q["question"] for q in questions if q["kind"] == "layout_out_of_frame"] == [
        f"Does the picture show the cabinet {i}?" for i in range(1, 7)]
    assert cam.MAX_QUESTIONS == 6


def test_cq_the_kinds_are_new_and_soft():
    assert cam.CHECK_KINDS == ("layout_visible", "layout_out_of_frame") and cam.SOFT == qa.SOFT
    assert cam.FINDING_CODES == {"layout_visible": "VISIBLE_SET_MISSING", "layout_out_of_frame": "PLACE_LAYOUT_BROKEN"}
    assert "place" not in cam.CHECK_KINDS  # no redraw setting or calibration of "place" reaches them
    assert not set(cam.CHECK_KINDS) & {i["kind"] for i in _checklist()}  # no kind in use today


# --- term 4: an invalid or ambiguous state fails closed --------------------------------------------------------------


def _tampered(change):
    st = solve(sh004())
    change(st)
    return st


INVALID = {
    "not a dict": lambda: "solved",
    "none": lambda: None,
    "another schema": lambda: _tampered(lambda s: s.update(schema="rc4.shot_state.v0")),
    "status unknown with data": lambda: _tampered(lambda s: s.update(status="unknown")),
    "solved with an unknown": lambda: _tampered(lambda s: s.update(unknown={"code": "x", "detail": "x"})),
    "no wall": lambda: _tampered(lambda s: s["camera"].update(faces=None)),
    "close with assertions": lambda: _tampered(lambda s: s["camera"].update(sizeClass="close")),
    # the window may show (mayShow): asserted in frame or out of it, it is in neither list
    "visible not in frame": lambda: _tampered(lambda s: s["asserted"].update(visible=["obj_window"])),
    "out of frame not out": lambda: _tampered(lambda s: s["asserted"].update(outOfFrame=["obj_window"])),
    "one id both ways": lambda: _tampered(lambda s: (s["asserted"].update(outOfFrame=["obj_bed"]),
                                                     s["visibility"]["outOfFrame"].append("obj_bed"))),
    "an unlabelled object": lambda: _tampered(lambda s: s["labels"].update(obj_bed="  ")),
    "a list that is not": lambda: _tampered(lambda s: s["asserted"].update(visible="obj_bed")),
    "no labels": lambda: _tampered(lambda s: s.update(labels=None)),
}


@pytest.mark.parametrize("case", sorted(INVALID))
def test_term4_an_invalid_state_asks_nothing(case):
    state = INVALID[case]()
    checklist = _checklist()
    assert cam.camera_questions(state) == []
    assert cam.with_camera_questions(checklist, state) == checklist


# --- term 1 and Q-1: the existing checklist is untouched ------------------------------------------------------------


def test_cq8_todays_nine_questions_stay_byte_identical_and_new_ones_follow():
    checklist = _checklist()
    before = json.dumps(checklist, ensure_ascii=False)
    out = cam.with_camera_questions(checklist, solve(sh004()))
    assert json.dumps(out[:9], ensure_ascii=False) == before == json.dumps(checklist, ensure_ascii=False)
    assert [list(i) for i in out[:9]] == [list(i) for i in checklist]  # key order too
    assert out[9:] == [{"id": "q10", **_q("layout_visible", "bed", ["obj_bed"])},
                       {"id": "q11", **_q("layout_out_of_frame", "desk", ["obj_desk"])}]
    assert len({i["id"] for i in out}) == len(out)


def test_cq9_no_plan_check_stays_none_and_an_unknown_state_adds_nothing():
    assert cam.with_camera_questions(None, solve(sh004())) is None
    checklist = _checklist()
    out = cam.with_camera_questions(checklist, solve(sh006()))  # walls_disagree
    assert out == checklist and out is not checklist


@pytest.mark.parametrize("bad", [[{"id": "x1", "question": "?"}], [{"id": "q1"}, {"id": "q1"}], ["q1"],
                                 [{"question": "no id"}], [{"id": "q0"}]])
def test_cq9_a_checklist_without_unique_q_ids_gets_no_question(bad):
    out = cam.with_camera_questions(bad, solve(sh004()))
    assert out == bad and out is not bad
    assert cam.with_camera_questions(("not", "a list"), solve(sh004())) == ("not", "a list")


def test_cq9_an_empty_checklist_stays_empty_and_gaps_continue_after_the_last():
    empty = []
    out = cam.with_camera_questions(empty, solve(sh004()))
    assert out == [] and out is not empty  # F-4 (E3-2.1): a camera question never creates a check
    gappy = [{"id": "q2", "kind": "text"}, {"id": "q7", "kind": "text"}]
    assert [i["id"] for i in cam.with_camera_questions(gappy, solve(sh004()))] == ["q2", "q7", "q8", "q9"]


def test_cq10_nothing_changes_its_inputs_and_the_result_shares_nothing():
    checklist, state = _checklist(), solve(sh004())
    before = copy.deepcopy((checklist, state))
    out = cam.with_camera_questions(checklist, state)
    cam.camera_questions(state)
    assert (checklist, state) == before
    out[0]["question"] = "changed"
    out[-1]["objectIds"].append("x")
    out[-2]["kind"] = "changed"
    assert (checklist, state) == before


# --- term 2: never hard, so no anchoring, escalation or redraw change ------------------------------------------------


def _reply(items, camera_answer):
    answers = []
    for it in items:
        if it["kind"] in cam.CHECK_KINDS:
            answers.append({"id": it["id"], "answer": camera_answer, "seen": "a room"})
        else:
            answers.append({"id": it["id"], "answer": it["expect"], "seen": ""})
    return {"answers": answers}


@pytest.mark.parametrize("structured", [False, True])
@pytest.mark.parametrize("camera_answer", ["yes", "no", "unsure", None])
def test_cq11_a_camera_finding_is_soft_and_never_makes_a_frame_hard(structured, camera_answer):
    items = cam.with_camera_questions(_checklist(), solve(sh004()))
    verdict = qa.judge(items, _reply(items, camera_answer), structured=structured)
    camera = [f for f in verdict["findings"] if f["kind"] in cam.CHECK_KINDS]
    assert verdict["level"] in ("ok", "soft") and all(f["severity"] == "soft" for f in verdict["findings"])
    assert len(camera) == (1 if camera_answer in ("yes", "no") else 0)  # one of the two is wrong either way
    check = {"findings": verdict["findings"], "level": verdict["level"]}
    assert qa.blocking_findings(check, set(cam.CHECK_KINDS)) == []  # no redraw, even if configured
    assert frame_handler._anchorable({"visualQa": check}) is True  # the frame still anchors the next shot


def test_cq11_the_camera_finding_names_its_kind_and_correction():
    items = cam.with_camera_questions(_checklist(), solve(sh004()))
    verdict = qa.judge(items, _reply(items, "yes"), structured=True)
    assert [(f["id"], f["kind"], f["severity"], f["correction"]) for f in verdict["findings"]] == [
        ("q11", "layout_out_of_frame", "soft", "redraw without the desk: it is behind the camera in this shot")]


# --- the check's other readers ---------------------------------------------------------------------------------------


def test_cq13_the_payload_sends_the_questions_without_their_answers():
    items = cam.with_camera_questions(_checklist(), solve(sh004()))
    payload = qa.payload("keyframe", items, ["background"], structured=True)
    assert payload["questions"][-2:] == [{"id": "q10", "question": "Does the picture show the bed?"},
                                         {"id": "q11", "question": "Does the picture show the desk?"}]
    assert "yes" not in json.dumps(payload["questions"][-2:]) and "objectIds" not in json.dumps(payload)


def test_cq14_calibration_rows_carry_the_new_kinds():
    items = cam.with_camera_questions(_checklist(), solve(sh004()))
    rows = qa.calibration_rows("keyframe", "SH004", {"items": items, "answers": _reply(items, "no")["answers"]})
    assert [(r["id"], r["kind"], r["model"]) for r in rows if r["kind"] in cam.CHECK_KINDS] == [
        ("q10", "layout_visible", "fail"), ("q11", "layout_out_of_frame", "pass")]


ID_PATTERN = re.compile(r"\b(obj|z|C|view|env|room|ext)_\w+")
COMPASS_WORDS = re.compile(r"\b(north|south|east|west)\b", re.I)


def test_cq15_no_id_and_no_compass_word_in_any_question_or_correction():
    states = [solve(sh004()), solve(sh004(size="WS")), solve(frame("z_window", size="WS", cast=[], zones={})),
              _f1(), _f1(size="WS"), solve(sh004(angle="top"))]
    texts = [q[k] for st in states for q in cam.camera_questions(st) for k in ("question", "correction")]
    assert texts and not any(ID_PATTERN.search(t) or COMPASS_WORDS.search(t) for t in texts)


def test_cq16_the_questions_read_no_scene_graph():
    camera_keys = {k for k in inventory() if k.startswith("app/core/rc3_camera.py::")}
    assert camera_keys == {"app/core/rc3_camera.py::first_frame"}


# --- E3-2.1 (F-1..F-5, owner decisions 2026-11-18): the fix round after the E3-2 acceptance audit ---------------------


def _asked(st):
    return [(q["kind"], q["question"], q["objectIds"]) for q in cam.camera_questions(st)]


def _no_questions(st):
    """Fail closed: no question, no exception, and the checklist comes back equal and unshared."""
    checklist = _checklist()
    assert cam.camera_questions(st) == []
    out = cam.with_camera_questions(checklist, st)
    assert out == checklist and out is not checklist


def _at(st, path):
    target = st
    for key in path[:-1]:
        target = target[key]
    return target


MISSING = object()


def _put(st, path, value):
    target = _at(st, path)
    if value is MISSING:
        target.pop(path[-1], None)
    else:
        target[path[-1]] = value


BAD_LISTS = {"missing": MISSING, "None": None, "a string": "obj_bed", "an int": 5, "a dict": {"obj_bed": 1},
             "a nested list": [["obj_bed"]], "an int element": [3], "an empty ID": [""], "a malformed ID": ["OBJ BED"],
             "a trailing newline": ["obj_bed\n"], "a duplicate ID": ["obj_bed", "obj_bed"]}


@pytest.mark.parametrize("bad", sorted(BAD_LISTS))
@pytest.mark.parametrize("key", ["full", "mayShow", "edge", "outOfFrame", "unplaced"])
def test_f1_every_visibility_list_is_checked(key, bad):
    st = solve(sh004(size="WS"))  # every list in use: full, edge, outOfFrame (mayShow and unplaced empty)
    _put(st, ("visibility", key), BAD_LISTS[bad])
    _no_questions(st)


@pytest.mark.parametrize("bad", sorted(BAD_LISTS))
@pytest.mark.parametrize("key", ["visible", "outOfFrame"])
def test_f1_the_asserted_lists_are_checked(key, bad):
    st = solve(sh004())
    _put(st, ("asserted", key), BAD_LISTS[bad])
    _no_questions(st)


def test_f1_c1_a_missing_or_malformed_may_show_list_no_longer_breaks_a3():
    """The audit's C1: each of these used to ask "the air conditioner?" out of frame while its namesake may show."""
    for change in (lambda s: s["visibility"].pop("mayShow"), lambda s: s["visibility"].update(mayShow=None),
                   lambda s: s["visibility"].update(mayShow="obj_air_conditioner"),
                   lambda s: s["labels"].pop("obj_air_conditioner")):
        st = solve(sh004())
        change(st)
        _no_questions(st)


BAD_LABELS = {"missing": MISSING, "None": None, "an int": 7, "empty": "", "blank": "  ", "a list": ["bed"],
              "a dict": {"name": "bed"}}


@pytest.mark.parametrize("bad", sorted(BAD_LABELS))
@pytest.mark.parametrize("key", ["full", "mayShow", "edge", "outOfFrame"])
def test_f1_every_listed_object_needs_a_string_label(key, bad):
    st = solve(sh004()) if key in ("full", "mayShow", "outOfFrame") else solve(sh004(size="WS"))
    _put(st, ("labels", st["visibility"][key][0]), BAD_LABELS[bad])
    _no_questions(st)


def test_f1_c2_malformed_labels_and_lists_never_raise():
    """The audit's C2: each of these used to raise from both functions."""
    for change in (lambda s: s["labels"].update(obj_bed=7), lambda s: s["visibility"].update(mayShow=[["x"]]),
                   lambda s: s["visibility"].update(mayShow=5)):
        st = solve(sh004())
        change(st)
        _no_questions(st)


def _b1():
    """The E3-2.1 audit's B1: an unplaced chair named "door" may be anywhere, so the door behind the camera is not asked."""
    room = f1_room()
    next(o for o in room["version"]["objects"] if o["objectId"] == "obj_chair")["name"] = "door"
    return cam.solve(frame("C_HOST", size="WS", cast=["C_HOST"], zones={"C_HOST": "z_desk"}), room, [])


def test_r1_b1_a_missing_unplaced_label_gives_no_question_at_all():
    st = _b1()
    assert st["visibility"]["unplaced"] == ["obj_chair"] and st["labels"]["obj_chair"] == "door"
    asked = _asked(st)
    assert asked and not any(q == "Does the picture show the door?" for _k, q, _i in asked)  # A-3 holds
    del st["labels"]["obj_chair"]
    _no_questions(st)  # E3-2.1 asked "the door?" here


@pytest.mark.parametrize("key", ["full", "mayShow", "edge", "outOfFrame", "unplaced"])
def test_r1_t1_an_orphan_label_gives_no_question(key):
    """An object dropped from its list while its label stays (the audit's C-A) is ambiguous."""
    st = _f1(size="WS") if key in ("edge", "unplaced") else solve(sh004())
    assert st["visibility"][key]
    st["visibility"][key].pop()
    _no_questions(st)


def test_r1_t1_the_audits_orphan_air_conditioner():
    st = solve(sh004())
    st["visibility"]["mayShow"].remove("obj_air_conditioner")  # E3-2.1 then asked "the air conditioner?" out of frame
    _no_questions(st)


@pytest.mark.parametrize("key", ["full", "mayShow", "edge", "outOfFrame", "unplaced"])
def test_r1_t2_a_missing_label_in_any_list_gives_no_question(key):
    st = _f1(size="WS") if key in ("edge", "unplaced") else solve(sh004())
    del st["labels"][st["visibility"][key][0]]
    _no_questions(st)


def test_r1_t2_an_extra_label_for_no_listed_object_gives_no_question():
    st = solve(sh004())
    st["labels"]["obj_ghost"] = "ghost"
    _no_questions(st)


def test_r1_t3_an_unplaced_label_may_be_empty_but_must_be_a_string():
    st = _f1(size="WS")
    asked = cam.camera_questions(st)
    st["labels"]["obj_chair"] = ""
    assert cam.camera_questions(st) == asked  # a nameless object cannot share a name
    for bad in (None, 7, ["chair"]):
        st["labels"]["obj_chair"] = bad
        _no_questions(st)


HUGE = 10 ** 5000  # past Python 3.11's default int/str digit limit


@pytest.mark.parametrize("value", [[HUGE], [HUGE, HUGE], [1.5], [True], ["obj_bed", HUGE]])
@pytest.mark.parametrize("path", [("visibility", k) for k in ("full", "mayShow", "edge", "outOfFrame", "unplaced")]
                         + [("asserted", "visible"), ("asserted", "outOfFrame")])
def test_r2_t4_oversized_or_odd_list_elements_never_raise(path, value):
    st = solve(sh004())
    _put(st, path, value)
    _no_questions(st)  # E3-2.1 raised ValueError on HUGE


@pytest.mark.parametrize("bad_id", ["OBJ BED", "obj_bed\n", "obj-bed", "bed", "obj_" + "a" * 81])
@pytest.mark.parametrize("key", ["full", "mayShow", "edge", "outOfFrame", "unplaced"])
def test_r2_a_malformed_id_is_refused_even_when_labelled_consistently(key, bad_id):
    """The ID's form is checked on its own: the label check cannot stand in for it."""
    st = _f1(size="WS") if key in ("edge", "unplaced") else solve(sh004())
    old = st["visibility"][key][0]
    st["visibility"][key][0] = bad_id
    st["labels"][bad_id] = st["labels"].pop(old)
    for k in ("visible", "outOfFrame"):
        st["asserted"][k] = [bad_id if i == old else i for i in st["asserted"][k]]
    _no_questions(st)


def test_r2_t5_question_numbers_are_bounded_to_nine_digits():
    st = solve(sh004())
    for bad in ("q" + "1" * 5000, "q1234567890"):
        checklist = [{"id": "q1", "kind": "text"}, {"id": bad, "kind": "text"}]
        out = cam.with_camera_questions(checklist, st)  # E3-2.1 raised ValueError on the first
        assert out == checklist and out is not checklist
    out = cam.with_camera_questions([{"id": "q999999999", "kind": "text"}], st)
    assert [i["id"] for i in out] == ["q999999999", "q1000000000", "q1000000001"]


@pytest.mark.parametrize("key", ["camera", "room", "visibility", "asserted", "labels"])
@pytest.mark.parametrize("bad", [MISSING, None, [], "x", 3])
def test_f1_every_part_of_the_state_must_be_a_dict(key, bad):
    st = solve(sh004())
    _put(st, (key,), bad)
    _no_questions(st)


@pytest.mark.parametrize("change", ["schema missing", "status missing", "unknown missing is fine", "sizeClass missing",
                                    "faces missing", "an object in two lists"])
def test_f1_missing_keys_and_ambiguity(change):
    st = solve(sh004())
    if change == "schema missing":
        st.pop("schema")
    elif change == "status missing":
        st.pop("status")
    elif change == "unknown missing is fine":
        st.pop("unknown")  # .get gives None, the same as solve's None
        assert cam.camera_questions(st)
        return
    elif change == "sizeClass missing":
        st["camera"].pop("sizeClass")
    elif change == "faces missing":
        st["camera"].pop("faces")
    else:
        st["visibility"]["unplaced"].append("obj_bed")  # in frame and unplaced at once
    _no_questions(st)


def test_f1_data_that_is_not_plain_json_is_never_read():
    for change in (lambda s: s.update(extra=object()), lambda s: s["labels"].update(obj_bed={"bed"}),
                   lambda s: s["visibility"].update(full=("obj_bed",)), lambda s: s.update(self=s),
                   lambda s: s.update(deep=_nested(40)), lambda s: s.update({1: "x"})):
        st = solve(sh004())
        change(st)
        assert cam.camera_questions(st) == []
        checklist = _checklist()
        assert cam.with_camera_questions(checklist, st) == checklist


def _nested(depth):
    value: object = "x"
    for _ in range(depth):
        value = [value]
    return value


def test_f1_a_checklist_that_is_not_plain_json_comes_back_as_given():
    odd = [*_checklist(), object()]
    assert cam.with_camera_questions(odd, solve(sh004())) is odd
    loop: list = []
    loop.append(loop)
    assert cam.with_camera_questions(loop, solve(sh004())) is loop


def _valid_for_questions(st):
    """T-6 (E3-2.2): the owner's F-1/F-2 and R-1 as written, kept apart from the module's code."""
    if not isinstance(st, dict) or st.get("schema") != "rc4.shot_state.v1" or st.get("status") != "solved":
        return False
    if st.get("unknown") is not None or not isinstance(st.get("room"), dict) or st["room"].get("approval") != "approved":
        return False
    cam_, vis_, ass_, lab_ = st.get("camera"), st.get("visibility"), st.get("asserted"), st.get("labels")
    if not all(type(x) is dict for x in (cam_, vis_, ass_, lab_)):
        return False
    if cam_.get("faces") not in ("N", "E", "S", "W") or cam_.get("sizeClass") not in ("wide", "medium"):
        return False
    ids = re.compile(r"obj_[a-z0-9_]{1,80}")
    lists = [vis_.get(k) for k in ("full", "mayShow", "edge", "outOfFrame", "unplaced")]
    lists += [ass_.get("visible"), ass_.get("outOfFrame")]
    if not all(type(x) is list and all(type(i) is str and ids.fullmatch(i) for i in x) and len(set(x)) == len(x)
               for x in lists):
        return False
    every = [i for x in lists[:5] for i in x]
    if len(set(every)) != len(every) or not set(lists[5]) <= set(lists[0]) or not set(lists[6]) <= set(lists[3]):
        return False
    if set(lab_) != set(every) or not all(isinstance(lab_[i], str) for i in every):  # R-1: exactly the listed objects
        return False
    return all(lab_[i].strip() for x in lists[:4] for i in x)


def _a3_holds(st, questions):
    """T-6 (E3-2.2): A-3 checked on its own: no out-of-frame name names an object in frame, that may show, at an edge
    or unplaced; and every asked ID is asserted for its kind."""
    def norm(s):
        return " ".join(str(s).split()).casefold()
    shown = {norm(st["labels"][i]) for k in ("full", "mayShow", "edge", "unplaced") for i in st["visibility"][k]}
    for q in questions:
        name = norm(q["question"][len("Does the picture show the "):-1])
        if q["kind"] == "layout_out_of_frame" and name in shown:
            return False
        source = st["asserted"]["visible" if q["kind"] == "layout_visible" else "outOfFrame"]
        if not set(q["objectIds"]) <= set(source):
            return False
    return True


def test_f1_fuzz_no_question_from_a_malformed_state_and_no_exception():
    rng = random.Random(20261118)
    bases = [solve(sh004()), solve(sh004(size="WS")), solve(frame("z_window", size="WS", cast=[], zones={})), _f1(),
             _f1(size="WS")]
    values = [MISSING, None, "", "x", 0, 7, [], {}, [None], ["obj_bed"], ["OBJ"], [["obj_bed"]], {"a": 1}, "approved",
              "draft", "solved", "unknown", "W", "close", "medium", ["obj_bed", "obj_bed"], "obj_bed\n", [HUGE], HUGE,
              "door", "air conditioner"]
    paths = [(k,) for k in ("schema", "status", "unknown", "camera", "room", "visibility", "asserted", "labels")]
    paths += [("camera", k) for k in ("faces", "sizeClass")] + [("room", "approval")]
    paths += [("visibility", k) for k in ("full", "mayShow", "edge", "outOfFrame", "unplaced")]
    paths += [("asserted", k) for k in ("visible", "outOfFrame")]
    produced = refused = 0
    for _ in range(3000):
        st = copy.deepcopy(rng.choice(bases + [_b1()]))
        for _m in range(rng.randint(1, 3)):
            labels, seen = st.get("labels"), st.get("visibility")
            if rng.random() < 0.15 and isinstance(seen, dict):  # an orphan: drop an object, keep its label
                lists = [v for v in seen.values() if isinstance(v, list) and v]
                if lists:
                    rng.choice(lists).pop()
                continue
            path = rng.choice(paths + ([("labels", i) for i in list(labels)[:6]] if isinstance(labels, dict) else []))
            value = rng.choice(values)
            try:
                _put(st, path, value if value is MISSING else copy.deepcopy(value))
            except (TypeError, KeyError, AttributeError):
                pass  # a parent an earlier change already broke
        questions = cam.camera_questions(st)  # must never raise
        cam.with_camera_questions(_checklist(), st)
        if questions:
            produced += 1
            assert _valid_for_questions(st) and _a3_holds(st, questions)
        else:
            refused += 1
    assert produced and refused  # both sides were reached


@pytest.mark.parametrize("approval", ["approved", "draft", "deprecated", None, "Approved", ["approved"], MISSING])
def test_f2_only_an_approved_room_is_asked_about(approval):
    st = solve(sh004())
    _put(st, ("room", "approval"), approval)
    if approval == "approved":
        assert cam.camera_questions(st)
    else:
        _no_questions(st)


def test_f2_a_draft_room_solves_but_is_never_asked_about():
    room = narin_room()
    room["approval"] = "draft"
    st = cam.solve(sh004(), room, narin_views())
    assert st["status"] == "solved" and st["room"]["approval"] == "draft"  # the solver still solves it (E3-D3)
    _no_questions(st)
    room.pop("approval")
    _no_questions(cam.solve(sh004(), room, narin_views()))


def _c4_room():
    """The audit's C4: lamps at W order 1 and 5, the bed at W 3, and a lamp on E behind the camera."""
    room = narin_room()
    room["version"]["objects"] = [
        _obj("obj_lamp_a", "lamp", "functional", "fixed", "W", 1),
        _obj("obj_shelf", "shelf", "furniture", "movable", "W", 2),
        _obj("obj_bed", "bed", "furniture", "movable", "W", 3),
        _obj("obj_rack", "rack", "furniture", "movable", "W", 4),
        _obj("obj_lamp_b", "lamp", "functional", "fixed", "W", 5),
        _obj("obj_lamp_c", "lamp", "functional", "fixed", "E", 1),
    ]
    return room


def test_f3_c4_the_lamps_on_the_faced_wall_may_show_so_the_lamp_behind_is_not_asked():
    st = cam.solve(sh004(), _c4_room(), narin_views())
    assert vis(st)["full"] == ["obj_bed"]
    assert vis(st)["mayShow"] == ["obj_lamp_a", "obj_shelf", "obj_rack", "obj_lamp_b"]  # every other W object
    assert vis(st)["outOfFrame"] == ["obj_lamp_c"] and st["asserted"]["outOfFrame"] == ["obj_lamp_c"]  # still out
    assert _asked(st) == [("layout_visible", "Does the picture show the bed?", ["obj_bed"])]


def _lamp_room(where):
    """A lamp behind the camera (E) and a lamp of the same name somewhere the camera may see it."""
    room = narin_room()
    objects, zones = room["version"]["objects"], room["version"]["zones"]
    objects.append(_obj("obj_lamp_e", "lamp", "functional", "fixed", "E", 3))
    named = {"full": "obj_bed", "mayShow neighbour": "obj_air_conditioner", "mayShow side": "obj_window",
             "edge": "obj_window"}
    if where in named:
        next(o for o in objects if o["objectId"] == named[where])["name"] = "lamp"
    elif where == "mayShow beyond":
        objects.append(_obj("obj_lamp_w", "lamp", "functional", "fixed", "W", 4))  # two along from the bed
    elif where == "mayShow loose":
        objects.append(_obj("obj_lamp_loose", "lamp", "functional", "movable", None, None, essential=False))
        next(z for z in zones if z["zoneId"] == "z_bed")["anchors"].append("obj_lamp_loose")
    elif where == "unplaced":
        objects.append(_obj("obj_lamp_free", "lamp", "functional", "movable", None, None, essential=False))
    return room


@pytest.mark.parametrize("where", ["full", "mayShow neighbour", "mayShow beyond", "mayShow side", "mayShow loose",
                                   "edge", "unplaced"])
def test_f3_a3_a_name_that_may_show_anywhere_is_never_asked_out_of_frame(where):
    st = cam.solve(sh004(size="WS" if where == "edge" else "MS"), _lamp_room(where), narin_views())
    assert "obj_lamp_e" in st["asserted"]["outOfFrame"]  # the lamp behind the camera is still out of frame...
    assert not any(k == "layout_out_of_frame" and q == "Does the picture show the lamp?" for k, q, _ in _asked(st))
    control = cam.solve(sh004(size="WS" if where == "edge" else "MS"), _lamp_room("none"), narin_views())
    # T-7 (E3-2.2): ...and is asked, in the same shot, when nothing else is named lamp
    assert ("layout_out_of_frame", "Does the picture show the lamp?", ["obj_lamp_e"]) in _asked(control)


def test_f3_without_a_namesake_the_lamp_behind_the_camera_is_asked():
    st = cam.solve(sh004(), _lamp_room("none"), narin_views())
    assert ("layout_out_of_frame", "Does the picture show the lamp?", ["obj_lamp_e"]) in _asked(st)


def test_f3_a_zone_anchored_object_with_no_wall_may_show_in_wide_and_top_down_shots():
    room = _lamp_room("mayShow loose")  # the lamp is anchored by z_bed and stands against no wall
    for f in (sh004(size="WS"), frame("z_window", angle="top", cast=[], zones={})):
        st = cam.solve(f, room, narin_views())
        assert "obj_lamp_loose" in vis(st)["mayShow"] and "obj_lamp_loose" not in vis(st)["outOfFrame"]
    own_zone = cam.solve(frame("z_bed", angle="top", cast=[], zones={}), room, narin_views())
    assert "obj_lamp_loose" in vis(own_zone)["full"] and "obj_lamp_loose" not in vis(own_zone)["mayShow"]


def test_f5_ids_are_matched_in_full():
    for bad in ("q3\n", " q3", "q3 ", "Q3", "q03"):
        checklist = [{"id": "q1", "kind": "text"}, {"id": bad, "kind": "text"}]
        out = cam.with_camera_questions(checklist, solve(sh004()))
        assert out == checklist and out is not checklist


def _crowded_room():
    """Eight assertable objects on W and eight on E: more than the cap on both sides."""
    objects = ([_obj(f"obj_w{i}", f"shelf {i}", "furniture", "movable", "W", i) for i in range(1, 9)]
               + [_obj(f"obj_e{i}", f"cabinet {i}", "furniture", "movable", "E", i) for i in range(1, 9)])
    return {"envId": "env", "roomId": "room", "layoutVersion": 1, "approval": "approved",
            "version": {"objects": objects, "zones": []}}


def test_f5_a_second_call_adds_nothing_and_the_cap_holds():
    st = cam.solve(frame("obj_w1", size="WS", cast=[], zones={}), _crowded_room(), [])
    once = cam.with_camera_questions(_checklist(), st)
    twice = cam.with_camera_questions(once, st)
    assert twice == once and twice is not once
    for kind in cam.CHECK_KINDS:  # T-8 (E3-2.2): the cap is really reached, and a second call never passes it
        assert sum(1 for i in once if i["kind"] == kind) == cam.MAX_QUESTIONS
        assert sum(1 for i in twice if i["kind"] == kind) == cam.MAX_QUESTIONS


def test_t9_a_nested_checklist_is_copied_deeply():
    checklist = [{"id": "q1", "kind": "crowd", "severity": "hard", "question": "?", "expect": "yes", "correction": "x",
                  "names": ["Mira"], "count": 1}]
    out = cam.with_camera_questions(checklist, solve(sh004()))
    out[0]["names"].append("Eunho")
    assert checklist[0]["names"] == ["Mira"]


def test_t9_the_cap_follows_wall_order_not_ids_or_names():
    names = ["shelf h", "shelf c", "shelf a", "shelf g", "shelf b", "shelf f", "shelf e", "shelf d"]
    objects = [_obj(f"obj_w{9 - i}", names[i - 1], "furniture", "movable", "W", i) for i in range(1, 9)]
    room = {"envId": "env", "roomId": "room", "layoutVersion": 1, "approval": "approved",
            "version": {"objects": objects, "zones": []}}
    st = cam.solve(frame("obj_w8", size="WS", cast=[], zones={}), room, [])
    asked = [q["question"] for q in cam.camera_questions(st) if q["kind"] == "layout_visible"]
    assert asked == [f"Does the picture show the {n}?" for n in names[:6]]  # orders 1-6; not IDs, not names


def test_t9_whitespace_in_a_name_is_collapsed_in_the_question():
    room = narin_room()
    next(o for o in room["version"]["objects"] if o["objectId"] == "obj_bed")["name"] = "  single \t  bed "
    st = cam.solve(sh004(), room, narin_views())
    assert cam.camera_questions(st)[0]["question"] == "Does the picture show the single bed?"


def test_f5_a_checklist_that_already_holds_a_camera_question_gets_none():
    for kind in cam.CHECK_KINDS:
        checklist = [*_checklist(), {"id": "q10", "kind": kind, "severity": "soft", "question": "?", "expect": "yes",
                                     "correction": "x"}]
        out = cam.with_camera_questions(checklist, solve(sh004()))
        assert out == checklist and out is not checklist


# --- E3-2.3 (K-1, owner decision 2026-11-18): no __eq__ is ever called on an unchecked value -------------------------


class _RaisingMeta(type):
    """The E3-2.2 audit's C-1: a metaclass whose __eq__ raises (so `type(v) in (...)` would raise)."""

    def __eq__(cls, other):
        raise ZeroDivisionError("metaclass __eq__")

    __hash__ = type.__hash__


class _Odd(metaclass=_RaisingMeta):
    pass


class _RaisingHashMeta(type):
    def __eq__(cls, other):
        raise ZeroDivisionError("metaclass __eq__")

    def __hash__(cls):
        raise ZeroDivisionError("metaclass __hash__")


class _Odder(metaclass=_RaisingHashMeta):
    pass


class _EvilStr(str):
    def __eq__(self, other):
        raise ZeroDivisionError("str subclass __eq__")

    __hash__ = str.__hash__


class _MyList(list):
    pass


class _MyDict(dict):
    pass


class _MyInt(int):
    pass


def _deep(value, depth=5):
    for _ in range(depth):
        value = {"x": [value]}
    return value


K_PLACES = {
    "an unrelated key": lambda s, v: s.update(extra=v),
    "a label": lambda s, v: s["labels"].update(obj_bed=v),
    "a visibility list element": lambda s, v: s["visibility"]["mayShow"].append(v),
    "an asserted list element": lambda s, v: s["asserted"]["visible"].append(v),
    "five levels down": lambda s, v: s.update(extra=_deep(v)),
}


@pytest.mark.parametrize("make", [_Odd, _Odder], ids=["eq raises", "eq and hash raise"])
@pytest.mark.parametrize("place", sorted(K_PLACES))
def test_k_t1_t2_a_raising_metaclass_value_never_raises_and_asks_nothing(place, make):
    st = solve(sh004())
    K_PLACES[place](st, make())
    assert cam.camera_questions(st) == []
    checklist = _checklist()
    assert cam.with_camera_questions(checklist, st) == checklist


@pytest.mark.parametrize("make", [_Odd, _Odder], ids=["eq raises", "eq and hash raise"])
def test_k_t1_t2_a_raising_metaclass_value_in_a_checklist_comes_back_as_given(make):
    odd_item = [*_checklist(), make()]
    assert cam.with_camera_questions(odd_item, solve(sh004())) is odd_item
    odd_value = [*_checklist()[:1], {**_checklist()[1], "names": [make()]}]
    assert cam.with_camera_questions(odd_value, solve(sh004())) is odd_value


@pytest.mark.parametrize("value", [_EvilStr("bed"), _MyList(["obj_bed"]), _MyDict(a=1), _MyInt(3)],
                         ids=["str subclass with a raising __eq__", "list subclass", "dict subclass", "int subclass"])
@pytest.mark.parametrize("place", ["an unrelated key", "a label", "five levels down"])
def test_k_t3_subclasses_of_the_plain_types_are_refused(place, value):
    st = solve(sh004())
    K_PLACES[place](st, value)
    assert cam.camera_questions(st) == []
    checklist = _checklist()
    assert cam.with_camera_questions(checklist, st) == checklist


def test_k_t4_the_audits_c1_reproduction():
    st = {**solve(sh004()), "x": _Odd()}
    assert cam.camera_questions(st) == []
    assert cam.with_camera_questions([_Odd()], solve(sh004()))[0].__class__ is _Odd  # returned as given


def test_k_t5_a_valid_state_and_the_real_checklist_are_unchanged():
    st, checklist = solve(sh004()), _checklist()
    out = cam.with_camera_questions(checklist, st)
    assert json.dumps(out[:9], ensure_ascii=False) == json.dumps(checklist, ensure_ascii=False)
    assert [i["id"] for i in out[9:]] == ["q10", "q11"] and cam.camera_questions(st)
