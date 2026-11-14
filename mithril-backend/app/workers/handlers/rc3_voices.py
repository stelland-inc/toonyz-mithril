"""Audio V1 (intent rc3-voices-have-no-identity): the Voice Bible at render time, and seeding.

``resolve`` gives a speaker's profile voice, creating a **draft** profile when the character has
none. The draft's voice comes from the batch 8 cast, else the series master's ``voiceId``
(Pipeline A), else the pool, avoiding voices the Bible already uses. Nothing is approved here.
Any error returns None, and the caller falls back to the voice it would have used before.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.core import voice_bible
from app.core.voice_assignment import pick_voice
from app.services.firestore import get_id_converter_service, get_rc3_run_service
from app.services.tts import ELEVENLABS_V3_MODEL_ID

logger = logging.getLogger(__name__)


@dataclass
class Choice:
    voice_id: str
    # What the clip records: {key, docId, version, status, model}.
    profile: dict[str, Any]


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


async def load_masters(series_id: str | None) -> list[dict[str, Any]]:
    """The series' master characters ([] without a series or on any error)."""
    if not series_id:
        return []
    try:
        from app.workers.handlers.character_canon import _load_masters

        return await _load_masters(series_id)
    except Exception:
        logger.warning("[RC3-VOICES] could not read the masters of series %s", series_id, exc_info=True)
        return []


async def _cast(project_id: str) -> dict[str, str]:
    try:
        return await get_rc3_run_service().list_cast_voices(project_id)
    except Exception:
        logger.warning("[RC3-VOICES] could not read the old voice cast of %s", project_id, exc_info=True)
        return {}


async def _glossary(project_id: str) -> Any:
    return ((await get_id_converter_service().get_data(project_id)) or {}).get("glossary")


async def ensure_profile(
    project_id: str,
    *,
    speaker: str | None,
    entity: dict[str, Any] | None,
    name: str,
    masters: list[dict[str, Any]],
    profiles: list[dict[str, Any]],
    cast: dict[str, str] | None = None,
) -> tuple[dict[str, Any], bool]:
    """(profile, created). Finds the character's profile or creates its draft; ``profiles`` gains
    the new one so a loop over characters sees the voices already taken. The old cast is read
    only when a draft is needed (``cast`` None)."""
    runs = get_rc3_run_service()
    master = voice_bible.match_master(name, masters)
    key = voice_bible.character_key(name, master)
    profile = voice_bible.find_profile(profiles, key, speaker, name)
    if profile:
        union = voice_bible.usage_union(profile, speaker, name, project_id)
        if union:
            try:
                await runs.note_voice_profile_use(project_id, profile["docId"], union)
            except Exception:
                logger.warning("[RC3-VOICES] could not note a use of %s", key, exc_info=True)
        return profile, False

    gender = voice_bible.entity_gender(entity, speaker)
    if cast is None:
        cast = await _cast(project_id)
    if cast.get(name):
        voice_id, source = cast[name], voice_bible.SOURCE_CAST
    elif master and master.get("voiceId"):
        voice_id, source = master["voiceId"], voice_bible.SOURCE_MASTER
    else:
        used = voice_bible.used_voices(profiles) | set(cast.values())
        voice_id, source = pick_voice(name, gender, used), voice_bible.SOURCE_POOL
    draft = voice_bible.new_profile(
        key=key,
        name=name,
        master=master,
        entity=entity,
        speaker=speaker,
        voice_id=voice_id,
        source=source,
        model=ELEVENLABS_V3_MODEL_ID,
        project_id=project_id,
        at=now_iso(),
    )
    created = await runs.create_voice_profile(project_id, draft)
    profiles.append(created)
    # The store returns our own draft when it created it, and the stored doc when another clip won.
    return created, created.get("history") is draft["history"]


def profile_ref(profile: dict[str, Any]) -> dict[str, Any]:
    voice = profile.get("voice") or {}
    return {
        "key": profile.get("characterKey"),
        "docId": profile.get("docId"),
        "version": profile.get("version"),
        "status": profile.get("status"),
        "model": voice.get("model"),
        # Audio V2: how far the line's delivery may move this voice.
        "expressiveness": voice.get("expressiveness"),
        # Audio V3: the character's primary language, and a voice per other language if set.
        "primaryLanguage": (profile.get("languages") or {}).get("primary"),
        "languageVoices": {
            lang: entry.get("voiceId")
            for lang, entry in (profile.get("languageVoices") or {}).items()
            if isinstance(entry, dict) and entry.get("voiceId")
        },
    }


