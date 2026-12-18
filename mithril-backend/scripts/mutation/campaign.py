"""One mutation campaign, end to end.

1. Check the cache policy and the options before anything runs, and record the state of every worktree to check.
2. Wait for a quiet machine **without** the lock; then take the heavy-test lock and check once more. If the machine is
   busy again, release the lock and queue again. The whole wait is bounded (``Options.max_wait_s``).
3. Make ``jobs`` copies of ``git archive <commit> -- <backend_dir>`` (plus overlay files). Each copy must match the
   commit's blob ids exactly, and the copies must be byte-identical.
4. List the sites (``operators.py``). In a diff campaign, keep only the sites whose block changed since ``--since``
   (``scope.py``; the target's ``diff_granularity``: a class member or function by default, or tool 1.2.0's
   function-or-``<module>`` scopes with ``"module"``).
5. Run the selected tests on the **unparsed original** first. It must pass, or the campaign would prove nothing, and it
   must take at most a third of the guard timeout (review L-5).
6. For every mutant: write it into a copy, run the tests under the guard (``guard.py``), write the original bytes back,
   check their SHA-256, and check that the run left the copy as it was (review H-2). Outcomes (review M-1):
   - exit 1 is killed by the tests, exit 2 is killed by a collection error, exit 0 survived;
   - exit 4 whose output shows pytest's ``ImportError while loading conftest`` is killed by an **import error**: the
     mutated module (or a module that imports it) failed while a conftest imported it. The unparsed original passed
     the same command in the same copy first (step 5), so the mutant broke the import. Counted apart
     (``killed_by_import_error``) and named in ``summary.txt``, because it shows nothing about the tests;
   - a guard termination kills the mutant, with its reason;
   - anything else (a signal from outside the guard, pytest exit 3/5, exit 4 without that line) is an infrastructure
     result. It is run once more; a second infrastructure result stops the campaign. It is never cached.
   Allowed cached results are used and stored (``cache.py``).
7. Check every copy against its full manifest and every worktree against its first state, release the lock, and write
   the evidence (``evidence.py``). Survivors are listed with their register status; none is ever called equivalent.

**Results (review H-2):**
- ``complete``: every check held.
- ``unverified``: the results were computed, but a copy or a checked worktree changed. **Not usable as evidence.**
- ``aborted``: a guard, copy, restore, integrity, infrastructure or interruption error stopped the campaign. The
  evidence is still written, with the reason.
"""

from __future__ import annotations

import ast
import contextlib
import os
import queue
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
from .cache import Cache, check_policy, key_of
from .envprofile import PROFILE, hermetic_env, interpreter_facts
from .evidence import tool_record, write_evidence
from .guard import GuardError, backstops, group_pids, kill_all_active, run_guarded
from .machine import DEFAULT_LOCK, QuietConfig, load_1min, wait_until_quiet
from .operators import OPERATOR_SET, Site, mutate, sites
from .register import load_register, match
from .sandbox import (CopyError, digest, git_worktrees, make_copy, manifest, manifest_diff, quick_snapshot,
                      resolve_commit, same_state, sha256_bytes, sha256_file, show_file, worktree_state)
from .scope import diff_selection, scope_hashes
from .support import support_files
from .target import Target

from scripts.phase_gate.lock import SHARED_MAX_PROCESSES, SHARED_MEM_CAP_MB, ClassLock, Quiet  # noqa: E402

MAX_JOBS = 4  # testing policy D: at most four workers per session
DEEP_PATHS = ("mithril-backend/app", "mithril-backend/tests", "mithril-backend/scripts")
BASELINE_SHARE = 1 / 3  # the baseline may take at most this share of the guard timeout (review L-5)


class CampaignError(RuntimeError):
    pass


class InfrastructureError(CampaignError):
    pass


