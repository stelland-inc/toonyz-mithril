"""Pure statistics of the RC3 eval noise study (#1075 M1, S6)."""

from __future__ import annotations

import json
import math
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest
import yaml

from scripts.rc3_eval import noise as noise_mod
from scripts.rc3_eval import objective as obj
from scripts.rc3_eval import pairs, stats, study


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


# -- week 4: protocol, objective, objective noise, pair draw (#1075 steps 6-9) ------------------------------------

REAL_OBJECTIVE = Path(__file__).resolve().parents[2] / "eval" / "data" / "rc3" / "objective"
PROTOCOL = {
    "version": 1, "agreed_on": "2026-12-14", "agreed_with": ["pd1"], "objective": "v1",
    "pairs": {"total": 40, "min_decisive": 30, "min_cases": 8, "cap_per_case": 5,
              "bands": {"small": 0.34, "medium": 0.33, "large": 0.33}, "cross_version_share": 0.25, "seed": 20261214},
    "thresholds": {"agreement": 0.75, "grading_exact": 0.70, "detectable_change_target": 0.05},
    "grading_sample": 30,
}


def _objective(**over) -> study.Objective:
    base = yaml.safe_load((REAL_OBJECTIVE / "v1.yaml").read_text(encoding="utf-8"))
    return study.Objective.model_validate({**base, **over})


def test_objective_v1_loads() -> None:
    o, _ = study.load_objective("v1", REAL_OBJECTIVE)
    assert o.version == 1 and o.status == "proposal" and o.guardrails == ["questions", "ending"]


@pytest.mark.parametrize("weights", [
    {"questions": 0.5, "moments": 0.6},  # sums to 1.1
    {"questions": 1.2, "moments": -0.2},  # negative
    {"questions": 0.5, "length": 0.5},  # length takes a penalty, not a weight
])
def test_objective_refuses_bad_weights(weights) -> None:
    with pytest.raises(ValueError):
        _objective(weights=weights)


def test_objective_refuses_unknown_guardrail_and_weighted_with_guardrails() -> None:
    with pytest.raises(ValueError):
        _objective(guardrails=["nope"])
    with pytest.raises(ValueError):
        _objective(form="weighted")  # v1 has guardrails


def test_protocol_refuses_inconsistent_fit_and_bands() -> None:
    study.Protocol.model_validate(PROTOCOL)
    with pytest.raises(ValueError):
        study.Protocol.model_validate({**PROTOCOL, "objective_fitted": True})
    bad = {**PROTOCOL["pairs"], "bands": {"small": 0.5, "medium": 0.5, "large": 0.5}}
    with pytest.raises(ValueError):
        study.Protocol.model_validate({**PROTOCOL, "pairs": bad})


def test_protocol_committed_follows_git(tmp_path, monkeypatch) -> None:
    repo = tmp_path
    (repo / "study").mkdir()
    (repo / "objective").mkdir()
    shutil.copy(REAL_OBJECTIVE / "v1.yaml", repo / "objective" / "v1.yaml")
    (repo / "study" / "protocol.yaml").write_text(yaml.safe_dump(PROTOCOL), encoding="utf-8")

    def git(*a):
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True,
                       capture_output=True)

    git("init", "-q")
    monkeypatch.setattr(study, "REPO_ROOT", repo)
    loaded = study.load_protocol(repo / "study" / "protocol.yaml", repo / "objective")
    assert study.protocol_committed(loaded)[0] is False  # never committed
    git("add", "."), git("commit", "-qm", "protocol")
    assert study.protocol_committed(loaded) == (True, "")
    digest = loaded.digest
    (repo / "study" / "protocol.yaml").write_text(yaml.safe_dump({**PROTOCOL, "grading_sample": 31}), encoding="utf-8")
    ok, why = study.protocol_committed(loaded)
    assert not ok and "uncommitted" in why
    assert study.load_protocol(repo / "study" / "protocol.yaml", repo / "objective").digest != digest


def test_objective_value_and_rescaled_weights() -> None:
    o = _objective()
    full = {"questions": 1.0, "moments": 0.5, "locked_lines": 0.5, "ending": 1.0, "must_not": 0.0, "length": 0.0}
    assert obj.value(o, full) == pytest.approx(0.4 + 0.1 + 0.1 + 0.2)
    # locked lines has nothing to check: its 0.2 is dropped and the other 0.8 rescaled (O3)
    missing = {**full, "locked_lines": None}
    assert obj.value(o, missing) == pytest.approx((0.4 + 0.1 + 0.2) / 0.8)
    assert obj.value(o, {k: None for k in full}) is None


def test_objective_penalties() -> None:
    o = _objective()
    base = {"questions": 1.0, "moments": 1.0, "locked_lines": 1.0, "ending": 1.0}
    assert obj.value(o, {**base, "must_not": 2.0}) == pytest.approx(1.0 - 0.10)
    assert obj.value(o, {**base, "length": 0.25}) == pytest.approx(1.0)  # inside the band
    assert obj.value(o, {**base, "length": 0.45}) == pytest.approx(1.0 - 0.5 * 0.2)


def _mv(q: float, ending: float = 1.0, moments: float = 0.5) -> dict:
    return {"questions": q, "moments": moments, "locked_lines": 0.5, "ending": ending, "must_not": 0.0, "length": 0.0}


def _noise_for(o: study.Objective, objective_var: float = 0.01, q_var: float = 0.01, end_var: float = 0.01) -> dict:
    return {"metrics": {"questions": {"pooled_variance": q_var}, "ending": {"pooled_variance": end_var}},
            "objective": {"version": o.version, "digest": study.objective_digest(o), "pooled_variance": objective_var}}


def _set(f, n_cases: int = 4, repeats: int = 5) -> dict:
    return {f"c{i}": [f(i, r) for r in range(repeats)] for i in range(n_cases)}


def test_objective_verdict_better_worse_within_noise() -> None:
    o = _objective()
    noise = _noise_for(o)
    base = _set(lambda i, r: _mv(0.5))
    # SE = sqrt(0.01 * (1/5 + 1/5) / 4) = 0.0316; the 1.96 SE limit is about 0.062
    assert obj.verdict(o, noise, base, _set(lambda i, r: _mv(0.55, moments=0.5)))["verdict"] == "within noise"
    up = obj.verdict(o, noise, base, _set(lambda i, r: _mv(0.9)))
    assert up["verdict"] == "better" and up["blocked_by"] == []
    down = obj.verdict(o, noise, _set(lambda i, r: _mv(0.9)), base)
    assert down["verdict"] == "worse"


