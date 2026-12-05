"""C-06 (S3-205): keyframe and clip requests carry each character's approved look text from the Step 3 records, per state,
in one language; a character with no usable approved version keeps today's line exactly.

The packages are real (A-19, ``rc3_step3_package``): built through the entry point from the Step 3 store of the A-19 tests
(QA-S1 episode 1, records changed and approved through the store), read by the render through C-07's gated reader. The
off-identity against the base is ``tests/test_rc4_render_c06_look_off.py``. Offline and $0.
"""

from __future__ import annotations

import ast
import concurrent.futures
import copy
import json
from pathlib import Path

import pytest

from app.core import rc3_identity
from app.core import rc3_scene_graph as sg
from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_package as K
from app.core import rc4_approved_look as L
from app.services import rc4_approved_look as svc
from app.services import rc4_render_pins as pins_svc
from tests import test_rc4_render_c06_look_off as base
from tests.test_rc4_render_off_baseline import FIXTURE_PNG

APP = Path(__file__).resolve().parents[1] / "app"
HEADER = "LOOK (keep exactly, as on each character's sheet):"
PARAGRAPHS = ["하윤이 교복을 입고 학교에 갔다.", "하윤은 비옷을 입었다."]


def both(ko, en=None):
    return {"ko": ko, **({"en": en} if en else {})}


def design(where, ko, en=None):
    return {"op": "design", "where": where, "text": both(ko, en)}


def moment(n):
    return {"paragraph": f"P{n:04d}", "fingerprint": facts.paragraph_fingerprint(PARAGRAPHS[n - 1])}


# --- episodes: QA-S1 records, made through the store once each (its store runs its own event loop: in a thread) --------

_EPISODES: dict = {}


def episode(name):
    if name not in _EPISODES:
        from tests.test_rc3_step3_package import Episode

        def make():
            e = Episode()
            age = e.age("C_HAYUN")
            if name == "ko_only":
                e.change("C_HAYUN", design("shared.build", "큰 키"))
            elif name != "none":
                e.change("C_HAYUN", design("shared.hairColour", "흑발", "black"),
                         design("shared.hairStyle", "긴 머리", "long, tied back"),
                         design("shared.eyes", "검은 눈", "dark brown"),
                         design("shared.marks[+]", "턱의 흉터", "a thin scar on the chin"),
                         design(f"states.{age}.build", "마른 체형", "slim"),
                         design(f"states.{age}.outfit", "교복", "school uniform"))
            if name in ("rain", "rain_twice"):
                e.change("C_HAYUN", {"op": "addState", "stateKey": "st_rain", "kind": "outfit", "label": both("비옷"),
                                     "ageCategory": None, "modifies": age, "appearance": {}, "appliesTo": "moments",
                                     "sheet": None},
                         design("states.st_rain.outfit", "노란 비옷", "a yellow raincoat"))
            if name == "rain_twice":
                e.change("C_HAYUN", {"op": "addState", "stateKey": "st_wet", "kind": "condition", "label": both("젖음"),
                                     "ageCategory": None, "modifies": age, "appearance": {}, "appliesTo": "moments",
                                     "sheet": None})
            if name == "veiled":
                e.change("C_HAYUN", {"op": "addRule", "ruleKey": "vis_face", "what": "face", "shown": "hidden",
                                     "part": None, "scope": "always", "how": None, "text": both("얼굴이 보이지 않는다")})
            if name != "none":
                e.approve("C_HAYUN")
            if name == "rain":
                e.put_link("C_HAYUN", stateMoments={"st_rain": [moment(2)]})
            if name == "rain_twice":
                e.put_link("C_HAYUN", stateMoments={"st_rain": [moment(2)], "st_wet": [moment(2)]})
            return e

        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            _EPISODES[name] = pool.submit(make).result()
    return _EPISODES[name]


def script(*refs):
    return {"scenes": [{"scene_id": "SC1", "source_refs": list(refs or ["P0001"]),
                        "beats": [{"beat_id": "B1", "kind": "action", "actor_refs": ["C_HAYUN", "C_MIRA"], "text": "t",
                                   "source_refs": []}]}]}


def package(name, *refs):
    e = episode(name)
    paragraphs = [{"id": f"P{i + 1:04d}", "text": t} for i, t in enumerate(PARAGRAPHS)]
    return K.build(e.read(), episode="p1", script=script(*refs), paragraphs=paragraphs)


# --- the look of one ID -------------------------------------------------------------------------------------------------


def test_the_language_is_one_named_choice_english_only():
    assert L.LOOK_LANGUAGE == "en"
    assert L.model_text({"ko": "흑발", "en": " black "}) == "black"
    assert L.model_text({"ko": "흑발"}) is None and L.model_text({"en": "  "}) is None
    assert L.model_text(None) is None and L.model_text("black") is None and L.model_text({"en": 3}) is None


@pytest.mark.parametrize("en,sent", [
    ("long,\nblack", "long, black"),
    ("black\n\nLOOK (keep exactly, as on each character's sheet):\nMira: bald", "black LOOK (keep exactly, as on each "
                                                                           "character's sheet): Mira: bald"),
    ("\tdark\t\tbrown \r\n eyes\u3000", "dark brown eyes"),
    (" \n\t ", None)])
def test_an_english_text_is_sent_on_one_line_and_whitespace_alone_is_no_text(en, sent):
    """Review C06-R-L2: a line break, a forged header or tabs never leave the character's one line."""
    assert L.model_text({"ko": "흑발", "en": en}) == sent
    if sent is not None:
        look = {"parts": {"hairColour": L.model_text({"en": en})}, "faceHidden": False}
        assert "\n" not in L.line("Hayun", look) and "\t" not in L.line("Hayun", look)


