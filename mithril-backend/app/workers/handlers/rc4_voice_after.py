"""CC-13 (owner decision D-CC-3): the voice of a first-frame voiced clip, planned before the render and queued after it.

``plan`` decides, from reads only (no TTS, no provider call), whether the re-voice (Audio V5, ``_revoice_in``) can lay
this clip's line and with which voice: the same line ``rc3_lipsync.find_line`` picks and the same voice
``rc3_lipsync.choose_voice`` gates (the Voice Bible's, CC-7's record facts when the job carries them). A voice the Voice
Bible does not allow raises ``VoiceNotAllowedError`` before anything is paid, as the native references did. A shot the
re-voice cannot voice (several speakers, layered lines, no key) is still held to the Voice Bible as the native references
would have held it (review M-2): its speakers' voices are gated, and a refused one stops the clip.

``queue`` starts that re-voice once the clip is done, through the same job queue the page's Re-voice button uses.
Fail-open: a re-voice that cannot be queued is recorded on the mark, and the cut still refuses the unvoiced render.
``failed`` marks the mark when the automatic re-voice itself fails (``_revoice_job``).
"""

from __future__ import annotations

import logging
from typing import Any

from app.config import get_settings
from app.core import rc3_native_audio as native_core
from app.core import rc4_first_frame_voice as core
from app.core import rc4_record_voice
from app.services import rc4_record_voice as record_voice_service
from app.workers.handlers import rc3_lipsync

logger = logging.getLogger(__name__)


async def plan(project_id: str, plan_job: dict[str, Any], direction_doc: dict[str, Any], script: dict[str, Any],
               plan_doc: dict[str, Any], spoken: list[dict[str, Any]], *, voice_identity: bool) -> dict[str, Any]:
    """The clip's ``voiceAfter`` mark: ``needed`` with the voice, or ``unavailable`` with why. ``spoken``: the shot's
    lines as the native prompt names them (``rc3_dialogue.shot_lines``), for the speakers an unavailable mark lists."""
    settings = get_settings()
    found, lines = rc3_lipsync.find_line(plan_job, direction_doc, script)
    speakers = [line.get("speaker") for line in spoken]
    if "skip" in found:
        return await _unvoiced(project_id, plan_doc, spoken, core.unavailable(found["skip"], speakers))
    if lines and lines.get("layers"):
        # The re-voice lays its one line over the whole soundtrack, so the other lines would be lost.
        return await _unvoiced(project_id, plan_doc, spoken, core.unavailable(core.LAYERED_LINES, speakers))
    speaker = found["speaker"]
    listed = await rc3_lipsync.listed_voice(project_id, speaker)
    if not listed:
        return core.unavailable(core.NO_VOICE, [speaker])
    gender = await rc3_lipsync.speaker_gender(project_id, speaker)
    ack = {"acknowledged": plan_doc.get("voiceAcknowledged")} if voice_identity else {}
    voice_id, profile = await rc3_lipsync.choose_voice(project_id, speaker, gender, listed, **ack)
    # Review M-1: the re-voice voices nothing without a key or with the key refused earlier in the run (its own
    # ``_prepare_rc4`` tests, in the same order); the mark says so now instead of queueing a re-voice that must fail.
    if not settings.elevenlabs_api_key:
        return core.unavailable(rc3_lipsync.REASON_NO_KEY, [speaker])
    if settings.rc3_provider_readiness_enabled:
        from app.services import provider_readiness

        refused = await provider_readiness.is_refused("elevenlabs")
        if refused:
            why = rc3_lipsync.REASON_QUOTA if refused.get("status") == "quota" else rc3_lipsync.REASON_AUTH_FAILED
            return core.unavailable(why, [speaker])
    return core.needed(speaker, voice_id, profile, rc4_record_voice.trace(speaker))


