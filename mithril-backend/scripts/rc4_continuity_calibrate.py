#!/usr/bin/env python
"""
RC4 SA-P4 P4-E E3d-3: calibrate the continuity enforcement (OD-3) from the owner's answers. No provider calls, no spend.

  report        Read only: the stored enforcement record, the snapshot a v4 direction job would store of it now (E3c)
                and its latest history entries. No scan.
  rebuild       Scan every v4 direction; verify each one that gives a label by replaying it under its own stored
                enforcement snapshot with its stored answers (D-2); derive the labels and the per-rule aggregates; and
                propose the stage changes OD-3 makes. A dry run unless --save. --project scopes a dry run only.
  return-to-s2  Return a demoted rule to S2 (OD-3 rule 7) with a counting window from now (D-4): only answers given
                after the return count toward demoting it again. A dry run unless --save. Writes only the record and
                its history entry; the aggregates show the window from the next rebuild.

Guards, all checked before a Firestore client exists (E3-9): --env-file, --source and --confirm-project on every
command. The env file is loaded before any app module is imported, and --confirm-project must be its
FIREBASE_PROJECT_ID, the project the client is configured for and the configured service account's project. --save
needs --expect-revision (the stored revision, 0 when there is no record) and --owner-uid; it is refused for the
synthetic and production sources, and only the projects in SAVE_PROJECTS (approved by the owner, never read from
configuration) can be saved to. A save refuses when a direction cannot be verified unless --allow-unverified is given;
that direction's labels are then removed (E3-3).

--owner-uid is ASSERTED by the operator, not authenticated (PE-13). It is recorded with the local operator's name in
the create-only history entry of every change (D-13).

Writes (D-11): the labels, then the aggregates (computed under the record the save proposes, E3-7), then the record and
its history entry in one transaction that checks the revision again. An invalid stored record is always refused, never
replaced (D-8).

Exit codes (E3-8): 0 done (a report, a dry run, or a save with or without a stage change); 1 refused or failed before
anything was written (usage errors too); 2 the stored revision is not --expect-revision and nothing was written; 3
partial: label or aggregate writes landed and this change of the record did not (the store writes a diff, so running
again completes it).

Usage:
    python scripts/rc4_continuity_calibrate.py report --env-file sandbox/.env --source sandbox \\
        --confirm-project PROJECT
    python scripts/rc4_continuity_calibrate.py rebuild --env-file sandbox/.env --source sandbox \\
        --confirm-project PROJECT [--project P] [--save --expect-revision N --owner-uid UID [--allow-unverified]]
    python scripts/rc4_continuity_calibrate.py return-to-s2 --env-file sandbox/.env --source sandbox \\
        --confirm-project PROJECT --rule RULE --reason TEXT [--save --expect-revision N --owner-uid UID]
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import re
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

# No app module is imported at load time: the env file must be loaded first (E3-9).

# E3-4: the only projects a --save may write to, approved by the owner. Never derived from an env file, credentials or
# any runtime configuration.
SAVE_PROJECTS = frozenset({"toonyz-mithril-sandbox"})
SOURCES = ("production", "sandbox", "synthetic")  # rc3_continuity_calibration.SOURCES (a test pins them equal)
SAVE_SOURCE = "sandbox"  # D-9: synthetic labels are never stored, and production saves are not authorized
OK, REFUSED, CONFLICT, PARTIAL = 0, 1, 2, 3
DRY_RUN_OWNER = "(dry run: no owner given)"
PE13 = "asserted by the operator, not authenticated (PE-13)"
PROG = "rc4_continuity_calibrate"


class RefusedError(Exception):
    """Refused before anything was written (exit 1)."""


class ConflictError(Exception):
    """The stored revision is not --expect-revision; nothing was written (exit 2)."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # E3-8: a usage error is a refusal (1); 2 means a revision conflict here
        self.print_usage(sys.stderr)
        self.exit(REFUSED, f"{self.prog}: error: {message}\n")


def _count(value: str) -> int:
    if not re.fullmatch(r"[0-9]+", value):
        raise argparse.ArgumentTypeError(f"{value!r} is not a count (an integer from 0)")
    return int(value)


