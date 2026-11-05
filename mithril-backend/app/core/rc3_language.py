"""RC3 output language check (#1010): how much Korean is in text bound for a provider.

Provider-bound RC3 fields (`start_state`, `visual_instruction`, `provider_prompt`) are meant to be
English. This module measures the Hangul share of the text actually sent, after removing spans
that are allowed to stay Korean: quoted dialogue / on-screen text and known asset names. The
result is recorded, never enforced (warn-only, measure-first).

Pure logic: no provider, Firestore or S3 calls.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

# Flag when more than this share of letters is Hangul. Starting value; the baseline audit
# (scripts/audit_rc3_language.py) confirms or moves it.
FLAG_SHARE = 0.05

# Quoted spans keep the script's wording: "...", “...”, 「...」, 『...』.
_QUOTED = re.compile(r'"[^"]*"|“[^”]*”|「[^」]*」|『[^』]*』')


def _is_hangul(ch: str) -> bool:
    o = ord(ch)
    return (
        0xAC00 <= o <= 0xD7A3  # syllables
        or 0x1100 <= o <= 0x11FF  # jamo
        or 0x3130 <= o <= 0x318F  # compatibility jamo
        or 0xA960 <= o <= 0xA97F  # jamo extended-A
        or 0xD7B0 <= o <= 0xD7FF  # jamo extended-B
    )


def strip_allowed(text: str, exclude: Iterable[str] = ()) -> str:
    """Remove quoted spans and the given names. Longest names first so a short name
    does not eat part of a longer one."""
    out = _QUOTED.sub(" ", text or "")
    for name in sorted({n for n in exclude if n}, key=len, reverse=True):
        out = out.replace(name, " ")
    return out


def hangul_share(text: str, exclude: Iterable[str] = ()) -> float:
    """Hangul characters / letter characters, after removing quoted spans and names.

    Digits, punctuation and whitespace are not letters. No letters gives 0.0.
    """
    letters = [c for c in strip_allowed(text, exclude) if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if _is_hangul(c)) / len(letters)


def provider_text_check(text: str, names: Iterable[str] = ()) -> dict[str, Any]:
    """The `providerTextCheck` value stored beside a sent prompt."""
    share = hangul_share(text, names)
    return {"hangulShare": round(share, 4), "flagged": share > FLAG_SHARE}
