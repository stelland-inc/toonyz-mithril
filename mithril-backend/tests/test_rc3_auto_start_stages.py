"""#1023 steps 5 — auto-start for the storyboard (05) and video plan (06) creators.

The direction creator's cases live in test_rc3_direction_route.py. Fakes come from the
per-stage route tests so they stay in step with the creators they model.
"""

from datetime import UTC, datetime

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_storyboard_jobs as sb_route
from app.api.routes import rc3_video_request_jobs as plan_route
from app.models.job import (
    Rc3AutoStart,
    Rc3StoryboardJobSubmitRequest,
    Rc3VideoRequestJobSubmitRequest,
)
from app.services.firestore import Rc3StoryboardRefused
from tests import test_rc3_storyboard_route as sb
from tests import test_rc3_video_route as vid

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

# --------------------------------------------------------------------------- storyboard

SB_AUTO = Rc3StoryboardJobSubmitRequest(
    project_id="p", run_id="r", direction_id="d", auto=Rc3AutoStart(trigger="direction_approval")
)
D_APPROVAL = {"directionDigest": "dd", "approvedBy": {"id": "u1", "name": "Kim"}, "approvedAt": "t"}


@pytest.mark.asyncio
async def test_storyboard_manual_create_writes_no_lock_and_no_auto_start(monkeypatch):
    runs = sb._FakeRuns(direction=sb._direction_doc())
    service, _ref = sb._service(monkeypatch, runs)

    await service.create_rc3_storyboard_job(sb.REQUEST, "u1")

    assert runs.locks == {} and "autoStart" not in runs.created[0][4]


@pytest.mark.asyncio
async def test_storyboard_auto_create_writes_the_lock_and_copies_the_approval(monkeypatch):
    runs = sb._FakeRuns(direction=sb._direction_doc(approval=D_APPROVAL))
    service, _ref = sb._service(monkeypatch, runs)

    job = await service.create_rc3_storyboard_job(SB_AUTO, "u1")

    assert runs.created[0][4]["autoStart"] == {
        "trigger": "direction_approval",
        "approvedBy": {"id": "u1", "name": "Kim"},
        "approvedAt": "t",
    }
    (lock,) = runs.locks.values()
    assert lock["jobId"] == job.id and lock["status"] == "started"
    assert (lock["stage"], lock["upstreamId"], lock["upstreamDigest"]) == ("storyboard", "d", "dd")


@pytest.mark.asyncio
async def test_storyboard_second_auto_create_is_already_started(monkeypatch):
    runs = sb._FakeRuns(direction=sb._direction_doc(approval=D_APPROVAL))
    service, ref = sb._service(monkeypatch, runs)
    first = await service.create_rc3_storyboard_job(SB_AUTO, "u1")

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_storyboard_job(SB_AUTO, "u1")

    assert exc.value.reason == "already_started" and exc.value.job_id == first.id
    assert len(runs.created) == 1 and len(ref.docs) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["running", "ready"])
async def test_storyboard_existing_doc_blocks_and_the_lock_is_skipped(monkeypatch, state):
    existing = [{"id": "old", "status": state, "directionDigest": "dd"}]
    runs = sb._FakeRuns(direction=sb._direction_doc(approval=D_APPROVAL), storyboards=existing)
    service, ref = sb._service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_storyboard_job(SB_AUTO, "u1")

    assert exc.value.reason == "already_exists" and exc.value.job_id == "old"
    (lock,) = runs.locks.values()
    assert lock["status"] == "skipped" and lock["jobId"] == "old"
    assert runs.created == [] and ref.docs == []


@pytest.mark.asyncio
async def test_storyboard_with_shot_pins_covers_a_reapproval_after_a_direction_edit(monkeypatch):
    # #1027 S17: a #996 edit changed the digest, but the pins still name the direction's shots.
    direction = sb._direction_doc(approval=D_APPROVAL)
    shots = {s["shot_id"]: "t" for s in direction["direction"]["shots"]}
    existing = [{"id": "old", "status": "ready", "directionDigest": "older", "shotDirections": shots}]
    runs = sb._FakeRuns(direction=direction, storyboards=existing)
    service, _ref = sb._service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_storyboard_job(SB_AUTO, "u1")

    assert exc.value.reason == "already_exists" and exc.value.job_id == "old"


