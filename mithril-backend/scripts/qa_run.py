"""Compare a QA-S1 run with its oracle and write the step report (master QA plan INF-1, INF-3).

Reads only (Firestore and S3 of the environment in ``--env-file``); calls no model.

    python scripts/qa_run.py --env-file sandbox/.env --step Q1 --episode 1 \
        --project <projectId> --run <runId> --direction <directionId> [--mutation MUT-1] \
        [--spend-project <projectId> ...] --out-dir ../docs/test-runs/2026-11-15-qa-q1

Writes ``<step>-e<episode>[-<mutation>].json`` (every check with its details, the gates and models in
force, the spend of the step's projects) and a ``.md`` table. Exit code 1 when a check fails.
The checks are in ``app/core/qa_oracle.py``; the oracle is ``tests/fixtures/qa_s1/oracle.json``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import sys
from typing import Any

from app.core import qa_oracle

ORACLE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "qa_s1" / "oracle.json"
SECRET_WORDS = ("key", "secret", "token", "password", "credential", "service_account", "dsn", "url")


def settings_snapshot(settings: Any) -> dict[str, dict[str, Any]]:
    """RC3 gates and model names in force (never a secret, never a URL)."""
    values = settings.model_dump() if hasattr(settings, "model_dump") else dict(vars(settings))
    safe = {k: v for k, v in values.items() if not any(w in k.lower() for w in SECRET_WORDS)}
    return {"gates": {k: v for k, v in sorted(safe.items()) if k.startswith("rc3_")},
            "models": {k: v for k, v in sorted(safe.items()) if "model" in k.lower() and not k.startswith("rc3_")}}


def find_key(value: Any, key: str) -> Any:
    """The first value stored under ``key`` anywhere in a nested JSON document."""
    if isinstance(value, dict):
        if key in value:
            return value[key]
        for item in value.values():
            found = find_key(item, key)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = find_key(item, key)
            if found is not None:
                return found
    return None


async def load(project: str, run_id: str, direction_id: str | None, spend_projects: list[str]) -> dict[str, Any]:
    from app.services import s3
    from app.services.firestore import get_db, get_rc3_run_service

    runs = get_rc3_run_service()
    db = get_db()
    run = await runs.get_run(project, run_id)
    direction = await runs.get_direction(project, run_id, direction_id) if direction_id else None
    ledger = await runs.list_ledger(project)
    glossary_doc = await db.collection("projects").document(project).collection("idConverter").document("data").get()
    glossary = (glossary_doc.to_dict() or {}).get("glossary") if glossary_doc.exists else None
    previous = None
    try:
        request = await s3.download_json_object(f"rc3/{project}/{run_id}/01_story_understanding.json")
        previous = find_key(request, "previous_state")
    except Exception as exc:  # noqa: BLE001 - a report line, not a crash
        previous = None
        print(f"note: could not read the 01 request: {exc}", file=sys.stderr)
    rows = []
    for pid in spend_projects or [project]:
        async for doc in db.collection("credit_transactions").where("project_id", "==", pid).stream():
            rows.append(doc.to_dict())
    return {"run": run, "direction": direction, "ledger": ledger, "glossary": glossary or [],
            "previous": previous, "spendRows": rows}


def build_report(step: str, episode: int, mutation: str | None, docs: dict[str, Any], oracle: dict[str, Any],
                 snapshot: dict[str, Any], ids: dict[str, Any]) -> dict[str, Any]:
    results = qa_oracle.evaluate_text_run(oracle, episode, docs["run"], docs["direction"], docs["ledger"],
                                          docs["glossary"], docs["previous"], mutation)
    return {"step": step, "episode": episode, "mutation": mutation, "fixture": oracle.get("fixture"),
            "oracleVersion": oracle.get("version"), "ids": ids, **snapshot,
            "spend": qa_oracle.spend(docs["spendRows"]), "results": results}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file")
    parser.add_argument("--step", required=True)
    parser.add_argument("--episode", type=int, choices=(1, 2), required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--direction")
    parser.add_argument("--mutation", choices=("MUT-1", "MUT-3"))
    parser.add_argument("--spend-project", action="append", default=[])
    parser.add_argument("--oracle", default=str(ORACLE))
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)
    if args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    from app.config import get_settings

    oracle = json.loads(pathlib.Path(args.oracle).read_text(encoding="utf-8"))
    docs = asyncio.run(load(args.project, args.run, args.direction, args.spend_project))
    ids = {"project": args.project, "run": args.run, "direction": args.direction}
    report = build_report(args.step, args.episode, args.mutation, docs, oracle, settings_snapshot(get_settings()), ids)
    write(report, pathlib.Path(args.out_dir))
    return 1 if any(r["status"] == qa_oracle.FAIL for r in report["results"]) else 0


def write(report: dict[str, Any], out_dir: pathlib.Path) -> pathlib.Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{report['step']}-e{report['episode']}" + (f"-{report['mutation']}" if report["mutation"] else "")
    (out_dir / f"{stem}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    meta = {"projects": report["ids"], "spend": report["spend"], "gates": report["gates"], "models": report["models"]}
    title = f"{report['step']} — QA-S1 episode {report['episode']}" + (f" ({report['mutation']})" if report["mutation"] else "")
    (out_dir / f"{stem}.md").write_text(qa_oracle.report_markdown(title, report["results"], meta), encoding="utf-8")
    for row in report["results"]:
        print(f"{row['status']:8} {row['test']}: {row['actual']}")
    return out_dir / f"{stem}.md"


if __name__ == "__main__":
    sys.exit(main())
