#!/usr/bin/env python
"""
Read-only audit: baseline for the Direction Analysis shot defects (#969, spec §5.1).

Reads completed `story_adaptation` jobs from job_queue, then for each project the saved
Story Adaptation part docs and the per-part storyboard clips. Clips are joined by `clipUid`,
falling back to (sceneIndex, clipIndex). Writes nothing. Prints counts and project IDs only.

Measures:
  M1  placeholder share: clips stored as `medium` + `static`, by job prompt version
  M2  final-shot coverage: `resolve_final_shot` over DA-completed clips, by framing source
  M3  uniform scenes: multi-clip scenes whose clips all share one opening shot
  M4  hint followed: start-frame framing vs `select_shot_and_camera`
  M5  approach agreement: clip opening shot named in the scene's `cinematicApproach`
  M6  shake by source: handheld/shaky/jitter in each text that can reach a model
  M7  fast moves on emotional peaks: `evaluate_type_avoid_rules_qa` fast-move violations
  M8  direction fields: scenes with goal and pattern both null, job vs saved doc
  M9  Pass B failure: scenes with a null `cinematicApproach`

Usage:
    python scripts/audit_direction_shots.py --env-file sandbox/.env
    python scripts/audit_direction_shots.py --env-file sandbox/.env --days 30 --csv shots.csv
    python scripts/audit_direction_shots.py --project-id <PID>
"""

import argparse
import asyncio
import csv
import re
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.direction_analysis_qa import evaluate_type_avoid_rules_qa
from app.core.final_shot import resolve_final_shot
from app.core.shot_camera import select_shot_and_camera
from app.core.shot_prose import all_shots

JOB_TYPE = "story_adaptation"

FIELDS = ["project_id", "status", "created_at", "project_type", "promptStamps", "story_adaptation_result"]

# Texts that can reach a model. The video prompt's `Avoid:` line is removed first: it names
# "camera shake" on purpose and is not an instruction to shake.
SHAKE_RE = re.compile(r"handheld|hand-held|shaky|camera\s+shake|jitter|핸드헬드|흔들", re.IGNORECASE)
_AVOID_LINE_RE = re.compile(r"\bAvoid:.*", re.IGNORECASE | re.DOTALL)

# The six sources the spec asks to be told apart.
SHAKE_SOURCES = (
    "directionStyleMood",
    "cinematicApproach",
    "scene.movement",
    "da.styleMood",
    "da.cameraMove",
    "da.cameraTechnique",
    "video_prompt",
)


def is_placeholder(clip: dict) -> bool:
    """Pass A's stored pair on a clip nobody declared a shot for (`story_adaptation_generation`)."""
    return (
        clip.get("shotType") == "medium"
        and clip.get("cameraMovement") == "static"
        and not clip.get("clipSplit")
    )


def shake_sources(scene: dict, clip: dict | None, storyboard_clip: dict | None) -> list[str]:
    """Which instruction sources mention shake for this clip (M6)."""
    da = (storyboard_clip or {}).get("directionAnalysis") or {}
    video_prompt = _AVOID_LINE_RE.sub("", str((storyboard_clip or {}).get("videoPrompt") or ""))
    candidates = {
        "directionStyleMood": scene.get("directionStyleMood"),
        "cinematicApproach": scene.get("cinematicApproach"),
        "scene.movement": scene.get("movement"),
        "da.styleMood": da.get("styleMood"),
        "da.cameraMove": da.get("cameraMove"),
        "da.cameraTechnique": da.get("cameraTechnique"),
        "video_prompt": video_prompt,
    }
    return [name for name, text in candidates.items() if text and SHAKE_RE.search(str(text))]


def approach_agrees(opening_shot: str | None, cinematic_approach: str | None) -> bool | None:
    """M5: does the approach text name the clip's opening shot? None when either side is silent."""
    if not opening_shot or not (cinematic_approach or "").strip():
        return None
    return opening_shot in all_shots(cinematic_approach)


def uniform_scenes(openings_by_scene: dict[str, list[str | None]]) -> tuple[int, int]:
    """M3: (uniform, eligible). Eligible = a multi-clip scene where every clip has an opening shot."""
    eligible = uniform = 0
    for openings in openings_by_scene.values():
        if len(openings) < 2 or any(o is None for o in openings):
            continue
        eligible += 1
        if len(set(openings)) == 1:
            uniform += 1
    return uniform, eligible


def goal_and_pattern_null(scene: dict) -> bool:
    return not scene.get("directionGoal") and not scene.get("directionPatternId")


