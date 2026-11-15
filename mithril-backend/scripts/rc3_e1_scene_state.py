#!/usr/bin/env python
"""
RC4 E1a: run the Scene State engine at S0 over every stored direction that has scene graphs. Read only: every
Firestore write is refused in this process. No provider calls, no spend.

For each direction it walks the episode (``app/core/rc3_scene_state.py``) with the scenes' places resolved to
Background Bible rooms (any approval state). It prints a summary and writes:
- ``--out``: the full result (per direction: scenes, transitions, findings, snapshots, exit state);
- ``--labels``: one CSV row per transition (scene and shot boundaries) with the engine's decision and evidence, and
  empty columns for the owner's label.

Usage (inside the backend container):
    python scripts/rc3_e1_scene_state.py --out /tmp/e1.json --labels /tmp/e1_labels.csv
"""

import argparse
import asyncio
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))


async def _docs(query) -> list:
    return [d async for d in query.stream()]


async def bible_rooms(db: Any, root: str) -> dict[str, dict[str, Any]]:
    """``{placeId: {envId, roomId, layoutVersion, approval, zones}}`` for every environment of a Bible root."""
    out: dict[str, dict[str, Any]] = {}
    for env in await _docs(db.collection(f"{root}/environments")):
        e = env.to_dict() or {}
        for room in await _docs(env.reference.collection("rooms")):
            r = room.to_dict() or {}
            version = (await room.reference.collection("versions").document(str(r.get("currentVersion") or 1)).get()).to_dict() or {}
            entry = {"envId": env.id, "roomId": room.id, "layoutVersion": r.get("currentVersion"),
                     "approval": (r.get("approval") or {}).get("state"),
                     "zones": [z.get("zoneId") for z in version.get("zones") or [] if z.get("polygon") or z.get("zoneId")]}
            for place_id in e.get("placeIds") or []:
                out.setdefault(place_id, entry)
    return out


async def gather() -> list[dict[str, Any]]:
    from app.core import rc3_scene_state as ss
    from app.services.firestore import get_db

    db = get_db()
    results, rooms_cache = [], {}
    for p in await _docs(db.collection("projects")):
        project = p.to_dict() or {}
        root = f"series/{project['seriesId']}" if project.get("seriesId") else f"projects/{p.id}"
        for run in await _docs(p.reference.collection("rc3Runs")):
            script = (run.to_dict() or {}).get("script") or {}
            for d in await _docs(run.reference.collection("directions")):
                doc = d.to_dict() or {}
                if not doc.get("sceneGraphs"):
                    continue
                if root not in rooms_cache:
                    rooms_cache[root] = await bible_rooms(db, root)
                result = ss.episode_state(script, doc, rooms_cache[root], doc.get("sceneTimelines") or None)
                reasons = {sid: (((e or {}).get("graph") or {}).get("scene") or {}).get("shots", [{}])[0].get("transition_in") or {}
                           for sid, e in doc["sceneGraphs"].items()}
                contexts = {s.get("scene_id"): s.get("time_context") for s in script.get("scenes") or []}
                results.append({"projectId": p.id, "projectName": project.get("name"), "runId": run.id, "directionId": d.id,
                                "createdAt": str(doc.get("createdAt")), "root": root, "result": result,
                                "stagingReasons": reasons, "timeContexts": contexts})
    return results


def summarise(results: list[dict[str, Any]]) -> dict[str, Any]:
    scenes = [s for r in results for s in r["result"]["scenes"]]
    transitions = [t for r in results for t in r["result"]["transitions"]]
    findings = [f for r in results for f in r["result"]["findings"]]
    return {
        "directions": len(results), "scenes": len(scenes),
        "shots": sum(len(v) for r in results for v in r["result"]["snapshots"].values()),
        "scenesOnBibleRooms": sum(1 for s in scenes if s["place"]["bible"]),
        "sceneTransitions": dict(Counter(t["decision"] for t in transitions if t["boundary"] == "scene")),
        "shotTransitions": sum(1 for t in transitions if t["boundary"] == "shot"),
        "findings": dict(Counter(f"{f['rule']} {f['code']}" for f in findings)),
        "notEvaluable": sorted({f"{n['rule']}: {n['reason']}" for r in results for n in r["result"]["notEvaluable"]}),
        "skippedScenes": sum(len(r["result"]["skippedScenes"]) for r in results),
    }


def label_rows(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for r in results:
        scenes = {s["sceneId"]: s for s in r["result"]["scenes"]}
        for t in r["result"]["transitions"]:
            to_scene = t["to"].split("/")[0]
            from_scene = t["from"].split("/")[0] if t.get("from") else None
            reason = r["stagingReasons"].get(to_scene) or {}
            rows.append({
                "project": r["projectId"], "direction": r["directionId"], "boundary": t["boundary"],
                "from": t.get("from") or "", "to": t["to"],
                "fromPlace": (scenes.get(from_scene) or {}).get("place", {}).get("roomId") or (scenes.get(from_scene) or {}).get("place", {}).get("locationRef") or "",
                "toPlace": scenes[to_scene]["place"].get("roomId") or scenes[to_scene]["place"].get("locationRef") or "",
                "fromTime": r["timeContexts"].get(from_scene) or "" if from_scene else "",
                "toTime": r["timeContexts"].get(to_scene) or "",
                "stagingKind": t.get("kind") or reason.get("kind") or "" if t["boundary"] == "scene" else t.get("kind") or "",
                "stagingReason": reason.get("reason") or "" if t["boundary"] == "scene" else "",
                "engineDecision": t["decision"], "release": t.get("release") or "",
                "evidence": "; ".join(t.get("evidence") or []), "findings": " ".join(t.get("findings") or []),
                "ownerLabel": "", "ownerNote": "",
            })
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="RC4 E1a: the Scene State engine at S0 over stored directions (read only).")
    parser.add_argument("--out", required=True)
    parser.add_argument("--labels")
    args = parser.parse_args()
    from app.services.rc3_background_bible import install_bible_guard

    remove = install_bible_guard([])  # no writes at all
    try:
        results = asyncio.run(gather())
    finally:
        remove()
    summary = summarise(results)
    Path(args.out).write_text(json.dumps({"summary": summary, "directions": results}, ensure_ascii=False, indent=1, default=str))
    if args.labels:
        rows = label_rows(results)
        with open(args.labels, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["boundary"])
            writer.writeheader()
            writer.writerows(rows)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
