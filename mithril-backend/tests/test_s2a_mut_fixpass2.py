"""S2-A second fix pass, mutation remediation for ``app/core/rc3_step5_request_fixes.py`` (campaign
20261210T045215-8bb76c on 592d96c3a, diff-scoped since 6a5e39e27): one behaviour per survivor group, on synthetic words
only. The equivalent survivors are in the packet's ``mutation/fixpass2/fp2-fixes-register.md``. Offline and $0."""

from __future__ import annotations

import pytest

from app.core import rc3_step5_request_fixes as fx

# --- the lexicons: every entry reaches an output ----------------------------------------------------------------------


@pytest.mark.parametrize("aux", ["keep", "kept", "wont", "was", "were", "been", "be", "has", "have", "had", "not", "just",
                                 "constantly", "repeatedly", "starts", "started", "begins", "began", "continues",
                                 "continued"])
def test_each_auxiliary_goes_with_the_state(aux):
    assert fx.settle_report(f"a phone that {aux} ringing") == ("a phone", [f"that {aux} ringing"], [])


@pytest.mark.parametrize("phrase", ["of the day", "about dinner", "at noon"])
def test_each_object_preposition_goes_with_the_shown_thing(phrase):
    assert fx.settle(f"a phone showing a message {phrase}") == ("a phone", [f"showing a message {phrase}"])


@pytest.mark.parametrize("time", ["many times", "a minute", "two minutes", "a second", "seconds", "an hour",
                                  "hours", "ages", "long"])
def test_each_time_word_takes_the_phrase_with_a_plain_state(time):
    assert fx.settle(f"a phone ringing for {time}") == ("a phone", [f"ringing for {time}"])


# --- the parser's new edges -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text, out, gone", [
    ("a lamp flashing on and off in the hall", "a lamp in the hall", ["flashing on and off"]),  # the stop after a repeat
    ("a phone showing a message from Mom and a lamp", "a phone and a lamp", ["showing a message from Mom"]),
    ("a phone showing a missed call from O'Neil", "a phone", ["showing a missed call from O'Neil"]),
    ("a phone showing a message from Mom on screen", "a phone", ["showing a message from Mom on screen"]),
    ("a phone ringing for the guest in the long hall", "a phone for the guest in the long hall", ["ringing"]),
    ("a phone ringing for the guest and a long cable", "a phone for the guest and a long cable", ["ringing"]),
    ("The phone, that is ringing, lies on the desk.", "The phone lies on the desk.", ["that is ringing"]),
    ("The robot, who is beeping, stands by the door.", "The robot stands by the door.", ["who is beeping"]),
    ("a blinking USB stick", "a USB stick", ["blinking"]),  # "U" is said "you": "a"
    ("a phone ringing, a gift for her", "a phone, a gift for her", ["ringing"]),  # an untouched clause is not checked
])
def test_fixpass2_parser_edges(text, out, gone):
    assert fx.settle_report(text) == (out, gone, [])


def test_an_reads_only_the_first_two_letters_of_an_abbreviation():
    assert fx._an("HDs") and not fx._an("TVs") and fx._an("LEDs") and fx._an("apple") and not fx._an("pear")


@pytest.mark.parametrize("text", [
    "Mina’s ringing",  # a curly possessive left alone
    "낡은’ 조명이 깜빡이는",  # a modifier left before a quote mark
    "책상 위에서 화면이 깜빡이는 휴대폰",  # a locative before a part's state
    "책상 위에서 휴대폰이 울리는",  # a locative before the item's own state
    "알람이 울리는",  # nothing left
    "a phone ringing for a while",  # "while" is a stop word, so not read as a time: kept
])
def test_fixpass2_kept_and_reported(text):
    out, gone, unsettled = fx.settle_report(text)
    assert (out, gone) == (text, []) and unsettled


@pytest.mark.parametrize("text", [
    '"휴대폰이 울리는" 간판',  # the item's state inside quotes: a name
    "a ‘ringing bell’ sign",  # curly single quotes
    "종' 울리는 시계",  # an ASCII quote right after Hangul
])
def test_fixpass2_quoted_text_is_protected(text):
    assert fx.settle_report(text) == (text, [], [])


def test_a_pair_of_ascii_quotes_around_hangul_closes_the_quote():
    assert fx.settle_report("'종' 울리는 시계") == ("'종' 시계", ["울리는"], [])


# --- the inherited condition ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("condition, result", [
    ("scratched;dusty", ("scratched;dusty", [])),  # no state: untouched, separators and all
    # follow-up pass (R3-2): an item mixing lasting words and a state keeps the whole condition, reported
    ("cracked screen flashing", ("cracked screen flashing", ["cracked screen flashing"])),
    ("scratched, cracked screen flashing", ("scratched, cracked screen flashing", ["cracked screen flashing"])),
    ("ringing, scratched", ("scratched", [])),  # each item on its own
    ("scratched,, ringing", ("scratched", [])),  # an empty item is not kept
])
def test_settle_condition(condition, result):
    assert fx._settle_condition(condition) == result


def test_a_prop_with_no_condition_gets_no_condition_key():
    entry = {"props": {"p": {"description": "a phone, ringing"}}}
    with fx.applied(True) as record:
        record["_carry"] = {"S": {"p": ""}}
        out = fx.settle_entry(entry, "S")
    assert out["props"]["p"] == {"description": "a phone"}


# --- r2 (campaign 20261210T051509-d7d72a on 13f92db44: 832 of 857 killed) ---------------------------------------------


def test_an_item_subject_written_without_a_space_is_reported_by_the_item_check():
    """The bare-verb check does not see a verb glued to its subject; the item check reports it."""
    assert fx.settle_report("휴대폰이울리는 가방") == ("휴대폰이울리는 가방", [], ["휴대폰이울리는"])


def test_a_third_ascii_quote_next_to_hangul_opens_a_new_quote():
    assert fx.settle_report("'종' '울리는 벨' 시계") == ("'종' '울리는 벨' 시계", [], [])
