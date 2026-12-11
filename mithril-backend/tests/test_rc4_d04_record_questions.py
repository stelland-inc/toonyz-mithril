"""D-04 (S3-316, M10; CD-72): the keyframe and clip checks ask about each character's approved Step 3 record (hair,
outfit, marks, a hidden face), warn-only, only for approved values.

The builder (``app.core.rc4_record_check_questions``), the four checklists (v1 and v2, keyframe and clip) given approved
looks, and the handlers with real packages: built through the entry point from the Step 3 store of the A-19 tests
(QA-S1 episode 1, records changed and approved through the store; C-06's episodes), read through C-06's reader and C-07's
gated package reader. The off-identity against the base is ``tests/test_rc4_d04_record_questions_off_baseline.py``.
Offline and $0: the vision model is a fake.
"""

from __future__ import annotations

import copy
import json
import logging

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_visual_qa as vq
from app.core import rc4_approved_look as L
from app.core import rc4_record_check_questions as R
from tests import test_rc4_render_c06_look_off as c06_off

LOOK = {"parts": {"hairColour": "black", "hairStyle": "long, tied back", "eyes": "dark brown", "build": "slim",
                  "marks": "a thin scar on the chin", "outfit": "school uniform", "accessories": "a silver ring",
                  "face": "round", "skin": "pale", "apparentAge": "17"}, "faceHidden": False}
HIDDEN = {**LOOK, "faceHidden": True}


def _doc(graph=None):
    return {"sceneGraphs": {"SC1": {"graph": graph or c06_off.graph()}}, "sceneGraphDigest": "d",
            "directionDigest": "d", "assets": copy.deepcopy(c06_off.ASSETS)}


def _plain(items):
    """The questions without their numbers, to compare two checklists whose numbering differs."""
    return [{k: v for k, v in i.items() if k != "id"} for i in items]


def _record(items):
    return [i for i in items if i["kind"] in R.KINDS]


def _rows(items):
    return [(i["kind"], i["question"]) for i in items]


# --- the builder ----------------------------------------------------------------------------------------------------------


def test_a_keyframe_asks_hair_outfit_and_marks_in_the_approved_words_soft():
    got = R.items("P1", "Mira", LOOK, clip=False, costume=True, face_asked=False)
    assert got == [
        {"kind": "record_hair", "severity": "soft", "question": "Does Mira's hair look like this: black, long, tied back?",
         "expect": "yes", "correction": "redraw with Mira's hair as approved: black, long, tied back", "about": "P1",
         "hair": "black, long, tied back"},
        {"kind": "record_outfit", "severity": "soft", "question": "Is Mira wearing this: school uniform?", "expect": "yes",
         "correction": "redraw with Mira in the approved outfit: school uniform", "about": "P1"},
        {"kind": "record_marks", "severity": "soft",
         "question": "Does Mira show these marks: a thin scar on the chin? (unsure if that part of Mira is not in view)",
         "expect": "yes", "correction": "redraw with Mira's marks as approved: a thin scar on the chin", "about": "P1",
         "unsure_ok": True},
    ]


def test_the_hair_words_are_c06_s_line_words():
    assert f"hair {R.hair_of(LOOK)};" in L.body(LOOK)
    assert R.hair_of({"parts": {"hairStyle": "a bob."}}) == "a bob"
    assert R.hair_of({"parts": {"hairColour": "red"}}) == "red" and R.hair_of({"parts": {}}) == ""
    assert R.hair_of({}) == ""


def test_a_clip_asks_the_same_values_throughout_the_clip():
    got = R.items("P1", "Mira", HIDDEN, clip=True, costume=True, face_asked=False)
    assert _rows(got) == [
        ("record_hair", "Does Mira's hair look like this throughout the clip: black, long, tied back?"),
        ("record_outfit", "Does Mira wear this throughout the clip: school uniform?"),
        ("record_face_hidden", "Does Mira's face stay hidden throughout the clip (seen from behind, in shadow, or out "
                               "of frame)?"),
    ]
    assert [i["correction"] for i in got] == [
        "regenerate from a keyframe with Mira's approved hair: black, long, tied back",
        "regenerate from a keyframe with Mira in the approved outfit: school uniform",
        "regenerate with Mira's face hidden throughout: from behind, in shadow, or out of frame"]
    marks = R.items("P1", "Mira", LOOK, clip=True, costume=False, face_asked=False)
    assert _rows(marks)[-1] == ("record_marks", "Does Mira show these marks in the clip: a thin scar on the chin? "
                                                "(unsure if that part of Mira is never in view)")
    assert marks[-1]["correction"] == "regenerate from a keyframe with Mira's marks as approved: a thin scar on the chin"
    assert marks[-1]["unsure_ok"] is True and "record_outfit" not in {i["kind"] for i in marks}


def test_a_hidden_face_gets_no_face_question_and_a_question_that_it_is_hidden():
    got = R.items("P1", "Mira", HIDDEN, clip=False, costume=True, face_asked=False)
    assert [i["kind"] for i in got] == ["record_hair", "record_outfit", "record_face_hidden"]
    assert got[-1]["question"] == "Is Mira's face hidden (seen from behind, in shadow, or out of frame)?"
    assert got[-1]["correction"] == "redraw with Mira's face hidden: from behind, in shadow, or out of frame"
    already = R.items("P1", "Mira", HIDDEN, clip=False, costume=True, face_asked=True)
    assert [i["kind"] for i in already] == ["record_hair", "record_outfit"]
    assert R.hidden_ids({"P1": HIDDEN, "P2": LOOK, "P3": {}, "P4": None}) == {"P1"} and R.hidden_ids(None) == set()


