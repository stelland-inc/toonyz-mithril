"""The experiment log for accepted correction rules (#1077 T1, T2; spec S9).

    python -m scripts.rc3_eval.trial start --rule R001 --kind check|review_item|rule_02 --change <name>
    python -m scripts.rc3_eval.trial run E004 [--yes]     # check and review_item: the offline detector test (C2, C3)
    python -m scripts.rc3_eval.trial verdict E004         # keep, drop or too_few (V1)
    python -m scripts.rc3_eval.trial check [--fix]        # every trial file valid and signed (V2); --fix: V3

One file per trial, ``eval/experiments/E<NNN>.yaml``: scores, counts and IDs only, never text. Drafting a change sees
train cases only (S15); this module loads no cases at all.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib
import json
import re
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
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
    """Names a trial of this kind may point at: candidate checks (C1, ``rc3_candidate_checks``) for check, 07
    candidates for review_item and 02 candidates (P3) for rule_02 (both in ``rc3_candidates``, registered and locked)."""
    module, attr = {
        "check": ("app.core.rc3_candidate_checks", "CHECKS"),
        "review_item": ("app.prompts.rc3_candidates", "REVIEW_CANDIDATES"),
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


def _rule_block(lines: list[str], rules_file: Path, rule_id: str) -> tuple[int, int]:
    """The line range of one rule's entry in ``rules.yaml``."""
    start = next((i for i, ln in enumerate(lines) if re.fullmatch(rf"- id:\s*[\"']?{re.escape(rule_id)}[\"']?\s*", ln.rstrip("\n"))), None)
    if start is None:
        raise SystemExit(f"{rules_file}: cannot find the entry for {rule_id} to edit")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("- ")), len(lines))
    return start, end


def _write_rules(rules_file: Path, lines: list[str], original: str) -> None:
    rules_file.write_text("".join(lines), encoding="utf-8")
    try:
        rules_mod.load_rules(rules_file)  # the edit must leave a file that still loads
    except BaseException:
        rules_file.write_text(original, encoding="utf-8")
        raise


def _append_to_block(lines: list[str], start: int, end: int, new_line: str) -> None:
    last = max(i for i in range(start, end) if lines[i].strip() and not lines[i].lstrip().startswith("#"))
    if not lines[last].endswith("\n"):
        lines[last] += "\n"
    lines.insert(last + 1, new_line)


def _add_to_rule(rules_file: Path, rule_id: str, trial_id: str) -> None:
    """Add ``trial_id`` to the rule's ``trials`` list, editing the text so the file's comments survive."""
    original = rules_file.read_text(encoding="utf-8")
    lines = original.splitlines(keepends=True)
    start, end = _rule_block(lines, rules_file, rule_id)
    existing = next((i for i in range(start, end) if lines[i].startswith("  trials:")), None)
    if existing is not None:
        if not re.fullmatch(r"  trials:\s*\[[^\]]*\]\s*", lines[existing].rstrip("\n")):
            raise SystemExit(f"{rules_file}: {rule_id} has trials in a form this tool cannot edit; write it as `trials: [E001]`")
        current = yaml.safe_load(lines[existing])["trials"] or []
        lines[existing] = f"  trials: [{', '.join([*current, trial_id])}]\n"
    else:
        _append_to_block(lines, start, end, f"  trials: [{trial_id}]\n")
    _write_rules(rules_file, lines, original)


def _withdraw_rule(rules_file: Path, rule_id: str, trial_id: str) -> None:
    """V3: set the rule to ``withdrawn`` with the trial as the reason, keeping the file's comments."""
    original = rules_file.read_text(encoding="utf-8")
    lines = original.splitlines(keepends=True)
    start, end = _rule_block(lines, rules_file, rule_id)
    status = next((i for i in range(start, end) if re.match(r"\s+status:", lines[i])), None)
    if status is None:
        raise SystemExit(f"{rules_file}: {rule_id} has no status line to edit")
    lines[status] = re.sub(r"status:\s*\S+", "status: withdrawn", lines[status], count=1)
    if not any(lines[i].startswith("  withdrawn_reason:") for i in range(start, end)):
        _append_to_block(lines, start, end, f"  withdrawn_reason: {trial_id}\n")
    _write_rules(rules_file, lines, original)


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


# -- week 3: the offline detector test (C1-C5) -----------------------------------------------------------------------


