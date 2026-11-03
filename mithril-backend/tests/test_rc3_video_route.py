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
        ("script_changed", 409),
        ("direction_changed", 409),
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


def _frame(shot="SH1", key="k1", digest="sd", prompt="S\n\nV"):
    return {
        "shotId": shot,
        "status": "done",
        "imageKey": key,
        "prompt": prompt,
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
                "storyboard": {"frames": [{"shot_id": "SH1", "start_state": "S", "visual_instruction": "V"}]},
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
        (_FakeRuns(frames=[_frame(key="k1", prompt="drawn from older text")]), "storyboard_not_approved"),
        (
            _FakeRuns(direction={"direction": DIRECTION, "directionDigest": "changed"}),
            "direction_changed",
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


# --- clip route and service guards (step 6) ---------------------------------------------

from app.api.routes import rc3_clip_jobs as clip_route  # noqa: E402
from app.models.job import Rc3ClipJobSubmitRequest  # noqa: E402

CLIP_REQUEST = Rc3ClipJobSubmitRequest(
    project_id="p",
    run_id="r",
    direction_id="d",
    storyboard_id="s",
    plan_id="plan",
    shot_id="SH1",
    chain=True,
)


class _ClipRouteQueue(_RouteQueue):
    async def create_rc3_clip_job(self, request, user_id):
        return await self.create_rc3_video_request_job(request, user_id)


@pytest.fixture
def clip_task(monkeypatch):
    t = _Task()
    monkeypatch.setattr(clip_route, "process_rc3_clip_job", t)
    return t


@pytest.mark.asyncio
async def test_clip_submit_creates_and_queues(monkeypatch, clip_task):
    queue = _ClipRouteQueue()
    monkeypatch.setattr(clip_route, "get_job_queue_service", lambda: queue)

    response = await clip_route.submit_rc3_clip_job(CLIP_REQUEST, USER)

    assert response.job_id == "job-1" and queue.created[0][0].chain is True
    assert clip_task.queued == ["job-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason, code",
    [
        ("plan_not_ready", 409),
        ("script_changed", 409),
        ("direction_changed", 409),
        ("storyboard_not_approved", 409),
        ("clip_generating", 409),
        ("plan_not_found", 404),
        ("shot_not_found", 404),
    ],
)
async def test_clip_refusal_maps_to_http_and_queues_nothing(monkeypatch, clip_task, reason, code):
    queue = _ClipRouteQueue(refuse=Rc3StoryboardRefused(reason, "nope"))
    monkeypatch.setattr(clip_route, "get_job_queue_service", lambda: queue)

    with pytest.raises(HTTPException) as exc:
        await clip_route.submit_rc3_clip_job(CLIP_REQUEST, USER)

    assert exc.value.status_code == code and clip_task.queued == []


@pytest.mark.asyncio
async def test_clip_status_rejects_other_users_and_other_job_types(monkeypatch):
    other_user = SimpleNamespace(type=JobType.RC3_CLIP, user_id="someone-else")
    monkeypatch.setattr(clip_route, "get_job_queue_service", lambda: _RouteQueue(other_user))
    with pytest.raises(HTTPException) as exc:
        await clip_route.get_rc3_clip_job_status("j", USER)
    assert exc.value.status_code == 403

    wrong_type = SimpleNamespace(type=JobType.RC3_FRAME, user_id="u1")
    monkeypatch.setattr(clip_route, "get_job_queue_service", lambda: _RouteQueue(wrong_type))
    with pytest.raises(HTTPException) as exc:
        await clip_route.get_rc3_clip_job_status("j", USER)
    assert exc.value.status_code == 400


class _ClipRuns(_FakeRuns):
    def __init__(self, plan="ready", clips=None, **kwargs):
        super().__init__(**kwargs)
        self.plan = (
            {
                "status": "ready",
                "storyboardDigest": "sd",
                "plan": {
                    "jobs": [
                        {"job_id": f"VJ-{s}", "shot_ids": [s]} for s in ("SH1", "SH2", "SH3")
                    ]
                },
            }
            if plan == "ready"
            else plan
        )
        self.clips = clips or []
        self.upserts = []

    async def get_video_plan(self, project_id, run_id, direction_id, storyboard_id, plan_id):
        return self.plan

    async def list_clips(self, project_id, run_id, direction_id, storyboard_id, plan_id):
        return self.clips

    async def upsert_clip(self, project_id, run_id, direction_id, storyboard_id, plan_id, shot_id, fields):
        self.upserts.append((shot_id, fields))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "runs, reason",
    [
        (_ClipRuns(plan=None), "plan_not_found"),
        (_ClipRuns(plan={"status": "failed", "plan": {"jobs": []}}), "plan_not_ready"),
        (_ClipRuns(frames=[_frame(prompt="drawn from older text")]), "storyboard_not_approved"),
        (
            _ClipRuns(storyboard={"storyboardDigest": "new", "storyboard": {"frames": [{"shot_id": "SH1", "start_state": "S", "visual_instruction": "V"}]}}),
            "storyboard_not_approved",
        ),
        (_ClipRuns(clips=[{"shotId": "SH1", "status": "generating"}]), "clip_generating"),
    ],
)
async def test_clip_create_refusals(monkeypatch, runs, reason):
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(CLIP_REQUEST, "u1")

    assert exc.value.reason == reason and ref.docs == [] and runs.upserts == []


@pytest.mark.asyncio
async def test_clip_create_refuses_a_shot_outside_the_plan(monkeypatch):
    runs = _ClipRuns()
    service, _ = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(
            CLIP_REQUEST.model_copy(update={"shot_id": "SH9"}), "u1"
        )

    assert exc.value.reason == "shot_not_found"


@pytest.mark.asyncio
async def test_generate_queues_missing_and_failed_later_shots_only(monkeypatch):
    runs = _ClipRuns(
        clips=[
            {"shotId": "SH1", "status": "done"},
            {"shotId": "SH2", "status": "failed"},
            {"shotId": "SH3", "status": "done"},
        ]
    )
    service, ref = _service(monkeypatch, runs)

    job = await service.create_rc3_clip_job(CLIP_REQUEST, "u1")

    assert job.type == JobType.RC3_CLIP
    assert (job.rc3_plan_id, job.rc3_shot_id, job.rc3_chain) == ("plan", "SH1", True)
    queued = {shot: fields for shot, fields in runs.upserts}
    assert set(queued) == {"SH1", "SH2"}
    assert queued["SH1"]["jobId"] == job.id and queued["SH1"]["status"] == "queued"
    assert "jobId" not in queued["SH2"] and queued["SH2"]["jobKey"] == "VJ-SH2"


@pytest.mark.asyncio
async def test_redo_queues_only_its_own_shot(monkeypatch):
    runs = _ClipRuns(clips=[{"shotId": "SH1", "status": "done"}])
    service, _ = _service(monkeypatch, runs)

    job = await service.create_rc3_clip_job(
        CLIP_REQUEST.model_copy(update={"chain": False}), "u1"
    )

    assert [s for s, _ in runs.upserts] == ["SH1"] and job.rc3_chain is False


# --- #995: a direction made from an edited-away script is refused ---------------------------


def _stale(runs):
    runs.run["views"] = {"scriptDigest": "new"}
    runs.direction["scriptDigest"] = "old"
    return runs


@pytest.mark.asyncio
async def test_video_request_create_refuses_a_direction_from_an_older_script(monkeypatch):
    runs = _stale(_FakeRuns())
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_video_request_job(REQUEST, "u1")

    assert exc.value.reason == "script_changed" and ref.docs == [] and runs.created == []


@pytest.mark.asyncio
async def test_clip_create_refuses_a_direction_from_an_older_script(monkeypatch):
    runs = _stale(_ClipRuns())
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(CLIP_REQUEST, "u1")

    assert exc.value.reason == "script_changed" and ref.docs == [] and runs.upserts == []


@pytest.mark.asyncio
async def test_clip_create_needs_the_direction(monkeypatch):
    runs = _ClipRuns()
    runs.direction = None
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(CLIP_REQUEST, "u1")

    assert exc.value.reason == "direction_not_found"


# --------------------------------------------------------------------------- #996 D8


@pytest.mark.asyncio
async def test_clip_create_refuses_a_storyboard_from_an_older_direction(monkeypatch):
    runs = _ClipRuns()
    runs.storyboard["directionDigest"] = "old"  # the direction was edited since (now "dd")
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(CLIP_REQUEST, "u1")

    assert exc.value.reason == "direction_changed" and ref.docs == [] and runs.upserts == []
