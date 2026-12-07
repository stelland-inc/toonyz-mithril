"""Run the RC3 eval: prime, submit, score and report (#1073 N1, N5-N7, S6, E1, E2).

    python -m scripts.rc3_eval.run [--case narin_ep01 ...] [--repeats N] [--include-drafts] [--set-baseline] \
        [--judge-model ...] [--concurrency 3] [--steal-lease]
    python -m scripts.rc3_eval.run --held-out --use decision|promotion|per_case --reason "..." [--show-held-out-cases]
    python -m scripts.rc3_eval.run --local [--profile NAME | --switches-from RUN] [--candidate NAME] \
        [--no-cache] [--model ...] [--budget-usd X] [--budget-calls N] [--concurrency 8] [--max-concurrency 16]

Each case runs in its own sandbox project as real RC3 script jobs on the sandbox backend. Output goes to
``.rc3_eval/runs/<run ID>/`` (``results.json``, ``report.md`` and the beats each judge call read), and is then uploaded
to the shared store, ``rc3-eval/runs/<run ID>/`` in the sandbox bucket (#1086 T4). If the upload fails the run still
counts: a ``NOT_UPLOADED`` marker is left in the folder for ``store.py push --pending``.

A case another run is working on (its lease on the project is live, #1086 S5) is skipped and reported as not scored;
``--steal-lease`` takes it anyway.

Needs ``RC3_EVAL_USER_ID`` (a sandbox admin) in ``.env.sandbox``, and the backend URL to be the sandbox backend.

``--local`` (#1078 S9) runs the script step in this process from the worker's own code (``scripts/rc3_eval/local.py``)
on the eval's own Gemini key, ``RC3_EVAL_GEMINI_API_KEY`` in ``.env.sandbox``, and refuses to start without it. Its
switches come from a profile, a sandbox results folder, or by default the latest sandbox run of the same case. Local
results never become the baseline.

``--held-out --use decision|promotion|per_case --reason "..."`` (#1076 H3, S12-S14) runs the held-out cases only, and
only on sandbox. It records the use in ``eval/data/rc3/held_out_uses.jsonl`` first and refuses when the version's points
are spent. The cases are fetched into a temporary directory that is deleted when the run ends, even on error, and the
run folder is written there too. Its results go under the held-out prefix (#1086 S8), not to the shared store. This
machine keeps only a totals report (overall and per-genre means) in ``.rc3_eval/held-out-reports/<run ID>.md``.
``--show-held-out-cases`` (with ``--use per_case``) prints the per-case report, which reads like a train report, once
at the end; it is stored under the held-out prefix only. Without ``--held-out`` this command never reads the held-out
cases.
"""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts import _sandbox

# heldout.COSTS, repeated so that the CLI and its checks import no held-out module before a held-out run; a test keeps
# the two equal.
HELD_OUT_COSTS = {"decision": 1, "promotion": 2, "per_case": 3}
DEFAULT_CONCURRENCY = 3
LOCAL_CONCURRENCY = 8  # until the eval key's measured limits (#1078 Q6) say otherwise


def _git(*args: str) -> str:
    done = subprocess.run(["git", *args], cwd=_sandbox.REPO_ROOT, capture_output=True, text=True, check=False)
    return done.stdout.strip() if done.returncode == 0 else ""


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def run_inputs(run: dict[str, Any]) -> dict[str, Any]:
    """The prompt versions and model the run doc itself records (N5): the truth about what the backend ran."""
    versions: dict[str, list[str]] = {}
    for call in run.get("calls") or []:
        stage, version = call.get("stage"), call.get("promptVersion")
        if stage and version and version not in versions.setdefault(stage, []):
            versions[stage].append(version)
    model = run.get("model") or {}
    return {
        "model": model.get("model"),
        "provider": model.get("provider"),
        "prompt_versions": versions,
        "candidate": run.get("candidate"),  # #1077 P5: {name, version} when a candidate 02 text ran
    }


