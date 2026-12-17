"""Handoff P0-2 (server side): a second start of the same paid RC3 work is refused while the first runs."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from app.services import rc3_running_guard as guard

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def job(**fields):
    base = {"id": "j1", "status": "generating", "created_at": (NOW - timedelta(minutes=5)).isoformat()}
    return {**base, **fields}


def test_a_running_job_for_the_same_target_matches():
    jobs = [job(rc3_plan_id="P", rc3_shot_id="S01_SH01")]
    assert guard.running_match(jobs, "rc3_clip", {"rc3_plan_id": "P", "rc3_shot_id": "S01_SH01"}, NOW)["id"] == "j1"


def test_another_target_finished_or_stuck_jobs_do_not_match():
    target = {"rc3_plan_id": "P", "rc3_shot_id": "S01_SH01"}
    assert guard.running_match([job(rc3_plan_id="P", rc3_shot_id="S01_SH02")], "rc3_clip", target, NOW) is None
    assert guard.running_match([job(rc3_plan_id="P", rc3_shot_id="S01_SH01", status="completed")], "rc3_clip", target, NOW) is None
    stuck = job(rc3_plan_id="P", rc3_shot_id="S01_SH01", created_at=(NOW - timedelta(hours=3)).isoformat())
    assert guard.running_match([stuck], "rc3_clip", target, NOW) is None


def test_a_script_for_the_whole_story_and_one_for_a_part_are_different_targets():
    jobs = [job(part_index=None)]
    assert guard.running_match(jobs, "rc3_script", {"part_index": None}, NOW) is not None
    assert guard.running_match(jobs, "rc3_script", {"part_index": 2}, NOW) is None


@pytest.mark.asyncio
async def test_refuses_with_already_running_and_the_job_id():
    async def finder(project_id, job_type):
        assert (project_id, job_type) == ("proj", "rc3_music")
        return [job(id="music-1", rc3_plan_id="P", created_at=datetime.now(UTC).isoformat())]

    with pytest.raises(HTTPException) as caught:
        await guard.refuse_if_running("proj", "rc3_music", {"rc3_plan_id": "P"}, finder=finder)
    assert caught.value.status_code == 409
    assert caught.value.detail["code"] == guard.ALREADY_RUNNING
    assert caught.value.detail["jobId"] == "music-1"


@pytest.mark.asyncio
async def test_lets_the_submit_through_when_nothing_runs_or_the_read_fails():
    async def empty(project_id, job_type):
        return []

    async def broken(project_id, job_type):
        raise RuntimeError("index missing")

    await guard.refuse_if_running("proj", "rc3_direction", {"rc3_run_id": "R"}, finder=empty)
    await guard.refuse_if_running("proj", "rc3_direction", {"rc3_run_id": "R"}, finder=broken)
