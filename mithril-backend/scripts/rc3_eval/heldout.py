"""The RC3 eval's held-out cases in sandbox S3, their points budget, and held-out run results (#1076 H2-H5, S12, S13;
#1086 S8, S9).

    python -m scripts.rc3_eval.heldout put <case_dir>...
    python -m scripts.rc3_eval.heldout list
    python -m scripts.rc3_eval.heldout budget
    python -m scripts.rc3_eval.heldout upload-pending
    python -m scripts.rc3_eval.heldout refresh [--yes] [--reason TEXT]
    python -m scripts.rc3_eval.heldout names

Held-out cases live under ``rc3-eval/held-out/v<N>/<case_id>/`` in the sandbox bucket, ``N`` being ``split.yaml``'s
``held_out_version``. Each has the case folder's files and a manifest holding its case digest (the shared store's
format, ``store.py``).

- ``put`` (the quality owner only) uploads an approved case whose series is held-out in ``split.yaml`` and whose
  coverage is recorded there, downloads it back, compares the case digest, and only then deletes the local folder. It
  refuses a case git tracks: deleting the folder would leave it in the history.
- ``list`` prints the case IDs and digests of the current version. It reads manifests only, not the cases.
- ``load(tmpdir)`` downloads the current version into ``tmpdir`` and loads the cases. Only ``run.py --held-out`` and
  ``names`` call it, after recording the use; a unit test fails if any other module under ``scripts/`` imports this one
  (H5).
- ``budget`` prints the points left. Every held-out use costs points from ``held_out_uses.jsonl`` (S13): a set-level
  decision 1, an optimizer promotion 2, a look at per-case results 3, out of 10 per version.
- ``names`` (#1079 G3) writes the current version's glossary names and entity IDs, and nothing else, to
  ``.rc3_eval/heldout_names.json`` for the optimizer's name guard. The cases are loaded into a temporary directory and
  removed. It produces no scores, so it is recorded as a use of 0 points (kind ``names``). Run it after each refresh.
- ``refresh`` (the quality owner only, H7) starts version N+1: every held-out series moves to train (a ``moves`` entry
  in ``split.yaml``), its cases are copied into ``eval/data/rc3/`` (or ``eval/data/rc3-private/`` and the shared store
  without client consent), and N+1 has the full budget. Without ``--yes`` it is a dry run that reads manifests only.

Held-out run results go under ``rc3-eval/held-out/v<N>/runs/<run_id>/`` (#1086 S8), never into ``.rc3_eval/runs/`` or
``rc3-eval/runs/``. A run whose upload fails is kept in ``.rc3_eval/held-out-pending/`` until ``upload-pending`` sends
it, and then deleted there.

This module is the only one that names the held-out prefix (#1086 H3). Importing it calls no S3 and loads no ``app``
module.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import yaml

from scripts import _sandbox
from scripts.rc3_eval import store

PREFIX = "rc3-eval/held-out/"
RUNS = "runs"  # v<N>/runs/<run_id>/; never a case ID

DATA_DIR = _sandbox.REPO_ROOT / "eval" / "data" / "rc3"
SPLIT_PATH = DATA_DIR / "split.yaml"  # coverage.SPLIT_PATH, named here so importing this loads no app module
USES_PATH = DATA_DIR / "held_out_uses.jsonl"
PENDING_DIR = store.STATE_DIR / "held-out-pending"
REPORTS_DIR = store.STATE_DIR / "held-out-reports"

BUDGET = 10  # points per held-out version (S13)
COSTS = {"decision": 1, "promotion": 2, "per_case": 3}
# Uses that see the cases but produce no scores (#1079 G3). Recorded, for the record of who looked, at 0 points; not
# in COSTS, so ``run.py --use`` can't pick them.
FREE_USES = {"names": 0}


class HeldOutError(RuntimeError):
    """A held-out command that was refused or failed; the message says why, for one line of output."""


class BudgetError(HeldOutError):
    """The use costs more points than the version has left."""


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def version_prefix(version: int) -> str:
    return f"{PREFIX}v{int(version)}/"


def case_prefix(version: int, case_id: str) -> str:
    store.check_case_id(case_id)
    if case_id == RUNS:
        raise HeldOutError(f"{case_id!r} can't be a held-out case ID (the prefix holds the runs)")
    return f"{version_prefix(version)}{case_id}/"


def run_prefix(version: int, run_id: str) -> str:
    if not store.RUN_ID.fullmatch(run_id):
        raise HeldOutError(f"{run_id!r} is not a run ID")
    return f"{version_prefix(version)}{RUNS}/{run_id}/"


# --- split.yaml -----------------------------------------------------------------------------------------------------


def load_split(path: Path | None = None) -> Any:
    """``split.yaml`` as a ``split.Split``; refuses when there is none (no held-out set exists before it)."""
    # split.py loads app modules: only after the sandbox is prepared.
    from scripts.rc3_eval import split as split_mod

    found = split_mod.load_split(path or SPLIT_PATH)
    if found is None:
        raise HeldOutError(f"{path or SPLIT_PATH} does not exist: there is no held-out set yet (split.py propose)")
    return found


def current_version(path: Path | None = None) -> int:
    return load_split(path).held_out_version


# --- budget (S13) ---------------------------------------------------------------------------------------------------


def read_uses(path: Path | None = None) -> list[dict[str, Any]]:
    path = Path(path or USES_PATH)
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def points_left(uses: list[dict[str, Any]], version: int, budget: int = BUDGET) -> int:
    """The budget less every use recorded for ``version``. Pure."""
    return budget - sum(int(u.get("points") or 0) for u in uses if u.get("version") == version)


def charge(kind: str, reason: str, version: int, *, who: str | None = None, run_id: str | None = None,
           path: Path | None = None, today: str | None = None) -> dict[str, Any]:
    """Record one use of ``version``, or raise ``BudgetError`` when it costs more than is left (S13).

    Called before the cases are fetched: a run that fails afterwards has still seen the set.
    """
    costs = {**COSTS, **FREE_USES}
    if kind not in costs:
        raise HeldOutError(f"unknown use {kind!r}; one of {', '.join(costs)}")
    if not reason.strip():
        raise HeldOutError("a held-out use needs a reason")
    path = Path(path or USES_PATH)
    left = points_left(read_uses(path), version)
    cost = costs[kind]
    if cost > left:
        raise BudgetError(
            f"held-out v{version} has {left} point(s) left and a {kind} use costs {cost}; refresh the held-out set "
            "(heldout.py refresh, #1076 H7) to start a new version"
        )
    entry = {
        "date": today or datetime.now(UTC).date().isoformat(),
        "version": version,
        "kind": kind,
        "points": cost,
        "reason": reason.strip(),
        "who": who or store.git_user(),
        "run_id": run_id,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


# --- cases (S12, H2, H4) ----------------------------------------------------------------------------------------------


def _tracked_by_git(directory: Path) -> bool:
    try:
        out = subprocess.run(["git", "ls-files", "--", str(directory)], cwd=_sandbox.REPO_ROOT, capture_output=True,
                             text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(out.stdout.strip())


def check_put(case: Any, split: Any) -> None:
    """Why ``case`` may not be put (``HeldOutError``), checked before any upload. Pure but for the model types."""
    if case.draft:
        raise HeldOutError(f"{case.case_id}: a draft; only approved cases are held out")
    if split.side(case.series) != "held_out":
        raise HeldOutError(f"{case.case_id}: series {case.series!r} is not held-out in split.yaml")
    if case.case_id not in split.series[case.series].cases:
        raise HeldOutError(f"{case.case_id}: not recorded under series {case.series!r}'s cases in split.yaml, so the "
                           "coverage report wouldn't count it; add it there first")


async def put(case_dir: Path, *, split_path: Path | None = None, check_git: bool = True) -> str:
    """Upload one case, verify it by its digest, then delete the local folder (H2). What happened, in a few words."""
    from scripts.rc3_eval.case import case_digest, load_case

    case_dir = Path(case_dir)
    try:
        case = load_case(case_dir)
    except ValueError as err:
        raise HeldOutError(str(err)) from None
    if case.case_id != case_dir.name:
        raise HeldOutError(f"{case_dir}: case_id {case.case_id!r} does not match the folder name")
    split = load_split(split_path)
    check_put(case, split)
    if check_git and _tracked_by_git(case_dir):
        raise HeldOutError(f"{case.case_id}: tracked by git; a held-out case must never be committed (move it to "
                           "eval/data/rc3-private/ and rewrite the commit that added it)")
    version = split.held_out_version
    prefix = case_prefix(version, case.case_id)
    digest = case_digest(case_dir)
    remote = await store.remote_manifest(prefix)
    if remote is not None and remote.get("case_digest") != digest:
        raise HeldOutError(f"{case.case_id}: held-out v{version} has another version of this case "
                           f"(store {remote.get('case_digest')}, here {digest}); not replaced")
    try:
        await store.push_dir(prefix, case_dir, replaceable=set(), extra={"case_digest": digest})
    except store.StoreConflictError as err:
        raise HeldOutError(f"{case.case_id}: same case digest, but the store differs in {', '.join(err.files)}") from None

    # Read it back before the only local copy goes.
    with tempfile.TemporaryDirectory(prefix="rc3-heldout-put-") as tmp:
        await _fetch_case(prefix, Path(tmp) / case.case_id, case.case_id)
    shutil.rmtree(case_dir)
    return f"put into held-out v{version} (case digest {digest[:12]}); local copy deleted"


async def _fetch_case(prefix: str, target: Path, case_id: str) -> dict[str, Any]:
    from scripts.rc3_eval.case import case_digest

    def same_case(folder: Path, found: dict[str, Any]) -> None:
        got = case_digest(folder)
        if got != found.get("case_digest"):
            raise HeldOutError(f"{case_id}: fetched case digest {got} is not the manifest's {found.get('case_digest')}")

    return await store.pull_dir(prefix, target, name=case_id, check=same_case)


@dataclass(frozen=True)
class Entry:
    case_id: str
    case_digest: str | None  # None: no manifest (an interrupted put)


async def list_cases(version: int) -> list[Entry]:
    """The cases of held-out ``version``, from their manifests only (H2)."""
    from app.services import s3

    root = version_prefix(version)
    prefixes, _ = await s3.list_prefixes(root)
    out = []
    for p in sorted(prefixes):
        case_id = p[len(root):].rstrip("/")
        if case_id == RUNS:
            continue
        found = await store.remote_manifest(p)
        out.append(Entry(case_id, found.get("case_digest") if found is not None else None))
    return out


async def load(tmpdir: Path, version: int) -> list[Any]:
    """Download held-out ``version`` into ``tmpdir/cases/`` and load every case (H4). The caller owns ``tmpdir`` and
    deletes it; ``run.py`` uses a ``tempfile.TemporaryDirectory``. A case without a manifest is refused."""
    from scripts.rc3_eval.case import load_case

    entries = await list_cases(version)
    if not entries:
        raise HeldOutError(f"held-out v{version} has no cases")
    broken = [e.case_id for e in entries if e.case_digest is None]
    if broken:
        raise HeldOutError(f"held-out v{version}: no manifest for {', '.join(broken)} (a put was interrupted)")
    root = Path(tmpdir) / "cases"
    root.mkdir(parents=True, exist_ok=True)
    cases = []
    for e in entries:
        target = root / e.case_id
        await _fetch_case(case_prefix(version, e.case_id), target, e.case_id)
        case = load_case(target)
        if case.case_id != e.case_id:
            raise HeldOutError(f"held-out {e.case_id}: case_id {case.case_id!r} does not match its folder")
        cases.append(case)
    return cases


# --- run results (#1086 S8, S9) ---------------------------------------------------------------------------------------


def _run_version(run_dir: Path) -> int:
    results = json.loads((Path(run_dir) / "results.json").read_text(encoding="utf-8"))
    return int(results["held_out"]["version"])


async def upload_run(run_dir: Path, version: int | None = None, *, pending_dir: Path | None = None) -> str:
    """Put a held-out run folder under ``v<N>/runs/<run_id>/``; on any failure move it to the pending folder instead of
    raising, so the caller can still delete its temporary directory (#1086 S9). The line to print."""
    run_dir = Path(run_dir)
    run_id = run_dir.name
    try:
        version = _run_version(run_dir) if version is None else version
        outcome = await store.push_dir(run_prefix(version, run_id), run_dir)
        return f"held-out results uploaded ({outcome})"
    except Exception as err:  # noqa: BLE001 - offline, no credentials: kept, not lost
        target = Path(pending_dir or PENDING_DIR) / run_id
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(run_dir), str(target))
        return (f"held-out results not uploaded ({type(err).__name__}: {err}); kept in {target}; "
                "send them with heldout.py upload-pending")


