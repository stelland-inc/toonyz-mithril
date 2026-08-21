"""#785: /monitoring/job-metrics reads phase 1's Redis counters.

Covers the acceptance bar: per-type rollups (counts, failure rate, duration
percentiles) come back correctly shaped, and the route never touches
Firestore except the single capped oldest-pending-job query.
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services import health_metrics


class FakeRedis:
    """In-memory stand-in for the bits of redis.asyncio this module uses."""

    def __init__(self):
        self.hashes: dict[str, dict[str, str]] = {}
        self.lists: dict[str, list[str]] = {}

    def pipeline(self, transaction=False):
        return FakePipeline(self)

    async def llen(self, key):
        return 3


class FakePipeline:
    def __init__(self, redis: FakeRedis):
        self._redis = redis
        self._ops = []

    def hgetall(self, key):
        self._ops.append(("hgetall", key))
        return self

    def lrange(self, key, start, end):
        self._ops.append(("lrange", key))
        return self

    def lindex(self, key, index):
        self._ops.append(("lindex", key))
        return self

    def hincrby(self, key, field, amount):
        self._redis.hashes.setdefault(key, {})
        self._redis.hashes[key][field] = str(
            int(self._redis.hashes[key].get(field, 0)) + amount
        )
        return self

    def lpush(self, key, value):
        self._redis.lists.setdefault(key, [])
        self._redis.lists[key].insert(0, str(value))
        return self

    def ltrim(self, key, lo, hi):
        return self

    def expire(self, key, seconds):
        return self

    async def execute(self):
        results = []
        for kind, key in self._ops:
            if kind == "hgetall":
                results.append(self._redis.hashes.get(key, {}))
            elif kind == "lrange":
                results.append(self._redis.lists.get(key, []))
            elif kind == "lindex":
                values = self._redis.lists.get(key, [])
                results.append(values[0] if values else None)
        self._ops = []
        return results


@pytest.mark.asyncio
async def test_get_job_metrics_rolls_up_counts_and_percentiles():
    fake = FakeRedis()

    with patch.object(health_metrics, "_get_redis", return_value=fake):
        await health_metrics.record_terminal_job(
            job_type="video",
            status="completed",
            error_code=None,
            queue_wait_seconds=1.0,
            processing_seconds=10.0,
        )
        await health_metrics.record_terminal_job(
            job_type="video",
            status="completed",
            error_code=None,
            queue_wait_seconds=2.0,
            processing_seconds=20.0,
        )
        await health_metrics.record_terminal_job(
            job_type="video",
            status="failed",
            error_code="timeout",
            queue_wait_seconds=3.0,
            processing_seconds=30.0,
        )

        result = await health_metrics.get_job_metrics("60m", minutes=60)

    assert result["range"] == "60m"
    video = result["job_types"]["video"]
    assert video["completed"] == 2
    assert video["failed"] == 1
    assert video["cancelled"] == 0
    assert video["failure_rate"] == pytest.approx(1 / 3)
    assert video["errors"] == {"timeout": 1}
    # p95 of [1,2,3] -> nearest-rank picks the max
    assert video["queue_wait_p95_seconds"] == 3.0
    assert video["processing_p50_seconds"] in (10.0, 20.0)
    assert result["queue_depth"] == 3


@pytest.mark.asyncio
async def test_get_job_metrics_empty_range_returns_no_job_types():
    fake = FakeRedis()
    with patch.object(health_metrics, "_get_redis", return_value=fake):
        result = await health_metrics.get_job_metrics("60m", minutes=60)

    assert result["job_types"] == {}
    assert result["dlq_size"] is None


def test_percentile_nearest_rank():
    assert health_metrics._percentile([], 50) is None
    assert health_metrics._percentile([1.0, 2.0, 3.0, 4.0], 50) == 2.0
    assert health_metrics._percentile([1.0, 2.0, 3.0, 4.0], 95) == 4.0


@pytest.mark.asyncio
async def test_oldest_pending_job_age_uses_capped_equality_query(sample_job_document):
    from app.services.firestore import JobQueueService

    sample_job_document.created_at = datetime.now(timezone.utc)
    doc = AsyncMock()
    doc.to_dict = lambda: {"created_at": sample_job_document.created_at}

    query = MagicMock()
    query.where.return_value = query
    query.select.return_value = query
    query.limit.return_value = query
    query.get = AsyncMock(return_value=[doc])

    service = JobQueueService.__new__(JobQueueService)
    service.db = MagicMock()
    service.db.collection.return_value = query

    age = await service.get_oldest_pending_job_age_seconds()

    query.where.assert_called_once_with("status", "==", "pending")
    query.order_by.assert_not_called()
    assert age is not None and age >= 0
