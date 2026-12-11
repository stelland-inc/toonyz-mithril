"""Tests for #868 (WP2) GPU evaluator lane plumbing.

`process_gpu_eval` (handler) and `process_gpu_eval_job` (task entry point) are the two
pieces with real logic. Firestore is faked, same style as `test_judge_qa.py`; settings are
monkeypatched per test because every evaluator is default-OFF and would otherwise skip.
"""

import anyio
import pytest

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
        # Phase 0 P0-4k (SR-35): human reviews by (source job, gate); the worker never replaces a reviewed verdict.
        self.reviews: dict[tuple[str, str], dict] = {}

    async def get_human_review(self, job_id, gate):
        return self.reviews.get((job_id, gate))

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
    async def _no_reap() -> dict:
        return {"requeued": 0, "failed": 0}

    monkeypatch.setattr(gpu_poller, "_reap_once", _no_reap)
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
    async def _no_reap() -> dict:
        return {"requeued": 0, "failed": 0}

    monkeypatch.setattr(gpu_poller, "_reap_once", _no_reap)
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
    async def _no_reap() -> dict:
        return {"requeued": 0, "failed": 0}

    monkeypatch.setattr(gpu_poller, "_reap_once", _no_reap)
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
    async def _no_reap() -> dict:
        return {"requeued": 0, "failed": 0}

    monkeypatch.setattr(gpu_poller, "_reap_once", _no_reap)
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


# --- claim reaper -----------------------------------------------------------
#
# `ListQueueBroker` is BRPOP with no ack and no visibility timeout: the moment a worker
# picks a message up it is out of Redis and only in that worker's memory. A CUDA OOM, a
# deploy restart or a SIGKILL loses the message outright, and the job doc is left in
# SUBMITTED/GENERATING where `list_pending_gpu_eval_jobs` never looks. The reaper is what
# makes delivery at-least-once.


class FakeReaperService:
    """Fake standing in for the two Firestore calls `_reap_once` makes. Records the
    staleness cutoff it was handed so the caller's arithmetic is checkable."""

    def __init__(self, in_flight, actions):
        self._in_flight = in_flight
        self._actions = actions  # job_id -> "requeued" | "failed" | None
        self.reclaim_calls = []

    async def list_in_flight_gpu_eval_jobs(self, limit: int = 50):
        return self._in_flight

    async def reclaim_stale_gpu_eval_job(self, job_id, stale_before, max_attempts):
        self.reclaim_calls.append((job_id, stale_before, max_attempts))
        return self._actions.get(job_id)


def _reaper_env(monkeypatch, in_flight, actions):
    from app.workers import gpu_poller

    service = FakeReaperService(in_flight, actions)
    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service", lambda: service, raising=False
    )
    return gpu_poller, service


def test_reaper_requeues_and_fails_and_skips_live_jobs(monkeypatch):
    stranded = _gpu_eval_job(id="stranded", status=JobStatus.GENERATING)
    poisoned = _gpu_eval_job(id="poisoned", status=JobStatus.GENERATING)
    still_running = _gpu_eval_job(id="live", status=JobStatus.GENERATING)

    gpu_poller, service = _reaper_env(
        monkeypatch,
        [stranded, poisoned, still_running],
        # None is the transaction's verdict for "progressed since the candidate read" —
        # a job that is in fact still running must never be reclaimed out from under its
        # worker, because a double-run writes two verdicts to one doc.
        {"stranded": "requeued", "poisoned": "failed", "live": None},
    )

    outcomes = anyio.run(gpu_poller._reap_once)

    assert outcomes == {"requeued": 1, "failed": 1}
    assert [c[0] for c in service.reclaim_calls] == ["stranded", "poisoned", "live"]


def test_reaper_cutoff_is_now_minus_the_configured_threshold(monkeypatch):
    from datetime import datetime, timedelta, timezone

    job = _gpu_eval_job(id="j1", status=JobStatus.SUBMITTED)
    gpu_poller, service = _reaper_env(monkeypatch, [job], {"j1": "requeued"})

    settings = gpu_poller.get_settings()
    monkeypatch.setattr(settings, "gpu_eval_reclaim_after_seconds", 1800.0, raising=False)
    monkeypatch.setattr(settings, "gpu_eval_reclaim_max_attempts", 3, raising=False)

    before = datetime.now(timezone.utc)
    anyio.run(gpu_poller._reap_once)
    after = datetime.now(timezone.utc)

    _, stale_before, max_attempts = service.reclaim_calls[0]
    assert max_attempts == 3
    assert before - timedelta(seconds=1800) <= stale_before <= after - timedelta(seconds=1790)


