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
from app.api.rc3_access import SeriesCheckedRoute, require_project_and_series_access
from app.api.rc3_spend import enforce_spend
from app.config import get_settings
from app.core import pronunciation, voice_bible
from app.services import pronunciation_dictionary, voice_design
from app.services.firestore import get_rc3_run_service
from app.services.s3 import upload_video
from app.services.tts import ELEVENLABS_V3_MODEL_ID, synthesize_dialogue
from app.workers import completion_guard
from app.workers.handlers import rc3_lipsync, rc3_voices

logger = logging.getLogger(__name__)

# Phase 0 P0-4i (SR-30): a changed series link is the series check's 403.
router = APIRouter(prefix="/rc3-voice-bible", tags=["rc3-voice-bible"], route_class=SeriesCheckedRoute)

DESIGN_JOB_TYPE = "rc3_voice_design"
# The provider's own status words (ElevenLabs, 2026-12-20): a refused description, and an account with no voice slot left.
PROVIDER_BLOCKED = "blocked_generation"
PROVIDER_VOICES_FULL = "voice_limit_reached"

_STATUS = {
    "not_found": status.HTTP_404_NOT_FOUND,
    "same_voice": status.HTTP_409_CONFLICT,
    "already_approved": status.HTTP_409_CONFLICT,
    "shared_voice": status.HTTP_409_CONFLICT,
    "retired_voice": status.HTTP_409_CONFLICT,
    "child_needs_designed_voice": status.HTTP_409_CONFLICT,
    "unknown_preview": status.HTTP_409_CONFLICT,
    "no_series": status.HTTP_409_CONFLICT,
    "nothing_to_sync": status.HTTP_409_CONFLICT,
}


class ProjectRequest(BaseModel):
    project_id: str = Field(min_length=1)
    editor_name: str | None = None


class SeedRequest(ProjectRequest):
    # CD-103: the page's run; its script's speakers the glossary does not list get drafts too.
    run_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,128}$")  # a run's document name


class ProfileRequest(ProjectRequest):
    doc_id: str = Field(min_length=1)


class VoiceRequest(ProjectRequest):
    doc_id: str | None = None
    master_id: str | None = None
    voice_id: str = Field(min_length=1)
    reason: str | None = None
    # Audio V3: the voice for this language only (needs the language gate).
    lang: str | None = None


class TraitsRequest(ProfileRequest):
    traits: dict[str, Any] = Field(default_factory=dict)
    languages: dict[str, Any] | None = None
    expressiveness: str | None = None


class DesignRequest(ProfileRequest):
    preview_text: str | None = None


class PickRequest(ProfileRequest):
    generated_voice_id: str = Field(min_length=1)


class ReferenceRequest(ProfileRequest):
    lang: str = Field(min_length=2)
    text: str = Field(min_length=1)


class ReferenceApproveRequest(ProfileRequest):
    asset_key: str = Field(min_length=1)


class LexiconTermsRequest(ProjectRequest):
    terms: list[dict[str, Any]] = Field(default_factory=list)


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


def _require_language(bible: bool = True) -> None:
    """Audio V3 routes: the language gate, and the Bible gate for profile changes."""
    if bible:
        _require()
    if not get_settings().rc3_voice_language_enabled:
        raise _error(status.HTTP_403_FORBIDDEN, "voice_language_disabled", "Voice languages are not enabled")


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
async def seed_profiles(request: SeedRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """A draft profile for every glossary character without one. No paid call. CD-103: with the
    page's ``run_id``, also for every speaker its script adds that the glossary does not list (a
    run that is not there: 404, nothing drafted)."""
    _require()
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-18), P0-4g (SR-26)
    run_id = getattr(request, "run_id", None)
    run = None
    if run_id is not None:
        run = await get_rc3_run_service().get_run(request.project_id, run_id)
        if not run:
            raise _error(status.HTTP_404_NOT_FOUND, "not_found", "No such run")
    result = await rc3_voices.seed_all(request.project_id, run)
    # CD-103 fix pass: no user ID in the log (the project and the count say what happened).
    logger.info(f"[RC3-VOICES] seeded {len(result['created'])} profiles in {request.project_id}")
    return result


