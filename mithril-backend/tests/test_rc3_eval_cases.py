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
