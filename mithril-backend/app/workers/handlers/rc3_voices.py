"""Audio V1 (intent rc3-voices-have-no-identity): the Voice Bible at render time, and seeding.

``resolve`` gives a speaker's profile voice, creating a **draft** profile when the character has
none. The draft's voice comes from the batch 8 cast, else the series master's ``voiceId``
(Pipeline A), else the pool, avoiding voices the Bible already uses. Nothing is approved here.
Any error returns None, and the caller falls back to the voice it would have used before.

VS (owner decisions VS-1..VS-9, 2026-11-19), with ``rc3_voice_stages_enabled``: a speaker of a staged
character resolves to its life stage's profile (``speaker_stage``); seeding makes one draft per
stage; the batch 8 cast or the master voice seeds only the oldest stage (VS-5), the younger stages
draw from the pool. Switch off, or a character with one stage: exactly as before.

CD-103 (2026-12-07): a person the run's script adds, whom the glossary does not list, gets a draft too
(``draft_script_voices``): on the seed with the page's run, and at the plan's voice gate for a speaker with no profile.
It is keyed as ``lookup`` and ``resolve`` key that speaker (``name:{speaker ID}``), so all three find one profile; it is
shown by the story pack's name, and its gender and life stage come from the story pack's own words
(``rc3_script_characters.voice_entity``), as traits and for the pool's gender half. A premade pool voice, as every draft:
no provider call and nothing booked. Nothing is approved here.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.core import rc3_script_characters as script_characters
from app.core import voice_bible
from app.core.series_link import match_checked_series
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


def stages_on() -> bool:
    """VS-8: the life-stage split's switch."""
    return bool(getattr(get_settings(), "rc3_voice_stages_enabled", False))


def speaker_stage(entity: dict[str, Any] | None, speaker: str | None) -> str | None:
    """The life stage whose profile speaks for ``speaker``: None with the switch off, for a
    character with one stage (VS-3), or for a variant of unknown age (VS-4, the base profile)."""
    if not stages_on() or not voice_bible.staged(entity):
        return None
    return voice_bible.stage_of(entity, speaker)


async def ensure_profile(
    project_id: str,
    *,
    speaker: str | None,
    entity: dict[str, Any] | None,
    name: str,
    masters: list[dict[str, Any]],
    profiles: list[dict[str, Any]],
    cast: dict[str, str] | None = None,
    stage: str | None = None,
    display: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """(profile, created). Finds the character's profile or creates its draft; ``profiles`` gains
    the new one so a loop over characters sees the voices already taken. The old cast is read
    only when a draft is needed (``cast`` None). ``stage``: the life stage's profile (VS-1).
    ``display`` (CD-103): the name a new draft is shown by, when it is not ``name`` (its key's)."""
    runs = get_rc3_run_service()
    master = voice_bible.match_master(name, masters)
    key = voice_bible.character_key(name, master, stage)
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
    split = stage is not None or (stages_on() and voice_bible.staged(entity))
    # VS-5: the cast and master voices were picked for the main, present-day character: on a staged
    # character they seed only the oldest stage. Younger stages and the unknown-age base draw a pool voice.
    named_ok = not split or (stage is not None and stage == voice_bible.stages(entity)[-1])
    if cast is None:
        cast = await _cast(project_id)
    if named_ok and cast.get(name):
        voice_id, source = cast[name], voice_bible.SOURCE_CAST
    elif named_ok and master and master.get("voiceId"):
        voice_id, source = master["voiceId"], voice_bible.SOURCE_MASTER
    else:
        used = voice_bible.used_voices(profiles) | set(cast.values())
        voice_id, source = pick_voice(name, gender, used), voice_bible.SOURCE_POOL
    if stage is not None:
        variants: list[str] | None = voice_bible.stage_variants(entity, stage)
    elif split:
        variants = []  # VS-4: the base profile of a staged character speaks only for unknown ages
    else:
        variants = None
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
        stage=stage,
        variants=variants,
    )
    if display and display != name:
        draft["displayName"] = display
        draft["names"] = [display, *(n for n in draft["names"] if n != display)]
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
    # Phase 0 P0C-SW-2: the series the job's check recorded (``rc3_job_access.may_run``); a link changed since is
    # refused (``SeriesLinkChanged``, the job fails) before any master or profile is read.
    match_checked_series(project_id, series_id)
    masters = await load_masters(series_id)
    profiles = await runs.list_voice_profiles(project_id)
    out: dict[str, dict[str, Any] | None] = {}
    for speaker in speakers:
        entity = voice_bible.entity_for(glossary, speaker)
        name = str((entity or {}).get("name") or "").strip() or speaker
        key = voice_bible.character_key(name, voice_bible.match_master(name, masters), speaker_stage(entity, speaker))
        out[speaker] = voice_bible.find_profile(profiles, key, speaker, name)
    return out


