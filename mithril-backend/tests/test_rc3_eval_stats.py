"""Pure statistics of the RC3 eval noise study (#1075 M1, S6)."""

from __future__ import annotations

import math
from pathlib import Path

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

    fixture = Path(__file__).parent / "fixtures" / "rc3_eval" / name  # fixed copy, not the case under review
    root = tmp_path / "cases"
    shutil.copytree(fixture, root / name)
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


# -- noise table (#1075 M2-M4, S4) ----------------------------------------------------------------------------


def _scores(q: float, must_not: int = 0, ratio: float = 1.0) -> dict:
    return {
        "questions": {"score": q, "must_not_violations": ["x"] * must_not},
        "moments": {"score": 0.5}, "locked_lines": {"score": None}, "ending": {"score": 1.0},
        "length": {"ratio": ratio}, "errors": {"total": 2},
    }


def _results(cases: dict[str, list[float]], draft: bool = False, **inputs) -> dict:
    base = {"judge_model": "j", "script_models": ["m"], "prompt_versions": {"a": ["1"]}, "config": {},
            "eval_prompt_versions": {"rc3_eval_answer": "v1", "rc3_eval_grade": "v1"}}
    runs = [
        {"case_id": c, "genre": "g", "draft": draft, "repeat": i, "run_id": f"{c}{i}", "status": "scored",
         "case_digest": f"digest-{c}", "scores": _scores(q)}
        for c, qs in cases.items() for i, q in enumerate(qs, 1)
    ]
    return {"inputs": {**base, **inputs}, "runs": runs}


def test_noise_keeps_matching_runs_and_names_what_differs() -> None:
    from scripts.rc3_eval import noise

    loaded = [("a", _results({"c": [0.5, 0.7]}), None), ("b", _results({"c": [0.5]}, judge_model="k"), None),
              ("c", _results({"c": [0.6]}), None)]
    kept, left_out = noise.keep_matching(loaded)
    assert [n for n, _, _ in kept] == ["a", "c"]
    assert left_out == [("b", ["judge model"])]


def test_noise_pooled_sd_and_detectable_change() -> None:
    from scripts.rc3_eval import noise

    loaded = [("a", _results({"c1": [0.4, 0.6], "c2": [0.5, 0.5, 0.5]}), None)]
    values, judged, _, _ = noise.collect(loaded, include_drafts=False)
    row = noise.build_table(values, judged)["questions"]
    # c1 variance 0.02 (1 dof), c2 variance 0 (2 dof) -> 0.02 / 3
    assert row["pooled_variance"] == pytest.approx(0.02 / 3)
    assert row["cases"] == 2
    se = math.sqrt(0.02 / 3 * 2 / 2)
    assert row["detectable_change"]["1"] == pytest.approx(2.8 * se)
    assert row["judge_share"] is None  # no re-judge
    assert noise.build_table(values, judged)["ending"]["pooled_sd"] == 0.0


def test_noise_judge_share_uses_rejudges_only_for_k1_k2() -> None:
    from scripts.rc3_eval import noise

    res = _results({"c": [0.4, 0.6]})
    rejudge = {"judge_model": "j", "eval_prompt_versions": res["inputs"]["eval_prompt_versions"], "runs": [
        {"case_id": "c", "repeat": 1, "run_id": "c1", "judgings": [{"questions": 0.4, "must_not": 0}]},
    ]}
    values, judged, _, _ = noise.collect([("a", res, rejudge)], include_drafts=False)
    table = noise.build_table(values, judged)
    assert table["questions"]["judge_share"] == pytest.approx(0.0)  # judgings agree
    assert table["ending"]["judge_share"] == 0.0  # by construction

    other = {**rejudge, "judge_model": "other"}  # a different judge is not this study's judge noise
    values, judged, _, _ = noise.collect([("a", res, other)], include_drafts=False)
    assert noise.build_table(values, judged)["questions"]["judge_share"] is None


