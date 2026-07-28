"""Unit tests for the pure judge-verdict rollup (#672 -> #683)."""

from datetime import datetime, timedelta, timezone

from app.core.judge_rollup import rollup_judge_verdicts

NOW = datetime(2026, 7, 24, 12, 0, 0, tzinfo=timezone.utc)
START = NOW - timedelta(days=7)
END = NOW


def _entry(
    *,
    gate="gate4_story_break",
    job_type="story_adaptation",
    verdict="pass",
    sampled=True,
    ts=None,
) -> dict:
    return {
        "gate": gate,
        "job_type": job_type,
        "verdict": verdict,
        "sampled": sampled,
        "evaluated_at": (ts if ts is not None else NOW - timedelta(hours=1)).isoformat(),
        "reason": None,
        "model": "gemini-2.5-pro",
        "details": None,
    }


def test_empty_input():
    out = rollup_judge_verdicts([], START, END)
    assert out["verdicts_scanned"] == 0
    assert out["gates"] == []
    assert out["window"] == {"start": START.isoformat(), "end": END.isoformat()}


def test_single_gate_counts():
    entries = [
        _entry(verdict="pass"),
        _entry(verdict="pass"),
        _entry(verdict="fail"),
        _entry(verdict="not_applicable"),
        _entry(verdict="needs_human_review"),
        _entry(verdict="error"),
    ]
    out = rollup_judge_verdicts(entries, START, END)
    assert out["verdicts_scanned"] == 6
    (bucket,) = out["gates"]
    assert bucket["pass"] == 2
    assert bucket["fail"] == 1
    assert bucket["not_applicable"] == 1
    assert bucket["needs_human_review"] == 1
    assert bucket["error"] == 1
    assert bucket["sample_size"] == 6
    # fire_rate = fail / (pass + fail) = 1 / 3
    assert abs(bucket["fire_rate"] - 1 / 3) < 1e-9


def test_multiple_gates_and_job_types_grouped_separately():
    entries = [
        _entry(gate="gate2_episode_range", job_type="story_splitter", verdict="fail"),
        _entry(gate="gate2_episode_range", job_type="story_splitter", verdict="pass"),
        _entry(gate="gate4_story_break", job_type="story_adaptation", verdict="pass"),
    ]
    out = rollup_judge_verdicts(entries, START, END)
    assert out["verdicts_scanned"] == 3
    assert len(out["gates"]) == 2
    keys = {(b["job_type"], b["gate"]) for b in out["gates"]}
    assert keys == {
        ("story_splitter", "gate2_episode_range"),
        ("story_adaptation", "gate4_story_break"),
    }


def test_gate_filter():
    entries = [
        _entry(gate="gate2_episode_range", verdict="fail"),
        _entry(gate="gate4_story_break", verdict="fail"),
    ]
    out = rollup_judge_verdicts(entries, START, END, gate="gate4_story_break")
    assert out["verdicts_scanned"] == 1
    assert len(out["gates"]) == 1
    assert out["gates"][0]["gate"] == "gate4_story_break"


def test_window_filter():
    entries = [
        _entry(ts=NOW - timedelta(days=1)),  # in
        _entry(ts=NOW - timedelta(days=30)),  # out (old)
        _entry(ts=NOW + timedelta(days=1)),  # out (future)
    ]
    out = rollup_judge_verdicts(entries, START, END)
    assert out["verdicts_scanned"] == 1


def test_missing_timestamp_included():
    entry = _entry()
    del entry["evaluated_at"]
    out = rollup_judge_verdicts([entry], START, END)
    assert out["verdicts_scanned"] == 1


def test_skipped_when_sampled_false():
    entries = [_entry(sampled=False, verdict=None)]
    out = rollup_judge_verdicts(entries, START, END)
    (bucket,) = out["gates"]
    assert bucket["skipped"] == 1
    assert bucket["sample_size"] == 1
    assert bucket["pass"] == 0
    assert bucket["fail"] == 0


def test_unknown_verdict_bucketed_separately():
    entries = [_entry(verdict=None), _entry(verdict="something_else")]
    out = rollup_judge_verdicts(entries, START, END)
    (bucket,) = out["gates"]
    assert bucket["unknown"] == 2
    assert bucket["sample_size"] == 2


def test_fire_rate_excludes_non_pass_fail_buckets():
    entries = [
        _entry(verdict="fail"),
        _entry(verdict="not_applicable"),
        _entry(verdict="needs_human_review"),
        _entry(verdict="error"),
        _entry(sampled=False, verdict=None),
    ]
    out = rollup_judge_verdicts(entries, START, END)
    (bucket,) = out["gates"]
    # Only one fail, zero passes -> fail / (pass+fail) == 1/1 == 1.0
    assert bucket["fire_rate"] == 1.0


def test_gates_sorted_by_fire_rate_desc():
    entries = [
        _entry(gate="low", verdict="fail"),
        _entry(gate="low", verdict="pass"),
        _entry(gate="low", verdict="pass"),
        _entry(gate="high", verdict="fail"),
        _entry(gate="high", verdict="pass"),
    ]
    out = rollup_judge_verdicts(entries, START, END)
    gates = [b["gate"] for b in out["gates"]]
    assert gates[0] == "high"
    assert out["gates"][0]["fire_rate"] >= out["gates"][1]["fire_rate"]


def test_naive_timestamp_treated_as_utc():
    entry = _entry(ts=NOW - timedelta(hours=1))
    entry["evaluated_at"] = (NOW - timedelta(hours=1)).replace(tzinfo=None).isoformat()
    out = rollup_judge_verdicts([entry], START, END)
    assert out["verdicts_scanned"] == 1
