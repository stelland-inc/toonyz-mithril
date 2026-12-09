"""S2-A fix pass mutation remediation for ``app/core/rc3_step5_request_fixes.py`` (campaign 20261210T002402-f1f838 on
0c903f897: 625 of 861 killed): one behaviour per survivor group, on synthetic words only. The equivalent survivors are
in the packet's ``mutation/fixpass/fp-fixes-register.md``. Offline and $0."""

from __future__ import annotations

import hashlib

import pytest

from app.core import rc3_step5_request_fixes as fx


def _settle(text: str) -> tuple[str, list[str]]:
    return fx.settle(text)


# --- the lexicon: every entry reaches an output ----------------------------------------------------------------------


@pytest.mark.parametrize("part", ["screen", "screens", "display", "displays", "alarm", "alarms", "ringer", "ringers",
                                  "light", "lights", "LED", "LEDs"])
def test_each_part_in_a_state_goes_as_an_attribute(part):
    assert _settle(f"a phone with its {part} flashing") == ("a phone", [f"with its {part} flashing"])


@pytest.mark.parametrize("shown", ["a message", "messages", "a notification", "notifications", "the alarm",
                                   "its alarm", "a missed call", "new messages", "a text message"])
def test_each_thing_a_screen_shows(shown):
    assert _settle(f"a phone showing {shown}") == ("a phone", [f"showing {shown}"])


@pytest.mark.parametrize("colour", ["red", "green", "blue", "white", "orange", "yellow", "amber", "nonstop", "again"])
def test_each_complement_goes_with_its_state(colour):
    assert _settle(f"a lamp flashing {colour}") == ("a lamp", [f"flashing {colour}"])


@pytest.mark.parametrize("stop", ["in the bag", "inside the drawer", "on the table", "at the door", "with a jingle",
                                  "under the bed", "beside the bed", "near the bed", "next to the bed", "by the bed",
                                  "from the hall", "behind the door", "of the old kind", "against the wall",
                                  "atop the shelf", "above the sink", "below the shelf", "into the bag",
                                  "while charging", "for the guest", "beneath the pillow", "underneath the coat"])
def test_each_lasting_attribute_stops_the_cut(stop):
    assert _settle(f"a phone ringing {stop}") == (f"a phone {stop}", ["ringing"])


@pytest.mark.parametrize("det, out", [("a", "a phone"), ("an", "a phone"), ("the", "the phone"), ("its", "its phone"),
                                      ("his", "his phone"), ("her", "her phone"), ("their", "their phone"),
                                      ("my", "my phone"), ("your", "your phone"), ("our", "our phone"),
                                      ("this", "this phone"), ("that", "that phone"), ("Mina's", "Mina's phone"),
                                      ("Mina’s", "Mina’s phone")])
def test_each_determiner_makes_a_state_an_adjective(det, out):
    assert _settle(f"{det} ringing phone") == (out, ["ringing"])


@pytest.mark.parametrize("link", ["and", "that is", "which is", "that's", "now", "as", "while", "whose"])
def test_each_link_goes_with_the_state(link):
    assert _settle(f"a phone {link} ringing") == ("a phone", [f"{link} ringing"])


def test_a_plural_link_goes_with_the_state():
    assert _settle("the phones are ringing") == ("the phones", ["are ringing"])


@pytest.mark.parametrize("text, out, gone", [
    ("the alarm sounding", "the alarm", ["sounding"]),
    ("the screen is glowing", "the screen", ["is glowing"]),
    ("the screens are glowing", "the screens", ["are glowing"]),
    ("a phone that lights up", "a phone", ["that lights up"]),
    ("the lighting up sign", "the sign", ["lighting up"]),
    ("the screen flashing", "the screen", ["flashing"]),
])
def test_part_states_and_pairs(text, out, gone):
    assert _settle(text) == (out, gone)


