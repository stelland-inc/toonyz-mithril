"""The optimizer's commands (#1079 L1, L5, L6).

    python -m scripts.rc3_optimizer run --budget-usd 40 --reflector-model <model> [--generations 5] [--seed N]
        [--exploratory] [--run-cost-usd X] [--profile NAME | --switches-from RUN] [--model M] [--judge-model M]
        [--case ID ...]
    python -m scripts.rc3_optimizer report O001 [--out PATH]
    python -m scripts.rc3_optimizer promote O001

``run`` refuses to start until #1078's parity check has passed, unless ``--exploratory`` (S14: train only, logged,
never promoted). It writes ``eval/experiments/O<NNN>.yaml`` after every generation and after a stop (L4).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from scripts import _sandbox

DEFAULT_GENERATIONS = 5  # the pilot (S9)


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


# --- run (L1) --------------------------------------------------------------------------------------------------------


def check_start(parity: dict[str, Any] | None, exploratory: bool) -> None:
    """S14: a run that may be promoted needs #1078's local-against-sandbox parity check passed."""
    if exploratory or (parity and parity.get("passed")):
        return
    when = f" (last check {parity.get('date') or 'undated'}: not passed)" if parity else ""
    raise SystemExit(
        f"local parity has not passed{when}; scores from this run couldn't be promoted. Pass --exploratory for a "
        "train-only run that is logged and never promoted (S14)."
    )


def train_cases(cases: list[Any], split: Any, say: Any = _say) -> list[Any]:
    """Cases whose series isn't held-out (#1076). A held-out case should not be in the repo; it's left out if it is."""
    if split is None:
        return list(cases)
    out = []
    for case in cases:
        if split.side(case.series) == "held_out":
            say(f"{case.case_id}: series {case.series!r} is held-out; left out (run heldout.py put)")
            continue
        out.append(case)
    return out


def heldout_names(split: Any, exploratory: bool) -> tuple[set[str], dict[str, Any]]:
    """The held-out names for the name guard (G2) and what the O-file records of them."""
    from scripts.rc3_optimizer import guards

    if split is None:
        if not exploratory:
            raise SystemExit("eval/data/rc3/split.yaml not found: no held-out set to guard names against (#1076)")
        return set(), {"version": None, "note": "no split yet (exploratory)"}
    try:
        names = guards.load_heldout_names(split.held_out_version)
    except guards.GuardSetupError as err:
        raise SystemExit(str(err)) from err
    return names, {"version": split.held_out_version, "count": len(names)}


def measured_run_cost(runs_dir: Path | None = None) -> float | None:
    """#1078's measured mean cost of one local run: the newest local results with finished runs."""
    from scripts.rc3_eval.sandbox_client import STATE_DIR

    runs_dir = runs_dir or STATE_DIR / "runs"
    if not runs_dir.is_dir():
        return None
    for folder in sorted((p for p in runs_dir.iterdir() if p.is_dir()), reverse=True):
        path = folder / "results.json"
        if not path.is_file():
            continue
        try:
            results = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if (results.get("inputs") or {}).get("mode") != "local":
            continue
        finished = [r for r in results.get("runs") or [] if r.get("calls")]
        if finished:
            return sum(float(r.get("cost_usd") or 0.0) for r in finished) / len(finished)
    return None