def test_noise_drafts_are_dropped_unless_asked_and_never_written() -> None:
    from scripts.rc3_eval import noise

    loaded = [("a", _results({"d": [0.4, 0.6]}, draft=True), None)]
    assert noise.collect(loaded, include_drafts=False)[0] == {}
    values, _, drafts, _ = noise.collect(loaded, include_drafts=True)
    assert drafts == {"d"} and "d" in values
    assert "draft" in noise.write_refusal(values, drafts_in_use=True)


def test_noise_write_needs_five_cases_with_five_repeats() -> None:
    from scripts.rc3_eval import noise

    five = {f"c{i}": [0.1 * i, 0.5, 0.6, 0.7, 0.8] for i in range(5)}
    values, _, _, _ = noise.collect([("a", _results(five), None)], include_drafts=False)
    assert noise.write_refusal(values, drafts_in_use=False) is None
    four = dict(list(five.items())[:4])
    values, _, _, _ = noise.collect([("a", _results(four), None)], include_drafts=False)
    assert "at least 5" in noise.write_refusal(values, drafts_in_use=False)
    short = {**four, "c9": [0.1, 0.2, 0.3]}
    values, _, _, _ = noise.collect([("a", _results(short), None)], include_drafts=False)
    assert "4 approved" in noise.write_refusal(values, drafts_in_use=False)


def test_noise_render_names_left_out_runs() -> None:
    from scripts.rc3_eval import noise

    values, judged, _, _ = noise.collect([("a", _results({"c": [0.4, 0.6]}), None)], include_drafts=False)
    text = noise.render(noise.build_table(values, judged), [("b", ["judge model"])], {"c": 2})
    assert "Left out (b): inputs differ in judge model." in text and "| Questions |" in text


# -- report reads the noise (#1075 E1, S15) -----------------------------------------------------------------


def _side(means: dict, runs: int, key: str = "scored") -> dict:
    full = {k: None for k in ("questions", "must_not", "moments", "locked_lines", "ending", "length", "errors")}
    return {"genre": "g", "draft": False, "runs": runs, "scored": runs, key: runs, "means": {**full, **means}}


def _noise(var: float | None = 0.02, **inputs) -> dict:
    base = {"judge_model": "j", "script_models": ["m"], "prompt_versions": {}, "config": {},
            "eval_prompt_versions": {}}
    return {"inputs": {**base, **inputs}, "metrics": {"questions": {"pooled_variance": var},
                                                      "must_not": {"pooled_variance": var}}}


def _diff(old_q: float, new_q: float, noise: dict | None, runs: int = 5) -> dict:
    from scripts.rc3_eval import report

    baseline = {"cases": {"c": {**_side({"questions": old_q}, runs), "case_digest": None}}}
    summary = {"cases": {"c": _side({"questions": new_q}, runs)}}
    return report.diff_rows(summary, baseline, noise)[1]["cells"]["questions"]


def test_report_diff_reads_better_worse_and_within_noise() -> None:
    noise = _noise()  # SE with 5 runs each, one case: sqrt(0.02 * 0.4) = 0.089; 1.96 SE = 0.175
    assert _diff(0.40, 0.70, noise)["verdict"] == "better"
    assert _diff(0.70, 0.40, noise)["verdict"] == "worse"
    assert _diff(0.50, 0.60, noise)["verdict"] == "within noise"
    assert _diff(0.50, 0.60, None)["verdict"] is None  # no table: only the 10% mark


def test_report_diff_reads_must_not_and_length_by_their_direction() -> None:
    from scripts.rc3_eval import report

    noise = _noise()
    baseline = {"cases": {"c": {**_side({"must_not": 0.0}, 5), "case_digest": None}}}
    summary = {"cases": {"c": _side({"must_not": 1.0}, 5)}}
    assert report.diff_rows(summary, baseline, noise)[1]["cells"]["must_not"]["verdict"] == "worse"
    assert report.diff_rows(summary, baseline, noise)[1]["cells"]["questions"] is None


def test_report_diff_more_runs_narrow_the_noise() -> None:
    noise = _noise()
    assert _diff(0.50, 0.65, noise, runs=1)["verdict"] == "within noise"  # SE 0.2
    assert _diff(0.50, 0.65, noise, runs=10)["verdict"] == "better"  # SE 0.063