@pytest.mark.parametrize("text", ["a lit candle", "glowing coals", "the room is glowing", "glowing on a screen",
                                  "a phone showing", "a tablet showing a map", "a phone with a call log"])
def test_no_state_without_its_part_or_its_shown_thing(text):
    assert fx.settle_report(text) == (text, [], [])


@pytest.mark.parametrize("sig", ["경보가", "경보음이", "벨이", "알림이", "액정이", "조명이", "알람이", "화면이", "불빛이",
                                 "전화벨이"])
def test_each_korean_signal_subject_goes_with_its_verb(sig):
    assert _settle(f"{sig} 울리는 낡은 시계") == ("낡은 시계", [f"{sig} 울리는"])


@pytest.mark.parametrize("noun", ["스마트폰", "휴대폰", "핸드폰", "전화기", "램프", "전화", "폰"])
@pytest.mark.parametrize("particle", ["이", "가"])
def test_each_korean_item_subject_keeps_its_noun_or_is_unsure(noun, particle):
    """Fix pass 2 (N-1): the thing itself as the subject loses only the verb at the clause's end; before another noun
    the clause is about that noun: unsure."""
    assert fx.settle_report(f"낡은 {noun}{particle} 울리는") == (f"낡은 {noun}", ["울리는"], [])
    text = f"{noun}{particle} 울리는 낡은 시계"
    assert fx.settle_report(text) == (text, [], [f"{noun}{particle} 울리는"])


# --- the parser's edges -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text, out, gone", [
    ("a phone, ringing only", "a phone", ["ringing only"]),
    ("a phone ringing.", "a phone.", ["ringing"]),
    ("a phone ringing and", "a phone", ["ringing"]),
    ("a phone, flashing on screen", "a phone", ["flashing on screen"]),
    ("a phone, flashing on display", "a phone", ["flashing on display"]),
    ("a phone, flashing on its screen", "a phone", ["flashing on its screen"]),
    ("a phone, flashing on the display", "a phone", ["flashing on the display"]),
    ("a phone ringing buzzing loudly", "a phone", ["ringing buzzing loudly"]),
    ("a radio blaring music and a lamp", "a radio and a lamp", ["blaring music"]),
    ("a radio blaring music in the kitchen", "a radio in the kitchen", ["blaring music"]),
    ("a radio blaring loud music in the kitchen", "a radio in the kitchen", ["blaring loud music"]),
    ("a radio blaring music and buzzing", "a radio", ["blaring music and buzzing"]),
    ("a phone with the screen flashing", "a phone", ["with the screen flashing"]),
    ("a phone with a screen flashing", "a phone", ["with a screen flashing"]),
    ("a phone with an LED flashing", "a phone", ["with an LED flashing"]),
    ("a phone with her screen flashing", "a phone", ["with her screen flashing"]),
    ("a phone with his screen flashing", "a phone", ["with his screen flashing"]),
    ("a phone with their screen flashing", "a phone", ["with their screen flashing"]),
    ("a phone its screen flashing", "a phone", ["its screen flashing"]),
    ("a phone her screen flashing", "a phone", ["her screen flashing"]),
    ("a phone his screen flashing", "a phone", ["his screen flashing"]),
    ("a phone their screen flashing", "a phone", ["their screen flashing"]),
    ("a phone with a buzzing", "a phone", ["with a buzzing"]),
    ("a phone and ringing", "a phone", ["and ringing"]),
    ("a phone, ringing on the table", "a phone, on the table", ["ringing"]),
])
def test_parser_edges(text, out, gone):
    assert _settle(text) == (out, gone)


