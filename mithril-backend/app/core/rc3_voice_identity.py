"""Audit P1.6 (VOX-09, VOX-12): voice identity is enforced. Pure: no I/O.

Before this, a line was voiced by any of these:
- the Voice Bible's profile, approved or still a draft;
- the batch 8 cast;
- a hash into ten English premade voices.

A Bible error fell through to the hash with nothing recorded, so one character could speak in two
voices across an episode.

With enforcement on, a line is voiced only by the speaker's approved profile, or by a draft profile
the PD acknowledged for this run, at that profile version. There is no hash fallback. The plan is
refused before any TTS is paid while a speaker has no such voice; a clip whose voice is not allowed
stops before Seedance.
"""

from __future__ import annotations

from typing import Any

from app.core import voice_bible
from app.core.rc3_dialogue import _beat_speaker
from app.core.rc3_script import UNKNOWN_SPEAKER

VOICE_NOT_APPROVED = "VOICE_NOT_APPROVED"
REASON_NOT_APPROVED = "voice_not_approved"

APPROVED, ACKNOWLEDGED, DRAFT, MISSING = "approved", "acknowledged", "draft", "missing"


class VoiceNotAllowedError(Exception):
    """A line may not be voiced: the speaker has no approved or acknowledged voice."""

    def __init__(self, speaker: str, status: str):
        super().__init__(f"{speaker} has no approved voice ({status})")
        self.speaker, self.status = speaker, status


def speakers(direction: dict[str, Any] | None, script: dict[str, Any] | None) -> list[str]:
    """Every known speaker of a dialogue beat the direction's shots carry, in order."""
    beats = {b.get("beat_id"): b for scene in (script or {}).get("scenes") or [] for b in scene.get("beats") or []}
    out: list[str] = []
    for shot in (direction or {}).get("shots") or []:
        for beat_id in shot.get("primary_beat_ids") or []:
            beat = beats.get(beat_id)
            if not beat or beat.get("kind") != "dialogue":
                continue
            speaker = _beat_speaker(beat)
            if speaker and speaker != UNKNOWN_SPEAKER and speaker not in out:
                out.append(speaker)
    return out


def acknowledged(ack: dict[str, Any] | None, profile: dict[str, Any] | None) -> bool:
    """The PD acknowledged this exact profile version for the run."""
    if not profile:
        return False
    entry = (ack or {}).get(str(profile.get("characterKey") or ""))
    return bool(entry) and entry.get("version") == profile.get("version")


def status(profile: dict[str, Any] | None, ack: dict[str, Any] | None) -> str:
    if not profile or not (profile.get("voice") or {}).get("providerVoiceId"):
        return MISSING
    if profile.get("status") == voice_bible.APPROVED:
        return APPROVED
    return ACKNOWLEDGED if acknowledged(ack, profile) else DRAFT


def allowed(profile: dict[str, Any] | None, ack: dict[str, Any] | None) -> bool:
    return status(profile, ack) in (APPROVED, ACKNOWLEDGED)


def revoice_source(clip: dict[str, Any] | None, silent_ok: bool) -> str | None:
    """VOX-12: the render a re-voice lays the line over, or None when the clip cannot be re-voiced.

    The stored raw render. With ``silent_ok`` (enforcement on), a finished clip that shipped without
    its voice is its own raw render, so it can be re-voiced instead of rendered again.
    """
    clip = clip or {}
    if clip.get("status") != "done":
        return None
    if clip.get("rawVideoKey"):
        return clip["rawVideoKey"]
    if silent_ok and clip.get("videoKey") and clip.get("dialogueAudio") != "voice":
        return clip["videoKey"]
    return None


def gate(found: dict[str, dict[str, Any] | None], ack: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The speakers whose voice is not allowed, with what the PD needs to approve or acknowledge."""
    blocked = []
    for speaker, profile in found.items():
        state = status(profile, ack)
        if state in (APPROVED, ACKNOWLEDGED):
            continue
        blocked.append({
            "speaker": speaker,
            "status": state,
            "characterKey": (profile or {}).get("characterKey"),
            "docId": (profile or {}).get("docId"),
            "version": (profile or {}).get("version"),
            "voiceId": ((profile or {}).get("voice") or {}).get("providerVoiceId"),
            # CD-103 fix pass (CD103R-Low-7): the name the page shows ("" for an unnamed draft); None with no profile.
            "name": None if profile is None else str(profile.get("displayName") or ""),
        })
    return blocked
