"""Audit P2.3: vision QA calibration (structured answers, direction-aware corrections, escalation, κ gate)."""

import pytest

from app.core import rc3_profiles
from app.core import rc3_visual_qa as qa
from app.core.model_routing import NEON
from app.prompts.rc3_visual_qa import ACTIVE_RC3_VISUAL_QA_STRUCTURED_PROMPT
from app.providers.llm.base import Usage
from app.workers.handlers import rc3_visual_qa_check as check
from scripts import rc3_visual_qa_calibrate as calibrate
from tests import test_rc3_clip_handler as clip_tests
from tests.test_rc3_visual_qa import calls, doc  # noqa: F401


def crowd(count=2, names=("Mira", "Eunho")):
    return {"id": "q1", "kind": "crowd", "severity": qa.HARD, "question": "exactly?", "expect": "yes",
            "correction": "redraw the keyframe with nobody else in the frame", "count": count,
            "report": "count", "names": list(names)}


def hair(text="long straight black hair"):
    return {"id": "q2", "kind": "identity", "severity": qa.HARD, "question": "hair?", "expect": "yes",
            "correction": "redraw with the hair", "hair": text, "report": "hair"}


def costume(text="navy school blazer, white shirt, pleated skirt"):
    return {"id": "q3", "kind": "identity", "severity": qa.HARD, "question": "costume?", "expect": "yes",
            "correction": "redraw with the costume", "costume": text, "report": "garments"}


def reply(**answers):
    return {"answers": [{"id": k, **v} for k, v in answers.items()]}


# --- structured answers --------------------------------------------------------------------


def test_the_counted_number_decides_and_the_correction_says_which_way():
    too_many = qa.judge([crowd()], reply(q1={"answer": "yes", "seen": "two people", "count": 3}), structured=True)
    assert too_many["level"] == "hard"
    assert too_many["findings"][0]["correction"] == (
        "redraw the keyframe with only Mira, Eunho in the frame; remove the extra person"
    )
    too_few = qa.judge([crowd()], reply(q1={"answer": "yes", "seen": "one girl", "count": 1}), structured=True)
    assert too_few["findings"][0]["correction"] == (
        "redraw the keyframe with all of Mira, Eunho in the frame, each as on their sheet; nobody else"
    )
    # The integer wins over a stray number in the words.
    right = qa.judge([crowd()], reply(q1={"answer": "no", "seen": "three people", "count": 2}), structured=True)
    assert right["level"] == "ok" and right["passed"] == 1
    # Without the switch the count field is not read.
    old = qa.judge([crowd()], reply(q1={"answer": "yes", "seen": "", "count": 3}))
    assert old["level"] == "ok"


def test_the_crowd_correction_falls_back_and_an_empty_frame_removes_everyone():
    empty = crowd(count=0, names=())
    found = qa.judge([empty], reply(q1={"answer": "no", "seen": "", "count": 1}), structured=True)
    assert found["findings"][0]["correction"] == "redraw the keyframe with nobody in the frame; remove every person"
    unknown = qa.judge([crowd()], reply(q1={"answer": "no", "seen": "a few"}), structured=True)
    assert unknown["findings"][0]["correction"] == crowd()["correction"]


def test_hair_enums_overrule_a_yes_only_when_they_contradict_the_card():
    brown = qa.judge([hair()], reply(q2={"answer": "yes", "seen": "", "hair_colour": "brown"}), structured=True)
    assert brown["level"] == "hard"
    short = qa.judge([hair()], reply(q2={"answer": "yes", "seen": "", "hair_length": "short"}), structured=True)
    assert short["level"] == "hard"
    fine = qa.judge(
        [hair()], reply(q2={"answer": "yes", "seen": "", "hair_colour": "black", "hair_length": "medium"}),
        structured=True,
    )
    assert fine["level"] == "ok"
    # A "no" is never turned into a "yes".
    no = qa.judge([hair()], reply(q2={"answer": "no", "seen": "", "hair_colour": "black"}), structured=True)
    assert no["level"] == "hard"


def test_garments_are_compared_with_the_card_by_family():
    other = qa.judge([costume()], reply(q3={"answer": "yes", "seen": "", "garments": ["red dress", "white sneakers"]}),
                     structured=True)
    assert other["level"] == "hard"
    close = qa.judge([costume()], reply(q3={"answer": "yes", "seen": "", "garments": ["grey hoodie", "jeans"]}),
                     structured=True)
    assert close["level"] == "ok"  # a top on both sides: not a contradiction in code
    assert qa.garment_families("교복 재킷과 치마") == {"uniform", "outer", "skirt"}