async def run_command(args: argparse.Namespace) -> int:
    from app.prompts.rc3_learned_rules import LEARNED_RULES
    from scripts.rc3_eval import local, study
    from scripts.rc3_eval import split as split_mod
    from scripts.rc3_eval.case import load_cases
    from scripts.rc3_eval.run import _local_model
    from scripts.rc3_optimizer import experiment, guards, loop, reflect
    from scripts.rc3_optimizer.candidate import Store

    parity = local.parity_status()
    check_start(parity, args.exploratory)
    objective = study.current_objective()
    if objective is None:
        raise SystemExit("no objective (eval/data/rc3/objective/): the optimizer needs #1075's objective")
    noise = loop.load_noise(objective)
    split = split_mod.load_split()
    try:
        cases = train_cases(load_cases(ids=args.case or None), split)
    except ValueError as err:
        raise SystemExit(str(err)) from err
    if not cases:
        raise SystemExit("no train cases to run")
    held_names, held_record = heldout_names(split, args.exploratory)
    from scripts.rc3_eval import store as eval_store

    try:
        switches_from = await eval_store.resolve_run(args.switches_from) if args.switches_from else None  # #1086 R1
    except eval_store.StoreError as err:
        raise SystemExit(f"--switches-from: {err}") from None
    setups = await local.resolve_setups(cases, args.profile, switches_from)
    model = args.model or _local_model(cases, setups)
    judge_model = args.judge_model or model

    run = experiment.next_run()
    store = Store(run)
    ledger = loop.Ledger(usd=args.budget_usd, run_cost_usd=args.run_cost_usd or measured_run_cost())
    ask = reflect.gemini_ask(args.reflector_model, spend=ledger.spend)
    fixed = loop.fixed_inputs(cases, objective, noise, judge_model, model, setups, args.reflector_model)

    def inputs_now() -> dict[str, Any]:
        # A moved objective or noise table fails to load against the other: either way, it moved (S10).
        try:
            now_objective = study.current_objective()
            now_noise = loop.load_noise(now_objective)
        except (SystemExit, AttributeError) as err:
            return {**fixed, "noise": {"unreadable": str(err)}}
        return loop.fixed_inputs(cases, now_objective, now_noise, judge_model, model, setups, args.reflector_model)

    settings = {
        "generations": args.generations, "seed": args.seed, "budget_usd": args.budget_usd,
        "run_cost_usd": ledger.run_cost_usd, "reflector_model": args.reflector_model, "cache": True,
        **{k: v for k, v in vars(loop.Settings()).items()},
    }
    writer = experiment.Writer(run, settings, args.exploratory, extra_inputs={
        "held_out_names": held_record,
        "parity": {k: parity.get(k) for k in ("passed", "date")} if parity else None,
        "seed_block": [rid for rid, _ in LEARNED_RULES],
    })
    state = loop.State(
        store=store, cases=cases, objective=objective, noise=noise,
        runner=loop.local_runner(setups, model=model, judge_model=judge_model,
                                 concurrency=args.concurrency or local.DEFAULT_CONCURRENCY),
        ask=ask, conflict=reflect.conflict_ask(ask, guards.fixed_text()),
        names=guards.train_names(cases) | held_names, ledger=ledger, fixed=fixed, inputs_now=inputs_now,
        seed=args.seed, say=_say,
    )
    _say(f"O{run}: {len(cases)} train case(s), up to {args.generations} generation(s), ${args.budget_usd:.2f}, "
         f"script {model}, judge {judge_model}, reflector {args.reflector_model}"
         f"{', exploratory' if args.exploratory else ''}; log {writer.path}")
    try:
        reason = await loop.run(state, args.generations, after_generation=writer)
    except BaseException as err:  # a kill or a crash: keep the log with what finished (L4)
        state.stop = state.stop or f"interrupted: {type(err).__name__}"
        writer(state, status="interrupted")
        raise
    _say(f"O{run} stopped ({reason}); `python -m scripts.rc3_optimizer report O{run}`")
    return 0


# --- report and promote (L5, L6) -------------------------------------------------------------------------------------


def report_command(args: argparse.Namespace) -> int:
    from scripts.rc3_optimizer import experiment, promote

    exp = experiment.load(experiment.experiment_path(experiment.parse_id(args.run)))
    text = promote.report(exp)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        _say(f"report: {args.out}")
    else:
        print(text, end="")
    return 0


def promote_command(args: argparse.Namespace) -> int:
    from app.prompts.rc3_learned_rules import LEARNED_RULES
    from scripts.rc3_corrections import rules as rules_mod
    from scripts.rc3_optimizer import experiment, promote

    exp = experiment.load(experiment.experiment_path(experiment.parse_id(args.run)))
    text, _ = promote.promote(exp, rules_mod.load_rules(), list(LEARNED_RULES), promote.load_uses())
    print(text, end="")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rc3_optimizer", description=__doc__.splitlines()[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run the optimizer (S5-S10)")
    run.add_argument("--generations", type=int, default=DEFAULT_GENERATIONS)
    run.add_argument("--budget-usd", type=float, required=True, help="stop before a step that would cross it (L2)")
    run.add_argument("--reflector-model", required=True, help="the stronger Gemini model on the eval key (S2, Q7)")
    run.add_argument("--seed", type=int, default=0)
    run.add_argument("--exploratory", action="store_true", help="before parity has passed: logged, never promoted")
    run.add_argument("--run-cost-usd", type=float,
                     help="mean cost of one local run until this run has its own (default: the newest local results)")
    switches = run.add_mutually_exclusive_group()
    switches.add_argument("--profile", help="switches from this quality profile")
    switches.add_argument("--switches-from", help="switches from this sandbox run (a run dir or run ID)")
    run.add_argument("--model", help="script model (default: the reference sandbox run's)")
    run.add_argument("--judge-model", help="judge model (default: the script model)")
    run.add_argument("--case", action="append", help="train case ID; repeat for several (default: all train)")
    run.add_argument("--concurrency", type=int, help="model calls at a time to start with")
    run.add_argument("--env-file", default=_sandbox.DEFAULT_ENV_FILE)
    report = sub.add_parser("report", help="the run's report (L5)")
    report.add_argument("run", help="O<NNN>")
    report.add_argument("--out", help="write the report here instead of printing it")
    promote = sub.add_parser("promote", help="the promotion checklist and draft rules (L6, S12)")
    promote.add_argument("run", help="O<NNN>")
    args = parser.parse_args(argv)

    if args.command == "run":
        if args.generations < 1 or args.budget_usd <= 0:
            parser.error("--generations must be at least 1 and --budget-usd above 0")
        _sandbox.prepare(args.env_file, require_user=False, require_backend=False)  # before any app import
        return asyncio.run(run_command(args))
    if args.command == "report":
        return report_command(args)
    return promote_command(args)


if __name__ == "__main__":
    raise SystemExit(main())
