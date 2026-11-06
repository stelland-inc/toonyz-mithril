"""RC3 clip handler (#983).

Orchestration only; the pure logic is `app/core/rc3_video.py`. One job generates one shot's
silent clip: the shot's approved frame is reference slot 1 and the sheets of its assets follow,
the `provider_prompt` from the `ready` plan goes out as written, audio is off (D4-D6).

``SeedanceProvider`` is called directly; A's video job and its clip docs are not touched, and
no credits are charged (D11). The clip doc is
`.../storyboards/{storyboardId}/videoPlans/{planId}/clips/{shotId}`; the exact submit goes to S3
as `rc3/{projectId}/{runId}/video/{planId}/clips/{shotId}/{jobId}.json`, the clip as `.mp4`
beside it.

With ``rc3_chain`` set, the job starts the next ``queued`` shot when it ends, done or failed
(D8). The cost cap is checked before every submit; once it is reached this clip and every
queued one fail with ``BUDGET_REACHED`` and nothing more is started. A chained job also refuses
to start while a finished clip has no recorded cost (``COST_UNKNOWN``): the cap cannot be
enforced without it. A redo (not chained) never fails the queued shots of a running chain.
A chained clip that is cancelled (the page's Stop) ends the chain and fails the queued shots
with ``CANCELLED``; Generate restarts from the first shot that is not done.
"""

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Any

from app.config import get_settings
from app.core import rc3_binding, rc3_language, rc3_video
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus, Rc3ClipJobSubmitRequest
from app.models.provider import VideoSubmitRequest
from app.observability import bind_job_context
from app.providers.seedance import SEEDANCE_MODEL, SeedanceProvider
from app.services.credits import get_seedance_token_cost
from app.services.firestore import (
    get_id_converter_service,
    get_job_queue_service,
    get_rc3_run_service,
)
from app.services.s3 import upload_json_object, upload_video
from app.workers.handlers.rc3_calls import (
    DIRECTION_CHANGED,
    DIRECTION_CHANGED_MESSAGE,
    SCRIPT_CHANGED,
    SCRIPT_CHANGED_MESSAGE,
    STORYBOARD_CHANGED_MESSAGE,
    direction_changed_since,
    script_changed_since,
    storyboard_changed_since,
)

logger = logging.getLogger(__name__)
settings = get_settings()

BUDGET_REACHED = "BUDGET_REACHED"
STORYBOARD_CHANGED = "STORYBOARD_CHANGED"
COST_UNKNOWN = "COST_UNKNOWN"
CANCELLED = "CANCELLED"


class ClipStopped(Exception):
    """End this clip; ``code`` is the job error code, ``chain`` whether the chain may go on."""

    def __init__(self, code: str, message: str, *, chain: bool = True):
        self.code = code
        self.chain = chain
        super().__init__(message)


async def enqueue_clip(job_id: str) -> None:
    from app.workers.tasks import process_rc3_clip_job

    await process_rc3_clip_job.kiq(job_id)


async def process_rc3_clip(job_id: str) -> dict:
    """Generate one clip; then start the next queued shot when this job is chained."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[RC3-CLIP] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    runs = get_rc3_run_service()
    ids = (
        job.project_id,
        job.rc3_run_id or "",
        job.rc3_direction_id or "",
        job.rc3_storyboard_id or "",
    )
    plan_id = job.rc3_plan_id or ""
    shot_id = job.rc3_shot_id or ""

    async def update_clip(fields: dict[str, Any]) -> None:
        await runs.upsert_clip(*ids, plan_id, shot_id, fields)

    chain_on = job.rc3_chain
    try:
        result = await _generate(job, ids, plan_id, shot_id, update_clip)
    except ClipStopped as stop:
        chain_on = chain_on and stop.chain
        message = str(stop)
        await update_clip({"status": "failed", "error": {"code": stop.code, "message": message}})
        await job_queue_service.fail_job(job_id, _job_error_code(stop.code), message, retryable=False)
        result = {"job_id": job_id, "status": "failed", "error": message}
        # Only the chain owns the queued shots; a redo that hits the cap leaves them alone.
        if job.rc3_chain and stop.code in (
            BUDGET_REACHED,
            STORYBOARD_CHANGED,
            COST_UNKNOWN,
            CANCELLED,
            SCRIPT_CHANGED,
            DIRECTION_CHANGED,
        ):
            await _fail_queued(ids, plan_id, stop.code, message)
    except Exception as exc:
        logger.exception(f"[RC3-CLIP] {job_id} failed")
        message = f"{type(exc).__name__}: {exc}"
        await update_clip({"status": "failed", "error": {"code": "provider_error", "message": message}})
        await job_queue_service.fail_job(job_id, "provider_error", message, retryable=False)
        result = {"job_id": job_id, "status": "failed", "error": message}

    if chain_on:
        await _start_next(job, ids, plan_id)
    return result


def _job_error_code(code: str) -> str:
    return "cancelled" if code == CANCELLED else "invalid_request" if code in (
        BUDGET_REACHED,
        STORYBOARD_CHANGED,
        COST_UNKNOWN,
        SCRIPT_CHANGED,
        DIRECTION_CHANGED,
    ) else "provider_error"


async def _fail_queued(ids: tuple, plan_id: str, code: str, message: str) -> None:
    """Mark every still-queued clip of the plan failed, so the chain's end is visible."""
    runs = get_rc3_run_service()
    for clip in await runs.list_clips(*ids, plan_id):
        if clip.get("status") == "queued":
            await runs.upsert_clip(
                *ids,
                plan_id,
                clip["shotId"],
                {"status": "failed", "error": {"code": code, "message": message}},
            )


