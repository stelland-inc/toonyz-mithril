"""Tests for the targeted per-unit reroll harness (issue #664)."""

import anyio
import pytest

from app.core.qa_reroll import (
    RerollTarget,
    UnitRerollResult,
    run_targeted_reroll,
    select_reroll_targets,
)


def _fail_item(name, violations, label=None):
    return {
        "item": name,
        "label": label or name,
        "status": "fail",
        "metrics": {"violations": violations, "violation_count": len(violations)},
    }


# ---------------------------------------------------------------------------
# select_reroll_targets
# ---------------------------------------------------------------------------


def test_empty_rules_selects_nothing():
    items = [_fail_item("banned_words", [{"clip": 1}])]
    assert select_reroll_targets(items, frozenset()) == []


def test_selects_only_opted_in_failed_rules():
    items = [
        _fail_item("banned_words", [{"clip": 1}]),
        _fail_item("invalid_shot_size", [{"clip": 2}]),
        {"item": "banned_words_passing", "status": "pass", "metrics": {}},
    ]
    targets = select_reroll_targets(items, {"banned_words"})
    assert len(targets) == 1
    assert targets[0].rule_item == "banned_words"
    assert targets[0].violations == [{"clip": 1}]


def test_passing_and_na_rules_never_selected():
    items = [
        {"item": "banned_words", "status": "pass", "metrics": {}},
        {"item": "invalid_shot_size", "status": "not_applicable", "metrics": {}},
    ]
    assert select_reroll_targets(items, {"banned_words", "invalid_shot_size"}) == []


def test_missing_metrics_yields_empty_violations():
    items = [{"item": "banned_words", "status": "fail"}]
    targets = select_reroll_targets(items, {"banned_words"})
    assert targets[0].violations == []


# ---------------------------------------------------------------------------
# run_targeted_reroll
# ---------------------------------------------------------------------------


async def _driver(targets, key_of, reroll, passes, cap):
    return await run_targeted_reroll(
        targets=targets,
        unit_key_of=key_of,
        reroll_unit=reroll,
        unit_passes=passes,
        max_attempts=cap,
    )


def test_passes_first_attempt():
    calls = []

    async def reroll(key, label, attempt):
        calls.append((key, attempt))

    targets = [RerollTarget("banned_words", "Banned words", [{"clip": 1}])]
    results = anyio.run(_driver, targets, lambda v: v["clip"], reroll,
                        lambda k: True, 2)
    assert results == [UnitRerollResult(1, "banned_words", 1, True)]
    assert calls == [(1, 1)]


def test_exhausts_then_gives_up_without_raising():
    attempts = {"n": 0}

    async def reroll(key, label, attempt):
        attempts["n"] += 1

    targets = [RerollTarget("banned_words", "Banned words", [{"clip": 4}])]
    results = anyio.run(_driver, targets, lambda v: v["clip"], reroll,
                        lambda k: False, 2)
    assert attempts["n"] == 2  # capped
    assert results == [UnitRerollResult(4, "banned_words", 2, False)]


def test_passes_on_second_attempt():
    state = {"n": 0}

    async def reroll(key, label, attempt):
        state["n"] = attempt

    def passes(key):
        return state["n"] >= 2

    targets = [RerollTarget("banned_words", "Banned words", [{"clip": 3}])]
    results = anyio.run(_driver, targets, lambda v: v["clip"], reroll, passes, 2)
    assert results == [UnitRerollResult(3, "banned_words", 2, True)]


def test_same_unit_same_rule_rerolled_once():
    calls = []

    async def reroll(key, label, attempt):
        calls.append(key)

    # two violation rows for the same clip under one rule
    targets = [RerollTarget("banned_words", "Banned words",
                            [{"clip": 1}, {"clip": 1}])]
    results = anyio.run(_driver, targets, lambda v: v["clip"], reroll,
                        lambda k: True, 2)
    assert calls == [1]  # deduped
    assert len(results) == 1


def test_reroll_exception_counts_as_non_pass_and_continues():
    async def reroll(key, label, attempt):
        raise RuntimeError("provider blew up")

    targets = [RerollTarget("banned_words", "Banned words", [{"clip": 9}])]
    results = anyio.run(_driver, targets, lambda v: v["clip"], reroll,
                        lambda k: False, 2)
    assert results == [UnitRerollResult(9, "banned_words", 2, False)]


def test_bad_unit_key_skips_unit():
    async def reroll(key, label, attempt):
        raise AssertionError("should not be called")

    def key_of(v):
        raise KeyError("no clip field")

    targets = [RerollTarget("banned_words", "Banned words", [{"oops": 1}])]
    results = anyio.run(_driver, targets, key_of, reroll, lambda k: True, 2)
    assert results == []


def test_multiple_units_across_rules():
    order = []

    async def reroll(key, label, attempt):
        order.append((label, key))

    targets = [
        RerollTarget("banned_words", "Banned words", [{"clip": 1}, {"clip": 2}]),
        RerollTarget("invalid_shot_size", "Invalid shot size", [{"clip": 2}]),
    ]
    results = anyio.run(_driver, targets, lambda v: v["clip"], reroll,
                        lambda k: True, 2)
    # clip 2 rerolled under both rules (different rule => not deduped)
    assert order == [("Banned words", 1), ("Banned words", 2),
                     ("Invalid shot size", 2)]
    assert len(results) == 3
