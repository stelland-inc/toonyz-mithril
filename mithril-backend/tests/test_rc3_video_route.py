"""#983 step 4 — RC3 video request route, submit guards and service guards."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_video_request_jobs as route
from app.models.job import JobStatus, JobType, Rc3VideoRequestJobSubmitRequest
from app.prompts.rc3 import contracts
from app.services import firestore as fs
from app.services.firestore import JobQueueService, Rc3StoryboardRefused

USER = SimpleNamespace(uid="u1")
REQUEST = Rc3VideoRequestJobSubmitRequest(
    project_id="p", run_id="r", direction_id="d", storyboard_id="s", budget_usd=20
)
TESTS = contracts.ROOT / "tests"
SCRIPT = json.loads((TESTS / "script_fixture.json").read_text(encoding="utf-8"))
DIRECTION = json.loads((TESTS / "direction_fixture.json").read_text(encoding="utf-8"))


class _RouteQueue:
    def __init__(self, job=None, refuse=None):
        self.created = []
        self.job = job
        self.refuse = refuse

    async def create_rc3_video_request_job(self, request, user_id):
        if self.refuse:
            raise self.refuse
        self.created.append((request, user_id))
        return SimpleNamespace(id="job-1", status=JobStatus.PENDING, created_at=datetime.now(UTC))

    async def get_job(self, job_id):
        return self.job


class _Task:
    def __init__(self):
        self.queued = []

    async def kiq(self, job_id):
        self.queued.append(job_id)


@pytest.fixture
def task(monkeypatch):
    t = _Task()
    monkeypatch.setattr(route, "process_rc3_video_request_job", t)
    return t


@pytest.mark.asyncio
async def test_submit_creates_and_queues(monkeypatch, task):
    queue = _RouteQueue()
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)

    response = await route.submit_rc3_video_request_job(REQUEST, USER)

    assert response.job_id == "job-1" and queue.created[0][1] == "u1"
    assert task.queued == ["job-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason, code",
    [
        ("storyboard_not_approved", 409),
        ("budget_unset", 409),
        ("storyboard_not_found", 404),
        ("direction_not_found", 404),
    ],
)
async def test_refusal_maps_to_http_and_queues_nothing(monkeypatch, task, reason, code):
    queue = _RouteQueue(refuse=Rc3StoryboardRefused(reason, "nope"))
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)

    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_video_request_job(REQUEST, USER)

    assert exc.value.status_code == code and task.queued == []


@pytest.mark.asyncio
async def test_status_rejects_other_users_and_other_job_types(monkeypatch):
    other_user = SimpleNamespace(type=JobType.RC3_VIDEO_REQUEST, user_id="someone-else")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _RouteQueue(other_user))
    with pytest.raises(HTTPException) as exc:
        await route.get_rc3_video_request_job_status("j", USER)
    assert exc.value.status_code == 403

    wrong_type = SimpleNamespace(type=JobType.RC3_SCRIPT, user_id="u1")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _RouteQueue(wrong_type))
    with pytest.raises(HTTPException) as exc:
        await route.get_rc3_video_request_job_status("j", USER)
    assert exc.value.status_code == 400


# --- service guards ---------------------------------------------------------------------


def _frame(shot="SH1", key="k1", digest="sd"):
    return {
        "shotId": shot,
        "status": "done",
        "imageKey": key,
        "approval": {"imageKey": key, "storyboardDigest": digest},
    }


class _FakeRuns:
    def __init__(self, frames=None, storyboard=None, direction=None, run=True):
        self.run = {"script": SCRIPT, "model": {"provider": "gemini", "model": "m"}} if run else None
        self.direction = {"direction": DIRECTION, "directionDigest": "dd"} if direction is None else direction
        self.storyboard = (
            {
                "storyboardDigest": "sd",
                "directionDigest": "dd",
                "storyboard": {"frames": [{"shot_id": "SH1"}]},
                "imageSettings": {"aspectRatio": "9:16"},
            }
            if storyboard is None
            else storyboard
        )
        self.frames = [_frame()] if frames is None else frames
        self.created = []

    async def get_run(self, project_id, run_id):
        return self.run

    async def get_direction(self, project_id, run_id, direction_id):
        return self.direction

    async def get_storyboard(self, project_id, run_id, direction_id, storyboard_id):
        return self.storyboard

    async def list_frames(self, project_id, run_id, direction_id, storyboard_id):
        return self.frames

    async def get_video_doc(self, project_id):
        return {"aspectRatio": "9:16"}

    async def get_project(self, project_id):
        return {"aspectRatio": "16:9"}

    async def create_video_plan(
        self, project_id, run_id, direction_id, storyboard_id, plan_id, data
    ):
        self.created.append((storyboard_id, plan_id, data))


class _FakeJobRef:
    def __init__(self):
        self.docs = []

    async def set(self, doc):
        self.docs.append(doc)


def _service(monkeypatch, runs):
    ref = _FakeJobRef()
    service = JobQueueService.__new__(JobQueueService)  # no Firestore client needed
    service._job_ref = lambda job_id: ref
    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: runs)
    return service, ref


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "runs, reason",
    [
        (_FakeRuns(run=False), "direction_not_found"),
        (_FakeRuns(frames=[]), "storyboard_not_approved"),
        (_FakeRuns(frames=[_frame(key="k1", digest="old")]), "storyboard_not_approved"),
        (
            _FakeRuns(direction={"direction": DIRECTION, "directionDigest": "changed"}),
            "storyboard_not_approved",
        ),
    ],
)
async def test_create_refuses_unapproved_or_stale_storyboard(monkeypatch, runs, reason):
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_video_request_job(REQUEST, "u1")

    assert exc.value.reason == reason
    assert ref.docs == [] and runs.created == []


@pytest.mark.asyncio
@pytest.mark.parametrize("budget", [0, -1, float("nan"), float("inf")])
async def test_create_refuses_a_cap_that_is_not_a_positive_number(monkeypatch, budget):
    runs = _FakeRuns()
    service, ref = _service(monkeypatch, runs)
    request = REQUEST.model_copy(update={"budget_usd": budget})

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_video_request_job(request, "u1")

    assert exc.value.reason == "budget_unset" and ref.docs == []


@pytest.mark.asyncio
async def test_create_records_aspect_cap_and_running_plan_doc(monkeypatch):
    runs = _FakeRuns()
    service, ref = _service(monkeypatch, runs)

    job = await service.create_rc3_video_request_job(REQUEST, "u1")

    assert job.type == JobType.RC3_VIDEO_REQUEST
    assert (job.rc3_run_id, job.rc3_direction_id, job.rc3_storyboard_id) == ("r", "d", "s")
    assert job.rc3_plan_id == job.id
    assert ref.docs[0]["rc3_plan_id"] == job.id
    storyboard_id, plan_id, data = runs.created[0]
    assert (storyboard_id, plan_id) == ("s", job.id)
    assert data["status"] == "running" and data["budgetUsd"] == 20
    assert data["aspectRatio"] == "9:16" and data["frameAspectRatio"] == "9:16"
    assert data["storyboardDigest"] == "sd" and data["createdBy"] == "u1"
    assert data["model"] == {"provider": "gemini", "model": "m"}