@dataclass
class Options:
    repo: Path
    commit: str
    target: Target
    out_dir: Path
    work_dir: Path
    scope: str = "full"
    since: str | None = None
    phase_end: bool = False
    rerun_after_remediation: bool = False
    cache_dir: Path | None = None
    jobs: int = 1
    python: str = sys.executable
    overlay_root: Path | None = None
    overlays: tuple[str, ...] = ()
    worktree_checks: tuple[Path, ...] = ()
    lock_path: Path | None = DEFAULT_LOCK  # None only in the tool's own tests; the evidence says so
    quiet: QuietConfig | None = field(default_factory=QuietConfig)  # likewise
    max_wait_s: float | None = None  # gate plus lock; the CLI always sets it
    keep_copies: bool = False
    argv: tuple[str, ...] = ()
    log: Callable[[str], None] = print
    base_env: dict[str, str] | None = None  # the environment hermetic_env starts from (default: os.environ)


COLLECTION_ERROR = re.compile(r"\d+ errors? during collection|^ERROR collecting ", re.MULTILINE)
# pytest's own words when importing a conftest raises (any exception: ConftestImportFailure); it then exits 4.
CONFTEST_IMPORT_ERROR = re.compile(r"^ImportError while loading conftest ", re.MULTILINE)
IMPORT_ERROR_BY = "import error"
OUTPUT_TAIL_BYTES = 64 * 1024


def lock_class(opts: "Options") -> str:
    """TH-1: a phase-end full campaign is exclusive; every other campaign (diff-scoped step end, re-runs, small
    acceptance campaigns) is shared."""
    return "exclusive" if opts.phase_end else "shared"


def classify(code: int | None, reason: str | None, output: str | None = None) -> tuple[str, str]:
    """(outcome, by) of one finished run (reviews M-1, N-1, N-2).

    Exit 2 is a kill only when the run's output shows a collection error (a mutant that breaks an import); pytest
    also exits 2 when it is interrupted, and that is an infrastructure result. Exit 4 is a kill (``import error``) only
    when the output shows that a conftest failed to import: a mutant of a module a conftest imports (pd6-job-model, a
    renamed pydantic validator). It is called only after the unmutated baseline passed the same command, so the
    mutant caused it; any other exit 4 (a usage error) is an infrastructure result. Exit 125 is the launcher's own
    error."""
    if reason:
        return "killed", f"guard:{reason}"
    if code == 0:
        return "survived", "tests"
    if code == 1:
        return "killed", "tests"
    if code == 2:
        if output is not None and COLLECTION_ERROR.search(output):
            return "killed", "collection"
        return "infrastructure", "exit 2 without a collection error (pytest was interrupted)"
    if code == 4 and output is not None and CONFTEST_IMPORT_ERROR.search(output):
        return "killed", IMPORT_ERROR_BY
    return "infrastructure", f"exit {code}"


def _tail(path: Path) -> str:
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - OUTPUT_TAIL_BYTES))
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _summary_line(output: str) -> str:
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    return lines[-1][:200] if lines else ""


def _inside(path: Path, root: Path) -> bool:
    path, root = Path(path).resolve(), Path(root).resolve()
    return path == root or root in path.parents


def _git_toplevel(path: Path) -> Path | None:
    proc = subprocess.run(["git", "--no-optional-locks", "-C", str(path), "rev-parse", "--show-toplevel"],
                          capture_output=True, text=True, check=False)
    return Path(proc.stdout.strip()) if proc.returncode == 0 else None


def _is_ignored(worktree: Path, path: Path) -> bool:
    rel = os.path.relpath(Path(path).resolve(), Path(worktree).resolve())
    return subprocess.run(["git", "--no-optional-locks", "-C", str(worktree), "check-ignore", "-q", rel + "/x"],
                          check=False).returncode == 0


