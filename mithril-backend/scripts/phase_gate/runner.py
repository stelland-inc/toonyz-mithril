"""The local pre-push phase-gate runner (X-D D3; owner's "Ya, mulai D3", 2026-11-28).

D3's requirements, and where this file meets them:

1. **A quiet machine and the heavy-test lock.** Every heavy step is one run under its own exclusive lock
   (``lock.ClassLock``): it waits for quiet without the lock, takes it, checks again, and releases it after the run,
   never across the whole gate (TH-0, TH-1).
2. **The full backend suite on four workers with three seeds:** ``-n 4 --dist loadfile``, ``PYTHONHASHSEED`` 0, 1
   and 12345, in a ``git archive`` copy of the head commit (the whole repository, since tests read ``../src`` and
   ``../eval``, less the paths this file system cannot store apart, which are recorded).
3. **Python 3.11, the established read-only, offline container method:**
   - a throw-away ``docker run --rm --pull never --network none --cpus 2 --memory 2g`` of the existing image;
   - the copy and the test packages mounted read-only; the packages are checked against ``py311_packages.sha256``;
   - ``sys.version`` is printed, and the image ID recorded;
   - **Sharded** (owner's "Ya, shard 2 GB", 2026-11-28): one process of the whole suite does not fit in 2 GB (it was
     killed at about 96 %), so the test files are split into ``--py311-shards`` parts (default 4), balanced by size and
     kept whole. Each part is a fresh container under the same cap, one after another, within one exclusive lock; the
     parts' JUnit reports are merged and judged once;
   - **Memory per file** (coordinator decision CD-1, 2026-11-29: keep the cap, fit by smaller parts): each part loads
     ``py311_rss_plugin.py`` (read-only), which records every test file's memory, so a part killed by the cap names
     the file that was running. Files listed in ``py311_solo_files.txt`` (measured; only a person changes it) each run
     alone, in one process, in a fresh container of their own. A file that does not fit alone stops the gate; the cap is never raised;
   - TH-2: ``-n 2`` (inside each part) only after a measured comparison with one process (``--py311-measure``).
4. **The emulator tests in one process:**
   - the local Firestore emulator (JDK 21), on a free port, stopped afterwards;
   - every test must pass: a skip fails the step.
5. **The same failing-ID comparator as CI:** ``failing_ids.py``.
6. **Stops on infrastructure errors, but records every test failure:**
   - an infrastructure error is an exit code other than 0 or 1, a report that disagrees with its exit code, a guard
     kill, a copy that is not the commit, a missing package or image, or an emulator that does not start;
   - every failing ID of every run is kept.
7. **Standardized evidence:** ``evidence.json`` (``phase-gate-evidence/v2``) and ``summary.txt``: commands, counts,
   failing IDs, versions, timings, and the lock class, wait and load for every step.
8. **The live Docker stack is preserved:** only ``docker run --rm`` of the existing image, under its own name; never
   compose, pull, build or exec into a running container.
9. **Nothing is downloaded or installed:** packages are mounted from the test venv after the manifest check.

**PASS certifies a complete phase gate** (review XD-D3 M-1, M-3): three seeds, every step, emulator files found,
mutation evidence or a recorded declaration, 3.11 testcases equal to 3.12's, and the gate's rules and code committed.
Anything less, with every step passing, is PARTIAL (exit 4), with its reasons. A crash or bad input exits 2 (M-2).

The base commit's failing IDs come from a run of the base in the same environment and seed. They are kept in
``--base-store`` per (commit, step, seed, Python, environment), so a base is run once (owner decision D3-c). When the
base is the head, the head's own runs serve.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from scripts.mutation.envprofile import hermetic_env, interpreter_facts
from scripts.mutation.guard import run_guarded
from scripts.mutation.sandbox import git_worktrees, make_copy, resolve_commit, same_state, worktree_state

from . import EVIDENCE_SCHEMA, GATE_VERSION
from . import py311_rss_plugin as rss_plugin
from .failing_ids import InputError, check_run, compare, parse_junit, summary as comparator_summary
from .lock import ClassLock, Quiet

HERE = Path(__file__).resolve().parent
KNOWN = HERE / "known_failures.txt"
PY311_MANIFEST = HERE / "py311_packages.sha256"
PY311_SOLO = HERE / "py311_solo_files.txt"
PY311_RSS_PLUGIN = HERE / "py311_rss_plugin.py"
PY311_RSS_MODULE = "mithril_gate_rss"  # the plugin's name inside the container
PY311_CAP_MIB = 2048
VENV_SITE = Path.home() / ".venvs/mithril-backend-test/lib/python3.12/site-packages"
PY311_IMAGE = "mithril-sandbox-api:latest"
PY311_MOUNTS = ("_pytest", "pytest", "pluggy", "iniconfig", "pytest_asyncio", "py.py", "pytest-8.4.2.dist-info",
                "pluggy-1.7.0.dist-info", "iniconfig-2.3.1.dist-info", "pytest_asyncio-0.26.0.dist-info")
PY311_XDIST_MOUNTS = ("xdist", "execnet", "pytest_xdist-3.8.0.dist-info", "execnet-2.1.1.dist-info")
JAVA = Path("/opt/homebrew/opt/openjdk@21/bin/java")
EMULATOR_JAR = Path.home() / ".cache/firebase/emulators/cloud-firestore-emulator-v1.22.0.jar"
SEEDS = (0, 1, 12345)
STEPS = ("full", "py311", "emulator", "mutation")
# Exit codes (M-1, M-2): 0 a complete phase gate passed; 1 a new failure (or rejected evidence); 2 an infrastructure
# error, bad input or a crash; 4 every step that ran passed, but this is not a complete phase gate (see
# ``incomplete_reasons`` in the evidence).
EXIT = {"pass": 0, "fail": 1, "error": 2, "partial": 4}
TOOL_DIRS = ("scripts/phase_gate", "scripts/mutation")  # the gate's own code, relative to mithril-backend
DEEP_PATHS = ("mithril-backend/app", "mithril-backend/tests", "mithril-backend/scripts")
CONTAINER_PREFIX = "mithril-gate-"
# What the copies hold: the whole repository (backend tests read ../src and ../eval fixtures), except the groups of
# paths that this file system stores as one file (macOS: case and Unicode normalization). Those cannot be copied
# exactly, so they are left out and recorded (c4f2d27a has one such pair, in public/samples, which no backend test
# reads). A test that needs an excluded path fails, and the evidence names the exclusion.
ARCHIVE_PATHS: tuple[str, ...] = ()


class InfrastructureError(RuntimeError):
    """The gate cannot trust what it would report: it stops here."""


@dataclass
class Options:
    repo: Path
    head: str
    base: str
    out_dir: Path
    work_dir: Path
    base_store: Path | None = None
    seeds: tuple[int, ...] = SEEDS
    steps: tuple[str, ...] = STEPS
    py311_workers: int = 1
    py311_measure: bool = False
    py311_shards: int = 4
    py311_solo: tuple[str, ...] | None = None  # default: py311_solo_files.txt
    emulator_tests: tuple[str, ...] | None = None  # default: every test file that names FIRESTORE_EMULATOR_HOST
    mutation_evidence: tuple[Path, ...] = ()
    mutation_declaration: str | None = None  # "no critical module changed in this phase", with its reason (M-1)
    known: Path = KNOWN
    archive_paths: tuple[str, ...] = ARCHIVE_PATHS
    python: str = sys.executable
    quiet: Quiet | None = field(default_factory=Quiet)
    lock_dir: Path | None = None  # None: ~/.mithril
    max_wait_s: float = 3600.0
    worktree_checks: tuple[Path, ...] = ()
    timeouts: dict = field(default_factory=lambda: {"full": 1800, "py311": 3600, "emulator": 900})
    log: callable = print
    argv: tuple[str, ...] = ()


# --- helpers ---------------------------------------------------------------------------------------------------

def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _git(cwd: Path, *args: str) -> str | None:
    out = subprocess.run(["git", "--no-optional-locks", "-C", str(cwd), *args], capture_output=True, text=True,
                         check=False)
    return out.stdout.strip() if out.returncode == 0 else None


def committed_state(files: dict[str, Path], tool_dirs: tuple[str, ...] = TOOL_DIRS) -> dict:
    """Whether each file that decides the verdict equals its blob at ``HEAD`` of the checkout that holds it, and
    whether the gate's own code has local changes (M-3). Never raises: a file outside any repository, untracked or
    changed is "not committed"."""
    rec: dict = {"files": {}, "tool_checkout": None, "tool_head": None, "tool_tree_clean": False}
    for name, path in files.items():
        path = Path(path).resolve()
        top = _git(path.parent, "rev-parse", "--show-toplevel")
        entry = {"path": str(path), "committed": False}
        if top is None:
            entry["why"] = "not in a git checkout"
        else:
            rel = str(path.relative_to(Path(top).resolve()))
            head_blob = _git(Path(top), "rev-parse", f"HEAD:{rel}")
            file_blob = _git(Path(top), "hash-object", "--", rel)
            entry.update(head_blob=head_blob, file_blob=file_blob, committed=bool(head_blob) and
                         head_blob == file_blob)
            if not head_blob:
                entry["why"] = "not in HEAD (untracked or new)"
            elif head_blob != file_blob:
                entry["why"] = "differs from HEAD (local change)"
        rec["files"][name] = entry
    backend = HERE.parents[1]
    top = _git(backend, "rev-parse", "--show-toplevel")
    if top is not None:
        rec["tool_checkout"], rec["tool_head"] = top, _git(backend, "rev-parse", "HEAD")
        status = _git(backend, "status", "--porcelain", "--untracked-files=all", "--", *tool_dirs)
        rec["tool_tree_clean"] = status == ""
        rec["tool_tree_changes"] = (status or "").splitlines()[:20]
    return rec


def check_manifest(site: Path = VENV_SITE, manifest: Path = PY311_MANIFEST) -> dict:
    """Every listed file of the mounted packages has its recorded SHA-256. Raises ``InfrastructureError`` otherwise."""
    checked, bad = 0, []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        digest, rel = line.split(None, 1)
        p = site / rel.strip().removeprefix("./")
        checked += 1
        if not p.is_file() or _sha(p) != digest:
            bad.append(rel.strip())
    if bad or not checked:
        raise InfrastructureError(f"the Python 3.11 packages do not match {manifest.name}: {bad[:5]} "
                                  f"({len(bad)} of {checked}); a person updates the manifest")
    return {"manifest": str(manifest), "manifest_sha256": _sha(manifest), "files_checked": checked}


def emulator_test_files(backend: Path) -> list[str]:
    return sorted(str(p.relative_to(backend)) for p in (backend / "tests").rglob("test_*.py")
                  if "FIRESTORE_EMULATOR_HOST" in p.read_text(encoding="utf-8", errors="replace"))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def leftover_containers() -> list[str]:
    out = subprocess.run(["docker", "ps", "-a", "--filter", f"name={CONTAINER_PREFIX}", "--format", "{{.Names}}"],
                         capture_output=True, text=True, check=False)
    return [x for x in out.stdout.split() if x.startswith(CONTAINER_PREFIX)]


def colliding_paths(repo: Path, commit: str, paths: tuple[str, ...]) -> list[list[str]]:
    """Groups of paths in the commit that this file system (macOS: insensitive to case and Unicode normalization)
    would store as one file."""
    import unicodedata
    out = subprocess.run(["git", "--no-optional-locks", "-C", str(repo), "ls-tree", "-r", "-z", "--name-only",
                          commit, "--", *paths], capture_output=True, check=True).stdout.decode("utf-8", "surrogateescape")
    groups: dict[str, list[str]] = {}
    for path in filter(None, out.split("\0")):
        groups.setdefault(unicodedata.normalize("NFC", path).casefold(), []).append(path)
    return [v for v in groups.values() if len(v) > 1]


def read_solo(path: Path = PY311_SOLO) -> tuple[str, ...]:
    """The files of ``py311_solo_files.txt``: one per line, text after ``#`` ignored."""
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        entry = line.split("#", 1)[0].strip()
        if entry:
            out.append(entry)
    return tuple(out)


