"""Re-score K1/K2 of scored runs again and again, to measure the judge's own noise (#1075 J1-J3, S5).

    python -m scripts.rc3_eval.rejudge <run dir or run ID> [--times 3] [--concurrency 3]

For each scored run in ``<run dir>/results.json`` this reads the run back from sandbox, checks that neither the script
nor the case has changed since the run, and calls the K1/K2 judge ``--times`` times with the judge model the run
recorded. Nothing is regenerated: the same script is judged each time, so what varies is the judge alone.

A run ID that isn't on this machine is pulled from the shared store first (#1086 R1).

Writes ``rejudge.json`` in the run dir and pushes it to the shared store, where it replaces any earlier one; if the
push fails, the run dir is marked ``NOT_UPLOADED`` for ``store.py push --pending`` (#1086 S9). Runs whose script or
case changed, or whose case is missing or no longer loads, are listed under ``skipped`` with the reason. If the judge
prompts' versions differ from the ones the run recorded, the whole run dir is refused.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from scripts import _sandbox

DEFAULT_TIMES = 3
DEFAULT_CONCURRENCY = 3


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def skip_reason(record: dict[str, Any], run: dict[str, Any] | None, current_case_digest: str | None) -> str | None:
    """Why this run can't be re-judged, or ``None``. Pure, so it can be tested without sandbox (J4)."""
    if run is None:
        return "run not found"
    if not (run.get("script") or {}):
        return "run has no script"
    recorded_script = record.get("script_digest")
    if recorded_script is None:
        return "no script digest recorded"
    if (run.get("views") or {}).get("scriptDigest") != recorded_script:
        return "script changed"
    recorded_case = record.get("case_digest")
    if recorded_case is None:
        return "no case digest recorded"
    if current_case_digest is None:
        return "case not found"
    if current_case_digest != recorded_case:
        return "case changed"
    return None


def prompt_mismatch(recorded: dict[str, str] | None, current: dict[str, str]) -> list[str]:
    """The judge prompts whose version differs from the run's, as ``name recorded -> current``. Pure.

    A re-judge with other judge prompts measures the prompt change, not the judge's own noise (S4), so any
    difference refuses the whole run dir.
    """
    recorded = recorded or {}
    return [
        f"{name} {recorded.get(name, 'unrecorded')} -> {version}"
        for name, version in sorted(current.items())
        if recorded.get(name) != version
    ]


def load_one(case_id: str, roots: tuple[Path, ...] | list[Path] | None = None) -> tuple[Any, str | None]:
    """One case by ID, drafts included, or ``(None, reason)``. One case missing or broken doesn't stop the others."""
    import yaml

    from scripts.rc3_eval.case import CASE_ROOTS, load_cases

    try:
        found = load_cases(roots=CASE_ROOTS if roots is None else roots, ids=[case_id], include_drafts=True)
    except (ValueError, yaml.YAMLError) as err:
        return None, "case not found" if "cases not found" in str(err) else f"case does not load: {err}"
    return found[0], None


def judging(scores: dict[str, Any]) -> dict[str, Any]:
    """What one judging contributes to the noise table: the K1 score and the must-not count (K2)."""
    return {"questions": scores["score"], "must_not": len(scores["must_not_violations"])}


async def rejudge_all(args: argparse.Namespace, sandbox: _sandbox.Sandbox) -> int:
    from app.prompts.rc3_eval_answer import ACTIVE_RC3_EVAL_ANSWER_PROMPT as ANSWER
    from app.prompts.rc3_eval_grade import ACTIVE_RC3_EVAL_GRADE_PROMPT as GRADE
    from scripts.rc3_eval import score, store
    from scripts.rc3_eval.case import case_digest
    from scripts.rc3_eval.sandbox_client import SandboxClient

    try:
        run_dir = await store.resolve_run(args.run_dir)  # #1086 R1
    except store.StoreError as err:
        raise SystemExit(str(err)) from None
    try:
        results = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"{run_dir}: no results.json") from None
    inputs = results.get("inputs") or {}
    judge_model = inputs.get("judge_model")
    if not judge_model:
        raise SystemExit(f"{run_dir}: results.json records no judge model")
    prompt_versions = {"rc3_eval_answer": ANSWER.version, "rc3_eval_grade": GRADE.version}
    differs = prompt_mismatch(inputs.get("eval_prompt_versions"), prompt_versions)
    if differs:
        raise SystemExit(f"{run_dir}: judge prompts changed since the run ({', '.join(differs)}); re-judge refused")

    scored = [r for r in results.get("runs") or [] if r.get("status") == "scored"]
    if not scored:
        raise SystemExit(f"{run_dir}: no scored runs")
    cases = {case_id: load_one(case_id) for case_id in sorted({r["case_id"] for r in scored})}

    client = SandboxClient(sandbox)
    gate = asyncio.Semaphore(args.concurrency)

    async def one(record: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        who = {"case_id": record["case_id"], "repeat": record["repeat"], "run_id": record.get("run_id")}
        case, load_error = cases[record["case_id"]]
        run = await client.get_run(record["project_id"], record["run_id"]) if record.get("run_id") else None
        digest = case_digest(case.directory) if case and case.directory else None
        reason = skip_reason(record, run, digest)
        if reason == "case not found" and load_error:
            reason = load_error
        if reason:
            _say(f"  {who['case_id']} #{who['repeat']}: skipped ({reason})")
            return None, {**who, "reason": reason}

        async def once() -> dict[str, Any]:
            async with gate:
                return judging(await score.score_questions(case, run, judge_model))

        try:
            judgings = await asyncio.gather(*(once() for _ in range(args.times)))
        except Exception as err:  # noqa: BLE001 - reported per run
            reason = f"judge error: {type(err).__name__}: {err}"
            _say(f"  {who['case_id']} #{who['repeat']}: skipped ({reason})")
            return None, {**who, "reason": reason}
        _say(f"  {who['case_id']} #{who['repeat']}: {len(judgings)} judgings")
        return {**who, "judgings": list(judgings)}, None

    try:
        _say(f"{len(scored)} scored run(s) × {args.times} judgings, judge {judge_model}")
        outcomes = await asyncio.gather(*(one(r) for r in scored))
    finally:
        await client.aclose()

    out = {
        "judge_model": judge_model,
        "eval_prompt_versions": prompt_versions,
        "times": args.times,
        "runs": [done for done, _ in outcomes if done],
        "skipped": [skip for _, skip in outcomes if skip],
    }
    path = run_dir / "rejudge.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _say(f"wrote {path}: {len(out['runs'])} re-judged, {len(out['skipped'])} skipped")
    _say(await store.push_or_mark(run_dir))  # #1086 R1, S9: never changes the exit code
    return 1 if out["skipped"] else 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run_dir", help="a run dir or run ID")
    parser.add_argument("--times", type=int, default=DEFAULT_TIMES, help="judgings per run")
    parser.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY, help="judge calls at a time")
    parser.add_argument("--env-file", default=_sandbox.DEFAULT_ENV_FILE)
    parser.add_argument("--backend-url")
    args = parser.parse_args()
    if args.times < 1 or args.concurrency < 1:
        parser.error("--times and --concurrency must be at least 1")
    sandbox = _sandbox.prepare(args.env_file, args.backend_url)  # before any app import
    raise SystemExit(asyncio.run(rejudge_all(args, sandbox)))


if __name__ == "__main__":
    main()
