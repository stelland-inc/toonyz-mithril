"""Tests for #868 (WP2) GPU evaluator lane plumbing.

`process_gpu_eval` (handler) and `process_gpu_eval_job` (task entry point) are the two
pieces with real logic. Firestore is faked, same style as `test_judge_qa.py`; settings are
monkeypatched per test because every evaluator is default-OFF and would otherwise skip.
"""

import anyio

from app.models.job import ErrorCode, JobDocument, JobStatus, JobType
from app.workers.gpu_tasks import process_gpu_eval_job
from app.workers.handlers.gpu_eval_generation import process_gpu_eval


def _gpu_eval_job(**overrides) -> JobDocument:
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    defaults = dict(
        id="gpu-eval-job-1",
        type=JobType.GPU_EVAL,
        project_id="proj-1",
        scene_index=0,
        clip_index=0,
        provider_id="",
        prompt="",
        aspect_ratio="",
        status=JobStatus.PENDING,
        created_at=now,
        updated_at=now,
        user_id="user-1",
        gpu_eval_source_job_id="video-job-1",
        gpu_eval_evaluator="noop",
        gpu_eval_payload={"clip_uid": "clip-1"},
    )
    defaults.update(overrides)
    return JobDocument(**defaults)


def _enable(monkeypatch, evaluator="noop", sample_rate=1.0):
    """Turn one evaluator's gate on. Default OFF is the shipped state (#870), so every
    test that expects a verdict has to opt in explicitly — which is the point."""
    from app.workers.handlers import gpu_eval_generation

    monkeypatch.setattr(
        gpu_eval_generation, "resolve_gate", lambda name: (name == evaluator, sample_rate)
    )


class FakeService:
    def __init__(self, job: JobDocument):
        self.job = job
        self.status_updates: list[tuple[str, JobStatus, dict]] = []
        self.verdicts: dict[str, dict] = {}

    async def get_job(self, job_id):
        return self.job if job_id == self.job.id else None

    async def update_job_status(self, job_id, status, **kwargs):
        self.status_updates.append((job_id, status, kwargs))
        self.job.status = status

    async def write_judge_verdict(self, job_id, gate, verdict_doc):
        self.verdicts[(job_id, gate)] = verdict_doc

    async def update_gpu_eval_job(self, job_id, status, verdict=None, error=None):
        # Mirrors JobQueueService.update_gpu_eval_job, error_code included: the status
        # route only builds a JobError when error_code is set.
        kwargs = {}
        if verdict is not None:
            kwargs["gpu_eval_verdict"] = verdict
        if error is not None:
            kwargs["error_message"] = error
            kwargs["error_code"] = ErrorCode.INTERNAL_ERROR.value
            kwargs["error_retryable"] = False
        await self.update_job_status(job_id, status, **kwargs)


def test_noop_evaluator_writes_not_applicable_verdict_to_source_job(monkeypatch):
    job = _gpu_eval_job()
    fake = FakeService(job)
    _enable(monkeypatch)
    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: fake)

    result = anyio.run(process_gpu_eval, job.id)

    assert result["evaluator"] == "noop"
    assert result["source_job_id"] == "video-job-1"
    assert result["verdict"]["verdict"] == "not_applicable"

    verdict_doc = fake.verdicts[("video-job-1", "noop")]
    assert verdict_doc["verdict"] == "not_applicable"
    assert verdict_doc["gate"] == "noop"
    assert verdict_doc["gpu_eval_job_id"] == job.id

    statuses = [status for (_, status, _) in fake.status_updates]
    assert statuses == [JobStatus.GENERATING, JobStatus.COMPLETED]


def test_unknown_evaluator_raises(monkeypatch):
    job = _gpu_eval_job(gpu_eval_evaluator="not_a_real_evaluator")
    fake = FakeService(job)
    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: fake)

    raised = False
    try:
        anyio.run(process_gpu_eval, job.id)
    except ValueError:
        raised = True
    assert raised


def test_missing_job_raises(monkeypatch):
    job = _gpu_eval_job()
    fake = FakeService(job)
    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: fake)

    raised = False
    try:
        anyio.run(process_gpu_eval, "does-not-exist")
    except ValueError:
        raised = True
    assert raised


def test_wrong_job_type_raises(monkeypatch):
    job = _gpu_eval_job(type=JobType.VIDEO)
    fake = FakeService(job)
    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: fake)

    raised = False
    try:
        anyio.run(process_gpu_eval, job.id)
    except ValueError:
        raised = True
    assert raised


