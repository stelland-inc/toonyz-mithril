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
import json
import logging
import shutil
import tempfile
from typing import Any

from app.config import get_settings
from app.core import (
    lipsync_warp,
    rc3_camera_side,
    rc3_dialogue,
    rc3_dialogue_record,
    rc3_door_hands_off,
    rc3_duration,
    rc3_env_config,
    rc3_handoff_carry,
    rc3_key_shots,
    rc3_scene_text,
    rc3_script,
    rc3_step5_request_fixes,
    rc3_video,
    rc4_approved_clip,
    rc4_approved_look,
    rc4_clip_joins,
    rc4_clip_story,
    rc4_fact_gate,
    rc4_place_names,
    rc4_record_voice,
    rc4_shot_agreement,
    rc4_staging_versions,
    rc4_video_plan_look,
)
from app.core import rc3_request_record as rc3_request_record_core
from app.core.dialogue_mux import record_tts_credit
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.prompts import rc3_shot_facts as facts_prompts
from app.prompts import rc4_clip_story as story_prompts
from app.prompts.rc3 import contracts
from app.prompts.rc3_shot_budget import BUDGET_REQUEST_DURATIONS_SEC, over_target
from app.prompts.rc3_templates import video_request_template
from app.providers.llm import get_llm_provider
from app.services import rc3_places as rc3_places_service
from app.services import rc3_request_record, rc3_video_keyframes, rc4_step3_staleness
from app.services import rc4_cast_context as rc4_cast_context_service
from app.services import rc4_fact_gate as rc4_fact_gate_service
from app.services import rc4_record_voice as rc4_record_voice_service
from app.services import rc4_video_plan_look as rc4_video_plan_look_service
from app.services.firestore import (
    get_job_queue_service,
    get_rc3_run_service,
    live_asset_sources,
)
from app.services.lipsync_media import FfmpegMedia
from app.services.rc4_continuity import step6 as beat_step6
from app.services.s3 import download_image
from app.workers.handlers import rc3_lipsync, rc4_voice_after
from app.workers.handlers.rc3_calls import (
    DIRECTION_CHANGED_MESSAGE,
    MEDIA_PROVIDERS,
    SCRIPT_CHANGED_MESSAGE,
    STORYBOARD_CHANGED_MESSAGE,
    SUPPORTED_PROVIDERS,
    CallRecorder,
    RunStoppedError,
    book_rc3_cost,
    call_stage,
    carry_clips,
    direction_changed_since,
    ledger_scope,
    script_changed_since,
    stage_route,
    storyboard_changed_since,
)

logger = logging.getLogger(__name__)
settings = get_settings()


def _scene_texts(run: dict[str, Any], direction_doc: dict[str, Any]) -> dict[str, dict[str, str]]:
    """#1037 D9: each shot's on-screen texts now."""
    return rc3_scene_text.texts_by_shot(
        direction_doc.get("direction") or {}, run.get("sceneText"), run.get("script"), run.get("sourceItemRefs")
    )

# ElevenLabs calls in flight at once while measuring a plan's dialogue (#1030 plan step 5).
MEASURE_CONCURRENCY = 5
NO_ELEVENLABS_KEY_MESSAGE = "ElevenLabs key missing"


async def _book_stt(job: Any, seconds: float) -> None:
    """#1057 stage 7 follow-up: STT and alignment while measuring lines are paid per audio hour;
    booked as an estimate, as the clip handler books its own (they were never booked here)."""
    from app.services import cost_ledger

    cost = seconds / 3600 * settings.elevenlabs_stt_usd_per_hour
    with ledger_scope(cost_ledger.job_record(
            job, provider="elevenlabs", model=settings.elevenlabs_stt_model, task="transcription", cost_usd=cost,
            estimated=True, seconds=seconds, source="rc3_stt")):
        await book_rc3_cost(job, "elevenlabs_stt", cost, estimated=True)


