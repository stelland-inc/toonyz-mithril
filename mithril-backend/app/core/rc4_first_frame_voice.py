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
  (Audio V5) lays the line in its approved voice, and ``cut_refusal`` keeps the unvoiced render out of the final cut
  until then. A shot the re-voice cannot voice is marked ``unavailable`` with the reason; it keeps Seedance's voice and
  is shown as needing a listen (owner, 2026-12-15, Q1); the cut refuses it until the project's owner (or an admin)
  listened and marked its voice checked (``check_voice``, owner 2026-12-16; never set by the backend itself). A re-voice that failed is marked ``failed`` and the clip stays
  held from the cut until a re-voice succeeds or the clip is drawn again (owner, Q4).

The bed (owner, 2026-12-15, Q2): the re-voice keeps Seedance's own track under the new voice, ducked while either
voice speaks and restored between lines (``duck_windows``, ``duck_expression``); the voice's own timing is unchanged.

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
# The cut's error code for a render that still waits for its voice, whose re-voice failed (held), or that needs a listen
# nobody has checked yet.
CUT_PENDING = "voice_after_pending"
# The bed under the new voice (owner Q2): Seedance's own track, at DUCK_GAIN while a voice speaks (about -26 dB: its own,
# unapproved voice is in that track too), back at full level DUCK_FADE_SEC after it stops, ramping over DUCK_FADE_SEC.
DUCK_GAIN = 0.05
DUCK_FADE_SEC = 0.15
# Under the new voice when the render's track has no voice of its own (about -10 dB).
QUIET_GAIN = 0.3
BED_DUCKED = "ducked"
BED_NONE = "none"
# Owner 2026-12-16: the clip field that records who listened to a "needs a listen" render and when (``check_voice``).
CHECKED = "voiceChecked"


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


def held_at_plan(mark: dict[str, Any], why: str) -> dict[str, Any]:
    """Review M-2: the voice service cannot voice the line now (no key, quota, refused key): the clip is rendered and
    held from the cut (owner Q4) at once, with no re-voice queued to fail; the clip's Re-voice voices it once the
    service is back."""
    return failed(mark, why, "The voice service could not be used for this line, so the clip is held until it is "
                  "re-voiced")


def failed(mark: dict[str, Any], code: str, message: str) -> dict[str, Any]:
    """The automatic re-voice failed: the render keeps Seedance's voice, so it stays held from the cut (owner, Q4); the
    mark says why, and a later re-voice (the clip's Re-voice button) still voices it."""
    return {**mark, "status": FAILED, "error": {"code": code, "message": message[:300]}}


def waiting(clip: dict[str, Any] | None, video_key: str | None) -> bool:
    """``video_key`` is a clip's unvoiced first-frame render that could be voiced: it must not ship. The current mark
    names its render while its voice is ``needed``, ``failed`` (held, owner Q4) or ``done`` (the voiced copy ships
    instead); an older one in history carries ``voicePending``. A render the re-voice cannot voice (``unavailable``) is
    not held: it ships with Seedance's voice and is shown as needing a listen (``needs_listen``)."""
    if not video_key:
        return False
    clip = clip or {}
    mark = clip.get("voiceAfter") or {}
    if mark.get("videoKey") == video_key and mark.get("status") in (NEEDED, FAILED, DONE):
        return True
    return any(h.get("videoKey") == video_key and h.get("voicePending") for h in clip.get("history") or [])


def held_render(clip: dict[str, Any] | None, video_key: str | None) -> bool:
    """``video_key`` is a render of the clip held after a failed re-voice: the current one, or an older draw whose
    history entry says so (``voiceHeld``)."""
    if not video_key:
        return False
    if held(clip) and (clip or {}).get("videoKey") == video_key:
        return True
    return any(h.get("videoKey") == video_key and h.get("voiceHeld") for h in (clip or {}).get("history") or [])


def held(clip: dict[str, Any] | None) -> bool:
    """The clip's current render is held because its re-voice failed (owner Q4): only a re-voice or a new draw frees it."""
    mark = (clip or {}).get("voiceAfter") or {}
    return mark.get("status") == FAILED and bool(mark.get("videoKey")) and mark.get("videoKey") == (clip or {}).get(
        "videoKey")


def needs_listen(clip: dict[str, Any] | None) -> bool:
    """The clip's current render keeps Seedance's own voice because the re-voice cannot voice it (owner Q1): a person
    should listen to it before the cut. Not a hold."""
    mark = (clip or {}).get("voiceAfter") or {}
    return mark.get("status") == UNAVAILABLE and bool(mark.get("videoKey")) and mark.get("videoKey") == (clip or {}).get(
        "videoKey")


def voice_checked(clip: dict[str, Any] | None) -> bool:
    """The owner (or an admin) listened to the clip's current render and marked its voice checked (owner 2026-12-16).
    A check is about the render it names: a re-voice or a new draw is a new render, and clears it."""
    clip = clip or {}
    return bool(clip.get("videoKey")) and (clip.get(CHECKED) or {}).get("videoKey") == clip.get("videoKey")


def unchecked(clip: dict[str, Any] | None) -> bool:
    """The clip's current render needs a listen (owner Q1) and nobody has marked its voice checked yet."""
    return needs_listen(clip) and not voice_checked(clip)


def unchecked_render(clip: dict[str, Any] | None, video_key: str | None) -> bool:
    """``video_key`` is a render of the clip that needs a listen and was not checked: the current one, or an older draw
    whose history entry says so (``voiceUnchecked``)."""
    if not video_key:
        return False
    clip = clip or {}
    if clip.get("videoKey") == video_key and unchecked(clip):
        return True
    return any(h.get("videoKey") == video_key and h.get("voiceUnchecked") for h in clip.get("history") or [])


