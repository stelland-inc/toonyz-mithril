"""CC-13 (owner decision D-CC-3): the voice of a first-frame voiced clip, planned before the render and queued after it.

``plan`` decides, from reads only (no TTS, no provider call), whether the re-voice (Audio V5, ``_revoice_in``) can lay
this clip's line and with which voice: the same line ``rc3_lipsync.find_line`` picks and the same voice
``rc3_lipsync.choose_voice`` gates (the Voice Bible's, CC-7's record facts when the job carries them). A voice the Voice
Bible does not allow raises ``VoiceNotAllowedError`` before anything is paid, as the native references did. A shot the
re-voice cannot voice (several speakers, layered lines, no key) is still held to the Voice Bible as the native references
would have held it (review M-2): its speakers' voices are gated, and a refused one stops the clip.

``queue`` starts that re-voice once the clip is done, through the same job queue the page's Re-voice button uses.
Fail-open: a re-voice that cannot be queued is recorded on the mark, and the cut still refuses the unvoiced render.
``failed`` marks the mark when the automatic re-voice itself fails (``_revoice_job``); the clip then stays held from the
cut (owner, 2026-12-15, Q4). ``lay_bed`` puts Seedance's own track back under the new voice, ducked while a voice speaks
(owner, Q2).
"""

from __future__ import annotations

import logging
import os
from typing import Any

from app.config import get_settings
from app.core import dialogue_mux, rc3_dialogue, rc4_own_voice, rc4_record_voice
from app.core import rc3_native_audio as native_core
from app.core import rc4_first_frame_voice as core
from app.services import rc4_record_voice as record_voice_service
from app.workers.handlers import rc3_lipsync

logger = logging.getLogger(__name__)


def lays_layers() -> bool:
    """rc4_revoice_layers_enabled: the voice step also lays the lines no visible mouth says. It lays them with Audio V6's
    layering, so it needs the dialogue director."""
    settings = get_settings()
    return bool(settings.rc4_revoice_layers_enabled and settings.rc3_dialogue_director_enabled)


def layers_of(prepared: Any) -> list[dict[str, Any]]:
    """The lines to lay beside the prepared one, or in place of it; none with the switch off."""
    if not lays_layers():
        return []
    if isinstance(prepared, rc3_lipsync.Prepared):
        return list(prepared.extras or [])
    if isinstance(prepared, rc3_lipsync.Skipped) and prepared.reason == rc3_dialogue.LAYERED:
        return list(prepared.layers or [])
    return []


def _layable(lines: dict[str, Any]) -> bool:
    """Whether the voice step can lay every line besides the lip-synced one: each has a known speaker, and none is said
    by a mouth in the picture (that mouth would move on its own timing)."""
    return all(i in lines["main"] or (line["voiceable"] and rc3_dialogue.line_source(line) != rc3_dialogue.MOUTH)
               for i, line in enumerate(lines["lines"]))


async def plan(project_id: str, plan_job: dict[str, Any], direction_doc: dict[str, Any], script: dict[str, Any],
               plan_doc: dict[str, Any], spoken: list[dict[str, Any]], *, voice_identity: bool) -> dict[str, Any]:
    """The clip's ``voiceAfter`` mark: ``needed`` with the voice, or ``unavailable`` with why. ``spoken``: the shot's
    lines as the native prompt names them (``rc3_dialogue.shot_lines``), for the speakers an unavailable mark lists."""
    settings = get_settings()
    found, lines = rc3_lipsync.find_line(plan_job, direction_doc, script)
    speakers = [line.get("speaker") for line in spoken]
    from app.core import rc4_mouth_voice

    # Owner review 2026-12-20: every mouth in the picture is voiced, chained into one warped line (``chain_mouths``).
    chain = bool(rc4_mouth_voice.enabled(settings) and lines and rc4_mouth_voice.chained(lines["lines"]))
    if lays_layers() and lines and not _layable(lines) and not chain:
        return await _unvoiced(project_id, plan_doc, spoken, core.unavailable(core.LAYERED_LINES, speakers))
    if (lays_layers() or chain) and lines and lines["layers"]:
        voiced = dict.fromkeys(line["speaker"] for line in lines["lines"])
        marks = [await _speaker_mark(project_id, speaker, plan_doc, voice_identity) for speaker in voiced]
        missing = next((m for m in marks if m["status"] == core.UNAVAILABLE), None)
        if missing:
            return await _unvoiced(project_id, plan_doc, spoken, missing)
        mark = {**marks[0], "voices": [{"speaker": m["speaker"], **m["voice"]} for m in marks]}
        return await _with_service(mark, settings)
    if "skip" in found:
        return await _unvoiced(project_id, plan_doc, spoken, core.unavailable(found["skip"], speakers))
    if lines and lines.get("layers"):
        # The re-voice lays its one line over the whole soundtrack, so the other lines would be lost.
        return await _unvoiced(project_id, plan_doc, spoken, core.unavailable(core.LAYERED_LINES, speakers))
    mark = await _speaker_mark(project_id, found["speaker"], plan_doc, voice_identity)
    return mark if mark["status"] == core.UNAVAILABLE else await _with_service(mark, settings)


