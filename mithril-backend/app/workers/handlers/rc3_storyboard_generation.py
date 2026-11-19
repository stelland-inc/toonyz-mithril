"""RC3 storyboard (05) handler (#982).

Orchestration only; the pure logic is `app/core/rc3_storyboard.py` and the prompt is
`app/prompts/rc3_templates.py`. One job runs 05 on the PD-approved direction with the run's
own model, checks the frames against the direction's shots, writes the storyboard doc
`projects/{projectId}/rc3Runs/{runId}/directions/{directionId}/storyboards/{jobId}`, and, when
the reply is `ready` with a clean check, queues one `RC3_FRAME` job per shot (D4).

Each LLM call is booked on the credits ledger (#1014) at its recorded token usage; booking is fail-open.
Every call's request and reply goes to S3 under
`rc3/{projectId}/{runId}/storyboard/{jobId}/`; the doc holds the payloads and the S3 keys only.
"""

import logging
from typing import Any

from app.config import get_settings
from app.core import rc3_scene_text, rc3_storyboard
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus, Rc3FrameJobSubmitRequest
from app.observability import bind_job_context
from app.prompts.rc3_templates import ACTIVE_RC3_STORYBOARD_PROMPT
from app.providers.llm import get_llm_provider
from app.services.firestore import get_job_queue_service, get_rc3_run_service, live_asset_sources
from app.workers.handlers.rc3_calls import (
    SUPPORTED_PROVIDERS,
    DIRECTION_CHANGED_MESSAGE,
    SCRIPT_CHANGED_MESSAGE,
    CallRecorder,
    RunStoppedError,
    call_stage,
    carry_frames,
    direction_changed_since,
    script_changed_since,
)

logger = logging.getLogger(__name__)
settings = get_settings()


def _scene_texts(cfg: Any, run: dict[str, Any], direction_doc: dict[str, Any]) -> dict[str, dict[str, str]] | None:
    """#1037 D9: each shot's on-screen texts now; ``None`` (no comparison) with the gate off."""
    if not cfg.rc3_scene_text_enabled:
        return None
    return rc3_scene_text.texts_by_shot(
        direction_doc.get("direction") or {}, run.get("sceneText"), run.get("script"), run.get("sourceItemRefs")
    )


async def enqueue_frame(job_id: str) -> None:
    from app.workers.tasks import process_rc3_frame_job

    await process_rc3_frame_job.kiq(job_id)


