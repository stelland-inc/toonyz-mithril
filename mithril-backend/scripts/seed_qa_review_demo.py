"""Seed demo judge verdicts so the QA Review Queue (#682) has something to show.

The review UI reads flagged (`fail` / `needs_human_review`) verdicts live out of
`job_queue/{job_id}/eval_scores/judge_{gate}` via a collection-group snapshot
(`subscribeToFlaggedJudgeVerdicts`). Every judge gate ships default-OFF
(`judge_gate{2,3,4,7,10}_enabled = False`), so on a fresh deploy that query
returns nothing and the queue renders empty -- which makes the feature
impossible to demo even though it works.

This writes one realistic verdict per gate onto real completed jobs of a real
project, through the same `JobQueueService.write_judge_verdict` the judges
themselves call. Everything downstream of the write is the production path: real
Firestore docs, real onSnapshot, real `/api/qa-review/submit` decision write into
`human_review/{gate}`. Only the verdict's *origin* is synthetic -- say so when
demoing. This proves the review surface works; it does not prove the judges found
anything.

The four verdicts are deliberately not all the same, so the walkthrough covers
every UI state the detail view can render:

  Gate 7  -> fail               , Gate7JudgeDetails  (style score + identity block)
  Gate 4  -> needs_human_review , Gate4JudgeDetails  (dual-model disagreement)
  Gate 10 -> fail               , Gate10JudgeDetails (camera/duration block)
  Gate 3  -> needs_human_review , no typed details   (raw JSON fallback branch)

Each gate is attached to a completed job of its natural type when the project has
one (Gate 7 -> prop_design_sheet, Gate 4 -> story_adaptation, Gate 10 -> video,
Gate 3 -> character_labeling). Missing types fall back to any completed job of
the project: the queue and detail view render identically either way, only the
`job_type` grouping in `/monitoring/judge-report` is affected.

PREREQUISITE -- the queue also needs a Firestore composite index on the
`eval_scores` COLLECTION GROUP (`gate` ASC, `verdict` ASC). It is not in the repo
(no firestore.indexes.json; indexes here are console-managed). Without it the
subscription fails `failed-precondition` and the queue stays empty no matter what
this script writes. Run the script first, open the queue, and the browser console
error carries a console link that creates the exact index.

Runnable from any working directory -- it loads `mithril-backend/.env` by
absolute path (see the note above the dotenv import).

Usage:
    python mithril-backend/scripts/seed_qa_review_demo.py
    python mithril-backend/scripts/seed_qa_review_demo.py --project <id>
    python mithril-backend/scripts/seed_qa_review_demo.py --dry-run
    python mithril-backend/scripts/seed_qa_review_demo.py --clear   # remove seeded docs

Seeded docs carry `"seeded": True` and are the only ones `--clear` deletes, so a
cleanup can never touch a verdict a real judge wrote.
"""

import argparse
import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

# `config.py` declares `env_file=".env"`, which pydantic-settings resolves
# against the CURRENT WORKING DIRECTORY -- so running this from the repo root
# instead of `mithril-backend/` silently loads no settings at all,
# `firebase_service_account_json` comes back empty, and `get_db()` falls through
# to default credentials with `_CLOUD_SDK_MISSING_CREDENTIALS`. Load the backend
# .env by absolute path first: these land in os.environ, which pydantic-settings
# reads at higher precedence than env_file, so the settings are correct from any
# cwd. Must happen before importing anything that touches `get_settings()`.
from dotenv import load_dotenv  # noqa: E402

load_dotenv(REPO_ROOT / ".env")

from app.services.firestore import get_job_queue_service  # noqa: E402

DEFAULT_PROJECT = "xyxjrv88ihgIByC960OW"

# Gate -> the job type whose handler actually runs that judge. See
# `workers/handlers/{prop_design,story_adaptation,webnovel_trailer,character_labeling}_judge.py`.
GATE_JOB_TYPES: dict[str, str] = {
    "gate7_prop_style_identity": "prop_design_sheet",
    "gate4_story_adaptation_break": "story_adaptation",
    "gate10_webnovel_trailer_camera": "video",
    "gate3_character_labeling_role": "character_labeling",
}


