"""The experiment log for accepted correction rules (#1077 T1, T2; spec S9).

    python -m scripts.rc3_eval.trial start --rule R001 --kind check|review_item|rule_02 --change <name>

One file per trial, ``eval/experiments/E<NNN>.yaml``: scores, counts and IDs only, never text. Drafting a change sees
train cases only (S15); this module loads no cases at all.
"""

from __future__ import annotations

import argparse
import importlib
import re
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from scripts.rc3_corrections import rules as rules_mod
from scripts.rc3_eval.case import REPO_ROOT

EXPERIMENTS_DIR = REPO_ROOT / "eval" / "experiments"
KINDS = ("check", "review_item", "rule_02")
STATUSES = ("started", "waiting_authors", "run", "decided", "abandoned")
# S7: keep at >= 70% catch and <= 5% false alarms, with at least 10 corrected and 200 uncorrected beats.
DEFAULT_THRESHOLDS = {"catch": 0.70, "false_alarm": 0.05, "min_positive": 10, "min_negative": 200}

Kind = Literal["check", "review_item", "rule_02"]
Status = Literal["started", "waiting_authors", "run", "decided", "abandoned"]
Verdict = Literal["keep", "drop", "too_few"]

_ID = re.compile(r"E(\d{3,})")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Thresholds(_Model):
    catch: float
    false_alarm: float
    min_positive: int
    min_negative: int


class Rate(_Model):
    fired: int
    of: int


class Results(_Model):
    catch: Rate | None = None
    false_alarm: Rate | None = None


class Times(_Model):
    rule_accepted: date | None = None
    started: datetime | None = None
    authors_done: datetime | None = None
    eval_done: datetime | None = None
    decided: datetime | None = None


class Trial(_Model):
    id: str
    rule: str
    category: str
    kind: Kind
    change: str
    diff: str | None = None
    status: Status = "started"
    thresholds: Thresholds
    inputs: dict[str, Any] = {}
    results: Results = Results()
    held_out_use: str | None = None
    authors_review: dict[str, Any] | None = None
    verdict: Verdict | None = None
    decision: Literal["keep", "drop"] | None = None
    decided_by: str | None = None
    override_reason: str | None = None
    times: Times = Times()
    shipped: dict[str, Any] | None = None


def trial_path(trial_id: str, directory: Path | None = None) -> Path:
    return (directory or EXPERIMENTS_DIR) / f"{trial_id}.yaml"


def next_id(directory: Path | None = None) -> str:
    """The next free ``E<NNN>``: one past the highest existing file, so a deleted trial's ID is not reused."""
    directory = directory or EXPERIMENTS_DIR
    numbers = [int(m.group(1)) for p in directory.glob("E*.yaml") if (m := _ID.fullmatch(p.stem))]
    return f"E{max(numbers, default=0) + 1:03d}"


def load_trial(path: Path | str) -> Trial:
    """The trial in ``path``, or ``SystemExit`` saying what is wrong with it."""
    path = Path(path)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    try:
        trial = Trial.model_validate(data)
    except ValidationError as exc:
        problems = "\n  ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise SystemExit(f"{path}: not a valid trial:\n  {problems}") from exc
    if trial.id != path.stem:
        raise SystemExit(f"{path}: id {trial.id} does not match the file name")
    return trial