async def lookup(project_id: str, speakers: list[str]) -> dict[str, dict[str, Any] | None]:
    """Audit P1.6: each speaker's Voice Bible profile, found the way ``resolve`` finds it, but never
    created (None when the character has none yet)."""
    runs = get_rc3_run_service()
    glossary = await _glossary(project_id)
    series_id = (await runs.get_project(project_id) or {}).get("seriesId")
    masters = await load_masters(series_id)
    profiles = await runs.list_voice_profiles(project_id)
    out: dict[str, dict[str, Any] | None] = {}
    for speaker in speakers:
        entity = voice_bible.entity_for(glossary, speaker)
        name = str((entity or {}).get("name") or "").strip() or speaker
        key = voice_bible.character_key(name, voice_bible.match_master(name, masters))
        out[speaker] = voice_bible.find_profile(profiles, key, speaker, name)
    return out


async def resolve(project_id: str, speaker: str) -> Choice | None:
    """The speaker's profile voice (a new draft if needed), or None on any error."""
    try:
        runs = get_rc3_run_service()
        glossary = await _glossary(project_id)
        series_id = (await runs.get_project(project_id) or {}).get("seriesId")
        masters = await load_masters(series_id)
        profiles = await runs.list_voice_profiles(project_id)
        entity = voice_bible.entity_for(glossary, speaker)
        name = str((entity or {}).get("name") or "").strip() or speaker
        profile, _ = await ensure_profile(
            project_id, speaker=speaker, entity=entity, name=name, masters=masters, profiles=profiles
        )
        voice_id = (profile.get("voice") or {}).get("providerVoiceId")
        if not voice_id:
            return None
        return Choice(voice_id, profile_ref(profile))
    except Exception:
        logger.warning("[RC3-VOICES] could not resolve the Voice Bible voice of %s", speaker, exc_info=True)
        return None


async def seed_all(project_id: str) -> dict[str, Any]:
    """A draft profile for every glossary character that has none. No paid call.

    ``{"created": [keys], "existing": n, "characters": n}``.
    """
    runs = get_rc3_run_service()
    glossary = await _glossary(project_id)
    series_id = (await runs.get_project(project_id) or {}).get("seriesId")
    masters = await load_masters(series_id)
    profiles = await runs.list_voice_profiles(project_id)
    cast = await _cast(project_id)
    entities = voice_bible.character_entities(glossary)
    created: list[str] = []
    for entity in entities:
        name = str(entity.get("name") or "").strip() or voice_bible.variant_ids(entity)[0]
        profile, is_new = await ensure_profile(
            project_id,
            speaker=voice_bible.variant_ids(entity)[0],
            entity=entity,
            name=name,
            masters=masters,
            profiles=profiles,
            cast=cast,
        )
        if is_new:
            created.append(profile.get("characterKey"))
    return {"created": created, "existing": len(entities) - len(created), "characters": len(entities)}


async def master_profile(project_id: str, master_id: str) -> dict[str, Any]:
    """The profile of a series master (Pipeline A's card picker), created as a draft if missing.

    Raises ``voice_bible.Refused`` when the project has no series or the master is unknown.
    """
    runs = get_rc3_run_service()
    series_id = (await runs.get_project(project_id) or {}).get("seriesId")
    if not series_id:
        raise voice_bible.Refused("no_series", "The project is not in a series")
    masters = await load_masters(series_id)
    master = next((m for m in masters if m.get("id") == master_id), None)
    if not master:
        raise voice_bible.Refused("not_found", "No such master character")
    key = voice_bible.character_key(master.get("name") or master_id, master)
    profiles = await runs.list_voice_profiles(project_id)
    found = voice_bible.find_profile(profiles, key, None, None)
    if found:
        return found
    voice_id = master.get("voiceId") or ""
    draft = voice_bible.new_profile(
        key=key,
        name=str(master.get("name") or master_id),
        master=master,
        entity=None,
        speaker=None,
        voice_id=voice_id,
        source=voice_bible.SOURCE_MASTER,
        model=ELEVENLABS_V3_MODEL_ID,
        project_id=project_id,
        at=now_iso(),
    )
    return await runs.create_voice_profile(project_id, draft)
