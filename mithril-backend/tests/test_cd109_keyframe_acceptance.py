"""CD-109 (3): the keyframe acceptance gate (``app/core/rc3_keyframe_acceptance.py``) and its use by Step 6.

Synthetic frame docs only (no client data). With the gate on (``rc3_step45_consistency_enabled`` with
``rc3_handoff_carry_enabled`` and the scene graph), ``rc3_video.frame_approved`` and ``storyboard_approved`` refuse a
failed keyframe even when the director approved it; a review keyframe is admitted and reported while
``REVIEW_BLOCKS_STEP6`` is off, and admitted only when its approval's ``acknowledgedReasons`` lists every review code
with it on (both are tested); the video-plan and clip creators name the blocking shots and the shots to review; the
video-request and clip handlers stop before any call. Off: the old rule, byte for byte.
"""

import copy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.config import get_settings
from app.core import rc3_keyframe_acceptance as ka
from app.core import rc3_video
from app.services.firestore import Rc3StoryboardRefused
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_video_request_generation as vr_handler
from tests import test_rc3_clip_handler as clip_tests
from tests import test_rc3_video_request_handler as vr_tests
from tests import test_rc3_video_route as route_tests

SWITCH = "rc3_step45_consistency_enabled"
# The switches the gate needs on with it (config: "With rc3_handoff_carry_enabled and the scene graph also on").
NEEDED = ("rc3_handoff_carry_enabled", "rc3_scene_graph_enabled")


@pytest.fixture
def gate(monkeypatch):
    """The gate (the switch and the two it needs), with the visual check off unless a test turns it on (so
    ``qa_expected`` is known)."""
    settings = get_settings()
    monkeypatch.setattr(settings, "rc3_visual_qa_enabled", False)
    for name in NEEDED:
        monkeypatch.setattr(settings, name, False)

    def set_(on: bool) -> None:
        monkeypatch.setattr(settings, SWITCH, on)
        for name in NEEDED:
            monkeypatch.setattr(settings, name, on)

    set_(False)
    return set_


@pytest.fixture(params=[False, True], ids=["review_reported", "review_blocks"])
def review_blocks(request, monkeypatch):
    """``REVIEW_BLOCKS_STEP6`` both ways: False is the shipped value; True is the rule once a page acknowledges."""
    monkeypatch.setattr(ka, "REVIEW_BLOCKS_STEP6", request.param)
    return request.param


def test_review_reasons_do_not_block_as_shipped():
    assert ka.REVIEW_BLOCKS_STEP6 is False


def _frame(shot="A", key="k1", **extra):
    doc = {
        "shotId": shot,
        "status": "done",
        "imageKey": key,
        "prompt": f"S-{shot}\n\nV-{shot}",
        "imageUrl": f"https://cdn/{key}.png",
        "approval": {"imageKey": key, "storyboardDigest": "d1"},
        "error": None,
        "missing": [],
    }
    doc.update(extra)
    return doc


def _storyboard(shots=("A", "B")):
    return {"storyboardDigest": "d1", "storyboard": {"frames": [
        {"shot_id": s, "start_state": f"S-{s}", "visual_instruction": f"V-{s}"} for s in shots]}}


def _qa(*findings, **extra):
    base = {"level": ka.HARD if any(f.get("severity") == "hard" for f in findings) else "soft" if findings else "ok",
            "findings": list(findings), "asked": 5, "passed": 5 - len(findings), "unsure": 0, "unanswered": 0,
            "error": None, "checkedAt": "2026-12-09T10:00:05+00:00"}
    base.update(extra)
    return base


def _finding(fid, kind, severity, correction="fix it", **extra):
    return {"id": fid, "kind": kind, "severity": severity, "seen": "something", "expected": "yes",
            "correction": correction, **extra}


def _codes(result):
    return [r["code"] for r in result["reasons"]]


# --- evaluate: each code --------------------------------------------------------------------------------------------


def test_a_clean_frame_passes():
    result = ka.evaluate(_frame(visualQa=_qa(), drawnAt="2026-12-09T10:00:00+00:00",
                                specCheck={"added": [], "dropped": []}, providerTextCheck={"flagged": False},
                                envTrace={"warnings": []}), qa_expected=True)
    assert result == {"schema": "rc4.keyframe_acceptance.v1", "status": "passed", "reasons": []}