async def upload_pending(pending_dir: Path | None = None) -> list[str]:
    """Send every folder in the pending folder and delete each one that arrived. One line per folder."""
    pending = Path(pending_dir or PENDING_DIR)
    lines = []
    for run_dir in sorted(p for p in pending.iterdir() if p.is_dir()) if pending.is_dir() else []:
        try:
            outcome = await store.push_dir(run_prefix(_run_version(run_dir), run_dir.name), run_dir)
        except Exception as err:  # noqa: BLE001 - one line per run
            lines.append(f"{run_dir.name}: not uploaded ({type(err).__name__}: {err})")
            continue
        shutil.rmtree(run_dir)
        lines.append(f"{run_dir.name}: {outcome}; local copy deleted")
    return lines


def keep_report(run_dir: Path, totals: str, reports_dir: Path | None = None) -> Path:
    """Write a held-out run's totals-only report (``report.render_held_out``) to
    ``.rc3_eval/held-out-reports/<run_id>.md`` (#1086 S8).

    Totals only, even when per-case results were paid for: those are shown once and kept under the held-out prefix
    only, so reading them again costs a use (S8: no free path to per-case results)."""
    target = Path(reports_dir or REPORTS_DIR) / f"{Path(run_dir).name}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(totals, encoding="utf-8")
    return target


