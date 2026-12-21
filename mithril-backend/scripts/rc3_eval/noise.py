"""The noise table of the RC3 eval: how far a score moves with nothing changed (#1075 M2-M4, S3, S4, S6).

    python -m scripts.rc3_eval.noise <run dir or run ID>... [--include-drafts] [--write]

Reads each run dir's ``results.json`` (made by ``run.py --repeats 5``) and, when present, its ``rejudge.json``. The
first run dir's inputs define the study; a run dir made from other inputs is left out, naming what differs (S4).
Per case, only runs of the first case digest seen count; runs of an edited case, or with no digest, are named and
left out (J4).
Prints, per metric, the pooled SD, the per-case SD (min, median, max), the judge's share of the variance (K1 and K2
only, from the re-judges) and the smallest detectable change for 1, 3, 5 and 10 runs per case on both sides.

``--include-drafts`` prints only. ``--write`` refuses drafts, and refuses fewer than 5 approved cases with 5 scored
repeats each (M3); otherwise it writes ``eval/data/rc3/study/noise.json``: scores and counts, no text (M4).

No ``app`` imports: this only reads files the runner and the re-judge wrote.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any

from scripts.rc3_eval import objective as objective_mod
from scripts.rc3_eval import report, stats, study
from scripts.rc3_eval.case import REPO_ROOT

NOISE_PATH = REPO_ROOT / "eval" / "data" / "rc3" / "study" / "noise.json"
MIN_CASES = 5
MIN_REPEATS = 5
REPEAT_STEPS = (1, 3, 5, 10)
JUDGED = ("questions", "must_not")  # K1 and K2; K3-K7 have no judge noise by construction (S5)
COUNT_NOTE = "Must-not and error codes are small counts, treated as numbers; their SD is rough."


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def load_run_dir(path: Path) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """``results.json`` and, when present, ``rejudge.json`` of one run dir."""
    try:
        results = json.loads((path / "results.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"{path}: no results.json") from None
    rejudge_path = path / "rejudge.json"
    rejudge = json.loads(rejudge_path.read_text(encoding="utf-8")) if rejudge_path.exists() else None
    return results, rejudge


def keep_matching(
    loaded: list[tuple[str, dict[str, Any], dict[str, Any] | None]],
) -> tuple[list[tuple[str, dict[str, Any], dict[str, Any] | None]], list[tuple[str, list[str]]]]:
    """Split run dirs into those whose inputs match the first one's and those left out, with what differs (S4)."""
    if not loaded:
        return [], []
    study = {"inputs": loaded[0][1].get("inputs") or {}}
    kept, left_out = [loaded[0]], []
    for item in loaded[1:]:
        differs = report.inputs_changed(item[1].get("inputs") or {}, study)
        if differs:
            left_out.append((item[0], differs))
        else:
            kept.append(item)
    return kept, left_out


def _rejudge_usable(rejudge: dict[str, Any] | None, inputs: dict[str, Any]) -> bool:
    """A re-judge counts only when it used the judge model and judge prompts the run recorded."""
    return bool(
        rejudge
        and rejudge.get("judge_model") == inputs.get("judge_model")
        and rejudge.get("eval_prompt_versions") == inputs.get("eval_prompt_versions")
    )


def collect(
    kept: list[tuple[str, dict[str, Any], dict[str, Any] | None]], include_drafts: bool
) -> tuple[
    dict[str, dict[str, list[float | None]]], dict[str, list[list[float | None]]], set[str], list[str]
]:
    """Per case, each scored run's metric values (``stats.metric_value``) and, per judged metric, every judging.

    Returns ``(values, judged, draft_cases, left_out)``. ``values[case][metric]`` is one number per scored run;
    ``judged[metric]`` lists, per re-judged run, all its judgings, the original first.

    A case edited between runs would count the edit as noise (J4), so per case only runs with the first
    ``case_digest`` seen are kept. Runs with no digest (made before J4) can't be shown to match and are left out
    too. ``left_out`` names each run left out and why.
    """
    values: dict[str, dict[str, list[float | None]]] = {}
    judged: dict[str, list[list[float | None]]] = {key: [] for key in JUDGED}
    drafts: set[str] = set()
    digests: dict[str, str] = {}
    left_out: list[str] = []
    for name, results, rejudge in kept:
        usable = _rejudge_usable(rejudge, results.get("inputs") or {})
        again = {
            (r["case_id"], r["repeat"], r.get("run_id")): r["judgings"]
            for r in (rejudge or {}).get("runs", [])
        } if usable else {}
        for run in results.get("runs") or []:
            if run.get("status") != "scored":
                continue
            if run["draft"]:
                drafts.add(run["case_id"])
                if not include_drafts:
                    continue
            who = f"{name}: {run['case_id']} #{run['repeat']}"
            digest = run.get("case_digest")
            if not digest:
                left_out.append(f"{who} (no case digest recorded)")
                continue
            if digests.setdefault(run["case_id"], digest) != digest:
                left_out.append(f"{who} (case changed since {digests[run['case_id']][:8]})")
                continue
            row = report.metrics(run["scores"])
            case = values.setdefault(run["case_id"], {key: [] for key, _, _ in report.METRICS})
            for key, value in row.items():
                case[key].append(stats.metric_value(key, value))
            extra = again.get((run["case_id"], run["repeat"], run.get("run_id")))
            if extra:
                for key in JUDGED:
                    judged[key].append(
                        [row[key], *(None if j.get(key) is None else float(j[key]) for j in extra)]
                    )
    return values, judged, drafts, left_out