def test_task_swallows_handler_failure_and_marks_job_failed(monkeypatch):
    """The task entry point must never re-raise — a GPU evaluator crash must never DLQ
    or affect the parent job it evaluates (#868 scope constraint)."""
    job = _gpu_eval_job(gpu_eval_evaluator="not_a_real_evaluator")
    fake = FakeService(job)
    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: fake)

    result = anyio.run(process_gpu_eval_job, job.id)

    assert result["status"] == "gpu_eval_error"
    assert "not_a_real_evaluator" in result["error"]

    statuses = [status for (_, status, _) in fake.status_updates]
    assert statuses == [JobStatus.FAILED]


def test_task_never_raises_even_when_failure_write_also_fails(monkeypatch):
    job = _gpu_eval_job(gpu_eval_evaluator="not_a_real_evaluator")

    class ExplodingFakeService(FakeService):
        async def update_gpu_eval_job(self, job_id, status, verdict=None, error=None):
            raise RuntimeError("firestore unavailable")

    fake = ExplodingFakeService(job)
    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: fake)

    # Must not raise even though writing the failure status also fails.
    result = anyio.run(process_gpu_eval_job, job.id)
    assert result["status"] == "gpu_eval_error"


def test_evaluator_is_off_by_default(monkeypatch):
    """Shipped state. An evaluator with no config flags, or flags set False, writes
    nothing to the source job — #870 keeps every gate warn-only and opt-in."""
    job = _gpu_eval_job()
    fake = FakeService(job)
    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: fake)

    result = anyio.run(process_gpu_eval, job.id)

    assert result["skipped"] == "disabled"
    assert fake.verdicts == {}
    statuses = [status for (_, status, _) in fake.status_updates]
    assert statuses == [JobStatus.COMPLETED]


def test_unsampled_source_job_writes_no_verdict(monkeypatch):
    """Sampling keys on the evaluated job, so a source job is consistently in or out
    across gates. A skip must not reach eval_scores — it would dilute the fire rate
    judge_rollup measures."""
    job = _gpu_eval_job()
    fake = FakeService(job)
    _enable(monkeypatch, sample_rate=0.0)
    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: fake)

    result = anyio.run(process_gpu_eval, job.id)

    assert result["skipped"] == "not_sampled"
    assert fake.verdicts == {}


def test_sampling_is_keyed_on_the_source_job_not_this_one(monkeypatch):
    """Two gpu_eval jobs over the same source job must sample identically."""
    from app.core.judge_sampling import should_sample
    from app.workers.handlers import gpu_eval_generation

    seen = []
    monkeypatch.setattr(
        gpu_eval_generation,
        "should_sample",
        lambda job_id, rate: seen.append(job_id) or should_sample(job_id, rate),
    )
    _enable(monkeypatch, sample_rate=0.5)

    for job_id in ("gpu-eval-job-1", "gpu-eval-job-2"):
        job = _gpu_eval_job(id=job_id)
        fake = FakeService(job)
        monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda f=fake: f)
        anyio.run(process_gpu_eval, job_id)

    assert seen == ["video-job-1", "video-job-1"]


def test_cancellation_before_dispatch_writes_no_verdict(monkeypatch):
    job = _gpu_eval_job(cancellation_requested=True)
    fake = FakeService(job)
    _enable(monkeypatch)
    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: fake)

    result = anyio.run(process_gpu_eval, job.id)

    assert result["status"] == "cancelled"
    assert fake.verdicts == {}
    statuses = [status for (_, status, _) in fake.status_updates]
    assert statuses == [JobStatus.CANCELLED]


def test_cancellation_during_dispatch_discards_the_verdict(monkeypatch):
    """A cancel landing mid-run must not write the verdict it raced. Matters for WP5,
    where self-consistency voting is the long pole."""
    job = _gpu_eval_job()
    fake = FakeService(job)
    _enable(monkeypatch)
    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: fake)

    from app.workers.handlers import gpu_eval_generation

    async def _cancel_midway(payload):
        job.cancellation_requested = True
        return await gpu_eval_generation._noop_evaluator(payload)

    monkeypatch.setitem(gpu_eval_generation.EVALUATORS, "noop", _cancel_midway)

    result = anyio.run(process_gpu_eval, job.id)

    assert result["status"] == "cancelled"
    assert fake.verdicts == {}
    statuses = [status for (_, status, _) in fake.status_updates]
    assert statuses == [JobStatus.GENERATING, JobStatus.CANCELLED]


def test_failed_job_records_an_error_code_so_the_api_can_report_it(monkeypatch):
    """The status route builds its JobError only `if job.error_code` — a message on its
    own leaves the API reporting FAILED with error: null."""
    job = _gpu_eval_job(gpu_eval_evaluator="not_a_real_evaluator")
    fake = FakeService(job)
    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: fake)

    anyio.run(process_gpu_eval_job, job.id)

    (_, status, kwargs) = fake.status_updates[-1]
    assert status == JobStatus.FAILED
    assert kwargs["error_code"] == ErrorCode.INTERNAL_ERROR.value
    assert "not_a_real_evaluator" in kwargs["error_message"]


