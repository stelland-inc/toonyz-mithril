#!/usr/bin/env python
"""
RC4 (design §4.10, §4.12; T1 owner model): review a draft room and record the Environment Owner's decisions.

    review                  what the owner decides on: the three states, each evidence group, views, objects,
                            bindings, the decision log, and the commands to decide (read only)
    recommend               record a recommended candidate (a script, unless --as-owner); selects nothing
    reject-recommendation   the owner rejects the provisional recommendation
    select-master           the owner selects a group's picture as the master (the room stays draft)
    approve                 the owner approves the room, its current layout version and the selected bindings
    propose-change          a pending layout version for an approved room (``--version-file``), with its impact
                            assessment; anyone may propose, only the owner approves it
    approve-change          the owner approves an approved room's pending layout version
    revert                  the owner restores the room and its bindings to an earlier decision

Owner decisions need ``--as-owner``: the operator confirms being the Environment Owner, and the decision is
recorded as ``owner:<ownerId>`` of the scope (``series/{s}`` or ``projects/{p}``). Dry run unless ``--write``.

``approve`` and ``approve-change`` need ``--checklist-file``: the owner's review checklist as JSON, the five items
(structure, connectivity, objects, spatialConsistency, views), each ``"ok"`` or ``{"status": "issue", "note": "…"}``
(RC4 E2-1, Q2: no approval without it). An open approval check needs ``--override-reason``.
Writes go only to the Bible (the room, its versions and decisions, the bindings, a ``bibleRuns`` record), under
the same guard and before/after check as E0b. No provider calls, no spend.

Usage (inside the backend container):
    python scripts/rc3_bible_decide.py review --root series/S --env env_… --room room_…
    python scripts/rc3_bible_decide.py select-master --root … --env … --room … --group A --reason "…" --as-owner --write
"""

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

SCRIPT = "script:rc3_bible_decide"
OWNER_ACTIONS = {"reject-recommendation", "select-master", "approve", "approve-change", "revert"}


def review(ctx: dict[str, Any], args: argparse.Namespace) -> str:
    from app.core import rc3_bible_review as rules

    room, env = ctx["room"] or {}, ctx["env"] or {}
    ms = room.get("masterSelection") or {}
    rec = ms.get("recommendation") or {}
    current = ctx["versions"].get(int(room.get("currentVersion") or 1)) or {}
    checklist = room.get("reviewChecklist") or {}
    lines = [f"Room {args.room} ({room.get('name')}, {room.get('roomType')}) in {args.env}",
             f"Environment owner: {'owner:' + ctx['ownerId'] if ctx['ownerId'] else 'UNKNOWN (no ownerId on ' + args.root + ')'}",
             "",
             f"  Recommended candidate : {rec.get('group') or '-'} ({rec.get('status') or 'none'})",
             f"  Selected master       : {ms.get('group') or '-'} ({ms.get('state') or 'pending'})",
             f"  Approved canonical    : {(room.get('approval') or {}).get('state') or 'draft'}"
             f" · environment {(env.get('approval') or {}).get('state') or 'draft'}"
             + ("  [approved before the review checklist]" if rules.approved_without_checklist(room) else ""),
             f"  Layout version        : current {room.get('currentVersion')}, pending {room.get('pendingVersion')},"
             f" evidence {room.get('evidenceVersion') or 1}",
             "  Review checklist      : "
             + (f"version {checklist.get('version')}: "
                + ", ".join(f"{k} {v.get('status')}" for k, v in (checklist.get("items") or {}).items())
                if checklist else "none"),
             ""]
    pending = ctx["versions"].get(int(room["pendingVersion"])) if room.get("pendingVersion") else None
    checked = pending or current
    lines.append(f"  Approval checks (layout version {checked.get('version')}):")
    for c in rules.approval_checks(checked, ctx["views"]):
        lines.append(f"    {c['code']}: {c['status']} ({c['reason']})")
    lines.append("")
    for group, ev in sorted(ctx["evidence"].items()):
        lines.append(f"  Group {group}: sheets {', '.join(ev['sheets'])}")
        lines.append(f"    scenes {ev['scenes']}, shots {ev['shots']}, place record {'yes' if ev['placeRecord'] else 'no'},"
                     f" objects {ev['objects']} on walls {ev['objectWalls'] or '-'}, pictures {ev['pictures']},"
                     f" plates {ev['plates']} ({ev['platesWithFacing']} with facing)")
        for v in sorted((v for v in ctx["views"] if v.get("evidenceGroup") == group), key=lambda v: v["viewId"]):
            lines.append(f"    view {v['viewId']} {v.get('kind')} faces {v.get('faces') or '-'}: {v.get('imageRef')}")
    if rec:
        lines.append("")
        lines.append(f"  Recommendation ({rec.get('status')}): group {rec.get('group')}. Source: {rec.get('source')}")
        lines += [f"    - {r}" for r in rec.get("reasons") or []]
    lines.append("")
    lines.append(f"  Current layout objects: {[(o.get('name'), o.get('against'), o.get('evidenceGroup')) for o in current.get('objects') or []]}")
    for b in sorted(ctx["bindings"], key=lambda b: (b.get("evidenceGroup") or "", b["projectId"])):
        lines.append(f"  binding {b['projectId']}/{b['backgroundId']}: group {b.get('evidenceGroup')}, role {b.get('role')},"
                     f" {b.get('state')}, verified {b.get('verified')}, v{b.get('version')}")
    lines.append("")
    lines.append(f"  Decision log ({len(ctx['decisions'])}):")
    for d in ctx["decisions"]:
        lines.append(f"    {d['n']}. {d['kind']} by {d['by']} at {d['at']}: {d['reason']}")
    base = f"python scripts/rc3_bible_decide.py {{}} --root {args.root} --env {args.env} --room {args.room}"
    lines.append("")
    lines.append("  To decide (dry run first; add --write to record):")
    for group in sorted(ctx["evidence"]):
        lines.append("    " + base.format("select-master") + f" --group {group} --reason \"…\" --as-owner")
    lines.append("    " + base.format("reject-recommendation") + " --reason \"…\" --as-owner")
    lines.append("    " + base.format("approve")
                 + " --checklist-file checklist.json --reason \"…\" --as-owner   (after selecting a master)")
    lines.append("    " + base.format("revert") + " --to N --reason \"…\" --as-owner")
    return "\n".join(lines)


