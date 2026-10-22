"""Audit the existing corpus through ShotSpec (#867, widened done-when).

Answers one question: how many already-rendered clips can be projected into a
ShotSpec complete enough to evaluate against? That number is the Golden Set
candidate count, and every hour estimate in the AWS GPU plan is downstream of it.

Two clip stores exist and they differ in what they preserve:

  * `storyboard/data/scenes/{scene}/clips/{clip}` carries `directionAnalysis`
    (the intent side) but no link to the video job that rendered it.
  * `webnovelTrailer/data/clips/{n}` carries `jobId`, a hard link to the render,
    but on the projects checked so far no `directionAnalysis`.

A Golden Set entry needs both halves, so this reports them separately and counts
the intersection rather than assuming one exists.

Read-only. Writes nothing to Firestore.

    docker exec -i mithril-backend-gpu-worker-1 python - < scripts/audit_shot_spec_corpus.py
"""
from __future__ import annotations

import asyncio
import json
from collections import Counter, defaultdict

from app.core.shot_spec import build_shot_spec

CHECKABLE = ("duration_seconds", "shot_type", "camera_movement", "action")
CONTEXT = ("archetype", "static_description", "lighting_notes",
           "negative_constraints", "characters", "background_id")


async def intent_projects(db) -> set[str]:
    out = set()
    async for d in (db.collection("job_queue")
                    .where("type", "==", "direction_analysis")
                    .where("status", "==", "completed").limit(2000).stream()):
        pid = d.to_dict().get("project_id")
        if pid:
            out.add(pid)
    return out


async def rendered(db, projects):
    """project -> {job_id: video_url} for completed renders, plus a count of how
    many carry the render-provenance stamp that makes them joinable to a clip.

    That count is the regression signal for this whole audit: it is 0 across all
    historical data, and every render submitted after the stamp landed should
    increment it. A Golden Set accumulates exactly as fast as this number grows.
    """
    out = defaultdict(dict)
    stamped = 0
    total = 0
    async for d in (db.collection("job_queue")
                    .where("type", "==", "video")
                    .where("status", "==", "completed").limit(20000).stream()):
        x = d.to_dict()
        pid = x.get("project_id")
        if pid in projects and x.get("video_url"):
            out[pid][d.id] = x["video_url"]
            total += 1
            if x.get("origin_clip_uid") or x.get("origin_clip_index") is not None:
                stamped += 1
    return out, stamped, total


async def storyboard_clips(db, pid):
    """[(scene_idx, clip_idx, clip_doc, clips_in_scene)]"""
    out = []
    root = db.collection("projects").document(pid).collection("storyboard").document("data")
    async for s in root.collection("scenes").stream():
        sx = s.to_dict() or {}
        sidx = sx.get("sceneIndex")
        if sidx is None:
            tail = s.id.rsplit("_", 1)[-1]
            sidx = int(tail) if tail.isdigit() else None
        if sidx is None:
            continue
        clips = []
        async for c in s.reference.collection("clips").stream():
            cx = c.to_dict() or {}
            ci = cx.get("clipIndex")
            if ci is None:
                tail = c.id.rsplit("_", 1)[-1]
                ci = int(tail) if tail.isdigit() else 0
            clips.append((int(ci), cx))
        clips.sort(key=lambda t: t[0])
        for ci, cx in clips:
            out.append((int(sidx), ci, cx, len(clips)))
    return out


async def trailer_clips(db, pid):
    out = []
    c = (db.collection("projects").document(pid)
         .collection("webnovelTrailer").document("data").collection("clips"))
    async for d in c.stream():
        out.append(d.to_dict() or {})
    return out


async def adaptation(db, pid):
    parts = []
    async for p in (db.collection("projects").document(pid)
                    .collection("storyAdaptation").document("data")
                    .collection("parts").stream()):
        x = p.to_dict() or {}
        parts.append((x.get("partIndex", 0), x.get("adaptedScenes") or []))
    out = []
    for _, scenes in sorted(parts, key=lambda t: t[0]):
        out.extend(s for s in scenes if isinstance(s, dict))
    return out