def parser() -> argparse.ArgumentParser:
    top = _Parser(prog=PROG, description="RC4 continuity calibration (OD-3). No spend.")
    sub = top.add_subparsers(dest="command", required=True)
    commands = {name: sub.add_parser(name) for name in ("report", "rebuild", "return-to-s2")}
    for command in commands.values():
        command.add_argument("--env-file", required=True)
        command.add_argument("--source", required=True, choices=SOURCES)
        command.add_argument("--confirm-project", required=True)
    commands["report"].add_argument("--history", type=_count, default=20)
    for name in ("rebuild", "return-to-s2"):
        commands[name].add_argument("--save", action="store_true")
        commands[name].add_argument("--expect-revision", type=_count)
        commands[name].add_argument("--owner-uid")
    commands["rebuild"].add_argument("--project")
    commands["rebuild"].add_argument("--allow-unverified", action="store_true")
    commands["return-to-s2"].add_argument("--rule", required=True)
    commands["return-to-s2"].add_argument("--reason", required=True)
    return top


# --- guards, all before a Firestore client exists ----------------------------------------------------------------------


def check_args(args: argparse.Namespace) -> None:
    """The refusals that need nothing but the arguments, made before the env file is read."""
    owner = getattr(args, "owner_uid", None)
    if owner is not None and not owner.strip():
        raise RefusedError("--owner-uid is empty")
    if not getattr(args, "save", False):
        return
    if args.expect_revision is None:
        raise RefusedError("--save needs --expect-revision: the stored revision (0 when there is no record)")
    if owner is None:
        raise RefusedError("--save needs --owner-uid: the owner's uid, asserted by the operator (PE-13)")
    if args.source == "synthetic":
        raise RefusedError("a synthetic source is never saved (Q13, D-9)")
    if args.source != SAVE_SOURCE:
        raise RefusedError("production saves are not authorized (D-9)")
    if args.confirm_project not in SAVE_PROJECTS:
        raise RefusedError(f"saves are not approved for project {args.confirm_project} (E3-4)")
    if args.command == "rebuild" and args.project is not None:
        raise RefusedError("--project scopes a dry run only: a save derives the labels of every project (E3-6)")


def load_env(path: str, confirm: str) -> None:
    """E3-9, before any app module is imported: the env file must exist and its FIREBASE_PROJECT_ID be --confirm-project;
    it is then loaded over the process environment. Nothing from it but the project ID is ever printed."""
    from dotenv import dotenv_values, load_dotenv

    file = Path(path)
    if not file.is_file():
        raise RefusedError(f"--env-file {path}: not found")
    project = (dotenv_values(file).get("FIREBASE_PROJECT_ID") or "").strip()
    if not project:
        raise RefusedError(f"--env-file {path} names no FIREBASE_PROJECT_ID")
    if project != confirm:
        raise RefusedError(f"--confirm-project {confirm} is not the env file's project ({project})")
    load_dotenv(file, override=True)


def check_command(args: argparse.Namespace) -> None:
    """The refusals that need the calibration rules (after the env is loaded; still before a client exists)."""
    from app.core import rc3_continuity_calibration as cal

    if args.command == "return-to-s2":
        if args.rule not in cal.DEMOTABLE:
            raise RefusedError(f"{args.rule} is not a demotable rule: only those are ever at S1 (OD-3)")
        if len(args.reason.strip()) < cal.MIN_REASON:
            raise RefusedError(f"a return to S2 needs a reason of at least {cal.MIN_REASON} characters")


def check_client(confirm: str) -> None:
    """E3-9: the project the Firestore client would be built for (the settings ``get_db`` reads) and the configured
    service account's project must be --confirm-project too. The credentials are never printed."""
    from app.services import firestore as fs

    configured = fs.settings.firebase_project_id
    if configured != confirm:
        raise RefusedError(f"the Firestore client is configured for {configured or '(no project)'}, not {confirm}")
    account = fs.settings.firebase_service_account_json
    if account:
        try:
            info = fs._parse_service_account(account)  # the parser get_db uses
        except Exception:
            raise RefusedError("the configured service account cannot be read") from None
        if not isinstance(info, dict) or info.get("project_id") != confirm:
            raise RefusedError(f"the configured service account is not for project {confirm}")


# --- verification and labels (D-2, E3-10, E3-11) -------------------------------------------------------------------------


