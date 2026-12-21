"""#1078 F3: build a replay fixture from a recorded sandbox script run. Read-only against the sandbox.

    python -m scripts.rc3_replay_fixture <projectId>/<runId> --name narin_ep01 [--case narin_ep01]

Writes ``tests/fixtures/rc3_replay/<name>/fixture.json``: what the script handler read (text, brief, glossary doc,
project doc, earlier runs, backgrounds), the settings the run used (its ``envConfig``), and the 01 and 02 replies
the model gave. ``tests/test_rc3_script_replay.py`` drives the handler on it with fakes and compares the run doc
writes with a golden file. Only runs of committed eval cases (consent per #1073 S2): ``--case`` names the case
folder under ``eval/data/rc3`` and the run's text must equal its ``source.txt``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from scripts import _sandbox

BACKEND_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = BACKEND_ROOT / "tests" / "fixtures" / "rc3_replay"
CASES = BACKEND_ROOT.parent / "eval" / "data" / "rc3"
STAGES = {"rc3_story_understanding": "01_story_understanding.json", "rc3_adaptation_script": "02_adaptation_script.json"}
# Project doc fields the handler reads; nothing else is copied.
PROJECT_KEYS = ("seriesId", "predecessorId", "rc3Candidate")


def _plain(value):
    """Firestore values (timestamps, sentinels) to JSON."""
    return json.loads(json.dumps(value, default=str, ensure_ascii=False))


async def build(project_id: str, run_id: str, case: str) -> dict:
    from app.services.firestore import get_job_queue_service, get_rc3_run_service
    from app.services.s3 import download_json_object, download_text_object
    from app.workers.handlers.original_dialogue import load_id_converter_doc

    runs = get_rc3_run_service()
    run = await runs.get_run(project_id, run_id)
    if not run:
        raise SystemExit(f"no run {project_id}/{run_id}")
    job = await get_job_queue_service().get_job(run_id)
    if not job:
        raise SystemExit(f"no job {run_id}")
    text = await download_text_object(job.rc3_text_s3_key)
    committed = (CASES / case / "source.txt").read_text(encoding="utf-8")
    if text.strip() != committed.strip():
        raise SystemExit(f"the run's text is not {case}/source.txt: only committed eval cases become fixtures")

    replies = {}
    for call in run.get("calls") or []:
        if call.get("stage") in STAGES:
            record = await download_json_object(call["s3Key"])
            replies[call["stage"]] = {"request": record.get("request"), "response": record.get("response"),
                                      "usage": call.get("usage"), "promptVersion": call.get("promptVersion")}
    missing = [s for s in STAGES if s not in replies]
    if missing and not (set(missing) == {"rc3_adaptation_script"} and run.get("status") == "blocked"):
        raise SystemExit(f"run has no recorded call for {', '.join(missing)}")

    glossary_doc = await load_id_converter_doc(project_id, "[fixture]")
    project = (await runs.get_project(project_id)) or {}
    projects = {project_id: {k: project[k] for k in PROJECT_KEYS if k in project}}
    predecessor = project.get("predecessorId")
    if predecessor:
        other = (await runs.get_project(predecessor)) or {}
        projects[predecessor] = {k: other[k] for k in (*PROJECT_KEYS, "rc3EndState") if k in other}
    env_config = run.get("envConfig") or {}
    return {
        "name": None,
        "case": case,
        "source_run": {"projectId": project_id, "runId": run_id, "status": run.get("status")},
        "job": {"id": "job-1", "project_id": "proj-1", "user_id": "user-1", "part_index": job.part_index,
                "rc3_brief": job.rc3_brief, "llm_provider": job.llm_provider,
                "rc3_text_s3_key": "rc3/proj-1/job-1/source.txt"},
        "text": text,
        "glossary_doc": glossary_doc,
        "projects": _plain(projects),
        "earlier_runs": [],
        "backgrounds": [],
        "fidelity_contract": None,
        "series_masters": [],
        "settings": _plain(env_config.get("switches") or {}),
        # Settings a run made before #1078 step 1 doesn't record; state them by hand.
        "settings_missing": [k for k in ("rc4_adaptation_rules_enabled",)
                             if k not in (env_config.get("switches") or {})],
        "model": _plain(run.get("model") or {}),
        "replies": _plain(replies),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run", help="<projectId>/<runId>")
    parser.add_argument("--name", required=True)
    parser.add_argument("--case", required=True, help="eval case folder (eval/data/rc3/<case>)")
    parser.add_argument("--env-file", default=_sandbox.DEFAULT_ENV_FILE)
    args = parser.parse_args()
    project_id, _, run_id = args.run.partition("/")
    if not run_id:
        raise SystemExit("run must be <projectId>/<runId>")
    _sandbox.prepare(args.env_file, require_user=False)  # the guard runs before any app import
    fixture = asyncio.run(build(project_id, run_id, args.case))
    fixture["name"] = args.name
    out = FIXTURES / args.name / "fixture.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(fixture, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} (missing settings: {fixture['settings_missing'] or 'none'})", file=sys.stderr)


if __name__ == "__main__":
    main()