async def _speaker_mark(project_id: str, speaker: str, plan_doc: dict[str, Any], voice_identity: bool) -> dict[str, Any]:
    """``needed`` with the speaker's voice, gated as the re-voice gates it; ``unavailable`` when none is listed."""
    listed = await rc3_lipsync.listed_voice(project_id, speaker)
    if not listed:
        return core.unavailable(core.NO_VOICE, [speaker])
    gender = await rc3_lipsync.speaker_gender(project_id, speaker)
    ack = {"acknowledged": plan_doc.get("voiceAcknowledged")} if voice_identity else {}
    voice_id, profile = await rc3_lipsync.choose_voice(project_id, speaker, gender, listed, **ack)
    return core.needed(speaker, voice_id, profile, rc4_record_voice.trace(speaker))


async def _with_service(mark: dict[str, Any], settings: Any) -> dict[str, Any]:
    """The mark, held at once when the voice service cannot voice a line now."""
    # Review M-1: the re-voice voices nothing without a key or with the key refused earlier in the run (its own
    # ``_prepare_rc4`` tests, in the same order), so none is queued to fail. The voice is owed all the same: the clip is
    # held from the cut (owner Q4, review M-2) until a re-voice works once the service is back.
    if not settings.elevenlabs_api_key:
        return core.held_at_plan(mark, rc3_lipsync.REASON_NO_KEY)
    if settings.rc3_provider_readiness_enabled:
        from app.services import provider_readiness

        refused = await provider_readiness.is_refused("elevenlabs")
        if refused:
            why = rc3_lipsync.REASON_QUOTA if refused.get("status") == "quota" else rc3_lipsync.REASON_AUTH_FAILED
            return core.held_at_plan(mark, why)
    return mark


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


async def failed(ids: tuple, plan_id: str, shot_id: str, code: str, message: str, job_id: str) -> dict[str, Any]:
    """The fields that mark a failed automatic re-voice on its clip (``core.failed``), or none: only a clip whose mark
    still waits for its voice on the stored raw render, from this very re-voice (review L-1: a re-voice queued for an
    older draw does not hold a newer one). Fail-open: a clip that cannot be read is left as it is."""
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
    if (mark.get("status") != core.NEEDED or mark.get("videoKey") != clip.get("rawVideoKey")
            or mark.get("jobId") != job_id):
        return {}
    return {"voiceAfter": core.failed(mark, code, message)}


def _own_timing(previous: dict[str, Any], raw_key: str) -> list[dict[str, Any]] | None:
    """When Seedance's own voice speaks in the render ``raw_key``: the timing of the draw that shipped it (the current
    one, or its history entry once it has been re-voiced)."""
    if previous.get("videoKey") == raw_key:
        return previous.get("dialogueTiming")
    return next((h.get("dialogueTiming") for h in reversed(previous.get("history") or [])
                 if h.get("videoKey") == raw_key), None)


async def lay_bed(previous: dict[str, Any], raw_key: str, raw_path: str, voiced_path: str, tmpdir: str, media: Any,
                  timing: list[dict[str, Any]] | None) -> tuple[str, dict[str, Any]]:
    """Owner Q2: the re-voiced clip with the render's own track under the new voice, ducked while either voice speaks
    (``timing``: the new voice's; the render's own from its draw) and restored between lines. Returns the path to ship
    and the clip's mark with its ``bed``. Never raises: a render with no soundtrack, or a mix that fails, ships the
    voiced clip as it is (the voice alone), and the mark says so."""
    mark = previous.get("voiceAfter") or {}
    try:
        own_track = await media.audio_stream(raw_path)
        if own_track is None:
            return voiced_path, core.bed(mark, core.BED_NONE, error="the render has no soundtrack")
        duration = float(previous.get("durationSec") or 0.0) or await media.video_duration(raw_path)
        gain = core.DUCK_GAIN
        # Owner review 2026-12-20 ("suara double"): where the render's own track holds a voice, word times or not.
        voiced = await _own_voice(raw_path, tmpdir, media) if get_settings().rc4_own_voice_duck_enabled else []
        if mark.get("ownSpeech") == [] and timing:
            # The render was asked for no speech and made none: its track is room sound only, so it steps back a little
            # (unless a voice was found in it after all: then it is turned down in full).
            windows = core.duck_windows(timing, duration=duration)
            gain = core.DUCK_GAIN if voiced else core.QUIET_GAIN
        else:
            windows = core.bed_windows(timing, mark.get("ownSpeech") or _own_timing(previous, raw_key), duration)
        if get_settings().rc4_own_voice_duck_enabled and windows:
            windows = rc4_own_voice.merge([*rc4_own_voice.padded(windows, duration), *voiced])
        if not windows:  # review M-1: never a bed at full level under the voice
            return voiced_path, core.bed(mark, core.BED_NONE, error="the render's length is unknown")
        voice = await media.audio_stream(voiced_path) or {}
        out = os.path.join(tmpdir, "voiced_bed.mp4")
        await media.run_ffmpeg(dialogue_mux.build_bed_args(
            voiced_path, raw_path, out, core.duck_expression(windows, gain),
            voice_channels=voice.get("channels"), bed_channels=own_track.get("channels")), "rc3 bed")
        return out, core.bed(mark, core.BED_DUCKED, windows, gain=gain)
    except Exception as exc:  # noqa: BLE001 - the voice is laid; the bed is a refinement
        logger.warning("[RC3-CLIP] the render's own track could not be laid under the new voice", exc_info=True)
        return voiced_path, core.bed(mark, core.BED_NONE, error=f"{type(exc).__name__}: {exc}")