def save_trial(trial: Trial, directory: Path | None = None) -> Path:
    """Write the trial with a stable key order (the model's field order) so diffs stay small."""
    path = trial_path(trial.id, directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(
        trial.model_dump(mode="json"), sort_keys=False, allow_unicode=True, default_flow_style=None, width=120
    )
    path.write_text(text, encoding="utf-8")
    return path


def registered_changes(kind: str) -> set[str]:
    """Names a trial of this kind may point at: candidate checks (C1) for check and review_item, candidates (P3)
    for rule_02. Both modules arrive in later weeks; until then nothing is registered."""
    module, attr = {
        "check": ("app.core.rc3_candidate_checks", "CHECKS"),
        "review_item": ("app.core.rc3_candidate_checks", "CHECKS"),
        "rule_02": ("app.prompts.rc3_candidates", "CANDIDATES"),
    }[kind]
    try:
        registry = getattr(importlib.import_module(module), attr)
    except (ImportError, AttributeError):
        return set()
    return set(registry)


def thresholds_for(rule: dict[str, Any]) -> Thresholds:
    """The rule's own thresholds over the defaults (S7), frozen into the trial at start."""
    return Thresholds(**{**DEFAULT_THRESHOLDS, **(rule.get("trial_thresholds") or {})})


def _add_to_rule(rules_file: Path, rule_id: str, trial_id: str) -> None:
    """Add ``trial_id`` to the rule's ``trials`` list, editing the text so the file's comments survive."""
    lines = rules_file.read_text(encoding="utf-8").splitlines(keepends=True)
    start = next((i for i, ln in enumerate(lines) if re.fullmatch(rf"- id:\s*[\"']?{re.escape(rule_id)}[\"']?\s*", ln.rstrip("\n"))), None)
    if start is None:
        raise SystemExit(f"{rules_file}: cannot find the entry for {rule_id} to edit")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("- ")), len(lines))
    existing = next((i for i in range(start, end) if lines[i].startswith("  trials:")), None)
    if existing is not None:
        if not re.fullmatch(r"  trials:\s*\[[^\]]*\]\s*", lines[existing].rstrip("\n")):
            raise SystemExit(f"{rules_file}: {rule_id} has trials in a form this tool cannot edit; write it as `trials: [E001]`")
        current = yaml.safe_load(lines[existing])["trials"] or []
        lines[existing] = f"  trials: [{', '.join([*current, trial_id])}]\n"
    else:
        last = max(i for i in range(start, end) if lines[i].strip() and not lines[i].lstrip().startswith("#"))
        if not lines[last].endswith("\n"):
            lines[last] += "\n"
        lines.insert(last + 1, f"  trials: [{trial_id}]\n")
    original = rules_file.read_text(encoding="utf-8")
    rules_file.write_text("".join(lines), encoding="utf-8")
    try:
        rules_mod.load_rules(rules_file)  # the edit must leave a file that still loads
    except BaseException:
        rules_file.write_text(original, encoding="utf-8")
        raise


def start_trial(
    rule_id: str,
    kind: str,
    change: str,
    *,
    rules_file: Path | None = None,
    directory: Path | None = None,
    now: datetime | None = None,
) -> Trial:
    """T2: refuse a rule that isn't accepted or a change that isn't registered; else write the trial and link it."""
    rules_file = rules_file or rules_mod.RULES_FILE
    if kind not in KINDS:
        raise SystemExit(f"--kind must be one of {', '.join(KINDS)}")
    rule = next((r for r in rules_mod.load_rules(rules_file) if r["id"] == rule_id), None)
    if rule is None:
        raise SystemExit(f"{rule_id}: no such rule in {rules_file.name}")
    if rule["status"] != "accepted":
        raise SystemExit(f"{rule_id} is {rule['status']}, not accepted: only accepted rules are tried")
    known = registered_changes(kind)
    if change not in known:
        listed = ", ".join(sorted(known)) or "none registered yet"
        raise SystemExit(f"{change!r} is not a registered {kind} change ({listed})")
    decided_at = rule["decided_at"]
    if isinstance(decided_at, str):
        decided_at = date.fromisoformat(decided_at)
    trial = Trial(
        id=next_id(directory),
        rule=rule_id,
        category=rule["category"],
        kind=kind,  # type: ignore[arg-type]
        change=change,
        thresholds=thresholds_for(rule),
        times=Times(rule_accepted=decided_at, started=(now or datetime.now(UTC)).replace(microsecond=0)),
    )
    _add_to_rule(rules_file, rule_id, trial.id)  # first: it can refuse, and then no trial file is left behind
    save_trial(trial, directory)
    return trial


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="trial", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    start = sub.add_parser("start", help="open a trial for an accepted rule")
    start.add_argument("--rule", required=True)
    start.add_argument("--kind", required=True, choices=KINDS)
    start.add_argument("--change", required=True)
    args = parser.parse_args(argv)
    trial = start_trial(args.rule, args.kind, args.change)
    print(f"{trial.id} started for {trial.rule} ({trial.kind}: {trial.change}) -> {trial_path(trial.id)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