@pytest.mark.parametrize("text, unsure", [
    ("a phone ringing tone", ["ringing tone"]),
    ("incoming call banner", ["incoming call banner"]),
    ("a flashing red beacon on the roof", ["flashing red"]),
    ("the ringing", ["ringing"]),
    ("the ringing on the table", ["ringing"]),
    ("(ringing)", ["ringing"]),
    ("ringing, a phone", ["ringing"]),
    ("(ringing on a desk) phone", ["ringing"]),
    ("Ringing", ["Ringing"]),
    ("종이 울리는 시계탑", ["종이 울리는"]),
    ("a 울리는", ["a 울리는"]),
])
def test_what_cannot_be_cut_is_kept_and_named(text, unsure):
    assert fx.settle_report(text) == (text, [], unsure)


def test_a_korean_remainder_counts_as_words():
    assert fx.settle_report("은색 울리는") == ("은색", ["울리는"], [])


def test_nothing_dropped_returns_the_text_untouched():
    assert fx.settle_report("a red  umbrella,") == ("a red  umbrella,", [], [])


def test_transient_terms_give_each_whole_phrase():
    assert fx.transient_terms("the alarm going off") == ["going off"]
    assert fx.transient_terms("a tablet showing an incoming call") == ["showing an incoming call"]
    assert fx.transient_terms("a phone ringing buzzing loudly") == ["ringing", "buzzing"]


# --- A1 walls ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("wall", ["far", "right"])
def test_a_plate_facing_left_does_not_show_the_other_seen_walls(wall):
    record = {"elements": [{"element": "front door", "identity": "red", "wall": wall}]}
    facts = {"set": {"camera": False, "doorway": True, "door": "front door"}}
    choice = {"view": "plate_left", "wall": "left", "reason": "faces_wall"}
    assert fx.looking_out_picture(facts, record, choice) == fx.OMITTED


# --- A2 clip check ----------------------------------------------------------------------------------------------------


def test_the_clip_blocking_items():
    assert fx.clip_blocking_items("the gate", "Ida", "Rosa") == [
        ("At the end of the clip, is Ida blocking the gate from closing?", "yes",
         "regenerate; Ida keeps the gate from closing at the end of the shot"),
        ("At the end of the clip, is Rosa blocking the gate from closing?", "no",
         "regenerate; Rosa stops blocking the gate during the shot")]
    assert fx.clip_blocking_items("the gate", None, None) == []
    assert fx.unblock_sentence("Ida", "the gate") == "Ida stops blocking the gate"


# --- the carry map and settle_entry -----------------------------------------------------------------------------------


def test_prime_resets_the_map_and_the_map_is_read_once():
    calls = []

    def reader(doc):
        calls.append(doc)
        return {"S": {"p": ""}}

    with fx.applied(True) as record:
        assert fx.carry_map(record, reader) == {}  # not primed
        fx.prime({"d": 1})
        assert fx.carry_map(record, None) == {}  # primed, but nothing to read it with
        assert fx.carry_map(record, reader) == {"S": {"p": ""}} and fx.carry_map(record, reader) == {"S": {"p": ""}}
        fx.prime({"d": 2})
        assert fx.carry_map(record, reader) == {"S": {"p": ""}}
        entry = {"props": {"p": {"description": "a phone, ringing", "condition": ""}}}
        assert fx.settle_entry(entry, "S")["props"]["p"]["description"] == "a phone"  # the map is kept
    assert calls == [{"d": 1}, {"d": 2}]


def test_settle_entry_without_a_reader_or_props():
    with fx.applied(True) as record:
        fx.prime({"d": 1})
        entry = {"props": {"p": {"description": "a phone, ringing", "condition": ""}}}
        assert fx.settle_entry(entry, "S") is entry  # no reader: no map
        record["_carry"] = {"S": {"p": ""}}
        odd = {"props": None}
        assert fx.settle_entry(odd, "S") is odd


