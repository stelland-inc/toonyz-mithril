"""S2-A mutation remediation for ``app/core/rc3_step5_request_fixes.py`` (campaign 20261209T201447-4c234e on
688669d22: 274 of 342 killed). Each test pins one behaviour a survivor showed untested; the equivalent survivors are in
the packet's ``mutation/fixes-register.md``. Synthetic words only. Offline and $0."""

from __future__ import annotations

import pytest

from app.core import rc3_step5_request_fixes as fx


def _record(*elements):
    return {"elements": [e if not isinstance(e, tuple) else {"element": e[0], "identity": e[1], "wall": e[2]}
                         for e in elements]}


def _doorway(door: str) -> dict:
    return {"set": {"camera": False, "doorway": True, "door": door}}


# --- A1: which door the picture shows ------------------------------------------------------------------------------------


def test_a_malformed_element_is_skipped():
    record = _record("a door drawn by hand", ("front door", "red", "behind"))
    assert fx.door_in_picture(record, "front door", None) is False
    assert fx.door_in_picture(_record("a door"), "front door", None) is True  # no usable element: nothing known


def test_no_door_element_is_false_not_merely_falsy():
    assert fx.door_in_picture(_record(("bed", "iron bed", "far")), "front door", None) is False


def test_a_plate_with_no_view_is_the_master():
    record = _record(("front door", "red", "far"))
    assert fx.looking_out_picture(_doorway("front door"), record,
                                  {"reason": "faces_wall", "wall": "left", "view": None}) == fx.DEMOTED


def test_the_door_is_matched_by_its_element_name():
    record = _record(("gate", "green iron", "behind"), ("door", "white", "right"))
    assert fx.looking_out_picture(_doorway("gate"), record, None) == fx.OMITTED


def test_the_door_is_matched_by_its_look():
    record = _record(("door", "red front", "behind"), ("door", "white bathroom", "right"))
    assert fx.looking_out_picture(_doorway("red front door"), record, None) == fx.OMITTED


# --- A3: the lexicon -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text, settled, gone", [
    ("a phone with an incoming call", "a phone", ["with an incoming call"]),
    ("a smoke detector going off", "a smoke detector", ["going off"]),
    ("a phone lighting up", "a phone", ["lighting up"]),
    ("깜빡이는 휴대폰", "휴대폰", ["깜빡이는"]),
    ("번쩍이는 경광등", "경광등", ["번쩍이는"]),
    ("a ringing phone", "a phone", ["ringing"]),
    ("(ringing) phone", "phone", ["ringing"]),
    ("a phone (ringing).", "a phone.", ["ringing"]),
    ("(ringing phone)", "(phone)", ["ringing"]),
    ("a phone (charged, ringing) on the table", "a phone (charged) on the table", ["ringing"]),
    ("은색 알람이 울리는 휴대폰", "은색 휴대폰", ["알람이 울리는"]),
    ("휴대폰 (알람이 울리는)", "휴대폰", ["알람이 울리는"]),
    ("은색 휴대폰, 계속 울리는.", "은색 휴대폰.", ["계속 울리는"]),
    ("a phone with 알람이 울리는", "a phone", ["알람이 울리는"]),
    ('울리는 전화기와 "알람이 울리는" 포스터', '전화기와 "알람이 울리는" 포스터', ["울리는"]),
])
def test_settle_pins(text, settled, gone):
    assert fx.settle(text) == (settled, gone)


@pytest.mark.parametrize("word", ["and buzzing", "loudly", "softly", "again", "now", "nonstop", "red"])
def test_a_trigger_followed_by_its_own_words_goes_with_them(word):
    assert fx.settle(f"a phone, ringing {word}") == ("a phone", [f"ringing {word}"])


@pytest.mark.parametrize("word", ["with a jingle", "on the table", "in the bag", "at full volume", "by the bed",
                                  "while charging", "inside the drawer"])
def test_a_lasting_attribute_after_a_trigger_stays(word):
    """Fix pass H-2: the cut stops before a lasting attribute."""
    assert fx.settle(f"a phone, ringing {word}") == (f"a phone, {word}", ["ringing"])


def test_a_multi_word_state_is_never_an_adjective():
    # "incoming call banner" is a banner, not a banner with a state: nothing would remain, so it is kept
    assert fx.settle("incoming call banner") == ("incoming call banner", [])


def test_settle_drops_at_most_eight_english_phrases():
    states = ("ringing", "buzzing", "beeping", "flashing", "blinking", "flickering", "chiming", "blaring", "vibrating")
    text = "a phone, " + ", ".join(states)
    out, gone = fx.settle(text)
    assert gone == list(states[:8]) and out == "a phone, vibrating"


# --- names and quotes ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    'a mug printed with "ringing" in red', "a mug printed with “ringing” in red", "a mug printed with ‘ringing’ in red",
    'a "Rose" mug from the "blue ringing" range', "Ringing Bell Inn sign", "a cafe called Ringing on the corner",
    "(Ringing) phone",
])
def test_a_quoted_or_named_trigger_is_kept(text):
    assert fx.settle(text) == (text, []) and fx.transient_terms(text) == []


def test_closed_quotes_before_a_trigger_do_not_protect_it():
    assert fx.settle('a "red" phone ringing') == ('a "red" phone', ["ringing"])
    assert fx.settle("a ‘red’ phone ringing") == ("a ‘red’ phone", ["ringing"])
    assert fx.settle("a “red” phone ringing") == ("a “red” phone", ["ringing"])


def test_transient_terms_skip_a_quoted_korean_state():
    assert fx.transient_terms('"알람이 울리는" 간판') == []
    assert fx.transient_terms("알람이 울리는 간판") == ["알람이 울리는"]


# --- the record ----------------------------------------------------------------------------------------------------------


def test_a_prop_that_is_no_mapping_is_skipped():
    entry = {"props": {"p1": "a ringing phone", "p2": {"description": "a phone, ringing", "condition": ""}}, "prov": {}}
    with fx.applied(True) as record:
        record["_carry"] = {"S1": {"p1": "", "p2": ""}}
        out = fx.settle_entry(entry, "S1")
    assert out["props"]["p1"] == "a ringing phone" and out["props"]["p2"]["description"] == "a phone"
    assert [e["prop"] for e in fx.dropped(record)] == ["p2"]


def test_the_record_is_ordered_by_scene_then_prop():
    prop = {"props": {"p": {"description": "a phone, ringing", "condition": ""}}, "prov": {}}
    with fx.applied(True) as record:
        record["_carry"] = {"S1": {"p": ""}, "S1A": {"p": ""}}
        fx.settle_entry(prop, "S1A")
        fx.settle_entry(prop, "S1")
    assert [e["sceneId"] for e in fx.dropped(record)] == ["S1", "S1A"]