def _verdict_docs(now: datetime) -> dict[str, dict]:
    """One verdict per gate. Shapes mirror each judge's real `details` payload."""
    return {
        # Gate 7: style scorer fails, identity holds -> the "is this a style
        # problem or an identity problem" call a human has to make.
        "gate7_prop_style_identity": {
            "gate": "gate7_prop_style_identity",
            "sampled": True,
            "verdict": "fail",
            "reason": (
                "Style drift on the prop sheet: rendering reads semi-realistic against the "
                "project's flat-cel reference. Identity is intact (0.81 vs 0.70 threshold), "
                "so this is a restyle, not a re-cast."
            ),
            "model": "gemini-2.5-pro",
            "details": {
                "prop_category": "weapon",
                "style_score": 0.58,
                "style_pass": False,
                "style_drift": "semi-realistic shading and specular highlights vs flat-cel reference",
                "style_retry_count": 1,
                "style_attempt": 2,
                "style_retry_fired": True,
                "style_attempts": [
                    {"attempt": 1, "score": 0.44, "pass": False},
                    {"attempt": 2, "score": 0.58, "pass": False},
                ],
                "identity_score": 0.81,
                "identity_threshold": 0.70,
                "identity_breakdown": {"face": 0.81, "silhouette": 0.77},
            },
            "evaluated_at": (now - timedelta(minutes=12)).isoformat(),
            "seeded": True,
        },
        # Gate 4: the two models disagree -> exactly the case #684 says goes to a
        # human. Model A passes, model B fails on the same question.
        "gate4_story_adaptation_break": {
            "gate": "gate4_story_adaptation_break",
            "sampled": True,
            "verdict": "needs_human_review",
            "reason": (
                "Dual-model disagreement on scene-break placement. Model A reads the break at "
                "scene 4 as intentional; model B reads it as an elided beat. Escalating."
            ),
            "model": "gemini-2.5-pro + claude-opus-4",
            "details": {
                "model_a": {
                    "model": "gemini-2.5-pro",
                    "verdict": "pass",
                    "reason": "Breaks land on location changes; the scene-4 cut reads as deliberate.",
                    "answers": [
                        {
                            "question": "Does every scene break correspond to a real narrative shift?",
                            "verdict": "pass",
                            "scene_indexes": [1, 2, 3, 4, 5],
                            "reason": "Each break coincides with a location or POV change.",
                        },
                        {
                            "question": "Is any beat from the source dropped at a break?",
                            "verdict": "pass",
                            "scene_indexes": [4],
                            "reason": "The confrontation is summarized but present.",
                        },
                    ],
                    "usage": {"input_tokens": 8421, "output_tokens": 612},
                },
                "model_b": {
                    "model": "claude-opus-4",
                    "verdict": "fail",
                    "reason": "Scene 4 drops the confrontation's turning beat entirely.",
                    "answers": [
                        {
                            "question": "Does every scene break correspond to a real narrative shift?",
                            "verdict": "pass",
                            "scene_indexes": [1, 2, 3, 5],
                            "reason": "Breaks are well placed apart from scene 4.",
                        },
                        {
                            "question": "Is any beat from the source dropped at a break?",
                            "verdict": "fail",
                            "scene_indexes": [4],
                            "reason": (
                                "The moment the protagonist concedes is cut; scene 5 opens on an "
                                "outcome the audience never saw earned."
                            ),
                        },
                    ],
                    "usage": {"input_tokens": 8393, "output_tokens": 704},
                },
                "disagreement_questions": ["Is any beat from the source dropped at a break?"],
            },
            "evaluated_at": (now - timedelta(minutes=27)).isoformat(),
            "seeded": True,
        },
        # Gate 10: instructed camera technique absent from the rendered clip.
        "gate10_webnovel_trailer_camera": {
            "gate": "gate10_webnovel_trailer_camera",
            "sampled": True,
            "verdict": "fail",
            "reason": (
                "Frame sampling shows a static frame across the clip; the instructed slow "
                "push-in never occurs. Delivered clip also runs 1.4s short of the request."
            ),
            "model": "gemini-2.5-pro",
            "details": {
                "instructed_technique": "slow push-in",
                "camera_checked": True,
                "actual_duration": 6.6,
                "requested_duration": 8,
            },
            "evaluated_at": (now - timedelta(minutes=41)).isoformat(),
            "seeded": True,
        },
        # Gate 3: no typed details interface -> exercises the raw-JSON fallback
        # branch in QaReviewItemDetail.
        "gate3_character_labeling_role": {
            "gate": "gate3_character_labeling_role",
            "sampled": True,
            "verdict": "needs_human_review",
            "reason": (
                "Role classification is ambiguous: the character is labeled 'supporting' but "
                "carries the POV in 3 of 5 scenes. Could be a mislabel or an intentional "
                "ensemble structure."
            ),
            "model": "gemini-2.5-flash",
            "details": {
                "character_name": "Seo-yeon",
                "assigned_role": "supporting",
                "suggested_role": "protagonist",
                "pov_scene_count": 3,
                "total_scene_count": 5,
                "confidence": 0.52,
            },
            "evaluated_at": (now - timedelta(hours=2)).isoformat(),
            "seeded": True,
        },
    }