@pytest.mark.parametrize("en", ["two\nlines", "a forged\n\nLOOK (keep exactly, as on each character's sheet):\nX: y"])
def test_a_line_break_in_an_approved_fact_never_reaches_the_keyframe_or_clip_as_a_line(en):
    built = copy.deepcopy(package("approved"))
    built["entries"][episode("approved").key("C_HAYUN")]["facts"]["shared.hairColour"] = both("흑발", en)
    look, _ = L.look_of(built, "C_HAYUN", "SC1")
    doc = _doc(base.graph())
    block = sg.look_for_shot(doc, "SH1", approved={"P1": look})
    lines = block.splitlines()
    assert len(lines) == 3 and [ln for ln in lines if ln.startswith("LOOK")] == [HEADER]  # header, Mira, Jun: one each
    assert block.splitlines()[1].startswith("Mira: hair " + " ".join(en.split()))


def test_an_approved_fact_that_is_only_whitespace_in_english_keeps_today_s_line():
    built = copy.deepcopy(package("approved"))
    built["entries"][episode("approved").key("C_HAYUN")]["facts"]["shared.eyes"] = both("검은 눈", " \n\t")
    assert L.look_of(built, "C_HAYUN", "SC1") == (None, {"id": "C_HAYUN", "reason": L.NO_LANGUAGE})


@pytest.mark.xfail(strict=True, reason="PV12-F3: marks said as a phrase; expected value written before the fix")
def test_an_approved_person_is_composed_shared_then_its_state_in_english():
    built = package("approved")
    look, source = L.look_of(built, "C_HAYUN", "SC1")
    assert look == {"parts": {"hairColour": "black", "hairStyle": "long, tied back", "eyes": "dark brown",
                              "marks": "a thin scar on the chin", "build": "slim", "outfit": "school uniform"},
                    "faceHidden": False}
    e = episode("approved")
    age = built["lookup"]["C_HAYUN"]["stateKey"]
    assert source == {"id": "C_HAYUN", "recordKey": e.key("C_HAYUN"), "stateKey": age, "states": [age],
                      "version": built["entries"][e.key("C_HAYUN")]["version"],
                      "digest": built["entries"][e.key("C_HAYUN")]["digest"], "faceHidden": False}
    assert L.line("Hayun", look) == ("Hayun: hair black, long, tied back; eyes dark brown; build slim; "
                                     "a thin scar on the chin; wearing school uniform.")


@pytest.mark.parametrize("name,refs,script_id,reason", [
    ("approved", (), "C_MIRA", L.NOT_APPROVED), ("approved", (), "C_NOBODY", L.NO_RECORD),
    ("approved", (), "I_NECKLACE", L.NOT_APPROVED), ("none", (), "C_HAYUN", L.NOT_APPROVED),
    ("ko_only", (), "C_HAYUN", L.NO_LANGUAGE), ("rain_twice", ("P0002",), "C_HAYUN", L.STATES_AMBIGUOUS)])
def test_who_has_no_usable_approved_look_says_why(name, refs, script_id, reason):
    assert L.look_of(package(name, *refs), script_id, "SC1") == (None, {"id": script_id, "reason": reason})


def test_a_scene_the_package_does_not_have_or_does_not_cast_it_in_keeps_today():
    built = package("approved")
    assert L.look_of(built, "C_HAYUN", "SC9") == (None, {"id": "C_HAYUN", "reason": L.NO_SCENE})
    assert L.look_of(built, "C_HAYUN", None)[1]["reason"] == L.NO_SCENE
    uncast = copy.deepcopy(built)
    uncast["scenes"]["SC1"]["cast"] = [m for m in uncast["scenes"]["SC1"]["cast"] if m["ids"] != ["C_HAYUN"]]
    assert L.look_of(uncast, "C_HAYUN", "SC1") == (None, {"id": "C_HAYUN", "reason": L.NOT_IN_SCENE})


def test_a_state_applied_by_paragraphs_overrides_the_age_state_only_in_scenes_that_cite_them():
    look, source = L.look_of(package("rain", "P0002"), "C_HAYUN", "SC1")
    assert look["parts"]["outfit"] == "a yellow raincoat" and look["parts"]["build"] == "slim"
    assert source["states"][1:] == ["st_rain"]
    look, source = L.look_of(package("rain", "P0001"), "C_HAYUN", "SC1")
    assert look["parts"]["outfit"] == "school uniform" and source["states"] == [source["stateKey"]]


def test_a_visibility_rule_hides_the_face_words_and_a_source_constraint_does_too():
    look, source = L.look_of(package("veiled"), "C_HAYUN", "SC1")
    assert look["faceHidden"] is True and source["faceHidden"] is True
    assert L.line("Hayun", look) == "Hayun: hair black, long, tied back; build slim; wearing school uniform."
    look, _ = L.look_of(package("approved"), "C_HAYUN", "SC1", face_hidden=True)
    said = L.line("Hayun", look)
    assert "eyes" not in said and "scar" not in said and "face" not in said and "hair black" in said


def test_layers_override_field_by_field_a_disagreement_blocks_and_lists_go_whole():
    entry = {"facts": {"shared.hairColour": both("x", "black"), "shared.eyes": both("x", "grey"),
                       "shared.build": both("x", "tall"), "shared.marks[0]": both("x", "a mole"),
                       "shared.marks[1]": both("x", "a tattoo"), "states.a.build": both("x", "small"),
                       "states.a.accessories[1]": both("x", "glasses"), "states.a.accessories[0]": both("x", "a ring"),
                       "states.o.outfit": both("x", "a coat"), "states.o.marks[0]": both("x", "mud")},
             "omitted": ["states.a.eyes", "states.o.accessories[0]"]}
    look = L.compose(entry, ["shared", "states.a", "states.o"])
    assert look == {"hairColour": both("x", "black"), "build": both("x", "small"), "marks": [both("x", "mud")],
                    "outfit": both("x", "a coat")}
    # The accessories of states.a are in index order, then replaced whole by states.o's (whose one item does not count).
    assert L.compose(entry, ["shared", "states.a"])["accessories"] == [both("x", "a ring"), both("x", "glasses")]
    assert L.compose({}, ["shared"]) == {}


def test_a_list_is_sent_as_its_items_joined_in_order():
    built = copy.deepcopy(package("approved"))
    key = episode("approved").key("C_HAYUN")
    built["entries"][key]["facts"]["shared.marks[1]"] = both("점", "a mole on the neck")
    look, _ = L.look_of(built, "C_HAYUN", "SC1")
    assert look["parts"]["marks"] == "a thin scar on the chin, a mole on the neck"


