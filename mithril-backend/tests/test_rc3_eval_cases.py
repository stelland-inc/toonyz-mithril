"""RC3 eval case set: coverage fields (#1076 R1)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from scripts.rc3_eval import case as case_mod
from scripts.rc3_eval.case import load_case

# A fixed copy of narin_ep01 as #1073 drafted it, so the tests don't follow the real case through its review.
NARIN = Path(__file__).parent / "fixtures" / "rc3_eval" / "narin_ep01"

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
    assert "coverage matrix v1" in capsys.readouterr().out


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


# --- source rendering (#1076 W3) ----------------------------------------------------------------------------------

import json  # noqa: E402

from scripts.rc3_eval import compare_drafts as cmp  # noqa: E402
from scripts.rc3_eval import draft_case as draft_mod  # noqa: E402
from scripts.rc3_eval import render  # noqa: E402
from scripts.rc3_eval import review as rv  # noqa: E402
from scripts.rc3_eval.case import case_digest  # noqa: E402
from scripts.rc3_eval.ids import ENTITY_ID  # noqa: E402


def test_source_renders_names_not_ids():
    case = load_case(NARIN)
    names = render.variant_names(case.glossary)
    out = render.source_html(case, names)
    assert not [m for m in ENTITY_ID.findall(out) if m in names]
    assert f'id="{render.paragraph_anchor("P0004")}"' in out and ">P0004<" in out


def test_variants_with_one_name_are_told_apart():
    names = render.variant_names(load_case(NARIN).glossary)
    boy, man = names["C_MYSTERIOUS_BOY_CHILD"], names["C_MYSTERIOUS_MAN_PRESENT"]
    assert boy != man and boy.startswith("미스터리한 남자") and man.startswith("미스터리한 남자")


def test_source_is_escaped():
    case = Case.model_construct(paragraphs=[{"id": "P0001", "text": "<script>x</script> C_A"}], glossary=[])
    out = render.source_html(case, {"C_A": "<b>"})
    assert "<script>" not in out and "&lt;script&gt;" in out and "&lt;b&gt;" in out


# --- two drafts (#1076 W1, W2) ------------------------------------------------------------------------------------


def test_draft_names_need_no_force_but_case_yaml_does(tmp_path):
    (tmp_path / "case.yaml").write_text("x", encoding="utf-8")
    draft_mod.refuse_overwrite(tmp_path, False, "draft-a.yaml")
    with pytest.raises(SystemExit):
        draft_mod.refuse_overwrite(tmp_path, False, "case.yaml")


def test_draft_beside_a_case_refuses_another_text(tmp_path):
    draft_mod.write_inputs(tmp_path, "text", [], "draft-a.yaml")
    draft_mod.write_inputs(tmp_path, "text", [], "draft-b.yaml")  # same input: fine
    with pytest.raises(SystemExit, match="source.txt differ"):
        draft_mod.write_inputs(tmp_path, "other", [], "draft-b.yaml")
    assert (tmp_path / "source.txt").read_text(encoding="utf-8") == "text"


def test_draft_beside_a_case_compares_the_glossary_by_digest(tmp_path):
    glossary = json.loads((NARIN / "glossary.json").read_text(encoding="utf-8"))
    draft_mod.write_inputs(tmp_path, "text", glossary, "draft-a.yaml")
    # The stored glossary's keys come back in another order on each read; that is the same glossary.
    reordered = [dict(reversed(list(e.items()))) for e in glossary]
    draft_mod.check_inputs(tmp_path, "text", reordered, "draft-b.yaml")
    changed = json.loads(json.dumps(glossary))
    changed[0]["variants"][0]["id"] = "C_SOMEONE_ELSE"
    with pytest.raises(SystemExit, match="glossary.json differ"):
        draft_mod.check_inputs(tmp_path, "text", changed, "draft-b.yaml")


def _narin_raw() -> dict:
    return yaml.safe_load((NARIN / "case.yaml").read_text(encoding="utf-8"))


def _two_drafts(tmp_path: Path) -> Path:
    """A is narin's case; B rewords Q1, gives line 0 another speaker, drops M3, adds a moment and ends earlier."""
    d = tmp_path / "rc3" / "narin_ep01"
    d.mkdir(parents=True)
    for name in ("source.txt", "glossary.json"):
        shutil.copy2(NARIN / name, d / name)
    a = _narin_raw()
    b = _narin_raw()
    b["answer_key"]["questions"][0]["q"] = "나린이 되풀이해서 꾸는 꿈은?"
    b["contract"]["locked_lines"][0]["speaker_id"] = "C_MYSTERIOUS_MAN_PRESENT"
    b["contract"]["required_moments"] = b["contract"]["required_moments"][:2] + [
        {"id": "M9", "source_refs": ["P0005"], "description": "B only"}
    ]
    b["answer_key"]["ending_ref"] = "P0006"
    for name, raw in (("draft-a.yaml", a), ("draft-b.yaml", b)):
        (d / name).write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return d


def test_compare_marks_and_merge(tmp_path):
    d = _two_drafts(tmp_path)
    result = cmp.compare(d)
    marks = result["marks"]
    assert marks["question:Q1"] == "agreed"  # same refs, other wording
    assert (marks["line:0"], marks["line:3"]) == ("only_a", "only_b")  # same line, other speaker
    assert marks["line:1"] == marks["line:2"] == "agreed"
    assert (marks["moment:M3"], marks["moment:M4"]) == ("only_a", "only_b")
    assert marks["ending"] == "only_a" and "P0006" in result["notes"]["ending"]
    assert all(marks[f"must_not:{i}"] == "agreed" for i in range(3))
    case = load_case(d)
    assert case.draft and case.answer_key.questions[0].q == _narin_raw()["answer_key"]["questions"][0]["q"]
    assert case.answer_key.ending_ref == "P0007"
    assert result["case_digest"] == case_digest(d)


