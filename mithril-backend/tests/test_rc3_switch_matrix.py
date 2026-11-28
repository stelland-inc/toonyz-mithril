"""D-01 (M0, extends S3-008): the combined-switch test.

Every request of the recorded / QA-S1 episodes (``tests/contracts/switch_matrix``) is built under the exact local
switch set, then with each RC3 / RC4 switch flipped, then with the known interactions flipped together. Offline and $0:
every provider, storage, Redis and Firestore entry point is a recording fake and the socket layer refuses connections.

What it proves:
- **Off = byte-identical for every part:** the baseline (the local set, so every new part off) matches the golden
  request by request. A new switch that is off by default must leave all of it unchanged.
- Each switch's **footprint** (the requests it changes, flipped alone) matches the golden, so a switch that starts to
  reach requests it did not reach before is caught.
- **Known interactions are flagged:** every flip that has to take another switch with it says so (``with``), every
  declared pair is recorded together, and a request that two new parts both change must be declared in the registry.
- Nothing is ever sent: no connection is attempted in any configuration.

Adding a switch: one line in ``tests/contracts/switch_matrix/registry.py``, then

    python -m tests.test_rc3_switch_matrix --write-new

which records only what is missing. ``--rewrite`` rewrites everything, baseline included: only for a deliberate,
recorded change of a request, never to make a failure pass.
"""

from __future__ import annotations

import json
import sys
from typing import Any

import pytest

from app.config import Settings
from tests.contracts.switch_matrix import matrix as mx
from tests.contracts.switch_matrix.registry import SWITCHES