@pytest.mark.asyncio
async def test_storyboard_pinning_other_shots_does_not_cover(monkeypatch):
    existing = [{"id": "old", "status": "ready", "directionDigest": "dd", "shotDirections": {"GONE": "t"}}]
    runs = sb._FakeRuns(direction=sb._direction_doc(approval=D_APPROVAL), storyboards=existing)
    service, _ref = sb._service(monkeypatch, runs)

    await service.create_rc3_storyboard_job(SB_AUTO, "u1")

    assert len(runs.created) == 1


@pytest.mark.asyncio
async def test_storyboard_failed_or_older_doc_does_not_block(monkeypatch):
    existing = [
        {"id": "f", "status": "failed", "directionDigest": "dd"},
        {"id": "o", "status": "ready", "directionDigest": "older"},
    ]
    runs = sb._FakeRuns(direction=sb._direction_doc(approval=D_APPROVAL), storyboards=existing)
    service, _ref = sb._service(monkeypatch, runs)

    await service.create_rc3_storyboard_job(SB_AUTO, "u1")

    assert len(runs.created) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "runs",
    [
        sb._FakeRuns(run=False),
        sb._FakeRuns(direction=None),
        sb._FakeRuns(direction=sb._direction_doc(approval=None)),
    ],
)
async def test_storyboard_refused_auto_create_leaves_no_lock(monkeypatch, runs):
    service, _ref = sb._service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused):
        await service.create_rc3_storyboard_job(SB_AUTO, "u1")

    assert runs.locks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["already_started", "already_exists"])
async def test_storyboard_route_maps_auto_start_refusals_to_409_with_the_job_id(
    monkeypatch, reason
):
    queue = sb._RouteQueue(refuse=Rc3StoryboardRefused(reason, "nope", job_id="j9"))
    monkeypatch.setattr(sb_route, "get_job_queue_service", lambda: queue)

    with pytest.raises(HTTPException) as exc:
        await sb_route.submit_rc3_storyboard_job(SB_AUTO, sb.USER)

    assert exc.value.status_code == 409
    assert exc.value.detail == {"code": reason, "message": "nope", "jobId": "j9"}


# --------------------------------------------------------------------------- video plan

PLAN_AUTO = vid.REQUEST.model_copy(update={"auto": Rc3AutoStart(trigger="storyboard_approval")})
assert isinstance(PLAN_AUTO, Rc3VideoRequestJobSubmitRequest)


def _approved_frame(shot, minute, who):
    return {
        **vid._frame(shot=shot),
        "approval": {
            "imageKey": "k1",
            "storyboardDigest": "sd",
            "approvedBy": {"id": who, "name": who},
            "approvedAt": datetime(2026, 11, 13, 10, minute, tzinfo=UTC),
        },
    }


@pytest.mark.asyncio
async def test_plan_manual_create_writes_no_lock_and_no_auto_start(monkeypatch):
    runs = vid._FakeRuns()
    service, _ref = vid._service(monkeypatch, runs)

    await service.create_rc3_video_request_job(vid.REQUEST, "u1")

    assert runs.locks == {} and "autoStart" not in runs.created[0][2]


@pytest.mark.asyncio
async def test_plan_auto_create_copies_the_latest_frame_approval_and_writes_the_lock(monkeypatch):
    shots = [
        {"shot_id": "SH1", "start_state": "S", "visual_instruction": "V"},
        {"shot_id": "SH2", "start_state": "S", "visual_instruction": "V"},
    ]
    storyboard = {
        "storyboardDigest": "sd",
        "directionDigest": "dd",
        "storyboard": {"frames": shots},
        "imageSettings": {"aspectRatio": "9:16"},
    }
    frames = [_approved_frame("SH1", 9, "Late"), _approved_frame("SH2", 2, "Early")]
    runs = vid._FakeRuns(frames=frames, storyboard=storyboard)
    service, _ref = vid._service(monkeypatch, runs)

    job = await service.create_rc3_video_request_job(PLAN_AUTO, "u1")

    record = runs.created[0][2]["autoStart"]
    assert record["trigger"] == "storyboard_approval"
    assert record["approvedBy"] == {"id": "Late", "name": "Late"}
    (lock,) = runs.locks.values()
    assert lock["jobId"] == job.id and lock["status"] == "started"
    assert (lock["stage"], lock["upstreamId"], lock["upstreamDigest"]) == ("plan", "s", "sd")
    assert runs.run_updates == [{"lastBudgetUsd": 20}]