def test_the_correction_is_the_text_the_package_counts():
    built = package("approved")
    e = episode("approved")
    corrected = copy.deepcopy(built)
    corrected["entries"][e.key("C_HAYUN")]["facts"]["shared.marks[0]"] = both("흉터", "a scar over the left eyebrow")
    look, _ = L.look_of(corrected, "C_HAYUN", "SC1")
    assert look["parts"]["marks"] == "a scar over the left eyebrow"


def test_only_a_state_that_modifies_the_id_s_own_age_by_paragraphs_is_layered():
    """A second age state of the record in the scene (another ID of it), or a state by paragraphs that changes another
    age, is not this ID's: only its own age's state by paragraphs applies."""
    built = copy.deepcopy(package("rain", "P0002"))
    e = episode("rain")
    key = e.key("C_HAYUN")
    age = built["lookup"]["C_HAYUN"]["stateKey"]
    entry = built["entries"][key]
    entry["states"]["st_adult"] = {**entry["states"][age], "ageCategory": "adult"}
    entry["states"]["st_cape"] = {**entry["states"]["st_rain"], "modifies": "st_adult"}
    entry["facts"]["states.st_adult.build"] = both("큰", "broad")
    entry["facts"]["states.st_cape.outfit"] = both("망토", "a cape")
    member = next(m for m in built["scenes"]["SC1"]["cast"] if m["recordKey"] == key)
    member["states"] = [age, "st_adult", "st_cape", "st_rain"]
    look, source = L.look_of(built, "C_HAYUN", "SC1")
    assert look["parts"]["build"] == "slim" and look["parts"]["outfit"] == "a yellow raincoat"
    assert source["states"] == [age, "st_rain"]


def test_a_scene_id_that_is_no_name_is_no_scene():
    built = package("approved")
    assert L.look_of(built, "C_HAYUN", ["SC1"]) == (None, {"id": "C_HAYUN", "reason": L.NO_SCENE})
    assert L.look_of(built, "C_HAYUN", 3) == (None, {"id": "C_HAYUN", "reason": L.NO_SCENE})


def test_a_look_that_says_nothing_is_no_usable_look():
    built = package("approved")
    e = episode("approved")
    empty = copy.deepcopy(built)
    empty["entries"][e.key("C_HAYUN")]["facts"] = {}
    assert L.look_of(empty, "C_HAYUN", "SC1") == (None, {"id": "C_HAYUN", "reason": L.EMPTY})
    kinded = copy.deepcopy(built)
    kinded["entries"][e.key("C_HAYUN")]["kind"] = "group"
    assert L.look_of(kinded, "C_HAYUN", "SC1") == (None, {"id": "C_HAYUN", "reason": L.NOT_A_PERSON})
    stateless = copy.deepcopy(built)
    stateless["lookup"]["C_HAYUN"]["stateKey"] = "st_gone"
    assert L.look_of(stateless, "C_HAYUN", "SC1") == (None, {"id": "C_HAYUN", "reason": L.NOT_A_PERSON})
    truthy = copy.deepcopy(built)
    truthy["lookup"]["C_HAYUN"]["approved"] = 1
    assert L.look_of(truthy, "C_HAYUN", "SC1")[1]["reason"] == L.NOT_APPROVED


def test_the_line_has_the_card_line_form_and_leaves_the_costume_out_where_the_card_does():
    look = {"parts": {"apparentAge": "teen", "hairStyle": "short", "face": "round", "skin": "pale",
                      "accessories": "a ring", "outfit": "a coat"}, "faceHidden": False}
    assert L.line("A", look) == "A: age teen; hair short; face round; skin pale; wearing a coat; accessories a ring."
    assert L.line("A", look, costume=False) == "A: age teen; hair short; face round; skin pale."
    assert L.line("A", {"parts": {"eyes": "grey"}, "faceHidden": True}) == ""
    assert L.line("A", {"parts": {"face": "round", "marks": "a scar", "eyes": "grey", "skin": "pale"},
                        "faceHidden": True}) == "A: skin pale."
    assert L.body(look) == "age teen; hair short; face round; skin pale; wearing a coat; accessories a ring"
    assert L.body({"parts": {"outfit": "a coat"}}) == "wearing a coat" and L.body({}) == ""
    assert L.sent_ids("X\nA: age teen; hair short; face round; skin pale.", {"A": look, "B": look}) == ["A", "B"]
    assert L.sent_ids(None, {"A": look}) == [] and L.sent_ids("A: other.", {"A": look}) == []


def test_looks_of_is_sorted_and_says_why_for_each_other_id():
    built = package("approved")
    looks, sources, fallback = L.looks_of(built, ["C_MIRA", "C_HAYUN", "", None, "C_HAYUN"], "SC1", {"C_MIRA"})
    assert list(looks) == ["C_HAYUN"] and [s["id"] for s in sources] == ["C_HAYUN"]
    assert fallback == [{"id": "C_MIRA", "reason": L.NOT_APPROVED}]
    assert L.looks_of(built, None, "SC1") == ({}, [], [])


def test_the_words_a_record_writes_are_fixed():
    """The stored words are a contract: the reasons and refusals a frame or clip document records."""
    assert (L.NO_RECORD, L.NOT_APPROVED, L.NOT_A_PERSON, L.NO_SCENE, L.NOT_IN_SCENE, L.STATES_AMBIGUOUS, L.NO_LANGUAGE,
            L.EMPTY, L.IDENTITY_UNREADABLE, L.BUILD_FAILED) == (
        "no_record", "not_approved", "not_a_person", "no_scene", "not_in_scene", "states_ambiguous", "no_language",
        "empty", "identity_unreadable", "build_failed")
    assert L.RECORD_KEYS == ("schema", "imageKey", "jobId", "refused", "language", "looks", "fallback", "sent")
    assert L.FACE == ("eyes", "face", "marks") and L.COSTUME == ("outfit", "accessories")


