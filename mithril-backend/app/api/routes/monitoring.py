"""Monitoring API endpoints for Firestore billable metrics."""

import logging
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import AuthenticatedUser, require_admin
from app.services import health_metrics, provider_metrics
from app.services.firestore import get_job_queue_service
from app.services.monitoring import (
    RANGE_CONFIG,
    _cache_get,
    _cache_set,
    get_monitoring_service,
)

logger = logging.getLogger(__name__)

# Phase 0 P0-4h (SR-29): every route here is an admin's, by ``mithrilUsers`` (``require_admin``), never by the role the
# proxy forwards; checked before the route reads metrics, the cache or any job document.
router = APIRouter(prefix="/monitoring", tags=["monitoring"], dependencies=[Depends(require_admin)])

VALID_RANGES = list(RANGE_CONFIG.keys())


@router.get("/firestore-metrics")
async def get_firestore_metrics(
    user: AuthenticatedUser,
    range: Annotated[str, Query()] = "60m",
) -> dict:
    """Return Firestore billable metrics (reads, writes, deletes) as time-series data."""
    if range not in VALID_RANGES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid range '{range}'. Must be one of: {VALID_RANGES}",
        )

    try:
        service = get_monitoring_service()
        return await service.get_firestore_metrics(range)
    except Exception as e:
        import traceback
        logger.error(f"Failed to fetch Firestore metrics: {type(e).__name__}: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(
            status_code=502,
            detail=f"Failed to fetch metrics from Google Cloud Monitoring: {type(e).__name__}: {e}",
        )


@router.get("/job-metrics")
async def get_job_metrics(
    user: AuthenticatedUser,
    range: Annotated[str, Query()] = "60m",
) -> dict:
    """Per-job_type health rollup read from phase 1's Redis counters (#785).

    Unlike `/monitoring/qa-report`, this never scans Firestore job docs — it
    reads the pre-aggregated counters `update_job_status` writes at the
    terminal branch (#784). The one Firestore call in the response path is
    `oldest_pending_job_age_seconds`, a single capped equality query with no
    `order_by`, so it needs no composite index and costs at most 50 reads.
    """
    if range not in RANGE_CONFIG:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid range '{range}'. Must be one of: {VALID_RANGES}",
        )

    cache_key = f"job-metrics:{range}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    try:
        minutes = RANGE_CONFIG[range]["minutes"]
        service = get_job_queue_service()
        result = await health_metrics.get_job_metrics(range, minutes)
        result["oldest_pending_job_age_seconds"] = (
            await service.get_oldest_pending_job_age_seconds()
        )
        _cache_set(cache_key, result)
        return result
    except Exception as e:
        import traceback
        logger.error(f"Failed to fetch job metrics: {type(e).__name__}: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(
            status_code=502,
            detail=f"Failed to fetch job metrics: {type(e).__name__}: {e}",
        )


@router.get("/provider-metrics")
async def get_provider_metrics_rollup(
    user: AuthenticatedUser,
    range: Annotated[str, Query()] = "60m",
) -> dict:
    """Per-provider health rollup: attempt success rate, error breakdown by
    ErrorCode, and request / submit-to-complete latency percentiles (#787).

    Reads phase 4's Redis counters, written by `ProviderMetricsProxy`
    (`app/providers/registry.py`) at every submit_job/check_status/
    download_video call — no Firestore access at all.
    """
    if range not in RANGE_CONFIG:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid range '{range}'. Must be one of: {VALID_RANGES}",
        )

    cache_key = f"provider-metrics:{range}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    try:
        minutes = RANGE_CONFIG[range]["minutes"]
        result = {
            "range": range,
            "providers": await provider_metrics.get_provider_metrics(minutes),
        }
        _cache_set(cache_key, result)
        return result
    except Exception as e:
        import traceback
        logger.error(f"Failed to fetch provider metrics: {type(e).__name__}: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(
            status_code=502,
            detail=f"Failed to fetch provider metrics: {type(e).__name__}: {e}",
        )


# Range key -> lookback window in minutes (reuses the monitoring RANGE_CONFIG keys).
_QA_RANGE_MINUTES: dict[str, int] = {k: v["minutes"] for k, v in RANGE_CONFIG.items()}


@router.get("/qa-report")
async def get_qa_report_rollup(
    user: AuthenticatedUser,
    range: Annotated[str, Query()] = "7d",
    job_type: Annotated[str | None, Query()] = None,
    scan_limit: Annotated[int, Query(ge=1, le=20000)] = 5000,
) -> dict:
    """Per-rule QA violation-rate rollup across completed jobs (#657 path A → #664).

    Reads the non-blocking `qa_report` attached to completed jobs and aggregates
    each deterministic rule's pass/fail counts, so the measure-first gate on the
    reroll harness can be flipped per rule from real data.
    """
    if range not in _QA_RANGE_MINUTES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid range '{range}'. Must be one of: {list(_QA_RANGE_MINUTES)}",
        )

    # The rollup scans up to `scan_limit` job docs per call and filters the
    # window in memory, so an uncached range toggle costs a full re-scan. Cache
    # on the range *key* (not the resolved window, which moves every second);
    # trade-off is a served `window` up to the TTL stale.
    cache_key = f"qa-report:{range}:{job_type or '*'}:{scan_limit}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    end = datetime.now(timezone.utc)
    start = end - timedelta(minutes=_QA_RANGE_MINUTES[range])

    try:
        service = get_job_queue_service()
        result = await service.aggregate_qa_reports(
            start=start, end=end, job_type=job_type, scan_limit=scan_limit
        )
        _cache_set(cache_key, result)
        return result
    except Exception as e:
        import traceback
        logger.error(f"Failed to aggregate QA reports: {type(e).__name__}: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(
            status_code=502,
            detail=f"Failed to aggregate QA reports: {type(e).__name__}: {e}",
        )


@router.get("/judge-report")
async def get_judge_report_rollup(
    user: AuthenticatedUser,
    range: Annotated[str, Query()] = "7d",
    gate: Annotated[str | None, Query()] = None,
    scan_limit: Annotated[int, Query(ge=1, le=20000)] = 5000,
) -> dict:
    """Per-gate judge-verdict fire-rate + sample-size rollup (#672 → #683).

    Sibling of `/monitoring/qa-report` for the Path B judge side. Reads the
    sampled verdicts warn-only judge gates write to each job's `eval_scores`
    subcollection and aggregates pass/fail/needs_human_review/not_applicable/
    error counts per (job_type, gate), feeding the calibration loop that
    measures judge-vs-human agreement and tunes sample rates.
    """
    if range not in _QA_RANGE_MINUTES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid range '{range}'. Must be one of: {list(_QA_RANGE_MINUTES)}",
        )

    # Costlier than the qa-report sibling: on top of the `scan_limit` job scan
    # it reads two subcollections per job (`eval_scores` + `human_review`), so
    # an uncached call can issue thousands of queries. Same range-key caching
    # trade-off as above — served `window` may be up to the TTL stale.
    cache_key = f"judge-report:{range}:{gate or '*'}:{scan_limit}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    end = datetime.now(timezone.utc)
    start = end - timedelta(minutes=_QA_RANGE_MINUTES[range])

    try:
        service = get_job_queue_service()
        result = await service.aggregate_judge_reports(
            start=start, end=end, gate=gate, scan_limit=scan_limit
        )
        _cache_set(cache_key, result)
        return result
    except Exception as e:
        import traceback
        logger.error(f"Failed to aggregate judge reports: {type(e).__name__}: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(
            status_code=502,
            detail=f"Failed to aggregate judge reports: {type(e).__name__}: {e}",
        )