def test_guardrail_crossing_overrides_a_better_value() -> None:
    o = _objective()
    noise = _noise_for(o)
    old = _set(lambda i, r: _mv(0.5, ending=1.0, moments=0.0))
    new = _set(lambda i, r: _mv(0.5, ending=0.7, moments=1.0))  # moments carry the value up, ending falls
    result = obj.verdict(o, noise, old, new)
    assert result["value"]["verdict"] == "better"
    assert result["verdict"] == "worse" and result["blocked_by"] == ["ending"]


def test_weighted_form_has_no_guardrails_and_unmeasured_guardrail_is_not_crossed() -> None:
    o = _objective(form="weighted", guardrails=[])
    old, new = _set(lambda i, r: _mv(0.5, ending=1.0, moments=0.0)), _set(lambda i, r: _mv(0.5, ending=0.7, moments=1.0))
    assert obj.verdict(o, _noise_for(o), old, new)["verdict"] == "better"
    g = _objective()
    noise = _noise_for(g)
    noise["metrics"]["ending"]["pooled_variance"] = None
    result = obj.verdict(g, noise, old, new)
    assert result["blocked_by"] == [] and result["guardrails"][1]["measured"] is False


def test_objective_verdict_refuses_noise_from_another_objective_version() -> None:
    o = _objective()
    noise = _noise_for(o)
    noise["objective"]["version"] = 2
    with pytest.raises(ValueError):
        obj.verdict(o, noise, _set(lambda i, r: _mv(0.5)), _set(lambda i, r: _mv(0.5)))


def test_objective_verdict_refuses_noise_from_the_same_version_with_other_weights() -> None:
    proposal = _objective()
    agreed = _objective(weights={"questions": 0.5, "moments": 0.2, "locked_lines": 0.1, "ending": 0.2})
    assert study.objective_digest(proposal) != study.objective_digest(agreed)
    with pytest.raises(ValueError):
        obj.verdict(agreed, _noise_for(proposal), _set(lambda i, r: _mv(0.5)), _set(lambda i, r: _mv(0.5)))


def test_repeats_for_target() -> None:
    # detectable(r) = 2.8 * sqrt(var * 2 / (r * n)); r >= 2 * var * (2.8 / target)^2 / n
    assert stats.repeats_for(0.01, 4, 0.10) == 4  # 3.92 -> 4
    assert stats.repeats_for(0.01, 4, 0.05) == 16  # 15.68 -> 16
    assert stats.repeats_for(0.0, 4, 0.05) == 1
    assert stats.repeats_for(1.0, 1, 0.01, max_runs=10) is None


def test_noise_objective_row_and_recommendation() -> None:
    o = _objective()
    values = {
        "c1": {"questions": [0.4, 0.6, 0.5], "moments": [0.5] * 3, "locked_lines": [None] * 3,
               "ending": [1.0] * 3, "must_not": [0.0] * 3, "length": [0.0] * 3, "errors": [0.0] * 3},
        "c2": {"questions": [0.5, 0.5, 0.5], "moments": [0.5] * 3, "locked_lines": [None] * 3,
               "ending": [1.0] * 3, "must_not": [0.0] * 3, "length": [0.0] * 3, "errors": [0.0] * 3},
    }
    row = noise_mod.objective_row(values, o)
    assert row["digest"] == study.objective_digest(o)
    assert row["version"] == 1 and row["cases"] == 2 and row["judge_share"] is None
    assert row["direction"] == "higher"
    # only questions moves, at weight 0.4 / 0.8 after rescaling: variance of case c1 = 0.01 * 0.25 = 0.0025
    assert row["pooled_variance"] == pytest.approx(0.0025 / 2)
    r = noise_mod.recommended_repeats(row, 0.05)
    assert r is not None
    assert noise_mod.recommended_repeats(row, 0.025) >= r  # a tighter target never needs fewer runs


# -- pair draw -------------------------------------------------------------------------------------------------------


def _pool(cases: int = 10, runs: int = 5) -> list[pairs.StudyRun]:
    return [
        pairs.StudyRun(f"case{c}", "g" if c % 2 else "h", f"proj{c}", f"c{c}r{r}", 0.3 + 0.07 * r + 0.01 * c)
        for c in range(cases) for r in range(runs)
    ]


def _cfg(**over) -> study.Pairs:
    return study.Pairs.model_validate({**PROTOCOL["pairs"], **over})


def _draw(pool=None, batch: int = 1, size: int = 20, existing=None, cross=None, cfg=None):
    pool = pool or _pool()
    return pairs.draw_pairs(pairs.candidates(pool, 0.1), cross or [], size=size, pairs_config=cfg or _cfg(),
                            batch=batch, existing=existing or [])


def test_band_of_and_counts() -> None:
    assert [pairs.band_of(x) for x in (0.0, 0.99, 1.0, 2.0, 2.01)] == ["small", "small", "medium", "medium", "large"]
    counts = pairs.band_counts(15, {"small": 0.34, "medium": 0.33, "large": 0.33})
    assert sum(counts.values()) == 15 and max(counts.values()) - min(counts.values()) <= 1
    assert sum(pairs.band_counts(7, {"small": 0.5, "medium": 0.3, "large": 0.2}).values()) == 7


def test_same_seed_same_pairs_other_seed_other_pairs() -> None:
    a, _ = _draw()
    b, _ = _draw()
    assert a == b
    c, _ = _draw(cfg=_cfg(seed=1))
    assert c != a


def test_draw_respects_cap_cases_bands_and_sides() -> None:
    drawn, notes = _draw(cfg=_cfg(cross_version_share=0.0))
    assert len(drawn) == 20 and notes == []
    per_case = Counter(p["case_id"] for p in drawn)
    assert max(per_case.values()) <= 5 and len(per_case) >= 8
    bands = Counter(p["band"] for p in drawn)
    assert all(abs(bands[b] - 20 * share) <= 1 for b, share in (("small", 0.34), ("medium", 0.33), ("large", 0.33)))
    assert len({frozenset(r["run_id"] for r in p["runs"]) for p in drawn}) == 20  # no pair twice
    assert {p["left"] for p in drawn} <= {r["run_id"] for p in drawn for r in p["runs"]}
    assert all(p["left"] == p["runs"][0]["run_id"] for p in drawn)


def test_second_batch_counts_the_first_towards_the_cap_and_never_repeats_a_pair() -> None:
    cfg = _cfg(cross_version_share=0.0)
    first, _ = _draw(cfg=cfg)
    flat = [{**p, "runs": [r["run_id"] for r in p["runs"]]} for p in first]
    second, _ = _draw(batch=2, existing=flat, cfg=cfg)
    both = [*first, *second]
    assert max(Counter(p["case_id"] for p in both).values()) <= 5
    assert len({frozenset(r["run_id"] for r in p["runs"]) for p in both}) == len(both)
    assert {p["id"] for p in first}.isdisjoint(p["id"] for p in second)


