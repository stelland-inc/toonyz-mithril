"""S2-A follow-up pass, mutation remediation for ``app/core/rc3_step5_request_fixes.py`` (campaign
20261210T055434-43c41d on ab6b12601, diff-scoped since 9b9d5ba6c): one behaviour per survivor group, on synthetic words
only. Some inputs are not natural English: they reach one branch on purpose. The equivalent survivors are in the
packet's ``mutation/r3-fixes-register.md``. Offline and $0."""

from __future__ import annotations

import pytest

from app.core import rc3_step5_request_fixes as fx


def _kept(text: str) -> None:
    out, gone, unsettled = fx.settle_report(text)
    assert (out, gone) == (text, []) and unsettled, (text, out, gone)


# --- the word sets: every entry reaches an output ---------------------------------------------------------------------


@pytest.mark.parametrize("rel", ["which", "who"])
def test_each_relative_word_makes_a_relative_clause(rel):
    _kept(f"a robot {rel} keeps beeping on the desk")


@pytest.mark.parametrize("pronoun", ["I", "you", "he", "she", "it", "we", "they", "him", "them", "me", "us", "someone",
                                     "somebody", "everyone", "nobody"])
def test_each_pronoun_is_another_subject(pronoun):
    _kept(f"the phone {pronoun} keeps ringing")


@pytest.mark.parametrize("modal", ["can", "could", "will", "would", "shall", "should", "may", "might", "must"])
def test_each_modal_is_part_of_a_relative_clause(modal):
    assert fx.settle_report(f"a phone that {modal} keep ringing") == ("a phone", [f"that {modal} keep ringing"], [])


def test_are_is_part_of_a_relative_clause():
    assert fx.settle_report("the phones that are ringing") == ("the phones", ["that are ringing"], [])


@pytest.mark.parametrize("letters, an", [
    ("LED", True), ("LCD", True), ("USB", False), ("SOS", True), ("FM", True), ("AM", True), ("TV", False), ("HD", True),
    ("SMS", True), ("NFC", True), ("GPS", False), ("CD", False), ("DVD", False), ("PC", False), ("SD", True),
    ("MP3", True), ("UV", False), ("RF", True), ("LTE", True), ("HDMI", True),
])
def test_each_known_initialism_decides_the_article(letters, an):
    assert fx._an(letters) is an


def test_another_capitalised_word_decides_nothing():
    assert fx._an("NEW") is None


def test_the_article_stays_as_it_was_before_another_capitalised_word():
    assert fx.settle("an flashing NEW sign") == ("an NEW sign", ["flashing"])


# --- R3-1: the clause shape -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "phone that keeps ringing on the desk",  # the relative word right after the item's one word
    "a phone that ringing on the desk",  # the relative word right before the state
    "a phone ringing on a desk, that",  # no relative word before the state: a word at the text's end is not one
    "a phone that now keeps ringing",  # a link word that is no verb between the relative word and the state
    "a phone that keeps ringing 2",  # one more token after the state in the relative clause
    "phone her brother keeps ringing",  # a second noun phrase right after the item's one word
    "a silver phone keeps ringing",  # the item's own words before the verb are no second noun phrase
])
def test_clause_shape_edges(text):
    if text in ("a phone ringing on a desk, that", "a silver phone keeps ringing"):
        assert fx.settle_report(text)[2] == [] and fx.settle_report(text)[1]
    else:
        _kept(text)


# --- the English guard ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("clause, loose", [
    ("a phone and is old", True),  # a verb after "and"
    ("phone and is old", True),  # "and" as the second word
    ("a phone or is old", True),
    ("a phone that and a lamp", True),  # a function word before "and"
    ("a phone that and lamp", True),  # the same, "and" second to last
    ("a phone and a lamp", False),
    ("a phone or a lamp", False),
    ("a phone or", True),  # "or" at the end
    ("a phone that isn't", True),  # "n't"
    ("a phone, only", True),  # a four-letter adverb
    ("a phone ringing loudly", True),
    ("the family", False),  # "-ly" after an article is a noun
    ("a phone for the family", False),
])
def test_loose(clause, loose):
    assert fx._loose(clause) is loose


def test_a_cut_that_leaves_a_verb_after_and_keeps_the_text():
    _kept("a phone ringing and is cracked")
    _kept("phone ringing and is cracked")


# --- R3-2: condition items --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("condition, result", [
    ("울리는 중", ("", [])),  # a Korean item that is one state phrase
    ("금이 간, 화면이 깜빡이는 중", ("금이 간", [])),
    ("금이 간 화면이 깜빡이는 중", ("금이 간 화면이 깜빡이는 중", ["금이 간 화면이 깜빡이는 중"])),  # mixed
    ("the screen lit up", ("", [])),  # an article before the part
    ("the ringing, wet", ("wet", [])),  # an article before the state
    ("screen is flashing", ("", [])),
    ("screens are flashing, wet", ("wet", [])),
    ("ringing on the table", ("ringing on the table", ["ringing on the table"])),  # a stop after the state
])
def test_condition_items(condition, result):
    assert fx._settle_condition(condition) == result


# --- r2 (campaign 20261210T065850-b77a96 on 8a1d8b091: 727 of 747 killed) ---------------------------------------------


def test_a_word_in_a_later_clause_is_no_second_subject():
    assert fx.settle_report("the phone keeps ringing, for her") == ("the phone, for her", ["keeps ringing"], [])
