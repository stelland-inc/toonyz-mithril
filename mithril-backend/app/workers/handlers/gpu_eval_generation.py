"""GPU evaluator dispatch (#868, WP2 of the AWS GPU eval lane).

Runs in the GPU worker container, consumed off `gpu_broker`'s "mithril_eval_gpu" queue.
Dispatches by `gpu_eval_evaluator` name to the module that owns that evaluator (WP5's VLM
intent check, WP7's revision check, ...); this file only owns the plumbing — the gate, job
status, dispatch, and mirroring the result onto the evaluated job's `eval_scores`
subcollection in the same `verdict_doc` shape `judge_qa.run_judge_gate` already writes
there, so `judge_rollup.py` (#870) works over GPU verdicts without a second code path.

Every evaluator is gated the same way the Path B judge gates are: a
`gpu_eval_{name}_enabled` flag and a `gpu_eval_{name}_sample_rate` in `config.py`, both
resolved here so the chaining site never reimplements them and two evaluators cannot end
up with two different answers about what "off" means. An evaluator with no flags is
disabled — a new one is inert until someone opts it in deliberately. Sampling keys on the
*evaluated* job, not this one, so a given source job is consistently in or out of the
sample across gates and across re-runs.

`noop` proves a verdict travels API -> Redis -> GPU container -> Firestore with no GPU
present. `identity` (#871, WP4) is the first real evaluator: it is "light" residency
(small face-embedding model, not the 32B VLM checkpoint) and its own inference is not
runnable in this repo yet (`local_embeddings.py` fails open until #875 picks a model) —
its dispatch/pairing/verdict logic is real and tested today regardless. `intent` (WP5) is
the VLM output-vs-intent check: "vlm" residency, and the only evaluator that actually
needs the 32B checkpoint. Further evaluators (WP7's revision check, ...) register
themselves here the same way; this module must not grow evaluator logic of its own beyond
dispatch.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Awaitable, Callable

from app.config import get_settings
from app.core.judge_sampling import should_sample

logger = logging.getLogger(__name__)

EvaluatorFn = Callable[[dict], Awaitable[dict]]


async def _noop_evaluator(payload: dict) -> dict:
    """Proves the lane end-to-end. Always `not_applicable` — it asserts nothing about
    the evaluated clip, so it must never be mistaken for a real verdict."""
    return {
        "verdict": "not_applicable",
        "reason": "noop evaluator (#868 WP2 plumbing) — no real check ran",
        "model": None,
        "details": {"payload_keys": sorted(payload.keys())},
    }


# Same "suggestion" match threshold `character_labeling.py` / `prop_design_judge.py`
# already use for this scorer's face term — not recalibrated for this caller. #870
# forbids any evaluator blocking authority until its FP rate is measured on real
# hardware; until then this only decides what a warn-only verdict says.
IDENTITY_CONTINUITY_THRESHOLD = 0.68

# Frames handed to the VLM per clip. 16 is what the #875 eval set is built at, so a
# verdict in production sees the same clip coverage the model was ranked under.
DEFAULT_INTENT_FRAMES = 16
# Phase 0 P0-4k (SR-35): the most frames one intent evaluation may hand the VLM (twice the eval set's 16). The submit
# route refuses more; the evaluator caps any count it is given, whoever wrote the job doc.
MAX_INTENT_FRAMES = 32


def _intent_frame_count(value: object) -> int:
    """Phase 0 P0-4k (SR-35): the frame count an intent evaluation uses: a whole number from 1 to
    ``MAX_INTENT_FRAMES``; a missing, zero or unreadable count is the default, a larger one the cap."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value < 1:
        return DEFAULT_INTENT_FRAMES
    return int(min(value, MAX_INTENT_FRAMES))