def test_only_stated_values_are_asked_and_never_eyes_face_skin_build_age_or_accessories():
    text = json.dumps(R.items("P1", "Mira", LOOK, clip=False, costume=True, face_asked=False))
    for word in ("dark brown", "slim", "silver ring", "round", "pale", "17"):
        assert word not in text
    assert R.items("P1", "Mira", {"parts": {"eyes": "blue"}, "faceHidden": False}, clip=False, costume=True,
                   face_asked=False) == []
    assert R.items("P1", "Mira", {"parts": {}}, clip=True, costume=True, face_asked=False) == []
    assert R.items("P1", "Mira", {}, clip=False, costume=True, face_asked=True) == []
    only_outfit = R.items("P1", "Mira", {"parts": {"outfit": "a coat."}}, clip=False, costume=True, face_asked=False)
    assert _rows(only_outfit) == [("record_outfit", "Is Mira wearing this: a coat?")]
    assert R.items("P1", "Mira", {"parts": {"outfit": "a coat"}}, clip=False, costume=False, face_asked=False) == []


def test_the_structured_check_asks_for_the_hair_and_garment_reports():
    got = R.items("P1", "Mira", LOOK, clip=False, costume=True, face_asked=False, structured=True)
    assert (got[0]["report"], got[0]["hair"]) == ("hair", "black, long, tied back")
    assert (got[1]["report"], got[1]["costume"]) == ("garments", "school uniform")
    assert "report" not in got[2]
    clip = R.items("P1", "Mira", LOOK, clip=True, costume=True, face_asked=False, structured=True)
    assert [i.get("report") for i in clip] == ["hair", "garments", None]


def test_the_record_writes_every_key_and_lists_only_record_question_ids():
    found = L.record(job_id="j", sources=[{"id": "P1", "version": 2}], fallback=[{"id": "P2", "reason": "no_record"}])
    asked = [{"id": "q1", "kind": "crowd"}, {"id": "q2", "kind": "record_hair"}, {"id": "q3", "kind": "record_marks"},
             {"id": "q4", "kind": "record_outfit"}, {"id": "q5", "kind": "record_face_hidden"}, {"id": "q6", "kind": "x"}]
    got = R.record(found, asked)
    assert list(got) == list(R.RECORD_KEYS) and got["schema"] == R.SCHEMA == "rc4.record_questions.v1"
    assert got == {"schema": R.SCHEMA, "refused": None, "language": "en", "looks": [{"id": "P1", "version": 2}],
                   "fallback": [{"id": "P2", "reason": "no_record"}], "asked": ["q2", "q3", "q4", "q5"]}
    assert R.record(L.record(refused="OFF"), None) == {"schema": R.SCHEMA, "refused": "OFF", "language": "en",
                                                       "looks": [], "fallback": [], "asked": []}
    assert R.record(None, []) == {"schema": R.SCHEMA, "refused": None, "language": "en", "looks": [], "fallback": [],
                                  "asked": []}


def test_the_record_kinds_are_new_and_soft_so_no_redraw_kind_and_no_calibration_can_make_them_act():
    existing = {"crowd", "cast", "identity", "screen", "outfit", "holding", "condition", "absent", "opening",
                "expression", "lasting", "lasting_place", "destroyed", "ability", "place", "text", "cut", "posture",
                "mouth", "timing"}
    assert not existing & set(R.KINDS) and len(set(R.KINDS)) == 4
    items = vq._numbered(R.items("P1", "Mira", HIDDEN, clip=False, costume=True, face_asked=False, structured=True))
    verdict = vq.judge(items, {"answers": [{"id": i["id"], "answer": "no", "seen": "x", "hair_colour": "brown",
                                            "garments": ["a dress"]} for i in items]}, structured=True)
    assert verdict["level"] == "soft" and len(verdict["findings"]) == len(items) == 3
    assert all(f["severity"] == "soft" for f in verdict["findings"])
    assert vq.blocking_findings(verdict, set(R.KINDS)) == []
    ready = {"n": 80, "kappa": 0.9, "ready": True}
    calibration = {"kinds": {k: ready for k in R.KINDS},
                   "stamp": {"model": "m", "promptId": "p", "promptVersion": "v"}}
    acting = vq.acting_kinds(set(R.KINDS), calibration, expected={"model": "m", "promptId": "p", "promptVersion": "v"})
    assert acting == set(R.KINDS) and vq.blocking_findings(verdict, acting) == []


def test_the_judge_holds_the_record_hair_against_what_the_model_saw():
    items = vq._numbered(R.items("P1", "Mira", LOOK, clip=False, costume=True, face_asked=False))
    reply = {"answers": [{"id": "q1", "answer": "yes", "seen": "short brown hair"},
                         {"id": "q2", "answer": "yes", "seen": "a uniform"},
                         {"id": "q3", "answer": "unsure", "seen": "the chin is not in view"}]}
    verdict = vq.judge(items, reply)
    assert [(f["kind"], f["severity"]) for f in verdict["findings"]] == [("record_hair", "soft")]
    assert (verdict["passed"], verdict["unsure"]) == (1, 1)
    structured = vq._numbered(R.items("P1", "Mira", LOOK, clip=False, costume=True, face_asked=False, structured=True))
    reply = {"answers": [{"id": "q1", "answer": "yes", "seen": "hair", "hair_colour": "black", "hair_length": "short"},
                         {"id": "q2", "answer": "yes", "seen": "clothes", "garments": ["a red dress"]},
                         {"id": "q3", "answer": "unsure", "seen": "not in view"}]}
    verdict = vq.judge(structured, reply, structured=True)
    assert [f["kind"] for f in verdict["findings"]] == ["record_hair", "record_outfit"]  # unsure marks: no finding


