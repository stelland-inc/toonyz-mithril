"""S2-A follow-up pass (spot-check review r3, ``05-review-r3-spotcheck.md``, READY WITH CONDITIONS on 9b9d5ba6c): the
review's probes for R3-1, R3-2 and R3-4, one test each, on synthetic words only. Each finding test was strict xfail on
9b9d5ba6c (tests first); the fix removes the markers.

- R3-1: a state inside a relative clause, or a clause with its own subject, is cut only with its whole clause, and
  only when the clause holds nothing but the state and its auxiliaries up to its end; otherwise the text is kept and
  reported. A changed English text never ends in (or puts before "and"/"or") a function word, an auxiliary, a modal, a
  pronoun, an adverb or a relative, and never leaves "and"/"or" followed by a verb with no subject;
- R3-2: an inherited condition is split into items (commas, semicolons, "and"); only an item that is wholly a
  momentary state goes; every other item stays byte for byte; an item mixing a lasting and a momentary part keeps the
  whole condition, reported;
- R3-4: "a"/"an" is decided only for a known initialism; any other capitalised word keeps the article it had.

Offline and $0."""

from __future__ import annotations

import pytest

from app.core import rc3_step5_request_fixes as fx

# --- R3-1 -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "a phone that hasn't stopped ringing",
    "a phone that has not stopped ringing",
    "a phone that seems to be ringing",
    "a phone that won't quit ringing",
    "a phone that is always ringing",
    "a phone that is ringing and is cracked",
    "a phone which is ringing loudly and is old",
    "a lamp which is flashing and has a red shade",
    "the phone she keeps ringing",
    "a phone her brother keeps ringing",
    "a phone that keeps ringing on the desk",  # the relative clause goes on past the state: kept (was cut before)
])
def test_r3_1_a_relative_or_subject_clause_that_is_not_only_the_state_keeps_the_text(text):
    out, gone, unsettled = fx.settle_report(text)
    assert (out, gone) == (text, []) and unsettled


@pytest.mark.parametrize("text, out, gone", [
    ("a phone that keeps ringing", "a phone", ["that keeps ringing"]),  # the whole relative clause is the state
    ("a phone that is still ringing", "a phone", ["that is still ringing"]),
    ("the phone keeps ringing", "the phone", ["keeps ringing"]),  # the item is the subject
    ("The phone, which is ringing, lies on the desk.", "The phone lies on the desk.", ["which is ringing"]),
    ("a phone ringing on the desk", "a phone on the desk", ["ringing"]),  # no clause: the place stays the item's
])
def test_r3_1_controls(text, out, gone):
    assert fx.settle_report(text) == (out, gone, [])


# --- R3-2 -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("condition, lasting", [
    ("ringing twice, wet", "wet"),
    ("muddy, ringing off the hook", "muddy"),
    ("screen lit up", ""),  # the whole condition is one item, wholly momentary: dropped
    ("screen cracked and ringing twice", "screen cracked"),
    ("scratched; ringing, dusty", "scratched, dusty"),  # kept items keep their own text; a dropped one takes its separator
])
def test_r3_2_only_a_wholly_momentary_item_goes(condition, lasting):
    assert fx._settle_condition(condition) == (lasting, [])


@pytest.mark.parametrize("condition, unsure", [
    ("cracked screen flashing", ["cracked screen flashing"]),  # lasting words before the state in one item
    ("muddy, ringing on the table", ["ringing on the table"]),  # a place after the state in one item
])
def test_r3_2_a_mixed_item_keeps_the_whole_condition(condition, unsure):
    assert fx._settle_condition(condition) == (condition, unsure)


def test_r3_2_settle_entry_keeps_a_mixed_condition_and_reports_it():
    entry = {"props": {"p": {"description": "a silver phone", "condition": "cracked screen flashing"}}}
    with fx.applied(True) as record:
        record["_carry"] = {"S": {"p": "cracked screen flashing"}}
        out = fx.settle_entry(entry, "S")
    assert out is entry
    assert fx.dropped(record) == [{"sceneId": "S", "prop": "p", "from": "a silver phone", "to": "a silver phone",
                                   "dropped": [], "conditionUnsettled": ["cracked screen flashing"]}]


def test_r3_2_settle_entry_writes_the_lasting_items():
    entry = {"props": {"p": {"description": "a silver phone", "condition": "ringing twice, wet"}}}
    with fx.applied(True) as record:
        record["_carry"] = {"S": {"p": "ringing twice, wet"}}
        out = fx.settle_entry(entry, "S")
    assert out["props"]["p"]["condition"] == "wet"
    assert fx.dropped(record)[0]["conditionTo"] == "wet"


# --- R3-4 -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text, out", [
    ("a flashing NEW sign", "a NEW sign"),
    ("a blinking STOP sign", "a STOP sign"),
    ("a flashing SALE banner", "a SALE banner"),
])
def test_r3_4_a_capitalised_word_that_is_no_known_initialism_keeps_its_article(text, out):
    assert fx.settle(text)[0] == out


@pytest.mark.parametrize("text, out", [
    ("a flashing SOS sign", "an SOS sign"),
    ("a flashing FM radio", "an FM radio"),
    ("a blinking USB stick", "a USB stick"),
    ("a blinking LED on the router", "an LED on the router"),
    ("a ringing old phone", "an old phone"),
])
def test_r3_4_controls(text, out):
    assert fx.settle(text)[0] == out


# --- R4-1 (probe recheck): a capitalised non-ASCII word after a state word ---------------------------------------------


@pytest.mark.xfail(strict=True, reason="R4-1: _an raises AttributeError on a capitalised non-ASCII word")
@pytest.mark.parametrize("text, out", [
    ("a flashing ÜBER sign", "a ÜBER sign"),
    ("a ringing ÉCOLE bell", "a ÉCOLE bell"),
    ("a buzzing ΣΩ pager", "a ΣΩ pager"),
    ("a blinking ÜBER-sign", "a ÜBER-sign"),
])
def test_r4_1_a_capitalised_non_ascii_word_keeps_its_article_and_does_not_raise(text, out):
    assert fx.settle(text)[0] == out
