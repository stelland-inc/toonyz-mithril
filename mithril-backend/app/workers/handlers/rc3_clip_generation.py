"""RC3 clip handler (#983).

Orchestration only; the pure logic is `app/core/rc3_video.py`. One job generates one shot's
silent clip: the shot's approved frame is reference slot 1 and the sheets of its assets follow,
the `provider_prompt` from the `ready` plan goes out as written, audio is off (D4-D6).

``SeedanceProvider`` is called directly; A's video job and its clip docs are not touched. Every
completed render is booked on the credits ledger (#1014) as soon as its poll returns, at the
token cost, or at a duration estimate flagged ``estimated`` when Seedance sent no token count;
the clip doc's own ``costUsd`` (and so the cap) is unchanged. The clip doc is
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

#1030: with RC3 dialogue on, every spoken line ships. One known speaker is lip-synced (#1009),
else muxed; several speakers or an unknown one (``MuxOnly``) render silent with every line in
the prompt and are muxed in their own voices. Nothing renders when the dialogue cannot fit even
sped up 1.15x (``LINE_TOO_LONG``) or the ElevenLabs key is missing (``ELEVENLABS_KEY_MISSING``).
"""

import asyncio
import contextlib
import contextvars
import copy
import functools
import logging
import os
import shutil
import tempfile
import time
from collections.abc import Awaitable
from datetime import UTC, datetime
from typing import Any

import httpx

from app.config import get_settings
from app.core import (
    clip_checks,
    dialogue_mux,
    lipsync_warp,
    provider_text,
    rc3_audio_qa,
    rc3_background_binding,
    rc3_binding,
    rc3_camera_side,
    rc3_dialogue,
    rc3_door_hands_off,
    rc3_env_config,
    rc3_env_trace,
    rc3_frame_prompt,
    rc3_handoff_carry,
    rc3_identity,
    rc3_language,
    rc3_places,
    rc3_reference_budget,
    rc3_scene_graph,
    rc3_script,
    rc3_shot_spec,
    rc3_staging_status,
    rc3_state_refs,
    rc3_step4_words,
    rc3_step5_request_fixes,
    rc3_video,
    rc3_visual_qa,
    rc3_voice_identity,
    rc3_step3_approvers,
    rc3_voices,
    rc4_approved_acting,
    rc4_clip_joins,
    rc4_clip_review_words,
    rc4_clip_story,
    rc4_sound_plan,
    rc4_close_look,
    rc4_end_picture,
    rc4_fact_gate,
    rc4_line_acting,
    rc4_object_look,
    rc4_place_names,
    rc4_render_contract,
    rc4_shot_agreement,
    rc4_staging_versions,
    rc4_unseen_face,
    rc4_voice_sync,
    story_abilities,
)
from app.core import rc3_native_audio as native_core
from app.core import rc4_approved_clip, rc4_auto_remake, rc4_clip_sleeves, rc4_compact_prompt, rc4_first_frame_voice, rc4_mouth_voice, rc4_record_names, rc4_record_voice
from app.core.dialogue_mux import record_tts_credit
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus, Rc3ClipJobSubmitRequest
from app.models.provider import VideoSubmitRequest
from app.observability import bind_job_context
from app.prompts.rc3_shot_rules import (
    NO_LETTERING,
    NOBODY_SPEAKS,
    ONE_CONTINUOUS_SHOT,
    named_speak_prompt,
)
from app.providers.seedance import SEEDANCE_MODEL, SeedanceProvider
from app.core import credit_limit
from app.runtime import progress
from app.runtime.errors import STATE_UNAVAILABLE
from app.core import rc3_request_record as rc3_request_record_core
from app.services import provider_readiness, rc3_approved_rooms, rc3_identity_assets, rc3_neighbours, rc3_request_record
from app.services import rc4_approved_look, rc4_identity_records, rc4_render_pins
from app.services import rc4_record_names as rc4_record_names_service
from app.services import rc4_record_voice as rc4_record_voice_service
from app.services import rc4_fact_gate as rc4_fact_gate_service
from app.services import rc4_render_contract as rc4_render_contract_service
from app.services import rc4_cast_context as rc4_cast_context_service
from app.services import rc4_step3_staleness, video_frames
from app.services import picture_price
from app.services import rc3_places as rc3_places_service
from app.services.credits import (
    SEEDANCE_ESTIMATE_PER_SECOND,
    get_seedance_token_cost,
)
from app.services.firestore import (
    Rc3StoryboardRefused,
    get_id_converter_service,
    get_job_queue_service,
    get_rc3_run_service,
    live_asset_sources,
)
from app.services.lipsync_media import FfmpegMedia
from app.services.s3 import (
    download_binary_object,
    download_image,
    download_json_object,
    upload_binary_object,
    upload_json_object,
    upload_video,
)
from app.workers import completion_guard
from app.workers.handlers import rc3_lipsync, rc3_scene_text_check, rc3_visual_qa_check
from app.workers.handlers import rc3_native_audio as rc3_native
from app.workers.handlers import rc4_end_picture as rc4_end_picture_draw
from app.workers.handlers import rc4_voice_after
from app.workers.handlers.lipsync_dialogue import LipsyncResult, RenderOutcome, run_lipsync
from app.workers.handlers.rc3_calls import (
    DIRECTION_CHANGED,
    DIRECTION_CHANGED_MESSAGE,
    SCRIPT_CHANGED,
    SCRIPT_CHANGED_MESSAGE,
    SHOT_INPUT_CHANGED,
    SHOT_INPUTS_CHANGED_MESSAGE,
    STORYBOARD_CHANGED_MESSAGE,
    ability_parts,
    book_rc3_cost,
    clip_inputs_changed,
    direction_changed_since,
    ledger_scope,
    per_shot_storyboard,
    script_changed_since,
    shot_frame_changed_since,
    state_sources,
    shot_scene_text,
    spend_decision,
    upload_scene_cards,
)

logger = logging.getLogger(__name__)


async def _keep_video(job_id: str, video: bytes, key: str) -> str:
    """Upload a clip that is already paid for: the upload is free, so a short network failure never costs a second
    render. The last failure is raised as it is."""
    return await completion_guard.upload_with_retry(lambda: upload_video(video, key), job_id=job_id, what="the clip")
settings = get_settings()

BUDGET_REACHED = "BUDGET_REACHED"
VISUAL_QA_STOPPED = "VISUAL_QA_STOPPED"
BALANCE_TOO_LOW = "BALANCE_TOO_LOW"  # #1053 S9: the account cannot cover this render
STORYBOARD_CHANGED = "STORYBOARD_CHANGED"
COST_UNKNOWN = "COST_UNKNOWN"
CHAIN_DRIFTED = "chain_drifted"  # frameModeReason: the clip before ended too far from this shot's approved picture
CANCELLED = "CANCELLED"
# Audit P0.1: the voice provider refused the account; nothing more is rendered.
VOICE_UNAVAILABLE = "VOICE_UNAVAILABLE"
# Owner decision R1 (2026-11-18): the line's eleven_v3 take could not be prepared; nothing is rendered for the
# shot and no other voice model reads the line. The chain goes on: the next line may be fine.
VOICE_PREPARE_FAILED = "VOICE_PREPARE_FAILED"
VOICE_PREPARE_FAILED_MESSAGE = (
    "The line's voice could not be prepared, so nothing was rendered for this shot and no other voice model "
    "was used. Make the clip again to retry."
)
# E2E 2026-11-18 (L-2, the owner: mouths and voices did not match): the line is longer than the shot can lip-sync,
# and its speaker is on screen. A take laid over the render would not match the mouth, so nothing is rendered. The
# chain goes on: the next line may fit.
LINE_DOES_NOT_FIT = "LINE_DOES_NOT_FIT"
# 2026-12-15 (owner): Seedance's copyright filter refused the audio it made, after the native fallback. The filter
# checks the output, so the same shot often passes on another render: the page says "try again". The message keeps
# the provider's text and request id for support.
AUDIO_COPYRIGHT_REFUSED = "AUDIO_COPYRIGHT_REFUSED"
LINE_DOES_NOT_FIT_MESSAGE = (
    "The line is longer than this shot can lip-sync, so nothing was rendered for it: the voice would not match the "
    "mouth. Plan the shot longer, or shorten the line."
)


def line_does_not_fit_message(line_sec: float, limit_sec: float, duration_sec: float) -> str:
    return (
        f"The line takes {line_sec:.1f} s, but this {duration_sec:g}-second shot can lip-sync at most {limit_sec:.1f} s, "
        "so nothing was rendered for it: the voice would not match the mouth. Plan the shot longer, or shorten the line."
    )
# RC4 SA-P4 P4-C-3 (owner decision QPC3-1): a stamped scene state the clip could not read; the code is the runtime's
# ``STATE_UNAVAILABLE``. The reader's own detail follows the colon.
STATE_UNAVAILABLE_MESSAGE = "The verified scene state of this shot could not be read, so nothing was rendered"


class RetryScheduled(Exception):  # noqa: N818  (a control signal, not an error)
    """Audit P0.2: the job was stored as a retry; end this run without failing anything."""


POLL_TIMED_OUT = "Polling timed out"
# #1030 D6, D9: stops before the Seedance render.
LINE_TOO_LONG = "LINE_TOO_LONG"
ELEVENLABS_KEY_MISSING = "ELEVENLABS_KEY_MISSING"


class ClipStopped(Exception):
    """End this clip; ``code`` is the job error code, ``chain`` whether the chain may go on, ``fields`` what the
    failed clip records beside its error (L-2: the line and the limit it missed)."""

    def __init__(self, code: str, message: str, *, chain: bool = True, fields: dict[str, Any] | None = None):
        self.code = code
        self.chain = chain
        self.fields = fields or {}
        super().__init__(message)


# Owner decision 2026-12-20 (rc4_auto_remake_enabled): set while a job makes its clip once more; that take is never the
# reused earlier one (the same request would find the take it replaces).
_REMAKING: contextvars.ContextVar[bool] = contextvars.ContextVar("rc3_clip_remaking", default=False)
AGAIN = ".again"


def _take(job: Any) -> str:
    """The name a take's files are kept under: the job's, and for the take it makes once more its own, so the first take's
    video and pictures are kept beside it, in the clip's history."""
    return f"{job.id}{AGAIN}" if _REMAKING.get() else job.id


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

    if getattr(job, "rc3_revoice", False):
        # Audio V5: re-voice the finished clip; no render, no chain.
        return await _revoice_job(job, ids, plan_id, shot_id, update_clip)

    chain_on = job.rc3_chain
    if chain_on and _lanes() > 1:
        # Batch 9: fill the other lanes before this clip renders.
        await _start_next(job, ids, plan_id)
    try:
        await picture_price.use_project_model(job.project_id)
        result = await _generate(job, ids, plan_id, shot_id, update_clip)
        if settings.rc4_auto_remake_enabled and isinstance(result, dict) and result.get("status") == "completed" \
                and not result.get("reused"):
            result = await _remake_once(job, ids, plan_id, shot_id, update_clip, result)
    except RetryScheduled:
        # Audit P0.2: stored as a retry; the clip keeps its task, the chain waits for the retry.
        return {"job_id": job_id, "status": "retrying"}
    except ClipStopped as stop:
        chain_on = chain_on and stop.chain
        message = str(stop)
        await update_clip({"status": "failed", "error": {"code": _stop_code(stop), "message": message}, **stop.fields})
        await job_queue_service.fail_job(job_id, _job_error_code(stop.code), message, retryable=False)
        result = {"job_id": job_id, "status": "failed", "error": message}
        # Only the chain owns the queued shots; a redo that hits the cap leaves them alone.
        if job.rc3_chain and stop.code in (
            BUDGET_REACHED,
            BALANCE_TOO_LOW,
            STORYBOARD_CHANGED,
            COST_UNKNOWN,
            CANCELLED,
            SCRIPT_CHANGED,
            DIRECTION_CHANGED,
            VOICE_UNAVAILABLE,
            STATE_UNAVAILABLE,
            SHOT_INPUT_CHANGED,
            ELEVENLABS_KEY_MISSING,
            rc4_step3_staleness.STEP3_CHANGED,  # M-4 review M-b: every clip of a stale Direction would be refused too
            rc4_staging_versions.NOT_APPROVED,  # stage 2F: likewise
        ):
            await _fail_queued(ids, plan_id, stop.code, message, keep_held=stop.code == STATE_UNAVAILABLE)
    except Exception as exc:
        logger.exception(f"[RC3-CLIP] {job_id} failed")
        message = f"{type(exc).__name__}: {exc}"
        await update_clip({"status": "failed", "error": {"code": "provider_error", "message": message}})
        await job_queue_service.fail_job(job_id, "provider_error", message, retryable=False)
        result = {"job_id": job_id, "status": "failed", "error": message}

    if chain_on and isinstance(result, dict) and result.get("qa_stop"):
        # Batch 15: a calibrated check failed hard on this clip; stop before spending more.
        await _fail_queued(ids, plan_id, VISUAL_QA_STOPPED, result["qa_stop"])
        chain_on = False
    if chain_on:
        await _start_next(job, ids, plan_id)
    return result


def _job_error_code(code: str) -> str:
    if code == STATE_UNAVAILABLE:
        # RC4 SA-P4 P4-C-3: the runtime's own code, which the job's error codes accept (P4-C-2).
        return STATE_UNAVAILABLE
    return "cancelled" if code == CANCELLED else "invalid_request" if code in (
        BUDGET_REACHED,
        BALANCE_TOO_LOW,
        STORYBOARD_CHANGED,
        COST_UNKNOWN,
        SCRIPT_CHANGED,
        DIRECTION_CHANGED,
        VOICE_UNAVAILABLE,
        # R0.2 / R0.3: stopped before anything was paid.
        rc3_staging_status.STAGING_STALE,
        f"{rc3_background_binding.SHOT_PREFIX}_{rc3_background_binding.MISSING}",
        f"{rc3_background_binding.SHOT_PREFIX}_{rc3_background_binding.FOREIGN}",
        SHOT_INPUT_CHANGED,
        LINE_TOO_LONG,
        ELEVENLABS_KEY_MISSING,
        rc4_fact_gate.ERROR,  # Fact authority: held before anything was paid
        rc4_step3_staleness.STEP3_CHANGED,  # Phase B review M-4: refused before anything was paid
        rc4_staging_versions.NOT_APPROVED,  # stage 2F: likewise
        rc4_approved_clip.HOLD, rc4_approved_clip.PICTURE_FIRST,  # stage 6: likewise
    ) else "provider_error"


def _render_ledger(job: Any, tokens: int | None, task_id: str | None, duration_sec: Any) -> Any:
    """12-17 (cost ledger): the record of one Seedance render, keyed on its task id (not on the job's execution: a
    resumed job polling the same task books it once). None when it cannot be built (the booking keeps a plain one)."""
    try:
        from app.services import cost_ledger

        ctx = cost_ledger.CostContext.from_job(job, task="video_render")
        if task_id:
            ctx = ctx.replace(job_execution=None)
        seconds = float(duration_sec) if isinstance(duration_sec, int | float) else None
        return cost_ledger.video_record(ctx, provider="seedance", model=SEEDANCE_MODEL, tokens=tokens, seconds=seconds,
                                        call_key=task_id, source="rc3_clip")
    except Exception:
        logger.warning("[RC3-CLIP] could not build the render's ledger record", exc_info=True)
        return None


def _stt_ledger(job: Any, seconds: float) -> Any:
    """12-17 (cost ledger): one ElevenLabs transcription or alignment, by audio seconds (an estimate)."""
    try:
        import uuid as _uuid

        from app.services import cost_ledger

        ctx = cost_ledger.CostContext.from_job(job, task="transcription")
        return cost_ledger.priced_record(
            ctx, provider="elevenlabs", model=settings.elevenlabs_stt_model,
            cost_usd=seconds / 3600 * settings.elevenlabs_stt_usd_per_hour, estimated=True, task="transcription",
            seconds=seconds, call_key=_uuid.uuid4().hex, source="rc3_stt")
    except Exception:
        logger.warning("[RC3-CLIP] could not build the transcription's ledger record", exc_info=True)
        return None


async def _record_failed_render(job: Any, task_id: str | None, error: str) -> None:
    """12-17 (cost ledger): a Seedance task that was accepted but did not finish, written to the ledger alone as
    ``failed_unknown`` (no usage came back; nothing is charged to the user). Never raises."""
    try:
        from app.services import cost_ledger

        ctx = cost_ledger.CostContext.from_job(job, task="video_render").replace(job_execution=None)
        record = cost_ledger.records_from_attempts(
            ctx, [{"attempt": 1, "status": "failed", "error": error[:300], "request_id": task_id}],
            provider="seedance", model=SEEDANCE_MODEL, call_key=task_id, source="rc3_clip")[0]
        await cost_ledger.record_operation(record)
    except Exception:
        logger.warning("[RC3-CLIP] could not record the failed render", exc_info=True)


def _seedance_slot(job: Any, project_id: str, update_clip: Any, resumed: bool = False):
    """Audit P2.1 (PERF-18): one Seedance render in flight per slot, fairly across projects. A clip
    that has to wait shows queued_for_provider (a ``resumed`` one stays generating: its render is on Seedance, and a
    second restart must still find it). Without the gate, no limit (as before)."""
    if not settings.rc3_throughput_enabled:
        return contextlib.nullcontext()
    from app.runtime import limits

    async def waiting() -> None:
        await update_clip({"status": "queued_for_provider"})

    return limits.slot(
        "seedance.inflight", max(1, int(settings.rc3_seedance_inflight or 1)), job.id, project_id,
        ttl=180.0, on_wait=None if resumed else waiting,
    )


async def _check_balance(user_id: str, plan_job: dict[str, Any], job_id: str | None = None) -> None:
    """#1053 S9, S10a: stop before the render when the balance cannot cover it.

    Gate-checked and admins skipped, so with ``CREDIT_LIMIT_ENABLED`` OFF nothing is read.
    """
    if not settings.credit_limit_enabled:
        return
    estimate = credit_limit.estimate_usd(
        "rc3_clip", {"duration_sec": float(plan_job.get("request_duration_sec") or 0.0)}
    )
    decision = await spend_decision(user_id, estimate, job_id)
    if decision.allowed:
        return
    if decision.code == "no_credits":
        message = "No credits have been granted to this account; the chain stopped"
    else:
        message = (
            f"Balance ${decision.balance_usd or 0.0:.2f} (${decision.committed_usd:.2f} held by "
            f"jobs still running) is below the ${estimate:.2f} this clip needs; the chain stopped"
        )
    raise ClipStopped(BALANCE_TOO_LOW, message, chain=False)


async def _fail_queued(ids: tuple, plan_id: str, code: str, message: str, *, keep_held: bool = False) -> None:
    """Mark every still-queued clip of the plan failed, so the chain's end is visible. ``keep_held`` (RC4 SA-P4
    P4-C-3, a stamped-state stop): a queued clip that a lane has claimed or a job holds (``rc3_video.busy``) is left
    to that job, which runs as before; only a clip no job will start is failed."""
    runs = get_rc3_run_service()
    for clip in await runs.list_clips(*ids, plan_id):
        if clip.get("status") == "queued" and not (keep_held and rc3_video.busy(clip)):
            await runs.upsert_clip(
                *ids,
                plan_id,
                clip["shotId"],
                {"status": "failed", "error": {"code": code, "message": message}},
            )


def _lanes() -> int:
    return max(1, int(settings.rc3_clip_lanes or 1))


def _chain_dependencies(plan: dict[str, Any], direction_doc: dict[str, Any] | None) -> dict[str, str]:
    """Batch 9: shot -> the shot whose last frame it starts from (batch 5 chaining), if any."""
    if not (
        settings.rc3_transitions_enabled
        and settings.rc3_scene_graph_enabled
        and settings.rc3_first_frame_mode_enabled
    ):
        return {}
    out = {}
    for plan_job in plan.get("jobs") or []:
        shot_id = plan_job["shot_ids"][0]
        into = rc3_scene_graph.transition_into(direction_doc, shot_id)
        if (
            into
            and into["kind"] == "continuous"
            and into["previous"]
            and 1 <= into["depth"] <= rc3_scene_graph.MAX_CHAIN
        ):
            out[shot_id] = into["previous"]
    return out


async def _start_next(job: Any, ids: tuple, plan_id: str) -> None:
    runs = get_rc3_run_service()
    plan_doc = await runs.get_video_plan(*ids, plan_id) or {}
    lanes = _lanes()
    if lanes > 1:
        plan = plan_doc.get("plan") or {}
        depends_on = _chain_dependencies(plan, await runs.get_direction(*ids[:3]))
        try:
            shots = await runs.claim_clips(
                *ids,
                plan_id,
                lambda clips: rc3_video.startable_shots(plan, clips, depends_on, lanes),
                job.id,
            )
        except Exception as exc:
            logger.exception(f"[RC3-CLIP] Could not claim the next shots of plan {plan_id}")
            await _fail_queued(ids, plan_id, STORYBOARD_CHANGED, f"The chain stopped: {exc}")
            return
        for next_shot in shots:
            await _start_shot(job, ids, plan_id, next_shot, lane=True)
        return
    next_shot = rc3_video.next_queued_shot(
        plan_doc.get("plan") or {}, await runs.list_clips(*ids, plan_id)
    )
    if not next_shot:
        return
    await _start_shot(job, ids, plan_id, next_shot)


async def _start_shot(job: Any, ids: tuple, plan_id: str, next_shot: str, *, lane: bool = False) -> None:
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
                lane=lane,
            ),
            job.user_id,
        )
        await enqueue_clip(next_job.id)
    except Rc3StoryboardRefused as refused:
        if refused.reason != rc4_approved_clip.REFUSED:
            logger.exception(f"[RC3-CLIP] Could not start shot {next_shot}")
            await _fail_queued(ids, plan_id, STORYBOARD_CHANGED, f"The chain stopped: {refused}")
            return
        # Stage 6: one picture that is not ready holds its own clip; the shots after it are still made.
        await get_rc3_run_service().upsert_clip(*ids, plan_id, next_shot, {
            "status": "failed", "error": {"code": rc4_approved_clip.PICTURE_FIRST, "message": str(refused)}})
        await _start_next(job, ids, plan_id)
    except Exception as exc:
        logger.exception(f"[RC3-CLIP] Could not start shot {next_shot}")
        await _fail_queued(ids, plan_id, STORYBOARD_CHANGED, f"The chain stopped: {exc}")