@pytest.mark.parametrize(
    "extra, code",
    [
        ({"status": "drawing"}, ka.NOT_DRAWN),
        ({"imageKey": None}, ka.NOT_DRAWN),
        ({"error": "provider refused"}, ka.DRAW_ERROR),
        ({"visualQa": _qa(_finding("q1", "crowd", "hard"))}, ka.QA_HARD),
        ({"visualQa": _qa(level="hard")}, ka.QA_HARD),
        ({"visualQa": _qa(unanswered=2)}, ka.QA_UNANSWERED),
        ({"specCheck": {"added": ["CHAR:LISTENER"], "dropped": []}}, ka.SPEC_PERSON_ADDED),
        ({"specCheck": {"added": ["CHAR:LISTENER"], "dropped": [], "partners": ["CHAR:P9"]}}, ka.SPEC_PERSON_ADDED),
        ({"specCheck": {"added": [], "dropped": ["CHAR:P1"]}, "shotSpec": {"visibleCast": [{"entityId": "P1"}]}},
         ka.SPEC_PERSON_DROPPED),
        ({"missing": ["CHAR:P2"], "shotSpec": {"visibleCast": [{"entityId": "P2"}]}}, ka.SHEETS_MISSING),
        # missing_for_shot writes bare entity IDs
        ({"missing": ["P2", "L1"], "shotSpec": {"visibleCast": [{"entityId": "P2"}]}}, ka.SHEETS_MISSING),
        ({"envTrace": {"warnings": ["BACKGROUND_PEOPLE_CHECK_FAILED"]}}, ka.BACKGROUND_PEOPLE_CHECK_FAILED),
    ],
)
def test_each_failing_code(extra, code):
    result = ka.evaluate(_frame(**extra))
    assert result["status"] == "failed" and _codes(result) == [code]
    assert all(set(r) == {"code", "detail", "source"} | ({"kind"} if r["source"] == "visualQa" else set())
               for r in result["reasons"])


@pytest.mark.parametrize(
    "extra, code",
    [
        ({"visualQa": _qa(_finding("q2", "expression", "soft", correction="make her smile"))}, ka.QA_SOFT),
        ({"visualQa": _qa(_finding("q3", "crowd", "soft", unsure=True))}, ka.QA_UNSURE),
        ({"visualQa": _qa(_finding("q4", "crowd", "soft", overruledBy="gemini-pro"))}, ka.QA_OVERRULED),
        ({"envTrace": {"warnings": ["FAR_SIDE_HAS_NO_PICTURE"], "farSide": [{"door": "D1", "zone": "hall"}]}},
         ka.FAR_SIDE_HAS_NO_PICTURE),
        ({"envTrace": {"warnings": ["DOOR_SWING_UNKNOWN"]}}, ka.DOOR_SWING_UNKNOWN),
        ({"envTrace": {"warnings": ["STAGING_NOT_SENT"]}}, ka.STAGING_NOT_SENT),
        ({"envTrace": {"warnings": ["SOMETHING_NEW"]}}, ka.ENV_TRACE_WARNING),
        ({"envTrace": {"schema": 1, "error": "KeyError: x"}}, ka.ENV_TRACE_ERROR),
        ({"partnersError": "read failed"}, ka.PARTNER_NOT_READ),
        # transient check-model failure, and #1010 D5's warn-only Korean flag: review, not failed (M3)
        ({"visualQa": _qa(error="no Gemini API key configured", level=None)}, ka.QA_ERROR),
        ({"providerTextCheck": {"hangulShare": 0.4, "flagged": True}}, ka.PROVIDER_TEXT_FLAGGED),
    ],
)
def test_each_review_code(extra, code):
    result = ka.evaluate(_frame(**extra))
    assert result["status"] == "review" and _codes(result) == [code]


def test_a_soft_finding_is_listed_with_its_correction():
    result = ka.evaluate(_frame(visualQa=_qa(_finding("q2", "expression", "soft", correction="make her smile"))))
    assert "correction: make her smile" in result["reasons"][0]["detail"]
    assert result["reasons"][0]["source"] == "visualQa"


def test_an_overruled_hard_finding_stays_review_not_failed():
    # The escalation made it soft and marked it; a finding still marked hard with overruledBy is overruled too.
    for severity in ("soft", "hard"):
        qa = _qa(_finding("q1", "crowd", severity, overruledBy="gemini-pro"), level="soft")
        result = ka.evaluate(_frame(visualQa=qa))
        assert result["status"] == "review" and _codes(result) == [ka.QA_OVERRULED]
        assert "overruled by gemini-pro" in result["reasons"][0]["detail"]


def test_a_dropped_sheet_of_someone_off_screen_or_at_the_edge_is_not_a_failure():
    # The over-the-shoulder partner is not in visibleCast: their sheet is dropped and the frame passes.
    frame = _frame(specCheck={"added": ["ITEM:SWORD"], "dropped": ["CHAR:PARTNER", "ITEM:CUP"]},
                   shotSpec={"visibleCast": [{"entityId": "P1"}]})
    assert ka.evaluate(frame)["status"] == "passed"


@pytest.mark.parametrize("partners", [["CHAR:P9"], ["P9"]])
def test_an_edge_partner_sheet_is_never_a_spec_failure(partners):
    # B1: the frame worker records a close-up's edge partner in specCheck.partners; even if the ID is also in added
    # (or dropped while in visibleCast), the partner is not a person the storyboard failed to name.
    added = _frame(specCheck={"added": ["CHAR:P9"], "dropped": [], "partners": partners})
    assert ka.evaluate(added)["status"] == "passed"
    dropped = _frame(specCheck={"added": [], "dropped": ["CHAR:P9"], "partners": partners},
                     shotSpec={"visibleCast": [{"entityId": "P9"}]})
    assert ka.evaluate(dropped)["status"] == "passed"
    # another added person still fails
    other = _frame(specCheck={"added": ["CHAR:P9", "CHAR:P3"], "dropped": [], "partners": partners})
    result = ka.evaluate(other)
    assert _codes(result) == [ka.SPEC_PERSON_ADDED] and result["reasons"][0]["detail"].startswith("CHAR:P3")