def test_calibration_rows_carry_the_record_kinds_and_the_stamp():
    items = vq._numbered(R.items("P1", "Mira", LOOK, clip=False, costume=True, face_asked=False))
    stored = {"items": items, "answers": [{"id": i["id"], "answer": "yes", "seen": "s"} for i in items],
              "model": "m", "promptId": "p", "promptVersion": "v"}
    rows = vq.calibration_rows("keyframe", "SH1", stored)
    assert [r["kind"] for r in rows] == ["record_hair", "record_outfit", "record_marks"]
    assert {(r["check_model"], r["prompt_id"], r["prompt_version"]) for r in rows} == {("m", "p", "v")}


# --- the v1 checklists ------------------------------------------------------------------------------------------------------


def test_off_none_and_empty_leave_both_checklists_byte_identical():
    doc = _doc()
    for kw in ({}, {"sheet_look": True}, {"sheet_look": True, "keyframe_fixes": True, "structured": True,
                                           "face_hidden": {"P2"}, "no_expression": {"P2"}}):
        today = vq.keyframe_checklist(doc, "SH1", **kw)
        assert vq.keyframe_checklist(doc, "SH1", record_looks=None, **kw) == today
        assert vq.keyframe_checklist(doc, "SH1", record_looks={}, **kw) == today
    for kw in ({}, {"sheet_look": True, "no_expression": {"P2"}}):
        today = vq.clip_checklist(doc, "SH1", **kw)
        assert vq.clip_checklist(doc, "SH1", record_looks=None, **kw) == today
        assert vq.clip_checklist(doc, "SH1", record_looks={}, structured=True, **kw) == today
        assert vq.clip_checklist(doc, "SH1", structured=True, **kw) == today  # structured alone changes nothing


def test_a_keyframe_adds_the_record_questions_after_the_character_s_own_and_changes_nothing_else():
    doc = _doc()
    kw = {"sheet_look": True, "conditions": True}
    today = vq.keyframe_checklist(doc, "SH1", **kw)
    on = vq.keyframe_checklist(doc, "SH1", record_looks={"P1": LOOK}, **kw)
    assert [i["id"] for i in on] == [f"q{n + 1}" for n in range(len(on))]
    assert _plain([i for i in on if i["kind"] not in R.KINDS]) == _plain(today)
    assert _rows(_record(on)) == [
        ("record_hair", "Does Mira's hair look like this: black, long, tied back?"),
        ("record_outfit", "Is Mira wearing this: school uniform?"),
        ("record_marks", "Does Mira show these marks: a thin scar on the chin? (unsure if that part of Mira is not in "
                         "view)")]
    kinds = [i["kind"] for i in on]
    first = kinds.index("record_hair")
    # Mira's own questions come before, Jun's after (``cast`` opens each character's block).
    assert "cast" in kinds[:first] and kinds[first:first + 3] == ["record_hair", "record_outfit", "record_marks"]
    assert on[first + 3]["question"] == "Is Jun visible?"


def test_only_characters_with_an_approved_look_in_the_frame_are_asked():
    doc = _doc()
    assert _record(vq.keyframe_checklist(doc, "SH1", record_looks={"P9": LOOK})) == []
    # A close-up of Mira with keyframe fixes: Jun is not in the first frame, so his record is not asked.
    graph = c06_off.graph()
    graph["scene"]["shots"][0]["camera"] = {"size": "CU", "angle": "eye", "move": "static", "toward": "P1"}
    close = vq.keyframe_checklist(_doc(graph), "SH1", keyframe_fixes=True, record_looks={"P1": LOOK, "P2": LOOK})
    assert {i["about"] for i in _record(close)} == {"P1"}
    both = vq.keyframe_checklist(_doc(graph), "SH1", keyframe_fixes=False, record_looks={"P1": LOOK, "P2": LOOK})
    assert {i["about"] for i in _record(both)} == {"P1", "P2"}


def test_a_hidden_face_has_no_expression_question_and_one_hidden_question():
    doc = _doc()
    today = vq.keyframe_checklist(doc, "SH1")
    assert [i["question"] for i in today if i["kind"] == "expression"] == [
        f"Does {who} show {i}?" for who, i in (("Mira", _cues()), ("Jun", _cues()))]
    on = vq.keyframe_checklist(doc, "SH1", record_looks={"P2": HIDDEN})
    assert [i["question"].split(" show")[0] for i in on if i["kind"] == "expression"] == ["Does Mira"]
    assert [i["kind"] for i in _record(on)] == ["record_hair", "record_outfit", "record_face_hidden"]
    assert not any("marks" in i["question"] for i in on)
    # The face-hidden question of the source's constraint is already asked: no second one.
    asked = vq.keyframe_checklist(doc, "SH1", face_hidden={"P2"}, record_looks={"P2": HIDDEN})
    assert [i["kind"] for i in _record(asked)] == ["record_hair", "record_outfit"]
    assert sum("face hidden" in i["question"] for i in asked) == 1
    # Clip: the same face rule; the clip asks the hidden face itself.
    clip = vq.clip_checklist(doc, "SH1", record_looks={"P2": HIDDEN})
    assert [i["question"].split(" show")[0] for i in clip if i["kind"] == "expression"] == ["By the end of the clip, does Mira"]
    assert [i["kind"] for i in _record(clip)] == ["record_hair", "record_outfit", "record_face_hidden"]


def _cues():
    from app.prompts.rc3_performance_lexicon import describe

    return describe("smile.joyful", 3)


def _event(verb, **kw):
    return {"verb": verb, "actor": "P1", "target": None, "to": None, "outfit": None, "source_refs": ["P0001"], **kw}


