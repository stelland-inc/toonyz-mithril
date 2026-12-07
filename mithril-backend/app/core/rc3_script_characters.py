"""CD-103 (2026-12-07): the characters a run's script names that the project's glossary does not list. Pure: no I/O.

The script writer may add a person Story setup never named (a demo run's ``C_NEW_DREAM_BOY``, "꿈속 남자아이"). The
Step 3 records and the Voice Bible were made from the glossary only, so such a person had no record to approve before
Direction and no voice to approve before the video plan. This module says who they are, from the run's own script and
story pack, for two readers:

- the K-2 record routes (``app/api/routes/rc3_step3_records.py``): ``script_only`` gives the IDs as the resolver takes
  them (``rc3_step3_resolver.entries(glossary, script_ids)``, audit C-03), so the owner is **asked** about each (never
  matched or made without the owner: the resolver's own rule);
- the Voice Bible (``app/workers/handlers/rc3_voices.py``): ``script_only_speakers`` and ``voice_entity``, a draft
  voice's name, gender and life stage, read from the story pack's own words. A hint is a suggestion on a draft, never
  approved here.

Which IDs: those a beat of the script names (``actor_refs``, what the Direction gate reads), not listed by any glossary
entity, not an item (``I_``: the gate does not check props) or a place (``L_``: places get no record, D-2), and not the
unknown speaker. An ID is read one way on both paths (fix pass, CD103R-Low-6): trimmed and in NFC, as the resolver
stores it (``rc3_step3_resolver.entries``).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from app.core.rc3_dialogue import _beat_speaker
from app.core.rc3_direction import is_item_ref
from app.core.rc3_script import UNKNOWN_SPEAKER
from app.core.rc3_voices import description_gender

CHARACTER = "CHARACTER"
PLACE_PREFIX = "L_"

# The glossary's life stages by age in years (the ID converter's own ranges, ``app/prompts/id_converter.py``).
_STAGE_BY_YEARS = ((6, "young_child"), (11, "pre_teen"), (17, "teenager"), (29, "young_adult"), (55, "middle_aged"))
_OLDEST = "elderly"
_NATIVE_UNITS = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9}
_NATIVE_TENS = {"열": 10, "스물": 20, "스무": 20, "서른": 30, "마흔": 40, "쉰": 50, "예순": 60, "일흔": 70, "여든": 80,
                "아흔": 90}
_UNITS = "|".join(sorted(_NATIVE_UNITS, key=len, reverse=True))
_TENS = "|".join(sorted(_NATIVE_TENS, key=len, reverse=True))
# 여덟 살, 열일곱 살, 스무 살 (a native number before 살); 8살, 8 세, 8살인, 12살의 (digits before 살 or 세, a particle
# or copula after). Not an age: 살았다 (lived), 세기 / 세대 (a century, a generation), and a difference in age
# ("열 살 많은 형", "다섯 살 차이").
_NOT_AN_AGE = r"(?!\s?(?:많|적|어리|어린|위|아래|차이|연상|연하))"
_NATIVE_YEARS = re.compile(rf"(?<![가-힣])(?:({_TENS})\s?)?({_UNITS})?\s?살(?![았었]){_NOT_AN_AGE}")
_DIGIT_YEARS = re.compile(rf"(?<!\d)(\d{{1,3}})\s?(?:살(?![았었])|세(?![기대]))(?![\d]){_NOT_AN_AGE}")
_ENGLISH_YEARS = re.compile(r"(?<!\d)(\d{1,3})[- ]?(?:years?|yrs?)[- ]?old\b|\baged?\s(\d{1,3})\b", re.IGNORECASE)
# Words of a life stage, when no age is given in years.
_INFANT = re.compile(r"아기|갓난|영아|유아|\b(?:baby|infant|toddler)\b", re.IGNORECASE)
# A child word names the person it is said of, not a child someone holds ("아이를 업은": the object particle).
_CHILD = re.compile(r"(?<![가-힣])(?:남자|여자|어린)?\s?아이(?![가-힣])|(?<![가-힣])(?:남자|여자|어린)?\s?아이(?=[가는의도와랑에]|들)"
                    r"|어린이|꼬마|초등학생|\b(?:child|kid|boy|girl)\b", re.IGNORECASE)
# English gender words (fix pass, CD103R-Low-3); the Korean cues are ``rc3_voices.description_gender``'s.
_EN_MALE = re.compile(r"\b(?:boy|man|male|son|brother|father|king|prince|gentleman)\b", re.IGNORECASE)
_EN_FEMALE = re.compile(r"\b(?:girl|woman|female|daughter|sister|mother|queen|princess|lady)\b", re.IGNORECASE)
_TEEN = re.compile(r"십대|청소년|중학생|고등학생|\bteen(?:age|ager)?\b", re.IGNORECASE)


def _text(value: Any) -> str:
    return unicodedata.normalize("NFC", value) if isinstance(value, str) else ""


def _id(value: Any) -> str | None:
    """A script ID, read as the resolver stores it: trimmed and in NFC; None for what is no ID."""
    text = unicodedata.normalize("NFC", value).strip() if isinstance(value, str) else ""
    return text or None


def glossary_ids(glossary: Any) -> set[str]:
    """Every variant ID of every glossary entity, of any type."""
    out: set[str] = set()
    for entity in glossary if isinstance(glossary, list) else []:
        variants = entity.get("variants") if isinstance(entity, dict) else None
        for variant in variants if isinstance(variants, list) else []:
            script_id = _id(variant.get("id")) if isinstance(variant, dict) else None
            if script_id:
                out.add(script_id)
    return out


def _beats(script: Any) -> list[dict[str, Any]]:
    scenes = script.get("scenes") if isinstance(script, dict) else None
    out: list[dict[str, Any]] = []
    for scene in scenes if isinstance(scenes, list) else []:
        beats = scene.get("beats") if isinstance(scene, dict) else None
        out += [beat for beat in (beats if isinstance(beats, list) else []) if isinstance(beat, dict)]
    return out


def _entities(story_pack: Any) -> dict[str, dict[str, Any]]:
    entities = story_pack.get("entities") if isinstance(story_pack, dict) else None
    out: dict[str, dict[str, Any]] = {}
    for entity in entities if isinstance(entities, list) else []:
        script_id = _id(entity.get("entity_id")) if isinstance(entity, dict) else None
        if script_id and script_id not in out:
            out[script_id] = entity
    return out


def _person(script_id: str, listed: set[str]) -> bool:
    return (script_id not in listed and script_id != UNKNOWN_SPEAKER and not is_item_ref(script_id)
            and not script_id.startswith(PLACE_PREFIX))


def name_of(story_pack: Any, script_id: str) -> str:
    """The name the run's story pack gives an ID (its ``display_name``), or ""."""
    return _text(_entities(story_pack).get(script_id, {}).get("display_name")).strip()