def test_reaper_failure_does_not_stop_the_enqueue_sweep(monkeypatch, tmp_path):
    """The two passes share a try block; a reaper that throws must not cost the lane its
    ability to enqueue new work."""
    from app.workers import gpu_poller

    hb = tmp_path / "heartbeat"
    monkeypatch.setattr(gpu_poller, "HEARTBEAT_PATH", hb)

    sweeps = 0

    async def ok_sweep() -> int:
        nonlocal sweeps
        sweeps += 1
        return 0

    async def broken_reap():
        raise RuntimeError("firestore unavailable")

    monkeypatch.setattr(gpu_poller, "_poll_once", ok_sweep)
    monkeypatch.setattr(gpu_poller, "_reap_once", broken_reap)
    settings = gpu_poller.get_settings()
    monkeypatch.setattr(settings, "gpu_eval_poll_interval_seconds", 0.0, raising=False)
    monkeypatch.setattr(settings, "gpu_eval_reclaim_interval_seconds", 0.0, raising=False)

    async def run_briefly():
        with anyio.move_on_after(0.3):
            await gpu_poller.run_forever()

    anyio.run(run_briefly)

    assert sweeps > 1


def test_reaper_runs_on_the_first_pass_then_on_its_own_cadence(monkeypatch, tmp_path):
    """A restart is itself an event that strands claims, so the first pass must reap —
    but not every poll, or the reclaim threshold's minutes become Firestore reads
    every two seconds."""
    from app.workers import gpu_poller

    monkeypatch.setattr(gpu_poller, "HEARTBEAT_PATH", tmp_path / "heartbeat")

    sweeps = 0
    reaps = 0

    async def ok_sweep() -> int:
        nonlocal sweeps
        sweeps += 1
        return 0

    async def counting_reap() -> dict:
        nonlocal reaps
        reaps += 1
        return {"requeued": 0, "failed": 0}

    monkeypatch.setattr(gpu_poller, "_poll_once", ok_sweep)
    monkeypatch.setattr(gpu_poller, "_reap_once", counting_reap)
    settings = gpu_poller.get_settings()
    monkeypatch.setattr(settings, "gpu_eval_poll_interval_seconds", 0.0, raising=False)
    monkeypatch.setattr(settings, "gpu_eval_reclaim_interval_seconds", 3600.0, raising=False)

    async def run_briefly():
        with anyio.move_on_after(0.3):
            await gpu_poller.run_forever()

    anyio.run(run_briefly)

    assert sweeps > 5, "the enqueue sweep should run every interval"
    assert reaps == 1, "the reaper should not run again until its own interval elapses"


def test_last_progress_at_prefers_updated_then_submitted_then_created():
    from datetime import datetime, timezone

    from app.services.firestore import _gpu_eval_last_progress_at

    updated = "2026-09-11T12:00:00+00:00"
    submitted = "2026-09-11T11:00:00+00:00"
    created = "2026-09-11T10:00:00+00:00"

    assert _gpu_eval_last_progress_at(
        {"updated_at": updated, "submitted_at": submitted, "created_at": created}
    ) == datetime.fromisoformat(updated)
    assert _gpu_eval_last_progress_at(
        {"submitted_at": submitted, "created_at": created}
    ) == datetime.fromisoformat(submitted)
    assert _gpu_eval_last_progress_at({"created_at": created}) == datetime.fromisoformat(created)


def test_last_progress_at_treats_an_undatable_job_as_stale():
    """An in-flight doc with no usable timestamp can only have got there via a write that
    should have stamped one, so it is stale by definition rather than immortal."""
    from datetime import datetime, timezone

    from app.services.firestore import _gpu_eval_last_progress_at

    epoch = datetime.min.replace(tzinfo=timezone.utc)
    assert _gpu_eval_last_progress_at({}) == epoch
    assert _gpu_eval_last_progress_at({"updated_at": "not-a-timestamp"}) == epoch


def test_last_progress_at_assumes_utc_for_a_naive_timestamp():
    from datetime import datetime, timezone

    from app.services.firestore import _gpu_eval_last_progress_at

    naive = datetime(2026, 9, 11, 12, 0, 0)
    assert _gpu_eval_last_progress_at({"updated_at": naive}) == naive.replace(
        tzinfo=timezone.utc
    )
    assert _gpu_eval_last_progress_at({"updated_at": "2026-09-11T12:00:00"}) == naive.replace(
        tzinfo=timezone.utc
    )


