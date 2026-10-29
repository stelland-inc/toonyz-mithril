"""#980 step 6 — RC3 script route and run service guards."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_script_jobs as route
from app.models.job import JobStatus, JobType, Rc3ScriptJobSubmitRequest
from app.services.firestore import Rc3RunService

USER = SimpleNamespace(uid="u1")


def _request(**overrides):
    return Rc3ScriptJobSubmitRequest(
        project_id="p", text="본문", brief={"package_version": "RC3"}, **overrides
    )


class _Queue:
    def __init__(self, job=None):
        self.created = []
        self.job = job

    async def create_rc3_script_job(self, request, user_id):
        self.created.append((request, user_id))
        return SimpleNamespace(
            id="job-1", status=JobStatus.PENDING, created_at=datetime.now(timezone.utc)
        )

    async def get_job(self, job_id):
        return self.job


class _Task:
    def __init__(self):
        self.queued = []

    async def kiq(self, job_id):
        self.queued.append(job_id)


@pytest.fixture
def queue(monkeypatch):
    q = _Queue()
    task = _Task()
    monkeypatch.setattr(route, "get_job_queue_service", lambda: q)
    monkeypatch.setattr(route, "process_rc3_script_job", task)
    q.task = task
    return q


@pytest.mark.asyncio
async def test_submit_creates_and_queues(queue):
    response = await route.submit_rc3_script_job(_request(), USER)

    assert response.job_id == "job-1"
    assert queue.created[0][1] == "u1"
    assert queue.task.queued == ["job-1"]


@pytest.mark.asyncio
async def test_submit_refuses_openai_and_empty_text(queue):
    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_script_job(_request(llm_provider="openai"), USER)
    assert exc.value.status_code == 400

    empty = Rc3ScriptJobSubmitRequest(project_id="p", text="  \n", brief={})
    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_script_job(empty, USER)
    assert exc.value.status_code == 400
    assert queue.created == [] and queue.task.queued == []


@pytest.mark.asyncio
async def test_status_rejects_other_users_and_other_job_types(monkeypatch):
    other_user = SimpleNamespace(type=JobType.RC3_SCRIPT, user_id="someone-else")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _Queue(other_user))
    with pytest.raises(HTTPException) as exc:
        await route.get_rc3_script_job_status("j", USER)
    assert exc.value.status_code == 403

    wrong_type = SimpleNamespace(type=JobType.STORY_ADAPTATION, user_id="u1")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _Queue(wrong_type))
    with pytest.raises(HTTPException) as exc:
        await route.get_rc3_script_job_status("j", USER)
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_backend_never_writes_approval():
    service = Rc3RunService.__new__(Rc3RunService)  # no Firestore client needed
    with pytest.raises(ValueError):
        await service.update_run("p", "r", {"approval": {"approvedBy": "x"}})