@dataclass
class RunData:
    """What a detector needs of one stored run. ``script`` is the model's (``modelScript``), never the PD's edit."""

    project_id: str
    run_id: str
    script: dict[str, Any] | None
    paragraphs: list[dict[str, str]]
    story_pack: dict[str, Any]
    brief: dict[str, Any]
    source: Literal["correction", "eval"]
    has_source: bool = True

    @property
    def key(self) -> tuple[str, str]:
        return (self.project_id, self.run_id)

    @property
    def usable(self) -> bool:
        return bool(self.script) and self.has_source


def script_beat_ids(script: dict[str, Any] | None) -> list[str]:
    from scripts.rc3_corrections.collect import beats_by_id

    return list(beats_by_id(script))


def file_digest(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def corrected_beats(
    rows: list[dict[str, Any]], labels: list[dict[str, Any]], category: str, floor: float = 0.6
) -> tuple[dict[tuple[str, str], set[str]], dict[tuple[str, str], set[str]]]:
    """``(in_category, any_correction)``: beat IDs per ``(project, run)``.

    ``in_category`` is approved corrections counted under the rule's category (as #1072's count does, so the same
    labels and floor); ``any_correction`` is every corrected beat, approved or not, which is never a negative.
    """
    from scripts.rc3_corrections.count import counted_category, pick_labels

    picked = pick_labels(labels)
    positive: dict[tuple[str, str], set[str]] = {}
    anything: dict[tuple[str, str], set[str]] = {}
    for row in rows:
        key = (row["projectId"], row["runId"])
        anything.setdefault(key, set()).add(row["beatId"])
        if row.get("approved") and counted_category(row, picked, floor) == category:
            positive.setdefault(key, set()).add(row["beatId"])
    return positive, anything


def measure(
    runs: Iterable[RunData],
    fired: dict[tuple[str, str], set[str]],
    positive: dict[tuple[str, str], set[str]],
    anything: dict[tuple[str, str], set[str]],
    failed: set[tuple[str, str]] | None = None,
) -> tuple[Results, dict[str, int]]:
    """S7 counts from what a detector flagged in each run (shared by checks and 07 items).

    - **catch:** of the beats corrected in the rule's category, how many fired.
    - **false alarm:** of beats nobody corrected, in runs that are not the rule's own, how many fired. A rule's own
      runs are those of the projects holding its corrections: the evidence only counts its projects, not names them.
      Eval-case runs have no corrections, so all their beats are negatives.

    Runs that cannot be used (no ``modelScript``, or no source text) are skipped and counted (C5). For 07 items,
    ``failed`` names the runs whose call failed: they are skipped too, counted under ``review_failed``.
    """
    own_projects = {project for project, _ in positive}
    caught = [0, 0]
    alarms = [0, 0]
    skipped = {"no_model_script": 0, "no_source": 0}
    if failed is not None:
        skipped["review_failed"] = 0
    for run in runs:
        if not run.script:
            skipped["no_model_script"] += 1
            continue
        if not run.has_source:
            skipped["no_source"] += 1
            continue
        if failed and run.key in failed:
            skipped["review_failed"] += 1
            continue
        flagged = fired.get(run.key, set())
        wanted = positive.get(run.key, set())
        caught[0] += len(flagged & wanted)
        caught[1] += len(wanted)
        if run.source == "correction" and run.project_id in own_projects:
            continue
        negatives = set(script_beat_ids(run.script)) - anything.get(run.key, set())
        alarms[0] += len(flagged & negatives)
        alarms[1] += len(negatives)
    return Results(catch=Rate(fired=caught[0], of=caught[1]), false_alarm=Rate(fired=alarms[0], of=alarms[1])), skipped


def verdict_of(results: Results, thresholds: Thresholds) -> Verdict:
    """V1 (S7): ``too_few`` below the minimums, else ``keep`` when both rates pass, ``drop`` otherwise."""
    catch, alarm = results.catch, results.false_alarm
    if catch is None or alarm is None:
        raise SystemExit("the trial has no results yet: run it first")
    if catch.of < thresholds.min_positive or alarm.of < thresholds.min_negative:
        return "too_few"
    passes = catch.fired / catch.of >= thresholds.catch and alarm.fired / alarm.of <= thresholds.false_alarm
    return "keep" if passes else "drop"


def latest_eval_runs(case_ids: Iterable[str], runs_dir: Path | None = None) -> list[tuple[str, str]]:
    """``(project_id, run_id)`` of the newest scored run of each given (approved, train) case, from the runner's
    ``results.json`` files. A case never scored gives nothing."""
    from scripts.rc3_eval.sandbox_client import STATE_DIR

    runs_dir = runs_dir or STATE_DIR / "runs"
    wanted = set(case_ids)
    found: dict[str, tuple[str, str]] = {}
    for results in sorted(runs_dir.glob("*/results.json"), reverse=True):
        for record in json.loads(results.read_text(encoding="utf-8")).get("runs") or []:
            case_id = record.get("case_id")
            if (
                case_id in wanted
                and case_id not in found
                and record.get("status") == "scored"
                and not record.get("draft")
                and record.get("project_id")
                and record.get("run_id")
            ):
                found[case_id] = (record["project_id"], record["run_id"])
    return list(found.values())


def _cites(text: Any, token: str) -> bool:
    return isinstance(text, str) and re.search(rf"(?<![A-Za-z0-9_]){re.escape(token)}(?![A-Za-z0-9_])", text) is not None


def beats_flagged_by_findings(findings: list[dict[str, Any]], beat_ids: Iterable[str], rule_id: str) -> set[str]:
    """C3: the beats a 07 reply flagged for the item: a finding names the rule ID and cites the beat in ``location``."""
    ids = list(beat_ids)
    flagged: set[str] = set()
    for finding in findings:
        if not isinstance(finding, dict):
            continue
        named = any(
            _cites(finding.get(field), rule_id) for field in ("observation", "suggested_fix", "location", "artifact_id")
        )
        if named:
            flagged |= {b for b in ids if _cites(finding.get("location"), b)}
    return flagged


def review_template(change: str, rule_id: str) -> Any:
    """The 07 candidate's registered, locked template (``rc3_candidates.REVIEW_CANDIDATES``): 07 as deployed with the
    candidate line added to ``REVIEW_ITEMS``, under the shipped block's heading, so a kept line ships as it was tried.
    The heading asks 07 to start the observation with the item's ID, which is how a finding is matched to the item.
    Refuses a candidate written for another rule."""
    from app.prompts.rc3_candidates import REVIEW_CANDIDATES, review_candidate_template

    candidate = REVIEW_CANDIDATES.get(change)
    if candidate is None:
        raise SystemExit(f"{change!r} is not a registered 07 candidate (app/prompts/rc3_candidates.py)")
    if candidate.rule_id != rule_id:
        raise SystemExit(f"07 candidate {change!r} is written for {candidate.rule_id}, not {rule_id}")
    return review_candidate_template(change)


def _default_corrections_dir() -> Path:
    from scripts.rc3_corrections.collect import OUT_DIR

    return OUT_DIR


def _unique(refs: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    return list(dict.fromkeys(refs))


async def load_runs(refs: list[tuple[str, str, Literal["correction", "eval"]]]) -> list[RunData]:
    """Each run doc (read only) and its source text, split with the run's own ``paragraphSplit``."""
    from app.core.rc3_script import paragraph_split_mode, split_paragraphs
    from app.services.firestore import get_db
    from app.services.s3 import download_text_object

    db = get_db()
    gate = asyncio.Semaphore(4)

    async def one(project_id: str, run_id: str, source: Literal["correction", "eval"]) -> RunData:
        async with gate:
            snapshot = await db.collection("projects").document(project_id).collection("rc3Runs").document(run_id).get()
            run = (snapshot.to_dict() if snapshot.exists else None) or {}
            s3_key = (run.get("source") or {}).get("s3Key")
            paragraphs: list[dict[str, str]] = []
            if s3_key:
                try:
                    paragraphs = split_paragraphs(await download_text_object(s3_key), paragraph_split_mode(run))
                except Exception as exc:  # noqa: BLE001 - a missing source skips the run (C5), it does not stop the trial
                    print(f"  {project_id}/{run_id}: source not read ({exc})", file=sys.stderr)
            return RunData(
                project_id=project_id,
                run_id=run_id,
                script=run.get("modelScript") or None,
                paragraphs=paragraphs,
                story_pack=run.get("storyPack") or {},
                brief=run.get("brief") or {},
                source=source,
                has_source=bool(paragraphs),
            ) if run else RunData(project_id, run_id, None, [], {}, {}, source, has_source=False)

    return list(await asyncio.gather(*(one(*ref) for ref in refs)))


async def _review_run_docs(refs: list[tuple[str, str]]) -> dict[tuple[str, str], dict[str, Any]]:
    from app.services.firestore import get_db

    db = get_db()
    docs: dict[tuple[str, str], dict[str, Any]] = {}
    for project_id, run_id in refs:
        snapshot = await db.collection("projects").document(project_id).collection("rc3Runs").document(run_id).get()
        docs[(project_id, run_id)] = (snapshot.to_dict() if snapshot.exists else None) or {}
    return docs


def review_payload(run: dict[str, Any], data: RunData) -> dict[str, Any]:
    """07's input for a trial: the model's script, and views rendered from it.

    The run doc's ``views`` are rendered from its current script, which is the PD's edit, so ``story_view`` would hand
    07 the corrected lines next to the model's (found on the first real call, 2026-12-03). The views are rendered again
    from ``modelScript``, as they were when 07 first saw this script.
    """
    from app.core import rc3_script
    from app.core import rc3_semantic_review as core

    script = data.script or {}
    views = rc3_script.render_views(script, run.get("storyPack") or {})
    return core.build_payload({**run, "script": script, "views": views}, data.paragraphs, None, None)


class ReviewCallError(Exception):
    """One 07 call failed (provider error or a reply that fails the schema). The run is skipped and counted."""


async def review_findings(template: Any, run: dict[str, Any], data: RunData) -> list[dict[str, Any]]:
    """One 07 call on the model's script with the candidate template; its findings.

    The call is made with the template's own version in ``meta``. It is not booked on the ledger and nothing is
    written to Firestore (as ``probe_rc3_semantic_review`` does). No fidelity contract and no previous findings are
    given: the trial asks whether the item fires, and both would change what else 07 reports.
    """
    from app.config import get_settings
    from app.core import rc3_semantic_review as core
    from app.providers.llm import get_llm_provider
    from app.workers.handlers.rc3_calls import CallRecorder, RunStoppedError, call_stage

    class _Recorder(CallRecorder):
        async def record_call(self, **call: Any) -> None:
            self.calls.append(call)

    async def _no_write(fields: dict[str, Any]) -> None:
        return None

    settings = get_settings()
    provider_id, model = settings.rc3_semantic_review_llm_provider, settings.rc3_semantic_review_llm_model
    if provider_id != "gemini":
        raise SystemExit(f"07 trials call gemini; the sandbox's review provider is {provider_id!r}")
    payload = review_payload(run, data)
    try:
        reply = await call_stage(
            _Recorder("", _no_write, job=None),
            provider=get_llm_provider(provider_id),
            provider_id=provider_id,
            model=model,
            api_key=settings.gemini_api_key or "",
            template=template,
            stage="rc3_semantic_review",
            schema_name="review",
            file_name="07_semantic_review.json",
            payload=payload,
            validator=core.reply_errors,
        )
    except RunStoppedError as stop:
        raise ReviewCallError(str(stop)) from stop
    return (reply.get("payload") or {}).get("findings") or []


def _gather_inputs(
    trial: Trial, corrections_dir: Path, eval_runs: list[tuple[str, str]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str, Literal["correction", "eval"]]]]:
    from scripts.rc3_corrections.collect import CORRECTIONS
    from scripts.rc3_corrections.label import LABELS, read_jsonl

    if not (corrections_dir / CORRECTIONS).exists():
        raise SystemExit(f"{corrections_dir / CORRECTIONS} not found: run `python -m scripts.rc3_corrections.collect` first")
    rows = read_jsonl(corrections_dir / CORRECTIONS)
    labels = read_jsonl(corrections_dir / LABELS)
    refs: list[tuple[str, str, Literal["correction", "eval"]]] = [
        (p, r, "correction") for p, r in _unique((row["projectId"], row["runId"]) for row in rows)
    ]
    refs += [(p, r, "eval") for p, r in eval_runs]
    return rows, labels, refs


async def run_detector_trial(
    trial: Trial,
    *,
    corrections_dir: Path | None = None,
    eval_runs: list[tuple[str, str]] | None = None,
    runs: list[RunData] | None = None,
    reviewer: Callable[[Any, RunData], Any] | None = None,
    confirm: Callable[[int], bool] | None = None,
    rules_file: Path | None = None,
    now: datetime | None = None,
) -> Trial:
    """C2-C5: run a check or a 07 item over the stored runs and record counts. Returns the updated trial (unsaved).

    ``runs`` and ``reviewer`` are the seams for tests; otherwise runs are read from the sandbox and 07 is called.
    """
    if trial.kind == "rule_02":
        raise SystemExit("rule_02 trials run on the sandbox switch (weeks 4-5 and 9); this command is for check and review_item")
    if trial.decision is not None:
        raise SystemExit(
            f"{trial.id} is decided ({trial.decision}, by {trial.decided_by or 'nobody'}): its counts are what was signed "
            "off. Start a new trial to try the change again."
        )
    corrections_dir = corrections_dir or _default_corrections_dir()
    if eval_runs is None:
        from scripts.rc3_eval.case import load_cases

        eval_runs = latest_eval_runs(c.case_id for c in load_cases())  # S15: cases only through load_cases
    rows, labels, refs = _gather_inputs(trial, corrections_dir, eval_runs)
    positive, anything = corrected_beats(rows, labels, trial.category)
    if runs is None:
        runs = await load_runs(refs)

    rule = next((r for r in rules_mod.load_rules(rules_file or rules_mod.RULES_FILE) if r["id"] == trial.rule), None)
    if rule is None:
        raise SystemExit(f"{trial.rule}: no such rule")
    usable = [r for r in runs if r.usable]
    inputs: dict[str, Any] = {
        **trial.inputs,
        "corrections": {
            "file_digest": file_digest(corrections_dir / "corrections.jsonl"),
            "rows": len(rows),
        },
        "runs": {
            "correction": sum(r.source == "correction" for r in runs),
            "eval": sum(r.source == "eval" for r in runs),
        },
    }

    fired: dict[tuple[str, str], set[str]] = {}
    failed: set[tuple[str, str]] | None = None
    if trial.kind == "check":
        from app.core.rc3_candidate_checks import CHECKS

        check = CHECKS.get(trial.change)
        if check is None:
            raise SystemExit(f"{trial.change!r} is not a registered check")
        for run in usable:
            try:
                fired[run.key] = {str(b) for b in check(run.script, run.paragraphs, run.story_pack, run.brief)}
            except Exception as exc:  # noqa: BLE001 - name the run, so a check that breaks on one script is findable
                raise SystemExit(f"check {trial.change} failed on {run.project_id}/{run.run_id}: {type(exc).__name__}: {exc}") from exc
    else:
        template = review_template(trial.change, trial.rule)
        print(f"{len(usable)} call(s) to 07 (prompt version {template.version}), one per usable run")
        if confirm is not None and not confirm(len(usable)):
            raise SystemExit("not run: no calls were made")
        docs = await _review_run_docs([r.key for r in usable]) if reviewer is None else {}
        gate = asyncio.Semaphore(4)
        failed = set()

        async def one(run: RunData) -> None:
            async with gate:
                try:
                    findings = await (
                        reviewer(template, run) if reviewer else review_findings(template, docs[run.key], run)
                    )
                except ReviewCallError as exc:
                    print(f"  {run.project_id}/{run.run_id}: 07 call failed, run skipped ({exc})", file=sys.stderr)
                    failed.add(run.key)
                    return
            fired[run.key] = beats_flagged_by_findings(findings, script_beat_ids(run.script), trial.rule)

        await asyncio.gather(*(one(r) for r in usable))
        inputs["prompt_versions"] = {"rc3_semantic_review": template.version}

    results, skipped = measure(runs, fired, positive, anything, failed)
    inputs["skipped"] = skipped
    times = trial.times.model_copy(update={"eval_done": (now or datetime.now(UTC)).replace(microsecond=0)})
    # The old verdict described the old counts: it is cleared, and `verdict` is run again on these.
    return trial.model_copy(
        update={"results": results, "inputs": inputs, "status": "run", "times": times, "verdict": None}
    )


def set_verdict(trial: Trial) -> Trial:
    if trial.kind == "rule_02":
        raise SystemExit("rule_02 verdicts compare eval scores and arrive in week 9")
    return trial.model_copy(update={"verdict": verdict_of(trial.results, trial.thresholds)})


# -- V2, V3: the check ------------------------------------------------------------------------------------------------


def _git_base_trial(path: Path) -> Trial | None:
    """The trial file as it is on the branch's merge base with main (so thresholds changed in this PR show), or None
    when it is new or git can't say."""
    def git(*args: str) -> str | None:
        done = subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
        return done.stdout if done.returncode == 0 else None

    rel = path.resolve().relative_to(REPO_ROOT).as_posix() if path.resolve().is_relative_to(REPO_ROOT) else None
    if rel is None:
        return None
    base = None
    for ref in ("origin/main", "main"):
        base = (git("merge-base", "HEAD", ref) or "").strip() or None
        if base:
            break
    text = git("show", f"{base or 'HEAD'}:{rel}")
    if text is None:
        return None
    try:
        return Trial.model_validate(yaml.safe_load(text))
    except ValidationError:
        return None


def check_trials(
    directory: Path | None = None,
    rules_file: Path | None = None,
    base_of: Callable[[Path], Trial | None] = _git_base_trial,
) -> tuple[list[str], list[Trial]]:
    """V2: ``(problems, trials)`` for every file in the directory. Empty problems means the log is sound."""
    directory = directory or EXPERIMENTS_DIR
    rules = {r["id"]: r for r in rules_mod.load_rules(rules_file or rules_mod.RULES_FILE)}
    problems: list[str] = []
    trials: list[Trial] = []
    for path in sorted(directory.glob("E*.yaml")):
        try:
            trial = load_trial(path)
        except SystemExit as exc:
            problems.append(str(exc))
            continue
        trials.append(trial)
        at = path.name
        rule = rules.get(trial.rule)
        if rule is None:
            problems.append(f"{at}: rule {trial.rule} is not in rules.yaml")
        elif trial.id not in (rule.get("trials") or []):
            problems.append(f"{at}: {trial.rule} does not list {trial.id} in its trials")
        if trial.decision is not None:
            if not (trial.decided_by or "").strip():
                problems.append(f"{at}: decision {trial.decision} has no decided_by")
            if trial.verdict is None:
                problems.append(f"{at}: decision {trial.decision} but no verdict: run `trial verdict {trial.id}`")
            elif trial.decision != trial.verdict and not (trial.override_reason or "").strip():
                problems.append(
                    f"{at}: decision {trial.decision} differs from verdict {trial.verdict} and has no override_reason"
                )
        base = base_of(path)
        if base is not None:
            expected, source = base.thresholds, "when the trial started"
        elif rule is not None:
            expected, source = thresholds_for(rule), "for its rule"
        else:
            continue
        if trial.thresholds != expected:
            problems.append(f"{at}: thresholds changed (now {trial.thresholds.model_dump()}, {source} {expected.model_dump()})")
    o_problems, kept_runs = optimizer_keeps(directory)
    problems += o_problems
    problems += shipped_line_problems(trials, rules, optimizer_kept=kept_runs)
    return problems, trials


def optimizer_keeps(directory: Path | None = None) -> tuple[list[str], set[str]]:
    """#1079 S12: ``(problems, kept)`` for the optimizer runs' O-files: kept is the runs with a signed ``keep``.

    Read as plain YAML so this check needs nothing of the optimizer. An exploratory run is never promoted (S14), so
    its ``keep`` is refused, and a decision needs ``decided_by`` as a trial's does.
    """
    problems: list[str] = []
    kept: set[str] = set()
    for path in sorted((directory or EXPERIMENTS_DIR).glob("O*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        decision, signed = data.get("decision"), str(data.get("decided_by") or "").strip()
        if decision is None:
            continue
        if decision not in ("keep", "drop"):
            problems.append(f"{path.name}: decision must be keep or drop, not {decision!r}")
        elif not signed:
            problems.append(f"{path.name}: decision {decision} has no decided_by")
        elif decision == "keep" and data.get("exploratory"):
            problems.append(f"{path.name}: an exploratory run is never promoted (S14), so it can't be kept")
        elif decision == "keep":
            kept.add(path.stem)
    return problems, kept


def shipped_line_problems(
    trials: list[Trial],
    rules: dict[str, dict[str, Any]],
    learned: Iterable[tuple[str, str]] | None = None,
    review: Iterable[tuple[str, str]] | None = None,
    optimizer_kept: set[str] | None = None,
) -> list[str]:
    """S2: every line in ``LEARNED_RULES`` (02) and ``REVIEW_ITEMS`` (07) names an accepted rule that has a trial of
    the matching kind with a signed ``keep``. Defaults to the shipped blocks.

    A 02 line may instead be kept by an optimizer run (#1079 S12): the rule lists an ``O<NNN>`` in ``trials`` and that
    run is in ``optimizer_kept`` (its O-file has a signed ``keep``)."""
    if learned is None or review is None:
        from app.prompts.rc3_learned_rules import LEARNED_RULES
        from app.prompts.rc3_review_items import REVIEW_ITEMS

        learned = LEARNED_RULES if learned is None else learned
        review = REVIEW_ITEMS if review is None else review
    problems = []
    for block, kind, lines in (("LEARNED_RULES", "rule_02", learned), ("REVIEW_ITEMS", "review_item", review)):
        for rule_id, _ in lines:
            status = (rules.get(rule_id) or {}).get("status")
            if status != "accepted":
                problems.append(f"{block}: {rule_id} is {status or 'not in rules.yaml'}, not accepted")
            kept = [
                t.id for t in trials
                if t.rule == rule_id and t.kind == kind and t.decision == "keep" and (t.decided_by or "").strip()
            ]
            if kind == "rule_02":
                kept += [t for t in (rules.get(rule_id) or {}).get("trials") or [] if t in (optimizer_kept or set())]
            if not kept:
                problems.append(f"{block}: {rule_id} has no {kind} trial with a signed keep")
    return problems


def fix_withdrawals(trials: list[Trial], rules_file: Path | None = None) -> list[str]:
    """V3: a signed ``drop`` withdraws its rule, naming the trial. Returns the rule IDs changed."""
    rules_file = rules_file or rules_mod.RULES_FILE
    status = {r["id"]: r["status"] for r in rules_mod.load_rules(rules_file)}
    changed = []
    for trial in trials:
        if trial.decision == "drop" and (trial.decided_by or "").strip() and status.get(trial.rule) == "accepted":
            _withdraw_rule(rules_file, trial.rule, trial.id)
            status[trial.rule] = "withdrawn"
            changed.append(trial.rule)
    return changed


def _ask(calls: int) -> bool:
    return input(f"Make {calls} paid call(s) to 07? [y/N] ").strip().lower() in ("y", "yes")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="trial", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    start = sub.add_parser("start", help="open a trial for an accepted rule")
    start.add_argument("--rule", required=True)
    start.add_argument("--kind", required=True, choices=KINDS)
    start.add_argument("--change", required=True)
    run = sub.add_parser("run", help="run a check or 07 item over the stored runs and record the counts")
    run.add_argument("trial")
    run.add_argument("--yes", action="store_true", help="make the paid 07 calls without asking")
    run.add_argument("--env-file", default=None)
    verdict = sub.add_parser("verdict", help="compute keep, drop or too_few from the recorded counts")
    verdict.add_argument("trial")
    check = sub.add_parser(
        "check",
        help="refuse unsigned decisions, unexplained overrides, moved thresholds and shipped lines without a kept trial",
    )
    check.add_argument("--fix", action="store_true", help="withdraw the rule of every signed drop")
    args = parser.parse_args(argv)

    if args.command == "start":
        trial = start_trial(args.rule, args.kind, args.change)
        print(f"{trial.id} started for {trial.rule} ({trial.kind}: {trial.change}) -> {trial_path(trial.id)}")
        return 0
    if args.command == "run":
        trial = load_trial(trial_path(args.trial))
        from scripts import _sandbox

        _sandbox.prepare(args.env_file or _sandbox.DEFAULT_ENV_FILE, require_user=False)  # before any app import
        trial = asyncio.run(run_detector_trial(trial, confirm=None if args.yes else _ask))
        save_trial(trial)
        r = trial.results
        print(f"{trial.id}: catch {r.catch.fired}/{r.catch.of}, false alarm {r.false_alarm.fired}/{r.false_alarm.of}")  # type: ignore[union-attr]
        print(f"skipped runs: {trial.inputs['skipped']}")
        return 0
    if args.command == "verdict":
        trial = set_verdict(load_trial(trial_path(args.trial)))
        save_trial(trial)
        print(f"{trial.id}: {trial.verdict}")
        return 0
    problems, trials = check_trials()
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    if args.fix:
        for rule_id in fix_withdrawals(trials):
            print(f"{rule_id} withdrawn")
    print(f"{len(trials)} trial file(s) ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
