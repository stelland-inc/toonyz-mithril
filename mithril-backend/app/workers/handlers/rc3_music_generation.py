"""RC3 music track handler (#1044 D2-D6).

Orchestration only; the pure logic is ``app/core/rc3_music.py``. One job makes one track for one
video plan: the run's scene purposes go to a flash call that writes an English music prompt
(``rc3_music_brief``), ElevenLabs Music composes an instrumental mp3 as long as the timeline, the
file is stored at ``projects/{projectId}/rc3/{runId}/music/{jobId}.mp3`` and the track doc
``.../videoPlans/{planId}/musicTracks/{jobId}`` is completed.

Cost (D5, #1014): the Gemini call is booked from its usage as soon as it returns (the provider
billed it whether or not the brief is usable); the track is booked only after it is stored, so a
failed composition books nothing for the track. Booking is fail-open.
"""

import logging
import time
from typing import Any

from app.config import get_settings
from app.core import rc3_music, rc3_visual_qa, rc4_music_sections, rc4_story_music
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.prompts.rc3_music import ACTIVE_RC3_MUSIC_BRIEF_PROMPT as BRIEF_PROMPT
from app.prompts.rc3_music import RESPONSE_SCHEMA
from app.providers.llm import get_llm_provider
from app.services import cost_ledger, elevenlabs_music, s3
from app.services.firestore import get_job_queue_service, get_rc3_run_service
from app.workers.handlers.rc3_calls import book_rc3_cost, ledger_scope

logger = logging.getLogger(__name__)