async def _identity_evaluator(payload: dict) -> dict:
    """WP4 (#871): identity continuity across consecutive shots in one scene.

    Expects `payload = {"shots": [ShotSpec dict, ...], "frames": {clip_uid: image_url}}`,
    `shots` already in scene playback order and carrying `scene_uid` (see
    `identity_continuity.score_continuity` — a pair with an unknown scene boundary is
    skipped, so a caller that drops `scene_uid` gets an evaluator that never fires).

    Resolves one embedding **per (clip, character)** via
    `local_embeddings.embed_faces_from_url`, not one per frame: a frame-level vector
    reused across everyone in the shot would report N identical scores under N different
    names and inflate #870's false-positive denominator. That call fails open to all-None
    — no local model is wired until #875 lands.

    A run with no comparable pairs — no adjacent shots in the same scene, no shared
    characters, or no embeddings resolved — is `not_applicable`, not a pass: absence of
    signal must never read as "continuity confirmed".
    """
    from app.core.identity_continuity import EmbeddingKey, score_continuity
    from app.core.shot_spec import ShotSpec
    from app.services.local_embeddings import embed_faces_from_url

    shots = [ShotSpec(**shot) for shot in payload.get("shots") or []]
    frames: dict[str, str] = payload.get("frames") or {}

    face_embeddings: dict[EmbeddingKey, list[float] | None] = {}
    resolved_clips: set[str] = set()
    for shot in shots:
        if not shot.clip_uid or shot.clip_uid in resolved_clips:
            continue
        resolved_clips.add(shot.clip_uid)
        frame_url = frames.get(shot.clip_uid)
        if not frame_url:
            continue
        for character, embedding in (
            await embed_faces_from_url(frame_url, shot.characters)
        ).items():
            face_embeddings[(shot.clip_uid, character)] = embedding

    pairs = score_continuity(shots, face_embeddings)
    if not pairs:
        return {
            "verdict": "not_applicable",
            "reason": (
                "no comparable shot pairs (no adjacent shots in one scene, "
                "no shared characters, or no embeddings resolved)"
            ),
            "model": "local_embeddings+character_similarity",
            "details": {"clip_count": len(shots)},
        }

    breaks = [pair for pair in pairs if pair["score"] < IDENTITY_CONTINUITY_THRESHOLD]
    verdict = "fail" if breaks else "pass"
    reason = (
        f"{len(breaks)} of {len(pairs)} character-pair(s) below threshold"
        if breaks
        else f"continuity holds across {len(pairs)} character-pair(s)"
    )

    return {
        "verdict": verdict,
        "reason": reason,
        "model": "local_embeddings+character_similarity",
        "details": {"pairs": pairs, "threshold": IDENTITY_CONTINUITY_THRESHOLD},
    }


async def _intent_evaluator(payload: dict) -> dict:
    """WP5: does the rendered clip show what the clip was generated to show?

    Expects `payload = {"video_url": str, "prose_label": {...}, "characters": [...],
    "frame_count": int?}`. `prose_label` is `shot_prose.parse_shot_prose` output, carried
    by the chaining site — NOT a ShotSpec.

    That distinction is the whole evaluator. `ShotSpec.shot_type` / `.camera_movement` are
    `select_shot_and_camera`'s instruction to the storyboard model, written into the
    storyboard prompt at `storyboard_generation.py:500`; the model overrides it and its
    answer (`dynamicDescription`) is what the video prompt is built from. Measured over 50
    clips in 4 projects, instruction and answer disagree on ~80% of clips for shot size and
    ~90% for camera movement. An evaluator scoring a render against the enums would fire on
    four clips in five, re-detecting that gap rather than finding bad renders.

    Frames are extracted here, from the render, using WP6's helpers — the same 5% end
    margins, so a provider's fade-in does not dominate the sample and so this sees what
    `video_technical_qc` and the #875 eval set see.

    Never returns `fail`: #870 forbids blocking authority before an FP rate exists
    (`intent_verdict.build_verdict`). A run with no GPU, no video, or no extractable frames
    is `not_applicable` — absence of signal must not read as a pass.
    """
    import os
    import tempfile

    from app.core.intent_verdict import build_verdict
    from app.core.shot_intent import compare_to_intent, subsample
    from app.services import local_vlm
    from app.workers.handlers.video_technical_qc import (
        _download_video,
        _extract_frames,
        _frame_timestamps,
        _run_ffprobe,
    )

    video_url = payload.get("video_url")
    prose_label = payload.get("prose_label") or {}
    characters = payload.get("characters") or []
    frame_count = _intent_frame_count(payload.get("frame_count"))

    if not video_url:
        return {
            "verdict": "not_applicable",
            "reason": "no video_url in payload",
            "model": None,
            "details": {},
        }
    if not local_vlm.is_available():
        # Scheduled onto a machine without a GPU. Not a pass and not a crash.
        return {
            "verdict": "not_applicable",
            "reason": "no CUDA device available for the VLM evaluator",
            "model": None,
            "details": {},
        }

    with tempfile.TemporaryDirectory() as tmpdir:
        video_path = os.path.join(tmpdir, "clip.mp4")
        try:
            await _download_video(video_url, video_path)
            probe = await asyncio.to_thread(_run_ffprobe, video_path)
            timestamps = _frame_timestamps(probe.duration_seconds or 0.0, frame_count)
            blobs = await asyncio.to_thread(_extract_frames, video_path, timestamps)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[GPU-EVAL] intent: media failed (%s)", exc)
            return {
                "verdict": "not_applicable",
                "reason": f"could not read the render: {type(exc).__name__}",
                "model": None,
                "details": {},
            }

        if not blobs:
            return {
                "verdict": "not_applicable",
                "reason": "no frames extracted from the render",
                "model": None,
                "details": {},
            }

        paths = []
        for i, blob in enumerate(blobs):
            path = os.path.join(tmpdir, f"frame_{i:02d}.jpg")
            with open(path, "wb") as handle:
                handle.write(blob)
            paths.append(path)

        # Inference is synchronous and holds the GPU; keep it off the event loop so the
        # worker's heartbeat and cancellation checks keep running.
        comparisons = await asyncio.to_thread(
            compare_to_intent,
            subsample(paths, frame_count),
            prose_label,
            characters,
            local_vlm.predict,
        )

    verdict = build_verdict(comparisons)
    return verdict.to_dict(model=local_vlm.DEFAULT_VLM_REPO)


