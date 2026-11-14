#!/usr/bin/env python
"""
RC4 (design §4.12): record a **provisional** master candidate on a draft room, for the PD's visual decision.
The master selection stays ``pending``: nothing is selected or approved, no binding changes, every evidence
group stays. Writes only the room doc inside the Bible (and a ``bibleRuns`` record), under the same guard
and before/after check as E0b. No provider calls, no spend.

Usage (inside the backend container):
    python scripts/rc3_bible_recommend_master.py --root series/S --env env_… --room room_… --group A \
        --reason "…" [--reason "…"] --source "…" [--write] [--out report.json]
"""

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

BY = "script:rc3_bible_recommend_master"


async def run(args: argparse.Namespace) -> dict[str, Any]:
    from app.services.firestore import get_db
    from app.services.rc3_background_bible import BibleStore, install_bible_guard
    from scripts import rc3_e0b_drafts as e0b

    remove_guard = install_bible_guard([])
    try:
        db = get_db()
        store = BibleStore(db)
        at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        plan = await store.recommend(args.root, args.env, args.room, args.group, args.reason, args.source, BY, at)
        room_path = f"{args.root}/environments/{args.env}/rooms/{args.room}"
        room = (await db.document(room_path).get()).to_dict() or {}
        sheets = [s for g in (room.get("evidenceGroups") or {}).values() for s in g.get("backgrounds") or []]
        kind, scope_id = args.root.split("/", 1)
        project_ids = sorted({s.split("/", 1)[0] for s in sheets} | ({scope_id} if kind == "projects" else set()))
        series_ids = [scope_id] if kind == "series" else []
        bindings_before = sorted((await store.bindings_in(args.root, "roomId", args.room)), key=lambda b: b["bindingId"])
        before = await e0b.protected_snapshot(db, project_ids, series_ids, [args.root])
        written: list[str] = []
        if args.write and plan["ops"]:
            remove_guard()
            remove_guard = install_bible_guard([args.root])
            run_id = f"master_reco_{at.replace('-', '').replace(':', '')}"
            written = await store.apply([plan], {"runId": run_id, "phase": "E0b-review", "by": BY, "at": at,
                                                 "dryRun": False})
            remove_guard()
            remove_guard = install_bible_guard([])
        after = await e0b.protected_snapshot(db, project_ids, series_ids, [args.root])
        bindings_after = sorted((await store.bindings_in(args.root, "roomId", args.room)), key=lambda b: b["bindingId"])
        replan = await store.recommend(args.root, args.env, args.room, args.group, args.reason, args.source, BY, at)
        stored = ((await db.document(room_path).get()).to_dict() or {}).get("masterSelection")
    finally:
        remove_guard()
    return {
        "at": at, "write": bool(args.write), "room": room_path, "group": args.group,
        "evidence": plan["evidence"], "plannedOps": [{"op": o["op"], "path": o["path"]} for o in plan["ops"]],
        "skipped": plan["skipped"], "written": written, "masterSelection": stored,
        "verification": {
            "protected": e0b.compare(before, after), "projects": project_ids, "series": series_ids,
            "bindingsUnchanged": bindings_before == bindings_after, "bindings": len(bindings_after),
            "rerunOps": len(replan["ops"]),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Record a provisional master candidate (selection stays pending).")
    parser.add_argument("--root", required=True, help="series/{s} or projects/{p}")
    parser.add_argument("--env", required=True)
    parser.add_argument("--room", required=True)
    parser.add_argument("--group", required=True)
    parser.add_argument("--reason", action="append", required=True)
    parser.add_argument("--source", required=True, help="who asked for it and when (no personal data)")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--out")
    args = parser.parse_args()
    result = asyncio.run(run(args))
    v = result["verification"]
    ms = result["masterSelection"] or {}
    print(f"{'WRITE' if result['write'] else 'dry run'} {result['room']}")
    print(f"  planned {len(result['plannedOps'])} op(s); written {len(result['written'])}; skipped {result['skipped']}")
    print(f"  masterSelection: state={ms.get('state')} group={ms.get('group')} candidates={ms.get('candidates')} "
          f"recommended={(ms.get('recommendation') or {}).get('group')} ({(ms.get('recommendation') or {}).get('status')})")
    print(f"  protected docs: {v['protected']['documents']} identical: {v['protected']['identical']} · bindings "
          f"unchanged: {v['bindingsUnchanged']} ({v['bindings']}) · re-run ops: {v['rerunOps']}")
    if args.out:
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    ok = v["protected"]["identical"] and v["bindingsUnchanged"] and (not args.write or v["rerunOps"] == 0)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
