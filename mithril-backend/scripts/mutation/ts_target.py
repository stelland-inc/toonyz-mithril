"""A TypeScript campaign target (X-E stage 2): the paths to archive, the vitest files that must kill the mutants, and
the mutants themselves, declared one by one.

A TypeScript target spec is a TOML file::

    [target]
    name = "r1-video-routes"
    engine = "typescript"
    paths = ["src", "vitest.config.ts", "tsconfig.json", "package.json", "package-lock.json"]  # from the repo root
    tests = ["src/app/api/video/delete/route.test.ts"]                                      # from the repo root
    runner_args = ["--maxWorkers=2"]            # extra ``vitest run`` arguments
    seed = 0

    [guard]
    mem_cap_mb = 3072
    timeout_s = 240
    poll_s = 0.5

    [[mutant]]
    label = "video/delete: owner check removed"
    file = "src/app/api/video/delete/route.ts"
    old = "if (!(await canWriteProject(session, projectId))) {"
    new = "if (false) {"
    # occurrence = 2   # only when ``old`` occurs more than once: which one (1-based)

**Mutants are declared, never generated or classified by the tool.** Each one is an exact text replacement in one
file of the copy. The ``old`` text must occur in the commit exactly once, or exactly ``occurrence`` must be named;
otherwise the campaign stops before any mutant runs. A target spec is not the critical-module inventory: the
inventory is the owner's reviewed list; this tool reads targets and never decides which modules are critical.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .target import Guard, TargetError, _relative

DEFAULT_PATHS = ("src", "vitest.config.ts", "tsconfig.json", "package.json", "package-lock.json")
MAX_WORKERS = re.compile(r"^--maxWorkers=(\d+)$")


@dataclass(frozen=True)
class Mutant:
    label: str
    file: str
    old: str
    new: str
    occurrence: int | None = None

    def as_record(self) -> dict:
        return {"label": self.label, "file": self.file, "old": self.old, "new": self.new,
                "occurrence": self.occurrence}


@dataclass(frozen=True)
class TsTarget:
    name: str
    paths: tuple[str, ...]
    tests: tuple[str, ...]
    mutants: tuple[Mutant, ...]
    runner_args: tuple[str, ...] = ()
    seed: int = 0
    guard: Guard = field(default_factory=lambda: Guard(mem_cap_mb=3072, timeout_s=240.0, poll_s=0.5))
    spec_path: str | None = None
    spec_sha256: str | None = None

    @property
    def files(self) -> tuple[str, ...]:
        return tuple(sorted({m.file for m in self.mutants}))

    def max_workers(self) -> int | None:  # informational; the engine checks every form (ts_campaign.effective_runner_args)
        found = [int(m.group(1)) for a in self.runner_args if (m := MAX_WORKERS.match(a))]
        return found[-1] if found else None

    def as_record(self) -> dict:
        return {"name": self.name, "engine": "typescript", "paths": list(self.paths), "tests": list(self.tests),
                "module": ", ".join(self.files), "files": list(self.files), "mutants": len(self.mutants),
                "runner_args": list(self.runner_args), "seed": self.seed,
                "guard": {"mem_cap_mb": self.guard.mem_cap_mb, "timeout_s": self.guard.timeout_s,
                          "poll_s": self.guard.poll_s},
                "spec_path": self.spec_path, "spec_sha256": self.spec_sha256}


def _covered(path: str, paths: tuple[str, ...]) -> bool:
    return any(path == p or path.startswith(p.rstrip("/") + "/") for p in paths)


def load_ts_target(path: str | Path) -> TsTarget:
    path = Path(path)
    raw = path.read_bytes()
    data = tomllib.loads(raw.decode("utf-8"))
    t = data.get("target")
    if not isinstance(t, dict):
        raise TargetError(f"{path}: no [target] table")
    if t.get("engine") != "typescript":
        raise TargetError(f"{path}: [target] engine must be \"typescript\"")
    unknown = set(t) - {"name", "engine", "paths", "tests", "runner_args", "seed"}
    if unknown:
        raise TargetError(f"{path}: unknown [target] keys {sorted(unknown)}")
    unknown = set(data) - {"target", "guard", "mutant"}
    if unknown:
        raise TargetError(f"{path}: unknown tables {sorted(unknown)}")
    g = data.get("guard", {})
    if set(g) - {"mem_cap_mb", "timeout_s", "poll_s"}:
        raise TargetError(f"{path}: unknown [guard] keys {sorted(set(g) - {'mem_cap_mb', 'timeout_s', 'poll_s'})}")
    guard = Guard(mem_cap_mb=int(g.get("mem_cap_mb", 3072)), timeout_s=float(g.get("timeout_s", 240)),
                  poll_s=float(g.get("poll_s", 0.5)))
    if not (0 < guard.mem_cap_mb <= 8192 and 0 < guard.timeout_s <= 3600 and 0.01 <= guard.poll_s <= 1):
        raise TargetError(f"{path}: guard limits out of range: {guard}")
    paths = tuple(_relative(str(x), "a path") for x in t.get("paths", DEFAULT_PATHS))
    tests = tuple(_relative(str(x), "a test path") for x in t.get("tests", []))
    if not tests:
        raise TargetError(f"{path}: a target needs at least one test file")
    for x in tests:
        if not _covered(x, paths):
            raise TargetError(f"{path}: the test {x} is not inside the archived paths {list(paths)}")
    mutants = []
    for n, m in enumerate(data.get("mutant", []), 1):
        if set(m) - {"label", "file", "old", "new", "occurrence"}:
            raise TargetError(f"{path}: mutant {n}: unknown keys {sorted(set(m) - {'label', 'file', 'old', 'new', 'occurrence'})}")
        for key in ("label", "file", "old", "new"):
            if not isinstance(m.get(key), str):
                raise TargetError(f"{path}: mutant {n}: {key} must be a string")
        if not m["label"].strip() or not m["old"]:
            raise TargetError(f"{path}: mutant {n}: an empty label or old text")
        if m["old"] == m["new"]:
            raise TargetError(f"{path}: mutant {n} ({m['label']}): old and new are the same text")
        file = _relative(m["file"], "a mutant's file")
        if not _covered(file, paths):
            raise TargetError(f"{path}: mutant {n} ({m['label']}): {file} is not inside the archived paths")
        if file in tests:
            raise TargetError(f"{path}: mutant {n} ({m['label']}): mutates a test file")
        occ = m.get("occurrence")
        if occ is not None and (not isinstance(occ, int) or occ < 1):
            raise TargetError(f"{path}: mutant {n} ({m['label']}): occurrence must be a positive integer")
        mutants.append(Mutant(m["label"], file, m["old"], m["new"], occ))
    if not mutants:
        raise TargetError(f"{path}: a target needs at least one [[mutant]]")
    labels = [m.label for m in mutants]
    if len(set(labels)) != len(labels):
        raise TargetError(f"{path}: duplicate mutant labels")
    return TsTarget(name=str(t.get("name") or path.stem), paths=paths, tests=tests, mutants=tuple(mutants),
                    runner_args=tuple(str(a) for a in t.get("runner_args", [])), seed=int(t.get("seed", 0)),
                    guard=guard, spec_path=str(path.resolve()), spec_sha256=hashlib.sha256(raw).hexdigest())
