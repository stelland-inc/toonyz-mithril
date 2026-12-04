"""Does the score agree with the PD? (#1075 A1-A3, S11, S12, S13). Pure: no I/O, no ``app`` imports.

``pairs.py agreement`` loads the files and calls ``build`` here. The inputs are the drawn pairs, the PD's verdicts and
grades under the current protocol, and the metric values of every run in those pairs.

A pair is *decisive* when the PD chose A or B ("no real difference" is left out of the count and reported by band,
S11). A scorer *agrees* when it gives the PD's choice the better value; a tie in the scorer is left out and counted.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from scripts.rc3_eval import objective as objective_mod
from scripts.rc3_eval import report, stats, study

MetricValues = dict[str, float | None]
METRIC_KEYS = tuple(key for key, _, _ in report.METRICS)
OBJECTIVE = "objective"


def binomial_p(agree: int, n: int) -> float:
    """One-sided exact p-value: the chance of ``agree`` or more of ``n`` by coin flips (agreement 50%)."""
    if n <= 0:
        return 1.0
    return sum(math.comb(n, k) for k in range(agree, n + 1)) / 2**n


def run_values(scores: dict[str, Any]) -> MetricValues:
    """One run's metrics as ``stats.metric_value`` gives them (length as ``|ratio - 1|``)."""
    return {k: stats.metric_value(k, v) for k, v in report.metrics(scores).items()}


def fit_ids(pairs: list[dict[str, Any]], fit: study.Fit) -> set[str]:
    """The pairs the objective may be fitted on (T2): a seeded share of each batch, the rest is the test part.

    Drawn per batch, so a pair's side is fixed once its batch is drawn: a later batch never moves an earlier pair
    between the fitting and the test part.
    """
    by_batch: dict[Any, list[str]] = defaultdict(list)
    for p in pairs:
        by_batch[p.get("batch")].append(p["id"])
    out: set[str] = set()
    for batch, ids in by_batch.items():
        ids = sorted(ids)
        random.Random(f"{fit.seed}:{batch}").shuffle(ids)
        out.update(ids[: round(len(ids) * fit.fit_share)])
    return out


