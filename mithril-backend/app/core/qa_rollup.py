"""Pure per-rule rollup over completed jobs' `qa_report` (#657 path A → #664).

No I/O, no Firestore, no LLM — the service layer fetches job dicts and hands
them here. Feeds the measure-first gate on the reroll harness (#664): reports
each deterministic rule's violation rate so we know which rules fire often
enough to justify wiring reroll (`qa_reroll.REROLL_RULES`).

Mirrors the pure-function style of `camera_choreography.py` / `storyboard_qa.py`.
"""

from datetime import datetime, timezone

_COMPLETED = "completed"
# "warn" is medium-severity (Gate 2 episode char-range, #679): counted and
# reported, but deliberately excluded from `fail_rate` so a soft deviation never
# looks like a hard rule violation on the reroll-eligibility dashboard.
_STATUSES = ("pass", "warn", "fail", "not_applicable")


def _coerce_ts(ts: object) -> datetime | None:
    """Return a tz-aware datetime or None. Guards naive datetimes and ISO strings.

    Job docs persist timestamps as ISO strings (`model_dump(mode="json")` on
    create, `.isoformat()` on completion), not Firestore Timestamps, so the
    string branch is the common case — without it every job reads as
    "no timestamp" and the range filter silently no-ops.
    """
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


def rollup_qa_reports(
    job_dicts: list[dict],
    start: datetime,
    end: datetime,
    job_type: str | None = None,
) -> dict:
    """Aggregate `qa_report` items across completed, in-window jobs.

    ``job_dicts`` are raw Firestore job documents (``doc.to_dict()``). Only jobs
    with ``status == "completed"`` whose ``completed_at`` (falling back to
    ``created_at``) lies within ``[start, end]`` are counted. A job missing both
    timestamps is included (cannot be excluded by window).

    Returns a dict with ``window``, ``jobs_scanned``, ``jobs_with_report``,
    ``repaired_total`` and a ``rules`` list sorted by ``fail_rate`` descending,
    where ``fail_rate = fail / (pass + fail)`` (``not_applicable`` excluded).
    """
    per_rule: dict[tuple[str, str], dict] = {}
    jobs_scanned = 0
    jobs_with_report = 0
    repaired_total = 0

    for data in job_dicts:
        if not isinstance(data, dict):
            continue
        if data.get("status") != _COMPLETED:
            continue

        ts = _coerce_ts(data.get("completed_at") or data.get("created_at"))
        if ts is not None and (ts < start or ts > end):
            continue

        jt = data.get("type") or "unknown"
        if job_type is not None and jt != job_type:
            continue

        jobs_scanned += 1

        report = data.get("qa_report")
        if not isinstance(report, dict):
            continue
        jobs_with_report += 1

        repaired = report.get("repaired")
        if isinstance(repaired, list):
            repaired_total += len(repaired)

        items = report.get("items")
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            rule_item = item.get("item") or "unknown"
            key = (jt, rule_item)
            bucket = per_rule.setdefault(
                key,
                {
                    "job_type": jt,
                    "item": rule_item,
                    "label": item.get("label") or rule_item,
                    "pass": 0,
                    "warn": 0,
                    "fail": 0,
                    "not_applicable": 0,
                    "total": 0,
                },
            )
            status = item.get("status")
            if status in _STATUSES:
                bucket[status] += 1
            bucket["total"] += 1

    rules: list[dict] = []
    for bucket in per_rule.values():
        applicable = bucket["pass"] + bucket["fail"]
        bucket["fail_rate"] = bucket["fail"] / applicable if applicable > 0 else 0.0
        rules.append(bucket)
    rules.sort(key=lambda r: r["fail_rate"], reverse=True)

    return {
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "jobs_scanned": jobs_scanned,
        "jobs_with_report": jobs_with_report,
        "repaired_total": repaired_total,
        "rules": rules,
    }
