"""#1016: which place IDs does RC3 prompt 01 (story understanding) emit, run to run?

Reruns prompt 01 from the request recorded on a project's RC3 run (S3, read-only) and
classifies every `locations[].location_id` in the reply:

  glossary  an ID the project's IdConverter glossary lists as a LOCATION
  new       an `L_NEW_*` ID (the #1016 marker for a place the glossary lacks)
  other     anything else: an ID the model coined without marking it

`--prompt recorded` sends the recorded system text (the baseline; refused unless the recorded
call is prompt version v2). `--prompt current` sends the system text the active template renders
now. Same user payload, schema, model and call arguments as `call_stage`. No Firestore or S3
writes, no credit booking.

    python scripts/probe_rc3_place_ids.py --env-file sandbox/.env \
        --project 7cgUYuQ2rWZ4i2vJcahj --project UP4g0O8q5aE1Tos2SPUB \
        --prompt recorded --runs 3 --out <path>.json

Each run is one paid prompt-01 call on the project's full source text.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

STORY_STAGE = "rc3_story_understanding"
NEW_PREFIX = "L_NEW_"
BASELINE_VERSION = "v2"


def classify_location_id(location_id: str, glossary_ids: set[str]) -> str:
    """`glossary`, `new` or `other` (see module docstring). Pure."""
    if location_id in glossary_ids:
        return "glossary"
    if location_id.startswith(NEW_PREFIX):
        return "new"
    return "other"


def glossary_location_ids(entries: list[dict[str, str]]) -> set[str]:
    """Variant IDs of the glossary's LOCATION entries. Pure."""
    return {e["id"] for e in entries if e.get("type", "").upper() == "LOCATION"}


def summarize_locations(story_pack: dict[str, Any], glossary_ids: set[str]) -> list[dict[str, Any]]:
    """One row per story-pack location: id, class, source_refs. Pure."""
    return [
        {
            "location_id": loc["location_id"],
            "class": classify_location_id(loc["location_id"], glossary_ids),
            "source_refs": list(loc.get("source_refs") or []),
        }
        for loc in (story_pack or {}).get("locations") or []
    ]


