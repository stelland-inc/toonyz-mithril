"""Pure per-gate rollup over Path B judge verdicts (#672 → #683).

Sibling of `qa_rollup.py` (path A's deterministic-rule rollup), for the judge
side. Path B judge gates (#672-#677) write sampled verdicts to the
`eval_scores` job subcollection via `run_judge_gate` /
`JobQueueService.write_judge_verdict` (`app/workers/handlers/judge_qa.py`).
To run the calibration loop — measure judge-vs-human agreement, tune sample
rates, decide which judges to trust — this aggregates those verdicts into a
per (job_type, gate) fire-rate + sample-size readout.

No I/O, no Firestore — the service layer fetches verdict dicts and hands them
here. Mirrors the pure-function style of `qa_rollup.rollup_qa_reports`.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

# Verdicts written by `run_judge_gate` (see docstring above). "error" covers
# judge_fn exceptions; None/unknown values are bucketed separately so they
# never silently distort fail_rate.
_PASS = "pass"
_FAIL = "fail"
_NEEDS_REVIEW = "needs_human_review"
_NOT_APPLICABLE = "not_applicable"
_ERROR = "error"

# A verdict is "flagged" (surfaced in the human QA review queue, see
# `subscribeToFlaggedJudgeVerdicts`) when it's fail or needs_human_review.
# Only flagged verdicts carry a human decision worth joining (#695).
_FLAGGED = (_FAIL, _NEEDS_REVIEW)

# Human decisions written by `write_human_review` (#682). A decision on a
# flagged verdict is itself a verdict on the judge: `released` means the
# judge was wrong (false positive); `acknowledged` / `regenerate_requested`
# mean the judge was right.
_RELEASED = "released"
_ACKNOWLEDGED = "acknowledged"
_REGENERATE_REQUESTED = "regenerate_requested"
_HUMAN_DECISIONS = (_RELEASED, _ACKNOWLEDGED, _REGENERATE_REQUESTED)


def _coerce_ts(ts: object) -> datetime | None:
    """Return a tz-aware datetime or None. Guards naive datetimes and ISO strings."""
    if isinstance(ts, str):
        try:
            ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(ts, datetime):
        return None
    if ts.tzinfo is None:
        return ts.replace(tzinfo=timezone.utc)
    return ts


def rollup_judge_verdicts(
    entries: Iterable[dict],
    start: datetime,
    end: datetime,
    gate: str | None = None,
) -> dict:
    """Aggregate Path B judge verdicts across a time window, grouped by (job_type, gate).

    ``entries`` are plain dicts, one per verdict doc, each expected to carry
    (at minimum) ``gate``, ``verdict``, ``sampled`` and ``evaluated_at`` — plus
    a ``job_type`` key the caller must inject (verdict docs themselves don't
    carry the parent job's type; they live at
    ``job_queue/{job_id}/eval_scores/judge_{gate}``). Entries missing
    ``evaluated_at`` are included (cannot be excluded by window, mirroring
    `qa_rollup`'s treatment of missing timestamps).

    When a verdict is flagged (``fail`` / ``needs_human_review``), the caller
    may also inject a ``human_decision`` key joined from the sibling
    ``job_queue/{job_id}/human_review/{gate}`` doc (#682) — one of
    ``released`` / ``acknowledged`` / ``regenerate_requested``. Non-flagged
    verdicts never had a review queued, so any ``human_decision`` on them is
    ignored (#695).

    A verdict is bucketed as:
      - ``pass`` / ``fail`` / ``needs_human_review`` / ``not_applicable`` / ``error``
        when ``verdict`` matches one of those literal strings
      - ``skipped`` when ``sampled`` is falsy (not-sampled runs don't normally
        get persisted by `run_judge_gate`, but the rollup stays defensive)
      - ``unknown`` for anything else (e.g. ``verdict`` is ``None`` because
        `judge_fn` returned a dict without a ``verdict`` key)

    ``fire_rate`` mirrors `qa_rollup.rollup_qa_reports`'s `fail_rate`
    convention: ``fail / (pass + fail)``, excluding all other buckets from the
    denominator, so a gate with no applicable pass/fail pairs reports 0.0
    rather than dividing by zero.

    Each bucket also carries the human-agreement join (#695):
      - ``reviewed`` / ``released`` / ``acknowledged`` / ``regenerate_requested``
        counts, tallied only for flagged verdicts with a recognized
        ``human_decision``
      - ``false_positive_rate`` = ``released / reviewed``, or ``None`` when
        ``reviewed`` is 0 — never 0.0, since a zero-sample rate would read as
        "the judge is never wrong" instead of "nobody's checked yet"
      - ``review_coverage`` = ``reviewed / (fail + needs_human_review)``, or
        ``None`` when nothing was flagged — sample size has to travel with
        the agreement rate or it's unreadable

    Returns a dict with ``window``, ``verdicts_scanned`` and a ``gates`` list
    (per job_type × gate) sorted by ``fire_rate`` descending.
    """
    per_gate: dict[tuple[str, str], dict] = {}
    verdicts_scanned = 0

    for data in entries:
        if not isinstance(data, dict):
            continue

        ts = _coerce_ts(data.get("evaluated_at"))
        if ts is not None and (ts < start or ts > end):
            continue

        g = data.get("gate") or "unknown"
        if gate is not None and g != gate:
            continue

        jt = data.get("job_type") or "unknown"

        verdicts_scanned += 1

        bucket = per_gate.setdefault(
            (jt, g),
            {
                "job_type": jt,
                "gate": g,
                "pass": 0,
                "fail": 0,
                "needs_human_review": 0,
                "not_applicable": 0,
                "error": 0,
                "skipped": 0,
                "unknown": 0,
                "sample_size": 0,
                "reviewed": 0,
                "released": 0,
                "acknowledged": 0,
                "regenerate_requested": 0,
            },
        )

        bucket["sample_size"] += 1

        if data.get("sampled") is False:
            bucket["skipped"] += 1
            continue

        verdict = data.get("verdict")
        if verdict in (_PASS, _FAIL, _NEEDS_REVIEW, _NOT_APPLICABLE, _ERROR):
            bucket[verdict] += 1
        else:
            bucket["unknown"] += 1

        if verdict in _FLAGGED:
            human_decision = data.get("human_decision")
            if human_decision in _HUMAN_DECISIONS:
                bucket["reviewed"] += 1
                bucket[human_decision] += 1

    gates: list[dict] = []
    for bucket in per_gate.values():
        applicable = bucket["pass"] + bucket["fail"]
        bucket["fire_rate"] = bucket["fail"] / applicable if applicable > 0 else 0.0

        flagged = bucket["fail"] + bucket["needs_human_review"]
        bucket["review_coverage"] = bucket["reviewed"] / flagged if flagged > 0 else None
        bucket["false_positive_rate"] = (
            bucket["released"] / bucket["reviewed"] if bucket["reviewed"] > 0 else None
        )

        gates.append(bucket)
    gates.sort(key=lambda g: g["fire_rate"], reverse=True)

    return {
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "verdicts_scanned": verdicts_scanned,
        "gates": gates,
    }