async def _unvoiced(project_id: str, plan_doc: dict[str, Any], spoken: list[dict[str, Any]],
                    mark: dict[str, Any]) -> dict[str, Any]:
    """Review M-2: a shot the re-voice cannot voice keeps Seedance's voice, but its speakers are gated as the native
    references would have gated them (CC-7, ``rc4_record_voices_enabled``, with a key): a voice the Voice Bible does not
    allow raises ``VoiceNotAllowedError`` here, before the render. Reads only; nothing is voiced."""
    from app.workers.handlers import rc3_native_audio as native

    settings = get_settings()
    groups = native_core.speaker_groups(spoken)
    if groups and settings.elevenlabs_api_key and record_voice_service.enabled(settings):
        kept = dict(list(groups.items())[: native_core.MAX_REFERENCES])
        await native._bible_voices(project_id, kept, plan_doc.get("voiceAcknowledged"))
    return mark


async def queue(job: Any, ids: tuple, plan_id: str, shot_id: str, mark: dict[str, Any], update_clip: Any, *,
                revoice_enabled: bool) -> None:
    """Queue the re-voice of a done clip and store the mark: queued with its job, or why not. The queued mark is written
    before the job is handed to the worker, so a re-voice that finishes first is never overwritten by it."""
    if not revoice_enabled:
        await update_clip({"voiceAfter": core.not_queued(mark, core.REVOICE_OFF)})
        return
    from app.models.job import Rc3ClipJobSubmitRequest
    from app.workers.handlers import (
        rc3_clip_generation as clips,  # the clip handler's own queue seams
    )

    revoice_job = None
    try:
        revoice_job = await clips.get_job_queue_service().create_rc3_clip_job(
            Rc3ClipJobSubmitRequest(
                project_id=ids[0], run_id=ids[1], direction_id=ids[2], storyboard_id=ids[3], plan_id=plan_id,
                shot_id=shot_id, revoice=True, revoice_reason=core.REASON_FIRST_FRAME,
            ),
            job.user_id,
        )
        await update_clip({"voiceAfter": core.queued(mark, revoice_job.id)})
        await clips.enqueue_clip(revoice_job.id)
    except Exception as exc:  # noqa: BLE001 - fail-open: the clip is done; the mark says the voice is still owed
        logger.warning(f"[RC3-CLIP] {job.id}: the re-voice of {shot_id} could not be queued", exc_info=True)
        fields: dict[str, Any] = {"voiceAfter": core.not_queued(mark, core.QUEUE_FAILED, f"{type(exc).__name__}: {exc}")}
        if revoice_job is not None:
            # Review L: the job was made (its clip shows the re-voice queued) but never reached the worker.
            fields["revoice"] = None
        try:
            await update_clip(fields)
        except Exception:  # noqa: BLE001 - the clip is done either way; the cut still refuses its unvoiced render
            logger.warning(f"[RC3-CLIP] {job.id}: the re-voice mark of {shot_id} could not be written", exc_info=True)


async def failed(ids: tuple, plan_id: str, shot_id: str, code: str, message: str) -> dict[str, Any]:
    """The fields that mark a failed automatic re-voice on its clip (``core.failed``), or none: only a clip whose mark
    still waits for its voice on the stored raw render. Fail-open: a clip that cannot be read is left as it is."""
    from app.workers.handlers import (
        rc3_clip_generation as clips,  # the clip handler's own run service seam
    )

    try:
        clip = next((c for c in await clips.get_rc3_run_service().list_clips(*ids, plan_id)
                     if c.get("shotId") == shot_id), None) or {}
    except Exception:  # noqa: BLE001
        logger.warning(f"[RC3-CLIP] the clip of {shot_id} could not be read to mark its failed re-voice", exc_info=True)
        return {}
    mark = clip.get("voiceAfter") or {}
    if mark.get("status") != core.NEEDED or mark.get("videoKey") != clip.get("rawVideoKey"):
        return {}
    return {"voiceAfter": core.failed(mark, code, message)}
