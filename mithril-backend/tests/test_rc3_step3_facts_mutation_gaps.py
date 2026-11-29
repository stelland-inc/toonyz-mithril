"""Step 3 M1 (S3-101): what the phase-end mutation run of ``rc3_step3_facts`` found no test for.

Each test pins one promise of the module that the existing tests did not tell apart from a changed module. The helpers
are ``test_rc3_step3_facts``'s, read only: that file is not changed (M1-1 to M1-4 stay as they were accepted).
"""

from __future__ import annotations

import pytest

from app.core import rc3_step3_facts as facts
from tests.test_rc3_step3_facts import AT, BLACK, EP, LATER, MODEL, OWNER


@pytest.mark.parametrize("value", [None, 12, "2026-11-25", "2026-11-25T09:00:00", "2026-13-45T09:00:00Z"])
def test_a_moment_that_is_no_moment_is_said_to_be_false(value):
    """``is_time`` answers a bool, as its annotation says: False, never another falsy value."""
    assert facts.is_time(value) is False
    assert facts.is_time(AT) is True


def test_a_string_that_cannot_be_written_is_said_to_be_false():
    """``storable`` answers a bool: False for a lone surrogate, never another falsy value."""
    assert facts.storable("\ud83d") is False
    assert facts.storable("검은 머리") is True


def test_a_rejection_without_a_reason_keeps_an_empty_reason():
    """``reject``'s reason may be left out; it is then stored as "" (the reason of a rejection nobody gave)."""
    rejected = facts.reject(facts.suggested(BLACK, by=MODEL, at=AT), by=OWNER, at=LATER)
    assert rejected["others"][0]["reason"] == ""


@pytest.mark.parametrize("quote", ["ㅤㅤ", "ᅟᅠ", "ㅤ ㅤ", "ﾠㅤ⠀"])
def test_a_quote_of_invisible_letters_only_is_no_quote(quote):
    """A quote must hold a letter or a digit one can see. Two or more invisible fillers (which count as letters to
    ``str.isalnum``) are still no quote, even where the text holds them."""
    shown = [{"id": "P0001", "text": f"a {quote} b"}]
    assert facts.check_quote(quote, "P0001", EP, shown) == (None, "QUOTE_MISSING")