def test_missing_counts_only_a_person_in_the_frame():
    # H2: `missing` is written at queue time from the beats' actors and the scene's place. An actor not in the
    # frame, the place, and non-character IDs say nothing about this picture.
    visible = {"visibleCast": [{"entityId": "P1"}]}
    for missing in (["P3", "L1"], ["CHAR:P3"], ["LOC:P1", "ITEM:P1"], ["P1"]):
        frame = _frame(missing=missing, shotSpec=visible if missing != ["P1"] else None)
        assert ka.evaluate(frame)["status"] == "passed", missing
    result = ka.evaluate(_frame(missing=["P3", "P1", "L1", "CHAR:P1"], shotSpec=visible))
    assert result["status"] == "failed" and result["reasons"] == [
        {"code": ka.SHEETS_MISSING, "detail": "P1, CHAR:P1", "source": "frame"}]


def test_informational_trace_warnings_pass():
    frame = _frame(envTrace={"warnings": ["PLACE_RECORD_FROM_OLD_PICTURE", "STATE_SHEET_REPLACED"]})
    assert ka.evaluate(frame)["status"] == "passed"


def test_no_check_recorded_is_review_only_when_a_check_was_expected():
    assert ka.evaluate(_frame(visualQa=None))["status"] == "passed"
    result = ka.evaluate(_frame(visualQa=None), qa_expected=True)
    assert result["status"] == "review" and _codes(result) == [ka.QA_NOT_RECORDED]


def test_a_check_made_on_an_earlier_draw_is_not_read():
    old = _qa(_finding("q1", "crowd", "hard"), checkedAt="2026-12-09T09:00:00+00:00")
    frame = _frame(visualQa=old, drawnAt="2026-12-09T10:00:00+00:00")
    assert ka.evaluate(frame)["status"] == "passed"
    result = ka.evaluate(frame, qa_expected=True)
    assert _codes(result) == [ka.QA_NOT_RECORDED] and "earlier draw" in result["reasons"][0]["detail"]
    fresh = _frame(visualQa={**old, "checkedAt": "2026-12-09T10:00:01+00:00"}, drawnAt="2026-12-09T10:00:00+00:00")
    assert ka.evaluate(fresh)["status"] == "failed"


def test_reasons_are_in_a_fixed_order_failed_first_then_review():
    frame = _frame(
        envTrace={"warnings": ["FAR_SIDE_HAS_NO_PICTURE", "BACKGROUND_PEOPLE_CHECK_FAILED"]},
        visualQa=_qa(_finding("q9", "edge", "soft"), _finding("q1", "crowd", "hard"), _finding("q5", "edge", "soft")),
        providerTextCheck={"flagged": True},
        missing=["CHAR:P2"],
        shotSpec={"visibleCast": [{"entityId": "P2"}]},
        error="boom",
    )
    result = ka.evaluate(frame)
    assert result["status"] == "failed"
    assert _codes(result) == [
        ka.DRAW_ERROR, ka.QA_HARD, ka.SHEETS_MISSING, ka.BACKGROUND_PEOPLE_CHECK_FAILED,
        ka.QA_SOFT, ka.QA_SOFT, ka.PROVIDER_TEXT_FLAGGED, ka.FAR_SIDE_HAS_NO_PICTURE,
    ]
    soft = [r["detail"] for r in result["reasons"] if r["code"] == ka.QA_SOFT]
    assert soft == sorted(soft) and soft[0].startswith("q5")
    # Deterministic: the same frame, its findings in another order, gives the same list.
    shuffled = copy.deepcopy(frame)
    shuffled["visualQa"]["findings"].reverse()
    shuffled["envTrace"]["warnings"].reverse()
    assert ka.evaluate(shuffled) == result


