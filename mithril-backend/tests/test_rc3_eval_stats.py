"""Pure statistics of the RC3 eval noise study (#1075 M1, S6)."""

from __future__ import annotations

import math

import pytest

from scripts.rc3_eval import stats


def test_case_variance_is_sample_variance() -> None:
    assert stats.case_variance([1, 2, 3, 4]) == pytest.approx(5 / 3)
    assert stats.case_variance([0.5, None, 0.7]) == pytest.approx(0.02)


def test_case_variance_needs_two_values() -> None:
    assert stats.case_variance([0.5]) is None
    assert stats.case_variance([None, 0.5]) is None
    assert stats.case_variance([]) is None


def test_zero_spread_is_zero_not_none() -> None:
    assert stats.case_variance([0.8, 0.8, 0.8]) == pytest.approx(0.0, abs=1e-12)


def test_pooled_variance_weights_by_degrees_of_freedom() -> None:
    # var 5/3 with 3 dof, var 4 with 2 dof -> (5 + 8) / 5
    assert stats.pooled_variance([[1, 2, 3, 4], [1, 3, 5]]) == pytest.approx(13 / 5)


def test_pooled_variance_leaves_out_single_repeat_cases() -> None:
    assert stats.pooled_variance([[1, 2, 3, 4], [9]]) == pytest.approx(5 / 3)
    assert stats.pooled_variance([[9], [None, 1]]) is None


def test_pooled_variance_of_constant_metric_is_zero() -> None:
    assert stats.pooled_variance([[1, 1, 1], [0, 0]]) == 0.0


def test_standard_error() -> None:
    assert stats.standard_error(0.04, 1, 1, 4) == pytest.approx(math.sqrt(0.02))
    assert stats.standard_error(0.04, 5, 5, 10) == pytest.approx(math.sqrt(0.04 * 0.4 / 10))
    with pytest.raises(ValueError):
        stats.standard_error(0.04, 0, 1, 4)


def test_within_noise_and_detectable_change() -> None:
    assert stats.within_noise(0.196, 0.1)
    assert stats.within_noise(-0.196, 0.1)
    assert not stats.within_noise(0.2, 0.1)
    assert stats.detectable_change(0.1) == pytest.approx(0.28)


def test_judge_share() -> None:
    assert stats.judge_share(0.01, 0.04) == pytest.approx(0.25)
    assert stats.judge_share(0.05, 0.04) == 1.0  # capped
    assert stats.judge_share(0.0, 0.0) is None
    assert stats.judge_share(None, 0.04) is None


def test_metric_value_and_direction() -> None:
    assert stats.metric_value("length", 1.2) == pytest.approx(0.2)
    assert stats.metric_value("length", 0.8) == pytest.approx(0.2)
    assert stats.metric_value("questions", 0.7) == 0.7
    assert stats.metric_value("ending", None) is None
    assert stats.DIRECTION["questions"] == "higher"
    assert stats.DIRECTION["must_not"] == "lower"
    assert stats.DIRECTION["length"] == "lower"


def test_every_report_metric_has_a_direction() -> None:
    from scripts.rc3_eval.report import METRICS

    assert {key for key, _, _ in METRICS} == set(stats.DIRECTION)


def test_verdict_reads_direction() -> None:
    assert stats.verdict("questions", 0.3, 0.1) == "better"
    assert stats.verdict("questions", -0.3, 0.1) == "worse"
    assert stats.verdict("must_not", 3, 1) == "worse"
    assert stats.verdict("must_not", -3, 1) == "better"
    assert stats.verdict("questions", 0.1, 0.1) == "within noise"
    assert stats.verdict("questions", 0.9, None) == "within noise"
    assert stats.verdict("questions", 0.5, 0.0) == "better"


# -- re-judge guards (#1075 J4) -------------------------------------------------------------------------------


def _rejudge_inputs() -> tuple[dict, dict]:
    record = {"script_digest": "s1", "case_digest": "c1"}
    run = {"script": {"scenes": []}, "views": {"scriptDigest": "s1"}}
    return record, run


def test_rejudge_skip_reason_none_when_nothing_changed() -> None:
    from scripts.rc3_eval.rejudge import skip_reason

    record, run = _rejudge_inputs()
    assert skip_reason(record, run, "c1") is None


def test_rejudge_skip_reasons() -> None:
    from scripts.rc3_eval.rejudge import skip_reason

    record, run = _rejudge_inputs()
    assert skip_reason(record, None, "c1") == "run not found"
    assert skip_reason(record, {**run, "script": {}}, "c1") == "run has no script"
    assert skip_reason(record, {**run, "views": {"scriptDigest": "s2"}}, "c1") == "script changed"
    assert skip_reason(record, run, "c2") == "case changed"
    assert skip_reason(record, run, None) == "case not found"
    assert skip_reason({"script_digest": "s1"}, run, "c1") == "no case digest recorded"


def test_rejudge_judging_keeps_k1_and_must_not_count() -> None:
    from scripts.rc3_eval.rejudge import judging

    assert judging({"score": 0.75, "must_not_violations": [{}, {}]}) == {"questions": 0.75, "must_not": 2}


def test_rejudge_refuses_changed_judge_prompts() -> None:
    from scripts.rc3_eval.rejudge import prompt_mismatch

    current = {"rc3_eval_answer": "v2", "rc3_eval_grade": "v1"}
    assert prompt_mismatch({"rc3_eval_answer": "v2", "rc3_eval_grade": "v1"}, current) == []
    assert prompt_mismatch({"rc3_eval_answer": "v1", "rc3_eval_grade": "v1"}, current) == ["rc3_eval_answer v1 -> v2"]
    assert prompt_mismatch(None, current) == [
        "rc3_eval_answer unrecorded -> v2",
        "rc3_eval_grade unrecorded -> v1",
    ]


# -- case digest and per-case loading (#1075 J4) ---------------------------------------------------------------


def _copy_case(tmp_path, name: str = "narin_ep01"):
    import shutil

    from scripts.rc3_eval.case import CASE_ROOTS

    root = tmp_path / "cases"
    shutil.copytree(CASE_ROOTS[0] / name, root / name)
    return root, root / name


def test_case_digest_is_stable_and_sees_whitespace(tmp_path) -> None:
    from scripts.rc3_eval.case import case_digest

    _, case_dir = _copy_case(tmp_path)
    first = case_digest(case_dir)
    assert case_digest(case_dir) == first
    path = case_dir / "case.yaml"
    path.write_text(path.read_text(encoding="utf-8") + " \n", encoding="utf-8")
    assert case_digest(case_dir) != first


def test_case_digest_covers_source_and_glossary(tmp_path) -> None:
    from scripts.rc3_eval.case import case_digest

    _, case_dir = _copy_case(tmp_path)
    first = case_digest(case_dir)
    for name in ("source.txt", "glossary.json"):
        path = case_dir / name
        original = path.read_bytes()
        path.write_bytes(original + b"\n")
        assert case_digest(case_dir) != first, name
        path.write_bytes(original)
    assert case_digest(case_dir) == first


def test_rejudge_load_one_skips_a_missing_or_broken_case(tmp_path) -> None:
    from scripts.rc3_eval.rejudge import load_one

    root, case_dir = _copy_case(tmp_path)
    case, reason = load_one("narin_ep01", [root])
    assert reason is None and case.case_id == "narin_ep01"

    assert load_one("gone_ep01", [root]) == (None, "case not found")

    (case_dir / "glossary.json").write_text("{not json", encoding="utf-8")
    case, reason = load_one("narin_ep01", [root])
    assert case is None and reason.startswith("case does not load:")