def test_draw_says_what_fell_short_and_cross_version() -> None:
    drawn, notes = _draw(pool=_pool(cases=2), cfg=_cfg(cross_version_share=0.0))  # 2 cases x cap 5 = 10 pairs
    assert len(drawn) <= 10 and any("no single pair left" in n for n in notes)
    _, notes = _draw(cfg=_cfg(cross_version_share=0.25))
    assert any("single-version pairs only" in n for n in notes)
    pool = _pool()
    variant = [pairs.StudyRun(r.case_id, r.genre, r.project_id, "v" + r.run_id, r.value - 0.2) for r in pool]
    drawn, _ = _draw(pool=pool, cross=pairs.candidates(pool, 0.1, variant))
    assert Counter(p["kind"] for p in drawn)["cross_version"] == 5


def test_cross_version_share_is_made_up_in_a_later_batch() -> None:
    pool = _pool()
    variant = [pairs.StudyRun(r.case_id, r.genre, r.project_id, "v" + r.run_id, r.value - 0.2) for r in pool]
    cross = pairs.candidates(pool, 0.1, variant)
    first, _ = _draw(pool=pool)  # the switch isn't on sandbox yet: no cross-version runs
    assert not any(p["kind"] == "cross_version" for p in first)
    flat = [{**p, "runs": [r["run_id"] for r in p["runs"]]} for p in first]
    second, _ = _draw(pool=pool, batch=2, existing=flat, cross=cross)
    assert Counter(p["kind"] for p in second)["cross_version"] == 10  # a quarter of all 40
    both_had = _draw(pool=pool, cross=cross)[0]
    flat = [{**p, "runs": [r["run_id"] for r in p["runs"]]} for p in both_had]
    again, _ = _draw(pool=pool, batch=2, existing=flat, cross=cross)
    assert Counter(p["kind"] for p in again)["cross_version"] == 5


def test_variant_run_of_an_edited_case_is_left_out() -> None:
    o = _objective()
    scores = {"questions": {"score": 0.5, "must_not_violations": []}, "moments": {"score": 0.5},
              "locked_lines": {"score": 0.5}, "ending": {"score": 1.0}, "length": {"ratio": 1.0},
              "errors": {"total": 0}}

    def kept(digest: str, run_id: str) -> list:
        run = {"status": "scored", "draft": False, "case_id": "c", "genre": "g", "project_id": "p",
               "run_id": run_id, "case_digest": digest, "script_digest": "s" + run_id, "scores": scores}
        return [("x", {"runs": [run]}, None)]

    digests: dict[str, str] = {}
    assert len(pairs.study_runs(kept("d1", "a"), o, digests)) == 1
    assert pairs.study_runs(kept("d2", "v"), o, digests) == []


def test_script_html_shows_names_and_nothing_else() -> None:
    from scripts.rc3_eval import render

    run = {
        "storyPack": {"entities": [{"entity_id": "C_NARIN", "display_name": "Narin"}]},
        "script": {"scenes": [{"purpose": "SECRET", "beats": [
            {"kind": "dialogue", "actor_refs": ["C_NARIN"], "text": "Hi <b>", "source_refs": ["P1"]},
            {"kind": "action", "text": "C_NARIN runs."},
        ]}]},
        "runId": "run_zzz",
    }
    out = render.script_html(run)
    assert "Narin" in out and "Hi &lt;b&gt;" in out and "Narin runs." in out
    assert "C_NARIN" not in out and "SECRET" not in out and "P1" not in out and "run_zzz" not in out


def test_script_html_dialogue_without_speaker_and_empty_run() -> None:
    from scripts.rc3_eval import render

    run = {"storyPack": {"entities": []},
           "script": {"scenes": [{"beats": [{"kind": "dialogue", "actor_refs": [], "text": "Who?"}]}]}}
    out = render.script_html(run)
    assert '<span class="speaker">unknown speaker</span> Who?' in out
    assert render.script_html({}) == ""


def test_comparison_page_holds_texts_and_nothing_that_identifies_a_run() -> None:
    entries = [{"id": "b1-01", "source": "<p>src</p>", "a": "<p>one</p>", "b": "<p>two </script></p>"}]
    page = pairs.page_html(1, entries, ("event_missing", "other"), "tok123")
    assert "b1-01" in page and "event_missing" in page and "<p>one<\\/p>" in page
    assert "</script>" not in page.split("</style>")[1].rsplit("</script>", 1)[0]  # a script's own text can't close the page's script tag
    low = page.lower()
    for word in ("run_", "score", "version", "band", "2026", "prompt"):
        assert word not in low


def test_page_token_follows_the_draw_and_the_page_uses_it() -> None:
    drawn = [{"id": "b1-01", "runs": [{"run_id": "r1"}, {"run_id": "r2"}]}]
    token = pairs.page_token("proto", 1, drawn)
    assert token == pairs.page_token("proto", 1, drawn)
    assert token != pairs.page_token("proto2", 1, drawn)  # a new protocol
    redrawn = [{"id": "b1-01", "runs": [{"run_id": "r3"}, {"run_id": "r2"}]}]
    assert token != pairs.page_token("proto", 1, redrawn)  # same pair ID, other scripts
    assert "r1" not in token
    page = pairs.page_html(1, [], ("other",), token)
    assert f'"page": "{token}"' in page and "DATA.page" in page.split("const KEY", 1)[1].split("\n", 1)[0]
    assert "page: DATA.page" in page


def test_draw_records_digests_and_skips_runs_without_a_script_digest() -> None:
    drawn, _ = _draw(pool=[
        pairs.StudyRun("c", "g", "p", f"r{i}", 0.1 * i, "cd", f"sd{i}") for i in range(4)
    ], size=2, cfg=_cfg(cross_version_share=0.0, min_cases=1, min_decisive=1))
    assert drawn and all(p["case_digest"] == "cd" for p in drawn)
    assert all(r["script_digest"] == "sd" + r["run_id"][1:] for p in drawn for r in p["runs"])
    run = {"status": "scored", "draft": False, "case_id": "c", "genre": "g", "project_id": "p", "run_id": "r",
           "case_digest": "d", "scores": {}}
    assert pairs.study_runs([("x", {"runs": [run]}, None)], _objective()) == []


