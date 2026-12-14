"""CC-13 (owner decision D-CC-3): the voice of a first-frame voiced clip, planned before the render and queued after it.

``plan`` decides, from reads only (no TTS, no provider call), whether the re-voice (Audio V5, ``_revoice_in``) can lay
this clip's line and with which voice: the same line ``rc3_lipsync.find_line`` picks and the same voice
``rc3_lipsync.choose_voice`` gates (the Voice Bible's, CC-7's record facts when the job carries them). A voice the Voice
Bible does not allow raises ``VoiceNotAllowedError`` before anything is paid, as the native references did.

``queue`` starts that re-voice once the clip is done, through the same job queue the page's Re-voice button uses.
Fail-open: a re-voice that cannot be queued is recorded on the mark, and the cut still refuses the unvoiced render.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core import rc4_first_frame_voice as core
from app.core import rc4_record_voice
from app.workers.handlers import rc3_lipsync

logger = logging.getLogger(__name__)


async def plan(project_id: str, plan_job: dict[str, Any], direction_doc: dict[str, Any], script: dict[str, Any],
               plan_doc: dict[str, Any], spoken: list[dict[str, Any]], *, voice_identity: bool) -> dict[str, Any]:
    """The clip's ``voiceAfter`` mark: ``needed`` with the voice, or ``unavailable`` with why. ``spoken``: the shot's
    lines as the native prompt names them (``rc3_dialogue.shot_lines``), for the speakers an unavailable mark lists."""
    found, lines = rc3_lipsync.find_line(plan_job, direction_doc, script)
    speakers = [line.get("speaker") for line in spoken]
    if "skip" in found:
        return core.unavailable(found["skip"], speakers)
    if lines and lines.get("layers"):
        # The re-voice lays its one line over the whole soundtrack, so the other lines would be lost.
        return core.unavailable(core.LAYERED_LINES, speakers)
    speaker = found["speaker"]
    listed = await rc3_lipsync.listed_voice(project_id, speaker)
    if not listed:
        return core.unavailable(core.NO_VOICE, [speaker])
    gender = await rc3_lipsync.speaker_gender(project_id, speaker)
    ack = {"acknowledged": plan_doc.get("voiceAcknowledged")} if voice_identity else {}
    voice_id, profile = await rc3_lipsync.choose_voice(project_id, speaker, gender, listed, **ack)
    return core.needed(speaker, voice_id, profile, rc4_record_voice.trace(speaker))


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
        await update_clip({"voiceAfter": core.not_queued(mark, core.QUEUE_FAILED, f"{type(exc).__name__}: {exc}")})
