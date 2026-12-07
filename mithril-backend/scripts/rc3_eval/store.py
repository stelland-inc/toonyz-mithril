"""The RC3 eval's shared store: run folders in the sandbox bucket under ``rc3-eval/runs/`` (#1086 S1-S3, S7, S9).

    python -m scripts.rc3_eval.store push <run ID or dir>... | --pending | --all-local
    python -m scripts.rc3_eval.store pull <run ID>...
    python -m scripts.rc3_eval.store list [--local] [--remote]
    python -m scripts.rc3_eval.store migrate-projects [--yes]
    python -m scripts.rc3_eval.store push-private <case ID>... [--replace]
    python -m scripts.rc3_eval.store pull-private [<case ID>...]
    python -m scripts.rc3_eval.store status

A run folder is uploaded file by file, and ``manifest.json`` (every file's SHA-256 and size, who pushed it and when) is
written last: a run without a manifest is incomplete, ``pull`` refuses it and ``list`` shows it as such. Uploads never
overwrite, except ``rejudge.json``, which ``rejudge.py`` replaces. A pull goes into a hidden partial folder, checks
every digest and only then becomes ``.rc3_eval/runs/<run ID>/``. A pulled folder is a cache.

``push --pending`` sends every run whose upload failed (the ``NOT_UPLOADED`` marker, S9). ``push --all-local`` is the
one-time upload of the runs made before the store existed; their IDs keep their names.

``migrate-projects`` is the one-time move of ``.rc3_eval/projects.json`` onto the projects (S4, P5): each project
listed there gets ``rc3EvalCase`` and its ``rc3Eval`` priming state, after which the file is no longer read.

Private cases (S6, C1) have one shared copy under ``rc3-eval/private/<case ID>/``, moved only by these commands: a
run downloads nothing. ``push-private`` uploads ``eval/data/rc3-private/<case ID>/`` with its case digest in the
manifest, and refuses when the store holds another version of the case unless ``--replace``. ``pull-private`` fetches
into ``eval/data/rc3-private/`` and checks the case digest; a local case that differs is left alone and reported.
``status`` says, per private case, ``local only``, ``remote only``, ``same`` or ``differs``. Committed cases
(``eval/data/rc3/``) stay in git and are refused.

Held-out runs never come here (S8): their results live under the held-out prefix, which only ``heldout.py`` names.

The functions take the sandbox as already prepared (``scripts._sandbox.prepare``); importing this module calls no S3
and loads no ``app`` module.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from scripts import _sandbox
from scripts._sandbox import BACKEND_ROOT
from scripts.rc3_eval.ids import RUN_ID

RUNS = "rc3-eval/runs/"
PRIVATE = "rc3-eval/private/"

STATE_DIR = BACKEND_ROOT / ".rc3_eval"
RUNS_DIR = STATE_DIR / "runs"
PROJECTS_FILE = STATE_DIR / "projects.json"  # read by migrate-projects only (#1086 P5)
# ``case.CASE_ROOTS``, named here so that importing this module loads no ``app`` module.
PUBLIC_CASES = _sandbox.REPO_ROOT / "eval" / "data" / "rc3"
PRIVATE_CASES = _sandbox.REPO_ROOT / "eval" / "data" / "rc3-private"
CASE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")  # a case ID becomes an S3 key and a folder name

MANIFEST = "manifest.json"
REJUDGE = "rejudge.json"
NOT_UPLOADED = "NOT_UPLOADED"
# Local-only files: never uploaded, never in a manifest.
LOCAL_ONLY = {MANIFEST, NOT_UPLOADED}
# Files a push may replace on a run that is already remote (S2).
REPLACEABLE = {REJUDGE}

CONCURRENCY = 8


class StoreError(RuntimeError):
    """A push or pull that was refused or failed; the message says why, for one line of output."""


class StoreConflictError(StoreError):
    """The remote copy of a run differs from the local one in files a push may not replace."""

    def __init__(self, run_id: str, files: list[str]):
        self.run_id, self.files = run_id, files
        super().__init__(f"{run_id}: remote copy differs in {', '.join(files)}; not overwritten")


class RunIncompleteError(StoreError):
    """The remote run has no manifest: never pushed, or its push was interrupted."""


@dataclass(frozen=True)
class RunEntry:
    run_id: str
    local: bool
    remote: str | None  # "complete", "incomplete" or None
    size: int  # bytes: the remote copy's when there is one, otherwise the local folder's


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def git_user() -> str:
    try:
        out = subprocess.run(["git", "config", "user.name"], cwd=_sandbox.REPO_ROOT, capture_output=True, text=True,
                             timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return out.stdout.strip() or "unknown"


def check_run_id(run_id: str) -> str:
    """The ID itself, or ``StoreError``: an ID becomes an S3 key and a folder name, so nothing else gets through."""
    if not RUN_ID.fullmatch(run_id):
        raise StoreError(f"{run_id!r} is not a run ID (e.g. 20261207T101500Z-3fa2)")
    if "heldout" in run_id:
        raise StoreError(f"{run_id}: held-out runs are never stored here (#1086 S8)")
    return run_id


def check_case_id(case_id: str) -> str:
    if not CASE_ID.fullmatch(case_id):
        raise StoreError(f"{case_id!r} is not a case ID")
    return case_id


def _safe_relpath(rel: str) -> str:
    path = PurePosixPath(rel)
    if path.is_absolute() or not path.parts or any(part in ("", ".", "..") for part in path.parts):
        raise StoreError(f"unsafe path in manifest: {rel!r}")
    return rel


def _files(run_dir: Path) -> dict[str, Path]:
    found = {}
    for path in sorted(run_dir.rglob("*")):
        if path.is_file():
            rel = path.relative_to(run_dir).as_posix()
            if rel not in LOCAL_ONLY:
                found[rel] = path
    return found


def manifest(run_dir: Path, *, by: str | None = None, at: str | None = None) -> dict[str, Any]:
    """``{files: {relpath: {sha256, size}}, by, at}`` for every file in ``run_dir`` but the local-only ones (S2)."""
    files = {}
    for rel, path in _files(run_dir).items():
        data = path.read_bytes()
        files[rel] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    return {
        "files": files,
        "by": by if by is not None else git_user(),
        "at": at or datetime.now(UTC).isoformat(timespec="seconds"),
    }


def differing(local: dict[str, Any], remote: dict[str, Any]) -> list[str]:
    """Files present in only one manifest or with another digest. Pure."""
    a, b = local.get("files") or {}, remote.get("files") or {}
    return sorted(rel for rel in set(a) | set(b) if (a.get(rel) or {}).get("sha256") != (b.get(rel) or {}).get("sha256"))


def _error_code(err: Exception) -> str:
    return str(getattr(err, "response", {}).get("Error", {}).get("Code", ""))


def _is_missing(err: Exception) -> bool:
    return _error_code(err) in ("NoSuchKey", "404", "NotFound")


def _is_denied(err: Exception) -> bool:
    return _error_code(err) in ("AccessDenied", "403", "Forbidden")


async def _all_or_cancel(coros: list[Any]) -> None:
    """Run ``coros`` together; if one fails, cancel the rest and wait for them before re-raising.

    ``asyncio.gather`` alone leaves the others running after the first failure, so a download could still write into
    a folder the caller has just deleted (#1086 T3: a failed pull leaves nothing).
    """
    tasks = [asyncio.ensure_future(coro) for coro in coros]
    try:
        await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


async def remote_manifest(prefix: str) -> dict[str, Any] | None:
    """The manifest under ``prefix`` (ending in ``/``), or ``None`` when there is none."""
    from botocore.exceptions import ClientError

    from app.services import s3

    try:
        return json.loads(await s3.download_text_object(prefix + MANIFEST))
    except ClientError as err:
        if _is_missing(err):
            return None
        if _is_denied(err):
            # Without s3:ListBucket, S3 answers a missing key with AccessDenied, so "not pushed yet" can't be told
            # from "not allowed" (#1086 Q8).
            raise StoreError(
                f"{prefix}: access denied reading {MANIFEST}; the sandbox IAM user needs s3:GetObject and "
                "s3:ListBucket on rc3-eval/ (#1086 Q8)"
            ) from err
        raise


async def _upload_files(prefix: str, run_dir: Path, rels: list[str]) -> None:
    from app.services import s3

    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(rel: str) -> None:
        async with gate:
            await s3.upload_binary_object(prefix + rel, (run_dir / rel).read_bytes())

    await _all_or_cancel([one(rel) for rel in rels])


async def push_dir(prefix: str, local_dir: Path, *, replaceable: set[str] = REPLACEABLE,
                   extra: dict[str, Any] | None = None, replace_all: bool = False) -> str:
    """Upload ``local_dir`` under ``prefix`` with the manifest last; what happened, in a few words.

    Shared by runs and private cases (and ``heldout.upload_run``). If the prefix already has a manifest, only files in
    ``replaceable`` may differ, and only they are uploaded; any other difference raises ``StoreConflictError``.
    ``replace_all`` lets every file differ (``push-private --replace``): a file gone from ``local_dir`` drops out of
    the new manifest, so no pull fetches it again.
    """
    local = manifest(local_dir)
    if extra:
        local.update(extra)
    remote = await remote_manifest(prefix)
    if remote is None:
        rels = sorted(local["files"])
        outcome = f"pushed {len(rels)} files"
    else:
        changed = differing(local, remote)
        locked = [rel for rel in changed if rel not in replaceable or rel not in local["files"]]
        if locked and not replace_all:
            raise StoreConflictError(prefix.rstrip("/").rsplit("/", 1)[-1], locked)
        if not changed and all(remote.get(k) == v for k, v in (extra or {}).items()):
            return "already up to date"
        rels = [rel for rel in changed if rel in local["files"]]
        outcome = f"replaced {', '.join(changed)}"
    await _upload_files(prefix, local_dir, rels)
    from app.services import s3

    await s3.upload_text_object(prefix + MANIFEST, json.dumps(local, ensure_ascii=False, indent=2) + "\n",
                                content_type="application/json")
    return outcome


async def push_run(run_dir: Path) -> str:
    """Push one run folder to ``rc3-eval/runs/<folder name>/`` and clear its ``NOT_UPLOADED`` marker (S2, S9)."""
    run_dir = Path(run_dir)
    run_id = check_run_id(run_dir.name)
    if not (run_dir / "results.json").is_file():
        raise StoreError(f"{run_id}: no results.json in {run_dir}")
    outcome = await push_dir(RUNS + run_id + "/", run_dir)
    (run_dir / NOT_UPLOADED).unlink(missing_ok=True)
    return outcome


def mark_not_uploaded(run_dir: Path, err: BaseException) -> str:
    """Write the S9 marker and return the line to print."""
    reason = str(err) or type(err).__name__
    payload = {"error": f"{type(err).__name__}: {reason}", "at": datetime.now(UTC).isoformat(timespec="seconds")}
    (Path(run_dir) / NOT_UPLOADED).write_text(json.dumps(payload) + "\n", encoding="utf-8")
    return f"not uploaded: {reason}; push later with store.py push {Path(run_dir).name}"


async def push_or_mark(run_dir: Path) -> str:
    """Push a run that just finished; on any failure write the marker instead of raising (S9, T4).

    Returns the line to print. A run that finished locally stays a finished run: callers keep their exit code.
    """
    # As in the CLI: the S3 helpers log the expected manifest miss of a first push as an error, and any real failure is
    # in the returned line anyway.
    s3_log = logging.getLogger("app.services.s3")
    level = s3_log.level
    s3_log.setLevel(logging.CRITICAL)
    try:
        return f"uploaded {Path(run_dir).name}: {await push_run(run_dir)}"
    except Exception as err:  # noqa: BLE001 - offline, no credentials, a refusal: all are reported and marked
        return mark_not_uploaded(run_dir, err)
    finally:
        s3_log.setLevel(level)


async def pull_dir(prefix: str, target: Path, *, name: str,
                   check: Callable[[Path, dict[str, Any]], None] | None = None) -> dict[str, Any]:
    """Fetch everything the manifest under ``prefix`` lists into ``target``, all or nothing; the manifest (T3).

    ``check(folder, manifest)`` runs on the complete download before it becomes ``target``; raising refuses it."""
    from app.services import s3

    found = await remote_manifest(prefix)
    if found is None:
        raise RunIncompleteError(f"{name}: no manifest in the store (not pushed, or its push was interrupted)")
    files = found.get("files") or {}
    partial = target.parent / f".{target.name}.partial"
    shutil.rmtree(partial, ignore_errors=True)
    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(rel: str, want: dict[str, Any]) -> None:
        _safe_relpath(rel)
        async with gate:
            data = await s3.download_binary_object(prefix + rel)
        if hashlib.sha256(data).hexdigest() != want.get("sha256") or len(data) != want.get("size"):
            raise StoreError(f"{name}: {rel} does not match its manifest digest")
        path = partial / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    try:
        partial.mkdir(parents=True)
        await _all_or_cancel([one(rel, want) for rel, want in sorted(files.items())])
        if check is not None:
            check(partial, found)
        (partial / MANIFEST).write_text(json.dumps(found, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        partial.rename(target)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return found


async def pull_run(run_id: str, runs_dir: Path = RUNS_DIR) -> Path:
    """Fetch ``rc3-eval/runs/<run_id>/`` into ``runs_dir/<run_id>/``; refuses an incomplete run (T3)."""
    check_run_id(run_id)
    target = Path(runs_dir) / run_id
    if target.exists():
        raise StoreError(f"{run_id}: already in {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    await pull_dir(RUNS + run_id + "/", target, name=run_id)
    return target


async def resolve_run(arg: str | Path, runs_dir: Path = RUNS_DIR) -> Path:
    """A run named by path or by ID (S3): an existing folder as it is, then the local cache, then a pull."""
    path = Path(arg)
    if path.is_dir():
        return path
    cached = Path(runs_dir) / str(arg)
    if cached.is_dir():
        return cached
    return await pull_run(str(arg), runs_dir)


def resolve_run_sync(arg: str | Path, runs_dir: Path = RUNS_DIR) -> Path:
    """``resolve_run`` for code with no event loop of its own."""
    return asyncio.run(resolve_run(arg, runs_dir))


def resolve_runs_cli(args: list[str], env_file: str | None = None, runs_dir: Path = RUNS_DIR) -> list[str]:
    """A reader's run arguments as folder paths, for a CLI to call first thing (R1).

    Folders and cached IDs cost nothing. Only when some ID has to be pulled is the sandbox prepared (the guard runs
    before any ``app`` import), so a reader that works on local folders still needs no sandbox env. Any ID that can't
    be resolved ends the program with one line per ID.
    """
    def local(arg: str) -> Path | None:
        if Path(arg).is_dir():
            return Path(arg)
        return Path(runs_dir) / arg if (Path(runs_dir) / arg).is_dir() else None

    found = {arg: local(arg) for arg in args}
    missing = [arg for arg, path in found.items() if path is None]
    if missing:
        _sandbox.prepare(env_file or _sandbox.DEFAULT_ENV_FILE, require_user=False, require_backend=False)
        errors = []
        for arg in missing:
            try:
                found[arg] = asyncio.run(pull_run(arg, runs_dir))
                _say(f"{arg}: pulled from the shared store")
            except Exception as err:  # noqa: BLE001 - one line per ID
                errors.append(str(err) if isinstance(err, StoreError) else f"{arg}: {type(err).__name__}: {err}")
        if errors:
            raise SystemExit("\n".join(errors))
    return [str(found[arg]) for arg in args]


def local_runs(runs_dir: Path = RUNS_DIR) -> list[Path]:
    """Run folders on disk, oldest first; partial pulls and anything that isn't a run ID are left out."""
    if not Path(runs_dir).is_dir():
        return []
    return sorted(p for p in Path(runs_dir).iterdir() if p.is_dir() and RUN_ID.fullmatch(p.name))


def _dir_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


async def remote_run_ids() -> list[str]:
    """IDs under ``rc3-eval/runs/``, oldest first (needs ``s3:ListBucket``, Q8)."""
    from app.services import s3

    prefixes, _ = await s3.list_prefixes(RUNS)
    return sorted(p[len(RUNS):].rstrip("/") for p in prefixes)


async def _remote_state(run_id: str) -> tuple[str, int]:
    from app.services import s3

    found = await remote_manifest(RUNS + run_id + "/")
    if found is not None:
        return "complete", sum(int(f.get("size") or 0) for f in (found.get("files") or {}).values())
    _, objects = await s3.list_prefixes(RUNS + run_id + "/", delimiter="")
    return "incomplete", sum(size for _, size in objects)


async def list_runs(runs_dir: Path = RUNS_DIR, *, remote: bool = True) -> list[RunEntry]:
    """Every run known here or in the store, oldest first, with where it is and its size (S7)."""
    local = {p.name: p for p in local_runs(runs_dir)}
    states: dict[str, tuple[str, int]] = {}
    if remote:
        ids = await remote_run_ids()
        gate = asyncio.Semaphore(CONCURRENCY)

        async def one(run_id: str) -> None:
            async with gate:
                states[run_id] = await _remote_state(run_id)

        await asyncio.gather(*(one(run_id) for run_id in ids))
    entries = []
    for run_id in sorted(set(local) | set(states)):
        state, size = states.get(run_id, (None, 0))
        if state is None:
            size = _dir_size(local[run_id])
        entries.append(RunEntry(run_id, run_id in local, state, size))
    return entries


# --- private cases (S6, C1) ------------------------------------------------------------------------------------------


def _case_digest(directory: Path) -> str:
    # case.py loads app modules: only after the sandbox is prepared.
    from scripts.rc3_eval.case import case_digest

    return case_digest(directory)


def _roots(private_dir: Path | None, public_dir: Path | None) -> tuple[Path, Path]:
    """The case roots, read when called (tests point them elsewhere)."""
    return Path(private_dir or PRIVATE_CASES), Path(public_dir or PUBLIC_CASES)


def _private_case(case_id: str, private_dir: Path, public_dir: Path) -> Path:
    check_case_id(case_id)
    if (Path(public_dir) / case_id).is_dir():
        raise StoreError(f"{case_id}: a committed case (in {public_dir}); committed cases stay in git")
    local = Path(private_dir) / case_id
    if not (local / "case.yaml").is_file():
        raise StoreError(f"{case_id}: no private case at {local}")
    return local


async def push_private(case_id: str, *, replace: bool = False, private_dir: Path | None = None,
                       public_dir: Path | None = None) -> str:
    """Upload one private case with its case digest in the manifest (S6). Another version in the store is refused,
    with both digests, unless ``replace``."""
    local = _private_case(case_id, *_roots(private_dir, public_dir))
    digest = _case_digest(local)
    prefix = PRIVATE + case_id + "/"
    remote = await remote_manifest(prefix)
    theirs = (remote or {}).get("case_digest")
    if remote is not None and theirs != digest and not replace:
        raise StoreError(f"{case_id}: the store has another version (store {theirs}, here {digest}); "
                         "pull-private it or pass --replace")
    try:
        outcome = await push_dir(prefix, local, replaceable=set(), extra={"case_digest": digest},
                                 replace_all=replace)
    except StoreConflictError as err:  # same case digest, other files in the folder differ
        raise StoreError(f"{case_id}: same case digest, but the store differs in {', '.join(err.files)}; "
                         "pass --replace to overwrite") from None
    return f"{outcome} (case digest {digest[:12]})"


async def remote_private_ids() -> list[str]:
    """Case IDs under ``rc3-eval/private/`` (needs ``s3:ListBucket``, Q8)."""
    from app.services import s3

    prefixes, _ = await s3.list_prefixes(PRIVATE)
    return sorted(p[len(PRIVATE):].rstrip("/") for p in prefixes)


async def pull_private(case_id: str, *, private_dir: Path | None = None, public_dir: Path | None = None) -> str:
    """Fetch one private case into ``private_dir`` (S6). The fetched folder's case digest must equal the manifest's
    (C1). A local copy is never overwritten: the same one is reported as such, a different one raises."""
    private_dir, public_dir = _roots(private_dir, public_dir)
    check_case_id(case_id)
    if (Path(public_dir) / case_id).is_dir():
        raise StoreError(f"{case_id}: a committed case has this ID (in {public_dir}); not pulled")
    prefix = PRIVATE + case_id + "/"
    target = Path(private_dir) / case_id
    if target.exists():
        remote = await remote_manifest(prefix)
        if remote is None:
            raise StoreError(f"{case_id}: not in the store")
        mine = _case_digest(target)
        if remote.get("case_digest") == mine:
            return "same as the store; nothing to pull"
        raise StoreError(f"{case_id}: the local case differs from the store (here {mine}, store "
                         f"{remote.get('case_digest')}); left alone")

    def same_case(folder: Path, found: dict[str, Any]) -> None:
        got = _case_digest(folder)
        if got != found.get("case_digest"):
            raise StoreError(f"{case_id}: fetched case digest {got} is not the manifest's {found.get('case_digest')}")

    target.parent.mkdir(parents=True, exist_ok=True)
    found = await pull_dir(prefix, target, name=case_id, check=same_case)
    return f"pulled into {target} (case digest {str(found.get('case_digest'))[:12]})"


async def private_status(*, private_dir: Path | None = None) -> list[tuple[str, str]]:
    """``(case_id, local only | remote only | same | differs | remote incomplete)`` for every private case."""
    private_dir, _ = _roots(private_dir, None)
    local = {p.name: p for p in Path(private_dir).iterdir() if (p / "case.yaml").is_file()} \
        if Path(private_dir).is_dir() else {}
    remote = set(await remote_private_ids())
    out = []
    for case_id in sorted(set(local) | remote):
        if case_id not in remote:
            out.append((case_id, "local only"))
            continue
        found = await remote_manifest(PRIVATE + case_id + "/")
        if found is None:
            out.append((case_id, "remote incomplete"))
        elif case_id not in local:
            out.append((case_id, "remote only"))
        else:
            out.append((case_id, "same" if _case_digest(local[case_id]) == found.get("case_digest") else "differs"))
    return out


# --- CLI ---------------------------------------------------------------------------------------------------------


def _human(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def _local_dir(arg: str, runs_dir: Path) -> Path:
    path = Path(arg)
    if path.is_dir():
        return path
    if (Path(runs_dir) / arg).is_dir():
        return Path(runs_dir) / arg
    raise StoreError(f"{arg}: no such run folder here (looked in {runs_dir})")


async def cmd_push(args: argparse.Namespace, runs_dir: Path = RUNS_DIR) -> int:
    failed = 0
    if args.pending:
        dirs = [p for p in local_runs(runs_dir) if (p / NOT_UPLOADED).exists()]
        if not dirs:
            print("nothing pending")
    elif args.all_local:
        dirs = []
        for path in local_runs(runs_dir):
            if "heldout" in path.name:
                continue
            if await remote_manifest(RUNS + path.name + "/") is not None:
                print(f"{path.name}: already in the store")
            else:
                dirs.append(path)
    else:
        dirs = []
        for arg in args.runs:
            try:
                dirs.append(_local_dir(arg, runs_dir))
            except StoreError as err:
                print(err)
                failed += 1
    for path in dirs:
        try:
            print(f"{path.name}: {await push_run(path)}")
        except Exception as err:  # noqa: BLE001 - one line per run
            print(err if isinstance(err, StoreError) else f"{path.name}: failed ({type(err).__name__}: {err})")
            failed += 1
    return 1 if failed else 0


async def cmd_pull(args: argparse.Namespace, runs_dir: Path = RUNS_DIR) -> int:
    failed = 0
    for run_id in args.runs:
        try:
            target = await pull_run(run_id, runs_dir)
            print(f"{run_id}: pulled into {target}")
        except Exception as err:  # noqa: BLE001 - one line per run
            print(err if isinstance(err, StoreError) else f"{run_id}: failed ({type(err).__name__}: {err})")
            failed += 1
    return 1 if failed else 0


async def cmd_list(args: argparse.Namespace, runs_dir: Path = RUNS_DIR) -> int:
    entries = await list_runs(runs_dir, remote=not args.local or args.remote)
    if args.local and not args.remote:
        entries = [e for e in entries if e.local]
    elif args.remote and not args.local:
        entries = [e for e in entries if e.remote]
    for e in entries:
        where = ", ".join(filter(None, ["local" if e.local else "", e.remote and f"remote {e.remote}"]))
        print(f"{e.run_id:<32} {_human(e.size):>9}  {where}")
    if not entries:
        print("no runs")
    return 0


async def cmd_push_private(args: argparse.Namespace) -> int:
    failed = 0
    for case_id in args.cases:
        try:
            print(f"{case_id}: {await push_private(case_id, replace=args.replace)}")
        except Exception as err:  # noqa: BLE001 - one line per case
            print(err if isinstance(err, StoreError) else f"{case_id}: failed ({type(err).__name__}: {err})")
            failed += 1
    return 1 if failed else 0


async def cmd_pull_private(args: argparse.Namespace) -> int:
    failed = 0
    ids = args.cases or await remote_private_ids()
    if not ids:
        print("no private cases in the store")
    for case_id in ids:
        try:
            print(f"{case_id}: {await pull_private(case_id)}")
        except Exception as err:  # noqa: BLE001 - one line per case
            print(err if isinstance(err, StoreError) else f"{case_id}: failed ({type(err).__name__}: {err})")
            failed += 1
    return 1 if failed else 0


async def cmd_status(args: argparse.Namespace) -> int:
    rows = await private_status()
    for case_id, state in rows:
        print(f"{case_id:<32} {state}")
    if not rows:
        print("no private cases here or in the store")
    return 0


# --- projects.json onto the projects (S4, P5) -------------------------------------------------------------------------


async def migrate_projects(db: Any, user_id: str, path: Path = PROJECTS_FILE, *,
                           write: bool = False) -> list[tuple[str, str, str]]:
    """``(case_id, project_id, status)`` for each entry of ``projects.json``: ``written`` (``would write`` without
    ``write``), ``already set``, ``missing`` or ``not ours``. Writes ``rc3EvalCase`` and ``rc3Eval`` only on a project
    that exists, is owned by the eval user and has no ``rc3EvalCase``, and only when no other project is already the
    case's (that one would make the lookup ambiguous)."""
    from scripts.rc3_eval.sandbox_client import CASE_FIELD, EVAL_FIELD, find_project

    entries = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for case_id, entry in sorted(entries.items()):
        project_id = (entry or {}).get("project_id") or ""
        snapshot = await db.collection("projects").document(project_id).get() if project_id else None
        data = snapshot.to_dict() if snapshot is not None and snapshot.exists else None
        if data is None:
            status = "missing"
        elif data.get("ownerId") != user_id:
            status = "not ours"
        elif data.get(CASE_FIELD):
            status = "already set" + ("" if data[CASE_FIELD] == case_id else f" (as {data[CASE_FIELD]})")
        elif (other := await find_project(db, user_id, case_id)) is not None:
            status = f"already set (on {other})"
        else:
            state = {k: entry[k] for k in ("priming", "contract_digest") if entry.get(k)}
            if write:
                await db.collection("projects").document(project_id).update({CASE_FIELD: case_id, EVAL_FIELD: state})
            status = "written" if write else "would write"
        out.append((case_id, project_id, status))
    return out


async def cmd_migrate_projects(args: argparse.Namespace, user_id: str, path: Path = PROJECTS_FILE) -> int:
    from app.services.firestore import get_db

    if not path.is_file():
        print(f"{path}: not found; nothing to migrate")
        return 1
    for case_id, project_id, status in await migrate_projects(get_db(), user_id, path, write=args.yes):
        print(f"{case_id}: {project_id or '(no project ID)'} {status}")
    if not args.yes:
        print("dry run; pass --yes to write")
    return 0


def _needs_remote(args: argparse.Namespace) -> bool:
    return not (args.command == "list" and args.local and not args.remote)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", default=_sandbox.DEFAULT_ENV_FILE)
    sub = parser.add_subparsers(dest="command", required=True)

    push = sub.add_parser("push", help="upload run folders")
    push.add_argument("runs", nargs="*", help="run IDs or run folders")
    push.add_argument("--pending", action="store_true", help="every run whose upload failed (NOT_UPLOADED)")
    push.add_argument("--all-local", action="store_true", help="every local run the store doesn't have yet")

    pull = sub.add_parser("pull", help="fetch runs into .rc3_eval/runs/")
    pull.add_argument("runs", nargs="+", help="run IDs")

    lst = sub.add_parser("list", help="runs here and in the store, with sizes")
    lst.add_argument("--local", action="store_true", help="only runs on this machine")
    lst.add_argument("--remote", action="store_true", help="only runs in the store")

    migrate = sub.add_parser("migrate-projects", help="move .rc3_eval/projects.json onto the sandbox projects (once)")
    migrate.add_argument("--yes", action="store_true", help="write; without it, only print what would be written")

    push_private_ = sub.add_parser("push-private", help="upload private cases from eval/data/rc3-private/")
    push_private_.add_argument("cases", nargs="+", help="case IDs")
    push_private_.add_argument("--replace", action="store_true", help="overwrite another version in the store")

    pull_private_ = sub.add_parser("pull-private", help="fetch private cases into eval/data/rc3-private/")
    pull_private_.add_argument("cases", nargs="*", help="case IDs (default: every one in the store)")

    sub.add_parser("status", help="private cases here and in the store")

    args = parser.parse_args(argv)
    if args.command == "push" and sum(map(bool, (args.runs, args.pending, args.all_local))) != 1:
        parser.error("push takes run IDs, --pending or --all-local (one of them)")
    if args.command == "migrate-projects":
        sandbox = _sandbox.prepare(args.env_file, require_backend=False)  # needs the eval user; before any app import
        raise SystemExit(asyncio.run(cmd_migrate_projects(args, sandbox.user_id)))
    if _needs_remote(args):
        _sandbox.prepare(args.env_file, require_user=False, require_backend=False)  # before any app import
        # A missing manifest is the normal answer for a run not pushed yet, but the S3 helpers log every miss as an
        # error. This command prints its own line per run, so their logging would only repeat it.
        logging.getLogger("app.services.s3").setLevel(logging.CRITICAL)
    command = {"push": cmd_push, "pull": cmd_pull, "list": cmd_list, "push-private": cmd_push_private,
               "pull-private": cmd_pull_private, "status": cmd_status}[args.command]
    raise SystemExit(asyncio.run(command(args)))


if __name__ == "__main__":
    main()
