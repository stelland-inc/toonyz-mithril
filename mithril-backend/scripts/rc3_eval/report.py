"""Summarise an RC3 eval run, write its report, and compare it with the baseline (#1073 E1, E2, S6, S7).

No ``app`` imports: this only reads the results the runner collected.

Draft cases are listed but never counted in the genre and overall means or written to the baseline (C4). A run that
failed, timed out or was made from other inputs is listed apart and never scored (N6, N7).
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from scripts.rc3_eval import objective as objective_mod
from scripts.rc3_eval import stats, study

SCOPE_LIMIT = (
    "Scope: this measures RC3 given a correct ID conversion. Each case's text and glossary are already ID-converted, "
    "so ID converter mistakes are baked into the case and not detected. A good score says nothing about the ID "
    "converter."
)
NOISE_NOTE = "One run per case: treat score changes under about 10% as noise."
MARK = " ⚠"
THRESHOLD = 0.10
# Metrics the noise table can't give a verdict for in the diff; they keep the 10% rule (see `_cell_verdict`).
NO_VERDICT = frozenset({"length"})

# (key, column title, kind). A score is 0-1, a ratio is around 1, a count is a number of things per run.
METRICS: tuple[tuple[str, str, str], ...] = (
    ("questions", "Questions", "score"),
    ("must_not", "Must-not", "count"),
    ("moments", "Moments", "score"),
    ("locked_lines", "Locked lines", "score"),
    ("ending", "Ending", "score"),
    ("length", "Length", "ratio"),
    ("errors", "Error codes", "count"),
)


def metrics(scores: dict[str, Any]) -> dict[str, float | None]:
    """The numbers of one scored run, one per report column. ``None`` where the case has nothing to check.

    Reads full scores and the numbers-only scores a held-out run keeps (``strip_scores``).
    """
    questions = scores["questions"]
    violated = questions["must_not_violated"] if "must_not_violated" in questions \
        else len(questions["must_not_violations"])
    return {
        "questions": questions["score"],
        "must_not": float(violated),
        "moments": scores["moments"]["score"],
        "locked_lines": scores["locked_lines"]["score"],
        "ending": scores["ending"]["score"],
        "length": scores["length"]["ratio"],
        "errors": float(scores["errors"]["total"]),
    }


def _mean(values: list[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return sum(known) / len(known) if known else None


def _means(rows: list[dict[str, float | None]]) -> dict[str, float | None]:
    return {key: _mean([row.get(key) for row in rows]) for key, _, _ in METRICS}


def summarise(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Means per case, per genre and overall. Genres and the overall count approved cases with a scored run only."""
    cases: dict[str, dict[str, Any]] = {}
    for run in runs:
        case = cases.setdefault(
            run["case_id"],
            {"genre": run["genre"], "draft": run["draft"], "runs": 0, "scored": 0, "rows": [], "contract": [], "values": [],
             "codes": Counter(), "digests": set()},
        )
        case["runs"] += 1
        if run.get("case_digest"):
            case["digests"].add(run["case_digest"])
        if run["status"] != "scored":
            continue
        case["scored"] += 1
        case["rows"].append(metrics(run["scores"]))
        # #1075 E2: per run, as the objective reads it (length as |ratio - 1|), for the objective's verdict.
        case["values"].append({k: stats.metric_value(k, v) for k, v in case["rows"][-1].items()})
        case["contract"].append(run["scores"]["errors"]["contract"])
        case["codes"].update(run["scores"]["errors"]["codes"])

    out_cases: dict[str, Any] = {}
    for case_id, case in cases.items():
        rows = case.pop("rows")
        digests = case.pop("digests")
        known = {key: [r[key] for r in rows if r[key] is not None] for key, _, _ in METRICS}
        out_cases[case_id] = {
            **case,
            # #1076 S15: the case's digest when every repeat agrees; None when none was recorded or they differ.
            "case_digest": next(iter(digests)) if len(digests) == 1 else None,
            "digest_conflict": len(digests) > 1,
            "codes": dict(sorted(case["codes"].items())),
            "means": _means(rows),
            "min": {key: min(values) if values else None for key, values in known.items()},
            "max": {key: max(values) if values else None for key, values in known.items()},
        }

    counted = {cid: c for cid, c in out_cases.items() if not c["draft"] and c["scored"]}
    genres: dict[str, Any] = {}
    for genre in sorted({c["genre"] for c in counted.values()}):
        members = [c for c in counted.values() if c["genre"] == genre]
        genres[genre] = {"cases": len(members), "means": _means([c["means"] for c in members])}
    codes: Counter[str] = Counter()
    for case in counted.values():
        codes.update(case["codes"])
    return {
        "cases": out_cases,
        "genres": genres,
        "overall": {"cases": len(counted), "means": _means([c["means"] for c in counted.values()])},
        "codes": dict(sorted(codes.items())),
        "not_scored": sum(run["status"] != "scored" for run in runs),
    }


