#!/usr/bin/env python
"""
Read-only audit: do multi-shot clips reach the video provider as two shots? (#988)

Reads completed `story_adaptation` jobs from job_queue, then for each project (newest job only)
the saved Story Adaptation part docs, the per-part storyboard clips and the project's video jobs.
Adapted clips with `shotCount >= 2` are joined to the storyboard clip by `clipUid`, falling back
to (sceneIndex, clipIndex); video jobs are joined by `origin_clip_uid`, falling back to the
origin triple. Writes nothing.

Measures:
  S1  multi-shot share: adapted clips with shotCount >= 2, and split clips for context
  S2  guard skip: multi-shot clips whose storyboard scene has a different clip count, so
      Direction Analysis never got their shot_count (`build_shot_count_lookup`)
  S3  stored shots: DA docs carrying any `shots*` field
  S4  dynamic descriptions: DA docs whose dynamicDescriptionA-D are all empty / some empty
  S5  stored prompts: `videoPrompts.format`, and how many have shot lines or an empty `Camera:`
  S6  sent prompts: video jobs (`resolved_prompt` else `prompt`) with shot lines or an empty
      `Camera:`, and their `prompt_source.format`

Usage:
    python scripts/audit_multi_shot_prompts.py --env-file sandbox/.env
    python scripts/audit_multi_shot_prompts.py --env-file sandbox/.env --days 30 --show 5 --csv ms.csv
    python scripts/audit_multi_shot_prompts.py --project-id <PID>
"""

import argparse
import asyncio
import csv
import re
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

JOB_TYPE = "story_adaptation"
JOB_FIELDS = ["project_id", "status", "created_at"]
VIDEO_FIELDS = [
    "project_id", "status", "created_at", "prompt", "resolved_prompt", "prompt_source",
    "origin_clip_uid", "origin_part_index", "origin_scene_index", "origin_clip_index", "origin_variant",
]
VARIANTS = "ABCD"

SHOT_LINE_RE = re.compile(r"\bShot\s*[12]\s*:|\bcut to\b", re.IGNORECASE)
EMPTY_CAMERA_RE = re.compile(r"Camera:\s*(?:Setting:|$)")


def has_shot_lines(text: str | None) -> bool:
    return bool(text and SHOT_LINE_RE.search(text))


def has_empty_camera(text: str | None) -> bool:
    return bool(text and EMPTY_CAMERA_RE.search(text))


def stored_shot_keys(da: dict) -> list[str]:
    return sorted(k for k in da if k.lower().startswith("shots"))


def empty_dynamic(da: dict) -> int:
    """How many of dynamicDescriptionA-D are empty."""
    return sum(1 for v in VARIANTS if not str(da.get(f"dynamicDescription{v}") or "").strip())


def shot_count(clip: dict) -> int:
    try:
        return int(clip.get("shotCount") or 1)
    except (TypeError, ValueError):
        return 1