def test_a_scene_that_changes_the_outfit_from_a_source_gets_no_record_outfit_question():
    graph = c06_off.graph()
    graph["scene"]["shots"][1]["events"] = [_event("change_outfit", outfit="a red dress")]
    doc = _doc(graph)
    assert sg.changes_outfit_from_source(graph, "P1")
    for shot in ("SH1", "SH2", "SH3"):
        kinds = [i["kind"] for i in _record(vq.keyframe_checklist(doc, shot, record_looks={"P1": LOOK}))]
        assert kinds == ["record_hair", "record_marks"], shot
        clip = [i["kind"] for i in _record(vq.clip_checklist(doc, shot, record_looks={"P1": LOOK}))]
        assert clip == ["record_hair", "record_marks"], shot
    # Without the source paragraph the scene does not change the outfit for LOOK, so the record's is asked.
    graph["scene"]["shots"][1]["events"] = [_event("change_outfit", outfit="a red dress", source_refs=[])]
    assert "record_outfit" in [i["kind"] for i in vq.keyframe_checklist(_doc(graph), "SH1", record_looks={"P1": LOOK})]


def test_a_shot_that_changes_the_outfit_gets_no_record_outfit_question_in_its_clip():
    graph = c06_off.graph()
    graph["scene"]["shots"][0]["events"] = [_event("change_outfit", outfit="a red dress", source_refs=[])]
    doc = _doc(graph)
    assert not sg.changes_outfit_from_source(graph, "P1")
    clip = vq.clip_checklist(doc, "SH1", record_looks={"P1": LOOK})
    assert [i["kind"] for i in _record(clip)] == ["record_hair", "record_marks"]
    assert [i["kind"] for i in _record(vq.clip_checklist(doc, "SH2", record_looks={"P1": LOOK}))] == [
        "record_hair", "record_outfit", "record_marks"]


def test_a_look_a_sourced_event_changed_is_left_to_staging():
    graph = c06_off.graph()
    graph["scene"]["shots"][0]["events"] = [_event("change_hair", detail="cut short")]
    doc = _doc(graph)
    assert sg.walk(graph)[0][1]["characters"]["P1"].get("appearance") == "cut short"
    assert _record(vq.keyframe_checklist(doc, "SH1", record_looks={"P1": LOOK}))  # before the change: asked
    assert _record(vq.keyframe_checklist(doc, "SH2", record_looks={"P1": LOOK})) == []
    assert _record(vq.clip_checklist(doc, "SH1", record_looks={"P1": LOOK})) == []  # changes during the clip
    assert _record(vq.clip_checklist(doc, "SH2", record_looks={"P1": LOOK})) == []


def test_a_clip_asks_only_the_cast_still_there_at_the_end():
    graph = c06_off.graph()
    graph["scene"]["shots"][0]["events"] = [{"verb": "exit", "actor": "P2", "target": None, "to": None, "outfit": None,
                                             "source_refs": []}]
    doc = _doc(graph)
    items = vq.clip_checklist(doc, "SH1", record_looks={"P1": LOOK, "P2": LOOK})
    assert ("cast", "By the end of the clip, has Jun left?") in [(i["kind"], i["question"]) for i in items]
    assert {i["about"] for i in _record(items)} == {"P1"}


def test_the_clip_takes_the_structured_reports_only_with_record_looks():
    doc = _doc()
    on = vq.clip_checklist(doc, "SH1", record_looks={"P1": LOOK}, structured=True)
    assert [i.get("report") for i in _record(on)] == ["hair", "garments", None]
    assert not any(i.get("report") for i in on if i["kind"] not in R.KINDS)


# --- the v2 checklists ------------------------------------------------------------------------------------------------------


@pytest.fixture
def registered(monkeypatch):
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers(["keyframe_checklist", "clip_checklist"])


def _twin_docs():
    from tests.test_rc3_state_v2_visual_qa import _doc as v2_doc
    from tests.test_rc3_state_v2_visual_qa import _stamp, _twin

    twin = _twin()
    stamped, res = _stamp(twin)
    assert res["status"] == "accepted"
    return twin, v2_doc(("S02_MEETING", twin)), v2_doc(("S02_MEETING", stamped))


def test_v2_asks_the_record_questions_as_v1_does_on_the_twin_graph():
    from app.core import rc3_state_v2 as v2
    from tests.rc4_e1_support import HOST, VISITOR

    twin, plain, stamped = _twin_docs()
    compared = 0
    for x in twin["scene"]["shots"]:
        for looks in ({HOST: LOOK}, {HOST: HIDDEN, VISITOR: LOOK}):
            for kw in ({}, {"sheet_look": True, "keyframe_fixes": True, "structured": True, "face_hidden": {VISITOR}}):
                v1_items = vq.keyframe_checklist(plain, x["shot_id"], record_looks=looks, **kw)
                assert v2.keyframe_checklist_v2(stamped, x["shot_id"], record_looks=looks, **kw) == v1_items
                compared += len(_record(v1_items))
            for speaker in (None, HOST):
                v1_items = vq.clip_checklist(plain, x["shot_id"], speaker, record_looks=looks, structured=True)
                assert v2.clip_checklist_v2(stamped, x["shot_id"], speaker, record_looks=looks, structured=True) == v1_items
                compared += len(_record(v1_items))
        assert v2.keyframe_checklist_v2(stamped, x["shot_id"], record_looks={}) == v2.keyframe_checklist_v2(
            stamped, x["shot_id"])
        assert v2.clip_checklist_v2(stamped, x["shot_id"], record_looks=None, structured=True) == v2.clip_checklist_v2(
            stamped, x["shot_id"])
    assert compared > 20