async def run_all(args: argparse.Namespace, sandbox: _sandbox.Sandbox) -> int:
    # app loads only here, after the guard.
    from scripts.rc3_eval import report, store, study
    from scripts.rc3_eval.case import CASE_ROOTS, load_cases
    from scripts.rc3_eval.ids import new_run_id
    from scripts.rc3_eval.noise import NOISE_PATH
    from scripts.rc3_eval.sandbox_client import STATE_DIR

    if args.held_out:
        return await run_held_out(args, sandbox)
    _check_candidate(args.candidate)
    try:
        cases = load_cases(ids=args.case or None, include_drafts=args.include_drafts)
    except ValueError as err:
        raise SystemExit(str(err)) from err
    if not cases:
        raise SystemExit("no cases to run (draft cases need --include-drafts)")

    run_id = new_run_id()  # #1086 S2: unique across machines
    out_dir = STATE_DIR / "runs" / run_id
    baseline_path = CASE_ROOTS[0] / "baseline.json"
    results = await run_cases(args, sandbox, cases, run_id, out_dir)
    objective = study.current_objective()
    results["objective"] = report.objective_record(objective)  # #1075 E2: the objective this report was read with
    report.write(
        results, out_dir, report.load_baseline(baseline_path),
        report.load_noise(NOISE_PATH),
        objective, report.load_agreement(study.STUDY_DIR / "agreement.json"),
    )
    _say(f"report: {out_dir / 'report.md'}")
    _say(await store.push_or_mark(out_dir))  # #1086 T4, S9: never changes the exit code

    not_scored = results["summary"]["not_scored"]
    if args.set_baseline:
        try:
            report.write_baseline(results, baseline_path)
        except ValueError as err:
            _say(f"baseline not written: {err}")
            return 1
        _say(f"baseline written: {baseline_path} ({results['summary']['overall']['cases']} case(s))")
    return 1 if not_scored else 0


async def run_held_out(args: argparse.Namespace, sandbox: _sandbox.Sandbox) -> int:
    """#1076 H3, S12-S14; #1086 S8: charge the budget, fetch the held-out cases into a temporary directory, run them
    there, and keep the results under the held-out prefix only. The directory goes when the run ends, even on error."""
    from scripts.rc3_eval import heldout, report, study
    from scripts.rc3_eval.ids import new_run_id
    from scripts.rc3_eval.noise import NOISE_PATH

    _check_candidate(args.candidate)
    run_id = new_run_id("heldout")
    try:
        version = heldout.current_version()
        # Charged before anything is fetched: a run that fails after this has still seen the set (S13).
        use = heldout.charge(args.use, args.reason, version, run_id=run_id)
    except heldout.HeldOutError as err:
        raise SystemExit(str(err)) from None
    left = heldout.points_left(heldout.read_uses(), version)
    _say(f"held-out v{version}: {use['kind']} use, {use['points']} point(s) charged, {left} left")
    show = args.show_held_out_cases
    with tempfile.TemporaryDirectory(prefix="rc3-heldout-") as tmp:
        try:
            cases = await heldout.load(Path(tmp), version)
        except heldout.HeldOutError as err:
            raise SystemExit(str(err)) from None
        out_dir = Path(tmp) / "runs" / run_id  # #1086 S8: never under .rc3_eval/runs/
        results = await run_cases(args, sandbox, cases, run_id, out_dir, hide_cases=not show)
        results["held_out"] = {
            "version": version, "use": use["kind"], "points": use["points"], "points_left": left,
            "reason": use["reason"], "show_cases": show,
        }
        objective = study.current_objective()
        results["objective"] = report.objective_record(objective)
        agreement = report.load_agreement(study.STUDY_DIR / "agreement.json")
        # No baseline: baseline.json holds train cases only.
        report.write(results, out_dir, None, report.load_noise(NOISE_PATH), objective, agreement)
        # #1086 S8: this machine keeps totals only. Per-case results that were paid for are printed once, here, and
        # kept under the held-out prefix only. Written before the upload, which moves the folder away when it fails.
        kept = heldout.keep_report(out_dir, report.render_held_out(results, objective, agreement))
        if show:
            print((out_dir / "report.md").read_text(encoding="utf-8"), flush=True)
        _say(await heldout.upload_run(out_dir, version))
        _say(f"report (totals only): {kept}")
    return 1 if results["summary"]["not_scored"] else 0


