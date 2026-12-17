"""Cost reports from the cost ledger (12-17, OpenAI migration, CONTRACTS §4).

Read-only. ``build_report`` turns a project's ``cost_ledger`` records into what the owner asked for: the true cost of
producing a video, by call, scene, shot (keyframe), approved image, generated video clip, provider, model and task;
the part known from the provider's own usage against the part that is an estimate; and what retries and failed calls
cost. ``reconciliation`` gives daily totals per provider and model with their request ids, to compare with a
provider's billing export.

Money in a record (see ``cost_ledger``): ``cost_usd`` is the figure totals use (the actual cost when the provider's
usage was priced, else the estimate); ``actual_cost_usd`` is set only for the first; ``booked_usd`` is what the user's
credits were charged. A ``failed_unknown`` record has no figure: it is counted as exposure (the provider may have
billed it), never as zero cost silently.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from app.services import cost_ledger

KEYFRAME_TASKS = frozenset({"keyframe_image"})
VIDEO_TASKS = frozenset({"video_render"})


def _num(value: Any) -> float:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0.0


def _cost(record: dict[str, Any]) -> float:
    if record.get("actual_cost_usd") is not None:
        return _num(record["actual_cost_usd"])
    if record.get("estimated_cost_usd") is not None:
        return _num(record["estimated_cost_usd"])
    return _num(record.get("cost_usd"))


class _Bucket:
    """Running totals of one group of records."""

    __slots__ = ("calls", "cost", "actual", "estimated", "booked", "failed", "failed_cost", "retries", "retry_cost",
                 "unknown_exposure", "input_tokens", "output_tokens", "seconds", "characters", "images")

    def __init__(self) -> None:
        self.calls = self.failed = self.retries = self.unknown_exposure = self.images = 0
        self.cost = self.actual = self.estimated = self.booked = self.failed_cost = self.retry_cost = 0.0
        self.input_tokens = self.output_tokens = self.characters = 0
        self.seconds = 0.0

    def add(self, record: dict[str, Any]) -> None:
        cost = _cost(record)
        status = record.get("status") or cost_ledger.COMPLETED
        self.calls += 1
        self.cost += cost
        if record.get("actual_cost_usd") is not None:
            self.actual += cost
        else:
            self.estimated += cost
        self.booked += _num(record.get("booked_usd"))
        if status != cost_ledger.COMPLETED:
            self.failed += 1
            self.failed_cost += cost
        if status == cost_ledger.FAILED_UNKNOWN:
            self.unknown_exposure += 1
        if isinstance(record.get("attempt"), int) and record["attempt"] > 1:
            self.retries += 1
            self.retry_cost += cost
        self.input_tokens += int(_num(record.get("input_tokens")))
        self.output_tokens += int(_num(record.get("output_tokens")))
        self.seconds += _num(record.get("seconds"))
        self.characters += int(_num(record.get("characters")))
        if status == cost_ledger.COMPLETED:
            self.images += int(_num(record.get("output_images")))

    def as_dict(self) -> dict[str, Any]:
        return {
            "calls": self.calls,
            "cost_usd": round(self.cost, 6),
            "actual_usd": round(self.actual, 6),
            "estimated_usd": round(self.estimated, 6),
            "booked_usd": round(self.booked, 6),
            "failed_calls": self.failed,
            "failed_cost_usd": round(self.failed_cost, 6),
            "retry_calls": self.retries,
            "retry_cost_usd": round(self.retry_cost, 6),
            "unknown_exposure_calls": self.unknown_exposure,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "seconds": round(self.seconds, 3),
            "characters": self.characters,
            "images": self.images,
        }


def _group(records: Iterable[dict[str, Any]], key: Any) -> dict[str, dict[str, Any]]:
    buckets: dict[str, _Bucket] = defaultdict(_Bucket)
    for record in records:
        name = key(record)
        if name is None:
            continue
        buckets[str(name)].add(record)
    return {name: bucket.as_dict() for name, bucket in sorted(buckets.items())}


def call_row(record: dict[str, Any]) -> dict[str, Any]:
    """One record as a row of the per-call table."""
    return {
        "operation_id": record.get("operation_id"),
        "created_at": record.get("created_at"),
        "task": record.get("task_type"),
        "provider": record.get("provider"),
        "model": record.get("model"),
        "scene_id": record.get("scene_id"),
        "shot_id": record.get("shot_id"),
        "attempt": record.get("attempt"),
        "status": record.get("status"),
        "cost_usd": round(_cost(record), 6),
        "actual": record.get("actual_cost_usd") is not None,
        "cost_source": record.get("cost_source"),
        "pricing_version": record.get("pricing_version"),
        "input_tokens": record.get("input_tokens"),
        "cached_input_tokens": record.get("cached_input_tokens"),
        "output_tokens": record.get("output_tokens"),
        "reasoning_tokens": record.get("reasoning_tokens"),
        "seconds": record.get("seconds"),
        "characters": record.get("characters"),
        "request_id": record.get("provider_request_id"),
        "booked_usd": record.get("booked_usd"),
    }


def build_report(records: list[dict[str, Any]], *, approved_shots: Iterable[str] | None = None,
                 include_calls: bool = False, truncated: bool = False) -> dict[str, Any]:
    """The project report from its ledger records. ``approved_shots``: the shot ids whose keyframe the person approved
    (None when not known); the cost per approved image then carries every draw of those shots, redraws and failed
    draws included."""
    records = [r for r in records if isinstance(r, dict)]
    total = _Bucket()
    for record in records:
        total.add(record)
    keyframes = [r for r in records if r.get("task_type") in KEYFRAME_TASKS]
    videos = [r for r in records if r.get("task_type") in VIDEO_TASKS]
    by_shot_keyframe = _group(keyframes, lambda r: r.get("shot_id") or "(no shot)")
    drawn = sum(1 for r in keyframes if r.get("status") == cost_ledger.COMPLETED)
    keyframe_cost = sum(_cost(r) for r in keyframes)
    rendered = sum(1 for r in videos if r.get("status") == cost_ledger.COMPLETED)
    video_cost = sum(_cost(r) for r in videos)
    video_seconds = sum(_num(r.get("seconds")) for r in videos if r.get("status") == cost_ledger.COMPLETED)

    approved: dict[str, Any] | None = None
    if approved_shots is not None:
        shots = sorted(set(approved_shots))
        cost = sum(_cost(r) for r in keyframes if r.get("shot_id") in set(shots))
        approved = {
            "approved_images": len(shots),
            "cost_usd": round(cost, 6),
            "cost_per_approved_image_usd": round(cost / len(shots), 6) if shots else None,
            # what keyframes cost that never became an approved picture (other shots, unapproved draws)
            "unapproved_keyframe_cost_usd": round(keyframe_cost - cost, 6),
        }

    report: dict[str, Any] = {
        "schema": "cost_report.v1",
        "totals": total.as_dict(),
        "estimate_vs_actual": {
            "actual_usd": round(total.actual, 6),
            "estimated_usd": round(total.estimated, 6),
            "actual_share": round(total.actual / total.cost, 4) if total.cost else None,
            "by_cost_source": _group(records, lambda r: r.get("cost_source") or cost_ledger.UNKNOWN),
        },
        "retries_and_failures": {
            "retry_calls": total.retries,
            "retry_cost_usd": round(total.retry_cost, 6),
            "failed_calls": total.failed,
            "failed_cost_usd": round(total.failed_cost, 6),
            "unknown_exposure_calls": total.unknown_exposure,
            "by_status": _group(records, lambda r: r.get("status") or cost_ledger.COMPLETED),
        },
        "by_provider": _group(records, lambda r: r.get("provider") or "unknown"),
        "by_model": _group(records, lambda r: r.get("model") or "(no model)"),
        "by_task": _group(records, lambda r: r.get("task_type") or "(no task)"),
        "by_scene": _group(records, lambda r: r.get("scene_id") or "(no scene)"),
        "by_shot": _group(records, lambda r: r.get("shot_id") or "(no shot)"),
        "by_job": _group(records, lambda r: r.get("job_id") or "(no job)"),
        "keyframes": {
            "drawn": drawn,
            "cost_usd": round(keyframe_cost, 6),
            "cost_per_drawn_keyframe_usd": round(keyframe_cost / drawn, 6) if drawn else None,
            "by_shot": by_shot_keyframe,
        },
        "approved_images": approved,
        "videos": {
            "rendered_clips": rendered,
            "seconds": round(video_seconds, 3),
            "cost_usd": round(video_cost, 6),
            "cost_per_clip_usd": round(video_cost / rendered, 6) if rendered else None,
            "cost_per_second_usd": round(video_cost / video_seconds, 6) if video_seconds else None,
        },
        "pricing_versions": sorted({str(r.get("pricing_version")) for r in records if r.get("pricing_version")}),
        # True when the read stopped at ``MAX_RECORDS``: the totals are then a lower bound.
        "truncated": truncated,
    }
    if include_calls:
        report["calls"] = [call_row(r) for r in sorted(records, key=lambda r: str(r.get("created_at") or ""))]
    return report


def reconciliation(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Daily totals per provider and model, with the request ids, to compare with the provider's billing export
    (which bills by day, model and request). Only charged records count towards the totals; failed ones that may have
    been billed are listed apart so a difference can be traced."""
    rows: dict[tuple[str, str, str], dict[str, Any]] = {}
    for record in records:
        if not isinstance(record, dict):
            continue
        day = str(record.get("created_date") or str(record.get("created_at") or "")[:10] or "unknown")
        key = (day, str(record.get("provider") or "unknown"), str(record.get("model") or "(no model)"))
        row = rows.setdefault(key, {
            "date": key[0], "provider": key[1], "model": key[2], "calls": 0, "cost_usd": 0.0, "actual_usd": 0.0,
            "input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0, "seconds": 0.0, "characters": 0,
            "request_ids": [], "unknown_exposure_request_ids": [], "uncharged_failures": 0,
        })
        status = record.get("status") or cost_ledger.COMPLETED
        request_id = record.get("provider_request_id")
        if status == cost_ledger.FAILED_UNKNOWN:
            if request_id:
                row["unknown_exposure_request_ids"].append(request_id)
            continue
        if status == cost_ledger.FAILED_UNCHARGED:
            row["uncharged_failures"] += 1
            continue
        row["calls"] += 1
        row["cost_usd"] += _cost(record)
        if record.get("actual_cost_usd") is not None:
            row["actual_usd"] += _num(record["actual_cost_usd"])
        row["input_tokens"] += int(_num(record.get("input_tokens")))
        row["cached_input_tokens"] += int(_num(record.get("cached_input_tokens")))
        row["output_tokens"] += int(_num(record.get("output_tokens"))) + int(_num(record.get("video_tokens")))
        row["seconds"] += _num(record.get("seconds"))
        row["characters"] += int(_num(record.get("characters")))
        if request_id:
            row["request_ids"].append(request_id)
    out = []
    for key in sorted(rows):
        row = rows[key]
        row["cost_usd"] = round(row["cost_usd"], 6)
        row["actual_usd"] = round(row["actual_usd"], 6)
        row["seconds"] = round(row["seconds"], 3)
        row["request_ids"] = sorted(set(row["request_ids"]))
        row["unknown_exposure_request_ids"] = sorted(set(row["unknown_exposure_request_ids"]))
        out.append(row)
    return out