async def _latest_story_call(project_id: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """(run id, the run's story call entry, the run doc) of the newest run that has one."""
    from app.services.firestore import get_db

    db = get_db()
    best: tuple[str, str, dict[str, Any], dict[str, Any]] | None = None
    async for snap in db.collection("projects").document(project_id).collection("rc3Runs").stream():
        run = snap.to_dict() or {}
        call = next((c for c in run.get("calls") or [] if c.get("stage") == STORY_STAGE), None)
        if call is None:
            continue
        stamp = str(snap.create_time or "")
        if best is None or stamp > best[0]:
            best = (stamp, snap.id, call, run)
    if best is None:
        raise SystemExit(f"{project_id}: no rc3Runs doc with a {STORY_STAGE} call")
    return best[1], best[2], best[3]


async def _load_recorded(project_id: str) -> dict[str, Any]:
    from app.services.s3 import download_text_object

    run_id, call, _run = await _latest_story_call(project_id)
    recorded = json.loads(await download_text_object(call["s3Key"]))
    return {
        "project": project_id,
        "run_id": run_id,
        "prompt_version": call.get("promptVersion"),
        "request": recorded["request"],
        "glossary_ids": None,
    }


async def _glossary_ids(project_id: str) -> set[str]:
    from app.core import rc3_script
    from app.workers.handlers.original_dialogue import load_id_converter_doc

    doc = await load_id_converter_doc(project_id, "[PROBE-1016]")
    return glossary_location_ids(rc3_script.glossary_entries((doc or {}).get("glossary") or []))


async def _one_call(provider: Any, source: dict[str, Any], system_text: str, api_key: str) -> dict[str, Any]:
    from app.core import rc3_script
    from app.core.llm_stage_selection import resolve_max_output_tokens
    from app.workers.handlers.rc3_calls import (
        GEMINI_SCHEMA_FORMAT,
        MAX_OUTPUT_TOKENS,
        _thinking_budget_for,
    )

    request = source["request"]
    model = request["model"]
    reply, usage = await provider.generate_structured(
        model,
        json.dumps(request["user"], ensure_ascii=False),
        rc3_script.gemini_schema("story"),
        api_key=api_key,
        system_instruction=system_text,
        max_output_tokens=resolve_max_output_tokens(model, MAX_OUTPUT_TOKENS),
        thinking_budget=_thinking_budget_for(model),
        meta={"stage": STORY_STAGE, "prompt_version": "probe"},
        schema_format=GEMINI_SCHEMA_FORMAT,
    )
    return {"reply": reply, "usage": usage}


async def main(args: argparse.Namespace) -> int:
    from app.config import get_settings
    from app.prompts.rc3_templates import ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT
    from app.providers.llm import get_llm_provider

    settings = get_settings()
    print(f"Firestore project: {settings.firebase_project_id}")
    if not settings.gemini_api_key:
        print("GEMINI_API_KEY is not set")
        return 1

    sources = []
    for project_id in args.project:
        src = await _load_recorded(project_id)
        src["glossary_ids"] = await _glossary_ids(project_id)
        if src["request"].get("provider") != "gemini":
            raise SystemExit(f"{project_id}: recorded provider is {src['request'].get('provider')!r}, not gemini")
        if args.prompt == "recorded" and src["prompt_version"] != BASELINE_VERSION:
            raise SystemExit(
                f"{project_id}/{src['run_id']}: recorded prompt is {src['prompt_version']!r}, "
                f"not {BASELINE_VERSION}; --prompt recorded would not be a v2 baseline"
            )
        print(
            f"  {project_id}: run {src['run_id']}  recorded {src['prompt_version']}  "
            f"model {src['request']['model']}  glossary LOCATION ids {len(src['glossary_ids'])}"
        )
        sources.append(src)

    system_current = ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT.render()
    print(f"active template {ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT.id}@{ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT.version}")

    if args.dry_run:
        print(f"dry run: {len(sources) * args.runs} calls planned (--prompt {args.prompt}), none made")
        return 0

    provider = get_llm_provider("gemini")
    sem = asyncio.Semaphore(args.concurrency)
    results: list[dict[str, Any]] = []

    async def one(src: dict[str, Any], i: int) -> None:
        system_text = src["request"]["system"] if args.prompt == "recorded" else system_current
        async with sem:
            try:
                out = await _one_call(provider, src, system_text, settings.gemini_api_key)
            except Exception as exc:  # message may carry the key; type only
                results.append({"project": src["project"], "run": i, "error": type(exc).__name__})
                return
        rows = summarize_locations(out["reply"].get("payload") or {}, src["glossary_ids"])
        results.append(
            {
                "project": src["project"],
                "run": i,
                "prompt": args.prompt,
                "status": out["reply"].get("status"),
                "locations": rows,
                "usage": {
                    "input": out["usage"].input_tokens,
                    "output": out["usage"].output_tokens,
                },
            }
        )

    await asyncio.gather(*(one(s, i) for s in sources for i in range(args.runs)))
    results.sort(key=lambda r: (r["project"], r["run"]))

    total_in = total_out = 0
    for r in results:
        if "error" in r:
            print(f"\n{r['project']} run {r['run']}: error {r['error']}")
            continue
        counts = {c: sum(1 for x in r["locations"] if x["class"] == c) for c in ("glossary", "new", "other")}
        total_in += r["usage"]["input"]
        total_out += r["usage"]["output"]
        print(f"\n{r['project']} run {r['run']}  status {r['status']}  {counts}")
        for row in r["locations"]:
            print(f"  {row['class']:<8} {row['location_id']}  refs {len(row['source_refs'])}")
    print(f"\ntokens: input {total_in}  output {total_out}")
    if args.out:
        Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {args.out}")
    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", default=None, help="dotenv to read settings from (e.g. sandbox/.env)")
    parser.add_argument("--project", action="append", required=True, help="project whose latest RC3 run to replay")
    parser.add_argument("--prompt", choices=("recorded", "current"), required=True)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--out", default=None)
    parser.add_argument("--dry-run", action="store_true", help="load recorded requests; no model call")
    return parser.parse_args()


if __name__ == "__main__":
    _args = _parse_args()
    if _args.env_file:
        # Before app.config is imported: process env outranks the .env pydantic-settings reads.
        from dotenv import load_dotenv

        if not load_dotenv(_args.env_file, override=True):
            raise SystemExit(f"--env-file {_args.env_file}: not found or empty")
    raise SystemExit(asyncio.run(main(_args)))
