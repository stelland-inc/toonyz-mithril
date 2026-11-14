"""Audit P0.5 (VIS-01, blocker 4): the background person guard, one rule set for Python and TS.

The list-negation fix of 2026-11 landed in `src/lib/ai/personExclusion.ts` only. This copy kept
rejecting the background template's own "no characters or people" and missed plurals ("two
children run"). Both guards now read `app/core/person_exclusion_rules.json`, and the golden list
below also runs in `src/lib/ai/__tests__/personExclusion.test.ts`.
"""

import json
from pathlib import Path

import pytest

from app.core.person_exclusion import (
    PERSON_ASSOC_KEYWORDS,
    assert_no_person_assoc,
    find_person_assoc,
)

GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "person_exclusion_golden.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", GOLDEN, ids=[c["text"][:40] for c in GOLDEN])
def test_the_shared_golden_list(case):
    assert find_person_assoc(case["text"]) == case["hit"]


def test_the_background_template_passes():
    assert_no_person_assoc("2D 한국 웹툰풍. Background art, environment only, no characters or people. A meadow.")


def test_plurals_are_keywords():
    for word in ("children", "men", "women", "faces", "figures", "crowds"):
        assert word in PERSON_ASSOC_KEYWORDS


def test_an_affirmative_person_is_still_rejected():
    with pytest.raises(ValueError, match="person or character"):
        assert_no_person_assoc("An empty hall. A woman waits by the window.")
