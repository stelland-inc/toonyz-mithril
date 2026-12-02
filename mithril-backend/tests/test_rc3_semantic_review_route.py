"""#1059 step 6 - submit and status."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_approvals
from app.api.routes import rc3_semantic_review_jobs as route
from app.core import rc3_semantic_review as core
from app.models.job import JobStatus, JobType, Rc3SemanticReviewJobSubmitRequest
from app.services.firestore import Rc3SemanticReviewRefused

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

USER = SimpleNamespace(uid="u1")
REQUEST = Rc3SemanticReviewJobSubmitRequest(project_id="p", run_id="r", script_digest="d1")


@pytest.fixture
def env(monkeypatch):
    state = SimpleNamespace(created=[], queued=[], refused=None, job=None, spend=[])

    class Queue:
        async def create_rc3_semantic_review_job(self, *args):
            if state.refused:
                raise Rc3SemanticReviewRefused(state.refused, core.MESSAGES[state.refused])
            state.created.append(args)
            return SimpleNamespace(id=f"rev-{len(state.created)}", status=JobStatus.PENDING, created_at=datetime.now(UTC))

        async def get_job(self, job_id):
            return state.job

    async def enqueue(job):
        state.queued.append(job.id)

    async def spend(user_id, job_type):
        state.spend.append((user_id, job_type))

    monkeypatch.setattr(route, "get_job_queue_service", lambda: Queue())
    monkeypatch.setattr(route, "enqueue", enqueue)
    monkeypatch.setattr(route, "enforce_spend", spend)
    monkeypatch.setattr(route.get_settings(), "rc3_semantic_review_enabled", True)
    state.monkeypatch = monkeypatch
    return state


@pytest.mark.asyncio
async def test_any_user_may_start_a_review_and_pays_for_it(env):
    response = await route.submit_rc3_semantic_review_job(REQUEST, USER)
    assert response.job_id == "rev-1" and env.queued == ["rev-1"]
    assert env.created == [("p", "r", "d1", "u1", "manual")]
    assert env.spend == [("u1", "rc3_semantic_review")]


@pytest.mark.asyncio
async def test_a_finished_review_may_be_started_again(env):
    await route.submit_rc3_semantic_review_job(REQUEST, USER)
    await route.submit_rc3_semantic_review_job(REQUEST, USER)
    assert env.queued == ["rev-1", "rev-2"]


@pytest.mark.asyncio
async def test_gate_off_is_404_and_checks_nothing(env):
    env.monkeypatch.setattr(route.get_settings(), "rc3_semantic_review_enabled", False)
    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_semantic_review_job(REQUEST, USER)
    assert exc.value.status_code == 404
    assert env.spend == [] and env.created == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason, code",
    [("run_not_found", 404), ("run_not_ready", 409), ("script_changed", 409), ("review_running", 409)],
)
async def test_refusals(env, reason, code):
    env.refused = reason
    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_semantic_review_job(REQUEST, USER)
    assert exc.value.status_code == code and exc.value.detail["code"] == reason
    assert env.queued == []


@pytest.mark.asyncio
async def test_a_low_balance_creates_nothing(env):
    async def refuse(user_id, job_type):
        raise HTTPException(status_code=402, detail={"code": "balance_too_low"})

    env.monkeypatch.setattr(route, "enforce_spend", refuse)
    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_semantic_review_job(REQUEST, USER)
    assert exc.value.status_code == 402 and env.created == []


def _job(**extra):
    now = datetime.now(UTC)
    return SimpleNamespace(**{
        "id": "rev-1", "type": JobType.RC3_SEMANTIC_REVIEW, "user_id": "u1", "status": JobStatus.FAILED,
        "progress": 0.0, "rc3_run_id": "r", "error_code": "provider_error", "error_message": "m",
        "error_retryable": False, "created_at": now, "updated_at": now, "completed_at": now, **extra,
    })


@pytest.mark.asyncio
async def test_status_reports_the_job_to_its_own_user(env):
    env.job = _job()
    response = await route.get_rc3_semantic_review_job_status("rev-1", USER)
    assert response.run_id == "r" and response.error.code == "provider_error"


@pytest.mark.asyncio
@pytest.mark.parametrize("job, code", [(None, 404), (_job(type=JobType.RC3_SCRIPT), 400), (_job(user_id="u2"), 403)])
async def test_status_refusals(env, job, code):
    env.job = job
    with pytest.raises(HTTPException) as exc:
        await route.get_rc3_semantic_review_job_status("rev-1", USER)
    assert exc.value.status_code == code


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_the_config_says_whether_the_gate_is_on(env, on):
    env.monkeypatch.setattr(route.get_settings(), "rc3_semantic_review_enabled", on)
    assert (await rc3_approvals.rc3_config(USER))["semanticReview"] is on