def _check_candidate(candidate: str | None) -> None:
    if candidate:
        from app.prompts.rc3_candidates import CANDIDATES

        if candidate not in CANDIDATES:
            raise SystemExit(f"unknown candidate {candidate!r}; registered: {', '.join(sorted(CANDIDATES)) or 'none'}")


async def run_cases(
    args: argparse.Namespace,
    sandbox: _sandbox.Sandbox,
    cases: list[Any],
    run_id: str,
    out_dir: Path,
    *,
    hide_cases: bool = False,
) -> dict[str, Any]:
    """Prime, submit and score ``cases`` on sandbox; the results with their summary, not yet written.

    ``hide_cases`` (a held-out run without ``--show-held-out-cases``, #1076 S14): progress names cases by number and
    prints no scores, and no beat files are written.
    """
    from app.prompts.rc3_eval_answer import ACTIVE_RC3_EVAL_ANSWER_PROMPT as ANSWER
    from app.prompts.rc3_eval_grade import ACTIVE_RC3_EVAL_GRADE_PROMPT as GRADE
    from scripts.rc3_eval import report, score, store
    from scripts.rc3_eval.case import case_digest
    from scripts.rc3_eval.local import env_config_switches
    from scripts.rc3_eval.sandbox_client import (
        InputMismatchError,
        LeasedError,
        RunFailedError,
        RunTimeoutError,
        SandboxClient,
        input_mismatch,
        lease_until,
    )

    candidate = args.candidate or None
    client = SandboxClient(sandbox)
    runner = store.git_user()  # who holds a lease (#1086 S5)
    jobs = asyncio.Semaphore(args.concurrency)  # N6: this many script jobs at a time, priming runs included
    started = datetime.now(UTC)
    numbers = {case.case_id: n for n, case in enumerate(cases, start=1)}

    def name(case: Any) -> str:
        return f"case {numbers[case.case_id]}" if hide_cases else case.case_id

    def failure(err: Exception) -> tuple[str, str]:
        if isinstance(err, RunTimeoutError):
            return "timeout", str(err)
        if isinstance(err, InputMismatchError):
            return "input_mismatch", ", ".join(err.differs)
        if isinstance(err, RunFailedError):
            return "failed", str(err)
        return "failed", f"{type(err).__name__}: {err}"

    async def one_repeat(case: Any, project_id: str, repeat: int, judge_model: str) -> dict[str, Any]:
        record: dict[str, Any] = {
            "case_id": case.case_id, "genre": case.genre, "draft": case.draft, "repeat": repeat,
            "project_id": project_id, "run_id": None, "status": "failed", "reason": None,
            "case_digest": case_digest(case.directory),  # #1075 J4: lets a later re-judge spot an edited case
        }
        try:
            async with jobs:
                record["run_id"] = await client.submit(project_id, case)
                _say(f"  {name(case)} #{repeat}: submitted" + ("" if hide_cases else f" {record['run_id']}"))
                run = await client.wait(project_id, record["run_id"])
        except Exception as err:  # noqa: BLE001 - one bad run must not stop the others; it is reported, not scored
            record["status"], record["reason"] = failure(err)
            _say(f"  {name(case)} #{repeat}: {record['status']} ({record['reason']})")
            return record

        record["inputs"] = run_inputs(run)
        # #1078 S9: the run's own switches, so a local run of this case can use the same ones.
        record["env_config"] = env_config_switches(run.get("envConfig"))
        record["script_digest"] = (run.get("views") or {}).get("scriptDigest")
        differs = input_mismatch(case, run, candidate)  # N7, #1077 P5
        if differs:
            record["status"], record["reason"] = "input_mismatch", ", ".join(differs)
            _say(f"  {name(case)} #{repeat}: input_mismatch ({record['reason']})")
            return record
        if not hide_cases:
            beats_file = out_dir / "beats" / f"{case.case_id}-{repeat}.txt"
            beats_file.parent.mkdir(parents=True, exist_ok=True)
            beats_file.write_text("\n".join(score.beat_lines(run)) + "\n", encoding="utf-8")
        try:
            record["scores"] = await score.score_run(case, run, judge_model)
        except Exception as err:  # noqa: BLE001 - a judge call that fails leaves the run unscored, not zero
            record["status"], record["reason"] = "score_error", f"{type(err).__name__}: {err}"
            _say(f"  {name(case)} #{repeat}: score_error ({record['reason']})")
            return record
        record["status"] = "scored"
        _say(f"  {name(case)} #{repeat}: scored" + (
            "" if hide_cases else f" (questions {record['scores']['questions']['score']:.2f})"))
        return record

    def case_record(case: Any, stage: str, project_id: str | None, status: str, reason: str,
                    job_run_id: str | None = None) -> dict[str, Any]:
        return {
            "case_id": case.case_id, "genre": case.genre, "draft": case.draft, "repeat": 0, "stage": stage,
            "project_id": project_id, "run_id": job_run_id, "status": status, "reason": reason,
        }

    async def one_case(case: Any, judge_model: str) -> list[dict[str, Any]]:
        project_id = None
        leased = False
        try:
            try:
                async with jobs:
                    project_id = await client.ensure_project(case)  # #1086 S4: found, adopted or created
                    # #1086 S5: one runner per case, taken right before priming (in the same job slot, so a case
                    # waiting for a slot doesn't spend its lease's time).
                    held = await client.take_lease(
                        project_id, run_id, lease_until(args.repeats), by=runner, steal=args.steal_lease
                    )
                    leased = True
                    if held:
                        until = held["until"].astimezone(UTC)
                        _say(f"{name(case)}: warning: took the lease from {held.get('by')} ({held.get('run_id')}), "
                             f"held until {until:%Y-%m-%d %H:%M:%S}Z; that run may still be using the project")
                    # A stale field from an earlier --candidate run must not reach the priming run (#1077 P5).
                    await client.set_candidate(project_id, None)
                    did = await client.prime(case, project_id)
            except LeasedError as err:
                _say(f"{name(case)}: skipped ({err}); --steal-lease takes it anyway")
                return [case_record(case, "lease", project_id, "skipped", str(err))]
            except Exception as err:  # noqa: BLE001 - reported per case
                status, reason = failure(err)
                _say(f"{name(case)}: priming {status} ({reason})")
                return [case_record(case, "priming", project_id, status, f"priming: {reason}",
                                    getattr(err, "run_id", None))]
            return await scored_case(case, did, judge_model)
        finally:
            # Released when the case's repeats end, whatever happened to them; a crashed run's lease expires.
            if leased:
                try:
                    await client.release_lease(project_id, run_id)
                except Exception as err:  # noqa: BLE001 - the lease expires by itself
                    _say(f"{name(case)}: lease not released ({type(err).__name__}: {err}); it expires by itself")

    async def scored_case(case: Any, did: dict[str, Any], judge_model: str) -> list[dict[str, Any]]:
        # #1077 P5: priming runs as deployed (the field was cleared above); the scored repeats run the candidate.
        try:
            await client.set_candidate(did["project_id"], candidate)
        except Exception as err:  # noqa: BLE001 - reported per case
            status, reason = failure(err)
            _say(f"{name(case)}: candidate {status} ({reason})")
            return [case_record(case, "candidate", did["project_id"], status, f"candidate: {reason}")]
        _say(f"{name(case)}: " + ("" if hide_cases else f"project {did['project_id']}, ") + (
            f"primed with {did['primed_with']}" if "primed_with" in did else "already primed"
        ) + (", contract saved" if "contract_saved" in did else ""))
        records = await asyncio.gather(
            *(one_repeat(case, did["project_id"], n, judge_model) for n in range(1, args.repeats + 1))
        )
        for record in records:
            record["primed"] = {k: v for k, v in did.items() if k != "project_id"}
        return list(records)

    try:
        models = await client.script_models()
        config = await client.config()
        judge_model = args.judge_model or (models.get("choices") or {}).get("gemini") or models["default"]["model"]
        _say(f"{len(cases)} case(s) × {args.repeats}, judge {judge_model}" + (
            "" if hide_cases else f", output {out_dir}"))
        per_case = await asyncio.gather(*(one_case(case, judge_model) for case in cases))
    finally:
        await client.aclose()

    runs = [record for records in per_case for record in records]
    versions: dict[str, list[str]] = {}
    for record in runs:
        for stage, seen in ((record.get("inputs") or {}).get("prompt_versions") or {}).items():
            versions[stage] = sorted({*versions.get(stage, []), *seen})
    results: dict[str, Any] = {
        "run_id": run_id,
        "started_at": started.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "inputs": {
            # N5. The runner's checkout is not the backend's: the backend does not report its version.
            "runner_git_sha": _git("rev-parse", "HEAD") or "unknown",
            "runner_git_dirty": bool(_git("status", "--porcelain", "--untracked-files=no")),
            "backend_sha": "unknown",
            "backend_url": sandbox.backend_url,
            "firestore_project": sandbox.project_id,
            "config": config,
            "script_models": sorted({m for r in runs if (m := (r.get("inputs") or {}).get("model"))}),
            "prompt_versions": dict(sorted(versions.items())),
            "judge_model": judge_model,
            "eval_prompt_versions": {"rc3_eval_answer": ANSWER.version, "rc3_eval_grade": GRADE.version},
            "repeats": args.repeats,
            "concurrency": args.concurrency,
            "candidate": candidate,
        },
        "runs": runs,
    }
    results["summary"] = report.summarise(runs)
    return results