def test_script_problems_names_missing_and_changed_scripts() -> None:
    wanted = {"r1": {"script_digest": "a"}, "r2": {"script_digest": "b"}, "r3": {"script_digest": "c"},
              "r4": {}}
    fetched = {"r1": {"views": {"scriptDigest": "a"}}, "r2": {"views": {"scriptDigest": "x"}}, "r3": None,
               "r4": {"views": {"scriptDigest": "d"}}}
    problems = pairs.script_problems(wanted, fetched)
    assert len(problems) == 3 and not any(p.startswith("r1") for p in problems)
    assert any("r3" in p and "read back" in p for p in problems)


def _pairs_file(digest: str = "d1", run_prefix: str = "r") -> dict:
    ps = [{"id": f"b1-0{i}", "batch": 1, "runs": [{"run_id": f"{run_prefix}a{i}"}, {"run_id": f"{run_prefix}b{i}"}]}
          for i in (1, 2)]
    return {"protocol_digest": digest, "pairs": ps}


def _verdicts(pairs_file: dict | None = None, **over) -> dict:
    """A file in the format the page downloads (``page_html``'s script): batch, page token, verdicts."""
    pf = pairs_file or _pairs_file()
    return {"batch": 1, "page": pairs.page_token(pf["protocol_digest"], 1, pf["pairs"]), "verdicts": [
        {"pair_id": "b1-01", "choice": "b", "tags": ["other", "other"], "note": "n"},
        {"pair_id": "b1-02", "choice": "none", "tags": [], "note": ""},
    ], **over}


def test_check_verdicts_maps_choice_to_run_and_returns_notes_apart() -> None:
    new, already, notes = pairs.check_verdicts(_verdicts(), _pairs_file(), ("other",), {})
    assert [(v["pair_id"], v["chosen_run"], v["tags"]) for v in new] == [("b1-01", "rb1", ["other"]), ("b1-02", None, [])]
    assert already == 0 and notes == {"b1-01": "n"} and all("note" not in v for v in new)


def test_check_verdicts_accepts_the_token_the_page_writes() -> None:
    pf = _pairs_file()
    page = pairs.page_html(1, [], ("other",), pairs.page_token(pf["protocol_digest"], 1, pf["pairs"]))
    token = json.loads(page.split("const DATA = ", 1)[1].split(";\n", 1)[0].replace("<\\/", "</"))["page"]
    assert pairs.check_verdicts(_verdicts(page=token), pf, ("other",), {})[0]


@pytest.mark.parametrize("change, why", [
    ({"page": "x"}, "not from the page"),
    ({"verdicts": [{"pair_id": "b9-01", "choice": "a"}]}, "unknown pair"),
    ({"verdicts": [{"pair_id": "b1-01", "choice": "a"}] * 2}, "twice"),
    ({"verdicts": [{"pair_id": "b1-01", "choice": "c"}]}, "choice"),
    ({"verdicts": [{"pair_id": "b1-01", "choice": "a", "tags": ["nope"]}]}, "tag"),
    ({"verdicts": []}, "no verdicts"),
    ({"batch": 2}, "no pairs drawn"),
])
def test_check_verdicts_refuses(change, why) -> None:
    with pytest.raises(ValueError, match=why):
        pairs.check_verdicts(_verdicts(**change), _pairs_file(), ("other",), {})


def test_check_verdicts_refuses_a_file_from_an_earlier_draw_or_protocol() -> None:
    old_draw = _verdicts(_pairs_file(run_prefix="old"))  # same pair IDs, other runs
    with pytest.raises(ValueError, match="not from the page"):
        pairs.check_verdicts(old_draw, _pairs_file(), ("other",), {})
    with pytest.raises(ValueError, match="not from the page"):
        pairs.check_verdicts(_verdicts(_pairs_file("d0")), _pairs_file(), ("other",), {})


def test_check_verdicts_skips_unchanged_and_refuses_changed_earlier_verdicts() -> None:
    judged = {"b1-01": {"choice": "b", "tags": ["other"]}}
    new, already, _ = pairs.check_verdicts(_verdicts(), _pairs_file(), ("other",), judged)
    assert [v["pair_id"] for v in new] == ["b1-02"] and already == 1
    with pytest.raises(ValueError, match="changed since.*b1-01"):
        pairs.check_verdicts(_verdicts(), _pairs_file(), ("other",), {"b1-01": {"choice": "a", "tags": ["other"]}})


def _import_setup(tmp_path, monkeypatch, committed=(True, ""), digest="d1"):
    import argparse
    from types import SimpleNamespace

    holder = {"digest": digest}
    monkeypatch.setattr(pairs.study, "load_protocol", lambda: SimpleNamespace(
        digest=holder["digest"], protocol=SimpleNamespace(agreed_with=["pd-1", "pd-2"])))
    monkeypatch.setattr(pairs.study, "protocol_committed", lambda loaded: committed)
    monkeypatch.setattr(pairs, "VERDICTS_PATH", tmp_path / "verdicts.json")
    monkeypatch.setattr(pairs, "NOTES_DIR", tmp_path / "notes")
    monkeypatch.setattr(pairs, "load_pairs", lambda: _pairs_file(holder["digest"]))
    f = tmp_path / "v.json"

    def write(**over):
        f.write_text(json.dumps(_verdicts(_pairs_file(holder["digest"]), **over)), encoding="utf-8")

    write(verdicts=[{"pair_id": "b1-01", "choice": "b", "tags": ["other"], "note": "first"}])
    return argparse.Namespace(file=str(f), pd="pd-1"), write, holder


def test_import_sittings_merge_and_notes_stay_out_of_the_committed_file(tmp_path, monkeypatch) -> None:
    args, write, _ = _import_setup(tmp_path, monkeypatch)
    pairs.cmd_import(args)  # sitting 1: one pair
    write(verdicts=[  # sitting 2: the page downloads everything chosen so far
        {"pair_id": "b1-01", "choice": "b", "tags": ["other"], "note": "first"},
        {"pair_id": "b1-02", "choice": "a", "tags": [], "note": "second"},
    ])
    pairs.cmd_import(args)
    saved = json.loads((tmp_path / "verdicts.json").read_text())["verdicts"]
    assert [(v["pair_id"], v["pd"], v["protocol_digest"]) for v in saved] == [("b1-01", "pd-1", "d1"), ("b1-02", "pd-1", "d1")]
    assert all("note" not in v for v in saved)
    assert json.loads((tmp_path / "notes" / "batch-1-pd-1.json").read_text()) == {"b1-01": "first", "b1-02": "second"}
    pairs.cmd_import(args)  # the same file again: nothing new, nothing duplicated
    assert len(json.loads((tmp_path / "verdicts.json").read_text())["verdicts"]) == 2