# --- names for the optimizer's guard (#1079 G3) -----------------------------------------------------------------------


async def write_names(*, split_path: Path | None = None, uses_path: Path | None = None,
                      names_path: Path | None = None, today: str | None = None) -> str:
    """Write the current held-out version's glossary names and entity IDs to the optimizer's names file (#1079 G3).

    The use is recorded first (0 points, kind ``names``), as for a run; the cases are loaded into a temporary directory
    that is removed before the file is written, so only names leave this function. The line to print."""
    # guards loads app modules: only after the sandbox is prepared.
    from scripts.rc3_optimizer import guards

    version = current_version(split_path)
    charge("names", "names for the optimizer's name guard (#1079 G3)", version, path=uses_path, today=today)
    names: set[str] = set()
    with tempfile.TemporaryDirectory(prefix="rc3-heldout-names-") as tmp:
        for case in await load(Path(tmp), version):
            names |= guards.glossary_names(case.glossary)
    target = guards.write_heldout_names(version, names, Path(names_path or guards.HELDOUT_NAMES_PATH))
    return f"held-out v{version}: {len(names)} name(s) and entity ID(s) written to {target}"


# --- refresh (H7, S13) ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RefreshPlan:
    """What ``refresh`` would do, from ``split.yaml`` and the store's manifests only: no case is fetched for it."""

    version: int
    series: dict[str, list[str]]  # held-out series -> its case IDs in the store
    problems: list[str]
    points_left: int

    @property
    def new_version(self) -> int:
        return self.version + 1