def prompt_stamp_versions(job: dict) -> list[str]:
    stamps = job.get("promptStamps")
    if not isinstance(stamps, list):
        return ["(none)"]
    found = [s.split("@", 1)[1] for s in stamps if isinstance(s, str) and s.startswith("story_adaptation@")]
    return found or ["(none)"]


def _ts(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if hasattr(value, "timestamp"):
        return datetime.fromtimestamp(value.timestamp(), tz=UTC)
    return None


async def _fetch_jobs(project_id: str | None, since: datetime, limit: int) -> list[dict]:
    from app.services.firestore import get_job_queue_service

    service = get_job_queue_service()
    query = (
        service.db.collection(service.COLLECTION)
        .where("type", "==", JOB_TYPE)
        .where("status", "==", "completed")
    )
    if project_id:
        query = query.where("project_id", "==", project_id)
    jobs = []
    for doc in await query.select(FIELDS).get():
        data = doc.to_dict() or {}
        data["id"] = doc.id
        data["created_at"] = _ts(data.get("created_at"))
        if data["created_at"] and data["created_at"] < since:
            continue
        jobs.append(data)
    jobs.sort(key=lambda j: j["created_at"] or datetime.min.replace(tzinfo=UTC), reverse=True)
    return jobs[:limit]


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


def _join(adapted_clip: dict, scene_index: int, clip_index: int, by_uid: dict, by_pos: dict) -> dict | None:
    uid = adapted_clip.get("clipUid")
    if uid and uid in by_uid:
        return by_uid[uid]
    return by_pos.get((scene_index, clip_index))


class Tally:
    def __init__(self) -> None:
        self.m1_total: Counter = Counter()
        self.m1_placeholder: Counter = Counter()
        self.m2_total = 0
        self.m2_by_source: Counter = Counter()
        self.m3_uniform = 0
        self.m3_eligible = 0
        self.m4_total = 0
        self.m4_followed = 0
        self.m5_agree = 0
        self.m5_total = 0
        self.m6: Counter = Counter()
        self.m6_clips = 0
        self.m7 = 0
        self.m7_checked = 0
        self.m8_scenes = 0
        self.m8_null = 0
        self.m8_null_projects: set[str] = set()
        self.m9_scenes = 0
        self.m9_null = 0
        self.rows: list[dict] = []


def _audit_project(project_id: str, job: dict, parts, storyboard_by_part, tally: Tally) -> None:
    from app.config import get_settings

    # M4 compares against the hint the storyboard saw, so use the shot-plan flag of the env being read.
    honor_plan = get_settings().story_adaptation_shot_plan_enabled
    versions = prompt_stamp_versions(job)
    version = versions[0]
    for part_index, scenes in parts:
        sb_clips = storyboard_by_part.get(part_index, [])
        by_uid = {c["clipUid"]: c for c in sb_clips if c.get("clipUid")}
        by_pos = {(c.get("__scene_index"), c.get("__clip_index")): c for c in sb_clips}
        docs_for_qa: list[dict] = []
        for scene_index, scene in enumerate(scenes):
            tally.m8_scenes += 1
            if goal_and_pattern_null(scene):
                tally.m8_null += 1
                tally.m8_null_projects.add(project_id)
            tally.m9_scenes += 1
            if not (scene.get("cinematicApproach") or "").strip():
                tally.m9_null += 1

            clips = [c for c in scene.get("clips") or [] if isinstance(c, dict)]
            openings: list[str | None] = []
            for clip_index, clip in enumerate(clips):
                tally.m1_total[version] += 1
                if is_placeholder(clip):
                    tally.m1_placeholder[version] += 1

                sb = _join(clip, scene_index, int(clip.get("clipIndex", clip_index)), by_uid, by_pos)
                da = (sb or {}).get("directionAnalysis") or {}
                if sb:
                    tally.m6_clips += 1
                    for source in shake_sources(scene, clip, sb):
                        tally.m6[source] += 1
                if not da:
                    openings.append(None)
                    continue

                docs_for_qa.append({**da, "directionType": da.get("directionType") or scene.get("directionType"),
                                    "sceneTier": scene.get("sceneTier")})
                final = resolve_final_shot(
                    da, sb.get("videoPromptA") or sb.get("videoPrompt"),
                    sb.get("imagePrompt"), sb.get("imagePromptEnd"),
                )
                tally.m2_total += 1
                if final["openingShot"]:
                    tally.m2_by_source[final["framingSource"]] += 1
                else:
                    tally.m2_by_source["not_decided"] += 1
                openings.append(final["openingShot"])

                agree = approach_agrees(final["openingShot"], scene.get("cinematicApproach"))
                if agree is not None:
                    tally.m5_total += 1
                    tally.m5_agree += int(agree)

                if final["framingSource"] == "start_frame":
                    hint_shot, _ = select_shot_and_camera(
                        clip, scene, clip_index, len(clips), honor_plan=honor_plan
                    )
                    tally.m4_total += 1
                    tally.m4_followed += int(hint_shot == final["openingShot"])

                tally.rows.append({
                    "project_id": project_id, "part": part_index, "scene": scene_index, "clip": clip_index,
                    "version": version, "opening": final["openingShot"], "closing": final["closingShot"],
                    "move": final["primaryMove"], "framing_source": final["framingSource"],
                })

            uniform, eligible = uniform_scenes({str(scene_index): openings})
            tally.m3_uniform += uniform
            tally.m3_eligible += eligible

        if docs_for_qa:
            item = evaluate_type_avoid_rules_qa(docs_for_qa)
            tally.m7_checked += item.metrics.get("checked", 0)
            tally.m7 += sum(1 for v in item.metrics.get("violations", []) if "fast" in str(v.get("rule")))


def _pct(n: int, d: int) -> str:
    return f"{n}/{d} ({n / d:.1%})" if d else "0/0 (n/a)"


def _report(tally: Tally, project_count: int, job_count: int) -> None:
    print(f"\n=== Direction shots baseline (#969): {job_count} jobs, {project_count} projects ===")
    print("\nM1 placeholder share (medium+static, not split), by story_adaptation prompt version")
    for version in sorted(tally.m1_total):
        print(f"  {version}: {_pct(tally.m1_placeholder[version], tally.m1_total[version])}")
    print(f"\nM2 final-shot coverage over {tally.m2_total} DA-completed clips")
    for source, count in tally.m2_by_source.most_common():
        print(f"  {source}: {_pct(count, tally.m2_total)}")
    print(f"\nM3 uniform multi-clip scenes: {_pct(tally.m3_uniform, tally.m3_eligible)}")
    print(f"M4 hint followed (start-frame clips): {_pct(tally.m4_followed, tally.m4_total)}")
    print(f"M5 approach agreement: {_pct(tally.m5_agree, tally.m5_total)}")
    print(f"\nM6 shake mentions by source, over {tally.m6_clips} joined clips")
    for source in SHAKE_SOURCES:
        print(f"  {source}: {tally.m6[source]}")
    print(f"\nM7 fast moves on emotional core clips: {tally.m7} over {tally.m7_checked} checked clips")
    print(f"M8 scenes with goal and pattern both null: {_pct(tally.m8_null, tally.m8_scenes)}")
    if tally.m8_null_projects:
        print(f"  projects: {', '.join(sorted(tally.m8_null_projects)[:10])}")
    print(f"M9 scenes with null cinematicApproach: {_pct(tally.m9_null, tally.m9_scenes)}")


async def audit(days: int, limit: int, project_id: str | None, csv_path: str | None) -> None:
    since = datetime.now(UTC) - timedelta(days=days)
    jobs = await _fetch_jobs(project_id, since, limit)
    print(f"{len(jobs)} completed {JOB_TYPE} jobs since {since:%Y-%m-%d}")

    tally = Tally()
    newest_by_project: dict[str, dict] = {}
    for job in jobs:  # newest first: one job per project, the one whose docs are saved
        newest_by_project.setdefault(job.get("project_id"), job)

    by_project = defaultdict(list)
    for pid, job in newest_by_project.items():
        if not pid:
            continue
        parts = await _fetch_parts(pid)
        storyboard_by_part = {index: await _fetch_storyboard_clips(pid, index) for index, _ in parts}
        _audit_project(pid, job, parts, storyboard_by_part, tally)
        by_project[pid] = job

    _report(tally, len(by_project), len(jobs))
    if csv_path:
        with open(csv_path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(tally.rows[0]) if tally.rows else ["project_id"])
            writer.writeheader()
            writer.writerows(tally.rows)
        print(f"\nWrote {len(tally.rows)} rows to {csv_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit Direction Analysis shot defects (read-only, #969).")
    parser.add_argument("--days", type=int, default=60, help="Look-back window in days (default: 60)")
    parser.add_argument("--limit", type=int, default=300, help="Max newest jobs to read (default: 300)")
    parser.add_argument("--project-id", default=None, help="Limit to a single project (default: all)")
    parser.add_argument("--csv", dest="csv_path", default=None, help="Also write one row per clip to this CSV")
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

    print(f"Reading Firestore project: {get_settings().firebase_project_id}")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    asyncio.run(audit(args.days, args.limit, args.project_id, args.csv_path))


if __name__ == "__main__":
    main()