def _canon(value: Any) -> str:
    # Exactly rc3_state_review's canonical form, so the comparison is the one an answer makes.
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def candidate_labels(doc: dict[str, Any], project_id: str, run_id: str, direction_id: str,
                     source: str) -> list[dict[str, Any]]:
    """The labels a direction's stored records give (``label_doc`` on every review item), before verification."""
    from app.core import rc3_continuity_calibration as cal

    records = doc.get("sceneGraphs") or {}
    out = []
    for scene_id in sorted(records, key=str):
        for item in ((records[scene_id] or {}).get("stateValidation") or {}).get("reviewItems") or []:
            found = cal.label_doc(item, project_id=project_id, run_id=run_id, direction_id=direction_id, source=source)
            if found is not None:
                out.append(found)
    return out


def verify(doc: dict[str, Any], run: dict[str, Any] | None, answers: list[dict[str, Any]]) -> str | None:
    """D-2, E3-10: None when the direction's stored state is reproduced exactly from its stored inputs and answers
    under its own stored enforcement snapshot, which is the check ``rc3_state_review.answer_item`` makes before any
    answer; otherwise why not. Only the refusals that check can give mean "unverified": any other error is raised, so
    the caller aborts before writing anything."""
    from app.core import rc3_script
    from app.core import rc3_state_review as rs

    if run is None:
        return "run_missing"
    chain, digest = doc.get("stateChain"), doc.get("directionDigest")
    if not chain:
        return "no_state_chain"
    if not digest:
        return "no_direction_digest"
    try:
        snapshot, stages = rs.enforcement_of(doc)
        # RC4 SA-P4 P4-C-7c-3 (U-11, Q-E): a direction that opened on the previous episode replays with its stored
        # opening; one that cannot be read in full is unverified as opening_invalid.
        opening, opening_part = rs.opening_of(doc)
        # N2-2b (N2B-1): its scenes' stored engine facts, which the replay gives each scene; facts that cannot be read
        # in full are unverified as facts_invalid.
        rs.facts_of(doc.get("sceneGraphs") or {})
        # PV12-F2: likewise its stored same-person map (people_invalid).
        rs.people_of(doc.get("sceneGraphs") or {})
        # PV12-F2b: likewise its stored refinement marks (refinements_invalid).
        rs.refinements_of(doc.get("sceneGraphs") or {})
        # PV12b: likewise its stored boundary marks (boundary_invalid).
        rs.boundaries_of(doc.get("sceneGraphs") or {})
    except rs.StateReviewRefusedError as exc:
        return exc.code
    records = doc.get("sceneGraphs") or {}
    try:
        before = rs.replay(records, chain, rs.script_beats(run.get("script")), answers=answers, digest=digest,
                           enforcement=stages, opening=opening)
    except rs.StateMismatchError as exc:
        reason = f"replay_refused ({exc})"
    else:
        if not rs.changed_scenes(records, before["records"]) and \
                _canon(rs.check_errors(doc.get("checkErrors"), before["records"])) == \
                _canon(doc.get("checkErrors") or []) and \
                _canon(rs.summary(before["records"], before["staleAnswers"], snapshot, opening_part)) == \
                _canon(doc.get("stateValidationSummary")):
            return None
        reason = "not_reproduced"
    if not rc3_script.direction_is_current(run, doc):
        reason += " (the script changed after it was staged; the beats it was staged with are not stored)"
    return reason


async def _answers(runs: Any, project_id: str, run_id: str, direction_id: str) -> list[dict[str, Any]]:
    # E3-1: the existing public reference; nothing is added to the store.
    ref = runs.direction_ref(project_id, run_id, direction_id).collection("stateAnswers")
    return [snap.to_dict() or {} async for snap in ref.stream()]


async def scan(runs: Any, project: str | None, source: str) -> dict[str, Any]:
    """Every v4 direction in path order: the labels of the verified ones, and why each other one is unverified. A
    direction whose stored records give no label is not verified and its answers are not read (E3-11)."""
    rows = await runs.iter_v4_directions(project)
    labels: list[dict[str, Any]] = []
    unverified: list[tuple[str, str]] = []
    runs_read: dict[tuple[str, str], dict[str, Any] | None] = {}
    verified = without = 0
    for project_id, run_id, direction_id, doc in rows:
        found = candidate_labels(doc, project_id, run_id, direction_id, source)
        if not found:
            without += 1
            continue
        if (project_id, run_id) not in runs_read:
            runs_read[(project_id, run_id)] = await runs.get_run(project_id, run_id)
        answers = await _answers(runs, project_id, run_id, direction_id)
        reason = verify(doc, runs_read[(project_id, run_id)], answers)
        if reason is not None:
            unverified.append((f"projects/{project_id}/rc3Runs/{run_id}/directions/{direction_id}", reason))
            continue
        verified += 1
        labels.extend(found)
    return {"labels": sorted(labels, key=lambda doc: doc["key"]), "unverified": unverified, "scanned": len(rows),
            "verified": verified, "without": without}


