#!/usr/bin/env python
"""
RC4 E0b (design §4.12, D8): draft Background Bible records for the recurring RC3 places, inside the Bible
only. No provider calls, no spend.

Writes nothing unless ``--write``, and even then only under the scope's Bible collections
(``series/{s}`` or ``projects/{p}``: ``environments``, ``backgroundBindings``, ``bibleRuns``). Every other
Firestore write in the process raises. It never approves, merges, selects a master, or replaces a reference.

Verification:
- **before/after:** every document of every affected project and series is hashed before and after,
  recursively, except the Bible collections. Any difference is reported and fails the run;
- **idempotence:** the plan is rebuilt after writing, and must be empty;
- **resolution:** every bound sheet still resolves to today's binding (``legacy``).

Usage (inside the backend container, or with --env-file for another target):
    python scripts/rc3_e0b_drafts.py [--write] [--top 10] [--place KEY ...] [--out report.json]
"""

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

BY = "script:rc3_e0b_drafts"


async def walk(ref: Any, skip: set[str], out: dict[str, dict[str, str]]) -> None:
    """Hash ``ref`` and everything below it, except the collections in ``skip`` (full paths)."""
    from app.services.rc3_background_bible import digest

    snapshot = await ref.get()
    if snapshot.exists:
        out[ref.path] = {"sha": digest(snapshot.to_dict()), "updated": str(snapshot.update_time)}
    async for col in ref.collections():
        if f"{ref.path}/{col.id}" in skip:
            continue
        async for child in col.list_documents():
            await walk(child, skip, out)


async def protected_snapshot(db: Any, project_ids: list[str], series_ids: list[str], roots: list[str]) -> dict:
    from app.services.rc3_background_bible import BIBLE_COLLECTIONS

    skip = {f"{root}/{c}" for root in roots for c in BIBLE_COLLECTIONS}
    out: dict[str, dict[str, str]] = {}
    for pid in sorted(project_ids):
        await walk(db.collection("projects").document(pid), skip, out)
    for sid in sorted(series_ids):
        await walk(db.collection("series").document(sid), skip, out)
    return out


def compare(before: dict, after: dict) -> dict[str, Any]:
    changed = sorted(p for p in before.keys() & after.keys() if before[p] != after[p])
    return {"documents": len(before), "changed": changed, "added": sorted(after.keys() - before.keys()),
            "removed": sorted(before.keys() - after.keys()),
            "identical": not changed and before.keys() == after.keys()}


async def bible_docs(db: Any, roots: list[str]) -> list[str]:
    from app.services.rc3_background_bible import BIBLE_COLLECTIONS

    out: dict[str, dict[str, str]] = {}
    for root in roots:
        for c in BIBLE_COLLECTIONS:
            async for child in db.collection(f"{root}/{c}").list_documents():
                await walk(child, set(), out)
    return sorted(out)


