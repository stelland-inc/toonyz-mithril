"""#1077 T1-T3: the experiment log model, ``trial.py start`` and the rules.yaml fields."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from scripts.rc3_corrections import rules as rules_mod
from scripts.rc3_eval import trial as trial_mod

NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)

RULES = """\
# a comment that must survive
- id: R001
  status: accepted
  category: speech_level_wrong
  rule: "Keep the formal speech level."
  exceptions: ""
  evidence: { projects: 3, pds: 3, corrections: 9, report: "2026-12-07" }
  decided_by: admin
  decided_at: 2026-12-08
  check: none
  # trailing comment of R001
- id: R002
  status: rejected
  category: speech_level_wrong
  rule: "Something else."
  exceptions: ""
  evidence: { projects: 1, pds: 1, corrections: 2, report: "2026-12-07" }
  decided_by: admin
  decided_at: 2026-12-08
  check: none
"""


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    rules_file = tmp_path / "rules.yaml"
    rules_file.write_text(RULES, encoding="utf-8")
    directory = tmp_path / "experiments"
    monkeypatch.setattr(trial_mod, "registered_changes", lambda kind: {"speech_level_drop", "no_purpose_rules"})
    return rules_file, directory


def start(env, rule="R001", kind="check", change="speech_level_drop"):
    rules_file, directory = env
    return trial_mod.start_trial(rule, kind, change, rules_file=rules_file, directory=directory, now=NOW)


def test_trial_round_trips(tmp_path: Path) -> None:
    trial = trial_mod.Trial(
        id="E004",
        rule="R001",
        category="speech_level_wrong",
        kind="check",
        change="speech_level_drop",
        status="decided",
        thresholds=trial_mod.Thresholds(**trial_mod.DEFAULT_THRESHOLDS),
        inputs={"objective": "v1", "corrections": {"file_digest": "abc", "rows": 10}},
        results=trial_mod.Results(
            catch=trial_mod.Rate(fired=7, of=9), false_alarm=trial_mod.Rate(fired=6, of=214)
        ),
        verdict="keep",
        decision="keep",
        decided_by="owner",
        times=trial_mod.Times(rule_accepted=date(2026, 12, 8), started=NOW, decided=NOW),
        shipped={"pr": "#1100"},
    )
    path = trial_mod.save_trial(trial, tmp_path)
    assert path.name == "E004.yaml"
    assert trial_mod.load_trial(path) == trial


def test_save_keeps_field_order(tmp_path: Path) -> None:
    trial = start_with_defaults()
    keys = list(yaml.safe_load(trial_mod.save_trial(trial, tmp_path).read_text(encoding="utf-8")))
    assert keys == list(trial_mod.Trial.model_fields)


def start_with_defaults() -> trial_mod.Trial:
    return trial_mod.Trial(
        id="E001",
        rule="R001",
        category="speech_level_wrong",
        kind="check",
        change="x",
        thresholds=trial_mod.Thresholds(**trial_mod.DEFAULT_THRESHOLDS),
    )


@pytest.mark.parametrize("field,value", [("kind", "guess"), ("status", "finished"), ("verdict", "maybe")])
def test_unknown_enum_value_is_refused(tmp_path: Path, field: str, value: str) -> None:
    data = start_with_defaults().model_dump(mode="json")
    data[field] = value
    path = tmp_path / "E001.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(SystemExit, match=field):
        trial_mod.load_trial(path)


def test_unknown_field_is_refused(tmp_path: Path) -> None:
    data = start_with_defaults().model_dump(mode="json") | {"notes": "free text"}
    path = tmp_path / "E001.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(SystemExit, match="notes"):
        trial_mod.load_trial(path)


def test_file_name_must_match_id(tmp_path: Path) -> None:
    path = tmp_path / "E002.yaml"
    path.write_text(yaml.safe_dump(start_with_defaults().model_dump(mode="json")), encoding="utf-8")
    with pytest.raises(SystemExit, match="file name"):
        trial_mod.load_trial(path)


def test_next_id_is_one_past_the_highest(tmp_path: Path) -> None:
    assert trial_mod.next_id(tmp_path / "missing") == "E001"
    (tmp_path / "E001.yaml").write_text("{}")
    (tmp_path / "E004.yaml").write_text("{}")
    assert trial_mod.next_id(tmp_path) == "E005"


def test_start_records_defaults_and_links_the_rule(env) -> None:
    trial = start(env)
    rules_file, directory = env
    assert trial.id == "E001"
    assert trial.thresholds.model_dump() == trial_mod.DEFAULT_THRESHOLDS
    assert trial.times.rule_accepted == date(2026, 12, 8)
    assert trial.times.started == NOW
    assert trial.status == "started"
    assert trial_mod.load_trial(directory / "E001.yaml") == trial
    rule = rules_mod.load_rules(rules_file)[0]
    assert rule["trials"] == ["E001"]
    text = rules_file.read_text(encoding="utf-8")
    assert "# a comment that must survive" in text and "# trailing comment of R001" in text
    assert "trials" not in rules_mod.load_rules(rules_file)[1]


def test_second_trial_appends_to_the_list(env) -> None:
    start(env)
    second = start(env, kind="rule_02", change="no_purpose_rules")
    assert second.id == "E002"
    assert rules_mod.load_rules(env[0])[0]["trials"] == ["E001", "E002"]


def test_start_records_a_threshold_override(env) -> None:
    rules_file, _ = env
    rules_file.write_text(
        RULES.replace("  check: none\n  # trailing", "  check: none\n  trial_thresholds: { catch: 0.8, min_positive: 12 }\n  # trailing"),
        encoding="utf-8",
    )
    trial = start(env)
    assert trial.thresholds.catch == 0.8
    assert trial.thresholds.min_positive == 12
    assert trial.thresholds.false_alarm == 0.05 and trial.thresholds.min_negative == 200


def test_block_style_trials_is_refused_and_nothing_is_written(env) -> None:
    rules_file, directory = env
    text = RULES.replace("  check: none\n  # trailing", "  check: none\n  trials:\n    - E001\n  # trailing")
    rules_file.write_text(text, encoding="utf-8")
    with pytest.raises(SystemExit, match="cannot edit"):
        start(env)
    assert rules_file.read_text(encoding="utf-8") == text
    assert not directory.exists() or not list(directory.glob("*.yaml"))


def test_edit_that_breaks_the_rules_file_is_rolled_back(env, monkeypatch: pytest.MonkeyPatch) -> None:
    rules_file, directory = env
    before = rules_file.read_text(encoding="utf-8")
    def boom(path):
        raise SystemExit("rules file is malformed")
    monkeypatch.setattr(rules_mod, "load_rules", lambda path=None, _real=rules_mod.load_rules, _n=[0]: (
        _real(path) if _n.__setitem__(0, _n[0] + 1) or _n[0] == 1 else boom(path)))
    with pytest.raises(SystemExit, match="malformed"):
        start(env)
    assert rules_file.read_text(encoding="utf-8") == before
    assert not directory.exists() or not list(directory.glob("*.yaml"))


def test_rejected_rule_is_refused(env) -> None:
    with pytest.raises(SystemExit, match="not accepted"):
        start(env, rule="R002")
    assert not env[1].exists() or not list(env[1].glob("*.yaml"))


def test_unregistered_change_is_refused(env) -> None:
    with pytest.raises(SystemExit, match="not a registered check change"):
        start(env, change="made_up")


def test_unknown_rule_is_refused(env) -> None:
    with pytest.raises(SystemExit, match="no such rule"):
        start(env, rule="R999")


# T3: rules.py fields


def good_rule(**extra) -> dict:
    rule = yaml.safe_load(RULES)[0]
    return rule | extra


def test_existing_rules_file_still_loads() -> None:
    assert isinstance(rules_mod.load_rules(), list)
    assert rules_mod.check_rule(good_rule(), "r") == []


def test_trial_fields_are_accepted() -> None:
    rule = good_rule(trials=["E001", "E012"], trial_thresholds={"catch": 0.8, "min_negative": 300})
    assert rules_mod.check_rule(rule, "r") == []


@pytest.mark.parametrize(
    "extra,named",
    [
        ({"trial_thresholds": {"catch": 1.5}}, "trial_thresholds.catch"),
        ({"trial_thresholds": {"false_alarm": -0.1}}, "trial_thresholds.false_alarm"),
        ({"trial_thresholds": {"min_positive": 0}}, "trial_thresholds.min_positive"),
        ({"trial_thresholds": {"min_negative": 2.5}}, "trial_thresholds.min_negative"),
        ({"trial_thresholds": {"catch": True}}, "trial_thresholds.catch"),
        ({"trial_thresholds": {"catch": float("nan")}}, "trial_thresholds.catch"),
        ({"trial_thresholds": {"speed": 1}}, "trial_thresholds.speed"),
        ({"trial_thresholds": [0.7]}, "trial_thresholds must be a mapping"),
        ({"trials": "E001"}, "trials must be a list"),
        ({"trials": ["004"]}, "trials must be a list"),
        ({"trials": ["E001", "E001"]}, "duplicate"),
    ],
)
def test_bad_trial_fields_are_named(extra: dict, named: str) -> None:
    problems = rules_mod.check_rule(good_rule(**extra), "r")
    assert len(problems) == 1 and named in problems[0]


# -- week 3: detector test, verdicts, sign-off (C1-C5, V1-V3) ---------------------------------------------------------

import asyncio  # noqa: E402
import json  # noqa: E402

from app.core import rc3_candidate_checks  # noqa: E402

TH = trial_mod.Thresholds(catch=0.7, false_alarm=0.05, min_positive=10, min_negative=200)


def beat(beat_id: str, kind: str = "dialogue") -> dict:
    return {"beat_id": beat_id, "kind": kind, "text": "x", "actor_refs": ["C_A"]}


def script(*beats: dict) -> dict:
    return {"scenes": [{"scene_id": "S01", "beats": list(beats)}]}


def run_data(project: str, run: str, beats: list[dict] | None, source="correction", has_source=True):
    return trial_mod.RunData(
        project, run, script(*beats) if beats else None, [{"id": "P0001", "text": "t"}], {}, {}, source, has_source
    )


def row(project, run, beat_id, approved=True) -> dict:
    return {"correctionId": f"{project}/{run}/{beat_id}", "projectId": project, "runId": run, "beatId": beat_id,
            "approved": approved}


def label(project, run, beat_id, category) -> dict:
    return {"correctionId": f"{project}/{run}/{beat_id}", "category": category, "confidence": 1.0,
            "evidence": None, "source": "pd", "promptVersion": None}


def test_corrected_beats_counts_only_approved_in_category_but_excludes_every_correction() -> None:
    rows = [row("p1", "r1", "B1"), row("p1", "r1", "B2"), row("p1", "r1", "B3", approved=False)]
    labels = [label("p1", "r1", "B1", "speech_level_wrong"), label("p1", "r1", "B2", "wording"),
              label("p1", "r1", "B3", "speech_level_wrong")]
    positive, anything = trial_mod.corrected_beats(rows, labels, "speech_level_wrong")
    assert positive == {("p1", "r1"): {"B1"}}
    assert anything == {("p1", "r1"): {"B1", "B2", "B3"}}


def test_measure_catch_and_false_alarms_skip_the_rules_own_projects() -> None:
    own = run_data("p1", "r1", [beat("B1"), beat("B2"), beat("B3")])
    other = run_data("p2", "r2", [beat("B1"), beat("B2")])
    evalrun = run_data("p9", "r9", [beat("B1"), beat("B2")], source="eval")
    positive = {("p1", "r1"): {"B1", "B2"}}
    anything = {("p1", "r1"): {"B1", "B2"}, ("p2", "r2"): {"B2"}}
    fired = {own.key: {"B1", "B3"}, other.key: {"B1", "B2"}, evalrun.key: {"B2"}}
    results, skipped = trial_mod.measure([own, other, evalrun], fired, positive, anything)
    assert results.catch == trial_mod.Rate(fired=1, of=2)
    # own project's B3 is not counted; other: B1 (fired) and not B2 (corrected); eval: B1, B2 (B2 fired)
    assert results.false_alarm == trial_mod.Rate(fired=2, of=3)
    assert skipped == {"no_model_script": 0, "no_source": 0}


def test_measure_skips_and_counts_runs_without_a_model_script_or_source() -> None:
    runs = [run_data("p1", "r1", None), run_data("p1", "r2", [beat("B1")], has_source=False),
            run_data("p1", "r3", [beat("B1")])]
    results, skipped = trial_mod.measure(runs, {("p1", "r3"): {"B1"}}, {}, {})
    assert skipped == {"no_model_script": 1, "no_source": 1}
    assert results.false_alarm == trial_mod.Rate(fired=1, of=1)


@pytest.mark.parametrize(
    ("catch", "alarm", "expected"),
    [
        ((7, 10), (10, 200), "keep"),       # exactly 70% and exactly 5% pass
        ((6, 10), (0, 200), "drop"),        # catch too low
        ((10, 10), (11, 200), "drop"),      # false alarms too high
        ((9, 9), (0, 200), "too_few"),      # under min_positive
        ((10, 10), (0, 199), "too_few"),    # under min_negative
    ],
)
def test_verdict(catch, alarm, expected) -> None:
    results = trial_mod.Results(catch=trial_mod.Rate(fired=catch[0], of=catch[1]),
                                false_alarm=trial_mod.Rate(fired=alarm[0], of=alarm[1]))
    assert trial_mod.verdict_of(results, TH) == expected


def test_verdict_needs_results_and_rule_02_waits_for_week_9(env) -> None:
    with pytest.raises(SystemExit, match="run it first"):
        trial_mod.verdict_of(trial_mod.Results(), TH)
    trial = start(env, change="no_purpose_rules", kind="rule_02")
    with pytest.raises(SystemExit, match="week 9"):
        trial_mod.set_verdict(trial)


def test_trivial_check_gives_full_catch_high_false_alarms_and_too_few(
    env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan step 4's done-when, on synthetic data of today's size (10 corrections)."""
    rules_file, directory = env
    monkeypatch.setattr(trial_mod, "registered_changes", lambda kind: set(rc3_candidate_checks.CHECKS))
    trial = start(env, change="example_every_dialogue_beat")
    cdir = tmp_path / "corr"
    cdir.mkdir()
    rows = [row("p1", "r1", f"B{i}") for i in range(10)]
    (cdir / "corrections.jsonl").write_text("\n".join(map(json.dumps, rows)) + "\n", encoding="utf-8")
    (cdir / "labels.jsonl").write_text(
        "\n".join(json.dumps(label("p1", "r1", f"B{i}", "speech_level_wrong")) for i in range(10)) + "\n",
        encoding="utf-8",
    )
    own = run_data("p1", "r1", [beat(f"B{i}") for i in range(10)])
    other = run_data("p2", "r2", [beat(f"B{i}") for i in range(20)] + [beat("A1", "action")])
    done = asyncio.run(
        trial_mod.run_detector_trial(trial, corrections_dir=cdir, eval_runs=[], runs=[own, other], rules_file=rules_file,
                                     now=NOW)
    )
    assert done.results.catch == trial_mod.Rate(fired=10, of=10)
    assert done.results.false_alarm == trial_mod.Rate(fired=20, of=21)
    assert done.inputs["corrections"]["rows"] == 10
    assert done.inputs["corrections"]["file_digest"].startswith("sha256:")
    assert done.status == "run" and done.times.eval_done is not None
    assert trial_mod.set_verdict(done).verdict == "too_few"