def test_an_unsure_hard_answer_is_a_soft_finding_unless_unsure_is_the_answer():
    door = {"id": "q4", "kind": "place", "severity": qa.HARD, "question": "door?", "expect": "yes",
            "correction": "redraw the door", "unsure_ok": True}
    soft = {"id": "q5", "kind": "screen", "severity": qa.SOFT, "question": "left?", "expect": "yes", "correction": "x"}
    verdict = qa.judge(
        [crowd(), door, soft],
        reply(q1={"answer": "unsure", "seen": "too dark"}, q4={"answer": "unsure", "seen": ""},
              q5={"answer": "unsure", "seen": ""}),
        structured=True,
    )
    assert verdict["level"] == "soft" and verdict["unsure"] == 3
    assert [(f["id"], f["severity"], f["unsure"], f["seen"]) for f in verdict["findings"]] == [
        ("q1", qa.SOFT, True, "too dark")
    ]
    missing = qa.judge([crowd()], {"answers": []}, structured=True)
    assert missing["findings"][0]["seen"] == "no answer" and missing["unanswered"] == 1
    assert qa.judge([crowd()], {"answers": []})["findings"] == []


def test_the_checklist_asks_for_structured_answers_only_with_the_switch():
    items = qa.keyframe_checklist(doc(), "SH1", structured=True)
    first = items[0]
    assert (first["kind"], first["report"], first["count"], first["names"]) == ("crowd", "count", 1, ["Mira"])
    assert "report" not in qa.keyframe_checklist(doc(), "SH1")[0]
    sent = qa.payload("keyframe", items, [], structured=True)["questions"][0]
    assert sent == {"id": "q1", "question": first["question"], "report": "count"}
    assert "report" not in qa.payload("keyframe", items, [])["questions"][0]
    assert qa.reply_errors(reply(q1={"answer": "yes", "seen": "", "count": 1}), structured=True) == []
    assert qa.reply_errors(reply(q1={"answer": "yes", "seen": "", "count": 1})) != []


# --- the κ gate ----------------------------------------------------------------------------


# D-03: a calibration record is stamped with the model and prompt version it measured (tests/test_rc3_qa_calibration_stamp.py).
STAMP = {"model": "gemini-3.5-flash-lite", "promptId": ACTIVE_RC3_VISUAL_QA_STRUCTURED_PROMPT.id,
         "promptVersion": ACTIVE_RC3_VISUAL_QA_STRUCTURED_PROMPT.version}


def test_only_kinds_the_calibration_marks_ready_act():
    stored = {"kinds": {"crowd": {"n": 60, "kappa": 0.71, "ready": True},
                        "identity": {"n": 60, "kappa": 0.42, "ready": False}}, "stamp": STAMP}
    assert qa.acting_kinds({"crowd", "identity", "text"}, stored, expected=STAMP) == {"crowd"}
    assert qa.acting_kinds({"crowd"}, None, expected=STAMP) == set()


@pytest.mark.asyncio
async def test_the_worker_reads_the_calibration_once_and_acts_on_nothing_without_it(monkeypatch):
    from app.services import firestore

    reads = []

    class Runs:
        async def get_qa_calibration(self):
            reads.append(1)
            return {"kinds": {"crowd": {"n": 60, "kappa": 0.71, "ready": True}}, "stamp": STAMP}

    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: Runs())
    monkeypatch.setattr(check.settings, "rc3_visual_qa_model", STAMP["model"])
    monkeypatch.setattr(check.settings, "rc3_visual_qa_redraw_kinds", "crowd,text")
    monkeypatch.setattr(check, "_calibration", {"at": 0.0, "doc": None})
    monkeypatch.setattr(check.settings, "rc3_qa_calibration_enabled", False)
    assert await check.acting_kinds() == {"crowd", "text"} and reads == []
    monkeypatch.setattr(check.settings, "rc3_qa_calibration_enabled", True)
    assert await check.acting_kinds() == {"crowd"}
    assert await check.acting_kinds() == {"crowd"} and reads == [1]


# --- escalation ----------------------------------------------------------------------------


class Vision:
    """A fake Gemini answering by model."""

    def __init__(self, by_model):
        self.by_model, self.calls = by_model, []

    async def generate_structured(self, model, prompt, schema, **kwargs):
        self.calls.append((model, prompt, kwargs))
        answers = self.by_model[model]
        if isinstance(answers, Exception):
            raise answers
        return {"answers": answers}, Usage(2000, 300, 2300)


def _job():
    return clip_tests.SimpleNamespace(id="frame-1", project_id="p1", user_id="u1", type="rc3_frame")


