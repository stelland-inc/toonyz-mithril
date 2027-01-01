"""RC3 side of the lip-sync stage (#1009 R1, R4, R11-R13, R16-R20; #1030 R1-R3).

Two paths, chosen per clip by ``prepare`` (merge of integration/rc4-redesign with sandbox, owner decision
2026-11-24). With none of the RC4 audio switches on (``rc3_audio_fixes_enabled``,
``rc3_dialogue_director_enabled``, ``rc3_voice_delivery_enabled``): the #1030 path. Every spoken line
ships; a shot with one known speaker is lip-synced, any other shot muxes every line's
``eleven_multilingual_v2`` read, sped up by at most 1.15x (#1030 D6). With one of them on: the RC4 path
below (owner decision R1, audio V0-V6).

RC4 path:

Glue between `rc3_clip_generation.py` and the shared `lipsync_dialogue.run_lipsync`. The clip
handler stays orchestration; this module owns the line (script beats, voice, tag), the ElevenLabs
audio and its caches, the Seedance reference, the duration fit check, and what ships when the
check fails (the line's own eleven_v3 take laid over the render, then silence if even that breaks).

Owner decision R1 (2026-11-18): a shipped RC3 line is never an ``eleven_multilingual_v2`` read. A line whose
take could not be prepared carries no text to lay (``prepare_failed``), and the clip handler stops before
Seedance; ``plain_mux`` lays a take and never synthesizes. ``v2_line`` stays for the Seedance reference
of the legacy mode (one-take off), which is never shipped, and for Pipeline A's trailer.

Nothing here books credits itself. Callers pass ``on_tts(character_count)``, which fires only when
ElevenLabs audio is freshly synthesized (a cache hit costs nothing); the RC3 clip handler books it
on the ledger (#1014). ``None`` books nothing, as ``trailer_lipsync`` relies on.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.core import (
    dialogue_mux,
    lipsync_warp,
    pronunciation,
    rc3_dialogue,
    rc3_scene_graph,
    rc3_vocal_state,
    rc3_voice_performance,
    rc3_voices,
    rc4_line_acting,
    rc4_record_voice,
    rc4_voice_melody,
    rc4_voice_sync,
    speech_language,
    story_identity,
    voice_bible,
)
from app.core.rc3_script import UNKNOWN_SPEAKER
from app.core.rc3_voices import NARRATOR_VOICE_ID
from app.core.voice_assignment import (
    glossary_genders,
    glossary_identities,
    pick_voice,
    voice_for_speaker,
)
from app.prompts.rc3_performance_lexicon import tts_tag
from app.services import alignment
from app.services.firestore import get_id_converter_service, get_rc3_run_service
from app.services.s3 import get_video_url, upload_video
from app.services.stt import transcribe_words
from app.services.tts import ELEVENLABS_MODEL_ID, ELEVENLABS_V3_MODEL_ID, synthesize_dialogue
from app.workers.handlers.lipsync_dialogue import LineAudio, LipsyncParams, Media

logger = logging.getLogger(__name__)

OnTts = Callable[[int], Awaitable[None]]
# Seconds of audio sent to STT or alignment, for the ledger (#1057 stage 7 follow-up).
OnStt = Callable[[float], Awaitable[None]]

REASON_NO_VOICE = "no_voice"
REASON_NO_KEY = "no_key"
REASON_PREPARE_FAILED = "prepare_failed"
# ElevenLabs rejected the key (401/403). Kept apart from prepare_failed so the PD sees the cause,
# and no plain mux is tried: it calls the same service with the same key.
REASON_AUTH_FAILED = "auth_failed"
# Audit P0.1 (VOX-13): the account is out of characters. ElevenLabs answers 401 for this too, so it
# was reported as a rejected key.
REASON_QUOTA = "quota_exceeded"
# Reasons that hold for the whole account, not this line: every later clip would fail the same way.
ACCOUNT_REASONS = (REASON_AUTH_FAILED, REASON_QUOTA)

_AUTH_MARKERS = ("error 401", "error 403", "invalid_api_key", "unauthorized")


def is_auth_error(exc: BaseException) -> bool:
    """True when the TTS call failed because the key was rejected, not because of the line."""
    status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
    if status in (401, 403):
        return True
    message = str(exc).lower()
    return any(marker in message for marker in _AUTH_MARKERS)

# Seedance rejects a reference audio shorter than 1.8s (r2v); pad the copy it receives.
MIN_REFERENCE_AUDIO_S = 1.8
REFERENCE_PAD_TARGET_S = 2.0


@dataclass
class VoicedLine:
    """One line as it is spoken: its text and the voice that says it (narrator for unknown)."""

    beat_id: str
    text: str
    speaker: str | None
    voice_id: str


@dataclass
class Prepared:
    """Everything the render loop and the fallback need for one clip."""

    text: str
    speaker: str
    beats: list[dict]
    voice_id: str
    tag: str
    line: LineAudio
    reference_url: str
    # Audio V0: the line's spoken language ({primary, secondary}), with the fixes gate.
    language: dict | None = None
    # Audio V1: the Voice Bible profile that spoke ({key, docId, version, status, model}).
    voice_profile: dict | None = None
    # Audio V2: the compiled delivery (tagged text, settings, seed), with the performance gate.
    delivery: dict | None = None
    # Audio V3: TTS options for the v2 reference and fallback line (the pronunciation dictionary).
    v2_options: dict | None = None
    # Audio V6: the job's other lines, laid after the lip-synced one (``rc3_dialogue.job_lines``).
    extras: list | None = None


@dataclass
class MuxOnly:
    """#1030 D7: several speakers or an unknown one. Every line muxed, not lip-synced."""

    reason: str
    lines: list[VoicedLine]
    # The D6 factor the clip's length needs (1.0 = none); the mux re-derives it on the clip.
    speedup: float = 1.0


@dataclass
class Skipped:
    """Lip-sync not attempted. `text`/`voice_id` (or `lines`) are set when a mux is possible."""

    reason: str
    text: str | None = None
    voice_id: str | None = None
    # Set for line_too_long: the measured line and the limit it missed, in seconds.
    line_sec: float | None = None
    limit_sec: float | None = None
    # Audio V3: TTS options for the plain mux line (the pronunciation dictionary).
    v2_options: dict | None = None
    # Audio V6: every line of a job none of whose lines is lip-synced, laid in order.
    layers: list | None = None
    # Audit P3.1: the v3 take already paid for (line_too_long), laid instead of a flat v2 read.
    # Owner decision R1: set for line_too_long in every mode; the only line a Skipped can lay.
    take: LineAudio | None = None
    # Owner decision R1: what failed when the take could not be prepared (prepare_failed), for the stop message.
    error: str | None = None
    # Owner decision R3: who spoke a line_too_long take, with the Voice Bible profile (``lipsyncVoice``).
    speaker: str | None = None
    voice_profile: dict | None = None
    # #1030: the lines to mux; `speedup` None = the dialogue cannot fit (D6: stop before render).
    lines: list[VoicedLine] | None = None
    speedup: float | None = 1.0

    def mux_lines(self) -> list[VoicedLine]:
        """The lines the #1030 plain mux lays down: ``lines``, else the single ``text`` line."""
        if self.lines:
            return self.lines
        if self.text and self.voice_id:
            return [VoicedLine("", self.text, None, self.voice_id)]
        return []


@dataclass
class Measure:
    """What a shot's dialogue measures (#1030 D3): the v3 line (lipsync) and every v2 line."""

    mode: str
    lines: list[VoicedLine]
    v3: LineAudio | None
    v3_sec: float | None
    v2_paths: list[str]
    v2_secs: list[float]
    # Every dialogue beat the shot speaks (a lipsync shot speaks them as one joined line).
    beat_ids: list[str] = field(default_factory=list)

    @property
    def need_sec(self) -> float:
        return rc3_dialogue.dialogue_need(self.mode, self.v3_sec, self.v2_secs)


def rc4_audio() -> bool:
    """True when the clip takes the RC4 path (R1, V0-V6), not #1030's: always, unless the #1030 switch is on (owner
    decision 2026-11-24, merge of integration/rc4-redesign); with it on, still when any RC4 audio switch is on."""
    settings = get_settings()
    return bool(
        not settings.rc3_dialogue_1030_enabled
        or settings.rc3_audio_fixes_enabled
        or settings.rc3_dialogue_director_enabled
        or settings.rc3_voice_delivery_enabled
    )


def delivery_override(plan_doc: dict[str, Any], plan_job: dict[str, Any]) -> str | None:
    """The PD's tag for this job: ``plan_doc.dialogueDelivery[job_id]`` (D6)."""
    return ((plan_doc.get("dialogueDelivery") or {}).get(plan_job.get("job_id"))) or None


