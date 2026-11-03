"""#982 steps 3-4 — RC3 storyboard and frame routes, submit guards and service guards."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_frame_jobs as frame_route
from app.api.routes import rc3_storyboard_jobs as route
from app.models.job import (
    JobStatus,
    JobType,
    Rc3FrameJobSubmitRequest,
    Rc3StoryboardJobSubmitRequest,
)
from app.prompts.rc3 import contracts
from app.services import firestore as fs
from app.services.firestore import (
    JobQueueService,
    Rc3RunService,
    Rc3StoryboardRefused,
)

USER = SimpleNamespace(uid="u1")
REQUEST = Rc3StoryboardJobSubmitRequest(project_id="p", run_id="r", direction_id="d")
FRAME_REQUEST = Rc3FrameJobSubmitRequest(
    project_id="p", run_id="r", direction_id="d", storyboard_id="s", shot_id="SH1"
)
TESTS = contracts.ROOT / "tests"
SCRIPT = json.loads((TESTS / "script_fixture.json").read_text(encoding="utf-8"))
DIRECTION = json.loads((TESTS / "direction_fixture.json").read_text(encoding="utf-8"))


class _RouteQueue:
    def __init__(self, job=None, refuse=None):
        self.created = []
        self.job = job
        self.refuse = refuse

    async def _create(self, request, user_id):
        if self.refuse:
            raise self.refuse
        self.created.append((request, user_id))
        return SimpleNamespace(id="job-1", status=JobStatus.PENDING, created_at=datetime.now(UTC))

    create_rc3_storyboard_job = _create
    create_rc3_frame_job = _create

    async def get_job(self, job_id):
        return self.job


class _Task:
    def __init__(self):
        self.queued = []

    async def kiq(self, job_id):
        self.queued.append(job_id)


@pytest.fixture
def tasks(monkeypatch):
    storyboard, frame = _Task(), _Task()
    monkeypatch.setattr(route, "process_rc3_storyboard_job", storyboard)
    monkeypatch.setattr(frame_route, "process_rc3_frame_job", frame)
    return SimpleNamespace(storyboard=storyboard, frame=frame)


@pytest.mark.asyncio
async def test_storyboard_submit_creates_and_queues(monkeypatch, tasks):
    queue = _RouteQueue()
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)

    response = await route.submit_rc3_storyboard_job(REQUEST, USER)

    assert response.job_id == "job-1" and queue.created[0][1] == "u1"
    assert tasks.storyboard.queued == ["job-1"]


@pytest.mark.asyncio
async def test_frame_submit_creates_and_queues(monkeypatch, tasks):
    queue = _RouteQueue()
    monkeypatch.setattr(frame_route, "get_job_queue_service", lambda: queue)

    response = await frame_route.submit_rc3_frame_job(FRAME_REQUEST, USER)

    assert response.job_id == "job-1" and queue.created[0][0].shot_id == "SH1"
    assert tasks.frame.queued == ["job-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason, code",
    [
        ("direction_not_approved", 409),
        ("script_changed", 409),
        ("direction_not_found", 404),
        ("run_not_found", 404),
    ],
)
async def test_storyboard_refusal_maps_to_http_and_queues_nothing(
    monkeypatch, tasks, reason, code
):
    queue = _RouteQueue(refuse=Rc3StoryboardRefused(reason, "nope"))
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)

    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_storyboard_job(REQUEST, USER)

    assert exc.value.status_code == code and tasks.storyboard.queued == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason, code",
    [
        ("storyboard_not_ready", 409),
        ("script_changed", 409),
        ("direction_changed", 409),
        ("frame_drawing", 409),
        ("storyboard_not_found", 404),
        ("shot_not_found", 404),
    ],
)
async def test_frame_refusal_maps_to_http_and_queues_nothing(monkeypatch, tasks, reason, code):
    queue = _RouteQueue(refuse=Rc3StoryboardRefused(reason, "nope"))
    monkeypatch.setattr(frame_route, "get_job_queue_service", lambda: queue)

    with pytest.raises(HTTPException) as exc:
        await frame_route.submit_rc3_frame_job(FRAME_REQUEST, USER)

    assert exc.value.status_code == code and tasks.frame.queued == []


@pytest.mark.asyncio
async def test_status_rejects_other_users_and_other_job_types(monkeypatch):
    for module, job_type, call in [
        (route, JobType.RC3_STORYBOARD, route.get_rc3_storyboard_job_status),
        (frame_route, JobType.RC3_FRAME, frame_route.get_rc3_frame_job_status),
    ]:
        other_user = SimpleNamespace(type=job_type, user_id="someone-else")
        monkeypatch.setattr(module, "get_job_queue_service", lambda j=other_user: _RouteQueue(j))
        with pytest.raises(HTTPException) as exc:
            await call("j", USER)
        assert exc.value.status_code == 403

        wrong_type = SimpleNamespace(type=JobType.RC3_SCRIPT, user_id="u1")
        monkeypatch.setattr(module, "get_job_queue_service", lambda j=wrong_type: _RouteQueue(j))
        with pytest.raises(HTTPException) as exc:
            await call("j", USER)
        assert exc.value.status_code == 400


# --- service guards ---------------------------------------------------------------------


def _direction_doc(**overrides):
    doc = {
        "direction": DIRECTION,
        "directionDigest": "dd",
        "approval": {"directionDigest": "dd", "approvedBy": "x"},
        "assets": [],
    }
    return {**doc, **overrides}


def _storyboard_doc(**overrides):
    doc = {
        "status": "ready",
        "checkErrors": [],
        "storyboard": {"frames": [{"shot_id": "SH1"}]},
    }
    return {**doc, **overrides}


class _FakeRuns:
    def __init__(self, direction=None, storyboard=None, frame=None, run=True):
        self.run = {"script": SCRIPT, "brief": {"style": "brief style"}, "model": {"provider": "gemini", "model": "m"}} if run else None
        self.direction = direction
        self.storyboard = storyboard
        self.frame = frame
        self.created = []
        self.frames = []

    async def get_run(self, project_id, run_id):
        return self.run

    async def get_direction(self, project_id, run_id, direction_id):
        return self.direction

    async def get_image_gen_settings(self, project_id):
        return {"stylePrompt": "ink", "aspectRatio": "9:16"}

    async def get_project(self, project_id):
        return {"aspectRatio": "1:1"}

    async def create_storyboard(self, project_id, run_id, direction_id, storyboard_id, data):
        self.created.append((project_id, run_id, direction_id, storyboard_id, data))

    async def get_storyboard(self, project_id, run_id, direction_id, storyboard_id):
        return self.storyboard

    async def get_frame(self, project_id, run_id, direction_id, storyboard_id, shot_id):
        return self.frame

    async def upsert_frame(self, project_id, run_id, direction_id, storyboard_id, shot_id, fields):
        self.frames.append((storyboard_id, shot_id, fields))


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
        (_FakeRuns(run=False), "run_not_found"),
        (_FakeRuns(direction=None), "direction_not_found"),
        (_FakeRuns(direction=_direction_doc(approval=None)), "direction_not_approved"),
        (
            _FakeRuns(direction=_direction_doc(approval={"directionDigest": "old"})),
            "direction_not_approved",
        ),
        (_FakeRuns(direction=_direction_doc(direction=None)), "direction_not_approved"),
        (_FakeRuns(direction=_direction_doc(directionDigest=None)), "direction_not_approved"),
    ],
)
async def test_storyboard_create_refuses_unapproved_or_stale_direction(monkeypatch, runs, reason):
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_storyboard_job(REQUEST, "u1")

    assert exc.value.reason == reason
    assert ref.docs == [] and runs.created == []


@pytest.mark.asyncio
async def test_storyboard_create_records_settings_profile_and_running_doc(monkeypatch):
    runs = _FakeRuns(direction=_direction_doc())
    service, ref = _service(monkeypatch, runs)

    job = await service.create_rc3_storyboard_job(REQUEST, "u1")

    assert job.type == JobType.RC3_STORYBOARD
    assert (job.rc3_run_id, job.rc3_direction_id) == ("r", "d")
    _, _, direction_id, storyboard_id, data = runs.created[0]
    assert (direction_id, storyboard_id) == ("d", job.id)
    assert data["status"] == "running" and data["directionDigest"] == "dd"
    assert data["model"] == {"provider": "gemini", "model": "m"}
    assert data["imageSettings"] == {
        "stylePrompt": "ink",
        "stylePromptSource": "imageGen",
        "aspectRatio": "9:16",
        "aspectSource": "imageGen",
    }
    assert data["providerProfile"]["aspect_ratio"] == "9:16"
    assert "approval" not in data
    assert ref.docs[0]["rc3_direction_id"] == "d"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "runs, reason",
    [
        (_FakeRuns(direction=None), "direction_not_found"),
        (_FakeRuns(direction=_direction_doc(), storyboard=None), "storyboard_not_found"),
        (
            _FakeRuns(direction=_direction_doc(), storyboard=_storyboard_doc(status="review")),
            "storyboard_not_ready",
        ),
        (
            _FakeRuns(
                direction=_direction_doc(),
                storyboard=_storyboard_doc(checkErrors=["FRAME_COVERAGE_OR_ORDER"]),
            ),
            "storyboard_not_ready",
        ),
        (
            _FakeRuns(direction=_direction_doc(), storyboard=_storyboard_doc(storyboard=None)),
            "storyboard_not_ready",
        ),
        (
            _FakeRuns(
                direction=_direction_doc(),
                storyboard=_storyboard_doc(storyboard={"frames": [{"shot_id": "OTHER"}]}),
            ),
            "shot_not_found",
        ),
        (
            _FakeRuns(
                direction=_direction_doc(),
                storyboard=_storyboard_doc(),
                frame={"status": "drawing"},
            ),
            "frame_drawing",
        ),
    ],
)
async def test_frame_create_refusals(monkeypatch, runs, reason):
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_frame_job(FRAME_REQUEST, "u1")

    assert exc.value.reason == reason
    assert ref.docs == [] and runs.frames == []


@pytest.mark.asyncio
async def test_frame_create_upserts_a_queued_frame_with_missing_sheets(monkeypatch):
    runs = _FakeRuns(
        direction=_direction_doc(), storyboard=_storyboard_doc(), frame={"status": "done"}
    )
    service, ref = _service(monkeypatch, runs)

    job = await service.create_rc3_frame_job(FRAME_REQUEST, "u1")

    assert job.type == JobType.RC3_FRAME
    assert (job.rc3_storyboard_id, job.rc3_shot_id) == ("s", "SH1")
    storyboard_id, shot_id, fields = runs.frames[0]
    assert (storyboard_id, shot_id) == ("s", "SH1")
    assert fields == {
        "order": 0,
        "status": "queued",
        "missing": ["P1", "L1"],
        "jobId": job.id,
        "error": None,
    }
    assert ref.docs[0]["rc3_shot_id"] == "SH1"


# --- Rc3RunService -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_backend_never_writes_a_storyboard_or_frame_approval():
    service = Rc3RunService.__new__(Rc3RunService)  # no Firestore client needed
    with pytest.raises(ValueError):
        await service.update_storyboard("p", "r", "d", "s", {"approval": {"approvedBy": "x"}})
    with pytest.raises(ValueError):
        await service.upsert_frame("p", "r", "d", "s", "SH1", {"approval": {"approvedBy": "x"}})


# --- #995: a direction made from an edited-away script is refused ---------------------------


def _stale(runs):
    """The run's script moved on (digest ``new``); the direction still pins ``old``."""
    runs.run["views"] = {"scriptDigest": "new"}
    runs.direction["scriptDigest"] = "old"
    return runs


