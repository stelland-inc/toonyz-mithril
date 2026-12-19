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
from app.core.rc3_voices import english_sides, korean_sides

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
# 40대, 사십대: somebody in those years ("버스 20대" counts buses; 이십대 is no 십대).
_DECADE = {"이십": 20, "삼십": 30, "사십": 40, "오십": 50, "육십": 60, "칠십": 70, "팔십": 80, "구십": 90}
_KOREAN_DECADE = re.compile(
    rf"(?<![가-힣])({'|'.join(_DECADE)})대(?!로변)|(?<!\d)(?<!차 )(?<!버스 )(?<!트럭 )([1-9]0)대(?=$|[\s,.·)]|의\s|초|중|후|남|여|로\s?보)")
# English ages, in digits or in words: "a twenty-year-old woman", "aged forty", "a boy of ten", "8 years of age".
_EN_UNITS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
                                        "fifteen sixteen seventeen eighteen nineteen".split(), start=1)}
_EN_TENS = {w: n * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2)}
_EN_TEN = "|".join(_EN_TENS)
_EN_UNIT = "|".join(sorted(_EN_UNITS, key=len, reverse=True))
_EN_NUMBER = rf"(?:(?<!\d)\d{{1,3}}|\b(?:{_EN_TEN})(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?|\b(?:{_EN_UNIT}))"
_ENGLISH_YEARS = re.compile(
    # not the age of a thing: "a ten-year-old scar"
    rf"({_EN_NUMBER})[- ]?(?:(?:years?|yrs?)[- ]?old\b(?![- ](?:scars?|wounds?|houses?|homes?|buildings?|cars?|trees?|"
    r"coats?|clothes|letters?|photos?|photographs?|memor(?:y|ies)|cases?|wine|whisk(?:e)?y|secrets?|grudge)\b)"
    rf"|years?\sof\sage\b)|\b(?:aged?|age\sof)\s(?:about\s|around\s)?({_EN_NUMBER})\b(?!['\u2019]?s\b)"
    rf"|\b(?:boy|girl|child|kid|man|woman|lady|youth)\sof\s(?:about\s|around\s|only\s|just\s)?({_EN_NUMBER})\b"
    r"(?!\s(?:words?|faces?|minds?|hearts?|names?|years\sin)\b)", re.IGNORECASE)
# "in his forties", "mid-30s", "a woman in her early twenties", "40-something"; never an era ("in the 80s", "the 1990s").
_ENGLISH_DECADE = re.compile(
    r"(?P<era>\bthe\s+)?(?P<whose>\b(?:his|her|their|my)\s+)?(?P<part>\b(?:early|mid|middle|late)[- ]?(?:to[- ]late[- ])?)?"
    rf"(?:(?<!\d)(?P<digits>[2-9]0)['\u2019]?s\b|\b(?P<word>{'|'.join(w[:-1] + 'ie' for w in _EN_TENS)})s\b)"
    rf"|(?:(?<!\d)(?P<some>[2-9]0)|\b(?P<somes>{_EN_TEN}))[- ]?something\b", re.IGNORECASE)
# Words of a life stage, when no age is given in years.
_INFANT = re.compile(r"아기|갓난|영아|유아")
# A child word names the person it is said of, not a child someone holds ("아이를 업은": the object particle).
_CHILD = re.compile(r"(?<![가-힣])(?:남자|여자|어린)?\s?아이(?![가-힣])|(?<![가-힣])(?:남자|여자|어린)?\s?아이(?=[가는의도와랑에]|들)"
                    r"|어린이|꼬마|초등학생")