def test_check_that_raises_names_the_run(env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a):
        raise ValueError("bad")

    monkeypatch.setitem(rc3_candidate_checks.CHECKS, "boom", boom)
    monkeypatch.setattr(trial_mod, "registered_changes", lambda kind: {"boom"})
    trial = start(env, change="boom")
    cdir = tmp_path / "corr"
    cdir.mkdir()
    (cdir / "corrections.jsonl").write_text(json.dumps(row("p1", "r1", "B1")) + "\n", encoding="utf-8")
    (cdir / "labels.jsonl").write_text("", encoding="utf-8")
    with pytest.raises(SystemExit, match="p1/r1"):
        asyncio.run(trial_mod.run_detector_trial(trial, corrections_dir=cdir, eval_runs=[],
                                                 runs=[run_data("p1", "r1", [beat("B1")])], rules_file=env[0]))


def test_findings_flag_a_beat_only_when_it_is_cited_and_the_rule_is_named() -> None:
    findings = [
        {"location": "S03_B04, P0021", "observation": "R001: speech level drops", "suggested_fix": "x",
         "artifact_id": "script"},
        {"location": "S03_B05", "observation": "something else", "suggested_fix": "x", "artifact_id": "script"},
        {"location": "S03_B040", "observation": "R001 again", "suggested_fix": "x", "artifact_id": "script"},
        {"location": "S03_B06", "observation": "see R0010", "suggested_fix": "x", "artifact_id": "script"},
    ]
    flagged = trial_mod.beats_flagged_by_findings(findings, ["S03_B04", "S03_B05", "S03_B06"], "R001")
    assert flagged == {"S03_B04"}


