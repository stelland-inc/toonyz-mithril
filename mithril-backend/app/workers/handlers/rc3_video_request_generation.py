"""RC3 video request (06) handler (#983).

Orchestration only; the pure logic is `app/core/rc3_video.py` and the prompt is
`app/prompts/rc3_templates.py`. One job builds the generation plan on the PD-approved
storyboard, checks it (a plan with errors stops here, before any LLM call), runs 06 with the
run's own model, checks the reply against the plan, and writes the plan doc
`projects/{projectId}/rc3Runs/{runId}/directions/{directionId}/storyboards/{storyboardId}/videoPlans/{jobId}`.

Clips are not started here: the admin presses Generate on a `ready` plan (D8).

#1030 D2-D5: with RC3 dialogue on, every shot with dialogue is measured (the same ElevenLabs
syntheses its clip will ship, cached in S3) and raised to the smallest length its dialogue fits
before `fill_to_target`; a shot that fits no length stops the plan with `DIALOGUE_TOO_LONG`
before 06. Fresh TTS is booked on the ledger against this job (#1014).
Each LLM call is booked on the credits ledger (#1014) at its recorded token usage; booking is fail-open.
Every call's request and reply goes to S3 under
`rc3/{projectId}/{runId}/video/{jobId}/`; the doc holds the payloads and the S3 keys only.
"""

import asyncio
import logging
import shutil
import tempfile
from typing import Any

