"""Cache policy (i), cache entries, and the read-only equivalence register."""

from __future__ import annotations

import json

import pytest

from scripts.mutation.cache import Cache, CachePolicyError, check_policy, key_of
from scripts.mutation.operators import Site
from scripts.mutation.register import RegisterError, load_register, match


@pytest.mark.parametrize("scope,phase_end,rerun,cache", [
    ("full", True, False, "c"),      # phase end: always fresh
    ("full", False, False, "c"),     # a full campaign that is not a re-run after remediation
    ("diff", True, False, None),     # a phase-end campaign is a full campaign
    ("full", True, True, None),      # a phase end is not a re-run
])
def test_the_policy_refuses(scope, phase_end, rerun, cache, tmp_path):
    with pytest.raises(CachePolicyError):
        check_policy(scope=scope, phase_end=phase_end, rerun_after_remediation=rerun,
                     cache_dir=tmp_path / cache if cache else None)


@pytest.mark.parametrize("scope,rerun", [("diff", False), ("full", True), ("diff", True)])
def test_the_policy_allows(scope, rerun, tmp_path):
    assert check_policy(scope=scope, phase_end=False, rerun_after_remediation=rerun,
                        cache_dir=tmp_path).startswith("cache allowed")


def test_no_cache_directory_is_always_fresh():
    assert check_policy(scope="full", phase_end=True, rerun_after_remediation=False, cache_dir=None).startswith("fresh")


def test_entries_round_trip_and_any_key_change_misses(tmp_path):
    cache = Cache(tmp_path)
    material = {"site": {"kind": "cmp", "index": 3}, "tests": {"t.py": "aa"}, "support": {"conftest.py": "bb"}}
    result = {"outcome": "killed", "by": "tests", "exit_code": 1, "seconds": 0.3, "peak_mb": 40}
    assert cache.put(key_of(material), material, result, "c1")
    assert cache.get(key_of(material), material)["result"] == result
    for change in ({"tests": {"t.py": "ab"}}, {"support": {"conftest.py": "bc"}}, {"site": {"kind": "cmp", "index": 4}}):
        other = {**material, **change}
        assert cache.get(key_of(other), other) is None


def test_guard_kills_are_never_cached(tmp_path):
    cache = Cache(tmp_path)
    m = {"x": 1}
    assert not cache.put(key_of(m), m, {"outcome": "killed", "by": "guard:timeout", "exit_code": -9,
                                        "seconds": 60, "peak_mb": 50}, "c1")
    assert cache.get(key_of(m), m) is None


def test_a_tampered_entry_is_rejected(tmp_path):
    cache = Cache(tmp_path)
    m = {"x": 1}
    cache.put(key_of(m), m, {"outcome": "survived", "by": "tests", "exit_code": 0, "seconds": 1, "peak_mb": 1}, "c")
    path = next(tmp_path.rglob("*.json"))
    entry = json.loads(path.read_text())
    entry["material"]["x"] = 2
    path.write_text(json.dumps(entry))
    assert cache.get(key_of(m), m) is None
    assert cache.rejected == 1


def _site(kind="const", local=2, scope="f"):
    return Site(kind=kind, index=10, detail="L3 constant 1", line=3, scope=scope, local=local)


def _register(tmp_path, **entry):
    e = {"scope": "f", "scope_sha256": "h1", "kind": "const", "local": 2, "detail": "L3 constant 1",
         "reason": "the value is never read", "checked_by": "reviewer", "date": "2026-11-28", **entry}
    p = tmp_path / "reg.json"
    p.write_text(json.dumps({"schema": "mithril-equivalence-register/v1", "module": "m.py", "entries": [e]}))
    return load_register(p)


def test_a_register_entry_matches_only_while_its_scope_is_unchanged(tmp_path):
    reg = _register(tmp_path)
    assert match(reg, _site(), "h1")[0] is not None
    current, stale = match(reg, _site(), "h2")
    assert current is None and stale is not None
    assert match(reg, _site(local=3), "h1") == (None, None)


def test_a_register_entry_needs_a_reason_and_a_checker(tmp_path):
    with pytest.raises(RegisterError):
        _register(tmp_path, reason=" ")
    with pytest.raises(RegisterError):
        _register(tmp_path, checked_by="")