def test_the_dispatch_passes_the_record_looks_to_the_v2_readers(registered):
    from tests.rc4_e1_support import HOST

    twin, _plain_doc, stamped = _twin_docs()
    shot = twin["scene"]["shots"][0]["shot_id"]
    on = vq.keyframe_checklist(stamped, shot, record_looks={HOST: LOOK})
    assert {i["about"] for i in _record(on)} == {HOST}
    from app.core import rc3_state_v2 as v2

    assert on == v2.keyframe_checklist_v2(stamped, shot, record_looks={HOST: LOOK})
    clip = vq.clip_checklist(stamped, shot, record_looks={HOST: LOOK}, structured=True)
    assert clip == v2.clip_checklist_v2(stamped, shot, record_looks={HOST: LOOK}, structured=True)
    assert _record(clip) and _record(clip)[0]["report"] == "hair"
    assert vq.keyframe_checklist(stamped, shot, record_looks={}) == vq.keyframe_checklist(stamped, shot)
    assert vq.clip_checklist(stamped, shot, record_looks=None, structured=True) == vq.clip_checklist(stamped, shot)


def test_v2_leaves_the_record_outfit_out_where_the_walk_changed_it(monkeypatch):
    from app.core import rc3_state_v2 as v2
    from tests.rc4_e1_support import HOST

    twin, _plain_doc, stamped = _twin_docs()
    shot = twin["scene"]["shots"][0]["shot_id"]
    monkeypatch.setattr(v2, "_outfits_changed_in_scene", lambda graph, reader: set())
    monkeypatch.setattr(v2, "_first_frame_outfit_changed", lambda character: False)
    for items in (v2.keyframe_checklist_v2(stamped, shot, record_looks={HOST: LOOK}),
                  v2.clip_checklist_v2(stamped, shot, record_looks={HOST: LOOK})):
        assert [i["kind"] for i in _record(items)] == ["record_hair", "record_outfit", "record_marks"]
    monkeypatch.setattr(v2, "_outfits_changed_in_scene", lambda graph, reader: {HOST})
    for items in (v2.keyframe_checklist_v2(stamped, shot, record_looks={HOST: LOOK}),
                  v2.clip_checklist_v2(stamped, shot, record_looks={HOST: LOOK})):
        assert [i["kind"] for i in _record(items)] == ["record_hair", "record_marks"]
    monkeypatch.setattr(v2, "_outfits_changed_in_scene", lambda graph, reader: set())
    monkeypatch.setattr(v2, "_first_frame_outfit_changed", lambda character: True)
    for items in (v2.keyframe_checklist_v2(stamped, shot, record_looks={HOST: LOOK}),
                  v2.clip_checklist_v2(stamped, shot, record_looks={HOST: LOOK})):
        assert [i["kind"] for i in _record(items)] == ["record_hair", "record_marks"]


def test_v2_reference_episode_asks_the_record_where_look_prints_the_costume():
    from app.core import rc3_state_v2 as v2
    from tests.rc4_e1_support import HOST, VISITOR
    from tests.test_rc3_state_v2_readers_b2_3 import CARDS
    from tests.test_rc3_state_v2_visual_qa import _ref, _ref_doc

    doc = _ref_doc()
    s02, s03 = _ref()
    looks = {HOST: LOOK, VISITOR: HIDDEN}
    compared = 0
    for g in (s02, s03):
        for x in g["scene"]["shots"]:
            look = v2.look_for_shot_v2(doc, x["shot_id"], first_frame=True, cards=CARDS, approved=looks) or ""
            items = v2.keyframe_checklist_v2(doc, x["shot_id"], sheet_look=True, keyframe_fixes=True, record_looks=looks)
            for cid in (HOST, VISITOR):
                line = next((y for y in look.splitlines() if y.startswith(f"{cid}:")), None)
                asked = [i for i in _record(items) if i["about"] == cid]
                if line is None:
                    continue
                compared += 1
                assert any(i["kind"] == "record_outfit" for i in asked) == ("wearing " in line), (x["shot_id"], cid)
                assert not any(i["kind"] == "record_marks" for i in asked if cid == VISITOR)
    assert compared >= 6


# --- the handlers, with real packages ---------------------------------------------------------------------------------------

HAIR_Q = "Does Hayun's hair look like this: black, long, tied back?"
OUTFIT_Q = "Is Hayun wearing this: school uniform?"
MARKS_Q = "Does Hayun show these marks: a thin scar on the chin? (unsure if that part of Hayun is not in view)"


def _vision(monkeypatch, answer="yes"):
    from tests.test_rc4_d04_record_questions_off_baseline import ANSWERS, _vision as fake

    vision = fake(monkeypatch)
    if answer != "yes":
        async def generate_structured(model, prompt, schema, **kwargs):
            from app.providers.llm.base import Usage

            vision.calls.append({"model": model, "prompt": prompt, "schema": schema, "kwargs": kwargs})
            return {"answers": [{**a, "answer": answer} for a in ANSWERS]}, Usage(2000, 300, 2300)
        vision.generate_structured = generate_structured
    return vision


def _settings(on=True, extra=()):
    return (("rc3_visual_qa_enabled", True), ("rc4_record_check_questions_enabled", on), *extra)


async def keyframe(monkeypatch, *, on=True, name="approved", refs=(), hidden=(), extra=(), answer="yes", c06=False,
                   **step3):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests import test_rc3_frame_handler as ft
    from tests.test_rc4_render_c06_approved_look import _prepare
    from tests.test_rc4_render_off_baseline import FIXTURE_PNG

    state = ft.env.__wrapped__(monkeypatch)

    async def download(url):
        return FIXTURE_PNG
    monkeypatch.setattr(handler, "download_image", download)
    c06_off.stub_cards(monkeypatch, handler)
    state.vision = _vision(monkeypatch, answer)
    state.seen = _prepare(monkeypatch, handler, state.runs, on=c06, name=name, refs=refs, hidden=hidden,
                          settings_extra=_settings(on, extra), **step3)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    state.check = state.runs.frame.get("visualQa")
    state.request = state.provider.requests[-1][0].model_dump()
    return state