# --- duplicate submits and verdict supersession -----------------------------
#
# One (source job, evaluator) pair owns exactly ONE verdict doc,
# `eval_scores/judge_{gate}`, and `judge_rollup` joins a human reviewer's decision to it
# by that same pair (`human_review/{gate}`). So a second evaluation of one pair does not
# add a data point, it replaces one — and if the first was already reviewed, the decision
# silently transfers to a verdict nobody judged. That corrupts the false-positive rate
# that is the acceptance gate for every evaluator (#870), which is why this is refused at
# submit rather than deduplicated quietly.


class FakeCreateService:
    """Covers just what `create_gpu_eval_job` needs: the duplicate lookup and the write."""

    def __init__(self, existing=()):
        self.existing = list(existing)
        self.written = []

    async def find_gpu_eval_jobs_for(self, source_job_id, evaluator):
        return [
            job
            for job in self.existing
            if job.gpu_eval_source_job_id == source_job_id
            and job.gpu_eval_evaluator == evaluator
        ]

    def _job_ref(self, job_id):
        written = self.written

        class _Ref:
            async def set(self, data):
                written.append(data)

        return _Ref()


def _create_request(**overrides):
    from app.models.job import GpuEvalJobSubmitRequest

    defaults = dict(
        project_id="proj-1",
        source_job_id="video-job-1",
        evaluator="noop",
        payload={"clip_uid": "clip-1"},
    )
    defaults.update(overrides)
    return GpuEvalJobSubmitRequest(**defaults)


def _create(service, request):
    """Call the real `create_gpu_eval_job` against the fake, unbound."""
    from app.services.firestore import JobQueueService

    return anyio.run(
        lambda: JobQueueService.create_gpu_eval_job(service, request, "user-1")
    )


def test_a_duplicate_pair_is_refused_rather_than_creating_a_second_job():
    from app.services.firestore import DuplicateGpuEvalJob

    prior = _gpu_eval_job(id="prior", status=JobStatus.COMPLETED)
    service = FakeCreateService([prior])

    with pytest.raises(DuplicateGpuEvalJob) as exc_info:
        _create(service, _create_request())

    assert service.written == [], "no second job may be written for an existing pair"
    # The caller is told which run to look at rather than having to go find it.
    assert exc_info.value.existing == [("prior", JobStatus.COMPLETED.value)]
    assert exc_info.value.evaluator == "noop"
    assert exc_info.value.source_job_id == "video-job-1"


def test_an_in_flight_duplicate_is_refused_too():
    """The common accidental double-submit is an auto-chain racing a manual trigger, so
    the guard cannot be limited to pairs that already produced a verdict."""
    from app.services.firestore import DuplicateGpuEvalJob

    service = FakeCreateService([_gpu_eval_job(id="running", status=JobStatus.GENERATING)])

    with pytest.raises(DuplicateGpuEvalJob):
        _create(service, _create_request())

    assert service.written == []


def test_a_different_evaluator_on_the_same_source_job_is_not_a_duplicate():
    """Gates are independent: each writes its own verdict doc, so several evaluators over
    one clip is the normal case, not a collision."""
    service = FakeCreateService([_gpu_eval_job(id="prior", gpu_eval_evaluator="identity")])

    job = _create(service, _create_request(evaluator="noop"))

    assert job.gpu_eval_evaluator == "noop"
    assert len(service.written) == 1


def test_the_same_evaluator_on_a_different_source_job_is_not_a_duplicate():
    service = FakeCreateService([_gpu_eval_job(id="prior", gpu_eval_source_job_id="other-video")])

    job = _create(service, _create_request(source_job_id="video-job-1"))

    assert job.gpu_eval_source_job_id == "video-job-1"
    assert len(service.written) == 1


def test_replace_existing_allows_a_deliberate_re_evaluation():
    service = FakeCreateService([_gpu_eval_job(id="prior", status=JobStatus.COMPLETED)])

    job = _create(service, _create_request(replace_existing=True))

    assert len(service.written) == 1
    assert job.status == JobStatus.PENDING


def test_first_submit_for_a_pair_is_created_normally():
    service = FakeCreateService([])

    job = _create(service, _create_request())

    assert len(service.written) == 1
    assert job.type == JobType.GPU_EVAL
    assert job.gpu_eval_evaluator == "noop"


# --- write_judge_verdict: an overwrite must not destroy evidence -------------


class FakeVerdictDoc:
    def __init__(self, data=None):
        self.exists = data is not None
        self._data = data

    def to_dict(self):
        return self._data


