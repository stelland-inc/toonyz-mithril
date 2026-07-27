"""Monitoring API endpoints for Firestore billable metrics."""

import logging
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import AuthenticatedUser
from app.services.firestore import get_job_queue_service
from app.services.monitoring import RANGE_CONFIG, get_monitoring_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/monitoring", tags=["monitoring"])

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

    end = datetime.now(timezone.utc)
    start = end - timedelta(minutes=_QA_RANGE_MINUTES[range])

    try:
        service = get_job_queue_service()
        return await service.aggregate_qa_reports(
            start=start, end=end, job_type=job_type, scan_limit=scan_limit
        )
    except Exception as e:
        import traceback
        logger.error(f"Failed to aggregate QA reports: {type(e).__name__}: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(
            status_code=502,
            detail=f"Failed to aggregate QA reports: {type(e).__name__}: {e}",
        )