async def clip(monkeypatch, *, on=True, name="approved", refs=(), hidden=(), extra=(), answer="yes", c06=False,
               **step3):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct
    from tests.test_rc4_render_c06_approved_look import _prepare
    from tests.test_rc4_render_off_baseline import FIXTURE_PNG

    state = ct.env.__wrapped__(monkeypatch)

    async def download(url):
        return FIXTURE_PNG
    monkeypatch.setattr(handler, "download_image", download)
    monkeypatch.setattr(handler.settings, "gemini_api_key", "key")
    state.vision = _vision(monkeypatch, answer)
    state.seen = _prepare(monkeypatch, handler, state.runs, on=c06, name=name, refs=refs, hidden=hidden,
                          settings_extra=_settings(on, extra), **step3)
    assert (await handler.process_rc3_clip("clip-SH1"))["status"] == "completed"
    state.check = state.runs.clips["SH1"].get("visualQa")
    state.request = ct.FakeSeedance.instances[-1].submits[0][0].model_dump()
    return state


def _questions(state):
    return [(i["kind"], i["question"]) for i in state.check["items"]]


def _sent(state):
    """The questions the vision model was sent (the payload never carries the expected answers)."""
    text = state.vision.calls[0]["prompt"][0]["parts"][0]["text"]
    assert '"expect"' not in text and '"about"' not in text
    return text


@pytest.mark.asyncio
async def test_on_a_keyframe_check_asks_the_approved_record_and_the_draw_is_unchanged(monkeypatch):
    from tests.test_rc4_render_c06_approved_look import episode

    off, on = await keyframe(monkeypatch, on=False), await keyframe(monkeypatch)
    assert on.request == off.request  # the picture is asked for exactly as with the switch off
    record = [q for q in _questions(on) if q[0] in R.KINDS]
    assert record == [("record_hair", HAIR_Q), ("record_outfit", OUTFIT_Q), ("record_marks", MARKS_Q)]
    assert [q for q in _questions(on) if q[0] not in R.KINDS] == _questions(off)
    assert "recordQuestions" not in off.check
    got = on.check["recordQuestions"]
    assert list(got) == list(R.RECORD_KEYS) and got["refused"] is None and got["language"] == "en"
    assert [(s["id"], s["recordKey"], s["faceHidden"]) for s in got["looks"]] == [
        ("C_HAYUN", episode("approved").key("C_HAYUN"), False)]
    assert {f["id"]: f["reason"] for f in got["fallback"]} == {"C_MIRA": "not_approved"}
    assert got["asked"] == [i["id"] for i in on.check["items"] if i["kind"] in R.KINDS] and len(got["asked"]) == 3
    assert HAIR_Q in _sent(on) and MARKS_Q.split(" (")[0] in _sent(on)
    assert on.check["level"] == off.check["level"] and len(on.seen["built"]) == 1


@pytest.mark.asyncio
async def test_on_a_clip_check_asks_the_approved_record_throughout_and_the_submit_is_unchanged(monkeypatch):
    off, on = await clip(monkeypatch, on=False), await clip(monkeypatch)
    assert on.request == off.request
    assert [q for q in _questions(on) if q[0] in R.KINDS] == [
        ("record_hair", "Does Hayun's hair look like this throughout the clip: black, long, tied back?"),
        ("record_outfit", "Does Hayun wear this throughout the clip: school uniform?"),
        ("record_marks", "Does Hayun show these marks in the clip: a thin scar on the chin? (unsure if that part of "
                         "Hayun is never in view)")]
    assert [q for q in _questions(on) if q[0] not in R.KINDS] == _questions(off)
    assert on.check["recordQuestions"]["refused"] is None and len(on.check["recordQuestions"]["asked"]) == 3
    assert "throughout the clip: black, long, tied back" in _sent(on)


@pytest.mark.asyncio
async def test_the_questions_are_c06_s_look_with_cd71_layering_never_a_copy(monkeypatch):
    """The scene cites the raincoat paragraph: C-06's look layers the by-paragraph outfit; the questions follow it."""
    from tests.test_rc4_render_c06_approved_look import package

    import concurrent.futures

    on = await keyframe(monkeypatch, name="rain", refs=("P0001", "P0002"))
    with concurrent.futures.ThreadPoolExecutor(1) as pool:  # the A-19 store runs its own event loop
        built = pool.submit(package, "rain", "P0001", "P0002").result()
    look, _ = L.look_of(built, "C_HAYUN", "SC1")
    assert look["parts"]["outfit"] == "a yellow raincoat"
    assert ("record_outfit", "Is Hayun wearing this: a yellow raincoat?") in _questions(on)
    assert on.check["recordQuestions"]["looks"][0]["states"][-1] == "st_rain"


@pytest.mark.asyncio
async def test_a_face_hidden_by_the_record_gets_no_face_or_expression_question(monkeypatch):
    on = await keyframe(monkeypatch, name="veiled")
    record = [q for q in _questions(on) if q[0] in R.KINDS]
    assert record == [("record_hair", HAIR_Q), ("record_outfit", OUTFIT_Q),
                      ("record_face_hidden", "Is Hayun's face hidden (seen from behind, in shadow, or out of frame)?")]
    assert not any(q[0] == "expression" and "Hayun" in q[1] for q in _questions(on))
    assert any(q[0] == "expression" and "Mira" in q[1] for q in _questions(on))
    assert on.check["recordQuestions"]["looks"][0]["faceHidden"] is True
    # The source's constraint (identity records) hides it too, and the identity parts already ask it: once only.
    both = await keyframe(monkeypatch, name="approved", hidden=("C_HAYUN",),
                          extra=(("rc3_identity_assets_enabled", True),))
    asked = [q for q in _questions(both) if "Hayun's face hidden" in q[1]]
    assert asked == [("identity", "Is Hayun's face hidden (seen from behind, in shadow, or out of frame)?")]
    assert ("record_marks", MARKS_Q) not in _questions(both)


