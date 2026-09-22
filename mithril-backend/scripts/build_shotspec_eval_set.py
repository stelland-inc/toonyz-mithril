"""#875 (WP3) — build the labelled pair set the accuracy probe scores against.

`probe_vlm_candidates.py` measured how *fast* the candidates are. It deliberately did not
measure whether they are *right*: it ran on synthetic noise, which tokenizes like a real
frame and so produces valid timings and meaningless answers. The week-2 question the plan
actually turns on — does 32B beat 7B — needs real renders next to the intent they were
generated from. This script produces that set; `probe_vlm_accuracy.py` consumes it.

WHAT A PAIR IS
--------------
One completed video job, joined back to the storyboard clip it was rendered from via the
#867 origin provenance stamp, projected through `build_shot_spec` into the same `ShotSpec`
WP5's evaluator will compare against. Plus N frames extracted from the render.

    job_queue/{job_id}  --origin_clip_uid-->  storyboard clip
                                                    |
                        adaptedScenes[].clips[]  ----+--> build_shot_spec() -> ShotSpec
                                                    |
                        render mp4 --ffmpeg--> frames/

The adaptation half is not optional. `video_technical_qc.py:215` calls `build_shot_spec`
with the clip alone because it only needs `duration_seconds`; that leaves `shot_type` and
`camera_movement` unset, because both come from `select_shot_and_camera(adapted_clip,
scene, ...)`. This script resolves the adaptation doc as well so the emitted `ShotSpec` is
complete.

WHERE THE LABEL COMES FROM — NOT THE ENUMS
-------------------------------------------
`ShotSpec.shot_type` / `.camera_movement` are NOT the ground truth, despite being the
obvious candidate. They are `select_shot_and_camera`'s *instruction*: written into the
storyboard prompt as a "Shot: close_up / static" line at `storyboard_generation.py:500`.
The storyboard model overrides that line, and its answer — `dynamicDescription` — is what
the video prompt is built from. Measured on the part_1 corpus, instruction and answer
disagree on 9/9 clips for shot size and 6/9 for camera movement.

Since the render follows the prose, the prose is the label. `shot_prose.parse_shot_prose`
extracts it, reading the mandated angle of view ("ECU (12°)", ladder at
`direction_analysis.py:339`) in preference to the written token. A pair whose prose names
no framing and no move is dropped: it is unlabelled, and scoring it would depress every
model's agreement identically — noise that looks like a result.

The enums are still emitted under `spec`, and `enum_prose_conflict` counts the gap, so the
#655 question — should the instruction win? — stays answerable off this same data.

WHY IT RUNS HERE AND NOT ON THE GPU BOX
---------------------------------------
Same boundary as #869: this is Firestore reads and ffmpeg, in Seoul, next to the media.
Extracting frames on the g7e would burn cross-region egress and the vCPU that should be
feeding inference. The GPU box is handed a directory of JPEGs and a manifest, nothing else
— it never needs Firestore credentials, which also keeps the scoped-credential problem in
the plan's §9.3 off the grant account.

    python -m scripts.build_shotspec_eval_set --out outputs/shotspec_eval_set --frames 16

Then copy the directory to the box (or stage it through the eval bucket) and run
`probe_vlm_accuracy.py` against it.

EXPECT A SMALL SET. #867's corpus audit found 592 renders, 219 usable ShotSpecs and zero
joinable pairs before the provenance stamp landed, so only renders made after it are
recoverable — on the order of tens. That is enough to rank two models against each other.
It is NOT enough to calibrate #870's false-positive rate, and this script says so on the
way out so nobody quotes an FP number off 30 clips.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import tempfile
from pathlib import Path

# Frame extraction and download are already solved in the WP6 handler, correctly (5% end
# margins so a provider's fade-in does not dominate the sample, `-q:v 2` stills). Import
# the private helpers rather than reimplementing: the probe must see the frames the real
# evaluator would see, and if WP6's sampling changes the eval set should change with it.
from app.core.shot_prose import parse_shot_prose
from app.workers.handlers.video_technical_qc import (
    _download_video,
    _extract_frames,
    _frame_timestamps,
    _run_ffprobe,
)

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("build-eval-set")


async def _load_candidate_jobs(limit: int, project_id: str | None) -> list[dict]:
    """Completed video jobs carrying #867 origin provenance, newest first.

    The status/type filter is a Firestore query; the provenance filter runs in Python
    because `origin_clip_uid != null` needs a composite index that does not exist and is
    not worth creating for a probe.

    `order_by("created_at", DESCENDING)` is load-bearing, not cosmetic. Only renders made
    after #867's stamp deployed can carry provenance, so the newest jobs are the only
    candidates — and Firestore applies `limit` server-side in document-ID order unless
    told otherwise, which on a 4000-job collection returns an arbitrary slice that can
    exclude every recent render. Sorting the page after fetching it does not fix that:
    the wrong rows were already chosen.
    """
    from google.api_core.exceptions import FailedPrecondition
    from google.cloud import firestore

    from app.models.job import JobStatus, JobType
    from app.services.firestore import get_job_queue_service

    service = get_job_queue_service()

    def _build(filters: list[tuple[str, str]]):
        query = service.db.collection(service.COLLECTION)
        for name, value in filters:
            query = query.where(name, "==", value)
        # Over-fetch: most completed renders predate the stamp, so the provenance
        # filter below is where the real attrition happens.
        return query.order_by(
            "created_at", direction=firestore.Query.DESCENDING
        ).limit(limit * 20)

    # Each equality filter combined with the order_by needs its own composite index, and
    # (type, status, created_at) does not exist on this project. Rather than make running
    # a probe depend on an index deploy, narrow server-side as far as the existing indexes
    # allow and finish the filtering in Python — the recency ordering is the part that has
    # to happen server-side, because that is what `limit` slices.
    candidate_filters = [
        [("type", JobType.VIDEO.value), ("status", JobStatus.COMPLETED.value)],
        [("status", JobStatus.COMPLETED.value)],
        [],
    ]
    if project_id:
        # Prefixing every variant and stopping there leaves no unindexed-safe option: a
        # project with none of the (project_id, ...) composite indexes fails all three and
        # the run dies, which is what `--project` did. Keep the recency-only variant
        # un-prefixed as the last resort — `project_id` is then filtered in Python below,
        # exactly as `type` and `status` already are.
        candidate_filters = [
            [("project_id", project_id)] + f for f in candidate_filters
        ] + [[]]

    docs = None
    for filters in candidate_filters:
        try:
            docs = await _build(filters).get()
            logger.info(
                "query filters applied server-side: %s",
                ", ".join(n for n, _ in filters) or "(recency only)",
            )
            break
        except FailedPrecondition:
            logger.info(
                "no composite index for (%s, created_at) — widening",
                ", ".join(n for n, _ in filters) or "created_at",
            )
    if docs is None:
        raise SystemExit("every query variant needs an index that does not exist")

    jobs: list[dict] = []
    newest = oldest = None
    scanned = 0
    for doc in docs:
        data = doc.to_dict() or {}
        stamp = str(data.get("created_at") or "")
        newest = newest or stamp
        oldest = stamp or oldest
        if project_id and data.get("project_id") != project_id:
            continue
        if data.get("type") != JobType.VIDEO.value:
            continue
        if data.get("status") != JobStatus.COMPLETED.value:
            continue
        scanned += 1
        if not data.get("video_url"):
            continue
        if not data.get("origin_clip_uid") and data.get("origin_clip_index") is None:
            continue
        data["id"] = data.get("id") or doc.id
        jobs.append(data)

    logger.info(
        "%d docs read (%s .. %s), %d completed video renders, %d carry origin provenance",
        len(docs), oldest, newest, scanned, len(jobs),
    )
    return jobs


async def _load_adaptation(project_id: str, part_index: int | None) -> list[dict]:
    """`adaptedScenes` for one part, or [] if the adaptation doc is gone.

    Read directly rather than through a service accessor: there is no getter for this path
    (`firestore.py:1990` only writes it), and adding one to the service for a probe would
    put it in the wrong place.
    """
    from app.services.firestore import get_job_queue_service

    db = get_job_queue_service().db
    ref = (
        db.collection("projects")
        .document(project_id)
        .collection("storyAdaptation")
        .document("data")
        .collection("parts")
        .document(f"part_{part_index if part_index is not None else 0}")
    )
    snapshot = await ref.get()
    if not snapshot.exists:
        return []
    scenes = (snapshot.to_dict() or {}).get("adaptedScenes")
    return scenes if isinstance(scenes, list) else []


def _find_adapted(
    scenes: list[dict],
    clip_uid: str | None,
    scene_index: int | None,
    clip_index: int | None,
) -> tuple[dict | None, dict | None, int, int, str]:
    """Locate (adapted_clip, scene, clip_index, clip_count, join_kind) for one render.

    Prefers `clipUid` — the whole point of #867's positional-drift-safe stamp. Falls back
    to positional indices, which is correct only if the adaptation has not been re-run
    since the render; pairs resolved positionally are marked in the manifest so a later
    disagreement can be attributed rather than argued about.
    """
    if clip_uid:
        for scene in scenes:
            clips = scene.get("clips")
            if not isinstance(clips, list):
                continue
            for i, clip in enumerate(clips):
                if isinstance(clip, dict) and clip.get("clipUid") == clip_uid:
                    return clip, scene, i, len(clips), "uid"

    if scene_index is not None and clip_index is not None and scene_index < len(scenes):
        scene = scenes[scene_index]
        clips = scene.get("clips")
        if isinstance(clips, list) and clip_index < len(clips):
            return clips[clip_index], scene, clip_index, len(clips), "positional"

    return None, None, 0, 1, "unresolved"


async def _build_pair(job: dict, out_dir: Path, frame_count: int) -> dict | None:
    """One job -> one manifest entry plus its frames on disk, or None if unjoinable."""
    from app.core.shot_spec import build_shot_spec
    from app.services.firestore import get_storyboard_service

    job_id = job["id"]
    project_id = job.get("project_id")
    if not project_id:
        return None

    clips = await get_storyboard_service().get_all_clips(
        project_id, part_index=job.get("origin_part_index")
    )
    clip: dict | None = None
    if job.get("origin_clip_uid"):
        clip = next((c for c in clips if c.get("clipUid") == job["origin_clip_uid"]), None)
    if clip is None and job.get("origin_clip_index") is not None:
        clip = next(
            (
                c
                for c in clips
                if c.get("__clip_index") == job["origin_clip_index"]
                and (
                    job.get("origin_scene_index") is None
                    or c.get("__scene_index") == job["origin_scene_index"]
                )
            ),
            None,
        )
    if clip is None:
        logger.info("  %s: no storyboard clip matched", job_id)
        return None

    scenes = await _load_adaptation(project_id, job.get("origin_part_index"))
    adapted_clip, scene, clip_index, clip_count, join_kind = _find_adapted(
        scenes,
        clip.get("clipUid"),
        job.get("origin_scene_index"),
        job.get("origin_clip_index"),
    )

    # GROUND TRUTH COMES FROM THE PROSE, NOT FROM THE ENUMS.
    #
    # `spec.shot_type` / `.camera_movement` are what `select_shot_and_camera` *asked* for:
    # `storyboard_generation.py:500` writes them into the storyboard prompt as a
    # "Shot: close_up / static" line. The storyboard model overrides that line — on the
    # part_1 corpus it disagreed on 9/9 clips for shot size and 6/9 for movement — and its
    # answer (`dynamicDescription`) is what becomes the video prompt. The render therefore
    # follows the prose, so scoring a VLM against the enums would measure enum-vs-prose
    # drift rather than whether the model can read a frame.
    #
    # The enums are still emitted, under `spec`, so the disagreement stays visible and the
    # #655 question ("should the instruction win?") can be asked off this same data.
    variant = job.get("origin_variant") or "a"
    direction = clip.get("directionAnalysis")
    direction = direction if isinstance(direction, dict) else {}
    prose_text = direction.get(f"dynamicDescription{variant.upper()}")
    prose = parse_shot_prose(prose_text)

    if not prose.has_label:
        logger.info(
            "  %s: joined but prose names no framing or move (adaptation join: %s)",
            job_id, join_kind,
        )
        return None

    # Emitted for comparison only — see the note above. `spec.action` and the rest of the
    # non-scored context fields still come from here.
    spec = build_shot_spec(
        clip,
        adapted_clip=adapted_clip,
        scene=scene,
        clip_index=clip_index,
        clip_count=clip_count,
        variant=variant,
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        video_path = os.path.join(tmpdir, "clip.mp4")
        try:
            await _download_video(job["video_url"], video_path)
            probe = await asyncio.to_thread(_run_ffprobe, video_path)
            timestamps = _frame_timestamps(probe.duration_seconds or 0.0, frame_count)
            frames = await asyncio.to_thread(_extract_frames, video_path, timestamps)
        except Exception as exc:  # noqa: BLE001
            logger.warning("  %s: media failed (%s)", job_id, exc)
            return None

    if not frames:
        logger.info("  %s: no frames extracted", job_id)
        return None

    frames_dir = out_dir / "frames" / job_id
    frames_dir.mkdir(parents=True, exist_ok=True)
    for i, blob in enumerate(frames):
        (frames_dir / f"frame_{i:02d}.jpg").write_bytes(blob)

    return {
        "job_id": job_id,
        "project_id": project_id,
        "video_url": job["video_url"],
        "adaptation_join": join_kind,
        "actual_duration_seconds": probe.duration_seconds,
        "frames": [f"frames/{job_id}/frame_{i:02d}.jpg" for i in range(len(frames))],
        "spec": spec.model_dump(),
        # The scored label. `opening_shot` is the expected framing: a two-stage clip
        # ("ECU ... then pulls out to a CU") has no single correct shot size, so the close
        # is carried alongside rather than folded in, and a miss on a multi-stage clip can
        # be attributed instead of argued about.
        "prose_label": {
            "opening_shot": prose.opening_shot,
            "closing_shot": prose.closing_shot,
            "camera_moves": prose.camera_moves,
            "primary_move": prose.primary_move,
            "is_multi_stage": prose.is_multi_stage,
            "angles_deg": prose.angles_deg,
            "angle_token_mismatch": prose.angle_token_mismatch,
            "source_text": prose_text,
        },
        "enum_prose_conflict": {
            "shot_type": bool(
                prose.opening_shot and spec.shot_type and prose.opening_shot != spec.shot_type
            ),
            "camera_movement": bool(
                prose.primary_move
                and spec.camera_movement
                and prose.primary_move != spec.camera_movement
            ),
        },
    }


async def run(args: argparse.Namespace) -> int:
    out_dir: Path = args.out
    out_dir.mkdir(parents=True, exist_ok=True)

    jobs = await _load_candidate_jobs(args.limit, args.project)
    pairs: list[dict] = []
    for job in jobs:
        if len(pairs) >= args.limit:
            break
        pair = await _build_pair(job, out_dir, args.frames)
        if pair:
            pairs.append(pair)
            label = pair["prose_label"]
            logger.info(
                "  %s: OK (%s%s / %s, %d frames)",
                pair["job_id"],
                label["opening_shot"],
                f" -> {label['closing_shot']}" if label["is_multi_stage"] else "",
                label["primary_move"],
                len(pair["frames"]),
            )

    manifest = {
        "frames_per_clip": args.frames,
        "pair_count": len(pairs),
        "pairs": pairs,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    with_shot = sum(1 for p in pairs if p["prose_label"]["opening_shot"])
    with_camera = sum(1 for p in pairs if p["prose_label"]["primary_move"])
    multi_stage = sum(1 for p in pairs if p["prose_label"]["is_multi_stage"])
    positional = sum(1 for p in pairs if p["adaptation_join"] == "positional")
    shot_conflict = sum(1 for p in pairs if p["enum_prose_conflict"]["shot_type"])
    camera_conflict = sum(1 for p in pairs if p["enum_prose_conflict"]["camera_movement"])

    print(f"\nwrote {out_dir / 'manifest.json'}")
    print(f"  pairs:            {len(pairs)}")
    print(f"  with shot_type:   {with_shot}")
    print(f"  with camera_move: {with_camera}")
    print(f"  multi-stage:      {multi_stage} (opening != closing framing)")
    print(f"  positional joins: {positional} (uid joins are the trustworthy ones)")

    # Not a diagnostic for this script - a standing measurement for #655. The enums are the
    # instruction handed to the storyboard model; this is how often it overrode them.
    if pairs:
        print(
            f"\n  enum-vs-prose conflict: shot_type {shot_conflict}/{len(pairs)}, "
            f"camera_movement {camera_conflict}/{len(pairs)}"
        )
        print(
            "  (the prose is the label - it is what the video prompt was built from;\n"
            "   the enums are `select_shot_and_camera`'s instruction, kept for comparison)"
        )
    if 0 < len(pairs) < 100:
        print(
            "\nThis set can RANK models against each other, which is what #875 needs.\n"
            "It cannot calibrate a false-positive rate: #870 needs PD-adjudicated pairs\n"
            "at a volume this corpus does not contain. Do not quote an FP number off it."
        )
    return 0 if pairs else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=Path("outputs/shotspec_eval_set"))
    ap.add_argument(
        "--frames",
        type=int,
        default=16,
        help="frames extracted per clip; the probe subsamples from these",
    )
    ap.add_argument("--limit", type=int, default=200, help="max pairs to build")
    ap.add_argument("--project", default=None, help="restrict to one project id")
    args = ap.parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
