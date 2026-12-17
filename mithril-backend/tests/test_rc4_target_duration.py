"""Stream B: the video lengths a script may be asked for (30-180 s; story setup offers 30/60/90/120/180)."""


import pytest
from fastapi import HTTPException

from app.api.routes import rc3_script_jobs as route
from app.core.rc3_target_duration import (
    MAX_TARGET_DURATION_SEC,
    TARGET_DURATION_CHOICES_SEC,
    TARGET_DURATION_OUT_OF_RANGE,
    target_duration_problem,
)
from app.models.job import RC3_MUSIC_MAX_SEC, Rc3ScriptJobSubmitRequest
from app.prompts.rc3_shot_budget import shot_budget
from tests.test_rc3_script_route import USER, queue  # noqa: F401  (the route test's queue fixture)

pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")


@pytest.mark.parametrize("seconds", [*TARGET_DURATION_CHOICES_SEC, 1, 45, 150.5])
def test_every_offered_length_and_any_typed_one_up_to_the_cap_passes(seconds):
    assert target_duration_problem({"target_duration_sec": seconds}) is None


@pytest.mark.parametrize("value", [0, -30, 181, 600, True, "60", None, float("inf"), float("nan")])
def test_lengths_no_step_can_finish_are_refused(value):
    assert target_duration_problem({"target_duration_sec": value})


def test_a_brief_without_a_length_is_left_alone():
    assert target_duration_problem({"package_version": "RC3"}) is None
    assert target_duration_problem(None) is None


def test_the_cap_is_the_music_tracks_and_the_choices_fit_every_budget():
    assert MAX_TARGET_DURATION_SEC == RC3_MUSIC_MAX_SEC == max(TARGET_DURATION_CHOICES_SEC)
    assert TARGET_DURATION_CHOICES_SEC == (30, 60, 90, 120, 180)
    assert shot_budget(120) == (20, 28) and shot_budget(180) == (30, 42)  # under the final cut's 60 clips


@pytest.mark.asyncio
@pytest.mark.parametrize("seconds", [120, 180])
async def test_the_route_takes_120_and_180(queue, seconds):  # noqa: F811
    request = Rc3ScriptJobSubmitRequest(project_id="p", text="본문", brief={"target_duration_sec": seconds})
    assert (await route.submit_rc3_script_job(request, USER)).job_id == "job-1"


@pytest.mark.asyncio
async def test_the_route_refuses_a_length_beyond_the_cap_before_queueing(queue):  # noqa: F811
    """An old project's saved 240 s (the page clamps it now; an old page or client may still send it)."""
    request = Rc3ScriptJobSubmitRequest(project_id="p", text="본문", brief={"target_duration_sec": 240})
    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_script_job(request, USER)
    assert exc.value.status_code == 400
    assert exc.value.detail["code"] == TARGET_DURATION_OUT_OF_RANGE == "target_duration_out_of_range"
    assert "180" in exc.value.detail["message"]
    assert queue.created == [] and queue.task.queued == []


@pytest.mark.asyncio
async def test_the_length_is_checked_only_after_the_project_access(queue, monkeypatch):  # noqa: F811
    """Round 2: someone who may not use the project learns nothing about the length rule."""
    async def refused(project_id, user):
        raise HTTPException(status_code=403, detail="forbidden")

    monkeypatch.setattr(route, "require_project_access", refused)
    request = Rc3ScriptJobSubmitRequest(project_id="p", text="본문", brief={"target_duration_sec": 240})
    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_script_job(request, USER)
    assert exc.value.status_code == 403
