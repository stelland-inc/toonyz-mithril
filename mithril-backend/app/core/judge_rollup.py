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

    gates: list[dict] = []
    for bucket in per_gate.values():
        applicable = bucket["pass"] + bucket["fail"]
        bucket["fire_rate"] = bucket["fail"] / applicable if applicable > 0 else 0.0
        gates.append(bucket)
    gates.sort(key=lambda g: g["fire_rate"], reverse=True)

    return {
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "verdicts_scanned": verdicts_scanned,
        "gates": gates,
    }
