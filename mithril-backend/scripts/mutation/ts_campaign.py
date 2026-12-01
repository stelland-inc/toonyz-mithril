"""One TypeScript mutation campaign (X-E stage 2), with the same guarantees as the Python engine (``campaign.py``).

It replaces the one-off scripts that changed files **in place** in a live worktree (for example R-1's
``r1_mutation_guarded.py``) with the safe copy method:

1. **Validate** before anything runs: the copies' folder outside every checkout, the evidence folder git-ignored or
   outside, a shared-class campaign at most 2 vitest workers (TH-1). Record the state of every worktree to check.
2. **Lock** with the shared lock tool, in the stage-1 classes (``campaign.lock_class``): a phase-end campaign is
   exclusive (intent lock, quiet wait without ``heavy-test.lock``, then the lock, then a recheck); every other one is
   shared. The whole wait is bounded.
3. **Copy:** ``git archive <commit> -- <paths>``, checked file by file (archive hashes, then git blob ids) by
   ``sandbox.make_copy``. A copy that is not exactly the commit is refused.
4. **Packages:** the copy gets its own ``node_modules`` folder holding one symlink per entry of a source
   ``node_modules`` (by default the checkout's), except ``.vite``, ``.vitest``, ``.cache`` and a nested
   ``node_modules`` (the known self-link). Vitest's own cache is therefore created inside the copy, never in the
   source. The source's installed versions must equal the copy's ``package-lock.json`` (an entry may be missing only
   when the lock marks it optional). The source's top-level entries and its ``.vite`` folder are snapshotted before
   and after: a change makes the campaign ``unverified``.
5. **Mutants are declared** in the target (``ts_target.py``), each an exact text replacement. Every ``old`` text
   must occur in the commit exactly once (or exactly the declared ``occurrence``), or the campaign stops before the
   first mutant.
6. **Baseline:** the unmutated copy must pass its tests (exit 0) within a third of the guard timeout.
7. For **every mutant:** write it into the copy, run vitest under the guard (``guard.run_guarded``: own process
   group, memory cap, timeout, launcher backstops), write the original bytes back, check their SHA-256, and check
   that the run left the copy as it was. Outcomes:
   - exit 1 with a ``FAIL`` line in the output: killed by the tests;
   - exit 0: survived (**never** called equivalent; every survivor is ``unclassified``);
   - a guard termination: killed, with its reason;
   - anything else (exit 1 without a ``FAIL`` line, another code, a signal): an infrastructure result, run once
     more; a second one stops the campaign. Nothing is cached.
8. **At the end:** the full copy manifest, the source ``node_modules`` snapshot and every checked worktree must be
   unchanged, or the result is ``unverified`` (exit 4, not usable as evidence). The evidence uses the stage-1 schema
   ``mithril-mutation-evidence/v1`` with ``engine: typescript``, so D3's ``mutation`` step reads it.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import EVIDENCE_SCHEMA, TOOL_VERSION
from .campaign import (CampaignError, InfrastructureError, _git_toplevel, _inside, _is_ignored, _lock_when_quiet,
                       _summary_line, _tail, lock_class)
from .envprofile import PROFILE, hermetic_env
from .evidence import tool_record, write_evidence
from .guard import backstops, group_pids, kill_all_active, run_guarded
from .machine import DEFAULT_LOCK, QuietConfig, load_1min
from .sandbox import (CopyError, digest, git_worktrees, make_copy, manifest, manifest_diff, resolve_commit,
                      same_state, sha256_bytes, sha256_file, worktree_state)
from .ts_target import TsTarget

from scripts.phase_gate.lock import SHARED_MAX_PROCESSES, SHARED_MEM_CAP_MB  # noqa: E402

ENGINE = "typescript"
OPERATOR_SET_TS = "declared-text-v1"  # mutants are declared in the target, never generated
MAX_WORKERS_EXCLUSIVE = 4  # testing policy D
FARM_EXCLUDE = frozenset({".vite", ".vitest", ".cache", "node_modules"})
CACHE_PREFIX = "node_modules/"  # the copy's own package links and vitest's cache: not part of the commit
DEEP_PATHS = ("src", "mithril-backend/scripts")
BASELINE_SHARE = 1 / 3
FAIL_LINE = re.compile(r"^\s*(FAIL|×|✗)\s+\S", re.MULTILINE)
# A file that failed to load (syntax, transform or import error): vitest prints ``FAIL <file> [ <file> ]``.
FILE_FAIL = re.compile(r"^\s*FAIL\s+(\S+)\s+\[\s*\1\s*\]", re.MULTILINE)
TESTS_TOTAL = re.compile(r"^\s*Tests\s+(.*?)\((\d+)\)\s*$", re.MULTILINE)
TESTS_LINE = re.compile(r"^\s*Tests\s+.*$", re.MULTILINE)
FILES_LINE = re.compile(r"^\s*Test Files\s+.*$", re.MULTILINE)


@dataclass
class TsOptions:
    repo: Path
    commit: str
    target: TsTarget
    out_dir: Path
    work_dir: Path
    node_modules: Path | None = None  # default: <repo>/node_modules
    node: str | None = None  # default: the ``node`` on PATH
    phase_end: bool = False
    worktree_checks: tuple[Path, ...] = ()
    lock_path: Path | None = DEFAULT_LOCK  # None only in the tool's own tests; the evidence says so
    quiet: QuietConfig | None = field(default_factory=QuietConfig)
    max_wait_s: float | None = None
    keep_copies: bool = False
    argv: tuple[str, ...] = ()
    log: Callable[[str], None] = print
    base_env: dict[str, str] | None = None
    python: str = sys.executable  # runs the guard's launcher


def tests_total(output: str) -> tuple[int | None, bool]:
    """(the total in vitest's ``Tests … (N)`` line, whether that line names a failed test)."""
    m = TESTS_TOTAL.search(output)
    if not m:
        return None, False
    return int(m.group(2)), "failed" in m.group(1)


def classify_ts(code: int | None, reason: str | None, output: str,
                baseline_tests: int | None = None) -> tuple[str, str]:
    """(outcome, by) of one finished vitest run.

    A kill is "collection" (stage 1's name: the mutant broke loading, not a test) when vitest reports a test file
    that failed to load (``FAIL <file> [ <file> ]``), when its ``Tests`` line names no failed test, or when fewer
    tests ran than in the baseline (review XE-stage2 M-1). Only the rest are kills by the tests."""
    if reason:
        return "killed", f"guard:{reason}"
    if code == 0:
        return "survived", "tests"
    if code == 1 and FAIL_LINE.search(output):
        total, failed = tests_total(output)
        if FILE_FAIL.search(output) or not failed or (
                baseline_tests is not None and (total is None or total < baseline_tests)):
            return "killed", "collection"
        return "killed", "tests"
    if code == 1:
        return "infrastructure", "exit 1 without a FAIL line (vitest did not report a failing test)"
    return "infrastructure", f"exit {code}"


def _first_fail(output: str) -> str | None:
    m = FAIL_LINE.search(output)
    if not m:
        return None
    line = output[m.start():].splitlines()[0].strip()
    return line[:300]


def _counts_line(output: str) -> list[str]:
    return [m.group(0).strip() for rx in (FILES_LINE, TESTS_LINE) for m in [rx.search(output)] if m]


def _snapshot(root: Path, exclude: frozenset[str] = frozenset()) -> dict[str, tuple[int, int]]:
    """(size, mtime) of every file and link of the copy except the package links, vitest's cache and ``exclude`` (the
    mutated files, which are checked by SHA-256 after every run instead)."""
    root = Path(root)
    out: dict[str, tuple[int, int]] = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = os.path.relpath(dirpath, root)
        if rel_dir == "node_modules" or rel_dir.startswith(CACHE_PREFIX):
            dirnames[:] = []
            continue
        for name in filenames + [d for d in dirnames if (Path(dirpath) / d).is_symlink()]:
            rel = name if rel_dir == "." else f"{rel_dir}/{name}"
            if rel == "node_modules" or rel in exclude:
                continue
            st = (Path(dirpath) / name).lstat()
            out[rel] = (st.st_size, st.st_mtime_ns)
    return out


def _source_snapshot(source: Path) -> dict:
    """The source ``node_modules``: every top-level entry (lstat) and everything under ``.vite``, ``.vitest`` and
    ``.cache``, which a vitest run started in the source would write."""
    top = {}
    for e in sorted(os.scandir(source), key=lambda e: e.name):
        st = e.stat(follow_symlinks=False)
        top[e.name] = (st.st_size, st.st_mtime_ns, e.is_symlink())
    caches = {}
    for name in (".vite", ".vitest", ".cache"):
        root = source / name
        if root.is_dir() and not root.is_symlink():
            for dirpath, _d, files in os.walk(root, followlinks=False):
                for f in files:
                    st = (Path(dirpath) / f).lstat()
                    caches[os.path.relpath(Path(dirpath) / f, source)] = (st.st_size, st.st_mtime_ns)
    return {"top": top, "caches": caches, "sha256": sha256_bytes(json.dumps([top, caches], sort_keys=True).encode())}


def check_lockfile(copy_root: Path, source: Path) -> dict:
    """The source's installed packages against the copy's ``package-lock.json``. Raises ``CampaignError`` on a version
    difference or a missing non-optional package."""
    lock_path = copy_root / "package-lock.json"
    installed_path = source / ".package-lock.json"
    rec = {"lockfile": None, "installed_lock": str(installed_path), "checked": 0, "missing_optional": 0}
    if not lock_path.is_file():  # review L-1: never skip the check
        raise CampaignError("the copy holds no package-lock.json: add it to the target's paths, so the installed "
                            "package versions can be checked against the commit")
    if not installed_path.is_file():
        raise CampaignError(f"{installed_path} is missing: the source node_modules was not installed by npm")
    lock = json.loads(lock_path.read_text(encoding="utf-8")).get("packages", {})
    have = json.loads(installed_path.read_text(encoding="utf-8")).get("packages", {})
    rec.update(lockfile=sha256_file(lock_path), installed_lock_sha256=sha256_file(installed_path))
    differs, missing = [], []
    for key, entry in lock.items():
        if not key.startswith("node_modules/"):
            continue
        rec["checked"] += 1
        got = have.get(key)
        if got is None:
            if entry.get("optional") is True:  # platform builds and the like: npm leaves them out
                rec["missing_optional"] += 1
            else:
                missing.append(key)
        elif got.get("version") != entry.get("version"):
            differs.append(f"{key}: lock {entry.get('version')}, installed {got.get('version')}")
    if differs or missing:
        raise CampaignError(f"the source node_modules does not match the commit's package-lock.json: "
                            f"{len(differs)} versions differ {differs[:5]}, {len(missing)} non-optional missing "
                            f"{missing[:5]}")
    return rec


def make_package_links(copy_root: Path, source: Path) -> dict:
    """``copy/node_modules``: a real folder with one symlink per source entry, except the caches and the nested
    ``node_modules`` self-link."""
    dest = copy_root / "node_modules"
    if dest.exists() or dest.is_symlink():
        raise CopyError("the commit holds a node_modules entry; the engine will not overwrite it")
    dest.mkdir()
    linked, skipped = 0, []
    for e in sorted(os.scandir(source), key=lambda e: e.name):
        if e.name in FARM_EXCLUDE:
            skipped.append(e.name)
            continue
        os.symlink(Path(e.path).resolve() if e.is_symlink() else Path(e.path), dest / e.name)
        linked += 1
    return {"source": str(source), "source_resolved": str(Path(source).resolve()), "linked": linked,
            "not_linked": skipped}


WORKER_FLAGS = ("--maxWorkers", "--max-workers")


def effective_runner_args(args: tuple[str, ...], cls: str) -> tuple[tuple[str, ...], int]:
    """The ``vitest run`` arguments with the worker limit in one checked form (review XE-stage2 M-2).

    Every form of the flag counts: ``--maxWorkers=N``, ``--maxWorkers N``, ``--max-workers=N``, ``--max-workers N``.
    The value must be a plain positive integer (a percentage is refused), and there may be one flag only. The limit
    is at most 4 in the exclusive class (testing policy D) and at most 2 in the shared class (TH-1). Without a flag,
    an exclusive campaign gets ``--maxWorkers=4``; a shared one is refused (it must say how many it uses)."""
    cap = SHARED_MAX_PROCESSES if cls == "shared" else MAX_WORKERS_EXCLUSIVE
    rest, values, i = [], [], 0
    while i < len(args):
        a = args[i]
        name, eq, value = a.partition("=")
        if name in WORKER_FLAGS:
            if not eq:
                if i + 1 >= len(args):
                    raise CampaignError(f"{a} has no value")
                value, i = args[i + 1], i + 1
            values.append(value)
        elif a.startswith(("--maxWorkers", "--max-workers", "--minWorkers", "--min-workers", "--poolOptions",
                           "--pool.")) or a in ("--no-file-parallelism",):
            raise CampaignError(f"runner argument {a!r} changes the worker pool; give the limit as --maxWorkers=N only")
        else:
            rest.append(a)
        i += 1
    if len(values) > 1:
        raise CampaignError(f"more than one worker limit in runner_args: {values}")
    if not values:
        if cls == "shared":
            raise CampaignError(f"a shared-class campaign runs vitest with at most {SHARED_MAX_PROCESSES} workers "
                                f"(TH-1): add --maxWorkers=1 or 2 to runner_args, or use --phase-end")
        values = [str(cap)]
    if not values[0].isdigit() or int(values[0]) < 1:
        raise CampaignError(f"the worker limit must be a positive whole number, not {values[0]!r}")
    n = int(values[0])
    if n > cap:
        raise CampaignError(f"at most {cap} vitest workers in a {cls}-class campaign "
                            f"({'TH-1' if cls == 'shared' else 'testing policy D'}), not {n}")
    return (*rest, f"--maxWorkers={n}"), n


def _validate(opts: TsOptions) -> None:
    t = opts.target
    effective_runner_args(t.runner_args, lock_class(opts))  # refuses before anything runs
    if lock_class(opts) == "shared" and t.guard.mem_cap_mb > SHARED_MEM_CAP_MB:
        raise CampaignError(f"a shared-class campaign may use at most {SHARED_MEM_CAP_MB} MB (TH-1)")
    if opts.quiet is not None and (opts.quiet.samples < 1 or opts.quiet.interval_s < 0 or opts.quiet.max_load <= 0):
        raise CampaignError("the quiet gate needs at least 1 sample, a non-negative interval and a positive load limit")
    roots = {p for p in [_git_toplevel(opts.repo), *[_git_toplevel(w) for w in opts.worktree_checks]] if p}
    every = set(roots)
    for root in roots:
        every |= set(git_worktrees(root))
    for root in sorted(every):
        if _inside(opts.work_dir, root):
            raise CampaignError(f"the copies' folder {opts.work_dir} is inside the checkout {root}; use a scratch "
                                "folder outside every worktree")
    for root in roots:
        if _inside(opts.out_dir, root) and not _is_ignored(root, opts.out_dir):
            raise CampaignError(f"the evidence folder {opts.out_dir} is inside {root} and not git-ignored there")
        for deep in DEEP_PATHS:
            if _inside(opts.out_dir, root / deep):
                raise CampaignError(f"the evidence folder must not be under {deep}")


def run_ts_campaign(opts: TsOptions) -> dict:
    _validate(opts)
    campaign_id = time.strftime("%Y%m%dT%H%M%S") + "-" + secrets.token_hex(3)
    out_dir = Path(opts.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    run_log = open(out_dir / "run-output.txt", "w", encoding="utf-8")  # noqa: SIM115 - closed in finally
    log_lock = threading.Lock()

    def log(msg: str) -> None:
        with log_lock:
            opts.log(msg)
            run_log.write(msg + "\n")
            run_log.flush()

    t = opts.target
    standard_lock = opts.lock_path is not None and Path(opts.lock_path) == DEFAULT_LOCK
    standard_gate = opts.quiet is not None and opts.quiet.is_standard()
    tool = tool_record()
    tool["engine"], tool["operator_set"] = ENGINE, OPERATOR_SET_TS
    evidence: dict = {
        "schema": EVIDENCE_SCHEMA, "engine": ENGINE, "campaign": campaign_id, "tool": tool,
        "command": list(opts.argv), "cwd": os.getcwd(),
        "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "finished": None, "seconds": None,
        "result": "running", "abort_reason": None, "unverified_reasons": [],
        "mode": {"scope": "full", "since": None, "phase_end": opts.phase_end, "rerun_after_remediation": False,
                 "jobs": 1, "cache": {"policy": "no cache (the TypeScript engine never caches)", "dir": None}},
        "target": t.as_record(),
        "machine": {"lock": None, "lock_used": opts.lock_path is not None, "lock_class": lock_class(opts),
                    "lock_path": str(opts.lock_path) if opts.lock_path else None, "lock_standard": standard_lock,
                    "quiet_gate": None, "quiet_gate_used": opts.quiet is not None,
                    "quiet_gate_config": None if opts.quiet is None else {
                        "samples": opts.quiet.samples, "interval_s": opts.quiet.interval_s,
                        "max_load": opts.quiet.max_load},
                    "quiet_gate_standard": standard_gate, "max_wait_s": opts.max_wait_s},
        "source": {"repo": str(opts.repo), "commit_requested": opts.commit},
        "worktrees": [], "environment": {"profile": PROFILE},
        "guard": {"mem_cap_mb": t.guard.mem_cap_mb, "timeout_s": t.guard.timeout_s, "poll_s": t.guard.poll_s,
                  "backstops": backstops(t.guard.timeout_s)},
        "counts": {}, "mutants": [], "survivors": [],
    }
    log(f"mithril mutation tool {TOOL_VERSION}, TypeScript engine ({OPERATOR_SET_TS}), campaign {campaign_id}: "
        f"target {t.name}, {len(t.mutants)} declared mutants, class {lock_class(opts)}")
    started = time.monotonic()
    before = [worktree_state(w, DEEP_PATHS) for w in opts.worktree_checks]
    campaign_dir = Path(opts.work_dir) / f"campaign-{campaign_id}"
    stop = threading.Event()
    source = Path(opts.node_modules or Path(opts.repo) / "node_modules")
    source_before = _source_snapshot(source) if source.is_dir() else None
    handled = (signal.SIGTERM, signal.SIGHUP)
    previous = {s: signal.getsignal(s) for s in handled}

    def on_signal(signum, frame):  # noqa: ARG001
        raise KeyboardInterrupt

    main_thread = threading.current_thread() is threading.main_thread()
    if main_thread:
        for s in handled:
            signal.signal(s, on_signal)
    try:
        with contextlib.ExitStack() as stack:
            if source_before is None:
                raise CampaignError(f"no node_modules folder at {source}; nothing is installed or downloaded")
            purpose = f"mutation campaign {campaign_id} ({t.name}, TypeScript)"
            if opts.lock_path is None:
                log("heavy-test lock: NOT used (the tool's own tests only)")
            else:
                evidence["machine"]["lock"], evidence["machine"]["quiet_gate"] = _lock_when_quiet(
                    stack, opts, purpose, evidence["machine"], log)
            evidence["machine"]["load_at_start"] = round(load_1min(), 2)
            _campaign(opts, evidence, campaign_dir, source, log, stop)
            evidence["result"] = "complete"
    except KeyboardInterrupt:
        stop.set()
        groups = kill_all_active()
        time.sleep(0.3)
        alive = sum(len(group_pids(g)) for g in groups)
        evidence["result"], evidence["abort_reason"] = "aborted", "interrupted (SIGINT, SIGTERM or SIGHUP)"
        log(f"campaign interrupted: {len(groups)} guarded group(s) killed; still alive: {alive}")
    except Exception as err:  # noqa: BLE001 - every error ends as an aborted campaign with its reason
        stop.set()
        kill_all_active()
        evidence["result"], evidence["abort_reason"] = "aborted", f"{type(err).__name__}: {err}"
        log(f"campaign aborted: {evidence['abort_reason']}")
    finally:
        if main_thread:
            for s, h in previous.items():
                signal.signal(s, h)
        after = [worktree_state(w, DEEP_PATHS) for w in opts.worktree_checks]
        evidence["worktrees"] = [{"before": b, "after": a, "unchanged": same_state(b, a)} for b, a in zip(before, after)]
        for w in evidence["worktrees"]:
            log(f"worktree {w['before']['path']}: {'unchanged' if w['unchanged'] else 'CHANGED'}")
        if source_before is not None:
            source_after = _source_snapshot(source)
            same = source_after["sha256"] == source_before["sha256"]
            evidence["source"]["node_modules_unchanged"] = same
            if not same:
                evidence["source"]["node_modules_diff"] = {
                    k: sorted(set(source_before[k].items()) ^ set(source_after[k].items()))[:20] for k in ("top", "caches")}
            log(f"source node_modules {source}: {'unchanged' if same else 'CHANGED'}")
        if evidence["result"] == "complete":
            problems = []
            if evidence["source"].get("copies_unchanged") is not True:
                problems.append("the copy differs from its verified manifest after the campaign")
            if evidence["source"].get("node_modules_unchanged") is not True:
                problems.append("the source node_modules changed during the campaign")
            problems += [f"worktree {w['before']['path']} changed during the campaign"
                         for w in evidence["worktrees"] if not w["unchanged"]]
            if problems:
                evidence["result"], evidence["unverified_reasons"] = "unverified", problems
                for p in problems:
                    log(f"UNVERIFIED: {p}")
        if evidence["machine"].get("lock"):
            evidence["machine"]["lock"] = dict(evidence["machine"]["lock"])
        evidence["machine"]["load_at_end"] = round(load_1min(), 2)
        if not opts.keep_copies and campaign_dir.exists():
            if campaign_dir.parent.resolve() != Path(opts.work_dir).resolve() or \
                    not campaign_dir.name.startswith("campaign-"):
                raise CampaignError(f"refusing to delete {campaign_dir}")
            shutil.rmtree(campaign_dir)  # removes the links, never what they point to
        evidence["copies_kept"] = bool(opts.keep_copies and campaign_dir.exists())
        evidence["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        evidence["seconds"] = round(time.monotonic() - started, 1)
        write_evidence(evidence, out_dir, log)
        run_log.close()
    return evidence


def _node(opts: TsOptions) -> tuple[str, str]:
    node = opts.node or shutil.which("node")
    if not node:
        raise CampaignError("no node executable on PATH; nothing is installed")
    version = subprocess.run([node, "--version"], capture_output=True, text=True, check=False).stdout.strip()
    return str(Path(node).resolve()), version


def _campaign(opts: TsOptions, evidence: dict, campaign_dir: Path, source: Path, log, stop) -> None:
    t = opts.target
    commit = resolve_commit(opts.repo, opts.commit)
    evidence["source"]["commit"] = commit
    campaign_dir.mkdir(parents=True, exist_ok=False)
    copy_dir = campaign_dir / "copy"
    record = make_copy(opts.repo, commit, list(t.paths), copy_dir)
    copy_manifest = record.pop("_manifest")
    evidence["source"]["copy"] = {k: v for k, v in record.items() if k != "dir"}
    evidence["source"]["copy"]["dirs"] = [record["dir"]]
    log(f"copy: git archive {commit[:12]} -- {' '.join(t.paths)}: {record['files']} files, blob ids "
        f"{record['blob_check']['matching']}/{record['blob_check']['checked']} match, manifest "
        f"{record['manifest_sha256'][:16]}…")
    for rel in (*t.tests, *t.files):
        if not (copy_dir / rel).is_file():
            raise CampaignError(f"not in the copy: {rel}")
    lockcheck = check_lockfile(copy_dir, source)
    links = make_package_links(copy_dir, source)
    evidence["source"]["packages"] = {**links, "lockfile_check": lockcheck}
    log(f"packages: {links['linked']} links to {links['source_resolved']} (not linked: {links['not_linked']}); "
        f"lock check: {lockcheck['checked']} entries, {lockcheck['missing_optional']} optional not installed")
    vitest = copy_dir / "node_modules" / "vitest" / "vitest.mjs"
    if not vitest.is_file():
        raise CampaignError("vitest is not installed in the source node_modules")
    node, node_version = _node(opts)
    vitest_version = json.loads((copy_dir / "node_modules" / "vitest" / "package.json").read_text())["version"]

    # Every declared mutant must apply to the commit, before anything runs.
    originals = {f: (copy_dir / f).read_bytes() for f in t.files}
    texts = {f: b.decode("utf-8") for f, b in originals.items()}
    planned = []
    def occurrences(text: str, old: str) -> list[int]:  # overlapping matches count too (review L-3)
        found, at = [], text.find(old)
        while at != -1:
            found.append(at)
            at = text.find(old, at + 1)
        return found

    for n, m in enumerate(t.mutants):
        text = texts[m.file]
        starts = occurrences(text, m.old)
        count = len(starts)
        if count == 0:
            raise CampaignError(f"mutant {n} {m.label!r}: its old text is not in {m.file} at {commit[:12]}")
        if m.occurrence is None and count != 1:
            raise CampaignError(f"mutant {n} {m.label!r}: its old text occurs {count} times in {m.file}; name the "
                                "occurrence")
        if m.occurrence is not None and m.occurrence > count:
            raise CampaignError(f"mutant {n} {m.label!r}: occurrence {m.occurrence} of {count}")
        at = starts[(m.occurrence or 1) - 1]
        mutated = text[:at] + m.new + text[at + len(m.old):]
        planned.append((n, m, mutated.encode("utf-8"), text.count("\n", 0, at) + 1))

    empty, tmp = campaign_dir / "empty-cloudsdk", campaign_dir / "tmp"
    empty.mkdir()
    tmp.mkdir()
    env, env_record = hermetic_env(t.seed, str(empty), str(tmp),
                                   dict(os.environ if opts.base_env is None else opts.base_env))
    env.update({"NO_COLOR": "1", "FORCE_COLOR": "0"})
    runner_args, workers = effective_runner_args(t.runner_args, lock_class(opts))
    cmd = [node, str(vitest), "run", *runner_args, *t.tests]
    evidence["environment"]["workers"] = {"max": workers, "runner_args_declared": list(t.runner_args),
                                          "runner_args_effective": list(runner_args)}
    file_sha = {f: sha256_bytes(b) for f, b in originals.items()}
    evidence["environment"].update({"node": {"executable": node, "version": node_version},
                                    "vitest": vitest_version, **env_record, "set_by_engine": ["NO_COLOR", "FORCE_COLOR"],
                                    "command": cmd, "seed": t.seed})
    evidence["target"].update({"files_sha256": file_sha, "module_sha256": digest(file_sha),
                               "tests_sha256": {x: sha256_file(copy_dir / x) for x in t.tests}})
    log(f"files {', '.join(t.files)}; tests {', '.join(t.tests)}; node {node_version}; vitest {vitest_version}; "
        f"environment {PROFILE} {env_record['env_sha256'][:16]}…")

    def guarded(stdout_path: Path):
        return run_guarded(cmd, cwd=str(copy_dir), env=env, mem_cap_mb=t.guard.mem_cap_mb,
                           timeout_s=t.guard.timeout_s, poll_s=t.guard.poll_s, stdout_path=str(stdout_path),
                           python=opts.python)

    mutated_files = frozenset(t.files)

    def restore_and_check(after_what: str) -> None:
        for f, b in originals.items():
            (copy_dir / f).write_bytes(b)
            if sha256_file(copy_dir / f) != file_sha[f]:
                raise CopyError(f"{f} was not restored after {after_what}")
        now = _snapshot(copy_dir, mutated_files)
        if now != snapshot:
            changed = sorted(k for k in set(now) | set(snapshot) if now.get(k) != snapshot.get(k))
            raise CopyError(f"the copy changed after {after_what}: {changed[:10]}; no later result would be "
                            "computed on the commit")

    # Baseline: the unmutated copy must pass, and leave the copy as it was.
    snapshot = _snapshot(copy_dir, mutated_files)
    base_out = Path(opts.out_dir) / "baseline-output.txt"
    base = guarded(base_out)
    restore_and_check("the baseline run")
    base_text = _tail(base_out)
    evidence["guard"]["baseline_run"] = {**base.as_record(), "summary": _counts_line(base_text)}
    log(f"baseline (unmutated copy): exit {base.code}, {base.seconds} s, peak {base.peak_mb} MB; "
        f"{' | '.join(_counts_line(base_text))}" + (f", guard {base.reason}" if base.reason else ""))
    if base.code != 0 or base.reason:
        raise CampaignError("the unmutated copy does not pass its tests: the campaign would prove nothing "
                            "(see baseline-output.txt)")
    baseline_tests = tests_total(base_text)[0]
    if not baseline_tests:
        raise CampaignError("the baseline output has no 'Tests … (N)' line: the outcome rule could not tell a test "
                            "failure from a load failure")
    evidence["guard"]["baseline_run"]["tests"] = baseline_tests
    if base.seconds > t.guard.timeout_s * BASELINE_SHARE:
        raise CampaignError(f"the baseline took {base.seconds} s, more than a third of the guard timeout "
                            f"({t.guard.timeout_s:g} s); raise timeout_s in the target")

    run_out = campaign_dir / "run.out"
    results, runs = [], []
    for n, m, mutated, line in planned:
        if stop.is_set():
            raise KeyboardInterrupt
        attempts = []
        while True:
            try:
                (copy_dir / m.file).write_bytes(mutated)
                r = guarded(run_out)
            finally:
                restore_and_check(m.label)
            output = _tail(run_out)
            outcome, by = classify_ts(r.code, r.reason, output, baseline_tests)
            attempts.append({"code": r.code, "reason": r.reason, "seconds": r.seconds,
                             "summary": _counts_line(output) or [_summary_line(output)]})
            runs.append({"n": n, **r.as_record()})
            if outcome != "infrastructure":
                break
            if len(attempts) >= 2:
                raise InfrastructureError(f"two infrastructure results for {m.label!r}: "
                                          f"{[a['code'] for a in attempts]} ({by})")
            log(f"INFRASTRUCTURE {m.label}: {by}; running it once more")
        rec = {"n": n, "id": f"{m.file}:{line}:{n}", "kind": "declared", "label": m.label, "file": m.file,
               "line": line, "scope": m.file, "local": None, "mutant_sha256": sha256_bytes(mutated),
               "outcome": outcome, "by": by, "exit_code": r.code, "seconds": r.seconds, "peak_mb": r.peak_mb,
               "leftover": r.leftover, "failed": _first_fail(output), "summary": attempts[-1]["summary"],
               "cached": False, "register": None}
        if len(attempts) > 1:
            rec["infrastructure_attempts"] = attempts[:-1]
        results.append(rec)
        tag = "KILLED  " if outcome == "killed" else "SURVIVED"
        if r.reason:
            detail = f"guard: {r.reason}"
        elif by == "collection":
            detail = f"LOAD ERROR, not a test kill: {rec['failed'] or ''}"
        else:
            detail = rec["failed"] or ""
        log(f"{n:02d} {tag} {m.label}  ({r.seconds} s, peak {r.peak_mb} MB)  {detail}")

    final = manifest(copy_dir, exclude_dirs=("node_modules",))
    final.pop("node_modules", None)
    same = digest(final) == record["manifest_sha256"]
    evidence["source"]["copy_after"] = [{"dir": record["dir"], "manifest_sha256_after": digest(final),
                                         "unchanged": same,
                                         "diff": None if same else manifest_diff(copy_manifest, final)}]
    evidence["source"]["copies_unchanged"] = same
    log(f"copy: {'unchanged' if same else 'CHANGED ' + str(manifest_diff(copy_manifest, final))}")

    survivors = [{"label": r["label"], "id": r["id"], "scope": r["file"], "local": None, "line": r["line"],
                  "status": "unclassified", "register_entry": None, "stale_entry": None}
                 for r in results if r["outcome"] == "survived"]
    evidence["mutants"] = results
    evidence["survivors"] = survivors
    completed = [r for r in runs if not r["reason"]]
    evidence["guard"].update({
        "runs": len(runs), "kills": [r for r in runs if r["reason"]],
        "peak_mb_max_of_completed": max((r["peak_mb"] for r in completed), default=None),
        "seconds_max_of_completed": max((r["seconds"] for r in completed), default=None),
        "leftover_processes_killed": sum(len(r["leftover"]) for r in runs)})
    codes: dict[str, int] = {}
    for r in results:
        codes[str(r["exit_code"])] = codes.get(str(r["exit_code"]), 0) + 1
    evidence["counts"] = {
        "sites": len(t.mutants), "in_scope": len(t.mutants), "out_of_scope": 0, "not_written": 0,
        "ran": len(results), "killed": sum(r["outcome"] == "killed" for r in results),
        "killed_by_tests": sum(r["by"] == "tests" and r["outcome"] == "killed" for r in results),
        "killed_by_collection_error": sum(r["by"] == "collection" for r in results),
        "killed_by_guard_timeout": sum(r["by"] == "guard:timeout" for r in results),
        "killed_by_guard_memory": sum(r["by"] == "guard:memory cap" for r in results),
        "survived": len(survivors), "survived_register": 0, "survived_unclassified": len(survivors),
        "cached": 0, "infrastructure_reruns": sum(len(r.get("infrastructure_attempts", [])) for r in results),
        "exit_codes": codes}


def compare_ts_historical(evidence: dict, historical: Path) -> dict:
    """A campaign against a historical one-off script's ``results`` (``r1_mutation_guarded.py``'s JSON), by label."""
    hist = json.loads(Path(historical).read_text(encoding="utf-8"))
    old = {r["label"]: r["verdict"] for r in hist.get("results", [])}
    new = {r["label"]: ("KILLED" if r["outcome"] == "killed" else "SURVIVED") for r in evidence.get("mutants", [])}
    old_file = {r["label"]: r.get("file") for r in hist.get("results", [])}
    new_file = {r["label"]: r.get("file") for r in evidence.get("mutants", [])}
    differ = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
    file_differs = sorted(k for k in set(old) & set(new) if old_file.get(k) and old_file[k] != new_file.get(k))
    return {"historical": str(historical), "historical_count": len(old), "count": len(new),
            "historical_killed": sum(v == "KILLED" for v in old.values()),
            "killed": sum(v == "KILLED" for v in new.values()),
            "only_historical": sorted(set(old) - set(new)), "only_new": sorted(set(new) - set(old)),
            "differ": [{"label": k, "historical": old.get(k), "now": new.get(k)} for k in differ],
            "file_differs": [{"label": k, "historical": old_file[k], "now": new_file.get(k)} for k in file_differs],
            "identical": not differ and not file_differs and evidence.get("result") == "complete"}