def _validate(opts: Options) -> None:
    if not 1 <= opts.jobs <= MAX_JOBS:
        raise CampaignError(f"--jobs must be 1 to {MAX_JOBS} (testing policy D)")
    if opts.scope == "diff" and not opts.since:
        raise CampaignError("a diff-scoped campaign needs --since <base commit>")
    if opts.scope == "full" and opts.since:
        raise CampaignError("--since applies to --scope diff only")
    if bool(opts.overlays) != bool(opts.overlay_root):
        raise CampaignError("--overlay needs --overlay-root, and the other way round")
    if lock_class(opts) == "shared":
        if opts.jobs > SHARED_MAX_PROCESSES:
            raise CampaignError(f"a shared-class campaign runs at most {SHARED_MAX_PROCESSES} copies (TH-1); only a "
                                "phase-end campaign is exclusive")
        if opts.jobs * opts.target.guard.mem_cap_mb > SHARED_MEM_CAP_MB:
            raise CampaignError(f"a shared-class campaign's copies may use at most {SHARED_MEM_CAP_MB} MB together "
                                f"(TH-1): lower --jobs or the target's mem_cap_mb")
    if opts.quiet is not None and (opts.quiet.samples < 1 or opts.quiet.interval_s < 0 or opts.quiet.max_load <= 0):
        raise CampaignError("the quiet gate needs at least 1 sample, a non-negative interval and a positive load limit")
    roots = {p for p in [_git_toplevel(opts.repo), *[_git_toplevel(w) for w in opts.worktree_checks]] if p}
    every = set(roots)
    for root in roots:  # every worktree of each repository, siblings included (review L-2)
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


def _lock_when_quiet(stack: contextlib.ExitStack, opts: Options, purpose: str, record: dict, log) -> tuple[dict, dict]:
    """Take the shared lock tool's lock (``scripts.phase_gate.lock``, TH-1) in this campaign's class.

    - **Exclusive** (phase end): take the intent lock (so no new shared job starts), wait for quiet without the
      heavy-test lock (the load, plus unlocked exclusive-class jobs), take it, check once more; if busy, release it
      and wait again.
    - **Shared:** no quiet check (TH-1); at most two shared jobs at once, and none starts while an exclusive job waits.

    The wait is bounded by ``opts.max_wait_s``. The owner's instruction of 2026-11-28 holds in both classes: the lock
    (``heavy-test.lock``) is never held while waiting for quiet."""
    cls = lock_class(opts)
    quiet = None if opts.quiet is None or cls == "shared" else Quiet(opts.quiet.samples, opts.quiet.interval_s,
                                                                     opts.quiet.max_load)
    lock = ClassLock(cls, purpose, lock_dir=Path(opts.lock_path).parent,
                     max_wait_s=opts.max_wait_s if opts.max_wait_s is not None else 7 * 24 * 3600.0, quiet=quiet,
                     log=log)
    held = stack.enter_context(lock)
    record["gate_attempts"] = held["attempts"]
    record["lock_class"] = cls
    gate = {"class": cls, "waited_s_total": held["waited_s"], "attempts": len(held["attempts"]),
            "quiet_check": "load and unlocked exclusive-class jobs (TH-1 condition 2, D3-b)" if quiet
            else "not required for a shared job (TH-1)" if cls == "shared" else "not used (the tool's own tests)"}
    return held, gate


