"""#786: threshold alerting over the phase 1/2 Redis counters.

Covers the acceptance bar: a deliberately breached threshold produces a
Sentry event with the right tags, a healthy system produces nothing, and
repeat breaches are deduped by the cooldown so one sustained problem isn't
one Sentry event per evaluation tick.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from app.config import Settings
from app.services import health_alerts, health_metrics


class FakeRedis:
    """In-memory stand-in for the redis.asyncio calls health_alerts/health_metrics make."""

    def __init__(self):
        self.hashes: dict[str, dict[str, str]] = {}
        self.lists: dict[str, list[str]] = {}
        self.strings: dict[str, str] = {}

    def pipeline(self, transaction=False):
        return FakePipeline(self)

    async def llen(self, key):
        return len(self.lists.get(key, []))

    async def get(self, key):
        return self.strings.get(key)

    async def set(self, key, value, nx=False, ex=None):
        if nx and key in self.strings:
            return None
        self.strings[key] = str(value)
        return True

    async def delete(self, key):
        self.strings.pop(key, None)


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


def _settings(**overrides) -> Settings:
    return Settings(**overrides)


@pytest.mark.asyncio
async def test_queue_depth_fires_once_sustained_then_cooldown():
    fake = FakeRedis()
    fake.lists["mithril_jobs"] = ["job"] * 10  # depth 10
    settings = _settings(
        health_queue_depth_threshold=5,
        health_queue_depth_sustained_seconds=0,
        health_alert_cooldown_seconds=3600,
    )

    with patch.object(health_alerts, "capture_health_alert") as mock_capture:
        await health_alerts._check_queue_depth(fake, settings)  # starts the clock, no fire
        mock_capture.assert_not_called()

        await health_alerts._check_queue_depth(fake, settings)  # sustained_seconds=0 -> fires
        mock_capture.assert_called_once()
        args, kwargs = mock_capture.call_args
        assert kwargs["tags"]["alert"] == "queue_depth"

        await health_alerts._check_queue_depth(fake, settings)  # cooldown suppresses repeat
        mock_capture.assert_called_once()


@pytest.mark.asyncio
async def test_queue_depth_healthy_produces_nothing():
    fake = FakeRedis()
    fake.lists["mithril_jobs"] = ["job"]  # depth 1
    settings = _settings(health_queue_depth_threshold=500)

    with patch.object(health_alerts, "capture_health_alert") as mock_capture:
        await health_alerts._check_queue_depth(fake, settings)

    mock_capture.assert_not_called()


@pytest.mark.asyncio
async def test_failure_rate_breach_tags_job_type():
    fake = FakeRedis()
    settings = _settings(
        health_failure_rate_window_minutes=15,
        health_failure_rate_threshold=0.5,
        health_failure_rate_min_sample=1,
    )

    with patch.object(health_metrics, "_get_redis", return_value=fake):
        for _ in range(3):
            await health_metrics.record_terminal_job(
                job_type="video", status="failed", error_code="provider_error",
                queue_wait_seconds=1.0, processing_seconds=1.0,
            )
        await health_metrics.record_terminal_job(
            job_type="video", status="completed", error_code=None,
            queue_wait_seconds=1.0, processing_seconds=1.0,
        )

        with patch.object(health_alerts, "capture_health_alert") as mock_capture:
            await health_alerts._check_failure_rate(fake, settings)

    mock_capture.assert_called_once()
    _args, kwargs = mock_capture.call_args
    assert kwargs["tags"] == {"alert": "failure_rate", "job_type": "video"}


@pytest.mark.asyncio
async def test_failure_rate_below_min_sample_produces_nothing():
    fake = FakeRedis()
    settings = _settings(
        health_failure_rate_threshold=0.1,
        health_failure_rate_min_sample=10,
    )

    with patch.object(health_metrics, "_get_redis", return_value=fake):
        await health_metrics.record_terminal_job(
            job_type="video", status="failed", error_code="provider_error",
            queue_wait_seconds=1.0, processing_seconds=1.0,
        )

        with patch.object(health_alerts, "capture_health_alert") as mock_capture:
            await health_alerts._check_failure_rate(fake, settings)

    mock_capture.assert_not_called()


@pytest.mark.asyncio
async def test_dlq_growth_breach():
    fake = FakeRedis()
    now_bucket = health_metrics._hour_bucket()
    hour_ago_bucket = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y%m%d%H")
    fake.lists[health_metrics._dlq_key(now_bucket)] = ["50"]
    fake.lists[health_metrics._dlq_key(hour_ago_bucket)] = ["10"]

    settings = _settings(health_dlq_growth_window_hours=1, health_dlq_growth_threshold=20)

    with patch.object(health_alerts, "capture_health_alert") as mock_capture:
        await health_alerts._check_dlq_growth(fake, settings)

    mock_capture.assert_called_once()
    _args, kwargs = mock_capture.call_args
    assert kwargs["tags"] == {"alert": "dlq_growth", "dlq_size": 50}


@pytest.mark.asyncio
async def test_dlq_growth_no_baseline_produces_nothing():
    fake = FakeRedis()
    now_bucket = health_metrics._hour_bucket()
    fake.lists[health_metrics._dlq_key(now_bucket)] = ["50"]
    settings = _settings(health_dlq_growth_threshold=20)

    with patch.object(health_alerts, "capture_health_alert") as mock_capture:
        await health_alerts._check_dlq_growth(fake, settings)

    mock_capture.assert_not_called()


@pytest.mark.asyncio
async def test_provider_success_rate_breach_tags_provider():
    fake = FakeRedis()
    settings = _settings(
        health_provider_success_rate_threshold=0.9,
        health_provider_success_rate_min_sample=1,
    )

    with patch.object(health_metrics, "_get_redis", return_value=fake):
        for _ in range(4):
            await health_metrics.record_terminal_job(
                job_type="video", status="failed", error_code="provider_error",
                queue_wait_seconds=1.0, processing_seconds=1.0, provider_id="seedance",
            )
        await health_metrics.record_terminal_job(
            job_type="video", status="completed", error_code=None,
            queue_wait_seconds=1.0, processing_seconds=1.0, provider_id="seedance",
        )

        with patch.object(health_alerts, "capture_health_alert") as mock_capture:
            await health_alerts._check_provider_success_rate(fake, settings)

    mock_capture.assert_called_once()
    _args, kwargs = mock_capture.call_args
    assert kwargs["tags"] == {"alert": "provider_success_rate", "provider": "seedance"}
    assert kwargs["level"] == "warning"


@pytest.mark.asyncio
async def test_evaluate_thresholds_healthy_system_produces_nothing():
    fake = FakeRedis()
    fake.lists["mithril_jobs"] = ["job"]  # depth 1, well under any default threshold

    with patch.object(health_alerts, "_get_redis", return_value=fake), patch.object(
        health_metrics, "_get_redis", return_value=fake
    ), patch.object(health_alerts, "capture_health_alert") as mock_capture:
        await health_alerts.evaluate_thresholds()

    mock_capture.assert_not_called()
