"""Audio V0 (intent rc3-dialogue-audio-breaks-on-ordinary-lines): a line's spoken language.

Detected from the script the line is written in, which is what the TTS reads: Hangul is Korean,
Latin letters are English. A line with both is spoken mostly in one and partly in the other, so
the other goes to STT as a secondary language. No model call.
"""

from __future__ import annotations

import re

_HANGUL = re.compile(r"[ᄀ-ᇿ㄰-㆏가-힣]")
_LATIN = re.compile(r"[A-Za-z]")
# A couple of Latin letters (an initial, "OK") do not make a line English.
_MIN_SECONDARY = 2


def detect(text: str) -> dict[str, object]:
    """``{"primary": "ko" | "en" | None, "secondary": [...]}`` (ISO-639-1)."""
    ko = len(_HANGUL.findall(text or ""))
    en = len(_LATIN.findall(text or ""))
    if not ko and not en:
        return {"primary": None, "secondary": []}
    primary = "ko" if ko >= en else "en"
    minor = en if primary == "ko" else ko
    other = "en" if primary == "ko" else "ko"
    return {"primary": primary, "secondary": [other] if minor >= _MIN_SECONDARY else []}


def cache_suffix(language: dict[str, object] | None) -> str:
    """A short key part for caches that depend on the language (``ko``, ``en+ko``, ``auto``)."""
    if not language:
        return "auto"
    primary = str(language.get("primary") or "auto")
    secondary = [str(s) for s in language.get("secondary") or []]
    return "+".join([primary, *secondary])


# --- Audio V3 (intent rc3-names-and-languages-drift): segments, fallback, romanised Korean -------

# Korean in Latin letters (Revised Romanization). A word made only of such syllables and holding a
# vowel English rarely writes (eo, eu, ae, ui) is flagged, as are a few common words. A flag only:
# no model decides it.
_ONSET = "(?:kk|tt|pp|ss|jj|ch|g|n|d|r|l|m|b|s|j|k|t|p|h)?"
_VOWEL = "(?:yae|yeo|wae|ae|ya|eo|ye|wa|oe|yo|wo|we|wi|yu|eu|ui|a|e|o|u|i)"
_CODA = "(?:ng|k|n|t|l|m|p)?"
_ROMAN_WORD = re.compile(rf"^(?:{_ONSET}{_VOWEL}{_CODA}){{2,}}$")
_KOREAN_CLUSTER = re.compile(r"eo|eu|ae|ui")
_ROMAN_COMMON = frozenset({
    "oppa", "unnie", "eonni", "hyung", "hyeong", "noona", "nuna", "aigoo", "aigo", "annyeong",
    "saranghae", "gamsahamnida", "kamsahamnida", "daebak", "jinjja", "jinja", "mianhae", "omo",
    "ajumma", "ajusshi", "ahjussi", "sunbae", "hoobae", "maknae", "yeobo", "chingu", "eomma",
    "omma", "halmeoni", "harabeoji", "aniyo", "gwaenchana", "kenchana", "hwaiting",
})
# English words the syllable rule would otherwise flag.
_ENGLISH = frozenset({"people", "museum", "eureka", "petroleum", "linoleum", "nucleus", "aeon", "paean"})
_WORD = re.compile(r"[A-Za-z]+")


def romanised_korean(text: str) -> list[str]:
    """Latin-script words that look like romanised Korean, in order, once each."""
    out: list[str] = []
    for word in _WORD.findall(text or ""):
        low = word.lower()
        looks = len(low) >= 5 and low not in _ENGLISH and _ROMAN_WORD.match(low) and _KOREAN_CLUSTER.search(low)
        if (low in _ROMAN_COMMON or looks) and low not in out:
            out.append(low)
    return out


def segment_language(text: str) -> str | None:
    primary = detect(text).get("primary")
    return str(primary) if primary else None


def resolve_line(text: str, fallback: str | None = None) -> dict[str, object]:
    """The line's language with V3's additions: a line with no letters takes ``fallback`` (the
    character's primary language), and romanised Korean is flagged."""
    language = detect(text)
    if not language["primary"] and fallback:
        language = {"primary": fallback, "secondary": []}
    flagged = romanised_korean(text)
    return {**language, "flags": {"romanisedKorean": flagged}} if flagged else language


def tts_language_code(language: dict[str, object] | None) -> str | None:
    """``language_code`` for TTS: the primary language of a line in one language, else None (a
    mixed line is left to the model)."""
    if not language or language.get("secondary"):
        return None
    primary = language.get("primary")
    return str(primary) if primary else None
