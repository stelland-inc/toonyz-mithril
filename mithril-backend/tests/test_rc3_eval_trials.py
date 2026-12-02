"""#1077 T1-T3: the experiment log model, ``trial.py start`` and the rules.yaml fields."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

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