def test_unacknowledged(review_blocks):
    review = ka.evaluate(_frame(visualQa=_qa(_finding("q2", "expression", "soft")),
                                envTrace={"warnings": ["FAR_SIDE_HAS_NO_PICTURE"]}))
    # to_review reports what a person should look at, whatever REVIEW_BLOCKS_STEP6 says
    assert [r["code"] for r in ka.to_review(review, {})] == [ka.QA_SOFT, ka.FAR_SIDE_HAS_NO_PICTURE]
    assert [r["code"] for r in ka.to_review(review, {"acknowledgedReasons": [ka.QA_SOFT]})] == [
        ka.FAR_SIDE_HAS_NO_PICTURE]
    if review_blocks:
        assert [r["code"] for r in ka.unacknowledged(review, {})] == [ka.QA_SOFT, ka.FAR_SIDE_HAS_NO_PICTURE]
        assert [r["code"] for r in ka.unacknowledged(review, {"acknowledgedReasons": [ka.QA_SOFT]})] == [
            ka.FAR_SIDE_HAS_NO_PICTURE]
        assert ka.unacknowledged(review, {"acknowledgedReasons": [ka.QA_SOFT, ka.FAR_SIDE_HAS_NO_PICTURE]}) == []
        assert ka.unacknowledged(review, {"acknowledgedReasons": "VISUAL_QA_SOFT_FINDING"}) == review["reasons"]
    else:
        assert ka.unacknowledged(review, {}) == [] and ka.unacknowledged(review, None) == []
    failed = ka.evaluate(_frame(missing=["CHAR:P2"], shotSpec={"visibleCast": [{"entityId": "P2"}]},
                                envTrace={"warnings": ["DOOR_SWING_UNKNOWN"]}))
    failed_only = [r for r in failed["reasons"] if r["code"] == ka.SHEETS_MISSING]
    # a failed reason blocks whatever is acknowledged; the review reason blocks only when review blocks
    assert ka.unacknowledged(failed, {"acknowledgedReasons": [ka.SHEETS_MISSING]}) == (
        failed["reasons"] if review_blocks else failed_only)
    assert ka.unacknowledged(failed, {"acknowledgedReasons": [ka.SHEETS_MISSING, ka.DOOR_SWING_UNKNOWN]}) == (
        failed_only)


# --- rc3_video: frame_approved / storyboard_approved ---------------------------------------------------------------

FAILED_FRAME = {"envTrace": {"warnings": ["BACKGROUND_PEOPLE_CHECK_FAILED"]}}
REVIEW_FRAME = {"visualQa": _qa(_finding("q2", "expression", "soft"))}
FIXTURES = {
    "clean": [_frame("A"), _frame("B")],
    "failed_approved": [_frame("A"), _frame("B", **FAILED_FRAME)],
    "review_approved": [_frame("A"), _frame("B", **REVIEW_FRAME)],
    "unapproved": [_frame("A"), _frame("B", approval=None)],
    "stale_image": [_frame("A"), dict(_frame("B"), imageKey="k9")],
    "missing_shot": [_frame("A")],
}
# What the rule says with the switch off (the pre-CD-109 rule: approval pins the current image).
OFF = {"clean": True, "failed_approved": True, "review_approved": True, "unapproved": False, "stale_image": False,
       "missing_shot": False}
ON = {**OFF, "failed_approved": False}  # a review frame is refused too while REVIEW_BLOCKS_STEP6 is on


def test_switch_off_keeps_the_old_results(gate):
    gate(False)
    for name, frames in FIXTURES.items():
        assert rc3_video.storyboard_approved(_storyboard(), frames) is OFF[name], name
        assert [rc3_video.frame_approved(f, _storyboard()) for f in frames] == [
            bool(f.get("approval") and f["approval"].get("imageKey") == f.get("imageKey")) for f in frames], name


def test_switch_on_refuses_failed_and_unacknowledged_review_frames(gate, review_blocks):
    gate(True)
    expected = {**ON, "review_approved": not review_blocks}
    for name, frames in FIXTURES.items():
        assert rc3_video.storyboard_approved(_storyboard(), frames) is expected[name], name


@pytest.mark.parametrize("missing", NEEDED)
def test_the_gate_needs_the_handoff_carry_and_the_scene_graph(gate, monkeypatch, missing):
    gate(True)
    monkeypatch.setattr(get_settings(), missing, False)
    assert rc3_video._acceptance_gate() == (False, False)
    assert rc3_video.storyboard_approved(_storyboard(), FIXTURES["failed_approved"]) is True  # the old rule


def test_the_gate_off_reads_no_other_setting(monkeypatch):
    read: list[str] = []

    class Stub:
        def __getattr__(self, name):
            read.append(name)
            raise AttributeError(name)

    monkeypatch.setattr("app.config.get_settings", lambda: Stub())
    assert rc3_video._acceptance_gate() == (False, False)  # stub settings with no such field: off
    assert read == [SWITCH]
    on = SimpleNamespace(**{SWITCH: True, NEEDED[0]: True, NEEDED[1]: False, "rc3_visual_qa_enabled": True})
    monkeypatch.setattr("app.config.get_settings", lambda: on)
    assert rc3_video._acceptance_gate() == (False, False)
    on.rc3_scene_graph_enabled = True
    assert rc3_video._acceptance_gate() == (True, True)


def test_a_failed_frame_is_refused_even_with_every_code_acknowledged(gate):
    gate(True)
    frame = _frame("B", **FAILED_FRAME)
    frame["approval"]["acknowledgedReasons"] = list(ka.FAILED_CODES + ka.REVIEW_CODES)
    assert not rc3_video.frame_approved(frame, _storyboard())


def test_a_review_frame_is_admitted_once_its_approval_acknowledges_every_review_code(gate, review_blocks):
    gate(True)
    frame = _frame("B", visualQa=_qa(_finding("q2", "expression", "soft")),
                   envTrace={"warnings": ["FAR_SIDE_HAS_NO_PICTURE"]})
    assert rc3_video.frame_approved(frame, _storyboard()) is not review_blocks
    frame["approval"]["acknowledgedReasons"] = [ka.QA_SOFT]
    assert rc3_video.frame_approved(frame, _storyboard()) is not review_blocks
    frame["approval"]["acknowledgedReasons"] = [ka.QA_SOFT, ka.FAR_SIDE_HAS_NO_PICTURE]
    assert rc3_video.frame_approved(frame, _storyboard())
    assert rc3_video.storyboard_approved(_storyboard(), [_frame("A"), frame])