def _review_candidate(monkeypatch: pytest.MonkeyPatch, rule_id: str = "R001") -> Any:
    """Register a 07 candidate for the test, as a PR would (its template built the same way as the registered ones)."""
    from app.prompts import rc3_candidates

    candidate = rc3_candidates.ReviewCandidate("formal_speech", "v1", rule_id, "Flag a speech drop.")
    monkeypatch.setitem(rc3_candidates.REVIEW_CANDIDATES, candidate.name, candidate)
    monkeypatch.setitem(rc3_candidates.REVIEW_CANDIDATE_PROMPTS, candidate.name, rc3_candidates._review_template(candidate))
    monkeypatch.setattr(trial_mod, "registered_changes", lambda kind: {candidate.name})
    return candidate


def test_review_template_is_the_registered_candidate_with_the_shipped_heading(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.prompts import rc3_review_items
    from app.prompts.rc3_templates import ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT as BASE

    _review_candidate(monkeypatch)
    template = trial_mod.review_template("formal_speech", "R001")
    text = template.render()
    assert template.id == "rc3_semantic_review_cand_formal_speech" and template.version == "v1"
    assert text.startswith(BASE.render())
    # exactly the block that would ship with the line in REVIEW_ITEMS
    assert text.endswith(rc3_review_items.render_block((("R001", "Flag a speech drop."),)))
    assert text.endswith(f"{rc3_review_items.HEADING}\n1. Flag a speech drop. [R001]")
    assert "observation" in rc3_review_items.HEADING  # 07 is told where to name the item's ID


def test_review_template_refuses_an_unregistered_candidate_or_another_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SystemExit, match="not a registered 07 candidate"):
        trial_mod.review_template("formal_speech", "R001")
    _review_candidate(monkeypatch, rule_id="R002")
    with pytest.raises(SystemExit, match="written for R002"):
        trial_mod.review_template("formal_speech", "R001")