async def _own_voice(raw_path: str, tmpdir: str, media: Any) -> list[tuple[float, float]]:
    """Where the render's own track holds a voice (``rc4_own_voice.voiced_spans``); ``[]`` when it cannot be read."""
    pcm = os.path.join(tmpdir, "own_voice.pcm")
    try:
        await media.run_ffmpeg(rc4_own_voice.pcm_args(raw_path, pcm), "rc4 own voice")
        with open(pcm, "rb") as f:
            return rc4_own_voice.voiced_spans(rc4_own_voice.samples_of(f.read()))
    except Exception:  # noqa: BLE001 - the padded windows still apply
        logger.warning("[RC3-CLIP] the render's own voice could not be found in its track", exc_info=True)
        return []


async def chain_mouths(prepared: Any, lines: dict[str, Any] | None, project_id: str, direction_doc: dict[str, Any],
                       plan_job: dict[str, Any], tmpdir: str, media: Any, *, on_tts: Any = None, on_stt: Any = None,
                       acknowledged: dict[str, Any] | None = None, plan_doc: dict[str, Any] | None = None) -> Any:
    """Owner review 2026-12-20 (``rc4_mouth_voice``): a shot whose lines are all said by mouths in the picture, by two
    speakers or more, gets one line chained from every speaker's approved take, in order, for the warp to lay on the
    mouths. ``(chained prepared, [{speaker, voiceId}])``, or ``None`` (nothing changed) when the switch is off, the shot
    is not such a shot, or a take has no word times. A take that cannot be voiced raises, as the laid lines' voicing does.
    """
    import dataclasses

    from app.core import rc4_mouth_voice
    from app.workers.handlers.lipsync_dialogue import LineAudio

    if not rc4_mouth_voice.enabled(get_settings()) or not isinstance(prepared, rc3_lipsync.Prepared) or not lines:
        return None
    every = lines["lines"]
    if not rc4_mouth_voice.chained(every) or not prepared.line.words or set(lines["main"]) != set(range(len(lines["main"]))):
        return None
    rest = every[len(lines["main"]):]
    voiced = [await rc3_lipsync.voice_layer(project_id, line, direction_doc, plan_job, on_tts=on_tts, on_stt=on_stt,
                                            acknowledged=acknowledged, **({"plan_doc": plan_doc} if plan_doc else {}))
              for line in rest]
    if any(not v.get("words") for v in voiced):
        return None
    paths: list[str] = []
    takes: list[tuple[float, list[dict]]] = []
    for i, (audio, words) in enumerate([(prepared.line.audio, prepared.line.words),
                                        *((v["audio"], v["words"]) for v in voiced)]):
        path = os.path.join(tmpdir, f"chain_take_{i}.mp3")
        with open(path, "wb") as f:
            f.write(audio)
        paths.append(path)
        takes.append((await media.video_duration(path), words))
    offsets, words = rc4_mouth_voice.chain(takes)
    out = os.path.join(tmpdir, "chain_line.wav")
    await media.run_ffmpeg(rc4_mouth_voice.chain_args(paths, offsets, out), "rc4 chain mouths")
    with open(out, "rb") as f:
        audio = f.read()
    beats = [*prepared.beats, *({"id": line["lineId"], "text": line["text"]} for line in rest)]
    voices = [{"speaker": prepared.speaker, "voiceId": prepared.voice_id},
              *({"speaker": line["speaker"], "voiceId": v["voiceId"],
                 **({"directed": v["directed"]} if v.get("directed") else {})} for line, v in zip(rest, voiced, strict=True))]
    chained = dataclasses.replace(prepared, text=" ".join(b["text"] for b in beats), beats=beats,
                                  line=LineAudio(audio=audio, words=words), extras=[])
    return chained, voices