class MusicFailedError(Exception):
    """A track that cannot be made; ``code`` is the job's error code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class MusicCancelledError(Exception):
    pass


# --- Seams the tests replace ----------------------------------------------------------


async def _write_brief(purposes: list[str], length_sec: int, api_key: str, timed: bool = False) -> tuple[Any, Any]:
    """The Gemini call: ``(parsed reply, Usage)``. Raises on any provider error."""
    return await get_llm_provider("gemini").generate_structured(
        BRIEF_PROMPT.model,
        BRIEF_PROMPT.render(purposes=purposes, length_sec=length_sec, **({"timed": True} if timed else {})),
        RESPONSE_SCHEMA,
        api_key=api_key,
        temperature=0.7,
        thinking_budget=0,
        meta={"stage": BRIEF_PROMPT.id, "prompt_version": BRIEF_PROMPT.version},
    )


async def _compose(prompt: str, length_sec: int, api_key: str, **plan: Any) -> bytes:
    return await elevenlabs_music.compose(prompt, length_sec, api_key, **plan)


async def _from_the_story(runs: Any, ids: tuple, run: dict[str, Any], shots: list[dict[str, Any]] | None,
                          length_sec: int, plan_id: str = "") -> tuple[dict[str, Any], str, list[str]] | None:
    """Step 6 story audit, part 3: ``(composition plan, its line, its moods)`` of one track over the whole timeline, from
    the approved Direction; None when the page sent no timeline or the Direction has no tensions (the brief is asked)."""
    # Owner review 2026-12-21 (rc4_music_per_clip_enabled): one part per clip, read with the per-clip words.
    per_clip = {"clip": True} if get_settings().rc4_music_per_clip_enabled else {}
    ids_in_order, seconds, at = [], [], 0.0
    for shot in shots or []:  # a timeline longer than the longest track is scored as far as the track goes
        if at < length_sec:
            ids_in_order.append(shot["shot_id"])
            seconds.append(min(shot["sec"], length_sec - at))
            at += shot["sec"]
    if not seconds:
        return None
    if get_settings().rc4_music_sections_enabled:
        # Owner, 2026-12-31: sections of the story, and the silences it asks for at the lines they lie between.
        clips = {c["shotId"]: c for c in await runs.list_clips(*ids, plan_id)}
        told = rc4_music_sections.score(
            await runs.get_direction(*ids[:3]), run.get("script"), run.get("sceneTimelineOverrides"), ids_in_order, seconds,
            [rc4_music_sections.line_times((clips.get(shot_id) or {}).get("dialogueTiming")) for shot_id in ids_in_order],
            project_id=ids[0], heard=[{"moments": list(rc3_visual_qa.event_times((clips.get(shot_id) or {}).get("visualQa")).values())}
                                      for shot_id in ids_in_order])
        if told is None:
            return None
        if not told["pieces"]:
            raise MusicFailedError("invalid_request", "The approved Direction asks for silence in the whole cut, so there is no music to make")
        parts = told["pieces"][0]["parts"]
        return (rc4_music_sections.composition(told["pieces"][0], told["identity"], length_sec), rc4_music_sections.line(parts),
                list(dict.fromkeys(mood for part in parts for mood in part["moods"]))[:rc3_music.MAX_MOODS])
    found = rc4_story_music.pieces(
        await runs.get_direction(*ids[:3]), run.get("script"), run.get("sceneTimelineOverrides"),
        ids_in_order, seconds, whole=True, **per_clip)
    if not found:
        return None
    parts = found[0]["parts"]
    return (rc4_story_music.composition(found[0], length_sec, **per_clip), rc4_story_music.line(parts),
            list(dict.fromkeys(mood for part in parts for mood in part["moods"]))[:rc3_music.MAX_MOODS])


async def _brief(job: Any, purposes: list[str], length_sec: int, api_key: str,
                 timed: dict[str, Any]) -> tuple[str, list[str]]:
    """The music prompt and its moods, written by one Gemini call, which is booked."""
    try:
        reply, usage = await _write_brief(purposes, length_sec, api_key, **timed)
    except Exception as exc:  # noqa: BLE001
        raise MusicFailedError("provider_error", f"Music brief failed: {type(exc).__name__}: {exc}") from exc
    # 12-17 (cost ledger): one record with the brief's model and usage, booked as "gemini_text" as before.
    brief = cost_ledger.text_record(cost_ledger.CostContext.from_job(job, task="rc3_music_brief"),
                                    provider="gemini", model=BRIEF_PROMPT.model, usage=usage, source="rc3_music")
    with ledger_scope(brief):
        await book_rc3_cost(job, "gemini_text", brief.cost_usd)
    try:
        prompt, moods = rc3_music.parse_brief(reply if isinstance(reply, str) else _as_json(reply))
    except rc3_music.BriefError as exc:
        raise MusicFailedError("provider_error", str(exc)) from exc
    return prompt, moods


# --- The job --------------------------------------------------------------------------


async def process_rc3_music(job_id: str) -> dict:
    """Make one music track for one plan and store it."""
    job_queue_service = get_job_queue_service()
    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[RC3-MUSIC] Job {job_id} not found in Firestore")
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
    settings = get_settings()
    started = time.monotonic()

    async def update_track(fields: dict[str, Any]) -> None:
        await runs.update_music_track(*ids, plan_id, job_id, fields)

    async def check_cancelled() -> None:
        current = await job_queue_service.get_job(job_id)
        if current and current.cancellation_requested:
            raise MusicCancelledError()

    state = JobStateMachine(job.id, job.status)
    try:
        state.transition_to(JobStatus.PREPARING)
        await job_queue_service.update_job_status(job.id, JobStatus.PREPARING)
        await update_track({"status": "running"})

        if not settings.gemini_api_key:
            raise MusicFailedError("invalid_request", "No Gemini API key configured")
        if not settings.elevenlabs_api_key:
            raise MusicFailedError("invalid_request", "ElevenLabs key missing")

        run = await runs.get_run(ids[0], ids[1]) if ids[1] else None
        purposes = rc3_music.scene_purposes((run or {}).get("script"))
        if not purposes:
            raise MusicFailedError("invalid_request", "The run has no script scenes to score")
        length_sec = rc3_music.round_length_sec(job.rc3_music_length_sec)

        timed: dict[str, Any] = {}
        if settings.rc4_music_scene_times_enabled:
            purposes, timed = rc3_music.timed_purposes(run["script"], length_sec), {"timed": True}

        await check_cancelled()
        state.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job.id, JobStatus.GENERATING)

        told = (await _from_the_story(runs, ids, run, job.rc3_music_shots, length_sec, plan_id)
                if settings.rc4_story_music_enabled else None)
        composed: dict[str, Any] = {}
        if told is None:
            prompt, moods = await _brief(job, purposes, length_sec, settings.gemini_api_key, timed)
        else:
            plan, prompt, moods = told
            composed = {"composition_plan": plan}
        await update_track(
            {"prompt": prompt, "mood": moods, "model": rc3_music.MUSIC_MODEL_ID, "lengthSec": length_sec}
        )

        await check_cancelled()
        try:
            audio = await _compose(prompt, length_sec, settings.elevenlabs_api_key, **composed)
        except Exception as exc:  # noqa: BLE001
            raise MusicFailedError("provider_error", f"Music generation failed: {exc}") from exc

        await check_cancelled()
        state.transition_to(JobStatus.UPLOADING)
        await job_queue_service.update_job_status(job.id, JobStatus.UPLOADING)
        key = f"projects/{job.project_id}/rc3/{ids[1]}/music/{job.id}.mp3"
        url = await s3.upload_binary_object(key, audio, content_type="audio/mpeg")

        made_sec = rc4_story_music.length_sec(composed["composition_plan"]) if composed else length_sec
        cost = rc3_music.music_cost_usd(made_sec, settings.elevenlabs_music_cost_per_min)
        with ledger_scope(cost_ledger.job_record(
                job, provider="elevenlabs", model=rc3_music.MUSIC_MODEL_ID, task="music", cost_usd=cost,
                estimated=True, seconds=made_sec, source="rc3_music")):
            await book_rc3_cost(job, "elevenlabs_music", cost)
        latency_ms = int((time.monotonic() - started) * 1000)
        await update_track(
            {
                "status": "completed",
                "audioKey": key,
                "audioUrl": url,
                "lengthSec": length_sec,
                "costUsd": cost,
                "latencyMs": latency_ms,
                "error": None,
            }
        )
        await job_queue_service.update_job_status(job.id, JobStatus.COMPLETED, progress=1.0)
        logger.info(f"[RC3-MUSIC] {job.id} done: {length_sec}s, latencyMs={latency_ms}")
        return {"job_id": job.id, "status": "completed", "audio_key": key}
    except MusicCancelledError:
        await update_track({"status": "cancelled", "error": None})
        await job_queue_service.update_job_status(job.id, JobStatus.CANCELLED)
        return {"job_id": job.id, "status": "cancelled"}
    except MusicFailedError as exc:
        return await _fail(job_queue_service, update_track, job.id, exc.code, str(exc))
    except Exception as exc:  # noqa: BLE001 - every failure must reach the track doc
        logger.exception(f"[RC3-MUSIC] {job.id} failed")
        return await _fail(
            job_queue_service, update_track, job.id, "internal_error", f"{type(exc).__name__}: {exc}"
        )


def _as_json(reply: Any) -> str:
    import json

    return json.dumps(reply)


async def _fail(service: Any, update_track: Any, job_id: str, code: str, message: str) -> dict:
    await update_track({"status": "failed", "error": {"code": code, "message": message}})
    await service.fail_job(job_id, code, message, retryable=False)
    return {"job_id": job_id, "status": "failed", "error": message}
