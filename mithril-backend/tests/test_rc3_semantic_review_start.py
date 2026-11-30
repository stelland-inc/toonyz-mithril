"""#1059 step 7 - the automatic start after a script becomes ready, and the reaper."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core import credit_limit
from app.models.job import JobStatus
from app.runtime import reaper
from app.workers import tasks
from app.workers.handlers import rc3_script_generation as script_handler
from app.workers.handlers import rc3_semantic_review_generation as review
from tests import test_rc3_script_handler as script_tests
from tests.rc3_lock_fakes import LockFakes
from tests.test_rc3_script_handler import env as script_env  # noqa: F401

FIXTURE = Path(__file__).parent / "fixtures" / "rc3_script_writes_before_1059.json"


def recorded(env):
    """What the script job wrote, without the clock reading and the prompt versions (a PD edit moves those)."""
    writes = json.loads(json.dumps(env.runs.writes, ensure_ascii=False))
    for fields in writes:
        for call in fields.get("calls", []):
            call.pop("latencyMs", None)
            call.pop("promptVersion", None)
    return {"writes": writes, "statuses": [s.value for s in env.queue.statuses], "failures": env.queue.failures}


class Runs(LockFakes):
    def __init__(self):
        self._init_locks()
        self.reviews = {}

    async def create_semantic_review(self, project_id, run_id, review_id, fields):
        self.reviews[review_id] = dict(fields)

    async def update_semantic_review(self, project_id, run_id, review_id, fields):
        self.reviews[review_id].update(fields)


class Queue:
    def __init__(self, runs):
        self.runs, self.created, self.failures = runs, [], []
        self.error = None

    async def create_rc3_semantic_review_job(self, project_id, run_id, digest, user_id, trigger):
        if self.error:
            raise self.error
        job = SimpleNamespace(id=f"rev-{len(self.created) + 1}", project_id=project_id, rc3_run_id=run_id)
        self.created.append((project_id, run_id, digest, user_id, trigger))
        self.runs.reviews[job.id] = {"status": "running", "scriptDigest": digest}
        return job

    async def fail_job(self, job_id, code, message, retryable=False):
        self.failures.append((job_id, code))


@pytest.fixture
def auto(monkeypatch):
    runs = Runs()
    queue = Queue(runs)
    state = SimpleNamespace(runs=runs, queue=queue, sent=[], queue_error=None, decision=None, spend=[])

    async def kiq(job_id):
        if state.queue_error:
            raise state.queue_error
        state.sent.append(job_id)

    async def spend(user_id, estimate, exclude=None):
        state.spend.append((user_id, estimate))
        return state.decision

    settings = review.get_settings()
    monkeypatch.setattr(settings, "rc3_semantic_review_enabled", True)
    monkeypatch.setattr(settings, "credit_limit_enabled", False)
    monkeypatch.setattr(review, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(review, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(review, "spend_decision", spend)
    monkeypatch.setattr(tasks, "process_rc3_semantic_review_job", SimpleNamespace(kiq=kiq))
    state.set = lambda k, v: monkeypatch.setattr(settings, k, v)
    return state


async def _script(env, replies=None):
    return await script_tests._run(env, replies or [script_tests.story_reply(), script_tests.script_reply()])


def _script_is_ready(env, result):
    assert result["status"] == "completed" and result["run_status"] == "ready"
    assert env.runs.doc["status"] == "ready"
    assert env.queue.statuses == [JobStatus.GENERATING, JobStatus.COMPLETED] and env.queue.failures == []


@pytest.mark.asyncio
async def test_gate_off_writes_what_it_wrote_before(script_env, auto):  # noqa: F811
    auto.set("rc3_semantic_review_enabled", False)
    _script_is_ready(script_env, await _script(script_env))
    assert recorded(script_env) == json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert auto.queue.created == [] and auto.runs.locks == {} and auto.runs.reviews == {} and auto.sent == []


@pytest.mark.asyncio
async def test_gate_on_the_script_still_writes_the_same(script_env, auto):  # noqa: F811
    _script_is_ready(script_env, await _script(script_env))
    assert recorded(script_env) == json.loads(FIXTURE.read_text(encoding="utf-8"))
    digest = script_env.runs.doc["views"]["scriptDigest"]
    assert auto.queue.created == [("proj-1", "job-1", digest, "user-1", "auto")]
    assert auto.sent == ["rev-1"]
    assert next(iter(auto.runs.locks.values()))["jobId"] == "rev-1"


@pytest.mark.asyncio
async def test_a_replayed_script_job_starts_no_second_review(script_env, auto):  # noqa: F811
    await _script(script_env)
    await _script(script_env)
    assert len(auto.queue.created) == 1 and auto.sent == ["rev-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["story", "script"])
async def test_a_blocked_script_starts_none(script_env, auto, stage):  # noqa: F811
    blocked = {"status": "blocked", "payload": None, "issues": [script_tests.ISSUE]}
    replies = [blocked] if stage == "story" else [script_tests.story_reply(), blocked]
    result = await _script(script_env, replies)
    assert result["run_status"] == "blocked"
    assert auto.queue.created == [] and auto.runs.locks == {}


@pytest.mark.asyncio
async def test_a_failed_queue_marks_the_review_failed_and_leaves_the_script_ready(script_env, auto):  # noqa: F811
    auto.queue_error = RuntimeError("redis down")
    _script_is_ready(script_env, await _script(script_env))
    doc = auto.runs.reviews["rev-1"]
    assert doc["status"] == "failed" and doc["error"]["code"] == "queue_failed"
    assert auto.queue.failures == [("rev-1", "queue_failed")]  # the job holds no balance


@pytest.mark.asyncio
async def test_a_crash_while_starting_leaves_the_script_ready(script_env, auto, monkeypatch):  # noqa: F811
    auto.queue.error = RuntimeError("firestore down")
    _script_is_ready(script_env, await _script(script_env))

    async def boom(*_):
        raise RuntimeError("bug")

    monkeypatch.setattr(review, "start_automatic", boom)
    await script_handler._start_semantic_review(script_env.job, "d")


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["balance_too_low", "no_credits"])
async def test_a_low_balance_writes_not_run_and_no_job(script_env, auto, code):  # noqa: F811
    auto.set("credit_limit_enabled", True)
    auto.decision = credit_limit.SpendDecision(False, code, 0.01, 0.10)
    _script_is_ready(script_env, await _script(script_env))
    assert auto.spend == [("user-1", credit_limit.JOB_ESTIMATE_USD["rc3_semantic_review"])]
    assert auto.queue.created == [] and auto.sent == []
    (doc,) = auto.runs.reviews.values()
    assert (doc["status"], doc["refusalCode"], doc["trigger"]) == ("not_run", code, "auto")


@pytest.mark.asyncio
async def test_enough_balance_starts_the_review(script_env, auto):  # noqa: F811
    auto.set("credit_limit_enabled", True)
    auto.decision = credit_limit.SpendDecision(True, None, 5.0, 0.10)
    await _script(script_env)
    assert auto.sent == ["rev-1"]


# --- reaper -------------------------------------------------------------------------------

NOW = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
JOB = {"id": "rev-1", "type": "rc3_semantic_review", "status": "generating", "project_id": "p", "rc3_run_id": "r"}


def test_the_reaper_recovers_a_lost_review():
    assert reaper.decide({**JOB, "lease_until": (NOW - timedelta(seconds=1)).isoformat()}, NOW) == reaper.REQUEUE


@pytest.mark.asyncio
async def test_the_reaper_queues_the_review_task(auto):
    await reaper.enqueue("rc3_semantic_review", "rev-1")
    assert auto.sent == ["rev-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("status, after", [("running", "failed"), ("done", "done"), ("superseded", "superseded")])
async def test_the_reaper_fails_only_a_running_review(monkeypatch, status, after):
    doc = {"status": status}

    class Service:
        async def get_semantic_review(self, p, r, i):
            assert (p, r, i) == ("p", "r", "rev-1")
            return doc

        async def update_semantic_review(self, p, r, i, fields):
            doc.update(fields)

    monkeypatch.setattr("app.services.firestore.get_rc3_run_service", lambda: Service())
    assert (await reaper._stage_status(Service(), JOB) in reaper.FINISHED) is (status != "running")
    await reaper.fail_stage_doc(JOB, "lost")
    assert doc["status"] == after
    if after == "failed":
        assert doc["error"] == {"stage": None, "code": "lost_worker", "message": "lost"}