@pytest.mark.asyncio
async def test_storyboard_create_refuses_a_direction_from_an_older_script(monkeypatch):
    runs = _stale(_FakeRuns(direction=_direction_doc()))
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_storyboard_job(REQUEST, "u1")

    assert exc.value.reason == "script_changed"
    assert ref.docs == [] and runs.created == []


@pytest.mark.asyncio
async def test_frame_create_refuses_a_direction_from_an_older_script(monkeypatch):
    runs = _stale(_FakeRuns(direction=_direction_doc(), storyboard=_storyboard_doc()))
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_frame_job(FRAME_REQUEST, "u1")

    assert exc.value.reason == "script_changed"
    assert ref.docs == [] and runs.frames == []


@pytest.mark.asyncio
async def test_a_current_or_unpinned_direction_still_creates(monkeypatch):
    runs = _FakeRuns(direction=_direction_doc(scriptDigest="d0"))
    runs.run["views"] = {"scriptDigest": "d0"}
    service, ref = _service(monkeypatch, runs)
    await service.create_rc3_storyboard_job(REQUEST, "u1")
    assert len(ref.docs) == 1


# --------------------------------------------------------------------------- #996 D8


@pytest.mark.asyncio
async def test_frame_create_refuses_a_storyboard_from_an_older_direction(monkeypatch):
    runs = _FakeRuns(
        direction=_direction_doc(), storyboard=_storyboard_doc(directionDigest="old")
    )
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_frame_job(FRAME_REQUEST, "u1")

    assert exc.value.reason == "direction_changed"
    assert ref.docs == [] and runs.frames == []