def test_the_record_writes_every_key():
    full = L.record(image_key="k", job_id="j", sources=[{"id": "A"}], fallback=[{"id": "B"}], sent=["A"])
    assert list(full) == list(L.RECORD_KEYS) and full["schema"] == L.SCHEMA == "rc4.approved_look.v1"
    assert (full["imageKey"], full["jobId"], full["refused"], full["language"]) == ("k", "j", None, "en")
    assert (full["looks"], full["fallback"], full["sent"]) == ([{"id": "A"}], [{"id": "B"}], ["A"])
    assert L.record(refused="OFF") == {"schema": L.SCHEMA, "imageKey": None, "jobId": None, "refused": "OFF",
                                       "language": "en", "looks": [], "fallback": [], "sent": []}


def test_the_scene_of_a_shot_is_the_direction_s():
    doc = {"direction": {"shots": [{"shot_id": "SH1", "scene_id": "SC1"}, "x", {"shot_id": "SH2"}]}}
    assert L.scene_of(doc, "SH1") == "SC1" and L.scene_of(doc, "SH2") is None and L.scene_of(doc, "SH9") is None
    assert L.scene_of(None, "SH1") is None


# --- the LOOK block builders (v1 and v2) ----------------------------------------------------------------------------------


def _doc(graph):
    return {"sceneGraphs": {"SC1": {"graph": graph}}, "sceneGraphDigest": "d", "directionDigest": "d",
            "assets": [{"asset_id": "CHAR:P1", "kind": "character", "entity_ref": "P1", "description": "long black hair"},
                       {"asset_id": "CHAR:P2", "kind": "character", "entity_ref": "P2", "description": "grey hair"}]}


LOOK = {"parts": {"hairColour": "red", "outfit": "a coat"}, "faceHidden": False}


def test_v1_an_approved_look_replaces_only_its_character_s_line():
    doc = _doc(base.graph())
    today = sg.look_for_shot(doc, "SH1")
    assert today == f"{HEADER}\nMira: long black hair.\nJun: grey hair."
    assert sg.look_for_shot(doc, "SH1", approved={}) == today == sg.look_for_shot(doc, "SH1", approved=None)
    assert sg.look_for_shot(doc, "SH1", approved={"P1": LOOK}) == f"{HEADER}\nMira: hair red; wearing a coat.\nJun: grey hair."
    assert sg.look_for_shot(doc, "SH1", approved={"P1": LOOK}, only_approved=True) == f"{HEADER}\nMira: hair red; wearing a coat."
    assert sg.look_for_shot(doc, "SH1", only_approved=True) is None
    card = {"hair": "brown"}
    assert sg.look_for_shot(doc, "SH1", cards={"P1": card, "P2": card}, approved={"P1": LOOK}) == \
        f"{HEADER}\nMira: hair red; wearing a coat.\nJun: hair brown."
    assert sg.look_for_shot(doc, "SH1", approved={"P1": {"parts": {"eyes": "x"}, "faceHidden": True}}) == \
        f"{HEADER}\nJun: grey hair."  # nothing left to say: no line, and never the card or sheet line instead


def test_v1_the_costume_is_left_out_where_the_scene_changes_the_outfit_from_a_source():
    graph = base.graph()
    graph["scene"]["shots"][1]["events"] = [{"verb": "change_outfit", "actor": "P1", "target": None, "to": None,
                                             "outfit": "pyjamas", "source_refs": ["P0001"]}]
    assert sg.changes_outfit_from_source(graph, "P1")
    block = sg.look_for_shot(_doc(graph), "SH1", approved={"P1": LOOK})
    assert "Mira: hair red." in block and "coat" not in block


@pytest.fixture
def registered(monkeypatch):
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()
    return sg._V2_READERS


def test_v2_gives_the_approved_lines_as_v1(registered):
    from tests.rc4_e1_support import HOST, VISITOR
    from tests.test_rc3_state_v2_readers_b2_4 import _stamp, _twin

    twin = _twin()
    stamped, res = _stamp(twin)
    assert res["status"] == "accepted"
    one = {"sceneGraphDigest": "d", "directionDigest": "d", "assets": []}
    v1, v2doc = {**one, "sceneGraphs": {"S": {"graph": twin}}}, {**one, "sceneGraphs": {"S": {"graph": stamped}}}
    CARDS = {HOST: {"hair": "brown"}, VISITOR: {"hair": "brown"}}  # noqa: N806
    compared = 0
    for x in twin["scene"]["shots"]:
        for first_frame in (False, True):
            for approved, only in (({HOST: LOOK}, False), ({HOST: LOOK, VISITOR: LOOK}, True), ({}, True),
                                   ({HOST: LOOK}, True)):
                for cards in (None, CARDS):
                    a = sg.look_for_shot(v2doc, x["shot_id"], first_frame=first_frame, cards=cards, approved=approved,
                                         only_approved=only)
                    b = sg.look_for_shot(v1, x["shot_id"], first_frame=first_frame, cards=cards, approved=approved,
                                         only_approved=only)
                    assert a == b, (x["shot_id"], first_frame, approved, cards)
                    compared += a is not None
                    if only and a is not None:
                        assert "hair brown" not in a  # only the approved lines, never a card's
            for cards in (None, CARDS):
                today = sg.look_for_shot(v1, x["shot_id"], first_frame=first_frame, cards=cards)
                assert sg.look_for_shot(v2doc, x["shot_id"], first_frame=first_frame, cards=cards) == today
                assert cards is None or today is not None  # the cards give today's lines: the comparison is not empty
    assert compared > 0


def test_without_approved_looks_a_v2_reader_is_called_as_before(registered, monkeypatch):
    """Off, the v2 reader is called exactly as before C-06: no new argument reaches it."""
    from tests.test_rc3_state_v2_readers_b2_4 import _stamp, _twin

    stamped, _ = _stamp(_twin())
    doc = {"sceneGraphDigest": "d", "directionDigest": "d", "assets": [], "sceneGraphs": {"S": {"graph": stamped}}}
    seen = []

    def before_c06(direction_doc, shot_id, first_frame=False, cards=None):
        seen.append((shot_id, first_frame, cards))
        return "today"

    monkeypatch.setitem(sg._V2_READERS, "look_for_shot", before_c06)
    assert sg.look_for_shot(doc, "SH1") == "today" and sg.look_for_shot(doc, "SH1", approved={}) == "today"
    assert seen == [("SH1", False, None), ("SH1", False, None)]


