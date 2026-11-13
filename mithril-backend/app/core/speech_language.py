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
