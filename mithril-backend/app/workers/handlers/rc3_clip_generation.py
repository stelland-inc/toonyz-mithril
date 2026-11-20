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
import logging
import os
import shutil
import tempfile
import time
from datetime import datetime, timezone
from typing import Any

from app.config import get_settings
from app.core import lipsync_warp, rc3_binding, rc3_dialogue, rc3_language, rc3_video, rc3_voices
from app.core import rc3_native_audio as native_core
from app.core.dialogue_mux import record_tts_credit
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus, Rc3ClipJobSubmitRequest
from app.models.provider import VideoSubmitRequest
from app.observability import bind_job_context
from app.providers.seedance import SEEDANCE_MODEL, SeedanceProvider
from app.services.credits import (
    SEEDANCE_ESTIMATE_PER_SECOND,
    get_seedance_token_cost,
)
from app.services.firestore import (
    get_id_converter_service,
    get_job_queue_service,
    get_rc3_run_service,
    live_asset_sources,
)
from app.services.lipsync_media import FfmpegMedia
from app.services.s3 import upload_json_object, upload_video
from app.workers.handlers import rc3_lipsync, rc3_scene_text_check
from app.workers.handlers import rc3_native_audio as rc3_native
from app.workers.handlers.lipsync_dialogue import RenderOutcome, run_lipsync
from app.workers.handlers.rc3_calls import (
    DIRECTION_CHANGED,
    DIRECTION_CHANGED_MESSAGE,
    SCRIPT_CHANGED,
    SCRIPT_CHANGED_MESSAGE,
    SHOT_INPUT_CHANGED,
    SHOT_INPUTS_CHANGED_MESSAGE,
    STORYBOARD_CHANGED_MESSAGE,
    book_rc3_cost,
    clip_inputs_changed,
    direction_changed_since,
    per_shot_storyboard,
    script_changed_since,
    shot_frame_changed_since,
    shot_scene_text,
    upload_scene_cards,
)

logger = logging.getLogger(__name__)
settings = get_settings()

BUDGET_REACHED = "BUDGET_REACHED"
STORYBOARD_CHANGED = "STORYBOARD_CHANGED"
COST_UNKNOWN = "COST_UNKNOWN"
CANCELLED = "CANCELLED"
# #1030 D6, D9: stops before the Seedance render.
LINE_TOO_LONG = "LINE_TOO_LONG"
ELEVENLABS_KEY_MISSING = "ELEVENLABS_KEY_MISSING"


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
            SHOT_INPUT_CHANGED,
            ELEVENLABS_KEY_MISSING,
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
        SHOT_INPUT_CHANGED,
        LINE_TOO_LONG,
        ELEVENLABS_KEY_MISSING,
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
    project_id: str,
    run_id: str,
    request: dict[str, Any],
    direction_doc: dict[str, Any],
    runs: Any,
    cards: list[dict[str, Any]] | None = None,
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
    if cards:  # #1037 D7; without cards the call is exactly what it was
        return rc3_binding.bind_clip_prompt(
            request["providerPrompt"], request, names, cards, rc3_video.REFERENCE_LIMIT
        )
    return rc3_binding.bind_clip_prompt(request["providerPrompt"], request, names)


async def _generate(job: Any, ids: tuple, plan_id: str, shot_id: str, update_clip: Any) -> dict:
    tmpdir = tempfile.mkdtemp(prefix="rc3clip_")
    try:
        return await _generate_in(job, ids, plan_id, shot_id, update_clip, tmpdir)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


_MODERATION_WORDS = ("moderation", "sensitive", "content policy", "safety")


def _is_moderation(message: str) -> bool:
    return any(word in message.lower() for word in _MODERATION_WORDS)


