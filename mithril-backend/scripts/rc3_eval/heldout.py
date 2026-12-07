"""The RC3 eval's held-out cases in sandbox S3, their points budget, and held-out run results (#1076 H2-H5, S12, S13;
#1086 S8, S9).

    python -m scripts.rc3_eval.heldout put <case_dir>...
    python -m scripts.rc3_eval.heldout list
    python -m scripts.rc3_eval.heldout budget
    python -m scripts.rc3_eval.heldout upload-pending

Held-out cases live under ``rc3-eval/held-out/v<N>/<case_id>/`` in the sandbox bucket, ``N`` being ``split.yaml``'s
``held_out_version``. Each has the case folder's files and a manifest holding its case digest (the shared store's
format, ``store.py``).

- ``put`` (the quality owner only) uploads an approved case whose series is held-out in ``split.yaml`` and whose
  coverage is recorded there, downloads it back, compares the case digest, and only then deletes the local folder. It
  refuses a case git tracks: deleting the folder would leave it in the history.
- ``list`` prints the case IDs and digests of the current version. It reads manifests only, not the cases.
- ``load(tmpdir)`` downloads the current version into ``tmpdir`` and loads the cases. Only ``run.py --held-out`` calls
  it, after charging the budget; a unit test fails if any other module under ``scripts/`` imports this one (H5).
- ``budget`` prints the points left. Every held-out use costs points from ``held_out_uses.jsonl`` (S13): a set-level
  decision 1, an optimizer promotion 2, a look at per-case results 3, out of 10 per version.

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
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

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
    if kind not in COSTS:
        raise HeldOutError(f"unknown use {kind!r}; one of {', '.join(COSTS)}")
    if not reason.strip():
        raise HeldOutError("a held-out use needs a reason")
    path = Path(path or USES_PATH)
    left = points_left(read_uses(path), version)
    cost = COSTS[kind]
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