def run_campaign(opts: Options) -> dict:
    cache_note = check_policy(scope=opts.scope, phase_end=opts.phase_end,
                              rerun_after_remediation=opts.rerun_after_remediation, cache_dir=opts.cache_dir)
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
    evidence: dict = {
        "schema": EVIDENCE_SCHEMA, "campaign": campaign_id, "tool": tool_record(),
        "command": list(opts.argv), "cwd": os.getcwd(),
        "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "finished": None, "seconds": None,
        "result": "running", "abort_reason": None, "unverified_reasons": [],
        "mode": {"scope": opts.scope, "since": opts.since, "phase_end": opts.phase_end,
                 "rerun_after_remediation": opts.rerun_after_remediation, "jobs": opts.jobs,
                 "cache": {"policy": cache_note, "dir": str(opts.cache_dir) if opts.cache_dir else None}},
        "target": t.as_record(),
        "machine": {"lock": None, "lock_used": opts.lock_path is not None, "lock_class": lock_class(opts),
                    "lock_path": str(opts.lock_path) if opts.lock_path else None, "lock_standard": standard_lock,
                    "quiet_gate": None, "quiet_gate_used": opts.quiet is not None,
                    "quiet_gate_config": None if opts.quiet is None else {
                        "samples": opts.quiet.samples, "interval_s": opts.quiet.interval_s,
                        "max_load": opts.quiet.max_load, "patterns": list(opts.quiet.patterns)},
                    "quiet_gate_standard": standard_gate, "max_wait_s": opts.max_wait_s},
        "source": {"repo": str(opts.repo), "commit_requested": opts.commit},
        "worktrees": [],
        "environment": {"profile": PROFILE},
        "guard": {"mem_cap_mb": t.guard.mem_cap_mb, "timeout_s": t.guard.timeout_s, "poll_s": t.guard.poll_s,
                  "backstops": backstops(t.guard.timeout_s)},
        "counts": {}, "mutants": [], "survivors": [],
    }
    log(f"mithril mutation tool {TOOL_VERSION} ({OPERATOR_SET}), campaign {campaign_id}: target {t.name}, "
        f"scope {opts.scope}, jobs {opts.jobs}, {cache_note}")
    started = time.monotonic()
    before = [worktree_state(w, DEEP_PATHS) for w in opts.worktree_checks]
    campaign_dir = Path(opts.work_dir) / f"campaign-{campaign_id}"
    stop = threading.Event()
    handled = (signal.SIGTERM, signal.SIGHUP)  # SIGINT already raises KeyboardInterrupt (review H-1)
    previous = {s: signal.getsignal(s) for s in handled}

    def on_signal(signum, frame):  # noqa: ARG001
        raise KeyboardInterrupt

    main_thread = threading.current_thread() is threading.main_thread()
    if main_thread:
        for s in handled:
            signal.signal(s, on_signal)
    try:
        with contextlib.ExitStack() as stack:
            purpose = f"mutation campaign {campaign_id} ({t.name})"
            if opts.lock_path is None:
                log("heavy-test lock: NOT used (the tool's own tests only)")
            if opts.quiet is None:
                log("quiet gate: NOT used (the tool's own tests only)")
            if opts.lock_path is not None:
                evidence["machine"]["lock"], evidence["machine"]["quiet_gate"] = _lock_when_quiet(
                    stack, opts, purpose, evidence["machine"], log)
            elif opts.quiet is not None:
                evidence["machine"]["quiet_gate"] = wait_until_quiet(opts.quiet, log)
            evidence["machine"]["load_at_start"] = round(load_1min(), 2)
            _campaign(opts, evidence, campaign_dir, log, stop)
            evidence["result"] = "complete"
    except KeyboardInterrupt:
        stop.set()
        groups = kill_all_active()
        time.sleep(0.3)
        alive = {g: group_pids(g) for g in groups}
        evidence["result"], evidence["abort_reason"] = "aborted", "interrupted (SIGINT, SIGTERM or SIGHUP)"
        log(f"campaign interrupted: {len(groups)} running guarded group(s) killed; still alive: "
            f"{sum(len(v) for v in alive.values())}")
    except Exception as err:  # noqa: BLE001 - every error ends as an aborted campaign with its reason (review L-3)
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
        if evidence["result"] == "complete":  # the integrity proofs decide the result (review H-2)
            problems = []
            if evidence["source"].get("copies_unchanged") is not True:
                problems.append("a copy differs from its verified manifest after the campaign")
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
            shutil.rmtree(campaign_dir)
        evidence["copies_kept"] = bool(opts.keep_copies and campaign_dir.exists())
        partial = evidence.pop("_partial", None)
        if evidence["result"] != "complete" and partial is not None:
            evidence["mutants_partial"] = [{k: v for k, v in r.items() if k != "_material"} for r in partial
                                           if r is not None and r.get("outcome")]
        evidence["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        evidence["seconds"] = round(time.monotonic() - started, 1)
        write_evidence(evidence, out_dir, log)
        run_log.close()
    return evidence


def _snapshot_diff(before: dict, after: dict) -> dict:
    return {"added": sorted(set(after) - set(before))[:20], "removed": sorted(set(before) - set(after))[:20],
            "changed": sorted(k for k in set(before) & set(after) if before[k] != after[k])[:20]}


def _campaign(opts: Options, evidence: dict, campaign_dir: Path, log, stop: threading.Event) -> None:
    t = opts.target
    commit = resolve_commit(opts.repo, opts.commit)
    base = resolve_commit(opts.repo, opts.since) if opts.since else None
    evidence["source"].update({"commit": commit, "since": base})
    campaign_dir.mkdir(parents=True, exist_ok=False)
    copies = []
    for k in range(opts.jobs):
        record = make_copy(opts.repo, commit, [t.backend_dir], campaign_dir / f"copy-{k}", opts.overlay_root,
                           opts.overlays)
        copies.append(record)
    if len({c["manifest_sha256"] for c in copies}) != 1:
        raise CopyError("the copies are not byte-identical")
    evidence["source"]["copy"] = {k: v for k, v in copies[0].items() if k not in ("dir", "_manifest")}
    evidence["source"]["copy"]["dirs"] = [c["dir"] for c in copies]
    log(f"copy: git archive {commit[:12]} -- {t.backend_dir}: {copies[0]['files']} files, blob ids "
        f"{copies[0]['blob_check']['matching']}/{copies[0]['blob_check']['checked']} match, "
        f"manifest {copies[0]['manifest_sha256'][:16]}… ({opts.jobs} cop{'y' if opts.jobs == 1 else 'ies'})")
    backends = [Path(c["dir"]) / t.backend_dir for c in copies]
    module_paths = [b / t.module for b in backends]
    module_rel = f"{t.backend_dir}/{t.module}"
    for p in [module_paths[0], *[backends[0] / x for x in t.tests]]:
        if not p.is_file():
            raise CampaignError(f"not in the copy: {p.relative_to(backends[0])}")
    snapshots = [quick_snapshot(Path(c["dir"]), (module_rel,)) for c in copies]

    def check_copy(k: int, after_what: str) -> None:
        now = quick_snapshot(Path(copies[k]["dir"]), (module_rel,))
        if now != snapshots[k]:
            raise CopyError(f"copy {k} changed after {after_what}: {_snapshot_diff(snapshots[k], now)}; no later "
                            "result would be computed on the commit")

    original = module_paths[0].read_bytes()
    module_sha = sha256_bytes(original)
    tree = ast.parse(original.decode("utf-8"))
    unparsed = ast.unparse(tree)
    all_sites = sites(tree, t.message_calls)
    hashes = scope_hashes(tree)
    block_of: dict[int, str] = {}  # site index -> its diff block, in a diff campaign
    if opts.scope == "diff":
        base_src = show_file(opts.repo, base, module_rel)
        diff, keys = diff_selection(t.diff_granularity, base_src.decode("utf-8") if base_src is not None else None,
                                    tree, all_sites)
        changed = set(diff["changed"])
        selected = [s for s, key in zip(all_sites, keys) if key in changed]
        block_of = {s.index: key for s, key in zip(all_sites, keys)}
        evidence["mode"]["diff"] = diff
    else:
        selected = list(all_sites)
    register = load_register(t.equivalence_register)
    facts = interpreter_facts(opts.python)
    deps = {name: sha256_file(backends[0] / name) for name in ("requirements.txt", "pyproject.toml")
            if (backends[0] / name).is_file()}
    tests_sha = {x: sha256_file(backends[0] / x) for x in t.tests}
    support = support_files(backends[0], t.module, t.tests, t.support)
    empty, tmp = campaign_dir / "empty-cloudsdk", campaign_dir / "tmp"
    empty.mkdir()
    tmp.mkdir()
    env, env_record = hermetic_env(t.seed, str(empty), str(tmp),
                                   dict(os.environ if opts.base_env is None else opts.base_env))
    cmd = [opts.python, "-B", "-m", "pytest", *t.tests, *t.pytest_args]
    evidence["environment"].update({"python": facts, "deps_sha256": deps, **env_record, "command": cmd,
                                    "seed": t.seed})
    evidence["target"].update({"module_sha256": module_sha, "tests_sha256": tests_sha, "support_files": len(support),
                               "support_sha256": sha256_bytes(repr(sorted(support.items())).encode())})
    evidence["register"] = {k: register[k] for k in ("path", "sha256", "git_state")}
    evidence["register"]["entries"] = len(register["entries"])
    log(f"module {t.module}: sha256 {module_sha}; {len(all_sites)} sites, {len(selected)} in scope; "
        f"tests {', '.join(t.tests)}; python {facts['version'].split()[0]}; {len(support)} support files; "
        f"environment {PROFILE} {env_record['env_sha256'][:16]}…")

    def guarded(k: int, stdout_path: str | None = None):
        return run_guarded(cmd, cwd=str(backends[k]), env=env, mem_cap_mb=t.guard.mem_cap_mb,
                           timeout_s=t.guard.timeout_s, poll_s=t.guard.poll_s, stdout_path=stdout_path,
                           python=opts.python)

    run_outputs = [campaign_dir / f"run-{k}.out" for k in range(opts.jobs)]  # each mutant run's output, kept for
    # its classification (review N-2) and summary line; outside the copies, so the copy checks do not see it

    # The unparsed original must pass first, well within the guard's timeout.
    module_paths[0].write_text(unparsed, encoding="utf-8")
    try:
        base_run = guarded(0, str(Path(opts.out_dir) / "baseline-output.txt"))
    finally:
        module_paths[0].write_bytes(original)
    if sha256_file(module_paths[0]) != module_sha:
        raise CopyError("the module was not restored after the baseline run")
    evidence["guard"]["baseline_run"] = base_run.as_record()
    log(f"baseline (unparsed original): exit {base_run.code}, {base_run.seconds} s, peak {base_run.peak_mb} MB"
        + (f", guard {base_run.reason}" if base_run.reason else ""))
    if base_run.code != 0 or base_run.reason:
        raise CampaignError("the unparsed original does not pass its tests: the campaign would prove nothing "
                            "(see baseline-output.txt)")
    check_copy(0, "the baseline run")
    if base_run.seconds > t.guard.timeout_s * BASELINE_SHARE:
        raise CampaignError(f"the baseline took {base_run.seconds} s, more than a third of the guard timeout "
                            f"({t.guard.timeout_s:g} s): slow mutants would be counted as guard kills; raise "
                            "timeout_s in the target")

    cache = Cache(opts.cache_dir) if opts.cache_dir else None
    cache_lock = threading.Lock()
    common = {
        "tool": TOOL_VERSION, "operator_set": OPERATOR_SET, "module": t.module, "module_sha256": module_sha,
        "tests": tests_sha, "support": support, "python": facts["version"],
        "implementation": facts["implementation"], "distributions_sha256": facts["distributions_sha256"],
        "deps": deps, "pytest_args": list(t.pytest_args), "seed": t.seed, "env_profile": PROFILE,
        "env_sha256": env_record["env_sha256"],
        "guard": {"mem_cap_mb": t.guard.mem_cap_mb, "timeout_s": t.guard.timeout_s},
    }
    records: list[dict | None] = [None] * len(selected)
    evidence["_partial"] = records  # written as mutants_partial if the campaign stops early
    work: queue.Queue = queue.Queue()
    for n, site in enumerate(selected):
        source = mutate(tree, site)
        rec = _record(n, site, register_status=None)
        if site.index in block_of:
            rec["block"] = block_of[site.index]
        if source is None or source == unparsed:
            rec.update(outcome="not_written")
            records[n] = rec
            log(f"NOT WRITTEN {site.label}")
            continue
        rec["mutant_sha256"] = sha256_bytes(source.encode("utf-8"))
        material = {**common, "site": {"kind": site.kind, "index": site.index, "detail": site.detail,
                                       "scope": site.scope}, "mutant_sha256": rec["mutant_sha256"],
                    "scope_sha256": hashes.get(site.scope)}
        rec["_material"] = material
        if cache is not None:
            with cache_lock:
                hit = cache.get(key_of(material), material)
            if hit is not None:
                rec.update({k: hit["result"][k] for k in ("outcome", "by", "exit_code", "seconds", "peak_mb")})
                rec.update(cached=True, cached_from=hit["campaign"])
                records[n] = rec
                log(f"{'KILLED  ' if rec['outcome'] == 'killed' else 'SURVIVED'} {site.label}  (cached)")
                continue
        work.put((n, site, source, rec))

    runs: list[dict] = []
    errors: list[BaseException] = []

    def worker(k: int) -> None:
        path = module_paths[k]
        while not stop.is_set():
            try:
                n, site, source, rec = work.get_nowait()
            except queue.Empty:
                return
            attempts = []
            while True:
                try:
                    path.write_text(source, encoding="utf-8")
                    r = guarded(k, str(run_outputs[k]))
                finally:
                    path.write_bytes(original)
                if sha256_file(path) != module_sha:
                    raise CopyError(f"copy {k}: the module was not restored after {site.label}")
                check_copy(k, site.label)
                if stop.is_set():
                    return  # killed by an interruption: not a result
                output = _tail(run_outputs[k])
                outcome, by = classify(r.code, r.reason, output)
                attempts.append({"code": r.code, "reason": r.reason, "seconds": r.seconds,
                                 "summary": _summary_line(output)})
                with cache_lock:
                    runs.append({"n": n, **r.as_record()})
                if outcome != "infrastructure":
                    break
                if len(attempts) >= 2:
                    raise InfrastructureError(
                        f"two infrastructure results for {site.label}: {[a['code'] for a in attempts]} (a signal "
                        "from outside the guard, a backstop of the launcher (SIGXCPU or its wall clock), the "
                        "launcher's own error 125, an interrupted pytest (exit 2 without a collection error), "
                        "pytest exit 4 without a conftest import error, or pytest exit 3/5)")
                log(f"INFRASTRUCTURE {site.label}: {by}; running it once more")
            rec.update(outcome=outcome, by=by, exit_code=r.code, seconds=r.seconds, peak_mb=r.peak_mb,
                       leftover=r.leftover, summary=attempts[-1]["summary"])
            if len(attempts) > 1:
                rec["infrastructure_attempts"] = attempts[:-1]
            if cache is not None and len(attempts) == 1:
                result = {k2: rec[k2] for k2 in ("outcome", "by", "exit_code", "seconds", "peak_mb")}
                with cache_lock:
                    cache.put(key_of(rec["_material"]), rec["_material"], result, evidence["campaign"])
            records[n] = rec
            tag = "KILLED  " if rec["outcome"] == "killed" else "SURVIVED"
            log(f"{tag} {site.label}" + (f"  (guard: {r.reason}, {r.seconds} s, peak {r.peak_mb} MB)"
                                          if r.reason else "")
                + (f"  (by {by})" if by in ("collection", IMPORT_ERROR_BY) else ""))

    def guarded_worker(k: int) -> None:
        try:
            worker(k)
        except BaseException as err:  # noqa: BLE001 - handed to the main thread
            errors.append(err)
            stop.set()

    threads = [threading.Thread(target=guarded_worker, args=(k,), daemon=True) for k in range(opts.jobs)]
    for th in threads:
        th.start()
    try:
        while any(th.is_alive() for th in threads):
            for th in threads:
                th.join(timeout=0.5)
    except KeyboardInterrupt:
        stop.set()
        kill_all_active()
        for th in threads:
            th.join(timeout=30)  # let each worker write its original back before the copies are removed
        raise
    if errors:
        raise errors[0]

    # Copies and restores.
    after = []
    for c, path in zip(copies, module_paths):
        if sha256_file(path) != module_sha:
            raise CopyError(f"{path}: the module is not the original after the campaign")
        m = manifest(Path(c["dir"]))
        same = digest(m) == c["manifest_sha256"]
        after.append({"dir": c["dir"], "manifest_sha256_after": digest(m), "unchanged": same,
                      "diff": None if same else manifest_diff(c["_manifest"], m)})
    evidence["source"]["copy_after"] = after
    evidence["source"]["copies_unchanged"] = all(a["unchanged"] for a in after)
    for a in after:
        log(f"copy {Path(a['dir']).name}: {'unchanged' if a['unchanged'] else 'CHANGED ' + str(a['diff'])}")

    # Results.
    final: list[dict] = []
    for rec in records:
        if rec is None:
            raise CampaignError("a mutant has no result")
        rec.pop("_material", None)
        final.append(rec)
    survivors = []
    for rec, site in zip(final, selected):
        if rec["outcome"] == "survived":
            current, stale = match(register, site, hashes.get(site.scope))
            rec["register"] = "current" if current else ("stale" if stale else None)
            survivors.append({"label": site.label, "id": site.id, "scope": site.scope, "local": site.local,
                              "line": site.line, "status": "register entry (reviewer-checked)" if current
                              else "unclassified", "register_entry": current, "stale_entry": stale})
    evidence["mutants"] = final
    evidence["survivors"] = survivors
    completed = [r for r in runs if not r["reason"]]
    evidence["guard"].update({
        "runs": len(runs), "kills": [r for r in runs if r["reason"]],
        "peak_mb_max_of_completed": max((r["peak_mb"] for r in completed), default=None),
        "seconds_max_of_completed": max((r["seconds"] for r in completed), default=None),
        "leftover_processes_killed": sum(len(r["leftover"]) for r in runs),
    })
    ran = [r for r in final if r["outcome"] in ("killed", "survived")]
    codes: dict[str, int] = {}
    for r in ran:
        codes[str(r.get("exit_code"))] = codes.get(str(r.get("exit_code")), 0) + 1
    evidence["counts"] = {
        "sites": len(all_sites), "in_scope": len(selected), "out_of_scope": len(all_sites) - len(selected),
        "not_written": sum(r["outcome"] == "not_written" for r in final), "ran": len(ran),
        "killed": sum(r["outcome"] == "killed" for r in final),
        "killed_by_tests": sum(r.get("by") == "tests" and r["outcome"] == "killed" for r in final),
        "killed_by_collection_error": sum(r.get("by") == "collection" for r in final),
        "killed_by_import_error": sum(r.get("by") == IMPORT_ERROR_BY for r in final),
        "killed_by_guard_timeout": sum(r.get("by") == "guard:timeout" for r in final),
        "killed_by_guard_memory": sum(r.get("by") == "guard:memory cap" for r in final),
        "survived": len(survivors),
        "survived_register": sum(s["status"] != "unclassified" for s in survivors),
        "survived_unclassified": sum(s["status"] == "unclassified" for s in survivors),
        "cached": sum(bool(r.get("cached")) for r in final),
        "infrastructure_reruns": sum(len(r.get("infrastructure_attempts", [])) for r in final),
        "exit_codes": codes,
    }
    if cache is not None:
        evidence["mode"]["cache"].update(cache.stats())


def _record(n: int, site: Site, register_status) -> dict:
    return {"n": n, "id": site.id, "kind": site.kind, "index": site.index, "detail": site.detail,
            "label": site.label, "line": site.line, "scope": site.scope, "local": site.local,
            "outcome": None, "by": None, "exit_code": None, "seconds": None, "peak_mb": None, "cached": False,
            "register": register_status}