def _spread(sds: list[float]) -> dict[str, float] | None:
    return {"min": min(sds), "median": statistics.median(sds), "max": max(sds)} if sds else None


def metric_row(
    key: str,
    per_case: dict[str, list[float | None]],
    judgings: list[list[float | None]] | None,
    direction: str | None = None,
) -> dict[str, Any]:
    """One metric's noise: pooled SD, per-case SD spread, judge share and the detectable change per ``r``."""
    var = stats.pooled_variance(per_case.values())
    case_vars = [v for v in (stats.case_variance(xs) for xs in per_case.values()) if v is not None]
    n = len(case_vars)
    judge_var = stats.pooled_variance(judgings) if judgings else None
    share = 0.0 if key not in JUDGED else (stats.judge_share(judge_var, var) if judgings else None)
    detectable = {
        str(r): stats.detectable_change(stats.standard_error(var, r, r, n)) for r in REPEAT_STEPS
    } if var is not None and n else None
    return {
        "direction": direction or stats.DIRECTION[key],
        "cases": n,
        "pooled_variance": var,
        "pooled_sd": math.sqrt(var) if var is not None else None,
        "case_sd": _spread([math.sqrt(v) for v in case_vars]),
        "judge_share": share,
        "detectable_change": detectable,
    }


def build_table(
    values: dict[str, dict[str, list[float | None]]], judged: dict[str, list[list[float | None]]]
) -> dict[str, Any]:
    return {
        key: metric_row(key, {c: v[key] for c, v in values.items()}, judged.get(key))
        for key, _, _ in report.METRICS
    }


def objective_row(
    values: dict[str, dict[str, list[float | None]]], objective: study.Objective
) -> dict[str, Any]:
    """The objective's noise (#1075 M5), from its value per run. ``values[case][metric]`` lists align by run.

    Judge share is left unknown: the objective mixes judged and computed metrics, and the re-judges cover K1 only.
    """
    per_case: dict[str, list[float | None]] = {}
    for case, metrics in values.items():
        runs = max((len(xs) for xs in metrics.values()), default=0)
        per_case[case] = [
            objective_mod.value(objective, {k: xs[i] for k, xs in metrics.items() if i < len(xs)})
            for i in range(runs)
        ]
    row = metric_row("objective", per_case, None, direction="higher")
    row["judge_share"] = None
    row["version"] = objective.version
    row["digest"] = study.objective_digest(objective)  # the version alone can't tell a proposal from agreed weights
    return row


def recommended_repeats(row: dict[str, Any], target: float) -> int | None:
    """The smallest runs per case (same on both sides) whose detectable change is at or under ``target`` (S7)."""
    var, n = row.get("pooled_variance"), row.get("cases")
    return stats.repeats_for(var, n, target) if var is not None and n else None


def write_refusal(values: dict[str, dict[str, list[float | None]]], drafts_in_use: bool) -> str | None:
    """Why the table can't be written (M3), or ``None``. Counts scored repeats of each case on any metric."""
    if drafts_in_use:
        return "draft cases are never written to the noise table; drop --include-drafts"
    full = [c for c, v in values.items() if max((len(xs) for xs in v.values()), default=0) >= MIN_REPEATS]
    if len(full) < MIN_CASES:
        return (
            f"{len(full)} approved case(s) have {MIN_REPEATS} scored repeats; the noise table needs at least "
            f"{MIN_CASES} (M3)"
        )
    return None


def _fmt(value: float | None, digits: int = 3) -> str:
    return "–" if value is None else f"{value:.{digits}f}"