async def _start_next(job: Any, ids: tuple, plan_id: str) -> None:
    runs = get_rc3_run_service()
    plan_doc = await runs.get_video_plan(*ids, plan_id) or {}
    next_shot = rc3_video.next_queued_shot(
        plan_doc.get("plan") or {}, await runs.list_clips(*ids, plan_id)
    )
    if not next_shot:
        return
    try:
        next_job = await get_job_queue_service().create_rc3_clip_job(
            Rc3ClipJobSubmitRequest(
                project_id=ids[0],
                run_id=ids[1],
                direction_id=ids[2],
                storyboard_id=ids[3],
                plan_id=plan_id,
                shot_id=next_shot,
                chain=True,
            ),
            job.user_id,
        )
        await enqueue_clip(next_job.id)
    except Exception as exc:
        logger.exception(f"[RC3-CLIP] Could not start shot {next_shot}")
        await _fail_queued(ids, plan_id, STORYBOARD_CHANGED, f"The chain stopped: {exc}")


async def _bind_prompt(
    project_id: str, run_id: str, request: dict[str, Any], direction_doc: dict[str, Any], runs: Any
) -> dict[str, Any]:
    """Roster and rewritten tags for the outgoing prompt (#1005). `providerPrompt` is untouched.

    The glossary read is fail-open: an error or no doc means no glossary names, so sheets are
    named from the story pack or by kind. Never an asset ID.
    """
    glossary = None
    try:
        glossary_doc = await get_id_converter_service().get_data(project_id)
        glossary = (glossary_doc or {}).get("glossary")
    except Exception:
        logger.warning(
            f"[RC3-CLIP] could not read the glossary for project {project_id}; "
            "roster names fall back to the story pack",
            exc_info=True,
        )
    run = await runs.get_run(project_id, run_id) or {}
    asset_ids = [r["assetId"] for r in request["references"]]
    names = rc3_binding.asset_names(
        asset_ids, direction_doc.get("assetSources") or {}, glossary, run.get("storyPack")
    )
    return rc3_binding.bind_clip_prompt(request["providerPrompt"], request, names)


