"""Audio V1 (intent rc3-voices-have-no-identity): the Series Voice Bible, pure part.

One versioned profile per character, at ``series/{s}/voiceBible/{doc_id(key)}`` (or under the
project without a series). Everything here is pure: the store and the routes call it.

**Key.** ``master:{id}`` when the glossary name matches exactly one series master by name or
alias (the rule of ``character_canon._match_character``), else ``name:{glossary name}``. A
profile keeps every variant id and name it was seen with, and a lookup tries the key, then the
variant id, then the name, so a renamed character keeps its voice (#984: names and ids drift
between episodes).

**Versions.** A new voice is a new version: the history records it and the profile returns to
draft. Traits and languages are descriptive and do not change the version. Nothing is approved
automatically.

**Life stages (VS, owner decisions VS-1..VS-9, 2026-11-19).** A character whose glossary variants
carry two or more distinct ``ageCategory`` values is *staged*: each stage gets its own profile, key
``{base key}#age:{stage}`` (VS-1, VS-2). A character with one stage keeps the base key (VS-3), and a
variant of a staged character whose age is unknown keeps using the base profile (VS-4). A stage
profile is found only by its exact key; the variant-id and name fallbacks never return one, so a
base profile that saw every variant id cannot answer for a stage. Whether stages are used at all is
the caller's switch (``rc3_voice_stages_enabled``); this module only knows the keys.
"""

from __future__ import annotations

import hashlib
from typing import Any

from app.core.voice_pool import is_retired_voice

KEY_MASTER = "master:"
KEY_NAME = "name:"
# VS-1: the suffix of a stage profile's key.
STAGE_MARK = "#age:"

DRAFT = "draft"
APPROVED = "approved"

ROLE_MAIN = "main"

ORIGIN_PREMADE = "premade"
ORIGIN_DESIGNED = "designed"

SOURCE_CAST = "rc3VoiceCast"
SOURCE_MASTER = "characterMaster"
SOURCE_POOL = "pool"
SOURCE_PD = "pd"

TRAIT_KEYS = (
    "genderPresentation",
    "vocalAge",
    "pitch",
    "pitchRange",
    "timbre",
    "texture",
    "resonance",
    "pace",
    "accent",
    "style",
    "distinguishing",
    "description",
)
MAX_TRAIT_CHARS = 300
LANGUAGES = ("ko", "en", "ja", "zh")
# Audio V2: how far a line's delivery may move the voice (stability 1.0, 0.5 or down to 0.0).
EXPRESSIVENESS = ("robust", "natural", "creative")
DESIGN_MIN_CHARS = 20
DESIGN_MAX_CHARS = 1000
PREVIEW_TEXT_MIN = 100
PREVIEW_TEXT_MAX = 1000

AGE_WORDS = {
    "young_child": "young child",
    "pre_teen": "pre-teen",
    "teenager": "teenage",
    "young_adult": "young adult",
    "middle_aged": "middle-aged",
    "elderly": "elderly",
}
# VS-2: the glossary's life stages, youngest first. VS-9: the stages a pool (adult) voice may not fit.
AGE_ORDER = ("young_child", "pre_teen", "teenager", "young_adult", "middle_aged", "elderly")
YOUNG_STAGES = frozenset({"young_child", "pre_teen", "teenager"})
# Owner review 2026-12-20 (rc4_child_voice_enabled): the ages no ready-made voice fits. Every ready-made voice is an adult's,
# so a child approved with one spoke as a grown man (little 백은호, shot 1-1). Teenagers keep the VS-9 mark only.
CHILD_STAGES = frozenset({"young_child", "pre_teen"})
CHILD_AGE_WORDS = frozenset({"young child", "pre-teen"})  # traits.vocalAge of a profile with no stage
CHILD_TIMBRE = {"male": "boyish", "female": "girlish"}


class Refused(Exception):  # noqa: N818 - named like Rc3ReviewRefused
    """A change the Bible will not make; ``code`` is shown to the PD."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def doc_id(key: str) -> str:
    """The profile's doc id: the SHA-1 hex of its key (UTF-8), as the frontend computes it."""
    return hashlib.sha1(key.encode("utf-8")).hexdigest()


def _norm(value: Any) -> str:
    return "".join(str(value or "").split()).lower()


