"""RC3 eval case set: coverage fields (#1076 R1)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from scripts.rc3_eval import case as case_mod
from scripts.rc3_eval.case import REPO_ROOT, load_case

NARIN = REPO_ROOT / "eval" / "data" / "rc3" / "narin_ep01"

MATRIX = {
    "version": 1,
    "dimensions": {"brief": {"values": {"trailer_60_no_vo": {"purpose": "trailer", "target_duration_sec": 60}}}},
    "stresses": ["flashback", "time_jump"],
}


@pytest.fixture
def matrix(tmp_path, monkeypatch):
    path = tmp_path / "coverage.yaml"
    path.write_text(yaml.safe_dump(MATRIX), encoding="utf-8")
    monkeypatch.setattr(case_mod, "COVERAGE_PATH", path)


def _copy_with(tmp_path: Path, **fields) -> Path:
    dest = tmp_path / "c"
    shutil.copytree(NARIN, dest)
    raw = yaml.safe_load((dest / "case.yaml").read_text(encoding="utf-8"))
    raw.update(fields)
    (dest / "case.yaml").write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    return dest


def test_existing_case_loads_unchanged(matrix):
    case = load_case(NARIN)
    assert case.stresses == [] and case.series is None and case.chapter is None


def test_valid_coverage_fields(tmp_path, matrix):
    d = _copy_with(tmp_path, series="narin", chapter=1, sub_genre="comedy",
                   stresses=["flashback"], brief_id="trailer_60_no_vo")
    case = load_case(d)
    assert (case.series, case.chapter, case.brief_id) == ("narin", 1, "trailer_60_no_vo")


def test_unknown_stress_refused_by_name(tmp_path, matrix):
    with pytest.raises(ValueError, match="nonsense"):
        load_case(_copy_with(tmp_path, stresses=["nonsense"]))


def test_unknown_brief_id_refused(tmp_path, matrix):
    with pytest.raises(ValueError, match="no_such_brief"):
        load_case(_copy_with(tmp_path, brief_id="no_such_brief"))


def test_brief_contradicting_brief_id_refused(tmp_path, matrix):
    with pytest.raises(ValueError, match="target_duration_sec"):
        load_case(_copy_with(tmp_path, brief_id="trailer_60_no_vo",
                             brief={"purpose": "trailer", "target_duration_sec": 90}))


def test_brief_field_left_out_is_checked_against_the_example_brief(tmp_path, matrix):
    # Without `purpose`, the run gets brief.example.json's purpose, which isn't a trailer.
    with pytest.raises(ValueError, match="purpose.*brief.example.json"):
        load_case(_copy_with(tmp_path, brief_id="trailer_60_no_vo", brief={"target_duration_sec": 60}))


def test_no_matrix_file_skips_check(tmp_path, monkeypatch):
    monkeypatch.setattr(case_mod, "COVERAGE_PATH", tmp_path / "missing.yaml")
    assert load_case(_copy_with(tmp_path, stresses=["anything"])).stresses == ["anything"]


# --- coverage matrix and gap report (#1076 R2, R3) ---------------------------------------------------------------

from scripts.rc3_eval import coverage as cov  # noqa: E402
from scripts.rc3_eval.case import Case  # noqa: E402

COV_MATRIX = {
    "version": 1,
    "min_per_side": 2,
    "dimensions": {
        "genre": {"required": ["horror", "fantasy"], "min_per_side": 1},
        "position": {"required": ["first", "later"]},
        "length": {"bands": {"short": [0, 10], "long": [10, None]}, "required": ["short", "long"]},
        "split": {"required": ["blank", "line"]},
        "brief": {"values": {"b1": {}}, "required": ["b1"]},
    },
    "combinations": [{"genre": "horror", "position": "later", "min_per_side": 1}],
}


def _fake(case_id, series="s", genre="horror", chapter=1, text="x" * 5, split="blank", brief_id="b1", **kw) -> Case:
    return Case.model_construct(
        case_id=case_id, series=series, genre=genre, chapter=chapter, source_text=text,
        paragraph_split=split, brief_id=brief_id, sub_genre=kw.get("sub_genre", "x"),
    )


def _row(rep, dim, value):
    return next(r for r in rep.rows if r.dimension == dim and r.value == value)


def test_length_band_edges():
    bands = COV_MATRIX["dimensions"]["length"]["bands"]
    assert cov.length_band(9, bands) == "short"
    assert cov.length_band(10, bands) == "long"
    assert cov.length_band(10**6, bands) == "long"


def test_values_position_from_chapter():
    assert cov.values(_fake("a", chapter=1), COV_MATRIX)["position"] == "first"
    assert cov.values(_fake("a", chapter=3), COV_MATRIX)["position"] == "later"
    assert cov.values(_fake("a", chapter=None), COV_MATRIX)["position"] is None


def test_value_below_minimum_is_marked():
    cases = [_fake("a"), _fake("b", genre="fantasy", chapter=2, text="x" * 20)]
    rep = cov.report(cases, COV_MATRIX)
    assert _row(rep, "genre", "horror").below == []  # dimension min is 1
    assert _row(rep, "position", "first").counts == {"all": 1}
    assert _row(rep, "position", "first").below == ["all"]  # default min 2
    assert _row(rep, "length", "long").counts == {"all": 1}


def test_named_combination_counted_and_marked():
    rep = cov.report([_fake("a", chapter=1)], COV_MATRIX)
    assert _row(rep, "combination", "genre=horror, position=later").below == ["all"]
    rep = cov.report([_fake("a", chapter=1), _fake("b", chapter=2)], COV_MATRIX)
    assert _row(rep, "combination", "genre=horror, position=later").counts == {"all": 1}
    assert _row(rep, "combination", "genre=horror, position=later").below == []


def test_per_side_counts_use_split_file_for_held_out():
    split = {
        "series": {
            "t": {"side": "train"},
            "h": {"side": "held_out", "cases": {"h_ep3": {"genre": "fantasy", "position": "later", "length": "long",
                                                          "split": "line", "brief": "b1"}}},
        }
    }
    cases = [_fake("a", series="t"), _fake("b", series="t"), _fake("c", series="h"), _fake("d", series="new")]
    rep = cov.report(cases, COV_MATRIX, split)
    assert rep.sides == ["train", "held_out"]
    assert _row(rep, "genre", "horror").counts == {"train": 2, "held_out": 0}  # held-out case c isn't read
    assert _row(rep, "genre", "horror").below == ["held_out"]
    assert _row(rep, "genre", "fantasy").counts == {"train": 0, "held_out": 1}
    assert _row(rep, "split", "line").counts == {"train": 0, "held_out": 1}
    assert rep.unassigned == ["d"]


def test_missing_coverage_fields_listed():
    bare = Case.model_construct(case_id="old", series=None, chapter=None, sub_genre=None, brief_id=None,
                                genre="horror", source_text="", paragraph_split="blank")
    rep = cov.report([bare, _fake("ok")], COV_MATRIX)
    assert rep.missing == {"old": ["series", "chapter", "sub_genre", "brief_id"]}
    assert "old: series, chapter, sub_genre, brief_id" in cov.render(rep, 1)


def test_repo_matrix_is_consistent_and_cli_runs(capsys):
    matrix = cov.load_matrix()
    assert matrix["version"] == 1 and matrix["dimensions"]["brief"]["required"]
    assert cov.main(["--include-drafts"]) == 0
    assert "narin_ep01" in capsys.readouterr().out


# --- case digest in the baseline (#1076 V1, V2, S15) -------------------------------------------------------------

from scripts.rc3_eval import report as rep_mod  # noqa: E402


def _run(case_id, digest, score=0.5, repeat=1):
    scores = {"errors": {"contract": "ok", "codes": {}}}
    run = {"case_id": case_id, "genre": "horror", "draft": False, "status": "scored", "repeat": repeat,
           "scores": scores, "case_digest": digest}
    return run


def _summary(digests, monkeypatch, value=0.5):
    monkeypatch.setattr(rep_mod, "metrics", lambda scores: {k: value for k, _, _ in rep_mod.METRICS})
    runs = [_run(cid, d) for cid, d in digests.items()]
    return rep_mod.summarise(runs)


def _baseline(summary, drop_digests=False):
    base = rep_mod.baseline_content({"run_id": "r0", "inputs": {}, "summary": summary})
    if drop_digests:
        for c in base["cases"].values():
            c.pop("case_digest")
    return base


def test_baseline_records_case_digest(monkeypatch):
    base = _baseline(_summary({"a": "d1", "b": "d2"}, monkeypatch))
    assert base["cases"]["a"]["case_digest"] == "d1"


def test_repeats_that_disagree_refuse_the_baseline(monkeypatch):
    monkeypatch.setattr(rep_mod, "metrics", lambda scores: {k: 0.5 for k, _, _ in rep_mod.METRICS})
    summary = rep_mod.summarise([_run("a", "d1", repeat=1), _run("a", "d2", repeat=2)])
    assert summary["cases"]["a"]["digest_conflict"] and summary["cases"]["a"]["case_digest"] is None
    msg = rep_mod.baseline_refusal({"summary": summary, "runs": [_run("a", "d1")]})
    assert msg and "a" in msg


def test_changed_case_left_out_of_diff_and_overall(monkeypatch):
    base = _baseline(_summary({"a": "d1", "b": "d2"}, monkeypatch, value=0.5))
    # b changed and now scores far higher; a is unchanged.
    monkeypatch.setattr(rep_mod, "metrics", lambda scores: {k: 0.5 for k, _, _ in rep_mod.METRICS})
    runs = [_run("a", "d1"), _run("b", "d2-new")]
    now = rep_mod.summarise(runs)
    now["cases"]["b"]["means"] = {k: 0.9 for k in now["cases"]["b"]["means"]}
    now["overall"]["means"] = rep_mod._means([c["means"] for c in now["cases"].values()])
    assert rep_mod.changed_cases(now, base) == ["b"]
    rows = rep_mod.diff_rows(now, base)
    assert [r["name"] for r in rows] == ["overall", "a"]
    key = rep_mod.METRICS[0][0]
    assert rows[0]["cells"][key]["delta"] == pytest.approx(0)  # b's jump isn't in the overall
    text = rep_mod.render(
        {"run_id": "r1", "inputs": _INPUTS, "summary": now, "runs": []}, base
    )
    assert "Changed since the baseline: b." in text


def test_overall_uses_the_same_cases_on_both_sides(monkeypatch):
    # Baseline a=0.5, b=0.5, c=0.1; now a is the same, b changed, c wasn't run: the overall must not move.
    def summary(values):
        runs = [{**_run(cid, d), "scores": {"v": v, "errors": {"contract": "ok", "codes": {}}}}
                for cid, (d, v) in values.items()]
        return rep_mod.summarise(runs)

    monkeypatch.setattr(rep_mod, "metrics", lambda scores: {k: scores["v"] for k, _, _ in rep_mod.METRICS})
    base = _baseline(summary({"a": ("d1", 0.5), "b": ("d2", 0.5), "c": ("d3", 0.1)}))
    key = rep_mod.METRICS[0][0]
    for now in ({"a": ("d1", 0.5), "b": ("d2-new", 0.9)}, {"a": ("d1", 0.5), "b": ("d2", 0.5)},
                {"a": ("d1", 0.5), "n": ("dn", 0.9)}):
        cell = rep_mod.diff_rows(summary(now), base)[0]["cells"][key]
        assert cell["baseline"] == pytest.approx(cell["now"]), now


def test_draft_edited_during_the_run_does_not_refuse_the_baseline(monkeypatch):
    monkeypatch.setattr(rep_mod, "metrics", lambda scores: {k: 0.5 for k, _, _ in rep_mod.METRICS})
    runs = [_run("a", "d1"), {**_run("d", "x1"), "draft": True}, {**_run("d", "x2", repeat=2), "draft": True}]
    summary = rep_mod.summarise(runs)
    assert summary["cases"]["d"]["digest_conflict"]
    assert rep_mod.baseline_refusal({"summary": summary, "runs": runs}) is None


def test_old_baseline_without_digests_still_compares(monkeypatch):
    now = _summary({"a": "d1", "b": "d2"}, monkeypatch)
    base = _baseline(now, drop_digests=True)
    assert rep_mod.changed_cases(now, base) == []
    assert [r["name"] for r in rep_mod.diff_rows(now, base)] == ["overall", "a", "b"]
    text = rep_mod.render({"run_id": "r1", "inputs": _INPUTS, "summary": now, "runs": []}, base)
    assert text.count("records no case digests") == 1


_INPUTS = {
    "runner_git_sha": "x", "runner_git_dirty": False, "backend_sha": "unknown", "backend_url": "u",
    "config": {}, "script_models": [], "judge_model": "j", "prompt_versions": {}, "repeats": 2,
}
