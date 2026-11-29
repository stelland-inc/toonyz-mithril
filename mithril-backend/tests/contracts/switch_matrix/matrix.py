"""D-01 matrix: the local switch set, each switch flipped alone, and the known interactions, as request digests.

- **Baseline**: every request of the episodes under the exact local switch set (``local_switch_set.json``).
- **Flip**: one registered switch set to the opposite of its local value. Turning one on also turns on its ``needs``;
  turning off a prerequisite of a switch that is on (``app.config``'s prerequisite lists) also turns that switch off,
  since the settings would refuse otherwise. Both are recorded in ``with``, so the interaction is explicit.
- **Pairs**: every ``interacts`` pair of the registry flipped together, and all non-``existing`` switches (the new
  parts) on together. A request two of them both change is an interaction; it must be declared.

A footprint is sparse: only the requests whose digest differs from the baseline (``null`` = no longer sent).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app import config as app_config
from app.config import Settings
from tests.contracts.switch_matrix import harness
from tests.contracts.switch_matrix.registry import SWITCHES, S

HERE = Path(__file__).parent
LOCAL = json.loads((HERE / "local_switch_set.json").read_text(encoding="utf-8"))
GOLDEN_PATH = HERE / "golden.json"
NEW_TOGETHER = "new-parts-together"


def discovered() -> list[str]:
    """Every boolean RC3 / RC4 switch of ``Settings``."""
    return [n for n, f in Settings.model_fields.items()
            if f.annotation is bool and n.endswith("_enabled") and n.startswith(("rc3_", "rc4_"))]


def by_name() -> dict[str, S]:
    return {s.name: s for s in SWITCHES}


def local_values() -> dict[str, Any]:
    """The env lines as ``Settings`` keyword values (fields this code line lacks are left out, as pydantic does)."""
    out: dict[str, Any] = {}
    for key, raw in LOCAL["env"].items():
        name = key.lower()
        if name not in Settings.model_fields:
            continue
        out[name] = raw if name == "rc3_quality_profile" else raw.strip().lower() == "true"
    return out


def resolved(values: dict[str, Any]) -> Settings:
    return harness.build_settings(values)


def _dependents_off(values: dict[str, Any], name: str, base: Settings) -> dict[str, bool]:
    """Switches that are on and need ``name`` (the config's own prerequisite lists): they go off with it."""
    from app.core.app_environment import SANDBOX_SWITCHES

    off: dict[str, bool] = {}
    if name in app_config.V4_STAGING_PREREQUISITES and base.rc3_constrained_staging_v4_enabled:
        off["rc3_constrained_staging_v4_enabled"] = False
    if name in app_config.DIRECTION_READING_PREREQUISITES:
        off.update({s: False for s in SANDBOX_SWITCHES if getattr(base, s)})
    return off


def _needs_on(switch: S, base: Settings) -> dict[str, bool]:
    needs = set(switch.needs)
    if switch.name == "rc3_constrained_staging_v4_enabled":
        needs |= set(app_config.V4_STAGING_PREREQUISITES)
    from app.core.app_environment import SANDBOX_SWITCHES

    if switch.name in SANDBOX_SWITCHES:
        needs |= set(app_config.DIRECTION_READING_PREREQUISITES)
    return {n: True for n in sorted(needs) if not getattr(base, n)}


def flip_values(names: list[str], base_values: dict[str, Any], base: Settings) -> tuple[dict[str, Any], dict[str, bool]]:
    """The values with each of ``names`` flipped from its local value, plus what had to go with them."""
    registry = by_name()
    values = dict(base_values)
    extra: dict[str, bool] = {}
    for name in names:
        target = not getattr(base, name)
        values[name] = target
        extra.update(_needs_on(registry[name], base) if target else _dependents_off(values, name, base))
    for k, v in extra.items():
        if k not in names:
            values[k] = v
    return values, {k: v for k, v in sorted(extra.items()) if k not in names}


def digests(requests: dict[str, str]) -> dict[str, str]:
    return {k: hashlib.sha256(v.encode("utf-8")).hexdigest() for k, v in sorted(requests.items())}


def footprint(base: dict[str, str], other: dict[str, str]) -> dict[str, str | None]:
    names = sorted(set(base) | set(other))
    return {n: other.get(n) for n in names if base.get(n) != other.get(n)}


class Matrix:
    """Runs configurations against one baseline. ``guard`` collects every refused connection over all runs."""

    def __init__(self) -> None:
        self.guard = harness.NetworkGuard()
        self.base_values = local_values()
        self.base_settings = resolved(self.base_values)
        self.baseline = digests(harness.requests_under(self.base_settings, self.guard))

    def run(self, names: list[str]) -> dict[str, Any]:
        values, extra = flip_values(names, self.base_values, self.base_settings)
        entry: dict[str, Any] = {"set": {n: values[n] for n in names}, "with": extra}
        try:
            settings = resolved(values)
        except (ValidationError, ValueError) as exc:
            entry["refused"] = str(exc).splitlines()[0][:300] if not isinstance(exc, ValidationError) else (
                exc.errors()[0].get("msg", "")[:300])
            entry["changed"] = {}
            return entry
        entry["refused"] = None
        entry["changed"] = footprint(self.baseline, digests(harness.requests_under(settings, self.guard)))
        return entry


def pairs() -> list[tuple[str, str]]:
    out = set()
    for s in SWITCHES:
        for other in s.interacts:
            out.add(tuple(sorted((s.name, other))))
    return sorted(out)


def new_parts() -> list[str]:
    return sorted(s.name for s in SWITCHES if s.stream != "existing")


def pair_key(a: str, b: str) -> str:
    return f"{a}+{b}"


def overlapping(entry: dict[str, Any], singles: list[dict[str, Any]]) -> list[str]:
    """Requests a combination changes differently from every single flip that touched them: an interaction."""
    out = []
    for name, digest in entry["changed"].items():
        alone = [s["changed"][name] for s in singles if name in s["changed"]]
        if len(alone) != 1 or alone[0] != digest:
            out.append(name)
    return sorted(out)


def compute(golden: dict[str, Any] | None = None, only_new: bool = False) -> dict[str, Any]:
    """The whole matrix. With ``only_new``, entries already in ``golden`` are kept as they are, not recomputed."""
    m = Matrix()
    golden = golden or {}
    flips: dict[str, Any] = {}
    for s in SWITCHES:
        if only_new and s.name in (golden.get("flips") or {}):
            flips[s.name] = golden["flips"][s.name]
            continue
        flips[s.name] = m.run([s.name])
    combos: dict[str, Any] = {}
    for a, b in pairs():
        key = pair_key(a, b)
        if only_new and key in (golden.get("combinations") or {}):
            combos[key] = golden["combinations"][key]
            continue
        entry = m.run([a, b])
        entry["interaction"] = overlapping(entry, [flips[a], flips[b]])
        combos[key] = entry
    news = new_parts()
    if len(news) > 1:
        entry = m.run(news)
        entry["interaction"] = overlapping(entry, [flips[n] for n in news])
        combos[f"{NEW_TOGETHER}:{'+'.join(news)}"] = entry
    return {
        "_comment": ("D-01 switch matrix: SHA-256 of every request built from the episodes under the exact local "
                     "switch set (baseline), and what changes when each switch is flipped (flips) or flipped "
                     "together with another (combinations). Written by tests/test_rc3_switch_matrix.py; never edit "
                     "by hand. --write-new adds missing switches and changes nothing recorded."),
        "localSwitchSet": LOCAL["capturedAt"],
        "baseline": m.baseline,
        "flips": flips,
        "combinations": combos,
        "networkAttempts": m.guard.attempts,
    }
