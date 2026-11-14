#!/usr/bin/env python
"""
RC4 E0: the read-only inventory of every existing background, with candidate relationships, reuse
ranking and completeness. No writes (blocked in this process), no provider calls, no spend.

For every project with BgSheet backgrounds:
- the backgrounds (names, place IDs, images and angles, plates and what they face, Pipeline A reference
  analysis, the RC3 place record, series copies);
- RC3 use: the latest ready run's scenes (`location_ref`) and its direction's shots (`scene_id`), plus
  the scene-graph openings of those scenes;
- Pipeline A use: storyboard scenes and clips by `backgroundId` ("N-M" slot → the sheet whose
  `locationNumber` is N, else whose name reads "Background N": the frontend's own rule in
  src/components/Mithril/shared/backgroundResolution.ts), and the slots no sheet answers;
- the source text, to find projects that are copies of one episode.

Usage (inside the backend container, or with --env-file for another read-only target):
    python scripts/rc3_e0_inventory.py --out /tmp/e0.json [--top 10]
"""

import argparse
import asyncio
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))


def _refuse(*_a: Any, **_k: Any) -> Any:
    raise RuntimeError("E0 is read-only: writes are disabled in this process")


def write_methods() -> list[tuple[Any, str]]:
    """Every Firestore write entry point this process could reach: document writes, collection adds,
    batch commits, and the client's batch, bulk writer and transaction."""
    from google.cloud.firestore_v1 import (
        async_batch,
        async_client,
        async_collection,
        async_document,
        batch,
        collection,
        document,
    )

    out = [(cls, name) for cls in (document.DocumentReference, async_document.AsyncDocumentReference)
           for name in ("set", "update", "delete", "create")]
    out += [(collection.CollectionReference, "add"), (async_collection.AsyncCollectionReference, "add"),
            (batch.WriteBatch, "commit"), (async_batch.AsyncWriteBatch, "commit")]
    out += [(async_client.AsyncClient, name) for name in ("batch", "bulk_writer", "transaction")]
    return out


def block_writes() -> None:
    for cls, name in write_methods():
        setattr(cls, name, _refuse)


_SLOT = re.compile(r"^(\d+)-(\d+)$")
_BACKGROUND_N = re.compile(r"background\s+(\d+)", re.I)


def location_number(doc: dict[str, Any]) -> str:
    """The storyboard location number a Pipeline A sheet answers to, or "" (same rule as the frontend's
    ``getBackgroundLocationNumber``: ``locationNumber``, else "Background N" in the name)."""
    if doc.get("locationNumber"):
        return str(doc["locationNumber"])
    match = _BACKGROUND_N.search(str(doc.get("name") or ""))
    return match.group(1) if match else ""


