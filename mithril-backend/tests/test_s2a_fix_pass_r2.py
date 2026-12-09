"""S2-A second fix pass (repeat review ``docs/audit/s2a-request-fixes-2026-12-09/04-review-r2.md``, NOT READY): the
review's probes, one test each, on synthetic words only. Each finding test was strict xfail on 6a5e39e27 (tests
first); the fix removes the markers.

- N-1: a Korean cut keeps the item's own noun when the item is the subject of the state's verb; and, in both
  languages, a cut that would leave only modifiers, a possessive or a locative keeps the text and reports it;
- N-2: an auxiliary or adverb before the state ("keeps", "won't stop", "is still") and a repeat after it ("again and
  again") go with the state;
- N-3: a shown thing's or an object's own phrase ("from …", "by …", "for …") goes with the state; a plain state's time
  phrase ("for the third time") too;
- N-4: a Korean locative before the state ("…에서") keeps the text and reports it; a trailing aspect (중, 있다) goes with
  the verb;
- N-5: an inherited condition loses only its momentary part ("screen cracked, ringing" → "screen cracked");
- N-6 (accepted risk, pinned as is): a scene with no previous scene in its chain settles nothing;
- N-7: brackets, dashes, a relative clause between commas and "an" before a letter-named abbreviation are tidied;
- N-8: a Korean name in ASCII single quotes is protected.

Offline and $0."""

from __future__ import annotations

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.core import rc3_step5_request_fixes as fx
from tests import test_s2a_request_fixes as t

FIRST = pytest.mark.xfail(strict=True, reason="tests first: the repeat review's finding, open on 6a5e39e27")


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


# --- N-1 --------------------------------------------------------------------------------------------------------------


@FIRST
@pytest.mark.parametrize("text, out, gone", [
    ("은색 휴대폰이 계속 울리는 중", "은색 휴대폰", ["계속 울리는 중"]),
    ("그녀의 폰이 울리는", "그녀의 폰", ["울리는"]),
    ("낡은 전화가 울리는", "낡은 전화", ["울리는"]),
    ("책상 위의 휴대폰이 진동하는", "책상 위의 휴대폰", ["진동하는"]),
])
def test_n1_the_item_as_the_verbs_subject_keeps_its_noun(text, out, gone):
    assert fx.settle_report(text) == (out, gone, [])


@FIRST
def test_n1_an_item_noun_before_a_shown_thing_keeps_its_noun():
    out, _gone, unsettled = fx.settle_report("은색 휴대폰. 휴대폰이 진동하며 알람을 표시하는 중")
    assert (out, unsettled) == ("은색 휴대폰. 휴대폰", [])


@FIRST
@pytest.mark.parametrize("text", [
    "휴대폰이 울리는 가방",  # the item noun is the subject of a clause about another noun: unsure
    "낡은 조명이 깜빡이는",  # a part cut that would leave only a modifier
    "Mina's ringing",  # an English cut that would leave only a possessive
])
def test_n1_a_cut_that_leaves_no_head_noun_keeps_the_text(text):
    out, gone, unsettled = fx.settle_report(text)
    assert (out, gone) == (text, []) and unsettled


# --- N-2 --------------------------------------------------------------------------------------------------------------


@FIRST
@pytest.mark.parametrize("text, out, gone", [
    ("a phone that keeps ringing", "a phone", ["that keeps ringing"]),
    ("a phone that won't stop ringing", "a phone", ["that won't stop ringing"]),
    ("a phone that never stops buzzing", "a phone", ["that never stops buzzing"]),
    ("a phone that is still ringing", "a phone", ["that is still ringing"]),
    ("a phone that keeps ringing on the desk", "a phone on the desk", ["that keeps ringing"]),
    ("a phone vibrating again and again", "a phone", ["vibrating again and again"]),
    ("a phone whose screen keeps flashing", "a phone", ["whose screen keeps flashing"]),
    ("a lamp flashing on and off", "a lamp", ["flashing on and off"]),
    ("a phone ringing over and over", "a phone", ["ringing over and over"]),
])
def test_n2_an_auxiliary_or_a_repeat_goes_with_the_state(text, out, gone):
    assert fx.settle_report(text) == (out, gone, [])


# --- N-3 --------------------------------------------------------------------------------------------------------------


