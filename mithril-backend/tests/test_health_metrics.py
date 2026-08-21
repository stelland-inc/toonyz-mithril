"""#784: terminal-write health metrics.

Covers the acceptance bar directly: a completed job and a failed job each
increment the expected counters, durations are recorded and distinguishable,
and no Firestore read is added on the terminal path.
"""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from app.models.job import JobStatus, JobType
from app.observability import bind_job_context, current_job_context, job_context_var
from app.services import health_metrics
from app.services.firestore import JobQueueService


@pytest.fixture(autouse=True)
def _reset_job_context():
    token = job_context_var.set(None)
    yield
    job_context_var.reset(token)


def test_bind_job_context_populates_context_var(sample_job_document):
    sample_job_document.type = JobType.IMAGE
    bind_job_context(sample_job_document)

    ctx = current_job_context()
    assert ctx is not None
    assert ctx["job_type"] == "image"
    assert ctx["provider_id"] == sample_job_document.provider_id
    assert ctx["queue_wait_seconds"] is not None
    assert ctx["processing_start_monotonic"] is not None


@pytest.mark.asyncio
async def test_update_job_status_terminal_emits_metrics_without_firestore_read(
    sample_job_document,
):
    sample_job_document.type = JobType.IMAGE
    bind_job_context(sample_job_document)

    service = JobQueueService.__new__(JobQueueService)
    service.update_job = AsyncMock()

    recorded = {}

    async def fake_record_terminal_job(**kwargs):
        recorded.update(kwargs)

    with patch.object(health_metrics, "record_terminal_job", side_effect=fake_record_terminal_job):
        await service.update_job_status(
            sample_job_document.id, JobStatus.FAILED, error_code="provider_error"
        )
        await asyncio.sleep(0)  # let the fire-and-forget task run

    service.update_job.assert_awaited_once()  # the only write — no extra Firestore read
    assert recorded["job_type"] == "image"
    assert recorded["status"] == "failed"
    assert recorded["error_code"] == "provider_error"
    assert recorded["queue_wait_seconds"] is not None
    assert recorded["processing_seconds"] is not None


@pytest.mark.asyncio
async def test_completed_and_failed_jobs_distinguish_durations():
    calls = []

    async def fake_pipeline_execute(self):
        calls.append(dict(self._ops))

    class FakePipeline:
        def __init__(self):
            self._ops: dict = {}

        def hincrby(self, key, field, amount):
            self._ops.setdefault("hincrby", []).append((key, field, amount))
            return self

        def expire(self, key, seconds):
            self._ops.setdefault("expire", []).append((key, seconds))
            return self

        def lpush(self, key, value):
            self._ops.setdefault("lpush", []).append((key, value))
            return self

        def ltrim(self, key, lo, hi):
            self._ops.setdefault("ltrim", []).append((key, lo, hi))
            return self

        async def execute(self):
            calls.append(self._ops)

    class FakeRedis:
        def pipeline(self, transaction=False):
            return FakePipeline()

    with patch.object(health_metrics, "_get_redis", return_value=FakeRedis()):
        await health_metrics.record_terminal_job(
            job_type="video",
            status="completed",
            error_code=None,
            queue_wait_seconds=1.5,
            processing_seconds=10.0,
        )
        await health_metrics.record_terminal_job(
            job_type="video",
            status="failed",
            error_code="timeout",
            queue_wait_seconds=2.5,
            processing_seconds=20.0,
        )

    completed_call, failed_call = calls
    bucket = health_metrics._hour_bucket()
    assert completed_call["hincrby"] == [
        (f"mithril:health:{bucket}:status_count", "video:completed", 1)
    ]
    assert any(field == "video:failed" for _key, field, _amt in failed_call["hincrby"])
    assert any(field == "video:timeout" for _key, field, _amt in failed_call["hincrby"])

    completed_durations = [v for _k, v in completed_call["lpush"]]
    failed_durations = [v for _k, v in failed_call["lpush"]]
    assert 1.5 in completed_durations and 10.0 in completed_durations
    assert 2.5 in failed_durations and 20.0 in failed_durations
    assert completed_durations != failed_durations
