#!/usr/bin/env python
"""
Paid A/B probe for storyboard location binding (#985, child 1). Reads Firestore, writes nothing.

Does the storyboard model use the glossary place numbers when the prompt shows them?

  Arm A  today's prompt; clip numbers normalized as today (`_normalize_background_ids`).
  Arm B  location-bound sibling prompt with local numbers 1..N for the glossary places;
         clips bound with `bind_clip_numbers`.

Per job and pooled, per arm: share of distinct clip places on a glossary number, new
places, splits, and clip count against the count the job asked for.

Picks completed storyboard jobs with a glossary, no trailer mode, no previous-part context
and no batching, spread over IP groups (shared seriesId or >= 2 shared character names).
Without --run it only lists the selection. Console output carries IDs and counts only.

Go threshold (plan.md): arm B >= 60% of clip places on glossary numbers, and no clip-count
regression against arm A. Below it, switch to the C3 fallback (ask for `L_` IDs).

Usage:
    python scripts/probe_location_binding.py --env-file <sandbox env>              # selection only
    python scripts/probe_location_binding.py --env-file <sandbox env> --run --out <path>.json
"""

import argparse
import asyncio
import copy
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

GO_SHARE = 0.60
SCAN_LIMIT = 600
MAX_PER_GROUP = 2


# --------------------------------------------------------------------------- pure helpers


def expected_clip_count(job_data: dict) -> int | None:
    """Clip count the job asked for, when it says so (adapted scenes, then clip_count)."""
    scenes = job_data.get("adapted_scenes") or []
    if scenes:
        v2 = sum(len(s.get("clips") or []) for s in scenes)
        if v2:
            return v2
        legacy = sum(s.get("estimatedClipCount", 0) for s in scenes)
        if legacy:
            return legacy
    if (job_data.get("clip_count") or 0) > 0:
        return job_data["clip_count"]
    return None


def clip_total(result: dict) -> int:
    return sum(len(s.get("clips", [])) for s in result.get("scenes", []))