def test_import_refuses_labels_and_a_second_pd(tmp_path, monkeypatch) -> None:
    args, _, _ = _import_setup(tmp_path, monkeypatch)
    args.pd = "../oops"
    with pytest.raises(SystemExit, match="agreed_with"):
        pairs.cmd_import(args)
    args.pd = "pd-1"
    pairs.cmd_import(args)
    args.pd = "pd-2"
    with pytest.raises(SystemExit, match="second PD"):
        pairs.cmd_import(args)


def test_import_under_a_new_protocol_keeps_old_verdicts_and_never_reuses_them(tmp_path, monkeypatch) -> None:
    args, write, holder = _import_setup(tmp_path, monkeypatch)
    pairs.cmd_import(args)
    holder["digest"] = "d2"  # F1: new protocol, new draw (same pair IDs)
    write(verdicts=[{"pair_id": "b1-01", "choice": "a", "tags": [], "note": ""}])
    pairs.cmd_import(args)  # not "changed since": the old verdict belongs to the old protocol
    saved = json.loads((tmp_path / "verdicts.json").read_text())["verdicts"]
    assert [(v["choice"], v["protocol_digest"]) for v in saved] == [("b", "d1"), ("a", "d2")]


def test_import_refuses_an_uncommitted_protocol(tmp_path, monkeypatch) -> None:
    args, _, _ = _import_setup(tmp_path, monkeypatch, committed=(False, "has uncommitted changes: protocol.yaml"))
    with pytest.raises(SystemExit, match="uncommitted"):
        pairs.cmd_import(args)
    assert not (tmp_path / "verdicts.json").exists()


def _questions() -> list[dict]:
    return [
        {"case_id": f"c{c}", "run_id": f"r{c}{r}", "question_id": f"Q{q}", "grade": g}
        for c in range(4) for r in range(2) for q, g in enumerate(["correct"] * 4 + ["partial"] * 2 + ["wrong"], 1)
    ]


def test_sample_spreads_over_grades_and_cases_and_follows_the_seed() -> None:
    s = pairs.sample_questions(_questions(), 12, seed=3)
    assert len(s) == 12 and len({i["id"] for i in s}) == 12
    assert Counter(i["grade"] for i in s) == {"correct": 4, "partial": 4, "wrong": 4}
    assert set(Counter(i["case_id"] for i in s).values()) == {3}
    assert s == pairs.sample_questions(_questions(), 12, seed=3)
    assert s != pairs.sample_questions(_questions(), 12, seed=4)


def test_sample_skips_an_empty_grade_and_stops_when_short() -> None:
    only = [i for i in _questions() if i["grade"] != "wrong"][:5]
    s = pairs.sample_questions(only, 9, seed=1)
    assert len(s) == 5 and "wrong" not in {i["grade"] for i in s}


def _grading_sample(digest: str = "d1", runs: tuple[str, str] = ("r00", "r10")) -> dict:
    items = [
        {"id": "g-01", "case_id": "c0", "run_id": runs[0], "question_id": "Q1", "grade": "wrong"},
        {"id": "g-02", "case_id": "c1", "run_id": runs[1], "question_id": "Q2", "grade": "correct"},
    ]
    return {"protocol_digest": digest, "seed": 1, "token": pairs.grading_token(digest, 1, items), "items": items}


def test_grading_page_has_no_judge_grade_or_ids_and_check_joins_the_judge_grade() -> None:
    sample = _grading_sample()
    page = pairs.grading_page_html([{"id": i["id"], "beats": "<p>b</p>", "question": "q", "key": "k"}
                                    for i in sample["items"]], sample["token"])
    low = page.lower()
    assert "r00" not in low and "wrong" in low  # the PD's own button is named wrong, nothing is tied to a run
    data = json.loads(page.split("const DATA = ", 1)[1].split(";\n", 1)[0].replace("<\\/", "</"))
    assert data["token"] == sample["token"] and all("grade" not in i for i in data["items"])
    assert '<html lang="ko">' in page
    token = sample["token"]
    out, already = pairs.check_grading({"token": token, "grades": [{"id": "g-01", "grade": "partial"}]}, sample, {})
    assert already == 0 and out == [{"id": "g-01", "case_id": "c0", "run_id": "r00", "question_id": "Q1",
                                     "pd_grade": "partial", "judge_grade": "wrong"}]
    for bad, why in [({"token": "x", "grades": []}, "not from the grading page"),
                     ({"token": token, "grades": [{"id": "g-09", "grade": "wrong"}]}, "unknown"),
                     ({"token": token, "grades": [{"id": "g-01", "grade": "wrong"}] * 2}, "twice"),
                     ({"token": token, "grades": [{"id": "g-01", "grade": "fine"}]}, "grade must"),
                     ({"token": token, "grades": []}, "no grades")]:
        with pytest.raises(ValueError, match=why):
            pairs.check_grading(bad, sample, {})


def test_grading_token_differs_for_a_redrawn_sample_with_the_same_ids() -> None:
    first, redrawn, new_protocol = _grading_sample(), _grading_sample(runs=("r01", "r11")), _grading_sample("d2")
    assert len({first["token"], redrawn["token"], new_protocol["token"]}) == 3
    with pytest.raises(ValueError, match="not from the grading page"):
        pairs.check_grading({"token": first["token"], "grades": [{"id": "g-01", "grade": "wrong"}]}, redrawn, {})


def test_check_grading_skips_unchanged_and_refuses_changed_grades() -> None:
    sample = _grading_sample()
    file = {"token": sample["token"], "grades": [{"id": "g-01", "grade": "wrong"}, {"id": "g-02", "grade": "correct"}]}
    new, already = pairs.check_grading(file, sample, {"g-01": {"pd_grade": "wrong"}})
    assert [g["id"] for g in new] == ["g-02"] and already == 1
    with pytest.raises(ValueError, match="changed since.*g-01"):
        pairs.check_grading(file, sample, {"g-01": {"pd_grade": "partial"}})


def _grading_import_setup(tmp_path, monkeypatch):
    import argparse
    from types import SimpleNamespace

    holder = {"digest": "d1"}
    monkeypatch.setattr(pairs.study, "load_protocol", lambda: SimpleNamespace(
        digest=holder["digest"], protocol=SimpleNamespace(agreed_with=["pd-1", "pd-2"])))
    monkeypatch.setattr(pairs.study, "protocol_committed", lambda loaded: (True, ""))
    monkeypatch.setattr(pairs, "GRADING_SAMPLE_PATH", tmp_path / "grading_sample.json")
    monkeypatch.setattr(pairs, "GRADING_PATH", tmp_path / "grading.json")
    (tmp_path / "grading_sample.json").write_text(json.dumps(
        {"samples": [_grading_sample("d1"), _grading_sample("d2", runs=("r01", "r11"))]}), encoding="utf-8")
    f = tmp_path / "g.json"

    def write(*grades):
        token = _grading_sample(holder["digest"], runs=("r00", "r10") if holder["digest"] == "d1" else ("r01", "r11"))
        f.write_text(json.dumps({"token": token["token"], "grades": [{"id": i, "grade": g} for i, g in grades]}),
                     encoding="utf-8")

    return argparse.Namespace(file=str(f), pd="pd-1"), write, holder