def character_entities(glossary: Any) -> list[dict[str, Any]]:
    """The glossary's CHARACTER entities that have at least one variant id."""
    out = []
    for entity in glossary if isinstance(glossary, list) else []:
        if not isinstance(entity, dict) or str(entity.get("type") or "").upper() != "CHARACTER":
            continue
        if variant_ids(entity):
            out.append(entity)
    return out


def variant_ids(entity: dict[str, Any]) -> list[str]:
    return [
        v["id"] for v in entity.get("variants") or [] if isinstance(v, dict) and isinstance(v.get("id"), str) and v["id"]
    ]


def entity_for(glossary: Any, speaker: str) -> dict[str, Any] | None:
    """The glossary entity that holds the variant ``speaker``."""
    for entity in glossary if isinstance(glossary, list) else []:
        if isinstance(entity, dict) and speaker in variant_ids(entity):
            return entity
    return None


def _variant(entity: dict[str, Any] | None, speaker: str | None) -> dict[str, Any]:
    variants = [v for v in (entity or {}).get("variants") or [] if isinstance(v, dict)]
    return next((v for v in variants if v.get("id") == speaker), variants[0] if variants else {})


def _age(variant: dict[str, Any]) -> str | None:
    age = str(variant.get("ageCategory") or "")
    return age if age in AGE_ORDER else None


def stage_of(entity: dict[str, Any] | None, speaker: str | None) -> str | None:
    """VS-2/VS-4: the speaker variant's life stage, or None when the variant is not in the glossary
    or has no known ``ageCategory``."""
    for variant in (entity or {}).get("variants") or []:
        if isinstance(variant, dict) and speaker and variant.get("id") == speaker:
            return _age(variant)
    return None


def stages(entity: dict[str, Any] | None) -> list[str]:
    """The entity's distinct known life stages, youngest first."""
    found = {_age(v) for v in (entity or {}).get("variants") or [] if isinstance(v, dict)}
    return [age for age in AGE_ORDER if age in found]


def staged(entity: dict[str, Any] | None) -> bool:
    """VS-3: only a character with two or more distinct stages gets a profile per stage."""
    return len(stages(entity)) >= 2


def stage_variants(entity: dict[str, Any] | None, stage: str) -> list[str]:
    """The variant ids of one stage, in glossary order."""
    return [
        v["id"]
        for v in (entity or {}).get("variants") or []
        if isinstance(v, dict) and isinstance(v.get("id"), str) and v["id"] and _age(v) == stage
    ]


def base_key(key: str | None) -> str:
    """The character's key without its stage: what a stage profile and the base profile share."""
    return str(key or "").split(STAGE_MARK, 1)[0]


def is_stage_key(key: str | None) -> bool:
    return STAGE_MARK in str(key or "")


def entity_gender(entity: dict[str, Any] | None, speaker: str | None = None) -> str | None:
    """The speaker variant's gender, else the first variant's that has one."""
    variants = [v for v in (entity or {}).get("variants") or [] if isinstance(v, dict)]
    ordered = sorted(variants, key=lambda v: v.get("id") != speaker)
    for variant in ordered:
        gender = str(variant.get("gender") or "").strip().lower()
        if gender in ("female", "male"):
            return gender
    return None


def entity_age(entity: dict[str, Any] | None) -> str | None:
    """The life stage one voice for the whole character is chosen for: the oldest known, the present-day person."""
    return next(iter(reversed(stages(entity))), None)