async def _run(items, vision, monkeypatch):
    monkeypatch.setattr(check, "get_llm_provider", lambda provider_id: vision)
    monkeypatch.setattr(check.settings, "rc3_qa_calibration_enabled", True)
    # the switch; 12-18: the escalation itself always runs on Gemini 4 Neon (``visual_qa_critical``)
    monkeypatch.setattr(check.settings, "rc3_visual_qa_escalation_model", "gemini-3.8-flash")
    return await check.run_check(
        job=_job(), media="keyframe", items=items, target=(b"\x89PNG\r\n\x1a\nframe", "image/png"),
        sheets=[("Mira", b"\xff\xd8sheet")], s3_prefix="rc3/p1/r1/qa", file_name="keyframe_SH1_frame-1.json",
    )


@pytest.mark.asyncio
async def test_a_hard_finding_the_escalation_model_does_not_see_becomes_soft(calls, monkeypatch):  # noqa: F811
    items = [crowd(count=1, names=("Mira",)), {**hair(), "id": "q2"}]
    vision = Vision({
        "gemini-3.5-flash-lite": [{"id": "q1", "answer": "yes", "seen": "", "count": 2},
                             {"id": "q2", "answer": "no", "seen": "short brown hair"}],
        NEON: [{"id": "q1", "answer": "yes", "seen": "", "count": 1},
                           {"id": "q2", "answer": "no", "seen": "short brown hair"}],
    })
    result = await _run(items, vision, monkeypatch)
    assert [c[0] for c in vision.calls] == ["gemini-3.5-flash-lite", NEON]
    assert vision.calls[0][2]["system_instruction"] == ACTIVE_RC3_VISUAL_QA_STRUCTURED_PROMPT.render()
    assert result["promptId"] == "rc3_visual_qa_structured"
    by_id = {f["id"]: f for f in result["findings"]}
    assert (by_id["q1"]["severity"], by_id["q1"]["overruledBy"]) == (qa.SOFT, NEON)
    assert by_id["q2"]["severity"] == qa.HARD and "overruledBy" not in by_id["q2"]
    assert result["level"] == "hard"
    escalation = result["escalation"]
    assert (escalation["asked"], escalation["confirmed"], escalation["error"]) == (["q1", "q2"], ["q2"], None)
    assert escalation["callKey"] == "rc3/p1/r1/qa/keyframe_SH1_frame-1_escalated.json" and escalation["costUsd"] > 0
    assert result["callKey"] == "rc3/p1/r1/qa/keyframe_SH1_frame-1.json"


@pytest.mark.asyncio
async def test_a_failed_escalation_keeps_the_findings_and_a_clean_check_is_not_escalated(calls, monkeypatch):  # noqa: F811
    items = [crowd(count=1, names=("Mira",))]
    vision = Vision({"gemini-3.5-flash-lite": [{"id": "q1", "answer": "yes", "seen": "", "count": 2}],
                     NEON: RuntimeError("quota")})
    result = await _run(items, vision, monkeypatch)
    assert result["level"] == "hard" and result["escalation"]["confirmed"] is None
    assert "quota" in result["escalation"]["error"]
    clean = Vision({"gemini-3.5-flash-lite": [{"id": "q1", "answer": "yes", "seen": "", "count": 1}]})
    result = await _run(items, clean, monkeypatch)
    assert result["level"] == "ok" and "escalation" not in result and len(clean.calls) == 1


# --- the labelling sheet -------------------------------------------------------------------


def test_the_sheet_links_each_image_and_the_record_holds_the_thresholds():
    check_doc = {"items": [crowd()], "answers": [{"id": "q1", "answer": "yes", "seen": "two"}]}
    rows = calibrate.rows_from(
        [{"shotId": "SH1", "visualQa": check_doc, "imageUrl": "https://cdn/f.png"}],
        [{"shotId": "SH1", "visualQa": check_doc, "videoUrl": "https://cdn/c.mp4"}],
    )
    assert [(r["media"], r["image"]) for r in rows] == [("keyframe", "https://cdn/f.png"), ("clip", "https://cdn/c.mp4")]
    assert set(calibrate.COLUMNS) >= set(rows[0])
    record = calibrate.calibration_doc({"crowd": {"n": 50, "kappa": 0.6, "ready": True}}, "labels.csv", STAMP)
    assert (record["minItems"], record["kappaReady"], record["source"]) == (50, 0.6, "labels.csv")
    assert record["stamp"] == STAMP


def test_rc3_v3_turns_on_calibration():
    assert rc3_profiles.PROFILES["rc3.v3"]["rc3_qa_calibration_enabled"] is True
    # Nothing acts until a kind is configured and calibrated.
    assert rc3_profiles.PROFILES["rc3.v3"]["rc3_visual_qa_redraw_kinds"] == ""