@router.post("/voice")
async def set_voice(request: VoiceRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """The PD picks a voice for a profile (or a series master's, from Pipeline A's card)."""
    _require()
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-18), P0-4g (SR-26)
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
    if request.lang:
        _require_language()
        profile = await _change(
            request.project_id,
            doc_id,
            lambda p: voice_bible.with_language_voice(p, request.lang or "", request.voice_id, by=by, at=at,
                                                      reason=reason),
        )
        return _summary(profile)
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
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-18), P0-4g (SR-26)
    profile = await _change(
        request.project_id,
        request.doc_id,
        lambda p: voice_bible.with_traits(p, request.traits, request.languages, request.expressiveness),
    )
    return _summary(profile)


class AcknowledgeRequest(ProjectRequest):
    run_id: str = Field(min_length=1)
    # The draft profiles the PD lets speak in this run, each at the version they heard.
    profiles: list[dict[str, Any]] = Field(default_factory=list, max_length=50)


@router.post("/acknowledge")
async def acknowledge_drafts(request: AcknowledgeRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """Audit P1.6 (VOX-09): the PD lets draft voices speak in one run, each at its current version.
    A later change to the profile makes a new version, which needs approval or a new acknowledgement."""
    from datetime import UTC, datetime

    from app.api.rc3_access import require_project_decider, require_series_of_project_access

    _require()
    await require_project_decider(request.project_id, user)
    await require_series_of_project_access(request.project_id, user)  # Phase 0 P0-4g (SR-26): the profiles' series
    runs = get_rc3_run_service()
    run = await runs.get_run(request.project_id, request.run_id)
    if not run:
        raise _error(status.HTTP_404_NOT_FOUND, "not_found", "No such run")
    profiles = {p.get("docId"): p for p in await runs.list_voice_profiles(request.project_id)}
    ack = dict(run.get("voiceAcknowledged") or {})
    at = datetime.now(UTC).isoformat()
    for item in request.profiles:
        profile = profiles.get(item.get("docId"))
        if not profile:
            raise _error(status.HTTP_404_NOT_FOUND, "not_found", "No such voice profile")
        if item.get("version") != profile.get("version"):
            raise _error(status.HTTP_409_CONFLICT, "version_changed", "The profile changed; listen again before acknowledging")
        ack[str(profile.get("characterKey"))] = {
            "version": profile.get("version"), "voiceId": (profile.get("voice") or {}).get("providerVoiceId"),
            "by": user.uid, "at": at,
        }
    await runs.update_run(request.project_id, request.run_id, {"voiceAcknowledged": ack})
    return {"voiceAcknowledged": ack}


@router.post("/approve")
async def approve_profile(request: ProfileRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """Approve the profile's current version; refused when a main character would share a voice."""
    _require()
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-18), P0-4g (SR-26)
    _, others = await _profile(request.project_id, request.doc_id)
    by, at = _editor(request, user), rc3_voices.now_iso()
    profile = await _change(request.project_id, request.doc_id, lambda p: voice_bible.approve(
        p, others, by=by, at=at, child_voice=get_settings().rc4_child_voice_enabled))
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
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-18), P0-4g (SR-26)
    settings = get_settings()
    if not settings.elevenlabs_api_key:
        raise _error(status.HTTP_400_BAD_REQUEST, "no_key", "No ElevenLabs API key")
    profile, _ = await _profile(request.project_id, request.doc_id)
    try:
        description = voice_bible.design_description(profile, child_voice=settings.rc4_child_voice_enabled)
    except voice_bible.Refused as refused:
        raise _refused(refused)
    # #1057 stage 7 follow-up: refused when the balance cannot cover the call (#1053 gate).
    await enforce_spend(user.uid, "rc3_voice_design", {"usd": settings.rc3_voice_design_usd_per_call})
    try:
        design = await voice_design.design_previews(
            description,
            settings.elevenlabs_api_key,
            model=settings.rc3_voice_design_model,
            text=voice_bible.preview_text(request.preview_text),
        )
    except (RuntimeError, ValueError) as exc:
        logger.warning(f"[RC3-VOICES] Voice Design failed for {request.doc_id}: {exc}")
        if PROVIDER_BLOCKED in str(exc):
            # Owner review 2026-12-20: nothing was made or paid; the description is what the provider refused.
            raise _error(422, "design_blocked", "The voice service refused this "
                         "description. Describe the voice, not the person's age: for a child, an adult voice actor "
                         "with a light, youthful timbre") from exc
        raise _error(status.HTTP_502_BAD_GATEWAY, "design_failed", str(exc)) from exc
    await _book_design(user.uid, request.project_id)

    _, series_id = await get_rc3_run_service().voice_bible_scope(request.project_id)
    scope = f"series/{series_id}" if series_id else f"projects/{request.project_id}"
    previews = []
    for preview in design.previews:
        key = f"voice-bible/{scope}/{request.doc_id}/design/{preview.generated_voice_id}.mp3"
        # Paid for already; the upload is free, so it is tried again.
        url = await completion_guard.upload_with_retry(
            lambda preview=preview, key=key: upload_video(preview.audio, key, preview.media_type or "audio/mpeg"),
            job_id=key, what="the voice preview")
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
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-18), P0-4g (SR-26)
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
            (profile.get("design") or {}).get("description") or voice_bible.design_description(profile, child_voice=settings.rc4_child_voice_enabled),
            request.generated_voice_id,
            settings.elevenlabs_api_key,
            labels={"source": "mithril-voice-bible"},
            not_selected=not_selected,
        )
    except voice_bible.Refused as refused:
        raise _refused(refused)
    except RuntimeError as exc:
        if PROVIDER_VOICES_FULL in str(exc):
            raise _error(status.HTTP_409_CONFLICT, "voice_limit", "The voice account holds as many voices of its own "
                         "as its plan allows. Remove one there, or raise the plan, then pick again") from exc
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