async def _bind_prompt(
    project_id: str,
    run_id: str,
    request: dict[str, Any],
    direction_doc: dict[str, Any],
    runs: Any,
    first_frame: bool = False,
    cards: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Roster and rewritten tags for the outgoing prompt (#1005). `providerPrompt` is untouched.

    In first-frame mode (batch 2) the frame is the only image: no roster, tags become names.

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
    if first_frame:
        return rc3_binding.bind_first_frame_prompt(request["providerPrompt"], names)
    if rc4_record_names.current():
        # CC-11: the roster ("Image N: Narin (child) (character)") and the native speaker labels built from it say the
        # age of one person seen at two ages. Never in first-frame mode, where names go into the prompt text (review
        # N-1). Off (no words): the names as before.
        names = {asset_id: entry._replace(name=rc4_record_names.aged(asset_id.split(":", 1)[-1], entry.name))
                 if entry.kind == "character" else entry for asset_id, entry in names.items()}
    if cards:  # #1037 D7; without cards the call is exactly what it was
        return rc3_binding.bind_clip_prompt(
            request["providerPrompt"], request, names, cards, rc3_video.REFERENCE_LIMIT
        )
    return rc3_binding.bind_clip_prompt(request["providerPrompt"], request, names)


CHECK_TIMEOUT_SEC = 60


async def _ffmpeg_log(args: list[str]) -> str:
    """Run ffmpeg for a measurement; returns its log (stderr)."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", *args, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
    )
    try:
        _, err = await asyncio.wait_for(proc.communicate(), timeout=CHECK_TIMEOUT_SEC)
    except TimeoutError:
        proc.kill()
        raise
    return err.decode(errors="replace")


async def _clip_checks(
    video: bytes, frame_url: str | None, duration: float, tmpdir: str
) -> dict[str, Any] | None:
    """Batch 2 free checks on the shipped clip (cuts, fades, opening vs frame); fail-open."""
    try:
        path = os.path.join(tmpdir, "checked.mp4")
        with open(path, "wb") as f:
            f.write(video)
        cuts = clip_checks.parse_cuts(await _ffmpeg_log(clip_checks.scene_args(path)), duration)
        black = clip_checks.parse_black(await _ffmpeg_log(clip_checks.black_args(path)))
        # Owner review of 1-2 (2026-12-20): the light went a third darker for half a second and came back.
        jumps = clip_checks.light_jumps(clip_checks.parse_light(await _ffmpeg_log(clip_checks.light_args(path)))) if (
            settings.rc4_light_check_enabled) else None
        similarity = None
        if frame_url:
            async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
                response = await client.get(frame_url)
            response.raise_for_status()
            image = os.path.join(tmpdir, "frame.img")
            with open(image, "wb") as f:
                f.write(response.content)
            similarity = clip_checks.parse_similarity(
                await _ffmpeg_log(clip_checks.similarity_args(path, image))
            )
        return clip_checks.summarize(cuts, black, similarity, jumps)
    except Exception:
        logger.warning("[RC3-CLIP] clip checks failed; the clip ships unchecked", exc_info=True)
        return None


async def _chain_similarity(last_frame_url: str, keyframe_url: str) -> float | None:
    """Gap 1 (``rc4_chain_match_enabled``): how alike the previous clip's last picture and this shot's approved one are,
    or None when they could not be compared. ffmpeg on two pictures, no model call."""
    tmpdir = tempfile.mkdtemp(prefix="rc3chain_")
    try:
        paths = []
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            for i, url in enumerate((last_frame_url, keyframe_url)):
                response = await client.get(url)
                response.raise_for_status()
                paths.append(os.path.join(tmpdir, f"{i}.img"))
                with open(paths[-1], "wb") as f:
                    f.write(response.content)
        return clip_checks.parse_similarity(await _ffmpeg_log(clip_checks.similarity_args(*paths)))
    except Exception:
        logger.warning("[RC3-CLIP] the last frame could not be compared with the approved picture", exc_info=True)
        return None
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


async def _keep_last_frame(url: str, key: str) -> dict[str, Any]:
    """Copy Seedance's last frame (its URL expires after 24 h) next to the clip; fail-open."""
    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            response = await client.get(url)
        response.raise_for_status()
        stored = await upload_binary_object(key, response.content, content_type="image/jpeg")
        return {"lastFrameKey": key, "lastFrameUrl": stored}
    except Exception:
        logger.warning(f"[RC3-CLIP] could not keep the last frame at {key}", exc_info=True)
        return {}


def _speaker_on_screen(direction_doc: dict[str, Any], plan_job: dict[str, Any], speaker: str | None) -> bool:
    """L-2: whether the line's speaker is seen in the job's shots. True when it cannot be told (no current graph, or
    no speaker): a mouth may be on screen."""
    shots = plan_job.get("shot_ids") or []
    if not speaker or not shots:
        return True
    for shot_id in shots:
        in_frame = rc3_scene_graph.in_frame_of(direction_doc, shot_id)
        if in_frame is None or speaker in in_frame:
            return True
    return False


def _speaker_name(direction_doc: dict[str, Any], shot_id: str, speaker: str) -> str:
    """Batch 7: the speaker as the prompt names them: the graph's name, then the sheet's name."""
    name = rc3_scene_graph.names_for_shot(direction_doc, shot_id).get(speaker)
    if name:
        return name
    for asset_id, source in (direction_doc.get("assetSources") or {}).items():
        if asset_id.split(":", 1)[-1] == speaker and (source or {}).get("name"):
            return source["name"]
    return "the speaker"


async def _run_script(runs: Any, project_id: str, run_id: str) -> dict[str, Any] | None:
    """R0.3: the run's script (for its scenes' places); None when it cannot be read, so the binding is not known."""
    try:
        return (await runs.get_run(project_id, run_id) or {}).get("script")
    except Exception:  # noqa: BLE001 - fail-open: the binding guard then cannot refuse on a place it cannot see
        logger.warning(f"[RC3-CLIP] could not read run {run_id}", exc_info=True)
        return None


def _planned_voice(plan_doc: dict[str, Any], plan_job: dict[str, Any], direction_doc: dict[str, Any],
                   script: dict[str, Any] | None) -> tuple[list[dict[str, Any]], bool]:
    """CC-13 (first-frame mode only): the shot's native lines, and whether the clip will send voice references, which
    ``frame_mode`` must see (first-frame mode cannot carry reference audio). From the script the clip already read
    (no read of its own); known before anything is paid. A silent draft speaks nothing. A script that could not be read
    plans nothing here; the clip then makes no voice reference in first-frame mode either (``_generate_in``)."""
    if plan_doc.get("audioMode") == provider_readiness.SILENT_DRAFT:
        return [], False
    lines = rc3_dialogue.shot_lines(plan_job, direction_doc.get("direction") or {}, script or {})["lines"]
    return lines, rc4_first_frame_voice.reference_audio_planned(
        lines, settings.elevenlabs_api_key, voice_after=rc4_first_frame_voice.enabled(settings))


def _clip_trace(*, staging_record: dict[str, Any], direction_doc: dict[str, Any], request: dict[str, Any],
                trail: Any, clip_room: dict[str, Any] | None, clip_record: dict[str, Any] | None,
                room_set_text: str | None, binding: dict[str, Any], submit: Any, first_frame: bool,
                mode_fields: dict[str, Any]) -> dict[str, Any]:
    """R0.1/R0.2/R0.4: the clip's ``envTrace``: the staging sent or why not, each background and its picture, the SET,
    the binding, and the images Seedance gets in order with their roles, plus any it would drop past its maximum.
    A failure to build it is recorded, never raised."""
    from app.core import reference_binding

    try:
        sources = direction_doc.get("assetSources") or {}
        background_ids = [r["assetId"] for r in request.get("references") or []
                          if (sources.get(r.get("assetId")) or {}).get("sheetType") == "background"]
        backgrounds = [
            rc3_env_trace.background_entry(
                a, sources.get(a), scene_place=binding.get("place"),
                record_info=rc3_env_trace.record_info(clip_record, (sources.get(a) or {}).get("imageRef"))
                if a in ((clip_room or {}).get("backgrounds") or {}) else None,
                picture=trail.picture(a),
            )
            for a in dict.fromkeys(background_ids)
        ]
        urls = list(submit.reference_image_urls or [])
        ids = [r.get("assetId") for r in request.get("references") or []][: len(urls)]
        ordered, dropped = reference_binding.ordered_references_with_drops(submit.image_url, submit.image_end_url, urls, ids)
        role = "first_frame" if first_frame else "reference_image"
        sent = [{"slot": i + 1, "kind": r.role if r.role in ("start", "end") else "reference", "tier": "mandatory",
                 "ref": {"assetId": r.id, "role": "last_frame" if r.role == "end" else
                         "first_frame" if r.role == "start" and first_frame else
                         ("start" if r.role == "start" else role), "imageRef": r.url}} for i, r in enumerate(ordered)]
        omitted = [{"slot": None, "kind": "reference", "tier": "optional", "reason": rc3_reference_budget.BUDGET,
                    "ref": {"assetId": r.id, "imageRef": r.url}} for r in dropped]
        set_kind = (clip_room or {}).get("set") if room_set_text else None
        return rc3_env_trace.clip_trace(
            staging=staging_record, backgrounds=backgrounds, set_kind=set_kind,
            set_record={k: v for k, v in (clip_room or {}).items() if k in ("faced", "source", "outside", "reason")}
            or None,
            binding=binding,
            references=rc3_reference_budget.record(
                "seedance", reference_binding.MAX_REFERENCE_IMAGES, 0, sent, omitted, True),
            frame_mode=mode_fields.get("frameMode"),
        )
    except Exception as exc:  # noqa: BLE001 - a record never fails a clip
        logger.warning("[RC3-CLIP] could not build the environment trace", exc_info=True)
        return {"schema": rc3_env_trace.SCHEMA, "error": f"{type(exc).__name__}: {exc}"[:300]}


async def _keyframe_room(
    runs: Any, project_id: str, frame: dict[str, Any], sources: dict[str, dict[str, Any]], reference_ids: list[str],
    beyond: dict[str, Any] | None = None,
) -> tuple[dict[str, dict[str, Any]], str | None, dict[str, Any] | None, dict[str, Any] | None]:
    """W-3 (2026-11-19; ROOT_CAUSE_MATRIX K1, RC-8): ``(sources, set_text, room, record)`` for a clip (R0.1: ``record``
    is the place record the SET was read from, for the clip's ``envTrace``). Each background the clip
    references and its keyframe was drawn with is sent as the keyframe's picture of it (``rc3_places.keyframe_backgrounds``).
    The SET block is the keyframe's (``rc3_places.clip_room_set``), from the place record of the first such background;
    a background the keyframe did not draw lends no SET (a meadow clip never gets the apartment's). ``room`` is what
    the clip doc records: the SET's ``how`` and ``backgrounds`` (asset id → the view sent). A record that cannot be read
    sends no SET. ``beyond`` (CD-105 F-5b): the shot's outside SET of a roomless place, so the keyframe's is rebuilt."""
    drawn = rc3_places.keyframe_backgrounds(frame)
    shared = [a for a in reference_ids if a in drawn and a in sources]
    if not shared:
        return sources, None, None, None
    out = dict(sources)
    for asset_id in shared:
        out[asset_id] = {**out[asset_id], "imageRef": drawn[asset_id]["imageRef"]}
    record = None
    doc_id = next((out[a].get("docId") for a in shared if out[a].get("docId")), None)
    if doc_id:
        try:
            record = await runs.get_place_record(project_id, doc_id)
        except Exception:
            logger.warning(f"[RC3-CLIP] could not read the place record {doc_id}; no SET is sent", exc_info=True)
    text, how = rc3_places.clip_room_set(record, frame, beyond=beyond)
    return out, text, {**(how or {"set": None}), "backgrounds": {a: drawn[a]["view"] for a in shared}}, record


def _only_a_part(direction_doc: dict[str, Any], shot_id: str, frame: dict[str, Any]) -> set[str]:
    """Step 6 story audit: the characters the picture left for later in a close-up of a thing (a shoe in a door). No face
    of theirs ever shows, so the clip opens on its picture without their sheet. Somebody who walks in whole still needs it."""
    late = rc4_clip_story.whom_the_picture_left_out(frame) if settings.rc4_story_in_clips_enabled else []
    if not late or not rc3_frame_prompt.on_a_detail(rc3_shot_spec.build(direction_doc, shot_id)):
        return set()
    return {f"CHAR:{who}" for who in late}


def _needs_no_sheet(direction_doc: dict[str, Any], shot_id: str, frame: dict[str, Any]) -> set[str]:
    """``_only_a_part``, and whoever is this clip's camera: nothing of theirs comes into it but a hand, and their sleeve is said
    in words. Asked for with their sheets the clip was told of its approved picture as one reference among seven, and no longer
    opened on it (shot 1-4, 2026-12-20). Stage 6 (rc4_clip_from_approved_enabled): nor who is drawn with their sheet in the clip's last
    picture (``rc4_approved_clip.in_the_last_picture``), nor who is never seen in the shot (``never_seen``)."""
    eyes: set[str] = set()
    if settings.rc4_story_in_clips_enabled:
        acts = rc3_step4_words.shot_of(direction_doc, shot_id).get("acting") or []
        names = {str(a["actor_ref"]): str(a["actor_ref"]) for a in acts if isinstance(a, dict) and a.get("actor_ref")}
        eyes = {f"CHAR:{e['id']}" for e in rc4_clip_story.eyes_of(direction_doc, shot_id, names)}
    if settings.rc4_end_picture_enabled and str(rc3_step4_words.shot_of(direction_doc, shot_id).get("exit_state") or "").strip() \
            and not rc4_end_picture.camera_leaves(direction_doc, shot_id, settings.rc4_end_picture_closer_enabled):
        eyes |= {f"CHAR:{who}" for who in rc4_approved_clip.in_the_last_picture(direction_doc, shot_id)}
    eyes |= {f"CHAR:{who}" for who in rc4_approved_clip.never_seen(direction_doc, shot_id)}
    return _only_a_part(direction_doc, shot_id, frame) | eyes


async def _fact_gate(runs: Any, ids: tuple, run_id: str, direction_doc: dict[str, Any], storyboard_doc: dict[str, Any],
                     shot_id: str, frame: dict[str, Any], sources: dict[str, Any], live_sources: dict[str, Any],
                     reference_ids: list[str], request: dict[str, Any],
                     keep: dict[str, Any] | None = None,
                     voice_refs: bool = False) -> tuple[dict[str, Any], dict[str, str]]:
    """Fact authority, Step 6: the clip's gate record and the pictures it may send (``app.core.rc4_fact_gate``). Store
    reads and pure checks only. An ability's effect is a candidate only where it would be sent (review M3: first-frame
    mode sends the keyframe alone); the keyframe is compared once the state sheets are in the versions. ``keep`` (CC-2):
    given the pins read here, for the identity crops. ``voice_refs`` (CC-13): whether the clip plans voice references, as
    the clip's own mode decision is told, so the gate and the render agree on the mode."""
    project_id = ids[0]
    built, refused = await rc4_fact_gate_service.package(runs, project_id, run_id)
    rooms = await rc4_fact_gate_service.approved_places(project_id)  # Slice 2: Step 3 places
    board = next((f for f in (storyboard_doc.get("storyboard") or {}).get("frames") or []
                  if isinstance(f, dict) and f.get("shot_id") == shot_id), None)
    result = rc4_fact_gate_service.shot(
        direction_doc, shot_id, built=built, refused=refused, sources=live_sources, frame=board,
        keyframe_fixes=settings.rc3_keyframe_fixes_enabled,
        earlier=((storyboard_doc.get("factGate") or {}).get("shots") or {}).get(shot_id), rooms=rooms)
    first_frame = (settings.rc3_first_frame_mode_enabled
                   and rc3_video.frame_mode(request, frame, voice_refs, _needs_no_sheet(direction_doc, shot_id, frame))[0] == rc3_video.FIRST_FRAME)
    extra = [] if first_frame else rc4_fact_gate_service.effect_candidates(*await ability_parts(
        runs, project_id, direction_doc, shot_id, settings.rc3_abilities_enabled))
    needed = [*reference_ids, *((result.get("versions") or {}).get("pictures") or {})]
    picture_candidates = rc4_fact_gate_service.candidates(needed, sources, live_sources, extra)
    sheets = await rc4_fact_gate_service.state_sheets_for(runs, project_id, picture_candidates, always=True)
    # CC-1 (rc4_picture_pins_enabled): a person's sheet picture is approved only by the owner's pin.
    pins = (await rc4_fact_gate_service.pins_for(project_id, built, picture_candidates)
            if settings.rc4_picture_pins_enabled else None)
    if keep is not None:
        keep["pins"] = pins
    result, approved = rc4_fact_gate_service.pictures(
        direction_doc, result, picture_candidates, built=built, sources=live_sources, state_sheets=sheets, rooms=rooms,
        **({"pins": pins} if pins is not None else {}))
    # CC-2 phase review M-1: with the approved crops on, the keyframe must have been drawn with the crops (or whole
    # picture) the owner approves for each person now.
    crops_checked = settings.rc4_approved_crops_enabled and settings.rc3_identity_assets_enabled and pins is not None
    result = rc4_fact_gate.with_findings(result, rc4_fact_gate.keyframe_findings(
        frame, result["versions"], shot_id,
        rc4_fact_gate.state_checker(direction_doc, sheets, rc3_step3_approvers.configured(),
                                    **({"pins": pins, "package": built} if pins is not None else {})),
        rooms=rooms, **({"crops": pins} if crops_checked else {})))
    return result, approved


async def _base_of(runs: Any, ids: tuple, run_id: str, direction_doc: dict[str, Any], storyboard_doc: dict[str, Any],
                   shot_id: str, live_sources: dict[str, Any]) -> tuple[str | None, Any]:
    """Fact authority (review M2): ``(shot_id``'s facts as they are now, the state-sheet checker), for a chained clip's
    freshness."""
    built, refused = await rc4_fact_gate_service.package(runs, ids[0], run_id)
    sheets = await rc4_fact_gate_service.state_sheets_for(runs, ids[0], [], always=True)
    base = rc4_fact_gate_service.base_of(direction_doc, shot_id, built=built, refused=refused, sources=live_sources,
                                         storyboard_doc=storyboard_doc,
                                         keyframe_fixes=settings.rc3_keyframe_fixes_enabled,
                                         rooms=await rc4_fact_gate_service.approved_places(ids[0]))
    return base, rc4_fact_gate.state_checker(direction_doc, sheets, rc3_step3_approvers.configured())


async def _identity_records(runs: Any, project_id: str) -> dict[str, dict[str, Any]]:
    """Audit P1.3: the project's identity records; {} when they cannot be read (fail-open)."""
    try:
        return await rc4_identity_records.read(runs, project_id)  # Phase B review L-7: once per job
    except Exception:
        logger.warning(f"[RC3-CLIP] could not read the identity records of {project_id}", exc_info=True)
        return {}


async def _check_clip(
    job: Any,
    project_id: str,
    run_id: str,
    shot_id: str,
    direction_doc: dict[str, Any],
    request: dict[str, Any],
    video: bytes,
    speaker: str | None = None,
    no_expression: set[str] | None = None,
    spoken: bool = False,
    part: bool = False,
) -> dict[str, Any] | None:
    """Batch 6 (warn-only): ask the vision model about the shipped clip; fail-open (None). ``no_expression``: C-01.
    ``spoken``: the render was asked for with the shot's lines in it. ``part``: no more than a part of a person is shown."""
    try:
        # D-04 (S3-316): with its switch on, questions from each character's approved Step 3 record (warn-only).
        record_looks, record_read = await rc3_visual_qa_check.record_looks(
            get_rc3_run_service, project_id, run_id, direction_doc, shot_id, job_id=job.id)
        items = rc3_visual_qa.clip_checklist(
            direction_doc, shot_id, speaker,
            # Audio V7: the vocal layer is timed by the same event questions as Foley.
            timing=settings.rc3_foley_enabled or settings.rc3_vocal_layer_enabled,
            # W0: whether each character's visible condition shows.
            conditions=settings.rc3_continuity_fixes_enabled,
            # W5: whether the shot's lasting states show.
            lasting=settings.rc3_world_checks_enabled,
            # Intent rc3-staging-text-overrides-the-sheets: no questions about staging's own outfit words.
            sheet_look=settings.rc3_sheet_look_enabled,
            # W7: whether an ability used in the shot shows with its look.
            abilities=settings.rc3_abilities_enabled,
            **({"no_expression": no_expression} if no_expression else {}),
            **({"record_looks": record_looks, "structured": settings.rc3_qa_calibration_enabled} if record_looks else {}),
        )
        if not items:
            return None
        if settings.rc4_story_in_clips_enabled:
            items = rc4_clip_story.asked_as_approved(items, direction_doc, shot_id, spoken, part)
            items = rc4_approved_acting.questions(items, direction_doc, shot_id)
        if settings.rc4_sound_plan_enabled:
            # Owner, 2026-12-31: when each blow the shot is to sound of happens; asked in this same call, never a finding.
            items = rc3_visual_qa.with_sound_questions(items, shot_id, rc4_sound_plan.questions(direction_doc, shot_id))
        names = rc3_visual_qa.cast_names(direction_doc, shot_id)
        wanted = rc3_visual_qa_check.character_references(request.get("references") or [], names)
        images = [await download_image(r["imageRef"]) for r in wanted]
        # CC-4 slice 3: the cast context of the record questions, before the check is called (None: switch off).
        qa_cast = await rc3_visual_qa_check.record_cast(get_rc3_run_service, project_id, run_id, record_read, items)
        return await rc3_visual_qa_check.run_check(
            job=job,
            media="clip",
            items=items,
            target=(video, "video/mp4"),
            sheets=rc3_visual_qa_check.sheet_references(wanted, images, names),
            s3_prefix=f"rc3/{project_id}/{run_id}/qa",
            file_name=f"clip_{shot_id}_{job.id}.json",
            **({"confirm": True} if settings.rc4_story_in_clips_enabled else {}),
            **rc3_visual_qa_check.record_fields(record_read, items, **({"cast": qa_cast} if qa_cast else {})),
        )
    except Exception:
        logger.warning(f"[RC3-CLIP] {job.id} visual check failed", exc_info=True)
        return None


async def _things_taken_out(runs: Any, ids: tuple, direction_doc: dict[str, Any], storyboard_doc: dict[str, Any], shot_id: str,
                            found: dict[str, list[dict[str, str]]], sources: dict[str, Any]) -> list[dict[str, Any]]:
    """How each thing taken out during the clip looks, for its last picture: its approved Step 3 picture, else the first
    picture of the film that shows it; nothing for a thing neither knows."""
    out = []
    for item in found["items"]:
        url = rc4_object_look.sheet_of(direction_doc, shot_id, item["id"], sources)
        if not url:
            url = (await rc3_neighbours.look_of(runs, ids[:4], direction_doc, storyboard_doc, shot_id, item["id"]) or {}).get("imageUrl")
        if url:
            out.append({"name": item["name"], "imageRef": url, "label": rc4_object_look.only_the_look(item["name"]),
                        "asked": rc4_object_look.label(item["name"])})
    return out


async def _check_story(job: Any, project_id: str, run_id: str, shot_id: str, video: bytes, tmpdir: str, seconds: float,
                       first_url: str, items: list[dict[str, Any]], checked: dict[str, Any] | None) -> dict[str, Any] | None:
    """Step 6 story audit (warn only): the questions about what had to happen (``rc4_clip_story.what_must_happen``), asked of
    Gemini 4 Neon with the clip's moments beside it in order: the model reads a video about once a second, and a door was
    shut and open again between two looks. Added to ``checked`` (the clip's other check). Never raises."""
    if not items:
        return checked
    try:
        path = os.path.join(tmpdir, "story.mp4")
        with open(path, "wb") as f:
            f.write(video)
        stills = await asyncio.to_thread(video_frames.extract_frames, path, rc4_clip_story.moments(seconds))
        sheets = [(rc4_clip_story.MOMENTS_LABEL, await asyncio.to_thread(video_frames.contact_sheet, stills, 4))]
        if any(rc4_clip_story.FIRST_PICTURE in i["question"] for i in items):
            sheets.insert(0, (rc4_clip_story.FIRST_PICTURE, await download_image(first_url)))
        numbered = [{"id": f"s{i + 1}", **item} for i, item in enumerate(items)]
        found = await rc3_visual_qa_check.run_check(
            job=job, media="clip", items=numbered, target=(video, "video/mp4"), sheets=sheets,
            s3_prefix=f"rc3/{project_id}/{run_id}/qa", file_name=f"story_{shot_id}_{job.id}.json", critical=True)
    except Exception as exc:  # noqa: BLE001 - the clip is finished and paid for; the check only informs
        logger.warning(f"[RC3-CLIP] {job.id}: the story of the clip could not be checked", exc_info=True)
        found = {"error": (str(exc) or type(exc).__name__)[:300]}
    return rc4_clip_story.with_story_check(checked, found)


def _compact_prompt(english: str | None, staging: str | None, look: str | None, unseen: dict[str, dict[str, str]],
                    direction_doc: dict[str, Any], shot_id: str, place_now: dict[str, Any],
                    native_lines: list[dict[str, Any]] | None, labels: dict[Any, str], other_lines: list[Any], *,
                    silent: bool, end_frame: bool) -> str:
    """rc4_compact_prompt: the short Seedance text from the facts this clip already read (no read, no payment)."""
    in_frame = set(rc3_scene_graph.in_frame_of(direction_doc, shot_id) or [])
    doors = rc4_clip_story.door_facts(direction_doc, shot_id, place_now.get("record"), place_now.get("camera"))
    place, beyond = rc4_compact_prompt.place_words(place_now.get("record"), place_now.get("camera"), doors)
    shot, sound = rc4_compact_prompt.split_shot(english)
    lines = [rc4_compact_prompt.Line(labels.get(line.get("speaker")) or str(line.get("speaker") or "Someone"), str(line["text"]))
             for line in native_lines or [] if line.get("text")] or list(other_lines)
    return rc4_compact_prompt.compose(rc4_compact_prompt.Parts(
        shot=shot, sound=sound, place=place, beyond=beyond, doors=tuple(doors), lines=tuple(lines), silent=silent,
        end_frame=end_frame, people=rc4_compact_prompt.people_from(
            staging, look, {w: f for w, f in unseen.items() if w in in_frame})))


async def _place_as_approved_now(runs: Any, project_id: str, frame: dict[str, Any]) -> dict[str, Any]:
    """``{record}``: the approved place of the clip's first picture as it is now, without the camera: a place approved again
    since the picture still says what its doors look like and how big they are (3-2, 2026-12-20). {} with none; never raises."""
    key = ((frame.get("worldModel") or {}).get("record") or {}).get("placeKey")
    if not key:
        return {}
    try:
        record = await runs.get_world_record(project_id, key)
    except Exception:  # noqa: BLE001 - the short text then names no door
        logger.warning("[RC3-CLIP] the approved place could not be read", exc_info=True)
        return {}
    return {"record": record} if record else {}


async def _place_of_the_picture(runs: Any, project_id: str, frame: dict[str, Any],
                                contract: dict[str, Any] | None) -> dict[str, Any]:
    """``{record, camera}``: the approved place the clip's first picture was drawn in and the camera it was planned with, or
    {} (no plan, or the place was changed since: what it says now is not what the picture shows). Never raises."""
    if contract is not None and contract.get("ok"):
        return {"record": contract["record"], "camera": contract["plan"]["camera"]}
    drawn = frame.get("worldModel") or {}
    made_from = drawn.get("record") or {}
    if not drawn.get("ok") or not drawn.get("camera") or not made_from.get("placeKey"):
        return {}
    try:
        record = await runs.get_world_record(project_id, made_from["placeKey"])
    except Exception:  # noqa: BLE001 - the clip is asked for without how the door hangs
        logger.warning("[RC3-CLIP] the place of the picture could not be read", exc_info=True)
        return {}
    if not record or record.get("version") != made_from.get("version"):
        return {}
    return {"record": record, "camera": drawn["camera"]}


async def _check_join(
    job: Any, project_id: str, run_id: str, direction_doc: dict[str, Any], shot_id: str,
    previous: str | None, clips_now: Any, video: bytes, tmpdir: str,
) -> dict[str, Any] | None:
    """Step 6 story audit, part 2 (warn only): the last picture of the clip before against this clip's first, one Gemini 4
    Neon call. ``clips_now`` reads the clips again: the one before may have finished, or been made again, while this one
    was rendered. None where there is no clip to compare with; a check that could not run says so. Never raises."""
    if not previous:
        return None
    before: dict[str, Any] = {"shotId": previous}
    try:
        found = next((c for c in await clips_now() if c.get("shotId") == previous), None)
        if not found or found.get("status") != "done" or not found.get("lastFrameUrl"):
            return None
        before = found
        path = os.path.join(tmpdir, "join.mp4")
        with open(path, "wb") as f:
            f.write(video)
        first = (await asyncio.to_thread(video_frames.extract_frames, path, [0.0]))[0]
        items = rc4_clip_joins.questions(direction_doc, before["shotId"], shot_id,
                                         rc3_scene_graph.names_for_shot(direction_doc, shot_id))
        checked = await rc3_visual_qa_check.run_check(
            job=job, media="image", items=items, target=(first, rc3_visual_qa.image_mime(first)),
            sheets=[("last picture of the clip before", await download_image(before["lastFrameUrl"]))],
            s3_prefix=f"rc3/{project_id}/{run_id}/qa", file_name=f"join_{shot_id}_{job.id}.json", critical=True)
        return rc4_clip_joins.result(before, checked)
    except Exception as exc:  # noqa: BLE001 - the clip is finished and paid for; the check only informs
        logger.warning(f"[RC3-CLIP] {job.id}: the cut from {before.get('shotId')} could not be checked", exc_info=True)
        return rc4_clip_joins.result(before, {"error": (str(exc) or type(exc).__name__)[:300]})


def _voice_trace(ref: Any, dropped: bool = False) -> dict[str, Any]:
    """CC-7: what a native voice reference records beyond its voice: the Voice Bible profile and the speaker's approved
    Step 3 record, each only when known (with the switch off neither is, and the entry is as before). Phase B review
    M-2 (``dropped``): a render that went out without the voice references spoke no approved voice, so neither is
    claimed, and the entry says the references were dropped."""
    if dropped and (getattr(ref, "profile", None) or getattr(ref, "record", None)):
        return {"referencesDropped": True}
    out: dict[str, Any] = {}
    if getattr(ref, "profile", None):
        out["profile"] = ref.profile
    if getattr(ref, "record", None):
        out["record"] = ref.record
    return out


def _remake_follows(job: Any, previous: dict[str, Any], check_fields: dict[str, Any], qa_fields: dict[str, Any]) -> bool:
    """Whether the take this job just made will be made once more (``_remake_once`` decides the same from the stored clip)."""
    return settings.rc4_auto_remake_enabled and not _REMAKING.get() and rc4_auto_remake.due(
        {"status": "done", "clipChecks": check_fields.get("clipChecks"), "visualQa": qa_fields.get("visualQa"),
         "autoRemake": previous.get("autoRemake"), "revoice": previous.get("revoice")}, job.id)


async def _voice_owed(job: Any, ids: tuple, plan_id: str, shot_id: str, update_clip: Any, clip: dict[str, Any]) -> None:
    """The re-voice a take held while it waited to be made once more, queued for the take that is kept after all."""
    mark = clip.get("voiceAfter")
    if mark and mark.get("status") == rc4_first_frame_voice.NEEDED:
        await rc4_voice_after.queue(job, ids, plan_id, shot_id, mark, update_clip, revoice_enabled=settings.rc3_revoice_enabled)


async def _remake_once(job: Any, ids: tuple, plan_id: str, shot_id: str, update_clip: Any, first: dict) -> dict:
    """Owner decision 2026-12-20 (``rc4_auto_remake_enabled``): the finished clip is made once more when it cuts to another
    view or its room changes (``rc4_auto_remake``). The second take is kept, the first stays in the clip's history; a
    second take that fails puts the first back, with what went wrong. Its cost counts toward the plan's cap like any take."""
    runs = get_rc3_run_service()
    # A copy: the first take as it was, whatever the second one writes.
    clip = copy.deepcopy(next((c for c in await runs.list_clips(*ids, plan_id) if c.get("shotId") == shot_id), {}))
    if not rc4_auto_remake.due(clip, job.id):
        if (clip.get("autoRemake") or {}).get("jobId") != job.id:
            await update_clip({"autoRemake": None})  # an earlier take's record is not about this one
        if first.get("voiceHeld"):
            await _voice_owed(job, ids, plan_id, shot_id, update_clip, clip)
        return first
    why = rc4_auto_remake.reasons(clip)
    logger.info(f"[RC3-CLIP] {job.id}: {shot_id} is made once more: {'; '.join(why)}")
    await update_clip({"autoRemake": rc4_auto_remake.record(job.id, why, clip.get("videoKey"), rc4_auto_remake.RUNNING)})
    remaking = _REMAKING.set(True)
    try:
        result = await _generate(job, ids, plan_id, shot_id, update_clip)
    except RetryScheduled:
        raise
    except Exception as exc:  # noqa: BLE001 - the first take is finished and paid for: it stays
        logger.warning(f"[RC3-CLIP] {job.id}: making {shot_id} once more failed; the first take stays", exc_info=True)
        message = str(exc) or type(exc).__name__
        await update_clip({**{k: v for k, v in clip.items() if not k.startswith("_")},
                           "autoRemake": rc4_auto_remake.record(job.id, why, clip.get("videoKey"), rc4_auto_remake.FAILED,
                                                                error=message[:300])})
        await get_job_queue_service().update_job_status(job.id, JobStatus.COMPLETED)
        if first.get("voiceHeld"):
            await _voice_owed(job, ids, plan_id, shot_id, update_clip, clip)
        return first
    finally:
        _REMAKING.reset(remaking)
    after = next((c for c in await runs.list_clips(*ids, plan_id) if c.get("shotId") == shot_id), {})
    await update_clip({"autoRemake": rc4_auto_remake.record(job.id, why, clip.get("videoKey"), rc4_auto_remake.MADE,
                                                            left=rc4_auto_remake.reasons(after))})
    return result


async def _generate(job: Any, ids: tuple, plan_id: str, shot_id: str, update_clip: Any) -> dict:
    tmpdir = tempfile.mkdtemp(prefix="rc3clip_")
    try:
        # S2-A fix pass M-3: the clip's STAGING and check use A2 and A3 with the switch on, as its keyframe and 06 do.
        with rc3_step5_request_fixes.applied(rc3_step5_request_fixes.enabled(settings),
                                             hands_off=rc3_door_hands_off.enabled(settings)):
            # CC-7 (rc4_record_voices_enabled): every voice decision of this clip reads the speakers' approved Step 3
            # records (gender, life stage). Off: no read, and the facts are None as before.
            voice_facts = (await rc4_record_voice_service.facts_for(get_rc3_run_service(), ids[0], ids[1])
                           if rc4_record_voice_service.enabled(settings) else None)
            # CC-11 (rc4_record_names_enabled): the age words of one person's pictures at two ages. Off: no read.
            record_names = (await rc4_record_names_service.words_for_run(get_rc3_run_service(), ids[0], ids[1])
                            if rc4_record_names_service.enabled(settings) else None)
            with rc4_record_voice.use(voice_facts), rc4_record_names.use(record_names):
                return await _generate_in(job, ids, plan_id, shot_id, update_clip, tmpdir)
    except rc3_scene_graph.StampedGraphError as exc:
        # RC4 SA-P4 P4-C-3: a stamped scene state that cannot be read (no v2 reader, an unwalked scene, a tampered
        # stamp) stops the clip with the runtime's code, never retried, and stops the chain (QPC3-2). Every stamped
        # read before the render comes before any TTS or Seedance payment.
        message = f"{STATE_UNAVAILABLE_MESSAGE}: {exc}"
        logger.error(f"[RC3-CLIP] {job.id}: {message}", exc_info=True)
        raise ClipStopped(STATE_UNAVAILABLE, message, chain=False) from exc
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# "copyright": Seedance's audio filter refuses an output that "may be related to copyright restrictions", so the
# native-audio fallback (#1041) re-renders without the voice references.
_MODERATION_WORDS = ("moderation", "sensitive", "content policy", "safety", "copyright")


def _is_moderation(message: str) -> bool:
    return any(word in message.lower() for word in _MODERATION_WORDS)


def _stop_code(stop: ClipStopped) -> str:
    """The code a failed clip records: a provider failure that is Seedance's copyright filter gets its own, so the page
    can say "try again" (the filter checks the audio it made, which differs each render)."""
    if stop.code == "provider_error" and "copyright" in str(stop).lower():
        return AUDIO_COPYRIGHT_REFUSED
    return stop.code


async def _poll(provider: Any, task_id: str, api_key: str, job_id: str) -> Any:
    """Wait for a Seedance task; returns its completed status. Raises ``ClipStopped``."""
    job_queue_service = get_job_queue_service()
    constraints = provider.get_constraints()
    interval = constraints.polling.interval_ms / 1000
    for attempt in range(constraints.polling.max_attempts):
        if attempt > 0 and attempt % 5 == 0:
            current = await job_queue_service.get_job(job_id)
            if current and current.cancellation_requested:
                raise ClipStopped(CANCELLED, "Cancelled while generating", chain=False)
        status = await provider.check_status(task_id, api_key)
        if status.status == "completed":
            return status
        if status.status == "failed":
            raise ClipStopped("provider_error", status.error or "Provider job failed")
        await asyncio.sleep(interval)
    raise ClipStopped("provider_error", POLL_TIMED_OUT)


async def _or_retry(job: Any, seedance_call: Awaitable[Any]) -> Any:
    """The answer of ``seedance_call`` (the poll or the download of a task already paid for); with the durable runtime, a
    lost connection or a timeout is stored as a retry while the job has one left (``RetryScheduled``): the task is still
    Seedance's, so come back and poll it again (a render already booked is not charged again)."""
    try:
        return await seedance_call
    except Exception as exc:
        from app.runtime import errors as runtime_errors
        from app.runtime import lease as runtime_lease

        lost = str(exc) == POLL_TIMED_OUT if isinstance(exc, ClipStopped) else runtime_errors.retryable(exc)
        if settings.rc3_durable_runtime_enabled and lost and await runtime_lease.schedule_retry(
            job.id, int(getattr(job, "retry_count", 0) or 0) + 1, f"{type(exc).__name__}: {exc}"
        ):
            raise RetryScheduled() from exc
        raise


async def _generate_in(
    job: Any, ids: tuple, plan_id: str, shot_id: str, update_clip: Any, tmpdir: str
) -> dict:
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
    unseen_faces: dict[str, dict[str, str]] = {}
    # Stage 6 (rc4_clip_from_approved_enabled): a shot whose picture was drawn from the positions approved in Step 4 is told by them too.
    from_approved = rc4_approved_clip.enabled(settings)
    frames = await runs.list_frames(*ids) if from_approved else []
    if rc4_shot_agreement.enabled(settings):
        shot_names = rc3_script.entity_names((await runs.get_run(project_id, run_id) or {}).get("storyPack") or {})
        direction_doc = (rc4_approved_clip.loaded(direction_doc, storyboard_doc, shot_names, frames) if from_approved
                         else rc4_shot_agreement.loaded(direction_doc, storyboard_doc, shot_names))
        unseen_faces = rc4_unseen_face.in_a_clip(direction_doc, shot_id, shot_names)
    if settings.rc3_place_plan_enabled:
        # The camera stands where the approved Direction's own words put it (put on the loaded document, never stored).
        direction_doc = rc3_camera_side.with_stands(direction_doc)
    if from_approved:
        direction_doc = rc4_approved_clip.opened(direction_doc)
    if settings.rc4_fact_gate_enabled:
        # The approved place records' own names for staging's zones, as the keyframe was sent them (never stored).
        direction_doc = rc4_place_names.named(
            direction_doc, await rc4_fact_gate_service.approved_places(project_id))
    rc3_step5_request_fixes.prime(direction_doc)  # S2-A fix pass H-1 (off: nothing)

    if not from_approved:
        frames = await runs.list_frames(*ids)
    sources = await live_asset_sources(runs, project_id, direction_doc)  # #1027 S9
    live_sources = sources
    doubles_only = await rc3_places_service.doubles_only_images(runs, project_id, frames)
    # Stage 6: with its switch on a clip waits for its own pictures only (below), not for every picture of the episode.
    if plan_doc.get("status") != "ready" or not (from_approved or rc3_video.storyboard_approved(
        storyboard_doc, frames, sources, doubles_only=doubles_only
    )):
        message = "The storyboard is no longer fully approved, or the plan changed"
        if rc3_video._acceptance_gate()[0]:  # CD-109 (3): say which shots block and why
            summary = rc3_video.not_ready_summary(
                rc3_video.storyboard_not_ready(storyboard_doc, frames, sources, doubles_only=doubles_only))
            message = f"{message}. Not ready: {summary}" if summary else message
        raise ClipStopped(STORYBOARD_CHANGED, message, chain=False)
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
    throughput = settings.rc3_throughput_enabled
    if _lanes() > 1 or throughput:
        # Batch 9: clips in other lanes have not recorded their cost yet; reserve it. Audit P2.1
        # (PERF-09): with throughput on, this clip counts too, and the second render of a clip with voice samples.
        reserved = rc3_video.reserved_usd(
            plan_doc["plan"], clips, shot_id, settings.rc3_clip_reserve_usd_per_sec,
            renders=(
                rc3_video.native_renders(plan_doc, frames, references=bool(settings.elevenlabs_api_key),
                                         voice_after=rc4_first_frame_voice.enabled(settings))
                if throughput else None
            ),
            include_own=throughput,
        )
        if spent + reserved >= cap:
            raise ClipStopped(
                BUDGET_REACHED,
                f"Recorded ${spent:.2f} plus ${reserved:.2f} reserved for clips in flight "
                f"reached the ${cap:.2f} cap",
                chain=False,
            )

    await _check_balance(job.user_id, plan_job, job.id)

    previous = dict(next((c for c in clips if c.get("shotId") == shot_id), {}))
    # Phase B review M-4 (CC-3, rc4_step3_staleness_enabled): a clip queued before an approved Step 3 record changed is
    # refused here, before a voice or a render is paid for, against the job's own build. Off: nothing is read. M-4 review
    # M-c: a durable retry whose own render is already on Seedance is not refused; that render was paid for, and is polled
    # and booked as before.
    in_flight = (settings.rc3_durable_runtime_enabled and previous.get("jobId") == job.id
                 and previous.get("status") == "generating" and bool(previous.get("seedanceTaskId")))
    # Audit P0.2 (PERF-07): this job's render that is already on Seedance; its first render polls it, never pays twice.
    own_task: str | None = previous["seedanceTaskId"] if in_flight else None
    stale = None if in_flight else await rc4_step3_staleness.worker_refusal(
        runs, project_id, run_id, direction_id, direction_doc)
    if stale is not None:
        raise ClipStopped(rc4_step3_staleness.STEP3_CHANGED, stale, chain=False)
    # Stage 2F (rc4_staging_versions_enabled): the positions as this job read them. A render already on Seedance is finished and kept
    # as what it was asked for: it is then stale by itself.
    staged = rc4_staging_versions.staged(direction_doc)
    if staged is not None and not in_flight:
        if not rc4_staging_versions.approval_stands(direction_doc):
            raise ClipStopped(rc4_staging_versions.NOT_APPROVED, rc4_staging_versions.NOT_APPROVED_MESSAGE, chain=False)
        if not from_approved and not rc3_video.storyboard_approved(
                storyboard_doc, frames, live_sources, doubles_only=doubles_only, staged=staged):
            raise ClipStopped(STORYBOARD_CHANGED, "Some pictures were drawn from other positions than their shots have now: "
                              + ", ".join(rc4_staging_versions.stale_shots(direction_doc, frames)), chain=False)
    if from_approved and not in_flight and (waits := rc4_approved_clip.waits_for(plan_doc, shot_id, rc4_approved_clip.ready(
            storyboard_doc, frames, live_sources, doubles_only=doubles_only, staged=staged))):
        raise ClipStopped(rc4_approved_clip.PICTURE_FIRST, rc4_approved_clip.waits_message(waits))  # the other shots go on
    staging_asked = rc4_staging_versions.asked(direction_doc, shot_id, job.id, previous if in_flight else None)
    # The paid render was asked for with other positions than are approved now: only that render is finished.
    finish_only = in_flight and rc4_staging_versions.asked_for_other(staging_asked, direction_doc, shot_id)
    # W4: the shot's state sheets and no reference to a destroyed object.
    sources, lasting_states = await state_sources(
        runs, project_id, direction_doc, shot_id, settings.rc3_state_refs_enabled, base=sources
    )
    # C-03 (S3-409, D3): with its switch on, the clip's references are the keyframe's actual ones (its frame doc's
    # ``references``), after the shot's own (the direction shot's ``asset_ids``), each with the keyframe's picture.
    # ``clip_job`` carries them to the W-3 room step and the request; the plan job itself is unchanged.
    clip_job = plan_job
    keyframe_refs: dict[str, Any] | None = None
    if settings.rc4_clip_keyframe_refs_enabled:
        own = rc3_video.own_reference_ids(direction_doc.get("direction"), shot_id)
        if own is not None and from_approved:  # who only comes in later is in neither the shot's own list nor the picture: the plan added them
            late = rc4_approved_clip.late_sheets(direction_doc, sources).get(shot_id) or []
            own = [*own, *(a for a in late if a in (plan_job.get("reference_ids") or []) and a not in own)]
        chosen = rc3_video.keyframe_references(
            frame, own if own is not None else list(plan_job.get("reference_ids") or []), sources)
        sources = rc3_video.with_keyframe_images(sources, chosen["images"])
        keyframe_refs = {**chosen["record"], "ownSource": "direction" if own is not None else "plan"}
        clip_job = {**plan_job, "reference_ids": chosen["ids"]}
    room_set_text: str | None = None
    clip_room: dict[str, Any] | None = None
    clip_record: dict[str, Any] | None = None
    # CD-105: the keyframe's hand-off facts for this shot (its outside SET), with the switch and the scene graph on; a
    # pure stamped read before anything is paid, failing closed as STAGING does.
    handoff = settings.rc3_handoff_carry_enabled and settings.rc3_scene_graph_enabled
    carry = (rc3_handoff_carry.facts_for_shot(direction_doc, shot_id, first_frame=settings.rc3_keyframe_fixes_enabled)
             if handoff else None)
    # R0.4: which picture each background ends up with (recorded in ``envTrace``).
    trail = rc3_env_trace.PictureTrail(direction_doc.get("assetSources") or {})
    trail.step(rc3_env_trace.STATE_SHEET, sources)
    if settings.rc3_room_rules_enabled:
        # W-3 (2026-11-19): the clip continues its keyframe, so it is sent the room as the keyframe was drawn: the same
        # background picture and the same SET block. Read before anything is paid; a failed read sends no SET.
        sources, room_set_text, clip_room, clip_record = await _keyframe_room(
            runs, project_id, frame, sources, clip_job.get("reference_ids") or [],
            **({"beyond": carry["set"]} if carry and carry["set"] else {}),
        )
        if clip_room and settings.rc3_place_sets_enabled and settings.rc4_approved_room_text_enabled:
            # C-05 (S3-305): a keyframe drawn in an approved room lends that room's block, rebuilt as the keyframe had
            # it; a room refused or changed since keeps the block above, and says why. Other keyframes ask nothing.
            approved_text, approved = await rc3_approved_rooms.clip_room_text(
                project_id, frame, direction_doc.get("assetSources") or {}, list(clip_room.get("backgrounds") or {}),
                clip_record)
            if approved_text:
                room_set_text, clip_room = approved_text, {**approved, "backgrounds": clip_room.get("backgrounds")}
            elif approved:
                clip_room = {**clip_room, "approvedRoom": approved}
        trail.step(rc3_env_trace.KEYFRAME, sources)
    # R0.2 / R0.3: the shot's staging and its background binding, recorded always; each stops the clip (before anything
    # is paid) only with its guard on.
    staging_status = rc3_scene_graph.staging_status(direction_doc, shot_id, settings.rc3_scene_graph_enabled)
    run_script = await _run_script(runs, project_id, run_id)
    binding = rc3_background_binding.frame_binding(
        {"shot_id": shot_id, "asset_ids": plan_job.get("reference_ids") or []}, direction_doc.get("direction"),
        run_script, direction_doc.get("assets"),
    )
    if (settings.rc3_staging_guard_enabled and staging_status["reason"] == rc3_scene_graph.STALE_GRAPH
            and not rc3_staging_status.staging_overridden(direction_doc)):
        raise ClipStopped(rc3_staging_status.STAGING_STALE, rc3_staging_status.STAGING_STALE_MESSAGE, chain=False)
    if settings.rc3_background_binding_check_enabled and binding.get("code") in rc3_background_binding.ERRORS:
        raise ClipStopped(f"{rc3_background_binding.SHOT_PREFIX}_{binding['code']}",
                          rc3_background_binding.BINDING_MESSAGE, chain=False)
    if settings.rc4_fact_gate_enabled:
        # Slice 2 (D6): the clip continues its keyframe with exactly the approved pictures the keyframe was drawn from
        # (its frozen snapshot), never pictures read again; the gate below checks they are still approved.
        sources = rc4_fact_gate_service.from_snapshot(sources, (frame.get("factGate") or {}).get("snapshot"))
    request = rc3_video.clip_request(clip_job, frame, sources, reply_job["provider_prompt"])
    if keyframe_refs is not None:
        request["keyframeRefs"] = keyframe_refs
    # CC-13: the shot's lines and whether voice references are planned, for the gate's and the clip's frame mode (first-
    # frame mode only; off: nothing is read).
    voiced_lines: list[dict[str, Any]] = []
    planned_audio = False
    if settings.rc3_first_frame_mode_enabled:
        voiced_lines, planned_audio = _planned_voice(plan_doc, plan_job, direction_doc, run_script)
    # Fact authority, Step 6 (rc4_fact_gate_enabled): the shot's facts as the keyframe's gate checks them, the keyframe
    # itself (its current picture passed the gate, from facts still current) and every picture that may be sent, before
    # the first paid call below (the identity crops, the line's voice, Seedance). A hold stops this clip only; the chain
    # goes on to the next shot, which is checked the same way. Off: nothing is read or written.
    fact_gate: dict[str, Any] | None = None
    fact_gate_approved: dict[str, str] = {}

    async def note_gate() -> None:  # stage 2F: a render asked for with other positions keeps the gate's word on those
        if not finish_only:
            await update_clip({"factGate": fact_gate})

    # CC-2 (and CC-4's cast context): the pins the gate read, handed back.
    gate_kept: dict[str, Any] | None = ({} if settings.rc4_approved_crops_enabled or settings.rc4_cast_context_enabled
                                        else None)
    # Slice 4 (rc4_render_contract_enabled, with the gate): the clip is compiled from the same readers as its keyframe
    # (the approved layout, the solver's plan, the same WORLD/SCALE text); a keyframe drawn without the contract, or from
    # other facts or instructions, holds the clip here, before anything is paid.
    clip_contract: dict[str, Any] | None = None
    if settings.rc4_fact_gate_enabled and settings.rc4_render_contract_enabled:
        clip_contract = await rc4_render_contract_service.for_clip(
            runs, project_id, run_id, direction_doc, storyboard_doc, frame, shot_id,
            keyframe_fixes=settings.rc3_keyframe_fixes_enabled)
    if settings.rc4_fact_gate_enabled:
        fact_gate, fact_gate_approved = await _fact_gate(
            runs, ids, run_id, direction_doc, storyboard_doc, shot_id, frame, sources, live_sources,
            list(clip_job.get("reference_ids") or []), request, **({"keep": gate_kept} if gate_kept is not None else {}),
            **({"voice_refs": True} if planned_audio else {}))
        if clip_contract is not None:
            fact_gate = rc4_fact_gate.with_findings(fact_gate, clip_contract["findings"])
            if settings.rc4_visual_facts_enabled:
                # Slice 5 (S5-5): the keyframe passed its hard fact checks, or the owner accepted that very picture.
                from app.core import rc4_visual_facts  # noqa: PLC0415

                fact_gate = rc4_fact_gate.with_findings(fact_gate, rc4_visual_facts.clip_findings(frame, shot_id))
            if clip_contract.get("ok") and not finish_only:
                await update_clip({"renderContract": {
                    "factsDigest": clip_contract["factsDigest"], "sourcesDigest": clip_contract["sources"],
                    "keyframeContractId": (frame.get("renderContract") or {}).get("contractId"),
                    "keyframeImageKey": frame.get("imageKey")}})
        await note_gate()
        if fact_gate["status"] == rc4_fact_gate.HELD and not finish_only:
            raise ClipStopped(rc4_fact_gate.ERROR, rc4_fact_gate.hold_message(fact_gate))
    # RC4 SA-P4 P4-C-3 (owner decisions QPC3-5, QPC3-6): the shot's stamped reads come before the identity crops,
    # the line's TTS and Seedance, so a scene state that cannot be read stops the clip before anything is paid. They
    # are pure reads; their results go into the prompt below exactly as when they were read after the line was voiced.
    staging = (
        rc3_scene_graph.staging_for_shot(
            direction_doc, shot_id, {}, continuity=settings.rc3_continuity_fixes_enabled,
            sheet_look=settings.rc3_sheet_look_enabled,
            # CD-105 F-1: the keyframe's split place ("either side of the door: …"), and F-2/F-3: each side and the door.
            **({"split_place": settings.rc3_zone_views_enabled, "handoff": True} if handoff else {}),
        )
        if settings.rc3_scene_graph_enabled
        else None
    )
    # C-01 (S3-208 part, PC-12): with its switch on, the identity records are read here, before PERFORMANCE, so a face
    # the source hides gets no expression in the clip text or its check; the identity crops below reuse the same read.
    records: dict[str, dict[str, Any]] | None = None
    no_expression: set[str] = set()
    if settings.rc4_hidden_face_rules_enabled:
        records = await _identity_records(runs, project_id)
        no_expression = rc3_identity.face_hidden_ids(records)
    no_expression |= set(unseen_faces)
    performance = (
        rc3_scene_graph.performance_for_shot(
            # the expression the keyframe, this clip's first frame, was drawn with
            rc3_frame_prompt.as_drawn(direction_doc) if settings.rc3_place_plan_enabled else direction_doc,
            shot_id, {}, **({"face_hidden": no_expression} if no_expression else {}))
        if staging and settings.rc3_performance_enabled
        else None
    )
    if settings.rc4_story_in_clips_enabled:
        performance = rc4_approved_acting.as_approved(performance, direction_doc, shot_id)
    clip_look: str | None = None
    approved_look: dict[str, Any] | None = None
    if staging and settings.rc3_sheet_look_enabled and settings.rc4_approved_look_text_enabled:
        # C-06 (S3-205): the shot's characters with an approved Step 3 record version for their state here get the
        # keyframe's approved look lines, in a LOOK block of their own; nobody else gets a line (today's clip has none).
        looks, found = await rc4_approved_look.looks_for_shot(
            runs, project_id, run_id, direction_doc, shot_id, job_id=job.id)
        clip_look, sent = rc4_approved_look.block(
            looks, lambda: rc3_scene_graph.look_for_shot(direction_doc, shot_id, approved=looks, only_approved=True),
            lambda: None)
        approved_look = rc4_approved_look.for_draw(found, sent)
    close_up = False  # the whole clip shows no more than a detail (two pairs of shoes at a door): no face, so nothing of one is said
    if settings.rc4_story_in_clips_enabled:
        close_up = rc4_clip_story.stays_on_a_detail(direction_doc, shot_id, rc3_shot_spec.build(direction_doc, shot_id))
        if close_up:
            clip_look = rc4_clip_story.look_on_a_detail(clip_look, direction_doc, shot_id)
        clip_look = rc4_unseen_face.look_without_faces(clip_look, {f["name"] for f in unseen_faces.values()})
    if settings.rc3_mouth_rules_enabled:
        # The speaker is known only once the line is prepared (``_speaker_name``); the names it reads, read now.
        rc3_scene_graph.names_for_shot(direction_doc, shot_id)
    if settings.rc3_identity_assets_enabled:
        # Audit P1.3 (VIS-04/12/14): one head-to-toe crop per character in place of the whole sheet; a
        # hidden face or an outfit with no drawn image of its own is handled as in the keyframe.
        if records is None:
            records = await _identity_records(runs, project_id)
        face_hidden = rc3_identity.face_hidden_ids(records) | set(unseen_faces)
        visible = (rc3_shot_spec.build(direction_doc, shot_id, face_hidden) or {}).get("visibleCast") or []
        for reference in request["references"]:
            reference["stateKey"] = (sources.get(reference["assetId"]) or {}).get("stateKey")
        # CC-2 (rc4_approved_crops_enabled, with CC-1's pins): only the approved crops of each pinned picture; none is
        # cut here, and a person without them stops the clip before the line is voiced or anything rendered.
        # Review M-2: with every switch on and no pins handed back, nobody's crops are approved (fail closed).
        crop_pins = (((gate_kept or {}).get("pins") or {}) if gate_kept is not None and fact_gate is not None
                     and settings.rc4_picture_pins_enabled and settings.rc4_approved_crops_enabled else None)
        request["references"], request["identityRefs"] = await rc3_identity_assets.identity_references(
            runs, job, project_id, request["references"],
            names=rc3_scene_graph.names_for_shot(direction_doc, shot_id),
            face_hidden=face_hidden,
            outfit_changed=await rc4_approved_look.outfit_changes(
                runs, project_id, run_id, direction_doc, shot_id, visible, job_id=job.id),
            clip=True,
            limit=rc3_video.REFERENCE_LIMIT,
            **({"pins": crop_pins, "state_sheets": rc4_fact_gate.state_sheet_pictures(fact_gate_approved)}
               if crop_pins is not None else {}),
        )
        if crop_pins is not None and fact_gate is not None:
            held_crops = rc4_fact_gate.crop_findings(request["identityRefs"], shot_id)
            if held_crops:
                fact_gate = rc4_fact_gate.with_findings(fact_gate, held_crops)
                await note_gate()
                if not finish_only:
                    raise ClipStopped(rc4_fact_gate.ERROR, rc4_fact_gate.hold_message(fact_gate))
    ability_uses, ability_profiles = await ability_parts(
        runs, project_id, direction_doc, shot_id, settings.rc3_abilities_enabled
    )
    text_cards: list[dict[str, Any]] | None = None
    scene_text = await shot_scene_text(runs, project_id, run_id, direction_doc, shot_id)  # #1037 D7
    if scene_text:
        text_cards = await upload_scene_cards(project_id, scene_text)
    aspect = plan_doc.get("aspectRatio") or rc3_video.DEFAULT_ASPECT
    api_key = settings.ark_api_key
    if not api_key:
        raise ClipStopped("invalid_request", "No Ark API key configured", chain=False)

    state_machine = JobStateMachine(job.id, job.status)
    state_machine.transition_to(JobStatus.GENERATING)
    await job_queue_service.update_job_status(job.id, JobStatus.GENERATING)

    media = FfmpegMedia()
    lipsync: rc3_lipsync.Prepared | rc3_lipsync.MuxOnly | rc3_lipsync.Skipped | None = None

    async def book_tts(characters: int) -> None:
        """#1014: one ElevenLabs row per fresh synthesis; fail-open."""
        await record_tts_credit(job, characters)

    async def book_stt(seconds: float) -> None:
        """Audio V0: STT is paid per audio hour; booked as an estimate (it was never booked)."""
        with ledger_scope(_stt_ledger(job, seconds)):
            await book_rc3_cost(
                job, "elevenlabs_stt", seconds / 3600 * settings.elevenlabs_stt_usd_per_hour, estimated=True
            )

    await progress.mark(job, "voicing", update_clip)
    # E2E 2026-11-18 (L-3): a silent draft renders without voice (Audit P0.1), so it prepares no line: no TTS, no
    # lip-sync renders, no take laid. It still voiced every line it could and lip-synced those that fit.
    silent_draft = plan_doc.get("audioMode") == provider_readiness.SILENT_DRAFT
    run_doc = await runs.get_run(project_id, run_id) or {}
    spoken_script = run_doc.get("script") or {}
    # #1027 S12: what this render says, to tell a later beat or speaker edit.
    line_recorded = rc3_dialogue.spoken_line(plan_job, direction_doc.get("direction") or {}, spoken_script)
    # #1041: Seedance owns the whole soundtrack (native audio, always on since
    # intent/1080-rc3-switches-are-too-many-to-set); no ElevenLabs line is prepared, measured, warped or muxed for a clip,
    # so ``lipsync`` stays None and the checks on it below apply to no clip. A silent draft stays silent.
    native = not silent_draft
    if isinstance(lipsync, rc3_lipsync.Skipped):
        # #1030 D9: a dialogue clip without its voice is never rendered. On the RC4 path (the default, owner decision
        # 2026-11-24) a missing key renders the clip without a voice, as on integration/rc4-redesign.
        if lipsync.reason == rc3_lipsync.REASON_NO_KEY and not rc3_lipsync.rc4_audio():
            raise ClipStopped(ELEVENLABS_KEY_MISSING, "ElevenLabs key missing", chain=False)
        # D6: the dialogue cannot fit this clip even sped up; nothing is paid on Seedance.
        if lipsync.speedup is None:
            raise ClipStopped(
                LINE_TOO_LONG,
                f"The dialogue runs {lipsync.line_sec or 0:.2f}s; this "
                f"{request['durationSec']}s clip carries at most {lipsync.limit_sec or 0:.2f}s. "
                "Shorten the line or rebuild the plan.",
            )
    prepared = lipsync if isinstance(lipsync, rc3_lipsync.Prepared) else None
    # #1030 D7: several speakers or an unknown one, on the #1030 path: rendered silent, every line muxed.
    mux_only = lipsync if isinstance(lipsync, rc3_lipsync.MuxOnly) else None
    rc4_audio = rc3_lipsync.rc4_audio()
    if (
        settings.rc3_provider_readiness_enabled
        and isinstance(lipsync, rc3_lipsync.Skipped)
        and lipsync.reason in rc3_lipsync.ACCOUNT_REASONS
        and plan_doc.get("audioMode") != provider_readiness.SILENT_DRAFT
    ):
        # Audit P0.1 (VOX-02): the account cannot voice any line, so this clip and every later
        # one would render silent and be paid for. Stop before Seedance; the PD can fix the key or
        # choose a silent draft.
        what = "has no quota left" if lipsync.reason == rc3_lipsync.REASON_QUOTA else "rejected the API key"
        raise ClipStopped(
            VOICE_UNAVAILABLE,
            f"ElevenLabs {what}, so the line cannot be voiced. Nothing was rendered for this shot.",
            chain=False,
        )
    if (
        settings.rc3_voice_identity_enabled
        and isinstance(lipsync, rc3_lipsync.Skipped)
        and lipsync.reason == rc3_voice_identity.REASON_NOT_APPROVED
        and plan_doc.get("audioMode") != provider_readiness.SILENT_DRAFT
    ):
        # Audit P1.6 (VOX-09): the speaker has no approved or acknowledged voice; nothing is rendered.
        raise ClipStopped(
            rc3_voice_identity.VOICE_NOT_APPROVED,
            "The speaker has no approved voice in the Voice Bible. Approve it, or acknowledge the draft "
            "for this run. Nothing was rendered for this shot.",
            chain=False,
        )
    if (
        rc4_audio
        and isinstance(lipsync, rc3_lipsync.Skipped)
        and lipsync.reason == rc3_lipsync.REASON_PREPARE_FAILED
        and plan_doc.get("audioMode") != provider_readiness.SILENT_DRAFT
    ):
        # Owner decision R1: the take could not be made, and a clip without its line is not paid for. A
        # silent draft renders on, without the line, as it would for any line.
        logger.warning(f"[RC3-CLIP] {job.id}: the line's take could not be prepared ({lipsync.error}); not rendered")
        raise ClipStopped(VOICE_PREPARE_FAILED, VOICE_PREPARE_FAILED_MESSAGE)
    if (
        rc4_audio
        and isinstance(lipsync, rc3_lipsync.Skipped)
        and lipsync.reason == rc3_dialogue.LINE_TOO_LONG
        and _speaker_on_screen(direction_doc, plan_job, lipsync.speaker)
    ):
        # E2E 2026-11-18 (L-2): the take cannot be lip-synced in this shot, and the speaker is on screen, so the
        # render's mouth would move on its own timing under the line (clips 1-1, 1-2, 1-3, 2-7). Stop before Seedance;
        # only the take's TTS is paid. A line whose speaker is off screen is still laid as before.
        logger.warning(f"[RC3-CLIP] {job.id}: the line is longer than the shot can lip-sync "
                       f"({lipsync.line_sec} > {lipsync.limit_sec}); not rendered")
        measured = lipsync.line_sec is not None and lipsync.limit_sec is not None
        raise ClipStopped(
            LINE_DOES_NOT_FIT,
            line_does_not_fit_message(lipsync.line_sec, lipsync.limit_sec, float(request["durationSec"])) if measured
            else LINE_DOES_NOT_FIT_MESSAGE,
            fields={"lipsyncFit": {"lineSec": round(lipsync.line_sec, 2), "limitSec": round(lipsync.limit_sec, 2)}}
            if measured else None,
        )
    # Batch 2: the approved frame as Seedance's first frame, unless it needs the reference mode.
    first_frame = False
    mode_fields: dict[str, Any] = {}
    if settings.rc3_first_frame_mode_enabled:
        # CC-13: the native voice references count (planned above); the lip-sync take is never made now (#1041).
        mode, mode_reason = rc3_video.frame_mode(request, frame, prepared is not None or planned_audio,
                                                  _needs_no_sheet(direction_doc, shot_id, frame))
        first_frame = mode == rc3_video.FIRST_FRAME
        mode_fields = {"frameMode": mode, "frameModeReason": mode_reason}
    start_url = request["startImage"]["imageUrl"]
    if first_frame and settings.rc3_transitions_enabled and settings.rc3_scene_graph_enabled:
        # Batch 5: a continuous shot starts from the previous clip's last frame, at most
        # MAX_CHAIN in a row; otherwise from its own approved keyframe.
        into = rc3_scene_graph.transition_into(direction_doc, shot_id)
        if (
            into
            and into["kind"] == "continuous"
            and into["previous"]
            and 1 <= into["depth"] <= rc3_scene_graph.MAX_CHAIN
        ):
            before = next((c for c in clips if c.get("shotId") == into["previous"]), None)
            if staged is not None and not in_flight and rc4_staging_versions.clip_stale(before, staged):
                before = None  # stage 2F: it ends where nobody stands any more
            if (fact_gate is not None and before and before.get("status") == "done" and before.get("lastFrameUrl")
                    and not (rc4_fact_gate.clip_passed(before) and rc4_fact_gate.fresh(
                        before, *await _base_of(runs, ids, run_id, direction_doc, storyboard_doc, into["previous"],
                                                live_sources)))):
                # Fact authority: a previous clip that did not pass the gate lends no last frame; this clip starts from
                # its own keyframe (which passed), as when there is no previous clip. Recorded as a note.
                fact_gate = rc4_fact_gate.with_findings(fact_gate, [rc4_fact_gate.left_out(
                    f"the last frame of {into['previous']}'s clip", shot_id,
                    "that clip did not pass the fact check, or its facts changed since")])
                before = None
            if before and before.get("status") == "done" and before.get("lastFrameUrl"):
                similarity, drifted = None, False
                if settings.rc4_chain_match_enabled:
                    # Steps 6-7 audit, gap 1: the clip before may end far from the picture approved for this shot. Then
                    # the approved picture opens the clip, as it does when the two cannot be compared.
                    similarity = await _chain_similarity(before["lastFrameUrl"], start_url)
                    drifted = similarity is None or similarity < clip_checks.OPENING_MIN_SIMILARITY
                if drifted:
                    mode_fields = {**mode_fields, "frameModeReason": CHAIN_DRIFTED}
                else:
                    start_url = before["lastFrameUrl"]
                    mode_fields = {"frameMode": "chain", "frameModeReason": None, "chainedFrom": into["previous"],
                                   # Which last frame it opened on: another one later says the clip before was redone.
                                   "chainedFromFrameKey": before.get("lastFrameKey")}
                if settings.rc4_chain_match_enabled:
                    mode_fields["chainSimilarity"] = similarity
    if previous.get("chainSimilarity") is not None and "chainSimilarity" not in mode_fields:
        mode_fields = {**mode_fields, "chainSimilarity": None}
    if previous.get("chainedFromFrameKey") and "chainedFromFrameKey" not in mode_fields:
        mode_fields = {**mode_fields, "chainedFromFrameKey": None}  # this draw continues from no clip
    # Step 6 story audit, part 1 (rc4_story_in_clips_enabled): the approved words of this shot, and who or what only comes
    # in during it. A clip that would open on a picture already showing that is stopped here, before anything is paid.
    story: str | None = None
    comes_later: dict[str, list[dict[str, str]]] = {"people": [], "items": []}
    goes_on_from: str | None = None  # part 2: the shot this one goes straight on from
    goes_on_to: str | None = None  # ... and the one that goes straight on from this
    if settings.rc4_clip_joins_enabled and settings.rc3_scene_graph_enabled:
        follows = rc4_clip_joins.going_on(direction_doc, spoken_script, run_doc.get("sceneTimelineOverrides"))
        goes_on_from = follows.get(shot_id)
        goes_on_to = next((s for s, before in follows.items() if before == shot_id), None)
    approved_clip = rc4_approved_clip.of(direction_doc, shot_id)  # stage 6; None: told as before
    approved_record: dict[str, Any] | None = None
    line_whose: rc4_clip_story.Whose | None = None
    held_now: tuple[str, str] | None = None  # stage 6: a render already paid for is finished, and no other is bought with this text
    if settings.rc4_story_in_clips_enabled:
        said_names = rc3_script.entity_names(run_doc.get("storyPack") or {})
        staged_names = rc3_scene_graph.names_for_shot(direction_doc, shot_id)
        comes_later = rc4_clip_story.later(direction_doc, shot_id, said_names, staged_names)
        comes_later = (rc4_approved_clip.comes_later(approved_clip, comes_later, staged_names, said_names) if approved_clip
                       else rc4_clip_story.as_drawn(comes_later, frame))
        # In the reference mode too: the picture is still what the clip is drawn after, and a redraw that failed leaves its
        # own references beside the older picture, which changes the mode.
        too_early = rc4_clip_story.hold(rc4_approved_clip.seen_early(approved_clip, comes_later), frame) if (
            mode_fields.get("frameMode") != "chain") else None
        # Stage 6: a render already paid for is finished, whatever is found now.
        if too_early and not finish_only and not (approved_clip and in_flight):
            raise ClipStopped(rc4_clip_story.HELD, too_early)
        if too_early and approved_clip:
            held_now = (rc4_clip_story.HELD, too_early)
        if approved_clip:
            # Read back from the text itself, before anything is paid: the people and the doors of the approved picture, and no others.
            line_whose = functools.partial(rc4_approved_clip.whose, clip=approved_clip, names=staged_names)
            staging = rc4_approved_clip.staging(staging, approved_clip, staged_names)
            opening, _ = rc4_clip_story.staging(staging, direction_doc, shot_id, comes_later, doors_told=False, whose=line_whose)
            unlike = rc4_approved_clip.named(rc4_approved_clip.differs(opening, approved_clip, staged_names), approved_clip, staged_names)
            approved_record = rc4_approved_clip.record(approved_clip, unlike, staged_names, rc4_approved_clip.contradicts(
                request.get("providerPrompt"), approved_clip, {**said_names, **staged_names}))
            if rc4_approved_clip.held(unlike) and in_flight:
                held_now = (rc4_approved_clip.HOLD, rc4_approved_clip.message(unlike))
            elif rc4_approved_clip.held(unlike):
                raise ClipStopped(rc4_approved_clip.HOLD, rc4_approved_clip.message(unlike), fields={"approvedClip": approved_record})
        if settings.rc4_end_picture_enabled:
            known = {i["id"] for i in comes_later["items"]}
            comes_later = {**comes_later, "items": [*comes_later["items"], *(
                i for i in rc4_clip_story.brought_out(direction_doc, shot_id, said_names) if i["id"] not in known)]}
        story = rc4_clip_story.block(direction_doc, shot_id, said_names, staged_names,
                                     rc4_clip_joins.just_before(direction_doc, goes_on_from), close_up=close_up,
                                     as_approved=approved_clip is not None)
    # CC-13 (D-CC-3): a voiced shot in first-frame mode is sent no reference audio; its approved voice is laid afterwards
    # by a re-voice. Planned now, from reads only, before anything is paid; a voice the Voice Bible refuses stops it here.
    voice_after: dict[str, Any] | None = None
    if (settings.rc3_first_frame_mode_enabled and native and rc3_dialogue.shot_lines(
            plan_job, direction_doc.get("direction") or {}, spoken_script)["lines"] != voiced_lines):
        # CC-13 review M-4: the mode was chosen from the run's script as first read; the lines the render speaks come
        # from a second read. They must be the same lines, or a voiced shot could go out unmarked. Nothing is paid yet.
        raise ClipStopped(SCRIPT_CHANGED, f"{SCRIPT_CHANGED}: the script could not be read the same way twice, so this "
                          "clip was not rendered. Nothing was charged; try again.", chain=False)
    if ((first_frame or rc4_voice_after.lays_layers()) and voiced_lines
            and rc4_first_frame_voice.enabled(settings)):
        try:
            voice_after = await rc4_voice_after.plan(project_id, plan_job, direction_doc, spoken_script, plan_doc,
                                                     voiced_lines, voice_identity=settings.rc3_voice_identity_enabled)
        except rc3_voice_identity.VoiceNotAllowedError as refused:
            raise ClipStopped(
                rc3_voice_identity.VOICE_NOT_APPROVED,
                "The speaker has no approved voice in the Voice Bible. Approve it, or acknowledge the draft "
                "for this run. Nothing was rendered for this shot.",
                chain=False,
            ) from refused
    # #1037 D7: no card in first-frame mode, where the approved frame (drawn with its card) is the only image.
    bound = await _bind_prompt(
        project_id, run_id, request, direction_doc, runs, first_frame, None if first_frame else text_cards
    )
    if clip_contract is not None and clip_contract.get("ok"):
        # Slice 4 (S4-1, S4-4): 06's video text screened against the keyframe's snapshot, as 05's was; a removed
        # sentence is a note on the clip's gate record. ``providerPrompt`` and the currency checks keep the text as made.
        screened = rc4_render_contract.screen(
            bound["sent_prompt"], record=clip_contract["record"], plan=clip_contract["plan"],
            rooms=clip_contract["rooms"], finishes=rc4_render_contract.finish_words(
                clip_contract["record"], clip_contract["rooms"]), field="06",
            aspect=rc4_render_contract_service.aspect_of(frame.get("aspectRatio")))
        bound = {**bound, "sent_prompt": screened["text"]}
        if fact_gate is not None and screened["removed"]:
            fact_gate = rc4_fact_gate.with_findings(fact_gate, rc4_render_contract.removed_notes(screened["removed"],
                                                                                                 shot_id))
            await note_gate()
    card_refs = bound.get("sceneTextRefs") or []
    # The roster numbers the cards right after the sheets, so they are sent there, before any effect reference.
    bound_count = len(request["references"])
    if not first_frame:
        # W7: the ability's effect reference, after the roster and within the reference limit.
        room = max(0, rc3_video.REFERENCE_LIMIT - len(request["references"]) - len(card_refs))
        effects = story_abilities.effect_references(ability_uses, ability_profiles)
        request["references"].extend({k: e[k] for k in ("assetId", "name", "imageRef")} for e in effects[:room])
    if fact_gate is not None:
        # Fact authority: the references as they will be sent (crops in place of sheets, effects) trace to the pictures
        # checked before anything was paid; otherwise nothing is voiced or rendered.
        fact_gate = rc4_fact_gate.with_findings(
            fact_gate, rc4_fact_gate.final_findings(request["references"], fact_gate_approved, shot_id))
        await note_gate()
        if fact_gate["status"] == rc4_fact_gate.HELD and not finish_only:
            raise ClipStopped(rc4_fact_gate.ERROR, rc4_fact_gate.hold_message(fact_gate))
    # CC-4 (rc4_cast_context_enabled): the approved versions and pictures of the people this clip sends, read before the
    # line is voiced or anything rendered (review M-4). In first-frame mode the keyframe is the only picture sent, so no
    # person's picture is recorded (review M-1).
    cast_context = (await rc4_cast_context_service.for_references(
        runs, project_id, run_id, direction_doc, shot_id, [] if first_frame else request["references"], "clip",
        face_hidden=rc3_identity.face_hidden_ids(records) if records else (),
        pins=(gate_kept or {}).get("pins"), extra={"mode": "first_frame" if first_frame else "references"},
        # Phase B review M-1: each person's name as the roster sent it; look words only for whom C-06 sent them (the clip
        # profile has no height).
        labels=rc4_cast_context_service.roster_names(bound.get("roster")),
        looked=set((approved_look or {}).get("sent") or []))
        if settings.rc4_cast_context_enabled else None)
    if keyframe_refs is not None:
        # S3-409's measure (review M-3): only when there is something to compare. In first-frame mode the keyframe is
        # the only image, and a keyframe with no recorded references has nothing to compare: both are "not measured"
        # (mismatches None), never 0 mismatches.
        measured = not first_frame and keyframe_refs["source"] == "keyframe"
        keyframe_refs["measured"] = measured
        keyframe_refs["mismatches"] = rc3_video.reference_mismatches(
            frame, request["references"], allowed_extra=keyframe_refs["own"]) if measured else None
        keyframe_refs["ownNotDrawn"] = rc3_video.own_not_drawn(
            frame, request["references"], keyframe_refs["own"]) if measured else []
    # The spoken line goes only into what is sent (D4/R4); providerPrompt and the text check
    # (R19) stay on the prompt without it.
    if native:
        # #1041: native_prompt below names every line and its speaker.
        sent_prompt = bound["sent_prompt"]
    elif prepared and settings.rc3_mouth_rules_enabled:
        # Batch 7 (#973): name the speaker and close every other mouth.
        sent_prompt = named_speak_prompt(
            bound["sent_prompt"], prepared.text, _speaker_name(direction_doc, shot_id, prepared.speaker)
        )
    elif prepared:
        sent_prompt = lipsync_warp.speak_prompt(bound["sent_prompt"], prepared.text)
    elif mux_only:
        # #1030 D7: a muxed multi-voice clip names every line.
        sent_prompt = lipsync_warp.speak_prompt(bound["sent_prompt"], " ".join(line.text for line in mux_only.lines))
    elif settings.rc3_mouth_rules_enabled:
        # Batch 7: no lip-synced line, so no mouth moves; a skipped line plays as narration.
        sent_prompt = f"{bound['sent_prompt'].rstrip()}\n{NOBODY_SPEAKS}"
    else:
        sent_prompt = bound["sent_prompt"]
    story_fixed: list[str] = []
    door_lines: list[str] = []
    place_now: dict[str, Any] = {}  # the approved place and camera of the clip's first picture
    beyond: dict[str, dict[str, str]] = {}  # who stands on the other side of a door from that camera
    if story:
        sent_prompt = rc4_clip_story.with_story(sent_prompt, story, rc3_binding.FIRST_FRAME_LINE if first_frame else None)
        staging, story_fixed = rc4_clip_story.staging(staging, direction_doc, shot_id, comes_later, doors_told=approved_clip is None, whose=line_whose)
        if staging:
            place_now = await _place_of_the_picture(runs, project_id, frame, clip_contract)
            door_lines = rc4_clip_story.doors_move(direction_doc, shot_id, goes_on_to, **place_now)
            beyond = rc4_clip_story.beyond_a_door(
                direction_doc, shot_id, **place_now, stand=((carry or {}).get("camera") or {}).get("zone"))
            staging = rc4_clip_story.on_their_side(staging, comes_later, beyond, staged_names, line_whose) or staging
            door_lines += rc4_clip_story.stops_from_beyond(direction_doc, shot_id, beyond, staged_names)
            staging = "\n".join([staging, *door_lines])
    if staging and performance and not (story and (close_up or _only_a_part(direction_doc, shot_id, frame))):
        # (A shot of no more than a shoe is told nothing of a gaze or a jaw: told of one, the camera goes looking for it.)
        # Batch 4: how each character in frame performs, from the lexicon (read before any payment, above).
        acted = rc4_clip_story.only_faces_seen(performance, direction_doc, shot_id, staged_names) if story else performance
        staging = f"{staging}\n\n{acted}"
    if staging and handoff:
        if carry and carry["camera"] and carry["camera"].get("line"):
            # CD-105 F-4a (review, information gap): the clip has no FRAMING; the keyframe's camera line, word for word.
            staging = f"{staging}\n{carry['camera']['line']}"
        # CD-105 F-2: the video instruction above was written without STAGING; STAGING wins where they disagree.
        # Hands off the door: the line also covers how a door is blocked, when STAGING says so (switch on).
        staging = f"{staging}\n{rc3_door_hands_off.wins_line(staging, rc3_handoff_carry.STAGING_WINS)}"
    if staging and story:
        staging = f"{staging}\n{rc4_clip_story.WINS_AS_APPROVED if approved_clip else rc4_clip_story.WINS}"
    staging_said, look_said = staging, clip_look
    if settings.rc4_clip_sleeve_words_enabled:
        # Research 2026-12-30: only what Seedance is told; the last picture and the records keep the approved words.
        told = f"{sent_prompt}\n{staging or ''}\n{clip_look or ''}"
        staging_said, look_said = rc4_clip_sleeves.clothes(staging, told), rc4_clip_sleeves.clothes(clip_look, told)
    if staging:
        # Batch 3: where everyone is, what they wear and hold, and what changes in this shot.
        sent_prompt = f"{sent_prompt.rstrip()}\n\n{staging_said}"
    if look_said:
        # C-06: the approved look lines, as the keyframe's LOOK block words them.
        sent_prompt = f"{sent_prompt.rstrip()}\n\n{look_said}"
    unseen = rc4_unseen_face.clip_block({w: f for w, f in unseen_faces.items() if w in (
        rc3_scene_graph.in_frame_of(direction_doc, shot_id) or [])}) if story and not close_up else None
    if unseen:
        sent_prompt = f"{sent_prompt.rstrip()}\n\n{unseen}"
    if clip_contract is not None and clip_contract.get("ok"):
        # Slice 4 (S4-4): the keyframe's WORLD and SCALE word for word (same layout, designs, sizes, doors, camera), and
        # that the set holds for the whole clip.
        # the keyframe's out-of-frame line as it was sent (its facts, checked equal above, give the same pictures)
        facts_block = rc4_render_contract.clip_facts(clip_contract["world"],
                                                     (frame.get("renderContract") or {}).get("worldExtras"))
        if facts_block:
            sent_prompt = f"{sent_prompt.rstrip()}\n\n{facts_block}"
    # Research 2026-12-30: a clip that uncovers nothing its first picture leaves out is not told of it by name (it was drawn
    # into the room: 3-4). Only where the picture's own place list is sent, and only a shot with a door: in 1-2, outdoors, it
    # helped nothing and the light was less steady (3 against 3).
    in_picture_only = bool(
        settings.rc4_clip_out_of_picture_enabled and settings.rc4_clip_place_drawn_enabled and first_frame and story
        and rc4_clip_story.place_drawn(frame.get("sentPrompt"))
        and place_now and rc4_clip_review_words.nothing_new_in_view(direction_doc, shot_id, **place_now))
    place_text = None if clip_contract is not None and clip_contract.get("ok") else (
        rc4_clip_story.place_stays(direction_doc, shot_id, **place_now, in_picture_only=in_picture_only) if place_now
        else f"{rc4_clip_story.STAYS} {rc4_clip_story.BUT_THE_STORY}" if first_frame and story else None)
    if place_text:
        sent_prompt = f"{sent_prompt.rstrip()}\n\n{place_text}"
    drawn_place = rc4_clip_story.place_drawn(frame.get("sentPrompt"), in_picture_only) if (
        settings.rc4_clip_place_drawn_enabled and place_text and first_frame) else None
    if drawn_place:
        # Owner review of 3-3 and 3-4 2026-12-20: the room the first picture was drawn from, so a moving camera keeps it.
        sent_prompt = f"{sent_prompt.rstrip()}\n\n{drawn_place}"
    doors_text = rc4_clip_review_words.block(direction_doc, shot_id, **place_now,
                                             clip_sec=float(request.get("durationSec") or 0.0) or None,
                                             in_picture_only=in_picture_only and bool(drawn_place)) if (
        settings.rc4_clip_review_words_enabled and place_now) else None
    if doors_text:
        # Owner review 2026-12-20 (3-3, 3-4, 3-5): every door by its look and size, once and one way, pulled where it is pulled.
        sent_prompt = f"{sent_prompt.rstrip()}\n\n{doors_text}"
    if room_set_text:
        # W-3: the keyframe's SET block, and that the set holds still for the whole clip.
        sent_prompt = f"{sent_prompt.rstrip()}\n\n{room_set_text}\n{rc3_places.CLIP_SET_RULE}"
    lasting = rc3_state_refs.lasting_block(lasting_states, direction_doc.get("assetSources") or {})
    if lasting:
        sent_prompt = f"{sent_prompt.rstrip()}\n\n{lasting}"
    ability_text = story_abilities.block(ability_uses, ability_profiles)
    if ability_text:
        sent_prompt = f"{sent_prompt.rstrip()}\n\n{ability_text}"
    # Batch 1: Seedance turns a described second framing into a hard cut inside the clip.
    sent_prompt = f"{sent_prompt.rstrip()}\n{ONE_CONTINUOUS_SHOT}"
    if settings.rc3_no_lettering_enabled:
        # V-04: lettering drawn in a keyframe carries into the clip.
        sent_prompt = f"{sent_prompt.rstrip()}\n{NO_LETTERING}"

    # #1041: Seedance makes the dialogue and effects in the render itself. Gated; everything
    # below is byte-identical when off. Merge (#1057): the native lines wrap the prompt with rc4's
    # blocks above, and the provider-text clean runs after, so no ID reaches Seedance either way.
    native_found: dict[str, Any] = {}
    line_sources: dict[str, str] | None = None  # whose mouth says each line (rc4_native_line_wording_enabled)
    render_speaks_nothing = False  # every line is laid afterwards, so the render was asked for none
    voice_cast: dict[str, Any] | None = None  # CC-4 slice 3: the native voices' cast context (switch on only)
    voice_refs_dropped = False  # CC-4 review H-1: set when a render was retried without the voice references
    native_labels: dict[str | None, str] = {}
    native_refs: list[rc3_native.SpeakerReference] = []
    if native:
        native_found = rc3_dialogue.shot_lines(
            plan_job, direction_doc.get("direction") or {}, spoken_script
        )
        roster_names = {
            r["assetId"][len(rc3_binding.CHARACTER_PREFIX):]: r["name"]
            for r in bound["roster"]
            if (r.get("assetId") or "").startswith(rc3_binding.CHARACTER_PREFIX) and r.get("name")
        }
        if story:  # first-frame mode binds no picture to a name, and the speaker was called "Speaker 1"
            roster_names = {**staged_names, **roster_names}
        native_labels = native_core.label_map(native_found["lines"], roster_names)
        if settings.rc4_native_line_wording_enabled and native_found["lines"]:
            direction = direction_doc.get("direction") or {}
            line_sources = rc3_dialogue.line_sources(
                plan_job, direction, spoken_script,
                {s: rc3_scene_graph.in_frame_of(direction_doc, s) for s in plan_job.get("shot_ids") or []})
            laid_after = (voice_after or {}).get("status") in (rc4_first_frame_voice.NEEDED, rc4_first_frame_voice.FAILED)
            asked = [line for line in native_found["lines"] if not (
                laid_after and line.get("speaker")
                and line_sources.get(line["beat_id"], rc3_dialogue.MOUTH) != rc3_dialogue.MOUTH)]
            render_speaks_nothing = not asked
            # 06 wrote the line into its own text too: said once, below, or not at all when the voice step lays it.
            asked_beats = {line["beat_id"] for line in asked}
            for line in native_found["lines"]:
                mark = LINE_BELOW if line["beat_id"] in asked_beats else SILENT_LINE
                for text in (_raw_beat_text(spoken_script, line["beat_id"]), line["text"]):
                    sent_prompt = _without_line(sent_prompt, text, mark)
            native_found = {**native_found, "lines": asked}
            if render_speaks_nothing:
                sent_prompt = f"{sent_prompt.rstrip()}\n{NOBODY_SPEAKS}"
        record_voices = rc4_record_voice_service.enabled(settings)
        if settings.rc4_cast_context_enabled and record_voices and native_found.get("lines"):
            # CC-4 slice 3: whose approved Step 3 voice facts (CC-7: gender, life stage) choose the voices, their
            # versions and a digest of those facts, read before any voice is made (a paid call).
            voice_cast = await rc4_cast_context_service.for_voices(runs, project_id, run_id, native_found["lines"])
        try:
            # CC-13: a clip in first-frame mode makes no voice reference: none could be sent (the provider refuses it), so
            # no TTS is paid for one. Without CC-13 a clip with references planned is not in first-frame mode here.
            native_refs = [] if first_frame else await rc3_native.prepare_references(
                project_id=project_id,
                found=native_found,
                labels=native_labels,
                tmpdir=tmpdir,
                media=media,
                api_key=settings.elevenlabs_api_key,
                on_tts=book_tts,
                **({"record_voices": True, "acknowledged": plan_doc.get("voiceAcknowledged")}
                   if record_voices else {}),
            )
        except rc3_voice_identity.VoiceNotAllowedError as refused:
            # CC-7: the native clip speaks only a voice the Voice Bible allows, as the lip-sync path did (VOX-09).
            raise ClipStopped(
                rc3_voice_identity.VOICE_NOT_APPROVED,
                "The speaker has no approved voice in the Voice Bible. Approve it, or acknowledge the draft "
                "for this run. Nothing was rendered for this shot.",
                chain=False,
            ) from refused
        if voice_cast is not None and "refused" not in voice_cast:
            # CC-4 review H-1: which considered speakers were voiced (a reference made and sent); no new read.
            voice_cast = {**voice_cast, "voiced": sorted({r.speaker for r in native_refs})}
        sent_prompt = native_core.native_prompt(
            sent_prompt, native_found["lines"], native_labels, [r.name for r in native_refs], line_sources
        )
        if settings.rc4_clip_review_words_enabled and native_found["lines"]:
            sent_prompt = f"{sent_prompt.rstrip()}\n{rc4_clip_review_words.LIPS}"  # a listener's lips moved (owner, 2026-12-20)
    if settings.rc4_clip_review_words_enabled:
        # Owner review 2026-12-20 (3-3, 3-4): the clip cut to another angle and drew a place in no approved picture there.
        # 3-7: three seconds after the line looked like a still picture in dead silence.
        sent_prompt = (f"{rc4_clip_review_words.TAKE}\n\n{sent_prompt.strip()}\n"
                       f"{rc4_clip_review_words.QUIET}")
    glare = rc4_clip_review_words.backlight(direction_doc, shot_id) if settings.rc4_backlight_words_enabled else None
    if glare:
        # Owner review of 1-2 2026-12-20: a backlight that surges is glare around the person, never a flicker of the picture.
        sent_prompt = f"{sent_prompt.rstrip()}\n{glare}"
    # Audit P0.5 (VIS-03): no ID reaches Seedance, even one the roster could not bind.
    names = provider_text.names_for(await runs.get_run(project_id, run_id), {}, request.get("providerPrompt"))
    sent_prompt = provider_text.clean(sent_prompt, names)

    end_picture: dict[str, Any] | None = None
    hands = rc4_clip_story.reaching_in(direction_doc, shot_id, staged_names) if settings.rc4_end_picture_enabled and story else []
    # Owner review of 3-3, 3-4, 3-8 2026-12-20: a long clip is also sent a last picture, so its room is held at both ends.
    long_clip = settings.rc4_end_picture_long_enabled and rc4_end_picture.is_long(request.get("durationSec"))
    if long_clip and approved_clip is not None and rc4_end_picture.camera_leaves(direction_doc, shot_id, settings.rc4_end_picture_closer_enabled):
        # Test 6D (2026-12-29): an edit of the first picture cannot follow a camera that slides, turns or pulls back. Whoever comes in is sent
        # their sheet there (``_needs_no_sheet``); a stopped door, a thing taken out, and who shows only in part went wrong in words alone
        # (shots 1-4 and 3-5), so for them it is drawn and checked as before.
        long_clip = False
    if settings.rc4_end_picture_enabled and not finish_only and story and first_frame and rc4_end_picture.needed(
            direction_doc, shot_id, comes_later, hands, long=long_clip):
        # Step 6 story audit: an ending that words alone do not bring about is drawn first and sent as the last frame. Drawn
        # and checked before the render is paid for; one that does not show the approved ending stops the clip here.
        coming = {p["id"] for p in comes_later["people"]}
        things = await _things_taken_out(runs, ids, direction_doc, storyboard_doc, shot_id, comes_later, live_sources)
        shown = [t["name"] for t in things]
        nearer = rc4_end_picture.closer(direction_doc, shot_id) if settings.rc4_end_picture_closer_enabled else None
        doors_then: list[dict[str, Any]] = []
        holds: list[dict[str, str]] | None = None
        whose: list[dict[str, str]] | None = None
        door_first: dict[str, Any] | None = None
        if approved_clip is not None:
            holds = rc4_end_picture.held(direction_doc, shot_id, staged_names, coming)
            whose = rc4_end_picture.placed(direction_doc, shot_id, staged_names, said_names)
            if settings.rc4_end_picture_closer_enabled:
                nearer = rc4_end_picture.moves_nearer(direction_doc, shot_id)
            doors_then = rc4_end_picture.doors_at_end(direction_doc, shot_id, **place_now, aspect=rc4_render_contract_service.aspect_of(aspect))
            if rc4_end_picture.opened(doors_then):  # test 6D-2: a door is opened alone first, and the people are drawn into that picture
                door_first = {"text": lambda wrong: provider_text.clean(rc4_end_picture.open_prompt(direction_doc, shot_id, doors_then, wrong), names),
                              "questions": rc4_end_picture.open_questions(doors_then)}
        try:
            end_picture = await rc4_end_picture_draw.make(
                job, project_id=project_id, run_id=run_id, aspect=aspect, first_url=start_url,
                prefix=f"rc3/{project_id}/{run_id}/video/{plan_id}/clips/{shot_id}/{_take(job)}",
                first_key=str(mode_fields.get("chainedFromFrameKey") or frame.get("imageKey")),
                sheets=[r for r in request["references"] if str(r.get("assetId") or "").removeprefix(
                    rc3_binding.CHARACTER_PREFIX) in coming] + things,
                text=lambda wrong: provider_text.clean(rc4_end_picture.prompt(
                    direction_doc, shot_id, names=staged_names, said=said_names, found=comes_later, beyond=beyond,
                    doors=door_lines, look="\n".join(x for x in (clip_look, unseen) if x) or None, wrong=wrong, objects=shown,
                    hands=hands, places=doors_then, holds=holds, whose=whose), names),
                questions=rc4_end_picture.questions(direction_doc, shot_id, comes_later, beyond, door_lines, shown, hands,
                                                        close=settings.rc4_close_look_enabled, places=doors_then, closer=bool(nearer), holds=holds, whose=whose),
                before=previous.get("endPicture"), must=[*rc4_end_picture.must_be(direction_doc, shot_id, door_lines),
                                                         *rc4_close_look.hands_named(direction_doc, shot_id, last=True)],
                # Owner review of 3-4 2026-12-20: an edit keeps the framing, so a camera that moves closer is cut closer.
                moves_closer=nearer, door_first=door_first,
                mend_words=None if approved_clip is None else lambda wrong, must: provider_text.clean(rc4_end_picture.mend_prompt(
                    wrong, [line for d in doors_then if (line := rc4_end_picture.stands(d, doors_then))], must), names))
        except Exception as exc:
            logger.exception(f"[RC3-CLIP] {job.id}: no last picture")
            raise ClipStopped(rc4_end_picture.NOT_DRAWN, rc4_end_picture.FAILED.format(
                why=(str(exc) or type(exc).__name__)[:200]),
                fields={"endPicture": exc.record} if isinstance(exc, rc4_end_picture_draw.UnfinishedError) else None) from exc
        if end_picture["wrong"]:
            raise ClipStopped(rc4_end_picture.WRONG, rc4_end_picture.HELD.format(why="; ".join(end_picture["wrong"])),
                              fields={"endPicture": end_picture})
        sent_prompt = sent_prompt.replace(rc3_binding.FIRST_FRAME_LINE,
                                          f"{rc3_binding.FIRST_FRAME_LINE} {rc4_end_picture.last_frame_line(comes_later, bool(rc4_clip_story.stopped_doors(direction_doc, shot_id)), long=long_clip)}", 1)

    if story and close_up:
        sent_prompt = rc4_clip_story.shows_only_that(sent_prompt)
    long_prompt: str | None = None
    if settings.rc4_compact_prompt_enabled and story and first_frame and approved_clip is None:
        # (Not for a clip of the approved positions: the short text has no words for who is not there yet, and the guard read the long one.)
        # Seedance research 2026-12-20: the same approved facts in a short, single-language text (rc4_compact_prompt).
        long_prompt = sent_prompt
        sent_prompt = provider_text.clean(_compact_prompt(
            request.get("providerPrompt"), staging, clip_look, unseen_faces, direction_doc, shot_id,
            place_now or await _place_as_approved_now(runs, project_id, frame),
            native_found.get("lines") if native else None, native_labels,
            [rc4_compact_prompt.Line(_speaker_name(direction_doc, shot_id, prepared.speaker), prepared.text)]
            if prepared and not native else [],
            silent=render_speaks_nothing, end_frame=bool(end_picture)), names)
    submit = VideoSubmitRequest(
        prompt=sent_prompt,
        image_url=start_url,
        image_end_url=end_picture["imageUrl"] if end_picture else None,
        reference_image_urls=[]
        if first_frame
        else [r["imageRef"] for r in request["references"][:bound_count]]
        + [c["imageRef"] for c in card_refs]
        + [r["imageRef"] for r in request["references"][bound_count:]],
        duration=request["durationSec"],
        aspect_ratio=aspect,
        generate_audio=prepared is not None or native,
        reference_audio_url=prepared.reference_url if prepared else None,
        reference_audio_urls=[r.url for r in native_refs],
        send_reference_audio=prepared is not None or bool(native_refs),
        # The plan chose the length (5/8/10, or any whole 4-10 s with the shot budget gate).
        exact_duration=True,
        bind_frames=first_frame,
        return_last_frame=settings.rc3_first_frame_mode_enabled,
    )
    # #1041: a provider refusal (the audio copyright filter) retries once without the voice
    # references; the audio is still Seedance's own.
    no_ref_submit = submit.model_copy(
        update={"reference_audio_urls": [], "send_reference_audio": False}
    )
    render_pins: dict[str, Any] | None = None
    if settings.rc4_render_pins_enabled:
        # C-07 (S3-407A): the views, crops and sheets this clip is sent and the record versions it is made from, and
        # what changed since its keyframe was drawn (reported, never redrawn; fail-open). The submit is unchanged.
        render_pins = await rc4_render_pins.clip_pins(
            runs, project_id, run_id, direction_doc, shot_id, frame, request["references"], sources, job_id=job.id)
    prefix = f"rc3/{project_id}/{run_id}/video/{plan_id}/clips/{shot_id}/{_take(job)}"
    submit_json = submit.model_dump(mode="json")
    if not submit.reference_audio_urls:
        submit_json.pop("reference_audio_urls")   # gate off: the stored submit is unchanged
    if not finish_only:
        await upload_json_object(f"{prefix}.json", {"model": SEEDANCE_MODEL, "submit": submit_json})
    lipsync_fields: dict[str, Any] = {}
    if mux_only:
        lipsync_fields = {"lipsyncStatus": "fallback", "lipsyncReason": mux_only.reason}
    if isinstance(lipsync, rc3_lipsync.Skipped):
        lipsync_fields = {"lipsyncStatus": "skipped", "lipsyncReason": lipsync.reason}
        if lipsync.line_sec is not None and lipsync.limit_sec is not None:
            lipsync_fields["lipsyncFit"] = {
                "lineSec": round(lipsync.line_sec, 2),
                "limitSec": round(lipsync.limit_sec, 2),
            }
    await update_clip(
        # Stage 2F: what a render was asked for with other positions stays written as this job wrote it then.
        {"status": "generating", "error": None} if finish_only else {
            "order": order,
            "jobKey": plan_job["job_id"],
            # A resumed clip stays generating, so one stopped again before it polls still finds its task.
            "status": "generating" if own_task else "submitting",
            "jobId": job.id,
            "model": SEEDANCE_MODEL,
            "generateAudio": submit.generate_audio,
            "aspectRatio": aspect,
            "frameImageKey": frame.get("imageKey"),
            "storyboardDigest": storyboard_doc.get("storyboardDigest"),
            **staging_asked,
            # #1027 S12: what this render said, to tell a later beat or speaker edit; and, merge 2026-11-24, what #1027
            # currency compares (``rc3_video.input_references``), before the RC4 parts. Only with #1027 on.
            **(
                {
                    "spokenLine": line_recorded,
                    "inputReferences": rc3_video.clip_request(
                        plan_job, frame, live_sources, reply_job["provider_prompt"]
                    )["references"],
                }
                if settings.rc3_per_shot_currency_enabled
                else {}
            ),
            "submitKey": f"{prefix}.json",
            "error": None,
            **request,
            "sentPrompt": sent_prompt,
            **({"longPrompt": long_prompt, "promptVersion": rc4_compact_prompt.VERSION} if long_prompt else {}),
            "stagingBlock": staging,
            # Step 6 story audit: which approved words the clip was sent and which staging notes they put right; which clip
            # it goes on from.
            **({"story": {"version": rc4_clip_story.VERSION, "block": story, "putRight": story_fixed, "doors": door_lines}}
               if settings.rc4_story_in_clips_enabled else {}),
            **({"goesOnFrom": goes_on_from} if settings.rc4_clip_joins_enabled else {}),
            # Stage 6: who comes in later and how it ends as approved in Step 4, and what its guard found (None: told as before).
            **({"approvedClip": approved_record} if from_approved else {}),
            # The last picture this clip was sent (None: it was sent its first picture only).
            **({"endPicture": end_picture} if settings.rc4_end_picture_enabled else {}),
            # W-3: which background picture the keyframe lent the clip, and which SET it was sent.
            **({"roomSet": clip_room} if clip_room else {}),
            # C-07: this clip's pins and its keyframe's checked, every key written.
            **({"renderPins": render_pins} if render_pins is not None else {}),
            # C-06: whose approved look this clip was sent, and why the others were not.
            **({"approvedLook": approved_look} if approved_look is not None else {}),
            # R0.1/R0.2/R0.4 (D8, D11): the configuration this clip ran with, and what it actually used.
            "runConfig": rc3_env_config.run_record(plan_doc.get("envConfig")),
            "envTrace": _clip_trace(
                staging_record=rc3_scene_graph.staging_record(staging_status, staging), direction_doc=direction_doc,
                request=request, trail=trail, clip_room=clip_room, clip_record=clip_record,
                room_set_text=room_set_text, binding=binding, submit=submit, first_frame=first_frame,
                mode_fields=mode_fields,
            ),
            # Warn-only (#1010 D5): Hangul share of the text sent to Seedance.
            "providerTextCheck": rc3_language.provider_text_check(
                bound["sent_prompt"], [r["name"] for r in bound["roster"] if r.get("name")]
            ),
            "imageRoster": bound["roster"],
            "unboundTags": bound["unbound_tags"],
            "imageBinding": True,
            **mode_fields,
            **(
                {
                    "sceneText": scene_text,
                    "sceneTextRefs": card_refs,
                    "sceneTextNoRoom": bool(bound.get("sceneTextNoRoom")),
                }
                if scene_text is not None
                else {}
            ),
            **lipsync_fields,
        }
    )

    # CC-13 review H-1: a draw made without a voice mark drops an earlier draw's mark and raw render, so a later re-voice
    # never lays a line over the old render (the old render stays held from the cut through its history entry).
    stale_voice = {"rawVideoKey": None, "voiceAfter": None} if voice_after is None and previous.get("voiceAfter") else {}
    if previous.get(rc4_first_frame_voice.CHECKED):  # owner 2026-12-16: a new draw clears the voice check
        stale_voice = {**stale_voice, rc4_first_frame_voice.CHECKED: None}
    if previous.get("joinCheck"):  # it was about the earlier render's first picture
        stale_voice = {**stale_voice, "joinCheck": None}
    reuse_key = None
    # CC-13: a render that waits for its voice is never reused (the reuse would ship it without its mark).
    # Stage 2F: nor one asked for with other positions; its video is not what this request would make.
    if settings.rc3_clip_reuse_enabled and job.rc3_chain and voice_after is None and not finish_only:
        # Batch 13: a chained (Generate) clip whose inputs made a clip before is not paid again.
        # A Redo is not chained and always makes a new take.
        reuse_key = rc3_video.clip_input_digest(
            submit.model_dump(mode="json"), _line_key(lipsync), SEEDANCE_MODEL
        )
        hit = None if _REMAKING.get() else await runs.get_clip_reuse(project_id, reuse_key)
        if hit and hit.get("videoKey"):
            history = list(previous.get("history") or [])
            if previous.get("videoKey") and previous["videoKey"] != hit["videoKey"]:
                history.append(_draw_entry(previous))
            await update_clip(
                {
                    "status": "done",
                    **_fresh_draw(),
                    **stale_voice,
                    **{k: hit.get(k) for k in rc3_video.REUSED_FIELDS if k in hit},
                    # Fact authority: the video this gate record passed (``rc4_fact_gate.clip_passed``).
                    **({"factGate": {**fact_gate, "videoKey": hit["videoKey"]}} if fact_gate is not None else {}),
                    # Stage 2F: the same request, so the video fits the positions this job read.
                    **rc4_staging_versions.stamp_asked(staging_asked, "videoKey", hit["videoKey"]),
                    "chosenVideoKey": None,
                    "drawnAt": datetime.now(UTC).isoformat(),
                    "history": history,
                    "totalTokens": None,
                    "costUsd": 0.0,
                    "costUnknown": False,
                    "latencyMs": 0,
                    "error": None,
                    "reusedFrom": hit.get("source"),
                }
            )
            await job_queue_service.update_job_status(job.id, JobStatus.COMPLETED)
            return {"job_id": job.id, "status": "completed", "video_key": hit["videoKey"], "reused": True}

    provider = SeedanceProvider()
    if settings.rc4_request_record_enabled:
        # C-04: every Seedance submit this clip makes (the render, a re-render without audio, the native render without
        # voice references) is recorded just before it is sent (fail-open); the submit itself is unchanged.
        provider = rc3_request_record.RecordingVideoProvider(
            provider,
            lambda: {"references": request["references"], "card_refs": card_refs, "job_id": job.id,
                     "ids": {"projectId": project_id, "runId": run_id, "directionId": direction_id,
                             "storyboardId": storyboard_id, "planId": plan_id, "shotId": shot_id},
                     "switches": rc3_request_record_core.switches(settings)},
            model=SEEDANCE_MODEL,
        )
    started = time.monotonic()
    renders: list[dict[str, Any]] = []
    # Audio V4: renders made with every mouth closed (a refused-audio render, or the fallback's).
    closed_renders: set[str] = set()

    async def book_render(tokens: int | None, task_id: str | None = None) -> None:
        """#1014: one ledger row per completed render; fail-open, never touches the clip doc.

        12-17 (cost ledger): the record keys on the Seedance task id, so a resumed job that polls the same task again
        is not charged twice; it carries the billed tokens and the clip's seconds."""
        with ledger_scope(_render_ledger(job, tokens, task_id, request["durationSec"])):
            if tokens is not None:
                await book_rc3_cost(job, "seedance", get_seedance_token_cost(tokens))
            else:
                await book_rc3_cost(
                    job,
                    "seedance",
                    request["durationSec"] * SEEDANCE_ESTIMATE_PER_SECOND,
                    estimated=True,
                )

    async def render(attempt: int, request: VideoSubmitRequest | None = None) -> RenderOutcome:
        """One render inside a Seedance slot (audit P2.1)."""
        async with _seedance_slot(job, project_id, update_clip, resumed=bool(own_task) and attempt == 1):
            return await render_once(attempt, request)

    async def render_once(attempt: int, request: VideoSubmitRequest | None = None) -> RenderOutcome:
        """One render; ``request`` replaces the clip's request (audio V4: the closed-mouth render). The first one of a
        resumed job polls the task it already has on Seedance; a later one is a new render and is submitted."""
        nonlocal voice_refs_dropped
        refused_audio = False
        resumed = own_task if attempt == 1 and request is None else None
        if finish_only and not resumed:
            raise ClipStopped(rc4_staging_versions.NOT_APPROVED, rc4_staging_versions.NOT_APPROVED_MESSAGE, chain=False)
        if held_now and not resumed:
            raise _stopped_for(held_now, approved_record)
        try:
            task_id = resumed or (await provider.submit_job(request or submit, api_key)).job_id
        except Exception as exc:
            # Audio V0: Seedance moderates the input audio, unpredictably. As Pipeline A does,
            # render without it (every mouth closed) and let the line fall back.
            if not (settings.rc3_audio_fixes_enabled and submit.send_reference_audio and prepared):
                raise
            if settings.rc3_durable_runtime_enabled:
                # Audit P0.2 (PERF-06): only a moderation refusal means "the audio was refused";
                # a timeout, a 5xx or a rejected key must not buy a silent re-render.
                from app.runtime import errors as runtime_errors

                if runtime_errors.classify(exc) != runtime_errors.POLICY:
                    raise
            logger.warning(f"[RC3-CLIP] {job.id} submit with reference audio refused, rendering without it: {exc}")
            task_id = (await provider.submit_job(_without_audio(submit, prepared.text), api_key)).job_id
            refused_audio = True
        if resumed:
            # The task may be the retry without the voice references: the clip must not claim their voices.
            voice_refs_dropped = bool(previous.get("seedanceNoVoiceRefs"))
        await update_clip({
            "status": "generating", "seedanceTaskId": task_id,
            **({"seedanceNoVoiceRefs": voice_refs_dropped} if settings.rc3_durable_runtime_enabled else {}),
        })
        await progress.mark(job, "rendering", update_clip)
        try:
            # A lip-sync run (``prepared``) has more renders of its own, so it goes on without a retry, as before.
            poll = _poll(provider, task_id, api_key, job.id)
            status = await (poll if prepared else _or_retry(job, poll))
        except ClipStopped as stop:
            if stop.code == CANCELLED:
                raise
            # 12-17 (cost ledger): a submitted render that did not finish; whether Seedance bills it is not known.
            await _record_failed_render(job, task_id, str(stop))
            return RenderOutcome(None, None, moderation=_is_moderation(str(stop)), error=str(stop))
        tokens = status.total_tokens
        await book_render(tokens, task_id)
        download = provider.download_video(task_id, api_key)
        data = await (download if prepared else _or_retry(job, download))
        path = os.path.join(tmpdir, f"raw_a{attempt}.mp4")
        with open(path, "wb") as f:
            f.write(data)
        cost = get_seedance_token_cost(tokens) if tokens is not None else None
        if refused_audio or request is not None:
            closed_renders.add(path)
        renders.append(
            {
                "taskId": task_id,
                "tokens": tokens,
                "costUsd": cost,
                "lastFrameUrl": getattr(status, "last_frame_url", None),
                "path": path,
            }
        )
        return RenderOutcome(path, cost, moderation=refused_audio)

    async def no_ref_render(attempt: int) -> RenderOutcome:
        """#1041: the native render again without the voice references."""
        nonlocal voice_refs_dropped
        voice_refs_dropped = True  # CC-4 review H-1: a render went out without the voice references
        return await render(attempt, no_ref_submit)

    async def before_regen(attempt: int) -> str | None:
        """R18: cancel and budget are checked before a regeneration is paid for."""
        current = await job_queue_service.get_job(job.id)
        if current and current.cancellation_requested:
            raise ClipStopped(CANCELLED, "Cancelled while generating", chain=False)
        if held_now:
            return "held"
        if finish_only:
            return "staging"  # stage 2F: no further render of positions that are not the approved ones
        costs = [r["costUsd"] for r in renders if r["costUsd"] is not None]
        estimate = costs[-1] if costs else 0.0
        if spent + sum(costs) + estimate >= cap:
            return "budget"
        return None

    ship_fields: dict[str, Any] = {}
    shipped_raw_path: str | None = None
    lipsync_report: dict[str, Any] | None = None
    if prepared:

        archived: dict[str, str] = {}

        async def archive_render(attempt: int, path: str) -> str:
            key = f"{prefix}.a{attempt}.raw.mp4"
            with open(path, "rb") as f:
                await _keep_video(job.id, f.read(), key)
            archived[path] = key
            return key

        async def report_sink(report: dict[str, Any]) -> str | None:
            key = f"{prefix}.lipsync.json"
            await upload_json_object(key, report)
            return key

        await progress.mark(job, "syncing", update_clip)
        result = await run_lipsync(
            rc3_lipsync.params_for(prepared, tmpdir, shot_id),
            line=prepared.line,
            render_fn=render,
            transcribe_fn=_transcriber(prepared, book_stt),
            media=media,
            before_regen=before_regen,
            report_sink=report_sink,
            archive_render=archive_render,
            align_fn=_aligner(book_stt) if settings.rc3_alignment_enabled else None,
        )
        await job_queue_service.update_job_status(job.id, JobStatus.UPLOADING)
        lipsync_report = result.report
        if not result.raw_video_path:
            raise ClipStopped("provider_error", f"Lip-sync produced no clip ({result.reason})")
        shipped_raw_path = result.raw_video_path
        raw_key = f"{prefix}.raw.mp4"
        if settings.rc3_throughput_enabled and archived.get(result.raw_video_path):
            # Audit P2.1 (PERF-16): this render was already archived; point at it, do not upload it again.
            raw_key = archived[result.raw_video_path]
        else:
            with open(result.raw_video_path, "rb") as f:
                await _keep_video(job.id, f.read(), raw_key)
        voiced = True
        fallback_timing: list[dict] = []
        fallback_kind: str | None = None
        base_raw = result.raw_video_path
        speedup: float | None = None
        if result.applied:
            ship_path = result.video_path
        elif not rc4_audio:
            # #1030: the line's plain v2 read, sped up by at most 1.15x (D6).
            ship_path = os.path.join(tmpdir, "plain.mp4")
            fallback_kind = "talking"
            speedup = await rc3_lipsync.plain_mux_lines(
                raw_path=result.raw_video_path,
                out_path=ship_path,
                project_id=project_id,
                lines=[rc3_lipsync.VoicedLine("", prepared.text, prepared.speaker, prepared.voice_id)],
                tmpdir=tmpdir,
                media=media,
                on_tts=book_tts,
            )
            voiced = speedup is not None
        else:
                ship_path = os.path.join(tmpdir, "plain.mp4")
                onset = 0.0
                closed = await _closed_mouth_raw(
                    result.raw_video_path, closed_renders, render, submit, prepared.text, before_regen
                )
                if closed:
                    # Audio V4: a still mouth under the line, never a mouth on someone else's words.
                    base_raw, onset, fallback_kind = closed, settings.rc3_closed_mouth_lead_sec, "closed_mouth"
                    if closed != result.raw_video_path:
                        shipped_raw_path = closed
                        raw_key = f"{prefix}.raw.mp4"
                        with open(closed, "rb") as f:
                            await _keep_video(job.id, f.read(), raw_key)
                else:
                    fallback_kind = "talking"
                    if settings.rc3_audio_fixes_enabled:
                        # Audio V0: lay the line where the render starts speaking, not at t = 0.
                        onset = await _speech_onset(result, media, tmpdir, _transcriber(prepared, book_stt))
                # Audit P3.1, owner decision R1: the fallback lays the line's own eleven_v3 take in every mode (no new
                # synthesis, never a v2 read), so the voice and the emotion are the ones the line was made with.
                take = prepared.line
                voiced = await rc3_lipsync.plain_mux(
                    raw_path=base_raw, out_path=ship_path, tmpdir=tmpdir, media=media, take=take, delay_sec=onset,
                )
                if voiced and take.words:
                    fallback_timing = rc3_lipsync.take_timing(take, prepared.beats, onset)
                elif voiced and (settings.rc3_audio_fixes_enabled or fallback_kind == "closed_mouth"):
                    timer = (
                        _line_aligner(prepared, book_stt) if settings.rc3_alignment_enabled
                        else _transcriber(prepared, book_stt)
                    )
                    fallback_timing = await rc3_lipsync.placed_timing(
                        rc3_lipsync.plain_line_path(tmpdir), prepared.beats, onset, timer
                    )
        with open(ship_path, "rb") as f:
            video = f.read()
        ship_fields = {
            "lipsyncStatus": result.status,
            "lipsyncAttempts": result.attempts,
            "lipsyncReason": result.reason,
            "rawVideoKey": raw_key,
            "lipsyncReportKey": result.report_key,
            "dialogueTiming": result.dialogue_timing or fallback_timing,
            # Which voice spoke the line (#1009 R13); shown for audit, not reused.
            "lipsyncVoice": {
                "speaker": prepared.speaker,
                "voiceId": prepared.voice_id,
                # Audio V1: which Voice Bible profile and version spoke (None without the gate).
                "profile": prepared.voice_profile,
            },
            # #1033: the voice came from the RC3 voice list (the #1030 path); an RC4 audio switch picks it elsewhere.
            **({} if rc4_audio else {"voiceList": rc3_voices.VOICE_LIST_VERSION}),
            # Audio V2: how the line was directed (tagged text, settings, seed), or None.
            "lipsyncDelivery": prepared.delivery,
            # Audio V0/V3: the line's language (and romanised Korean flagged), or None.
            "lipsyncLanguage": prepared.language,
            # Audio V4: where the clip's word times came from, and how far they drifted.
            "lipsyncTiming": _timing_record(result, fallback_timing, settings.rc3_alignment_enabled),
            # Audio V4: which fallback shipped ("talking" or "closed_mouth"), None when synced.
            "lipsyncFallback": fallback_kind,
            # Whether the shipped clip carries the line at all (a failed plain mux strips it).
            "dialogueAudio": "voice" if voiced else "none",
            # Audit P3.1: the take the clip carries (applied or fallback: the same v3 take).
            **(
                {"lipsyncTake": rc3_lipsync.take_record(prepared.line, prepared.delivery)}
                if settings.rc3_voice_delivery_enabled else {}
            ),
            # #1030 D6: how much the plain mux was sped up, or None.
            "lipsyncSpeedup": _speedup_field(speedup),
        }
    elif native:
        # #1041: one Seedance render, its own soundtrack shipped as is. No transcript gate,
        # no warp, no mux, no stripped audio.
        async def native_report_sink(report: dict[str, Any]) -> str | None:
            key = f"{prefix}.native.json"
            await upload_json_object(key, report)
            return key

        native_result = await rc3_native.run_seedance_only(
            lines=native_found["lines"],
            tmpdir=tmpdir,
            label=shot_id,
            has_references=bool(native_refs),
            render_fn=render,
            no_ref_render_fn=no_ref_render,
            # #1057 stage 7 follow-up: the native path's STT is paid; book it like the loop's.
            transcribe_fn=_transcriber(None, book_stt),
            media=media,
            before_regen=before_regen,
            report_sink=native_report_sink,
            **({"listen": True} if render_speaks_nothing else {}),
        )
        await job_queue_service.update_job_status(job.id, JobStatus.UPLOADING)
        if native_result.video_path is None:
            raise _stopped_for(held_now, approved_record) if native_result.stopped == "held" and held_now else _no_render(native_result)
        with open(native_result.video_path, "rb") as f:
            video = f.read()
        ship_fields = {
            "audioSource": native_core.SOURCE_NATIVE,
            # A resumed render without the voice references: the refusal was seen by the run before.
            "nativeReason": native_result.native_reason or (
                native_core.REASON_REFUSED if voice_refs_dropped else None),
            "lipsyncReportKey": native_result.report_key,
            "referenceAudio": [
                {"speaker": r.speaker, "voiceId": r.voice_id, "url": r.url, **_voice_trace(r, voice_refs_dropped)}
                for r in native_refs
            ],
        }
        lipsync_report = native_result.report  # the audio check reads how well the words were heard
        if native_result.own_speech is not None and voice_after is not None:
            voice_after = {**voice_after, "ownSpeech": native_result.own_speech}
        if render_speaks_nothing:
            ship_fields.update({"lipsyncStatus": None, "dialogueTiming": None, "lipsyncVoice": None})
        if native_found["lines"]:
            ship_fields.update(
                {
                    "lipsyncStatus": "applied",
                    "dialogueTiming": native_result.dialogue_timing,
                    "lipsyncVoice": [
                        {"speaker": r.speaker, "voiceId": r.voice_id, **_voice_trace(r, voice_refs_dropped)}
                        for r in native_refs
                    ],
                    "voiceList": rc3_voices.VOICE_LIST_VERSION,
                }
            )
    else:
        async with _seedance_slot(job, project_id, update_clip, resumed=bool(own_task)):
            if own_task:
                task_id = own_task
                await update_clip({"status": "generating", "seedanceTaskId": task_id})
            else:
                task = await provider.submit_job(submit, api_key)
                task_id = task.job_id
                await update_clip({"status": "generating", "seedanceTaskId": task_id})
            await progress.mark(job, "rendering", update_clip)
            completed = await _or_retry(job, _poll(provider, task_id, api_key, job.id))
        total_tokens = completed.total_tokens
        await book_render(total_tokens, task_id)
        renders.append(
            {
                "taskId": task_id,
                "tokens": total_tokens,
                "costUsd": get_seedance_token_cost(total_tokens) if total_tokens is not None else None,
                "lastFrameUrl": getattr(completed, "last_frame_url", None),
                "path": None,
            }
        )
        await job_queue_service.update_job_status(job.id, JobStatus.UPLOADING)
        video = await _or_retry(job, provider.download_video(task_id, api_key))
        if silent_draft:
            # E2E 2026-11-18 (L-3): a silent draft prepared no line, and says it carries no dialogue audio.
            ship_fields = {"dialogueAudio": "none"}
        mux_lines: list[rc3_lipsync.VoicedLine] = []
        if mux_only:
            mux_lines = mux_only.lines
        elif isinstance(lipsync, rc3_lipsync.Skipped) and not rc4_audio:
            mux_lines = lipsync.mux_lines()
        if mux_lines:
            # #1030: every line's plain v2 read, in order, sped up by at most 1.15x (D6).
            raw_path = os.path.join(tmpdir, "raw.mp4")
            with open(raw_path, "wb") as f:
                f.write(video)
            out_path = os.path.join(tmpdir, "plain.mp4")
            speedup = await rc3_lipsync.plain_mux_lines(
                raw_path=raw_path,
                out_path=out_path,
                project_id=project_id,
                lines=mux_lines,
                tmpdir=tmpdir,
                media=media,
                on_tts=book_tts,
            )
            with open(out_path, "rb") as f:
                video = f.read()
            ship_fields = {
                "lipsyncSpeedup": _speedup_field(speedup),
                "dialogueAudio": "voice" if speedup is not None else "none",
            }
            # Who spoke which line (#1030 D7, #1033 R7): a list for every muxed clip, so the
            # clip's voices can be compared with the voices the speakers have now.
            ship_fields["lipsyncVoice"] = [
                {"speaker": line.speaker, "voiceId": line.voice_id} for line in mux_lines
            ]
            ship_fields["voiceList"] = rc3_voices.VOICE_LIST_VERSION
        elif rc4_audio:
            if isinstance(lipsync, rc3_lipsync.Skipped) and lipsync.take is None:
                # Skipped with no take to lay (two speakers, no voice, key rejected, a take that could not be
                # prepared in a silent draft): no dialogue audio, and no other model reads the line (R1).
                ship_fields = {"dialogueAudio": "none"}
            if isinstance(lipsync, rc3_lipsync.Skipped) and lipsync.take is not None:
                raw_path = os.path.join(tmpdir, "raw.mp4")
                with open(raw_path, "wb") as f:
                    f.write(video)
                out_path = os.path.join(tmpdir, "plain.mp4")
                # Owner decision R1: a line too long to sync lays its own eleven_v3 take, in every mode.
                voiced = await rc3_lipsync.plain_mux(
                    raw_path=raw_path, out_path=out_path, tmpdir=tmpdir, media=media, take=lipsync.take,
                )
                with open(out_path, "rb") as f:
                    video = f.read()
                ship_fields = {"dialogueAudio": "voice" if voiced else "none"}
                if lipsync.speaker and lipsync.voice_id:
                    # Owner decision R3: which voice and Voice Bible version spoke, as for a lip-synced line.
                    ship_fields["lipsyncVoice"] = {
                        "speaker": lipsync.speaker, "voiceId": lipsync.voice_id, "profile": lipsync.voice_profile,
                    }
                if settings.rc3_voice_delivery_enabled:
                    # Audit P3.1: a line too long to sync keeps its v3 take.
                    ship_fields["lipsyncTake"] = rc3_lipsync.take_record(lipsync.take, None)
    layer_lines = (
        (prepared.extras if prepared else getattr(lipsync, "layers", None))
        if settings.rc3_dialogue_director_enabled
        else None
    )
    if layer_lines:
        # Audio V6: the job's other lines, laid in order (off-screen, mouths closed).
        video = await _lay_dialogue(
            video, layer_lines, ship_fields, tmpdir, media, project_id, direction_doc, plan_job,
            clip_sec=float(request["durationSec"]), has_audio=ship_fields.get("dialogueAudio") == "voice"
            or bool(submit.generate_audio), lipsynced=prepared is not None, book_tts=book_tts, book_stt=book_stt,
            **({"plan_doc": plan_doc} if settings.rc4_line_acting_enabled else {}),
        )
    await progress.mark(job, "shipping", update_clip)
    video_key = f"{prefix}.mp4"
    video_url = await _keep_video(job.id, video, video_key)
    audio_fields: dict[str, Any] = {}
    if settings.rc3_audio_qa_enabled and (ship_fields.get("dialogueAudio") == "voice" or submit.generate_audio):
        # Audio V5 (warn-only): the shipped clip's audio, measured.
        audio_fields = {"audioQa": await _audio_qa(video, tmpdir, ship_fields, lipsync_report)}
    check_fields: dict[str, Any] = {}
    if settings.rc3_clip_checks_enabled:
        checks = await _clip_checks(
            video,
            (request.get("startImage") or {}).get("imageUrl"),
            float(request["durationSec"]),
            tmpdir,
        )
        if checks is not None:
            check_fields = {"clipChecks": checks}
    last_frame_fields: dict[str, Any] = {}
    if settings.rc3_first_frame_mode_enabled and renders:
        # The shipped render's last frame (lip-sync may ship an earlier attempt).
        shipped = next(
            (r for r in renders if shipped_raw_path and r.get("path") == shipped_raw_path),
            renders[-1],
        )
        if shipped.get("lastFrameUrl"):
            last_frame_fields = await _keep_last_frame(shipped["lastFrameUrl"], f"{prefix}.last.jpg")

    if await script_changed_since(runs, project_id, run_id, direction_doc):
        raise ClipStopped(SCRIPT_CHANGED, SCRIPT_CHANGED_MESSAGE, chain=False)
    if per_shot_storyboard(storyboard_doc):
        # #1027 S13: a direction shot edit keeps this storyboard current; only this clip's own
        # prompt, sheets and line (and, below, its own frame) can void the render.
        if await clip_inputs_changed(
            runs, project_id, run_id, direction_id, ids[3], plan_id, shot_id,
            # The request as #1027 builds it from the live sheets, before the RC4 parts (state sheets, the
            # keyframe's room, identity crops) change its references; the check rebuilds the same shape.
            rc3_video.clip_request(plan_job, frame, live_sources, reply_job["provider_prompt"]),
            line_recorded,
        ):
            raise ClipStopped(SHOT_INPUT_CHANGED, SHOT_INPUTS_CHANGED_MESSAGE, chain=False)
    elif await direction_changed_since(
        runs, project_id, run_id, direction_id, storyboard_doc.get("directionDigest")
    ):
        raise ClipStopped(DIRECTION_CHANGED, DIRECTION_CHANGED_MESSAGE, chain=False)
    # #1026 S8: only this shot's own frame counts; an edit to another frame must not throw
    # away a paid render.
    if await shot_frame_changed_since(runs, project_id, run_id, direction_id, ids[3], frame):
        raise ClipStopped(STORYBOARD_CHANGED, STORYBOARD_CHANGED_MESSAGE, chain=False)

    if previous.get("dialogueLayers") and "dialogueLayers" not in ship_fields:
        # A new draw has no lines laid yet: the earlier draw's are not its own.
        ship_fields = {"dialogueLayers": None, "lipsyncFallback": None, **ship_fields}
    if previous.get("audioSource") and "audioSource" not in ship_fields:
        # #1041: a redo that no longer uses native audio must not keep the old draw's audio fields.
        ship_fields = {
            "audioSource": None, "nativeReason": None, "referenceAudio": None, **ship_fields
        }
    qa_fields: dict[str, Any] = {}
    if settings.rc3_visual_qa_enabled and settings.rc3_scene_graph_enabled and not finish_only:
        # Batch 6 (warn-only; stage 2F: never against positions it was not made from): the clip against the plan, before the next chained clip starts.
        qa_fields = {
            "visualQa": await _check_clip(
                job, project_id, run_id, shot_id, direction_doc, request, video,
                prepared.speaker if prepared else None,
                **({"no_expression": no_expression} if no_expression else {}),
                **({"spoken": True} if settings.rc4_story_in_clips_enabled and native_found.get("lines") else {}),
                **({"part": True} if story and (close_up or _only_a_part(direction_doc, shot_id, frame)) else {}),
            )
        }
        if story:
            # Whether the clip did what the approved words say, from its first moment to its last, on the critical check's model.
            qa_fields["visualQa"] = await _check_story(
                job, project_id, run_id, shot_id, video, tmpdir, float(request["durationSec"]), start_url,
                [*rc4_clip_story.what_must_happen(direction_doc, shot_id, comes_later, beyond, door_lines, place=first_frame),
                 *(rc4_approved_clip.questions(approved_clip, staged_names, beyond) if approved_clip else [])],
                qa_fields["visualQa"])

    if settings.rc4_clip_joins_enabled:
        # Part 2 (warn only): the two pictures at the cut, the clip before's last and this one's first. Written every time,
        # so an earlier draw's answer never stays on a new one.
        qa_fields["joinCheck"] = None if finish_only else await _check_join(
            job, project_id, run_id, direction_doc, shot_id, goes_on_from, lambda: runs.list_clips(*ids, plan_id), video, tmpdir)

    history = list(previous.get("history") or [])
    if previous.get("videoKey") and previous["videoKey"] != video_key:
        history.append(_draw_entry(previous))
    blocking = rc3_visual_qa.blocking_findings(qa_fields.get("visualQa"), await rc3_visual_qa_check.acting_kinds(),
        guard=get_settings().rc4_qa_story_severity_enabled)
    redo_fields: dict[str, Any] = {"redoSuggested": None}
    if blocking and job.rc3_chain:
        redo_fields = {
            "redoSuggested": {
                "kinds": sorted({f["kind"] for f in blocking}),
                "corrections": [f["correction"] for f in blocking],
            }
        }
    # R18: every paid render lands in the cost the cap reads. A single render is the clip's own
    # cost. With regenerations the earlier renders (no kept video) go to history; if any render
    # has no token usage the clip's cost is unknown, so a chain stops instead of trusting the cap.
    final = renders[-1] if renders else {"taskId": None, "tokens": None, "costUsd": None}
    unknown = any(r["costUsd"] is None for r in renders) or not renders
    if len(renders) > 1:
        booked = renders if unknown else renders[:-1]
        history.extend(
            {
                "videoKey": None,
                "videoUrl": None,
                "taskId": r["taskId"],
                "costUsd": r["costUsd"],
                "drawnAt": None,
                "lipsyncStatus": None,
                "dialogueTiming": None,
            }
            for r in booked
        )
    # CC-13: the mark names the render and the picture it opens on (a chained shot opens on the previous clip's last
    # frame, review L).
    voice_mark = rc4_first_frame_voice.shipped(
        voice_after, video_key, frame.get("imageKey"),
        mode_fields.get("chainedFrom") if mode_fields.get("frameMode") == rc4_first_frame_voice.CHAINED else None,
    ) if voice_after is not None else None
    gate_kept = previous.get("factGate") if finish_only else fact_gate
    await update_clip(
        {
            "status": "done",
            "videoKey": video_key,
            "videoUrl": video_url,
            **({"castContext": {**cast_context, "videoKey": video_key}} if cast_context is not None else {}),
            # CC-4 slice 3: the voice facts the native voices were chosen by (None: no native line, or a switch off).
            **({"voiceContext": {**voice_cast, "videoKey": video_key,
                                 **({"referencesDropped": True} if voice_refs_dropped else {})}}
               if voice_cast is not None else {}),
            # Fact authority: the video this gate record passed (``rc4_fact_gate.clip_passed``).
            **({"factGate": {**gate_kept, "videoKey": video_key}} if gate_kept is not None else {}),
            # Stage 2F: the positions this video was made from, as the Direction had them when this job read it.
            **rc4_staging_versions.stamp_asked(staging_asked, "videoKey", video_key),
            # C-04: the request records of this clip's submits (ID and whether each was stored), only with its switch.
            **({"requestRecords": list(provider.records)}
               if isinstance(provider, rc3_request_record.RecordingVideoProvider) else {}),
            # #1017 R3: a new draw clears the page's pick; the latest draw is used again.
            "chosenVideoKey": None,
            "drawnAt": datetime.now(UTC).isoformat(),
            "history": history,
            "totalTokens": final["tokens"],
            "costUsd": None if unknown else final["costUsd"],
            "costUnknown": unknown,
            "latencyMs": int((time.monotonic() - started) * 1000),
            "error": None,
            # this draw's evidence only: a step it skipped shows nothing, not the last draw's result
            **_fresh_draw(),
            **stale_voice,  # CC-13 review H-1: before this draw's own fields, so a raw render it stores is kept
            **lipsync_fields,
            **ship_fields,
            **audio_fields,
            **last_frame_fields,
            **check_fields,
            **qa_fields,
            **redo_fields,
            # CC-13: the render opens on its approved keyframe with Seedance's own voice; it is its own raw render, which
            # the re-voice lays the approved voice over. Last, so the per-draw reset above does not clear it.
            **({"voiceAfter": voice_mark, "rawVideoKey": video_key} if voice_mark is not None else {}),
        }
    )
    if reuse_key and not unknown:
        await _keep_for_reuse(runs, ids, plan_id, shot_id, job.id, reuse_key)
    if scene_text:  # #1037 D8: gated (scene_text is None with the gate off); fail-open
        check_path = os.path.join(tmpdir, "scene_text_check.mp4")
        with open(check_path, "wb") as f:
            f.write(video)
        await update_clip(
            {
                "sceneTextCheck": await rc3_scene_text_check.check_clip(
                    check_path, media, list(scene_text.values()), settings.gemini_api_key or "",
                    # #1057 stage 7 follow-up: the read is a paid Gemini call; book it on this clip.
                    book=lambda usd: book_rc3_cost(job, "gemini", usd),
                )
            }
        )
    # Owner decision 2026-12-20 (rc4_auto_remake_enabled): a take this job makes once more waits with its re-voice; the
    # take that is kept queues its own (``_remake_once`` queues this one's if the second take fails).
    voice_held = voice_mark is not None and voice_mark["status"] == rc4_first_frame_voice.NEEDED and _remake_follows(
        job, previous, check_fields, qa_fields)
    if voice_mark is not None and voice_mark["status"] == rc4_first_frame_voice.NEEDED and not voice_held:
        # CC-13: the line's approved voice is owed; the re-voice is queued now (fail-open: the mark says if it was not).
        await rc4_voice_after.queue(job, ids, plan_id, shot_id, voice_mark, update_clip,
                                    revoice_enabled=settings.rc3_revoice_enabled)
    await job_queue_service.update_job_status(job.id, JobStatus.COMPLETED)
    out = {"job_id": job.id, "status": "completed", "video_key": video_key, **({"voiceHeld": True} if voice_held else {})}
    if redo_fields["redoSuggested"]:
        out["qa_stop"] = (
            f"The plan check failed on {shot_id} ({', '.join(redo_fields['redoSuggested']['kinds'])}); "
            "redo it, then Generate to go on"
        )
    return out


def _fresh_draw() -> dict[str, Any]:
    """Intent rc3-qa-evidence-can-mislead: every per-draw field cleared, with the gate (else nothing)."""
    if not settings.rc3_evidence_fixes_enabled:
        return {}
    return dict.fromkeys(rc3_video.CLIP_DRAW_EVIDENCE)


def _draw_entry(previous: dict[str, Any]) -> dict[str, Any]:
    """The clip's current draw as a history entry."""
    return {
        "videoKey": previous["videoKey"],
        "videoUrl": previous.get("videoUrl"),
        "taskId": previous.get("seedanceTaskId"),
        "costUsd": previous.get("costUsd"),
        "drawnAt": previous.get("drawnAt"),
        # #1017 R9: the final cut times captions from the draw it uses, so an
        # older draw keeps its own line data.
        "lipsyncStatus": previous.get("lipsyncStatus"),
        "dialogueTiming": previous.get("dialogueTiming"),
        # Owner decision R3: which voice and Voice Bible version spoke this draw, so a cut that picks an older
        # draw can still tell an older voice.
        "lipsyncVoice": previous.get("lipsyncVoice"),
        # R0: what that draw used (absent on draws made before R0).
        **{k: previous[k] for k in ("envTrace", "runConfig") if previous.get(k) is not None},
        # CC-13: a first-frame render still waiting for its voice stays out of the cut from history too.
        **({"voicePending": True} if rc4_first_frame_voice.waiting(previous, previous.get("videoKey")) else {}),
        # Slice 6 (rc4_fact_sync_enabled): what this draw was made from and which voices spoke it, so a cut that picks
        # it later can be judged (an older entry without them is unchecked and is not cut in). Off: as before.
        **({k: previous[k] for k in ("factGate", "renderContract", "referenceAudio", "dialogueLayers")
            if previous.get(k) is not None} if _fact_sync_on() else {}),
        **({"voiceHeld": True} if rc4_first_frame_voice.held(previous) else {}),
        # Stage 2F: the positions that draw was made from (it names its video); absent when it recorded none.
        **({rc4_staging_versions.STAMP: previous[rc4_staging_versions.STAMP]}
           if previous.get(rc4_staging_versions.STAMP) is not None else {}),
        # Owner 2026-12-16: a draw that needs a listen stays out of the cut from history until checked; a checked one
        # keeps who checked it.
        **({"voiceUnchecked": True} if rc4_first_frame_voice.unchecked(previous) else {}),
        **({rc4_first_frame_voice.CHECKED: previous[rc4_first_frame_voice.CHECKED]}
           if rc4_first_frame_voice.voice_checked(previous) else {}),
    }


def _fact_sync_on() -> bool:
    from app.services import rc4_fact_sync  # noqa: PLC0415

    return rc4_fact_sync.enabled()


def _line_key(lipsync: Any) -> list[Any]:
    """Batch 13: the spoken line that decides the shipped audio, for the input digest."""
    if isinstance(lipsync, rc3_lipsync.Prepared):
        return ["lipsync", lipsync.text, lipsync.voice_id, lipsync.tag]
    if isinstance(lipsync, rc3_lipsync.Skipped):
        return ["skipped", lipsync.reason, lipsync.text, lipsync.voice_id]
    return ["none"]


async def _keep_for_reuse(runs: Any, ids: tuple, plan_id: str, shot_id: str, job_id: str, key: str) -> None:
    """Batch 13: store the finished clip under its input digest; fail-open."""
    try:
        clip = next((c for c in await runs.list_clips(*ids, plan_id) if c.get("shotId") == shot_id), None)
        if not clip or clip.get("status") != "done":
            return
        entry = {k: clip.get(k) for k in rc3_video.REUSED_FIELDS if k in clip}
        entry["source"] = {"runId": ids[1], "planId": plan_id, "shotId": shot_id, "jobId": job_id}
        await runs.put_clip_reuse(ids[0], key, entry)
    except Exception:
        logger.warning(f"[RC3-CLIP] {job_id} could not keep the clip for reuse", exc_info=True)


def _transcriber(prepared: Any, on_stt: Any) -> Any:
    """The lip-sync loop's STT: in the line's language with the audio-fixes gate (audio V0),
    booked per call either way."""

    async def transcribe(audio: bytes, filename: str) -> list[dict]:
        language = getattr(prepared, "language", None)
        if settings.rc3_audio_fixes_enabled and language:
            from app.services.stt import transcribe_words

            words = await transcribe_words(
                audio, settings.elevenlabs_api_key, language_code=language.get("primary"),
                filename=filename, secondary_language_codes=language.get("secondary") or None,
            )
        else:
            words = await _transcribe(audio, filename)
        # 16 kHz mono 16-bit wav from the loop; a rough size-based estimate otherwise.
        await on_stt(len(audio) / 32000.0)
        return words

    return transcribe


async def _to_their_moments(voiced: list[dict[str, Any]], moments: list[float], clip_sec: float, tmpdir: str, media: Any) -> list[dict[str, Any]]:
    """The lines nobody is seen saying, a little shorter where the clip has no room for one to begin at its moment
    (``rc4_voice_sync.hurried``). Fail-open: a line that cannot be cut is laid as it was made."""
    out = list(voiced)
    for i, v in enumerate(voiced):
        words = v["words"]
        if not words or not moments[i] or any(w.get("start") is None or w.get("end") is None for w in words):
            continue
        after = sum(max((w["end"] for w in x["words"]), default=0.0) + settings.rc3_layer_pause_sec for x in voiced[i + 1:])
        room = clip_sec - 0.1 - rc3_lipsync.LAST_WORD_S - after - moments[i] * clip_sec
        last = max(w["end"] for w in words)
        save = last - words[0]["start"] - room
        if save < rc4_voice_sync.HURRIED_LEAST:
            continue
        try:
            source, laid = os.path.join(tmpdir, f"moment_{i}.mp3"), os.path.join(tmpdir, f"moment_{i}.wav")
            with open(source, "wb") as f:
                f.write(v["audio"])
            # To the end of its sound, not of its last word: a voice dies away after it.
            shorter = rc4_voice_sync.hurried(words, max(last, float(await media.video_duration(source))), save)
            if not shorter:
                continue
            await media.run_ffmpeg(rc4_voice_sync.mix_args(source, shorter[0], laid), "rc4 a line for its moment")
            with open(laid, "rb") as f:
                out[i] = {**v, "audio": f.read(), "words": shorter[1]}
        except Exception:
            logger.warning("[RC3-CLIP] a line could not be made shorter for its moment", exc_info=True)
    return out


async def _lay_dialogue(
    video: bytes,
    lines: list[dict[str, Any]],
    ship_fields: dict[str, Any],
    tmpdir: str,
    media: Any,
    project_id: str,
    direction_doc: dict[str, Any],
    plan_job: dict[str, Any],
    *,
    clip_sec: float,
    has_audio: bool,
    lipsynced: bool,
    book_tts: Any,
    book_stt: Any,
    acknowledged: dict[str, Any] | None = None,
    plan_doc: dict[str, Any] | None = None,
) -> bytes:
    """Audio V6: voice each line and mix it into the clip in order; updates ``ship_fields``
    (``dialogueTiming``, ``dialogueAudio``, ``dialogueLayers``). Fail-open: any error keeps the
    clip as it was and records why."""
    mode = "after_lipsync" if lipsynced else "closed_mouth"
    timing = list(ship_fields.get("dialogueTiming") or [])
    if lipsynced and not timing:
        ship_fields["dialogueLayers"] = {
            "mode": mode, "placed": [],
            "overflow": [{"lineId": ln["lineId"], "speaker": ln["speaker"], "reason": "no_anchor"} for ln in lines],
        }
        return video
    try:
        voiced = [
            await rc3_lipsync.voice_layer(project_id, line, direction_doc, plan_job, on_tts=book_tts, on_stt=book_stt,
                                          **({"acknowledged": acknowledged} if acknowledged is not None else {}),
                                          **({"plan_doc": plan_doc} if plan_doc else {}))
            for line in lines
        ]
        moments = rc4_line_acting.moments(direction_doc, lines) if settings.rc4_line_acting_enabled and not lipsynced else None
        if moments:
            # A line that interrupts waits for no moment, so nothing is cut from it for one.
            waiting = [0.0 if line.get("interrupts") and i else m for i, (line, m) in enumerate(zip(lines, moments, strict=True))]
            voiced = await _to_their_moments(voiced, waiting, clip_sec, tmpdir, media)
        durations = [max((w["end"] for w in v["words"]), default=0.0) for v in voiced]
        anchor = max((t.get("endSec") or 0.0) for t in timing) if lipsynced else settings.rc3_closed_mouth_lead_sec
        starts, reasons = rc3_lipsync.layer_plan(
            lines, durations, anchor=anchor, first_gap=settings.rc3_layer_pause_sec if lipsynced else 0.0,
            clip_sec=clip_sec, pause=settings.rc3_layer_pause_sec, overlap=settings.rc3_interrupt_overlap_sec,
            **({"moments": moments,
                "leads": [float(v["words"][0].get("start") or 0.0) if v["words"] else 0.0 for v in voiced]}
               if settings.rc4_line_acting_enabled and not lipsynced else {}),
        )
        layers, placed, overflow = [], [], []
        for index, (line, voice, start, reason) in enumerate(zip(lines, voiced, starts, reasons, strict=True)):
            if start is None:
                overflow.append({"lineId": line["lineId"], "speaker": line["speaker"], "reason": reason})
                continue
            path = os.path.join(tmpdir, f"layer_{index}.mp3")
            with open(path, "wb") as f:
                f.write(voice["audio"])
            layers.append((path, start))
            words = [{**w, "start": w["start"] + start, "end": w["end"] + start} for w in voice["words"]]
            timing += lipsync_warp.beat_timing([{"id": line["lineId"], "text": line["text"]}], words)
            placed.append({
                "lineId": line["lineId"], "speaker": line["speaker"], "voiceId": voice["voiceId"],
                "profile": voice["profile"], "delivery": line.get("delivery"),
                "startSec": start, "endSec": round(start + durations[index], 3),
                **({"directed": voice["directed"]} if voice.get("directed") else {}),
            })
        if layers:
            src = os.path.join(tmpdir, "layer_src.mp4")
            out = os.path.join(tmpdir, "layered.mp4")
            with open(src, "wb") as f:
                f.write(video)
            await media.run_ffmpeg(
                dialogue_mux.build_layer_args(src, has_audio, layers, out, clip_sec), "rc3 dialogue layers"
            )
            with open(out, "rb") as f:
                video = f.read()
            ship_fields["dialogueTiming"] = timing
            ship_fields["dialogueAudio"] = "voice"
        ship_fields["dialogueLayers"] = {"mode": mode, "placed": placed, "overflow": overflow}
    except rc3_scene_graph.StampedGraphError as exc:
        # RC4 SA-P4 P4-C-3 (owner decision QPC3-4): after the render, still fail-open. The line whose scene state
        # cannot be read is never voiced; the layers are left out and the standard message says why.
        logger.error("[RC3-CLIP] the verified scene state of a laid line could not be read", exc_info=True)
        ship_fields["dialogueLayers"] = {
            "mode": mode, "placed": [], "overflow": [], "error": f"{STATE_UNAVAILABLE_MESSAGE}: {exc}"[:300],
        }
    except Exception as exc:
        logger.warning("[RC3-CLIP] could not lay the job's other lines", exc_info=True)
        ship_fields["dialogueLayers"] = {"mode": mode, "placed": [], "overflow": [], "error": str(exc)[:300]}
    return video


async def _audio_qa(
    video: bytes, tmpdir: str, ship_fields: dict[str, Any], report: dict[str, Any] | None
) -> dict[str, Any]:
    """Audio V5: the clip's audio QA record; a measurement error is recorded, never raised."""
    at = datetime.now(UTC).isoformat()
    try:
        path = os.path.join(tmpdir, "audio_qa.mp4")
        with open(path, "wb") as f:
            f.write(video)
        measured = await rc3_audio_qa.run_measure(path)
        timing = ship_fields.get("dialogueTiming") or []
        checks = rc3_audio_qa.clip_checks(
            measured,
            # A clip that speaks in the video model's own sound is judged as a voiced one too.
            voiced=ship_fields.get("dialogueAudio") == "voice"
            or (ship_fields.get("audioSource") == native_core.SOURCE_NATIVE and bool(report and report.get("lines"))),
            last_word_end=max((t.get("endSec") or 0 for t in timing), default=None),
            cer=rc3_audio_qa.line_cer(report),
        )
        gap = (ship_fields.get("lipsyncTiming") or {}).get("offMouth")
        if gap:
            checks.append(rc3_audio_qa.mouth_check(gap, rc4_voice_sync.noticeable(gap)))
        last = ((report or {}).get("attempts") or [{}])[-1] if get_settings().rc4_line_acting_enabled else {}
        # Pieces of a render that was not used are not what is heard.
        pace = rc4_voice_sync.pace(last.get("laid") or (last.get("segments") if ship_fields.get("lipsyncStatus") == "applied" else None))
        if pace is None and last.get("playedAt"):
            pace = {"tempo": round(last["playedAt"], 2), "tooFast": last["playedAt"] > rc4_voice_sync.TOO_FAST}
        if pace:
            checks.append(rc3_audio_qa.pace_check(pace))
        others = [*(ship_fields.get("lipsyncVoices") or []), *((ship_fields.get("dialogueLayers") or {}).get("placed") or [])]
        directed = [ship_fields.get("lipsyncDelivery"), *(x.get("directed") for x in others)]
        checks += [rc3_audio_qa.melody_check(m) for d in directed if (m := ((d or {}).get("sources") or {}).get("melody")) and m.get("takes")]
        return rc3_audio_qa.record(checks, at)
    except Exception as exc:
        logger.warning("[RC3-CLIP] audio QA failed", exc_info=True)
        return rc3_audio_qa.record([], at, error=str(exc)[:300])


async def _revoice_job(job: Any, ids: tuple, plan_id: str, shot_id: str, update_clip: Any) -> dict:
    """Audio V5: run one re-voice; the clip keeps its video unless the new one ships."""
    job_queue_service = get_job_queue_service()
    reason = getattr(job, "rc3_revoice_reason", None)
    tmpdir = tempfile.mkdtemp(prefix="rc3revoice_")
    try:
        await job_queue_service.update_job_status(job.id, JobStatus.GENERATING)
        await update_clip({"revoice": {"status": "running", "jobId": job.id, "reason": reason}})
        # CC-7 (rc4_record_voices_enabled): the re-voice reads the speakers' approved records as the render did.
        voice_facts = (await rc4_record_voice_service.facts_for(get_rc3_run_service(), ids[0], ids[1])
                       if rc4_record_voice_service.enabled(settings) else None)
        with rc4_record_voice.use(voice_facts):
            fields = await _revoice_in(job, ids, plan_id, shot_id, tmpdir, reason)
        await update_clip(fields)
        await job_queue_service.update_job_status(job.id, JobStatus.COMPLETED)
        return {"job_id": job.id, "status": "completed", "video_key": fields["videoKey"]}
    except Exception as exc:
        stamped = isinstance(exc, rc3_scene_graph.StampedGraphError)
        # RC4 SA-P4 P4-C-3 (owner decision QPC3-7): a stamped scene state that cannot be read is the runtime's code,
        # found before the line's TTS; the clip keeps its video.
        code = STATE_UNAVAILABLE if stamped else exc.code if isinstance(exc, ClipStopped) else "revoice_failed"
        message = (f"{STATE_UNAVAILABLE_MESSAGE}: {exc}" if stamped else str(exc))[:500] or code
        logger.warning(f"[RC3-CLIP] re-voice {job.id} of {shot_id} failed: {message}", exc_info=True)
        await update_clip(
            {"revoice": {"status": "failed", "jobId": job.id, "reason": reason,
                         "error": {"code": code, "message": message}},
             # CC-13 (review M-1, owner Q4): the automatic re-voice of a first-frame clip failed; its mark says so and
             # the clip stays held from the cut until a page re-voice voices it.
             **(await rc4_voice_after.failed(ids, plan_id, shot_id, code, message, job.id)
                if reason == rc4_first_frame_voice.REASON_FIRST_FRAME else {})}
        )
        await job_queue_service.fail_job(job.id, _job_error_code(code), message, retryable=False)
        return {"job_id": job.id, "status": "failed", "error": message}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


async def _revoice_in(
    job: Any, ids: tuple, plan_id: str, shot_id: str, tmpdir: str, reason: str | None
) -> dict[str, Any]:
    """Audio V5: the line voiced again and laid on the stored raw render, as a new draw.

    A synced clip goes through the loop's own checks on that render (warp, swap, re-measure); a
    failure, or a clip that shipped as a fallback, gets the line laid the way the fallback lays
    it. The render is not paid again: the old draw goes to history at $0.
    """
    from pathlib import Path
    from types import SimpleNamespace

    from app.workers.handlers.lipsync_dialogue import check_render

    runs = get_rc3_run_service()
    project_id, run_id, direction_id, _ = ids
    direction_doc = await runs.get_direction(project_id, run_id, direction_id)
    plan_doc = await runs.get_video_plan(*ids, plan_id)
    previous = next((c for c in await runs.list_clips(*ids, plan_id) if c.get("shotId") == shot_id), None)
    if not direction_doc or not plan_doc or not plan_doc.get("plan") or not previous:
        raise ClipStopped("invalid_request", "RC3 direction, plan or clip not found", chain=False)
    # Phase B review M-4 (CC-3): a re-voice queued before an approved Step 3 record changed is refused before a voice is
    # paid for. Off: nothing is read.
    stale = await rc4_step3_staleness.worker_refusal(runs, project_id, run_id, direction_id, direction_doc)
    if stale is not None:
        raise ClipStopped(rc4_step3_staleness.STEP3_CHANGED, stale, chain=False)
    if not rc4_staging_versions.approval_stands(direction_doc):
        raise ClipStopped(rc4_staging_versions.NOT_APPROVED, rc4_staging_versions.NOT_APPROVED_MESSAGE, chain=False)
    if rc4_staging_versions.clip_stale(previous, rc4_staging_versions.staged(direction_doc)):
        # Stage 2F: a clip of other positions is made again; no voice is paid for it.
        raise ClipStopped(SHOT_INPUT_CHANGED, SHOT_INPUTS_CHANGED_MESSAGE, chain=False)
    # Audit P1.6 (VOX-12): a clip that shipped without its voice is its own raw render, so it can be
    # re-voiced over that video; no new Seedance render.
    raw_key = rc3_voice_identity.revoice_source(previous, settings.rc3_voice_identity_enabled)
    if not raw_key:
        raise ClipStopped("revoice_unavailable", "Only a finished clip with a stored raw render can be re-voiced")
    silent_raw = not previous.get("rawVideoKey")
    if settings.rc4_fact_gate_enabled and not rc4_fact_gate.clip_passed(previous):
        # Fact authority (review L2): a clip whose video did not pass the gate is not voiced again (nothing is paid).
        raise ClipStopped(rc4_fact_gate.ERROR, f"{rc4_fact_gate.ERROR}: the clip of {shot_id} was not rendered through "
                          "the fact check, so it is not voiced again. Nothing was charged.", chain=False)
    plan_job = next((j for j in plan_doc["plan"]["jobs"] if j["shot_ids"][0] == shot_id), None)
    if not plan_job:
        raise ClipStopped("invalid_request", f"Shot {shot_id} has no plan job", chain=False)

    media = FfmpegMedia()

    async def book_tts(characters: int) -> None:
        await record_tts_credit(job, characters)

    async def book_stt(seconds: float) -> None:
        with ledger_scope(_stt_ledger(job, seconds)):
            await book_rc3_cost(
                job, "elevenlabs_stt", seconds / 3600 * settings.elevenlabs_stt_usd_per_hour, estimated=True
            )

    run_doc = await runs.get_run(project_id, run_id) or {}
    if rc4_shot_agreement.enabled(settings):
        # As the plan and the render read it. Read as staged, somebody only heard was taken for a mouth in the picture, and
        # their line was not voiced (shot 1-4, 2026-12-20).
        read = (direction_doc, await runs.get_storyboard(*ids), rc3_script.entity_names(run_doc.get("storyPack") or {}))
        direction_doc = (rc4_approved_clip.loaded(*read, await runs.list_frames(*ids)) if rc4_approved_clip.enabled(settings)
                         else rc4_shot_agreement.loaded(*read))
    prepared = await rc3_lipsync.prepare(
        project_id=project_id,
        plan_doc=plan_doc,
        plan_job=plan_job,
        direction_doc=direction_doc,
        script=run_doc.get("script") or {},
        duration_sec=float(previous.get("durationSec") or 5.0),
        tmpdir=tmpdir,
        media=media,
        on_tts=book_tts,
        on_stt=book_stt,
        rendered=True,
    )
    if isinstance(prepared, rc3_lipsync.Skipped) and prepared.reason == rc3_lipsync.REASON_PREPARE_FAILED:
        # Owner decision R1: the take could not be made; the clip keeps its line, and no other model reads it.
        logger.warning(f"[RC3-CLIP] re-voice {job.id}: the line's take could not be prepared ({prepared.error})")
        raise ClipStopped(
            VOICE_PREPARE_FAILED,
            "The line's voice could not be prepared, so the clip was left as it was and no other voice model "
            "was used. Try again.",
        )
    # Owner review 2026-12-20 (rc4_mouth_voice): two speakers or more in the picture are chained into one line in their
    # approved voices, so no mouth keeps the video model's voice. Off, or another shot: None.
    mouth_voice = rc4_mouth_voice.enabled(settings)
    mouth_voices: list[dict] | None = None
    chained = mouth_voice and await rc4_voice_after.chain_mouths(
        prepared, rc3_lipsync.find_line(plan_job, direction_doc, run_doc.get("script") or {})[1], project_id,
        direction_doc, plan_job, tmpdir, media, on_tts=book_tts, on_stt=book_stt,
        acknowledged=(plan_doc.get("voiceAcknowledged") or {}) if settings.rc3_voice_identity_enabled else None,
        **({"plan_doc": plan_doc} if settings.rc4_line_acting_enabled else {}))
    if chained:
        prepared, mouth_voices = chained
    layers = rc4_voice_after.layers_of(prepared)
    if not isinstance(prepared, rc3_lipsync.Prepared) and not layers:
        why = getattr(prepared, "reason", None) or "no line"
        raise ClipStopped("revoice_unavailable", f"The line cannot be voiced ({why})")

    raw_path = os.path.join(tmpdir, "raw.mp4")
    with open(raw_path, "wb") as f:
        f.write(await download_binary_object(raw_key))
    old_report: dict[str, Any] | None = None
    if previous.get("lipsyncReportKey"):
        try:
            old_report = await download_json_object(previous["lipsyncReportKey"])
        except Exception:
            logger.warning("[RC3-CLIP] could not read the old lip-sync report", exc_info=True)

    aligned = settings.rc3_alignment_enabled
    attempt: dict[str, Any] = {"attempt": 1, "revoice": True}
    main = prepared if isinstance(prepared, rc3_lipsync.Prepared) else None  # None: every line is a laid one
    report = {"spoken_text": main.text if main else " ".join(line["text"] for line in layers),
              "ref_words": main.line.words if main else [], "attempts": [attempt], "revoice": True}
    result = LipsyncResult(status="fallback", video_path=None, raw_video_path=raw_path, report=report)
    fallback_kind: str | None = None
    fallback_timing: list[dict] = []
    off_mouth: dict[str, int] | None = None  # how far a line laid outside the checks is from its mouth
    # Owner review 2026-12-20: with rc4_mouth_voice a render that talked is matched too, not only one that matched before.
    talked = mouth_voice and previous.get("lipsyncFallback") == "talking" and not silent_raw
    if main and (previous.get("lipsyncStatus") == "applied" or talked):
        ref_path = Path(tmpdir) / f"{shot_id}_ref_v3.mp3"
        ref_path.write_bytes(prepared.line.audio)
        reasons = await check_render(
            rc3_lipsync.params_for(prepared, tmpdir, shot_id), prepared.line, ref_path, raw_path, 1, attempt,
            result, _transcriber(prepared, book_stt), media, lambda: 0.0, _aligner(book_stt) if aligned else None,
        )
        attempt["reasons"] = reasons
        if not reasons:
            result.status = "applied"
        else:
            result.reason = reasons[0]
    if result.status == "applied":
        ship_path = result.video_path
    elif main is None:
        ship_path, fallback_kind = raw_path, "closed_mouth"
    else:
        # A silent clip's render had no line to time, so the line is laid as over a closed mouth.
        closed = previous.get("lipsyncFallback") == "closed_mouth" or bool(silent_raw)
        fallback_kind = "closed_mouth" if closed else "talking"
        onset = settings.rc3_closed_mouth_lead_sec if closed else await _speech_onset(
            SimpleNamespace(report=old_report, raw_video_path=raw_path), media, tmpdir,
            _transcriber(prepared, book_stt),
        )
        ship_path = os.path.join(tmpdir, "plain.mp4")
        # Owner decision R1: the new eleven_v3 take is laid in every mode, never a v2 read.
        take = prepared.line
        tempo = 1.0
        said_at = onset
        if mouth_voice:
            # Owner review 2026-12-20: where the mouth says this line (not the render's first sound), and inside the clip.
            heard = _heard_words(report) or _heard_words(old_report)
            found = None if closed else rc4_mouth_voice.line_onset(prepared.text, heard)
            onset = said_at = onset if found is None else found
            if found is not None and settings.rc4_line_acting_enabled and take.words:
                # The first word meets the mouth, not the breath or the silence before it.
                onset = said_at = max(0.0, found - float(take.words[0].get("start") or 0.0))
            onset, tempo = rc4_mouth_voice.fit(onset, await _take_sec(take, tmpdir, media),
                                               float(previous.get("durationSec") or 0.0) or await media.video_duration(raw_path))
        laid_lines = None
        on = None
        if settings.rc4_clip_review_words_enabled and not closed and take.words:
            # Owner review 2026-12-20 (3-1, 3-3): the take stretched word by word onto the mouths that said it, one
            # speaker or several, leaving out words only the take said (3-3's take said "지금 뭐라고?" twice).
            on = await _line_on_mouth(take, prepared.text, _heard_words(report) or _heard_words(old_report),
                                      float(previous.get("durationSec") or 0.0) or await media.video_duration(raw_path),
                                      tmpdir, media, attempt)
            if on is not None:
                take, onset, tempo = on, 0.0, 1.0
        clip_sec = 0.0
        if on is None and settings.rc4_line_acting_enabled and take.words:
            # ``prepare`` counted a long pause of the take as a short one. Laid in one piece it must be one, or the clip ends
            # before the words do (a closed mouth has no words to go to).
            clip_sec = float(previous.get("durationSec") or 0.0) or await media.video_duration(raw_path)
            if said_at + max(w.get("end") or 0.0 for w in take.words) > clip_sec - rc4_mouth_voice.CLIP_TAIL_S:
                take = await _shorter_pauses(take, tmpdir, media)
                line_sec = max(w.get("end") or 0.0 for w in take.words)
                onset, tempo = rc4_mouth_voice.fit(said_at, line_sec, clip_sec) if mouth_voice else (
                    round(max(0.0, min(said_at, clip_sec - rc4_mouth_voice.CLIP_TAIL_S - line_sec)), 3), 1.0)
        if on is None and settings.rc4_clip_review_words_enabled and mouth_voices and not closed and take.words:
            # 3-3 before that: each speaker's line where that speaker's mouth says it, not the chained take in one piece
            # (the second voice came 2.5 s before its mouth).
            laid_lines = rc4_voice_sync.pieces(
                take.words, prepared.beats, _heard_words(report) or _heard_words(old_report),
                float(previous.get("durationSec") or 0.0) or await media.video_duration(raw_path),
                await _take_sec(take, tmpdir, media))
            if laid_lines and clip_sec and max(w["end"] for w in rc4_voice_sync.laid_words(take.words, laid_lines)) > clip_sec + 0.05:
                laid_lines = None  # apart they run past the clip; in one piece the take fits it
        if laid_lines:
            take_path = os.path.join(tmpdir, "sync_take.mp3")
            with open(take_path, "wb") as f:
                f.write(take.audio)
            sync_path = os.path.join(tmpdir, "sync_line.wav")
            await media.run_ffmpeg(rc4_voice_sync.mix_args(take_path, laid_lines, sync_path), "rc4 lines on mouths")
            with open(sync_path, "rb") as f:
                take = rc3_lipsync.LineAudio(audio=f.read(), words=rc4_voice_sync.laid_words(take.words, laid_lines))
            onset, tempo = 0.0, 1.0
        if clip_sec and onset + max(w.get("end") or 0.0 for w in take.words) / tempo > clip_sec + 0.05:
            raise ClipStopped("revoice_unavailable", f"The line cannot be voiced ({rc3_dialogue.LINE_TOO_LONG})")
        if on is None and settings.rc4_line_acting_enabled and tempo > 1.0:
            attempt["playedAt"] = tempo
        voiced = await rc3_lipsync.plain_mux(
            raw_path=raw_path, out_path=ship_path, tmpdir=tmpdir, media=media, take=take, delay_sec=onset,
            **({"tempo": tempo} if mouth_voice else {}),
        )
        if not voiced:
            raise ClipStopped("revoice_failed", "The new line could not be laid over the render")
        if settings.rc4_clip_review_words_enabled and not closed and take.words:
            # Owner, 2026-12-31: nothing measured such a line, so a voice going on over a still mouth (3-7) went unseen.
            off_mouth = rc4_voice_sync.off_mouth(
                [{**w, "start": w["start"] / tempo + onset, "end": w["end"] / tempo + onset} for w in take.words
                 if w.get("start") is not None and w.get("end") is not None],
                prepared.text, _heard_words(report) or _heard_words(old_report))
        if take.words and tempo > 1.0 + 1e-6:
            fast = rc3_lipsync.LineAudio(audio=take.audio, words=[
                {**w, "start": w["start"] / tempo, "end": w["end"] / tempo} for w in take.words])
            fallback_timing = rc3_lipsync.take_timing(fast, prepared.beats, onset)
        elif take.words:
            fallback_timing = rc3_lipsync.take_timing(take, prepared.beats, onset)
        else:
            timer = _line_aligner(prepared, book_stt) if aligned else _transcriber(prepared, book_stt)
            fallback_timing = await rc3_lipsync.placed_timing(
                rc3_lipsync.plain_line_path(tmpdir), prepared.beats, onset, timer
            )

    laid: dict[str, Any] = {}
    if layers:
        # The lines no visible mouth says, in their approved voices, after the synced line or over closed mouths.
        laid = {"dialogueTiming": result.dialogue_timing if result.status == "applied" else fallback_timing}
        with open(ship_path, "rb") as f:
            under = f.read()
        voiced_video = await _lay_dialogue(
            under, layers, laid, tmpdir, media, project_id, direction_doc, plan_job,
            clip_sec=float(previous.get("durationSec") or 5.0), has_audio=main is not None, lipsynced=main is not None,
            book_tts=book_tts, book_stt=book_stt,
            acknowledged=(plan_doc.get("voiceAcknowledged") or {}) if settings.rc3_voice_identity_enabled else None,
            **({"plan_doc": plan_doc} if settings.rc4_line_acting_enabled else {}))
        outcome = laid["dialogueLayers"]
        if outcome.get("error"):
            raise ClipStopped("revoice_failed", f"The other lines of this shot could not be voiced: {outcome['error']}")
        if outcome["overflow"]:
            # Never shipped with a line missing: the clip stays held until the shot is longer or the line shorter.
            raise ClipStopped("revoice_failed", f"{len(outcome['overflow'])} of this shot's lines do not fit in the clip. "
                              "Make the shot longer, or shorten the line, then make the clip again.")
        ship_path = os.path.join(tmpdir, "voiced_layers.mp4")
        with open(ship_path, "wb") as f:
            f.write(voiced_video)
        if result.status == "applied":
            result.dialogue_timing = laid["dialogueTiming"]
        else:
            fallback_timing = laid["dialogueTiming"]

    # CC-13 (owner, 2026-12-15, Q2): a first-frame render keeps its own track under the new voice, ducked while a voice
    # speaks. Off (or another clip): the voice replaces the track, as before.
    voice_mark = previous.get("voiceAfter") or {}
    if rc4_first_frame_voice.enabled(settings) and voice_mark.get("videoKey") == raw_key:
        ship_path, voice_mark = await rc4_voice_after.lay_bed(
            previous, raw_key, raw_path, ship_path, tmpdir, media,
            result.dialogue_timing if result.status == "applied" else fallback_timing)
    prefix = f"rc3/{project_id}/{run_id}/video/{plan_id}/clips/{shot_id}/{job.id}"
    report_key = f"{prefix}.lipsync.json"
    try:
        await upload_json_object(report_key, report)
    except Exception:
        logger.warning("[RC3-CLIP] re-voice report upload failed", exc_info=True)
        report_key = None
    with open(ship_path, "rb") as f:
        video = f.read()
    video_key = f"{prefix}.mp4"
    video_url = await _keep_video(job.id, video, video_key)
    history = list(previous.get("history") or [])
    if previous.get("videoKey"):
        # The render is the same; its cost stays on the current draw, so the old draw is $0.
        history.append({**_draw_entry(previous), "costUsd": 0.0, "revoiced": True})
    timing = result.dialogue_timing if result.status == "applied" else fallback_timing
    fields: dict[str, Any] = {
        "videoKey": video_key,
        # Fact authority (follow-up review N2): the revoiced video keeps the gate record of the clip it voiced again
        # (refused above unless that clip passed), so it still counts as passed.
        **({"factGate": {**previous["factGate"], "videoKey": video_key}}
           if settings.rc4_fact_gate_enabled and rc4_fact_gate.clip_passed(previous) else {}),
        **rc4_staging_versions.carried(previous, "videoKey", video_key),  # stage 2F: the same render
        "videoUrl": video_url,
        "chosenVideoKey": None,
        "drawnAt": datetime.now(UTC).isoformat(),
        "history": history,
        "dialogueTiming": timing,
        "dialogueAudio": "voice",
        "lipsyncStatus": result.status,
        "lipsyncReason": result.reason,
        "lipsyncReportKey": report_key,
        "lipsyncVoice": {"speaker": main.speaker, "voiceId": main.voice_id, "profile": main.voice_profile}
        if main else None,
        # Said again as none where an earlier voice wrote one: the clip's document keeps what is not written.
        **({"lipsyncVoices": mouth_voices} if mouth_voices or previous.get("lipsyncVoices") else {}),
        "lipsyncDelivery": main.delivery if main else None,
        "lipsyncLanguage": main.language if main else None,
        **({"dialogueLayers": laid["dialogueLayers"]} if layers else {}),
        "lipsyncTiming": (_timing_record(result, fallback_timing, aligned) or {}) | {"offMouth": off_mouth}
        if off_mouth else _timing_record(result, fallback_timing, aligned),
        "lipsyncFallback": fallback_kind,
        "revoice": {"status": "done", "jobId": job.id, "reason": reason, "at": datetime.now(UTC).isoformat(),
                    **({"fromShipped": True} if silent_raw else {})},
        # CC-13: the first-frame render this re-voice voiced now carries its approved voice.
        **({"voiceAfter": rc4_first_frame_voice.revoiced(voice_mark, video_key)}
           if voice_mark.get("videoKey") == raw_key else {}),
        **({"rawVideoKey": raw_key} if silent_raw else {}),
        # Owner 2026-12-16: a re-voice is a new voice; the earlier render's check does not carry over.
        **({rc4_first_frame_voice.CHECKED: None} if previous.get(rc4_first_frame_voice.CHECKED) else {}),
    }
    if settings.rc3_voice_delivery_enabled and main:
        # Audit P3.1: the re-voice's take; the same take as before means the audio did not change.
        fields["lipsyncTake"] = rc3_lipsync.take_record(prepared.line, prepared.delivery)
        before = (previous.get("lipsyncTake") or {}).get("digest")
        if before and before == fields["lipsyncTake"]["digest"]:
            fields["revoice"]["unchanged"] = True
        elif (previous.get("revoice") or {}).get("unchanged"):
            fields["revoice"]["unchanged"] = False  # the document keeps an earlier re-voice's mark otherwise
    if settings.rc3_audio_qa_enabled:
        fields["audioQa"] = await _audio_qa(video, tmpdir, fields, report)
    return fields


def _heard_words(report: dict[str, Any] | None) -> list[dict]:
    """What the render said, word by word, from a lip-sync report's last attempt that heard it (speech-to-text words
    first: the aligned words are forced onto the line's own text)."""
    for attempt in reversed((report or {}).get("attempts") or []):
        words = attempt.get("seed_stt_words") or attempt.get("seed_words") or []
        if words:
            return words
    return []


async def _line_on_mouth(take: Any, text: str, heard: list[dict], clip_sec: float, tmpdir: str,
                         media: Any, attempt: dict[str, Any] | None = None) -> Any | None:
    """The take stretched word by word onto the heard words that say its line (``rc4_voice_sync.on_mouth``), as a WAV
    take with the words' new times; ``None`` (the take is laid as before) when it cannot be."""
    segments = rc4_voice_sync.on_mouth(take.words, text, heard, even=get_settings().rc4_line_acting_enabled, clip_sec=clip_sec or None)
    if not segments or clip_sec <= 0:
        return None
    take_path = os.path.join(tmpdir, "mouth_take.mp3")
    out_path = os.path.join(tmpdir, "mouth_line.wav")
    try:
        with open(take_path, "wb") as f:
            f.write(take.audio)
        await media.run_ffmpeg(lipsync_warp.build_warp_args(take_path, out_path, segments, clip_sec), "rc4 line on mouth")
        with open(out_path, "rb") as f:
            audio = f.read()
    except Exception:
        logger.warning("[RC3-CLIP] the line could not be stretched onto the mouth; it is laid as before", exc_info=True)
        return None
    if attempt is not None and get_settings().rc4_line_acting_enabled:
        attempt["laid"] = segments
    return rc3_lipsync.LineAudio(audio=audio, words=rc4_voice_sync.warped_words(take.words, segments))


async def _shorter_pauses(take: Any, tmpdir: str, media: Any) -> Any:
    """The take with its long pauses cut (``rc4_voice_sync.shorter_pauses``), or as it is where it has none."""
    laid = rc4_voice_sync.shorter_pauses(take.words, await _take_sec(take, tmpdir, media))
    if not laid:
        return take
    source, out = os.path.join(tmpdir, "pauses_take.mp3"), os.path.join(tmpdir, "pauses_line.wav")
    with open(source, "wb") as f:
        f.write(take.audio)
    await media.run_ffmpeg(rc4_voice_sync.mix_args(source, laid, out), "rc4 long pauses of a line")
    with open(out, "rb") as f:
        return rc3_lipsync.LineAudio(audio=f.read(), words=rc4_voice_sync.laid_words(take.words, laid))


async def _take_sec(take: Any, tmpdir: str, media: Any) -> float:
    """How long a take plays: measured, else its last word's end, else 0 (nothing is moved)."""
    try:
        path = os.path.join(tmpdir, "take_len.mp3")
        with open(path, "wb") as f:
            f.write(take.audio)
        return float(await media.video_duration(path))
    except Exception:  # noqa: BLE001 - the fit is a refinement; the line is laid either way
        words = getattr(take, "words", None) or []
        return float(words[-1]["end"]) if words else 0.0


def _aligner(on_stt: Any) -> Any:
    """Audio V4: the loop's forced alignment: the known text's word times, or None when the
    words cannot be matched; booked at the STT rate."""

    async def align(audio: bytes, filename: str, text: str) -> list[dict] | None:
        from app.services import alignment

        try:
            found = await alignment.align(audio, text, settings.elevenlabs_api_key, filename=filename)
        except Exception:
            logger.warning("[RC3-CLIP] forced alignment failed; keeping STT times", exc_info=True)
            return None
        await on_stt(len(audio) / 32000.0)
        return alignment.fit(found.words, text)

    return align


def _line_aligner(prepared: Any, on_stt: Any) -> Any:
    """Audio V4: ``placed_timing``'s word times for the fallback line, aligned to its text; STT
    when alignment cannot match."""
    align = _aligner(on_stt)
    transcribe = _transcriber(prepared, on_stt)

    async def timed(audio: bytes, filename: str) -> list[dict]:
        return await align(audio, filename, prepared.text) or await transcribe(audio, filename)

    return timed


async def _closed_mouth_raw(
    raw_path: str | None,
    closed_renders: set[str],
    render: Any,
    submit: VideoSubmitRequest,
    text: str,
    before_render: Any,
) -> str | None:
    """Audio V4: a render with every mouth closed for the fallback: the shipped raw when it
    already is one (a refused-audio render), else one more render with the gate, checked against
    cancel and the plan's cap like a regeneration; None otherwise or when that render fails (the
    talking fallback stays)."""
    if raw_path and raw_path in closed_renders:
        return raw_path
    if not settings.rc3_closed_mouth_fallback_enabled:
        return None
    if await before_render(90):
        logger.info("[RC3-CLIP] closed-mouth render skipped: the plan's cap is reached")
        return None
    try:
        outcome = await render(90, _without_audio(submit, text))
    except ClipStopped as stop:
        if stop.code == CANCELLED:
            raise
        logger.warning(f"[RC3-CLIP] closed-mouth render stopped: {stop}")
        return None
    except Exception:
        logger.warning("[RC3-CLIP] closed-mouth render failed; keeping the talking fallback", exc_info=True)
        return None
    return outcome.video_path


def _onset_errors(result: Any) -> dict[str, Any] | None:
    """Audio V4 (test 6): the shipped attempt's per-word onset errors, as median and p95 ms."""
    attempts = (result.report or {}).get("attempts") or []
    errors = next((a.get("word_errors_ms") for a in reversed(attempts) if a.get("word_errors_ms")), None)
    if not errors:
        return None
    ordered = sorted(abs(e) for e in errors)
    median = ordered[len(ordered) // 2] if len(ordered) % 2 else (ordered[len(ordered) // 2 - 1] + ordered[len(ordered) // 2]) / 2
    p95 = ordered[min(len(ordered) - 1, max(0, int(round(0.95 * len(ordered))) - 1))]
    return {"medianMs": median, "p95Ms": p95, "words": len(ordered)}


def _timing_record(result: Any, fallback_timing: list[dict], aligned: bool) -> dict[str, Any] | None:
    """Audio V4: ``{source, alignmentLoss, onsetErrorMs}``; None when the clip has no timing."""
    if result.applied and result.dialogue_timing:
        return {
            "source": result.timing_source or "stt",
            "alignmentLoss": result.alignment_loss,
            "onsetErrorMs": _onset_errors(result),
        }
    if fallback_timing:
        return {"source": "placed-alignment" if aligned else "placed-stt", "alignmentLoss": None, "onsetErrorMs": None}
    return None


def _without_audio(submit: VideoSubmitRequest, spoken_text: str) -> VideoSubmitRequest:
    """Audio V0: the same render with no reference audio and every mouth closed."""
    import re

    prompt = re.sub(
        r";[^;{}]*speaks: \{" + re.escape(spoken_text) + r"\}(; everyone else keeps their mouth closed)?",
        "",
        submit.prompt,
    )
    if settings.rc3_assembly_enabled:
        # Audit P2.4 (VOX-15): the provider prompt may still quote the line; a closed-mouth render
        # must not be asked to show it.
        prompt = _without_line(prompt, spoken_text)
    return submit.model_copy(
        update={
            "prompt": f"{prompt.rstrip()}\n{NOBODY_SPEAKS}",
            "generate_audio": False,
            "reference_audio_url": None,
            "send_reference_audio": False,
        }
    )


_QUOTES = (("\"", "\""), ("\u201c", "\u201d"), ("'", "'"), ("\u2018", "\u2019"), ("\u300c", "\u300d"),
           ("\u300e", "\u300f"), ("{", "}"))
SILENT_LINE = "(no spoken words)"


LINE_BELOW = "(the line given below)"


def _raw_beat_text(script: dict[str, Any], beat_id: str) -> str:
    """The beat's text as the script has it, as 06 read it."""
    return next((str(b.get("text") or "") for scene in script.get("scenes") or [] for b in scene.get("beats") or []
                 if b.get("beat_id") == beat_id), "")


def _without_line(prompt: str, spoken_text: str, mark: str = SILENT_LINE) -> str:
    """Audit P2.4 (VOX-15): the prompt with every quoted copy of the line, and every bare copy of a
    line of six characters or more, replaced by a neutral mark. Only exact copies are touched."""
    line = (spoken_text or "").strip()
    if not line:
        return prompt
    for left, right in _QUOTES:
        prompt = prompt.replace(f"{left}{line}{right}", mark)
    if sum(1 for ch in line if not ch.isspace()) >= 6:
        prompt = prompt.replace(line, mark)
    return prompt


async def _speech_onset(result: Any, media: Any, tmpdir: str, transcribe: Any) -> float:
    """Audio V0: when the shipped render starts speaking: the last checked attempt's Seedance
    words, else one transcript of the render; 0 when it has no speech or anything fails."""
    for attempt in reversed((result.report or {}).get("attempts") or []):
        words = attempt.get("seed_words") or []
        if words:
            return max(0.0, float(words[0].get("start") or 0.0))
    try:
        wav = os.path.join(tmpdir, "onset.wav")
        await media.extract_wav(result.raw_video_path, wav)
        with open(wav, "rb") as f:
            words = await transcribe(f.read(), "onset.wav")
        return max(0.0, float(words[0]["start"])) if words else 0.0
    except Exception:
        logger.warning("[RC3-CLIP] could not find where the render starts speaking", exc_info=True)
        return 0.0


def _stopped_for(held_now: tuple[str, str], record: dict[str, Any] | None) -> ClipStopped:
    """Stage 6: a clip whose paid render could not be used, and whose text may not buy another."""
    return ClipStopped(held_now[0], held_now[1].replace("Nothing was rendered or charged.", "No other video was made for it."), chain=False,
                       fields={"approvedClip": record} if record else None)


def _no_render(result: rc3_native.NativeResult) -> ClipStopped:
    """A native fallback that could not render anything (veto or error): end the clip."""
    if result.stopped == "budget":
        return ClipStopped(BUDGET_REACHED, "The cost cap stopped the extra render", chain=False)
    if result.stopped == "staging":
        return ClipStopped(rc4_staging_versions.NOT_APPROVED, rc4_staging_versions.NOT_APPROVED_MESSAGE, chain=False)
    return ClipStopped("provider_error", f"Native audio produced no clip ({result.stopped})")


def _speedup_field(speedup: float | None) -> float | None:
    """``lipsyncSpeedup`` on the clip doc: the D6 factor when the track was sped up, else None."""
    return round(speedup, 3) if speedup is not None and speedup > 1.0 + 1e-6 else None


async def _transcribe(audio: bytes, filename: str) -> list[dict]:
    from app.services.stt import transcribe_words

    return await transcribe_words(audio, settings.elevenlabs_api_key, filename=filename)