def test_a_finding_naming_the_bracketed_id_the_heading_asks_for_is_matched() -> None:
    findings = [{"location": "S01_B1", "observation": "[R001] the speech level drops", "artifact_id": "script"}]
    assert trial_mod.beats_flagged_by_findings(findings, ["S01_B1"], "R001") == {"S01_B1"}


def _trial(rule: str, kind: str, decision: str | None, decided_by: str | None = "owner") -> Any:
    return SimpleNamespace(id="E001", rule=rule, kind=kind, decision=decision, decided_by=decided_by)


def test_shipped_lines_need_an_accepted_rule_and_a_signed_keep_of_their_kind() -> None:
    rules = {"R001": {"status": "accepted"}, "R002": {"status": "withdrawn"}}
    line = [("R001", "Keep the speech level.")]
    keep_02 = _trial("R001", "rule_02", "keep")
    assert trial_mod.shipped_line_problems([keep_02], rules, learned=line, review=[]) == []
    assert trial_mod.shipped_line_problems([], rules, learned=[], review=[]) == []
    assert trial_mod.shipped_line_problems([keep_02], rules, learned=[], review=line) == [
        "REVIEW_ITEMS: R001 has no review_item trial with a signed keep"
    ]
    for trials in ([_trial("R001", "rule_02", "drop")], [_trial("R001", "rule_02", "keep", decided_by="")], []):
        assert trial_mod.shipped_line_problems(trials, rules, learned=line, review=[]) == [
            "LEARNED_RULES: R001 has no rule_02 trial with a signed keep"
        ]
    assert trial_mod.shipped_line_problems([_trial("R002", "rule_02", "keep")], rules,
                                           learned=[("R002", "x")], review=[]) == [
        "LEARNED_RULES: R002 is withdrawn, not accepted"
    ]


