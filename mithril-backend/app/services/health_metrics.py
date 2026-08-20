"""Job health metrics — Redis, phase 1 of the health monitoring epic (#784/#788).

Emitted from the single terminal-write choke point, `JobQueueService.update_job_status`
(`app/services/firestore.py`). Reads job_type/provider_id/queue-wait/processing-start off
`app.observability.current_job_context()` (populated by `bind_job_context` in every handler)
instead of a Firestore read per terminal write.

Redis, not Firestore: this is high-frequency, low-value-per-point telemetry — counters and
duration samples, not durable history. ~7 day retention via key TTL. If longer retention is
wanted later, ship the hourly buckets outward (e.g. to Cloud Monitoring) rather than swapping
the store.

Nothing here is read yet — that's phase 2 (#788).
"""

from __future__ import annotations

import logging
import random
import time
from datetime import datetime, timezone

import redis.asyncio as aioredis

from app.config import get_settings

logger = logging.getLogger(__name__)

_RETENTION_SECONDS = 7 * 24 * 3600  # 7 days

# Capped sample list per (job_type, duration_kind) bucket. Enough for p50/p90/p99
# without an unbounded LPUSH.
_DURATION_SAMPLE_CAP = 500

# DLQ size costs one Firestore aggregate-count read. Sampled, not on every
# terminal write, so it stays negligible next to the read budget this epic
# exists to protect (see #784's "no extra Firestore reads" acceptance bar).
_DLQ_SAMPLE_RATE = 0.05

_redis_pool: aioredis.Redis | None = None


def _get_redis() -> aioredis.Redis:
    global _redis_pool
    if _redis_pool is None:
        settings = get_settings()
        _redis_pool = aioredis.from_url(settings.redis_url, decode_responses=True)
    return _redis_pool


def _hour_bucket() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d%H")


def _counter_key(bucket: str) -> str:
    return f"mithril:health:{bucket}:status_count"


def _error_key(bucket: str) -> str:
    return f"mithril:health:{bucket}:error_count"


def _duration_key(bucket: str, job_type: str, kind: str) -> str:
    return f"mithril:health:{bucket}:duration:{job_type}:{kind}"


def _depth_key(bucket: str) -> str:
    return f"mithril:health:{bucket}:depth"


async def record_terminal_job(
    *,
    job_type: str | None,
    status: str,
    error_code: str | None,
    queue_wait_seconds: float | None,
    processing_seconds: float | None,
) -> None:
    """Record one terminal job status change (completed/failed/cancelled).

    Best-effort: a Redis hiccup must never fail the job status write it rides
    along with, so every call is wrapped and logged, never raised.
    """
    job_type = job_type or "unknown"
    bucket = _hour_bucket()

    try:
        r = _get_redis()
        pipe = r.pipeline(transaction=False)

        pipe.hincrby(_counter_key(bucket), f"{job_type}:{status}", 1)
        pipe.expire(_counter_key(bucket), _RETENTION_SECONDS)

        if error_code:
            pipe.hincrby(_error_key(bucket), f"{job_type}:{error_code}", 1)
            pipe.expire(_error_key(bucket), _RETENTION_SECONDS)

        if queue_wait_seconds is not None:
            key = _duration_key(bucket, job_type, "queue_wait")
            pipe.lpush(key, queue_wait_seconds)
            pipe.ltrim(key, 0, _DURATION_SAMPLE_CAP - 1)
            pipe.expire(key, _RETENTION_SECONDS)

        if processing_seconds is not None:
            key = _duration_key(bucket, job_type, "processing")
            pipe.lpush(key, processing_seconds)
            pipe.ltrim(key, 0, _DURATION_SAMPLE_CAP - 1)
            pipe.expire(key, _RETENTION_SECONDS)

        await pipe.execute()
    except Exception:
        logger.warning("[health-metrics] failed to record terminal job", exc_info=True)


async def sample_queue_depth() -> None:
    """Snapshot queue depth (free, Redis LLEN) and, occasionally, DLQ size.

    DLQ size needs a Firestore aggregate-count read, so it's sampled at
    `_DLQ_SAMPLE_RATE` rather than on every terminal write.
    """
    bucket = _hour_bucket()
    try:
        r = _get_redis()
        queue_depth = await r.llen("mithril_jobs")

        pipe = r.pipeline(transaction=False)
        pipe.lpush(_depth_key(bucket), queue_depth)
        pipe.ltrim(_depth_key(bucket), 0, _DURATION_SAMPLE_CAP - 1)
        pipe.expire(_depth_key(bucket), _RETENTION_SECONDS)
        await pipe.execute()

        if random.random() < _DLQ_SAMPLE_RATE:
            from app.services.firestore import get_job_queue_service

            service = get_job_queue_service()
            agg = await service.db.collection(service.DLQ_COLLECTION).count().get()
            dlq_size = agg[0][0].value if agg and agg[0] else 0

            pipe = r.pipeline(transaction=False)
            dlq_key = f"mithril:health:{bucket}:dlq_size"
            pipe.lpush(dlq_key, dlq_size)
            pipe.ltrim(dlq_key, 0, _DURATION_SAMPLE_CAP - 1)
            pipe.expire(dlq_key, _RETENTION_SECONDS)
            await pipe.execute()
    except Exception:
        logger.warning("[health-metrics] failed to sample queue depth", exc_info=True)


def monotonic_seconds_since(start: float | None) -> float | None:
    """`time.monotonic()` elapsed since `start`, or None if `start` is unset."""
    if start is None:
        return None
    return max(0.0, time.monotonic() - start)