# --- Audio V3 (intent rc3-names-and-languages-drift): references per language, the lexicon -------


async def _book_tts(user_id: str, project_id: str, characters: int) -> None:
    """Book a reference sample's TTS. Never fails the request: the sample exists."""
    try:
        from app.services.credits import get_credits_service, get_tts_cost

        await get_credits_service().record_credit(
            user_id=user_id,
            project_id=project_id,
            job_id="",
            job_type="rc3_voice_reference",
            provider_id="elevenlabs",
            cost_usd=get_tts_cost(characters),
            update_job_doc=False,
        )
    except Exception:
        logger.warning(f"[RC3-VOICES] could not book a reference sample for {project_id}", exc_info=True)


@router.post("/reference")
async def make_reference(request: ReferenceRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """Paid (one short TTS line): a reference sample of the character in one language, with the
    voice for that language and the series dictionary. Kept unapproved until the PD approves it."""
    _require_language()
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-18), P0-4g (SR-26)
    settings = get_settings()
    if not settings.elevenlabs_api_key:
        raise _error(status.HTTP_400_BAD_REQUEST, "no_key", "No ElevenLabs API key")
    lang = request.lang.strip().lower()
    if lang not in voice_bible.LANGUAGES:
        raise _error(422, "bad_language", f"The language must be one of {', '.join(voice_bible.LANGUAGES)}")
    try:
        text = voice_bible.reference_text(request.text)
    except voice_bible.Refused as refused:
        raise _refused(refused)
    profile, _ = await _profile(request.project_id, request.doc_id)
    voice_id = voice_bible.language_voice(profile, lang)
    if not voice_id:
        raise _error(422, "no_voice", "The profile has no voice")
    locators = await rc3_lipsync.pronunciation_locators(request.project_id)
    # #1057 stage 7 follow-up: refused when the balance cannot cover the line (#1053 gate).
    await enforce_spend(user.uid, "rc3_voice_reference", {"dialogue_chars": len(text)})
    try:
        audio = await synthesize_dialogue(
            text, voice_id, settings.elevenlabs_api_key, model_id=ELEVENLABS_V3_MODEL_ID,
            language_code=lang, pronunciation_dictionary_locators=locators or None,
        )
    except RuntimeError as exc:
        raise _error(status.HTTP_502_BAD_GATEWAY, "tts_failed", str(exc)) from exc
    await _book_tts(user.uid, request.project_id, len(text))
    import hashlib

    _, series_id = await get_rc3_run_service().voice_bible_scope(request.project_id)
    scope = f"series/{series_id}" if series_id else f"projects/{request.project_id}"
    digest = hashlib.sha256(f"{voice_id}|{text}|{locators}".encode()).hexdigest()[:10]
    key = f"voice-bible/{scope}/{request.doc_id}/ref/{lang}-neutral-{digest}.mp3"
    url = await completion_guard.upload_with_retry(
        lambda: upload_video(audio, key, "audio/mpeg"), job_id=key, what="the voice sample")
    reference = {"assetKey": key, "url": url, "lang": lang, "delivery": "neutral", "text": text, "voiceId": voice_id,
                 "model": ELEVENLABS_V3_MODEL_ID}
    profile = await _change(request.project_id, request.doc_id, lambda p: voice_bible.with_reference(p, reference))
    return {**_summary(profile), "reference": reference}