def script_only(script: Any, story_pack: Any, glossary: Any) -> list[dict[str, Any]]:
    """The people the script's beats name that no glossary entity lists, first named first: ``{id, type, name}``, as
    ``rc3_step3_resolver.entries`` takes its ``script_ids`` (the name is the story pack's, "" when it gives none)."""
    listed = glossary_ids(glossary)
    seen: list[str] = []
    for beat in _beats(script):
        refs = beat.get("actor_refs")
        for ref in refs if isinstance(refs, list) else []:
            script_id = _id(ref)
            if script_id and script_id not in seen and _person(script_id, listed):
                seen.append(script_id)
    return [{"id": script_id, "type": CHARACTER, "name": name_of(story_pack, script_id)} for script_id in seen]


def script_only_speakers(script: Any, glossary: Any) -> list[str]:
    """The single speaker of each dialogue beat (as ``rc3_voice_identity.speakers`` reads a beat) that no glossary entity
    lists, first spoken first."""
    listed = glossary_ids(glossary)
    out: list[str] = []
    for beat in _beats(script):
        if beat.get("kind") != "dialogue":
            continue
        speaker = _id(_beat_speaker(beat))
        if speaker and speaker not in out and _person(speaker, listed):
            out.append(speaker)
    return out


def _stage(years: int) -> str:
    return next((stage for most, stage in _STAGE_BY_YEARS if years <= most), _OLDEST)


def gender_hint(text: Any) -> str | None:
    """``female`` / ``male`` when one side's words (Korean cues or English words) and not the other's are in the text."""
    body = _text(text)
    korean = description_gender(body)
    female = korean == "female" or bool(_EN_FEMALE.search(body))
    male = korean == "male" or bool(_EN_MALE.search(body))
    if female == male:
        return None
    return "female" if female else "male"


def _years(text: str) -> int | None:
    """An age in years the text states, or None."""
    for match in _NATIVE_YEARS.finditer(text):
        tens, units = match.group(1), match.group(2)
        if tens or units:
            return _NATIVE_TENS.get(tens or "", 0) + _NATIVE_UNITS.get(units or "", 0)
    for pattern in (_DIGIT_YEARS, _ENGLISH_YEARS):
        match = pattern.search(text)
        if match:
            return int(next(g for g in match.groups() if g))
    return None


def _words(text: str) -> str | None:
    """A life stage the text's words say, without an age in years, or None."""
    for pattern, stage in ((_INFANT, "young_child"), (_CHILD, "pre_teen"), (_TEEN, "teenager")):
        if pattern.search(text):
            return stage
    return None


def age_hint(text: Any) -> str | None:
    """The life stage (the glossary's ``ageCategory``) a text states: an age in years first, then a word of a stage
    (an infant, a child, a teenager). None when it says neither. A hint only."""
    body = _text(text)
    years = _years(body)
    return _stage(years) if years is not None else _words(body)


def voice_entity(story_pack: Any, speaker: str) -> dict[str, Any]:
    """A glossary-shaped entity for a script-only speaker's draft voice: the story pack's name, and the gender and life
    stage its name and facts state. The name's own words come first (fix pass, CD103R-Low-3: facts may name someone
    else's age): ``age_hint`` of the name, then of the facts. Unknown is None."""
    entity = _entities(story_pack).get(speaker, {})
    name, said = name_of(story_pack, speaker), _text(entity.get("facts"))
    gender = gender_hint(name) or gender_hint(said)
    age = age_hint(name) or age_hint(said)
    return {"name": name, "type": CHARACTER, "role": None,
            "variants": [{"id": speaker, "gender": gender, "ageCategory": age}]}
