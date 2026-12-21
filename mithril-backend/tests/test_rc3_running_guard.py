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


# --- create_once: two starts at the same moment ----------------------------------------------------------------------

import asyncio  # noqa: E402

from tests.conftest import MemoryStartClaims  # noqa: E402


@pytest.mark.asyncio
async def test_two_starts_at_the_same_moment_make_one_job():
    claims = MemoryStartClaims()
    made: list[str] = []

    async def finder(project_id, job_type):
        return []

    async def create():
        await asyncio.sleep(0.01)  # the job is being written
        made.append("job")
        return "job"

    results = await asyncio.gather(
        guard.create_once("proj", "rc3_clip", {"rc3_plan_id": "P", "rc3_shot_id": "S1"}, create, finder=finder, claims=claims),
        guard.create_once("proj", "rc3_clip", {"rc3_plan_id": "P", "rc3_shot_id": "S1"}, create, finder=finder, claims=claims),
        return_exceptions=True,
    )
    assert made == ["job"]
    refused = [r for r in results if isinstance(r, HTTPException)]
    assert len(refused) == 1 and refused[0].detail["code"] == guard.ALREADY_RUNNING
    assert claims.held == set()  # dropped once the job exists


@pytest.mark.asyncio
async def test_another_target_is_not_held_and_a_failed_create_drops_the_claim():
    claims = MemoryStartClaims()

    async def finder(project_id, job_type):
        return []

    async def broken():
        raise RuntimeError("refused by the store")

    with pytest.raises(RuntimeError):
        await guard.create_once("proj", "rc3_music", {"rc3_plan_id": "P"}, broken, finder=finder, claims=claims)
    assert claims.held == set()

    async def ok():
        return "ok"

    assert await guard.create_once("proj", "rc3_music", {"rc3_plan_id": "P"}, ok, finder=finder, claims=claims) == "ok"
    assert guard.claim_key("proj", "rc3_music", {"rc3_plan_id": "P"}) != guard.claim_key(
        "proj", "rc3_music", {"rc3_plan_id": "Q"}
    )


@pytest.mark.asyncio
async def test_a_job_that_appeared_while_claiming_is_still_found():
    claims = MemoryStartClaims()

    async def finder(project_id, job_type):
        return [job(id="first", rc3_run_id="R", created_at=datetime.now(UTC).isoformat())]

    async def create():
        raise AssertionError("must not create")

    with pytest.raises(HTTPException) as caught:
        await guard.create_once("proj", "rc3_direction", {"rc3_run_id": "R"}, create, finder=finder, claims=claims)
    assert caught.value.detail["jobId"] == "first"
    assert claims.held == set()


@pytest.mark.asyncio
async def test_a_claim_that_cannot_be_written_lets_the_submit_through():
    class Broken:
        async def claim(self, key):
            raise RuntimeError("unavailable")

        async def release(self, key):
            raise AssertionError("nothing to release")

    async def finder(project_id, job_type):
        return []

    async def ok():
        return "ok"

    assert await guard.create_once("proj", "rc3_script", {"part_index": None}, ok, finder=finder, claims=Broken()) == "ok"


def test_a_place_is_one_target_per_angle():
    """#1161: one drawing of a place (bg id + angle) at a time; another place or angle is a different target."""
    jobs = [job(bg_id="kitchen", bg_angle="Front View")]
    target = {"bg_id": "kitchen", "bg_angle": "Front View"}
    assert guard.running_match(jobs, "background", target, NOW)["id"] == "j1"
    assert guard.running_match(jobs, "background", {**target, "bg_id": "garden"}, NOW) is None
    assert guard.running_match(jobs, "background", {**target, "bg_angle": "Worm View"}, NOW) is None


# --- routes: a second start is refused before anything is created -----------------------------------------------------

from types import SimpleNamespace  # noqa: E402

from app.api.routes import prop_design_jobs, rc3_music_jobs  # noqa: E402
from app.models.job import PropDesignSheetJobSubmitRequest  # noqa: E402


def running(**fields):
    async def finder(project_id, job_type):
        return [{"id": "first", "status": "generating", "created_at": datetime.now(UTC).isoformat(), **fields}]

    return finder


