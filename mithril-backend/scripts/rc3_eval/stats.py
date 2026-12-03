"""Noise statistics for the RC3 eval (#1075 M1, S6). Pure functions, no I/O.

Repeats of unchanged RC3 on one case differ only by chance, so the spread of those repeats says how far a score can
move with nothing changed. The spread is pooled over cases, then turned into a standard error for a difference between
two sets of runs.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Literal

Z_95 = 1.96  # a change smaller than this many standard errors is within noise
Z_DETECTABLE = 2.8  # 1.96 + 0.84: the change found 80% of the time at the 95% level

Direction = Literal["higher", "lower"]

# Which way is better, for the value `metric_value` returns. Length is |ratio - 1|, so lower is better.
DIRECTION: dict[str, Direction] = {
    "questions": "higher",
    "must_not": "lower",
    "moments": "higher",
    "locked_lines": "higher",
    "ending": "higher",
    "length": "lower",
    "errors": "lower",
}


def metric_value(key: str, value: float | None) -> float | None:
    """The number to compare for a metric: length as its distance from the target ratio, everything else as is."""
    if value is None:
        return None
    return abs(value - 1.0) if key == "length" else value


def case_variance(values: Iterable[float | None]) -> float | None:
    """Sample variance (``ddof=1``) of one case's repeats; ``None`` under 2 values."""
    xs = [v for v in values if v is not None]
    if len(xs) < 2:
        return None
    mean = math.fsum(xs) / len(xs)
    return math.fsum((x - mean) ** 2 for x in xs) / (len(xs) - 1)


def pooled_variance(per_case: Iterable[Iterable[float | None]]) -> float | None:
    """Variance pooled over cases, each weighted by its degrees of freedom (repeats - 1).

    A case with fewer than 2 values has no variance and is left out. ``None`` when no case is left.
    """
    num = 0.0
    dof = 0
    for values in per_case:
        xs = [v for v in values if v is not None]
        var = case_variance(xs)
        if var is None:
            continue
        num += var * (len(xs) - 1)
        dof += len(xs) - 1
    return num / dof if dof else None


def standard_error(var: float, r_a: float, r_b: float, n: int) -> float:
    """SE of the difference between two means of ``n`` cases, run ``r_a`` and ``r_b`` times each."""
    if r_a < 1 or r_b < 1 or n < 1:
        raise ValueError("runs per case and the number of cases must be at least 1")
    return math.sqrt(var * (1 / r_a + 1 / r_b) / n)


def within_noise(delta: float, se: float) -> bool:
    return abs(delta) <= Z_95 * se


def detectable_change(se: float) -> float:
    return Z_DETECTABLE * se


def judge_share(judge_var: float | None, total_var: float | None) -> float | None:
    """The share of the total variance that comes from re-judging the same script, capped at 1.

    ``None`` when the total is 0 or unknown (there is nothing to share).
    """
    if judge_var is None or total_var is None or total_var <= 0:
        return None
    return min(1.0, max(0.0, judge_var / total_var))


def verdict(key: str, delta: float, se: float | None) -> Literal["better", "worse", "within noise"]:
    """Read ``delta`` (new minus old, in ``metric_value`` units) against the noise and the metric's direction."""
    if se is None or within_noise(delta, se):
        return "within noise"
    better = delta > 0 if DIRECTION[key] == "higher" else delta < 0
    return "better" if better else "worse"


def repeats_for(var: float, n: int, target: float, max_runs: int = 100) -> int | None:
    """The smallest runs per case ``r`` (same on both sides, ``n`` cases) with ``detectable_change <= target``.

    ``None`` when ``max_runs`` isn't enough. A metric with no spread (variance 0) needs 1.
    """
    for r in range(1, max_runs + 1):
        if detectable_change(standard_error(var, r, r, n)) <= target:
            return r
    return None