@pytest.mark.asyncio
@pytest.mark.parametrize("name,reason", [("none", "not_approved"), ("ko_only", "no_language")])
async def test_no_approved_english_look_no_question(monkeypatch, name, reason):
    off, on = await keyframe(monkeypatch, on=False, name=name), await keyframe(monkeypatch, name=name)
    assert _questions(on) == _questions(off) and on.vision.calls[0]["prompt"] == off.vision.calls[0]["prompt"]
    got = on.check["recordQuestions"]
    assert got["looks"] == [] and got["asked"] == [] and {f["id"]: f["reason"] for f in got["fallback"]} == {
        "C_HAYUN": reason, "C_MIRA": "not_approved"}


@pytest.mark.asyncio
@pytest.mark.parametrize("step3,refused", [
    ({"records_on": False}, "OFF"), ({"projects": ""}, "NOT_OPTED_IN"), ({"fault": "store"}, "read_failed"),
    ({"fault": "identity"}, "identity_unreadable")])
async def test_a_refusal_or_a_fault_leaves_the_check_as_off_and_says_why(monkeypatch, step3, refused):
    off_kf, off_clip = await keyframe(monkeypatch, on=False), await clip(monkeypatch, on=False)
    kf, cl = await keyframe(monkeypatch, **step3), await clip(monkeypatch, **step3)
    assert _questions(kf) == _questions(off_kf) and _questions(cl) == _questions(off_clip)
    assert kf.vision.calls[0]["prompt"] == off_kf.vision.calls[0]["prompt"]
    for state in (kf, cl):
        got = state.check["recordQuestions"]
        assert got["refused"] == refused and got["looks"] == [] and got["asked"] == []


@pytest.mark.asyncio
async def test_a_reader_that_raises_is_logged_once_and_the_check_goes_on(monkeypatch, caplog):
    from app.services import rc4_approved_look as svc

    async def boom(*args, **kwargs):
        raise ValueError("bad")
    off = await keyframe(monkeypatch, on=False)
    monkeypatch.setattr(svc, "looks_for_shot", boom)
    with caplog.at_level(logging.WARNING):
        kf = await keyframe(monkeypatch)
        cl = await clip(monkeypatch)
    assert _questions(kf) == _questions(off)
    assert kf.check["recordQuestions"]["refused"] == cl.check["recordQuestions"]["refused"] == "build_failed"
    logged = [r for r in caplog.records if "approved looks of shot SH1 could not be read" in r.getMessage()]
    assert len(logged) == 2 and all(r.exc_info and r.exc_info[0] is ValueError for r in logged)


@pytest.mark.asyncio
async def test_off_or_without_the_sheet_look_the_reader_is_never_asked(monkeypatch):
    from app.services import rc4_approved_look as svc

    async def asked(*args, **kwargs):
        raise AssertionError("asked")
    monkeypatch.setattr(svc, "looks_for_shot", asked)
    for state in (await keyframe(monkeypatch, on=False), await clip(monkeypatch, on=False),
                  await keyframe(monkeypatch, extra=(("rc3_sheet_look_enabled", False),)),
                  await clip(monkeypatch, extra=(("rc3_sheet_look_enabled", False),))):
        assert "recordQuestions" not in state.check
        assert not any(i["kind"] in R.KINDS for i in state.check["items"])


@pytest.mark.asyncio
async def test_off_the_run_service_is_not_even_asked_for(monkeypatch):
    from app.workers.handlers import rc3_visual_qa_check as check

    def getter():
        raise AssertionError("asked for the run service")
    for switch, look in ((False, True), (True, False), (False, False)):
        monkeypatch.setattr(check.settings, "rc4_record_check_questions_enabled", switch)
        monkeypatch.setattr(check.settings, "rc3_sheet_look_enabled", look)
        assert await check.record_looks(getter, "p", "r", {}, "SH1", job_id="j") == ({}, None)
    assert check.record_fields(None, [{"id": "q1", "kind": "record_hair"}]) == {}
    assert check.record_fields(L.record(refused="OFF"), [{"id": "q1", "kind": "record_hair"}]) == {
        "record_questions": R.record(L.record(refused="OFF"), [{"id": "q1", "kind": "record_hair"}])}


@pytest.mark.asyncio
async def test_record_questions_never_redraw_whatever_the_redraw_kinds_say(monkeypatch):
    """Every answer "no": the record findings are soft, so even listed as redraw kinds they queue nothing."""
    created = []

    async def create(request, user_id, **kwargs):
        created.append(request)
        raise AssertionError("a redraw was queued")
    kinds = ",".join(R.KINDS)
    from app.workers.handlers import rc3_frame_generation as handler

    monkeypatch.setattr(handler, "enqueue_frame", create)
    on = await keyframe(monkeypatch, answer="no", extra=(("rc3_visual_qa_redraw_kinds", kinds),))
    findings = [f for f in on.check["findings"] if f["kind"] in R.KINDS]
    assert {f["kind"] for f in findings} == {"record_hair", "record_outfit", "record_marks"}
    assert all(f["severity"] == "soft" for f in findings) and created == []
    assert not on.runs.frame.get("autoRedraws") and not on.runs.frame.get("qaCorrection")