def share(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def a_stats(result: dict, rows: list[dict], handler) -> dict:
    """Arm A: normalize as today; a clip place on a glossary number sits in 1..N."""
    work = copy.deepcopy(result)
    _, mapping = handler._normalize_background_ids(work, rows)
    glossary_numbers = {mapping[r["id"]] for r in rows if r.get("id") in mapping}
    used = set()
    for scene in work.get("scenes", []):
        for clip in scene.get("clips", []):
            for f in ("backgroundId", "backgroundIdA", "backgroundIdB", "backgroundIdC", "backgroundIdD"):
                m = re.match(r"^(\d+)-\d+$", str(clip.get(f) or ""))
                if m:
                    used.add(int(m.group(1)))
    on_glossary = len(used & glossary_numbers)
    return {"glossary": on_glossary, "other": len(used - glossary_numbers), "total": len(used)}


def new_place_details(result: dict, rows: list[dict]) -> list[dict]:
    """Places arm B's clips use that are not glossary numbers, with the text the model gave them.

    For hand review: is each one a real new place, or a glossary place the model renumbered?
    """
    from app.core import location_binding as lb

    known = lb.known_places(lb.number_places_locally(rows))
    new_values = set(lb.find_new_place_values(result, known))
    details: dict[str, dict] = {}
    for scene in result.get("scenes", []):
        for clip in scene.get("clips", []):
            parsed = lb.split_background_id(clip.get("backgroundId", ""))
            if parsed is None or parsed[0] not in new_values:
                continue
            d = details.setdefault(parsed[0], {"model_value": parsed[0], "clips": 0,
                                               "sceneTitles": [], "backgroundPrompt": ""})
            d["clips"] += 1
            title = scene.get("sceneTitle") or ""
            if title and title not in d["sceneTitles"]:
                d["sceneTitles"].append(title)
            if not d["backgroundPrompt"]:
                d["backgroundPrompt"] = (clip.get("backgroundPrompt") or "")[:400]
    return list(details.values())


def b_stats(result: dict, rows: list[dict]) -> dict:
    from app.core import location_binding as lb

    places = lb.number_places_locally(rows)
    known = lb.known_places(places)
    work = copy.deepcopy(result)
    values = lb.find_new_place_values(work, known)
    _, stats = lb.bind_clip_numbers(work, known, lb.assign_local_new_numbers(values, known))
    return stats.as_dict()


def verdict(pooled_b_share: float | None, regressions: int) -> str:
    if pooled_b_share is None:
        return "NO DATA"
    if pooled_b_share >= GO_SHARE and regressions == 0:
        return "GO"
    return "NO-GO"


# --------------------------------------------------------------------------- selection


async def select_jobs(db, limit_groups: int, handler) -> list[dict]:
    from scripts.audit_location_names import group_projects

    candidates: list[dict] = []
    scanned = 0
    async for snap in db.collection("job_queue").where("type", "==", "storyboard").stream():
        scanned += 1
        if scanned > SCAN_LIMIT:
            break
        d = snap.to_dict() or {}
        if d.get("status") != "completed" or not d.get("detected_locations") or not d.get("source_text"):
            continue
        if d.get("prev_part_context") or d.get("is_trailer_mode") or d.get("adapted_scenes_v3"):
            continue
        if len(re.findall(r"\[PANEL \d+\]", d["source_text"])) > handler.BATCH_SIZE:
            continue
        candidates.append(d)

    by_project: dict[str, list[dict]] = defaultdict(list)
    for d in candidates:
        by_project[d["project_id"]].append(d)

    projects = []
    for pid in by_project:
        idc = await db.collection("projects").document(pid).collection("idConverter").document("data").get()
        glossary = ((idc.to_dict() or {}).get("glossary") or []) if idc.exists else []
        proj = (await db.collection("projects").document(pid).get()).to_dict() or {}
        projects.append({
            "id": pid,
            "seriesId": (proj.get("seriesId") or "").strip() or None,
            "characters": {e.get("name") for e in glossary if e.get("type") == "CHARACTER" and e.get("name")},
        })

    groups = sorted(group_projects(projects), key=len, reverse=True)[:limit_groups]
    picked: list[dict] = []
    for gi, members in enumerate(groups):
        pool = [d for pid in members for d in by_project[pid]]
        pool.sort(key=lambda d: (-len(d["detected_locations"]), len(d["source_text"])))
        # prefer many places and short sources: more signal per dollar
        for d in pool[:MAX_PER_GROUP]:
            picked.append({"group": gi + 1, "data": d})
    return picked


# --------------------------------------------------------------------------- run


async def run_arm(handler, job, api_key: str, bound: bool, rows: list[dict]) -> dict:
    from app.core import location_binding as lb

    kwargs = {}
    if bound:
        places = lb.number_places_locally(rows)
        kwargs = {
            "bound_places": places,
            "first_new_place_number": lb.first_new_number(lb.known_places(places)),
        }
    try:
        result, _usage = await handler._generate_storyboard_with_gemini(job, api_key, **kwargs)
    except Exception as exc:  # never print the message: it may echo a credential
        return {"error": type(exc).__name__}
    stats = b_stats(result, rows) if bound else a_stats(result, rows, handler)
    out = {"clips": clip_total(result), "stats": stats}
    if bound:
        out["new_places"] = new_place_details(result, rows)
    return out


async def main_async(args) -> int:
    from app.config import get_settings
    from app.models.job import JobDocument
    from app.services.firestore import get_db
    from app.workers.handlers import storyboard_generation as handler

    async def _no_provenance(*_a, **_k):
        return None

    handler.record_prompt_call = _no_provenance  # the probe writes nothing

    db = get_db()
    picked = await select_jobs(db, args.groups, handler)
    print(f"Selected {len(picked)} job(s) in {len({p['group'] for p in picked})} group(s)")
    for p in picked:
        d = p["data"]
        print(f"  group {p['group']}  job {d['id']}  project {d['project_id']}  "
              f"places {len(d['detected_locations'])}  source {len(d['source_text'])} chars  "
              f"expected clips {expected_clip_count(d)}")
    if not args.run:
        print("\nNo --run: nothing sent to the model.")
        return 0

    api_key = get_settings().gemini_api_key
    if not api_key:
        print("No Gemini key in the env file.")
        return 1

    sem = asyncio.Semaphore(args.concurrency)

    async def one(p: dict) -> dict:
        d = p["data"]
        job = JobDocument(**d)
        rows = d["detected_locations"]
        async with sem:
            a, b = await asyncio.gather(
                run_arm(handler, job, api_key, False, rows),
                run_arm(handler, job, api_key, True, rows),
            )
        exp = expected_clip_count(d)
        print(f"  {d['id']}  A {a.get('stats') or a}  B {b.get('stats') or b}  "
              f"clips A/B/exp {a.get('clips')}/{b.get('clips')}/{exp}", flush=True)
        return {"group": p["group"], "job": d["id"], "project": d["project_id"],
                "places": len(rows), "glossary": [{"n": i + 1, "id": r.get("id"), "name": r.get("name"), "description": r.get("description")} for i, r in enumerate(rows)], "expected": exp, "A": a, "B": b}

    rows_out = list(await asyncio.gather(*(one(p) for p in picked)))

    pooled = {"A": [0, 0], "B": [0, 0]}
    regressions = 0
    for r in rows_out:
        for arm in ("A", "B"):
            s = (r[arm].get("stats") or {})
            pooled[arm][0] += s.get("glossary", 0)
            pooled[arm][1] += s.get("total", 0)
        exp, ca, cb = r["expected"], r["A"].get("clips"), r["B"].get("clips")
        if exp is not None and ca is not None and cb is not None and abs(cb - exp) > abs(ca - exp):
            regressions += 1
    sa, sb = share(*pooled["A"]), share(*pooled["B"])
    fmt = lambda x: "n/a" if x is None else f"{x:.0%}"  # noqa: E731
    print(f"\nPooled clip places on glossary numbers: A {pooled['A'][0]}/{pooled['A'][1]} ({fmt(sa)}), "
          f"B {pooled['B'][0]}/{pooled['B'][1]} ({fmt(sb)})")
    print(f"Clip-count regressions (B further from expected than A): {regressions}")
    print(f"Verdict at B >= {GO_SHARE:.0%}: {verdict(sb, regressions)}")

    if args.out:
        Path(args.out).write_text(json.dumps(
            {"jobs": rows_out, "pooled": pooled, "regressions": regressions, "verdict": verdict(sb, regressions)},
            ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Results written to {args.out}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="A/B probe: glossary place numbers in the storyboard prompt.")
    parser.add_argument("--env-file", required=True, help="Sandbox dotenv (never prod)")
    parser.add_argument("--groups", type=int, default=3, help="IP groups to sample (default 3)")
    parser.add_argument("--concurrency", type=int, default=3, help="Jobs run at once (default 3)")
    parser.add_argument("--run", action="store_true", help="Call the model (paid). Default lists the selection only.")
    parser.add_argument("--out", default=None, help="Write results JSON here")
    args = parser.parse_args()

    from dotenv import load_dotenv

    # Before anything imports app.config: get_settings() is lru_cached.
    if not load_dotenv(args.env_file, override=True):
        parser.error(f"--env-file {args.env_file}: not found or empty")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        from app.config import get_settings

        project = get_settings().firebase_project_id
        if project == "toonyz-mithril":
            parser.error("refusing to run against the prod Firebase project")
        print(f"Firestore project: {project}")
        code = asyncio.run(main_async(args))
    except SystemExit:
        raise
    except Exception as exc:  # type name only: a parse error can echo a credential
        print(f"Failed: {type(exc).__name__}")
        code = 1
    sys.exit(code)


if __name__ == "__main__":
    main()