def test_grading_import_sittings_pd_label_and_a_new_protocol(tmp_path, monkeypatch) -> None:
    args, write, holder = _grading_import_setup(tmp_path, monkeypatch)
    write(("g-01", "wrong"))
    pairs.cmd_grading_import(args)
    write(("g-01", "wrong"), ("g-02", "partial"))  # sitting 2 repeats sitting 1
    pairs.cmd_grading_import(args)
    saved = json.loads((tmp_path / "grading.json").read_text())["grades"]
    assert [(g["id"], g["pd"], g["protocol_digest"]) for g in saved] == [("g-01", "pd-1", "d1"), ("g-02", "pd-1", "d1")]
    args.pd = "pd-2"
    with pytest.raises(SystemExit, match="second PD"):
        pairs.cmd_grading_import(args)
    args.pd = "../x"
    with pytest.raises(SystemExit, match="agreed_with"):
        pairs.cmd_grading_import(args)
    args.pd, holder["digest"] = "pd-1", "d2"  # F1: new protocol, its own sample, same item IDs
    write(("g-01", "correct"))
    pairs.cmd_grading_import(args)  # not "changed since": the d1 grade belongs to the old protocol
    saved = json.loads((tmp_path / "grading.json").read_text())["grades"]
    assert [(g["id"], g["pd_grade"], g["protocol_digest"]) for g in saved][-1] == ("g-01", "correct", "d2")
    assert saved[0]["protocol_digest"] == "d1"  # the old grades keep their protocol


def test_gradable_carries_the_script_digest_and_skips_runs_without_one(tmp_path) -> None:
    def run(run_id, script_digest):
        return {"status": "scored", "draft": False, "case_id": "c", "genre": "g", "project_id": "p", "repeat": 1,
                "run_id": run_id, "case_digest": "cd", "script_digest": script_digest,
                "scores": {"questions": {"questions": [{"id": "Q1", "grade": "correct"}]}}}
    d = tmp_path / "run"
    d.mkdir()
    (d / "results.json").write_text(json.dumps({"inputs": {}, "runs": [run("a", "sa"), run("b", None)]}))
    items = pairs._gradable([str(d)])
    assert [(i["run_id"], i["script_digest"]) for i in items] == [("a", "sa")]
    assert pairs.script_problems({"a": items[0]}, {"a": {"views": {"scriptDigest": "sa"}}}) == []


# -- week 6: agreement and the objective in the report (#1075 steps 14, 15) ----------------------------------------

from scripts.rc3_eval import agreement as agr  # noqa: E402


def test_binomial_p_is_exact() -> None:
    assert agr.binomial_p(3, 3) == pytest.approx(1 / 8)
    assert agr.binomial_p(2, 3) == pytest.approx(4 / 8)
    assert agr.binomial_p(0, 5) == 1.0
    assert agr.binomial_p(0, 0) == 1.0
    assert agr.binomial_p(23, 30) == pytest.approx(0.00261, abs=1e-4)


def _loaded(**over) -> study.LoadedProtocol:
    protocol = study.Protocol.model_validate({**PROTOCOL, **over})
    return study.LoadedProtocol(protocol, _objective(), "digest", (Path("p"), Path("o")))


def _agreement_set(n: int = 30, objective_wrong: int = 0, moments_trap: bool = False):
    """``n`` pairs over 8 cases, the PD always choosing A. The winner has the better questions; with ``moments_trap``
    the first ``objective_wrong`` winners have far worse moments, so the objective disagrees and questions doesn't."""
    pairs_, verdicts, runs = [], [], {}
    for i in range(n):
        wrong = i < objective_wrong
        pairs_.append({
            "id": f"b1-{i:02d}", "batch": 1, "case_id": f"c{i % 8}", "genre": "g" if i % 2 else "h",
            "runs": [{"run_id": f"a{i}"}, {"run_id": f"b{i}"}], "left": f"a{i}",
            "band": ("small", "medium", "large")[i % 3], "kind": "single",
        })
        verdicts.append({"pair_id": f"b1-{i:02d}", "choice": "a", "chosen_run": f"a{i}", "tags": ["tone"] if i % 2 else [],
                         "pd": "pd1", "protocol_digest": "digest"})
        if moments_trap:
            runs[f"a{i}"] = _mv(0.51, moments=0.0 if wrong else 0.5)
            runs[f"b{i}"] = _mv(0.50, moments=0.5)
        else:
            runs[f"a{i}"] = _mv(0.5 if wrong else 0.7)
            runs[f"b{i}"] = _mv(0.7 if wrong else 0.5)
    return pairs_, verdicts, runs


def _grades(n: int = 30, wrong: int = 0) -> list[dict]:
    return [{"id": f"g-{i}", "pd_grade": "wrong" if i < wrong else "correct", "judge_grade": "correct"} for i in range(n)]


def test_decisive_leaves_out_none_unjudged_and_over_cap_in_pair_order() -> None:
    pairs_, verdicts, runs = _agreement_set(10)
    pairs_ = [{**p, "case_id": "c0"} for p in pairs_]  # one case: the cap decides
    verdicts[0] = {**verdicts[0], "choice": "none", "chosen_run": None}
    records, counts = agr.decisive(pairs_, verdicts[:-1], runs, _objective(), cap_per_case=5)
    assert [r["pair_id"] for r in records] == ["b1-01", "b1-02", "b1-03", "b1-04", "b1-05"]  # first five in order
    assert counts == {"none": 1, "over_cap": 3, "unjudged": 1}


def test_decisive_names_a_run_with_no_scores() -> None:
    pairs_, verdicts, runs = _agreement_set(2)
    del runs["b1"]
    with pytest.raises(ValueError, match="b1"):
        agr.decisive(pairs_, verdicts, runs, _objective(), cap_per_case=5)


def test_tally_counts_ties_and_missing_values_apart() -> None:
    o = _objective()
    pairs_, verdicts, runs = _agreement_set(4)
    runs["b0"] = dict(runs["a0"])  # a tie on everything
    runs["a1"] = {**runs["a1"], "locked_lines": None}
    records, _ = agr.decisive(pairs_, verdicts, runs, o, 5)
    t = agr.tally(records, "objective")
    assert (t["agree"], t["n"], t["ties"]) == (3, 3, 1) and t["rate"] == 1.0
    assert agr.tally(records, "locked_lines")["no_value"] == 1 + 0  # a1 has no value; the others tie at 0.5
    assert agr.tally(records, "locked_lines")["ties"] == 3