def test_the_visual_check_switches_make_a_missing_check_a_review_reason(gate, monkeypatch, review_blocks):
    gate(True)
    assert rc3_video.frame_approved(_frame("A"), _storyboard())
    monkeypatch.setattr(get_settings(), "rc3_visual_qa_enabled", True)
    assert rc3_video.frame_approved(_frame("A"), _storyboard()) is not review_blocks
    assert [s["reasons"][0]["code"] for s in rc3_video.storyboard_review_summary(
        _storyboard(("A",)), [_frame("A")], qa_expected=rc3_video._acceptance_gate()[1])] == [ka.QA_NOT_RECORDED]
    acknowledged = _frame("A")
    acknowledged["approval"]["acknowledgedReasons"] = [ka.QA_NOT_RECORDED]
    assert rc3_video.frame_approved(acknowledged, _storyboard())


def test_storyboard_not_ready_names_each_blocking_shot(gate, review_blocks):
    gate(True)
    frames = [_frame("A", approval=None), _frame("B", **FAILED_FRAME), _frame("C", **REVIEW_FRAME), _frame("D")]
    not_ready = rc3_video.storyboard_not_ready(_storyboard(("A", "B", "C", "D", "E")), frames)
    review_row = [("C", "review", [ka.QA_SOFT])] if review_blocks else []
    assert [(s["shotId"], s["acceptance"], [r["code"] for r in s["reasons"]]) for s in not_ready] == [
        ("A", "passed", [rc3_video.NOT_APPROVED]),
        ("B", "failed", [ka.BACKGROUND_PEOPLE_CHECK_FAILED]),
        *review_row,
        ("E", None, [ka.NOT_DRAWN]),
    ]
    assert rc3_video.not_ready_summary(not_ready) == (
        "A (passed: NOT_APPROVED); B (failed: BACKGROUND_PEOPLE_CHECK_FAILED); "
        + ("C (review: VISUAL_QA_SOFT_FINDING); " if review_blocks else "")
        + "E (no frame: KEYFRAME_NOT_DRAWN)"
    )


def test_storyboard_review_summary_lists_review_reasons_per_shot():
    # Pure: no settings read. Every shot with an unacknowledged review reason, whatever its status; none blocks.
    failed_and_review = _frame("B", envTrace={"warnings": ["BACKGROUND_PEOPLE_CHECK_FAILED", "DOOR_SWING_UNKNOWN"]})
    acknowledged = _frame("D", **REVIEW_FRAME)
    acknowledged["approval"]["acknowledgedReasons"] = [ka.QA_SOFT]
    frames = [_frame("A"), failed_and_review, _frame("C", **REVIEW_FRAME), acknowledged]
    review = rc3_video.storyboard_review_summary(_storyboard(("A", "B", "C", "D", "E")), frames)
    assert [(s["shotId"], s["acceptance"], [r["code"] for r in s["reasons"]]) for s in review] == [
        ("B", "failed", [ka.DOOR_SWING_UNKNOWN]),
        ("C", "review", [ka.QA_SOFT]),
    ]
    assert rc3_video.not_ready_summary(review) == "B (failed: DOOR_SWING_UNKNOWN); C (review: VISUAL_QA_SOFT_FINDING)"
    assert rc3_video.storyboard_review_summary(_storyboard(("A",)), [_frame("A")], qa_expected=True)[0][
        "reasons"][0]["code"] == ka.QA_NOT_RECORDED


def test_approved_keyframes_leave_out_a_failed_frame_with_the_switch_on(gate):
    plan = {"jobs": [{"shot_ids": ["A"]}, {"shot_ids": ["B"]}]}
    frames = [_frame("A"), _frame("B", **FAILED_FRAME)]
    gate(False)
    assert [k["shotId"] for k in rc3_video.approved_keyframes(plan, frames, _storyboard())] == ["A", "B"]
    gate(True)
    assert [k["shotId"] for k in rc3_video.approved_keyframes(plan, frames, _storyboard())] == ["A"]


# --- the video-plan and clip creators (firestore.py) ----------------------------------------------------------------


def _route_frame(**extra):
    return {**route_tests._frame(), **extra}


@pytest.mark.asyncio
async def test_video_request_create_refuses_a_failed_frame_and_says_why(gate, monkeypatch):
    runs = route_tests._FakeRuns(frames=[_route_frame(**FAILED_FRAME)])
    service, ref = route_tests._service(monkeypatch, runs)
    gate(True)
    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_video_request_job(route_tests.REQUEST, "u1")
    assert exc.value.reason == "storyboard_not_approved" and ref.docs == [] and runs.created == []
    assert str(exc.value) == ("Every frame must be approved before a video plan. Not ready: SH1 (failed: "
                              "BACKGROUND_PEOPLE_CHECK_FAILED)")
    assert exc.value.not_ready[0]["shotId"] == "SH1"
    assert exc.value.not_ready[0]["reasons"][0]["code"] == ka.BACKGROUND_PEOPLE_CHECK_FAILED
    assert exc.value.review == []