# ---------------------------------------------------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------------------------------------------------


# The most records one report reads (a project's whole video is a few thousand calls); past it the report says so.
MAX_RECORDS = 20_000


async def _read(query: Any, limit: int) -> tuple[list[dict[str, Any]], bool]:
    records = [snap.to_dict() or {} async for snap in query.limit(limit + 1).stream()]
    return records[:limit], len(records) > limit


async def project_records(project_id: str, *, db: Any = None,
                          limit: int = MAX_RECORDS) -> tuple[list[dict[str, Any]], bool]:
    """The ledger records of ``project_id`` (one equality filter: no composite index needed), at most ``limit``, and
    whether there were more."""
    client = db if db is not None else cost_ledger.get_db()
    return await _read(client.collection(cost_ledger.COLLECTION).where("project_id", "==", project_id), limit)


async def day_records(day: str, *, db: Any = None, limit: int = MAX_RECORDS) -> tuple[list[dict[str, Any]], bool]:
    """The ledger records written on ``day`` (YYYY-MM-DD, UTC), all projects, at most ``limit``, and whether there
    were more: the reconciliation view's input."""
    client = db if db is not None else cost_ledger.get_db()
    return await _read(client.collection(cost_ledger.COLLECTION).where("created_date", "==", day), limit)


def _when(value: Any) -> str:
    """A stored time as sortable text (a Firestore timestamp or an ISO string); "" when there is none."""
    if value is None:
        return ""
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


async def approved_shot_ids(project_id: str, *, db: Any = None) -> set[str] | None:
    """The shots of ``project_id`` whose keyframe is approved in the latest storyboard that holds the shot (by the
    storyboard's ``createdAt``, across ``projects/{p}/rc3Runs/*/directions/*/storyboards/*/frames/*``): an approval in
    an older storyboard the run moved on from does not count. None when they cannot be read (the report then says the
    approved-image cost is not known rather than guessing it)."""
    try:
        client = db if db is not None else cost_ledger.get_db()
        latest: dict[str, tuple[str, bool]] = {}
        runs = client.collection("projects").document(project_id).collection("rc3Runs")
        async for run in runs.stream():
            async for direction in run.reference.collection("directions").stream():
                async for board in direction.reference.collection("storyboards").stream():
                    when = _when((board.to_dict() or {}).get("createdAt"))
                    async for frame in board.reference.collection("frames").stream():
                        approved = bool((frame.to_dict() or {}).get("approval"))
                        if frame.id not in latest or when >= latest[frame.id][0]:
                            latest[frame.id] = (when, approved)
        return {shot for shot, (_, approved) in latest.items() if approved}
    except Exception:
        return None
