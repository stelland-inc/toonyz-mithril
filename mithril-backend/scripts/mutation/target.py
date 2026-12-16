"""A campaign target: one module, the tests that must kill its mutants, and how to run them.

A target spec is a small TOML file::

    [target]
    name = "m1-5-import"
    backend_dir = "mithril-backend"              # inside the repository; the part of the tree that is archived
    module = "app/core/rc3_step3_import.py"      # relative to backend_dir
    tests = ["tests/test_rc3_step3_import.py"]   # relative to backend_dir
    support = []                                 # extra globs (relative to backend_dir) that also key the cache
    message_calls = [{name = "ImportRefused", nargs = 2, arg = 1}]
    seed = 0
    pytest_args = ["-x", "-q", "-p", "no:cacheprovider"]
    equivalence_register = ""                    # optional; relative to the spec file
    diff_granularity = "member"                  # optional; "module" keeps tool 1.2.0's diff scope (see scope.py)

    [guard]
    mem_cap_mb = 1536
    timeout_s = 60
    poll_s = 0.1

A target spec is not the critical-module inventory. The inventory (X-C, R1-a) is the owner's explicit, reviewed list;
this tool reads targets, it never decides which modules are critical.
"""

from __future__ import annotations

import hashlib
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .operators import MessageCall
from .scope import DEFAULT_GRANULARITY, GRANULARITIES

DEFAULT_PYTEST_ARGS = ("-x", "-q", "-p", "no:cacheprovider")


@dataclass(frozen=True)
class Guard:
    mem_cap_mb: int = 1536
    timeout_s: float = 60.0
    poll_s: float = 0.1


@dataclass(frozen=True)
class Target:
    name: str
    module: str
    tests: tuple[str, ...]
    backend_dir: str = "mithril-backend"
    support: tuple[str, ...] = ()
    message_calls: tuple[MessageCall, ...] = ()
    seed: int = 0
    pytest_args: tuple[str, ...] = DEFAULT_PYTEST_ARGS
    equivalence_register: str | None = None
    diff_granularity: str = DEFAULT_GRANULARITY
    guard: Guard = field(default_factory=Guard)
    spec_path: str | None = None
    spec_sha256: str | None = None

    def as_record(self) -> dict:
        return {
            "name": self.name, "backend_dir": self.backend_dir, "module": self.module, "tests": list(self.tests),
            "support": list(self.support),
            "message_calls": [{"name": m.name, "nargs": m.nargs, "arg": m.arg} for m in self.message_calls],
            "seed": self.seed, "pytest_args": list(self.pytest_args),
            "equivalence_register": self.equivalence_register, "diff_granularity": self.diff_granularity,
            "guard": {"mem_cap_mb": self.guard.mem_cap_mb, "timeout_s": self.guard.timeout_s,
                      "poll_s": self.guard.poll_s},
            "spec_path": self.spec_path, "spec_sha256": self.spec_sha256,
        }


class TargetError(ValueError):
    pass


def _relative(value: str, what: str) -> str:
    p = Path(value)
    if not value or p.is_absolute() or ".." in p.parts:
        raise TargetError(f"{what} must be a relative path inside the tree, not {value!r}")
    return value


def load_target(path: str | Path) -> Target:
    path = Path(path)
    raw = path.read_bytes()
    data = tomllib.loads(raw.decode("utf-8"))
    t = data.get("target")
    if not isinstance(t, dict):
        raise TargetError(f"{path}: no [target] table")
    unknown = set(t) - {"name", "backend_dir", "module", "tests", "support", "message_calls", "seed", "pytest_args",
                        "equivalence_register", "diff_granularity"}
    if unknown:
        raise TargetError(f"{path}: unknown [target] keys {sorted(unknown)}")
    g = data.get("guard", {})
    unknown = set(g) - {"mem_cap_mb", "timeout_s", "poll_s"}
    if unknown:
        raise TargetError(f"{path}: unknown [guard] keys {sorted(unknown)}")
    tests = tuple(_relative(x, "a test path") for x in t.get("tests", []))
    if not tests:
        raise TargetError(f"{path}: a target needs at least one test file")
    register = t.get("equivalence_register") or None
    if register:
        register = str((path.parent / register).resolve())
    granularity = str(t.get("diff_granularity", DEFAULT_GRANULARITY))
    if granularity not in GRANULARITIES:
        raise TargetError(f"{path}: diff_granularity must be one of {list(GRANULARITIES)}, not {granularity!r}")
    guard = Guard(mem_cap_mb=int(g.get("mem_cap_mb", 1536)), timeout_s=float(g.get("timeout_s", 60)),
                  poll_s=float(g.get("poll_s", 0.1)))
    if not (0 < guard.mem_cap_mb <= 8192 and 0 < guard.timeout_s <= 3600 and 0.01 <= guard.poll_s <= 1):
        raise TargetError(f"{path}: guard limits out of range: {guard}")
    return Target(
        name=str(t.get("name") or path.stem),
        backend_dir=_relative(str(t.get("backend_dir", "mithril-backend")), "backend_dir"),
        module=_relative(str(t["module"]), "module"),
        tests=tests,
        support=tuple(_relative(x, "a support glob") for x in t.get("support", [])),
        message_calls=tuple(MessageCall(str(m["name"]), int(m["nargs"]), int(m["arg"]))
                            for m in t.get("message_calls", [])),
        seed=int(t.get("seed", 0)),
        pytest_args=tuple(str(a) for a in t.get("pytest_args", DEFAULT_PYTEST_ARGS)),
        equivalence_register=register,
        diff_granularity=granularity,
        guard=guard,
        spec_path=str(path.resolve()),
        spec_sha256=hashlib.sha256(raw).hexdigest(),
    )