def plan_refresh(split: Any, entries: list[Entry], *, public_dir: Path, private_dir: Path,
                 uses: list[dict[str, Any]]) -> RefreshPlan:
    """Every held-out series of ``split`` moves to train with its cases in the store (H7). Pure but for the case
    roots' folders, which are only looked at.

    Refused (``problems``): an interrupted put, a store case not recorded in ``split.yaml``, a recorded case missing
    from the store (it would drop out of the coverage counts), a case ID already in a case root, nothing to move."""
    version = split.held_out_version
    problems: list[str] = []
    recorded = {case_id: name for name, e in split.series.items() if e.side == "held_out" for case_id in e.cases}
    stored = {e.case_id for e in entries}
    for e in entries:
        if e.case_digest is None:
            problems.append(f"{e.case_id}: no manifest in held-out v{version} (a put was interrupted); put it again")
        if e.case_id not in recorded:
            problems.append(f"{e.case_id}: in held-out v{version} but not recorded under a held-out series in "
                            "split.yaml, so its series can't be moved")
    for case_id, name in sorted(recorded.items()):
        if case_id not in stored:
            problems.append(f"{case_id}: recorded under series {name!r} but not in held-out v{version}; put it, or "
                            "take it out of split.yaml")
    for case_id in sorted(stored):
        for root in (public_dir, private_dir):
            if (Path(root) / case_id).exists():
                problems.append(f"{case_id}: {Path(root) / case_id} already exists")
    series = {name: sorted(e.cases) for name, e in sorted(split.series.items()) if e.side == "held_out"}
    if not series:
        problems.append(f"held-out v{version} has no held-out series; nothing to refresh")
    return RefreshPlan(version, series, problems, points_left(uses, version))