@pytest.mark.parametrize("a_refs, b_refs, agreed", [
    (["P1", "P2", "P3", "P4", "P5"], ["P1", "P2", "P3", "P6", "P7", "P8"], True),  # 3 shared of 5: mostly
    (["P1", "P2", "P3", "P4", "P5"], ["P1", "P2", "P6", "P7", "P8"], False),  # 2 of 5: not
    (["P1", "P2"], ["P2", "P3", "P4", "P5"], True),  # 1 of the smaller 2
])
def test_moments_agree_when_their_refs_mostly_overlap(a_refs, b_refs, agreed):
    a = {"contract": {"required_moments": [{"id": "M1", "source_refs": a_refs, "description": "a"}]}, "answer_key": {}}
    b = {"contract": {"required_moments": [{"id": "M1", "source_refs": b_refs, "description": "b"}]}, "answer_key": {}}
    case, marks, _ = cmp.merge(a, b)
    assert (marks["moment:M1"] == "agreed") is agreed
    assert len(case["contract"]["required_moments"]) == (1 if agreed else 2)


def test_compare_refuses_to_replace_a_case(tmp_path):
    d = _two_drafts(tmp_path)
    shutil.copy2(NARIN / "case.yaml", d / "case.yaml")
    with pytest.raises(ValueError, match="--force"):
        cmp.compare(d)


# --- review page and apply (#1076 W3, W4, S16) --------------------------------------------------------------------


def _case_copy(tmp_path: Path, case_id: str = "narin_ep01", **fields) -> Path:
    d = tmp_path / "rc3" / case_id
    shutil.copytree(NARIN, d)
    raw = {**_narin_raw(), "case_id": case_id, **fields}
    (d / "case.yaml").write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return d


def _review(d: Path, reviewer="kim", **overrides) -> dict:
    raw = yaml.safe_load((d / "case.yaml").read_text(encoding="utf-8"))
    decisions = {k: {"action": "keep"} for k in cmp.item_keys(raw)}
    decisions.update(overrides)
    return {"format": 1, "case_id": d.name, "case_digest": case_digest(d), "reviewer": reviewer,
            "seconds": 600, "decisions": decisions}


def test_page_has_no_run_ids_and_puts_disagreements_first(tmp_path, monkeypatch):
    d = _two_drafts(tmp_path)
    cmp.compare(d)
    monkeypatch.setattr(rv, "find_case_dir", lambda cid: d)
    path = rv.write_page("narin_ep01", tmp_path / "pages")
    page = path.read_text(encoding="utf-8")
    assert _narin_raw()["exported_from"]["run"] not in page and case_digest(d) in page
    data = rv.page_data(d)
    marks = [it["mark"] for it in data["items"]]
    assert marks.index("agreed") > max(i for i, m in enumerate(marks) if m in ("only_a", "only_b"))


def test_guideline_checklists(tmp_path):
    g = tmp_path / "GUIDELINE.md"
    g.write_text("# Guide\n## Questions\nprose\n- [ ] answerable from the text\n### Example\n- [ ] one fact\n"
                 "## Locked lines\n- [ ] word for word\n", encoding="utf-8")
    assert rv.guideline_checklists(g) == {"question": ["answerable from the text", "one fact"],
                                         "line": ["word for word"]}


