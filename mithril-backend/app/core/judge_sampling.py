"""Deterministic hash-based sampling for warn-only judge gates (#673).

Pure function, no I/O — reused by every Path B judge gate (#674-#677) so each
gate's sample rate can be measured and tuned independently while staying
reproducible (same job_id + rate always samples the same way).
"""
from __future__ import annotations

import hashlib


def should_sample(job_id: str, sample_rate: float) -> bool:
    """Return True if `job_id` falls within `sample_rate` (0.0-1.0) of the hash space.

    Deterministic: a given (job_id, sample_rate) pair always returns the same
    result, so repeated calls (or re-runs) don't flap. `sample_rate <= 0` never
    samples; `sample_rate >= 1` always samples.
    """
    if sample_rate <= 0:
        return False
    if sample_rate >= 1:
        return True
    digest = hashlib.sha256(job_id.encode("utf-8")).hexdigest()
    bucket = int(digest[:8], 16) / 0xFFFFFFFF
    return bucket < sample_rate