def impact_of(ctx: dict[str, Any]) -> dict[str, Any]:
    """The impact assessment shown with a change to an approved room (design §4.10): what uses the room now.
    Without usage rows, frames and clips that would go stale are not measured."""
    from app.core import rc3_bible_review as rules

    return rules.impact(ctx["room"], ctx["bindings"])


async def run(args: argparse.Namespace) -> dict[str, Any]:
    from app.core.rc3_bible_bindings import BindingError, owner_actor
    from app.services.firestore import get_db
    from app.services.rc3_background_bible import BibleStore, install_bible_guard
    from scripts import rc3_e0b_drafts as e0b

    remove_guard = install_bible_guard([])
    try:
        db = get_db()
        store = BibleStore(db)
        at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        ctx = await store.room_context(args.root, args.env, args.room)
        if args.action == "review":
            return {"action": "review", "text": review(ctx, args)}
        if args.action in OWNER_ACTIONS and not args.as_owner:
            raise SystemExit(f"{args.action} is the environment owner's decision: confirm with --as-owner")
        if args.as_owner:
            if not ctx["ownerId"]:
                raise SystemExit(f"{args.root} has no ownerId: no owner decision can be recorded")
            by = owner_actor(ctx["ownerId"])
        else:
            by = SCRIPT
        action = args.action.replace("-", "_")
        params = {"group": args.group, "view_id": args.view, "source": args.source, "version": args.version,
                  "to": args.to, "reasons": args.reason or [], "reason": " ".join(args.reason or [])}
        if action == "propose_change":
            if not args.version_file:
                raise SystemExit("propose-change needs --version-file (the proposed layout version as JSON)")
            params["version"] = json.loads(Path(args.version_file).read_text())
            params["impact"] = impact_of(ctx)
        if action in ("approve", "approve_change"):
            params["checklist"] = json.loads(Path(args.checklist_file).read_text()) if args.checklist_file else None
            params["override_reason"] = args.override_reason
        try:
            plan = await store.decide(args.root, args.env, args.room, action, by, at, **params)
        except BindingError as err:
            return {"action": action, "refused": {"code": err.code, "message": str(err)}}
        sheets = [s for g in ((ctx["room"] or {}).get("evidenceGroups") or {}).values() for s in g.get("backgrounds") or []]
        kind, scope_id = args.root.split("/", 1)
        project_ids = sorted({s.split("/", 1)[0] for s in sheets} | ({scope_id} if kind == "projects" else set()))
        series_ids = [scope_id] if kind == "series" else []
        before = await e0b.protected_snapshot(db, project_ids, series_ids, [args.root])
        written: list[str] = []
        if args.write and plan["ops"]:
            remove_guard()
            remove_guard = install_bible_guard([args.root])
            run_id = f"decision_{action}_{at.replace('-', '').replace(':', '')}"
            written = await store.apply([plan], {"runId": run_id, "phase": "owner-decision", "by": by, "at": at,
                                                 "dryRun": False, "decision": plan["decision"]})
            remove_guard()
            remove_guard = install_bible_guard([])
        after = await e0b.protected_snapshot(db, project_ids, series_ids, [args.root])
        room_after = (await db.document(f"{args.root}/environments/{args.env}/rooms/{args.room}").get()).to_dict() or {}
    finally:
        remove_guard()
    return {
        "action": action, "by": by, "at": at, "write": bool(args.write), "decision": plan["decision"],
        "plannedOps": [{"op": o["op"], "path": o["path"], "what": o["what"]} for o in plan["ops"]],
        "unchanged": plan["unchanged"], "skipped": plan["skipped"], "written": written,
        "state": {"masterSelection": {k: (room_after.get("masterSelection") or {}).get(k) for k in ("state", "group", "viewId")},
                  "recommendation": {k: ((room_after.get("masterSelection") or {}).get("recommendation") or {}).get(k)
                                     for k in ("group", "status")},
                  "approval": (room_after.get("approval") or {}).get("state"),
                  "currentVersion": room_after.get("currentVersion"), "decisionVersion": room_after.get("decisionVersion")},
        "verification": {"protected": e0b.compare(before, after), "projects": project_ids, "series": series_ids},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Review a draft room and record the environment owner's decisions.")
    parser.add_argument("action", choices=["review", "recommend", "propose-change", *sorted(OWNER_ACTIONS)])
    parser.add_argument("--version-file", help="propose-change: the proposed layout version (JSON)")
    parser.add_argument("--checklist-file", help="approve, approve-change: the owner's review checklist (JSON)")
    parser.add_argument("--override-reason", help="approve, approve-change: why an open approval check is overridden")
    parser.add_argument("--root", required=True, help="series/{s} or projects/{p}")
    parser.add_argument("--env", required=True)
    parser.add_argument("--room", required=True)
    parser.add_argument("--group")
    parser.add_argument("--view", help="a view of the group (default: its sheet master)")
    parser.add_argument("--reason", action="append", help="repeatable for recommend")
    parser.add_argument("--source", default="", help="recommend: where it comes from (no personal data)")
    parser.add_argument("--version", type=int, help="approve-change: the pending version")
    parser.add_argument("--to", type=int, help="revert: the decision number to return to (0: before any)")
    parser.add_argument("--as-owner", action="store_true", help="I am the environment owner of this scope")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--out")
    args = parser.parse_args()
    result = asyncio.run(run(args))
    if args.out:
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    if result["action"] == "review":
        print(result["text"])
        return 0
    if "refused" in result:
        print(f"REFUSED {result['refused']['code']}: {result['refused']['message']}")
        return 2
    prot = result["verification"]["protected"]
    print(f"{'WRITE' if result['write'] else 'dry run'} {result['action']} by {result['by']}")
    print(f"  decision: {result['decision']}")
    print(f"  ops: {[(o['op'], o['what']) for o in result['plannedOps']]}; written {len(result['written'])};"
          f" unchanged {len(result['unchanged'])}; skipped {result['skipped']}")
    print(f"  state now: {result['state']}")
    print(f"  protected docs: {prot['documents']} identical: {prot['identical']}")
    return 0 if prot["identical"] else 1


if __name__ == "__main__":
    sys.exit(main())
