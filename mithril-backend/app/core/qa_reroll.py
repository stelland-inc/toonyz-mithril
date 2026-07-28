"""Targeted per-unit reroll harness for deterministic QA violations (issue #664).

Part of #657 (QA Loop). The observe-only QA gates (#658-663) attach a
non-blocking `qa_report` to a completed job. This module is the *remediation*
side: for deterministic (zero-false-positive) violations that cannot be fixed
in code, re-call the LLM for the offending unit only (one scene / clip /
entity) instead of regenerating the whole job.

Design (mirrors the PropDesigner drift-retry pattern):
  - Pure orchestration, no genai / no credits / no I/O. The handler supplies
    callbacks that actually re-call the model and re-check a single unit.
  - Measure-first: a handler passes its own `REROLL_RULES` set. Until real
    violation-rate data justifies a rule, that set stays EMPTY and this harness
    selects zero targets and does nothing. Adding a rule's `item` name to the
    set is the single-line switch that turns reroll on for it.
  - Capped attempts (default 2). On exhaustion the unit is left as-is and stays
    flagged in the rebuilt `qa_report` for human review — the job never fails.
  - Never raises out: a failing reroll callback is caught and counted as a
    non-passing attempt so remediation can never gate a job.

Only wire deterministic rules here. Never reroll off an AI-judge signal.
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Hashable

logger = logging.getLogger(__name__)

DEFAULT_MAX_ATTEMPTS = 2


@dataclass
class RerollTarget:
    """A failed QA rubric item that is eligible for reroll."""

    rule_item: str
    rule_label: str
    violations: list[dict] = field(default_factory=list)


@dataclass
class UnitRerollResult:
    """Outcome of rerolling a single unit against a single rule."""

    unit_key: Hashable
    rule_item: str
    attempts: int
    passed: bool


def select_reroll_targets(
    qa_items: list[dict],
    reroll_rules: set[str] | frozenset[str],
) -> list[RerollTarget]:
    """Pick the failed rubric items whose `item` name is opted into reroll.

    Returns [] when `reroll_rules` is empty (the measure-first default), so the
    caller's reroll branch is dead until a rule is explicitly enabled.
    """
    if not reroll_rules:
        return []

    targets: list[RerollTarget] = []
    for item in qa_items:
        if item.get("status") != "fail":
            continue
        name = item.get("item")
        if name not in reroll_rules:
            continue
        metrics = item.get("metrics") or {}
        targets.append(
            RerollTarget(
                rule_item=name,
                rule_label=item.get("label") or name,
                violations=list(metrics.get("violations") or []),
            )
        )
    return targets


async def run_targeted_reroll(
    *,
    targets: list[RerollTarget],
    unit_key_of: Callable[[dict], Hashable],
    reroll_unit: Callable[[Hashable, str, int], Awaitable[Any]],
    unit_passes: Callable[[Hashable], bool],
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> list[UnitRerollResult]:
    """Re-call the LLM for each offending unit, capped at `max_attempts`.

    Callbacks (all handler-supplied, per gate):
      - `unit_key_of(violation)`   -> hashable unit id (clip idx / entity idx).
      - `reroll_unit(key, label, attempt)` -> re-generate that unit only,
        injecting a correction naming the violated rule (`label`). Awaited.
      - `unit_passes(key)`         -> re-check that single unit post-reroll.

    A `(unit_key, rule_item)` pair is rerolled at most once regardless of how
    many violation rows reference it. On exhaustion the unit is left untouched;
    the caller rebuilds `qa_report` so any still-failing unit stays surfaced.
    Exceptions from `reroll_unit` / `unit_passes` are swallowed (logged) and
    treated as a non-passing attempt — remediation must never fail the job.
    """
    results: list[UnitRerollResult] = []
    seen: set[tuple[Hashable, str]] = set()

    for target in targets:
        for violation in target.violations:
            try:
                key = unit_key_of(violation)
            except Exception:
                logger.warning(
                    "[QA-REROLL] failed to resolve unit key for rule %s",
                    target.rule_item, exc_info=True,
                )
                continue

            dedupe = (key, target.rule_item)
            if dedupe in seen:
                continue
            seen.add(dedupe)

            passed = False
            attempt = 0
            for attempt in range(1, max_attempts + 1):
                try:
                    await reroll_unit(key, target.rule_label, attempt)
                    if unit_passes(key):
                        passed = True
                        break
                except Exception:
                    logger.warning(
                        "[QA-REROLL] reroll attempt %d failed for unit %r rule %s",
                        attempt, key, target.rule_item, exc_info=True,
                    )

            if not passed:
                logger.info(
                    "[QA-REROLL] unit %r exhausted %d attempt(s) for rule %s - "
                    "left flagged for human review",
                    key, attempt, target.rule_item,
                )
            results.append(
                UnitRerollResult(
                    unit_key=key,
                    rule_item=target.rule_item,
                    attempts=attempt,
                    passed=passed,
                )
            )

    return results