def test_agreement_passes_with_the_objective_at_least_as_good_as_every_metric() -> None:
    pairs_, verdicts, runs = _agreement_set(30, objective_wrong=6)
    doc = agr.build(_loaded(), pairs_, verdicts, _grades(), runs, 30)
    assert doc["decisive"] == 30 and doc["cases"] == 8
    assert doc["scorers"]["objective"]["agree"] == 24 and doc["scorers"]["questions"]["agree"] == 24
    assert doc["status"] == "passed" and doc["passed"] and doc["checks"] == {"agreement": True, "beats_best_metric": True}
    assert doc["by_kind"]["single"]["pairs"] == 30 and set(doc["by_band"]) == {"small", "medium", "large"}
    assert doc["by_tag"]["(no tag)"]["pairs"] == 15 and doc["by_tag"]["tone"]["pairs"] == 15
    md = agr.render(doc)
    assert md.startswith("# RC3 eval") and "**Passed.**" in md and "24/30" in md


def test_agreement_fails_below_the_threshold() -> None:
    pairs_, verdicts, runs = _agreement_set(30, objective_wrong=9)  # 21 of 30 = 70%
    doc = agr.build(_loaded(), pairs_, verdicts, _grades(), runs, 30)
    assert doc["status"] == "failed" and doc["checks"]["agreement"] is False


def test_agreement_fails_when_a_single_metric_does_better() -> None:
    # questions agrees on all 30; the objective is pulled away by moments on 6 pairs: 24/30 meets 75% but loses to it
    pairs_, verdicts, runs = _agreement_set(30, objective_wrong=6, moments_trap=True)
    doc = agr.build(_loaded(), pairs_, verdicts, _grades(), runs, 30)
    assert doc["scorers"]["questions"]["agree"] == 30 and doc["scorers"]["objective"]["agree"] == 24
    assert doc["best_metric"] == "questions"
    assert doc["checks"] == {"agreement": True, "beats_best_metric": False} and doc["status"] == "failed"


def test_agreement_is_not_measured_with_too_few_pairs_cases_or_grades() -> None:
    pairs_, verdicts, runs = _agreement_set(29)
    assert agr.build(_loaded(), pairs_, verdicts, _grades(), runs, 30)["status"] == "not yet measured"
    pairs_, verdicts, runs = _agreement_set(30)
    few = [{**p, "case_id": f"c{i % 6}"} for i, p in enumerate(pairs_)]  # 6 cases at 5 each; the protocol needs 8
    assert agr.build(_loaded(), few, verdicts, _grades(), runs, 30)["objective"]["status"] == "not enough pairs"
    doc = agr.build(_loaded(), pairs_, verdicts, _grades(20), runs, 30)
    assert doc["grading"]["status"] == "not enough grades" and doc["status"] == "not yet measured"
    assert agr.build(_loaded(), pairs_, verdicts, [], runs, 30)["status"] == "not yet measured"


def test_grading_below_threshold_fails_the_whole_agreement() -> None:
    pairs_, verdicts, runs = _agreement_set(30)
    doc = agr.build(_loaded(), pairs_, verdicts, _grades(30, wrong=10), runs, 30)  # 20 of 30 exact = 67% < 70%
    assert doc["grading"]["status"] == "failed" and doc["status"] == "failed"
    assert doc["grading"]["exact"] == 20 and doc["grading"]["correct_vs_not"] == 20


def test_grading_agreement_exact_and_correct_vs_not() -> None:
    g = agr.grading_agreement([
        {"pd_grade": "correct", "judge_grade": "correct"},
        {"pd_grade": "partial", "judge_grade": "wrong"},  # differ, both "not correct"
        {"pd_grade": "correct", "judge_grade": "partial"},
    ])
    assert (g["exact"], g["correct_vs_not"], g["n"]) == (1, 2, 3)
    assert agr.grading_agreement([])["exact_rate"] is None


def test_fitted_objective_counts_test_pairs_only() -> None:
    pairs_, verdicts, runs = _agreement_set(30)
    fit = study.Fit(seed=7, fit_share=0.5)
    assert agr.fit_ids(pairs_, fit) == agr.fit_ids(list(reversed(pairs_)), fit) and len(agr.fit_ids(pairs_, fit)) == 15
    loaded = _loaded(objective_fitted=True, fit={"seed": 7, "fit_share": 0.5})
    doc = agr.build(loaded, pairs_, verdicts, _grades(), runs, 30)
    assert doc["decisive"] == 15 and doc["left_out"]["fitting_part"] == 15
    assert doc["objective"]["status"] == "not enough pairs"  # the test part must reach min_decisive on its own


def test_fit_split_of_a_batch_does_not_move_when_a_later_batch_is_drawn() -> None:
    fit = study.Fit(seed=7, fit_share=0.5)
    batch1 = [{"id": f"b1-{i:02d}", "batch": 1} for i in range(20)]
    batch2 = [{"id": f"b2-{i:02d}", "batch": 2} for i in range(20)]
    before = agr.fit_ids(batch1, fit)
    after = agr.fit_ids(batch1 + batch2, fit)
    assert after & {p["id"] for p in batch1} == before and len(after) == 20


def test_fitting_pairs_do_not_use_up_the_cap_of_the_test_part() -> None:
    pairs_, verdicts, runs = _agreement_set(10)
    pairs_ = [{**p, "case_id": "c0"} for p in pairs_]  # one case, cap 5: half of it goes to fitting
    loaded = _loaded(objective_fitted=True, fit={"seed": 7, "fit_share": 0.5})
    doc = agr.build(loaded, pairs_, verdicts, _grades(), runs, 30)
    assert doc["left_out"]["fitting_part"] == 5
    assert doc["decisive"] == 5 and doc["left_out"]["over_cap"] == 0  # all five test pairs, none lost to the cap


def test_a_metric_that_mostly_ties_cannot_beat_the_objective_on_the_few_it_decides() -> None:
    # The objective agrees on 24 of 30. must_not ties (0 against 0) on 28 and agrees on the other 2: 100% with ties
    # left out, but (2 + 14) / 30 = 53% with ties as half, so it isn't the best metric and doesn't block the objective.
    pairs_, verdicts, runs = _agreement_set(30, objective_wrong=6)
    for i in range(2):
        runs[f"b{i + 10}"] = {**runs[f"b{i + 10}"], "must_not": 1.0}
    doc = agr.build(_loaded(), pairs_, verdicts, _grades(), runs, 30)
    must_not = doc["scorers"]["must_not"]
    assert (must_not["agree"], must_not["n"], must_not["ties"]) == (2, 2, 28) and must_not["rate"] == 1.0
    assert must_not["rate_all"] == pytest.approx(16 / 30)
    assert doc["scorers"]["objective"]["rate_all"] == pytest.approx(0.8)
    assert doc["checks"]["beats_best_metric"] is True and doc["status"] == "passed"
    assert "Ties as half" in agr.render(doc)


