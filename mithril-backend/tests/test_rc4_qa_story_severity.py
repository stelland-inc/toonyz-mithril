"""12-18 production overhaul: visual QA grades findings by how much they break the story, apart from the picture
(``rc4_qa_story_severity_enabled``). Mocked answers only: no call leaves the process."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_visual_qa as qa
from app.core import rc4_visual_facts as vf
from app.core.model_routing import NEON
from app.workers.handlers import rc3_visual_qa_check as check
from tests.test_rc3_qa_calibration import Vision, _job
from tests.test_rc3_visual_qa import calls  # noqa: F401
from tests.test_rc4_slice5_visual_facts import _contract, _door, _reply
from tests.test_rc4_slice5_visual_facts_mut import _check, _Store


def item(n, kind, question, expect="yes", severity=qa.SOFT, **extra):
    return {"id": f"q{n}", "kind": kind, "severity": severity, "question": question, "expect": expect,
            "correction": f"fix {kind}", **extra}


def reply(items, **answers):
    """Every answer the planned one, except ``answers`` (id -> yes / no / unsure / None for no answer)."""
    out = []
    for it in items:
        value = answers.get(it["id"], it["expect"])
        if value is not None:
            out.append({"id": it["id"], "answer": value, "seen": "seen"})
    return {"answers": out}


def graded(items, answers, structured=False, **kw):
    r = reply(items, **answers)
    verdict = qa.judge(items, r, structured=structured)
    return qa.grade(items, verdict, r, **kw)


# A split shot across a door, with perfect composition (no lettering, one continuous picture)
SPLIT = [
    item(1, "crowd", "Are there exactly 2 people?", severity=qa.HARD, count=2),
    item(2, "side", "Is Mira in the hall, on the near side of the door, not in the flat?"),
    item(3, "side", "Is Eunho in the flat, on the far side of the door, not in the hall?"),
    item(4, "holding", "Is Mira holding the letter?"),
    item(5, "place", "Is the front door on the left of the frame?"),
    item(6, "text", "Is there any lettering drawn over the picture?", expect="no", severity=qa.HARD),
]


# --- the severity table ----------------------------------------------------------------------------------------------


def test_a_door_on_the_wrong_side_is_critical_even_when_the_composition_is_perfect():
    verdict = graded(SPLIT, {"q2": "no"})
    (finding,) = verdict["findings"]
    assert (finding["kind"], finding["dimension"], finding["impact"]) == ("side", qa.STORY, qa.CRITICAL)
    # a critical story finding is never shown soft
    assert finding["severity"] == qa.HARD and finding["raisedFrom"] == qa.SOFT and verdict["level"] == "hard"
    summary = qa.story_summary(verdict["findings"])
    assert summary == {"storySeverity": qa.CRITICAL, "storyReview": True, "storyUnverified": [], "pictureNotes": []}


def test_an_object_in_the_wrong_hand_is_major_and_a_background_detail_minor():
    verdict = graded(SPLIT, {"q4": "no", "q5": "no"})
    by_kind = {f["kind"]: f for f in verdict["findings"]}
    assert by_kind["holding"]["impact"] == qa.MAJOR and by_kind["holding"]["severity"] == qa.SOFT
    assert by_kind["place"]["impact"] == qa.MINOR and "likelySource" not in by_kind["place"]
    assert qa.story_summary(verdict["findings"])["storySeverity"] == qa.MAJOR
    only_background = graded(SPLIT, {"q5": "no"})
    assert qa.story_summary(only_background["findings"])["storySeverity"] == qa.MINOR


def test_lettering_is_a_picture_note_never_the_story_verdict():
    verdict = graded(SPLIT, {"q6": "yes"})
    summary = qa.story_summary(verdict["findings"])
    assert summary["storySeverity"] == qa.ACCEPTABLE and not summary["storyReview"]
    (note,) = summary["pictureNotes"]
    assert (note["kind"], note["impact"]) == ("text", qa.MAJOR)


@pytest.mark.parametrize(("kind", "question", "want"), [
    ("identity", "Is Mira's hair the same colour and style as on Mira's sheet?", (qa.STORY, qa.CRITICAL)),
    ("identity", "Is Mira's face hidden (seen from behind, in shadow, or out of frame)?", (qa.STORY, qa.MAJOR)),
    ("place", "This place has these fixed elements: a front door. Does the picture show a door …?", (qa.STORY, qa.CRITICAL)),
    ("place", "If a door of this place is visible, does it look like this: wooden?", (qa.STORY, qa.MAJOR)),
    ("place", "Is Mira clearly taller than Eunho?", (qa.STORY, qa.MINOR)),
    ("opening", "Is the front door closed?", (qa.STORY, qa.CRITICAL)),
    ("screen", "Is Mira on the left half of the image?", (qa.STORY, qa.MAJOR)),
    ("expression", "Does Mira show wide eyes?", (qa.STORY, qa.MAJOR)),
    ("cut", "Does the clip cut?", (qa.PICTURE, qa.MAJOR)),
    ("a_new_kind", "?", (qa.STORY, qa.MAJOR)),  # unknown: never minor
])
def test_impact_by_kind_and_context(kind, question, want):
    assert qa.impact_of({"kind": kind, "question": question}) == want


def test_an_approved_outward_door_drawn_inward_is_critical():
    items = vf.checklist(_contract(openings=[_door(swingInto="hall")]))  # camera in the flat: the door swings away
    verdict = vf.grade(items, vf.judge(items, _reply(items, fact_door_swing="toward_camera")))
    (finding,) = verdict["findings"]
    assert (finding["kind"], finding["impact"], finding["likelySource"]) == (vf.DOOR_SWING, qa.CRITICAL, qa.SOURCE_IMAGE)
    assert vf.story_summary(verdict)["storySeverity"] == qa.CRITICAL


def test_fact_kinds_by_impact():
    assert vf.impact_of({"kind": vf.BEYOND_HIDDEN}) == (qa.STORY, qa.MINOR)
    assert vf.impact_of({"kind": vf.ANGLE}) == (qa.PICTURE, qa.MAJOR)
    assert vf.impact_of({"kind": vf.OPENINGS, "over": ["doors"]}) == (qa.STORY, qa.CRITICAL)
    assert vf.impact_of({"kind": vf.OPENINGS, "over": ["windows"]}) == (qa.STORY, qa.MAJOR)
    assert vf.impact_of({"kind": vf.HAIR_COLOUR}) == (qa.STORY, qa.CRITICAL)


# --- unsure is never a pass on a critical question -------------------------------------------------------------------


def test_an_unsure_answer_to_a_critical_question_is_unverified_never_a_pass():
    verdict = graded(SPLIT, {"q2": "unsure", "q4": "unsure", "q3": None})
    by_id = {f["id"]: f for f in verdict["findings"]}
    assert set(by_id) == {"q2", "q3"}  # the holding question (major) left unsure is not a finding
    assert all(f["unverified"] and f["severity"] == qa.SOFT and f["impact"] == qa.CRITICAL for f in by_id.values())
    summary = qa.story_summary(verdict["findings"])
    assert summary["storySeverity"] == qa.UNVERIFIED and summary["storyReview"] and summary["storyUnverified"] == [
        "q2", "q3"]
    door_look = [item(1, "place", "If a door of this place is visible, does it look like this: x?",
                      severity=qa.HARD, unsure_ok=True)]
    assert graded(door_look, {"q1": "unsure"})["findings"] == []  # it may be unsure: no door in view


def test_an_unverified_critical_fact_waits_for_the_owner_with_the_switch_on():
    items = vf.checklist(_contract(openings=[_door(swingInto="hall")]))
    verdict = vf.grade(items, vf.judge(items, _reply(items, fact_door_hinge="unsure")))
    (u,) = verdict["unverified"]
    assert u["kind"] == vf.DOOR_HINGE and u["unverified"] and u["impact"] == qa.CRITICAL
    kw = {"error": None, "acting": set(), "attempt": 0, "max_redraws": 2, "answered": 5,
          "unverified": verdict["unverified"]}
    assert vf.decide([], **kw) == vf.PASSED  # the hinge is listed only, as before
    assert vf.decide([], story=True, **kw) == vf.OWNER_REVIEW
    assert vf.story_summary(verdict)["storySeverity"] == qa.UNVERIFIED


# --- escalation: only a planned answer overrules a critical finding --------------------------------------------------


async def _run(items, vision, monkeypatch, severity=True):
    monkeypatch.setattr(check, "get_llm_provider", lambda provider_id: vision)
    monkeypatch.setattr(check.settings, "rc3_qa_calibration_enabled", True)
    monkeypatch.setattr(check.settings, "rc3_visual_qa_escalation_model", "on")
    monkeypatch.setattr(check.settings, "rc4_qa_story_severity_enabled", severity)
    return await check.run_check(
        job=_job(), media="keyframe", items=items, target=(b"\x89PNG\r\n\x1a\nframe", "image/png"),
        sheets=[("Mira", b"\xff\xd8sheet")], s3_prefix="rc3/p1/r1/qa", file_name="keyframe_SH1_frame-1.json")


DOOR = [item(1, "opening", "Is the front door closed?"), item(2, "screen", "Is Mira on the left half of the image?",
                                                               severity=qa.HARD)]


@pytest.mark.asyncio
@pytest.mark.parametrize("second", ["unsure", None])
async def test_an_escalation_that_answers_unsure_keeps_the_critical_finding(calls, monkeypatch, second):  # noqa: F811
    first = [{"id": "q1", "answer": "no", "seen": "the door stands open"},
             {"id": "q2", "answer": "no", "seen": "Mira on the right"}]
    again = [{"id": "q2", "answer": "yes", "seen": "left"}] + (
        [{"id": "q1", "answer": second, "seen": "cannot tell"}] if second else [])
    vision = Vision({"gemini-3.5-flash-lite": first, NEON: again})
    result = await _run(DOOR, vision, monkeypatch)
    assert [c[0] for c in vision.calls] == ["gemini-3.5-flash-lite", NEON]
    by_id = {f["id"]: f for f in result["findings"]}
    door = by_id["q1"]  # raised to hard, asked again, not overruled
    assert door["severity"] == qa.HARD and door["impact"] == qa.CRITICAL and door["escalationUnsure"]
    assert "overruledBy" not in door and "q1" in result["escalation"]["confirmed"]
    assert by_id["q2"]["overruledBy"] == NEON  # a major finding the escalation does not see: soft, as before
    assert result["level"] == "hard" and result["storySeverity"] == qa.CRITICAL and result["storyReview"]


@pytest.mark.asyncio
async def test_a_planned_escalation_answer_overrules_the_critical_finding(calls, monkeypatch):  # noqa: F811
    vision = Vision({"gemini-3.5-flash-lite": [{"id": "q1", "answer": "no", "seen": "open"},
                                              {"id": "q2", "answer": "yes", "seen": "left"}],
                     NEON: [{"id": "q1", "answer": "yes", "seen": "closed"}]})
    result = await _run(DOOR, vision, monkeypatch)
    (door,) = result["findings"]
    assert door["overruledBy"] == NEON and door["severity"] == qa.SOFT
    assert result["level"] == "soft" and result["storySeverity"] == qa.ACCEPTABLE and not result["storyReview"]


@pytest.mark.asyncio
async def test_with_the_switch_off_the_old_hard_soft_result_is_unchanged(calls, monkeypatch):  # noqa: F811
    vision = Vision({"gemini-3.5-flash-lite": [{"id": "q1", "answer": "no", "seen": "open"},
                                              {"id": "q2", "answer": "no", "seen": "right"}],
                     NEON: [{"id": "q2", "answer": "unsure", "seen": "?"}]})
    result = await _run(copy.deepcopy(DOOR), vision, monkeypatch, severity=False)
    by_id = {f["id"]: f for f in result["findings"]}
    assert by_id["q1"]["severity"] == qa.SOFT and by_id["q2"]["overruledBy"] == NEON  # unsure overrules, as before
    assert result["level"] == "soft"
    new = {"storySeverity", "storyReview", "storyUnverified", "pictureNotes"}
    assert not new & set(result)
    assert not {"impact", "dimension", "likelySource", "raisedFrom"} & {k for f in result["findings"] for k in f}


# --- likely source and the redraw guard ------------------------------------------------------------------------------


def test_likely_source_reads_the_instruction_before_blaming_the_picture():
    door = item(1, "opening", "Is the front door closed?")
    finding = {"kind": "opening"}
    assert qa.likely_source(finding, door, prompt="Mira waits. The front door is closed behind her.") == qa.SOURCE_IMAGE
    assert qa.likely_source(finding, door, direction="Mira opens the front door and steps in.") == qa.SOURCE_DIRECTION
    assert qa.likely_source(finding, door, storyboard="The front door stands open.") == qa.SOURCE_STORYBOARD
    assert qa.likely_source(finding, door, prompt="SET: the front door is ajar") == qa.SOURCE_PROMPT
    screen = item(2, "screen", "Is Mira on the left half of the image?")
    assert qa.likely_source({"kind": "screen"}, screen, prompt="Mira stands at screen right.") == qa.SOURCE_PROMPT
    hair = item(3, "identity", "Is Mira's hair the same colour and style as on Mira's sheet?",
                hair="long straight black hair")
    assert qa.likely_source({"kind": "identity"}, hair, references=["Eunho", "Eunho (face)"]) == qa.SOURCE_REFERENCE
    assert qa.likely_source({"kind": "identity"}, hair, references=["Mira (face)"],
                            prompt="LOOK: Mira has short blonde hair.") == qa.SOURCE_PROMPT
    assert qa.likely_source({"kind": "identity"}, hair, references=["Mira"]) == qa.SOURCE_IMAGE


def test_no_automatic_redraw_when_the_likely_source_is_upstream():
    items = [item(1, "opening", "Is the front door closed?"), item(2, "crowd", "Are there exactly 2 people?",
                                                                    severity=qa.HARD)]
    verdict = graded(items, {"q1": "no", "q2": "no"}, texts={"direction": "Mira opens the front door."})
    by_id = {f["id"]: f for f in verdict["findings"]}
    assert by_id["q1"]["likelySource"] == qa.SOURCE_DIRECTION and by_id["q2"]["likelySource"] == qa.SOURCE_IMAGE
    blocking = qa.blocking_findings(verdict, {"opening", "crowd"}, guard=True)
    assert [f["id"] for f in blocking] == ["q2"]  # the door finding waits for the owner
    # an older check (no likelySource) acts as before
    old = {"findings": [{"id": "q1", "kind": "opening", "severity": qa.HARD}]}
    assert qa.blocking_findings(old, {"opening"}) == old["findings"]


def test_the_fact_check_redraws_only_a_picture_mistake_with_the_switch_on():
    items = vf.checklist(_contract(openings=[_door(swingInto="hall")]))
    r = _reply(items, fact_door_swing="toward_camera")
    upstream = vf.grade(items, vf.judge(items, r), texts={
        "prompt": "The front door's leaf opens toward the camera, on the near side."})
    picture = vf.grade(items, vf.judge(items, r), texts={"prompt": "The front door opens away from the camera."})
    assert upstream["findings"][0]["likelySource"] == qa.SOURCE_PROMPT
    assert picture["findings"][0]["likelySource"] == qa.SOURCE_IMAGE
    kw = {"error": None, "acting": {vf.DOOR_SWING}, "attempt": 0, "max_redraws": 2, "answered": 5}
    assert vf.decide(upstream["findings"], **kw) == vf.REDRAW  # switch off: as before
    assert vf.decide(upstream["findings"], story=True, **kw) == vf.OWNER_REVIEW
    assert vf.decide(picture["findings"], story=True, **kw) == vf.REDRAW


def test_a_hair_question_without_a_reference_is_a_delivery_problem():
    items = vf.checklist(_contract())
    verdict = vf.grade(items, vf.judge(items, _reply(items, fact_hair_colour="blonde")), references=["Eunho"])
    (finding,) = verdict["findings"]
    assert finding["likelySource"] == qa.SOURCE_REFERENCE


# --- the fact check end to end (mocked vision) -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_check_frame_records_the_story_verdict_with_the_switch_on(monkeypatch):
    from app.workers.handlers import rc4_visual_facts_check as handler

    store = _Store()
    store.frame.update({"stagingBlock": "Mina waits by the front door.", "sentPrompt": "the front door"})

    async def get_frame(*ids):
        return copy.deepcopy(store.frame)

    store.get_frame = get_frame
    monkeypatch.setattr(handler.settings, "rc4_qa_story_severity_enabled", True)
    out, record, asked = await _check(monkeypatch, store=store, escalated={"fact_door_swing": "unsure", "fact_angle": "top_down"},
                                      answers={"fact_door_swing": "toward_camera", "fact_angle": "top_down"})
    by_kind = {f["kind"]: f for f in record["findings"]}
    assert by_kind[vf.DOOR_SWING]["impact"] == qa.CRITICAL and by_kind[vf.ANGLE]["dimension"] == qa.PICTURE
    assert record["storySeverity"] == qa.CRITICAL and record["storyReview"] is True
    assert [n["kind"] for n in record["pictureNotes"]] == [vf.ANGLE]
    assert record["status"] == vf.OWNER_REVIEW and out is False


@pytest.mark.asyncio
async def test_check_frame_writes_no_new_key_with_the_switch_off(monkeypatch):
    from app.workers.handlers import rc4_visual_facts_check as handler

    monkeypatch.setattr(handler.settings, "rc4_qa_story_severity_enabled", False)
    _out, record, _asked = await _check(monkeypatch, answers={"fact_door_swing": "toward_camera"},
                                        escalated={"fact_door_swing": "toward_camera"})
    assert not {"storySeverity", "storyReview", "storyUnverified", "pictureNotes"} & set(record)
    assert not {"impact", "dimension", "likelySource"} & set(record["findings"][0])


@pytest.mark.asyncio
async def test_the_plan_check_reads_what_the_frame_was_told(monkeypatch):
    from types import SimpleNamespace

    from app.services import firestore

    seen = []

    class Runs:
        async def get_frame(self, *ids):
            seen.append(ids)
            return {"stagingBlock": "staging", "imagePrompt": "board", "sentPrompt": "sent"}

    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: Runs())
    job = SimpleNamespace(project_id="p", rc3_run_id="r", rc3_direction_id="d", rc3_storyboard_id="s", rc3_shot_id="SH")
    assert await check.instruction_texts(job) == {"direction": "staging", "storyboard": "board", "prompt": "sent"}
    assert seen == [("p", "r", "d", "s", "SH")]
    assert await check.instruction_texts(SimpleNamespace(project_id="p")) == {}  # no ids: nothing read


# --- review fixes (integration review of 46b173738) -------------------------------------------------------------------


def test_the_no_lettering_rule_never_counts_as_asking_for_lettering():  # review 7
    from app.prompts.rc3_shot_rules import NO_LETTERING

    text = item(1, "text", "Is there any lettering drawn over the picture?", expect="no", severity=qa.HARD)
    assert not qa.contradicts(text, f"Mira waits by the door. {NO_LETTERING}")
    assert not qa.contradicts(text, "Mina reads the words on the letter.")
    assert not qa.contradicts(text, "글자, 말풍선은 넣지 않는다. Draw it without any caption.")
    assert qa.contradicts(text, "A caption reads 'BANG' across the top.")
    verdict = graded([text], {"q1": "yes"}, texts={"prompt": f"Mira waits. {NO_LETTERING}"})
    assert verdict["findings"][0]["likelySource"] == qa.SOURCE_IMAGE
    assert [f["id"] for f in qa.blocking_findings(verdict, {"text"})] == ["q1"]  # the lettering redraw acts


@pytest.mark.parametrize(("text", "want"), [
    ("The front door is open. The bathroom door is closed.", False),  # another door
    ("The door is not closed.", False),  # denied
    ("Do not show the door shut.", False),
    ("The door does not open yet, and Mira waits.", False),
    ("The front door is closed behind her.", True),
    ("Mira shuts the front door.", True),
    ("The door is closed.", False),  # one word "door" for "front door": unsure, the picture is blamed
])
def test_an_opening_counts_only_when_this_door_is_said_to_be_in_the_other_state(text, want):  # review 8
    assert qa.contradicts(item(1, "opening", "Is the front door open?"), text) is want


def test_an_opening_in_korean_and_a_one_word_label():  # review 8
    ko = item(1, "opening", "Is 현관문 open?")
    assert qa.contradicts(ko, "현관문이 닫혀 있다.")
    assert not qa.contradicts(ko, "현관문이 닫혀 있지 않다.")
    assert not qa.contradicts(ko, "욕실 문이 닫혀 있다.")
    door = item(2, "opening", "Is the door closed?")
    assert qa.contradicts(door, "Mira opens the door.")
    assert not qa.contradicts(door, "Mira opens the bathroom door.")


@pytest.mark.parametrize(("text", "want"), [
    ("Mira stands at the left, her right hand on the table.", False),
    ("Mira, on the left, faces right toward Joon.", False),
    ("Mira faces right toward Joon.", False),  # a direction she faces, not her place on the screen
    ("Mira stands at screen right.", True),
    ("Mira is not on the right.", False),
])
def test_a_screen_side_counts_only_as_a_place_on_the_screen(text, want):  # review 8
    assert qa.contradicts(item(1, "screen", "Is Mira on the left half of the image?"), text) is want


@pytest.mark.parametrize("question", [
    "Does Mira wear this: a navy coat with a badge on the left lapel?",
    "Does Mira wear this throughout the clip: a navy coat?",
    "Is Mira wearing this: a navy coat?",
    "Does Mira's hair look like this: long black hair?",
    "Does Mira show these marks: a scar? (unsure if that part of Mira is not in view)",
])
def test_the_person_of_a_record_question_is_their_name(question):  # review 9
    assert qa.who_of({"question": question}) == "Mira"
    outfit = {"kind": "record_outfit", "question": question}
    assert qa.likely_source({"kind": "record_outfit"}, outfit, references=["Mira (face)", "Mira"]) == qa.SOURCE_IMAGE
    assert qa.likely_source({"kind": "record_outfit"}, outfit, references=["Joon"]) == qa.SOURCE_REFERENCE


def test_an_unreadable_name_is_no_person():  # review 9: unsure, so no reference blame
    long = {"kind": "identity", "question": "Is the tall woman by the window near the door hair right?"}
    assert qa.who_of(long) is None
    assert qa.likely_source({"kind": "identity"}, long, references=[]) == qa.SOURCE_IMAGE


@pytest.mark.parametrize("status", [vf.UNCHECKED])
def test_an_unchecked_fact_check_is_not_checked_never_ok(status):  # review 10
    record = vf.record(contract={"contractId": "c"}, image_key="i", job_id="j", attempt=0, items=[], answers=None,
                       verdict=None, status=status, error="no Gemini API key configured", acting=set(), max_redraws=2,
                       stamp={}, story=True)
    assert record["storySeverity"] == qa.NOT_CHECKED and record["storyReview"] is True


@pytest.mark.asyncio
async def test_check_frame_that_cannot_run_records_not_checked(monkeypatch):  # review 10
    from app.workers.handlers import rc4_visual_facts_check as handler

    monkeypatch.setattr(handler.settings, "rc4_qa_story_severity_enabled", True)
    _out, record, asked = await _check(monkeypatch, answers={}, contract={"contractId": "c-1"})  # no basis
    assert record["status"] == vf.UNCHECKED and record["storySeverity"] == qa.NOT_CHECKED and asked == []


@pytest.mark.asyncio
async def test_a_plan_check_that_cannot_run_is_not_checked(calls, monkeypatch):  # noqa: F811  review 10
    monkeypatch.setattr(check.settings, "gemini_api_key", "")
    monkeypatch.setattr(check, "check_route", lambda video=False: check.Route("visual_qa", "gemini", "m", None, None))
    monkeypatch.setattr(check.settings, "rc4_qa_story_severity_enabled", True)
    result = await check.run_check(job=_job(), media="keyframe", items=DOOR, target=(b"x", "image/png"), sheets=[],
                                   s3_prefix="rc3/p1/r1/qa", file_name="k.json")
    assert result["error"] and result["level"] is None and result["storySeverity"] == qa.NOT_CHECKED


def test_a_crowd_question_answered_by_its_count_alone_is_answered():  # review 11
    crowd = [item(1, "crowd", "Are there exactly 2 people?", severity=qa.HARD, count=2, report="count")]
    r = {"answers": [{"id": "q1", "count": 2, "seen": "two people"}]}
    verdict = qa.grade(crowd, qa.judge(crowd, r, structured=True), r)
    assert verdict["findings"] == [] and verdict["level"] == "ok"
    wrong = {"answers": [{"id": "q1", "count": 3, "seen": "three"}]}
    verdict = qa.grade(crowd, qa.judge(crowd, wrong, structured=True), wrong)
    (finding,) = verdict["findings"]
    assert finding["impact"] == qa.CRITICAL and not finding.get("unverified")


def test_the_redraw_guard_follows_the_switch():  # review 12
    """The guard acts only when the caller passes the switch on; this module reads no settings (test_rc3_derived)."""
    import inspect

    from app.workers.handlers import rc3_clip_generation, rc3_frame_generation

    stored = {"findings": [{"id": "q1", "kind": "opening", "severity": qa.HARD, "likelySource": qa.SOURCE_DIRECTION}]}
    assert qa.blocking_findings(stored, {"opening"}) == stored["findings"]  # stored while on, acted on now it is off
    assert qa.blocking_findings(stored, {"opening"}, guard=False) == stored["findings"]
    assert qa.blocking_findings(stored, {"opening"}, guard=True) == []
    for handler in (rc3_frame_generation, rc3_clip_generation):  # each redraw passes the switch's current value
        assert "guard=get_settings().rc4_qa_story_severity_enabled" in inspect.getsource(handler)