@pytest.mark.asyncio
async def test_with_the_structured_check_record_questions_are_never_escalated(monkeypatch):
    on = await keyframe(monkeypatch, answer="no", extra=(("rc3_qa_calibration_enabled", True),
                                                         ("rc3_visual_qa_escalation_model", "other-model")))
    escalated = on.check.get("escalation") or {}
    ids = {i["id"] for i in on.check["items"] if i["kind"] in R.KINDS}
    assert ids and not ids & set(escalated.get("asked") or [])
    assert [i.get("report") for i in on.check["items"] if i["kind"] in R.KINDS] == ["hair", "garments", None]


def test_the_switch_is_off_by_default_in_no_profile_and_not_a_recorded_render_key():
    from app.config import Settings
    from app.core import rc3_env_config
    from app.core.rc3_profiles import PROFILES
    from tests.contracts.switch_matrix import registry

    assert Settings(_env_file=None).rc4_record_check_questions_enabled is False
    assert all("rc4_record_check_questions_enabled" not in p for p in PROFILES.values())
    assert "rc4_record_check_questions_enabled" not in rc3_env_config.recorded_keys(Settings(_env_file=None))
    line = next(s for s in registry.SWITCHES if s.name == "rc4_record_check_questions_enabled")
    assert line.stream == "D" and set(line.needs) == {"rc3_visual_qa_enabled", "rc3_scene_graph_enabled",
                                                      "rc3_sheet_look_enabled"}
    assert "rc4_record_check_questions_enabled" in registry.NOT_REACHED


def test_the_builder_is_pure_and_reads_only_through_c06_s_reader():
    import ast
    from pathlib import Path

    app = Path(__file__).resolve().parents[1] / "app"
    core = ast.parse((app / "core" / "rc4_record_check_questions.py").read_text())
    imported = {a.name if isinstance(n, ast.Import) else f"{n.module}.{a.name}"
                for n in ast.walk(core) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    assert imported == {"__future__.annotations", "typing.Any", "app.core.rc3_visual_qa", "app.core.rc4_approved_look"}
    check = (app / "workers" / "handlers" / "rc3_visual_qa_check.py").read_text()
    assert "rc4_approved_look.looks_for_shot(" in check
    assert "build_for_episode" not in check and "package_for" not in check and "get_db" not in check


# --- mutation pass on d4307cd3b (d04_visual_qa L445, L547; d04_state_v2 L3686, L3763, L3864) ---------------------------


def test_a_clip_asks_no_structured_report_unless_told():
    from app.core import rc3_state_v2 as v2
    from tests.rc4_e1_support import HOST

    assert all("report" not in i for i in _record(vq.clip_checklist(_doc(), "SH1", record_looks={"P1": LOOK})))
    twin, _plain_doc, stamped = _twin_docs()
    shot = twin["scene"]["shots"][0]["shot_id"]
    items = _record(v2.clip_checklist_v2(stamped, shot, record_looks={HOST: LOOK}))
    assert items and all("report" not in i for i in items)


def _with_appearance(states_of, where):
    """``states_of`` (a walk) with the first character's look changed by an event in the states at ``where``."""
    def walk(graph, *args, **kwargs):
        states, rest = states_of(graph, *args, **kwargs)
        states = [copy.deepcopy(state) for state in states]  # one copy each: a walk's states share dicts
        for i in where(len(states)):
            for c in states[i]["characters"].values():
                c["appearance"] = "cut short"
        return states, rest
    return walk


def test_v1_a_clip_whose_start_already_shows_a_changed_look_is_not_asked(monkeypatch):
    doc = _doc()
    assert _record(vq.clip_checklist(doc, "SH2", record_looks={"P1": LOOK}))
    monkeypatch.setattr(sg, "walk", _with_appearance(sg.walk, lambda n: [1]))  # SH2's start only, not its end
    assert _record(vq.clip_checklist(doc, "SH2", record_looks={"P1": LOOK})) == []


@pytest.mark.parametrize("side", ["start", "end"])
def test_v2_a_changed_look_at_either_end_of_the_shot_is_not_asked(monkeypatch, side):
    from app.core import rc3_state_v2 as v2
    from tests.rc4_e1_support import HOST

    twin, _plain_doc, stamped = _twin_docs()
    shot = twin["scene"]["shots"][0]["shot_id"]
    assert _record(v2.keyframe_checklist_v2(stamped, shot, record_looks={HOST: LOOK}))
    assert _record(v2.clip_checklist_v2(stamped, shot, record_looks={HOST: LOOK}))
    if side == "start":
        monkeypatch.setattr(v2, "walk_v2", _with_appearance(v2.walk_v2, range))
        assert _record(v2.keyframe_checklist_v2(stamped, shot, record_looks={HOST: LOOK})) == []
    else:
        # Only the end of the shot (``_shot_end_state``, then projected) shows the changed look; the start does not.
        real_end, real_project, ended = v2._shot_end_state, v2.project_v1, []

        def shot_end(graph, index):
            ended.append(True)
            return real_end(graph, index)

        def project(state, geo):
            out = real_project(state, geo)
            if ended:
                ended.clear()
                out = copy.deepcopy(out)
                for c in out["characters"].values():
                    c["appearance"] = "cut short"
            return out
        monkeypatch.setattr(v2, "_shot_end_state", shot_end)
        monkeypatch.setattr(v2, "project_v1", project)
        assert _record(v2.keyframe_checklist_v2(stamped, shot, record_looks={HOST: LOOK}))  # the start is unchanged
    assert _record(v2.clip_checklist_v2(stamped, shot, record_looks={HOST: LOOK})) == []