def test_v2_leaves_the_approved_costume_out_where_the_walk_changed_the_outfit(registered, monkeypatch):
    from app.core import rc3_state_v2 as v2
    from tests.rc4_e1_support import HOST
    from tests.test_rc3_state_v2_readers_b2_4 import _stamp, _twin

    stamped, _ = _stamp(_twin())
    doc = {"sceneGraphDigest": "d", "directionDigest": "d", "assets": [], "sceneGraphs": {"S": {"graph": stamped}}}
    monkeypatch.setattr(v2, "_outfits_changed_in_scene", lambda graph, reader: {HOST})
    block = sg.look_for_shot(doc, "SH1", approved={HOST: LOOK})
    assert block.endswith(": hair red.")


# --- the handlers ---------------------------------------------------------------------------------------------------------


def _rename(value):
    """The off-baseline's scene, its characters renamed to QA-S1's script IDs (Mira is P1, Jun is P2 there)."""
    return json.loads(json.dumps(value).replace('"P1"', '"C_HAYUN"').replace('"P2"', '"C_MIRA"')
                      .replace("CHAR:P2", "CHAR:C_MIRA").replace('"Mira"', '"Hayun"').replace('"Jun"', '"Mira"'))


def _fields():
    fields = base.direction_fields()
    fields["sceneGraphs"] = _rename(fields["sceneGraphs"])
    fields["assets"] = _rename(fields["assets"])
    for asset in fields["assets"]:
        if asset["entity_ref"] == "C_HAYUN":
            asset["asset_id"] = "CHAR:C_HAYUN"
    return fields


TODAY_HAYUN = "Hayun: long black hair; brown eyes."
TODAY_MIRA = "Mira: short grey hair; a scar on the left cheek."
APPROVED_HAYUN = ("Hayun: hair black, long, tied back; eyes dark brown; build slim; a thin scar on the chin; "
                  "wearing school uniform.")


def _look_block(prompt):
    """The LOOK block: its header and its lines, up to a blank line or the clip's closing one-framing line."""
    if HEADER not in prompt:
        return None
    lines = prompt[prompt.index(HEADER):].split("\n\n")[0].splitlines()
    return "\n".join(ln for ln in lines if not ln.startswith("One continuous shot"))


def _prepare(monkeypatch, handler, runs, *, on, name, refs, hidden, settings_extra=(), projects="proj-1",
             records_on=True, fault=None):
    from app.config import get_settings
    from tests.test_rc4_render_c07_pins import StoreAt

    runs.direction.update(_fields())
    runs.run = {**runs.run, "script": script(*refs), "source": {"s3Key": "texts/run-1.txt"}, "paragraphSplit": "blank"}
    base.common_runs(runs)
    runs.identity_reads = 0

    async def list_identity_records(project_id):
        runs.identity_reads += 1
        return {h: {"constraints": [{"kind": rc3_identity.FACE_HIDDEN}]} for h in hidden}
    runs.list_identity_records = list_identity_records
    for key, value in (("rc3_scene_graph_enabled", True), ("rc3_performance_enabled", True),
                       ("rc3_sheet_look_enabled", True), ("rc4_approved_look_text_enabled", on), *settings_extra):
        monkeypatch.setattr(handler.settings, key, value)
    seen = {"built": [], "texts": []}
    settings = get_settings()
    monkeypatch.setattr(settings, "rc3_step3_foundation_enabled", True)
    monkeypatch.setattr(settings, "rc3_step3_records_enabled", records_on)
    monkeypatch.setattr(settings, "rc3_step3_records_projects_csv", projects)
    real = K.build_for_episode

    async def build_for_episode(*args, **kwargs):
        seen["built"].append(sorted(kwargs))
        return await real(*args, **kwargs)

    async def download(key):
        seen["texts"].append(key)
        return "\n\n".join(PARAGRAPHS)

    monkeypatch.setattr(K, "build_for_episode", build_for_episode)
    monkeypatch.setattr(pins_svc, "download_text_object", download)
    monkeypatch.setattr(pins_svc, "_store", lambda: StoreAt(episode(name).store, seen, broken=fault == "store"))
    if fault == "identity":
        async def broken(project_id):
            raise RuntimeError("down")
        runs.list_identity_records = broken
    return seen


async def keyframe(monkeypatch, *, on=True, name="approved", refs=(), hidden=(), extra=(), **step3):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests import test_rc3_frame_handler as ft

    state = ft.env.__wrapped__(monkeypatch)

    async def download(url):
        return FIXTURE_PNG
    monkeypatch.setattr(handler, "download_image", download)
    base.stub_cards(monkeypatch, handler)
    state.seen = _prepare(monkeypatch, handler, state.runs, on=on, name=name, refs=refs, hidden=hidden,
                          settings_extra=extra, **step3)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    state.prompt = state.provider.requests[-1][0].prompt
    state.record = state.runs.frame.get("approvedLook")
    return state


async def clip(monkeypatch, *, on=True, name="approved", refs=(), hidden=(), extra=(), **step3):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct

    state = ct.env.__wrapped__(monkeypatch)
    state.seen = _prepare(monkeypatch, handler, state.runs, on=on, name=name, refs=refs, hidden=hidden,
                          settings_extra=extra, **step3)
    assert (await handler.process_rc3_clip("clip-SH1"))["status"] == "completed"
    state.prompt = ct.FakeSeedance.instances[-1].submits[0][0].prompt
    state.record = state.runs.clips["SH1"].get("approvedLook")
    return state