async def run_all_local(args: argparse.Namespace) -> int:
    """#1078 S9, L1: the same cases, scoring and report as sandbox mode, with the script step run in this process."""
    import os
    from dataclasses import asdict

    from app.prompts.rc3_eval_answer import ACTIVE_RC3_EVAL_ANSWER_PROMPT as ANSWER
    from app.prompts.rc3_eval_grade import ACTIVE_RC3_EVAL_GRADE_PROMPT as GRADE
    from scripts.rc3_eval import local, report, store, study
    from scripts.rc3_eval.case import CASE_ROOTS, load_cases
    from scripts.rc3_eval.ids import new_run_id
    from scripts.rc3_eval.limits import AdaptiveLimiter, Budget, Limits
    from scripts.rc3_eval.noise import NOISE_PATH
    from scripts.rc3_eval.sandbox_client import STATE_DIR

    api_key = os.environ.get(_sandbox.EVAL_KEY_ENV, "")
    if not api_key:
        raise SystemExit(f"{_sandbox.EVAL_KEY_ENV} is not set (.env.sandbox); local runs use the eval's own key (S11)")
    try:
        cases = load_cases(ids=args.case or None, include_drafts=args.include_drafts)
    except ValueError as err:
        raise SystemExit(str(err)) from err
    if not cases:
        raise SystemExit("no cases to run (draft cases need --include-drafts)")
    if args.candidate:
        from app.prompts.rc3_candidates import CANDIDATES

        if args.candidate not in CANDIDATES:
            raise SystemExit(
                f"unknown candidate {args.candidate!r}; registered: {', '.join(sorted(CANDIDATES)) or 'none'}"
            )
    try:
        switches_from = await store.resolve_run(args.switches_from) if args.switches_from else None  # #1086 R1
    except store.StoreError as err:
        raise SystemExit(f"--switches-from: {err}") from None
    setups = await local.resolve_setups(cases, args.profile, switches_from)
    model = args.model or _local_model(cases, setups)
    judge_model = args.judge_model or model

    run_id = new_run_id("local")  # #1086 S2
    out_dir = STATE_DIR / "runs" / run_id
    limits = Limits(AdaptiveLimiter(args.concurrency, ceiling=args.max_concurrency or args.concurrency * 2))
    budget = Budget(usd=args.budget_usd, calls=args.budget_calls)
    _say(f"{len(cases)} case(s) × {args.repeats}, local, script {model}, judge {judge_model}, "
         f"01 cache {'off' if args.no_cache else 'on'}, output {out_dir}")
    done = await local.run_local(
        cases, local.Templates(candidate=args.candidate or None), setups, args.repeats, budget, not args.no_cache,
        model=model, judge_model=judge_model, api_key=api_key, limits=limits, out_dir=out_dir,
    )
    runs = done["runs"]
    versions: dict[str, list[str]] = {}
    for record in runs:
        for stage, seen in ((record.get("inputs") or {}).get("prompt_versions") or {}).items():
            versions[stage] = sorted({*versions.get(stage, []), *seen})
    results: dict[str, Any] = {
        "run_id": run_id,
        "started_at": done["started_at"],
        "finished_at": done["finished_at"],
        "inputs": {
            "mode": local.LOCAL,
            "runner_git_sha": _git("rev-parse", "HEAD") or "unknown",
            "runner_git_dirty": bool(_git("status", "--porcelain", "--untracked-files=no")),
            # Local runs the runner's own checkout, so its SHA is the code's.
            "backend_sha": _git("rev-parse", "HEAD") or "unknown",
            "backend_url": "local",
            "firestore_project": None,
            "config": {
                "qualityProfile": args.profile,
                "switches": {cid: {"from": s.source, **asdict(s.switches),
                                   "fidelity_contract": s.fidelity_contract} for cid, s in setups.items()},
            },
            "script_models": sorted({m for r in runs if (m := (r.get("inputs") or {}).get("model"))}),
            "prompt_versions": dict(sorted(versions.items())),
            "judge_model": judge_model,
            "eval_prompt_versions": {"rc3_eval_answer": ANSWER.version, "rc3_eval_grade": GRADE.version},
            "repeats": args.repeats,
            "concurrency": args.concurrency,
            "candidate": args.candidate or None,
            "cache": not args.no_cache,
            "cached_01": done["cached_01"],
        },
        "local": {
            "time_s": done["time_s"],
            "cost_usd": done["cost_usd"],
            "limits": done["limits"],
            "budget": done["budget"],
            "not_started": done["not_started"],
            "parity": local.parity_status(),
        },
        "runs": runs,
    }
    results["summary"] = report.summarise(runs)
    objective = study.current_objective()
    results["objective"] = report.objective_record(objective)
    report.write(
        results, out_dir, report.load_baseline(CASE_ROOTS[0] / "baseline.json"),
        report.load_noise(NOISE_PATH),
        objective, report.load_agreement(study.STUDY_DIR / "agreement.json"),
    )
    _say(f"report: {out_dir / 'report.md'} (${done['cost_usd']:.2f}, {done['time_s'] / 60:.1f} min)")
    _say(await store.push_or_mark(out_dir))  # #1086 T4, S9
    return 1 if results["summary"]["not_scored"] or done["not_started"] else 0