def test_settle_entry_records_unsettled_and_keeps_conditions():
    entry = {"props": {"u": {"description": "a phone ringing tone", "condition": ""},
                       "c": {"description": "a lamp, flickering", "condition": "cracked"},
                       "n": {"description": None, "condition": "ringing"}}}
    with fx.applied(True) as record:
        record["_carry"] = {"S": {"u": "", "c": "", "n": "ringing"}}
        out = fx.settle_entry(entry, "S")
    assert out["props"]["u"] is entry["props"]["u"]
    assert out["props"]["c"] == {"description": "a lamp", "condition": "cracked"}
    assert out["props"]["n"] == {"description": None, "condition": ""}
    by = {e["prop"]: e for e in fx.dropped(record)}
    assert by["u"] == {"sceneId": "S", "prop": "u", "from": "a phone ringing tone", "to": "a phone ringing tone",
                       "dropped": [], "unsettled": ["ringing tone"]}
    assert by["n"] == {"sceneId": "S", "prop": "n", "from": None, "to": None, "dropped": [], "condition": "ringing"}
    with fx.applied(True) as record:
        record["_carry"] = {"S": {"u": ""}}
        only_unsettled = {"props": {"u": entry["props"]["u"]}}
        assert fx.settle_entry(only_unsettled, "S") is only_unsettled


# --- r2 (campaign 20261210T022831-24f38a on da8306bb1: 816 of 852 killed) ---------------------------------------------


@pytest.mark.parametrize("text, out, gone", [
    ("ringing phone", "phone", ["ringing"]),  # a state at the text's start, before its noun
    ("Ringing phone", "phone", ["Ringing"]),  # capitalised only as the first word: not a name
    ("screen glowing", "screen", ["glowing"]),  # the part is the text's first word and its own noun
    ("screen glowing, its", "screen, its", ["glowing"]),  # a possessive later in the text is not the part's
    ("a phone flashing on screen in the bag", "a phone in the bag", ["flashing on screen"]),  # the stop after "on screen"
    ("a phone whose screens are glowing", "a phone", ["whose screens are glowing"]),  # "are" between part and state
    ("a phone, ringing 2", "a phone, 2", ["ringing"]),  # a later clause that goes on keeps its separator
])
def test_r2_parser_edges(text, out, gone):
    assert _settle(text) == (out, gone)


@pytest.mark.parametrize("text, unsure", [
    ("Ringing Bell", []),  # a name: two capitalised words
    ("(screen glowing)", ["glowing"]),  # a bracketed part and state with nothing else: nothing would be left
    ("a phone ringing e-mail", ["ringing e-mail"]),  # a hyphenated word after the state is a word, not a separator
    # fix pass 2 (N-1 guard): a cut that would end a clause in a stop word keeps the text ("on" / "on its" last)
    ("a phone flashing on", ["a phone flashing on"]),
    ("a phone flashing on its", ["a phone flashing on its"]),
    ("a phone, ringing on", ["a phone, ringing on"]),
])
def test_r2_kept(text, unsure):
    assert fx.settle_report(text) == (text, [], unsure)


# --- M-4: the door-block text (rc3_shot_facts; the lock test cannot run in the tool's archive copy) --------------------


def test_the_door_block_text_is_pinned_and_appended_last_to_each_facts_template():
    from app.prompts import rc3_shot_facts as sf

    rules = sf.RC3_FACTS_DOOR_BLOCK_RULES
    assert hashlib.sha256(rules.encode()).hexdigest() == "c595bbc974fc1632447f37654a9e4b9d51afed51e8c4f152ee0c1e70c05b3f31"
    assert rules.startswith("## 문을 막는 인물 (shot_facts의 blocked_by)\n- ") and rules.count("\n- ") == 3
    bases = {b.id: b for d in (sf.STORYBOARD_FACTS_PROMPTS, sf.STORYBOARD_FRAMING_PROMPTS, sf.VIDEO_FACTS_PROMPTS)
             for b in d.values()}
    assert len(sf.DOOR_BLOCK_PROMPTS) == 12
    for base_id, variant in sf.DOOR_BLOCK_PROMPTS.items():
        assert variant.render() == bases[base_id].render() + "\n\n" + rules