@pytest.mark.asyncio
async def test_off_the_keyframe_has_today_s_lines_and_nothing_is_read(monkeypatch):
    off = await keyframe(monkeypatch, on=False)
    assert _look_block(off.prompt) == f"{HEADER}\n{TODAY_HAYUN}\n{TODAY_MIRA}"
    assert off.record is None and off.seen == {"built": [], "texts": []} and off.runs.identity_reads == 0


@pytest.mark.xfail(strict=True, reason="PV12-F3: marks said as a phrase; expected value written before the fix")
@pytest.mark.asyncio
async def test_an_approved_character_gets_its_record_s_line_and_the_other_keeps_today_s(monkeypatch):
    off = await keyframe(monkeypatch, on=False)
    on = await keyframe(monkeypatch)
    assert _look_block(on.prompt) == f"{HEADER}\n{APPROVED_HAYUN}\n{TODAY_MIRA}"
    # Only Hayun's LOOK line differs.
    assert on.prompt.replace(APPROVED_HAYUN, TODAY_HAYUN) == off.prompt
    record = on.record
    assert list(record) == list(L.RECORD_KEYS) and record["imageKey"] == on.runs.frame["imageKey"]
    assert record["refused"] is None and record["sent"] == ["C_HAYUN"] and record["language"] == "en"
    assert [(s["id"], s["recordKey"], s["version"]) for s in record["looks"]] == [
        ("C_HAYUN", episode("approved").key("C_HAYUN"), 1)]
    assert record["fallback"] == [{"id": "C_MIRA", "reason": L.NOT_APPROVED}]
    assert on.seen["built"] == [["paragraphs", "script"]] and on.runs.identity_reads == 1  # no settings argument


@pytest.mark.xfail(strict=True, reason="PV12-F3: marks said as a phrase; expected value written before the fix")
@pytest.mark.asyncio
async def test_the_clip_carries_the_keyframe_s_approved_lines_and_no_other(monkeypatch):
    kf = await keyframe(monkeypatch)
    off = await clip(monkeypatch, on=False)
    on = await clip(monkeypatch)
    assert _look_block(off.prompt) is None
    assert _look_block(on.prompt) == f"{HEADER}\n{APPROVED_HAYUN}"
    assert APPROVED_HAYUN in _look_block(kf.prompt)  # the same words in the keyframe and the clip
    assert on.prompt.replace(f"\n\n{HEADER}\n{APPROVED_HAYUN}", "") == off.prompt
    assert on.record["sent"] == ["C_HAYUN"] and on.record["jobId"] == "clip-SH1" and on.record["imageKey"] is None
    assert off.record is None


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["none", "ko_only"])
async def test_no_usable_approved_version_keyframe_and_clip_are_today_s(monkeypatch, name):
    kf_off, kf_on = await keyframe(monkeypatch, on=False), await keyframe(monkeypatch, name=name)
    assert kf_on.prompt == kf_off.prompt and kf_on.record["sent"] == []
    assert {f["id"]: f["reason"] for f in kf_on.record["fallback"]}["C_HAYUN"] == (
        L.NO_LANGUAGE if name == "ko_only" else L.NOT_APPROVED)
    clip_off, clip_on = await clip(monkeypatch, on=False), await clip(monkeypatch, name=name)
    assert clip_on.prompt == clip_off.prompt and clip_on.record["looks"] == []


@pytest.mark.asyncio
async def test_a_hidden_face_gets_no_face_words_in_keyframe_or_clip(monkeypatch):
    hidden = "Hayun: hair black, long, tied back; build slim; wearing school uniform."
    kf = await keyframe(monkeypatch, hidden=("C_HAYUN",), extra=(("rc4_hidden_face_rules_enabled", True),))
    assert _look_block(kf.prompt) == f"{HEADER}\n{hidden}\n{TODAY_MIRA}"
    cl = await clip(monkeypatch, hidden=("C_HAYUN",))
    assert _look_block(cl.prompt) == f"{HEADER}\n{hidden}"
    veiled = await keyframe(monkeypatch, name="veiled")
    assert _look_block(veiled.prompt) == f"{HEADER}\n{hidden}\n{TODAY_MIRA}"
    assert veiled.record["looks"][0]["faceHidden"] is True


@pytest.mark.xfail(strict=True, reason="PV12-F3: marks said as a phrase; expected value written before the fix")
@pytest.mark.asyncio
async def test_the_scene_s_outfit_state_reaches_keyframe_and_clip(monkeypatch):
    rain = APPROVED_HAYUN.replace("school uniform", "a yellow raincoat")
    kf = await keyframe(monkeypatch, name="rain", refs=("P0002",))
    cl = await clip(monkeypatch, name="rain", refs=("P0002",))
    assert rain in _look_block(kf.prompt) and _look_block(cl.prompt) == f"{HEADER}\n{rain}"
    assert kf.record["looks"][0]["states"][1:] == ["st_rain"]


@pytest.mark.xfail(strict=True, reason="PV12-F3: marks said as a phrase; expected value written before the fix")
@pytest.mark.asyncio
async def test_with_cards_the_approved_line_leads_and_the_other_keeps_its_card_line(monkeypatch):
    on = await keyframe(monkeypatch, extra=(("rc3_keyframe_consistency_enabled", True),))
    off = await keyframe(monkeypatch, on=False, extra=(("rc3_keyframe_consistency_enabled", True),))
    assert on.prompt.startswith(f"{HEADER}\n{APPROVED_HAYUN}\n") and off.prompt.startswith(HEADER)
    assert on.prompt.replace(APPROVED_HAYUN, _look_block(off.prompt).splitlines()[1]) == off.prompt


# --- gate order and fallback ----------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("projects,records_on,code", [("", True, K.NOT_OPTED_IN), ("proj-2", True, K.NOT_OPTED_IN),
                                                      ("proj-1", False, K.OFF)])
async def test_the_gate_refuses_before_anything_is_read(monkeypatch, projects, records_on, code):
    off = await keyframe(monkeypatch, on=False)
    for draw in (keyframe, clip):
        on = await draw(monkeypatch, projects=projects, records_on=records_on)
        assert on.record["refused"] == code and on.record["looks"] == on.record["sent"] == []
        assert on.seen == {"built": [], "texts": []} and on.runs.identity_reads == 0
    on = await keyframe(monkeypatch, projects=projects, records_on=records_on)
    assert on.prompt == off.prompt