# --- output -------------------------------------------------------------------------------------------------------------


def _say(line: str = "") -> None:
    print(line)


def _err(line: str) -> None:
    print(line, file=sys.stderr)


def _rate(accepted: Any, labelled: Any) -> str:
    if not all(isinstance(n, int) and not isinstance(n, bool) for n in (accepted, labelled)):
        return "-"
    if not labelled:
        return f"{accepted}/{labelled}"
    return f"{accepted}/{labelled} ({float(Fraction(accepted * 100, labelled)):.1f}%)"


def _record_lines(record: dict[str, Any] | None) -> list[str]:
    from app.core import rc3_continuity_calibration as cal

    if record is None:
        return ["record: none (a v4 direction job stores an ok snapshot with no rule at S1)"]
    lines = [f"record: revision {record['revision']}, updated {record['updatedAt']}, digest {cal.record_digest(record)}"]
    for rule in sorted(record["rules"]):
        entry = record["rules"][rule]
        evidence = entry.get("evidence") or {}
        shown = _rate(evidence.get("accepted"), evidence.get("labelled"))
        window = f", counting from {entry['countFrom']}" if entry.get("countFrom") else ""
        lines.append(f"  {rule} {entry['stage']} since {entry['since']} by {entry['by']['uid']} via "
                     f"{entry['by']['via']}{window}; evidence {shown}; {entry['reason']}")
    return lines


def _change_text(change: dict[str, Any]) -> str:
    text = f"{change['rule']} {change['from']} -> {change['to']}"
    if change.get("evidence"):
        text += f", evidence {_rate(change['evidence'].get('accepted'), change['evidence'].get('labelled'))}"
    if change.get("reason"):
        text += f", reason: {change['reason']}"
    return text


def _history_lines(entry: dict[str, Any]) -> list[str]:
    by = entry.get("by") or {}
    lines = [f"  revision {entry.get('revision')} at {entry.get('at')}: {entry.get('command')} by {by.get('uid')} via "
             f"{by.get('via')}, operator {entry.get('operator')}"]
    lines += [f"    {_change_text(change)}" for change in entry.get("changes") or []]
    lines.append(f"    labels {entry.get('labelsDigest') or '-'}, previous record {entry.get('previousRecordDigest') or '-'}")
    return lines


# --- commands -----------------------------------------------------------------------------------------------------------


async def _read_record(runs: Any) -> dict[str, Any] | None:
    """The stored record, validated whole (D-8): an invalid one is refused and never built on or replaced."""
    from app.core import rc3_continuity_calibration as cal

    record = await runs.get_continuity_enforcement()
    if record is not None:
        try:
            cal.validate_record(record)
        except cal.EnforcementError as exc:
            raise RefusedError(f"the stored enforcement record is invalid ({exc}); it is never replaced (D-8). The "
                               f"report shows what a v4 direction job would store from it") from None
    return record


def _check_revision(expect: int | None, revision: int) -> None:
    if expect is not None and expect != revision:
        raise ConflictError(f"the enforcement record is at revision {revision}, not --expect-revision {expect}; "
                            f"nothing was written")


async def report(args: argparse.Namespace, runs: Any, at: str, operator: str) -> int:
    from app.core import rc3_continuity_calibration as cal
    from app.core import rc3_state_review as rs

    record = await runs.get_continuity_enforcement()
    code = OK
    try:
        if record is not None:
            cal.validate_record(record)
    except cal.EnforcementError as exc:
        _say(f"record: INVALID ({exc}); this script never builds on it or replaces it (D-8)")
        code = REFUSED
    else:
        for line in _record_lines(record):
            _say(line)
    snapshot = rs.enforcement_snapshot(record, at)
    at_s1 = sorted(rule for rule, entry in snapshot["rules"].items() if entry["stage"] == cal.S1)
    _say(f"a v4 direction staged now would store: {snapshot['status']}, at S1: {', '.join(at_s1) or 'none'}")
    history = await runs.list_continuity_history(args.history)
    _say(f"history: {len(history)} latest, newest first")
    for entry in history:
        for line in _history_lines(entry):
            _say(line)
    if code != OK:
        _err("refused: the stored enforcement record is invalid")
    return code


