"""RC3 voice list and selection (#1033).

Thirteen vetted Korean ElevenLabs Voice Library voices (``rc3_voices.json``): twelve character
voices (six female, six male) and one narrator no character can get. The frontend mirrors this
module in ``src/lib/rc3/voices.ts``; ``tests/fixtures/rc3_voice_parity.json`` holds both in step.

Order of choice for a speaker: the PD's pick (a listed character voice) -> the automatic voice,
a hash of the variant ID over the character voices of the speaker's gender (all twelve when the
gender is unknown). Gender: glossary first, then a deterministic cue match on the description.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

import httpx

from app.core.voice_assignment import GENDERS, _hash

_VOICES_PATH = Path(__file__).with_name("rc3_voices.json")

FEMALE_CUES = ("여성", "여자", "소녀", "아가씨", "영애", "공주", "황후", "여왕", "할머니")
MALE_CUES = ("남성", "남자", "소년", "왕자", "공자", "도련님", "할아버지")

# #1122 D8: English descriptions have no Korean cue, so these are read when the text has none and is written in English
# ("나린 is a young woman": the name is Korean, the sentence is not). Whole words, so "man" is not found in "woman" or "manager". ``he`` and ``she`` are
# read beside the words that say what somebody is; ``his``, ``him`` and ``her`` speak of somebody else as often, so they count
# only when nothing else does. src/lib/rc3/voices.ts holds the same.
_HANGUL = re.compile("[가-힣]")
_EN = re.IGNORECASE | re.ASCII
_FEMALE_WORDS = re.compile(
    r"\b(?:woman|women|female|girl|schoolgirl|lady|queen|empress|princess|duchess|countess|baroness|mother|mom|mum|mommy|"
    r"mama|grandmother|grandma|granny|wife|widow|daughter|sister|aunt|auntie|niece|bride|girlfriend|waitress|actress|"
    r"heroine|witch|goddess|she)\b", _EN
)
_MALE_WORDS = re.compile(
    r"\b(?:man|men|male|boy|schoolboy|gentleman|king|emperor|prince|duke|baron|father|dad|daddy|papa|grandfather|grandpa|"
    r"husband|widower|son|brother|uncle|nephew|groom|boyfriend|waiter|he)\b", _EN
)
_HER = re.compile(r"\b(?:her|hers)\b", _EN)
_HIS = re.compile(r"\b(?:him|his)\b", _EN)
# Whose, not who: "the king's daughter", "the daughter of the king" ("she's" is "she is").
_OWNER = re.compile(r"(?<![A-Za-z])(?!(?:he|she|it|who|that)['\u2019]s)[A-Za-z\u3131-\ud7a3.-]{1,40}['\u2019]s(?![A-Za-z])", _EN)
_OF_WHOM = re.compile(
    r"\b(daughter|son|wife|widow|husband|mother|father|sister|brother|niece|nephew|aunt|uncle|grandmother|grandfather|friend|"
    r"servant|maid|guard|secretary|student|teacher)\s+of\s+(?:the|a|an|his|her|their|my|our)\s+[A-Za-z-]+", _EN
)


@lru_cache(maxsize=1)
def load_voices() -> tuple[dict, ...]:
    """All thirteen voices, in file order."""
    return tuple(json.loads(_VOICES_PATH.read_text(encoding="utf-8")))


def narrator_voice() -> dict:
    return next(v for v in load_voices() if v.get("narrator"))


NARRATOR_VOICE_ID: str = narrator_voice()["id"]

# Recorded on a clip next to ``lipsyncVoice`` once its voices came from this list (#1033 R7).
VOICE_LIST_VERSION = "rc3-v1"


def character_voices(gender: str | None = None) -> list[dict]:
    """Non-narrator voices; only those of ``gender`` when it is ``female`` / ``male``."""
    voices = [v for v in load_voices() if not v.get("narrator")]
    if gender in GENDERS:
        voices = [v for v in voices if v["gender"] == gender]
    return voices


def description_gender(text: str | None) -> str | None:
    """``female`` / ``male`` when exactly one side's cue appears in ``text``; else None. The Korean cues, and where the
    text has none of them, the English words."""
    body = text or ""
    female, male = korean_sides(body)
    if not female and not male and _in_english(body):
        female, male = english_sides(body)
    if female == male:
        return None
    return "female" if female else "male"


def _in_english(text: str) -> bool:
    """More English words than Korean ones: an English sentence with Korean names, never a Korean one with a gloss."""
    return len(re.findall(r"[A-Za-z]+", text)) > len(re.findall(r"[가-힣]+", text))


def korean_sides(text: str) -> tuple[bool, bool]:
    """``(female, male)``: which sides' Korean cues the text holds."""
    if not _HANGUL.search(text):
        return False, False
    return any(cue in text for cue in FEMALE_CUES), any(cue in text for cue in MALE_CUES)


