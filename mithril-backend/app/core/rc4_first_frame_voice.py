"""CC-13 (character consistency audit 2026-12-11, G-14; owner decision D-CC-3 of 2026-12-14): the approved keyframe is
every clip's real first frame, voiced clips included, and the line's approved voice comes afterwards.

Seedance's first-frame mode cannot carry reference images or audio (``providers/seedance.py``). Before CC-13 the clip
asked ``rc3_video.frame_mode`` with the lip-sync take only, which native audio never makes, so a voiced shot in
first-frame mode was sent its keyframe as first frame *and* its voice references, and the provider refused it
(``ValueError``). Two rules replace that:

- ``reference_audio_planned``: what ``frame_mode`` is told. Without CC-13 it is whether the native path will send
  voice references (the same early test ``rc3_native_audio.prepare_references`` makes), so a voiced shot falls back to
  the reference mode with its references. With CC-13 it is False: the shot stays in first-frame mode and no reference
  audio is made or sent.
- the clip's ``voiceAfter`` mark: a first-frame voiced clip is shipped with Seedance's own voice and marked; a re-voice
  (Audio V5) replaces that render's whole soundtrack with the line in its approved voice (Seedance's effects and
  ambience are not kept: the re-voice muxes the render's picture with the new line), and ``cut_refusal`` keeps the
  unvoiced render out of the final cut until then. A shot the re-voice cannot voice is marked ``unavailable`` with the
  reason, and a re-voice that failed is marked ``failed``; either keeps Seedance's voice, which the mark records, never
  silently.

Pure: no reads, no clock.
"""

from __future__ import annotations

from typing import Any

NEEDED = "needed"
UNAVAILABLE = "unavailable"
DONE = "done"
FAILED = "failed"
VIA_REVOICE = "revoice"
REASON_FIRST_FRAME = "first_frame"
# Why the re-voice cannot lay the line (besides ``find_line``'s own skip reasons): it lays one speaker's line only.
LAYERED_LINES = "layered_lines"
NO_VOICE = "no_voice"
# A shot that opens on the previous clip's last frame (Batch 5's chain), not on its keyframe.
CHAINED = "chain"
# Why a needed re-voice was not queued automatically.
REVOICE_OFF = "revoice_off"
QUEUE_FAILED = "queue_failed"
# The cut's error code for a render that still waits for its voice.
CUT_PENDING = "voice_after_pending"


def enabled(settings: Any) -> bool:
    """CC-13 acts only inside first-frame mode, and only where the re-voice that lays the voice afterwards can run
    (review M-1): without it a voiced shot keeps the reference mode and its voice references."""
    return bool(settings.rc3_first_frame_mode_enabled and settings.rc4_first_frame_voiced_enabled
                and settings.rc3_revoice_enabled)


def reference_audio_planned(lines: list[dict[str, Any]], api_key: str | None, *, voice_after: bool) -> bool:
    """Whether the clip will send voice references, decided before any is made (``frame_mode``'s third argument).

    ``prepare_references`` makes one only for a line with a known speaker and only with an ElevenLabs key; otherwise
    Seedance picks the voices and nothing is sent. With CC-13 (``voice_after``) none is ever planned in first-frame mode.
    """
    if voice_after:
        return False
    return bool(api_key) and any(line.get("speaker") for line in lines)


def needed(speaker: str, voice_id: str | None, profile: dict[str, Any] | None,
           record: dict[str, Any] | None) -> dict[str, Any]:
    """The mark of a clip whose one speaker's line the re-voice will lay, with the voice chosen as the re-voice chooses
    it (the Voice Bible's, gated; CC-7's record when the job carries it)."""
    voice: dict[str, Any] = {"voiceId": voice_id}
    if profile:
        voice["profile"] = profile
    if record:
        voice["record"] = record
    return {"status": NEEDED, "via": VIA_REVOICE, "reason": REASON_FIRST_FRAME, "speaker": speaker, "voice": voice}


def unavailable(why: str, speakers: list[str | None]) -> dict[str, Any]:
    """The mark of a clip whose lines the re-voice cannot lay: it keeps Seedance's own voice."""
    return {"status": UNAVAILABLE, "via": None, "reason": REASON_FIRST_FRAME, "why": why,
            "speakers": sorted({s for s in speakers if s})}


def shipped(mark: dict[str, Any], video_key: str, keyframe_key: str | None,
            chained_from: str | None = None) -> dict[str, Any]:
    """The mark as the clip stores it: the unvoiced render and the approved keyframe it opens on; a chained shot opens
    on the previous clip's last frame instead (``chainedFrom``), so it names no keyframe."""
    if chained_from:
        return {**mark, "videoKey": video_key, "keyframeKey": None, "chainedFrom": chained_from}
    return {**mark, "videoKey": video_key, "keyframeKey": keyframe_key}


def queued(mark: dict[str, Any], job_id: str) -> dict[str, Any]:
    return {**mark, "queued": True, "jobId": job_id}


def not_queued(mark: dict[str, Any], why: str, error: str | None = None) -> dict[str, Any]:
    out = {**mark, "queued": False, "queueWhy": why}
    if error:
        out["queueError"] = error[:300]
    return out


def revoiced(mark: dict[str, Any], video_key: str) -> dict[str, Any]:
    """After the re-voice: the voiced render. The unvoiced one stays named in ``videoKey``."""
    return {**mark, "status": DONE, "voicedKey": video_key}


def failed(mark: dict[str, Any], code: str, message: str) -> dict[str, Any]:
    """The automatic re-voice failed: the render keeps Seedance's voice and is no longer held from the cut (a re-voice
    that keeps failing must not block the episode); the mark says why, and a later re-voice still voices it."""
    return {**mark, "status": FAILED, "error": {"code": code, "message": message[:300]}}


def waiting(clip: dict[str, Any] | None, video_key: str | None) -> bool:
    """``video_key`` is a clip's unvoiced first-frame render that could be voiced: it must not ship. The current mark
    names its render while its voice is ``needed`` (or ``done``: the voiced copy ships instead); an older one in history
    carries ``voicePending``. A render
    the re-voice cannot voice (``unavailable``) or failed to voice (``failed``) is not held: it ships with Seedance's
    voice, as its mark says."""
    if not video_key:
        return False
    clip = clip or {}
    mark = clip.get("voiceAfter") or {}
    if mark.get("videoKey") == video_key and mark.get("status") in (NEEDED, DONE):
        return True
    return any(h.get("videoKey") == video_key and h.get("voicePending") for h in clip.get("history") or [])


def cut_refusal(requested: list[dict[str, Any]], clips_by_shot: dict[str, dict[str, Any]]) -> str | None:
    """The cut's refusal when a requested video is a render still waiting for its voice, else None."""
    shots = [item["shot_id"] for item in requested
             if waiting(clips_by_shot.get(item["shot_id"]), item.get("video_key"))]
    if not shots:
        return None
    return (f"{CUT_PENDING}: the clip of {', '.join(shots)} opens on its keyframe and its line has not been voiced yet "
            "(re-voice it, or wait for the queued re-voice); the cut was not made")