async def run(args: argparse.Namespace) -> dict[str, Any]:
    from app.core import rc3_bible_bindings as bindings
    from app.core import rc3_bible_drafts as drafts
    from app.services.firestore import get_db
    from app.services.rc3_background_bible import BibleStore, install_bible_guard
    from scripts import rc3_e0_inventory as e0

    remove_guard = install_bible_guard([])  # no writes at all while reading
    try:
        db = get_db()
        data = await e0.gather()
        ranking = e0.analyse(data, top=0)["ranking"]
        chosen = drafts.select(ranking, data["rows"], args.top, args.place or None)
        at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        made = [drafts.draft_place(r, members, BY, at) for r, members in chosen]
        ready = [d for d in made if "skipped" not in d]
        roots = sorted({d["root"] for d in ready})
        project_ids = sorted({b["binding"]["projectId"] for d in ready for b in d["bindings"]}
                             | {d["scope"]["id"] for d in ready if d["scope"]["kind"] == "project"})
        series_ids = sorted({d["scope"]["id"] for d in ready if d["scope"]["kind"] == "series"})
        series_projects = {p["projectId"] for p in data["projects"] if p.get("seriesId") in series_ids}
        project_ids = sorted(set(project_ids) | series_projects)
        store = BibleStore(db)
        plans = [await store.plan(d, BY, at) for d in ready]
        bible_before = await bible_docs(db, roots)
        before = await protected_snapshot(db, project_ids, series_ids, roots)
        written: list[str] = []
        run_id = f"e0b_{at.replace('-', '').replace(':', '')}"
        if args.write and any(p["ops"] for p in plans):
            remove_guard()
            remove_guard = install_bible_guard(roots)
            written = await store.apply(plans, {"runId": run_id, "phase": "E0b", "by": BY, "at": at, "dryRun": False})
            remove_guard()
            remove_guard = install_bible_guard([])
        after = await protected_snapshot(db, project_ids, series_ids, roots)
        bible_after = await bible_docs(db, roots)
        replans = [await store.plan(d, BY, at) for d in ready]
        stored = {root: await store.bindings_in(root, "schema", bindings.SCHEMA) for root in roots}
        rooms = {}
        for d in ready:
            snap = await db.document(f"{d['root']}/environments/{d['environment']['envId']}/rooms/{d['room']['roomId']}").get()
            if snap.exists:
                rooms[(d["environment"]["envId"], d["room"]["roomId"])] = snap.to_dict()
        resolution = [{"sheet": f"{b['binding']['projectId']}/{b['binding']['backgroundId']}",
                       **bindings.resolve(b["binding"]["projectId"], b["binding"]["backgroundId"],
                                          stored.get(d["root"], []), rooms)}
                      for d in ready for b in d["bindings"]]
    finally:
        remove_guard()
    return {
        "runId": run_id, "at": at, "write": bool(args.write), "roots": roots,
        "places": [{"placeKey": d["placeKey"], "skipped": d["skipped"]} if "skipped" in d else {
            "placeKey": d["placeKey"], "root": d["root"], "envId": d["environment"]["envId"],
            "roomId": d["room"]["roomId"], "name": d["room"]["name"], "roomType": d["room"]["roomType"],
            "evidenceGroups": d["evidenceGroups"], "masterSelection": d["room"]["masterSelection"],
            "views": [{k: v[k] for k in ("viewId", "kind", "evidenceGroup", "faces", "checkStatus")}
                      | {"sources": [f"{s['projectId']}/{s['backgroundId']}" for s in v["sources"]]} for v in d["views"]],
            "objects": [(o["name"], o["against"], o["evidenceGroup"]) for o in d["version"]["objects"]],
            "bindings": [{k: b["binding"][k] for k in ("bindingId", "projectId", "backgroundId", "role",
                                                       "evidenceGroup", "state", "verified")}
                         | {"basis": [x["kind"] for x in b["binding"]["basis"]]} for b in d["bindings"]],
        } for d in made],
        "plan": [{"root": p["root"], "placeKey": p["placeKey"],
                  "ops": [{"op": o["op"], "path": o["path"], "what": o["what"]} for o in p["ops"]],
                  "unchanged": len(p["unchanged"]), "skipped": p["skipped"], "conflicts": p["conflicts"]} for p in plans],
        "written": written,
        "verification": {
            "protected": compare(before, after), "projects": project_ids, "series": series_ids,
            "bibleBefore": len(bible_before), "bibleAfter": len(bible_after),
            "bibleAdded": sorted(set(bible_after) - set(bible_before)),
            "rerunOps": sum(len(p["ops"]) for p in replans),
            "rerunConflicts": [c for p in replans for c in p["conflicts"]],
        },
        "resolution": resolution,
    }


def summary(result: dict[str, Any]) -> str:
    v = result["verification"]
    lines = [f"E0b {'WRITE' if result['write'] else 'dry run'} {result['runId']} · roots: {result['roots']}"]
    for p in result["places"]:
        if "skipped" in p:
            lines.append(f"  skipped {p['placeKey']}: {p['skipped']}")
            continue
        groups = ", ".join(f"{g}: {len(x['backgrounds'])} sheet(s)" for g, x in p["evidenceGroups"].items())
        lines.append(f"  {p['placeKey']} → {p['envId']} / {p['roomId']} ({p['roomType']}); groups {groups}; "
                     f"master {p['masterSelection']['state']}; views {len(p['views'])}; objects {len(p['objects'])}; "
                     f"bindings {len(p['bindings'])}")
    for p in result["plan"]:
        lines.append(f"  plan {p['placeKey']}: {len(p['ops'])} ops, {p['unchanged']} unchanged, "
                     f"{len(p['skipped'])} skipped, {len(p['conflicts'])} conflicts")
    prot = v["protected"]
    lines.append(f"  written: {len(result['written'])} · Bible docs {v['bibleBefore']} → {v['bibleAfter']}")
    lines.append(f"  protected docs: {prot['documents']} · identical: {prot['identical']} · changed {len(prot['changed'])} "
                 f"added {len(prot['added'])} removed {len(prot['removed'])}")
    lines.append(f"  re-run ops: {v['rerunOps']} · resolution: "
                 f"{sorted({r['binding'] for r in result['resolution']})}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="RC4 E0b: draft Bible records and bindings (Bible-only writes).")
    parser.add_argument("--write", action="store_true", help="write the drafts (default: dry run)")
    parser.add_argument("--top", type=int, default=10)
    parser.add_argument("--place", action="append", help="a place key to draft (repeatable); default: recurring")
    parser.add_argument("--out")
    parser.add_argument("--env-file")
    args = parser.parse_args()
    if args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    result = asyncio.run(run(args))
    print(summary(result))
    if args.out:
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    prot = result["verification"]["protected"]
    ok = prot["identical"] and (not result["write"] or result["verification"]["rerunOps"] == 0)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