def join_scene(adapted, sidx, clip, cidx):
    uid = clip.get("sceneUid")
    if uid:
        for s in adapted:
            if s.get("sceneUid") == uid:
                for c in s.get("clips") or []:
                    if c.get("clipUid") and c.get("clipUid") == clip.get("clipUid"):
                        return c, s, "uid"
    if sidx < len(adapted):
        s = adapted[sidx]
        clips = s.get("clips") or []
        for c in clips:
            if int(c.get("clipIndex", -1)) == cidx:
                return c, s, "positional"
        if cidx < len(clips):
            return clips[cidx], s, "positional"
        return None, s, "scene_only"
    return None, None, "unjoined"


async def main() -> None:
    from app.config import get_settings
    from app.services.firestore import get_job_queue_service
    db = get_job_queue_service().db
    # #969: re-derive the shot the storyboard saw, under this env's shot-plan flag.
    honor_plan = get_settings().story_adaptation_shot_plan_enabled

    intent = await intent_projects(db)
    rend, stamped, rend_total = await rendered(db, intent)
    projects = sorted(rend, key=lambda p: -len(rend[p]))

    print("projects with completed direction_analysis + rendered video: %d" % len(projects))
    print("completed render jobs in them: %d" % sum(len(v) for v in rend.values()))
    pct = stamped / rend_total * 100 if rend_total else 0
    print("renders carrying origin provenance: %d / %d  (%.1f%%)\n" % (stamped, rend_total, pct))

    joins, fields = Counter(), Counter()
    tot_sb = tot_da = tot_check = 0
    tot_tr = tot_tr_linked = tot_tr_da = tot_both = 0
    rows, sample = [], None

    for pid in projects:
        sb = await storyboard_clips(db, pid)
        tr = await trailer_clips(db, pid)
        ad = await adaptation(db, pid)
        jobs = rend[pid]

        sb_da = sum(1 for _, _, c, _ in sb if isinstance(c.get("directionAnalysis"), dict))
        tr_linked = sum(1 for c in tr if c.get("jobId") in jobs)
        tr_da = sum(1 for c in tr if isinstance(c.get("directionAnalysis"), dict))
        both = sum(1 for c in tr if c.get("jobId") in jobs
                   and isinstance(c.get("directionAnalysis"), dict))

        p_check = 0
        for sidx, cidx, clip, n in sb:
            ac, sc, how = join_scene(ad, sidx, clip, cidx)
            joins[how] += 1
            d = build_shot_spec(clip, adapted_clip=ac, scene=sc,
                                clip_index=cidx, clip_count=n, honor_plan=honor_plan).model_dump()
            for f in CHECKABLE + CONTEXT:
                if d.get(f) not in (None, "", []):
                    fields[f] += 1
            if all(d.get(f) not in (None, "", []) for f in CHECKABLE):
                p_check += 1
                if sample is None:
                    sample = dict(project=pid, scene=sidx, **d)

        tot_sb += len(sb)
        tot_da += sb_da
        tot_check += p_check
        tot_tr += len(tr)
        tot_tr_linked += tr_linked
        tot_tr_da += tr_da
        tot_both += both
        rows.append((pid, len(jobs), len(sb), sb_da, p_check, len(tr), tr_linked, both))

    print("%-24s%8s%8s%6s%6s%8s%9s%6s" % (
        "project", "renders", "sbClips", "sbDA", "spec", "trClips", "trLinked", "BOTH"))
    for r in rows:
        print("%-24s%8d%8d%6d%6d%8d%9d%6d" % r)

    print("\nstoryboard clips: %d   with directionAnalysis: %d   fully checkable ShotSpec: %d"
          % (tot_sb, tot_da, tot_check))
    print("trailer clips:    %d   linked to a render (jobId): %d   with directionAnalysis: %d   both: %d"
          % (tot_tr, tot_tr_linked, tot_tr_da, tot_both))
    print("join methods (storyboard->adaptation): %s" % dict(joins))

    print("\nShotSpec field coverage over storyboard clips:")
    for f in CHECKABLE + CONTEXT:
        pct = fields[f] / tot_sb * 100 if tot_sb else 0
        print("  %-5s %-22s %5d / %d  %5.1f%%"
              % ("CHECK" if f in CHECKABLE else "ctx", f, fields[f], tot_sb, pct))

    if sample:
        print("\nsample complete spec:")
        print(json.dumps(sample, ensure_ascii=False, indent=2)[:700])


asyncio.run(main())