def shard_files(backend: Path, shards: int, solo: tuple[str, ...] = ()) -> list[list[str]]:
    """The suite's test files in ``shards`` parts, each file whole, balanced by size; deterministic. Every ``solo``
    file that exists is a part of its own, after the balanced parts (CD-1)."""
    files = sorted(str(p.relative_to(backend)) for p in (backend / "tests").rglob("test_*.py")
                   if "__pycache__" not in p.parts)
    alone = [f for f in files if f in set(solo)]
    rest = [f for f in files if f not in set(alone)]
    bins: list[list[str]] = [[] for _ in range(max(1, shards))]
    sizes = [0] * len(bins)
    for f in sorted(rest, key=lambda f: (-(backend / f).stat().st_size, f)):
        k = min(range(len(bins)), key=lambda i: (sizes[i], i))
        bins[k].append(f)
        sizes[k] += (backend / f).stat().st_size
    return [sorted(b) for b in bins if b] + [[f] for f in alone]


def merge_junit(parts: list[Path], out: Path) -> None:
    """One JUnit file holding every part's testsuite elements."""
    root = ET.Element("testsuites")
    for part in parts:
        r = ET.parse(part).getroot()
        for suite in [r] if r.tag == "testsuite" else r.findall("testsuite"):
            root.append(suite)
    ET.ElementTree(root).write(out, encoding="utf-8", xml_declaration=True)


