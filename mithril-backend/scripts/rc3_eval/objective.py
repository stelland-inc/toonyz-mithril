"""The objective: one number per run, and a verdict between two sets of runs (#1075 O1-O3, S6, S14). Pure.

Inputs are metric values as ``stats.metric_value`` gives them (length as ``|ratio - 1|``). Higher objective is better.
"""

from __future__ import annotations

from typing import Any, Literal

from scripts.rc3_eval import stats, study
from scripts.rc3_eval.study import Objective

Verdict = Literal["better", "worse", "within noise"]
MetricValues = dict[str, float | None]


def value(objective: Objective, metrics: MetricValues) -> float | None:
    """Weighted score minus penalties. A metric that is ``None`` leaves its weight out and the rest is rescaled
    (O3). ``None`` when no weighted metric is left."""
    present = {k: w for k, w in objective.weights.items() if metrics.get(k) is not None}
    total = sum(present.values())
    if not present or total <= 0:
        return None
    score = sum(w * metrics[k] for k, w in present.items()) / total  # type: ignore[operator]
    p = objective.penalties
    score -= p.must_not_each * (metrics.get("must_not") or 0.0)
    score -= p.length_each * max(0.0, (metrics.get("length") or 0.0) - p.length_band)
    return score


def _mean(xs: list[float | None]) -> float | None:
    known = [x for x in xs if x is not None]
    return sum(known) / len(known) if known else None


def _harmonic(runs: list[int]) -> float:
    return len(runs) / sum(1 / max(r, 1) for r in runs)


def _compare(
    key: str,
    a: dict[str, list[float | None]],
    b: dict[str, list[float | None]],
    var: float | None,
) -> dict[str, Any]:
    """Mean over the cases both sides have a number for, then better/worse/within noise (S6)."""
    shared = [
        c for c in a if c in b and any(x is not None for x in a[c]) and any(x is not None for x in b[c])
    ]
    if not shared:
        return {"metric": key, "verdict": "within noise", "delta": None, "se": None, "cases": 0, "measured": False}
    old = _mean([_mean(a[c]) for c in shared])
    new = _mean([_mean(b[c]) for c in shared])
    delta = new - old  # type: ignore[operator]
    se = (
        stats.standard_error(
            var,
            _harmonic([len([x for x in a[c] if x is not None]) for c in shared]),
            _harmonic([len([x for x in b[c] if x is not None]) for c in shared]),
            len(shared),
        )
        if var is not None
        else None
    )
    higher = key == "objective" or stats.DIRECTION[key] == "higher"
    if se is None or stats.within_noise(delta, se):
        verdict: Verdict = "within noise"
    else:
        verdict = "better" if (delta > 0) == higher else "worse"
    return {"metric": key, "verdict": verdict, "delta": delta, "se": se, "cases": len(shared),
            "measured": var is not None}


def verdict(
    objective: Objective,
    noise: dict[str, Any],
    a: dict[str, list[MetricValues]],
    b: dict[str, list[MetricValues]],
) -> dict[str, Any]:
    """``a`` is the baseline and ``b`` the new set: per case, one metric dict per scored run.

    Under ``guardrails_then_weighted`` a guardrail is crossed when its metric is worse beyond noise, and a crossed
    guardrail makes the verdict "worse" whatever the weighted score says (O2). A guardrail whose metric has no
    spread in the noise table is reported ``measured: false`` and is not crossed (nothing to read it against).
    """
    metrics = noise.get("metrics") or {}
    row = noise.get("objective") or {}
    if row.get("version") != objective.version or row.get("digest") != study.objective_digest(objective):
        raise ValueError(
            f"the noise table's objective row was measured on another objective (version {row.get('version')}, "
            f"or the same version with other content) than v{objective.version}; re-run noise.py with this objective"
        )
    values = {
        side: {c: [value(objective, m) for m in runs] for c, runs in cases.items()}
        for side, cases in (("a", a), ("b", b))
    }
    main = _compare("objective", values["a"], values["b"], row.get("pooled_variance"))
    guards = []
    if objective.form == "guardrails_then_weighted":
        for key in objective.guardrails:
            g = _compare(
                key,
                {c: [m.get(key) for m in runs] for c, runs in a.items()},
                {c: [m.get(key) for m in runs] for c, runs in b.items()},
                (metrics.get(key) or {}).get("pooled_variance"),
            )
            g["crossed"] = g["verdict"] == "worse"
            guards.append(g)
    crossed = [g["metric"] for g in guards if g["crossed"]]
    return {
        "objective_version": objective.version,
        "verdict": "worse" if crossed else main["verdict"],
        "blocked_by": crossed,
        "value": main,
        "guardrails": guards,
    }