def test_none_by_band_counts_no_real_difference() -> None:
    pairs_, verdicts, _ = _agreement_set(6)
    verdicts[0] = {**verdicts[0], "choice": "none"}  # pair 0 is "small"
    assert agr.none_by_band(pairs_, verdicts)["small"] == {"judged": 2, "none": 1}


def test_pair_run_values_refuses_a_changed_case_or_script() -> None:
    pair = {"case_digest": "cd", "runs": [{"run_id": "r1", "script_digest": "s1"}, {"run_id": "r2", "script_digest": "s2"}]}
    scored = {"questions": {"score": 0.5, "must_not_violations": []}, "moments": {"score": 0.5},
              "locked_lines": {"score": None}, "ending": {"score": 1.0}, "length": {"ratio": 1.1},
              "errors": {"total": 0}}
    run = lambda rid, cd, sd: {"run_id": rid, "status": "scored", "case_digest": cd, "script_digest": sd, "scores": scored}  # noqa: E731
    ok = pairs.pair_run_values([pair], [("d", {"runs": [run("r1", "cd", "s1"), run("r2", "cd", "s2")]}, None)])
    assert ok["r1"]["length"] == pytest.approx(0.1) and ok["r1"]["locked_lines"] is None
    with pytest.raises(ValueError, match="r2"):
        pairs.pair_run_values([pair], [("d", {"runs": [run("r1", "cd", "s1"), run("r2", "cd", "other")]}, None)])


def test_agreement_command_refuses_an_uncommitted_protocol(tmp_path, monkeypatch) -> None:
    import argparse

    loaded = _loaded()
    monkeypatch.setattr(study, "load_protocol", lambda *a, **k: loaded)
    monkeypatch.setattr(study, "protocol_committed", lambda _l: (False, "has uncommitted changes"))
    with pytest.raises(SystemExit, match="uncommitted"):
        pairs.cmd_agreement(argparse.Namespace(run_dirs=[], cross_version=[]))


# report: trust label and objective verdict

from scripts.rc3_eval import report as rep  # noqa: E402


def _doc(status: str, o: study.Objective | None = None, version: int | None = None) -> dict:
    o = o or _objective()
    return {"status": status, "objective": {"version": version or o.version, "digest": study.objective_digest(o),
                                            "status": "passed"},
            "scorers": {"objective": {"agree": 24, "n": 30}}, "grading": {"status": "passed"}}


def test_trust_line_says_trusted_only_when_agreement_passed_on_this_objective() -> None:
    o = _objective()
    assert "none" in rep.trust_line(None, None)
    assert "not yet trusted" in rep.trust_line(None, o) and "not yet measured" in rep.trust_line(None, o)
    assert "trusted (24 of 30" in rep.trust_line(_doc("passed"), o)
    assert "not yet trusted (failed" in rep.trust_line(_doc("failed"), o)
    assert "not yet measured" in rep.trust_line(_doc("not yet measured"), o)
    other = _objective(weights={"questions": 0.7, "moments": 0.1, "locked_lines": 0.1, "ending": 0.1})
    line = rep.trust_line(_doc("passed", other), o)
    assert "not yet trusted" in line and "other content" in line


def _objective_inputs(old_q: float, new_q: float, o: study.Objective, runs: int = 5, **over):
    baseline = {"objective": rep.objective_record(o), "cases": {
        f"c{i}": {**_side({}, runs), "case_digest": None, "values": [_mv(old_q)] * runs} for i in range(4)}}
    summary = {"cases": {f"c{i}": {**_side({}, runs), "values": [_mv(new_q)] * runs} for i in range(4)}}
    return summary, {**baseline, **over}


def test_report_puts_the_objective_verdict_and_guardrail_first() -> None:
    o = _objective()
    noise = _noise_for(o)
    summary, baseline = _objective_inputs(0.5, 0.9, o)
    assert "**better**" in rep.objective_lines(summary, baseline, noise, o, None)[0]
    summary, baseline = _objective_inputs(0.5, 0.52, o)
    assert "**within noise**" in rep.objective_lines(summary, baseline, noise, o, None)[0]
    summary, baseline = _objective_inputs(0.9, 0.5, o)
    lines = rep.objective_lines(summary, baseline, noise, o, None)
    assert "**worse**" in lines[0] and "Guardrail crossed: questions" in lines[1]


def test_report_objective_changed_missing_and_no_noise() -> None:
    o = _objective()
    noise = _noise_for(o)
    summary, baseline = _objective_inputs(0.5, 0.9, o)
    other = _objective(weights={"questions": 0.7, "moments": 0.1, "locked_lines": 0.1, "ending": 0.1})
    changed = rep.objective_lines(summary, {**baseline, "objective": rep.objective_record(other)}, noise, o, None)
    assert "Objective changed" in changed[0] and "no verdict" in changed[0]
    assert "written before" in rep.objective_lines(summary, {**baseline, "objective": None}, noise, o, None)[0]
    assert "because there is no noise table" in rep.objective_lines(summary, baseline, None, o, "there is no noise table")[0]
    assert rep.objective_lines(summary, baseline, noise, None, None) == []
    stale = _noise_for(other)  # the table was measured on another objective
    assert "Objective verdict: none" in rep.objective_lines(summary, baseline, stale, o, None)[0]


def test_summary_keeps_per_run_values_and_baseline_records_the_objective() -> None:
    scored = {"questions": {"score": 0.5, "must_not_violations": []}, "moments": {"score": 0.5},
              "locked_lines": {"score": None}, "ending": {"score": 1.0}, "length": {"ratio": 1.1},
              "errors": {"total": 0, "codes": [], "contract": "applied"}}
    run = {"case_id": "c", "genre": "g", "draft": False, "status": "scored", "scores": scored}
    summary = rep.summarise([run, run])
    assert len(summary["cases"]["c"]["values"]) == 2 and summary["cases"]["c"]["values"][0]["length"] == pytest.approx(0.1)
    o = _objective()
    results = {"run_id": "r", "inputs": {}, "summary": summary, "objective": rep.objective_record(o)}
    content = rep.baseline_content(results)
    assert content["objective"] == rep.objective_record(o) and len(content["cases"]["c"]["values"]) == 2
