#!/usr/bin/env python
"""
Read-only audit: baseline for the common prompt rules (#977, spec §5.1).

Reads completed `story_adaptation` jobs from job_queue, then per project the saved Story
Adaptation part docs, the per-part storyboard clips and the Direction Analysis jobs. Writes
nothing. Prints counts, project IDs and matched terms only, never novel text.

Measures:
  M1  age and filler words in Storyboard image prompts (DA linter lists and matching)
  M2  DA linter violation rate, from each DA job's `qa_report`
  M3  bare `C_` IDs in model-facing DA fields, and the `character_name_leak` QA verdict
  M4  Stage 4 dialogue: lines found verbatim in the original text; IDs or speaker prefixes
      in dialogue / narration / *En
  M5  Stage 4 `focusCharacter` values that are not a `C_` ID
  M6  vague references in Storyboard image prompts

Run on `text-to-video` projects only (the measured type for #977). Run it before the gate goes
ON and again after; compare the two outputs.

Usage:
    python scripts/audit_common_rules.py --env-file sandbox/.env
    python scripts/audit_common_rules.py --env-file sandbox/.env --days 30 --project-id <PID>
"""

import argparse
import asyncio
import re
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.direction_analysis_qa import evaluate_age_blind_qa, evaluate_antislop_qa
from app.core.original_dialogue import find_glossary_ids

JOB_TYPE = "story_adaptation"
DA_JOB_TYPE = "direction_analysis"
MEASURED_PROJECT_TYPES = {"text-to-video"}

FIELDS = ["project_id", "status", "created_at", "project_type", "promptStamps"]
DA_FIELDS = ["project_id", "status", "created_at", "qa_report"]

IMAGE_PROMPT_FIELDS = (
    "imagePrompt", "imagePromptA", "imagePromptB", "imagePromptC", "imagePromptD",
    "imagePromptEnd", "backgroundPrompt",
)
# Model-facing DA fields (clip doc keys, camelCase) where a bare ID must not appear.
# `{C_ID}` placeholders are the roster format and are fine.
DA_MODEL_FACING = (
    "narrativeAction", "staticDescription",
    "dynamicDescriptionA", "dynamicDescriptionB", "dynamicDescriptionC", "dynamicDescriptionD",
    "videoPrompt", "videoPromptA", "videoPromptB", "videoPromptC", "videoPromptD",
)
DIALOGUE_FIELDS = ("dialogue", "dialogueEn", "narration", "narrationEn")

_CHARACTER_ID = r"C_[A-Z0-9]+(?:_[A-Z0-9]+)*"
_BARE_CHARACTER_ID = re.compile(rf"(?<![{{\w]){_CHARACTER_ID}(?!\}})")
# "수완: 안녕", "C_X: hi", "[수완] 안녕" at the start of a line.
_SPEAKER_PREFIX = re.compile(r"^\s*(?:\[[^\]\n]{1,30}\]|[^\s:：“\"'‘]{1,30})\s*[:：]\s*\S")
_NON_WORD = re.compile(r"[^\w]", re.UNICODE)

# What the Storyboard prompt calls a vague reference, plus the Korean forms from the issue.
VAGUE_EN = ("two people", "two characters", "the baby", "a man", "a woman", "the man", "the woman",
            "a boy", "a girl", "someone")
VAGUE_KO = ("그 남자", "그 여자", "두 사람", "한 남자", "한 여자", "어떤 사람")
_VAGUE_EN_RE = [(t, re.compile(rf"\b{re.escape(t)}\b", re.IGNORECASE)) for t in VAGUE_EN]


def vague_terms(text: str) -> list[str]:
    """Vague references in `text`, one entry per occurrence of each term (M6)."""
    found: list[str] = []
    for term, pattern in _VAGUE_EN_RE:
        found += [term] * len(pattern.findall(text))
    for term in VAGUE_KO:
        found += [term] * text.count(term)
    return found


def lint_terms(text: str) -> list[tuple[str, str]]:
    """(linter, term) pairs the DA age-blind / antislop linters flag in `text` (M1)."""
    probe = [{"style_mood": text}]
    pairs: list[tuple[str, str]] = []
    for name, check in (("age", evaluate_age_blind_qa), ("filler", evaluate_antislop_qa)):
        pairs += [(name, v["term"]) for v in check(probe).metrics["violations"]]
    return pairs


def bare_character_ids(text: str) -> list[str]:
    """Bare `C_` IDs outside `{…}` placeholders (M3)."""
    return _BARE_CHARACTER_ID.findall(text or "")