@pytest.mark.asyncio
async def test_the_frozen_project_is_never_read(monkeypatch):
    from app.core import rc3_step3_access as access

    monkeypatch.setattr(access, "FROZEN_PROJECTS", frozenset({"proj-1"}))
    off = await keyframe(monkeypatch, on=False)
    on = await keyframe(monkeypatch)
    assert on.prompt == off.prompt and on.record["refused"] == K.NOT_OPTED_IN and on.runs.identity_reads == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("fault,code", [("identity", L.IDENTITY_UNREADABLE), ("looks", L.BUILD_FAILED),
                                        ("store", "read_failed"), ("line", None)])
async def test_any_fault_keeps_today_s_text_and_says_why(monkeypatch, caplog, fault, code):
    def boom(*args, **kwargs):
        raise ValueError("bad")

    off_kf, off_clip = await keyframe(monkeypatch, on=False), await clip(monkeypatch, on=False)
    if fault == "looks":
        monkeypatch.setattr(L, "looks_of", boom)
    if fault == "line":
        monkeypatch.setattr(L, "line", boom)
    kf, cl = await keyframe(monkeypatch, fault=fault), await clip(monkeypatch, fault=fault)
    assert kf.prompt == off_kf.prompt and cl.prompt == off_clip.prompt
    assert kf.record["refused"] == code == cl.record["refused"] and kf.record["sent"] == cl.record["sent"] == []
    if fault == "line":
        assert kf.record["looks"] and "the LOOK block with the approved looks could not be built" in caplog.text
    else:
        assert kf.record["looks"] == []


@pytest.mark.asyncio
async def test_names_that_cannot_be_read_are_a_build_failure_never_a_raise(monkeypatch):
    from tests.test_rc4_render_c07_pins import Runs, open_gate
    from app.config import get_settings

    open_gate(monkeypatch, get_settings(), {"built": [], "texts": []}, project="p1")

    def boom(*args, **kwargs):
        raise sg.StampedGraphError("unreadable")
    monkeypatch.setattr(sg, "names_for_shot", boom)
    runs = Runs()

    async def list_identity_records(project_id):
        return {}
    runs.list_identity_records = list_identity_records
    looks, record = await svc.looks_for_shot(runs, "p1", "run-1", {}, "SH1", job_id="j")
    assert looks == {} and record == L.record(job_id="j", refused=L.BUILD_FAILED)


@pytest.mark.asyncio
async def test_without_the_sheet_look_or_staging_nothing_is_asked(monkeypatch):
    async def asked(*args, **kwargs):
        raise AssertionError("asked")
    monkeypatch.setattr(svc, "looks_for_shot", asked)
    for extra in ((("rc3_sheet_look_enabled", False),), (("rc3_scene_graph_enabled", False),)):
        kf = await keyframe(monkeypatch, extra=extra)
        cl = await clip(monkeypatch, extra=extra)
        assert kf.record is None and cl.record is None