EVALUATORS: dict[str, EvaluatorFn] = {
    "noop": _noop_evaluator,
    "identity": _identity_evaluator,
    "intent": _intent_evaluator,
}

# Residency (#868 amendment): which queue/GPU pool an evaluator belongs to. This is a
# fact about the evaluator (checkpoint size, whether it can share a consumer), not a
# deployment knob, so it lives here in code rather than in config.py. "vlm" is the
# default residency — an evaluator missing from this map (there shouldn't be any) still
# resolves to "vlm" in `resolve_queue_residency` rather than raising, so a residency typo
# degrades to "runs on the busier queue" instead of "never runs."
EVALUATOR_QUEUE: dict[str, str] = {
    "noop": "vlm",
    "identity": "light",
    # The 32B checkpoint is ~64GB and takes minutes to load, so it cannot be paged in per
    # job — it belongs on the queue whose consumer holds one resident copy.
    "intent": "vlm",
}


def resolve_queue_residency(evaluator: str) -> str:
    """Return "vlm" or "light" for `evaluator`. Unknown evaluators default to "vlm"."""
    return EVALUATOR_QUEUE.get(evaluator, "vlm")


def resolve_gpu_task(evaluator: str):
    """Return the bound Taskiq task for `evaluator`'s residency.

    Import stays local to dodge the gpu_broker/gpu_tasks <-> handler import cycle
    (`gpu_tasks._run_gpu_eval_job` imports this module).
    """
    from app.workers.gpu_tasks import process_gpu_eval_job, process_gpu_eval_job_light

    return process_gpu_eval_job_light if resolve_queue_residency(evaluator) == "light" else process_gpu_eval_job


def resolve_gate(evaluator: str) -> tuple[bool, float]:
    """Return (enabled, sample_rate) for one evaluator from settings.

    Absent flags mean disabled. `getattr` rather than a dict so each evaluator's pair is
    a real, greppable settings field with its own comment, matching the judge_gate* block.
    """
    settings = get_settings()
    enabled = bool(getattr(settings, f"gpu_eval_{evaluator}_enabled", False))
    sample_rate = float(getattr(settings, f"gpu_eval_{evaluator}_sample_rate", 0.0))
    return enabled, sample_rate