async def _poll(provider: Any, task_id: str, api_key: str, job_id: str) -> int | None:
    """Wait for a Seedance task; returns its token usage. Raises ``ClipStopped``."""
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
            return status.total_tokens
        if status.status == "failed":
            raise ClipStopped("provider_error", status.error or "Provider job failed")
        await asyncio.sleep(interval)
    raise ClipStopped("provider_error", "Polling timed out")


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

    frames = await runs.list_frames(*ids)
    sources = await live_asset_sources(runs, project_id, direction_doc)  # #1027 S9
    if plan_doc.get("status") != "ready" or not rc3_video.storyboard_approved(
        storyboard_doc, frames, sources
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
    request = rc3_video.clip_request(plan_job, frame, sources, reply_job["provider_prompt"])
    scene_text: dict[str, str] | None = None
    cards: list[dict[str, Any]] | None = None
    if settings.rc3_scene_text_enabled:  # #1037 D7: gated
        scene_text = await shot_scene_text(runs, project_id, run_id, direction_doc, shot_id)
        if scene_text:
            cards = await upload_scene_cards(project_id, scene_text)
    bound = await _bind_prompt(project_id, run_id, request, direction_doc, runs, cards)
    card_refs = bound.get("sceneTextRefs") or []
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

    run_doc = await runs.get_run(project_id, run_id) or {}
    spoken_script = run_doc.get("script") or {}
    line_recorded = rc3_dialogue.spoken_line(plan_job, direction_doc.get("direction") or {}, spoken_script)
    if settings.rc3_dialogue_lipsync_enabled:
        lipsync = await rc3_lipsync.prepare(
            project_id=project_id,
            plan_doc=plan_doc,
            plan_job=plan_job,
            direction_doc=direction_doc,
            script=run_doc.get("script") or {},
            duration_sec=request["durationSec"],
            tmpdir=tmpdir,
            media=media,
            on_tts=book_tts,
        )
    if isinstance(lipsync, rc3_lipsync.Skipped):
        # #1030 D9: a dialogue clip without its voice is never rendered.
        if lipsync.reason == rc3_lipsync.REASON_NO_KEY:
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
    mux_only = lipsync if isinstance(lipsync, rc3_lipsync.MuxOnly) else None
    # The spoken lines go only into what is sent (D4/R4); providerPrompt and the text check
    # (R19) stay on the prompt without them. A MuxOnly clip names every line (#1030 D7).
    if prepared:
        spoken = prepared.text
    elif mux_only:
        spoken = " ".join(line.text for line in mux_only.lines)
    else:
        spoken = None
    sent_prompt = (
        lipsync_warp.speak_prompt(bound["sent_prompt"], spoken) if spoken else bound["sent_prompt"]
    )
    silent_prompt = sent_prompt   # today's request; the refusal fallback re-renders with it (#1041 D8)

    # #1041: Seedance's own soundtrack. Gated; everything below is byte-identical when off.
    native_path: str | None = None
    native_refs: list[rc3_native.SpeakerReference] = []
    native_found: dict[str, Any] = {}
    if settings.rc3_dialogue_lipsync_enabled and settings.rc3_native_audio_enabled:
        native_found = rc3_dialogue.shot_lines(
            plan_job, direction_doc.get("direction") or {}, spoken_script
        )
        wanted = native_core.route(native_found)
        if wanted == native_core.PATH_EFFECTS and lipsync is None:
            native_path = wanted
        elif wanted == native_core.PATH_SINGLE and prepared:
            native_path = wanted
        elif wanted == native_core.PATH_MULTI and mux_only:
            names = {
                r["assetId"][len(rc3_binding.CHARACTER_PREFIX):]: r["name"]
                for r in bound["roster"]
                if (r.get("assetId") or "").startswith(rc3_binding.CHARACTER_PREFIX) and r.get("name")
            }
            try:
                native_refs = await rc3_native.prepare_multi(
                    project_id=project_id,
                    found=native_found,
                    mux_lines=mux_only.lines,
                    names=names,
                    tmpdir=tmpdir,
                    media=media,
                    api_key=settings.elevenlabs_api_key,
                    on_tts=book_tts,
                )
                native_path = wanted
            except Exception:
                logger.warning("[RC3-CLIP] native references failed; plain mux", exc_info=True)
        if native_path == native_core.PATH_SINGLE:
            sent_prompt = native_core.with_sound_suffix(sent_prompt, has_line=True)
        elif native_path == native_core.PATH_MULTI:
            labels = {r.speaker: r.name for r in native_refs}
            named = [{**line, "speaker": labels[line["speaker"]]} for line in native_found["lines"]]
            sent_prompt = native_core.with_sound_suffix(
                f"{native_core.speak_lines_prompt(bound['sent_prompt'], named)}; "
                f"{native_core.audio_roster([r.name for r in native_refs])}",
                has_line=True,
            )
        elif native_path == native_core.PATH_EFFECTS:
            sent_prompt = native_core.with_sound_suffix(sent_prompt, has_line=False)

    submit = VideoSubmitRequest(
        prompt=sent_prompt,
        image_url=request["startImage"]["imageUrl"],
        reference_image_urls=[r["imageRef"] for r in request["references"]]
        + [c["imageRef"] for c in card_refs],
        duration=request["durationSec"],
        aspect_ratio=aspect,
        generate_audio=prepared is not None or native_path is not None,
        reference_audio_url=prepared.reference_url if prepared else None,
        reference_audio_urls=[r.url for r in native_refs],
        send_reference_audio=prepared is not None or bool(native_refs),
    )
    silent_submit = submit.model_copy(
        update={
            "prompt": silent_prompt,
            "generate_audio": False,
            "reference_audio_url": None,
            "reference_audio_urls": [],
            "send_reference_audio": False,
        }
    )
    prefix = f"rc3/{project_id}/{run_id}/video/{plan_id}/clips/{shot_id}/{job.id}"
    submit_json = submit.model_dump(mode="json")
    if not submit.reference_audio_urls:
        submit_json.pop("reference_audio_urls")   # gate off: the stored submit is unchanged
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
        {
            "order": order,
            "jobKey": plan_job["job_id"],
            "status": "submitting",
            "jobId": job.id,
            "model": SEEDANCE_MODEL,
            "generateAudio": submit.generate_audio,
            "aspectRatio": aspect,
            "frameImageKey": frame.get("imageKey"),
            "storyboardDigest": storyboard_doc.get("storyboardDigest"),
            # #1027 S12: what this render said, to tell a later beat or speaker edit.
            "spokenLine": line_recorded,
            "submitKey": f"{prefix}.json",
            "error": None,
            **request,
            "sentPrompt": sent_prompt,
            # Warn-only (#1010 D5): Hangul share of the text sent to Seedance.
            "providerTextCheck": rc3_language.provider_text_check(
                bound["sent_prompt"], [r["name"] for r in bound["roster"] if r.get("name")]
            ),
            "imageRoster": bound["roster"],
            "unboundTags": bound["unbound_tags"],
            "imageBinding": True,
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

    provider = SeedanceProvider()
    started = time.monotonic()
    renders: list[dict[str, Any]] = []

    async def book_render(tokens: int | None) -> None:
        """#1014: one ledger row per completed render; fail-open, never touches the clip doc."""
        if tokens is not None:
            await book_rc3_cost(job, "seedance", get_seedance_token_cost(tokens))
        else:
            await book_rc3_cost(
                job,
                "seedance",
                request["durationSec"] * SEEDANCE_ESTIMATE_PER_SECOND,
                estimated=True,
            )

    def make_render(sent: VideoSubmitRequest) -> Any:
        async def render(attempt: int) -> RenderOutcome:
            task = await provider.submit_job(sent, api_key)
            await update_clip({"status": "generating", "seedanceTaskId": task.job_id})
            try:
                tokens = await _poll(provider, task.job_id, api_key, job.id)
            except ClipStopped as stop:
                if stop.code == CANCELLED:
                    raise
                return RenderOutcome(
                    None, None, moderation=_is_moderation(str(stop)), error=str(stop)
                )
            await book_render(tokens)
            data = await provider.download_video(task.job_id, api_key)
            path = os.path.join(tmpdir, f"raw_a{attempt}.mp4")
            with open(path, "wb") as f:
                f.write(data)
            cost = get_seedance_token_cost(tokens) if tokens is not None else None
            renders.append({"taskId": task.job_id, "tokens": tokens, "costUsd": cost})
            return RenderOutcome(path, cost)

        return render

    render = make_render(submit)
    silent_render = make_render(silent_submit)

    async def before_regen(attempt: int) -> str | None:
        """R18: cancel and budget are checked before a regeneration is paid for."""
        current = await job_queue_service.get_job(job.id)
        if current and current.cancellation_requested:
            raise ClipStopped(CANCELLED, "Cancelled while generating", chain=False)
        costs = [r["costUsd"] for r in renders if r["costUsd"] is not None]
        estimate = costs[-1] if costs else 0.0
        if spent + sum(costs) + estimate >= cap:
            return "budget"
        return None

    ship_fields: dict[str, Any] = {}
    if prepared:

        async def archive_render(attempt: int, path: str) -> str:
            key = f"{prefix}.a{attempt}.raw.mp4"
            with open(path, "rb") as f:
                await upload_video(f.read(), key)
            return key

        async def report_sink(report: dict[str, Any]) -> str | None:
            key = f"{prefix}.lipsync.json"
            await upload_json_object(key, report)
            return key

        single_lines = [
            rc3_lipsync.VoicedLine("", prepared.text, prepared.speaker, prepared.voice_id)
        ]

        async def single_mux(raw: str, out: str) -> float | None:
            return await rc3_lipsync.plain_mux(
                raw_path=raw,
                out_path=out,
                project_id=project_id,
                lines=single_lines,
                tmpdir=tmpdir,
                media=media,
                on_tts=book_tts,
            )

        result = await run_lipsync(
            rc3_lipsync.params_for(
                prepared, tmpdir, shot_id, native_first=native_path == native_core.PATH_SINGLE
            ),
            line=prepared.line,
            render_fn=render,
            transcribe_fn=_transcribe,
            media=media,
            before_regen=before_regen,
            report_sink=report_sink,
            archive_render=archive_render,
        )
        await job_queue_service.update_job_status(job.id, JobStatus.UPLOADING)
        refused: rc3_native.NativeResult | None = None
        if not result.raw_video_path and native_path and result.reason == "moderation":
            # #1041 D8: a refused native render re-renders once silent and muxes.
            refused = rc3_native.NativeResult(None, None, renders=result.renders)
            await rc3_native.refusal_fallback(
                silent_render_fn=silent_render,
                attempt=result.renders + 1,
                result=refused,
                mux_fn=single_mux,
                tmpdir=tmpdir,
                before_regen=before_regen,
            )
            if refused.video_path is None or refused.raw_video_path is None:
                raise _no_render(refused)
        raw_path = refused.raw_video_path if refused else result.raw_video_path
        if not raw_path:
            raise ClipStopped("provider_error", f"Lip-sync produced no clip ({result.reason})")
        raw_key = f"{prefix}.raw.mp4"
        with open(raw_path, "rb") as f:
            await upload_video(f.read(), raw_key)
        speedup: float | None = None
        if refused:
            ship_path = refused.video_path or ""
            speedup = refused.speedup
        elif result.applied:
            ship_path = result.video_path
        else:
            ship_path = os.path.join(tmpdir, "plain.mp4")
            speedup = await single_mux(raw_path, ship_path)
        with open(ship_path, "rb") as f:
            video = f.read()
        ship_fields = {
            "lipsyncStatus": result.status,
            "lipsyncAttempts": result.attempts,
            "lipsyncReason": result.reason,
            "rawVideoKey": raw_key,
            "lipsyncReportKey": result.report_key,
            "dialogueTiming": result.dialogue_timing,
            # Which voice spoke the line (#1009 R13); shown for audit, not reused.
            "lipsyncVoice": {"speaker": prepared.speaker, "voiceId": prepared.voice_id},
            "voiceList": rc3_voices.VOICE_LIST_VERSION,
            "lipsyncSpeedup": _speedup_field(speedup),
        }
        if native_path:   # #1041 D10
            if refused:
                source, reason = native_core.SOURCE_MUX, native_core.REASON_REFUSED
            elif result.native:
                source, reason = native_core.SOURCE_NATIVE, None
            elif result.applied:
                source, reason = native_core.SOURCE_WARP, native_core.REASON_CHECK_FAILED
            else:
                source, reason = native_core.SOURCE_MUX, native_core.REASON_CHECK_FAILED
            ship_fields.update(
                {
                    "audioSource": source,
                    "nativeReason": reason if source != native_core.SOURCE_NATIVE else None,
                    "referenceAudio": [
                        {
                            "speaker": prepared.speaker,
                            "voiceId": prepared.voice_id,
                            "url": prepared.reference_url,
                        }
                    ],
                }
            )
            if result.native:
                ship_fields["lipsyncVoice"] = [
                    {"speaker": prepared.speaker, "voiceId": prepared.voice_id}
                ]
    elif native_path in (native_core.PATH_MULTI, native_core.PATH_EFFECTS):

        async def native_report_sink(report: dict[str, Any]) -> str | None:
            key = f"{prefix}.native.json"
            await upload_json_object(key, report)
            return key

        async def multi_mux(raw: str, out: str) -> float | None:
            return await rc3_lipsync.plain_mux(
                raw_path=raw,
                out_path=out,
                project_id=project_id,
                lines=mux_only.lines if mux_only else [],
                tmpdir=tmpdir,
                media=media,
                on_tts=book_tts,
            )

        if native_path == native_core.PATH_MULTI:
            native_result = await rc3_native.run_native_multi(
                lines=native_found["lines"],
                tmpdir=tmpdir,
                label=shot_id,
                max_regenerations=settings.lipsync_max_regenerations,
                render_fn=render,
                silent_render_fn=silent_render,
                transcribe_fn=_transcribe,
                media=media,
                mux_fn=multi_mux,
                before_regen=before_regen,
                report_sink=native_report_sink,
            )
        else:
            native_result = await rc3_native.run_native_effects(
                tmpdir=tmpdir,
                label=shot_id,
                render_fn=render,
                silent_render_fn=silent_render,
                transcribe_fn=_transcribe,
                media=media,
                before_regen=before_regen,
                report_sink=native_report_sink,
            )
        await job_queue_service.update_job_status(job.id, JobStatus.UPLOADING)
        if native_result.video_path is None or native_result.raw_video_path is None:
            raise _no_render(native_result)
        raw_key = f"{prefix}.raw.mp4"
        with open(native_result.raw_video_path, "rb") as f:
            await upload_video(f.read(), raw_key)
        with open(native_result.video_path, "rb") as f:
            video = f.read()
        ship_fields = {
            "audioSource": native_result.audio_source,
            "nativeReason": native_result.native_reason,
            "rawVideoKey": raw_key,
            "lipsyncReportKey": native_result.report_key,
        }
        if mux_only:
            ship_fields.update(
                {
                    "lipsyncStatus": "applied" if native_result.native else "fallback",
                    "lipsyncAttempts": native_result.attempts,
                    "lipsyncReason": None if native_result.native else mux_only.reason,
                    "dialogueTiming": native_result.dialogue_timing,
                    "referenceAudio": [
                        {"speaker": r.speaker, "voiceId": r.voice_id, "url": r.url}
                        for r in native_refs
                    ],
                    "lipsyncVoice": [
                        {"speaker": line.speaker, "voiceId": line.voice_id}
                        for line in mux_only.lines
                    ],
                    "voiceList": rc3_voices.VOICE_LIST_VERSION,
                    "lipsyncSpeedup": _speedup_field(native_result.speedup),
                }
            )
    else:
        task = await provider.submit_job(submit, api_key)
        await update_clip({"status": "generating", "seedanceTaskId": task.job_id})
        total_tokens = await _poll(provider, task.job_id, api_key, job.id)
        await book_render(total_tokens)
        renders.append(
            {
                "taskId": task.job_id,
                "tokens": total_tokens,
                "costUsd": get_seedance_token_cost(total_tokens) if total_tokens is not None else None,
            }
        )
        await job_queue_service.update_job_status(job.id, JobStatus.UPLOADING)
        video = await provider.download_video(task.job_id, api_key)
        if mux_only:
            mux_lines = mux_only.lines
        elif isinstance(lipsync, rc3_lipsync.Skipped):
            mux_lines = lipsync.mux_lines()
        else:
            mux_lines = []
        if mux_lines:
            raw_path = os.path.join(tmpdir, "raw.mp4")
            with open(raw_path, "wb") as f:
                f.write(video)
            out_path = os.path.join(tmpdir, "plain.mp4")
            speedup = await rc3_lipsync.plain_mux(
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
            ship_fields = {"lipsyncSpeedup": _speedup_field(speedup)}
            # Who spoke which line (#1030 D7, #1033 R7): a list for every muxed clip, so the
            # clip's voices can be compared with the voices the speakers have now.
            ship_fields["lipsyncVoice"] = [
                {"speaker": line.speaker, "voiceId": line.voice_id} for line in mux_lines
            ]
            ship_fields["voiceList"] = rc3_voices.VOICE_LIST_VERSION
    video_key = f"{prefix}.mp4"
    video_url = await upload_video(video, video_key)

    if await script_changed_since(runs, project_id, run_id, direction_doc):
        raise ClipStopped(SCRIPT_CHANGED, SCRIPT_CHANGED_MESSAGE, chain=False)
    if per_shot_storyboard(storyboard_doc):
        # #1027 S13: a direction shot edit keeps this storyboard current; only this clip's own
        # prompt, sheets and line (and, below, its own frame) can void the render.
        if await clip_inputs_changed(
            runs, project_id, run_id, direction_id, ids[3], plan_id, shot_id, request, line_recorded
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

    if previous.get("audioSource") and "audioSource" not in ship_fields:
        # A redo that no longer uses native audio must not keep the old draw's audio fields.
        ship_fields = {
            "audioSource": None, "nativeReason": None, "referenceAudio": None, **ship_fields
        }

    history = list(previous.get("history") or [])
    if previous.get("videoKey") and previous["videoKey"] != video_key:
        history.append(
            {
                "videoKey": previous["videoKey"],
                "videoUrl": previous.get("videoUrl"),
                "taskId": previous.get("seedanceTaskId"),
                "costUsd": previous.get("costUsd"),
                "drawnAt": previous.get("drawnAt"),
                # #1017 R9: the final cut times captions from the draw it uses, so an
                # older draw keeps its own line data.
                "lipsyncStatus": previous.get("lipsyncStatus"),
                "dialogueTiming": previous.get("dialogueTiming"),
            }
        )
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
    await update_clip(
        {
            "status": "done",
            "videoKey": video_key,
            "videoUrl": video_url,
            # #1017 R3: a new draw clears the page's pick; the latest draw is used again.
            "chosenVideoKey": None,
            "drawnAt": datetime.now(timezone.utc).isoformat(),
            "history": history,
            "totalTokens": final["tokens"],
            "costUsd": None if unknown else final["costUsd"],
            "costUnknown": unknown,
            "latencyMs": int((time.monotonic() - started) * 1000),
            "error": None,
            **ship_fields,
        }
    )
    if scene_text:  # #1037 D8: gated (scene_text is None with the gate off); fail-open
        check_path = os.path.join(tmpdir, "scene_text_check.mp4")
        with open(check_path, "wb") as f:
            f.write(video)
        await update_clip(
            {
                "sceneTextCheck": await rc3_scene_text_check.check_clip(
                    check_path, media, list(scene_text.values()), settings.gemini_api_key or ""
                )
            }
        )
    await job_queue_service.update_job_status(job.id, JobStatus.COMPLETED)
    return {"job_id": job.id, "status": "completed", "video_key": video_key}


def _no_render(result: rc3_native.NativeResult) -> ClipStopped:
    """A native fallback that could not render anything (veto or error): end the clip."""
    if result.stopped == "budget":
        return ClipStopped(BUDGET_REACHED, "The cost cap stopped the extra render", chain=False)
    return ClipStopped("provider_error", f"Native audio produced no clip ({result.stopped})")


def _speedup_field(speedup: float | None) -> float | None:
    """``lipsyncSpeedup`` on the clip doc: the D6 factor when the track was sped up, else None."""
    return round(speedup, 3) if speedup is not None and speedup > 1.0 + 1e-6 else None


async def _transcribe(audio: bytes, filename: str) -> list[dict]:
    from app.services.stt import transcribe_words

    return await transcribe_words(audio, settings.elevenlabs_api_key, filename=filename)