def line_direction(plan_doc: dict[str, Any], plan_job: dict[str, Any], beats: list[dict] | None) -> dict | None:
    """Audit P3.1: the PD's direction for this line: the job's tag, then each of the line's beats'
    own ``plan_doc.lineDirection[beatId]`` (``{tag, loudness, pace}``)."""
    out: dict[str, Any] = {}
    override = delivery_override(plan_doc, plan_job)
    if override:
        out["tag"] = override
    lines = (plan_doc or {}).get("lineDirection") or {}
    for beat in beats or []:
        own = lines.get(beat.get("id")) or {}
        out.update({k: v for k, v in own.items() if k in ("tag", "loudness", "pace") and v})
    return out or None


def take_digest(audio: bytes) -> str:
    """Audit P3.1: what identifies a take: the digest of its audio."""
    import hashlib

    return hashlib.sha256(audio).hexdigest()[:32]


def take_record(take: LineAudio | None, delivery: dict | None) -> dict[str, Any]:
    """Audit P3.1: which take the clip carries (``lipsyncTake``): the v3 take, or a flat v2 read."""
    if take is None:
        return {"source": "flat", "model": ELEVENLABS_MODEL_ID, "digest": None, "deliveryKey": None}
    return {"source": "take", "model": ELEVENLABS_V3_MODEL_ID, "digest": take_digest(take.audio),
            "deliveryKey": (delivery or {}).get("key")}


def take_timing(take: LineAudio, beats: list[dict], onset_sec: float) -> list[dict]:
    """Audit P3.1: ``dialogueTiming`` of a take laid at ``onset_sec``, from its own words (no STT)."""
    shifted = [{**w, "start": w["start"] + onset_sec, "end": w["end"] + onset_sec} for w in take.words]
    return lipsync_warp.beat_timing(beats, shifted)


def performance_tag(direction_doc: dict[str, Any], plan_job: dict[str, Any], speaker: str) -> str | None:
    """Batch 7: the speaker's nuance in this shot as a v3 tag word (with the performance gate)."""
    settings = get_settings()
    if not (settings.rc3_performance_enabled and settings.rc3_scene_graph_enabled):
        return None
    shot_id = next(iter(plan_job.get("shot_ids") or []), None)
    performance = rc3_scene_graph.performance_of(direction_doc, shot_id, speaker) if shot_id else None
    if not performance:
        return None
    return tts_tag(performance.get("nuance") or performance.get("end_nuance"), performance.get("intensity"))


async def cast_voice(project_id: str, speaker: str, gender: str | None, hashed: str) -> str:
    """Batch 8: the speaker's series voice, cast on first use; the hashed voice on any error.

    The cast is kept per character identity (the glossary entity's name), so age variants share
    a voice; a new identity gets the first voice of its gender the cast does not use yet.
    """
    try:
        glossary = ((await get_id_converter_service().get_data(project_id)) or {}).get("glossary")
        identity = glossary_identities(glossary).get(speaker) or speaker
        runs = get_rc3_run_service()
        cast = await runs.list_cast_voices(project_id)
        if identity in cast:
            return cast[identity]
        # One voice for every age of the character: the one of its present day, the oldest age the glossary knows. A
        # character of one age: the approved Step 3 age before the glossary's, as the Voice Bible's draft.
        entity = voice_bible.entity_for(glossary, speaker)
        approved = None if voice_bible.staged(entity) else (rc4_record_voice.of(speaker) or {}).get("ageCategory")
        age = approved or voice_bible.entity_age(entity)
        choice = pick_voice(identity, gender, set(cast.values()), age=age)
        return await runs.claim_cast_voice(project_id, identity, choice, gender)
    except Exception:
        logger.warning("[RC3-LIPSYNC] could not cast a series voice for %s", speaker, exc_info=True)
        return hashed


async def pronunciation_locators(project_id: str) -> list[dict]:
    """Audio V3: the series dictionary's last synced version for TTS ([] without the gate, before a
    sync, or on any error)."""
    if not get_settings().rc3_voice_language_enabled:
        return []
    try:
        return pronunciation.locators(await get_rc3_run_service().get_lexicon(project_id))
    except Exception:
        logger.warning("[RC3-LIPSYNC] could not read the pronunciation lexicon of %s", project_id, exc_info=True)
        return []


async def voice_plan(
    project_id: str, text: str, voice_id: str, profile: dict | None
) -> tuple[str, dict | None, dict | None, dict | None]:
    """Audio V3: ``(voice, language, v3 options, v2 options)`` for a line.

    With the language gate: the line's language (a line with no letters takes the character's
    primary language; romanised Korean is flagged), the character's voice for that language when
    the Voice Bible has one, ``language_code`` for a line in one language, and the dictionary for
    both models. Without it: V0's language with its gate, and no options.
    """
    settings = get_settings()
    if not settings.rc3_voice_language_enabled:
        return voice_id, (speech_language.detect(text) if settings.rc3_audio_fixes_enabled else None), None, None
    language = speech_language.resolve_line(text, (profile or {}).get("primaryLanguage"))
    voice_id = ((profile or {}).get("languageVoices") or {}).get(language.get("primary")) or voice_id
    locators = await pronunciation_locators(project_id)
    v3 = {k: v for k, v in (("language_code", speech_language.tts_language_code(language)),
                             ("dictionaries", locators)) if v}
    return voice_id, language, v3 or None, ({"dictionaries": locators} if locators else None)


def _options_tag(tag: str, options: dict | None) -> str:
    """The cache tag with V3's options folded in, so a new dictionary version is a new line."""
    return f"{tag}|{json.dumps(options, sort_keys=True)}" if options else tag


def line_delivery(
    direction_doc: dict[str, Any],
    plan_job: dict[str, Any],
    speaker: str,
    text: str,
    voice_id: str,
    profile: dict | None,
    direction: dict | None = None,
    perf2: bool = False,
    beats: list[dict] | None = None,
    plan_doc: dict[str, Any] | None = None,
) -> rc3_voice_performance.Delivery | None:
    """Audio V2: the line's compiled delivery with its gate (and the batch 4 performance gate),
    else None. The PD's delivery tag is checked by the caller and wins.

    ``perf2`` (audit P3.1): the PD's ``direction`` steers the compiled line, and the speaker's
    voice-only states join it. ``beats`` (the lines the take says) and ``plan_doc``: with rc4_line_acting_enabled each line
    is directed by itself, from its own approved acting note (``rc4_line_acting``)."""
    settings = get_settings()
    if not (
        settings.rc3_voice_performance_enabled
        and settings.rc3_performance_enabled
        and settings.rc3_scene_graph_enabled
    ):
        return None
    shot_id = next(iter(plan_job.get("shot_ids") or []), None)
    if not shot_id:
        return None
    try:
        if settings.rc4_line_acting_enabled and beats:
            facts = rc4_line_acting.line_facts(
                direction_doc, beats, list(plan_job.get("shot_ids") or []), speaker,
                {str(b.get("id")): line_direction(plan_doc or {}, plan_job, [b]) or {} for b in beats},
            )
            return rc4_line_acting.compile_lines(facts, voice_id=voice_id, model=ELEVENLABS_V3_MODEL_ID,
                                                 expressiveness=(profile or {}).get("expressiveness"),
                                                 **({"melody": True} if settings.rc4_voice_melody_enabled else {}))
        return rc3_voice_performance.compile_line(
            text,
            rc3_scene_graph.performance_of(direction_doc, shot_id, speaker),
            voice_id=voice_id,
            model=ELEVENLABS_V3_MODEL_ID,
            condition=rc3_scene_graph.condition_of(direction_doc, shot_id, speaker),
            expressiveness=(profile or {}).get("expressiveness"),
            **(
                {"direction": direction, "perf2": True,
                 "vocal": rc3_vocal_state.vocal_states(direction_doc, shot_id, speaker)}
                if perf2 else {}
            ),
        )
    except rc3_scene_graph.StampedGraphError:
        # RC4 SA-P4 P4-C-3: a stamped scene state that cannot be read is never voiced without it; the caller
        # decides (the clip stops before TTS, a layer or a measurement is left out).
        raise
    except Exception:
        logger.warning("[RC3-LIPSYNC] could not compile the delivery of %s", plan_job.get("job_id"), exc_info=True)
        return None