@pytest.mark.asyncio
async def test_video_request_refusal_also_lists_the_review_reasons(gate, monkeypatch):
    frame = _route_frame(envTrace={"warnings": ["BACKGROUND_PEOPLE_CHECK_FAILED", "DOOR_SWING_UNKNOWN"]})
    runs = route_tests._FakeRuns(frames=[frame])
    service, _ = route_tests._service(monkeypatch, runs)
    gate(True)
    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_video_request_job(route_tests.REQUEST, "u1")
    assert str(exc.value) == ("Every frame must be approved before a video plan. Not ready: SH1 (failed: "
                              "BACKGROUND_PEOPLE_CHECK_FAILED). To review (not blocking): SH1 (failed: DOOR_SWING_UNKNOWN)")
    assert [r["code"] for r in exc.value.review[0]["reasons"]] == [ka.DOOR_SWING_UNKNOWN]


@pytest.mark.asyncio
async def test_video_request_create_admits_a_review_frame_while_review_does_not_block(gate, monkeypatch):
    runs = route_tests._FakeRuns(frames=[_route_frame(**REVIEW_FRAME)])
    service, ref = route_tests._service(monkeypatch, runs)
    gate(True)
    await service.create_rc3_video_request_job(route_tests.REQUEST, "u1")
    assert ref.docs and runs.created


@pytest.mark.asyncio
async def test_video_request_create_off_is_unchanged(gate, monkeypatch):
    gate(False)
    runs = route_tests._FakeRuns(frames=[_route_frame(**FAILED_FRAME)])
    service, ref = route_tests._service(monkeypatch, runs)
    await service.create_rc3_video_request_job(route_tests.REQUEST, "u1")  # the old rule admits it
    assert ref.docs and runs.created

    runs = route_tests._FakeRuns(frames=[])
    service, _ = route_tests._service(monkeypatch, runs)
    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_video_request_job(route_tests.REQUEST, "u1")
    assert str(exc.value) == "Every frame must be approved before a video plan" and exc.value.not_ready is None
    assert exc.value.review is None


@pytest.mark.asyncio
async def test_clip_create_refuses_a_failed_frame_and_says_why(gate, monkeypatch):
    runs = route_tests._ClipRuns(frames=[_route_frame(**FAILED_FRAME)])
    service, ref = route_tests._service(monkeypatch, runs)
    gate(True)
    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(route_tests.CLIP_REQUEST, "u1")
    assert exc.value.reason == "storyboard_not_approved" and ref.docs == [] and runs.upserts == []
    assert str(exc.value).endswith("Not ready: SH1 (failed: BACKGROUND_PEOPLE_CHECK_FAILED)")


@pytest.mark.asyncio
async def test_clip_create_admits_an_acknowledged_review_frame(gate, monkeypatch, review_blocks):
    frame = _route_frame(**REVIEW_FRAME)
    frame["approval"] = {**frame["approval"], "acknowledgedReasons": [ka.QA_SOFT]}
    runs = route_tests._ClipRuns(frames=[frame])
    service, ref = route_tests._service(monkeypatch, runs)
    gate(True)
    await service.create_rc3_clip_job(route_tests.CLIP_REQUEST, "u1")
    assert ref.docs


# --- the video-request (06) and clip handlers stop before any call -------------------------------------------------