def dialogue_leaks(clip: dict) -> list[str]:
    """Field names whose text holds a glossary ID or a speaker prefix (M4)."""
    leaking = []
    for field in DIALOGUE_FIELDS:
        text = str(clip.get(field) or "")
        if text and (find_glossary_ids(text) or _SPEAKER_PREFIX.match(text)):
            leaking.append(field)
    return leaking


def squash(text: str) -> str:
    """Text without quotes, punctuation or spacing, for verbatim comparison."""
    return _NON_WORD.sub("", text)


def is_verbatim(line: str, original_squashed: str) -> bool:
    """Whether `line` appears in the original text, ignoring quotes, punctuation and spacing (M4)."""
    squashed = squash(line)
    return bool(squashed) and squashed in original_squashed


def is_character_id(value: str) -> bool:
    return bool(re.fullmatch(_CHARACTER_ID, (value or "").strip()))


def _ts(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if hasattr(value, "timestamp"):
        return datetime.fromtimestamp(value.timestamp(), tz=UTC)
    return None


async def _fetch_jobs(
    job_type: str, fields: list[str], project_id: str | None, since: datetime, limit: int
) -> list[dict]:
    from app.services.firestore import get_job_queue_service

    service = get_job_queue_service()
    query = (
        service.db.collection(service.COLLECTION)
        .where("type", "==", job_type)
        .where("status", "==", "completed")
    )
    if project_id:
        query = query.where("project_id", "==", project_id)
    jobs = []
    for doc in await query.select(fields).get():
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


def _newest_per_project(jobs: list[dict]) -> dict[str, dict]:
    """Jobs arrive newest first; keep the one whose docs are the saved ones."""
    newest: dict[str, dict] = {}
    for job in jobs:
        if job.get("project_id"):
            newest.setdefault(job["project_id"], job)
    return newest


class Tally:
    def __init__(self) -> None:
        self.m1_clips = 0
        self.m1_hits: Counter = Counter()  # "linter:term" -> count
        self.m1_clips_with_hit = 0
        self.m2_jobs = 0
        self.m2_failed: Counter = Counter()  # linter -> DA jobs with a violation
        self.m2_violations: Counter = Counter()
        self.m3_clips = 0
        self.m3_ids: Counter = Counter()  # field -> bare IDs
        self.m3_clips_with_id = 0
        self.m3_name_leak_jobs = 0
        self.m3_name_leak_failed = 0
        self.m4_clips = 0
        self.m4_lines = 0
        self.m4_verbatim = 0
        self.m4_leaks: Counter = Counter()  # field -> clips
        self.m4_no_original: set[str] = set()
        self.m5_clips = 0
        self.m5_not_id = 0
        self.m5_projects: set[str] = set()
        self.m6_clips = 0
        self.m6_hits: Counter = Counter()
        self.m6_clips_with_hit = 0


def _audit_storyboard_clip(clip: dict, tally: Tally) -> None:
    text = " ".join(str(clip.get(f) or "") for f in IMAGE_PROMPT_FIELDS)
    tally.m1_clips += 1
    tally.m6_clips += 1
    hits = lint_terms(text)
    tally.m1_hits.update(f"{linter}:{term}" for linter, term in hits)
    tally.m1_clips_with_hit += bool(hits)
    vague = vague_terms(text)
    tally.m6_hits.update(vague)
    tally.m6_clips_with_hit += bool(vague)

    da = clip.get("directionAnalysis") or {}
    if da:
        tally.m3_clips += 1
        found = False
        for field in DA_MODEL_FACING:
            source = da if field in da else clip
            ids = bare_character_ids(str(source.get(field) or ""))
            if ids:
                tally.m3_ids[field] += len(ids)
                found = True
        tally.m3_clips_with_id += found

    if any(clip.get(f) for f in DIALOGUE_FIELDS):
        tally.m4_clips += 1
    tally.m4_leaks.update(dialogue_leaks(clip))


def _audit_stage4_clip(clip: dict, project_id: str, original_squashed: str, tally: Tally) -> None:
    tally.m5_clips += 1
    focus = clip.get("focusCharacter")
    if focus and not is_character_id(str(focus)):
        tally.m5_not_id += 1
        tally.m5_projects.add(project_id)
    if not original_squashed:
        tally.m4_no_original.add(project_id)
        return
    line = str(clip.get("dialogue") or "").strip()
    if line:
        tally.m4_lines += 1
        tally.m4_verbatim += is_verbatim(line, original_squashed)


def _audit_da_job(job: dict, tally: Tally) -> None:
    report = job.get("qa_report")
    if not isinstance(report, dict):
        return
    tally.m2_jobs += 1
    for item in report.get("items", []):
        name = item.get("item")
        if name in ("age_blind_linter", "antislop_linter"):
            count = (item.get("metrics") or {}).get("violation_count", 0)
            tally.m2_violations[name] += count
            tally.m2_failed[name] += bool(count)
        elif name == "character_name_leak":
            tally.m3_name_leak_jobs += 1
            tally.m3_name_leak_failed += item.get("status") == "fail"


def _pct(n: int, d: int) -> str:
    return f"{n}/{d} ({n / d:.1%})" if d else "0/0 (n/a)"


def _top(counter: Counter, n: int = 10) -> str:
    return ", ".join(f"{k}×{v}" for k, v in counter.most_common(n)) or "none"


def _report(tally: Tally, project_ids: list[str], job_count: int) -> None:
    print(f"\n=== Common rules baseline (#977): {job_count} jobs, {len(project_ids)} projects ===")
    print(f"projects: {', '.join(sorted(project_ids)[:20])}")
    print(f"\nM1 age/filler words in image prompts: {_pct(tally.m1_clips_with_hit, tally.m1_clips)} clips")
    print(f"  terms: {_top(tally.m1_hits)}")
    print(f"\nM2 DA linter violations over {tally.m2_jobs} DA jobs with a qa_report")
    for name in ("age_blind_linter", "antislop_linter"):
        print(f"  {name}: {_pct(tally.m2_failed[name], tally.m2_jobs)} jobs, {tally.m2_violations[name]} violations")
    print(f"\nM3 bare C_ IDs in DA model-facing fields: {_pct(tally.m3_clips_with_id, tally.m3_clips)} clips")
    print(f"  by field: {_top(tally.m3_ids)}")
    print(f"  character_name_leak failed: {_pct(tally.m3_name_leak_failed, tally.m3_name_leak_jobs)} DA jobs")
    print(f"\nM4 Stage 4 dialogue verbatim in original: {_pct(tally.m4_verbatim, tally.m4_lines)} lines")
    print(f"  storyboard clips with ID or speaker prefix, by field (of {tally.m4_clips} clips): {_top(tally.m4_leaks)}")
    if tally.m4_no_original:
        print(f"  no original text (verbatim not measured): {', '.join(sorted(tally.m4_no_original)[:10])}")
    print(f"\nM5 focusCharacter not a C_ ID: {_pct(tally.m5_not_id, tally.m5_clips)} Stage 4 clips")
    if tally.m5_projects:
        print(f"  projects: {', '.join(sorted(tally.m5_projects)[:10])}")
    print(f"\nM6 vague references in image prompts: {_pct(tally.m6_clips_with_hit, tally.m6_clips)} clips")
    print(f"  terms: {_top(tally.m6_hits)}")


async def audit(days: int, limit: int, project_id: str | None) -> None:
    from app.workers.handlers.original_dialogue import load_original_text

    since = datetime.now(UTC) - timedelta(days=days)
    jobs = await _fetch_jobs(JOB_TYPE, FIELDS, project_id, since, limit)
    print(f"{len(jobs)} completed {JOB_TYPE} jobs since {since:%Y-%m-%d}")

    newest = _newest_per_project(jobs)
    measured = {
        pid: job for pid, job in newest.items() if job.get("project_type") in MEASURED_PROJECT_TYPES
    }
    print(f"{len(measured)} of {len(newest)} projects are {sorted(MEASURED_PROJECT_TYPES)}")

    da_newest = _newest_per_project(
        await _fetch_jobs(DA_JOB_TYPE, DA_FIELDS, project_id, since, limit * 5)
    )

    tally = Tally()
    for pid in measured:
        original_squashed = squash(await load_original_text(pid, "[AUDIT-977]"))
        for part_index, scenes in await _fetch_parts(pid):
            for scene in scenes:
                for clip in scene.get("clips") or []:
                    if isinstance(clip, dict):
                        _audit_stage4_clip(clip, pid, original_squashed, tally)
            for sb in await _fetch_storyboard_clips(pid, part_index):
                _audit_storyboard_clip(sb, tally)
        if pid in da_newest:
            _audit_da_job(da_newest[pid], tally)

    _report(tally, list(measured), len(jobs))


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit the common prompt rules baseline (read-only, #977).")
    parser.add_argument("--days", type=int, default=60, help="Look-back window in days (default: 60)")
    parser.add_argument("--limit", type=int, default=300, help="Max newest jobs to read (default: 300)")
    parser.add_argument("--project-id", default=None, help="Limit to a single project (default: all)")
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
    asyncio.run(audit(args.days, args.limit, args.project_id))


if __name__ == "__main__":
    main()
