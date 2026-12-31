"""Audio V1 (intent rc3-voices-have-no-identity): the Voice Bible at render time, and seeding.

``resolve`` gives a speaker's profile voice, creating a **draft** profile when the character has
none. The draft's voice comes from the batch 8 cast, else the series master's ``voiceId``
(Pipeline A), unless that is a retired premade, else the pool by gender and age, avoiding voices the Bible already uses. Nothing is approved here.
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

Fix passes (03-review.md CD103R-Medium-1, 05-spot-check.md CD103R-FP-High-1 / FP-Medium-1): a script speaker joins an
existing voice only by the owner's decision in Step 3 (``_script_resolution``): its record holds its ID together with
other IDs, and one profile serves those IDs (for a person with a voice per stage, the stage of the speaker's record
state). Its ID is then added to that profile, as a found profile's use is noted. Every other script speaker gets a draft
of its own: one the owner made a new person, and one with no Step 3 decision (never joined by a name, generic or not,
and never widening a profile). A draft that may be a known person (its name is a voice's or a glossary person's, or its
record's people have no single voice) says so (``mayBeSameAs``: names, for the page). Only a speaker whose record is a
glossary person with no voice at all yet stays missing: the seed makes that voice first, then joins it. Step 3 on but
unreadable: no script draft at all. A script draft is never matched to a series master (CD103R-Low-4), never shows its
raw ID as its name (CD103R-Low-7) and is marked ``scriptOnly`` (the page's "may not fit this age" mark, builder R-1).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.core import rc3_script_characters as script_characters
from app.core import rc3_step3_access as step3_access
from app.core import rc4_record_voice, voice_bible
from app.core.series_link import match_checked_series
from app.core.voice_assignment import is_retired_voice, pick_voice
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


def voice_stage(entity: dict[str, Any] | None, speaker: str | None, facts: dict[str, Any] | None) -> str | None:
    """CC-7: the life stage whose profile speaks for ``speaker``, the one rule ``resolve`` (the voice that speaks) and
    ``lookup`` (the plan's voice gate) share (review H-1). ``speaker_stage``, except that a staged speaker takes its
    approved Step 3 record state's age category (``facts``) when the character already has a profile stage of that age
    in the glossary; an age the glossary has no stage for never names a new profile."""
    stage = speaker_stage(entity, speaker)
    age = (facts or {}).get("ageCategory")
    if stage is not None and age in voice_bible.stages(entity):
        return age
    return stage


async def speaker_stages(project_id: str, speakers: Any) -> dict[str, str | None]:
    """CC-7 (Phase B review L-5): for each speaker, the life stage whose Voice Bible profile speaks (``voice_stage``, with
    the current job's record facts, ``rc4_record_voice.of``), from one glossary read. None: the character's one profile
    speaks (a character with one stage, stages off, an unknown age, or a record age the glossary has no stage for).
    Raises when the glossary cannot be read (the caller says so)."""
    glossary = await _glossary(project_id)
    return {s: voice_stage(voice_bible.entity_for(glossary, s), s, rc4_record_voice.of(s)) for s in speakers}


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
    script_name: str | None = None,
    same_as: list[str] | None = None,
    gender: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """(profile, created). Finds the character's profile or creates its draft; ``profiles`` gains
    the new one so a loop over characters sees the voices already taken. The old cast is read
    only when a draft is needed (``cast`` None). ``stage``: the life stage's profile (VS-1).
    ``script_name`` (CD-103): a script-only speaker's draft, shown by this name ("" when the story
    pack gives none: the page then says "an unnamed person", never the ID), marked ``scriptOnly``;
    ``same_as``: who it may be (``mayBeSameAs``, for the PD to check before approving).
    ``gender`` (CC-7, ``rc4_record_voices_enabled``): the speaker's approved Step 3 gender, which then picks a new draft's
    pool voice and is its ``genderPresentation`` in place of the glossary's; None: the glossary's, as before."""
    runs = get_rc3_run_service()
    master = voice_bible.match_master(name, masters)
    key = voice_bible.character_key(name, master, stage)
    profile = _find_profile(profiles, key, speaker, name, entity)
    if profile:
        union = voice_bible.usage_union(profile, speaker, name, project_id)
        if union:
            try:
                await runs.note_voice_profile_use(project_id, profile["docId"], union)
            except Exception:
                logger.warning("[RC3-VOICES] could not note a use of %s", key, exc_info=True)
        return profile, False

    # CC-7 (review M-2): a draft made inside a job that carries the speakers' record facts (the plan's gate drafting a
    # script speaker, a measurement) takes the record's gender too; outside one (the Voice Bible page), as before.
    approved_gender = gender or (rc4_record_voice.of(speaker) or {}).get("gender")
    gender = approved_gender or voice_bible.entity_gender(entity, speaker)
    split = stage is not None or (stages_on() and voice_bible.staged(entity))
    # VS-5: the cast and master voices were picked for the main, present-day character: on a staged
    # character they seed only the oldest stage. Younger stages and the unknown-age base draw a pool voice.
    named_ok = not split or (stage is not None and stage == voice_bible.stages(entity)[-1])
    if cast is None:
        cast = await _cast(project_id)
    # A retired premade never seeds a new draft; a profile that already has one keeps it, marked, for the PD to change.
    if named_ok and cast.get(name) and not is_retired_voice(cast[name]):
        voice_id, source = cast[name], voice_bible.SOURCE_CAST
    elif named_ok and master and master.get("voiceId") and not is_retired_voice(master["voiceId"]):
        voice_id, source = master["voiceId"], voice_bible.SOURCE_MASTER
    else:
        used = voice_bible.used_voices(profiles) | set(cast.values())
        # The approved Step 3 age before the glossary's; a character of several ages with one voice gets its present day's.
        approved_age = None if voice_bible.staged(entity) else (rc4_record_voice.of(speaker) or {}).get("ageCategory")
        age = stage or approved_age or voice_bible.entity_age(entity)
        voice_id, source = pick_voice(name, gender, used, age=age), voice_bible.SOURCE_POOL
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
    if approved_gender:
        draft["traits"] = {**(draft.get("traits") or {}), "genderPresentation": approved_gender}
    if script_name is not None:
        draft["displayName"] = script_name
        draft["names"] = [script_name] if script_name else []
        draft["scriptOnly"] = True
        if same_as:
            draft["mayBeSameAs"] = list(same_as)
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
        # CC-7 (review H-1): the stage the voice that speaks is found by (``resolve``), from the job's record facts.
        stage = voice_stage(entity, speaker, rc4_record_voice.of(speaker))
        key = voice_bible.character_key(name, voice_bible.match_master(name, masters), stage)
        out[speaker] = _find_profile(profiles, key, speaker, name, entity)
    return out


async def resolve(project_id: str, speaker: str, facts: dict[str, Any] | None = None) -> Choice | None:
    """The speaker's profile voice (a new draft if needed), or None on any error.

    CC-7 (``facts``, the speaker's approved Step 3 voice facts, ``rc4_record_voice``): a staged character's life stage is
    the age category of the speaker's record state where the glossary has that stage (``voice_stage``, shared with the
    gate's ``lookup``), and a new draft takes the record's gender. Without them, as before."""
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
        stage = voice_stage(entity, speaker, facts)
        extra: dict[str, Any] = {}
        if facts and facts.get("gender"):
            extra["gender"] = facts["gender"]
        profile, _ = await ensure_profile(
            project_id, speaker=speaker, entity=entity, name=name, masters=masters, profiles=profiles,
            stage=stage, **extra,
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
    if run is None:
        return {"created": created, "existing": ensured - len(created), "characters": len(entities)}
    done = await _script_drafts(project_id, run, glossary, profiles, cast, None)
    created += done.made
    # CD-103 second fix pass (FP-Low-3): a script speaker counts as existing only when a voice speaks for it
    ensured += len(done.made) + len(done.joined) + done.own
    return {"created": created, "existing": ensured - len(created), "characters": len(entities) + done.seen,
            "unresolved": done.seen - len(done.made) - len(done.joined) - done.own}


_SCOPE_CODES = frozenset({"SERIES_GATE_CLOSED", "NO_PROJECT", "SERIES_ID", "SCOPE_MOVED", "PIN_STORED"})


def _step3_store() -> Any:
    """The Step 3 store on the server's Firestore client, made only for the package's entry point."""
    from app.services import rc3_step3_store
    from app.services.firestore import get_db

    return rc3_step3_store.Rc3Step3Store(get_db())


async def _step3_held(project_id: str, script: Any) -> dict[str, dict[str, list[str]]] | None:
    """CD-103 fix pass: for each script ID the episode's Step 3 links hold, the other IDs its record
    holds (``others``) and those of them at the same state of it (``sameState``). Read through the package's entry point only (``build_for_episode``, A19-D7: the store
    is made for it and never read here), with the run's script and no paragraphs. {} when Step 3 is
    off for the project (the shared rule, asked before a store is made) or the Store keeps its
    records out of reach (a series scope); None when they should be there and could not be read."""
    from app.core import rc3_step3_package as package
    from app.core import rc4_cast_context

    settings = get_settings()
    if not step3_access.enabled(settings) or not step3_access.opted_in(project_id, settings):
        return {}
    # Phase B review L-2: inside a job that already built the package (its one-package memo), the links are that build's,
    # the records the job was checked against and its other readers use; otherwise a build of their own, as before.
    kept = rc4_cast_context.memo_built(project_id)
    try:
        built = kept if kept is not None else await package.build_for_episode(
            _step3_store(), f"projects/{project_id}", script=script, paragraphs=[])
    except package.PackageError as err:  # OFF and NOT_OPTED_IN cannot come after the check above
        logger.warning("[RC3-VOICES] no script voice drafted in %s: the Step 3 package was refused (%s)", project_id,
                       err.code)
        return None
    except ValueError as err:
        if getattr(err, "code", None) in _SCOPE_CODES:
            return {}
        logger.warning("[RC3-VOICES] no script voice drafted in %s: Step 3 refused the read", project_id,
                       exc_info=True)
        return None
    except Exception:
        logger.warning("[RC3-VOICES] no script voice drafted in %s: Step 3 could not be read", project_id,
                       exc_info=True)
        return None
    lookup = built["lookup"]
    by_record: dict[str, list[str]] = {}
    for script_id, entry in lookup.items():
        by_record.setdefault(entry["recordKey"], []).append(script_id)
    return {script_id: {"others": [o for o in ids if o != script_id],
                        "sameState": [o for o in ids if o != script_id and lookup[script_id]["stateKey"] is not None
                                      and lookup[o]["stateKey"] == lookup[script_id]["stateKey"]]}
            for ids in by_record.values() for script_id in ids}


def _find_profile(profiles: list[dict[str, Any]], key: str, speaker: str | None, name: str | None,
                  entity: dict[str, Any] | None) -> dict[str, Any] | None:
    """``voice_bible.find_profile``; and for a speaker no glossary entity lists (CD-103 second fix
    pass), the one stage profile its ID was joined to (a stage profile answers its own key only,
    VS-1, so the fallbacks never return it for a glossary speaker)."""
    found = voice_bible.find_profile(profiles, key, speaker, name)
    if found is None and entity is None and speaker:
        staged = [p for p in profiles
                  if voice_bible.is_stage_key(p.get("characterKey")) and speaker in (p.get("variantIds") or [])]
        if len(staged) == 1:
            return staged[0]
    return found


def _shown(profile: dict[str, Any]) -> str:
    return str(profile.get("displayName") or next(iter(profile.get("names") or []), ""))


def _unique(names: list[str]) -> list[str]:
    return [n for n in dict.fromkeys(names) if n]


def _script_resolution(speaker: str, name: str, glossary: Any, profiles: list[dict[str, Any]],
                       held: dict[str, dict[str, list[str]]]) -> tuple[str, Any]:
    """What a script-only speaker's voice is (CD-103 fix passes). ``("own", p)``: a profile already
    speaks for this ID. ``("join", p)``: the owner said in Step 3 that it is a known person (its
    record holds other IDs) and one profile serves them: the base profile, else the stage profile of
    the speaker's record state. ``("missing", None)``: its record's glossary people have no voice
    yet (the seed makes it, then joins). ``("draft", names)``: a draft of its own, with who it may be
    (``mayBeSameAs``; [] when nothing suggests anyone). Never a join by name (FP-High-1): the owner's
    "new" (a record of its own) is a draft, and so is a speaker with no Step 3 decision."""
    if any(p.get("characterKey") == f"{voice_bible.KEY_NAME}{speaker}" or speaker in (p.get("variantIds") or [])
           for p in profiles):
        own = next(p for p in profiles if p.get("characterKey") == f"{voice_bible.KEY_NAME}{speaker}"
                   or speaker in (p.get("variantIds") or []))
        return "own", own
    if speaker in held:
        others, same = held[speaker]["others"], held[speaker]["sameState"]
        if not others:
            return "draft", []  # the owner made it a new person
        base = [p for p in profiles if not voice_bible.is_stage_key(p.get("characterKey"))
                and set(p.get("variantIds") or []) & set(others)]
        if len(base) == 1:
            return "join", base[0]
        staged = [p for p in profiles if voice_bible.is_stage_key(p.get("characterKey"))]
        stage = [p for p in staged if set(p.get("variantIds") or []) & set(same)]
        if not base and len(stage) == 1:
            return "join", stage[0]
        serving = base + [p for p in staged if set(p.get("variantIds") or []) & set(others)]
        people = [e for e in voice_bible.character_entities(glossary) if set(voice_bible.variant_ids(e)) & set(others)]
        if not serving and people:
            return "missing", None
        return "draft", _unique([*(_shown(p) for p in serving), *(str(e.get("name") or "") for e in people)])
    needle = voice_bible._norm(name)
    if not needle:
        return "draft", []
    named = [_shown(p) for p in profiles
             if needle in {voice_bible._norm(n) for n in [p.get("displayName"), *(p.get("names") or [])] if n}]
    people = [str(e.get("name") or "") for e in voice_bible.character_entities(glossary)
              if voice_bible._norm(e.get("name")) == needle]
    return "draft", _unique([*named, *people])


@dataclass
class ScriptVoices:
    """What the script drafts did: the keys drafted, the keys joined, how many already had a voice
    (``own``), and how many speakers were seen."""

    made: list[str]
    joined: list[str]
    own: int
    seen: int


async def _script_drafts(
    project_id: str,
    run: dict[str, Any],
    glossary: Any,
    profiles: list[dict[str, Any]],
    cast: dict[str, str] | None,
    only: list[str] | None,
) -> ScriptVoices:
    """CD-103: the voices of the speakers of the run's script that the glossary does not list
    (``only``: those of them only), each resolved first (``_script_resolution``): joined to the
    known person's voice by the owner's Step 3 decision, or drafted with the story pack's name,
    gender and life stage, who it may be, and no series master (CD103R-Low-4)."""
    named = script_characters.script_only_speakers(run.get("script"), glossary)
    speakers = [s for s in named if only is None or s in only]
    done = ScriptVoices(made=[], joined=[], own=0, seen=len(speakers))
    if not speakers:
        return done
    held = await _step3_held(project_id, run.get("script"))
    if held is None:
        return done
    runs = get_rc3_run_service()
    for speaker in speakers:
        entity = script_characters.voice_entity(run.get("storyPack"), speaker)
        how, found = _script_resolution(speaker, entity["name"], glossary, profiles, held)
        if how == "own":
            done.own += 1
        elif how == "join":
            try:  # as a found profile's use is noted (``ensure_profile``); not noted: the speaker stays missing
                await runs.note_voice_profile_use(
                    project_id, found["docId"], voice_bible.usage_union(found, speaker, None, project_id))
            except Exception:
                logger.warning("[RC3-VOICES] could not add %s to %s", speaker, found.get("characterKey"),
                               exc_info=True)
                continue
            done.joined.append(found.get("characterKey"))
        elif how == "draft":
            draft, is_new = await ensure_profile(
                project_id, speaker=speaker, entity=entity, name=speaker, masters=[], profiles=profiles,
                cast=cast, script_name=entity["name"], same_as=found,
            )
            if is_new:
                done.made.append(draft.get("characterKey"))
    return done


async def draft_script_voices(project_id: str, run: dict[str, Any], only: list[str]) -> list[str]:
    """CD-103: a voice for each speaker of ``only`` that the run's script names and the glossary
    does not list, and that has no profile yet: the profile of the known person it is, else a
    draft of its own (``_script_drafts``). The keys of the profiles made or joined. No paid call.
    Read nothing more when no such speaker is asked about."""
    runs = get_rc3_run_service()
    glossary = await _glossary(project_id)
    wanted = [s for s in script_characters.script_only_speakers(run.get("script"), glossary) if s in only]
    if not wanted:
        return []
    series_id = (await runs.get_project(project_id) or {}).get("seriesId")
    match_checked_series(project_id, series_id)  # Phase 0 P0C-SW-2 / P0-4i: the series the caller's check recorded
    profiles = await runs.list_voice_profiles(project_id)
    done = await _script_drafts(project_id, run, glossary, profiles, None, wanted)
    return [*done.made, *done.joined]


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