# -- baseline ----------------------------------------------------------------------------------------------------


def load_baseline(path: Path) -> dict[str, Any] | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def baseline_refusal(results: dict[str, Any]) -> str | None:
    """Why this run cannot become the baseline (E2), or ``None`` when it can."""
    bad = [run for run in results["runs"] if run["status"] != "scored"]
    if bad:
        listed = ", ".join(f"{run['case_id']} ({run['status']})" for run in bad)
        return f"{len(bad)} run(s) were not scored: {listed}"
    # Drafts never enter the baseline, so a draft edited during the run doesn't block it.
    split = [c for c, case in results["summary"]["cases"].items() if case.get("digest_conflict") and not case["draft"]]
    if split:
        return f"the repeats of {', '.join(split)} saw different case digests (the case changed during the run)"
    if not results["summary"]["overall"]["cases"]:
        return "no approved case was scored (draft cases are never in the baseline)"
    return None


def baseline_content(results: dict[str, Any]) -> dict[str, Any]:
    """Scores and inputs only, with no text (S7): no answers, reasons, lines or judge output."""
    summary = results["summary"]
    return {
        "written_from": results["run_id"],
        "inputs": results["inputs"],
        "objective": results.get("objective"),  # #1075 E2: {version, digest} the values below were scored under
        "overall": summary["overall"],
        "genres": summary["genres"],
        "cases": {
            case_id: {"genre": case["genre"], "runs": case["scored"], "case_digest": case.get("case_digest"),
                  "means": case["means"], "values": case.get("values") or []}
            for case_id, case in summary["cases"].items()
            if not case["draft"] and case["scored"]
        },
    }


