"""The PD's Voice Bible actions (audio V1, intent rc3-voices-have-no-identity).

Every write to a profile goes through here, never from the client, so versions, history and the
shared-voice check are applied in one place. Behind ``rc3_voice_bible_enabled``; the two Voice
Design routes (paid) also need ``rc3_voice_design_enabled``. Who acted comes from the session.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser
from app.config import get_settings
from app.core import voice_bible
from app.services import voice_design
from app.services.firestore import get_rc3_run_service
from app.services.s3 import upload_video
from app.services.tts import ELEVENLABS_V3_MODEL_ID
from app.workers.handlers import rc3_voices

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc3-voice-bible", tags=["rc3-voice-bible"])

DESIGN_JOB_TYPE = "rc3_voice_design"

_STATUS = {
    "not_found": status.HTTP_404_NOT_FOUND,
    "same_voice": status.HTTP_409_CONFLICT,
    "already_approved": status.HTTP_409_CONFLICT,
    "shared_voice": status.HTTP_409_CONFLICT,
    "unknown_preview": status.HTTP_409_CONFLICT,
    "no_series": status.HTTP_409_CONFLICT,
}


class ProjectRequest(BaseModel):
    project_id: str = Field(min_length=1)
    editor_name: str | None = None


class ProfileRequest(ProjectRequest):
    doc_id: str = Field(min_length=1)


class VoiceRequest(ProjectRequest):
    doc_id: str | None = None
    master_id: str | None = None
    voice_id: str = Field(min_length=1)
    reason: str | None = None


class TraitsRequest(ProfileRequest):
    traits: dict[str, Any] = Field(default_factory=dict)
    languages: dict[str, Any] | None = None
    expressiveness: str | None = None


class DesignRequest(ProfileRequest):
    preview_text: str | None = None


class PickRequest(ProfileRequest):
    generated_voice_id: str = Field(min_length=1)


def _error(code: int, reason: str, message: str) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": reason, "message": message})


def _refused(refused: voice_bible.Refused) -> HTTPException:
    return _error(_STATUS.get(refused.code, 422), refused.code, str(refused))


def _require(design: bool = False) -> None:
    settings = get_settings()
    if not settings.rc3_voice_bible_enabled:
        raise _error(status.HTTP_403_FORBIDDEN, "voice_bible_disabled", "The Voice Bible is not enabled")
    if design and not settings.rc3_voice_design_enabled:
        raise _error(status.HTTP_403_FORBIDDEN, "voice_design_disabled", "Voice Design is not enabled")


def _editor(request: ProjectRequest, user: Any) -> str:
    return request.editor_name or getattr(user, "name", None) or getattr(user, "email", None) or user.uid


def _summary(profile: dict[str, Any]) -> dict[str, Any]:
    return {
        "docId": profile.get("docId"),
        "characterKey": profile.get("characterKey"),
        "version": profile.get("version"),
        "status": profile.get("status"),
        "voiceId": (profile.get("voice") or {}).get("providerVoiceId"),
    }


async def _profile(project_id: str, doc_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """(profile, the scope's other profiles), or 404."""
    profiles = await get_rc3_run_service().list_voice_profiles(project_id)
    profile = next((p for p in profiles if p.get("docId") == doc_id), None)
    if not profile:
        raise _error(status.HTTP_404_NOT_FOUND, "not_found", "No such voice profile")
    return profile, [p for p in profiles if p.get("docId") != doc_id]


async def _change(project_id: str, doc_id: str, change: Any) -> dict[str, Any]:
    try:
        return await get_rc3_run_service().change_voice_profile(project_id, doc_id, change)
    except voice_bible.Refused as refused:
        raise _refused(refused)


@router.post("/seed")
async def seed_profiles(request: ProjectRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """A draft profile for every glossary character without one. No paid call."""
    _require()
    result = await rc3_voices.seed_all(request.project_id)
    logger.info(f"[RC3-VOICES] seeded {len(result['created'])} profiles in {request.project_id} for {user.uid}")
    return result


@router.post("/voice")
async def set_voice(request: VoiceRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """The PD picks a voice for a profile (or a series master's, from Pipeline A's card)."""
    _require()
    if bool(request.doc_id) == bool(request.master_id):
        raise _error(422, "missing_id", "Give a doc_id or a master_id")
    doc_id = request.doc_id
    if request.master_id:
        try:
            profile = await rc3_voices.master_profile(request.project_id, request.master_id)
        except voice_bible.Refused as refused:
            raise _refused(refused)
        if (profile.get("voice") or {}).get("providerVoiceId") == request.voice_id:
            return _summary(profile)
        doc_id = profile["docId"]
    by, at = _editor(request, user), rc3_voices.now_iso()
    reason = (request.reason or "").strip()[:200] or "picked by the PD"
    profile = await _change(
        request.project_id,
        doc_id,
        lambda p: voice_bible.with_voice(
            p, request.voice_id, origin=voice_bible.ORIGIN_PREMADE, model=ELEVENLABS_V3_MODEL_ID, by=by, at=at,
            reason=reason,
        ),
    )
    return _summary(profile)


@router.post("/traits")
async def set_traits(request: TraitsRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """The PD describes the voice (and its languages). No new version."""
    _require()
    profile = await _change(
        request.project_id,
        request.doc_id,
        lambda p: voice_bible.with_traits(p, request.traits, request.languages, request.expressiveness),
    )
    return _summary(profile)


@router.post("/approve")
async def approve_profile(request: ProfileRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """Approve the profile's current version; refused when a main character would share a voice."""
    _require()
    _, others = await _profile(request.project_id, request.doc_id)
    by, at = _editor(request, user), rc3_voices.now_iso()
    profile = await _change(request.project_id, request.doc_id, lambda p: voice_bible.approve(p, others, by=by, at=at))
    logger.info(f"[RC3-VOICES] {profile.get('characterKey')} v{profile.get('version')} approved by {user.uid}")
    return _summary(profile)


async def _book_design(user_id: str, project_id: str) -> None:
    """Book one design call as an estimate. Never fails the request: the previews exist."""
    try:
        from app.services.credits import get_credits_service

        await get_credits_service().record_credit(
            user_id=user_id,
            project_id=project_id,
            job_id="",
            job_type=DESIGN_JOB_TYPE,
            provider_id="elevenlabs",
            cost_usd=get_settings().rc3_voice_design_usd_per_call,
            update_job_doc=False,
            estimated=True,
        )
    except Exception:
        logger.warning(f"[RC3-VOICES] could not book a Voice Design call for {project_id}", exc_info=True)


@router.post("/design")
async def design_voice(request: DesignRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """Paid: three Voice Design previews from the profile's traits, kept on the profile."""
    _require(design=True)
    settings = get_settings()
    if not settings.elevenlabs_api_key:
        raise _error(status.HTTP_400_BAD_REQUEST, "no_key", "No ElevenLabs API key")
    profile, _ = await _profile(request.project_id, request.doc_id)
    try:
        description = voice_bible.design_description(profile)
    except voice_bible.Refused as refused:
        raise _refused(refused)
    try:
        design = await voice_design.design_previews(
            description,
            settings.elevenlabs_api_key,
            model=settings.rc3_voice_design_model,
            text=voice_bible.preview_text(request.preview_text),
        )
    except (RuntimeError, ValueError) as exc:
        logger.warning(f"[RC3-VOICES] Voice Design failed for {request.doc_id}: {exc}")
        raise _error(status.HTTP_502_BAD_GATEWAY, "design_failed", str(exc)) from exc
    await _book_design(user.uid, request.project_id)

    _, series_id = await get_rc3_run_service().voice_bible_scope(request.project_id)
    scope = f"series/{series_id}" if series_id else f"projects/{request.project_id}"
    previews = []
    for preview in design.previews:
        key = f"voice-bible/{scope}/{request.doc_id}/design/{preview.generated_voice_id}.mp3"
        url = await upload_video(preview.audio, key, preview.media_type or "audio/mpeg")
        previews.append(
            {
                "generatedVoiceId": preview.generated_voice_id,
                "key": key,
                "url": url,
                "durationSec": preview.duration_sec,
                "language": preview.language,
            }
        )
    by, at = _editor(request, user), rc3_voices.now_iso()
    await _change(
        request.project_id,
        request.doc_id,
        lambda p: voice_bible.with_previews(p, previews, description=description, text=design.text, by=by, at=at),
    )
    return {"previews": previews, "text": design.text}


@router.post("/design/pick")
async def pick_design(request: PickRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """Keep one preview as the profile's voice: a new version, origin ``designed``, its preview the
    first reference sample. Still a draft until approved."""
    _require(design=True)
    settings = get_settings()
    if not settings.elevenlabs_api_key:
        raise _error(status.HTTP_400_BAD_REQUEST, "no_key", "No ElevenLabs API key")
    profile, _ = await _profile(request.project_id, request.doc_id)
    try:
        voice_bible.picked_preview(profile, request.generated_voice_id)
    except voice_bible.Refused as refused:
        raise _refused(refused)
    not_selected = [
        p["generatedVoiceId"]
        for p in profile.get("designPreviews") or []
        if p.get("generatedVoiceId") and p["generatedVoiceId"] != request.generated_voice_id
    ]
    try:
        voice_id = await voice_design.create_voice(
            f"Mithril {profile.get('displayName') or profile.get('characterKey')}"[:100],
            (profile.get("design") or {}).get("description") or voice_bible.design_description(profile),
            request.generated_voice_id,
            settings.elevenlabs_api_key,
            labels={"source": "mithril-voice-bible"},
            not_selected=not_selected,
        )
    except voice_bible.Refused as refused:
        raise _refused(refused)
    except RuntimeError as exc:
        raise _error(status.HTTP_502_BAD_GATEWAY, "create_failed", str(exc)) from exc
    by, at = _editor(request, user), rc3_voices.now_iso()

    def change(current: dict[str, Any]) -> dict[str, Any]:
        preview = voice_bible.picked_preview(current, request.generated_voice_id)
        return voice_bible.with_voice(
            current,
            voice_id,
            origin=voice_bible.ORIGIN_DESIGNED,
            model=ELEVENLABS_V3_MODEL_ID,
            by=by,
            at=at,
            reason="designed",
            references=[voice_bible.designed_reference(current, preview)],
        )

    profile = await _change(request.project_id, request.doc_id, change)
    return _summary(profile)