from app.config import get_settings
from app.core import lipsync_warp, rc3_dialogue, rc3_scene_text, rc3_video
from app.core.dialogue_mux import record_tts_credit
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.prompts.rc3 import contracts
from app.prompts.rc3_templates import ACTIVE_RC3_VIDEO_REQUEST_PROMPT
from app.providers.llm import get_llm_provider
from app.services.firestore import (
    get_job_queue_service,
    get_rc3_run_service,
    live_asset_sources,
)
from app.services.lipsync_media import FfmpegMedia
from app.workers.handlers import rc3_lipsync
from app.workers.handlers.rc3_calls import (
    DIRECTION_CHANGED_MESSAGE,
    SCRIPT_CHANGED_MESSAGE,
    STORYBOARD_CHANGED_MESSAGE,
    SUPPORTED_PROVIDERS,
    CallRecorder,
    RunStoppedError,
    call_stage,
    carry_clips,
    direction_changed_since,
    script_changed_since,
    storyboard_changed_since,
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

# ElevenLabs calls in flight at once while measuring a plan's dialogue (#1030 plan step 5).
MEASURE_CONCURRENCY = 5
NO_ELEVENLABS_KEY_MESSAGE = "ElevenLabs key missing"


async def measure_dialogue(
    *,
    project_id: str,
    plan_doc: dict[str, Any],
    script: dict[str, Any],
    direction: dict[str, Any],
    api_key: str,
    on_tts: rc3_lipsync.OnTts | None,
) -> dict[str, rc3_lipsync.Measure]:
    """shot_id -> what its dialogue measures, for every shot with a spoken line (#1030 D3).

    One plan job per shot (`VJ-{shot_id}`), so a shot's dialogue is its own beats. Raises on an
    ElevenLabs error: a plan whose dialogue cannot be measured is not built.
    """
    jobs = [
        {"job_id": f"VJ-{shot['shot_id']}", "shot_ids": [shot["shot_id"]]}
        for shot in direction.get("shots") or []
    ]
    media = FfmpegMedia()
    gate = asyncio.Semaphore(MEASURE_CONCURRENCY)
    tmp_root = tempfile.mkdtemp(prefix="rc3plan_dlg_")

    async def one(job: dict[str, Any]) -> tuple[str, rc3_lipsync.Measure] | None:
        found = rc3_dialogue.shot_lines(job, direction, script)
        if found["mode"] is None:
            return None
        lines = await rc3_lipsync.voiced_lines(project_id, found)
        tag = lipsync_warp.delivery_tag(rc3_lipsync.delivery_override(plan_doc, job), None)
        shot_id = job["shot_ids"][0]
        tmpdir = tempfile.mkdtemp(prefix=f"{shot_id}_", dir=tmp_root)
        async with gate:
            measured = await rc3_lipsync.measure(
                project_id=project_id,
                mode=found["mode"],
                lines=lines,
                tag=tag,
                api_key=api_key,
                tmpdir=tmpdir,
                media=media,
                on_tts=on_tts,
            )
        measured.beat_ids = [line["beat_id"] for line in found["lines"]]
        return shot_id, measured

    try:
        results = await asyncio.gather(*(one(job) for job in jobs))
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    return dict(r for r in results if r)


def dialogue_minimums(
    measured: dict[str, rc3_lipsync.Measure],
) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """``(minimums, too_long)``: each shot's smallest fitting length (D4), and the D5 list."""
    minimums: dict[str, int] = {}
    too_long: list[dict[str, Any]] = []
    for shot_id, m in measured.items():
        length = rc3_dialogue.min_length(
            m.mode, m.v3_sec, m.v2_secs, stretch_max=settings.lipsync_stretch_max
        )
        if length is None:
            line_sec, limit_sec = rc3_dialogue.too_long_detail(
                m.mode, m.v3_sec, m.v2_secs, stretch_max=settings.lipsync_stretch_max
            )
            too_long.append(
                {
                    "shotId": shot_id,
                    "beatIds": list(m.beat_ids),
                    "lineSec": round(line_sec, 2),
                    "limitSec": round(limit_sec, 2),
                }
            )
        else:
            minimums[shot_id] = length
    return minimums, too_long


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
        sources = await live_asset_sources(runs, project_id, direction_doc)
        if not rc3_video.storyboard_approved(storyboard_doc, frames, sources):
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
        brief = rc3_video.brief_overlay(run.get("brief"), plan_doc.get("budgetUsd") or 0)
        snapped = rc3_video.shot_lengths(script, direction)

        # #1030 D2-D5: dialogue minimums before fill_to_target; too long stops before 06.
        measured: dict[str, rc3_lipsync.Measure] = {}
        if settings.rc3_dialogue_lipsync_enabled and any(
            rc3_dialogue.shot_lines(
                {"shot_ids": [shot["shot_id"]]}, direction, script
            )["mode"]
            for shot in direction.get("shots") or []
        ):
            eleven_key = settings.elevenlabs_api_key
            if not eleven_key:
                return await fail("invalid_request", NO_ELEVENLABS_KEY_MESSAGE)

            async def book_tts(characters: int) -> None:
                await record_tts_credit(job, characters)

            measured = await measure_dialogue(
                project_id=project_id,
                plan_doc=plan_doc,
                script=script,
                direction=direction,
                api_key=eleven_key,
                on_tts=book_tts,
            )
        minimums, too_long = dialogue_minimums(measured)
        if too_long:
            return await fail(
                "invalid_request",
                f"{rc3_video.DIALOGUE_TOO_LONG}: "
                + ", ".join(
                    f"{t['shotId']} ({t['lineSec']}s, limit {t['limitSec']}s)" for t in too_long
                ),
                {"dialogueTooLong": too_long, "planChecks": [rc3_video.DIALOGUE_TOO_LONG]},
            )
        raised, _ = rc3_video.apply_dialogue_minimums(snapped, minimums)
        lengths, lengths_filled = rc3_video.fill_to_target(
            raised,
            rc3_video.shot_shares(script, direction),
            brief.get("target_duration_sec"),
        )
        dialogue_fit = {
            shot_id: {
                "mode": m.mode,
                "lineSec": round(m.need_sec, 2),
                "plannedSec": snapped[shot_id],
                # The dialogue's own minimum; lengthSec can be higher when the target fill
                # lengthened the shot too, so "lengthened for dialogue" reads minSec > plannedSec.
                "minSec": minimums[shot_id],
                "lengthSec": lengths[shot_id],
            }
            for shot_id, m in measured.items()
            if shot_id in lengths
        }
        plan = rc3_video.build_plan(script, direction, lengths)
        plan_errors, waived = rc3_video.plan_errors(
            plan,
            brief,
            script,
            direction,
            plan_doc.get("aspectRatio") or rc3_video.DEFAULT_ASPECT,
            plan_doc.get("frameAspectRatio"),
        )
        total_sec = sum(j["request_duration_sec"] for j in plan["jobs"])
        await update_plan(
            {
                "plan": plan,
                "brief": brief,
                "planChecks": plan_errors,
                "waived": waived,
                "totalSec": total_sec,
                "targetSec": brief.get("target_duration_sec"),
                # #1027 S6: what 06 read for each shot; a later beat or shot edit shows as a note.
                "shotContexts": rc3_video.shot_contexts(script, direction, plan, brief),
                # Shots lengthened to reach the target, with their snapped length before (D3).
                "lengthsFilled": lengths_filled,
                # #1030 R7: per dialogue shot, what was measured and the length it got.
                "dialogueFit": dialogue_fit or None,
                "dialogueTooLong": None,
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

        await update_plan({"model": {"provider": provider_id, "model": model}})

        try:
            reply = await call_stage(
                recorder,
                provider=get_llm_provider(provider_id),
                provider_id=provider_id,
                model=model,
                api_key=api_key,
                template=ACTIVE_RC3_VIDEO_REQUEST_PROMPT,
                stage="rc3_video_request",
                schema_name="generation",
                file_name="06_video_request.json",
                payload=rc3_video.video_payload(
                    run, direction_doc, storyboard_doc["storyboard"], brief, plan
                ),
            )
        except RunStoppedError as stop:
            await job_queue_service.fail_job(job_id, "provider_error", str(stop), retryable=False)
            return {"job_id": job_id, "status": "failed", "error": str(stop)}

        if await script_changed_since(runs, project_id, run_id, direction_doc):
            return await fail("invalid_request", SCRIPT_CHANGED_MESSAGE)
        # #1027: the plan pinned the direction's digest when it was created. The parent
        # storyboard's own pin is older (a shot edit leaves it current) and would always differ.
        if await direction_changed_since(
            runs, project_id, run_id, direction_id, plan_doc.get("directionDigest")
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
        # #1027 S15: a current clip of an earlier plan with identical inputs is copied, not re-rendered.
        carried: list[str] = []
        try:
            carried = await carry_clips(
                runs, project_id, run_id, direction_id, storyboard_id, job_id,
                {**plan_doc, "plan": plan, "generation": reply["payload"]}, run, direction_doc, frames, sources,
                scene_texts=_scene_texts(settings, run, direction_doc),
            )
        except Exception:
            logger.warning(f"[RC3-VIDEO] {job_id} carry-over failed", exc_info=True)
        await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
        return {"job_id": job_id, "status": "completed", "plan_status": "ready", "clips_carried": carried}

    try:
        return await steps()
    except Exception as exc:
        logger.exception(f"[RC3-VIDEO] Job {job_id} crashed: {exc}")
        return await fail("internal_error", f"{type(exc).__name__}: {exc}")