async def process_gpu_eval(job_id: str) -> dict:
    """Run one gpu_eval job: gate it, dispatch to its evaluator, write the verdict to the
    evaluated job's eval_scores subcollection, and mark this job's own doc COMPLETED.

    Raises on any failure (unknown evaluator, missing job, write failure) — the caller
    (`gpu_tasks.process_gpu_eval_job`) is what swallows it into a FAILED status instead
    of a DLQ entry / crash loop.

    A gated-out or cancelled run is not a failure: the job completes, and no verdict is
    written to the source job. A missing verdict must never be readable as a pass.
    """
    from app.models.job import JobStatus, JobType
    from app.services.firestore import get_job_queue_service

    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise ValueError(f"gpu_eval job {job_id} not found")
    if job.type != JobType.GPU_EVAL:
        raise ValueError(f"job {job_id} is not a gpu_eval job (type={job.type})")

    evaluator_name = job.gpu_eval_evaluator or ""
    evaluator_fn = EVALUATORS.get(evaluator_name)
    if evaluator_fn is None:
        raise ValueError(
            f"unknown gpu_eval evaluator {evaluator_name!r} (known: {sorted(EVALUATORS)})"
        )

    source_job_id = job.gpu_eval_source_job_id

    enabled, sample_rate = resolve_gate(evaluator_name)
    if not enabled:
        logger.info(f"[GPU-EVAL] evaluator={evaluator_name} disabled, skipping job {job_id}")
        return await _finish_without_verdict(job_id, evaluator_name, source_job_id, "disabled")

    # Sample on the evaluated job so a source job is consistently in or out across gates.
    if source_job_id and not should_sample(source_job_id, sample_rate):
        logger.info(
            f"[GPU-EVAL] evaluator={evaluator_name} source job {source_job_id} "
            f"not sampled (rate={sample_rate}), skipping job {job_id}"
        )
        return await _finish_without_verdict(job_id, evaluator_name, source_job_id, "not_sampled")

    if await _cancellation_requested(job_queue_service, job_id):
        logger.info(f"[GPU-EVAL] job {job_id} cancelled before dispatch")
        await job_queue_service.update_job_status(job_id, JobStatus.CANCELLED, progress=0.0)
        return {"evaluator": evaluator_name, "source_job_id": source_job_id, "status": "cancelled"}

    # Phase 0 P0-4k (SR-35): a verdict a person has reviewed is never replaced; checked before the GPU is spent and again
    # just before the write (a review can land while the evaluator runs).
    if source_job_id and await _reviewed(job_queue_service, source_job_id, evaluator_name):
        return await _finish_without_verdict(job_id, evaluator_name, source_job_id, "reviewed")

    await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)

    payload = job.gpu_eval_payload or {}
    result = await evaluator_fn(payload)

    # A real evaluator (WP5's self-consistency voting especially) runs long enough that a
    # cancel can land mid-dispatch. Honour it rather than writing a verdict nobody wants.
    if await _cancellation_requested(job_queue_service, job_id):
        logger.info(f"[GPU-EVAL] job {job_id} cancelled during dispatch; verdict discarded")
        await job_queue_service.update_job_status(job_id, JobStatus.CANCELLED, progress=0.0)
        return {"evaluator": evaluator_name, "source_job_id": source_job_id, "status": "cancelled"}

    verdict_doc = {
        "gate": evaluator_name,
        "sampled": True,
        "verdict": result.get("verdict"),
        "reason": result.get("reason"),
        "model": result.get("model"),
        "details": result.get("details"),
        "evaluated_at": datetime.now(tz=timezone.utc).isoformat(),
        "source": "gpu_eval",
        "gpu_eval_job_id": job_id,
    }

    if source_job_id and await _reviewed(job_queue_service, source_job_id, evaluator_name):
        logger.info(f"[GPU-EVAL] job {job_id}: source job {source_job_id} was reviewed meanwhile; verdict discarded")
        return await _finish_without_verdict(job_id, evaluator_name, source_job_id, "reviewed")

    if source_job_id:
        await job_queue_service.write_judge_verdict(source_job_id, evaluator_name, verdict_doc)
        logger.info(
            f"[GPU-EVAL] evaluator={evaluator_name} wrote verdict for source job {source_job_id}"
        )
    else:
        logger.warning(f"[GPU-EVAL] job {job_id} has no gpu_eval_source_job_id; verdict not mirrored")

    await job_queue_service.update_gpu_eval_job(job_id, status=JobStatus.COMPLETED, verdict=verdict_doc)

    return {"evaluator": evaluator_name, "source_job_id": source_job_id, "verdict": verdict_doc}


async def _reviewed(job_queue_service, source_job_id: str, evaluator: str) -> bool:
    """Phase 0 P0-4k (SR-35): whether the source job's verdict for ``evaluator`` has a human review (#682), which joins
    to the one verdict doc by (job, gate); replacing that verdict would move the decision onto one nobody judged."""
    return bool(await job_queue_service.get_human_review(source_job_id, evaluator))


async def _cancellation_requested(job_queue_service, job_id: str) -> bool:
    """Re-read the job doc for the cancel flag, same as every long-running handler
    (e.g. `direction_analysis_generation.py:254`)."""
    refreshed = await job_queue_service.get_job(job_id)
    return bool(refreshed and refreshed.cancellation_requested)


async def _finish_without_verdict(
    job_id: str, evaluator: str, source_job_id: str | None, skip_reason: str
) -> dict:
    """Complete a gated-out gpu_eval job without touching the source job's eval_scores.

    The skip is recorded on this job's own doc only. Nothing goes to `eval_scores`: a
    "skipped" entry there would enter the `judge_rollup` sample size and dilute the very
    fire-rate the gate exists to measure.
    """
    from app.models.job import JobStatus
    from app.services.firestore import get_job_queue_service

    skip_doc = {
        "gate": evaluator,
        "sampled": False,
        "skip_reason": skip_reason,
        "evaluated_at": datetime.now(tz=timezone.utc).isoformat(),
        "source": "gpu_eval",
        "gpu_eval_job_id": job_id,
    }
    await get_job_queue_service().update_gpu_eval_job(
        job_id, status=JobStatus.COMPLETED, verdict=skip_doc
    )
    return {"evaluator": evaluator, "source_job_id": source_job_id, "skipped": skip_reason}