@pytest.mark.asyncio
async def test_a_second_drawing_of_a_sheet_being_drawn_is_refused(monkeypatch):
    created = []

    class Queue:
        async def create_prop_design_sheet_job(self, request, uid):
            created.append(request.prop_id)
            return SimpleNamespace(id="new", status="pending", created_at=datetime.now(UTC))

    monkeypatch.setattr(prop_design_jobs, "get_job_queue_service", lambda: Queue())
    spent = []

    async def allowed(*args, **kwargs):
        return None

    async def enforce_spend(*args, **kwargs):
        spent.append(args)

    monkeypatch.setattr(prop_design_jobs, "require_project_access", allowed)
    monkeypatch.setattr(prop_design_jobs, "enforce_spend", enforce_spend)
    monkeypatch.setattr(guard, "_unfinished_jobs", running(prop_id="hero"))
    request = PropDesignSheetJobSubmitRequest(
        project_id="proj", prop_id="hero", prop_name="Hero", category="character", prompt="a hero"
    )
    with pytest.raises(HTTPException) as caught:
        await prop_design_jobs.submit_prop_design_sheet_job(request, SimpleNamespace(uid="u1", email=None))
    assert caught.value.status_code == 409
    assert caught.value.detail == {
        "code": guard.ALREADY_RUNNING,
        "message": "This is already running. The result will show here when it finishes.",
        "jobId": "first",
    }
    assert created == [] and spent == []  # refused before the balance is read


@pytest.mark.asyncio
async def test_music_for_a_plan_already_making_music_is_refused_before_the_spend_check(monkeypatch):
    spent = []

    async def enforce_spend(*args, **kwargs):
        spent.append(args)

    async def allowed(*args, **kwargs):
        return None

    monkeypatch.setattr(rc3_music_jobs, "enforce_spend", enforce_spend)
    monkeypatch.setattr(rc3_music_jobs, "require_project_access", allowed)
    monkeypatch.setattr(rc3_music_jobs, "require_series_of_project_access", allowed)
    monkeypatch.setattr(guard, "_unfinished_jobs", running(rc3_plan_id="plan-1"))
    request = SimpleNamespace(
        project_id="proj", plan_id="plan-1", run_id="r", direction_id="d", storyboard_id="s", length_sec=30
    )
    with pytest.raises(HTTPException) as caught:
        await rc3_music_jobs.submit_rc3_music_job(request, SimpleNamespace(uid="u1"))
    assert caught.value.detail["code"] == guard.ALREADY_RUNNING
    assert spent == []


# --- what no longer holds a step (review finding: a dead or stopped job blocked it for 2 hours) ----------------------


def test_a_job_someone_asked_to_stop_no_longer_holds_the_step():
    jobs = [job(rc3_run_id="R", cancellation_requested=True)]
    assert guard.running_match(jobs, "rc3_direction", {"rc3_run_id": "R"}, NOW) is None


def test_age_counts_from_the_last_change_not_the_creation():
    old_but_moving = job(
        rc3_run_id="R",
        created_at=(NOW - timedelta(hours=3)).isoformat(),
        updated_at=(NOW - timedelta(minutes=2)).isoformat(),
    )
    assert guard.running_match([old_but_moving], "rc3_direction", {"rc3_run_id": "R"}, NOW) is not None
    silent = job(
        rc3_run_id="R",
        created_at=(NOW - timedelta(hours=3)).isoformat(),
        updated_at=(NOW - timedelta(hours=2, minutes=1)).isoformat(),
    )
    assert guard.running_match([silent], "rc3_direction", {"rc3_run_id": "R"}, NOW) is None


def test_a_job_never_picked_up_stops_holding_after_half_an_hour():
    waiting = job(rc3_run_id="R", status="pending", created_at=(NOW - timedelta(minutes=10)).isoformat())
    assert guard.running_match([waiting], "rc3_direction", {"rc3_run_id": "R"}, NOW) is not None
    lost = job(rc3_run_id="R", status="pending", created_at=(NOW - timedelta(minutes=31)).isoformat())
    assert guard.running_match([lost], "rc3_direction", {"rc3_run_id": "R"}, NOW) is None
