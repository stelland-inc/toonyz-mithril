"""Unit tests for the pure QA-report rollup (#657 path A → #664)."""

from datetime import datetime, timedelta, timezone

from app.core.qa_rollup import rollup_qa_reports

NOW = datetime(2026, 7, 24, 12, 0, 0, tzinfo=timezone.utc)
START = NOW - timedelta(days=7)
END = NOW


def _job(
    *,
    status="completed",
    jtype="direction_analysis",
    ts=None,
    items=None,
    repaired=None,
    with_report=True,
) -> dict:
    d = {
        "status": status,
        "type": jtype,
        "completed_at": ts if ts is not None else NOW - timedelta(hours=1),
    }
    if with_report:
        d["qa_report"] = {
            "items": items if items is not None else [],
            "repaired": repaired if repaired is not None else [],
        }
    return d


def _item(item, status, label=None):
    return {"item": item, "label": label or item, "status": status}


def test_empty_input():
    out = rollup_qa_reports([], START, END)
    assert out["jobs_scanned"] == 0
    assert out["jobs_with_report"] == 0
    assert out["repaired_total"] == 0
    assert out["rules"] == []
    assert out["window"] == {"start": START.isoformat(), "end": END.isoformat()}


def test_fail_rate_excludes_not_applicable():
    jobs = [
        _job(items=[_item("banned_words", "fail")]),
        _job(items=[_item("banned_words", "fail")]),
        _job(items=[_item("banned_words", "pass")]),
        _job(items=[_item("banned_words", "not_applicable")]),
    ]
    out = rollup_qa_reports(jobs, START, END)
    assert out["jobs_scanned"] == 4
    assert out["jobs_with_report"] == 4
    (rule,) = out["rules"]
    assert rule["fail"] == 2
    assert rule["pass"] == 1
    assert rule["not_applicable"] == 1
    assert rule["total"] == 4
    # fail / (pass + fail) = 2 / 3, not_applicable excluded from denominator
    assert abs(rule["fail_rate"] - 2 / 3) < 1e-9


def test_only_completed_counted():
    jobs = [
        _job(status="failed", items=[_item("x", "fail")]),
        _job(status="generating", items=[_item("x", "fail")]),
        _job(status="completed", items=[_item("x", "pass")]),
    ]
    out = rollup_qa_reports(jobs, START, END)
    assert out["jobs_scanned"] == 1
    assert out["rules"][0]["pass"] == 1


def test_window_filter():
    jobs = [
        _job(ts=NOW - timedelta(days=1), items=[_item("x", "fail")]),   # in
        _job(ts=NOW - timedelta(days=30), items=[_item("x", "fail")]),  # out (old)
        _job(ts=NOW + timedelta(days=1), items=[_item("x", "fail")]),   # out (future)
    ]
    out = rollup_qa_reports(jobs, START, END)
    assert out["jobs_scanned"] == 1


def test_window_filter_iso_string_timestamps():
    # Job docs persist timestamps as ISO strings, not datetimes — the window
    # filter must still apply, or every range returns an identical rollup.
    jobs = [
        _job(ts=(NOW - timedelta(days=1)).isoformat(), items=[_item("x", "fail")]),
        _job(ts=(NOW - timedelta(days=30)).isoformat(), items=[_item("x", "fail")]),
        _job(ts=(NOW - timedelta(days=30)).isoformat().replace("+00:00", "Z"),
             items=[_item("x", "fail")]),
        _job(ts="not-a-timestamp", items=[_item("x", "fail")]),  # unparseable: kept
    ]
    out = rollup_qa_reports(jobs, START, END)
    assert out["jobs_scanned"] == 2


def test_job_type_filter_and_grouping():
    jobs = [
        _job(jtype="direction_analysis", items=[_item("banned", "fail")]),
        _job(jtype="story_adaptation", items=[_item("banned", "pass")]),
    ]
    # Filtered to one type
    out = rollup_qa_reports(jobs, START, END, job_type="direction_analysis")
    assert out["jobs_scanned"] == 1
    assert len(out["rules"]) == 1
    assert out["rules"][0]["job_type"] == "direction_analysis"

    # Unfiltered: same rule name under two types stays separate
    out_all = rollup_qa_reports(jobs, START, END)
    assert out_all["jobs_scanned"] == 2
    assert len(out_all["rules"]) == 2


def test_repaired_total_and_missing_report():
    jobs = [
        _job(items=[_item("x", "pass")], repaired=[{"field": "a"}, {"field": "b"}]),
        _job(with_report=False),  # completed but no qa_report attached
    ]
    out = rollup_qa_reports(jobs, START, END)
    assert out["jobs_scanned"] == 2       # both completed + in window
    assert out["jobs_with_report"] == 1   # only one carries a report
    assert out["repaired_total"] == 2


def test_rules_sorted_by_fail_rate_desc():
    jobs = [
        _job(items=[_item("low", "fail"), _item("low", "pass")]),   # will add more passes
        _job(items=[_item("low", "pass"), _item("high", "fail")]),
        _job(items=[_item("low", "pass"), _item("high", "fail")]),
    ]
    out = rollup_qa_reports(jobs, START, END)
    items = [r["item"] for r in out["rules"]]
    assert items[0] == "high"  # 100% fail sorts before "low"
    assert out["rules"][0]["fail_rate"] >= out["rules"][1]["fail_rate"]


def test_naive_timestamp_treated_as_utc():
    naive = datetime(2026, 7, 24, 11, 0, 0)  # no tzinfo, inside window
    jobs = [_job(ts=naive, items=[_item("x", "fail")])]
    out = rollup_qa_reports(jobs, START, END)
    assert out["jobs_scanned"] == 1
