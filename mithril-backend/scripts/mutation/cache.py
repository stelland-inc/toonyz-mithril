"""The result cache, under the owner's cache policy (i) (X-E point 2, 2026-11-27).

- Cached results are allowed **only** for step-end diff-scoped campaigns and for re-runs after remediation.
- **Phase-end full campaigns always run fresh**: ``--phase-end`` refuses a cache directory, and a full campaign takes one
  only when it is declared a re-run after remediation.
- The key is the SHA-256 of all of: the tool version and operator set; the mutant (kind, walk index, detail) and the
  SHA-256 of the mutated source; the enclosing scope's hash and the module's SHA-256; the selected test files' hashes;
  the hashes of the conftest, helper, fixture and imported files (``support.py``); the test interpreter's version and
  its installed distributions; ``requirements.txt`` and ``pyproject.toml``; the pytest arguments, seed, environment
  profile and guard limits. Any change to any of them misses, so the affected mutants run again.
- Only results the tests decided are kept: killed by a failing test (exit 1) or by a collection error (exit 2 whose
  output shows the collection error), or survived (exit 0). Never cached:
  - a guard kill (timeout, memory cap, output cap): it can depend on the machine's load, so it always runs again;
  - an infrastructure result (a signal from outside, a launcher backstop, the launcher's error 125, an interrupted
    pytest, pytest exit 3/4/5), and the result of its re-run: never stored (reviews M-1, N-1, N-2).
- The unmodified original always runs fresh: a cached campaign still proves its tests pass first.
- Every entry stores its full key material and is checked against it when read.

There is no default cache directory: a campaign uses a cache only when ``--cache-dir`` names one.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

from .sandbox import digest

SCHEMA = "mithril-mutation-cache/v1"
CACHEABLE_BY = ("tests", "collection", "import error")  # deterministic results only


class CachePolicyError(ValueError):
    pass


def check_policy(*, scope: str, phase_end: bool, rerun_after_remediation: bool, cache_dir: str | Path | None) -> str:
    """Raise ``CachePolicyError`` for a campaign the policy does not allow; else return why the cache is used or not."""
    if scope not in ("full", "diff"):
        raise CachePolicyError(f"unknown scope {scope!r}")
    if phase_end and scope != "full":
        raise CachePolicyError("a phase-end campaign is a full campaign (--scope full)")
    if phase_end and rerun_after_remediation:
        raise CachePolicyError("a phase-end campaign is not a re-run after remediation")
    if cache_dir is None:
        return "fresh: no cache directory given"
    if phase_end:
        raise CachePolicyError("phase-end full mutation campaigns always run fresh, without cached results "
                               "(cache policy (i)); drop --cache-dir")
    if scope == "full" and not rerun_after_remediation:
        raise CachePolicyError("cached results are allowed only for step-end diff-scoped campaigns and re-runs after "
                               "remediation (cache policy (i)); use --scope diff, or --rerun-after-remediation")
    return "cache allowed: " + ("diff-scoped step-end campaign" if scope == "diff" else "re-run after remediation")


def key_of(material: dict) -> str:
    return digest(material)


class Cache:
    def __init__(self, directory: str | Path):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.hits = self.misses = self.writes = self.rejected = 0

    def _path(self, key: str) -> Path:
        return self.dir / key[:2] / f"{key}.json"

    def get(self, key: str, material: dict) -> dict | None:
        path = self._path(key)
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.misses += 1
            return None
        if entry.get("schema") != SCHEMA or entry.get("key") != key or entry.get("material") != material \
                or key_of(entry.get("material", {})) != key or entry.get("result", {}).get("outcome") not in (
                "killed", "survived") or entry.get("result", {}).get("by") not in CACHEABLE_BY:
            self.rejected += 1
            self.misses += 1
            return None
        self.hits += 1
        return entry

    def put(self, key: str, material: dict, result: dict, campaign: str) -> bool:
        if result.get("outcome") not in ("killed", "survived") or result.get("by") not in CACHEABLE_BY:
            return False  # guard kills, infrastructure results and anything else are never cached
        entry = {"schema": SCHEMA, "key": key, "material": material, "result": result, "campaign": campaign,
                 "stored": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(entry, fh, sort_keys=True)
        os.replace(tmp, path)
        self.writes += 1
        return True

    def stats(self) -> dict:
        return {"dir": str(self.dir), "hits": self.hits, "misses": self.misses, "writes": self.writes,
                "rejected": self.rejected}