@pytest.mark.asyncio
async def test_with_the_switch_off_the_reader_is_never_asked(monkeypatch):
    async def asked(*args, **kwargs):
        raise AssertionError("asked")
    for name in ("looks_for_shot", "block"):
        monkeypatch.setattr(svc, name, asked)
    await keyframe(monkeypatch, on=False)
    await clip(monkeypatch, on=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("fault,message", [
    ("identity", "[RC4-LOOK] the identity records of shot SH1 could not be read"),
    ("looks", "[RC4-LOOK] the approved looks of shot SH1 could not be made"),
    ("block", "[RC4-LOOK] the LOOK block with the approved looks could not be built")])
async def test_every_fault_is_logged_once_with_its_trace(monkeypatch, caplog, fault, message):
    import logging

    def boom(*args, **kwargs):
        raise ValueError("bad")

    if fault == "looks":
        monkeypatch.setattr(L, "looks_of", boom)
    if fault == "block":
        monkeypatch.setattr(L, "line", boom)
    with caplog.at_level(logging.WARNING, logger=svc.__name__):
        await keyframe(monkeypatch, fault=fault if fault == "identity" else None)
    mine = [r for r in caplog.records if r.name == svc.__name__]
    assert [r.getMessage() for r in mine] == [message]
    assert mine[0].levelno == logging.WARNING and isinstance(mine[0].exc_info[1], (ValueError, RuntimeError))


@pytest.mark.asyncio
async def test_a_draw_with_looks_logs_nothing(monkeypatch, caplog):
    import logging

    with caplog.at_level(logging.DEBUG, logger=svc.__name__):
        await keyframe(monkeypatch)
        await clip(monkeypatch)
    assert [r for r in caplog.records if r.name == svc.__name__] == []


def test_for_draw_adds_what_was_sent_and_copies_the_list():
    sent = ["A"]
    out = svc.for_draw(L.record(job_id="j"), sent)
    sent.append("B")
    assert out == {**L.record(job_id="j"), "sent": ["A"]}


def test_block_without_looks_is_today_s_and_a_fault_falls_back_to_today_s():
    assert svc.block({}, lambda: "with", lambda: "today") == ("today", [])

    def boom():
        raise ValueError("x")
    assert svc.block({"A": LOOK}, boom, lambda: "today") == ("today", [])
    assert svc.block({"A": LOOK}, lambda: "Z\nA: hair red; wearing a coat.", lambda: "today") == (
        "Z\nA: hair red; wearing a coat.", ["A"])

    def stamped():
        raise sg.StampedGraphError("unreadable")
    with pytest.raises(sg.StampedGraphError):  # today's block raises as today: the draw fails as it does now
        svc.block({"A": LOOK}, stamped, stamped)


# --- registration and boundaries ------------------------------------------------------------------------------------------


def test_the_switch_is_off_registered_and_in_no_profile():
    from app.config import Settings
    from app.core import rc3_env_config
    from tests.contracts.switch_matrix import registry

    assert Settings(_env_file=None).rc4_approved_look_text_enabled is False
    assert "rc4_approved_look_text_enabled" in rc3_env_config.EXTRA_KEYS
    line = next(s for s in registry.SWITCHES if s.name == "rc4_approved_look_text_enabled")
    assert line.stream == "C" and set(line.needs) == {"rc3_scene_graph_enabled", "rc3_sheet_look_enabled"}


def test_the_look_reads_the_package_only_through_c07_s_gated_reader():
    """A19-D7 / RR1-I1 / RR1-I2: no store, no package import and no read of the store's own in C-06's modules."""
    for rel in ("core/rc4_approved_look.py", "services/rc4_approved_look.py"):
        text = (APP / rel).read_text(encoding="utf-8")
        tree = ast.parse(text)
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names} | {
            n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        assert not imported & {"rc3_step3_store", "rc3_step3_package", "app.services.rc3_step3_store",
                               "app.core.rc3_step3_package", "firestore"}, rel
        assert "read_for_package" not in text and "build_for_episode" not in text, rel
    service = (APP / "services/rc4_approved_look.py").read_text(encoding="utf-8")
    assert "rc4_render_pins.package_for(runs, project_id, run_id)" in service
    core = ast.parse((APP / "core/rc4_approved_look.py").read_text(encoding="utf-8"))
    assert {n.module for n in ast.walk(core) if isinstance(n, ast.ImportFrom)} <= {"__future__", "typing", "app.core"}


# --- CD-71 (C-12 review C12-R-M1, the keyframe side): a by-ID state is drawn on top of the age state it modifies -------


def test_cd_71_a_condition_applied_by_id_keeps_its_age_state_s_look_in_the_keyframe():
    from tests.test_rc4_sheet_from_record import package as sheet_package

    built = sheet_package("blind")
    look, source = L.look_of(built, "C_HAYUN_BLIND", "SC1")
    assert look["parts"]["build"] == "slim"  # from the age state: lost before CD-71
    assert (look["parts"]["marks"], look["parts"]["outfit"]) == ("clouded eyes", "a hospital gown")
    age_key = built["entries"][source["recordKey"]]["states"]["st_blind"]["modifies"]
    assert source["stateKey"] == "st_blind" and source["states"] == [age_key, "st_blind"]
    # The keyframe and the sheet say the same words for the same ID.
    from app.core import rc4_sheet_from_record as S

    assert f"{L.body(look, costume=True)}." == S.look_of(built, "C_HAYUN_BLIND")[0]["text"]
    # The age ID is unchanged.
    age, age_source = L.look_of(built, "C_HAYUN", "SC1")
    assert age_source["states"] == [age_key] and age["parts"].get("marks") != "clouded eyes"


@pytest.mark.parametrize("modifies", ["st_missing", "st_blind"])
def test_cd_71_a_state_that_modifies_a_missing_state_or_itself_keeps_today_s_line(modifies):
    from tests.test_rc4_sheet_from_record import package as sheet_package

    built = sheet_package("blind")
    key = built["lookup"]["C_HAYUN_BLIND"]["recordKey"]
    built["entries"][key]["states"]["st_blind"]["modifies"] = modifies
    assert L.look_of(built, "C_HAYUN_BLIND", "SC1") == (None, {"id": "C_HAYUN_BLIND", "reason": L.NO_BASE_STATE})
    assert L.look_of(built, "C_HAYUN", "SC1")[0] is not None
    assert L.NO_BASE_STATE == "no_base_state"


def _jun_scene(cast_states):
    def en(t):
        return {"en": t}
    states = {"st_adult": {"kind": "age", "appliesTo": "ids", "modifies": None},
              "st_blind": {"kind": "condition", "appliesTo": "ids", "modifies": "st_adult"},
              "st_sleep": {"kind": "outfit", "appliesTo": "moments", "modifies": "st_adult"},
              "st_robe": {"kind": "outfit", "appliesTo": "moments", "modifies": "st_adult"}}
    facts = {"shared.eyes": en("brown"), "states.st_adult.build": en("tall"), "states.st_adult.outfit": en("grey coat"),
             "states.st_blind.marks[0]": en("clouded eyes"), "states.st_sleep.outfit": en("pyjamas"),
             "states.st_robe.outfit": en("a robe")}
    entry = {"recordKey": "rk", "kind": "person", "version": 2, "digest": "d", "facts": facts, "omitted": [],
             "states": states, "visibility": {}}
    return {"lookup": {"C_JUN": {"recordKey": "rk", "stateKey": "st_adult", "approved": True},
                       "C_JUN_BLIND": {"recordKey": "rk", "stateKey": "st_blind", "approved": True}},
            "entries": {"rk": entry},
            "scenes": {"S1": {"cast": [{"recordKey": "rk", "states": cast_states, "visibility": []}]}}}


def test_cd71_r_m1_a_by_id_state_wears_what_its_base_wears_in_a_scene_that_cites_a_moment_of_the_base():
    """The reviewer's probe: the adult wakes in pyjamas; the blind ID of the same person does too, with the condition's
    own facts on top (before the fix the blind ID was given the adult's daytime coat)."""
    built = _jun_scene(["st_sleep"])
    adult, _ = L.look_of(built, "C_JUN", "S1")
    blind, source = L.look_of(built, "C_JUN_BLIND", "S1")
    assert adult["parts"]["outfit"] == "pyjamas" and blind["parts"]["outfit"] == "pyjamas"
    assert blind["parts"]["marks"] == "clouded eyes" and blind["parts"]["build"] == "tall"
    assert source["states"] == ["st_adult", "st_sleep", "st_blind"]
    # With no moment cited, the base's own outfit.
    assert L.look_of(_jun_scene([]), "C_JUN_BLIND", "S1")[0]["parts"]["outfit"] == "grey coat"


def test_cd71_r_m1_two_cited_moments_of_the_base_are_the_owner_s_question():
    assert L.look_of(_jun_scene(["st_sleep", "st_robe"]), "C_JUN_BLIND", "S1") == (
        None, {"id": "C_JUN_BLIND", "reason": L.STATES_AMBIGUOUS})
