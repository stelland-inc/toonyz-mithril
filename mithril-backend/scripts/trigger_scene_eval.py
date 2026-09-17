"""Manually submit a GPU evaluator job for one scene (#871 caller, interim).

The automatic trigger needs a "every clip of this scene has finished rendering" signal
that does not exist yet (see docs/gpu-eval-chaining-scope.md, item C). This script is
that trigger, operated by hand: it assembles exactly the payload an automatic caller
would, so when the signal does exist the only new part is what calls `build_payload`.

    # see what a scene would submit, without submitting
    python -m scripts.trigger_scene_eval --project <projectId> --scene <sceneUid> --dry-run

    # submit it
    python -m scripts.trigger_scene_eval --project <projectId> --scene <sceneUid>

    # list scenes that look evaluable first
    python -m scripts.trigger_scene_eval --project <projectId> --list

WHY A SCENE AND NOT A CLIP
--------------------------
`identity_continuity.score_continuity` compares CONSECUTIVE clips within one scene. One
video job renders one clip, so a per-clip trigger hands the evaluator a one-element list,
which yields zero comparable pairs and returns `not_applicable` — on every clip, forever,
looking exactly like "no continuity problems found". The unit of submission has to be the
scene or the evaluator can never fire.

FRAMES COME FROM #869, NOT FROM HERE
------------------------------------
Frames were already extracted once by the technical QC gate on the CPU worker and
uploaded to the eval bucket (`get_eval_frame_key`, deterministic in project/job/index).
This script only joins to them by reading each clip's QC verdict. It deliberately does
NOT extract or upload anything: re-decoding a clip that has already been decoded is both
wasted work and a second source of truth for "what frames did we evaluate".

The consequence is a real coupling worth knowing about: QC is SAMPLED
(`VIDEO_TECHNICAL_QC_SAMPLE_RATE`, deterministic per job_id), so a clip QC skipped has no
frames and drops out of the scene. Two clips missing from a three-clip scene leaves one
shot and no pairs. The script reports missing frames per clip rather than quietly
submitting a scene full of holes — run with `VIDEO_TECHNICAL_QC_SAMPLE_RATE=1.0` when
calibrating, per the standing rule not to calibrate off a sampled subset.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from typing import Any

QC_GATE = "video_technical_qc"
DEFAULT_EVALUATOR = "identity"


async def _qc_frames(service: Any, job_id: str) -> list[str]:
    """Frame URLs from one job's technical QC verdict, oldest-first by index.

    Returns [] when QC never ran on this job (sampled out, gate off, or the job predates
    #869) -- an empty list is "no frames recorded", never "no frames exist".
    """
    doc = await service._job_ref(job_id).collection("eval_scores").document(
        f"judge_{QC_GATE}"
    ).get()
    if not doc.exists:
        return []
    details = (doc.to_dict() or {}).get("details") or {}
    frames = details.get("frames") or []
    urls = []
    for frame in frames:
        url = frame.get("url") if isinstance(frame, dict) else None
        if url:
            urls.append(url)
    return urls


def _pick_frame(urls: list[str]) -> str | None:
    """One frame per clip, for the identity evaluator's `{clip_uid: image_url}` payload.

    The middle sample, not the first: frame 0 sits at the clip's opening, where a
    transition, a fade-in or the tail of the previous shot's motion is most likely to be
    on screen. A mid-clip frame is the most representative single still of what the shot
    actually shows.

    #876's VLM wants the whole list rather than one frame, which is why the payload shape
    will widen to `{clip_uid: [url, ...]}` when that evaluator lands (scope item A).
    """
    if not urls:
        return None
    return urls[len(urls) // 2]


async def _video_jobs_by_clip(service: Any, project_id: str) -> dict[str, Any]:
    """Map clipUid -> the most recent completed VIDEO job that rendered it.

    Most recent wins: a regenerated clip is the one whose identity should be checked, and
    an older render of the same clip is superseded output, not a second data point.
    """
    from app.models.job import JobStatus, JobType

    jobs = await service.get_project_jobs(
        project_id, status_filter=[JobStatus.COMPLETED], limit=500
    )
    by_clip: dict[str, Any] = {}
    for job in jobs:
        if job.type != JobType.VIDEO or not job.origin_clip_uid:
            continue
        current = by_clip.get(job.origin_clip_uid)
        if current is None or (job.updated_at or job.created_at) > (
            current.updated_at or current.created_at
        ):
            by_clip[job.origin_clip_uid] = job
    return by_clip


async def build_payload(
    service: Any, project_id: str, scene_uid: str, part_index: int | None
) -> tuple[dict, list[str], Any]:
    """Assemble the identity evaluator's payload for one scene.

    Returns `(payload, problems, source_job)`. `problems` is every reason this scene is
    less evaluable than it looks -- an empty payload with no problems means the scene
    genuinely has nothing to compare.
    """
    from app.core.shot_spec import build_shot_spec
    from app.services.firestore import get_storyboard_service

    clips = await get_storyboard_service().get_all_clips(project_id, part_index=part_index)
    scene_clips = [c for c in clips if c.get("sceneUid") == scene_uid]
    problems: list[str] = []

    if not scene_clips:
        return {}, [f"no clips with sceneUid={scene_uid}"], None

    # Storyboard order, not Firestore iteration order -- score_continuity compares
    # consecutive entries and a shuffled list compares clips that were never adjacent.
    scene_clips.sort(key=lambda c: (c.get("__scene_index") or 0, c.get("__clip_index") or 0))

    by_clip = await _video_jobs_by_clip(service, project_id)

    shots: list[dict] = []
    frames: dict[str, str] = {}
    source_job = None

    for index, clip in enumerate(scene_clips):
        clip_uid = clip.get("clipUid")
        job = by_clip.get(clip_uid)
        if job is None:
            problems.append(f"{clip_uid}: no completed video job -- clip not rendered yet")
            continue

        spec = build_shot_spec(
            clip,
            clip_index=index,
            clip_count=len(scene_clips),
            variant=job.origin_variant or "a",
        )
        if not spec.scene_uid:
            # Without it every pair is skipped and the evaluator reports nothing, which
            # is indistinguishable from a clean scene. Refuse rather than submit silence.
            problems.append(f"{clip_uid}: ShotSpec has no scene_uid -- pairs would be skipped")
            continue

        urls = await _qc_frames(service, job.id)
        frame = _pick_frame(urls)
        if frame is None:
            problems.append(
                f"{clip_uid}: no QC frames (job {job.id}) -- sampled out, or QC off"
            )
            continue

        shots.append(spec.model_dump())
        frames[clip_uid] = frame
        source_job = job  # last rendered clip of the scene anchors the verdict

    if len(shots) < 2:
        problems.append(
            f"only {len(shots)} evaluable shot(s) -- continuity needs at least 2 in one scene"
        )

    return {"shots": shots, "frames": frames}, problems, source_job


async def list_scenes(service: Any, project_id: str, part_index: int | None) -> int:
    from app.services.firestore import get_storyboard_service

    clips = await get_storyboard_service().get_all_clips(project_id, part_index=part_index)
    by_scene: dict[str, list] = defaultdict(list)
    for clip in clips:
        if clip.get("sceneUid"):
            by_scene[clip["sceneUid"]].append(clip)

    if not by_scene:
        print("no clips carry a sceneUid -- nothing to evaluate")
        return 1

    by_clip = await _video_jobs_by_clip(service, project_id)
    print(f"{len(by_scene)} scene(s) in {project_id}\n")
    for scene_uid, scene_clips in by_scene.items():
        rendered = sum(1 for c in scene_clips if c.get("clipUid") in by_clip)
        flag = "evaluable" if rendered >= 2 else "needs >= 2 rendered"
        print(f"  {scene_uid}  {rendered}/{len(scene_clips)} rendered  [{flag}]")
    return 0


async def main_async(args) -> int:
    from app.models.job import GpuEvalJobSubmitRequest
    from app.services.firestore import DuplicateGpuEvalJob, get_job_queue_service

    service = get_job_queue_service()

    if args.list:
        return await list_scenes(service, args.project, args.part_index)

    if not args.scene:
        print("--scene is required (or use --list)", file=sys.stderr)
        return 2

    payload, problems, source_job = await build_payload(
        service, args.project, args.scene, args.part_index
    )

    shots = payload.get("shots") or []
    print(f"scene {args.scene}: {len(shots)} evaluable shot(s), "
          f"{len(payload.get('frames') or {})} frame(s)")
    for problem in problems:
        print(f"  ! {problem}")

    if args.dry_run:
        print("\n--- payload (dry run, nothing submitted) ---")
        print(json.dumps(payload, indent=2)[:4000])
        return 0

    if len(shots) < 2 or source_job is None:
        print("\nnot submitting: nothing comparable. Fix the problems above first.",
              file=sys.stderr)
        return 1

    request = GpuEvalJobSubmitRequest(
        project_id=args.project,
        source_job_id=source_job.id,
        evaluator=args.evaluator,
        payload=payload,
        replace_existing=args.replace,
    )
    try:
        job = await service.create_gpu_eval_job(request, user_id=args.user_id)
    except DuplicateGpuEvalJob:
        print(
            f"\nalready evaluated: ({source_job.id}, {args.evaluator}) has a verdict.\n"
            "Pass --replace to re-evaluate. The superseded verdict is archived, not\n"
            "destroyed, but if a human already reviewed it that review does not carry\n"
            "over -- see #870's false-positive rate.",
            file=sys.stderr,
        )
        return 1

    print(f"\nsubmitted gpu_eval job {job.id} (evaluator={args.evaluator}, "
          f"source_job={source_job.id})")
    print("The GPU-box poller picks up PENDING docs; watch its verdict at "
          f"job_queue/{source_job.id}/eval_scores/judge_{args.evaluator}")
    print(
        "\nNOTE: identity returns `not_applicable` until a face backend exists --\n"
        "`local_embeddings._load_backend()` still raises NotImplementedError (#875\n"
        "picked a VLM, not a face model). This proves the plumbing, not the evaluation."
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--project", required=True)
    ap.add_argument("--scene", help="sceneUid to evaluate")
    ap.add_argument("--part-index", type=int, default=None)
    ap.add_argument("--evaluator", default=DEFAULT_EVALUATOR)
    ap.add_argument("--list", action="store_true", help="list scenes and their render state")
    ap.add_argument("--dry-run", action="store_true", help="print the payload, submit nothing")
    ap.add_argument("--replace", action="store_true",
                    help="re-evaluate a pair that already has a verdict")
    ap.add_argument("--user-id", default="manual-trigger")
    args = ap.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    sys.exit(main())