def render(
    table: dict[str, Any],
    left_out: list[tuple[str, list[str]]],
    cases: dict[str, int],
    runs_left_out: list[str] | None = None,
    recommendation: str | None = None,
) -> str:
    titles = {key: title for key, title, _ in report.METRICS}
    titles["objective"] = f"Objective v{table['objective']['version']}" if "objective" in table else "Objective"
    head = ["Metric", "Cases", "Pooled SD", "Case SD min/med/max", "Judge share",
            *(f"Detectable r={r}" for r in REPEAT_STEPS)]
    rows = []
    for key, row in table.items():
        spread = row["case_sd"]
        detect = row["detectable_change"] or {}
        share = row["judge_share"]
        rows.append([
            titles[key], str(row["cases"]), _fmt(row["pooled_sd"]),
            "–" if not spread else f"{spread['min']:.3f} / {spread['median']:.3f} / {spread['max']:.3f}",
            "–" if share is None else f"{share:.0%}",
            *(_fmt(detect.get(str(r))) for r in REPEAT_STEPS),
        ])
    out = [f"Cases: {', '.join(f'{c} ({n})' for c, n in sorted(cases.items())) or 'none'}", ""]
    out += report._table(head, rows)
    out += ["", "Length is |ratio − 1|. Detectable change: 5% level, 80% power, r runs per case on both sides.",
            "Judge share is for questions and must-not only; `–` means no re-judge, or no spread to share; 0% is by "
            "construction.",
            COUNT_NOTE]
    if recommendation:
        out += ["", recommendation]
    out += [f"Left out ({name}): inputs differ in {', '.join(differs)}." for name, differs in left_out]
    out += [f"Left out: {who}." for who in runs_left_out or []]
    return "\n".join(out)


def document(
    table: dict[str, Any],
    kept: list[tuple[str, dict[str, Any], dict[str, Any] | None]],
    cases: dict[str, int],
    runs_left_out: list[str] | None = None,
) -> dict[str, Any]:
    """What ``--write`` stores (M4): the table, the study's inputs, the cases and repeats, the files read."""
    return {
        "inputs": kept[0][1].get("inputs") or {},
        "cases": dict(sorted(cases.items())),
        "results_files": [name for name, _, _ in kept],
        "runs_left_out": list(runs_left_out or []),
        "judged_metrics": list(JUDGED),
        "metrics": {k: v for k, v in table.items() if k != "objective"},
        **({"objective": table["objective"]} if "objective" in table else {}),
    }


def main() -> None:
    # The table holds "−" and "–"; a Windows console (cp1252) can't encode them and print() would crash.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run_dirs", nargs="+", help="run dirs or run IDs (pulled from the shared store if not here)")
    parser.add_argument("--include-drafts", action="store_true", help="count draft cases (prints only)")
    parser.add_argument("--write", action="store_true", help=f"write {NOISE_PATH.relative_to(REPO_ROOT)}")
    parser.add_argument("--objective", default="v1", help="objective file to add as a row (default v1); the protocol's wins")
    parser.add_argument("--target", type=float, help="detectable-change target for the recommendation when there is no protocol yet")
    parser.add_argument("--env-file", help="sandbox env, used only to pull a run that isn't here (#1086 R1)")
    args = parser.parse_args()

    from scripts.rc3_eval.store import resolve_runs_cli

    args.run_dirs = resolve_runs_cli(args.run_dirs, args.env_file)  # #1086 R1; the name shown stays the run ID
    loaded = [(Path(d).name, *load_run_dir(Path(d))) for d in args.run_dirs]
    kept, left_out = keep_matching(loaded)
    values, judged, _, runs_left_out = collect(kept, args.include_drafts)
    if not values:
        why = "".join(f"\n  left out: {who}" for who in runs_left_out)
        raise SystemExit(f"no scored runs to measure (draft cases need --include-drafts){why}")
    cases = {c: max(len(xs) for xs in v.values()) for c, v in values.items()}
    table = build_table(values, judged)

    target = args.target
    if study.PROTOCOL_PATH.exists():
        protocol = study.load_protocol()
        objective, target = protocol.objective, protocol.protocol.thresholds.detectable_change_target
    else:
        objective, _ = study.load_objective(args.objective)
        _say("no protocol yet: using the objective given by --objective (a proposal until the protocol session)")
    table["objective"] = objective_row(values, objective)
    recommendation = None
    if target is None:
        recommendation = "Default repeats: no detectable-change target (no protocol, no --target)."
    else:
        row = table["objective"]
        r = recommended_repeats(row, target)
        recommendation = (
            f"Default repeats: no number of runs reaches ±{target} on the objective (no spread, or no cases)."
            if r is None else
            # The exact value, because the table rounds to 3 places (0.0501 shows as 0.050 and isn't under 0.05).
            f"Default repeats: {r} per case reaches a detectable change of "
            f"±{stats.detectable_change(stats.standard_error(row['pooled_variance'], r, r, row['cases'])):.4f} "
            f"(target ±{target}) on objective v{objective.version} with {row['cases']} case(s)."
        )
    print(render(table, left_out, cases, runs_left_out, recommendation))

    if args.write:
        refusal = write_refusal(values, args.include_drafts)
        if refusal:
            raise SystemExit(f"not written: {refusal}")
        NOISE_PATH.parent.mkdir(parents=True, exist_ok=True)
        NOISE_PATH.write_text(
            json.dumps(document(table, kept, cases, runs_left_out), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        _say(f"wrote {NOISE_PATH}")


if __name__ == "__main__":
    main()