async def _generate(job: Any, ids: tuple, plan_id: str, shot_id: str, update_clip: Any) -> dict:
    job_queue_service = get_job_queue_service()
    runs = get_rc3_run_service()
    project_id, run_id, direction_id, storyboard_id = ids

    if job.cancellation_requested:
        raise ClipStopped(CANCELLED, "Cancelled before it started", chain=False)

    direction_doc = await runs.get_direction(project_id, run_id, direction_id)
    storyboard_doc = await runs.get_storyboard(*ids)
    plan_doc = await runs.get_video_plan(*ids, plan_id)
    if not direction_doc or not storyboard_doc or not plan_doc or not plan_doc.get("plan"):
        raise ClipStopped("invalid_request", "RC3 direction, storyboard or plan document not found", chain=False)

    frames = await runs.list_frames(*ids)
    if plan_doc.get("status") != "ready" or not rc3_video.storyboard_approved(
        storyboard_doc, frames
    ):
        raise ClipStopped(
            STORYBOARD_CHANGED,
            "The storyboard is no longer fully approved, or the plan changed",
            chain=False,
        )
    order, plan_job = next(
        ((i, j) for i, j in enumerate(plan_doc["plan"]["jobs"]) if j["shot_ids"][0] == shot_id),
        (0, None),
    )
    reply_job = next(
        (
            j
            for j in (plan_doc.get("generation") or {}).get("jobs", [])
            if plan_job and j["job_id"] == plan_job["job_id"]
        ),
        None,
    )
    frame = next((f for f in frames if f.get("shotId") == shot_id), None)
    if not plan_job or not reply_job or not frame:
        raise ClipStopped("invalid_request", f"Shot {shot_id} has no plan job, prompt or frame", chain=False)

    clips = await runs.list_clips(*ids, plan_id)
    if job.rc3_chain and rc3_video.cost_unknown(clips):
        raise ClipStopped(
            COST_UNKNOWN,
            "A finished clip has no recorded cost (no token usage from Seedance), "
            "so the cap cannot be enforced; the chain stopped",
            chain=False,
        )
    spent = rc3_video.spent_usd(clips)
    cap = plan_doc.get("budgetUsd") or 0
    if spent >= cap:
        raise ClipStopped(
            BUDGET_REACHED, f"Recorded cost ${spent:.2f} reached the ${cap:.2f} cap", chain=False
        )

    previous = dict(next((c for c in clips if c.get("shotId") == shot_id), {}))
    request = rc3_video.clip_request(
        plan_job, frame, direction_doc.get("assetSources") or {}, reply_job["provider_prompt"]
    )
    bound = await _bind_prompt(project_id, run_id, request, direction_doc, runs)
    aspect = plan_doc.get("aspectRatio") or rc3_video.DEFAULT_ASPECT
    api_key = settings.ark_api_key
    if not api_key:
        raise ClipStopped("invalid_request", "No Ark API key configured", chain=False)

    state_machine = JobStateMachine(job.id, job.status)
    state_machine.transition_to(JobStatus.GENERATING)
    await job_queue_service.update_job_status(job.id, JobStatus.GENERATING)

    submit = VideoSubmitRequest(
        prompt=bound["sent_prompt"],
        image_url=request["startImage"]["imageUrl"],
        reference_image_urls=[r["imageRef"] for r in request["references"]],
        duration=request["durationSec"],
        aspect_ratio=aspect,
        generate_audio=False,
    )
    prefix = f"rc3/{project_id}/{run_id}/video/{plan_id}/clips/{shot_id}/{job.id}"
    await upload_json_object(
        f"{prefix}.json", {"model": SEEDANCE_MODEL, "submit": submit.model_dump(mode="json")}
    )
    await update_clip(
        {
            "order": order,
            "jobKey": plan_job["job_id"],
            "status": "submitting",
            "jobId": job.id,
            "model": SEEDANCE_MODEL,
            "generateAudio": False,
            "aspectRatio": aspect,
            "frameImageKey": frame.get("imageKey"),
            "storyboardDigest": storyboard_doc.get("storyboardDigest"),
            "submitKey": f"{prefix}.json",
            "error": None,
            **request,
            "sentPrompt": bound["sent_prompt"],
            # Warn-only (#1010 D5): Hangul share of the text sent to Seedance.
            "providerTextCheck": rc3_language.provider_text_check(
                bound["sent_prompt"], [r["name"] for r in bound["roster"] if r.get("name")]
            ),
            "imageRoster": bound["roster"],
            "unboundTags": bound["unbound_tags"],
            "imageBinding": True,
        }
    )

    provider = SeedanceProvider()
    started = time.monotonic()
    task = await provider.submit_job(submit, api_key)
    await update_clip({"status": "generating", "seedanceTaskId": task.job_id})

    constraints = provider.get_constraints()
    interval = constraints.polling.interval_ms / 1000
    total_tokens = None
    for attempt in range(constraints.polling.max_attempts):
        if attempt > 0 and attempt % 5 == 0:
            current = await job_queue_service.get_job(job.id)
            if current and current.cancellation_requested:
                raise ClipStopped(CANCELLED, "Cancelled while generating", chain=False)
        status = await provider.check_status(task.job_id, api_key)
        if status.status == "completed":
            total_tokens = status.total_tokens
            break
        if status.status == "failed":
            raise ClipStopped("provider_error", status.error or "Provider job failed")
        await asyncio.sleep(interval)
    else:
        raise ClipStopped("provider_error", "Polling timed out")

    await job_queue_service.update_job_status(job.id, JobStatus.UPLOADING)
    video = await provider.download_video(task.job_id, api_key)
    video_key = f"{prefix}.mp4"
    video_url = await upload_video(video, video_key)

    if await script_changed_since(runs, project_id, run_id, direction_doc):
        raise ClipStopped(SCRIPT_CHANGED, SCRIPT_CHANGED_MESSAGE, chain=False)
    if await direction_changed_since(
        runs, project_id, run_id, direction_id, storyboard_doc.get("directionDigest")
    ):
        raise ClipStopped(DIRECTION_CHANGED, DIRECTION_CHANGED_MESSAGE, chain=False)
    if await storyboard_changed_since(
        runs, project_id, run_id, direction_id, ids[3], plan_doc.get("storyboardDigest")
    ):
        raise ClipStopped(STORYBOARD_CHANGED, STORYBOARD_CHANGED_MESSAGE, chain=False)

    history = list(previous.get("history") or [])
    if previous.get("videoKey") and previous["videoKey"] != video_key:
        history.append(
            {
                "videoKey": previous["videoKey"],
                "videoUrl": previous.get("videoUrl"),
                "taskId": previous.get("seedanceTaskId"),
                "costUsd": previous.get("costUsd"),
                "drawnAt": previous.get("drawnAt"),
            }
        )
    await update_clip(
        {
            "status": "done",
            "videoKey": video_key,
            "videoUrl": video_url,
            "drawnAt": datetime.now(timezone.utc).isoformat(),
            "history": history,
            "totalTokens": total_tokens,
            "costUsd": get_seedance_token_cost(total_tokens) if total_tokens is not None else None,
            "costUnknown": total_tokens is None,
            "latencyMs": int((time.monotonic() - started) * 1000),
            "error": None,
        }
    )
    await job_queue_service.update_job_status(job.id, JobStatus.COMPLETED)
    return {"job_id": job.id, "status": "completed", "video_key": video_key}