def match_master(name: str, masters: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The one master whose name or alias is ``name``, else the one that contains it (or is
    contained in it). Two candidates is an ambiguous join and gives None, as in #834."""
    needle = _norm(name)
    if not needle:
        return None
    for master in masters:
        if any(_norm(c) == needle for c in (master.get("name"), *(master.get("aliases") or [])) if c):
            return master
    partial = [
        master
        for master in masters
        if any(
            c and (needle in _norm(c) or _norm(c) in needle) for c in (master.get("name"), *(master.get("aliases") or []))
        )
    ]
    return partial[0] if len(partial) == 1 else None


def character_key(name: str, master: dict[str, Any] | None, stage: str | None = None) -> str:
    """The base key, or with ``stage`` (VS-1) the stage profile's key ``{base}#age:{stage}``."""
    if master and master.get("id"):
        base = f"{KEY_MASTER}{master['id']}"
    else:
        base = f"{KEY_NAME}{(name or '').strip()}"
    return f"{base}{STAGE_MARK}{stage}" if stage else base


def find_profile(
    profiles: list[dict[str, Any]], key: str, speaker: str | None, name: str | None
) -> dict[str, Any] | None:
    """The profile for ``key``, else the one that has seen this variant id, else this name.

    VS-1: a stage key is answered only by its own profile, and the fallbacks never return a stage
    profile (it shares its names with the base profile and the other stages)."""
    by_key = next((p for p in profiles if p.get("characterKey") == key), None)
    if by_key or is_stage_key(key):
        return by_key
    profiles = [p for p in profiles if not is_stage_key(p.get("characterKey"))]
    if speaker:
        by_variant = [p for p in profiles if speaker in (p.get("variantIds") or [])]
        if len(by_variant) == 1:
            return by_variant[0]
    needle = _norm(name)
    if needle:
        by_name = [p for p in profiles if needle in {_norm(n) for n in p.get("names") or []}]
        if len(by_name) == 1:
            return by_name[0]
    return None


def used_voices(profiles: list[dict[str, Any]]) -> set[str]:
    return {v for p in profiles if (v := (p.get("voice") or {}).get("providerVoiceId"))}


def seed_traits(entity: dict[str, Any] | None, speaker: str | None = None) -> dict[str, str]:
    """What the glossary already says: gender and life stage. The rest is the PD's to write."""
    traits: dict[str, str] = {}
    gender = entity_gender(entity, speaker)
    if gender:
        traits["genderPresentation"] = gender
    age = AGE_WORDS.get(str(_variant(entity, speaker).get("ageCategory") or ""))
    if age:
        traits["vocalAge"] = age
    return traits


def new_profile(
    *,
    key: str,
    name: str,
    master: dict[str, Any] | None,
    entity: dict[str, Any] | None,
    speaker: str | None,
    voice_id: str,
    source: str,
    model: str,
    project_id: str,
    at: str,
    stage: str | None = None,
    variants: list[str] | None = None,
) -> dict[str, Any]:
    """A draft profile, version 1.

    VS-1: with ``stage`` the profile also records its ``stage`` and ``baseKey``. ``variants`` names
    the ids it speaks for (a stage's own variants, or a staged character's unknown-age ids); without
    it, every variant id of the entity, as before."""
    names = [n for n in dict.fromkeys([name, *(((master or {}).get("aliases")) or [])]) if n]
    if variants is not None:
        variants = list(variants)
    else:
        variants = variant_ids(entity) if entity else []
    if speaker and speaker not in variants:
        variants.append(speaker)
    staged_fields = {"stage": stage, "baseKey": base_key(key)} if stage else {}
    return {
        **staged_fields,
        "characterKey": key,
        "masterId": (master or {}).get("id"),
        "displayName": name or ((master or {}).get("name")) or speaker or key,
        "names": names,
        "variantIds": variants,
        "projectIds": [project_id] if project_id else [],
        "role": (entity or {}).get("role"),
        "status": DRAFT,
        "version": 1,
        "voice": {
            "provider": "elevenlabs",
            "providerVoiceId": voice_id,
            "origin": ORIGIN_PREMADE,
            "model": model,
        },
        "source": source,
        "traits": seed_traits(entity, speaker),
        "languages": {"primary": "ko", "secondary": []},
        "references": [],
        "history": [
            {"version": 1, "voiceId": voice_id, "model": model, "origin": ORIGIN_PREMADE, "change": f"seeded from {source}",
             "by": None, "at": at}
        ],
        "approvedBy": None,
        "approvedAt": None,
        "approvedVersion": None,
    }


def usage_union(profile: dict[str, Any], speaker: str | None, name: str | None, project_id: str | None) -> dict[str, list]:
    """The ids and names this use adds to the profile ({} when it knows them all)."""
    out: dict[str, list] = {}
    if speaker and speaker not in (profile.get("variantIds") or []):
        out["variantIds"] = [speaker]
    if name and _norm(name) not in {_norm(n) for n in profile.get("names") or []}:
        out["names"] = [name]
    if project_id and project_id not in (profile.get("projectIds") or []):
        out["projectIds"] = [project_id]
    return out


def with_voice(
    profile: dict[str, Any],
    voice_id: str,
    *,
    origin: str,
    model: str,
    by: str | None,
    at: str,
    reason: str,
    references: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The profile with a new voice: a new version, back to draft, the change in its history."""
    voice_id = (voice_id or "").strip()
    if not voice_id:
        raise Refused("no_voice", "A voice id is required")
    current = profile.get("voice") or {}
    if current.get("providerVoiceId") == voice_id and current.get("model") == model:
        raise Refused("same_voice", "The profile already has this voice")
    version = int(profile.get("version") or 0) + 1
    out = {
        **profile,
        "version": version,
        "status": DRAFT,
        "voice": {**current, "provider": "elevenlabs", "providerVoiceId": voice_id, "origin": origin, "model": model},
        "history": [
            *(profile.get("history") or []),
            {"version": version, "voiceId": voice_id, "model": model, "origin": origin, "change": reason, "by": by, "at": at},
        ],
        "approvedBy": None,
        "approvedAt": None,
    }
    if references is not None:
        out["references"] = references
    out.pop("designPreviews", None)
    return out


def conflict(profile: dict[str, Any], others: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Another approved profile with the same provider voice, when either one is a main character.

    VS-6: two life stages of one character (the same base key) may share a voice."""
    voice = (profile.get("voice") or {}).get("providerVoiceId")
    mine = base_key(profile.get("characterKey"))
    for other in others:
        if base_key(other.get("characterKey")) == mine or other.get("status") != APPROVED:
            continue
        if (other.get("voice") or {}).get("providerVoiceId") != voice:
            continue
        if ROLE_MAIN in (profile.get("role"), other.get("role")):
            return other
    return None


def is_child(profile: dict[str, Any]) -> bool:
    """A young child or a pre-teen: by the profile's life stage, else by the age its traits say."""
    stage = profile.get("stage")
    if stage:
        return stage in CHILD_STAGES
    return str((profile.get("traits") or {}).get("vocalAge") or "").strip().lower() in CHILD_AGE_WORDS


def needs_designed_voice(profile: dict[str, Any]) -> bool:
    """A child whose voice is a ready-made (adult) one: it must get a voice designed for its age before approval."""
    return is_child(profile) and (profile.get("voice") or {}).get("origin") == ORIGIN_PREMADE


def uses_retired_voice(profile: dict[str, Any]) -> bool:
    """The profile speaks, in its main voice or one language's, with one of the old premades."""
    own = [(profile.get("voice") or {}).get("providerVoiceId"),
           *((entry or {}).get("voiceId") for entry in (profile.get("languageVoices") or {}).values())]
    return any(is_retired_voice(voice) for voice in own)


def approve(
    profile: dict[str, Any], others: list[dict[str, Any]], *, by: str, at: str, child_voice: bool = False
) -> dict[str, Any]:
    """``child_voice`` (``rc4_child_voice_enabled``): a child is never approved with a ready-made adult voice."""
    if not (profile.get("voice") or {}).get("providerVoiceId"):
        raise Refused("no_voice", "The profile has no voice")
    if profile.get("status") == APPROVED:
        raise Refused("already_approved", "The profile is already approved")
    if uses_retired_voice(profile):
        raise Refused("retired_voice", "This is an old voice ElevenLabs has retired. Pick another voice, then approve it")
    if child_voice and needs_designed_voice(profile):
        raise Refused(
            "child_needs_designed_voice",
            "Every ready-made voice is an adult's. Design a voice for this child's age, then approve it",
        )
    clash = conflict(profile, others)
    if clash:
        raise Refused(
            "shared_voice",
            f"{clash.get('displayName') or clash.get('characterKey')} already speaks with this voice",
        )
    return {
        **profile,
        "status": APPROVED,
        "approvedBy": by,
        "approvedAt": at,
        "approvedVersion": profile.get("version"),
        "references": [
            {**ref, "approvedBy": ref.get("approvedBy") or by, "approvedAt": ref.get("approvedAt") or at}
            for ref in profile.get("references") or []
        ],
    }


def with_traits(
    profile: dict[str, Any],
    traits: dict[str, Any],
    languages: dict[str, Any] | None,
    expressiveness: str | None = None,
) -> dict[str, Any]:
    """The profile with the PD's traits (known keys only, trimmed), languages and expressiveness.
    No new version: none of them changes the voice itself."""
    clean: dict[str, str] = {}
    for key in TRAIT_KEYS:
        value = str((traits or {}).get(key) or "").strip()
        if len(value) > MAX_TRAIT_CHARS and key != "description":
            raise Refused("trait_too_long", f"{key} is longer than {MAX_TRAIT_CHARS} characters")
        if len(value) > DESIGN_MAX_CHARS:
            raise Refused("trait_too_long", f"description is longer than {DESIGN_MAX_CHARS} characters")
        if value:
            clean[key] = value
    out = {**profile, "traits": clean}
    if languages is not None:
        primary = str(languages.get("primary") or "").strip().lower()
        if primary not in LANGUAGES:
            raise Refused("bad_language", f"The primary language must be one of {', '.join(LANGUAGES)}")
        secondary = [
            s for s in dict.fromkeys(str(x).strip().lower() for x in languages.get("secondary") or []) if s in LANGUAGES
        ]
        out["languages"] = {"primary": primary, "secondary": [s for s in secondary if s != primary]}
    if expressiveness is not None:
        if expressiveness not in EXPRESSIVENESS:
            raise Refused("bad_expressiveness", f"Expressiveness must be one of {', '.join(EXPRESSIVENESS)}")
        out["voice"] = {**(profile.get("voice") or {}), "expressiveness": expressiveness}
    return out


def design_description(profile: dict[str, Any], *, child_voice: bool = False) -> str:
    """The Voice Design prompt: the PD's description when written, else one built from traits. ``child_voice``
    (``rc4_child_voice_enabled``): a child's built description asks for an adult voice actor's youthful timbre, never
    a child's age, which the provider refuses.

    The provider takes 20-1,000 characters; anything outside that is refused, not cut.
    """
    traits = profile.get("traits") or {}
    text = str(traits.get("description") or "").strip()
    if not text:
        child = child_voice and is_child(profile)
        head = " ".join(t for t in (traits.get("vocalAge"), traits.get("genderPresentation")) if t)
        if child:
            # The provider refuses a description that names a child's age (403 blocked_generation, 2026-12-20): a child
            # is described as an adult voice actor with a youthful timbre, as animation casts them.
            word = CHILD_TIMBRE.get(str(traits.get("genderPresentation") or "").strip().lower(), "youthful")
            parts = [f"A light, bright, {word} voice performed by an adult voice actor, as used for the plucky hero of "
                     "a cartoon"]
        else:
            parts = [f"A {head} voice" if head else "A voice"]
        for key, label in (
            ("pitch", "pitch"),
            ("pitchRange", "pitch range"),
            ("timbre", "timbre"),
            ("texture", "texture"),
            ("resonance", "resonance"),
            ("pace", "pace"),
            ("accent", "accent"),
        ):
            if traits.get(key):
                parts.append(f"{traits[key]} {label}")
        text = ", ".join(parts) + "."
        for key in ("style", "distinguishing"):
            if traits.get(key):
                text += f" {str(traits[key]).rstrip('.')}."
        primary = (profile.get("languages") or {}).get("primary")
        if primary == "ko":
            text += " Speaks Korean natively."
    if not DESIGN_MIN_CHARS <= len(text) <= DESIGN_MAX_CHARS:
        raise Refused(
            "description_length",
            f"The voice description must be {DESIGN_MIN_CHARS}-{DESIGN_MAX_CHARS} characters; write more traits",
        )
    return text


def preview_text(text: str | None) -> str | None:
    """The PD's preview text when it fits the provider's 100-1,000 characters, else None (the
    provider then writes its own)."""
    value = (text or "").strip()
    return value if PREVIEW_TEXT_MIN <= len(value) <= PREVIEW_TEXT_MAX else None


def with_previews(profile: dict[str, Any], previews: list[dict[str, Any]], *, description: str, text: str,
                  by: str | None, at: str) -> dict[str, Any]:
    """The profile holding the latest Voice Design previews (each replaces the last set)."""
    return {
        **profile,
        "designPreviews": previews,
        "design": {"description": description, "text": text, "by": by, "at": at},
    }


def picked_preview(profile: dict[str, Any], generated_voice_id: str) -> dict[str, Any]:
    preview = next(
        (p for p in profile.get("designPreviews") or [] if p.get("generatedVoiceId") == generated_voice_id), None
    )
    if not preview:
        raise Refused("unknown_preview", "That preview is not in the profile's latest design")
    return preview


def designed_reference(profile: dict[str, Any], preview: dict[str, Any]) -> dict[str, Any]:
    """The picked preview kept as the profile's first reference sample (approved with the profile)."""
    return {
        "assetKey": preview.get("key"),
        "url": preview.get("url"),
        "lang": preview.get("language") or (profile.get("languages") or {}).get("primary") or "ko",
        "delivery": "neutral",
        "text": (profile.get("design") or {}).get("text"),
        "approvedBy": None,
        "approvedAt": None,
    }


# --- Audio V3 (intent rc3-names-and-languages-drift): a voice and reference samples per language --

MIN_REFERENCE_CHARS = 10
MAX_REFERENCE_CHARS = 300


def with_language_voice(
    profile: dict[str, Any], lang: str, voice_id: str, *, by: str | None, at: str, reason: str
) -> dict[str, Any]:
    """The profile with a voice for one language (the audit's fallback when identity does not hold
    across languages): a new version, back to draft. Setting the main voice removes the entry."""
    lang = (lang or "").strip().lower()
    voice_id = (voice_id or "").strip()
    if lang not in LANGUAGES:
        raise Refused("bad_language", f"The language must be one of {', '.join(LANGUAGES)}")
    if not voice_id:
        raise Refused("no_voice", "A voice id is required")
    voices = dict(profile.get("languageVoices") or {})
    current = (voices.get(lang) or {}).get("voiceId")
    main = (profile.get("voice") or {}).get("providerVoiceId")
    if voice_id == main:
        if not current:
            raise Refused("same_voice", "This language already uses the main voice")
        voices.pop(lang)
        change = f"{lang}: back to the main voice ({reason})"
    elif voice_id == current:
        raise Refused("same_voice", "This language already uses this voice")
    else:
        voices[lang] = {"voiceId": voice_id, "by": by, "at": at}
        change = f"{lang}: {reason}"
    version = int(profile.get("version") or 0) + 1
    return {
        **profile,
        "languageVoices": voices,
        "version": version,
        "status": DRAFT,
        "approvedBy": None,
        "approvedAt": None,
        "history": [
            *(profile.get("history") or []),
            {"version": version, "voiceId": voice_id, "lang": lang, "model": (profile.get("voice") or {}).get("model"),
             "origin": ORIGIN_PREMADE, "change": change, "by": by, "at": at},
        ],
    }


def language_voice(profile: dict[str, Any], lang: str | None) -> str | None:
    """The voice that speaks ``lang``: its own when set, else the main voice."""
    own = ((profile.get("languageVoices") or {}).get(lang or "") or {}).get("voiceId")
    return own or (profile.get("voice") or {}).get("providerVoiceId")


def reference_text(text: str | None) -> str:
    value = " ".join((text or "").split())
    if not MIN_REFERENCE_CHARS <= len(value) <= MAX_REFERENCE_CHARS:
        raise Refused("bad_text", f"A reference line is {MIN_REFERENCE_CHARS}-{MAX_REFERENCE_CHARS} characters")
    return value


def with_reference(profile: dict[str, Any], reference: dict[str, Any]) -> dict[str, Any]:
    """The profile with a new reference sample, replacing the one of the same language and delivery.
    Not approved yet; no new version (the voice did not change)."""
    same = (reference.get("lang"), reference.get("delivery"))
    kept = [r for r in profile.get("references") or [] if (r.get("lang"), r.get("delivery")) != same]
    return {**profile, "references": [*kept, {**reference, "approvedBy": None, "approvedAt": None}]}


def approve_reference(profile: dict[str, Any], asset_key: str, *, by: str, at: str) -> dict[str, Any]:
    references = profile.get("references") or []
    if not any(r.get("assetKey") == asset_key for r in references):
        raise Refused("not_found", "No such reference sample")
    return {
        **profile,
        "references": [
            {**r, "approvedBy": by, "approvedAt": at} if r.get("assetKey") == asset_key else r for r in references
        ],
    }
