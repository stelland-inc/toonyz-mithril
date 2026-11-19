"""RC3 video request (06) handler (#983).

Orchestration only; the pure logic is `app/core/rc3_video.py` and the prompt is
`app/prompts/rc3_templates.py`. One job builds the generation plan on the PD-approved
storyboard, checks it (a plan with errors stops here, before any LLM call), runs 06 with the
run's own model, checks the reply against the plan, and writes the plan doc
`projects/{projectId}/rc3Runs/{runId}/directions/{directionId}/storyboards/{storyboardId}/videoPlans/{jobId}`.

Clips are not started here: the admin presses Generate on a `ready` plan (D8).
Each LLM call is booked on the credits ledger (#1014) at its recorded token usage; booking is fail-open.
Every call's request and reply goes to S3 under
`rc3/{projectId}/{runId}/video/{jobId}/`; the doc holds the payloads and the S3 keys only.
"""

import logging
from typing import Any

from app.config import get_settings
from app.core import rc3_dialogue_record, rc3_duration, rc3_env_config, rc3_video
from app.core.dialogue_mux import record_tts_credit
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.prompts.rc3 import contracts
from app.prompts.rc3_shot_budget import BUDGET_REQUEST_DURATIONS_SEC, over_target
from app.prompts.rc3_templates import video_request_template
from app.providers.llm import get_llm_provider
from app.services import rc3_places as rc3_places_service
from app.services.firestore import get_job_queue_service, get_rc3_run_service
from app.workers.handlers import rc3_lipsync
from app.workers.handlers.rc3_calls import (
    DIRECTION_CHANGED_MESSAGE,
    SCRIPT_CHANGED_MESSAGE,
    STORYBOARD_CHANGED_MESSAGE,
    SUPPORTED_PROVIDERS,
    CallRecorder,
    RunStoppedError,
    call_stage,
    direction_changed_since,
    script_changed_since,
    storyboard_changed_since,
)

logger = logging.getLogger(__name__)
settings = get_settings()