class VoiceCheckRefusedError(Exception):
    """Why the voice of a clip cannot be marked checked: ``code``, a plain message and the HTTP status."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def check_voice(clip: dict[str, Any] | None, video_key: str, checker: dict[str, Any], at: Any) -> dict[str, Any]:
    """Owner 2026-12-16: the clip fields that record that ``checker`` listened to ``video_key`` and found its voice right,
    at ``at``. Only a render that needs a listen, only the one the person listened to (the clip's current render), and
    once: a re-voice or a new draw clears it. Raises ``VoiceCheckRefusedError``."""
    if clip is None:
        raise VoiceCheckRefusedError("not_found", "The clip is gone", 404)
    if not video_key or clip.get("videoKey") != video_key:
        raise VoiceCheckRefusedError("clip_changed", "The clip changed after you listened to it: listen to the current clip "
                                "first")
    if not needs_listen(clip):
        raise VoiceCheckRefusedError("not_needed", "This clip does not need a listen")
    if voice_checked(clip):
        raise VoiceCheckRefusedError("already_checked", "This clip's voice was already marked checked")
    return {CHECKED: {"videoKey": video_key, "by": checker, "at": at}}


def cut_refusal(requested: list[dict[str, Any]], clips_by_shot: dict[str, dict[str, Any]]) -> str | None:
    """The cut's refusal when a requested video is a render still waiting for its voice, held after a failed re-voice,
    or needing a listen that nobody has checked yet (owner 2026-12-16), else None. The message names each group's
    shots."""
    waiting_shots: list[str] = []
    held_shots: list[str] = []
    listen_shots: list[str] = []
    for item in requested:
        clip = clips_by_shot.get(item["shot_id"])
        if unchecked_render(clip, item.get("video_key")):
            listen_shots.append(item["shot_id"])
            continue
        if not waiting(clip, item.get("video_key")):
            continue
        (held_shots if held_render(clip, item.get("video_key")) else waiting_shots).append(item["shot_id"])
    if not waiting_shots and not held_shots and not listen_shots:
        return None
    parts = []
    if waiting_shots:
        parts.append(f"the clip of {', '.join(waiting_shots)} opens on its keyframe and its line has not been voiced yet "
                     "(re-voice it, or wait for the queued re-voice)")
    if held_shots:
        parts.append(f"the clip of {', '.join(held_shots)} is held: its new voice could not be added, so it would play "
                     "with a voice that is not approved (re-voice it to try again, or make the clip again)")
    if listen_shots:
        parts.append(f"the clip of {', '.join(listen_shots)} keeps the voice made with the video and nobody has checked "
                     "it yet (listen to it, then mark the voice as checked; an older draw cannot be checked, so use the "
                     "clip's current one)")
    return f"{CUT_PENDING}: {'; '.join(parts)}; the cut was not made"


def bed_windows(new: list[dict[str, Any]] | None, own: list[dict[str, Any]] | None,
                duration: float | None) -> list[tuple[float, float]]:
    """Review M-1: where the bed is ducked under a re-voice. Without the render's own timing (its speech could not be
    timed) Seedance's voice could be anywhere, so the whole clip is ducked; otherwise every line of both voices."""
    if not duck_windows(own):
        return [(0.0, float(duration))] if duration else []
    return duck_windows(new, own, duration=duration)


def duck_windows(*timings: list[dict[str, Any]] | None, duration: float | None = None) -> list[tuple[float, float]]:
    """Where the bed is ducked: every spoken line of the given ``dialogueTiming`` lists (the new voice, and Seedance's own
    voice in the render), merged where they overlap or lie closer than two fades apart (so the bed is restored only in a
    real gap between lines). No timing at all ducks the whole clip (``duration``), so Seedance's voice is never heard at
    full level under an unknown line."""
    spans = sorted(
        (float(t["startSec"]), float(t["endSec"]))
        for timing in timings for t in (timing or [])
        if t.get("startSec") is not None and t.get("endSec") is not None and float(t["endSec"]) > float(t["startSec"])
    )
    if not spans:
        return [(0.0, float(duration))] if duration else []
    merged = [spans[0]]
    for start, end in spans[1:]:
        if start <= merged[-1][1] + 2 * DUCK_FADE_SEC:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return [(round(s, 3), round(e, 3)) for s, e in merged]


def duck_expression(windows: list[tuple[float, float]], gain: float = DUCK_GAIN, fade: float = DUCK_FADE_SEC) -> str:
    """ffmpeg ``volume`` expression (``eval=frame``): 1 outside the windows, ``gain`` inside, ramping linearly over
    ``fade`` before each window starts and after it ends."""
    if not windows:
        return "1"
    terms = [f"clip(min((t-{s - fade:.3f})/{fade:.3f},({e + fade:.3f}-t)/{fade:.3f}),0,1)" for s, e in windows]
    duck = terms[0]
    for term in terms[1:]:
        duck = f"max({duck},{term})"
    return f"1-{1 - gain:.3f}*{duck}"


def bed(mark: dict[str, Any], kind: str, windows: list[tuple[float, float]] | None = None,
        error: str | None = None, gain: float = DUCK_GAIN) -> dict[str, Any]:
    """The mark with how the re-voice laid Seedance's own track: ``ducked`` under the voice, or ``none`` (the mix failed
    and the voice replaced the whole track; ``error`` says why)."""
    record: dict[str, Any] = {"kind": kind}
    if kind == BED_DUCKED:
        record.update({"gain": gain, "fadeSec": DUCK_FADE_SEC, "windows": [{"startSec": a, "endSec": b} for a, b in windows or []]})
    if error:
        record["error"] = error[:300]
    return {**mark, "bed": record}