def english_sides(text: str) -> tuple[bool, bool]:
    """``(female, male)``: which sides' English words the text says of somebody, not of whom they belong to."""
    said = _OF_WHOM.sub(r"\1", _OWNER.sub(" ", text))
    female, male = bool(_FEMALE_WORDS.search(said)), bool(_MALE_WORDS.search(said))
    if not female and not male:
        female, male = bool(_HER.search(said)), bool(_HIS.search(said))
    return female, male


ELEVENLABS_VOICE_URL = "https://api.elevenlabs.io/v1/voices/{voice_id}"
CHECK_TIMEOUT_SECONDS = 20.0


async def check_rc3_voices(api_key: str, client: httpx.AsyncClient | None = None) -> list[str]:
    """Problems with the listed voices, one line each; empty when all thirteen are healthy (``check_voices``)."""
    return await check_voices(api_key, [(v["id"], f"{v['name']} ({v['id']})") for v in load_voices()], client)


async def check_voices(
    api_key: str, voices: list[tuple[str, str]], client: httpx.AsyncClient | None = None
) -> list[str]:
    """Problems with ``(voice ID, label)`` voices, one line each.

    ``GET /v1/voices/{id}`` per voice. A problem is: the voice is missing (404), it resolves to a
    different ``voice_id`` (a retired voice redirects), it has ``disable_at_unix`` set (ElevenLabs
    will remove it), or the call failed. Never raises: the check must not break a job.
    """
    problems: list[str] = []
    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=CHECK_TIMEOUT_SECONDS)
    try:
        for voice_id, label in voices:
            try:
                response = await http.get(
                    ELEVENLABS_VOICE_URL.format(voice_id=voice_id),
                    headers={"xi-api-key": api_key},
                )
            except httpx.HTTPError as exc:
                problems.append(f"{label}: check failed: {exc}")
                continue
            if response.status_code == 404:
                problems.append(f"{label}: missing on the account")
                continue
            if response.status_code >= 400:
                problems.append(f"{label}: check failed: HTTP {response.status_code}")
                continue
            body = response.json()
            if body.get("voice_id") != voice_id:
                problems.append(f"{label}: redirects to {body.get('voice_id')}")
            elif body.get("disable_at_unix"):
                problems.append(f"{label}: ElevenLabs removes it at unix {body['disable_at_unix']}")
    finally:
        if owns_client:
            await http.aclose()
    return problems


def glossary_descriptions(glossary: object) -> dict[str, str]:
    """Variant ID -> its glossary ``description`` (blank ones left out)."""
    found: dict[str, str] = {}
    for entity in glossary if isinstance(glossary, list) else []:
        if not isinstance(entity, dict):
            continue
        for variant in entity.get("variants") or []:
            if not isinstance(variant, dict):
                continue
            vid, text = variant.get("id"), variant.get("description")
            if isinstance(vid, str) and vid and isinstance(text, str) and text.strip():
                found[vid] = text
    return found


def clip_speakers(clip: dict) -> dict[str, str]:
    """Speaker -> the voice ID a clip shipped with, from its ``lipsyncVoice`` (an object for a
    lip-synced clip, a list for a muxed one). The narrator (no speaker) is left out."""
    recorded = clip.get("lipsyncVoice")
    entries = [recorded] if isinstance(recorded, dict) else recorded if isinstance(recorded, list) else []
    found: dict[str, str] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        speaker, voice = entry.get("speaker"), entry.get("voiceId")
        if isinstance(speaker, str) and speaker and isinstance(voice, str):
            found.setdefault(speaker, voice)
    return found


def clip_voices_current(clip: dict, voices: dict[str, str], picks: dict[str, str] | None) -> bool:
    """Whether a clip's recorded voices still match the voices its speakers have now (#1033 R7).

    ``voices`` is each speaker's voice now (``resolve_voice``). A clip made with this list
    (``voiceList`` set) compares every speaker. An older clip (voices from the retired pool, no
    ``voiceList``) compares only a speaker the PD has picked a voice for, so deploying the new
    list does not stale finished clips. A clip with no ``lipsyncVoice`` keeps today's state.
    """
    versioned = bool(clip.get("voiceList"))
    for speaker, recorded in clip_speakers(clip).items():
        if not versioned and not (picks or {}).get(speaker):
            continue
        now = voices.get(speaker)
        if now and now != recorded:
            return False
    return True


def automatic_voice(variant_id: str, gender: str | None = None) -> str:
    """Deterministic voice for ``variant_id``; never the narrator."""
    pool = character_voices(gender)
    return pool[_hash(variant_id) % len(pool)]["id"]


def resolve_voice(
    variant_id: str,
    picks: dict[str, str] | None = None,
    gender: str | None = None,
    description: str | None = None,
) -> str:
    """The voice for a character: a valid PD pick, else the automatic voice.

    ``gender`` is the glossary gender; when it is not female / male the ``description`` cues
    decide. A pick that is not a listed character voice (stale or the narrator) is ignored.
    """
    pick = (picks or {}).get(variant_id)
    if pick and any(v["id"] == pick for v in character_voices()):
        return pick
    resolved = gender if gender in GENDERS else description_gender(description)
    return automatic_voice(variant_id, resolved)
