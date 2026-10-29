"""#981 step 4 — RC3 direction route, submit guards and direction service guards."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_direction_jobs as route
from app.models.job import JobStatus, JobType, Rc3DirectionJobSubmitRequest
from app.services import firestore as fs
from app.services.firestore import (
    JobQueueService,
    Rc3DirectionRefused,
    Rc3RunService,
)

USER = SimpleNamespace(uid="u1")
REQUEST = Rc3DirectionJobSubmitRequest(project_id="p", run_id="r")


class _RouteQueue:
    def __init__(self, job=None, refuse=None):
        self.created = []
        self.job = job
        self.refuse = refuse

    async def create_rc3_direction_job(self, request, user_id):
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
    monkeypatch.setattr(route, "process_rc3_direction_job", t)
    return t


@pytest.mark.asyncio
async def test_submit_creates_and_queues(monkeypatch, task):
    queue = _RouteQueue()
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)

    response = await route.submit_rc3_direction_job(REQUEST, USER)

    assert response.job_id == "job-1"
    assert queue.created[0][1] == "u1"
    assert task.queued == ["job-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("reason, code", [("script_not_approved", 409), ("run_not_found", 404)])
async def test_submit_refusal_maps_to_http_and_queues_nothing(monkeypatch, task, reason, code):
    queue = _RouteQueue(refuse=Rc3DirectionRefused(reason, "nope"))
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)

    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_direction_job(REQUEST, USER)

    assert exc.value.status_code == code
    assert task.queued == []


@pytest.mark.asyncio
async def test_status_rejects_other_users_and_other_job_types(monkeypatch):
    other_user = SimpleNamespace(type=JobType.RC3_DIRECTION, user_id="someone-else")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _RouteQueue(other_user))
    with pytest.raises(HTTPException) as exc:
        await route.get_rc3_direction_job_status("j", USER)
    assert exc.value.status_code == 403

    wrong_type = SimpleNamespace(type=JobType.RC3_SCRIPT, user_id="u1")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _RouteQueue(wrong_type))
    with pytest.raises(HTTPException) as exc:
        await route.get_rc3_direction_job_status("j", USER)
    assert exc.value.status_code == 400


# --- JobQueueService.create_rc3_direction_job -------------------------------------------

SCRIPT = {
    "scenes": [
        {
            "scene_id": "SC1",
            "location_ref": "L1",
            "beats": [{"beat_id": "B1", "actor_refs": ["P1"]}],
        }
    ]
}


def _approved_run(**overrides):
    run = {
        "script": SCRIPT,
        "views": {"scriptDigest": "sd"},
        "approval": {"scriptDigest": "sd", "approvedBy": "x"},
        "model": {"provider": "gemini", "model": "m"},
    }
    return {**run, **overrides}


class _FakeRuns:
    def __init__(self, run):
        self.run = run
        self.created = []

    async def get_run(self, project_id, run_id):
        return self.run

    async def list_character_props(self, project_id):
        return [
            {
                "id": "d1",
                "name": "P1",
                "category": "character",
                "designSheetImageRef": "https://cdn/p1.png",
            }
        ]

    async def list_backgrounds(self, project_id):
        return []

    async def create_direction(self, project_id, run_id, direction_id, data):
        self.created.append((project_id, run_id, direction_id, data))


class _FakeJobRef:
    def __init__(self):
        self.docs = []

    async def set(self, doc):
        self.docs.append(doc)


def _service(monkeypatch, run):
    runs = _FakeRuns(run)
    ref = _FakeJobRef()
    service = JobQueueService.__new__(JobQueueService)  # no Firestore client needed
    service._job_ref = lambda job_id: ref
    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: runs)
    return service, runs, ref


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "run, reason",
    [
        (None, "run_not_found"),
        (_approved_run(approval=None), "script_not_approved"),
        (_approved_run(approval={"scriptDigest": "old"}), "script_not_approved"),
        (_approved_run(script=None), "script_not_approved"),
        (_approved_run(views={}), "script_not_approved"),
    ],
)
async def test_create_refuses_unapproved_or_stale_script(monkeypatch, run, reason):
    service, runs, ref = _service(monkeypatch, run)

    with pytest.raises(Rc3DirectionRefused) as exc:
        await service.create_rc3_direction_job(REQUEST, "u1")

    assert exc.value.reason == reason
    assert ref.docs == [] and runs.created == []


@pytest.mark.asyncio
async def test_create_snapshots_assets_and_missing_on_a_running_direction(monkeypatch):
    service, runs, ref = _service(monkeypatch, _approved_run())

    job = await service.create_rc3_direction_job(REQUEST, "u1")

    assert job.type == JobType.RC3_DIRECTION and job.rc3_run_id == "r"
    project_id, run_id, direction_id, data = runs.created[0]
    assert (project_id, run_id, direction_id) == ("p", "r", job.id)
    assert data["status"] == "running" and data["approval"] is None
    assert data["scriptDigest"] == "sd"
    assert data["model"] == {"provider": "gemini", "model": "m"}
    assert [a["asset_id"] for a in data["assets"]] == ["CHAR:P1"]
    assert data["missing"] == {"characters": [], "locations": ["L1"]}
    assert ref.docs[0]["rc3_run_id"] == "r"


# --- Rc3RunService -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_backend_never_writes_a_direction_approval():
    service = Rc3RunService.__new__(Rc3RunService)  # no Firestore client needed
    with pytest.raises(ValueError):
        await service.update_direction("p", "r", "d", {"approval": {"approvedBy": "x"}})
