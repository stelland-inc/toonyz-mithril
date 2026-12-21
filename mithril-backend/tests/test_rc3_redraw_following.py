"""QA Q2: redraws out of order, and a check that never saw the background.

Intent rc3-redraws-run-out-of-order: the PD clicked Redraw on SH006, SH007 … SH012 one after
another, each before the one before it had finished, so every frame was drawn with no previous
shot to follow and the room changed from shot to shot. "Redraw from here" now redraws the shot and
then each later shot of its scene in turn, already drawn or not.

Intent rc3-keyframe-strays-from-the-plan: SH012 drew a second front door and its check passed,
because the vision model was sent only the character sheets. With RC3_KEYFRAME_FIXES_ENABLED the
background goes to the check, with a question about doors, windows and furniture it does not have.
"""

from types import SimpleNamespace

import pytest

from app.core import rc3_visual_qa as qa
from app.models.job import Rc3FrameJobSubmitRequest
from app.workers.handlers import rc3_frame_generation as frame_handler
from app.workers.handlers import rc3_visual_qa_check as check
from tests.test_rc3_frame_handler import env  # noqa: F401
from tests.test_rc3_sequential_keyframes import _chain_env
from tests.test_rc3_visual_qa import doc


@pytest.mark.asyncio
async def test_redraw_from_here_redraws_the_next_shot_even_when_it_is_drawn(env, monkeypatch):  # noqa: F811
    others, created, enqueued = _chain_env(env, monkeypatch)
    others["SH2"].update(status="done", imageKey="k/sh2.png")  # a redraw chain redraws a shot that has a picture
    env.job.rc3_chain_redraw = True

    await frame_handler.process_rc3_frame("frame-1")

    assert [(r.shot_id, r.chain, r.redraw_following) for r in created] == [("SH2", True, True)]
    assert enqueued == ["job-SH2"]
    # a plain chain (first drawing) still leaves a drawn shot alone, and nobody redraws one being drawn
    created.clear()
    env.job.rc3_chain_redraw = False
    await frame_handler.process_rc3_frame("frame-1")
    assert created == []
    env.job.rc3_chain_redraw = True
    # being drawn = its job is alive (a lost job frees its shot, 6ce1a8404)
    others["SH2"].update(status="drawing", jobId="job-live")
    real_get_job = env.queue.get_job

    async def get_job(job_id):
        return SimpleNamespace(status="processing") if job_id == "job-live" else await real_get_job(job_id)

    env.queue.get_job = get_job
    await frame_handler.process_rc3_frame("frame-1")
    assert created == []


def test_the_request_and_the_job_carry_it():
    request = Rc3FrameJobSubmitRequest(project_id="p", run_id="r", direction_id="d", storyboard_id="s",
                                       shot_id="SH1", redraw_following=True)
    assert request.redraw_following is True and request.chain is False
    assert Rc3FrameJobSubmitRequest(project_id="p", run_id="r", direction_id="d", storyboard_id="s",
                                    shot_id="SH1").redraw_following is False


def test_the_place_question_names_the_background_it_compares_with():
    items = qa.keyframe_checklist(doc(), "SH1", background="background: 나린의 자취방")
    place = [i for i in items if i["kind"] == "place"]
    assert len(place) == 1 and place[0]["expect"] == "no" and place[0]["severity"] == "soft"
    assert 'labelled "background: 나린의 자취방"' in place[0]["question"]
    assert "second front door" in place[0]["question"]
    assert items[-1]["kind"] == "text"  # the lettering question stays last
    assert not [i for i in qa.keyframe_checklist(doc(), "SH1") if i["kind"] == "place"]


@pytest.mark.asyncio
async def test_the_background_goes_to_the_check_with_the_gate(env, monkeypatch):  # noqa: F811
    env.runs.direction.update(doc())
    seen = []

    async def run_check(**kwargs):
        seen.append(kwargs)
        return {"level": "ok", "findings": [], "asked": len(kwargs["items"])}

    monkeypatch.setattr(check, "run_check", run_check)
    monkeypatch.setattr(frame_handler.settings, "rc3_scene_graph_enabled", True)
    monkeypatch.setattr(frame_handler.settings, "rc3_visual_qa_enabled", True)
    monkeypatch.setattr(frame_handler.settings, "rc3_keyframe_fixes_enabled", True)

    await frame_handler.process_rc3_frame("frame-1")

    labels = [label for label, _ in seen[-1]["sheets"]]
    assert labels[0] == "Mira" and labels[-1].startswith("background: ")
    assert any(i["kind"] == "place" and labels[-1] in i["question"] for i in seen[-1]["items"])

    monkeypatch.setattr(frame_handler.settings, "rc3_keyframe_fixes_enabled", False)
    await frame_handler.process_rc3_frame("frame-1")
    assert [label for label, _ in seen[-1]["sheets"]] == ["Mira"]
    assert not any(i["kind"] == "place" for i in seen[-1]["items"])