# --- queue residency (#868 amendment) -------------------------------------


def test_noop_resolves_to_vlm_queue():
    from app.workers.handlers.gpu_eval_generation import resolve_gpu_task, resolve_queue_residency

    assert resolve_queue_residency("noop") == "vlm"
    assert resolve_gpu_task("noop").broker.queue_name == "mithril_eval_gpu"


def test_unknown_evaluator_defaults_to_vlm_queue():
    """A residency-map miss must degrade to 'runs on the busier queue', not 'never
    runs' — see the comment on EVALUATOR_QUEUE."""
    from app.workers.handlers.gpu_eval_generation import resolve_gpu_task, resolve_queue_residency

    assert resolve_queue_residency("not_a_real_evaluator") == "vlm"
    assert resolve_gpu_task("not_a_real_evaluator").broker.queue_name == "mithril_eval_gpu"


def test_light_residency_resolves_to_light_queue(monkeypatch):
    from app.workers.handlers import gpu_eval_generation

    monkeypatch.setitem(gpu_eval_generation.EVALUATOR_QUEUE, "some_identity_check", "light")

    assert gpu_eval_generation.resolve_queue_residency("some_identity_check") == "light"
    task = gpu_eval_generation.resolve_gpu_task("some_identity_check")
    assert task.broker.queue_name == "mithril_eval_gpu_light"


# --- gpu_poller (#868 amendment) -------------------------------------------


class FakePollerService:
    """Minimal fake covering only what gpu_poller touches: listing PENDING gpu_eval
    jobs and claiming them one at a time (Firestore transaction, in real code)."""

    def __init__(self, jobs: list[JobDocument], claim_results: dict[str, bool] | None = None):
        self._jobs = jobs
        self._claim_results = claim_results or {}
        self.claimed: list[str] = []

    async def list_pending_gpu_eval_jobs(self, limit: int = 50):
        return list(self._jobs)

    async def claim_gpu_eval_job(self, job_id: str) -> bool:
        self.claimed.append(job_id)
        return self._claim_results.get(job_id, True)


def test_poller_enqueues_each_claimed_job_onto_its_residency_queue(monkeypatch):
    from app.workers import gpu_poller

    jobs = [
        _gpu_eval_job(id="g1", gpu_eval_evaluator="noop"),
        _gpu_eval_job(id="g2", gpu_eval_evaluator="noop"),
    ]
    fake = FakePollerService(jobs)
    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: fake)

    kicked: list[str] = []

    async def _fake_kiq(self, job_id):
        kicked.append(job_id)

    monkeypatch.setattr("taskiq.decor.AsyncTaskiqDecoratedTask.kiq", _fake_kiq)

    claimed_count = anyio.run(gpu_poller._poll_once)

    assert claimed_count == 2
    assert fake.claimed == ["g1", "g2"]
    assert kicked == ["g1", "g2"]


def test_poller_skips_jobs_another_replica_already_claimed(monkeypatch):
    """`claim_gpu_eval_job` returning False (lost the transaction race) must skip
    enqueueing — that's the whole point of claiming before kiq."""
    from app.workers import gpu_poller

    jobs = [_gpu_eval_job(id="g1", gpu_eval_evaluator="noop")]
    fake = FakePollerService(jobs, claim_results={"g1": False})
    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: fake)

    kicked: list[str] = []

    async def _fake_kiq(self, job_id):
        kicked.append(job_id)

    monkeypatch.setattr("taskiq.decor.AsyncTaskiqDecoratedTask.kiq", _fake_kiq)

    claimed_count = anyio.run(gpu_poller._poll_once)

    assert claimed_count == 0
    assert kicked == []


# --- poller liveness (always-on box hardening) ------------------------------
#
# The box runs for the whole lease without a stop/start cycle, so the poller failure that
# actually ends the run is not a crash — `restart: unless-stopped` covers that — but a
# HANG: one awaited Firestore read that never returns wedges the single-task loop, nothing
# is ever enqueued again, and all four GPUs idle at full burn. Nothing alarms, because the
# whole lane is warn-only and "no verdicts" reads identically to "gate is off".