@pytest.fixture(scope="module")
def golden() -> dict[str, Any]:
    return json.loads(mx.GOLDEN_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def current() -> dict[str, Any]:
    return mx.compute()


# --- the registry -------------------------------------------------------------------------------------------------


def test_every_switch_of_settings_has_a_registry_line():
    missing = sorted(set(mx.discovered()) - {s.name for s in SWITCHES})
    assert missing == [], f"add one line per switch to tests/contracts/switch_matrix/registry.py: {missing}"


def test_every_registry_line_names_a_real_switch_once():
    names = [s.name for s in SWITCHES]
    assert len(names) == len(set(names)), "a switch is registered twice"
    unknown = sorted(set(names) - set(mx.discovered()))
    assert unknown == [], f"registry lines for switches Settings does not have: {unknown}"
    for s in SWITCHES:
        assert s.stream, s.name
        assert set(s.needs) | set(s.interacts) <= set(names), f"{s.name} names an unregistered switch"


def test_every_new_part_is_off_by_default():
    """A new part (any stream but ``existing``) must be off unless turned on: the baseline is its off state."""
    for s in SWITCHES:
        if s.stream != "existing":
            assert Settings.model_fields[s.name].default is False, s.name


# --- the local switch set -----------------------------------------------------------------------------------------


def test_the_local_switch_set_holds_only_switch_lines():
    env = mx.LOCAL["env"]
    assert env and all(k.endswith("_ENABLED") or k == "RC3_QUALITY_PROFILE" for k in env)
    assert all(v in ("true", "false") for k, v in env.items() if k != "RC3_QUALITY_PROFILE")


def test_the_local_switch_set_builds_valid_settings():
    settings = mx.resolved(mx.local_values())
    assert settings.rc3_quality_profile == mx.LOCAL["env"]["RC3_QUALITY_PROFILE"]
    ignored = sorted(k for k in mx.LOCAL["env"] if k.lower() not in Settings.model_fields)
    assert ignored == mx.LOCAL["notSettingsFields"]


def test_a_switch_set_explicitly_off_resolves_exactly_as_the_local_set():
    """Off = off: writing every locally-off switch as an explicit ``false`` changes no setting, so no request."""
    base = mx.resolved(mx.local_values())
    explicit = dict(mx.local_values())
    for s in SWITCHES:
        if not getattr(base, s.name):
            explicit[s.name] = False
    again = mx.resolved(explicit)
    assert {n: getattr(again, n) for n in Settings.model_fields} == {n: getattr(base, n) for n in Settings.model_fields}


# --- the matrix ---------------------------------------------------------------------------------------------------


def test_no_configuration_attempts_a_connection(current):
    assert current["networkAttempts"] == []


def test_the_baseline_is_byte_identical_to_the_golden(current, golden):
    """Off = byte-identical for every part, under the exact local switch set."""
    assert sorted(current["baseline"]) == sorted(golden["baseline"]), "the set of requests changed"
    changed = sorted(n for n in golden["baseline"] if current["baseline"][n] != golden["baseline"][n])
    assert changed == [], f"requests changed with every new part off: {changed}"


def test_the_baseline_reaches_every_stage(current):
    names = current["baseline"]
    for prefix in ("text.system.", "text.user.01.", "text.user.03.", "text.user.05.",
                   "frame.draw.", "frame.redraw.", "video_request.", "clip.silent_draft.", "clip.voiced."):
        assert any(n.startswith(prefix) for n in names), prefix
    assert sum(n.endswith(".image") for n in names) == 24, "every keyframe draw and redraw sends an image request"
    assert sum(n.endswith(".video") and ".silent_draft." in n for n in names) == 12, "every silent clip is submitted"


def test_every_registered_switch_has_a_recorded_footprint(golden):
    missing = sorted({s.name for s in SWITCHES} - set(golden["flips"]))
    assert missing == [], f"record the new switches: python -m tests.test_rc3_switch_matrix --write-new ({missing})"


@pytest.mark.parametrize("name", [s.name for s in SWITCHES])
def test_each_switch_changes_exactly_its_recorded_requests(name, current, golden):
    if name not in golden["flips"]:
        pytest.skip("not recorded yet (see test_every_registered_switch_has_a_recorded_footprint)")
    assert current["flips"][name] == golden["flips"][name]


def test_every_declared_combination_is_recorded(current, golden):
    assert sorted(current["combinations"]) == sorted(golden["combinations"]), (
        "run python -m tests.test_rc3_switch_matrix --write-new")
    for key, entry in current["combinations"].items():
        assert entry == golden["combinations"][key], key


def test_requests_two_new_parts_both_change_are_declared_interactions(current):
    """A request that two new parts change, where together it differs from each alone, is an interaction: it must be
    declared (``interacts``) on one of the two lines, so it is tested as a pair."""
    declared = set(mx.pairs())
    news = mx.new_parts()
    undeclared = []
    for i, a in enumerate(news):
        for b in news[i + 1:]:
            shared = set(current["flips"][a]["changed"]) & set(current["flips"][b]["changed"])
            if shared and tuple(sorted((a, b))) not in declared:
                undeclared.append((a, b, sorted(shared)[:3]))
    assert undeclared == [], f"declare these interactions in the registry: {undeclared}"


def _write(only_new: bool) -> None:
    old = json.loads(mx.GOLDEN_PATH.read_text(encoding="utf-8")) if mx.GOLDEN_PATH.exists() else None
    new = mx.compute(old, only_new=only_new)
    if new["networkAttempts"]:
        raise SystemExit(f"refused: a configuration attempted a connection {new['networkAttempts'][:3]}")
    if only_new and old is not None and new["baseline"] != old["baseline"]:
        changed = sorted(n for n in set(old["baseline"]) | set(new["baseline"])
                         if old["baseline"].get(n) != new["baseline"].get(n))
        raise SystemExit(f"refused: the baseline changed ({len(changed)} requests, e.g. {changed[:5]}). A new part must "
                         "leave every request unchanged while off; --rewrite only for a recorded, deliberate change.")
    mx.GOLDEN_PATH.write_text(json.dumps(new, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    added = sorted(set(new["flips"]) - set((old or {}).get("flips") or {}))
    print(f"wrote {mx.GOLDEN_PATH.name}: {len(new['baseline'])} requests, {len(new['flips'])} switches "
          f"({len(added)} new), {len(new['combinations'])} combinations")


if __name__ == "__main__":
    import logging

    logging.disable(logging.CRITICAL)
    if "--write-new" in sys.argv:
        _write(only_new=True)
    elif "--rewrite" in sys.argv:
        _write(only_new=False)
    else:
        raise SystemExit("usage: python -m tests.test_rc3_switch_matrix --write-new | --rewrite")