def refreshed_split(split: Any, plan: RefreshPlan, today: date, reason: str | None = None) -> Any:
    """``split`` with every planned series on train, a ``moves`` entry for each, and ``held_out_version`` N+1 (S11).
    The budget needs no reset: points are counted per version, so N+1 starts with all of them."""
    from scripts.rc3_eval.split import Move, SeriesEntry, Split

    why = reason or f"held-out v{plan.version} refreshed (#1076 H7)"
    series = dict(split.series)
    moves = list(split.moves)
    for name in plan.series:
        series[name] = SeriesEntry(side="train", reason=why, since=today)
        moves.append(Move(series=name, from_="held_out", to="train", reason=why, date=today))
    return Split(held_out_version=plan.new_version, series=series, moves=moves)


def render_refresh(plan: RefreshPlan) -> list[str]:
    lines = [f"held-out v{plan.version} -> v{plan.new_version}"]
    for name, case_ids in plan.series.items():
        lines.append(f"  move {name}: held_out -> train ({', '.join(case_ids) or 'no cases'})")
    if plan.points_left:
        lines.append(f"  v{plan.version} still has {plan.points_left} of {BUDGET} points; they are not carried over")
    lines.append(f"  v{plan.new_version} starts with {BUDGET} points")
    lines += [f"REFUSED: {p}" for p in plan.problems]
    return lines


def _destination(case: Any, public_dir: Path, private_dir: Path) -> Path:
    """Consent decides where a case goes, as for any case: the repo only with the client's agreement."""
    return Path(public_dir if case.consent.client_agreed else private_dir) / case.case_id


