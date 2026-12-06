"""Run the RC3 eval: prime, submit, score and report (#1073 N1, N5-N7, S6, E1, E2).

    python -m scripts.rc3_eval.run [--case narin_ep01 ...] [--repeats N] [--include-drafts] [--set-baseline] \
        [--judge-model ...] [--concurrency 3]

Each case runs in its own sandbox project as real RC3 script jobs on the sandbox backend. Output goes to
``.rc3_eval/runs/<UTC timestamp>/`` (``results.json``, ``report.md`` and the beats each judge call read).

Needs ``RC3_EVAL_USER_ID`` (a sandbox admin) in ``.env.sandbox``, and the backend URL to be the sandbox backend.
"""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
from datetime import UTC, datetime
from typing import Any

from scripts import _sandbox

DEFAULT_CONCURRENCY = 3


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
    from app.prompts.rc3_eval_answer import ACTIVE_RC3_EVAL_ANSWER_PROMPT as ANSWER
    from app.prompts.rc3_eval_grade import ACTIVE_RC3_EVAL_GRADE_PROMPT as GRADE
    from scripts.rc3_eval import report, score, study
    from scripts.rc3_eval.case import CASE_ROOTS, case_digest, load_cases
    from scripts.rc3_eval.noise import NOISE_PATH
    from scripts.rc3_eval.sandbox_client import (
        STATE_DIR,
        InputMismatchError,
        RunFailedError,
        RunTimeoutError,
        SandboxClient,
        input_mismatch,
    )

    candidate = args.candidate or None
    if candidate:
        from app.prompts.rc3_candidates import CANDIDATES

        if candidate not in CANDIDATES:
            raise SystemExit(f"unknown candidate {candidate!r}; registered: {', '.join(sorted(CANDIDATES)) or 'none'}")
    try:
        cases = load_cases(ids=args.case or None, include_drafts=args.include_drafts)
    except ValueError as err:
        raise SystemExit(str(err)) from err
    if not cases:
        raise SystemExit("no cases to run (draft cases need --include-drafts)")

    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out_dir = STATE_DIR / "runs" / run_id
    baseline_path = CASE_ROOTS[0] / "baseline.json"
    client = SandboxClient(sandbox)
    jobs = asyncio.Semaphore(args.concurrency)  # N6: this many script jobs at a time, priming runs included
    started = datetime.now(UTC)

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
                _say(f"  {case.case_id} #{repeat}: submitted {record['run_id']}")
                run = await client.wait(project_id, record["run_id"])
        except Exception as err:  # noqa: BLE001 - one bad run must not stop the others; it is reported, not scored
            record["status"], record["reason"] = failure(err)
            _say(f"  {case.case_id} #{repeat}: {record['status']} ({record['reason']})")
            return record

        record["inputs"] = run_inputs(run)
        record["script_digest"] = (run.get("views") or {}).get("scriptDigest")
        differs = input_mismatch(case, run, candidate)  # N7, #1077 P5
        if differs:
            record["status"], record["reason"] = "input_mismatch", ", ".join(differs)
            _say(f"  {case.case_id} #{repeat}: input_mismatch ({record['reason']})")
            return record
        beats_file = out_dir / "beats" / f"{case.case_id}-{repeat}.txt"
        beats_file.parent.mkdir(parents=True, exist_ok=True)
        beats_file.write_text("\n".join(score.beat_lines(run)) + "\n", encoding="utf-8")
        try:
            record["scores"] = await score.score_run(case, run, judge_model)
        except Exception as err:  # noqa: BLE001 - a judge call that fails leaves the run unscored, not zero
            record["status"], record["reason"] = "score_error", f"{type(err).__name__}: {err}"
            _say(f"  {case.case_id} #{repeat}: score_error ({record['reason']})")
            return record
        record["status"] = "scored"
        _say(f"  {case.case_id} #{repeat}: scored (questions {record['scores']['questions']['score']:.2f})")
        return record

    async def one_case(case: Any, judge_model: str) -> list[dict[str, Any]]:
        try:
            async with jobs:
                # A stale field from an earlier --candidate run must not reach the priming run (#1077 P5).
                if (client.state.get(case.case_id) or {}).get("project_id"):
                    await client.set_candidate(client.state[case.case_id]["project_id"], None)
                did = await client.prime(case)
        except Exception as err:  # noqa: BLE001 - reported per case
            status, reason = failure(err)
            _say(f"{case.case_id}: priming {status} ({reason})")
            return [{
                "case_id": case.case_id, "genre": case.genre, "draft": case.draft, "repeat": 0, "stage": "priming",
                "project_id": (client.state.get(case.case_id) or {}).get("project_id"),
                "run_id": getattr(err, "run_id", None), "status": status, "reason": f"priming: {reason}",
            }]
        # #1077 P5: priming runs as deployed (the field was cleared above); the scored repeats run the candidate.
        try:
            await client.set_candidate(did["project_id"], candidate)
        except Exception as err:  # noqa: BLE001 - reported per case
            status, reason = failure(err)
            _say(f"{case.case_id}: candidate {status} ({reason})")
            return [{
                "case_id": case.case_id, "genre": case.genre, "draft": case.draft, "repeat": 0, "stage": "candidate",
                "project_id": did["project_id"], "run_id": None, "status": status, "reason": f"candidate: {reason}",
            }]
        _say(f"{case.case_id}: project {did['project_id']}, " + (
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
        _say(f"{len(cases)} case(s) × {args.repeats}, judge {judge_model}, output {out_dir}")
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
    objective = study.current_objective()
    results["objective"] = report.objective_record(objective)  # #1075 E2: the objective this report was read with
    report.write(
        results, out_dir, report.load_baseline(baseline_path),
        report.load_noise(NOISE_PATH),
        objective, report.load_agreement(study.STUDY_DIR / "agreement.json"),
    )
    _say(f"report: {out_dir / 'report.md'}")

    not_scored = results["summary"]["not_scored"]
    if args.set_baseline:
        try:
            report.write_baseline(results, baseline_path)
        except ValueError as err:
            _say(f"baseline not written: {err}")
            return 1
        _say(f"baseline written: {baseline_path} ({results['summary']['overall']['cases']} case(s))")
    return 1 if not_scored else 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--case", action="append", help="case ID; repeat for several (default: all)")
    parser.add_argument("--repeats", type=int, default=1, help="scored runs per case (S6)")
    parser.add_argument("--include-drafts", action="store_true", help="also run draft cases (never in the means)")
    parser.add_argument("--set-baseline", action="store_true", help="write eval/data/rc3/baseline.json from this run")
    parser.add_argument(
        "--candidate", help="run a registered candidate 02 text (#1077); needs the sandbox's RC3_CANDIDATES_ENABLED"
    )
    parser.add_argument("--judge-model", help="Gemini model for the answer and grade calls (default: the script model)")
    parser.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY, help="script jobs at a time (N6)")
    parser.add_argument("--env-file", default=_sandbox.DEFAULT_ENV_FILE)
    parser.add_argument("--backend-url")
    args = parser.parse_args()
    if args.repeats < 1 or args.concurrency < 1:
        parser.error("--repeats and --concurrency must be at least 1")
    if args.set_baseline and args.case:
        # The baseline is rewritten whole from this run (E2); a subset would silently drop the other cases from it.
        parser.error("--set-baseline needs a run of every case; leave out --case")

    if args.set_baseline and args.candidate:
        parser.error("--set-baseline writes the deployed text's baseline; leave out --candidate")

    sandbox = _sandbox.prepare(args.env_file, args.backend_url)  # before any app import
    raise SystemExit(asyncio.run(run_all(args, sandbox)))


if __name__ == "__main__":
    main()