async def measure_dialogue(
    *,
    project_id: str,
    plan_doc: dict[str, Any],
    script: dict[str, Any],
    direction: dict[str, Any],
    api_key: str,
    on_tts: rc3_lipsync.OnTts | None,
    on_stt: rc3_lipsync.OnStt | None = None,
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
                on_stt=on_stt,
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

    async def fail(code: str, message: str, plan_fields: dict[str, Any] | None = None,
                   error_code: str | None = None) -> dict:
        # Phase B review M-4: with CC-3 on, a failure says whether it is CC-3's refusal (``errorCode``, the page's words),
        # and any other failure clears an earlier one. Off: the write is as before.
        coded = {"errorCode": error_code} if rc4_step3_staleness.enabled() or rc4_staging_versions.on() else {}
        await update_plan(
            {**(plan_fields or {}), "status": "failed", "error": {"stage": None, "message": message}, **coded}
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
        from_approved = rc4_approved_clip.enabled(settings)  # stage 6: as the clips are told (``rc4_approved_clip``)
        frames = await runs.list_frames(project_id, run_id, direction_id, storyboard_id) if from_approved else []
        if rc4_shot_agreement.enabled(settings):
            read = (direction_doc, storyboard_doc, rc3_script.entity_names(run.get("storyPack") or {}))
            direction_doc = rc4_approved_clip.loaded(*read, frames) if from_approved else rc4_shot_agreement.loaded(*read)
        if settings.rc3_place_plan_enabled:
            direction_doc = rc3_camera_side.with_stands(direction_doc)  # as the keyframes were drawn
        if from_approved:
            direction_doc = rc4_approved_clip.opened(direction_doc)

        # The submit route checked this; the PD may have redrawn a frame since it was queued.
        if not from_approved:
            frames = await runs.list_frames(project_id, run_id, direction_id, storyboard_id)
        sources = await live_asset_sources(runs, project_id, direction_doc)
        doubles_only = await rc3_places_service.doubles_only_images(runs, project_id, frames)
        staged = rc4_staging_versions.staged(direction_doc)  # stage 2F; None: nothing more is compared
        if not rc3_video.storyboard_approved(storyboard_doc, frames, sources, doubles_only=doubles_only, staged=staged):
            message = "The storyboard is no longer fully approved"
            if rc3_video._acceptance_gate()[0]:  # CD-109 (3): say which shots block and why
                summary = rc3_video.not_ready_summary(
                    rc3_video.storyboard_not_ready(
                        storyboard_doc, frames, sources, doubles_only=doubles_only, staged=staged))
                message = f"{message}. Not ready: {summary}" if summary else message
            return await fail("invalid_request", message)
        # Phase B review M-4 (CC-3, rc4_step3_staleness_enabled): a plan queued before an approved Step 3 record changed
        # is refused here, before the voices or 06 are paid for, against the job's own build. Off: nothing is read.
        stale = await rc4_step3_staleness.worker_refusal(runs, project_id, run_id, direction_id, direction_doc)
        if stale is not None:
            return await fail("invalid_request", stale, error_code=rc4_step3_staleness.STEP3_CHANGED)
        if not rc4_staging_versions.approval_stands(direction_doc):
            return await fail("invalid_request", rc4_staging_versions.NOT_APPROVED_MESSAGE,
                              error_code=rc4_staging_versions.NOT_APPROVED)
        # Fact authority, Step 6 (rc4_fact_gate_enabled): every shot's facts and every keyframe the plan would use (its
        # current picture passed the gate, from facts still current), before any paid call (the voices, 06). A hold
        # fails the plan with its tasks (``factGate``). Off: nothing is read or written.
        if settings.rc4_fact_gate_enabled:
            built, refused = await rc4_fact_gate_service.package(runs, project_id, run_id)
            fact_gate = rc4_fact_gate_service.step6_shots(
                direction_doc, storyboard_doc, frames, built=built, refused=refused, sources=sources,
                keyframe_fixes=settings.rc3_keyframe_fixes_enabled,
                state_sheets=await rc4_fact_gate_service.state_sheets_for(runs, project_id, [], always=True),
                rooms=await rc4_fact_gate_service.approved_places(project_id),
                **({"visual_facts": True} if settings.rc4_visual_facts_enabled and settings.rc4_render_contract_enabled
                   else {}))
            if fact_gate["status"] == rc4_fact_gate.HELD:
                first = next((t for t in fact_gate["tasks"] if t["level"] == rc4_fact_gate.HOLD), None)
                message = (f"{rc4_fact_gate.ERROR}: {', '.join(rc4_fact_gate.error_codes(fact_gate))}. "
                           f"{first['stepName']}: {first['message']} Nothing was planned or charged." if first else
                           f"{rc4_fact_gate.ERROR}.")
                return await fail("invalid_request", message, {"factGate": fact_gate})
            await update_plan({"factGate": fact_gate})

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
        # 06 runs where its task is routed (``stage_route``); only a call on Gemini needs the Gemini key.
        ran = stage_route("rc3_video_request", provider_id, model)
        api_key = settings.gemini_api_key or ""
        if ran.provider == "gemini" and not api_key:
            return await fail("invalid_request", "No Gemini API key configured")

        script = run["script"]
        direction = direction_doc["direction"]
        # Batch 2 shot budget: any whole 4-10 s instead of the 5/8/10 grid. Audit P1.5: 4-15 s, as
        # Seedance takes, with the planner.
        planner = settings.rc3_duration_planner_enabled
        durations = (
            rc3_duration.DURATIONS if planner
            else BUDGET_REQUEST_DURATIONS_SEC
        )
        brief = rc3_video.brief_overlay(
            run.get("brief"), plan_doc.get("budgetUsd") or 0, durations
        )
        # Stream C (rc4_beat_shot_allocation_enabled): a direction made with the beat allocation sizes its shots from the
        # seconds it allocated per scene, and the fill and trim below go by beat importance. A direction without one, or
        # the switch off: the script's split and the fill exactly as before.
        allocation = direction_doc.get("beatAllocation") if settings.rc4_beat_shot_allocation_enabled else None
        beat_roles: dict[str, dict[str, Any]] | None = None
        shares = rc3_video.shot_shares(script, direction)
        if beat_step6.usable(allocation):
            shares = beat_step6.shares(script, direction, allocation, shares)
            beat_roles = beat_step6.shot_roles(direction, allocation)
            lengths = rc3_video.shot_lengths(script, direction, durations, shares)
        else:
            lengths = rc3_video.shot_lengths(script, direction, durations)
        voice_fields: dict[str, Any] = {}
        voice_errors: list[str] = []
        # CC-7 (rc4_record_voices_enabled): the voice gate and the line measurement read the speakers' approved Step 3
        # records as the clips will (review H-1, M-2: one read, one stage rule for the gate and the voice that speaks).
        # Off: no read, as before.
        voice_facts = (await rc4_record_voice_service.facts_for(runs, project_id, run_id)
                       if rc4_record_voice_service.enabled(settings) else None)
        if (
            settings.rc3_voice_identity_enabled and settings.rc3_voice_bible_enabled
            and plan_doc.get("audioMode") != "silent_draft"
        ):
            # Audit P1.6 (VOX-09): every speaker needs an approved or acknowledged voice before any
            # line is measured or rendered.
            from app.core import rc3_voice_identity
            from app.workers.handlers import rc3_voices

            ack = run.get("voiceAcknowledged") or {}
            speakers = rc3_voice_identity.speakers(direction, script)
            with rc4_record_voice.use(voice_facts):
                found = await rc3_voices.lookup(project_id, speakers)
                missing = [speaker for speaker, profile in found.items() if profile is None]
                if missing:
                    # CD-103: a speaker the script added (no glossary entry) and with no profile gets a draft
                    # first, so the gate lists a voice the PD can approve or acknowledge. A glossary speaker
                    # stays missing, as before. No paid call; a failure leaves the gate as it read.
                    try:
                        if await rc3_voices.draft_script_voices(project_id, run, missing):
                            found = await rc3_voices.lookup(project_id, speakers)
                    except Exception:
                        logger.warning(f"[RC3-VIDEO] {job_id}: no draft voice for {missing}", exc_info=True)
            blocked = rc3_voice_identity.gate(found, ack)
            voice_fields = {"voiceGate": {"speakers": list(found), "blocked": blocked}, "voiceAcknowledged": ack}
            if blocked:
                voice_errors = [rc3_voice_identity.VOICE_NOT_APPROVED]
        speech_fields: dict[str, Any] = {}
        speech_warnings: list[str] = []
        measured: dict[str, dict[str, Any]] = {}
        # E2E 2026-11-18 (L-3): a silent draft voices no line, so it measures none and pays no TTS for it.
        silent = plan_doc.get("audioMode") == "silent_draft"
        measuring = settings.rc3_speech_timing_enabled and not silent
        if measuring and not voice_errors:
            # Batch 10: synthesize and measure each line first, then fit its shot to it.
            async def book_tts(characters: int) -> None:
                await record_tts_credit(job, characters)

            # CC-7: the lines are measured in the voices the clips will speak (the same facts as the gate above).
            with rc4_record_voice.use(voice_facts):
                measured = await rc3_lipsync.measure_lines(
                    on_stt=lambda seconds: _book_stt(job, seconds),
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
        # #1030 D2-D5: dialogue minimums before the target fill; a line too long stops before 06. The #1030
        # path only: RC4's speech timing or duration planner, or an RC4 audio switch, sizes shots its own way.
        snapped = dict(lengths)
        dialogue_measured: dict[str, rc3_lipsync.Measure] = {}
        dialogue_minimum: dict[str, int] = {}
        if (
            not silent
            and not measuring
            and not planner
            and not rc3_lipsync.rc4_audio()
            and any(
                rc3_dialogue.shot_lines({"shot_ids": [shot["shot_id"]]}, direction, script)["mode"]
                for shot in direction.get("shots") or []
            )
        ):
            eleven_key = settings.elevenlabs_api_key
            if not eleven_key:
                return await fail("invalid_request", NO_ELEVENLABS_KEY_MESSAGE)

            async def book_dialogue_tts(characters: int) -> None:
                await record_tts_credit(job, characters)

            dialogue_measured = await measure_dialogue(
                project_id=project_id,
                plan_doc=plan_doc,
                script=script,
                direction=direction,
                api_key=eleven_key,
                on_tts=book_dialogue_tts,
                on_stt=lambda seconds: _book_stt(job, seconds),
            )
            dialogue_minimum, dialogue_too_long = dialogue_minimums(dialogue_measured)
            if dialogue_too_long:
                return await fail(
                    "invalid_request",
                    f"{rc3_video.DIALOGUE_TOO_LONG}: "
                    + ", ".join(
                        f"{t['shotId']} ({t['lineSec']}s, limit {t['limitSec']}s)" for t in dialogue_too_long
                    ),
                    {"dialogueTooLong": dialogue_too_long, "planChecks": [rc3_video.DIALOGUE_TOO_LONG]},
                )
            lengths, _ = rc3_video.apply_dialogue_minimums(lengths, dialogue_minimum)
        duration: dict[str, Any] | None = None
        duration_errors: list[str] = []
        beat_fit: dict[str, Any] | None = None
        if planner:
            # Audit P1.5: speech first, then one solve for every shot within tolerance of the target.
            # E2E 2026-11-18 (L-1): a voiced plan sizes each dialogue shot so its clip can lip-sync the line.
            lipsync_stretch = settings.lipsync_stretch_max if not silent else None
            # Steps 6-7 audit, gap 6: a glance counts for its time on screen, not for the shortest clip there is.
            glance = rc3_duration.glances(direction_doc, script) if settings.rc4_on_screen_length_enabled else frozenset()
            shot_needs = rc3_duration.needs(direction, script, measured, shares, stretch_max=lipsync_stretch, glance=glance,
                                            laid_after=not silent and rc4_voice_after.core.enabled(settings),
                                            action_time=settings.rc4_action_time_enabled)
            if beat_roles is not None:
                shot_needs = beat_step6.weigh_needs(shot_needs, beat_roles)  # Stream C: minor first, climax kept
            duration = rc3_duration.solve(shot_needs, brief.get("target_duration_sec"))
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
        elif beat_roles is not None:
            # Stream C: fill to the target by importance, and trim back to it, minor first, never the climax or
            # resolution, never below a line's need or the target.
            before_total = sum(lengths.values())
            # Every spoken line's need is a floor (measured, the #1030 minimum, else its text estimate); a silent draft
            # voices no line, so only the measured and #1030 floors (none) apply.
            floors = beat_step6.speech_floors(
                measured, durations, settings.lipsync_stretch_max, dialogue_minimum,
                **({} if silent else {"direction": direction, "script": script,
                                      "action_time": settings.rc4_action_time_enabled}))
            lengths, lengths_filled, lengths_trimmed, held = beat_step6.fit(
                lengths, shares, beat_roles, brief.get("target_duration_sec"), durations, floors)
            beat_fit = beat_step6.fit_record(before_total, lengths, brief.get("target_duration_sec"), lengths_filled,
                                             lengths_trimmed, held, beat_roles)
        else:
            lengths, lengths_filled = rc3_video.fill_to_target(
                lengths,
                rc3_video.shot_shares(script, direction),
                brief.get("target_duration_sec"),
                durations,
            )
        dialogue_fit = {
            shot_id: {
                "mode": m.mode,
                "lineSec": round(m.need_sec, 2),
                "plannedSec": snapped[shot_id],
                # The dialogue's own minimum; lengthSec can be higher when the target fill
                # lengthened the shot too, so "lengthened for dialogue" reads minSec > plannedSec.
                "minSec": dialogue_minimum[shot_id],
                "lengthSec": lengths[shot_id],
            }
            for shot_id, m in dialogue_measured.items()
            if shot_id in lengths and shot_id in snapped
        }
        extras: dict[str, list[str]] = {}
        dropped: dict[str, list[str]] = {}
        frame_assets: dict[str, list[str]] = {}
        if settings.rc3_frame_refs_in_clip_enabled:
            # The frame's characters the shot's list lacks (listeners, POV subjects) also go to
            # the clip, so frame and clip draw from the same sheets.
            frame_assets = {
                frame.get("shot_id"): list(frame.get("asset_ids") or [])
                for frame in (storyboard_doc.get("storyboard") or {}).get("frames") or []
            }
        if from_approved:
            # Who only comes in during the shot is in no list of its picture: where Direction left them out of the shot's own list too, the
            # clip had to make up their looks (a stored story, 2026-12-29). First in line where not all fit: the picture shows the others.
            for shot_id, late in rc4_approved_clip.late_sheets(direction_doc, sources).items():
                frame_assets[shot_id] = [*late, *frame_assets.get(shot_id, [])]
        if frame_assets:
            extras, dropped = rc3_video.frame_reference_extras(direction, frame_assets)
        if dropped:
            logger.warning("[RC3-VIDEO-REQUEST] No room for the pictures of: %s", dropped)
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
            if not planner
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
                # #1027 S6: what 06 read for each shot; a later beat or shot edit shows as a note. Only with #1027 on.
                **({"shotContexts": rc3_video.shot_contexts(script, direction, plan, brief)} if settings.rc3_per_shot_currency_enabled else {}),
                # Shots lengthened to reach the target, with their snapped length before (D3).
                "lengthsFilled": lengths_filled,
                # Frame assets added to a shot's clip references, and those over the limit.
                "frameRefExtras": extras,
                "frameRefDropped": dropped,
                **speech_fields,
                **({"duration": duration} if duration is not None else {}),
                # Stream C: how the plan was brought to the target by beat importance (with the beat allocation only).
                **({"beatFit": beat_fit} if beat_fit is not None else {}),
                **voice_fields,
                # Audio V6: who speaks each line, to whom, on screen or not, and how its clip plays it.
                **(
                    # CC-7 (L-3): each line names its speaker's approved record and state (switch on only).
                    {"dialogueRecord": rc3_dialogue_record.build(plan["jobs"], direction_doc, script,
                                                                 **({"voices": voice_facts} if voice_facts else {}))}
                    if settings.rc3_dialogue_director_enabled
                    else {}
                ),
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
        # C-08 (D9, the 06 part): each shot's approved keyframe, as a reference the 06 model sees (a provider that takes
        # pictures: ``MEDIA_PROVIDERS``). Off, or with nothing to attach, the payload and the call are exactly as before.
        keyframes: dict[str, Any] = {"input": None, "media": [], "sent": []}
        if settings.rc4_video_request_keyframes_enabled:
            if ran.provider in MEDIA_PROVIDERS:
                keyframes = await rc3_video_keyframes.gather(
                    plan, frames, storyboard_doc, sources, download=download_image, doubles_only=doubles_only,
                    staged=staged)
                keyframe_record = keyframes["record"]
            else:
                keyframe_record = {"version": rc3_video.KEYFRAME_INPUT_VERSION, "sent": [],
                                   "notSent": "provider", "provider": ran.provider}
            await update_plan({"keyframeInput": keyframe_record})
        template = video_request_template(neighbours, bool(room_sets))
        # CD-106 (the 06 half; rc3_handoff_carry_enabled, with the scene graph): the plan's shots' facts from the walked
        # scene graph, with their block, last. A pure stamped read before anything is paid (fails closed with the
        # stamped readers off). Off, or with no current stamped graph, nothing is read and the request is unchanged.
        facts: list[dict[str, Any]] = []
        fixes: dict[str, Any] | None = None  # S2-A: the fixes' record while they apply (None: off)
        if settings.rc3_handoff_carry_enabled and settings.rc3_scene_graph_enabled:
            # Fix pass R-1: a scene the engine could not walk is left out (and recorded), never a failed job; R-5: each
            # shot's door by its place set's own name.
            skipped: list[dict[str, Any]] = []
            # S2-A A2/A3 (rc3_step5_request_fixes_enabled, with CD-109 on): as the storyboard job's facts.
            with rc3_step5_request_fixes.applied(rc3_step5_request_fixes.enabled(settings),
                                                 hands_off=rc3_door_hands_off.enabled(settings)) as fixes:
                rc3_step5_request_fixes.prime(direction_doc)  # fix pass H-1: what each scene carries
                facts = rc3_handoff_carry.shot_facts(
                    # The approved places' own names for staging's zones, as 05, the keyframes and the clips are sent.
                    rc4_place_names.named(direction_doc, await rc4_fact_gate_service.approved_places(project_id))
                    if settings.rc4_fact_gate_enabled else direction_doc, [sid for job in plan["jobs"] for sid in job["shot_ids"]],
                    keyframe_fixes=settings.rc3_keyframe_fixes_enabled, room_sets=room_sets, skipped=skipped)
                if settings.rc4_story_in_clips_enabled:  # here, where an object is called what the facts call it
                    facts = rc4_clip_story.facts_as_approved(
                        facts, direction_doc, rc3_script.entity_names(run.get("storyPack") or {}),
                        **({"later_in": rc4_approved_clip.later_in} if from_approved else {}))
                    if from_approved:
                        facts = rc4_approved_clip.facts(facts, direction_doc)
            await update_plan({"shotFacts": {"shots": [f["shot_id"] for f in facts], "skipped": skipped,
                                             **({"transient": rc3_step5_request_fixes.dropped(fixes)}
                                                if fixes is not None else {})}})
        if facts:
            template = facts_prompts.video_request(template)
            if fixes is not None:
                template = facts_prompts.door_block(template)  # S2-A fix pass M-4
                if rc3_door_hands_off.in_facts(facts):
                    template = facts_prompts.hands_off(template)  # hands off the door: what blocked_with means
        look_assets: dict[str, Any] = {}
        if settings.rc4_video_plan_look_enabled:
            # CC-6: each character described by its approved Step 3 look (C-12's words), not its Korean sheet line;
            # asset IDs unchanged. A refused or failed read leaves every description as it was. Off: nothing is read.
            # Review M-1: the plan's scenes, so a character whose look changes in one of them is sent its identity only.
            plan_scenes = list(dict.fromkeys(
                s for s in (rc4_approved_look.scene_of(direction_doc, sid)
                            for job in plan["jobs"] for sid in job["shot_ids"]) if isinstance(s, str)))
            looks_answer = await rc4_video_plan_look_service.plan_looks_for(runs, project_id, run_id, plan_scenes)
            assets_for_06, look_record = rc4_video_plan_look.with_record_looks(
                direction_doc["assets"], looks_answer, direction_doc.get("assetSources"))
            cast_fields: dict[str, Any] = {}
            if settings.rc4_cast_context_enabled and look_record.get("refused") is None and look_record.get("sent"):
                # CC-4 (review H-1, H-2): only when CC-6 sent looks, exactly whom it sent them for, with their approved
                # versions and a digest of the descriptions 06 got, before 06 is called. Phase B review L-6: in the same
                # write as videoPlanLook (``for_sent`` never raises), not a second write after the paid measurement.
                sent_assets = {s.get("assetId") for s in look_record["sent"]}
                cast_fields["castContext"] = await rc4_cast_context_service.for_sent(
                    runs, project_id, run_id, "video_plan", [s.get("aliasOf") or s.get("id") for s in look_record["sent"]],
                    {a.get("asset_id"): a.get("description") for a in assets_for_06
                     if isinstance(a, dict) and a.get("asset_id") in sent_assets})
            await update_plan({"videoPlanLook": look_record, **cast_fields})
            look_assets = {"assets": assets_for_06}  # nothing sent: the same assets, item for item
        story: dict[str, Any] = {}
        retold = storyboard_doc["storyboard"]
        if settings.rc4_story_in_clips_enabled:
            # Step 6 story audit, part 1: the clip carries the approved words; 06 says the same in English, whole.
            template = story_prompts.video_request(template)
            story["shot_intent"] = rc3_key_shots.shot_intent(direction_doc)
            # 06 retells the approved words, so it is given no other model's retelling of the picture (nor, above, a fact
            # that contradicts them).
            retold = rc4_clip_story.own_words_only(retold, direction_doc)
        if settings.rc4_clip_joins_enabled:
            # Part 2: a shot that plays on at the same place and time has a neighbour, whatever the scene number.
            story["going_on"] = rc4_clip_joins.going_on(direction_doc, run.get("script"), run.get("sceneTimelineOverrides"))
            await update_plan({"goingOn": story["going_on"]})
        payload = rc3_video.video_payload(
            run, direction_doc, retold, brief, plan, neighbours, room_sets,
            **({"keyframes": keyframes["input"]} if keyframes["input"] else {}),
            **({"shot_facts": facts} if facts else {}),
            **look_assets,
            **story,
        )
        if keyframes["input"] and settings.rc4_request_record_enabled:
            # C-04 (K-5): the 06 request with its keyframes, recorded just before it is sent (fail-open).
            request_record = await rc3_request_record.record(
                kind=rc3_request_record_core.VIDEO_REQUEST, job_id=job_id, model=model,
                instruction=template.render() + rc3_request_record_core.TEXT_SEPARATOR
                + json.dumps(payload, ensure_ascii=False),
                references=[rc3_request_record_core.reference(
                    k["bytes"], role="keyframe", asset_id=f"FRAME:{k['shotId']}", label=k["shotId"],
                    address=k["imageUrl"], source_version=k["imageKey"]) for k in keyframes["sent"]],
                ids={"projectId": project_id, "runId": run_id, "directionId": direction_id,
                     "storyboardId": storyboard_id, "planId": job_id},
                switch_state=rc3_request_record_core.switches(settings),
            )
            await update_plan({"requestRecord": request_record})

        try:
            reply = await call_stage(
                recorder,
                provider=get_llm_provider(provider_id),
                provider_id=provider_id,
                model=model,
                api_key=api_key,
                template=template,
                stage="rc3_video_request",
                schema_name="generation",
                file_name="06_video_request.json",
                payload=payload,
                **({"media": keyframes["media"]} if keyframes["input"] else {}),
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
            # Only with #1027 on (merge of integration/rc4-redesign, owner decision 2026-11-24).
            carried = [] if not settings.rc3_per_shot_currency_enabled else await carry_clips(
                runs, project_id, run_id, direction_id, storyboard_id, job_id,
                {**plan_doc, "plan": plan, "generation": reply["payload"]}, run, direction_doc, frames, sources,
                scene_texts=_scene_texts(run, direction_doc),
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
