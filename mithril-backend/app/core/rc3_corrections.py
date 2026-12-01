"""#1072: the categories a PD can give a script correction (spec S2, v1).

Pure rules. The frontend keeps the same IDs in ``src/lib/rc3/correctionCategories.ts``; the edit route refuses an ID not
listed here, so a mismatch shows up the first time a chip is used.
"""

from __future__ import annotations

CATEGORIES: tuple[str, ...] = (
    "event_missing",
    "promise_terms_missing",
    "cause_missing",
    "order_wrong",
    "place_time_merged",
    "speaker_wrong",
    "spoken_line_in_action",
    "speech_level_wrong",
    "voice_off",
    "tone_shifted",
    "invented",
    "too_long",
    "wording",
    "other",
)

# Kept apart so that taste and leftovers are never counted as a recurring error.
CANDIDATE_EXCLUDED: frozenset[str] = frozenset({"wording", "other"})


def is_category(value: object) -> bool:
    return isinstance(value, str) and value in CATEGORIES