def find_line(
    plan_job: dict[str, Any], direction_doc: dict[str, Any], script: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """``(job_line's shape, job_lines result or None)``: with audio V6 the one-mouth rule picks
    the lip-synced line and keeps every other; without it, today's ``job_line``."""
    direction = direction_doc.get("direction") or {}
    if not get_settings().rc3_dialogue_director_enabled:
        return rc3_dialogue.job_line(plan_job, direction, script), None
    in_frame = {s: rc3_scene_graph.in_frame_of(direction_doc, s) for s in plan_job.get("shot_ids") or []}
    found = rc3_dialogue.job_lines(plan_job, direction, script, in_frame)
    return rc3_dialogue.main_line(found), found


async def voice_layer(
    project_id: str,
    line: dict[str, Any],
    direction_doc: dict[str, Any],
    plan_job: dict[str, Any],
    *,
    on_tts: OnTts | None = None,
    on_stt: Callable[[float], Awaitable[None]] | None = None,
    acknowledged: dict[str, Any] | None = None,
    plan_doc: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Audio V6: one laid line voiced the way a lip-synced one is (Voice Bible voice, language,
    dictionary, delivery), with its word times. ``{audio, words, voiceId, profile, language}``, and with
    rc4_line_acting_enabled ``directed`` (how it was directed; ``plan_doc`` carries the person's own settings)."""
    settings = get_settings()
    speaker, text = line["speaker"], line["text"]
    gender = await speaker_gender(project_id, speaker)
    voice_id = await listed_voice(project_id, speaker)
    if not voice_id:
        raise ValueError(f"no voice for {speaker}")
    ack = {"acknowledged": acknowledged} if acknowledged is not None else {}
    voice_id, profile = await choose_voice(project_id, speaker, gender, voice_id, **ack)
    voice_id, language, v3_options, _ = await voice_plan(project_id, text, voice_id, profile)
    if settings.rc3_relationships_enabled:
        # W8: an active persona or possession with its own voice speaks with it.
        voice_id = story_identity.persona_voice(direction_doc, line["shotId"], speaker) or voice_id
    shot_job = {**plan_job, "shot_ids": [line["shotId"]]}
    acting: dict[str, Any] = {}
    if settings.rc4_line_acting_enabled:
        # The person's settings for this line; the job's own tag is of its first speaker's line.
        acting = {"beats": [{"id": line.get("lineId"), "text": text}],
                  "plan_doc": {"lineDirection": (plan_doc or {}).get("lineDirection")}}
    delivery = line_delivery(direction_doc, shot_job, speaker, text, voice_id, profile, **acting)
    tag = delivery.key if delivery else lipsync_warp.delivery_tag(
        None, performance_tag(direction_doc, shot_job, speaker), english=settings.rc3_audio_fixes_enabled
    )
    audio = await v3_line(
        project_id, text, voice_id, tag, settings.elevenlabs_api_key, on_tts, language=language, on_stt=on_stt,
        delivery=delivery, options=v3_options, align=settings.rc3_alignment_enabled,
    )
    return {"audio": audio.audio, "words": audio.words, "voiceId": voice_id, "profile": profile, "language": language,
            **({"directed": delivery.record()} if acting and delivery else {})}


LAST_WORD_S = 0.1  # a line that waits for its moment still ends this long before the latest it could


def layer_plan(
    lines: list[dict[str, Any]],
    durations: list[float],
    *,
    anchor: float,
    first_gap: float,
    clip_sec: float,
    pause: float,
    overlap: float,
    tail: float = 0.1,
    moments: list[float] | None = None,
    leads: list[float] | None = None,
) -> tuple[list[float | None], list[str]]:
    """Audio V6: where each laid line starts (None: it does not fit) and why it was not placed.

    Lines follow each other with ``pause`` between them, starting ``first_gap`` after
    ``anchor``; a line that interrupts the one before starts ``overlap`` before that one ends.
    Once a line does not fit before ``clip_sec - tail``, it and every later line are left out,
    so the order is never changed. ``moments`` (owner review of 1-4, 2027-01-01): the share of the shot that is over when each
    line begins (0 to 1); its first word (``leads``: the seconds of breath before it) waits for that moment, or as long as
    everything still fits. She shouted after the boy at 0.5 s of a shot in which he fades, beside the child she was, until 3 s.
    """
    starts: list[float | None] = []
    reasons: list[str] = []
    cursor, gap, full = anchor, first_gap, False
    for i, (line, duration) in enumerate(zip(lines, durations, strict=True)):
        start = max(0.0, cursor - overlap) if (line.get("interrupts") and starts) else cursor + gap
        if moments and not (line.get("interrupts") and starts):
            latest = clip_sec - tail - LAST_WORD_S - sum(durations[i:]) - pause * (len(lines) - 1 - i)
            start = max(start, min(moments[i] * clip_sec - (leads[i] if leads else 0.0), latest))
        if full or start + duration > clip_sec - tail:
            full = True
            starts.append(None)
            reasons.append("does_not_fit")
            continue
        starts.append(round(start, 3))
        reasons.append("")
        cursor, gap = start + duration, pause
    return starts, reasons


async def voice_vocal(
    project_id: str, entity_id: str, kind: str, *, on_tts: OnTts | None = None, english: bool = False
) -> bytes:
    """Audio V7: a short non-verbal sound (``[gasps] 헉!``) in the character's own voice and
    language; cached like any line. ``english``: every line they speak is English (``spoken_in_english``)."""
    from app.core import rc3_vocal_plan

    settings = get_settings()
    gender = await speaker_gender(project_id, entity_id)
    voice_id = await listed_voice(project_id, entity_id)
    if not voice_id:
        raise ValueError(f"no voice for {entity_id}")
    voice_id, profile = await choose_voice(project_id, entity_id, gender, voice_id)
    text = rc3_vocal_plan.interjection(kind, "en" if english else (profile or {}).get("primaryLanguage"))
    cache_hash = dialogue_mux.lipsync_cache_hash(text, voice_id, ELEVENLABS_V3_MODEL_ID, "vocal")
    audio = await dialogue_mux.get_tts_v3_cache(project_id, cache_hash)
    if audio is None:
        audio = await synthesize_dialogue(text, voice_id, settings.elevenlabs_api_key, model_id=ELEVENLABS_V3_MODEL_ID)
        if on_tts is not None:
            await on_tts(len(text))
        await dialogue_mux.put_tts_v3_cache(project_id, cache_hash, audio)
    return audio


async def choose_voice(
    project_id: str, speaker: str, gender: str | None, hashed: str,
    acknowledged: dict[str, Any] | None = None,
) -> tuple[str, dict | None]:
    """The voice that speaks for ``speaker`` and its profile (``_choose_voice``), checked in the background."""
    voice_id, profile = await _choose_voice(project_id, speaker, gender, hashed, acknowledged)
    maybe_check_used_voice(voice_id, speaker)
    return voice_id, profile


async def _choose_voice(
    project_id: str, speaker: str, gender: str | None, hashed: str, acknowledged: dict[str, Any] | None,
) -> tuple[str, dict | None]:
    """Audio V1: the Voice Bible's voice and profile with its gate, else the batch 8 cast with
    that gate, else the hashed voice. A Bible error falls through to the next choice.

    Audit P1.6 (VOX-09): with voice identity enforced, only an approved profile, or a draft the
    PD acknowledged for the run (``acknowledged``, by character key and version), may speak; there
    is no fallback, and anything else raises ``VoiceNotAllowedError``."""
    settings = get_settings()
    if settings.rc3_voice_bible_enabled:
        from app.workers.handlers import rc3_voices

        facts = rc4_record_voice.of(speaker)  # CC-7: the speaker's approved record facts, when the job carries them
        choice = await (rc3_voices.resolve(project_id, speaker, facts) if facts else rc3_voices.resolve(project_id, speaker))
        if settings.rc3_voice_identity_enabled:
            from app.core import rc3_voice_identity as identity

            if not choice:
                raise identity.VoiceNotAllowedError(speaker, identity.MISSING)
            if choice.profile.get("status") != identity.APPROVED:
                entry = (acknowledged or {}).get(str(choice.profile.get("key") or ""))
                if not entry or entry.get("version") != choice.profile.get("version"):
                    raise identity.VoiceNotAllowedError(speaker, identity.DRAFT)
        if choice:
            return choice.voice_id, choice.profile
    if settings.rc3_series_voices_enabled:
        return await cast_voice(project_id, speaker, gender, hashed), None
    return hashed, None


async def measure_lines(
    *,
    project_id: str,
    plan_jobs: list[dict[str, Any]],
    direction_doc: dict[str, Any],
    script: dict[str, Any],
    on_tts: OnTts | None = None,
    acknowledged: dict[str, Any] | None = None,
    on_stt: OnStt | None = None,
) -> dict[str, dict[str, Any]]:
    """Batch 10: each job's spoken line, synthesized and measured before the shot is timed.

    ``{shot_id: {"lineSec", "speaker", "voiceId", "text"}}``. The line is the one the clip will
    use (same voice and tag, the same TTS cache), so the clip pays nothing again unless the PD
    sets a delivery tag later. Jobs without a single known speaker are left out; any error
    leaves that job out (fail-open).

    E2E 2026-11-19 (option B): ``acknowledged`` is the run's voices the PD confirmed for this run, passed to
    ``choose_voice`` exactly as ``prepare`` passes them (only with voice identity enforced). Without them every
    draft voice was refused here, so no line was measured and the plan failed AUDIO_MEASUREMENT_MISSING, although
    the clips would have spoken with those very voices.
    """
    settings = get_settings()
    api_key = settings.elevenlabs_api_key
    if not api_key:
        return {}
    ack = {"acknowledged": acknowledged} if settings.rc3_voice_identity_enabled else {}
    out: dict[str, dict[str, Any]] = {}
    for plan_job in plan_jobs:
        found, played = find_line(plan_job, direction_doc, script)
        # 2026-12-20: the lines that are laid beside the lip-synced one, or with none (a voice in somebody's own dream), take
        # their time of the clip too: unmeasured, the plan was refused, or the clip came out too short for the second speaker.
        laid = [played["lines"][i] for i in played["layers"]] if played else []
        if "skip" in found and not laid:
            continue
        layer_sec = 0.0
        if laid:
            try:
                layer_sec = await _laid_sec(project_id, laid, direction_doc, plan_job, on_tts, on_stt, ack, spoken="skip" not in found)
            except rc3_scene_graph.StampedGraphError:
                logger.error("[RC3-LIPSYNC] the verified scene state of %s could not be read; its lines are not measured",
                             plan_job.get("job_id"), exc_info=True)
                continue
            except Exception:
                logger.warning("[RC3-LIPSYNC] could not measure the laid lines of %s", plan_job.get("job_id"), exc_info=True)
                continue
            if "skip" in found:
                out[plan_job["shot_ids"][0]] = {"lineSec": round(layer_sec, 2), "layerSec": round(layer_sec, 2), "speaker": laid[0]["speaker"],
                                                "voiceId": None, "text": " ".join(line["text"] for line in laid)}
                continue
        speaker = found["speaker"]
        try:
            gender = await speaker_gender(project_id, speaker)
            voice_id = await listed_voice(project_id, speaker)
            if not voice_id:
                continue
            voice_id, profile = await choose_voice(project_id, speaker, gender, voice_id, **ack)
            fixes = settings.rc3_audio_fixes_enabled
            # Audio V3: the voice, language and options the clip will use.
            voice_id, language, v3_options, _ = await voice_plan(project_id, found["text"], voice_id, profile)
            # Audio V2: the same compiled delivery the clip will use, so the clip reuses this line.
            # Audit P3.1: compiled the same way (perf2, voice-only states); no PD direction exists yet.
            delivery = line_delivery(
                direction_doc, plan_job, speaker, found["text"], voice_id, profile,
                perf2=settings.rc3_voice_delivery_enabled,
                **({"beats": found["beats"]} if settings.rc4_line_acting_enabled else {}),
            )
            tag = delivery.key if delivery else lipsync_warp.delivery_tag(
                None, performance_tag(direction_doc, plan_job, speaker), english=fixes
            )
            line = await v3_line(
                project_id, found["text"], voice_id, tag, api_key, on_tts, language=language, delivery=delivery,
                options=v3_options, align=settings.rc3_alignment_enabled, on_stt=on_stt,
            )
        except rc3_scene_graph.StampedGraphError:
            # RC4 SA-P4 P4-C-3 (owner decision QPC3-3): the line's verified scene state cannot be read, so it is
            # not voiced (no TTS) and not measured; the other lines are.
            logger.error(
                "[RC3-LIPSYNC] the verified scene state of %s could not be read; its line is not measured",
                plan_job.get("job_id"), exc_info=True,
            )
            continue
        except Exception:
            logger.warning("[RC3-LIPSYNC] could not measure the line of %s", plan_job.get("job_id"), exc_info=True)
            continue
        out[plan_job["shot_ids"][0]] = {
            "lineSec": round(max((w["end"] for w in line.words), default=0.0) + layer_sec, 2),
            "speaker": speaker,
            "voiceId": voice_id,
            "text": found["text"],
            **({"layerSec": round(layer_sec, 2)} if laid else {}),
        }
    return out


async def _laid_sec(project_id: str, lines: list[dict[str, Any]], direction_doc: dict[str, Any], plan_job: dict[str, Any],
                    on_tts: OnTts | None, on_stt: OnStt | None, ack: dict[str, Any], *, spoken: bool) -> float:
    """The seconds the laid lines of a clip take, as ``layer_plan`` lays them and voiced as the clip will voice them (the same
    takes, cached). ``spoken``: they follow a lip-synced line, after a pause."""
    settings = get_settings()
    takes = [await voice_layer(project_id, line, direction_doc, plan_job, on_tts=on_tts, on_stt=on_stt, **ack) for line in lines]
    seconds = [max((w["end"] for w in take["words"]), default=0.0) for take in takes]
    if not all(seconds):
        raise ValueError("a laid line has no words to time")
    starts, _ = layer_plan(lines, seconds, anchor=0.0, first_gap=settings.rc3_layer_pause_sec if spoken else 0.0, clip_sec=math.inf,
                           pause=settings.rc3_layer_pause_sec, overlap=settings.rc3_interrupt_overlap_sec)
    return max(start + length for start, length in zip(starts, seconds, strict=True) if start is not None)


async def speaker_gender(project_id: str, speaker: str) -> str | None:
    """The speaker's gender from the project glossary, or None (fail-open: any error or gap)."""
    try:
        doc = await get_id_converter_service().get_data(project_id)
        glossary = glossary_genders((doc or {}).get("glossary")).get(speaker)
    except Exception:
        logger.warning("[RC3-LIPSYNC] could not read the glossary gender for %s", speaker, exc_info=True)
        glossary = None
    # CC-7: the approved Step 3 gender wins when the current job carries the speaker's record facts (switch on).
    return rc4_record_voice.gender_of(speaker, glossary)


_voice_check_day: str | None = None
_voice_check_tasks: set[asyncio.Task] = set()


async def _run_voice_check(api_key: str) -> None:
    try:
        problems = await rc3_voices.check_rc3_voices(api_key)
    except Exception:
        logger.warning("[RC3-VOICES] health check failed to run", exc_info=True)
        return
    for problem in problems:
        logger.warning("[RC3-VOICES] unhealthy voice: %s", problem)
    if not problems:
        logger.info("[RC3-VOICES] health check: all listed voices healthy")


def maybe_check_voices(now: datetime | None = None) -> bool:
    """#1033 R8: the first RC3 dialogue job of each UTC day checks the listed voices.

    Runs in the background so the job never waits on it; the result is only logged. Once per
    worker process per day. Returns True when a check was started.
    """
    global _voice_check_day
    api_key = get_settings().elevenlabs_api_key
    day = (now or datetime.now(UTC)).strftime("%Y-%m-%d")
    if not api_key or _voice_check_day == day:
        return False
    _voice_check_day = day
    task = asyncio.get_running_loop().create_task(_run_voice_check(api_key))
    _voice_check_tasks.add(task)
    task.add_done_callback(_voice_check_tasks.discard)
    return True


_used_voice_checks: dict[str, str] = {}


async def _run_used_voice_check(api_key: str, voice_id: str, speaker: str) -> None:
    try:
        problems = await rc3_voices.check_voices(api_key, [(voice_id, f"{speaker}'s voice ({voice_id})")])
    except Exception:
        logger.warning("[RC3-VOICES] the check of %s failed to run", voice_id, exc_info=True)
        return
    for problem in problems:
        logger.warning("[RC3-VOICES] unhealthy voice in use: %s", problem)


def maybe_check_used_voice(voice_id: str | None, speaker: str, now: datetime | None = None) -> bool:
    """The list's daily check never saw a voice outside the list (a designed one, an old premade, a PD's own), nor a job
    of the RC4 path. Each voice a line is about to use is checked once per UTC day and worker, in the background, and a
    missing, redirected or ending one is logged. Returns True when a check was started."""
    api_key = get_settings().elevenlabs_api_key
    day = (now or datetime.now(UTC)).strftime("%Y-%m-%d")
    if not api_key or not voice_id or _used_voice_checks.get(voice_id) == day:
        return False
    _used_voice_checks[voice_id] = day
    task = asyncio.get_running_loop().create_task(_run_used_voice_check(api_key, voice_id, speaker))
    _voice_check_tasks.add(task)
    task.add_done_callback(_voice_check_tasks.discard)
    return True


async def read_voice_context(project_id: str) -> tuple[dict, dict, dict]:
    """What picks a speaker's voice, each read once and fail-open (#1033): the glossary genders
    and descriptions, the character props' descriptions (``name`` = variant ID) and the PD's
    picks. A read that fails or finds nothing is an empty map; the voice is then automatic."""
    genders: dict[str, str] = {}
    glossary_text: dict[str, str] = {}
    prop_text: dict[str, str] = {}
    picks: dict[str, str] = {}
    try:
        doc = await get_id_converter_service().get_data(project_id)
        glossary = (doc or {}).get("glossary")
        genders = glossary_genders(glossary)
        glossary_text = rc3_voices.glossary_descriptions(glossary)
    except Exception:
        logger.warning("[RC3-LIPSYNC] could not read the glossary for %s", project_id, exc_info=True)
    try:
        runs = get_rc3_run_service()
        picks = await runs.get_rc3_voice_picks(project_id)
        for prop in await runs.list_character_props(project_id):
            name, text = prop.get("name"), prop.get("description")
            if isinstance(name, str) and isinstance(text, str) and text.strip():
                prop_text[name.strip()] = text
    except Exception:
        logger.warning("[RC3-LIPSYNC] could not read voice picks/props for %s", project_id, exc_info=True)
    return genders, {**glossary_text, **prop_text}, picks


async def glossary_age(project_id: str, speaker: str) -> str | None:
    """The speaker's life stage in the project glossary, or None (fail-open: any error or gap)."""
    try:
        doc = await get_id_converter_service().get_data(project_id)
        return voice_bible.stage_of(voice_bible.entity_for((doc or {}).get("glossary"), speaker), speaker)
    except Exception:
        logger.warning("[RC3-LIPSYNC] could not read the glossary age of %s", speaker, exc_info=True)
        return None


async def listed_voice(project_id: str, speaker: str) -> str | None:
    """Merge 2026-11-24: the RC4 audio paths' starting voice, the #1033 way (the PD's pick, else the automatic
    voice from the RC3 list), in place of the retired pool. ``None`` for an unknown speaker, as before; the Voice
    Bible and the series cast still replace it in ``choose_voice``."""
    ref = (speaker or "").strip()
    if not ref or ref == UNKNOWN_SPEAKER:
        return None
    genders, descriptions, picks = await read_voice_context(project_id)
    # The PD's #1033 pick when it is a listed voice, else the pool's voice of the speaker's gender and age. The pool is
    # the same Korean list (owner, 2026-12-31; the old premades of the 2026-11-24 merge decision are retired).
    pick = (picks or {}).get(ref)
    if pick and any(v["id"] == pick for v in rc3_voices.character_voices()):
        return pick
    # CC-7: the approved Step 3 gender and age first.
    age = (rc4_record_voice.of(ref) or {}).get("ageCategory") or await glossary_age(project_id, ref)
    return voice_for_speaker(ref, gender=rc4_record_voice.gender_of(ref, genders.get(ref)), age=age)


async def voiced_lines(project_id: str, found: dict[str, Any]) -> list[VoicedLine]:
    """The lines to speak with their voices (#1030 D8: the narrator for an unknown speaker).

    A ``lipsync`` job speaks one joined line in its speaker's voice (as #1009 does); a ``mux``
    job speaks each beat in its own speaker's voice. Voice order (#1033): the PD's pick, else
    the automatic voice by gender (glossary, then the sheet description, else any character voice).
    """
    maybe_check_voices()
    genders, descriptions, picks = await read_voice_context(project_id)

    def voice(speaker: str | None) -> str:
        if not speaker or speaker == UNKNOWN_SPEAKER:
            return NARRATOR_VOICE_ID
        return rc3_voices.resolve_voice(
            speaker, picks, gender=genders.get(speaker), description=descriptions.get(speaker)
        )

    if found["mode"] == rc3_dialogue.MODE_LIPSYNC:
        first = found["lines"][0]
        text = " ".join(line["text"] for line in found["lines"])
        return [VoicedLine(first["beat_id"], text, found["speaker"], voice(found["speaker"]))]
    return [
        VoicedLine(line["beat_id"], line["text"], line["speaker"], voice(line["speaker"]))
        for line in found["lines"]
    ]


async def measure(
    *,
    project_id: str,
    mode: str,
    lines: list[VoicedLine],
    tag: str,
    api_key: str,
    tmpdir: str,
    media: Media,
    on_tts: OnTts | None = None,
    on_stt: OnStt | None = None,
) -> Measure:
    """Make or reuse the syntheses a shot ships with and return their lengths (#1030 D3).

    ``lipsync``: the v3 line (+ transcript) and its v2 fallback. ``mux``: the v2 line of each
    beat. Fresh audio fires ``on_tts`` once per synthesis; a cache hit books nothing.
    """
    v3 = None
    v3_sec = None
    if mode == rc3_dialogue.MODE_LIPSYNC:
        line = lines[0]
        v3 = await v3_line(project_id, line.text, line.voice_id, tag, api_key, on_tts, on_stt=on_stt)
        v3_sec = max((w["end"] for w in v3.words), default=0.0)
    paths: list[str] = []
    secs: list[float] = []
    for i, line in enumerate(lines):
        path = os.path.join(tmpdir, f"line_v2_{i}.mp3")
        await v2_line(project_id, line.text, line.voice_id, api_key, path, on_tts)
        paths.append(path)
        secs.append(await media.video_duration(path))
    return Measure(mode, lines, v3, v3_sec, paths, secs)


async def prepare(
    *,
    project_id: str,
    plan_doc: dict[str, Any],
    plan_job: dict[str, Any],
    direction_doc: dict[str, Any],
    script: dict[str, Any],
    duration_sec: float,
    tmpdir: str,
    media: Media,
    on_tts: OnTts | None = None,
    on_stt: Callable[[float], Awaitable[None]] | None = None,
    rendered: bool = False,
) -> Prepared | MuxOnly | Skipped | None:
    """Decide and prepare the clip's dialogue; ``None`` means there is no dialogue at all.

    ``rendered``: the clip exists already and the line is laid on it, so the line only has to fit into it. How much slower a
    render may say a line is a guess made before one is paid for.

    The RC4 path when ``rc4_audio()``, else the #1030 path (``_prepare_1030``).
    """
    kwargs: dict[str, Any] = dict(
        project_id=project_id, plan_doc=plan_doc, plan_job=plan_job, direction_doc=direction_doc, script=script,
        duration_sec=duration_sec, tmpdir=tmpdir, media=media, on_tts=on_tts,
    )
    if rc4_audio():
        return await _prepare_rc4(**kwargs, on_stt=on_stt, rendered=rendered)
    return await _prepare_1030(**kwargs)


async def _prepare_rc4(
    *,
    project_id: str,
    plan_doc: dict[str, Any],
    plan_job: dict[str, Any],
    direction_doc: dict[str, Any],
    script: dict[str, Any],
    duration_sec: float,
    tmpdir: str,
    media: Media,
    on_tts: OnTts | None = None,
    on_stt: Callable[[float], Awaitable[None]] | None = None,
    rendered: bool = False,
) -> Prepared | Skipped | None:
    """The RC4 path: decide and prepare lip-sync for one clip; ``None`` means no dialogue at all."""
    settings = get_settings()
    found, lines = find_line(plan_job, direction_doc, script)
    if "skip" in found:
        if found["skip"] == rc3_dialogue.LAYERED and lines:
            # Audio V6: no line can move a mouth; every line is laid over the closed-mouth render.
            return Skipped(rc3_dialogue.LAYERED, layers=[lines["lines"][i] for i in lines["layers"]])
        return None if found["skip"] == rc3_dialogue.NO_LINE else Skipped(found["skip"])
    extras = [lines["lines"][i] for i in lines["layers"]] if lines else None

    text, speaker = found["text"], found["speaker"]
    gender = await speaker_gender(project_id, speaker)
    voice_id = await listed_voice(project_id, speaker)
    if not voice_id:
        return Skipped(REASON_NO_VOICE)
    from app.core.rc3_voice_identity import REASON_NOT_APPROVED, VoiceNotAllowedError

    # The acknowledgements are passed only with enforcement on, so the call is unchanged without it.
    ack = (
        {"acknowledged": (plan_doc or {}).get("voiceAcknowledged")} if settings.rc3_voice_identity_enabled else {}
    )
    try:
        voice_id, profile = await choose_voice(project_id, speaker, gender, voice_id, **ack)
    except VoiceNotAllowedError:
        # Audit P1.6: no approved or acknowledged voice; the clip handler stops before Seedance.
        return Skipped(REASON_NOT_APPROVED)
    api_key = settings.elevenlabs_api_key
    if not api_key:
        return Skipped(REASON_NO_KEY)
    if settings.rc3_provider_readiness_enabled:
        # Audit P0.1: the breaker. A key refused earlier in the run fails fast, with no TTS call.
        from app.services import provider_readiness

        refused = await provider_readiness.is_refused("elevenlabs")
        if refused:
            return Skipped(REASON_QUOTA if refused.get("status") == "quota" else REASON_AUTH_FAILED)

    fixes = settings.rc3_audio_fixes_enabled
    # Audio V3: the line's language, the character's voice for it, and the TTS options.
    voice_id, language, v3_options, v2_options = await voice_plan(project_id, text, voice_id, profile)
    if settings.rc3_relationships_enabled:
        # W8: an active persona or possession with its own voice speaks with it.
        voice_id = story_identity.persona_voice(direction_doc, (plan_job.get("shot_ids") or [None])[0], speaker) or voice_id
    # Audio V0: a Korean delivery word becomes the English tag eleven_v3 reads; the line's
    # language goes to STT.
    override = delivery_override(plan_doc, plan_job)
    one_take = settings.rc3_voice_delivery_enabled
    if one_take:
        # Audit P3.1: the PD's direction steers the compiled delivery instead of switching it off.
        delivery = line_delivery(
            direction_doc, plan_job, speaker, text, voice_id, profile,
            direction=line_direction(plan_doc, plan_job, found["beats"]), perf2=True,
            **({"beats": found["beats"], "plan_doc": plan_doc} if settings.rc4_line_acting_enabled else {}),
        )
    else:
        # Audio V2: without a PD tag, the line is voiced from its compiled delivery.
        delivery = None if override else line_delivery(
            direction_doc, plan_job, speaker, text, voice_id, profile,
            **({"beats": found["beats"], "plan_doc": plan_doc} if settings.rc4_line_acting_enabled else {}),
        )
    tag = delivery.key if delivery else lipsync_warp.delivery_tag(
        override, performance_tag(direction_doc, plan_job, speaker), english=fixes
    )
    try:
        line = await v3_line(
            project_id, text, voice_id, tag, api_key, on_tts, language=language, on_stt=on_stt, delivery=delivery,
            options=v3_options, align=settings.rc3_alignment_enabled,
        )
        # R17: the line must fit before anything is paid on Seedance.
        line_sec = max((w["end"] for w in line.words), default=0.0)
        limit_sec = rc3_dialogue.max_line_sec(duration_sec, settings.lipsync_stretch_max)
        if rendered:
            limit_sec = max(limit_sec, duration_sec - rc3_dialogue.ONSET_ALLOWANCE_S - rc3_dialogue.MUX_TAIL_S)
            if settings.rc4_line_acting_enabled:
                # The words go where the finished clip's mouth says them, so a long pause of the take takes no time (3-2);
                # laid in one piece, the take's long pauses are cut to that (``rc4_voice_sync.shorter_pauses``).
                line_sec = rc4_voice_sync.sec_without_pauses(line.words)
        if not rc3_dialogue.fits_duration(line_sec, duration_sec, settings.lipsync_stretch_max) and not (rendered and line_sec <= limit_sec):
            return Skipped(
                rc3_dialogue.LINE_TOO_LONG,
                text,
                voice_id,
                line_sec=line_sec,
                limit_sec=limit_sec,
                v2_options=v2_options,
                # Owner decision R1: the eleven_v3 line is laid in every mode, never a v2 read.
                take=line,
                speaker=speaker,
                voice_profile=profile,
            )
        ref_url = (
            await take_reference_url(project_id, line, tmpdir, media) if one_take
            else await reference_url(project_id, text, voice_id, api_key, tmpdir, media, on_tts, options=v2_options)
        )
    except Exception as exc:
        if is_auth_error(exc):
            from app.services import provider_readiness

            quota = provider_readiness.classify_elevenlabs(str(exc)) == "quota"
            reason = REASON_QUOTA if quota else REASON_AUTH_FAILED
            logger.error("[RC3-LIPSYNC] ElevenLabs refused the request (%s)", reason)
            if settings.rc3_provider_readiness_enabled:
                await provider_readiness.mark_refused("elevenlabs", reason)
            return Skipped(reason)
        # Owner decision R1: no text and no voice, so nothing can lay a line another model would have to read.
        logger.warning("[RC3-LIPSYNC] prepare failed; the line has no take", exc_info=True)
        return Skipped(REASON_PREPARE_FAILED, error=type(exc).__name__)

    return Prepared(
        text, speaker, found["beats"], voice_id, tag, line, ref_url, language, profile,
        delivery.record() if delivery else None, v2_options, extras or None,
    )


async def _prepare_1030(
    *,
    project_id: str,
    plan_doc: dict[str, Any],
    plan_job: dict[str, Any],
    direction_doc: dict[str, Any],
    script: dict[str, Any],
    duration_sec: float,
    tmpdir: str,
    media: Media,
    on_tts: OnTts | None = None,
) -> Prepared | MuxOnly | Skipped | None:
    """The #1030 path: decide and prepare the clip's dialogue; ``None`` means no dialogue at all.

    ``Prepared``: lip-sync. ``MuxOnly``: several speakers or an unknown one, every line muxed.
    ``Skipped``: lip-sync not attempted; a ``line_too_long`` with ``speedup=None`` cannot fit
    even sped up, and the clip must stop before its render (#1030 D6).
    """
    settings = get_settings()
    found = rc3_dialogue.shot_lines(plan_job, direction_doc.get("direction") or {}, script)
    if found["mode"] is None:
        return None
    lines = await voiced_lines(project_id, found)
    api_key = settings.elevenlabs_api_key
    if not api_key:
        return Skipped(REASON_NO_KEY)

    tag = lipsync_warp.delivery_tag(delivery_override(plan_doc, plan_job), None)
    lipsync = found["mode"] == rc3_dialogue.MODE_LIPSYNC
    first = lines[0]
    try:
        measured = await measure(
            project_id=project_id,
            mode=found["mode"],
            lines=lines,
            tag=tag,
            api_key=api_key,
            tmpdir=tmpdir,
            media=media,
            on_tts=on_tts,
        )
    except Exception:
        logger.warning("[RC3-LIPSYNC] prepare failed; shipping the plain mux", exc_info=True)
        if lipsync:
            return Skipped(REASON_PREPARE_FAILED, first.text, first.voice_id, lines=lines)
        return Skipped(REASON_PREPARE_FAILED, lines=lines)

    # D6: the mux (the fallback, or the only path) must fit at up to 1.15x, or nothing renders.
    mux_need = max(measured.v2_secs) if lipsync else measured.need_sec
    speedup = rc3_dialogue.mux_factor(mux_need, duration_sec)
    if speedup is None:
        return Skipped(
            rc3_dialogue.LINE_TOO_LONG,
            first.text if lipsync else None,
            first.voice_id if lipsync else None,
            line_sec=mux_need,
            limit_sec=(duration_sec - rc3_dialogue.MUX_TAIL_S) * rc3_dialogue.MUX_SPEEDUP_MAX,
            lines=lines,
            speedup=None,
        )
    if not lipsync:
        return MuxOnly(found["reason"], lines, speedup)

    # R17: the v3 line must fit before anything is paid on Seedance.
    line_sec = measured.v3_sec or 0.0
    if not rc3_dialogue.fits_duration(line_sec, duration_sec, settings.lipsync_stretch_max):
        return Skipped(
            rc3_dialogue.LINE_TOO_LONG,
            first.text,
            first.voice_id,
            line_sec=line_sec,
            limit_sec=rc3_dialogue.max_line_sec(duration_sec, settings.lipsync_stretch_max),
            lines=lines,
            speedup=speedup,
        )
    try:
        ref_url = await reference_url(
            project_id, first.text, first.voice_id, api_key, tmpdir, media, on_tts,
            local_path=measured.v2_paths[0],
        )
    except Exception:
        logger.warning("[RC3-LIPSYNC] reference failed; shipping the plain mux", exc_info=True)
        return Skipped(REASON_PREPARE_FAILED, first.text, first.voice_id, lines=lines)

    beats = [{"id": line["beat_id"], "text": line["text"]} for line in found["lines"]]
    assert measured.v3 is not None
    return Prepared(first.text, found["speaker"], beats, first.voice_id, tag, measured.v3, ref_url)


async def v3_line(
    project_id: str,
    text: str,
    voice_id: str,
    tag: str,
    api_key: str,
    on_tts: OnTts | None = None,
    *,
    language: dict | None = None,
    on_stt: Callable[[float], Awaitable[None]] | None = None,
    delivery: rc3_voice_performance.Delivery | None = None,
    options: dict | None = None,
    align: bool = False,
    _again: int = 0,
    _picked: bool = False,
) -> LineAudio:
    """The eleven_v3 line and its transcript (cached). Shared with `trailer_lipsync`.

    Owner review 2026-12-20 (3-3, ``rc4_clip_review_words_enabled``): a take with a delivery that says part of its line
    twice is made again with the next seed (its own cache entry), at most ``rc4_voice_sync.RETAKES`` times; the last one
    is used either way.

    Audio V2: with a ``delivery`` the spoken text carries its inline tags and the request its
    settings and seed; ``tag`` is then the delivery's key, so the cache tells them apart.

    `on_tts(character_count)` is called only when audio is freshly synthesized (a cache hit
    costs nothing), so a caller that books credits can do it there.

    Audio V3: ``options`` (``language_code``, ``dictionaries``) go to the request and the cache key.

    Owner review of 1-4, 2027-01-01 (``rc4_voice_melody_enabled``): a delivery that says how its voice moves is made more than
    once, and the take that does it best is the line (``_best_take``).
    """
    if delivery is not None and not _picked and (delivery.sources or {}).get("melody"):
        return await _best_take(project_id, text, voice_id, tag, api_key, on_tts, language=language, on_stt=on_stt,
                                delivery=delivery, options=options, align=align)
    cache_hash = dialogue_mux.lipsync_cache_hash(text, voice_id, ELEVENLABS_V3_MODEL_ID, _options_tag(tag, options))
    extra = {
        k: v
        for k, v in (
            ("language_code", (options or {}).get("language_code")),
            ("pronunciation_dictionary_locators", (options or {}).get("dictionaries")),
        )
        if v
    }
    audio = await dialogue_mux.get_tts_v3_cache(project_id, cache_hash)
    if audio is None:
        if delivery is not None:
            spoken = delivery.spoken
            audio = await synthesize_dialogue(
                spoken, voice_id, api_key, model_id=ELEVENLABS_V3_MODEL_ID,
                voice_settings=delivery.voice_settings, seed=delivery.seed, **extra,
            )
        else:
            spoken = lipsync_warp.tagged_line(tag, text)
            audio = await synthesize_dialogue(
                spoken, voice_id, api_key, model_id=ELEVENLABS_V3_MODEL_ID, **extra
            )
        if on_tts is not None:
            await on_tts(len(spoken))
        await dialogue_mux.put_tts_v3_cache(project_id, cache_hash, audio)
    # Audio V0: with a language, the transcript is made in it and cached under its own key, so a
    # transcript made as Korean is never reused for an English line.
    transcript_key = f"{cache_hash}.{speech_language.cache_suffix(language)}" if language else cache_hash
    words = await dialogue_mux.get_tts_v3_transcript(project_id, transcript_key)
    if words is None:
        if language:
            words = await transcribe_words(
                audio, api_key, language_code=language.get("primary"),
                secondary_language_codes=language.get("secondary") or None,
            )
            if on_stt is not None:
                await on_stt(max((w["end"] for w in words), default=0.0))
        else:
            words = await transcribe_words(audio, api_key)
            # #1057 stage 7 follow-up: paid the same as the language path; it was never booked.
            if on_stt is not None:
                await on_stt(max((w["end"] for w in words), default=0.0))
        await dialogue_mux.put_tts_v3_transcript(project_id, transcript_key, words)
    # One of several takes (``_picked``) is not made again by itself: a take that repeats is not chosen, and the next one is its retake.
    if (delivery is not None and not _picked and _again < rc4_voice_sync.RETAKES and get_settings().rc4_clip_review_words_enabled
            and rc4_voice_sync.repeats(text, words)):
        import dataclasses

        logger.info("[RC3-LIPSYNC] the take says part of its line twice; making it again (%d)", _again + 1)
        again = dataclasses.replace(delivery, seed=int(delivery.seed) + 1, key=f"{delivery.key}#again{_again + 1}")
        return await v3_line(project_id, text, voice_id, f"{tag}#again{_again + 1}", api_key, on_tts, language=language,
                             on_stt=on_stt, delivery=again, options=options, align=align, _again=_again + 1)
    if align and lipsync_warp.word_check(text, words, same_count=False)[0]:
        # Audio V4: STT above only checks the line said its words; their times come from
        # aligning the known text (cached beside the transcript). A failed check keeps STT's
        # words, so the loop's mismatch path still catches a tag read aloud.
        aligned = await _aligned_line(project_id, cache_hash, audio, text, api_key, on_stt)
        if aligned is not None:
            words = aligned
    return LineAudio(audio=audio, words=words)


async def _pcm(audio: bytes) -> bytes:
    """The sound as mono 16-bit at ``rc4_voice_melody.RATE``."""
    process = await asyncio.create_subprocess_exec(
        "ffmpeg", "-v", "error", "-i", "pipe:0", "-ac", "1", "-ar", str(rc4_voice_melody.RATE), "-f", "s16le", "pipe:1",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(process.communicate(audio), timeout=60)
    except TimeoutError:
        process.kill()
        raise
    if process.returncode:
        raise RuntimeError("the take could not be decoded")
    return out


async def _best_take(
    project_id: str, text: str, voice_id: str, tag: str, api_key: str, on_tts: OnTts | None, *,
    language: dict | None, on_stt: Callable[[float], Awaitable[None]] | None,
    delivery: rc3_voice_performance.Delivery, options: dict | None, align: bool,
) -> LineAudio:
    """Of up to ``rc4_voice_melody.TAKES`` takes of a line, the one whose voice moves as its feeling asks. A raised voice is made
    that many times, any other only until a take is not flat. What was found is kept beside the takes (a line read again buys
    and measures nothing) and on the delivery. A take after the first that cannot be made, or a measurement that fails, never
    fails the line."""
    import dataclasses

    target = delivery.sources["melody"]

    async def take(n: int, aligned: bool = False) -> LineAudio:
        one = delivery if n == 0 else dataclasses.replace(
            delivery, seed=int(delivery.seed) + n * rc4_voice_melody.SEED_STEP, key=f"{delivery.key}#take{n + 1}")
        return await v3_line(project_id, text, voice_id, tag if n == 0 else f"{tag}#take{n + 1}", api_key, on_tts, language=language,
                             on_stt=on_stt, delivery=one, options=options, align=aligned, _picked=True)

    kept = f"{dialogue_mux.lipsync_cache_hash(text, voice_id, ELEVENLABS_V3_MODEL_ID, _options_tag(tag, options))}"
    kept += f".melody1.{'high' if target['high'] else 'any'}{target['move']:g}"  # what was asked for is part of the choice
    chosen = await dialogue_mux.get_tts_v3_transcript(project_id, kept)
    if not chosen:
        found: list[dict[str, float] | None] = []
        fits: list[bool] = []
        whole = True
        for n in range(rc4_voice_melody.TAKES):
            try:
                made = await take(n)
            except Exception:
                if n == 0:
                    raise
                logger.warning("[RC3-LIPSYNC] another take could not be made; the best so far is used", exc_info=True)
                whole = False
                break
            try:
                heard = await asyncio.to_thread(rc4_voice_melody.contour, await _pcm(made.audio))
                found.append(rc4_voice_melody.measured(heard))
            except Exception:
                logger.warning("[RC3-LIPSYNC] the take's voice could not be measured", exc_info=True)
                found.append(None)
                whole = False  # measured the next time the line is read
            fits.append(rc4_voice_melody.says(text, made.words) and not rc4_voice_sync.repeats(text, made.words))
            if fits[-1] and not target["high"] and not rc4_voice_melody.flat(found[-1], target):
                break
        at = rc4_voice_melody.best(found, target, fits)
        chosen = [{"take": at, "takes": found, "fits": fits}]
        if whole:
            await dialogue_mux.put_tts_v3_transcript(project_id, kept, chosen)
    record = chosen[0]
    at = int(record["take"])
    try:
        line = await take(at, align)
    except Exception:
        # Its sound is gone and could not be made again: the best of the others is still the line.
        others = [i for i in range(len(record["takes"])) if i != at]
        if not others:
            raise
        logger.warning("[RC3-LIPSYNC] the chosen take could not be read; the next best is used", exc_info=True)
        at = others[rc4_voice_melody.best([record["takes"][i] for i in others], target, [record["fits"][i] for i in others])]
        line = await take(at, align)
    target.update(takes=record["takes"], take=at, flat=rc4_voice_melody.flat(record["takes"][at], target))
    return line


async def _aligned_line(
    project_id: str, cache_hash: str, audio: bytes, text: str, api_key: str,
    on_stt: Callable[[float], Awaitable[None]] | None,
) -> list[dict] | None:
    key = f"{cache_hash}.align"
    cached = await dialogue_mux.get_tts_v3_transcript(project_id, key)
    if cached is not None:
        return cached
    try:
        found = await alignment.align(audio, text, api_key, filename="line.mp3")
    except Exception:
        logger.warning("[RC3-LIPSYNC] forced alignment of the line failed; keeping STT times", exc_info=True)
        return None
    if on_stt is not None:
        await on_stt(max((w["end"] for w in found.words), default=0.0))
    words = alignment.fit(found.words, text)
    if words is not None:
        await dialogue_mux.put_tts_v3_transcript(project_id, key, words)
    return words


async def v2_line(
    project_id: str,
    text: str,
    voice_id: str,
    api_key: str,
    dest_path: str,
    on_tts: OnTts | None = None,
    options: dict | None = None,
) -> str:
    """The plain ``eleven_multilingual_v2`` line at `dest_path`; returns its content hash.

    Owner decision R1: used only for the legacy mode's Seedance reference (never shipped) and Pipeline A's
    trailer; no shipped RC3 line comes from here.

    Audio V3: ``options["dictionaries"]`` goes to the request and the cache key (v2 takes no
    ``language_code``)."""
    cache_hash = dialogue_mux.lipsync_cache_hash(text, voice_id, ELEVENLABS_MODEL_ID, _options_tag("", options))
    if not await dialogue_mux.try_download_tts_cache(project_id, cache_hash, dest_path):
        dictionaries = (options or {}).get("dictionaries")
        extra = {"pronunciation_dictionary_locators": dictionaries} if dictionaries else {}
        audio = await synthesize_dialogue(text, voice_id, api_key, **extra)
        if on_tts is not None:
            await on_tts(len(text))
        await dialogue_mux.upload_tts_cache(project_id, cache_hash, audio)
        with open(dest_path, "wb") as f:
            f.write(audio)
    return cache_hash


async def reference_url(
    project_id: str,
    text: str,
    voice_id: str,
    api_key: str,
    tmpdir: str,
    media: Media,
    on_tts: OnTts | None = None,
    *,
    options: dict | None = None,
    local_path: str | None = None,
) -> str:
    """Public URL of the v2 line (D5), padded to Seedance's minimum length when short.

    ``local_path`` (#1030): the v2 line already on disk (made or fetched by ``measure``), so it is
    not fetched again.
    """
    if local_path:
        path = local_path
        cache_hash = dialogue_mux.lipsync_cache_hash(text, voice_id, ELEVENLABS_MODEL_ID, _options_tag("", options))
    else:
        path = os.path.join(tmpdir, "reference_v2.mp3")
        cache_hash = await v2_line(project_id, text, voice_id, api_key, path, on_tts, options)
    if await media.video_duration(path) >= MIN_REFERENCE_AUDIO_S:
        return get_video_url(dialogue_mux.tts_cache_key(project_id, cache_hash))
    padded = os.path.join(tmpdir, "reference_v2_padded.mp3")
    await media.run_ffmpeg(
        ["-y", "-i", path, "-af", f"apad=whole_dur={REFERENCE_PAD_TARGET_S}", padded],
        f"pad lipsync reference {cache_hash[:8]}",
    )
    key = f"projects/{project_id}/audio-embed/revoice-ref/{cache_hash}.mp3"
    with open(padded, "rb") as f:
        await _keep_audio(f.read(), key)
    return get_video_url(key)


async def _keep_audio(audio: bytes, key: str) -> None:
    """Store a line's audio. The voice is paid for and the upload is free, so a short failure is tried again."""
    from app.workers import completion_guard

    await completion_guard.upload_with_retry(lambda: upload_video(audio, key, "audio/mpeg"), job_id=key, what="the line's audio")


async def take_reference_url(project_id: str, take: LineAudio, tmpdir: str, media: Media) -> str:
    """Audit P3.1: Seedance's reference audio is the line's v3 take, padded when short, not a v2 read."""
    digest = take_digest(take.audio)
    path = os.path.join(tmpdir, "reference_take.mp3")
    with open(path, "wb") as f:
        f.write(take.audio)
    key = f"projects/{project_id}/audio-embed/take-ref/{digest}.mp3"
    if await media.video_duration(path) >= MIN_REFERENCE_AUDIO_S:
        await _keep_audio(take.audio, key)
        return get_video_url(key)
    padded = os.path.join(tmpdir, "reference_take_padded.mp3")
    await media.run_ffmpeg(
        ["-y", "-i", path, "-af", f"apad=whole_dur={REFERENCE_PAD_TARGET_S}", padded], f"pad take reference {digest[:8]}"
    )
    with open(padded, "rb") as f:
        await _keep_audio(f.read(), key)
    return get_video_url(key)


TAKE_FILE = "plain_take.mp3"


def plain_line_path(tmpdir: str) -> str:
    """Where ``plain_mux`` wrote the take it laid."""
    return os.path.join(tmpdir, TAKE_FILE)


def params_for(prepared: Prepared, tmpdir: str, label: str) -> LipsyncParams:
    settings = get_settings()
    return LipsyncParams(
        spoken_text=prepared.text,
        tmpdir=tmpdir,
        label=label,
        beats=prepared.beats,
        max_regenerations=settings.lipsync_max_regenerations,
        stretch_min=settings.lipsync_stretch_min,
        stretch_max=settings.lipsync_stretch_max,
        max_audio_early_ms=settings.lipsync_max_audio_early_ms,
        max_audio_late_ms=settings.lipsync_max_audio_late_ms,
        cer_max=settings.lipsync_word_cer_max,
        verify_sample_rate=settings.lipsync_verify_sample_rate,
        render_on_mismatch=settings.rc3_audio_fixes_enabled,
        relaxed=bool(settings.rc4_mouth_voice_enabled),
        even=bool(settings.rc4_line_acting_enabled),
    )


async def plain_mux(
    *,
    raw_path: str,
    out_path: str,
    tmpdir: str,
    media: Media,
    take: LineAudio | None,
    delay_sec: float = 0.0,
    tempo: float = 1.0,
) -> bool:
    """The line's eleven_v3 take laid over the clip, with no new synthesis. Falls back to the clip with
    its audio stripped.

    Audio V0: ``delay_sec`` lays the line where the render starts speaking. ``tempo`` > 1 plays it faster so it ends
    inside the clip (owner review 2026-12-20, ``rc4_mouth_voice.fit``).
    Owner decision R1 (2026-11-18): the take is the only line laid; with none, nothing is synthesized
    (no ``eleven_multilingual_v2`` read) and the clip ships without its line.

    Returns True when the voice line was laid down. Never raises: the clip must still ship.
    """
    try:
        if take is None or not take.audio:
            raise ValueError("no eleven_v3 take to lay")
        line_path = plain_line_path(tmpdir)
        with open(line_path, "wb") as f:
            f.write(take.audio)
        if tempo > 1.0 + 1e-6:
            from app.core import rc4_mouth_voice

            faster = os.path.join(tmpdir, "plain_line_fit.wav")
            await media.run_ffmpeg(rc4_mouth_voice.tempo_args(line_path, tempo, faster), "rc3 plain fit")
            line_path = faster
        await dialogue_mux.mux_cached_audio(raw_path, line_path, out_path, "rc3 plain", delay_sec)
        return True
    except Exception:
        logger.warning("[RC3-LIPSYNC] plain mux failed; shipping the clip silent", exc_info=True)
    # The Seedance render carries its own voice; strip it so a failure never ships that voice.
    await media.run_ffmpeg(
        ["-y", "-v", "error", "-i", raw_path, "-an", "-c:v", "copy", out_path], "strip audio"
    )
    return False


async def plain_mux_lines(
    *,
    raw_path: str,
    out_path: str,
    project_id: str,
    lines: list[VoicedLine],
    tmpdir: str,
    media: Media,
    on_tts: OnTts | None = None,
) -> float | None:
    """Every line's v2 audio over the clip, in order, 0.3 s apart (#1030 D6, R3).

    The track is sped up by the smallest factor that ends it 0.3 s before the clip does, at most
    1.15x (the plan and ``prepare`` already stopped anything that needs more; past that the end
    is trimmed). Falls back to the clip with its audio stripped.

    Returns the speed-up used (1.0 = none) when the lines were laid down, else ``None``.
    Never raises: the clip must still ship.
    """
    try:
        if not lines:
            raise ValueError("no line to mux")
        api_key = get_settings().elevenlabs_api_key
        paths: list[str] = []
        secs: list[float] = []
        for i, line in enumerate(lines):
            path = os.path.join(tmpdir, f"plain_v2_{i}.mp3")
            await v2_line(project_id, line.text, line.voice_id, api_key, path, on_tts)
            paths.append(path)
            secs.append(await media.video_duration(path))
        duration = await media.video_duration(raw_path)
        need = rc3_dialogue.dialogue_need(rc3_dialogue.MODE_MUX, None, secs)
        speedup = rc3_dialogue.mux_factor(need, duration)
        if speedup is None:
            logger.warning(
                "[RC3-LIPSYNC] %.2fs of dialogue on a %.2fs clip needs more than %.2fx; "
                "the end is trimmed",
                need,
                duration,
                rc3_dialogue.MUX_SPEEDUP_MAX,
            )
            speedup = rc3_dialogue.MUX_SPEEDUP_MAX
        await dialogue_mux.mux_lines(
            raw_path,
            paths,
            secs,
            duration,
            out_path,
            tmpdir,
            gap_s=rc3_dialogue.LINE_GAP_S,
            speedup=speedup,
            label="rc3 plain",
        )
        return speedup
    except Exception:
        logger.warning("[RC3-LIPSYNC] plain mux failed; shipping the clip silent", exc_info=True)
    # The Seedance render carries its own voice; strip it so a failure never ships that voice.
    await media.run_ffmpeg(
        ["-y", "-v", "error", "-i", raw_path, "-an", "-c:v", "copy", out_path], "strip audio"
    )
    return None


async def placed_timing(
    line_path: str, beats: list[dict], onset_sec: float, transcribe: Callable[[bytes, str], Awaitable[list[dict]]]
) -> list[dict]:
    """Audio V0: ``dialogueTiming`` of a fallback line laid at ``onset_sec``; [] on any error."""
    try:
        with open(line_path, "rb") as f:
            words = await transcribe(f.read(), os.path.basename(line_path))
        shifted = [{**w, "start": w["start"] + onset_sec, "end": w["end"] + onset_sec} for w in words]
        return lipsync_warp.beat_timing(beats, shifted)
    except Exception:
        logger.warning("[RC3-LIPSYNC] could not time the fallback line", exc_info=True)
        return []