class FakeEvalCollection:
    """Minimal stand-in for the `eval_scores` subcollection."""

    def __init__(self, existing_verdict=None, archives=0):
        self.existing_verdict = existing_verdict
        self.archives = archives
        self.writes = {}

    def document(self, doc_id):
        col = self

        class _Ref:
            async def get(self):
                if doc_id in col.writes:
                    return FakeVerdictDoc(col.writes[doc_id])
                if doc_id.startswith("judge_"):
                    return FakeVerdictDoc(col.existing_verdict)
                return FakeVerdictDoc(None)

            async def set(self, data, **kwargs):
                col.writes[doc_id] = data

        return _Ref()

    def where(self, *args, **kwargs):
        col = self

        class _Query:
            async def get(self):
                return [object()] * col.archives

        return _Query()


class FakeVerdictService:
    def __init__(self, collection, human_review=None):
        self.collection = collection
        self.human_review = human_review

    def _job_ref(self, job_id):
        col = self.collection

        class _Ref:
            def collection(self, name):
                assert name == "eval_scores"
                return col

        return _Ref()

    async def get_human_review(self, job_id, gate):
        return self.human_review

    async def _archive_superseded_verdict(self, job_id, gate, previous):
        # Delegate to the real implementation — the archive behaviour IS what these tests
        # are about, so it must not be faked out.
        from app.services.firestore import JobQueueService

        return await JobQueueService._archive_superseded_verdict(self, job_id, gate, previous)


def _write_verdict(service, job_id, gate, verdict_doc):
    from app.services.firestore import JobQueueService

    return anyio.run(
        lambda: JobQueueService.write_judge_verdict(service, job_id, gate, verdict_doc)
    )


def test_a_first_verdict_is_written_with_no_archive():
    col = FakeEvalCollection(existing_verdict=None)
    _write_verdict(FakeVerdictService(col), "job-1", "noop", {"verdict": "pass"})

    assert col.writes == {"judge_noop": {"verdict": "pass"}}


def test_an_overwritten_verdict_is_archived_under_a_non_rollup_doc_id():
    """`aggregate_judge_reports` only reads docs whose id starts with `judge_`, so the
    archive must not — otherwise preserving evidence would double-count the sample."""
    col = FakeEvalCollection(existing_verdict={"verdict": "fail", "reason": "original"})
    _write_verdict(FakeVerdictService(col), "job-1", "noop", {"verdict": "pass"})

    assert col.writes["judge_noop"] == {"verdict": "pass"}

    archive_ids = [k for k in col.writes if k != "judge_noop"]
    assert archive_ids == ["superseded_noop_1"]
    assert not archive_ids[0].startswith("judge_")

    archived = col.writes["superseded_noop_1"]
    assert archived["verdict"] == "fail"
    assert archived["reason"] == "original"
    assert archived["superseded_gate"] == "noop"
    assert archived["superseded_after_human_review"] is False


def test_overwriting_a_reviewed_verdict_is_recorded_as_a_field_not_just_a_log():
    """The corruption this flags is silent by nature, so it has to be queryable after the
    fact: a human decision that now describes a verdict which no longer exists."""
    col = FakeEvalCollection(existing_verdict={"verdict": "fail"})
    service = FakeVerdictService(col, human_review={"decision": "released"})

    _write_verdict(service, "job-1", "noop", {"verdict": "pass"})

    assert col.writes["superseded_noop_1"]["superseded_after_human_review"] is True


def test_successive_archives_do_not_collide():
    col = FakeEvalCollection(existing_verdict={"verdict": "fail"}, archives=2)
    _write_verdict(FakeVerdictService(col), "job-1", "noop", {"verdict": "pass"})

    assert "superseded_noop_3" in col.writes


def test_an_archive_failure_does_not_block_the_new_verdict():
    """Losing an archive copy is bad; refusing to record the current evaluation because
    the archive failed would be worse, and the lane is warn-only throughout."""

    class ExplodingCollection(FakeEvalCollection):
        def document(self, doc_id):
            if doc_id.startswith("superseded_"):
                class _Ref:
                    async def get(self):
                        return FakeVerdictDoc(None)

                    async def set(self, data, **kwargs):
                        raise RuntimeError("firestore write failed")

                return _Ref()
            return super().document(doc_id)

    col = ExplodingCollection(existing_verdict={"verdict": "fail"})
    _write_verdict(FakeVerdictService(col), "job-1", "noop", {"verdict": "pass"})

    assert col.writes["judge_noop"] == {"verdict": "pass"}