@router.post("/reference/approve")
async def approve_reference(request: ReferenceApproveRequest, user: AuthenticatedUser) -> dict[str, Any]:
    _require_language()
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-18), P0-4g (SR-26)
    by, at = _editor(request, user), rc3_voices.now_iso()
    profile = await _change(
        request.project_id, request.doc_id, lambda p: voice_bible.approve_reference(p, request.asset_key, by=by, at=at)
    )
    return _summary(profile)


def _lexicon_summary(lexicon: dict[str, Any]) -> dict[str, Any]:
    state = pronunciation.provider_state(lexicon)
    return {
        "version": lexicon.get("version"),
        "terms": len(lexicon.get("terms") or []),
        "syncedVersion": state.get("syncedVersion"),
        "rulesCount": state.get("rulesCount"),
    }


async def _change_lexicon(project_id: str, change: Any) -> dict[str, Any]:
    try:
        return await get_rc3_run_service().change_lexicon(project_id, change)
    except pronunciation.Refused as refused:
        raise _error(_STATUS.get(refused.code, 422), refused.code, str(refused))


@router.post("/lexicon/seed")
async def seed_lexicon(request: ProjectRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """The glossary's names as terms (no alias yet). No provider call."""
    _require_language(bible=False)
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-18), P0-4g (SR-26)
    from app.services.firestore import get_id_converter_service

    glossary = ((await get_id_converter_service().get_data(request.project_id)) or {}).get("glossary")
    by, at = _editor(request, user), rc3_voices.now_iso()
    added: list[int] = []

    def change(lexicon: dict[str, Any] | None) -> dict[str, Any]:
        terms, count = pronunciation.seed_terms(glossary, (lexicon or {}).get("terms") or [])
        added.append(count)
        return pronunciation.with_terms(lexicon, terms, by=by, at=at) if count else (lexicon or {"terms": [], "version": 0})

    lexicon = await _change_lexicon(request.project_id, change)
    return {**_lexicon_summary(lexicon), "added": added[-1] if added else 0}


@router.post("/lexicon/terms")
async def save_lexicon(request: LexiconTermsRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """The PD's terms: a new version. The provider copy is behind until the next sync."""
    _require_language(bible=False)
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-18), P0-4g (SR-26)
    try:
        terms = pronunciation.clean_terms(request.terms)
    except pronunciation.Refused as refused:
        raise _error(_STATUS.get(refused.code, 422), refused.code, str(refused))
    by, at = _editor(request, user), rc3_voices.now_iso()
    lexicon = await _change_lexicon(request.project_id, lambda lex: pronunciation.with_terms(lex, terms, by=by, at=at))
    return _lexicon_summary(lexicon)


@router.post("/lexicon/sync")
async def sync_lexicon(request: ProjectRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """Create or update the ElevenLabs dictionary from the lexicon (a provider write, not billed)."""
    _require_language(bible=False)
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-18), P0-4g (SR-26)
    settings = get_settings()
    if not settings.elevenlabs_api_key:
        raise _error(status.HTTP_400_BAD_REQUEST, "no_key", "No ElevenLabs API key")
    lexicon = await get_rc3_run_service().get_lexicon(request.project_id) or {}
    rules = pronunciation.rules(lexicon.get("terms") or [])
    state = pronunciation.provider_state(lexicon)
    if not rules and not state.get("dictionaryId"):
        raise _error(status.HTTP_409_CONFLICT, "nothing_to_sync", "No term has an alias or IPA yet")
    _, series_id = await get_rc3_run_service().voice_bible_scope(request.project_id)
    try:
        if state.get("dictionaryId"):
            dictionary_id = state["dictionaryId"]
            version_id = await pronunciation_dictionary.set_rules(dictionary_id, rules, settings.elevenlabs_api_key)
        else:
            dictionary_id, version_id = await pronunciation_dictionary.create(
                f"mithril {series_id or request.project_id}", rules, settings.elevenlabs_api_key,
                description="Mithril series pronunciation lexicon",
            )
    except RuntimeError as exc:
        raise _error(status.HTTP_502_BAD_GATEWAY, "sync_failed", str(exc)) from exc
    by, at = _editor(request, user), rc3_voices.now_iso()
    synced_version = int(lexicon.get("version") or 0)
    lexicon = await _change_lexicon(
        request.project_id,
        lambda lex: pronunciation.with_sync(lex or {}, dictionary_id=dictionary_id, version_id=version_id,
                                            synced_version=synced_version, synced_rules=rules, by=by, at=at),
    )
    return _lexicon_summary(lexicon)