async def refresh(*, yes: bool = False, reason: str | None = None, split_path: Path | None = None,
                  public_dir: Path | None = None, private_dir: Path | None = None, uses_path: Path | None = None,
                  today: date | None = None) -> list[str]:
    """Start held-out version N+1 (H7, S13). Without ``yes``, a dry run: the plan from ``split.yaml`` and the store's
    manifests, with nothing fetched (a fetch outside a run would be an unrecorded look at the set) and nothing written.

    With ``yes``: fetch version N's cases (digest-checked), copy each into ``public_dir`` when the client agreed or
    ``private_dir`` otherwise (and push the private ones to the shared store), then rewrite ``split.yaml``. The store
    keeps version N, so its runs stay readable. Raises ``HeldOutError`` when refused; then nothing is written."""
    from scripts.rc3_eval.case import load_case

    split_path = Path(split_path or SPLIT_PATH)
    public_dir = Path(public_dir or store.PUBLIC_CASES)
    private_dir = Path(private_dir or store.PRIVATE_CASES)
    split = load_split(split_path)
    entries = await list_cases(split.held_out_version)
    plan = plan_refresh(split, entries, public_dir=public_dir, private_dir=private_dir, uses=read_uses(uses_path))
    lines = render_refresh(plan)
    if plan.problems:
        raise HeldOutError("\n".join(lines))
    if not yes:
        return [*lines, "dry run: nothing fetched or written; pass --yes to refresh"]

    # Built before anything is copied, so a split that doesn't validate leaves no folders behind.
    new_split = refreshed_split(split, plan, today or datetime.now(UTC).date(), reason)
    owner = {case_id: name for name, case_ids in plan.series.items() for case_id in case_ids}
    copied: list[Path] = []
    pushed: list[str] = []
    with tempfile.TemporaryDirectory(prefix="rc3-heldout-refresh-") as tmp:
        fetched = []
        for case_id in sorted(owner):
            target = Path(tmp) / case_id
            await _fetch_case(case_prefix(plan.version, case_id), target, case_id)
            case = load_case(target)
            if case.case_id != case_id:
                raise HeldOutError(f"held-out {case_id}: case_id {case.case_id!r} does not match its folder")
            if case.series != owner[case_id]:
                raise HeldOutError(f"held-out {case_id}: series {case.series!r}, but split.yaml records it under "
                                   f"{owner[case_id]!r}")
            fetched.append((case, target))
        try:
            for case, target in fetched:
                dest = _destination(case, public_dir, private_dir)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(target, dest, ignore=shutil.ignore_patterns(*store.LOCAL_ONLY))
                copied.append(dest)
        except BaseException:
            for dest in copied:  # all or nothing: a second refresh would refuse the folders left behind
                shutil.rmtree(dest, ignore_errors=True)
            raise

    split_path.write_text(
        f"# Train / held-out split by series (#1076 S11). Held-out v{plan.version} was refreshed into train "
        f"(heldout.py refresh, H7).\n" + yaml.safe_dump(new_split.to_yaml_dict(), sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )

    for dest in copied:
        if dest.parent == private_dir:
            try:
                pushed.append(f"  {dest.name}: private (no client consent); "
                              f"{await store.push_private(dest.name, private_dir=private_dir, public_dir=public_dir)}")
            except Exception as err:  # noqa: BLE001 - the case is safe locally; the push can be repeated
                pushed.append(f"  {dest.name}: private (no client consent); not pushed ({type(err).__name__}: {err}); "
                              f"send it with store.py push-private {dest.name}")
        else:
            pushed.append(f"  {dest.name}: copied to {dest}")
    return [*lines, *pushed, f"wrote {split_path}; commit it with the new cases in {public_dir}",
            f"next: split.py propose for new series, then heldout.py put the new held-out cases into "
            f"v{plan.new_version}"]


# --- CLI ------------------------------------------------------------------------------------------------------------


async def _cmd(args: argparse.Namespace) -> int:
    if args.command == "budget":
        version = current_version()
        uses = [u for u in read_uses() if u.get("version") == version]
        for u in uses:
            print(f"{u['date']}  {u['kind']:<10} {u['points']}  {u.get('who')}: {u['reason']}")
        print(f"held-out v{version}: {points_left(uses, version)} of {BUDGET} points left")
        return 0
    if args.command == "upload-pending":
        lines = await upload_pending()
        for line in lines:
            print(line)
        if not lines:
            print("nothing pending")
        return 1 if any("not uploaded" in line for line in lines) else 0
    if args.command == "refresh":
        for line in await refresh(yes=args.yes, reason=args.reason):
            print(line)
        return 0
    if args.command == "names":
        print(await write_names())
        return 0
    if args.command == "list":
        version = current_version()
        entries = await list_cases(version)
        for e in entries:
            print(f"{e.case_id:<32} {e.case_digest or 'incomplete (no manifest)'}")
        print(f"held-out v{version}: {len(entries)} case(s)")
        return 0
    failed = 0
    for case_dir in args.case_dirs:
        try:
            print(f"{Path(case_dir).name}: {await put(Path(case_dir))}")
        except Exception as err:  # noqa: BLE001 - one line per case
            print(err if isinstance(err, HeldOutError | store.StoreError) else
                  f"{Path(case_dir).name}: failed ({type(err).__name__}: {err})")
            failed += 1
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", default=_sandbox.DEFAULT_ENV_FILE)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("put", help="upload approved held-out cases and delete the local copies (quality owner only)")
    p.add_argument("case_dirs", nargs="+", help="case folders")
    sub.add_parser("list", help="case IDs and digests of the current held-out version")
    sub.add_parser("budget", help="points left for the current held-out version")
    sub.add_parser("upload-pending", help="send held-out run results whose upload failed")
    p = sub.add_parser("refresh", help="move the current version's cases to train and start the next version "
                                       "(quality owner only; a dry run without --yes)")
    p.add_argument("--yes", action="store_true", help="fetch, copy and rewrite split.yaml; without it, only the plan")
    p.add_argument("--reason", help="the moves' reason (default: held-out v<N> refreshed)")
    sub.add_parser("names", help="write the held-out names and entity IDs for the optimizer's name guard (#1079 G3; "
                                 "0 points)")
    args = parser.parse_args(argv)
    _sandbox.prepare(args.env_file, require_user=False, require_backend=False)  # before any app import
    # A missing manifest is the normal answer before a first put; the S3 helpers would log it as an error.
    logging.getLogger("app.services.s3").setLevel(logging.CRITICAL)
    try:
        code = asyncio.run(_cmd(args))
    except HeldOutError as err:
        print(err, file=sys.stderr)
        code = 2
    raise SystemExit(code)


if __name__ == "__main__":
    main()