@pytest.fixture
def vr_env(monkeypatch):
    async def fake_upload(key, payload, **_):
        state.uploads[key] = payload

    job = SimpleNamespace(id="plan-1", project_id="proj-1", rc3_run_id="run-1", rc3_direction_id="dir-1",
                          rc3_storyboard_id="sb-1", user_id="u1", status=vr_tests.JobStatus.PENDING,
                          cancellation_requested=False)
    queue = vr_tests.FakeQueue(job)
    runs = vr_tests.FakeRuns()
    state = SimpleNamespace(job=job, queue=queue, runs=runs, uploads={}, provider=vr_tests.FakeProvider([]))
    monkeypatch.setattr(vr_handler, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(vr_handler, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(rc3_calls, "upload_json_object", fake_upload)
    monkeypatch.setattr(vr_handler, "bind_job_context", lambda job: None)
    monkeypatch.setattr(vr_handler, "get_llm_provider", lambda provider_id: state.provider)
    monkeypatch.setattr(vr_handler.settings, "gemini_api_key", "key")
    return state


@pytest.mark.asyncio
async def test_video_request_handler_stops_on_a_failed_frame_with_the_switch_on(gate, vr_env):
    vr_env.runs.frames[0].update(FAILED_FRAME)
    gate(True)
    result = await vr_handler.process_rc3_video_request("plan-1")
    assert result["status"] == "failed" and vr_env.provider.calls == []
    assert "approved" in vr_env.runs.doc["error"]["message"]
    # the job's error names the blocking shot and the failed check, so the page can say why
    assert "Not ready:" in vr_env.runs.doc["error"]["message"]
    assert "(failed: BACKGROUND_PEOPLE_CHECK_FAILED)" in vr_env.runs.doc["error"]["message"]


@pytest.fixture
def clip_env(monkeypatch):
    clip_tests.FakeSeedance.instances = []
    clip_tests.FakeSeedance.statuses = None
    clip_tests.FakeSeedance.tokens = 1_000_000
    job = clip_tests.make_job()
    queue = clip_tests.FakeQueue(job)
    runs = clip_tests.FakeRuns()
    converter = clip_tests.FakeIdConverter([{"type": "CHARACTER", "name": "Elisa", "variants": [{"id": "P1"}]}])
    state = SimpleNamespace(job=job, queue=queue, runs=runs, json={}, videos={}, enqueued=[], converter=converter,
                            credits=clip_tests.FakeCredits())

    async def upload_json(key, payload, **_):
        state.json[key] = payload

    async def upload_video(data, key, content_type="video/mp4"):
        state.videos[key] = data
        return f"https://cdn/{key}"

    async def enqueue(job_id):
        state.enqueued.append(job_id)

    monkeypatch.setattr(rc3_calls, "get_credits_service", lambda: state.credits)
    monkeypatch.setattr("app.services.credits.get_credits_service", lambda: state.credits)
    monkeypatch.setattr("app.services.rc3_inflight.committed_usd", AsyncMock(return_value=0.0))
    monkeypatch.setattr(clip_handler, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(clip_handler, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(clip_handler, "get_id_converter_service", lambda: state.converter)
    monkeypatch.setattr(clip_handler, "SeedanceProvider", clip_tests.FakeSeedance)
    monkeypatch.setattr(clip_handler, "upload_json_object", upload_json)
    monkeypatch.setattr(clip_handler, "upload_video", upload_video)
    monkeypatch.setattr(clip_handler, "enqueue_clip", enqueue)
    monkeypatch.setattr(clip_handler, "bind_job_context", lambda job: None)
    monkeypatch.setattr(clip_handler.settings, "ark_api_key", "ark")
    return state


@pytest.mark.asyncio
async def test_clip_handler_stops_on_a_failed_frame_with_the_switch_on(gate, clip_env):
    clip_env.runs.frames[1].update(FAILED_FRAME)  # another shot's frame: the whole storyboard must be fit
    gate(True)
    result = await clip_handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "failed" and clip_tests.FakeSeedance.instances == []
    assert clip_env.runs.clips["SH1"]["error"]["code"] == "STORYBOARD_CHANGED"
    assert "(failed: BACKGROUND_PEOPLE_CHECK_FAILED)" in clip_env.runs.clips["SH1"]["error"]["message"]


@pytest.mark.asyncio
async def test_clip_handler_off_renders_the_same_frames(gate, clip_env):
    clip_env.runs.frames[1].update(FAILED_FRAME)
    gate(False)
    result = await clip_handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed" and len(clip_tests.FakeSeedance.instances) == 1


# --- #1120: warn ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        {"visualQa": _qa(_finding("q1", "crowd", "hard"))},
        {"envTrace": {"warnings": ["BACKGROUND_PEOPLE_CHECK_FAILED"]}},
    ],
)
def test_warn_makes_a_judgement_a_review_reason(extra):
    assert ka.evaluate(_frame(**extra), warn=True)["status"] == "review"
    assert ka.evaluate(_frame(**extra))["status"] == "failed"


@pytest.mark.parametrize("extra", [{"status": "drawing"}, {"error": "provider refused"}])
def test_warn_keeps_a_fact_failed_and_blocking_whatever_is_acknowledged(extra):
    result = ka.evaluate(_frame(**extra), warn=True)
    assert result["status"] == "failed"
    approval = {"acknowledgedReasons": _codes(result)}
    assert [r["code"] for r in ka.unacknowledged(result, approval, warn=True)] == _codes(result)
    assert ka.to_review(result, None, warn=True) == []


def test_warn_blocks_a_review_reason_until_its_code_is_acknowledged():
    frame = _frame(visualQa=_qa(_finding("q1", "crowd", "hard")),
                   envTrace={"warnings": ["BACKGROUND_PEOPLE_CHECK_FAILED"]})
    result = ka.evaluate(frame, warn=True)
    codes = _codes(result)
    assert codes == [ka.QA_HARD, ka.BACKGROUND_PEOPLE_CHECK_FAILED]
    assert [r["code"] for r in ka.unacknowledged(result, {}, warn=True)] == codes
    assert [r["code"] for r in ka.to_review(result, {}, warn=True)] == codes
    assert ka.unacknowledged(result, {"acknowledgedReasons": codes}, warn=True) == []
    one = {"acknowledgedReasons": [ka.QA_HARD]}
    assert [r["code"] for r in ka.unacknowledged(result, one, warn=True)] == [ka.BACKGROUND_PEOPLE_CHECK_FAILED]


def test_visual_check_reasons_carry_their_kind_and_keep_their_order():
    frame = _frame(visualQa=_qa(_finding("q2", "crowd", "hard"), _finding("q1", "expression", "soft")),
                   envTrace={"warnings": ["DOOR_SWING_UNKNOWN"]})
    reasons = ka.evaluate(frame)["reasons"]
    assert [(r["code"], r.get("kind")) for r in reasons] == [
        (ka.QA_HARD, "crowd"), (ka.QA_SOFT, "expression"), (ka.DOOR_SWING_UNKNOWN, None)]


def _people_frame(*pictures):
    return _frame(envTrace={
        "warnings": ["BACKGROUND_PEOPLE_CHECK_FAILED", "DOOR_SWING_UNKNOWN"],
        "backgrounds": [{"picture": {"imageRef": ref, "peopleCheck": check}} for ref, check in pictures]})


@pytest.mark.parametrize(
    "pictures, doubles_only, dropped",
    [
        ([("a", "fail")], {"a"}, True),
        ([("a", "fail"), ("b", "pass")], {"a"}, True),
        ([("a", "fail"), ("b", "fail")], {"a", "b"}, True),
        ([("a", "fail"), ("b", "fail")], {"a"}, False),
        ([("a", "fail")], set(), False),
        ([("a", "pass")], {"a"}, False),  # no failing picture recorded: keep
        ([], {"a"}, False),
    ],
)
def test_a_doubles_only_background_drops_the_people_reason(pictures, doubles_only, dropped):
    frame = _people_frame(*pictures)
    codes = _codes(ka.evaluate(frame, warn=True, doubles_only=frozenset(doubles_only)))
    expected = [ka.BACKGROUND_PEOPLE_CHECK_FAILED, ka.DOOR_SWING_UNKNOWN]
    assert codes == (expected[1:] if dropped else expected)
    assert _codes(ka.evaluate(frame, warn=True)) == expected


def test_doubles_only_is_ignored_without_warn():
    frame = _people_frame(("a", "fail"))
    assert ka.evaluate(frame, doubles_only=frozenset({"a"})) == ka.evaluate(frame)


# --- #1120: the refusal with warn on (R11) --------------------------------------------------------------------------


@pytest.fixture
def warn_gate(gate, monkeypatch):
    gate(True)
    monkeypatch.setattr(get_settings(), "rc3_keyframe_gate_warn_enabled", True)


async def _refusal(monkeypatch, runs, submit):
    """The HTTP detail a route answers when the creator refuses these frames."""
    service, _ = route_tests._service(monkeypatch, runs)
    for module in (route_tests.route, route_tests.clip_route):
        monkeypatch.setattr(module, "get_job_queue_service", lambda: service)
        monkeypatch.setattr(module, "enforce_spend", AsyncMock())
    with pytest.raises(HTTPException) as exc:
        await submit()
    assert exc.value.status_code == 409
    return exc.value.detail


def _submit_video():
    return route_tests.route.submit_rc3_video_request_job(route_tests.REQUEST, route_tests.USER)


def _submit_clip():
    return route_tests.clip_route.submit_rc3_clip_job(route_tests.CLIP_REQUEST, route_tests.USER)


@pytest.mark.asyncio
@pytest.mark.parametrize("runs_class, submit", [("_FakeRuns", _submit_video), ("_ClipRuns", _submit_clip)],
                         ids=["video", "clip"])
async def test_the_refusal_counts_the_frames_and_lists_them_without_codes(warn_gate, monkeypatch,
                                                                         rc3_project_access_allowed, runs_class, submit):
    runs = getattr(route_tests, runs_class)(frames=[_route_frame(**FAILED_FRAME)])
    detail = await _refusal(monkeypatch, runs, submit)
    assert (detail["code"], detail["message"]) == ("storyboard_not_approved", "1 frame needs a look before video")
    assert [s["shotId"] for s in detail["notReady"]] == ["SH1"]
    assert [r["code"] for r in detail["notReady"][0]["reasons"]] == [ka.BACKGROUND_PEOPLE_CHECK_FAILED]
    assert [r["code"] for r in detail["review"][0]["reasons"]] == [ka.BACKGROUND_PEOPLE_CHECK_FAILED]


@pytest.mark.asyncio
async def test_the_refusal_is_todays_with_warn_off(gate, monkeypatch, rc3_project_access_allowed):
    gate(True)
    message = ("Every frame must be approved before a video plan. Not ready: SH1 (failed: "
               "BACKGROUND_PEOPLE_CHECK_FAILED)")
    runs = route_tests._FakeRuns(frames=[_route_frame(**FAILED_FRAME)])
    detail = await _refusal(monkeypatch, runs, _submit_video)
    assert detail == {"code": "storyboard_not_approved", "message": message}
    runs = route_tests._ClipRuns(frames=[_route_frame(**FAILED_FRAME)])
    detail = await _refusal(monkeypatch, runs, _submit_clip)
    assert detail == ("Every frame must be approved, and the plan current. Not ready: SH1 (failed: "
                      "BACKGROUND_PEOPLE_CHECK_FAILED)")