_TEEN = re.compile(r"(?<![가-힣])십대|청소년|중학생|고등학생")
# The same stages in English. The teenager comes before the child: a "teenage girl" and a "high school boy" are teenagers.
_PUPIL = r"(?:er|[- ](?:student|pupil|boy|girl|kid|senior|junior|freshman|sophomore))s?"
_EN_STAGES = (
    ("teenager", re.compile(rf"\b(?:teen(?:s|age[dr]?|agers)?|adolescents?|(?:high|middle|secondary|junior\shigh)[- ]school{_PUPIL})\b", re.I)),
    ("pre_teen", re.compile(rf"\b(?:(?:elementary|primary|grade)[- ]school{_PUPIL}|schoolchild(?:ren)?|pre-?teens?|child(?:ren)?|kids?|boys?|girls?)\b", re.I)),
    ("young_child", re.compile(r"\b(?:baby|infant|toddler|newborn)\b(?![- ]?(?:face|faced|blue|pink|fat|steps?|shower)\b)", re.I)),
)
# Somebody else's, or long ago: "with a child", "carrying a baby", "mother of two boys", "has a teenage daughter", "as a child".
_NOT_THEM = re.compile(
    r"\b(?:with|without|of|for|to|as|like|by|from|carrying|carries|holding|holds|raising|raises|hugging|has|have|had|lost|"
    r"protects?|protecting|saved|saves|her|his|their|when\s(?:he|she|they)\s(?:was|were))\s"
    r"(?:(?:a|an|the|his|her|their|two|three|four|five|several|many|some|only|both)\s)*(?:(?:small|little|young|lost|sick|own|"
    r"dead|crying|sleeping|newborn)\s)*$", re.I)
_OWNS = re.compile(r"['\u2019]s?\b|[- ](?:daughter|son|sister|brother)s?\b", re.I)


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
    sides = korean_sides(body), english_sides(body)
    female, male = any(s[0] for s in sides), any(s[1] for s in sides)
    if female == male:
        return None
    return "female" if female else "male"


def _years(text: str) -> int | None:
    """An age in years the text states, or None."""
    for match in _NATIVE_YEARS.finditer(text):
        tens, units = match.group(1), match.group(2)
        if tens or units:
            return _NATIVE_TENS.get(tens or "", 0) + _NATIVE_UNITS.get(units or "", 0)
    match = _DIGIT_YEARS.search(text)
    if match:
        return int(match.group(1))
    for match in _ENGLISH_YEARS.finditer(text):
        years = _number(next(g for g in match.groups() if g))
        if match.group(3) is None or years > 2:  # "a man of two minds"
            return years
    return None


def _number(said: str) -> int:
    """An English number below a hundred, or digits."""
    if said.isdigit():
        return int(said)
    return sum(_EN_TENS.get(w, 0) + _EN_UNITS.get(w, 0) for w in re.split(r"[- ]", said.lower()))


def _decade(text: str) -> int | None:
    """The middle of the ten years a text puts somebody in ("40대", "사십대", "in his forties": 45), or None."""
    match = _KOREAN_DECADE.search(text)
    if match:
        return (_DECADE.get(match.group(1) or "") or int(match.group(2))) + 5
    for match in _ENGLISH_DECADE.finditer(text):
        said = match.groupdict()
        if said["some"] or said["somes"]:
            return _number(said["some"] or said["somes"]) + 5
        start = match.start() == 0 or text[:match.start()].rstrip()[-1:] in ("", ",", ";", "(", ":")
        if not said["era"] and (said["whose"] or said["part"] or start):
            return (int(said["digits"]) if said["digits"] else _EN_TENS[said["word"].lower()[:-2] + "y"]) + 5
    return None


def _words(text: str) -> str | None:
    """A life stage the text's words say, without an age in years, or None."""
    for pattern, stage in ((_INFANT, "young_child"), (_CHILD, "pre_teen"), (_TEEN, "teenager")):
        if pattern.search(text):
            return stage
    for stage, pattern in _EN_STAGES:
        if any(not _NOT_THEM.search(text[max(0, m.start() - 80):m.start()]) and not _OWNS.match(text, m.end()) for m in pattern.finditer(text)):
            return stage
    return None


def age_hint(text: Any) -> str | None:
    """The life stage (the glossary's ``ageCategory``) a text states: an age in years or in tens first, then a word of a stage
    (an infant, a child, a teenager). None when it says neither. A hint only."""
    body = _text(text)
    years = _years(body)
    if years is None:
        years = _decade(body)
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