def test_apply_keep_edit_drop(tmp_path):
    d = _case_copy(tmp_path)
    for name in ("compare.json", "draft-a.yaml", "draft-b.yaml"):
        (d / name).write_text("{}", encoding="utf-8")
    review = _review(d, **{
        "question:Q1": {"action": "edit", "fields": {"q": "새 질문", "a": "새 답", "source_refs": ["P0004", "P0005"]}},
        "line:0": {"action": "edit", "fields": {"text": "내가 자격을 갖추면", "speaker_id": "C_MYSTERIOUS_BOY_CHILD",
                                               "source_ref": "P0004"}},
        "moment:M2": {"action": "drop"},
        "must_not:1": {"action": "drop"},
    })
    entry = rv.apply_review(review, d, today="2026-12-14")
    case = load_case(d)
    assert not case.draft and case.labeled_by == "kim" and case.checked_by == "kim"
    assert [m.id for m in case.contract.required_moments] == ["M1", "M3"]
    assert case.answer_key.questions[0].q == "새 질문" and case.answer_key.questions[0].source_refs == ["P0004", "P0005"]
    assert case.contract.locked_lines[0].text == "내가 자격을 갖추면"
    assert case.contract.locked_lines[0].speaker.startswith("미스터리한 남자")
    assert len(case.answer_key.must_not) == 2
    assert not any((d / n).exists() for n in ("compare.json", "draft-a.yaml", "draft-b.yaml"))
    assert (entry["kept"], entry["edited"], entry["dropped"], entry["minutes"]) == (11, 2, 2, 10.0)
    logged = [json.loads(x) for x in (d.parent / "review_log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert logged == [entry] and entry["case_digest"] == case_digest(d)


def test_apply_refuses_a_stale_digest(tmp_path):
    d = _case_copy(tmp_path)
    review = _review(d)
    with (d / "case.yaml").open("a", encoding="utf-8") as f:
        f.write("\n")
    with pytest.raises(ValueError, match="changed since"):
        rv.apply_review(review, d)


@pytest.mark.parametrize("override, match", [
    ({"moment:M1": {"action": "edit", "fields": {"description": "x", "source_refs": ["P9999"]}}}, "P9999"),
    ({"line:1": {"action": "edit", "fields": {"text": "없는 대사", "speaker_id": None, "source_ref": "P0006"}}},
     "word for word"),
    ({"question:Q1": {"action": "edit", "fields": {"q": "", "a": "a", "source_refs": ["P0004"]}}}, "needs text"),
    ({"question:Q9": {"action": "keep"}}, "no item question:Q9"),
])
def test_apply_refuses_a_bad_edit_and_writes_nothing(tmp_path, override, match):
    d = _case_copy(tmp_path)
    before = (d / "case.yaml").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match=match):
        rv.apply_review(_review(d, **override), d)
    assert (d / "case.yaml").read_text(encoding="utf-8") == before
    assert not (d.parent / "review_log.jsonl").exists()


def test_apply_refuses_an_undecided_item(tmp_path):
    d = _case_copy(tmp_path)
    review = _review(d)
    del review["decisions"]["ending"]
    with pytest.raises(ValueError, match="no decision for ending"):
        rv.apply_review(review, d)


# --- spot checks and agreement (#1076 W5, W6) ---------------------------------------------------------------------


def test_spot_draws_one_in_five_and_keeps_pending_picks(tmp_path):
    for i in range(6):
        _case_copy(tmp_path, f"c{i}", draft=False)
    _case_copy(tmp_path, "still_draft")
    roots = [tmp_path / "rc3"]
    picked, new = rv.spot_pick(roots, seed=7)
    assert new and len(picked) == 2 and "still_draft" not in picked
    assert rv.spot_pick(roots, seed=99) == (picked, False)  # no redraw while picks wait
    for cid in picked:
        rv.spot_result(cid, "ok", "pd", roots=roots)
    again, new = rv.spot_pick(roots, seed=7)
    assert new and len(again) == 1 and not set(again) & set(picked)


def test_sent_back_case_is_a_draft_again(tmp_path):
    d = _case_copy(tmp_path, "c0", draft=False)
    roots = [tmp_path / "rc3"]
    with pytest.raises(ValueError, match="--reason"):
        rv.spot_result("c0", "sent-back", "pd", roots=roots)
    entry = rv.spot_result("c0", "sent-back", "pd", "Q3 answer is wrong", roots=roots)
    assert load_case(d).draft and entry["result"] == "sent-back"
    with pytest.raises(ValueError, match="not an approved case"):
        rv.spot_result("c0", "ok", "pd", roots=roots)


def _decisions(actions: str) -> dict:
    kinds = ["moment:M1", "moment:M2", "line:0", "line:1", "question:Q1", "question:Q2", "question:Q3",
             "must_not:0", "must_not:1", "ending"]
    names = {"k": "keep", "e": "edit", "d": "drop"}
    return {k: {"action": names[a]} for k, a in zip(kinds, actions, strict=True)}


def _file(case_id, reviewer, actions, digest="d"):
    return {"case_id": case_id, "reviewer": reviewer, "case_digest": digest, "decisions": _decisions(actions)}


def test_agreement_rate_per_type_and_verdict():
    out = rv.agreement([_file("c1", "kim", "kkkkkkkkkk"), _file("c1", "lee", "kkkkkkkked"),
                        _file("c2", "kim", "kkkkkkkkkk"), _file("c2", "lee", "kkkkkkkkkk")])
    assert out["overall"] == (18, 20) and out["passed"]
    assert out["types"]["must_not"] == (3, 4) and out["types"]["ending"] == (1, 2)
    assert out["types"]["question"] == (6, 6)
    low = rv.agreement([_file("c1", "kim", "kkkkkkkkkk"), _file("c1", "lee", "dddkkkkkkk")])
    assert low["rate"] == pytest.approx(0.7) and not low["passed"]


@pytest.mark.parametrize("files, match", [
    ([_file("c1", "kim", "k" * 10), _file("c1", "kim", "k" * 10)], "two reviewers"),
    ([_file("c1", "kim", "k" * 10)], "two reviewers"),
    ([_file("c1", "kim", "k" * 10), _file("c1", "lee", "k" * 10, digest="other")], "different versions"),
])
def test_agreement_refuses_unpaired_reviews(files, match):
    with pytest.raises(ValueError, match=match):
        rv.agreement(files)


# --- split (#1076 H1, S11) -----------------------------------------------------------------------------------------

from datetime import date  # noqa: E402

from scripts.rc3_eval import split as sp  # noqa: E402

# Minimums of 1 per side, so a small fake set can meet them.
SPLIT_MATRIX = {
    "min_per_side": 1,
    "dimensions": {
        "genre": {"required": ["horror", "fantasy"]},
        "position": {"required": ["first", "later"]},
        "split": {"required": ["blank", "line"]},
        "brief": {"values": {"b1": {}}, "required": ["b1"]},
    },
}
HELD_VALUES = {"genre": "fantasy", "position": "later", "length": None, "split": "line", "brief": "b1"}


def _split(series: dict, moves=(), version=1) -> sp.Split:
    return sp.parse_split({"held_out_version": version, "series": series, "moves": list(moves)})


def _train(**kw):
    return {"side": "train", "since": "2026-12-01", **kw}


def _held(*case_ids, **values):
    return {"side": "held_out", "since": "2027-02-05", "cases": {c: {**HELD_VALUES, **values} for c in case_ids}}


def _balanced_repo():
    """Train cases covering every value once; held-out recorded in the split."""
    return [_fake("t1", series="t", genre="horror", chapter=1, split="blank"),
            _fake("t2", series="t", genre="fantasy", chapter=2, split="line")]


def _good_split(**extra_series):
    return _split({"t": _train(), "h": {**_held("h1"), **{}},
                   "h2s": _held("h2", genre="horror", position="first", split="blank"), **extra_series})


def test_good_split_passes():
    res = sp.check(_good_split(), _balanced_repo(), SPLIT_MATRIX)
    assert res.ok, res.problems


def test_split_yaml_round_trip_keeps_from():
    s = _split({"t": _train(), "h": _held("h1")},
               moves=[{"series": "old", "from": "held_out", "to": "train", "reason": "budget spent", "date": "2027-03-01"}])
    data = s.to_yaml_dict()
    assert data["moves"][0]["from"] == "held_out" and "cases" not in data["series"]["t"]
    assert sp.parse_split(yaml.safe_load(yaml.safe_dump(data))) == s


@pytest.mark.parametrize("raw, match", [
    ({"held_out_version": 1, "moves": [{"series": "s", "from": "train", "to": "held_out", "reason": "x",
                                        "date": "2027-01-01"}]}, "never train -> held_out"),
    ({"held_out_version": 1, "series": {"t": {**_train(), "cases": {"c": {}}}}}, "only a held-out series"),
    ({"held_out_version": 1, "series": {"t": {"side": "test", "since": "2026-12-01"}}}, "series.t.side"),
    ({"held_out_version": 0}, "held_out_version"),
    ({"held_out_version": 1, "extra": 1}, "extra"),
])
def test_split_model_refuses(raw, match):
    with pytest.raises(ValueError, match=match):
        sp.parse_split(raw)


def test_check_refuses_a_case_under_two_series():
    split = _good_split(other=_held("h1"))
    assert any("recorded under two series" in p for p in sp.check(split, _balanced_repo(), SPLIT_MATRIX).problems)


def test_check_refuses_a_repo_case_whose_series_disagrees():
    cases = [*_balanced_repo(), _fake("h1", series="t")]  # same id as a held-out case of series h
    assert any("held-out under 'h'" in p for p in sp.check(_good_split(), cases, SPLIT_MATRIX).problems)


def test_check_refuses_an_unrecorded_case_of_a_held_out_series_and_warns_on_one_not_put():
    cases = [*_balanced_repo(), _fake("h9", series="h"), _fake("h1", series="h")]
    res = sp.check(_good_split(), cases, SPLIT_MATRIX)
    assert any(p.startswith("h9:") and "isn't recorded" in p for p in res.problems)
    assert res.warnings == ["h1: held-out but still in the repo; run heldout.py put"]


def test_check_refuses_unassigned_series():
    res = sp.check(_good_split(), [*_balanced_repo(), _fake("n1", series="new")], SPLIT_MATRIX)
    assert "n1: series 'new' is not in split.yaml" in res.problems


@pytest.mark.parametrize("reason", [sp.REASON_PHASE_1, sp.REASON_RULES])
def test_check_refuses_a_fixed_series_on_held_out(reason):
    fixed = sp.Fixed(train={"h": reason})
    res = sp.check(_good_split(), _balanced_repo(), SPLIT_MATRIX, fixed=fixed)
    assert res.problems == [f"series 'h' is held-out, but must be train: {reason}"]


def test_check_refuses_a_move_undone_in_the_file():
    move = {"series": "h", "from": "held_out", "to": "train", "reason": "v1 spent", "date": "2027-03-01"}
    split = _split({"t": _train(), "h": _held("h1"), "h2s": _held("h2", genre="horror", position="first",
                                                                  split="blank")}, moves=[move])
    assert any("moved to train on 2027-03-01" in p for p in sp.check(split, _balanced_repo(), SPLIT_MATRIX).problems)


def test_check_against_the_previous_split():
    move = {"series": "x", "from": "held_out", "to": "train", "reason": "v1 spent", "date": "2027-03-01"}
    previous = _split({"t": _train(), "h": _held("h1"), "x": _train(), "y": _held("y1"), "z": _train()},
                      moves=[move])
    now = _split({"t": _train(), "h": _held("h1"), "x": _train(), "y": _train(),
                  "h2s": _held("h2", genre="horror", position="first", split="blank")},
                 moves=[{**move, "reason": "rewritten"}])
    problems = sp.check(now, _balanced_repo(), SPLIT_MATRIX, previous=previous).problems
    assert "moves: entries already committed were changed or removed; moves only grow" in problems
    assert "series 'y' moved held-out -> train without a moves entry" in problems
    assert "series 'z' was train and has been removed" in problems
    # x's move is committed and still says train, so x itself is fine.
    assert not any("'x'" in p for p in problems)

    back = _split({"t": _train(), "h": _held("h1"), "x": _held("x1"), "y": _held("y1"), "z": _held("z1"),
                   "h2s": _held("h2", genre="horror", position="first", split="blank")}, moves=[move])
    problems = sp.check(back, _balanced_repo(), SPLIT_MATRIX, previous=previous).problems
    assert any("'x' moved to train" in p for p in problems)  # the committed move undone
    assert "series 'z' was train and is held-out now; a series never moves to held-out" in problems


def test_check_refuses_a_value_below_the_minimum_per_side():
    split = _split({"t": _train(), "h": _held("h1")})  # held-out has no horror, first or blank case
    problems = sp.check(split, _balanced_repo(), SPLIT_MATRIX).problems
    assert "genre horror: below the minimum 1 on held_out 0" in problems
    assert "split blank: below the minimum 1 on held_out 0" in problems


def test_rule_items_found_by_sidecar_or_tag(tmp_path):
    def make(name, case_extra=None, sidecar=None):
        d = tmp_path / name
        d.mkdir()
        raw = {"case_id": name, "series": f"s_{name}", "answer_key": {"questions": [{"id": "q", "q": "?", "a": "!"}]}}
        if case_extra:
            raw["answer_key"].update(case_extra)
        (d / "case.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
        if sidecar is not None:
            (d / sp.CORRECTIONS_SIDECAR).write_text(yaml.safe_dump(sidecar), encoding="utf-8")
        return d

    assert sp.has_rule_items(make("side", sidecar=[{"key": "R3 c1", "rule": "R3"}]))
    assert not sp.has_rule_items(make("empty_side", sidecar=[]))
    assert sp.has_rule_items(make("tag", {"must_not": ["[R3 B12] the script softens the threat"]}))
    assert not sp.has_rule_items(make("plain", {"must_not": ["the script softens [R3] the threat"]}))
    make("narin_ep01")
    fixed = sp.fixed_train([tmp_path])
    assert fixed.train == {"s_side": sp.REASON_RULES, "s_tag": sp.REASON_RULES, "s_narin_ep01": sp.REASON_PHASE_1}
    assert fixed.unplaced == []


def test_rule_case_without_a_series_is_unplaced(tmp_path):
    d = tmp_path / "abc_12345678"
    d.mkdir()
    (d / "case.yaml").write_text(yaml.safe_dump({"case_id": d.name}), encoding="utf-8")
    (d / sp.CORRECTIONS_SIDECAR).write_text(yaml.safe_dump([{"key": "R1 c"}]), encoding="utf-8")
    fixed = sp.fixed_train([tmp_path])
    assert fixed.train == {} and fixed.unplaced[0].startswith("abc_12345678: #1072 rule items")


def _fake_set():
    """12 series of 2 cases; each value appears in at least 4 series, so a third held-out can meet min 1 per side."""
    cases = []
    for i in range(12):
        genre = ("horror", "fantasy")[i % 2]
        split = ("blank", "line")[(i // 2) % 2]
        for ep in (1, 2):
            cases.append(_fake(f"s{i}_ep{ep}", series=f"s{i}", genre=genre, chapter=ep if i % 3 else 1, split=split))
    return cases


def test_proposal_meets_the_minimums_seeded_and_keeps_fixed_series_on_train():
    cases = _fake_set()
    fixed = {"s0": sp.REASON_PHASE_1, "s1": sp.REASON_RULES}
    p = sp.propose(cases, SPLIT_MATRIX, seed=7, fixed=fixed, today=date(2027, 2, 1))
    assert p.shortfall == 0
    assert p.target_cases == 8 and p.held_out_cases == 8
    assert p.split.side("s0") == "train" and p.split.series["s0"].reason == sp.REASON_PHASE_1
    assert p.split.side("s1") == "train"
    held = [n for n, e in p.split.series.items() if e.side == "held_out"]
    assert held and all(p.split.series[n].cases for n in held)
    # The proposal passes check, and the same seed gives the same proposal.
    res = sp.check(p.split, cases, SPLIT_MATRIX, fixed=sp.Fixed(train=fixed))
    assert res.problems == []
    assert sp.propose(cases, SPLIT_MATRIX, seed=7, fixed=fixed, today=date(2027, 2, 1)).split == p.split
    assert "proposal, seed 7" in sp.render_proposal(p, cases, SPLIT_MATRIX)
    assert sp.parse_split(yaml.safe_load(sp.proposal_text(p))) == p.split


def test_proposal_keeps_the_existing_split():
    cases = _fake_set()
    existing = _split({"s2": _train(reason="placed"), "gone": _held("g1")},
                      moves=[{"series": "s2", "from": "held_out", "to": "train", "reason": "r", "date": "2027-01-01"}],
                      version=2)
    p = sp.propose(cases, SPLIT_MATRIX, seed=1, existing=existing)
    assert p.split.series["s2"].reason == "placed" and p.split.side("gone") == "held_out"
    assert p.split.held_out_version == 2 and p.split.moves == existing.moves


def test_proposal_refuses_cases_without_a_series():
    with pytest.raises(ValueError, match="without a series can't be split: a"):
        sp.propose([_fake("a", series=None)], SPLIT_MATRIX, seed=1)


# --- held-out store, budget and report (#1076 H2-H6, S12-S14; #1086 S8, H3) ----------------------------------------

import ast  # noqa: E402
import asyncio  # noqa: E402
import json as _json  # noqa: E402
from argparse import Namespace  # noqa: E402

from scripts.rc3_eval import heldout  # noqa: E402
from scripts.rc3_eval import run as run_mod  # noqa: E402
from scripts.rc3_eval import store as store_mod  # noqa: E402
from tests.test_rc3_eval_store import FakeS3  # noqa: E402

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
HELDOUT_IMPORTERS = {"run.py", "heldout.py"}


def _imports_heldout(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name.split(".")[-1] == "heldout" for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[-1] == "heldout" or any(a.name == "heldout" for a in node.names):
                return True
        # importlib.import_module("scripts.rc3_eval.heldout") and __import__(...)
        if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in (
                "import_module", "__import__"):
            if any(isinstance(a, ast.Constant) and str(a.value).split(".")[-1] == "heldout" for a in node.args):
                return True
    return False


def test_only_run_and_heldout_import_heldout():
    """H5: held-out cases load only through ``run.py --held-out`` and ``heldout.py names`` (#1079 G3)."""
    found = sorted(str(p.relative_to(SCRIPTS)) for p in SCRIPTS.rglob("*.py")
                   if _imports_heldout(p) and not (p.parent.name == "rc3_eval" and p.name in HELDOUT_IMPORTERS))
    assert found == []
    assert _imports_heldout(SCRIPTS / "rc3_eval" / "run.py")  # the scan does see an import


def test_only_heldout_names_the_held_out_prefix():
    """#1086 H3: no other module under scripts/ names the prefix, and the store's prefixes are runs and private only."""
    named = sorted(str(p.relative_to(SCRIPTS)) for p in SCRIPTS.rglob("*.py")
                   if "rc3-eval/held-out" in p.read_text(encoding="utf-8") and p != SCRIPTS / "rc3_eval" / "heldout.py")
    assert named == []
    tree = ast.parse((SCRIPTS / "rc3_eval" / "store.py").read_text(encoding="utf-8"))
    prefixes = sorted(node.value for node in ast.walk(tree)
                      if isinstance(node, ast.Constant) and isinstance(node.value, str)
                      and node.value.startswith("rc3-eval/"))
    assert prefixes == ["rc3-eval/private/", "rc3-eval/runs/"]


def test_run_costs_match_the_budget():
    assert run_mod.HELD_OUT_COSTS == heldout.COSTS


def test_points_arithmetic_and_refusal_at_the_limit(tmp_path):
    uses = tmp_path / "uses.jsonl"

    def charge(kind, version=1):
        return heldout.charge(kind, "why", version, who="kim", path=uses, today="2027-02-05")

    assert charge("per_case")["points"] == 3
    charge("per_case")
    charge("promotion")
    charge("decision", version=2)  # another version's budget
    assert heldout.points_left(heldout.read_uses(uses), 1) == 2
    assert heldout.points_left(heldout.read_uses(uses), 2) == 9
    with pytest.raises(heldout.BudgetError, match="2 point\\(s\\) left and a per_case use costs 3"):
        charge("per_case")
    assert len(heldout.read_uses(uses)) == 4  # a refusal records nothing
    charge("promotion")
    assert heldout.points_left(heldout.read_uses(uses), 1) == 0
    with pytest.raises(heldout.BudgetError):
        charge("decision")
    entry = heldout.read_uses(uses)[0]
    assert entry == {"date": "2027-02-05", "version": 1, "kind": "per_case", "points": 3, "reason": "why",
                     "who": "kim", "run_id": None}
    with pytest.raises(heldout.HeldOutError, match="needs a reason"):
        heldout.charge("decision", "  ", 1, path=uses)
    with pytest.raises(heldout.HeldOutError, match="unknown use"):
        heldout.charge("peek", "x", 1, path=uses)


def _args(**kw):
    base = {"held_out": True, "use": "decision", "reason": "first held-out baseline", "show_held_out_cases": False,
            "local": False, "set_baseline": False, "case": None, "include_drafts": False}
    return Namespace(**{**base, **kw})


@pytest.mark.parametrize("kw, match", [
    ({}, None),
    ({"use": "per_case", "show_held_out_cases": True}, None),
    ({"show_held_out_cases": True}, "--use per_case"),
    ({"reason": " "}, "needs --use and --reason"),
    ({"use": None}, "needs --use and --reason"),
    ({"local": True}, "--local: not with --held-out"),
    ({"set_baseline": True, "case": ["a"]}, "--set-baseline, --case: not with --held-out"),
    ({"held_out": False}, "--use, --reason: only with --held-out"),
    ({"held_out": False, "use": None, "reason": None}, None),
])
def test_held_out_flags(kw, match):
    problem = run_mod.held_out_arg_problem(_args(**kw))
    assert (problem is None) if match is None else (match in problem)


@pytest.fixture
def held_split(tmp_path, monkeypatch):
    path = tmp_path / "split.yaml"
    path.write_text(yaml.safe_dump({
        "held_out_version": 3,
        "series": {
            "narin": {"side": "train", "since": "2026-12-01"},
            "harbor": {"side": "held_out", "since": "2027-02-05",
                       "cases": {"harbor_ep03": {"genre": "romance-fantasy"}}},
        },
    }), encoding="utf-8")
    monkeypatch.setattr(heldout, "SPLIT_PATH", path)
    return path


def test_put_list_and_load_keep_the_digest_and_delete_the_local_copy(tmp_path, monkeypatch, held_split):
    s3 = FakeS3().install(monkeypatch)
    d = _case_copy(tmp_path, "harbor_ep03", draft=False, series="harbor")
    digest = case_digest(d)
    out = asyncio.run(heldout.put(d, check_git=False))
    assert "held-out v3" in out and not d.exists()
    assert all(k.startswith("rc3-eval/held-out/v3/harbor_ep03/") for k in s3.objects)
    assert asyncio.run(heldout.list_cases(3)) == [heldout.Entry("harbor_ep03", digest)]
    cases = asyncio.run(heldout.load(tmp_path / "tmp", 3))
    assert [c.case_id for c in cases] == ["harbor_ep03"]
    assert case_digest(cases[0].directory) == digest
    # A run's results under the same version don't read as a case.
    s3.objects["rc3-eval/held-out/v3/runs/20270205T101500Z-3fa2-heldout/manifest.json"] = b"{}"
    assert [e.case_id for e in asyncio.run(heldout.list_cases(3))] == ["harbor_ep03"]


@pytest.mark.parametrize("fields, match", [
    ({"series": "narin"}, "not held-out"),
    ({"series": "harbor", "draft": True}, "a draft"),
    ({"series": "harbor", "case_id": "harbor_ep09"}, "not recorded under series 'harbor'"),
])
def test_put_refuses_and_uploads_nothing(tmp_path, monkeypatch, held_split, fields, match):
    s3 = FakeS3().install(monkeypatch)
    case_id = fields.pop("case_id", "harbor_ep03")
    d = _case_copy(tmp_path, case_id, **{"draft": False, **fields})
    with pytest.raises(heldout.HeldOutError, match=match):
        asyncio.run(heldout.put(d, check_git=False))
    assert d.exists() and s3.objects == {}


def test_put_refuses_another_version_of_the_case(tmp_path, monkeypatch, held_split):
    FakeS3().install(monkeypatch)
    d = _case_copy(tmp_path, "harbor_ep03", draft=False, series="harbor")
    asyncio.run(heldout.put(d, check_git=False))
    d = _case_copy(tmp_path, "harbor_ep03", draft=False, series="harbor", genre="horror")
    with pytest.raises(heldout.HeldOutError, match="another version"):
        asyncio.run(heldout.put(d, check_git=False))
    assert d.exists()


def _refresh_roots(tmp_path: Path) -> dict[str, Path]:
    return {"public_dir": tmp_path / "public", "private_dir": tmp_path / "private",
            "uses_path": tmp_path / "uses.jsonl"}


def test_refresh_dry_run_lists_the_moves_and_changes_nothing(tmp_path, monkeypatch, held_split):
    s3 = FakeS3().install(monkeypatch)
    asyncio.run(heldout.put(_case_copy(tmp_path, "harbor_ep03", draft=False, series="harbor"), check_git=False))
    roots = _refresh_roots(tmp_path)
    heldout.charge("decision", "first held-out baseline", 3, who="kim", path=roots["uses_path"], today="2027-02-05")
    before_split, before_s3 = held_split.read_bytes(), dict(s3.objects)
    reads = len(s3.uploads)

    async def no_fetch(*_a, **_k):
        raise AssertionError("a dry run fetched a held-out case")

    monkeypatch.setattr(heldout, "_fetch_case", no_fetch)
    lines = asyncio.run(heldout.refresh(**roots))

    assert lines[0] == "held-out v3 -> v4"
    assert "  move harbor: held_out -> train (harbor_ep03)" in lines
    assert "  v3 still has 9 of 10 points; they are not carried over" in lines
    assert lines[-1].startswith("dry run")
    assert held_split.read_bytes() == before_split and s3.objects == before_s3 and len(s3.uploads) == reads
    assert not roots["public_dir"].exists() and not roots["private_dir"].exists()


def test_refresh_moves_cases_by_consent_and_starts_the_next_version(tmp_path, monkeypatch):
    s3 = FakeS3().install(monkeypatch)
    path = tmp_path / "split.yaml"
    path.write_text(yaml.safe_dump({
        "held_out_version": 3,
        "series": {
            "narin": {"side": "train", "since": "2026-12-01"},
            "old": {"side": "train", "since": "2027-01-01"},
            "harbor": {"side": "held_out", "since": "2027-02-05", "cases": {"harbor_ep03": {}, "harbor_ep04": {}}},
        },
        "moves": [{"series": "old", "from": "held_out", "to": "train", "reason": "v2", "date": "2027-01-01"}],
    }), encoding="utf-8")
    monkeypatch.setattr(heldout, "SPLIT_PATH", path)
    asyncio.run(heldout.put(_case_copy(tmp_path, "harbor_ep03", draft=False, series="harbor"), check_git=False))
    asyncio.run(heldout.put(_case_copy(tmp_path, "harbor_ep04", draft=False, series="harbor",
                                       consent={"client_agreed": False}), check_git=False))
    digest = {e.case_id: e.case_digest for e in asyncio.run(heldout.list_cases(3))}
    roots = _refresh_roots(tmp_path)

    lines = asyncio.run(heldout.refresh(yes=True, today=date(2027, 4, 1), **roots))

    public, private = roots["public_dir"] / "harbor_ep03", roots["private_dir"] / "harbor_ep04"
    assert case_digest(public) == digest["harbor_ep03"] and not (public / "manifest.json").exists()
    assert case_digest(private) == digest["harbor_ep04"]
    assert not (roots["public_dir"] / "harbor_ep04").exists() and not (roots["private_dir"] / "harbor_ep03").exists()
    assert "rc3-eval/private/harbor_ep04/manifest.json" in s3.objects  # a private case isn't left on one laptop
    assert not any(k.startswith("rc3-eval/private/harbor_ep03/") for k in s3.objects)
    assert "rc3-eval/held-out/v3/harbor_ep03/manifest.json" in s3.objects  # v3 stays, for its runs

    new = sp.load_split(path)
    assert new.held_out_version == 4
    assert new.series["harbor"].side == "train" and not new.series["harbor"].cases
    assert [(m.series, m.from_, m.to, m.date) for m in new.moves] == [
        ("old", "held_out", "train", date(2027, 1, 1)), ("harbor", "held_out", "train", date(2027, 4, 1))]
    assert heldout.points_left(heldout.read_uses(roots["uses_path"]), 4) == heldout.BUDGET
    assert any("harbor_ep04: private" in line and "not pushed" not in line for line in lines)
    # The moves pass the split's own rules against the version before.
    previous = sp.parse_split(yaml.safe_load(yaml.safe_dump({
        "held_out_version": 3, "series": {"old": {"side": "train", "since": "2027-01-01"},
                                          "harbor": {"side": "held_out", "since": "2027-02-05"}},
        "moves": [{"series": "old", "from": "held_out", "to": "train", "reason": "v2", "date": "2027-01-01"}]})))
    assert sp.check(new, [], {}, previous=previous).problems == []


@pytest.mark.parametrize("setup, match", [
    ("missing", "harbor_ep03: recorded under series 'harbor' but not in held-out v3"),
    ("exists", "harbor_ep03: .*public/harbor_ep03 already exists"),
    ("unrecorded", "stray_ep01: in held-out v3 but not recorded"),
    ("interrupted", "stray_ep01: no manifest in held-out v3"),
])
def test_refresh_refuses_and_writes_nothing(tmp_path, monkeypatch, held_split, setup, match):
    s3 = FakeS3().install(monkeypatch)
    roots = _refresh_roots(tmp_path)
    if setup != "missing":
        asyncio.run(heldout.put(_case_copy(tmp_path, "harbor_ep03", draft=False, series="harbor"), check_git=False))
    if setup == "exists":
        (roots["public_dir"] / "harbor_ep03").mkdir(parents=True)
    if setup in ("unrecorded", "interrupted"):
        s3.objects["rc3-eval/held-out/v3/stray_ep01/case.yaml"] = b"x"
        if setup == "unrecorded":
            s3.objects["rc3-eval/held-out/v3/stray_ep01/manifest.json"] = b'{"case_digest": "d", "files": {}}'
    before = held_split.read_bytes()
    with pytest.raises(heldout.HeldOutError, match=match):
        asyncio.run(heldout.refresh(yes=True, **roots))
    assert held_split.read_bytes() == before
    assert not (roots["public_dir"] / "harbor_ep03" / "case.yaml").exists()


def test_load_refuses_an_interrupted_put(tmp_path, monkeypatch):
    s3 = FakeS3().install(monkeypatch)
    s3.objects["rc3-eval/held-out/v1/half_ep01/case.yaml"] = b"x"
    with pytest.raises(heldout.HeldOutError, match="no manifest for half_ep01"):
        asyncio.run(heldout.load(tmp_path, 1))


def test_names_writes_names_only_records_a_free_use_and_leaves_no_case(tmp_path, monkeypatch, held_split):
    """#1079 G3: the names file holds the held-out version and its names and IDs; the cases don't outlive the call."""
    from scripts.rc3_optimizer import guards

    FakeS3().install(monkeypatch)
    d = _case_copy(tmp_path, "harbor_ep03", draft=False, series="harbor")
    expected = guards.glossary_names(_json.loads((d / "glossary.json").read_text(encoding="utf-8")))
    asyncio.run(heldout.put(d, check_git=False))
    uses, names_path = tmp_path / "uses.jsonl", tmp_path / "state" / "heldout_names.json"
    heldout.charge("promotion", "O001", 3, who="kim", path=uses)
    heldout.charge("promotion", "O002", 3, who="kim", path=uses)
    heldout.charge("promotion", "O003", 3, who="kim", path=uses)
    heldout.charge("promotion", "O004", 3, who="kim", path=uses)
    heldout.charge("promotion", "O005", 3, who="kim", path=uses)  # the budget is spent; names still runs
    seen: list[Path] = []
    real_load = heldout.load

    async def watched_load(tmpdir, version):
        seen.append(Path(tmpdir))
        return await real_load(tmpdir, version)

    monkeypatch.setattr(heldout, "load", watched_load)
    line = asyncio.run(heldout.write_names(uses_path=uses, names_path=names_path, today="2027-02-06"))

    assert expected and "held-out v3" in line
    written = _json.loads(names_path.read_text(encoding="utf-8"))
    assert written == {"version": 3, "names": sorted(expected)}
    assert guards.load_heldout_names(3, names_path) == expected
    assert seen and not seen[0].exists()  # the downloaded case is gone
    last = heldout.read_uses(uses)[-1]
    assert (last["kind"], last["points"], last["version"], last["date"]) == ("names", 0, 3, "2027-02-06")
    assert heldout.points_left(heldout.read_uses(uses), 3) == 0
    assert "names" not in run_mod.HELD_OUT_COSTS  # not a --use choice


def _held_out_run(tmp_path: Path, run_id="20270205T101500Z-3fa2-heldout") -> Path:
    d = tmp_path / "tmp" / "runs" / run_id
    d.mkdir(parents=True)
    (d / "results.json").write_text(_json.dumps({"held_out": {"version": 2}}), encoding="utf-8")
    (d / "report.md").write_text("totals\n", encoding="utf-8")
    return d


def test_upload_run_goes_under_the_held_out_prefix(tmp_path, monkeypatch):
    s3 = FakeS3().install(monkeypatch)
    d = _held_out_run(tmp_path)
    assert "uploaded" in asyncio.run(heldout.upload_run(d, pending_dir=tmp_path / "pending"))
    assert sorted(s3.objects) == [f"rc3-eval/held-out/v2/runs/{d.name}/{f}"
                                  for f in ("manifest.json", "report.md", "results.json")]
    kept = heldout.keep_report(d, "totals only\n", tmp_path / "reports")
    assert kept.name == f"{d.name}.md" and kept.read_text() == "totals only\n"


def test_failed_upload_is_kept_pending_then_sent(tmp_path, monkeypatch):
    s3 = FakeS3().install(monkeypatch)
    pending = tmp_path / "pending"
    d = _held_out_run(tmp_path)
    s3.fail_on.add(f"rc3-eval/held-out/v2/runs/{d.name}/report.md")
    line = asyncio.run(heldout.upload_run(d, pending_dir=pending))
    assert "not uploaded" in line and not d.exists() and (pending / d.name / "results.json").is_file()
    s3.fail_on.clear()
    lines = asyncio.run(heldout.upload_pending(pending))
    assert lines == [f"{d.name}: pushed 2 files; local copy deleted"]
    assert not (pending / d.name).exists()
    assert f"rc3-eval/held-out/v2/runs/{d.name}/manifest.json" in s3.objects


def test_held_out_runs_are_refused_by_the_store():
    with pytest.raises(store_mod.StoreError, match="never stored here"):
        store_mod.check_run_id("20270205T101500Z-3fa2-heldout")


def test_held_out_run_charges_first_and_leaves_no_files_on_error(tmp_path, monkeypatch):
    uses = tmp_path / "uses.jsonl"
    seen: dict[str, Path] = {}
    monkeypatch.setattr(heldout, "current_version", lambda: 4)
    monkeypatch.setattr(heldout, "USES_PATH", uses)

    async def fake_load(tmpdir, version):
        seen["tmp"] = Path(tmpdir)
        (Path(tmpdir) / "cases" / "harbor_ep03").mkdir(parents=True)
        (Path(tmpdir) / "cases" / "harbor_ep03" / "source.txt").write_text("held-out text")
        return ["case"]

    async def failing_run(*_args, **_kw):
        raise RuntimeError("sandbox went away")

    monkeypatch.setattr(heldout, "load", fake_load)
    monkeypatch.setattr(run_mod, "run_cases", failing_run)
    args = _args(candidate=None)
    with pytest.raises(RuntimeError, match="sandbox went away"):
        asyncio.run(run_mod.run_held_out(args, None))
    assert not seen["tmp"].exists()
    [use] = heldout.read_uses(uses)
    assert use["version"] == 4 and use["kind"] == "decision" and use["run_id"].endswith("-heldout")


def _scored(case_id, genre, q=0.8):
    return {"case_id": case_id, "genre": genre, "draft": False, "repeat": 1, "status": "scored",
            "run_id": f"job-{case_id}", "case_digest": "d", "scores": {
                "judge_model": "m",
                "questions": {"score": q, "questions": [{"id": "Q1", "answer": "secret answer", "grade": "correct",
                                                         "reason": "secret reason"}],
                              "must_not_checked": 1,
                              "must_not_violations": [{"statement": "secret must-not", "evidence": "secret"}],
                              "must_not_unanswered": []},
                "moments": {"score": 1.0, "items": {"M1": True}},
                "locked_lines": {"score": 0.5, "items": [{"text": "secret line", "status": "missing"}]},
                "ending": {"score": 1.0, "kept": True},
                "length": {"seconds": 58.0, "target": 60.0, "ratio": 58 / 60, "flagged": False},
                "errors": {"codes": ["E_X"], "total": 1, "contract": "applied"},
            }}


def _held_results(show=False):
    runs = [_scored("harbor_ep03", "romance-fantasy"), _scored("cove_ep02", "horror", q=0.4),
            {"case_id": "reef_ep01", "genre": "horror", "draft": False, "repeat": 1, "status": "timeout",
             "run_id": "job-reef", "reason": "took too long"}]
    inputs = {"runner_git_sha": "abc", "runner_git_dirty": False, "backend_sha": "unknown", "backend_url": "http://x",
              "config": {"qualityProfile": "p"}, "script_models": ["m"], "prompt_versions": {"rc3_story": ["v1"]},
              "judge_model": "m", "repeats": 1}
    return {"run_id": "20270205T101500Z-3fa2-heldout", "inputs": inputs, "runs": runs,
            "summary": rep_mod.summarise(runs),
            "held_out": {"version": 1, "use": "per_case" if show else "decision", "points": 3 if show else 1,
                         "points_left": 9, "reason": "first held-out baseline", "show_cases": show}}


def test_held_out_report_has_totals_only(tmp_path):
    results = _held_results()
    rep_mod.write(results, tmp_path, None)
    text = (tmp_path / "report.md").read_text(encoding="utf-8")
    for hidden in ("harbor_ep03", "cove_ep02", "reef_ep01", "job-", "secret", "took too long"):
        assert hidden not in text
    assert "## By genre" in text and "## Overall" in text and "timeout 1" in text
    assert "| 2 | 0.60 |" in text  # overall questions mean over the two scored cases
    stored = _json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    assert "secret" not in _json.dumps(stored)
    scores = stored["runs"][0]["scores"]
    assert scores["questions"] == {"score": 0.8, "grades": ["correct"], "must_not_checked": 1,
                                   "must_not_violated": 1, "must_not_unanswered": 0}
    # The stored numbers give the same metrics as the full scores.
    assert rep_mod.metrics(scores) == rep_mod.metrics(results["runs"][0]["scores"])
    assert not (tmp_path / "beats").exists()


def test_held_out_report_with_cases_paid_for_reads_like_a_train_report(tmp_path):
    results = _held_results(show=True)
    rep_mod.write(results, tmp_path, None)
    text = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "harbor_ep03" in text and "## Cases" in text and "## Details" in text and "secret must-not" in text
    assert "Held-out v1, use: per_case" in text and "held-out runs have no baseline" in text
    assert "secret reason" in (tmp_path / "results.json").read_text(encoding="utf-8")


def test_the_kept_report_has_totals_only_even_when_cases_were_paid_for():
    """#1086 S8: the copy on this machine never gives a free second look at per-case results."""
    import inspect

    text = rep_mod.render_held_out(_held_results(show=True))
    for hidden in ("harbor_ep03", "cove_ep02", "reef_ep01", "job-", "secret", "took too long", "## Cases"):
        assert hidden not in text
    assert "printed once" in text and "## Overall" in text
    source = inspect.getsource(run_mod.run_held_out)
    assert "heldout.keep_report(out_dir, report.render_held_out(" in source


def test_held_out_run_never_reaches_the_shared_store():
    """#1086 S8: a ``heldout`` run ID, the folder in the temporary directory, ``upload_run`` after the report, and no
    ``push_or_mark``."""
    import inspect

    tree = ast.parse(inspect.getsource(run_mod.run_held_out).lstrip())
    calls = {ast.unparse(c.func): c for c in ast.walk(tree) if isinstance(c, ast.Call)}
    assert [a.value for a in calls["new_run_id"].args] == ["heldout"]
    assert "store.push_or_mark" not in calls and "STATE_DIR" not in ast.unparse(tree)
    assert calls["heldout.charge"].lineno < calls["heldout.load"].lineno
    assert calls["report.write"].lineno < calls["heldout.keep_report"].lineno < calls["heldout.upload_run"].lineno