async def process_rc3_storyboard(job_id: str) -> dict:
    """Run RC3 05 for one job, write the storyboard doc, and queue the frame jobs."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[RC3-STORYBOARD] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    runs = get_rc3_run_service()
    project_id = job.project_id
    run_id = job.rc3_run_id or ""
    direction_id = job.rc3_direction_id or ""

    async def update_storyboard(fields: dict[str, Any]) -> None:
        await runs.update_storyboard(project_id, run_id, direction_id, job_id, fields)

    recorder = CallRecorder(f"rc3/{project_id}/{run_id}/storyboard/{job_id}", update_storyboard, job=job)

    async def fail(code: str, message: str) -> dict:
        await update_storyboard({"status": "failed", "error": {"stage": None, "message": message}})
        await job_queue_service.fail_job(job_id, code, message, retryable=False)
        return {"job_id": job_id, "status": "failed", "error": message}

    # Any exception the steps below do not handle themselves must still end the job and its
    # doc as failed. The task wrapper only logs, so without this a crash left the job
    # GENERATING and the doc in progress, and the stage loaded forever.
    async def steps() -> dict:
        run = await runs.get_run(project_id, run_id) if run_id else None
        direction_doc = (
            await runs.get_direction(project_id, run_id, direction_id) if direction_id else None
        )
        storyboard_doc = (
            await runs.get_storyboard(project_id, run_id, direction_id, job_id)
            if direction_id
            else None
        )
        if not run or not direction_doc or not storyboard_doc:
            return await fail("invalid_request", "RC3 run, direction or storyboard document not found")
        if not direction_doc.get("direction") or not run.get("script"):
            return await fail("invalid_request", "The direction has no shots to draw")

        model_info = run.get("model") or {}
        provider_id = model_info.get("provider")
        model = model_info.get("model")
        if not provider_id or not model:
            return await fail("invalid_request", "The run does not record the model that wrote it")
        if provider_id not in SUPPORTED_PROVIDERS:
            return await fail(
                "invalid_request",
                f"RC3 storyboard supports gemini and anthropic only; the run used {provider_id!r}",
            )
        api_key = settings.gemini_api_key or ""
        if not api_key:
            return await fail("invalid_request", "No Gemini API key configured")

        profile = storyboard_doc.get("providerProfile") or rc3_storyboard.image_provider_profile(
            rc3_storyboard.DEFAULT_ASPECT
        )

        state_machine = JobStateMachine(job_id, job.status)
        state_machine.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)

        await update_storyboard({"model": {"provider": provider_id, "model": model}})

        try:
            reply = await call_stage(
                recorder,
                provider=get_llm_provider(provider_id),
                provider_id=provider_id,
                model=model,
                api_key=api_key,
                template=ACTIVE_RC3_STORYBOARD_PROMPT,
                stage="rc3_storyboard",
                schema_name="storyboard",
                file_name="05_storyboard.json",
                payload=rc3_storyboard.storyboard_payload(run, direction_doc, profile),
            )
        except RunStoppedError as stop:
            await job_queue_service.fail_job(job_id, "provider_error", str(stop), retryable=False)
            return {"job_id": job_id, "status": "failed", "error": str(stop)}

        if await script_changed_since(runs, project_id, run_id, direction_doc):
            return await fail("invalid_request", SCRIPT_CHANGED_MESSAGE)
        if await direction_changed_since(
            runs, project_id, run_id, direction_id, storyboard_doc.get("directionDigest")
        ):
            return await fail("invalid_request", DIRECTION_CHANGED_MESSAGE)

        issues = reply["issues"]
        if reply["payload"] is None:
            await update_storyboard({"status": reply["status"], "issues": issues})
            await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
            return {"job_id": job_id, "status": "completed", "storyboard_status": reply["status"]}

        storyboard = reply["payload"]
        check_errors = rc3_storyboard.check_frames(
            storyboard,
            direction_doc["direction"],
            int(profile.get("reference_limit") or 0),
            direction_doc.get("assets") or [],
        )
        await update_storyboard(
            {
                "status": reply["status"],
                "storyboard": storyboard,
                "issues": issues,
                "checkErrors": check_errors,
                "storyboardDigest": rc3_storyboard.storyboard_digest(storyboard),
                # #1027 S4: the direction text each frame read; a later shot edit shows as a note.
                "shotDirections": rc3_storyboard.shot_directions(direction_doc["direction"]),
            }
        )

        queued: list[str] = []
        failed_to_queue: list[str] = []
        carried: list[str] = []
        if reply["status"] == "ready" and not check_errors:
            # #1027 S14: an approved frame whose inputs are byte-identical is copied, not redrawn.
            try:
                carried = await carry_frames(
                    runs,
                    project_id,
                    run_id,
                    direction_id,
                    job_id,
                    {**storyboard_doc, "storyboard": storyboard, "storyboardDigest": rc3_storyboard.storyboard_digest(storyboard)},
                    await live_asset_sources(runs, project_id, direction_doc),
                    scene_texts=_scene_texts(settings, run, direction_doc),
                )
            except Exception:
                logger.warning(f"[RC3-STORYBOARD] {job_id} carry-over failed", exc_info=True)
            for order, frame in enumerate(storyboard["frames"]):
                shot_id = frame["shot_id"]
                if shot_id in carried:
                    continue
                try:
                    frame_job = await job_queue_service.create_rc3_frame_job(
                        Rc3FrameJobSubmitRequest(
                            project_id=project_id,
                            run_id=run_id,
                            direction_id=direction_id,
                            storyboard_id=job_id,
                            shot_id=shot_id,
                        ),
                        job.user_id,
                    )
                    await enqueue_frame(frame_job.id)
                    queued.append(shot_id)
                except Exception as exc:
                    logger.exception(f"[RC3-STORYBOARD] Could not queue frame for shot {shot_id}")
                    failed_to_queue.append(shot_id)
                    # Leave a visible failed frame so the PD can redraw it.
                    await runs.upsert_frame(
                        project_id,
                        run_id,
                        direction_id,
                        job_id,
                        shot_id,
                        {
                            "order": order,
                            "status": "failed",
                            "error": f"Could not queue the frame job: {exc}",
                        },
                    )

        await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
        return {
            "job_id": job_id,
            "status": "completed",
            "storyboard_status": reply["status"],
            "check_errors": check_errors,
            "frames_queued": queued,
            "frames_carried": carried,
            "frames_not_queued": failed_to_queue,
        }

    try:
        return await steps()
    except Exception as exc:
        logger.exception(f"[RC3-STORYBOARD] Job {job_id} crashed: {exc}")
        return await fail("internal_error", f"{type(exc).__name__}: {exc}")