def _local_model(cases: list[Any], setups: dict[str, Any]) -> str:
    """The script model of the sandbox runs the switches came from; else what this env's settings resolve to."""
    providers = {case.provider for case in cases}
    if providers != {"gemini"}:
        raise SystemExit(f"local runs call Gemini only; cases ask for {', '.join(sorted(providers))}")
    seen = {s.model for s in setups.values() if s.model}
    if len(seen) > 1:
        raise SystemExit(f"the reference sandbox runs used different models ({', '.join(sorted(seen))}); pass --model")
    if seen:
        return seen.pop()
    from app.config import get_settings
    from app.core.llm_stage_selection import resolve_stage_llm

    settings = get_settings()
    provider_id, model = resolve_stage_llm(
        "story_adaptation", settings.story_adaptation_llm_provider, settings.story_adaptation_llm_model, "gemini"
    )
    if provider_id != "gemini":
        raise SystemExit(f"the script model resolves to {provider_id}; local runs call Gemini only; pass --model")
    return model


def held_out_arg_problem(args: argparse.Namespace) -> str | None:
    """Why the held-out flags don't go together (H3, S13), or ``None``."""
    if not args.held_out:
        given = [flag for flag, on in (("--use", args.use), ("--reason", args.reason),
                                       ("--show-held-out-cases", args.show_held_out_cases)) if on]
        return f"{', '.join(given)}: only with --held-out" if given else None
    if not args.use or not (args.reason or "").strip():
        return "--held-out needs --use and --reason (every held-out use is recorded, S13)"
    if args.show_held_out_cases and args.use != "per_case":
        return "--show-held-out-cases is a per-case look: pass --use per_case (3 points)"
    clashes = [flag for flag, on in (("--local", args.local), ("--set-baseline", args.set_baseline),
                                     ("--case", args.case), ("--include-drafts", args.include_drafts)) if on]
    if clashes:
        return (f"{', '.join(clashes)}: not with --held-out (it runs every held-out case on sandbox, and the baseline "
                "holds train cases only)")
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--case", action="append", help="case ID; repeat for several (default: all)")
    parser.add_argument("--repeats", type=int, default=1, help="scored runs per case (S6)")
    parser.add_argument("--include-drafts", action="store_true", help="also run draft cases (never in the means)")
    parser.add_argument("--set-baseline", action="store_true", help="write eval/data/rc3/baseline.json from this run")
    parser.add_argument(
        "--candidate", help="run a registered candidate 02 text (#1077); needs the sandbox's RC3_CANDIDATES_ENABLED"
    )
    parser.add_argument(
        "--steal-lease", action="store_true",
        help="run a case even while another run holds its lease (#1086 S5); that run's priming may clash with this one",
    )
    parser.add_argument("--judge-model", help="Gemini model for the answer and grade calls (default: the script model)")
    parser.add_argument(
        "--concurrency", type=int, help=f"script jobs at a time (N6; default {DEFAULT_CONCURRENCY}); with --local, "
        f"model calls at a time to start with (default {LOCAL_CONCURRENCY})"
    )
    held_group = parser.add_argument_group("held-out (#1076 S12-S14)")
    held_group.add_argument("--held-out", action="store_true", help="run the held-out cases only, charging the budget")
    held_group.add_argument("--use", choices=sorted(HELD_OUT_COSTS), help="what this held-out use is for (S13): "
                            + ", ".join(f"{k} {v} point(s)" for k, v in HELD_OUT_COSTS.items()))
    held_group.add_argument("--reason", help="why the held-out set is used; recorded in held_out_uses.jsonl")
    held_group.add_argument("--show-held-out-cases", action="store_true",
                            help="per-case rows, reasons and beats in the held-out report (needs --use per_case)")
    local_group = parser.add_argument_group("local mode (#1078)")
    local_group.add_argument("--local", action="store_true", help="run the script step here, not on sandbox")
    switches = local_group.add_mutually_exclusive_group()
    switches.add_argument("--profile", help="switches from this quality profile")
    switches.add_argument("--switches-from", help="switches from this sandbox run (a run dir or run ID)")
    local_group.add_argument("--no-cache", action="store_true", help="don't reuse cached 01 replies")
    local_group.add_argument("--model", help="script model (default: the reference sandbox run's)")
    local_group.add_argument("--budget-usd", type=float, help="start no run that would cross this estimated cost")
    local_group.add_argument("--budget-calls", type=int, help="start no run that would cross this many model calls")
    local_group.add_argument("--max-concurrency", type=int, help="ceiling for the adaptive concurrency")
    parser.add_argument("--env-file", default=_sandbox.DEFAULT_ENV_FILE)
    parser.add_argument("--backend-url")
    args = parser.parse_args()
    if args.concurrency is None:
        args.concurrency = LOCAL_CONCURRENCY if args.local else DEFAULT_CONCURRENCY
    local_only = [
        name for name in ("profile", "switches_from", "model", "budget_usd", "budget_calls", "max_concurrency")
        if getattr(args, name) is not None
    ] + (["no_cache"] if args.no_cache else [])
    if local_only and not args.local:
        parser.error(f"{', '.join('--' + n.replace('_', '-') for n in local_only)}: only with --local")
    if args.local and args.steal_lease:
        parser.error("--steal-lease: sandbox runs only; a local run primes no project (#1086 S5)")
    if args.local and args.set_baseline:
        parser.error("--set-baseline is written from sandbox runs only; sandbox stays the reference (#1078)")
    if args.repeats < 1 or args.concurrency < 1:
        parser.error("--repeats and --concurrency must be at least 1")
    if args.set_baseline and args.case:
        # The baseline is rewritten whole from this run (E2); a subset would silently drop the other cases from it.
        parser.error("--set-baseline needs a run of every case; leave out --case")

    if args.set_baseline and args.candidate:
        parser.error("--set-baseline writes the deployed text's baseline; leave out --candidate")
    problem = held_out_arg_problem(args)
    if problem:
        parser.error(problem)

    if args.local:
        _sandbox.prepare(args.env_file, args.backend_url, require_user=False, require_backend=False)
        raise SystemExit(asyncio.run(run_all_local(args)))
    sandbox = _sandbox.prepare(args.env_file, args.backend_url)  # before any app import
    raise SystemExit(asyncio.run(run_all(args, sandbox)))


if __name__ == "__main__":
    main()