@FIRST
@pytest.mark.parametrize("text, out, gone", [
    ("a phone displaying a missed call from Mom", "a phone", ["displaying a missed call from Mom"]),
    ("a phone displaying a text message from Mina", "a phone", ["displaying a text message from Mina"]),
    ("a radio blaring a song by the Beatles", "a radio", ["blaring a song by the Beatles"]),
    ("a phone showing an alarm for 7 AM", "a phone", ["showing an alarm for 7 AM"]),
    ("a phone ringing for the third time", "a phone", ["ringing for the third time"]),
    ("a phone showing a message from Mom on the desk", "a phone on the desk", ["showing a message from Mom"]),
])
def test_n3_the_states_own_phrase_goes_with_it(text, out, gone):
    assert fx.settle_report(text) == (out, gone, [])


@pytest.mark.parametrize("text, out", [
    ("a phone ringing for the guest", "a phone for the guest"),  # no time word: a lasting attribute, as before
    ("a phone ringing from the hall", "a phone from the hall"),
])
def test_n3_a_plain_states_other_phrase_stays_with_the_item(text, out):
    assert fx.settle(text) == (out, ["ringing"])


# --- N-4 --------------------------------------------------------------------------------------------------------------


@FIRST
@pytest.mark.parametrize("text", [
    "책상 위에서 진동하는 휴대폰",
    "주머니 속에서 울리는 휴대폰",
    "손에서 진동하는 휴대폰",
    "탁자 위에서 계속 울리는 전화기",
])
def test_n4_a_locative_before_the_state_keeps_the_text(text):
    out, gone, unsettled = fx.settle_report(text)
    assert (out, gone) == (text, []) and unsettled


@FIRST
@pytest.mark.parametrize("text, out, gone", [
    ("은색 휴대폰, 화면이 깜빡이는 중", "은색 휴대폰", ["화면이 깜빡이는 중"]),
    ("은색 스마트폰 (알람이 울리는 중)", "은색 스마트폰", ["알람이 울리는 중"]),
    ("은색 스마트폰. 알람이 울리고 있다.", "은색 스마트폰.", ["알람이 울리고 있다"]),
])
def test_n4_a_trailing_aspect_goes_with_the_verb(text, out, gone):
    assert fx.settle_report(text) == (out, gone, [])


# --- N-5 --------------------------------------------------------------------------------------------------------------


@FIRST
def test_n5_an_inherited_condition_loses_only_its_momentary_part():
    entry = {"props": {"p": {"description": "a silver phone", "condition": "screen cracked, ringing"}}}
    with fx.applied(True) as record:
        record["_carry"] = {"S": {"p": "screen cracked, ringing"}}
        out = fx.settle_entry(entry, "S")
    assert out["props"]["p"] == {"description": "a silver phone", "condition": "screen cracked"}
    assert fx.dropped(record) == [{"sceneId": "S", "prop": "p", "from": "a silver phone", "to": "a silver phone",
                                   "dropped": [], "condition": "screen cracked, ringing",
                                   "conditionTo": "screen cracked"}]


def test_n5_a_condition_that_is_only_the_state_is_dropped_whole():
    entry = {"props": {"p": {"description": "a silver phone", "condition": "ringing"}}}
    with fx.applied(True) as record:
        record["_carry"] = {"S": {"p": "ringing"}}
        out = fx.settle_entry(entry, "S")
    assert out["props"]["p"] == {"description": "a silver phone", "condition": ""}


# --- N-6 (accepted risk: pinned as it is today) -----------------------------------------------------------------------


def test_n6_a_scene_with_no_previous_scene_in_its_chain_settles_nothing(registered):
    doc = t.garden()["doc"]
    doc["stateChain"] = [{"sceneId": "SC_A", "inheritsFrom": None, "timeline": "main"},
                         {"sceneId": "SC_B", "inheritsFrom": None, "timeline": "other"}]
    assert v2.transient_carry_v2(doc) == {}
    with t._on(doc) as record:
        staging = t._staging(doc, "B4")
    assert t.RADIO_EN in staging and fx.dropped(record) == []


# --- N-7, N-8 ---------------------------------------------------------------------------------------------------------


@FIRST
@pytest.mark.parametrize("text, out", [
    ("a phone [ringing]", "a phone"),
    ("a phone—ringing—on the table", "a phone—on the table"),
    ("a phone - ringing - on the table", "a phone - on the table"),
    ("The phone, which is ringing, lies on the desk.", "The phone lies on the desk."),
    ("a blinking LED on the router", "an LED on the router"),
])
def test_n7_the_cut_leaves_tidy_text(text, out):
    assert fx.settle_report(text)[0] == out


@FIRST
def test_n8_a_korean_name_in_ascii_single_quotes_is_protected():
    assert fx.settle_report("'울리는 종' 간판") == ("'울리는 종' 간판", [], [])