def test_the_shipped_blocks_pass_the_kept_trial_check() -> None:
    problems, trials = trial_mod.check_trials(base_of=lambda p: None)
    rules = {r["id"]: r for r in rules_mod.load_rules(rules_mod.RULES_FILE)}
    assert trial_mod.shipped_line_problems(trials, rules) == []


def test_review_item_trial_counts_findings_and_records_the_candidate_version(
    env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _review_candidate(monkeypatch)
    trial = start(env, kind="review_item", change="formal_speech")
    cdir = tmp_path / "corr"
    cdir.mkdir()
    (cdir / "corrections.jsonl").write_text(json.dumps(row("p1", "r1", "B1")) + "\n", encoding="utf-8")
    (cdir / "labels.jsonl").write_text(json.dumps(label("p1", "r1", "B1", "speech_level_wrong")) + "\n", encoding="utf-8")
    seen = []

    async def reviewer(template, run):
        seen.append(template.version)
        return [{"location": "S01 B1", "observation": "R001", "suggested_fix": "x", "artifact_id": "script"}]

    asked = []
    done = asyncio.run(trial_mod.run_detector_trial(
        trial, corrections_dir=cdir, eval_runs=[], runs=[run_data("p1", "r1", [beat("B1"), beat("B2")])],
        reviewer=reviewer, confirm=lambda n: asked.append(n) or True, rules_file=env[0], now=NOW))
    assert asked == [1]
    assert done.results.catch == trial_mod.Rate(fired=1, of=1)
    assert done.inputs["prompt_versions"]["rc3_semantic_review"] == seen[0]


def test_review_payload_sends_the_model_script_and_views_rendered_from_it_not_the_pd_edit() -> None:
    from app.core import rc3_script

    def one_line(text: str) -> dict:
        beat_ = {"beat_id": "B1", "kind": "dialogue", "text": text, "actor_refs": ["C_A"]}
        return {"scenes": [{"scene_id": "S01", "location_ref": "L1", "time_context": "day", "beats": [beat_]}]}

    model, edited = one_line("casual line"), one_line("formal line")
    run = {"script": edited, "views": rc3_script.render_views(edited, {}), "storyPack": {}, "brief": {}}
    data = trial_mod.RunData("p1", "r1", model, [{"id": "P0001", "text": "t"}], {}, {}, "correction")
    payload = trial_mod.review_payload(run, data)
    assert payload["script"] == model
    assert payload["story_view"] == rc3_script.render_views(model, {})["story"]
    assert "formal line" not in json.dumps(payload, ensure_ascii=False)


def test_too_long_by_kind_flags_only_beats_over_their_kinds_limit() -> None:
    limits = rc3_candidate_checks.TOO_LONG_LIMITS
    beats = [
        {"beat_id": "D_ok", "kind": "dialogue", "text": "가" * limits["dialogue"]},
        {"beat_id": "D_long", "kind": "dialogue", "text": "가" * (limits["dialogue"] + 1)},
        {"beat_id": "A_ok", "kind": "action", "text": "가" * limits["action"]},
        {"beat_id": "A_long", "kind": "action", "text": "가" * (limits["action"] + 1)},
        {"beat_id": "R_long", "kind": "reaction", "text": "가" * (limits["reaction"] + 1)},
        {"beat_id": "V_any", "kind": "voiceover", "text": "가" * 500},
        {"beat_id": "N_none", "kind": "action", "text": None},
    ]
    flagged = rc3_candidate_checks.too_long_by_kind({"scenes": [{"beats": beats}, "bad"]}, [], {}, {})
    assert flagged == ["D_long", "A_long", "R_long"]


def _one_correction(tmp_path: Path, category: str = "speech_level_wrong") -> Path:
    cdir = tmp_path / "corr"
    cdir.mkdir()
    (cdir / "corrections.jsonl").write_text(json.dumps(row("p1", "r1", "B1")) + "\n", encoding="utf-8")
    (cdir / "labels.jsonl").write_text(json.dumps(label("p1", "r1", "B1", category)) + "\n", encoding="utf-8")
    return cdir


def test_review_item_trial_skips_and_counts_a_failed_call_and_keeps_the_others(
    env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _review_candidate(monkeypatch)
    trial = start(env, kind="review_item", change="formal_speech")
    cdir = _one_correction(tmp_path)

    async def reviewer(template, run):
        if run.project_id == "p2":
            raise trial_mod.ReviewCallError("Reply does not match the schema")
        return [{"location": "B1", "observation": "R001", "suggested_fix": "x", "artifact_id": "script"}]

    runs = [run_data("p1", "r1", [beat("B1")]), run_data("p2", "r2", [beat("B1"), beat("B2")]),
            run_data("p3", "r3", [beat("B1")])]
    done = asyncio.run(trial_mod.run_detector_trial(
        trial, corrections_dir=cdir, eval_runs=[], runs=runs, reviewer=reviewer, confirm=lambda n: True,
        rules_file=env[0], now=NOW))
    assert done.results.catch == trial_mod.Rate(fired=1, of=1)
    assert done.results.false_alarm == trial_mod.Rate(fired=1, of=1)  # p3 only: p2's beats are not counted
    assert done.inputs["skipped"] == {"no_model_script": 0, "no_source": 0, "review_failed": 1}


def test_run_refuses_a_decided_trial(env, tmp_path: Path) -> None:
    trial = start(env).model_copy(update={"verdict": "drop", "decision": "drop", "decided_by": "owner"})
    with pytest.raises(SystemExit, match="Start a new trial"):
        asyncio.run(trial_mod.run_detector_trial(trial, corrections_dir=_one_correction(tmp_path), eval_runs=[],
                                                 runs=[], rules_file=env[0]))


def test_run_clears_the_old_verdict(env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(trial_mod, "registered_changes", lambda kind: set(rc3_candidate_checks.CHECKS))
    trial = start(env, change="example_every_dialogue_beat").model_copy(update={"verdict": "keep"})
    done = asyncio.run(trial_mod.run_detector_trial(
        trial, corrections_dir=_one_correction(tmp_path), eval_runs=[], runs=[run_data("p1", "r1", [beat("B1")])],
        rules_file=env[0], now=NOW))
    assert done.verdict is None
    assert trial_mod.set_verdict(done).verdict == "too_few"


def test_review_item_trial_makes_no_call_when_not_confirmed(env, tmp_path: Path, monkeypatch) -> None:
    _review_candidate(monkeypatch)
    trial = start(env, kind="review_item", change="formal_speech")
    cdir = tmp_path / "corr"
    cdir.mkdir()
    (cdir / "corrections.jsonl").write_text(json.dumps(row("p1", "r1", "B1")) + "\n", encoding="utf-8")
    (cdir / "labels.jsonl").write_text("", encoding="utf-8")

    async def reviewer(template, run):
        raise AssertionError("no call should be made")

    with pytest.raises(SystemExit, match="no calls were made"):
        asyncio.run(trial_mod.run_detector_trial(
            trial, corrections_dir=cdir, eval_runs=[], runs=[run_data("p1", "r1", [beat("B1")])],
            reviewer=reviewer, confirm=lambda n: False, rules_file=env[0]))


def test_latest_eval_runs_takes_the_newest_scored_non_draft_run_per_case(tmp_path: Path) -> None:
    def write(stamp, records):
        d = tmp_path / stamp
        d.mkdir()
        (d / "results.json").write_text(json.dumps({"runs": records}), encoding="utf-8")

    rec = lambda case, run, status="scored", draft=False: {  # noqa: E731
        "case_id": case, "project_id": f"proj-{case}", "run_id": run, "status": status, "draft": draft}
    write("20261201T000000Z", [rec("a", "old"), rec("b", "b-old")])
    write("20261202T000000Z", [rec("a", "new", status="failed"), rec("b", "b-new"), rec("c", "c1", draft=True)])
    assert sorted(trial_mod.latest_eval_runs(["a", "b", "c"], tmp_path)) == [("proj-a", "old"), ("proj-b", "b-new")]


def signed(trial_id="E001", **over):
    fields = dict(id=trial_id, rule="R001", category="speech_level_wrong", kind="check", change="x", thresholds=TH,
                  verdict="keep", decision="keep", decided_by="qa")
    return trial_mod.Trial(**{**fields, **over})


def checked(env, *trials, base=lambda p: None):
    rules_file, directory = env
    for t in trials:
        trial_mod.save_trial(t, directory)
    _add_trials(rules_file, [t.id for t in trials])
    return trial_mod.check_trials(directory, rules_file, base)


def _add_trials(rules_file: Path, ids: list[str]) -> None:
    for trial_id in ids:
        trial_mod._add_to_rule(rules_file, "R001", trial_id)


def test_check_accepts_a_signed_trial(env) -> None:
    problems, trials = checked(env, signed())
    assert problems == [] and len(trials) == 1


def test_check_refuses_an_unsigned_decision(env) -> None:
    problems, _ = checked(env, signed(decided_by=None))
    assert any("no decided_by" in p for p in problems)


def test_check_refuses_an_unexplained_override_and_accepts_an_explained_one(env) -> None:
    problems, _ = checked(env, signed(verdict="drop", decision="keep"))
    assert any("override_reason" in p for p in problems)
    problems, _ = checked(env, signed("E002", verdict="drop", decision="keep", override_reason="small sample"))
    assert not any("E002" in p for p in problems)


def test_check_refuses_a_decision_without_a_verdict(env) -> None:
    problems, _ = checked(env, signed(verdict=None))
    assert any("no verdict" in p for p in problems)


def test_check_refuses_thresholds_moved_after_start(env) -> None:
    moved = TH.model_copy(update={"catch": 0.5})
    # against the version git has of this file
    problems, _ = checked(env, signed(thresholds=moved), base=lambda p: signed())
    assert any("thresholds changed" in p for p in problems)
    # a new file must carry the thresholds `start` would have written for its rule
    problems, _ = checked(env, signed("E002", thresholds=moved))
    assert any("E002" in p and "thresholds changed" in p for p in problems)


def test_check_names_a_trial_its_rule_does_not_list(env) -> None:
    rules_file, directory = env
    trial_mod.save_trial(signed("E007"), directory)
    problems, _ = trial_mod.check_trials(directory, rules_file, lambda p: None)
    assert any("does not list E007" in p for p in problems)


def test_check_reports_an_invalid_file_instead_of_stopping(env) -> None:
    rules_file, directory = env
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "E001.yaml").write_text("id: E001\nrule: R001\nkind: nonsense\n", encoding="utf-8")
    problems, _ = trial_mod.check_trials(directory, rules_file, lambda p: None)
    assert any("not a valid trial" in p for p in problems)


def test_fix_withdraws_the_rule_of_a_signed_drop_and_keeps_comments(env) -> None:
    rules_file, directory = env
    drop = signed(verdict="drop", decision="drop")
    trial_mod.save_trial(drop, directory)
    trial_mod._add_to_rule(rules_file, "R001", "E001")
    assert trial_mod.fix_withdrawals([drop], rules_file) == ["R001"]
    text = rules_file.read_text(encoding="utf-8")
    assert "# a comment that must survive" in text and "# trailing comment of R001" in text
    rule = next(r for r in rules_mod.load_rules(rules_file) if r["id"] == "R001")
    assert rule["status"] == "withdrawn" and rule["withdrawn_reason"] == "E001"
    assert trial_mod.fix_withdrawals([drop], rules_file) == []  # nothing left to do


def test_fix_leaves_keeps_unsigned_drops_and_other_rules_alone(env) -> None:
    rules_file, _ = env
    before = rules_file.read_text(encoding="utf-8")
    assert trial_mod.fix_withdrawals(
        [signed(), signed("E002", verdict="drop", decision="drop", decided_by=None),
         signed("E003", rule="R002", verdict="drop", decision="drop")],
        rules_file,
    ) == []
    assert rules_file.read_text(encoding="utf-8") == before


def test_withdrawn_reason_must_be_a_trial_id() -> None:
    base = {"id": "R001", "status": "withdrawn", "category": "wording", "rule": "r", "exceptions": "",
            "evidence": {"projects": 1, "pds": 1, "corrections": 1, "report": "x"}, "decided_by": "a",
            "decided_at": "2026-12-08", "check": "none"}
    assert rules_mod.check_rule({**base, "withdrawn_reason": "E004"}, "r") == []
    assert any("withdrawn_reason" in p for p in rules_mod.check_rule({**base, "withdrawn_reason": "too noisy"}, "r"))