def test_a_hung_sweep_is_abandoned_and_the_loop_survives(monkeypatch):
    """A sweep that never returns must not wedge `run_forever` forever."""
    from app.workers import gpu_poller

    sweeps = 0

    async def never_returns() -> int:
        nonlocal sweeps
        sweeps += 1
        await anyio.sleep_forever()
        return 0  # pragma: no cover

    monkeypatch.setattr(gpu_poller, "_poll_once", never_returns)

    settings = gpu_poller.get_settings()
    monkeypatch.setattr(settings, "gpu_eval_poll_sweep_timeout_seconds", 0.05, raising=False)
    monkeypatch.setattr(settings, "gpu_eval_poll_interval_seconds", 0.0, raising=False)

    async def run_a_few_sweeps():
        with anyio.move_on_after(1.0):
            await gpu_poller.run_forever()

    anyio.run(run_a_few_sweeps)

    # More than one sweep proves the timeout released the loop rather than blocking in the
    # first hung call for the whole window.
    assert sweeps > 1


def test_a_hung_sweep_leaves_the_heartbeat_stale(monkeypatch, tmp_path):
    """The healthcheck must be able to tell a wedged poller from a working one — a
    restart policy cannot, because the process is still alive."""
    from app.workers import gpu_poller

    hb = tmp_path / "heartbeat"
    monkeypatch.setattr(gpu_poller, "HEARTBEAT_PATH", hb)

    async def never_returns() -> int:
        await anyio.sleep_forever()
        return 0  # pragma: no cover

    monkeypatch.setattr(gpu_poller, "_poll_once", never_returns)
    settings = gpu_poller.get_settings()
    monkeypatch.setattr(settings, "gpu_eval_poll_sweep_timeout_seconds", 0.05, raising=False)
    monkeypatch.setattr(settings, "gpu_eval_poll_interval_seconds", 0.0, raising=False)

    async def run_briefly():
        with anyio.move_on_after(0.5):
            await gpu_poller.run_forever()

    anyio.run(run_briefly)

    assert not hb.exists()
    assert gpu_poller.heartbeat_age_seconds() is None


def test_a_failing_sweep_leaves_the_heartbeat_stale(monkeypatch, tmp_path):
    """Same for a sweep that raises every time (a revoked credential, say) — it is
    already logged, but the heartbeat is what a watcher can act on."""
    from app.workers import gpu_poller

    hb = tmp_path / "heartbeat"
    monkeypatch.setattr(gpu_poller, "HEARTBEAT_PATH", hb)

    async def always_raises() -> int:
        raise RuntimeError("firestore credential revoked")

    monkeypatch.setattr(gpu_poller, "_poll_once", always_raises)
    settings = gpu_poller.get_settings()
    monkeypatch.setattr(settings, "gpu_eval_poll_interval_seconds", 0.0, raising=False)

    async def run_briefly():
        with anyio.move_on_after(0.3):
            await gpu_poller.run_forever()

    anyio.run(run_briefly)

    assert not hb.exists()


def test_a_successful_sweep_refreshes_the_heartbeat(monkeypatch, tmp_path):
    from app.workers import gpu_poller

    hb = tmp_path / "heartbeat"
    monkeypatch.setattr(gpu_poller, "HEARTBEAT_PATH", hb)

    async def ok() -> int:
        return 0

    monkeypatch.setattr(gpu_poller, "_poll_once", ok)
    settings = gpu_poller.get_settings()
    monkeypatch.setattr(settings, "gpu_eval_poll_interval_seconds", 0.0, raising=False)

    async def run_briefly():
        with anyio.move_on_after(0.2):
            await gpu_poller.run_forever()

    anyio.run(run_briefly)

    assert hb.exists()
    age = gpu_poller.heartbeat_age_seconds()
    assert age is not None and age < 5.0


def test_heartbeat_write_failure_does_not_kill_the_poller(monkeypatch, tmp_path):
    """A poller that dies because it could not write its own liveness file is a worse
    outcome than an unreadable healthcheck."""
    from app.workers import gpu_poller

    # A path whose parent does not exist — write_text raises.
    monkeypatch.setattr(gpu_poller, "HEARTBEAT_PATH", tmp_path / "nope" / "heartbeat")

    gpu_poller._touch_heartbeat()  # must not raise

    assert gpu_poller.heartbeat_age_seconds() is None


def test_health_exit_code_reports_missing_fresh_and_stale(monkeypatch, tmp_path):
    import time

    from app.workers import gpu_poller

    hb = tmp_path / "heartbeat"
    monkeypatch.setattr(gpu_poller, "HEARTBEAT_PATH", hb)
    settings = gpu_poller.get_settings()
    monkeypatch.setattr(settings, "gpu_eval_poll_heartbeat_max_age_seconds", 300.0, raising=False)

    assert gpu_poller._health_exit_code() == 1  # no heartbeat yet

    hb.write_text(str(time.time()))
    assert gpu_poller._health_exit_code() == 0

    hb.write_text(str(time.time() - 400))
    assert gpu_poller._health_exit_code() == 1

    hb.write_text("not-a-number")
    assert gpu_poller._health_exit_code() == 1