async def resolve(project_id: str, speaker: str) -> Choice | None:
    """The speaker's profile voice (a new draft if needed), or None on any error."""
    try:
        runs = get_rc3_run_service()
        glossary = await _glossary(project_id)
        series_id = (await runs.get_project(project_id) or {}).get("seriesId")
        # Phase 0 P0C-SW-2: the series the job's check recorded (``rc3_job_access.may_run``); a link changed since is
        # refused before any master or profile is read: no voice is picked or drafted (None, the caller's fallback).
        match_checked_series(project_id, series_id)
        masters = await load_masters(series_id)
        profiles = await runs.list_voice_profiles(project_id)
        entity = voice_bible.entity_for(glossary, speaker)
        name = str((entity or {}).get("name") or "").strip() or speaker
        profile, _ = await ensure_profile(
            project_id, speaker=speaker, entity=entity, name=name, masters=masters, profiles=profiles,
            stage=speaker_stage(entity, speaker),
        )
        voice_id = (profile.get("voice") or {}).get("providerVoiceId")
        if not voice_id:
            return None
        return Choice(voice_id, profile_ref(profile))
    except Exception:
        logger.warning("[RC3-VOICES] could not resolve the Voice Bible voice of %s", speaker, exc_info=True)
        return None


async def seed_all(project_id: str, run: dict[str, Any] | None = None) -> dict[str, Any]:
    """A draft profile for every glossary character that has none. No paid call.

    VS-1: with the switch on, a staged character gets one draft per life stage, and a base draft
    only when one of its glossary variants has no known age (VS-4).

    CD-103: with ``run`` (the page's run), also every speaker its script adds that the glossary
    does not list (``draft_script_voices``), each counted as a character.

    ``{"created": [keys], "existing": n, "characters": n}``.
    """
    runs = get_rc3_run_service()
    glossary = await _glossary(project_id)
    series_id = (await runs.get_project(project_id) or {}).get("seriesId")
    match_checked_series(project_id, series_id)  # Phase 0 P0-4i (SR-30): the series the route checked
    masters = await load_masters(series_id)
    profiles = await runs.list_voice_profiles(project_id)
    cast = await _cast(project_id)
    entities = voice_bible.character_entities(glossary)
    created: list[str] = []
    ensured = 0
    for entity in entities:
        ids = voice_bible.variant_ids(entity)
        name = str(entity.get("name") or "").strip() or ids[0]
        if stages_on() and voice_bible.staged(entity):
            plan: list[tuple[str | None, str]] = [
                (stage, voice_bible.stage_variants(entity, stage)[0]) for stage in voice_bible.stages(entity)
            ]
            unknown = [v for v in ids if voice_bible.stage_of(entity, v) is None]
            if unknown:
                plan.append((None, unknown[0]))
        else:
            plan = [(None, ids[0])]
        for stage, speaker in plan:
            profile, is_new = await ensure_profile(
                project_id,
                speaker=speaker,
                entity=entity,
                name=name,
                masters=masters,
                profiles=profiles,
                cast=cast,
                stage=stage,
            )
            ensured += 1
            if is_new:
                created.append(profile.get("characterKey"))
    speakers = 0
    if run is not None:
        made, speakers = await _script_drafts(project_id, run, glossary, masters, profiles, cast, None)
        created += made
        ensured += speakers
    return {"created": created, "existing": ensured - len(created), "characters": len(entities) + speakers}


async def _script_drafts(
    project_id: str,
    run: dict[str, Any],
    glossary: Any,
    masters: list[dict[str, Any]],
    profiles: list[dict[str, Any]],
    cast: dict[str, str] | None,
    only: list[str] | None,
) -> tuple[list[str], int]:
    """CD-103: (the keys of the drafts made, how many speakers were seen) for the speakers of the
    run's script that the glossary does not list (``only``: those of them only), each found as
    ``lookup`` finds a speaker, or drafted with the story pack's name, gender and life stage."""
    script = run.get("script") if isinstance(run, dict) else None
    story_pack = run.get("storyPack") if isinstance(run, dict) else None
    speakers = [s for s in script_characters.script_only_speakers(script, glossary) if only is None or s in only]
    made: list[str] = []
    for speaker in speakers:
        entity = script_characters.voice_entity(story_pack, speaker)
        profile, is_new = await ensure_profile(
            project_id, speaker=speaker, entity=entity, name=speaker, masters=masters, profiles=profiles,
            cast=cast, display=entity["name"] or None,
        )
        if is_new:
            made.append(profile.get("characterKey"))
    return made, len(speakers)


async def draft_script_voices(project_id: str, run: dict[str, Any] | None, only: list[str] | None = None) -> list[str]:
    """CD-103: a draft profile for every speaker of the run's script that the glossary does not list
    and that has no profile yet (``only``: of those speakers only). The keys of the drafts made. No
    paid call. Read nothing more when no such speaker is asked about."""
    runs = get_rc3_run_service()
    glossary = await _glossary(project_id)
    wanted = [s for s in script_characters.script_only_speakers((run or {}).get("script"), glossary)
              if only is None or s in only]
    if not wanted:
        return []
    series_id = (await runs.get_project(project_id) or {}).get("seriesId")
    match_checked_series(project_id, series_id)  # Phase 0 P0C-SW-2 / P0-4i: the series the caller's check recorded
    masters = await load_masters(series_id)
    profiles = await runs.list_voice_profiles(project_id)
    made, _ = await _script_drafts(project_id, run or {}, glossary, masters, profiles, None, wanted)
    return made


async def master_profile(project_id: str, master_id: str) -> dict[str, Any]:
    """The profile of a series master (Pipeline A's card picker), created as a draft if missing.

    Raises ``voice_bible.Refused`` when the project has no series or the master is unknown.
    """
    runs = get_rc3_run_service()
    series_id = (await runs.get_project(project_id) or {}).get("seriesId")
    match_checked_series(project_id, series_id)  # Phase 0 P0-4i (SR-30): the series the route checked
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