async def rebuild(args: argparse.Namespace, runs: Any, at: str, operator: str) -> int:
    from app.core import rc3_continuity_calibration as cal

    record = await _read_record(runs)
    revision = 0 if record is None else record["revision"]
    for line in _record_lines(record):
        _say(line)
    _check_revision(args.expect_revision, revision)  # before any read of the directions, and before any write
    found = await scan(runs, args.project, args.source)
    labels = found["labels"]
    _say(f"directions{' of project ' + args.project if args.project else ''}: {found['scanned']} v4, "
         f"{found['verified']} verified, {found['without']} without labels, {len(found['unverified'])} unverified")
    for path, reason in found["unverified"]:
        _say(f"  unverified: {path}: {reason}")
    by_source = {source: sum(1 for doc in labels if doc["source"] == source) for source in SOURCES}
    _say(f"labels: {len(labels)} ({', '.join(f'{source} {n}' for source, n in by_source.items())})")
    owner = args.owner_uid.strip() if args.owner_uid else DRY_RUN_OWNER
    change = cal.calibrate(record, labels, at=at, owner_uid=owner, operator=operator)
    proposed = change[0] if change else record
    aggregates = cal.aggregates(labels, proposed)  # E3-7: under the record this run proposes
    _say(f"rules: {len(aggregates)}")
    for rule, doc in aggregates.items():
        window = f", counting from {doc['countFrom']}" if doc["countFrom"] else ""
        _say(f"  {rule}: {_rate(doc['falseAlarms'], doc['labelled'])} accepted, ready for "
             f"{doc['readyFor'] or '-'}{window}")
    if change is None:
        _say("changes: none (no stage changes; the record is not written)")
    else:
        _say(f"changes: revision {revision} -> {change[0]['revision']}")
        for item in change[1]["changes"]:
            _say(f"  {_change_text(item)}")
    if not args.save:
        _say(f"dry run: nothing written. To save: --save --expect-revision {revision} --owner-uid UID"
             f"{' (and no --project)' if args.project else ''}")
        return OK
    if found["unverified"] and not args.allow_unverified:
        raise RefusedError(f"{len(found['unverified'])} direction(s) could not be verified, and a save would remove "
                           f"their labels; give --allow-unverified to accept that (E3-3)")
    return await _save_rebuild(args, runs, at, operator, labels, aggregates, revision)


async def _save_rebuild(args: argparse.Namespace, runs: Any, at: str, operator: str, labels: list[dict[str, Any]],
                        aggregates: dict[str, dict[str, Any]], revision: int) -> int:
    """D-11: the labels, then the aggregates, then the record with its history entry in one transaction. Every failure
    from here on is classified by what was written (E3-8)."""
    from app.core import rc3_continuity_calibration as cal
    from app.services.firestore import ContinuityConflictError, ContinuityWriteError

    owner = args.owner_uid.strip()
    written = 0
    try:
        done = await runs.sync_continuity_labels(labels)
        written += done["put"] + done["deleted"]
        _say(f"saved continuityLabels: {done['put']} put, {done['deleted']} deleted, {done['unchanged']} unchanged")
        done = await runs.sync_continuity_aggregates(aggregates)
        written += done["put"] + done["deleted"]
        _say(f"saved continuityCalibration: {done['put']} put, {done['deleted']} deleted, "
             f"{done['unchanged']} unchanged")
        saved = await runs.save_continuity_enforcement(
            args.expect_revision, lambda current: cal.calibrate(current, labels, at=at, owner_uid=owner,
                                                                operator=operator))
    except ContinuityWriteError as exc:
        return _failed(exc, written + exc.written, revision, conflict=False)
    except ContinuityConflictError as exc:
        return _failed(exc, written, revision, conflict=True)
    except Exception as exc:  # noqa: BLE001 - classified by what was written, never swallowed
        return _failed(exc, written, revision, conflict=False)
    if saved is None:
        _say("record: no stage change; nothing written")
    else:
        _say(f"saved rc3Calibration/continuityEnforcement: revision {saved[0]['revision']}, history/"
             f"{saved[0]['revision']:06d}")
    return OK