def images_of(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Every stored picture of one sheet: its angle images and plates, and its master/reference image."""
    out = [{"angle": str(a.get("angle") or ""), "imageRef": a.get("imageRef"), "faces": a.get("faces"),
            "rc3View": bool(a.get("rc3View"))}
           for a in doc.get("angles") or [] if isinstance(a, dict) and str(a.get("imageRef") or "").strip()]
    seen = {str(i["imageRef"]) for i in out}
    for field in ("masterImageRef", "referenceImageRef"):
        ref = str(doc.get(field) or "").strip()
        if ref and ref not in seen:
            out.append({"angle": "master", "imageRef": ref, "faces": None, "rc3View": False})
            seen.add(ref)
    return out


async def _docs(query) -> list:
    return [d async for d in query.stream()]


async def _text(ref) -> str:
    chapter = await ref.collection("chapter").document("data").get()
    text = ((chapter.to_dict() or {}).get("content") if chapter.exists else "") or ""
    if not text:
        splits = await ref.collection("storySplits").document("data").get()
        parts = ((splits.to_dict() or {}).get("parts") if splits.exists else None) or []
        text = "\n".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))
    return text


def _newest(docs: list) -> list:
    return sorted(docs, key=lambda d: str((d.to_dict() or {}).get("createdAt")), reverse=True)


async def _rc3_use(ref) -> dict[str, Any]:
    """Scenes, shots and scene-graph openings per place ID, from the newest ready run that has a
    direction (else the newest ready run, with scenes only). Shots come from that run's newest
    direction; openings from its newest direction that stored scene graphs."""
    chosen = None
    for run in _newest(await _docs(ref.collection("rc3Runs"))):
        data = run.to_dict() or {}
        scenes = (data.get("script") or {}).get("scenes") or []
        if data.get("status") not in ("ready", "approved") or not scenes:
            continue
        directions = _newest(await _docs(run.reference.collection("directions")))
        if chosen is None or (directions and not chosen[2]):
            chosen = (run, scenes, directions)
        if directions:
            break
    if chosen is None:
        return {"runId": None, "use": {}}
    run, scenes, directions = chosen
    place_of = {s.get("scene_id"): s.get("location_ref") for s in scenes}
    use: dict[str, dict[str, Any]] = {}
    for s in scenes:
        use.setdefault(s.get("location_ref") or "", {"scenes": 0, "shots": 0, "openings": []})["scenes"] += 1
    if directions:
        doc = directions[0].to_dict() or {}
        for shot in (doc.get("direction") or {}).get("shots") or []:
            place = place_of.get(shot.get("scene_id"))
            if place is not None:
                use.setdefault(place, {"scenes": 0, "shots": 0, "openings": []})["shots"] += 1
        graphs = next(((d.to_dict() or {}).get("sceneGraphs") for d in directions
                       if (d.to_dict() or {}).get("sceneGraphs")), None) or {}
        for scene_id, entry in graphs.items():
            graph = (entry or {}).get("graph") or {}
            for o in ((graph.get("scene") or graph).get("geography") or {}).get("openings") or []:
                place = place_of.get(scene_id)
                if place is not None:
                    use[place]["openings"].append(str(o.get("description") or o.get("opening_id") or "")[:80])
    return {"runId": run.id, "use": use}


async def _pipeline_a_use(ref) -> dict[str, dict[str, int]]:
    """Scenes and clips per storyboard location number (the N of an "N-M" ``backgroundId`` slot).
    Clips whose ``backgroundId`` is not a slot are counted under ``"<not a slot>"``."""
    use: dict[str, dict[str, Any]] = {}
    for scene in await _docs(ref.collection("storyboard").document("data").collection("scenes")):
        seen = set()
        for clip in await _docs(scene.reference.collection("clips")):
            bg = str((clip.to_dict() or {}).get("backgroundId") or "").strip()
            if not bg:
                continue
            match = _SLOT.match(bg)
            number = match.group(1) if match else "<not a slot>"
            row = use.setdefault(number, {"scenes": 0, "shots": 0})
            row["shots"] += 1
            if number not in seen:
                row["scenes"] += 1
                seen.add(number)
    return use


async def gather() -> dict[str, Any]:
    from app.core import rc3_script
    from app.services.firestore import get_db, get_rc3_run_service

    db = get_db()
    runs = get_rc3_run_service()
    rows, texts, projects, series_keys = [], {}, [], {}
    for p in await _docs(db.collection("projects")):
        backgrounds = await _docs(p.reference.collection("bgSheet").document("settings").collection("backgrounds"))
        if not backgrounds:
            continue
        data = p.to_dict() or {}
        series_id = data.get("seriesId")
        pipeline = "rc3" if str(data.get("projectType", "")).endswith("-rc3") else "A"
        if series_id and series_id not in series_keys:
            series_keys[series_id] = ((await runs.entity_index(p.id)) or {}).get("keys") or {}
        keys = (series_keys.get(series_id) or {}).get(p.id) or {}
        glossary = ((await p.reference.collection("idConverter").document("data").get()).to_dict() or {}).get("glossary") or []
        names = {e["id"]: e.get("name") for e in rc3_script.glossary_entries(glossary)}
        texts[p.id] = await _text(p.reference)
        rc3 = await _rc3_use(p.reference) if pipeline == "rc3" else {"runId": None, "use": {}}
        a_use = await _pipeline_a_use(p.reference) if pipeline == "A" else {}
        numbers = {location_number(b.to_dict() or {}) for b in backgrounds} - {""}
        projects.append({"projectId": p.id, "name": data.get("name"), "type": data.get("projectType"),
                         "seriesId": series_id, "pipeline": pipeline, "backgrounds": len(backgrounds),
                         "rc3Run": rc3["runId"], "sourceChars": len(texts[p.id]),
                         "storyboardShots": sum(u["shots"] for u in a_use.values()),
                         "slotsWithoutSheet": {n: u for n, u in a_use.items() if n not in numbers}})
        for b in backgrounds:
            doc = {**(b.to_dict() or {}), "id": b.id}
            place_ids = [str(i) for i in [doc.get("matchedLocationId"), *(doc.get("rc3Aliases") or [])] if i]
            number = location_number(doc) if pipeline == "A" else ""
            if place_ids:
                key = keys.get(place_ids[0]) or place_ids[0]
            elif number:
                key = f"A:{p.id}:{number}"
            else:
                key = f"unlinked:{p.id}/{b.id}"
            record = await runs.get_place_record(p.id, b.id) if pipeline == "rc3" else None
            use = {"scenes": 0, "shots": 0, "openings": []}
            for pid in place_ids:
                u = rc3["use"].get(pid)
                if u:
                    use = {"scenes": use["scenes"] + u["scenes"], "shots": use["shots"] + u["shots"],
                           "openings": use["openings"] + u["openings"]}
            if pipeline == "A" and number:
                u = a_use.get(number) or {}
                use = {"scenes": u.get("scenes", 0), "shots": u.get("shots", 0), "openings": []}
            rows.append({
                "projectId": p.id, "projectName": data.get("name"), "projectType": data.get("projectType"),
                "pipeline": pipeline, "seriesId": series_id, "backgroundId": b.id,
                "name": doc.get("name") or (names.get(place_ids[0]) if place_ids else None) or "",
                "description": str(doc.get("description") or "")[:300], "placeIds": place_ids,
                "locationNumber": number or doc.get("locationNumber"), "placeKey": key,
                "partIndex": doc.get("partIndex"), "images": images_of(doc),
                "referenceAnalysis": {k: v for k, v in (doc.get("referenceAnalysis") or {}).items() if v} or None,
                "record": {"elements": (record or {}).get("elements") or [], "zones": (record or {}).get("zones") or {},
                           "light": (record or {}).get("light")} if record else None,
                "seriesSource": doc.get("seriesSource"),
                "scenes": use["scenes"], "shots": use["shots"], "openings": use["openings"][:10],
            })
    return {"rows": rows, "texts": texts, "projects": projects}


def analyse(data: dict[str, Any], top: int) -> dict[str, Any]:
    from app.core import rc3_background_inventory as inv

    rows, projects = data["rows"], data["projects"]
    groups = inv.distinct_episodes(data["texts"])
    duplicate_groups = [sorted(p for p, g in groups.items() if g == gid)
                        for gid in sorted(set(groups.values())) if list(groups.values()).count(gid) > 1]
    ranking = inv.places(rows, groups)
    by_key: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_key.setdefault(row["placeKey"], []).append(row)
    pairs = [c for c in inv.candidates(rows, lambda r: "all")
             if c["confidence"] in ("high", "medium")
             or c["a"].split("/")[0] == c["b"].split("/")[0]
             or any(e["kind"] == "same_name" for e in c["evidence"])]
    completeness = {r["placeKey"]: inv.completeness(by_key[r["placeKey"]],
                                                    {"openings": [o for m in by_key[r["placeKey"]] for o in m["openings"]]})
                    for r in ranking[:top]}
    images = sum(len(r["images"]) for r in rows)
    top_images = sum(len(m["images"]) for r in ranking[:top] for m in by_key[r["placeKey"]])
    return {
        "counts": {
            "projects": len(projects), "projectsRc3": sum(p["pipeline"] == "rc3" for p in projects),
            "projectsPipelineA": sum(p["pipeline"] == "A" for p in projects),
            "series": len({p["seriesId"] for p in projects if p["seriesId"]}),
            "backgrounds": len(rows), "places": len(ranking), "images": images,
            "scenes": sum(r["scenes"] for r in ranking), "shots": sum(r["shots"] for r in ranking),
            "distinctEpisodes": len(set(groups.values())), "unlinked": sum(1 for r in rows if r["placeKey"].startswith("unlinked:")),
            "withPlaceRecord": sum(1 for r in rows if r["record"]), "withPlates": sum(1 for r in rows if any(i["rc3View"] for i in r["images"])),
            "withReferenceAnalysis": sum(1 for r in rows if r["referenceAnalysis"]),
            "pipelineAStoryboardShots": sum(p.get("storyboardShots") or 0 for p in projects),
            "pipelineAShotsWithoutSheet": sum(u["shots"] for p in projects for u in (p.get("slotsWithoutSheet") or {}).values()),
            "pipelineAProjectsWithDanglingSlots": sum(1 for p in projects if p.get("slotsWithoutSheet")),
            "relationships": dict(Counter(c["relationship"] for c in pairs)),
        },
        "duplicateEpisodeGroups": duplicate_groups,
        "ranking": ranking, "candidates": pairs, "completeness": completeness,
        "visionCost": {"perImageUsd": [0.002, 0.005], "allImages": images, "topImages": top_images,
                       "allUsd": [round(images * 0.002, 2), round(images * 0.005, 2)],
                       "topUsd": [round(top_images * 0.002, 2), round(top_images * 0.005, 2)]},
        "projects": projects,
        "backgrounds": [{k: v for k, v in r.items() if k not in ("description",)} for r in rows],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="RC4 E0 read-only background inventory (no writes, no spend).")
    parser.add_argument("--out", required=True)
    parser.add_argument("--top", type=int, default=10)
    parser.add_argument("--env-file")
    args = parser.parse_args()
    if args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    block_writes()
    data = asyncio.run(gather())
    result = analyse(data, args.top)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    print(json.dumps(result["counts"], ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