@pytest.mark.asyncio
async def test_plan_second_auto_create_is_already_started(monkeypatch):
    runs = vid._FakeRuns()
    service, ref = vid._service(monkeypatch, runs)
    first = await service.create_rc3_video_request_job(PLAN_AUTO, "u1")

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_video_request_job(PLAN_AUTO, "u1")

    assert exc.value.reason == "already_started" and exc.value.job_id == first.id
    assert len(runs.created) == 1 and len(ref.docs) == 1 and len(runs.run_updates) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["running", "ready"])
async def test_plan_existing_doc_blocks_and_the_lock_is_skipped(monkeypatch, state):
    runs = vid._FakeRuns(plans=[{"id": "old", "status": state, "storyboardDigest": "sd"}])
    service, ref = vid._service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_video_request_job(PLAN_AUTO, "u1")

    assert exc.value.reason == "already_exists" and exc.value.job_id == "old"
    (lock,) = runs.locks.values()
    assert lock["status"] == "skipped" and lock["jobId"] == "old"
    assert runs.created == [] and ref.docs == [] and runs.run_updates == []


@pytest.mark.asyncio
async def test_plan_failed_or_older_doc_does_not_block(monkeypatch):
    plans = [
        {"id": "f", "status": "failed", "storyboardDigest": "sd"},
        {"id": "o", "status": "ready", "storyboardDigest": "older"},
    ]
    runs = vid._FakeRuns(plans=plans)
    service, _ref = vid._service(monkeypatch, runs)

    await service.create_rc3_video_request_job(PLAN_AUTO, "u1")

    assert len(runs.created) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "runs",
    [
        vid._FakeRuns(run=False),
        vid._FakeRuns(frames=[]),
        vid._FakeRuns(direction={"direction": vid.DIRECTION, "directionDigest": "changed"}),
    ],
)
async def test_plan_refused_auto_create_leaves_no_lock(monkeypatch, runs):
    service, _ref = vid._service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused):
        await service.create_rc3_video_request_job(PLAN_AUTO, "u1")

    assert runs.locks == {}


@pytest.mark.asyncio
async def test_plan_auto_create_with_no_cap_is_refused_before_the_lock(monkeypatch):
    runs = vid._FakeRuns()
    service, _ref = vid._service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_video_request_job(
            PLAN_AUTO.model_copy(update={"budget_usd": 0}), "u1"
        )

    assert exc.value.reason == "budget_unset" and runs.locks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["already_started", "already_exists"])
async def test_plan_route_maps_auto_start_refusals_to_409_with_the_job_id(monkeypatch, reason):
    queue = vid._RouteQueue(refuse=Rc3StoryboardRefused(reason, "nope", job_id="j9"))
    monkeypatch.setattr(plan_route, "get_job_queue_service", lambda: queue)
    tasks = vid._Task()
    monkeypatch.setattr(plan_route, "process_rc3_video_request_job", tasks)

    with pytest.raises(HTTPException) as exc:
        await plan_route.submit_rc3_video_request_job(PLAN_AUTO, vid.USER)

    assert exc.value.status_code == 409
    assert exc.value.detail == {"code": reason, "message": "nope", "jobId": "j9"}
    assert tasks.queued == []


# --------------------------------------------------------------------------- #1026 S10


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["running", "ready"])
async def test_plan_current_after_a_frame_edit_blocks_a_second_auto_plan(monkeypatch, state):
    # Re-approval after a frame edit moved the digest, but the new plan's pins still fit.
    plans = [{"id": "kept", "status": state, "storyboardDigest": "moved", "framePrompts": {"SH1": "pinned"}}]
    runs = vid._FakeRuns(plans=plans)
    service, ref = vid._service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_video_request_job(PLAN_AUTO, "u1")

    assert exc.value.reason == "already_exists" and exc.value.job_id == "kept"
    assert runs.created == [] and ref.docs == []


@pytest.mark.asyncio
async def test_plan_that_no_longer_fits_the_shots_or_failed_does_not_block(monkeypatch):
    plans = [
        {"id": "other-shots", "status": "ready", "storyboardDigest": "sd", "framePrompts": {"SH9": "x"}},
        {"id": "failed", "status": "failed", "storyboardDigest": "sd", "framePrompts": {"SH1": "pinned"}},
    ]
    runs = vid._FakeRuns(plans=plans)
    service, _ref = vid._service(monkeypatch, runs)

    await service.create_rc3_video_request_job(PLAN_AUTO, "u1")

    assert len(runs.created) == 1