def test_report_diff_metric_without_spread_keeps_the_ten_percent_rule() -> None:
    cell = _diff(0.50, 0.70, _noise(var=None))
    assert cell["verdict"] is None and cell["marked"] is True


def _render_with(noise: dict | None, repeats: int = 5) -> str:
    from scripts.rc3_eval import report

    cell = {**_side({"questions": 0.5}, 5), "contract": [], "codes": {}, "min": {"questions": 0.5},
            "max": {"questions": 0.5}}
    inputs = {"runner_git_sha": "x", "runner_git_dirty": False, "backend_url": "u", "backend_sha": "?",
              "config": {}, "script_models": ["m"], "judge_model": "j", "prompt_versions": {},
              "eval_prompt_versions": {}, "repeats": repeats}
    summary = {"cases": {"c": {**cell, "means": {**cell["means"], "questions": 0.7}}}, "genres": {},
               "overall": {"cases": 1, "means": {**cell["means"], "questions": 0.7}}, "codes": {}, "not_scored": 0}
    results = {"run_id": "r", "inputs": inputs, "summary": summary, "runs": []}
    baseline = {"written_from": "b", "inputs": inputs, "cases": {"c": {**cell, "case_digest": None}},
                "overall": {"cases": 1, "means": cell["means"]}}
    return report.render(results, baseline, noise)


def test_report_says_why_it_falls_back_to_the_ten_percent_rule() -> None:
    assert "there is no noise table yet" in _render_with(None)
    other = _render_with(_noise(judge_model="k"))
    assert "other inputs (judge model)" in other and "within noise" not in other
    assert "+0.20 better" in _render_with(_noise())


def test_noise_keeps_one_case_digest_and_names_the_runs_left_out() -> None:
    from scripts.rc3_eval import noise

    first = _results({"c": [0.4, 0.6]})
    edited = _results({"c": [0.9]})
    edited["runs"][0]["case_digest"] = "digest-edited"
    old = _results({"c": [0.1]})
    del old["runs"][0]["case_digest"]
    values, _, _, left_out = noise.collect([("a", first, None), ("b", edited, None), ("z", old, None)], False)
    assert values["c"]["questions"] == [0.4, 0.6]
    assert left_out == ["b: c #1 (case changed since digest-c)", "z: c #1 (no case digest recorded)"]
    text = noise.render(noise.build_table(values, {}), [], {"c": 2}, left_out)
    assert "Left out: b: c #1 (case changed since digest-c)." in text


def test_noise_tolerates_a_judging_without_a_score() -> None:
    from scripts.rc3_eval import noise

    res = _results({"c": [0.4, 0.6]})
    rejudge = {"judge_model": "j", "eval_prompt_versions": res["inputs"]["eval_prompt_versions"], "runs": [
        {"case_id": "c", "repeat": 1, "run_id": "c1", "judgings": [{"questions": None, "must_not": 0}]},
    ]}
    _, judged, _, _ = noise.collect([("a", res, rejudge)], include_drafts=False)
    assert judged["questions"] == [[0.4, None]]


def test_report_diff_metric_with_zero_spread_keeps_the_ten_percent_rule() -> None:
    cell = _diff(0.50, 0.70, _noise(var=0.0))
    assert cell["verdict"] is None and cell["marked"] is True


def test_report_diff_length_keeps_the_ten_percent_rule() -> None:
    from scripts.rc3_eval import report

    noise = {**_noise(), "metrics": {"length": {"pooled_variance": 0.0001}}}
    baseline = {"cases": {"c": {**_side({"length": 1.0}, 5), "case_digest": None}}}
    summary = {"cases": {"c": _side({"length": 1.5}, 5)}}
    cell = report.diff_rows(summary, baseline, noise)[1]["cells"]["length"]
    assert cell["verdict"] is None and cell["marked"] is True


def test_report_one_run_note_only_in_the_fallback() -> None:
    from scripts.rc3_eval import report

    assert report.NOISE_NOTE in _render_with(None, repeats=1)
    assert report.NOISE_NOTE in _render_with(_noise(judge_model="k"), repeats=1)
    text = _render_with(_noise(), repeats=1)
    assert report.NOISE_NOTE not in text and "read against the noise table" in text
