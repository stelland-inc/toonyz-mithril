"""Where a Korean mark counts inside Korean text (the L5 boundary rule of 2026-12-16), shared by the visual fact checks
(``rc4_visual_facts``) and the approved hair words (``rc4_approved_look``). It imports nothing of the app, so a module
that must not read settings (the derivation's closure) may use it."""

from __future__ import annotations

import re

HANGUL = "가-힣"
# What may follow a one-syllable Korean mark that starts a word: a head noun it forms a compound with (돌벽, 돌담,
# 긴머리, 흰색), then particles (돌로, 돌벽으로, 돌이다), and nothing else.
HEADS = ("머리카락", "머릿결", "머리", "바닥", "색", "빛", "벽", "담")
PARTICLES = ("입니다", "으로", "에서", "처럼", "이나", "이랑", "까지", "이고", "이며", "이다", "이", "가", "을", "를", "은",
             "는", "의", "도", "만", "로", "과", "와", "에", "나", "랑", "뿐", "인")
ONLY_PARTICLES = rf"(?:{'|'.join(PARTICLES)})*(?![{HANGUL}])"
# One-syllable nouns that also end compounds (조약돌, 주춧돌, 맷돌: stone). The other one-syllable marks are adjective
# forms (긴, 흰), which only start a word: after another syllable they are a verb's (생긴, 숨긴).
ENDS_COMPOUNDS = ("돌",)


def korean_pattern(mark: str) -> re.Pattern[str]:
    """Where a Korean mark counts, by the L5 rule (coordinator, 2026-12-16):

    - a mark of two or more syllables counts anywhere in a word, so compounds and intensifiers keep their family
      (적벽돌, 노출콘크리트, 진갈색, 새까만, 갈색머리), except a mark that starts with 은, an adjective's ending: it counts
      only at the start of a word (not 은색 in 짙은색, or in 붉은색, red);
    - a one-syllable mark hides inside many ordinary words (돌 in 돌출, 긴 in 생긴, 흰 in 흰자), so it counts only as a
      word's start, followed by nothing, a head noun (``HEADS``) or particles (돌, 돌이, 돌을, 돌로, 돌벽, 돌벽으로,
      긴머리, 흰색; not 돌출, 돌아, 돌이켜, 긴장);
    - or, for a noun of ``ENDS_COMPOUNDS``, after another syllable, with the same tail (조약돌, 주춧돌로, 조약돌벽)."""
    if len(mark) > 1:
        return re.compile((rf"(?<![{HANGUL}])" if mark.startswith("은") else "") + re.escape(mark))
    tail = rf"(?=(?:{'|'.join(HEADS)})?{ONLY_PARTICLES})"
    pattern = rf"(?<![{HANGUL}]){re.escape(mark)}{tail}"
    if mark in ENDS_COMPOUNDS:
        pattern += rf"|(?<=[{HANGUL}]){re.escape(mark)}{tail}"
    return re.compile(pattern)