def decisive(
    pairs: list[dict[str, Any]],
    verdicts: list[dict[str, Any]],
    runs: dict[str, MetricValues],
    objective: study.Objective,
    cap_per_case: int,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Decisive pairs with every scorer's value for the chosen and the other run, in pair order, within the cap.

    Returns ``(records, counts)``; ``counts`` has ``none`` (no real difference), ``over_cap`` and ``unjudged``.
    Raises ``ValueError`` naming a run of a judged pair that has no scores.
    """
    judged = {v["pair_id"]: v for v in verdicts}
    per_case: dict[str, int] = defaultdict(int)
    counts = {"none": 0, "over_cap": 0, "unjudged": 0}
    out: list[dict[str, Any]] = []
    for p in pairs:
        v = judged.get(p["id"])
        if v is None:
            counts["unjudged"] += 1
            continue
        if v["choice"] == "none":
            counts["none"] += 1
            continue
        if per_case[p["case_id"]] >= cap_per_case:
            counts["over_cap"] += 1
            continue
        per_case[p["case_id"]] += 1
        ids = [r["run_id"] for r in p["runs"]]
        missing = [r for r in ids if r not in runs]
        if missing:
            raise ValueError(f"pair {p['id']}: no scored run {', '.join(missing)} in the run dirs given")
        won = v["chosen_run"]
        lost = next(r for r in ids if r != won)
        values = {}
        for key in (OBJECTIVE, *METRIC_KEYS):
            get = (lambda m: objective_mod.value(objective, m)) if key == OBJECTIVE else (lambda m, k=key: m.get(k))
            values[key] = (get(runs[won]), get(runs[lost]))
        out.append({
            "pair_id": p["id"], "case_id": p["case_id"], "genre": p.get("genre"), "kind": p.get("kind"),
            "band": p.get("band"), "tags": v.get("tags") or [], "values": values,
        })
    return out, counts


def _outcome(key: str, record: dict[str, Any]) -> str:
    """``agree``, ``disagree``, ``tie`` (equal values) or ``none`` (a value is missing: nothing to check)."""
    won, lost = record["values"][key]
    if won is None or lost is None:
        return "none"
    if math.isclose(won, lost, abs_tol=1e-9):
        return "tie"
    higher = key == OBJECTIVE or stats.DIRECTION[key] == "higher"
    return "agree" if (won > lost) == higher else "disagree"


def tally(records: list[dict[str, Any]], key: str) -> dict[str, Any]:
    """Agreement of one scorer: counts, rate over the pairs it can judge (ties and missing left out), p-value.

    ``rate_all`` is over every decisive pair, a tie or a missing value counting as half (a scorer that can't choose
    is a coin flip). Every scorer has the same denominator, so it is the rate A3 compares: a metric silent on most
    pairs can't win on the few it decides.
    """
    c = {o: 0 for o in ("agree", "disagree", "tie", "none")}
    for r in records:
        c[_outcome(key, r)] += 1
    n = c["agree"] + c["disagree"]
    total = len(records)
    return {
        "agree": c["agree"], "n": n, "ties": c["tie"], "no_value": c["none"],
        "rate": c["agree"] / n if n else None, "p": binomial_p(c["agree"], n) if n else None,
        "rate_all": (c["agree"] + 0.5 * (c["tie"] + c["none"])) / total if total else None,
    }


def breakdown(records: list[dict[str, Any]], groups: Callable[[dict[str, Any]], list[str]]) -> dict[str, Any]:
    """The objective's agreement per group (A1): by kind, band, genre, case or reason tag."""
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        for g in groups(r):
            by[str(g)].append(r)
    return {g: {**tally(rs, OBJECTIVE), "pairs": len(rs)} for g, rs in sorted(by.items())}


def none_by_band(pairs: list[dict[str, Any]], verdicts: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """Per gap band: pairs the PD judged, and how many of them were "no real difference" (S11)."""
    judged = {v["pair_id"]: v for v in verdicts}
    out: dict[str, dict[str, int]] = {}
    for p in pairs:
        v = judged.get(p["id"])
        if v is None:
            continue
        row = out.setdefault(p.get("band") or "?", {"judged": 0, "none": 0})
        row["judged"] += 1
        row["none"] += v["choice"] == "none"
    return dict(sorted(out.items()))


def grading_agreement(grades: list[dict[str, Any]]) -> dict[str, Any]:
    """The PD's grade against the judge's: exact match, and match on "correct" versus not (S13)."""
    n = len(grades)
    exact = sum(g["pd_grade"] == g["judge_grade"] for g in grades)
    relaxed = sum((g["pd_grade"] == "correct") == (g["judge_grade"] == "correct") for g in grades)
    return {
        "n": n, "exact": exact, "exact_rate": exact / n if n else None,
        "correct_vs_not": relaxed, "correct_vs_not_rate": relaxed / n if n else None,
    }


def build(
    loaded: study.LoadedProtocol,
    pairs: list[dict[str, Any]],
    verdicts: list[dict[str, Any]],
    grades: list[dict[str, Any]],
    runs: dict[str, MetricValues],
    grading_items: int,
) -> dict[str, Any]:
    """The agreement document (A2): counts, rates and p-values, breakdowns, and pass or fail per threshold.

    ``verdicts`` and ``grades`` are only those under ``loaded``'s protocol. ``grading_items`` is the size of the
    drawn grading sample. With ``objective_fitted`` only the test part counts (T2).
    """
    protocol = loaded.protocol
    fitted_out = 0
    if protocol.objective_fitted and protocol.fit:
        # The fitting part goes before the cap, so its pairs don't use up a case's place in the test part.
        fit = fit_ids(pairs, protocol.fit)
        judged = {v["pair_id"]: v for v in verdicts}
        fitted_out = sum(p["id"] in fit and (judged.get(p["id"]) or {}).get("choice") in ("a", "b") for p in pairs)
        pairs = [p for p in pairs if p["id"] not in fit]
    records, counts = decisive(pairs, verdicts, runs, loaded.objective, protocol.pairs.cap_per_case)
    cases = len({r["case_id"] for r in records})

    scorers = {key: tally(records, key) for key in (OBJECTIVE, *METRIC_KEYS)}
    # A3 compares every scorer over the same decisive pairs, a tie counting as half (``tally``'s ``rate_all``).
    best_key, best = max(
        ((k, scorers[k]) for k in METRIC_KEYS if scorers[k]["rate_all"] is not None),
        key=lambda kv: kv[1]["rate_all"], default=(None, None),
    )
    obj = scorers[OBJECTIVE]
    enough = len(records) >= protocol.pairs.min_decisive and cases >= protocol.pairs.min_cases
    threshold = protocol.thresholds.agreement
    checks = {
        "agreement": obj["rate"] is not None and obj["rate"] >= threshold,
        "beats_best_metric": obj["rate_all"] is not None
        and (best is None or obj["rate_all"] >= best["rate_all"]),
    }
    if not enough:
        objective_status = "not enough pairs"
    else:
        objective_status = "passed" if all(checks.values()) else "failed"

    grading = grading_agreement(grades)
    grading["sample"] = grading_items
    if not grades or len(grades) < grading_items:
        grading["status"] = "not enough grades"
    else:
        grading["status"] = "passed" if grading["exact_rate"] >= protocol.thresholds.grading_exact else "failed"

    statuses = {objective_status, grading["status"]}
    status = "failed" if "failed" in statuses else "passed" if statuses == {"passed"} else "not yet measured"
    return {
        "status": status,
        "passed": status == "passed",
        "protocol_version": protocol.version,
        "protocol_digest": loaded.digest,
        "pd": sorted({v["pd"] for v in verdicts if v.get("pd")}),
        "objective": {
            "version": loaded.objective.version,
            "digest": study.objective_digest(loaded.objective),
            "status": objective_status,
            "fitted": protocol.objective_fitted,
        },
        "thresholds": {
            "agreement": threshold, "min_decisive": protocol.pairs.min_decisive,
            "min_cases": protocol.pairs.min_cases, "grading_exact": protocol.thresholds.grading_exact,
        },
        "decisive": len(records), "cases": cases,
        "left_out": {**counts, "fitting_part": fitted_out},
        "checks": checks,
        "best_metric": best_key,
        "scorers": scorers,
        "by_kind": breakdown(records, lambda r: [r["kind"] or "?"]),
        "by_band": breakdown(records, lambda r: [r["band"] or "?"]),
        "by_genre": breakdown(records, lambda r: [r["genre"] or "?"]),
        "by_case": breakdown(records, lambda r: [r["case_id"]]),
        "by_tag": breakdown(records, lambda r: r["tags"] or ["(no tag)"]),
        "none_by_band": none_by_band(pairs, verdicts),
        "grading": grading,
    }


def rate_text(t: dict[str, Any]) -> str:
    return "–" if t["rate"] is None else f"{t['rate']:.0%} ({t['agree']}/{t['n']})"


def render(doc: dict[str, Any]) -> str:
    """``agreement.md``: the verdict first, then the numbers behind it."""
    th, obj, g = doc["thresholds"], doc["objective"], doc["grading"]
    out = [
        "# RC3 eval: does the objective agree with the PD?", "",
        f"**{doc['status'].capitalize()}.** Objective v{obj['version']}: {obj['status']}"
        f"{' (fitted: test pairs only)' if obj['fitted'] else ''}. Question grading: {g['status']}.", "",
        f"- Protocol v{doc['protocol_version']}, PD: {', '.join(doc['pd']) or 'none'}",
        f"- Decisive pairs: {doc['decisive']} over {doc['cases']} case(s); the protocol needs {th['min_decisive']} "
        f"over {th['min_cases']}",
        f"- Left out: {doc['left_out']['none']} no real difference, {doc['left_out']['over_cap']} over the cap per "
        f"case, {doc['left_out']['unjudged']} not judged yet"
        + (f", {doc['left_out']['fitting_part']} in the fitting part" if doc["left_out"]["fitting_part"] else ""),
        f"- Threshold: agreement at least {th['agreement']:.0%}, and, with ties as half, at least the best single"
        f" metric ({doc['best_metric'] or 'none'})", "",
        "## Objective and each metric", "",
    ]
    rows = [[k, rate_text(t), "–" if t["p"] is None else f"{t['p']:.3f}",
             "–" if t["rate_all"] is None else f"{t['rate_all']:.0%}", str(t["ties"]), str(t["no_value"])]
            for k, t in doc["scorers"].items()]
    out += report._table(["Scorer", "Agreement", "p (one-sided)", "Ties as half", "Ties", "No value"], rows)
    out += ["",
            "Agreement and p leave out ties and pairs with no value for the scorer; the threshold reads the objective's "
            "Agreement. \"Ties as half\" counts every decisive pair, a tie or no value as half: the comparison with "
            "the best single metric reads it, so every scorer is measured on the same pairs.", ""]
    for title, key in (("kind", "by_kind"), ("gap band", "by_band"), ("genre", "by_genre"), ("case", "by_case"),
                       ("reason tag", "by_tag")):
        out += [f"## Objective by {title}", ""]
        out += report._table([title.capitalize(), "Pairs", "Agreement", "Ties"],
                             [[name, str(t["pairs"]), rate_text(t), str(t["ties"])] for name, t in doc[key].items()]
                             or [["–", "0", "–", "0"]])
        out.append("")
    out += ["## No real difference, by gap band", ""]
    out += report._table(["Band", "Judged", "No real difference"],
                         [[b, str(r["judged"]), str(r["none"])] for b, r in doc["none_by_band"].items()]
                         or [["–", "0", "0"]])
    out += ["", "Many of them in the large band would mean the score exaggerates differences the PD doesn't see.", "",
            "## Question grading", ""]
    if g["n"]:
        out += [
            f"- Exact match: {g['exact']}/{g['n']} ({g['exact_rate']:.0%}); threshold {th['grading_exact']:.0%}",
            f"- Correct versus not: {g['correct_vs_not']}/{g['n']} ({g['correct_vs_not_rate']:.0%})",
            f"- Sample drawn: {g['sample']} questions",
        ]
    else:
        out.append("No grades imported yet.")
    return "\n".join(out) + "\n"