async def process_rc3_video_request(job_id: str) -> dict:
    """Run RC3 06 for one job and write the plan doc."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[RC3-VIDEO] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    runs = get_rc3_run_service()
    project_id = job.project_id
    run_id = job.rc3_run_id or ""
    direction_id = job.rc3_direction_id or ""
    storyboard_id = job.rc3_storyboard_id or ""
    ids = (project_id, run_id, direction_id, storyboard_id)

    async def update_plan(fields: dict[str, Any]) -> None:
        await runs.update_video_plan(*ids, job_id, fields)

    recorder = CallRecorder(f"rc3/{project_id}/{run_id}/video/{job_id}", update_plan, job=job)

    async def fail(code: str, message: str, plan_fields: dict[str, Any] | None = None) -> dict:
        await update_plan(
            {**(plan_fields or {}), "status": "failed", "error": {"stage": None, "message": message}}
        )
        await job_queue_service.fail_job(job_id, code, message, retryable=False)
        return {"job_id": job_id, "status": "failed", "error": message}

    # Any exception the steps below do not handle themselves must still end the job and its
    # doc as failed. The task wrapper only logs, so without this a crash left the job
    # GENERATING and the doc in progress, and the stage loaded forever.
    async def steps() -> dict:
        run = await runs.get_run(project_id, run_id) if run_id else None
        direction_doc = await runs.get_direction(project_id, run_id, direction_id) if run else None
        storyboard_doc = (
            await runs.get_storyboard(project_id, run_id, direction_id, storyboard_id)
            if direction_doc
            else None
        )
        plan_doc = await runs.get_video_plan(*ids, job_id) if storyboard_doc else None
        if not run or not direction_doc or not storyboard_doc or not plan_doc:
            return await fail("invalid_request", "RC3 run, direction, storyboard or plan document not found")
        if not direction_doc.get("direction") or not run.get("script"):
            return await fail("invalid_request", "The direction has no shots to film")

        # The submit route checked this; the PD may have redrawn a frame since it was queued.
        frames = await runs.list_frames(project_id, run_id, direction_id, storyboard_id)
        if not rc3_video.storyboard_approved(storyboard_doc, frames):
            return await fail("invalid_request", "The storyboard is no longer fully approved")

        model_info = run.get("model") or {}
        provider_id = model_info.get("provider")
        model = model_info.get("model")
        if not provider_id or not model:
            return await fail("invalid_request", "The run does not record the model that wrote it")
        if provider_id not in SUPPORTED_PROVIDERS:
            return await fail(
                "invalid_request",
                f"RC3 video request supports gemini and anthropic only; the run used {provider_id!r}",
            )
        api_key = settings.gemini_api_key or ""
        if not api_key:
            return await fail("invalid_request", "No Gemini API key configured")

        script = run["script"]
        direction = direction_doc["direction"]
        # Batch 2 shot budget: any whole 4-10 s instead of the 5/8/10 grid. Audit P1.5: 4-15 s, as
        # Seedance takes, with the planner.
        planner = settings.rc3_duration_planner_enabled
        durations = (
            rc3_duration.DURATIONS if planner
            else BUDGET_REQUEST_DURATIONS_SEC if settings.rc3_shot_budget_enabled else None
        )
        brief = rc3_video.brief_overlay(
            run.get("brief"), plan_doc.get("budgetUsd") or 0, durations
        )
        lengths = rc3_video.shot_lengths(script, direction, durations)
        voice_fields: dict[str, Any] = {}
        voice_errors: list[str] = []
        if (
            settings.rc3_voice_identity_enabled and settings.rc3_voice_bible_enabled
            and plan_doc.get("audioMode") != "silent_draft"
        ):
            # Audit P1.6 (VOX-09): every speaker needs an approved or acknowledged voice before any
            # line is measured or rendered.
            from app.core import rc3_voice_identity
            from app.workers.handlers import rc3_voices

            ack = run.get("voiceAcknowledged") or {}
            found = await rc3_voices.lookup(project_id, rc3_voice_identity.speakers(direction, script))
            blocked = rc3_voice_identity.gate(found, ack)
            voice_fields = {"voiceGate": {"speakers": list(found), "blocked": blocked}, "voiceAcknowledged": ack}
            if blocked:
                voice_errors = [rc3_voice_identity.VOICE_NOT_APPROVED]
        speech_fields: dict[str, Any] = {}
        speech_warnings: list[str] = []
        measured: dict[str, dict[str, Any]] = {}
        # E2E 2026-11-18 (L-3): a silent draft voices no line, so it measures none and pays no TTS for it.
        silent = plan_doc.get("audioMode") == "silent_draft"
        measuring = settings.rc3_speech_timing_enabled and settings.rc3_dialogue_lipsync_enabled and not silent
        if measuring and not voice_errors:
            # Batch 10: synthesize and measure each line first, then fit its shot to it.
            async def book_tts(characters: int) -> None:
                await record_tts_credit(job, characters)

            measured = await rc3_lipsync.measure_lines(
                project_id=project_id,
                plan_jobs=rc3_video.build_plan(script, direction, lengths)["jobs"],
                direction_doc=direction_doc,
                script=script,
                on_tts=book_tts,
                # E2E 2026-11-19: the voices confirmed for this run speak here as they do in the clips.
                acknowledged=run.get("voiceAcknowledged") or {},
            )
            lengthened: dict[str, int] = {}
            too_long: list[str] = []
            if not planner:
                lengths, lengthened, too_long = rc3_video.speech_lengths(
                    lengths, measured, durations, settings.lipsync_stretch_max
                )
            speech_fields = {
                "speechTiming": {
                    shot_id: {"lineSec": m["lineSec"], "lengthenedFrom": lengthened.get(shot_id)}
                    for shot_id, m in measured.items()
                },
                "speechTooLong": too_long,
            }
            speech_warnings = ["SPEECH_DOES_NOT_FIT"] if too_long else []
        duration: dict[str, Any] | None = None
        duration_errors: list[str] = []
        if planner:
            # Audit P1.5: speech first, then one solve for every shot within tolerance of the target.
            # E2E 2026-11-18 (L-1): a voiced plan sizes each dialogue shot so its clip can lip-sync the line.
            lipsync_stretch = settings.lipsync_stretch_max if settings.rc3_dialogue_lipsync_enabled and not silent else None
            duration = rc3_duration.solve(
                rc3_duration.needs(
                    direction, script, measured, rc3_video.shot_shares(script, direction), stretch_max=lipsync_stretch
                ),
                brief.get("target_duration_sec"),
            )
            lengths, lengths_filled = rc3_duration.lengths(duration), {}
            duration_errors, duration_warnings = rc3_duration.plan_codes(duration)
            estimated = [s["shotId"] for s in duration["shots"] if s["speechSource"] == "estimate"]
            if measuring and estimated and plan_doc.get("audioMode") != "silent_draft":
                # A voiceable line that could not be measured is not timed by a guess.
                duration["speech"]["missing"] = estimated
                duration_errors.append("AUDIO_MEASUREMENT_MISSING")
            elif estimated:
                duration_warnings.append("SPEECH_ESTIMATED")
            speech_warnings = speech_warnings + duration_warnings
        else:
            lengths, lengths_filled = rc3_video.fill_to_target(
                lengths,
                rc3_video.shot_shares(script, direction),
                brief.get("target_duration_sec"),
                durations,
            )
        extras: dict[str, list[str]] = {}
        dropped: dict[str, list[str]] = {}
        if settings.rc3_frame_refs_in_clip_enabled:
            # The frame's characters the shot's list lacks (listeners, POV subjects) also go to
            # the clip, so frame and clip draw from the same sheets.
            frame_assets = {
                frame.get("shot_id"): list(frame.get("asset_ids") or [])
                for frame in (storyboard_doc.get("storyboard") or {}).get("frames") or []
            }
            extras, dropped = rc3_video.frame_reference_extras(direction, frame_assets)
        plan = rc3_video.build_plan(script, direction, lengths, extras)
        plan_errors, waived = rc3_video.plan_errors(
            plan,
            brief,
            script,
            direction,
            plan_doc.get("aspectRatio") or rc3_video.DEFAULT_ASPECT,
            plan_doc.get("frameAspectRatio"),
        )
        plan_errors = plan_errors + [code for code in duration_errors + voice_errors if code not in plan_errors]
        total_sec = sum(j["request_duration_sec"] for j in plan["jobs"])
        # Warn-only (batch 2): the plan runs more than 15 % over the target.
        plan_warnings = (
            ["OVER_TARGET"]
            if settings.rc3_shot_budget_enabled and not planner
            and over_target(total_sec, brief.get("target_duration_sec"))
            else []
        ) + speech_warnings
        await update_plan(
            {
                "plan": plan,
                "brief": brief,
                "planChecks": plan_errors,
                "planWarnings": plan_warnings,
                "waived": waived,
                "totalSec": total_sec,
                "targetSec": brief.get("target_duration_sec"),
                # Shots lengthened to reach the target, with their snapped length before (D3).
                "lengthsFilled": lengths_filled,
                # Frame assets added to a shot's clip references, and those over the limit.
                "frameRefExtras": extras,
                "frameRefDropped": dropped,
                **speech_fields,
                **({"duration": duration} if duration is not None else {}),
                **voice_fields,
                # Audio V6: who speaks each line, to whom, on screen or not, and how its clip plays it.
                **(
                    {"dialogueRecord": rc3_dialogue_record.build(plan["jobs"], direction_doc, script)}
                    if settings.rc3_dialogue_director_enabled
                    else {}
                ),
            }
        )
        if plan_errors:
            return await fail(
                "invalid_request",
                "The plan failed its checks: " + ", ".join(plan_errors),
            )

        state_machine = JobStateMachine(job_id, job.status)
        state_machine.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)

        # Batch 2: per-job neighbour states and the block that tells 06 to use them.
        neighbours = settings.rc3_neighbour_context_enabled
        await update_plan(
            {"model": {"provider": provider_id, "model": model}, "neighbourContext": neighbours,
             # R0.1 (D11): the configuration this job ran with, against the one the doc was created with.
             "runConfig": rc3_env_config.run_record(plan_doc.get("envConfig"))}
        )
        # W-1 (2026-11-19): each place's fixed elements and the rule that 06 names them and never places them.
        room_sets = (
            await rc3_places_service.room_sets_for(runs, project_id, direction_doc)
            if settings.rc3_room_rules_enabled else {}
        )

        try:
            reply = await call_stage(
                recorder,
                provider=get_llm_provider(provider_id),
                provider_id=provider_id,
                model=model,
                api_key=api_key,
                template=video_request_template(neighbours, bool(room_sets)),
                stage="rc3_video_request",
                schema_name="generation",
                file_name="06_video_request.json",
                payload=rc3_video.video_payload(
                    run, direction_doc, storyboard_doc["storyboard"], brief, plan, neighbours, room_sets
                ),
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
        if await storyboard_changed_since(
            runs, project_id, run_id, direction_id, storyboard_id, plan_doc.get("storyboardDigest")
        ):
            return await fail("invalid_request", STORYBOARD_CHANGED_MESSAGE)

        issues = reply["issues"]
        if reply["status"] != "ready":
            await update_plan(
                {"status": reply["status"], "generation": reply["payload"], "issues": issues}
            )
            await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
            return {"job_id": job_id, "status": "completed", "plan_status": reply["status"]}

        reply_errors = contracts.check_generation_response(reply, plan)
        if reply_errors:
            await update_plan(
                {
                    "status": "failed",
                    "generation": reply["payload"],
                    "issues": issues,
                    "error": {"stage": "06", "message": "Reply does not match the plan: " + ", ".join(reply_errors)},
                }
            )
            await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
            return {"job_id": job_id, "status": "completed", "plan_status": "failed", "reply_errors": reply_errors}

        await update_plan({"status": "ready", "generation": reply["payload"], "issues": issues})
        await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
        return {"job_id": job_id, "status": "completed", "plan_status": "ready"}

    try:
        return await steps()
    except Exception as exc:
        logger.exception(f"[RC3-VIDEO] Job {job_id} crashed: {exc}")
        return await fail("internal_error", f"{type(exc).__name__}: {exc}")
