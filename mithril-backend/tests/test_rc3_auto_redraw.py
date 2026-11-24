"""Batch 15, intent rc3-failed-checks-need-a-person-to-act: act on calibrated check kinds."""

from types import SimpleNamespace

import pytest

from app.core import rc3_visual_qa as qa
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests import test_rc3_clip_handler as clip_tests
from tests.test_rc3_frame_handler import env  # noqa: F401
from tests.test_rc3_visual_qa import _vision, calls, doc  # noqa: F401


def test_only_hard_findings_of_calibrated_kinds_act():
    check = {"findings": [
        {"kind": "crowd", "severity": "hard", "correction": "redraw with nobody else"},
        {"kind": "text", "severity": "hard", "correction": "no lettering"},
        {"kind": "outfit", "severity": "soft", "correction": "fix the outfit"},
    ]}
    assert qa.redraw_kinds(" crowd, text ,") == {"crowd", "text"} and qa.redraw_kinds("") == set()
    assert [f["kind"] for f in qa.blocking_findings(check, {"crowd", "outfit"})] == ["crowd"]
    assert qa.blocking_findings(check, set()) == [] and qa.blocking_findings(None, {"crowd"}) == []
    assert qa.correction_block(["redraw with nobody else."]) == (
        "CORRECTION (the previous draw failed the plan check; fix exactly this):\n- redraw with nobody else."
    )


def _frame_gates(env, monkeypatch, kinds):  # noqa: F811
    env.runs.direction.update(doc())
    for gate in ("rc3_scene_graph_enabled", "rc3_visual_qa_enabled"):
        monkeypatch.setattr(frame_handler.settings, gate, True)
    monkeypatch.setattr(frame_handler.settings, "rc3_visual_qa_redraw_kinds", kinds)
    created, enqueued = [], []

    async def create(request, user_id):
        created.append(request)
        return SimpleNamespace(id=f"redraw-{len(created)}")

    async def enqueue(job_id):
        enqueued.append(job_id)

    env.queue.create_rc3_frame_job = create
    monkeypatch.setattr(frame_handler, "enqueue_frame", enqueue)
    monkeypatch.setattr(frame_handler, "get_rc3_run_service", lambda: env.runs)
    return created, enqueued


@pytest.mark.asyncio
async def test_a_frame_that_fails_a_calibrated_kind_is_redrawn_once_with_the_correction(env, calls, monkeypatch):  # noqa: F811
    created, enqueued = _frame_gates(env, monkeypatch, "crowd")
    _vision(monkeypatch, qa.keyframe_checklist(doc(), "SH1"), q1="no")  # q1: the people count

    await frame_handler.process_rc3_frame("frame-1")
    frame = env.runs.frame
    assert [r.shot_id for r in created] == ["SH1"] and enqueued == ["redraw-1"]
    assert frame["autoRedraws"] == 1 and frame["qaCorrection"] == ["redraw the keyframe with nobody else in the frame"]

    await frame_handler.process_rc3_frame("frame-1")  # the redraw job runs
    prompt = env.provider.requests[-1][0].prompt
    assert prompt.endswith(qa.correction_block(["redraw the keyframe with nobody else in the frame"]))
    assert env.runs.frame["qaCorrection"] is None
    assert env.runs.frame["redrawnFor"] == ["redraw the keyframe with nobody else in the frame"]
    assert len(created) == 1  # failed again, but only one auto-redraw per draw


@pytest.mark.asyncio
async def test_an_uncalibrated_kind_never_redraws(env, calls, monkeypatch):  # noqa: F811
    created, _ = _frame_gates(env, monkeypatch, "text")
    _vision(monkeypatch, qa.keyframe_checklist(doc(), "SH1"), q1="no")
    await frame_handler.process_rc3_frame("frame-1")
    assert created == [] and env.runs.frame["autoRedraws"] == 0


@pytest.mark.asyncio
async def test_a_blocking_clip_failure_stops_the_chain_with_a_redo_suggestion(calls, monkeypatch):  # noqa: F811
    state = clip_tests.env.__wrapped__(monkeypatch)
    state.runs.direction.update(doc())

    async def sheet(url):
        return b"\x89PNG\r\n\x1a\nsheet"

    monkeypatch.setattr(clip_handler, "download_image", sheet)
    for gate in ("rc3_scene_graph_enabled", "rc3_visual_qa_enabled"):
        monkeypatch.setattr(clip_handler.settings, gate, True)
    monkeypatch.setattr(clip_handler.settings, "rc3_visual_qa_redraw_kinds", "crowd")
    _vision(monkeypatch, qa.clip_checklist(doc(), "SH1"), q2="yes")  # q2: someone else appears
    state.job.rc3_chain = True

    await clip_handler.process_rc3_clip("clip-SH1")

    clip = state.runs.clips["SH1"]
    assert clip["status"] == "done" and clip["redoSuggested"]["kinds"] == ["crowd"]
    assert state.queue.created == []  # no next shot started
    for shot in ("SH2", "SH3"):
        assert state.runs.clips[shot]["error"]["code"] == "VISUAL_QA_STOPPED"

    monkeypatch.setattr(clip_handler.settings, "rc3_visual_qa_redraw_kinds", "")
    state.runs.clips["SH2"].update({"status": "queued", "error": None})
    state.runs.clips["SH1"].update({"status": "queued"})
    await clip_handler.process_rc3_clip("clip-SH1")
    assert state.runs.clips["SH1"]["redoSuggested"] is None and [r.shot_id for r in state.queue.created] == ["SH2"]