def _failed(exc: BaseException, written: int, revision: int, *, conflict: bool) -> int:
    cause = f"{type(exc).__name__}: {exc}"
    if written:
        if conflict:
            why, again = "another change came first", "with the current revision (see report)"
        else:
            why, again = f"it is still at revision {revision}", "with the same arguments"
        _err(f"partial: {cause}. {written} label or aggregate write(s) landed and this change of the enforcement "
             f"record did not ({why}). Run again {again} to complete it.")
        return PARTIAL
    _err(f"{'conflict' if conflict else 'failed'}: {cause}. Nothing was written.")
    return CONFLICT if conflict else REFUSED


async def return_to_s2(args: argparse.Namespace, runs: Any, at: str, operator: str) -> int:
    from app.core import rc3_continuity_calibration as cal
    from app.services.firestore import ContinuityConflictError

    record = await _read_record(runs)
    revision = 0 if record is None else record["revision"]
    for line in _record_lines(record):
        _say(line)
    _check_revision(args.expect_revision, revision)
    owner = args.owner_uid.strip() if args.owner_uid else DRY_RUN_OWNER

    def decide(current: dict[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any]]:
        return cal.return_to_s2(current, args.rule, at=at, owner_uid=owner, operator=operator, reason=args.reason)

    try:
        new, history = decide(record)
    except cal.EnforcementError as exc:
        raise RefusedError(str(exc)) from None
    _say(f"changes: revision {revision} -> {new['revision']}")
    for item in history["changes"]:
        _say(f"  {_change_text(item)}, counting from {at}")
    _say("aggregates: unchanged now; the next rebuild shows the window (E3-12)")
    if not args.save:
        _say(f"dry run: nothing written. To save: --save --expect-revision {revision} --owner-uid UID")
        return OK
    try:
        saved = await runs.save_continuity_enforcement(args.expect_revision, decide)
    except ContinuityConflictError as exc:
        return _failed(exc, 0, revision, conflict=True)
    except Exception as exc:  # noqa: BLE001 - the record and its history are one transaction: nothing was written
        return _failed(exc, 0, revision, conflict=False)
    _say(f"saved rc3Calibration/continuityEnforcement: revision {saved[0]['revision']}, history/"
         f"{saved[0]['revision']:06d}")
    return OK


COMMANDS: dict[str, Callable[..., Any]] = {"report": report, "rebuild": rebuild, "return-to-s2": return_to_s2}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _service() -> Any:
    from app.services.firestore import get_rc3_run_service

    return get_rc3_run_service()


def main(argv: list[str] | None = None, *, service: Callable[[], Any] | None = None,
         now: Callable[[], str] | None = None, operator: Callable[[], str] | None = None) -> int:
    """Parse, guard, then run one command. ``service``, ``now`` and ``operator`` stand in for the run service (built
    only after every guard passed), the clock (read once per run) and the local operator's name."""
    args = parser().parse_args(argv)
    try:
        check_args(args)
        load_env(args.env_file, args.confirm_project)
        check_command(args)
        check_client(args.confirm_project)
    except RefusedError as exc:
        _err(f"refused: {exc}")
        return REFUSED
    at = (now or _now)()
    who = (operator or getpass.getuser)()
    mode = "save" if getattr(args, "save", False) else ("read only" if args.command == "report" else "dry run")
    _say(f"{PROG} {args.command}: {mode}")
    _say(f"project {args.confirm_project} (confirmed), source {args.source}")
    _say(f"at {at}, operator {who}")
    owner = getattr(args, "owner_uid", None)
    _say(f"owner uid {owner.strip() if owner else '-'}, {PE13}")
    runs = (service or _service)()
    try:
        return asyncio.run(COMMANDS[args.command](args, runs, at, who))
    except RefusedError as exc:
        _err(f"refused: {exc}")
        return REFUSED
    except ConflictError as exc:
        _err(f"conflict: {exc}")
        return CONFLICT
    except Exception as exc:  # noqa: BLE001 - only reached before any write: the writes classify their own failures
        _err(f"failed: {type(exc).__name__}: {exc}. Nothing was written.")
        return REFUSED


if __name__ == "__main__":
    sys.exit(main())