def _ts(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if hasattr(value, "timestamp"):
        return datetime.fromtimestamp(value.timestamp(), tz=UTC)
    return None


async def _fetch_jobs(job_type: str, fields: list[str], project_id: str | None, since: datetime | None,
                      completed_only: bool = True) -> list[dict]:
    from app.services.firestore import get_job_queue_service

    service = get_job_queue_service()
    query = service.db.collection(service.COLLECTION).where("type", "==", job_type)
    if completed_only:
        query = query.where("status", "==", "completed")
    if project_id:
        query = query.where("project_id", "==", project_id)
    jobs = []
    for doc in await query.select(fields).get():
        data = doc.to_dict() or {}
        data["id"] = doc.id
        data["created_at"] = _ts(data.get("created_at"))
        if since and data["created_at"] and data["created_at"] < since:
            continue
        jobs.append(data)
    jobs.sort(key=lambda j: j["created_at"] or datetime.min.replace(tzinfo=UTC), reverse=True)
    return jobs


async def _fetch_parts(project_id: str) -> list[tuple[int, list[dict]]]:
    from app.services.firestore import get_job_queue_service

    db = get_job_queue_service().db
    parts_ref = (
        db.collection("projects").document(project_id)
        .collection("storyAdaptation").document("data").collection("parts")
    )
    parts = []
    for doc in await parts_ref.get():
        data = doc.to_dict() or {}
        scenes = [s for s in data.get("adaptedScenes") or [] if isinstance(s, dict)]
        parts.append((int(data.get("partIndex", 0)), scenes))
    parts.sort(key=lambda p: p[0])
    return parts


async def _fetch_storyboard_clips(project_id: str, part_index: int) -> list[dict]:
    from app.services.firestore import StoryboardService

    storyboard = StoryboardService()
    clips = await storyboard.get_all_clips(project_id, part_index)
    return clips or await storyboard.get_all_clips(project_id)


def _video_jobs_for(clip_uid: str | None, part: int, scene: int, clip: int, videos: list[dict]) -> list[dict]:
    if clip_uid:
        by_uid = [v for v in videos if v.get("origin_clip_uid") == clip_uid]
        if by_uid:
            return by_uid
    return [
        v for v in videos
        if v.get("origin_clip_uid") is None
        and (v.get("origin_part_index"), v.get("origin_scene_index"), v.get("origin_clip_index")) == (part, scene, clip)
    ]


class Tally:
    def __init__(self) -> None:
        self.c: Counter = Counter()
        self.formats: Counter = Counter()
        self.sent_formats: Counter = Counter()
        self.projects: set[str] = set()
        self.rows: list[dict] = []
        self.samples: list[dict] = []


def _audit_project(pid: str, parts, storyboard_by_part, videos: list[dict], tally: Tally, show: int) -> None:
    c = tally.c
    for part_index, scenes in parts:
        sb_clips = storyboard_by_part.get(part_index, [])
        by_uid = {x["clipUid"]: x for x in sb_clips if x.get("clipUid")}
        by_pos = {(x.get("__scene_index"), x.get("__clip_index")): x for x in sb_clips}
        sb_scene_counts = Counter(x.get("__scene_index") for x in sb_clips)
        for scene_index, scene in enumerate(scenes):
            clips = [x for x in scene.get("clips") or [] if isinstance(x, dict)]
            for clip_index, clip in enumerate(clips):
                c["clips"] += 1
                c["split"] += int(bool(clip.get("clipSplit")))
                if shot_count(clip) < 2:
                    continue
                c["multi"] += 1
                tally.projects.add(pid)
                guard_skip = sb_scene_counts.get(scene_index, len(clips)) != len(clips)
                c["guard_skip"] += int(guard_skip)

                uid = clip.get("clipUid")
                sb = by_uid.get(uid) if uid else None
                sb = sb or by_pos.get((scene_index, clip_index))
                if not sb:
                    c["unjoined"] += 1
                    continue
                c["joined"] += 1
                da = sb.get("directionAnalysis") or {}
                row = {"project_id": pid, "part": part_index, "scene": scene_index, "clip": clip_index,
                       "clip_uid": uid or "", "guard_skip": guard_skip, "has_da": bool(da)}
                if da:
                    c["da"] += 1
                    keys = stored_shot_keys(da)
                    c["da_shots_stored"] += int(bool(keys))
                    empties = empty_dynamic(da)
                    c["dyn_all_empty"] += int(empties == 4)
                    c["dyn_some_empty"] += int(0 < empties < 4)
                    c["da_beats"] += int(bool(da.get("beats")))
                    prompts = da.get("videoPrompts") or {}
                    fmt = prompts.get("format") or "(none)"
                    tally.formats[fmt] += 1
                    stored_a = prompts.get("A") or sb.get("videoPromptA") or sb.get("videoPrompt") or ""
                    c["stored_shot_lines"] += int(has_shot_lines(stored_a))
                    c["stored_empty_camera"] += int(has_empty_camera(stored_a))
                    row.update(stored_shot_keys=";".join(keys), empty_dynamic=empties, format=fmt,
                               stored_shot_lines=has_shot_lines(stored_a),
                               stored_empty_camera=has_empty_camera(stored_a))

                jobs = _video_jobs_for(uid, part_index, scene_index, clip_index, videos)
                row["video_jobs"] = len(jobs)
                if jobs:
                    c["with_video"] += 1
                for job in jobs:
                    sent = job.get("resolved_prompt") or job.get("prompt") or ""
                    c["sent"] += 1
                    c["sent_shot_lines"] += int(has_shot_lines(sent))
                    c["sent_empty_camera"] += int(has_empty_camera(sent))
                    source = job.get("prompt_source") or {}
                    tally.sent_formats[f"{source.get('kind') or '(none)'}/{source.get('format') or '-'}"] += 1
                tally.rows.append(row)

                if len(tally.samples) < show and da:
                    sent = (jobs[0].get("resolved_prompt") or jobs[0].get("prompt")) if jobs else None
                    tally.samples.append({**row, "dynamicDescriptionA": da.get("dynamicDescriptionA"),
                                          "stored_A": (da.get("videoPrompts") or {}).get("A"), "sent": sent})


def _pct(n: int, d: int) -> str:
    return f"{n}/{d} ({n / d:.1%})" if d else "0/0 (n/a)"


def _report(t: Tally, project_count: int) -> None:
    c = t.c
    print(f"\n=== Multi-shot prompts (#988): {project_count} projects ===")
    print(f"\nS1 multi-shot clips (shotCount>=2): {_pct(c['multi'], c['clips'])}"
          f"  | split clips: {_pct(c['split'], c['clips'])}")
    print(f"   projects with a multi-shot clip: {len(t.projects)} {', '.join(sorted(t.projects)[:10])}")
    print(f"   joined to a storyboard clip: {_pct(c['joined'], c['multi'])}  (unjoined {c['unjoined']})")
    print(f"S2 guard skip (DA never saw shot_count): {_pct(c['guard_skip'], c['multi'])}")
    print(f"\nOver {c['da']} multi-shot clips with a DA doc:")
    print(f"S3 any shots* field stored: {_pct(c['da_shots_stored'], c['da'])}")
    print(f"S4 dynamicDescriptionA-D all empty: {_pct(c['dyn_all_empty'], c['da'])}"
          f"  | some empty: {_pct(c['dyn_some_empty'], c['da'])}  | beats present: {c['da_beats']}")
    print(f"S5 videoPrompts.format: {dict(t.formats)}")
    print(f"   stored prompt A with shot lines: {_pct(c['stored_shot_lines'], c['da'])}"
          f"  | empty Camera: {_pct(c['stored_empty_camera'], c['da'])}")
    print(f"\nS6 video jobs: {c['sent']} over {c['with_video']} multi-shot clips")
    print(f"   sent with shot lines: {_pct(c['sent_shot_lines'], c['sent'])}"
          f"  | empty Camera: {_pct(c['sent_empty_camera'], c['sent'])}")
    print(f"   prompt_source kind/format: {dict(t.sent_formats)}")
    for i, s in enumerate(t.samples, 1):
        print(f"\n--- sample {i}: {s['project_id']} part {s['part']} scene {s['scene']} clip {s['clip']}"
              f" (guard_skip={s['guard_skip']}, shots keys={s.get('stored_shot_keys') or '-'})")
        print(f"  dynamicDescriptionA: {s['dynamicDescriptionA']!r}")
        print(f"  stored A: {s['stored_A']!r}")
        print(f"  sent:     {s['sent']!r}")


async def audit(days: int, limit: int, project_id: str | None, show: int, csv_path: str | None) -> None:
    since = datetime.now(UTC) - timedelta(days=days)
    jobs = (await _fetch_jobs(JOB_TYPE, JOB_FIELDS, project_id, since))[:limit]
    print(f"{len(jobs)} completed {JOB_TYPE} jobs since {since:%Y-%m-%d}")
    pids = list(dict.fromkeys(j.get("project_id") for j in jobs if j.get("project_id")))

    tally = Tally()
    for pid in pids:
        parts = await _fetch_parts(pid)
        if not any(shot_count(cl) >= 2 for _, scenes in parts for s in scenes for cl in s.get("clips") or []
                   if isinstance(cl, dict)):
            for _, scenes in parts:  # still count clips for S1's denominator
                for s in scenes:
                    for cl in s.get("clips") or []:
                        if isinstance(cl, dict):
                            tally.c["clips"] += 1
                            tally.c["split"] += int(bool(cl.get("clipSplit")))
            continue
        storyboard_by_part = {index: await _fetch_storyboard_clips(pid, index) for index, _ in parts}
        videos = await _fetch_jobs("video", VIDEO_FIELDS, pid, None, completed_only=False)
        _audit_project(pid, parts, storyboard_by_part, videos, tally, show)

    _report(tally, len(pids))
    if csv_path:
        fields = sorted({k for r in tally.rows for k in r}) or ["project_id"]
        with open(csv_path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(tally.rows)
        print(f"\nWrote {len(tally.rows)} rows to {csv_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit multi-shot clip prompts (read-only, #988).")
    parser.add_argument("--days", type=int, default=60, help="Look-back window in days (default: 60)")
    parser.add_argument("--limit", type=int, default=300, help="Max newest jobs to read (default: 300)")
    parser.add_argument("--project-id", default=None, help="Limit to a single project (default: all)")
    parser.add_argument("--show", type=int, default=3, help="Print this many sample prompts (default: 3)")
    parser.add_argument("--csv", dest="csv_path", default=None, help="Also write one row per multi-shot clip")
    parser.add_argument("--env-file", default=None,
                        help="Read Firestore settings from this dotenv instead of .env (e.g. sandbox/.env)")
    args = parser.parse_args()

    if args.env_file:
        # Before anything imports app.config: get_settings() is lru_cached, and process env
        # outranks the `.env` file pydantic-settings reads, so these values win.
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    from app.config import get_settings

    settings = get_settings()
    print(f"Reading Firestore project: {settings.firebase_project_id}")
    print(f"Flags here: MULTI_SHOT_CLIPS_ENABLED={settings.multi_shot_clips_enabled} "
          f"CLIP_SPLITTING_ENABLED={settings.clip_splitting_enabled}")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    asyncio.run(audit(args.days, args.limit, args.project_id, args.show, args.csv_path))


if __name__ == "__main__":
    main()
