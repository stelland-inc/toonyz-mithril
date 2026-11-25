"""Audit P2.3: an honest style score (VIS-07) and redraw chains without stale corrections (PERF-13)."""

from types import SimpleNamespace

import pytest

from app.core import rc3_visual_qa as qa
from app.core import style_scorer
from app.services.firestore import JobQueueService
from app.workers.handlers import prop_design_sheet_generation as sheet_handler
from app.workers.handlers import rc3_frame_generation as frame_handler
from app.workers.handlers import rc3_visual_qa_check as check
from tests.test_rc3_frame_handler import env  # noqa: F401
from tests.test_rc3_visual_qa import _vision, calls, doc  # noqa: F401

CROWD = "redraw the keyframe with nobody else in the frame"

# --- VIS-07: the style score ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_score_that_was_not_measured_is_null_only_with_the_switch():
    assert (await style_scorer.score_style_consistency(b"img", ["u"], "", "")).score == 1.0
    skipped = await style_scorer.score_style_consistency(b"img", ["u"], "", "", honest=True)
    assert (skipped.score, skipped.pass_, skipped.reason) == (None, True, "no_api_key")


def _sheet_job(anchors=()):
    return SimpleNamespace(id="sheet-1", project_id="p1", style_anchors_used=list(anchors), style_rules="")


@pytest.mark.asyncio
async def test_a_sheet_without_anchors_is_scored_against_the_style_profile(monkeypatch):
    from app.services import firestore, rc3_identity_assets

    seen = {}

    async def score(image, urls, rules, key, honest=False, anchor_images=None):
        seen.update(urls=urls, rules=rules, honest=honest, anchors=anchor_images)
        return style_scorer.StyleScore(0.62, False, "flat shading", "flat vs painted")

    async def anchor(runs, project_id):
        return (b"profile-anchor", {"styleRules": "thick ink lines"}) if project_id == "p1" else (None, None)

    monkeypatch.setattr(sheet_handler, "score_style_consistency", score)
    monkeypatch.setattr(rc3_identity_assets, "style_anchor", anchor)
    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: None)

    monkeypatch.setattr(sheet_handler.settings, "rc3_qa_calibration_enabled", False)
    legacy = await sheet_handler._stage_score(_sheet_job(), b"img", "key")
    assert (legacy.score, legacy.reason) == (1.0, "no_anchors") and seen == {}

    monkeypatch.setattr(sheet_handler.settings, "rc3_qa_calibration_enabled", True)
    result = await sheet_handler._stage_score(_sheet_job(), b"img", "key")
    assert result.score == 0.62 and not result.pass_
    assert seen == {"urls": [], "rules": "thick ink lines", "honest": True, "anchors": [b"profile-anchor"]}

    none = await sheet_handler._stage_score(SimpleNamespace(**{**vars(_sheet_job()), "project_id": "p2"}), b"img", "key")
    assert (none.score, none.reason) == (None, "no_anchors")


def test_negatives_follow_the_provider_stage_two_really_uses():
    assert sheet_handler.GENERATION_PROVIDER == "gemini"


# --- PERF-13: the redraw chain -------------------------------------------------------------


def _gates(env, monkeypatch):  # noqa: F811
    env.runs.direction.update(doc())
    for gate in ("rc3_scene_graph_enabled", "rc3_visual_qa_enabled", "rc3_qa_calibration_enabled"):
        monkeypatch.setattr(frame_handler.settings, gate, True)
    monkeypatch.setattr(frame_handler.settings, "rc3_visual_qa_redraw_kinds", "crowd")
    monkeypatch.setattr(frame_handler.settings, "rc3_visual_qa_escalation_model", "")

    async def acting():
        return {"crowd"}

    monkeypatch.setattr(check, "acting_kinds", acting)
    created, enqueued = [], []

    async def create(request, user_id, auto_redraw=None):
        created.append((request.shot_id, auto_redraw))
        return SimpleNamespace(id=f"redraw-{len(created)}")

    async def enqueue(job_id):
        enqueued.append(job_id)

    env.queue.create_rc3_frame_job = create
    monkeypatch.setattr(frame_handler, "enqueue_frame", enqueue)
    return created, enqueued


@pytest.mark.asyncio
async def test_corrections_ride_on_the_redraw_job_and_a_manual_draw_sends_none(env, calls, monkeypatch):  # noqa: F811
    created, enqueued = _gates(env, monkeypatch)
    items = qa.keyframe_checklist(doc(), "SH1", structured=True)
    _vision(monkeypatch, items, q1="no")

    await frame_handler.process_rc3_frame("frame-1")
    correction = created[0][1]["corrections"]
    assert created == [("SH1", {"of": "frame-1", "corrections": correction})] and enqueued == ["redraw-1"]
    assert env.runs.frame.get("qaCorrection") is None and env.runs.frame["autoRedraws"] == 0

    # The redraw job runs with its corrections and fails again: no second automatic redraw.
    env.job.rc3_qa_correction, env.job.rc3_auto_redraw_of = correction, "frame-1"
    await frame_handler.process_rc3_frame("frame-1")
    assert env.provider.requests[-1][0].prompt.endswith(qa.correction_block(correction))
    assert env.runs.frame["autoRedraws"] == 1 and len(created) == 1

    # The PD redraws by hand: no CORRECTION is sent, and this draw may get its own redraw.
    env.runs.frame["qaCorrection"] = ["a stale correction"]
    env.job.rc3_qa_correction, env.job.rc3_auto_redraw_of = None, None
    await frame_handler.process_rc3_frame("frame-1")
    assert "CORRECTION" not in env.provider.requests[-1][0].prompt
    assert env.runs.frame["qaCorrection"] is None and len(created) == 2


def test_a_frame_is_held_only_by_another_live_job():
    queued = {"status": "queued", "jobId": "job-a"}
    assert JobQueueService.frame_is_held(queued, {"status": "pending"}, "job-b")
    assert JobQueueService.frame_is_held({"status": "drawing", "jobId": "job-a"}, {"status": "generating"}, "job-b")
    assert not JobQueueService.frame_is_held(queued, {"status": "failed"}, "job-b")
    assert not JobQueueService.frame_is_held(queued, None, "job-b")  # the job doc is gone
    assert not JobQueueService.frame_is_held(queued, {"status": "pending"}, "job-a")
    assert not JobQueueService.frame_is_held({"status": "done", "jobId": "job-a"}, {"status": "pending"}, "job-b")
    assert not JobQueueService.frame_holder({"status": "queued"}, "job-b")