async def _completed_jobs(service, project_id: str, scan_limit: int) -> list[tuple[str, str]]:
    """Return [(job_id, job_type)] for the project's completed jobs.

    Equality-only filters on purpose (no `order_by`): Firestore serves those off
    single-field indexes, so this needs no composite index of its own. The cost
    is unordered results -- a busy project's rarer job types (story_adaptation,
    character_labeling) can sit past a low `scan_limit`, which is why the limit
    is generous and tunable rather than fixed.
    """
    query = (
        service.db.collection(service.COLLECTION)
        .where("project_id", "==", project_id)
        .where("status", "==", "completed")
        .limit(scan_limit)
    )
    docs = await query.get()
    jobs = []
    for doc in docs:
        data = doc.to_dict() or {}
        jobs.append((doc.id, data.get("type") or "unknown"))
    return jobs


def _assign(jobs: list[tuple[str, str]], gates: list[str]) -> dict[str, str]:
    """Map each gate to a job id, preferring a job of the gate's natural type.

    Each job is used at most once so the queue shows four distinct rows rather
    than four verdicts stacked on one job.
    """
    taken: set[str] = set()
    assignment: dict[str, str] = {}

    for gate in gates:
        want = GATE_JOB_TYPES[gate]
        match = next((jid for jid, jtype in jobs if jtype == want and jid not in taken), None)
        if match:
            assignment[gate] = match
            taken.add(match)

    # Fallback pass: gates with no natural-type job get any unused completed job.
    for gate in gates:
        if gate in assignment:
            continue
        match = next((jid for jid, _ in jobs if jid not in taken), None)
        if match:
            assignment[gate] = match
            taken.add(match)

    return assignment


async def seed(project_id: str, dry_run: bool, scan_limit: int) -> int:
    service = get_job_queue_service()
    jobs = await _completed_jobs(service, project_id, scan_limit)

    if not jobs:
        print(f"No completed jobs found for project {project_id}. Nothing to seed.")
        print("Pick a project that has finished at least one job, or pass --project <id>.")
        return 1

    type_counts: dict[str, int] = {}
    for _, jtype in jobs:
        type_counts[jtype] = type_counts.get(jtype, 0) + 1
    print(f"Project {project_id}: {len(jobs)} completed jobs")
    for jtype, count in sorted(type_counts.items(), key=lambda kv: -kv[1]):
        print(f"  {jtype:<24} {count}")
    print()

    docs = _verdict_docs(datetime.now(tz=timezone.utc))
    assignment = _assign(jobs, list(docs))
    job_types = dict(jobs)

    for gate, doc in docs.items():
        job_id = assignment.get(gate)
        if not job_id:
            print(f"  SKIP {gate}: ran out of distinct completed jobs")
            continue

        actual = job_types.get(job_id, "unknown")
        want = GATE_JOB_TYPES[gate]
        note = "" if actual == want else f"  (fallback: wanted {want}, got {actual})"
        print(f"  {gate}")
        print(f"    -> job {job_id} [{actual}] verdict={doc['verdict']}{note}")

        if not dry_run:
            await service.write_judge_verdict(job_id, gate, doc)

    print()
    if dry_run:
        print("Dry run -- nothing written. Drop --dry-run to seed.")
    else:
        print(f"Seeded {len(assignment)} verdicts.")
        print("Open /mithril/admin -> QA Review Queue.")
        print(
            "If the queue is empty, check the browser console for a failed-precondition "
            "error: the eval_scores collection-group index (gate ASC, verdict ASC) is "
            "missing and the error carries a link that creates it."
        )
    return 0


async def clear(project_id: str, dry_run: bool, scan_limit: int) -> int:
    """Delete only docs this script wrote (`seeded: True`). Real verdicts are untouched."""
    service = get_job_queue_service()
    jobs = await _completed_jobs(service, project_id, scan_limit)
    removed = 0

    for job_id, _ in jobs:
        job_ref = service.db.collection(service.COLLECTION).document(job_id)
        eval_docs = await job_ref.collection("eval_scores").get()
        for eval_doc in eval_docs:
            if not eval_doc.id.startswith("judge_"):
                continue
            data = eval_doc.to_dict() or {}
            if data.get("seeded") is not True:
                continue
            print(f"  delete job {job_id} / {eval_doc.id}")
            if not dry_run:
                await eval_doc.reference.delete()
            removed += 1

    print()
    print(f"{'Would remove' if dry_run else 'Removed'} {removed} seeded verdicts.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--project", default=DEFAULT_PROJECT, help="Project id to seed against")
    parser.add_argument("--dry-run", action="store_true", help="Print the plan, write nothing")
    parser.add_argument("--clear", action="store_true", help="Delete previously seeded verdicts")
    parser.add_argument(
        "--scan-limit",
        type=int,
        default=3000,
        help="How many completed jobs to scan when matching gates to job types",
    )
    args = parser.parse_args()

    if args.clear:
        return asyncio.run(clear(args.project, args.dry_run, args.scan_limit))
    return asyncio.run(seed(args.project, args.dry_run, args.scan_limit))


if __name__ == "__main__":
    raise SystemExit(main())