def write_baseline(results: dict[str, Any], path: Path) -> None:
    refusal = baseline_refusal(results)
    if refusal:
        raise ValueError(refusal)
    path.write_text(json.dumps(baseline_content(results), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _marked(kind: str, old: float, new: float) -> bool:
    """A change over 10%: 0.10 for a 0-1 score or the length ratio; over a tenth of the old value for a count."""
    delta = abs(new - old)
    if kind == "count":
        return delta > THRESHOLD * old + 1e-9
    return delta > THRESHOLD + 1e-9


def changed_cases(summary: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """Cases scored here whose digest differs from the baseline's (#1076 S15, V2).

    A case the baseline recorded no digest for (an older baseline) is not "changed": it is compared as before.
    """
    out = []
    for case_id, old in baseline.get("cases", {}).items():
        new = summary["cases"].get(case_id)
        if not new or new["draft"] or not new["scored"] or not old.get("case_digest"):
            continue
        if new.get("case_digest") != old["case_digest"]:
            out.append(case_id)
    return out


def digests_not_recorded(baseline: dict[str, Any]) -> bool:
    return any(not c.get("case_digest") for c in baseline.get("cases", {}).values())


def load_noise(path: Path) -> dict[str, Any] | None:
    """The committed noise table (#1075 M4), or ``None`` when there is none yet."""
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def noise_fallback_reason(noise: dict[str, Any] | None, inputs: dict[str, Any]) -> str | None:
    """Why the diff keeps the 10% rule instead of the noise table (#1075 S15), or ``None`` when the table applies."""
    if noise is None:
        return "there is no noise table yet (`eval/data/rc3/study/noise.json`)"
    differs = inputs_changed(inputs, {"inputs": noise.get("inputs")})
    if differs:
        return f"the noise table was measured with other inputs ({', '.join(differs)})"
    return None


def _cell_verdict(
    key: str, old: float, new: float, noise: dict[str, Any], runs_old: list[int], runs_new: list[int]
) -> str | None:
    """better, worse or within noise for one cell; ``None`` where the table can't be read for this metric.

    ``runs_old`` and ``runs_new`` hold the runs per case behind each side's mean, one entry per case in the mean.

    No verdict (the 10% rule stays) when:
    - the metric showed no spread in the study (variance 0 or unknown): the SE would be 0, and any change at all
      would read as better or worse;
    - the metric is length: the table measures the spread of ``|ratio - 1|`` per run, but the summary keeps only mean
      ratios, and ``|mean ratio - 1|`` is not the same quantity (ratios either side of 1 cancel in a mean).
    """
    if key in NO_VERDICT:
        return None
    var = (noise.get("metrics") or {}).get(key, {}).get("pooled_variance")
    if not var or not runs_old:
        return None
    n = len(runs_old)
    # The mean of n case means has Var = var/n^2 * sum(1/r): stats.standard_error with the harmonic mean of r.
    r_old = n / sum(1 / r for r in runs_old)
    r_new = n / sum(1 / r for r in runs_new)
    delta = stats.metric_value(key, new) - stats.metric_value(key, old)  # type: ignore[operator]
    return stats.verdict(key, delta, stats.standard_error(var, r_old, r_new, n))


def diff_rows(
    summary: dict[str, Any], baseline: dict[str, Any], noise: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """One row for the overall means and one per case that both this run and the baseline scored.

    The overall row is the mean over those shared cases on both sides, so a case that only one side scored, or one
    changed since the baseline (#1076 S15), moves neither side's overall.

    With ``noise`` (a table whose inputs match), each cell also has a ``verdict`` (#1075 E1); without it, or where the
    table has no spread for the metric, the cell keeps the 10% ``marked`` rule only.
    """
    changed = set(changed_cases(summary, baseline))
    shared = []
    for case_id, old in baseline.get("cases", {}).items():
        new = summary["cases"].get(case_id)
        if case_id not in changed and new and not new["draft"] and new["scored"]:
            shared.append((case_id, old, new))
    pairs = [("overall", [(o, n) for _, o, n in shared], _means([o["means"] for _, o, _ in shared]),
              _means([n["means"] for _, _, n in shared]))]
    pairs += [(cid, [(o, n)], o["means"], n["means"]) for cid, o, n in shared]
    rows = []
    for name, members, old, new in pairs:
        cells: dict[str, Any] = {}
        for key, _, kind in METRICS:
            a, b = old.get(key), new.get(key)
            if a is None or b is None:
                cells[key] = None
                continue
            # Only the cases with a mean for this metric are in the mean, so only their runs count.
            have = [(o, n) for o, n in members if o["means"].get(key) is not None and n["means"].get(key) is not None]
            verdict = (
                _cell_verdict(key, a, b, noise, [max(o["runs"], 1) for o, _ in have],
                              [max(n["scored"], 1) for _, n in have])
                if noise is not None else None
            )
            cells[key] = {"baseline": a, "now": b, "delta": b - a, "marked": _marked(kind, a, b), "verdict": verdict}
        rows.append({"name": name, "cells": cells})
    return rows


def inputs_changed(inputs: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """Which recorded inputs differ from the baseline's, so a score change can be read against them (N5)."""
    old = baseline.get("inputs") or {}
    names = {
        "judge_model": "judge model",
        "script_models": "script model",
        "prompt_versions": "prompt versions",
        "config": "backend config",
        "eval_prompt_versions": "eval prompt versions",
    }
    changed = [label for key, label in names.items() if old.get(key) != inputs.get(key)]
    if (old.get("mode") or "sandbox") != (inputs.get("mode") or "sandbox"):
        changed.append(f"mode ({old.get('mode') or 'sandbox'} baseline, {inputs.get('mode') or 'sandbox'} here)")
    return changed


def cache_refusal(inputs: dict[str, Any], baseline: dict[str, Any]) -> str | None:
    """#1078 S10: why this run can't be compared with the baseline, when one side used cached 01 replies and the other
    didn't (or this run mixed both). ``None`` when they can be compared."""
    mine = inputs.get("cached_01") or "none"
    theirs = (baseline.get("inputs") or {}).get("cached_01") or "none"
    if mine == "some" or theirs == "some":
        return "some runs used a cached 01 reply and others didn't"
    if mine != theirs:
        here = "cached" if mine == "all" else "fresh"
        there = "cached" if theirs == "all" else "fresh"
        return f"this run's 01 replies were {here} and the baseline's were {there}"
    return None


PARITY_PENDING = "Local mode: not yet checked against sandbox (#1078 L6). Read these scores as provisional."


def local_lines(results: dict[str, Any]) -> list[str]:
    """#1078 S12, L6: how a local run ran, what it cost, and whether local scores are trusted yet."""
    inputs, info = results["inputs"], results.get("local") or {}
    parity = info.get("parity") or {}
    limits = info.get("limits") or {}
    budget = info.get("budget") or {}
    concurrency = limits.get("concurrency") or {}
    if parity.get("passed"):
        trust = f"Local mode: scores agreed with sandbox in the parity check of {parity.get('date') or 'unknown date'}."
    else:
        trust = PARITY_PENDING
    cached = {"all": "every run", "none": "no run", "some": "some runs"}.get(inputs.get("cached_01"), "no run")
    out = [
        f"> {trust}",
        "",
        f"- Mode: local, from the runner's checkout `{inputs['runner_git_sha']}`"
        f"{' (with local changes)' if inputs['runner_git_dirty'] else ''}; 07 does not run",
        f"- 01 cache: {'on' if inputs.get('cache') else 'off'}; {cached} used a cached 01 reply",
        f"- Time {(info.get('time_s') or 0) / 60:.1f} min, estimated cost ${info.get('cost_usd') or 0:.2f}",
        f"- Model calls {limits.get('calls', 0)}, retries {limits.get('retries', 0)}, rate-limit errors "
        f"{limits.get('rate_limit_errors', 0)}; concurrency ended at {concurrency.get('final')} "
        f"(lowest {concurrency.get('lowest')}, highest {concurrency.get('highest')})",
    ]
    if budget.get("stopped"):
        left = info.get("not_started") or []
        out.append(
            f"- **Stopped by budget** (${budget.get('usd')} / {budget.get('calls')} calls): "
            f"{budget.get('runs_finished', 0)} run(s) finished, {len(left)} not started"
        )
    return out


# -- report ------------------------------------------------------------------------------------------------------


def _number(key: str, value: float | None) -> str:
    if value is None:
        return "–"
    kind = next(k for name, _, k in METRICS if name == key)
    return f"{value:.1f}" if kind == "count" else f"{value:.2f}"


def _cell(case: dict[str, Any], key: str) -> str:
    """The mean, with the spread when the case was scored more than once (S6)."""
    mean = case["means"][key]
    if mean is None or case.get("scored", 1) < 2 or case["min"][key] == case["max"][key]:
        return _number(key, mean)
    return f"{_number(key, mean)} ({_number(key, case['min'][key])}–{_number(key, case['max'][key])})"


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    return [
        "| " + " | ".join(header) + " |",
        "|" + "---|" * len(header),
        *("| " + " | ".join(row) + " |" for row in rows),
    ]


def _details(run: dict[str, Any]) -> list[str]:
    """What cost this run points, in words: the answers graded down, and what the contract checks missed."""
    scores = run["scores"]
    lines = []
    for q in scores["questions"]["questions"]:
        if q["grade"] != "correct":
            lines.append(f"  - {q['id']} {q['grade']}: {q['reason']}")
    for v in scores["questions"]["must_not_violations"]:
        lines.append(f"  - must-not violated: {v['statement']} ({v['evidence']})")
    for text in scores["questions"]["must_not_unanswered"]:
        lines.append(f"  - must-not not answered by the judge: {text}")
    missing = [mid for mid, covered in scores["moments"]["items"].items() if not covered]
    if missing:
        lines.append(f"  - moments not covered: {', '.join(missing)}")
    for item in scores["locked_lines"]["items"]:
        if item["status"] != "kept":
            lines.append(f"  - locked line {item['status']}: {item['text']}")
    if scores["ending"]["kept"] is False:
        lines.append("  - ending not kept")
    if scores["length"]["flagged"]:
        lines.append(f"  - length {scores['length']['seconds']:.0f}s against {scores['length']['target']:.0f}s")
    if scores["errors"]["codes"]:
        lines.append(f"  - codes: {', '.join(scores['errors']['codes'])}")
    if scores["errors"]["contract"] != "applied":
        lines.append(f"  - contract {scores['errors']['contract']}")
    return lines


def load_agreement(path: Path) -> dict[str, Any] | None:
    """The committed PD agreement (#1075 A2), or ``None`` when it hasn't been measured."""
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def objective_record(objective: study.Objective | None) -> dict[str, Any] | None:
    """What results and the baseline record of the objective their numbers were read with (#1075 E2)."""
    if objective is None:
        return None
    return {"version": objective.version, "digest": study.objective_digest(objective)}


def trust_line(agreement: dict[str, Any] | None, objective: study.Objective | None) -> str:
    """Whether the objective has passed PD agreement (#1075 E3). Only "passed" says trusted (F1)."""
    if objective is None:
        return "Objective: none (no `eval/data/rc3/objective/` file)."
    head = f"Objective v{objective.version}"
    if agreement is None:
        return f"{head}: not yet trusted (agreement with the PD is not yet measured)."
    measured = agreement.get("objective") or {}
    if measured.get("digest") != study.objective_digest(objective):
        return (
            f"{head}: not yet trusted (agreement with the PD was measured on objective v{measured.get('version')}, "
            "or on other content of it)."
        )
    objective_agreement = (agreement.get("scorers") or {}).get("objective") or {}
    detail = (
        f"{objective_agreement['agree']} of {objective_agreement['n']} decisive pairs agree with the PD"
        if objective_agreement.get("n") else "no decisive pairs"
    )
    if agreement.get("status") == "passed":
        return f"{head}: trusted ({detail}; passed)."
    if agreement.get("status") == "failed":
        return f"{head}: not yet trusted (failed PD agreement: {detail})."
    return (
        f"{head}: not yet trusted (agreement with the PD is not yet measured: objective "
        f"{measured.get('status')}, question grading {(agreement.get('grading') or {}).get('status')})."
    )


def objective_lines(
    summary: dict[str, Any],
    baseline: dict[str, Any],
    noise: dict[str, Any] | None,
    objective: study.Objective | None,
    noise_reason: str | None,
) -> list[str]:
    """The objective's verdict against the baseline, and any guardrail crossed (#1075 E2). Words, no table."""
    if objective is None:
        return []
    now = objective_record(objective)
    then = baseline.get("objective")
    if not then:
        return ["Objective verdict: none. The baseline was written before it recorded an objective "
                "(`--set-baseline` writes it again)."]
    if then != now:
        return [f"Objective changed since the baseline (v{then.get('version')} to v{now['version']}, or other content "
                "of it): no verdict. `--set-baseline` sets the baseline again."]
    if noise is None or noise_reason is not None:
        return [f"Objective verdict: none, because {noise_reason}."]
    changed = set(changed_cases(summary, baseline))
    a: dict[str, list[dict[str, float | None]]] = {}
    b: dict[str, list[dict[str, float | None]]] = {}
    for case_id, old in baseline.get("cases", {}).items():
        new = summary["cases"].get(case_id)
        if case_id in changed or not new or new["draft"] or not new["scored"] or not old.get("values"):
            continue
        a[case_id], b[case_id] = old["values"], new["values"]
    if not a:
        return ["Objective verdict: none. No case has per-run values in both the baseline and this run."]
    try:
        result = objective_mod.verdict(objective, noise, a, b)
    except ValueError as err:
        return [f"Objective verdict: none. {err}."]
    main = result["value"]
    if main["delta"] is None:
        return ["Objective verdict: none. No case has an objective value on both sides."]
    spread = "" if main["measured"] else ", no spread measured"
    out = [f"Objective verdict: **{result['verdict']}** (value {main['delta']:+.3f} over {main['cases']} case(s)"
           f"{spread})."]
    if result["blocked_by"]:
        out.append(
            f"Guardrail crossed: {', '.join(result['blocked_by'])}. A guardrail worse beyond noise makes the verdict "
            "worse whatever the weighted score says."
        )
    return out


# -- held-out runs (#1076 S14, H6) -------------------------------------------------------------------------------


def hides_cases(results: dict[str, Any]) -> bool:
    """A held-out run whose per-case results weren't paid for (``--show-held-out-cases``)."""
    held = results.get("held_out")
    return bool(held) and not held.get("show_cases")


def strip_scores(scores: dict[str, Any]) -> dict[str, Any]:
    """The numbers of one run's scores, with no answers, judge reasons, must-not text or locked lines (S14). Pure.

    ``metrics`` and ``summarise`` read the result as they read full scores.
    """
    q = scores["questions"]
    return {
        "judge_model": scores.get("judge_model"),
        "questions": {
            "score": q["score"],
            "grades": [g["grade"] for g in q.get("questions") or []],
            "must_not_checked": q.get("must_not_checked"),
            "must_not_violated": len(q.get("must_not_violations") or []),
            "must_not_unanswered": len(q.get("must_not_unanswered") or []),
        },
        "moments": {"score": scores["moments"]["score"]},
        "locked_lines": {"score": scores["locked_lines"]["score"]},
        "ending": dict(scores["ending"]),
        "length": dict(scores["length"]),
        "errors": dict(scores["errors"]),
    }


def stored_results(results: dict[str, Any]) -> dict[str, Any]:
    """What ``results.json`` holds: everything, except that a held-out run without paid per-case results keeps
    per-case scores (for noise-aware comparison) but no reasons or answers (S14)."""
    if not hides_cases(results):
        return results
    runs = [{**run, "scores": strip_scores(run["scores"])} if run.get("scores") else run for run in results["runs"]]
    return {**results, "runs": runs}


def _not_scored_counts(runs: list[dict[str, Any]]) -> str:
    counts = Counter(run["status"] for run in runs if run["status"] != "scored")
    return ", ".join(f"{status} {n}" for status, n in sorted(counts.items()))


def render_held_out(results: dict[str, Any], objective: study.Objective | None = None,
                    agreement: dict[str, Any] | None = None) -> str:
    """Overall and per-genre means only: no case IDs, rows, judge reasons or run IDs (S14)."""
    summary, inputs, runs = results["summary"], results["inputs"], results["runs"]
    held = results["held_out"]
    titles = [title for _, title, _ in METRICS]
    keys = [key for key, _, _ in METRICS]
    overall = summary["overall"]
    out = [
        f"# RC3 eval report: {results['run_id']} (held-out v{held['version']})", "", f"> {SCOPE_LIMIT}", "",
        f"> Held-out use: {held['use']} ({held['points']} point(s), {held['points_left']} left of v{held['version']}'s "
        f"budget): {held['reason']}", "",
        f"- Backend: {inputs['backend_url']}, quality profile `{(inputs.get('config') or {}).get('qualityProfile')}`",
        f"- Script models: {', '.join(f'`{m}`' for m in inputs['script_models']) or 'none recorded'}",
        f"- Judge model: `{inputs['judge_model']}`",
        "- Prompt versions: "
        + (", ".join(f"{s} {'/'.join(v)}" for s, v in inputs["prompt_versions"].items()) or "none recorded"),
        f"- Repeats: {inputs['repeats']}",
        f"- {trust_line(agreement, objective)}",
        "",
        ("Per-case results were paid for: they were printed once when the run ended and are stored under the "
         "held-out prefix only; this copy keeps the totals." if held.get("show_cases") else
         "Per-case results are not shown: a look at them is its own use (`--use per_case --show-held-out-cases`, "
         "3 points).") + f" {len(summary['cases'])} case(s), {len(runs)} run(s).",
        "",
    ]
    failed = [run for run in runs if run["status"] != "scored"]
    if failed:
        out += [f"Not scored (not counted as zero): {len(failed)} run(s), {_not_scored_counts(runs)}.", ""]
    out += ["## By genre", ""]
    if summary["genres"]:
        out += _table(
            ["Genre", "Cases", *titles],
            [[genre, str(g["cases"]), *(_number(k, g["means"][k]) for k in keys)]
             for genre, g in summary["genres"].items()],
        )
    else:
        out.append("No case was scored.")
    out += ["", "## Overall", ""]
    if overall["cases"]:
        out += _table(["Cases", *titles], [[str(overall["cases"]), *(_number(k, overall["means"][k]) for k in keys)]])
    else:
        out.append("No case was scored.")
    out += ["", "## Against a baseline", "",
            "Not compared: `baseline.json` holds train cases only, and held-out runs have no baseline of their own. "
            "Compare this run's overall means with another held-out run of the same version."]
    if objective is not None:
        out.append("Objective verdict: none, for the same reason.")
    return "\n".join(out) + "\n"


def render(
    results: dict[str, Any],
    baseline: dict[str, Any] | None,
    noise: dict[str, Any] | None = None,
    objective: study.Objective | None = None,
    agreement: dict[str, Any] | None = None,
) -> str:
    if hides_cases(results):
        return render_held_out(results, objective, agreement)
    summary, inputs, runs = results["summary"], results["inputs"], results["runs"]
    titles = [title for _, title, _ in METRICS]
    keys = [key for key, _, _ in METRICS]
    out = [f"# RC3 eval report: {results['run_id']}", "", f"> {SCOPE_LIMIT}", ""]
    held = results.get("held_out")
    if held:  # per-case results paid for (S13, S14)
        out += [f"> Held-out v{held['version']}, use: {held['use']} ({held['points']} point(s), {held['points_left']} "
                f"left): {held['reason']}", ""]
    if inputs.get("mode") == "local":
        out += local_lines(results)
    else:
        out += [
            "> Warning: the sandbox backend's SHA is unknown (it does not report its version). Compare runs by the "
            "prompt versions and config below, not by the runner's checkout.",
            "",
            f"- Runner checkout: `{inputs['runner_git_sha']}`"
            f"{' (with local changes)' if inputs['runner_git_dirty'] else ''}",
            f"- Backend: {inputs['backend_url']} (SHA {inputs['backend_sha']}), quality profile "
            f"`{(inputs.get('config') or {}).get('qualityProfile')}`",
        ]
    out += [
        f"- Script models: {', '.join(f'`{m}`' for m in inputs['script_models']) or 'none recorded'}",
        f"- Judge model: `{inputs['judge_model']}`",
        "- Prompt versions: "
        + (", ".join(f"{s} {'/'.join(v)}" for s, v in inputs["prompt_versions"].items()) or "none recorded"),
        f"- Repeats: {inputs['repeats']}",
        f"- {trust_line(agreement, objective)}",
        "",
    ]
    if inputs["repeats"] < 2:
        # #1075 E1: the 10% note is the fallback; with a usable noise table the diff reads changes against it.
        if baseline is None or noise_fallback_reason(noise, inputs) is not None:
            out += [NOISE_NOTE, ""]
        else:
            out += ["One run per case: changes against the baseline are read against the noise table.", ""]
    else:
        out += ["Cells show the mean over the repeats, with the lowest and highest in brackets.", ""]

    out += ["## Cases", ""]
    rows = []
    for case_id, case in summary["cases"].items():
        name = f"{case_id} (draft)" if case["draft"] else case_id
        contract = ", ".join(sorted(set(case["contract"]))) or "–"
        rows.append(
            [name, case["genre"], f"{case['scored']}/{case['runs']}", *(_cell(case, k) for k in keys), contract]
        )
    out += _table(["Case", "Genre", "Scored", *titles, "Contract"], rows)
    out += [
        "",
        "Must-not and error codes are counts per run (lower is better). Length is the script's estimated seconds "
        "divided by the brief's target: 1.00 is on target, and below 0.80 or above 1.25 is flagged.",
        "",
    ]
    if any(case["draft"] for case in summary["cases"].values()):
        out += ["Draft cases have unapproved answer keys. They are not in the means below or in the baseline.", ""]

    failed = [run for run in runs if run["status"] != "scored"]
    if failed:
        out += ["## Not scored", "", "These runs are not scored, and are not counted as zero.", ""]
        out += _table(
            ["Case", "Repeat", "Status", "Run", "Reason"],
            [
                [r["case_id"], str(r["repeat"] or r.get("stage") or "priming"), r["status"], r.get("run_id") or "–",
                 str(r.get("reason") or "").replace("|", "/").replace("\n", " ")[:300]]
                for r in failed
            ],
        )
        out.append("")

    out += ["## By genre", ""]
    if summary["genres"]:
        out += _table(
            ["Genre", "Cases", *titles],
            [[genre, str(g["cases"]), *(_number(k, g["means"][k]) for k in keys)]
             for genre, g in summary["genres"].items()],
        )
    else:
        out.append("No approved case was scored.")
    overall = summary["overall"]
    out += ["", "## Overall", ""]
    if overall["cases"]:
        out += _table(["Cases", *titles], [[str(overall["cases"]), *(_number(k, overall["means"][k]) for k in keys)]])
        if summary["codes"]:
            out += ["", "Error codes: " + ", ".join(f"`{code}` × {n}" for code, n in summary["codes"].items())]
    else:
        out.append("No approved case was scored.")

    out += ["", "## Against the baseline", ""]
    if held:
        out.append("Not compared: `baseline.json` holds train cases only, and held-out runs have no baseline of their "
                   "own.")
    elif baseline is None:
        out.append("No baseline yet (`eval/data/rc3/baseline.json`). Write one with `--set-baseline`.")
    elif not overall["cases"]:
        out.append("Nothing to compare: no approved case was scored.")
    elif (refusal := cache_refusal(inputs, baseline)) is not None:
        out.append(
            f"Not compared: {refusal}. Cached results compare only with cached ones (#1078 S10); run again with "
            "`--no-cache` to compare with the baseline."
        )
    else:
        changed = inputs_changed(inputs, baseline)
        out.append(f"Baseline written from run `{baseline.get('written_from')}`.")
        if changed:
            out.append(f"Inputs that differ from the baseline's: {', '.join(changed)}.")
        reason = noise_fallback_reason(noise, inputs)
        out += ["", *objective_lines(summary, baseline, noise, objective, reason)]
        diff = diff_rows(summary, baseline, noise if reason is None else None)
        table_rows = []
        for row in diff:
            cells = []
            for key in keys:
                cell = row["cells"][key]
                if cell is None:
                    cells.append("–")
                elif abs(cell["delta"]) < 5e-3:
                    cells.append("=")
                elif cell.get("verdict"):
                    cells.append(f"{cell['delta']:+.2f} {cell['verdict']}")
                else:
                    cells.append(f"{cell['delta']:+.2f}{MARK if cell['marked'] else ''}")
            table_rows.append([row["name"], *cells])
        out += ["", *_table(["", *titles], table_rows), ""]
        if reason is None:
            out.append(
                "Change against the baseline; `=` is none. Better, worse or within noise is read against the noise "
                "table (5% level, using the runs per case on each side)."
                f"{MARK} marks a change over 10% where the table can't be read: length (the table measures "
                "|ratio − 1| per run, the summary keeps only mean ratios) and metrics with no spread in the study."
            )
        else:
            out.append(
                f"Change against the baseline; `=` is none.{MARK} marks a change over 10%. "
                f"Not read against the noise, because {reason}."
            )
        new = [c for c, case in summary["cases"].items()
               if not case["draft"] and case["scored"] and c not in baseline.get("cases", {})]
        stale = changed_cases(summary, baseline)
        gone = [c for c in baseline.get("cases", {}) if c not in {r["name"] for r in diff} and c not in stale]
        if stale:
            out.append(
                f"Changed since the baseline: {', '.join(stale)}. Left out of the table above and of the overall "
                "comparison; `--set-baseline` sets the baseline again."
            )
        if digests_not_recorded(baseline):
            out.append("This baseline records no case digests for some cases, so edited cases can't be told apart.")
        if new:
            out.append(f"Not in the baseline: {', '.join(new)}.")
        if gone:
            out.append(f"In the baseline but not scored here: {', '.join(gone)}. The overall means cover other cases.")

    if inputs.get("mode") == "local" and runs:
        out += ["", "## Time and cost per run", ""]
        out += _table(
            ["Case", "Repeat", "Status", "01 cached", "Calls", "Cost", "Time"],
            [
                [r["case_id"], str(r["repeat"]), r["status"],
                 {True: "yes", False: "no"}.get(r.get("cached_01"), "–"), str(r.get("calls", 0)),
                 f"${r.get('cost_usd') or 0:.3f}", f"{r.get('time_s') or 0:.0f}s"]
                for r in runs
            ],
        )

    scored = [run for run in runs if run["status"] == "scored"]
    if scored:
        out += ["", "## Details", ""]
        for run in scored:
            lines = _details(run)
            out.append(f"- {run['case_id']} #{run['repeat']} (`{run['run_id']}`)" + ("" if lines else ": nothing lost"))
            out += lines
    return "\n".join(out) + "\n"


def write(
    results: dict[str, Any],
    directory: Path,
    baseline: dict[str, Any] | None,
    noise: dict[str, Any] | None = None,
    objective: study.Objective | None = None,
    agreement: dict[str, Any] | None = None,
) -> None:
    """``results.json`` (everything, with the judges' reasons; numbers only for a held-out run, S14) and ``report.md``
    (E1)."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "results.json").write_text(
        json.dumps(stored_results(results), ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    (directory / "report.md").write_text(render(results, baseline, noise, objective, agreement), encoding="utf-8")