def base_key(commit: str, step: str, seed: int, python: str, env_sha: str, extra: str = "") -> str:
    return hashlib.sha256(json.dumps([commit, step, seed, python, env_sha, extra]).encode()).hexdigest()


# --- the runner ---------------------------------------------------------------------------------------------------

class Gate:
    def __init__(self, opts: Options):
        self.o = opts
        self.id = time.strftime("%Y%m%dT%H%M%S") + "-" + secrets.token_hex(3)
        # Absolute: pytest runs in the copy, so a relative --junitxml would land inside the copy (gate 20261129T023909)
        self.out = Path(opts.out_dir).resolve()
        self.work = Path(opts.work_dir).resolve() / f"gate-{self.id}"
        self.evidence: dict = {
            "schema": EVIDENCE_SCHEMA, "gate": self.id, "version": GATE_VERSION, "command": list(opts.argv),
            "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "finished": None, "seconds": None,
            "verdict": "running", "infrastructure_error": None, "steps": [], "survivors_to_explain": [],
            "known": {"path": str(opts.known), "sha256": _sha(opts.known)},
            "tools": {"runner_sha256": {p.name: _sha(p) for p in sorted(HERE.glob("*.py"))}},
        }
        self.copies: dict[str, Path] = {}

    def log(self, msg: str) -> None:
        self.o.log(msg)
        with open(self.out / "gate-log.txt", "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%H:%M:%S')} {msg}\n")

    # --- copies and environment ---
    def copy(self, which: str, commit: str) -> Path:
        if commit in self.copies:
            return self.copies[commit]
        dest = self.work / f"copy-{which}-{commit[:12]}"
        clashes = colliding_paths(self.o.repo, commit, self.o.archive_paths)
        excluded = sorted(p for group in clashes for p in group)
        if excluded:
            self.log(f"copy {which}: {len(excluded)} paths left out, which this file system stores as one file "
                     f"(case or Unicode normalization): {clashes[:3]}")
        rec = make_copy(self.o.repo, commit, list(self.o.archive_paths), dest, exclude=tuple(excluded))
        rec.pop("_manifest", None)
        self.evidence.setdefault("copies", {})[which] = rec
        self.log(f"copy {which}: git archive {commit[:12]}: {rec['files']} files, blob ids "
                 f"{rec['blob_check']['matching']}/{rec['blob_check']['checked']}")
        self.copies[commit] = dest
        return dest

    def env(self, seed: int, extra: dict | None = None) -> tuple[dict, dict]:
        empty, tmp = self.work / "empty-cloudsdk", self.work / f"tmp-{seed}"
        empty.mkdir(parents=True, exist_ok=True)
        tmp.mkdir(parents=True, exist_ok=True)
        env, rec = hermetic_env(seed, str(empty), str(tmp), dict(os.environ))
        env.update(extra or {})
        return env, rec

    # --- one locked, guarded pytest run ---
    def _lock(self, purpose: str) -> ClassLock:
        kw = {"max_wait_s": self.o.max_wait_s, "quiet": self.o.quiet, "log": self.log}
        if self.o.lock_dir is not None:
            kw["lock_dir"] = self.o.lock_dir
        return ClassLock("exclusive", purpose, **kw)

    def pytest_run(self, name: str, cmd: list[str], cwd: Path, env: dict, junit: Path, timeout: float,
                   mem_cap_mb: float, purpose: str, container: str | None = None) -> dict:
        log_path = self.out / f"{name}.log"
        record: dict = {"name": name, "command": cmd, "cwd": str(cwd)}
        with self._lock(purpose) as lock:
            started = time.monotonic()
            try:
                res = run_guarded(cmd, cwd=str(cwd), env=env, mem_cap_mb=mem_cap_mb, timeout_s=timeout,
                                  stdout_path=str(log_path), python=self.o.python, max_output_mb=512)
            finally:
                if container:  # a killed docker CLI does not stop its container
                    self.kill_container(container)
            record.update(exit_code=res.code, guard_reason=res.reason, seconds=round(time.monotonic() - started, 1),
                          peak_mb=res.peak_mb, log=str(log_path))
        record["lock"] = dict(lock)
        if res.reason:
            raise InfrastructureError(f"{name}: the guard stopped the run ({res.reason})")
        if not junit.is_file():
            raise InfrastructureError(f"{name}: no JUnit report (exit {res.code}); see {log_path}")
        return record

    def judge(self, name: str, record: dict, junit: Path, base: Path | None) -> dict:
        try:
            result = compare(junit, record["exit_code"], self.o.known, base)
        except InputError as err:
            raise InfrastructureError(f"{name}: {err}") from None
        out = self.out / f"{name}.comparison.json"
        out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
        (self.out / f"{name}.comparison.txt").write_text(comparator_summary(result), encoding="utf-8")
        record.update(comparison=str(out), verdict=result["verdict"], counts=result["counts"], new=result["new"],
                      failing=result["failing"], known_now_passing=result["known_now_passing"],
                      run_error=result["run_error"])
        self.log(f"{name}: exit {record['exit_code']}, {result['counts']['passed']} passed, "
                 f"{len(result['failing'])} failing, {len(result['new'])} new → {result['verdict'].upper()}"
                 f" ({record['seconds']} s)")
        if result["run_error"]:
            raise InfrastructureError(f"{name}: {result['run_error']}")
        return record

    # --- steps ---
    def full_cmd(self, junit: Path) -> list[str]:
        return [self.o.python, "-B", "-m", "pytest", "tests", "-n", "4", "--dist", "loadfile", "-p", "no:cacheprovider",
                "-q", "-rfEs", f"--junitxml={junit}", "-o", "junit_family=xunit1"]

    def step_full(self, head: str, base: str) -> None:
        facts = interpreter_facts(self.o.python)
        for seed in self.o.seeds:
            env, env_rec = self.env(seed)
            base_junit = None
            if base != head:
                base_junit = self.base_result("full", base, seed, facts["version"], env, env_rec)
            backend = self.copy("head", head) / "mithril-backend"
            junit = self.out / f"full-seed{seed}.junit.xml"
            rec = self.pytest_run(f"full-seed{seed}", self.full_cmd(junit), backend, env, junit,
                                  self.o.timeouts["full"], 8192, f"phase gate {self.id}: full suite seed {seed}")
            rec.update(step="full", seed=seed, python=facts["version"].split()[0], env_sha256=env_rec["env_sha256"],
                       base_junit=str(base_junit) if base_junit else None)
            self.evidence["steps"].append(rec)
            self.judge(f"full-seed{seed}", rec, junit, base_junit)

    def base_result(self, step: str, base: str, seed: int, python: str, env: dict, env_rec: dict) -> Path:
        if self.o.base_store is None:
            raise InfrastructureError("the base differs from the head: give --base-store for its stored runs")
        key = base_key(base, step, seed, python, env_rec["env_sha256"])
        stored = Path(self.o.base_store).resolve() / f"{key}.junit.xml"
        meta = stored.with_suffix(".json")
        if stored.is_file() and meta.is_file():
            self.log(f"base {step} seed {seed}: stored run {key[:12]} reused")
            return stored
        backend = self.copy("base", base) / "mithril-backend"
        junit = self.out / f"base-{step}-seed{seed}.junit.xml"
        rec = self.pytest_run(f"base-{step}-seed{seed}", self.full_cmd(junit), backend, env, junit,
                              self.o.timeouts["full"], 8192, f"phase gate {self.id}: base {step} seed {seed}")
        rec.update(step=f"base-{step}", seed=seed, commit=base)
        self.evidence["steps"].append(rec)
        self.judge(f"base-{step}-seed{seed}", rec, junit, None)  # a broken base run stops the gate too
        rec["comparator_verdict"], rec["verdict"] = rec["verdict"], "reference"  # it decides nothing itself
        Path(self.o.base_store).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(junit, stored)
        meta.write_text(json.dumps({"commit": base, "step": step, "seed": seed, "python": python,
                                    "env_sha256": env_rec["env_sha256"], "exit_code": rec["exit_code"],
                                    "stored": time.strftime("%Y-%m-%dT%H:%M:%S%z")}) + "\n", encoding="utf-8")
        return stored

    def py311_cmd(self, repo_copy: Path, outdir: Path, seed: int, workers: int, container: str,
                  files: list[str] | None = None, junit_name: str = "junit.xml", rss_dir: str = "rss") -> list[str]:
        mounts: list[str] = []
        for p in (*PY311_MOUNTS, *(PY311_XDIST_MOUNTS if workers > 1 else ())):
            mounts += ["-v", f"{VENV_SITE / p}:/pkgs/{p}:ro"]
        mounts += ["-v", f"{PY311_RSS_PLUGIN}:/pkgs/{PY311_RSS_MODULE}.py:ro"]  # CD-1: memory per test file
        xdist = ["-n", str(workers), "--dist", "loadfile"] if workers > 1 else ["-p", "no:xdist"]
        targets = " ".join(shlex.quote(f) for f in files) if files else "tests"
        script = ("python -c \"import sys, pytest, pytest_asyncio; print(sys.version); print('pytest', "
                  "pytest.__version__)\" && python -m pytest " + targets + " " + " ".join(xdist) +
                  f" -p {PY311_RSS_MODULE} -p no:cacheprovider -q -rfEs --junitxml=/out/{junit_name}"
                  " -o junit_family=xunit1")
        return ["docker", "run", "--rm", "--pull", "never", "--name", container, "--network", "none", "--cpus", "2",
                "--memory", "2g", "-v", f"{repo_copy}:/repo:ro", *mounts, "-v", f"{outdir}:/out",
                "-w", "/repo/mithril-backend", "-e", "PYTHONPATH=/pkgs", "-e", "PYTHONDONTWRITEBYTECODE=1",
                "-e", f"PYTHONHASHSEED={seed}", "-e", f"{rss_plugin.ENV}=/out/{rss_dir}", "--entrypoint", "sh",
                PY311_IMAGE, "-c", script]

    def step_py311(self, head: str) -> None:
        self.evidence["py311"] = {"manifest": check_manifest(), "image": self.image_id(),
                                  "image_env_names": self.image_env_names(), "workers": self.o.py311_workers,
                                  "measure": self.o.py311_measure, "shards": self.o.py311_shards,
                                  "cap": {"cpus": 2, "memory": "2g"}}
        left = leftover_containers()
        if left:
            raise InfrastructureError(f"containers of an earlier gate are still there: {left}; remove them with "
                                      f"`docker rm -f {' '.join(left)}` after checking them")
        repo_copy = self.copy("head", head)
        solo = self.o.py311_solo if self.o.py311_solo is not None else read_solo()
        parts = shard_files(repo_copy / "mithril-backend", self.o.py311_shards, solo)
        alone = [p[0] for p in parts if len(p) == 1 and p[0] in solo]  # solo files never share a part
        self.evidence["py311"].update(shard_files=[len(p) for p in parts], solo_files=alone,
                                      solo_listed_but_absent=sorted(set(solo) - set(alone)),
                                      solo_list_sha256=_sha(PY311_SOLO) if self.o.py311_solo is None else None,
                                      rss_plugin_sha256=_sha(PY311_RSS_PLUGIN))
        if self.evidence["py311"]["solo_listed_but_absent"]:
            self.log(f"py311: listed to run alone but not in this commit: "
                     f"{self.evidence['py311']['solo_listed_but_absent']}")
        modes = [1, 2] if self.o.py311_measure else [self.o.py311_workers]
        results = {}
        for workers in modes:
            name = f"py311-seed0-n{workers}"
            outdir = self.work / name
            outdir.mkdir(parents=True)
            shard_recs, started = [], time.monotonic()
            self.evidence["py311"].setdefault("runs", {})[name] = shard_recs  # kept even if a part stops the gate
            with self._lock(f"phase gate {self.id}: Python 3.11, {len(parts)} parts, {workers} workers") as lock:
                for k, files in enumerate(parts):
                    container = f"{CONTAINER_PREFIX}{self.id}-{name}-s{k}"
                    junit_k = outdir / f"shard-{k}.junit.xml"
                    log_k = self.out / f"{name}-shard{k}.log"
                    rss_k = outdir / f"rss-shard-{k}"
                    rss_k.mkdir()
                    solo_part = files[0] in alone
                    # A file that runs alone runs in one process: a second worker would only add its memory.
                    part_workers = 1 if solo_part else workers
                    cmd = self.py311_cmd(repo_copy, outdir, 0, part_workers, container, files, junit_k.name, rss_k.name)
                    label = f"{name} part {k + 1}/{len(parts)}" + (" (alone, one process)" if solo_part else "")
                    t = time.monotonic()
                    try:
                        res = run_guarded(cmd, cwd=str(self.work), env=dict(os.environ), mem_cap_mb=2048,
                                          timeout_s=self.o.timeouts["py311"], stdout_path=str(log_k),
                                          python=self.o.python, max_output_mb=256)
                    finally:  # a killed docker CLI does not stop its container
                        self.kill_container(container)
                    rss = self.keep_rss(rss_k, self.out / f"{name}-shard{k}.rss.jsonl")
                    rec_k = {"shard": k, "files": len(files), "alone": solo_part, "workers": part_workers,
                             "exit_code": res.code,
                             "guard_reason": res.reason, "seconds": round(time.monotonic() - t, 1), "log": str(log_k),
                             "memory": rss}
                    shard_recs.append(rec_k)
                    if res.reason:
                        raise InfrastructureError(f"{label}: the guard stopped the run ({res.reason})")
                    if not junit_k.is_file():
                        running = f"; running when it died: {rss['running_at_end']}" if rss["running_at_end"] else ""
                        raise InfrastructureError(f"{label}: no JUnit report (exit {res.code}; 137 is the container's "
                                                  f"memory cap; peak so far {rss['peak_hwm_mib']} MiB{running}); "
                                                  f"see {log_k}")
                    try:
                        counts = parse_junit(junit_k)["counts"]
                    except InputError as err:
                        raise InfrastructureError(f"{label}: {err}") from None
                    problem = check_run(res.code, counts)
                    rec_k.update(passed=counts["passed"], failing=counts["failed"] + counts["error"])
                    if problem:
                        raise InfrastructureError(f"{label}: {problem}")
                    self.log(f"{label}: exit {res.code}, {counts['passed']} passed, {rec_k['failing']} failing "
                             f"({rec_k['seconds']} s); peak {rss['peak_hwm_mib']} of {PY311_CAP_MIB} MiB")
            merged = self.out / f"{name}.junit.xml"
            merge_junit([outdir / f"shard-{k}.junit.xml" for k in range(len(parts))], merged)
            head_line = Path(shard_recs[0]["log"]).read_text(encoding="utf-8", errors="replace").splitlines()[:1]
            rec = {"step": "py311", "name": name, "seed": 0, "workers": workers, "parts": shard_recs,
                   "exit_code": 1 if any(r["exit_code"] == 1 for r in shard_recs) else 0,
                   "seconds": round(time.monotonic() - started, 1), "python": head_line[0] if head_line else None,
                   "command": self.py311_cmd(repo_copy, outdir, 0, workers, f"{CONTAINER_PREFIX}…", ["<part>"]),
                   "lock": dict(lock)}
            self.evidence["steps"].append(rec)
            self.judge(name, rec, merged, None)
            results[workers] = rec
        if self.o.py311_measure:
            a, b = results[1], results[2]
            same = a["failing"] == b["failing"]
            self.evidence["py311"]["measurement"] = {
                "failing_ids_identical": same, "seconds_one_process": a["seconds"], "seconds_two_workers": b["seconds"],
                "note": "TH-2: adopt -n 2 only if the failing IDs are identical (the owner's decision)"}
            self.log(f"py311 measurement: failing IDs identical {same}; {a['seconds']} s vs {b['seconds']} s")

    @staticmethod
    def kill_container(name: str) -> None:
        subprocess.run(["docker", "kill", name], capture_output=True, check=False)

    @staticmethod
    def keep_rss(rss_dir: Path, keep: Path) -> dict:
        """The part's memory lines, copied into the evidence (the work folder is removed), and their summary."""
        with open(keep, "w", encoding="utf-8") as out:
            for path in sorted(rss_dir.glob("*.jsonl")):
                out.write(path.read_text(encoding="utf-8", errors="replace"))
        return {**rss_plugin.read(rss_dir), "lines": str(keep)}

    def image_id(self) -> str:
        out = subprocess.run(["docker", "image", "inspect", PY311_IMAGE, "--format", "{{.Id}}"], capture_output=True,
                             text=True, check=False)
        if out.returncode != 0:
            raise InfrastructureError(f"the image {PY311_IMAGE} is not on this machine; it is never pulled or built")
        return out.stdout.strip()

    def image_env_names(self) -> list[str]:
        """The names (never the values) of the variables the image itself sets inside the container."""
        out = subprocess.run(["docker", "image", "inspect", PY311_IMAGE, "--format", "{{json .Config.Env}}"],
                             capture_output=True, text=True, check=False)
        try:
            return sorted(x.split("=", 1)[0] for x in json.loads(out.stdout or "[]") or [])
        except ValueError:
            return []

    def step_emulator(self, head: str) -> None:
        backend = self.copy("head", head) / "mithril-backend"
        files = list(self.o.emulator_tests) if self.o.emulator_tests is not None else emulator_test_files(backend)
        if not files:
            self.evidence["steps"].append({"step": "emulator", "skipped": "no emulator test files"})
            return
        for exe, what in ((JAVA, "JDK 21"), (EMULATOR_JAR, "the emulator jar")):
            if not Path(exe).is_file():
                raise InfrastructureError(f"{what} is missing: {exe}; nothing is downloaded")
        env, env_rec = self.env(0)
        junit = self.out / "emulator.junit.xml"
        cmd = [self.o.python, "-B", "-m", "pytest", *files, "-p", "no:cacheprovider", "-p", "no:xdist", "-q", "-rfEs",
               f"--junitxml={junit}", "-o", "junit_family=xunit1"]
        with self._lock(f"phase gate {self.id}: emulator tests") as lock:
            port = _free_port()
            emu_log = open(self.out / "emulator-process.log", "wb")  # noqa: SIM115 - closed below
            emu = subprocess.Popen([str(JAVA), "-Xmx1536m", "-jar", str(EMULATOR_JAR), "--host=127.0.0.1",
                                    f"--port={port}"], stdout=emu_log, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, start_new_session=True)
            try:
                deadline = time.monotonic() + 90
                while not _port_open(port):
                    if emu.poll() is not None or time.monotonic() > deadline:
                        raise InfrastructureError(f"the Firestore emulator did not start on port {port}")
                    time.sleep(0.5)
                env = {**env, "FIRESTORE_EMULATOR_HOST": f"127.0.0.1:{port}"}
                started = time.monotonic()
                res = run_guarded(cmd, cwd=str(backend), env=env, mem_cap_mb=2048, timeout_s=self.o.timeouts["emulator"],
                                  stdout_path=str(self.out / "emulator.log"), python=self.o.python)
            finally:
                for sig in (signal.SIGTERM, signal.SIGKILL):
                    try:
                        os.killpg(emu.pid, sig)
                    except ProcessLookupError:
                        break
                    try:
                        emu.wait(timeout=15)
                        break
                    except subprocess.TimeoutExpired:
                        continue
                emu_log.close()
            stopped = not _port_open(port)
        rec = {"step": "emulator", "name": "emulator", "files": files, "command": cmd, "port": port,
               "exit_code": res.code, "guard_reason": res.reason, "seconds": round(time.monotonic() - started, 1),
               "emulator_stopped": stopped, "lock": dict(lock), "log": str(self.out / "emulator.log")}
        self.evidence["steps"].append(rec)
        if res.reason:
            raise InfrastructureError(f"emulator tests: the guard stopped the run ({res.reason})")
        self.judge("emulator", rec, junit, None)
        if rec["counts"]["skipped"]:
            rec["verdict"] = "fail"
            self.log(f"emulator: {rec['counts']['skipped']} tests skipped; a run that skips proves nothing → FAIL")

    def step_mutation(self, head: str) -> None:
        if self.o.mutation_declaration:
            self.evidence["mutation_declaration"] = self.o.mutation_declaration
            self.log(f"mutation: declared by the person who ran the gate: {self.o.mutation_declaration!r}")
        for path in self.o.mutation_evidence:
            e = json.loads(Path(path).read_text(encoding="utf-8"))
            problems = []
            if e.get("schema") != "mithril-mutation-evidence/v1":
                problems.append("not mutation evidence")
            if e.get("result") != "complete":
                problems.append(f"result {e.get('result')}")
            if not e.get("mode", {}).get("phase_end"):
                problems.append("not a phase-end campaign")
            if e.get("mode", {}).get("cache", {}).get("dir"):
                problems.append("used a cache")
            if e.get("source", {}).get("commit") != head:
                problems.append(f"commit {e.get('source', {}).get('commit')} is not the head")
            machine = e.get("machine", {})
            if not (machine.get("lock_standard") and machine.get("quiet_gate_standard")):
                problems.append("non-standard lock or quiet gate")
            if machine.get("lock_class", "exclusive") != "exclusive":
                problems.append("not an exclusive run")
            survivors = [s["label"] for s in e.get("survivors", []) if s.get("status") == "unclassified"]
            rec = {"step": "mutation", "name": f"mutation:{e.get('target', {}).get('name')}", "evidence": str(path),
                   "evidence_sha256": _sha(Path(path)), "counts": e.get("counts"), "problems": problems,
                   "verdict": "fail" if problems else "pass", "survivors_to_explain": survivors}
            self.evidence["steps"].append(rec)
            self.evidence["survivors_to_explain"] += [f"{rec['name']}: {s}" for s in survivors]
            self.log(f"{rec['name']}: {'; '.join(problems) or 'evidence accepted'}; {len(survivors)} survivors to "
                     "explain individually (the runner classifies none)")

    # --- the whole gate ---
    def incomplete_reasons(self) -> list[str]:
        """Why this run, even if every step passed, is not a complete phase gate (M-1, M-3, L-1). Empty: complete."""
        e, o, out = self.evidence, self.o, []
        if tuple(sorted(o.seeds)) != tuple(sorted(SEEDS)):
            out.append(f"seeds {list(o.seeds)}, not {list(SEEDS)}")
        for step in STEPS:
            if step not in o.steps:
                out.append(f"step {step} not run")
        if any(s.get("step") == "emulator" and s.get("skipped") for s in e["steps"]):
            out.append("the emulator step found no test files")
        if "mutation" in o.steps and not any(s.get("step") == "mutation" for s in e["steps"]) \
                and not o.mutation_declaration:
            out.append("no mutation evidence, and no declaration that no critical module changed")
        rules = e.get("rules") or {}
        for name, entry in (rules.get("files") or {}).items():
            if not entry.get("committed"):
                out.append(f"{name} is not committed ({entry.get('why')}): {entry.get('path')}")
        if rules and not rules.get("tool_tree_clean"):
            out.append("the gate's own code has local changes (" + ", ".join(TOOL_DIRS) + ")")
        full = next((s for s in e["steps"] if s.get("step") == "full" and s.get("counts")), None)
        for s in e["steps"]:
            if s.get("step") == "py311" and full and s.get("counts") and \
                    s["counts"].get("testcases") != full["counts"].get("testcases"):
                out.append(f"{s['name']} has {s['counts'].get('testcases')} testcases, {full['name']} "
                           f"{full['counts'].get('testcases')}: a test file may have escaped the 3.11 parts")
        return out

    def validate(self) -> None:
        work = Path(self.o.work_dir).resolve()
        for wt in {*git_worktrees(self.o.repo), *self.o.worktree_checks}:
            wt = Path(wt).resolve()
            if work == wt or wt in work.parents:
                raise InfrastructureError(f"--work-dir {work} is inside the worktree {wt}; use a scratch folder "
                                          "outside every worktree")
        if "py311" in self.o.steps and Path.home().resolve() not in work.parents:
            raise InfrastructureError(f"--work-dir {work} must be under {Path.home()} for the Python 3.11 step: the "
                                      "Docker VM (Colima) sees only the home folder")

    def run(self) -> dict:
        self.validate()
        self.out.mkdir(parents=True, exist_ok=True)
        self.work.mkdir(parents=True, exist_ok=False)
        t0 = time.monotonic()
        before = [worktree_state(w, DEEP_PATHS) for w in self.o.worktree_checks]
        try:
            head = resolve_commit(self.o.repo, self.o.head)
            base = resolve_commit(self.o.repo, self.o.base)
            self.evidence.update(head=head, base=base, steps_requested=list(self.o.steps),
                                 archive_paths=list(self.o.archive_paths),
                                 seeds=list(self.o.seeds), python=interpreter_facts(self.o.python),
                                 rules=committed_state({"known list": self.o.known, "solo list": PY311_SOLO,
                                                        "3.11 package manifest": PY311_MANIFEST}))
            self.log(f"phase gate {self.id} {GATE_VERSION}: head {head[:12]}, base {base[:12]}, steps "
                     f"{','.join(self.o.steps)}")
            for step in self.o.steps:
                if step == "full":
                    self.step_full(head, base)
                elif step == "py311":
                    self.step_py311(head)
                elif step == "emulator":
                    self.step_emulator(head)
                elif step == "mutation":
                    self.step_mutation(head)
                else:
                    raise InfrastructureError(f"unknown step {step}")
            verdicts = [s.get("verdict") for s in self.evidence["steps"] if s.get("verdict") not in (None, "reference")]
            steps_verdict = "pass" if verdicts and all(v == "pass" for v in verdicts) else "fail"
            missing = self.incomplete_reasons()
            self.evidence.update(steps_verdict=steps_verdict, complete=not missing, incomplete_reasons=missing)
            # PASS certifies a complete phase gate; every step passing in an incomplete run is PARTIAL (M-1)
            self.evidence["verdict"] = "fail" if steps_verdict == "fail" else ("pass" if not missing else "partial")
        except KeyboardInterrupt:
            self.evidence["verdict"], self.evidence["infrastructure_error"] = "error", "interrupted"
        except Exception as err:  # noqa: BLE001 - every error stops the gate with its reason
            self.evidence["verdict"] = "error"
            self.evidence["infrastructure_error"] = f"{type(err).__name__}: {err}"
            self.log(f"STOPPED: {self.evidence['infrastructure_error']}")
        finally:
            after = [worktree_state(w, DEEP_PATHS) for w in self.o.worktree_checks]
            self.evidence["worktrees"] = [{"path": b["path"], "unchanged": same_state(b, a), "before": b, "after": a}
                                          for b, a in zip(before, after)]
            if self.evidence["verdict"] in ("pass", "partial") and \
                    not all(w["unchanged"] for w in self.evidence["worktrees"]):
                self.evidence["verdict"] = "error"
                self.evidence["infrastructure_error"] = "a checked worktree changed during the gate"
            shutil.rmtree(self.work, ignore_errors=True)
            self.evidence["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            self.evidence["seconds"] = round(time.monotonic() - t0, 1)
            (self.out / "evidence.json").write_text(json.dumps(self.evidence, indent=1) + "\n", encoding="utf-8")
            (self.out / "summary.txt").write_text(self.summary(), encoding="utf-8")
            self.log(self.summary().splitlines()[0])
        return self.evidence

    def summary(self) -> str:
        e = self.evidence
        lines = [f"phase gate {e['gate']} {e['version']}: {e['verdict'].upper()}"
                 + (f" ({e['infrastructure_error']})" if e.get("infrastructure_error") else "")
                 + (" (every step that ran passed, but this is not a complete phase gate)"
                    if e["verdict"] == "partial" else ""),
                 f"head {e.get('head')}, base {e.get('base')}; known list sha256 {e['known']['sha256'][:16]}…"]
        for s in e["steps"]:
            if s.get("step") == "mutation":
                lines.append(f"{s['name']}: {s['verdict']} ({'; '.join(s['problems']) or 'ok'}); "
                             f"{len(s['survivors_to_explain'])} survivors to explain")
                continue
            c = s.get("counts") or {}
            lock = s.get("lock") or {}
            lines.append(f"{s.get('name')}: {str(s.get('verdict', '?')).upper()}; exit {s.get('exit_code')}; "
                         f"{c.get('passed')} passed, {len(s.get('failing', []))} failing ({len(s.get('new', []))} new, "
                         f"known now passing {len(s.get('known_now_passing', []))}); {c.get('skipped')} skipped; "
                         f"{s.get('seconds')} s; lock {lock.get('class')} waited {lock.get('waited_s')} s, load "
                         f"{lock.get('load_at_start')} → {lock.get('load_at_end')}")
            lines += [f"  NEW {x}" for x in s.get("new", [])]
        lines += [f"  NOT COMPLETE: {x}" for x in e.get("incomplete_reasons", [])]
        if e.get("mutation_declaration"):
            lines.append(f"mutation: none given; declared: {e['mutation_declaration']}")
        if e.get("py311", {}).get("measurement"):
            lines.append(f"py311 measurement: {e['py311']['measurement']}")
        for w in e.get("worktrees", []):
            lines.append(f"worktree {w['path']}: {'unchanged' if w['unchanged'] else 'CHANGED'}")
        lines.append(f"started {e['started']}, finished {e['finished']} ({e['seconds']} s)")
        return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--head", required=True, help="the committed phase tip")
    p.add_argument("--base", required=True, help="the base commit")
    p.add_argument("--repo", type=Path, default=None)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--work-dir", type=Path, required=True, help="scratch, outside every worktree")
    p.add_argument("--base-store", type=Path)
    p.add_argument("--seeds", default="0,1,12345")
    p.add_argument("--steps", default=",".join(STEPS))
    p.add_argument("--py311-workers", type=int, choices=(1, 2), default=1)
    p.add_argument("--py311-measure", action="store_true", help="TH-2: run one process and -n 2, compare")
    p.add_argument("--py311-shards", type=int, default=4,
                   help="balanced parts of the 3.11 run, one container each (plus one per file of py311_solo_files.txt)")
    p.add_argument("--emulator-tests", help="comma-separated test files (default: every file naming the emulator)")
    p.add_argument("--mutation-evidence", type=Path, action="append", default=[])
    p.add_argument("--no-critical-module-changed", metavar="REASON",
                   help="instead of mutation evidence: why no critical module changed in this phase (recorded)")
    p.add_argument("--max-wait", type=float, default=3600.0)
    p.add_argument("--worktree-check", type=Path, action="append", default=None)
    a = p.parse_args(argv)  # a usage error exits 2 (argparse)
    try:
        return _main(a, argv)
    except Exception as err:  # noqa: BLE001 - exit 1 means a new failure, so no crash may reach it (M-2)
        print(f"error: {type(err).__name__}: {err}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("error: interrupted", file=sys.stderr)
        return 2


def _main(a: argparse.Namespace, argv: list[str]) -> int:
    top = _git(Path.cwd(), "rev-parse", "--show-toplevel")
    if top is None and a.repo is None:
        raise InfrastructureError("run from a git checkout, or give --repo")
    top = Path(top) if top else Path(a.repo)  # D3-K8: --repo is enough outside a checkout
    opts = Options(repo=a.repo or top, head=a.head, base=a.base, out_dir=a.out, work_dir=a.work_dir,
                   base_store=a.base_store, seeds=tuple(int(x) for x in a.seeds.split(",") if x),
                   steps=tuple(x for x in a.steps.split(",") if x), py311_workers=a.py311_workers,
                   py311_measure=a.py311_measure, py311_shards=a.py311_shards,
                   emulator_tests=tuple(a.emulator_tests.split(",")) if a.emulator_tests else None,
                   mutation_evidence=tuple(a.mutation_evidence), mutation_declaration=a.no_critical_module_changed,
                   max_wait_s=a.max_wait,
                   worktree_checks=tuple(a.worktree_check or [top]),
                   argv=("python", "-m", "scripts.phase_gate.runner", *argv))
    e = Gate(opts).run()
    return EXIT.get(e["verdict"], 2)


if __name__ == "__main__":
    raise SystemExit(main())
