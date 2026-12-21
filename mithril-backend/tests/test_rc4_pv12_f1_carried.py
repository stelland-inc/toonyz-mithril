"""PV12-F1 and PV12-F3 (paid test PV-12, 2026-12-06): a carried thing follows staging, and marks read as a phrase.

The design is ``docs/audit/pv12-f1-2026-12-06/01-design.md`` (git-ignored, local). In PV-12, 태오's approved outfit said
"carries a silver sword"; staging moved the sword to 도겸 in S02_SH04 (``put_down`` then ``pick_up``), yet 05 still gave
태오 the sword in S02_SH08. And every composed look said "marks a long scar on the left cheek".

The staging fixture is built by hand from the structure of PV-12's S02 staging reply (its IDs, zones' ids, shots,
``in_frame`` and events, and the holders); its words are QA-S1's own ("black cloak", "a long scar on the left cheek",
"silver sword", ``tests/fixtures/qa_s1/build.py``), never the reply's. The package is hand-made in the shape A-19 gives
(``lookup``, ``entries`` with the facts that count, ``scenes`` with their cast). Offline and $0.
"""

from __future__ import annotations

import ast
import copy
import json
from pathlib import Path

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.core import rc3_step3_planning as P
from app.core import rc3_visual_qa as vq
from app.core import rc4_approved_look as L
from app.core import rc4_record_check_questions as Q
from app.core import rc4_sheet_from_record as S
from tests import rc4_e1_support as e1

APP = Path(__file__).resolve().parents[1] / "app"

HAYUN, DOGYEOM, TAEO, MIRA = "C_HAYUN_PRESENT", "C_DOKYEOM_PRESENT", "C_TAEO_PRESENT", "C_MIRA_SIGHTED"
SWORD, NECKLACE = "I_SILVER_SWORD", "I_SILVER_NECKLACE"
S01, S02 = "S01_REVELATION", "S02_CONFRONTATION"


# --- the package: approved records of the people (A-19's shape, hand-made) -----------------------------------------------


def en(text: str) -> dict[str, str]:
    return {"ko": "-", "en": text}


PEOPLE = {
    TAEO: ("chr_taeo", "st_taeo", {"gender": "male", "apparentAge": "about 30", "hairColour": "black",
                                    "outfit": "black cloak; carries a silver sword"},
           ["a long scar on the left cheek"], []),
    DOGYEOM: ("chr_dogyeom", "st_dogyeom", {"gender": "male", "apparentAge": "18", "build": "tall",
                                            "outfit": "hiking jacket"}, [], []),
    HAYUN: ("chr_hayun", "st_hayun", {"gender": "female", "apparentAge": "17", "hairColour": "black",
                                      "hairStyle": "long", "outfit": "school uniform"}, [], []),
}


def package(people=None, casts=None) -> dict:
    people = people or PEOPLE
    lookup, entries = {}, {}
    for script_id, (key, state, fields, marks, accessories) in people.items():
        lookup[script_id] = {"recordKey": key, "stateKey": state, "approved": True}
        facts = {f"states.{state}.{f}": en(t) for f, t in fields.items()}
        facts.update({f"states.{state}.marks[{i}]": en(t) for i, t in enumerate(marks)})
        facts.update({f"states.{state}.accessories[{i}]": en(t) for i, t in enumerate(accessories)})
        entries[key] = {"kind": "person", "facts": facts, "omitted": [], "version": 1, "digest": f"d-{key}",
                        "states": {state: {"appliesTo": "ids", "modifies": None}}, "visibility": {}}

    def member(script_id):
        key, state = people[script_id][0], people[script_id][1]
        return {"recordKey": key, "ids": [script_id], "approved": True, "by": "line", "states": [state],
                "visibility": []}

    casts = casts or {S01: [HAYUN], S02: [HAYUN, DOGYEOM, TAEO]}
    return {"lookup": lookup, "entries": entries, "digest": "pkg",
            "scenes": {scene: {"cast": [member(i) for i in ids if i in people]} for scene, ids in casts.items()}}


SCRIPT = {"scenes": [{"scene_id": S01}, {"scene_id": S02}]}


def looks(pkg=None, scene=S02) -> dict:
    found, _, fallback = L.looks_of(pkg or package(), list(PEOPLE), scene)
    assert fallback == []
    return found


# --- the staging: PV-12's S02 structure (v4 reply shape), QA-S1's words -------------------------------------------------


def char(cid, name, zone, present=True, holding=()):
    return {"entity_id": cid, "name": name, "present": present, "zone": zone, "posture": "standing", "facing": "",
            "holding": list(holding), "outfit": "", "condition": "", "interaction": None,
            "movement": "stationary" if present else None, "conditions": []}


def ev(verb, actor, target=None, to=None, carry=None):
    return {"verb": verb, "actor": actor, "target": target, "to": to, "outfit": None, "source_refs": ["P0024"],
            "salience": "mid", "characters": None, "reason": None, "carry": carry, "conditions": None}


def shot(shot_id, in_frame, events=()):
    return {"shot_id": shot_id, "camera": {"size": "MS", "angle": "eye", "move": "static",
                                           "toward": in_frame[0] if in_frame else None},
            "in_frame": [{"entity_id": e, "screen": "center", "depth": "mid"} for e in in_frame],
            "events": list(events), "performances": [], "transition_in": {"kind": "cut_in", "reason": "-"}}


def prop(prop_id, description, holder):
    return {"prop_id": prop_id, "description": description, "holder": holder, "zone": None, "condition": "",
            "carry": "hand", "contained_in": None}


def s02(sh04=None, sh08_frame=(HAYUN, TAEO)) -> dict:
    """S02 as PV-12 staged it: 태오 enters with the sword (SH02), puts it down in SH04 and 도겸 picks it up there; 태오
    leaves in SH08. ``sh04`` replaces SH04's events (a put-down nobody picks up)."""
    return {"scene": {
        "scene_id": S02,
        "look": {"time_of_day": "late afternoon", "light": "warm"},
        "geography": {"zones": [{"zone_id": "clearing", "description": "a clearing with a stream"},
                                {"zone_id": "stream_rock", "description": "a rock by the stream"},
                                {"zone_id": "tree_line", "description": "the trees"}], "openings": []},
        "entry": {"characters": [char(HAYUN, "Hayun", "clearing", holding=[NECKLACE]),
                                 char(DOGYEOM, "Dogyeom", "stream_rock"),
                                 char(TAEO, "Taeo", None, present=False, holding=[SWORD]),
                                 char(MIRA, "Mira", None, present=False)],
                  "props": [prop(NECKLACE, "a necklace", HAYUN), prop(SWORD, "a silver sword", TAEO)],
                  "openings": []},
        "shots": [
            shot("S02_SH01", [HAYUN, DOGYEOM]),
            shot("S02_SH02", [TAEO], [ev("enter", TAEO, to="tree_line"), ev("move", TAEO, to="clearing")]),
            shot("S02_SH03", [HAYUN, TAEO], [ev("injure", HAYUN, target=TAEO)]),
            shot("S02_SH04", [TAEO, DOGYEOM], sh04 if sh04 is not None else [
                ev("put_down", TAEO, target=SWORD), ev("move", DOGYEOM, to="clearing"),
                ev("pick_up", DOGYEOM, target=SWORD, carry="hand")]),
            shot("S02_SH05", []),
            shot("S02_SH06", [MIRA], [ev("enter", MIRA, to="tree_line"), ev("move", MIRA, to="clearing")]),
            shot("S02_SH07", [MIRA, HAYUN], [ev("injure", MIRA), ev("fall", MIRA)]),
            shot("S02_SH08", list(sh08_frame), [ev("exit", TAEO)]),
        ]}}


def doc(*graphs, current=True) -> dict:
    return {"sceneGraphDigest": "d", "directionDigest": "d" if current else "other", "assets": [],
            "sceneGraphs": {g["scene"]["scene_id"]: {"graph": g} for g in graphs}}


def start(graph, shot_id):
    states, _ = sg.walk(graph)
    return states[[s["shot_id"] for s in graph["scene"]["shots"]].index(shot_id)]


def said(look, costume=True):
    return L.body(look, costume)


TAEO_ARMED = "male; age about 30; hair black; a long scar on the left cheek; wearing black cloak; carries a silver sword"
TAEO_UNARMED = "male; age about 30; hair black; a long scar on the left cheek; wearing black cloak"
DOGYEOM_PLAIN = "male; age 18; build tall; wearing hiking jacket"
DOGYEOM_ARMED = "male; age 18; build tall; wearing hiking jacket; carries a silver sword"


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()
    return sg._V2_READERS


def stamped(graph):
    res = v2.evaluate_scene(e1.scene_input(graph, S02, release="all", with_room=False, with_beats=False), None)
    assert res["status"] == "accepted"
    return v2.scene_record(graph, res)["graph"]


# --- F3: marks read as a phrase ----------------------------------------------------------------------------------------


def test_f3_marks_are_said_without_their_field_name():
    look = {"parts": {"build": "lean", "marks": "a long scar on the left cheek, a burn on the hand"}, "faceHidden": False}
    assert L.body(look) == "build lean; a long scar on the left cheek, a burn on the hand"
    assert L.line("Taeo", look) == "Taeo: build lean; a long scar on the left cheek, a burn on the hand."


def test_f3_a_hidden_face_still_says_no_marks():
    look = {"parts": {"build": "lean", "marks": "a long scar on the left cheek"}, "faceHidden": True}
    assert L.body(look) == "build lean"


def test_f3_every_composer_says_the_marks_as_a_phrase():
    pkg = package()
    assert said(looks(pkg)[TAEO]) == TAEO_ARMED  # C-06's LOOK line words
    block, _ = P.storyboard_block(pkg, SCRIPT)
    taeo = next(p for s in block["scenes"] for p in s["people"] if p["ids"] == [TAEO])
    assert taeo["look"] == TAEO_ARMED and "marks" not in taeo["look"]  # 05's look
    sheet, _ = S.look_of(pkg, TAEO)
    assert sheet == {"text": f"{TAEO_ARMED}."}  # C-12's sheet text keeps what is carried (design R-3)


# --- the carrying words and clauses --------------------------------------------------------------------------------------


def test_the_carrying_words_are_one_list_shared_with_the_page():
    shared = json.loads((APP / "core" / "rc4_carry_words.json").read_text(encoding="utf-8"))
    assert list(L.CARRY_WORDS) == shared["en"]
    assert set(shared) == {"_comment", "en", "ko"} and shared["ko"]
    assert L.CARRY_WORDS == ("carries", "carrying", "holds", "holding", "wields", "wielding", "grips", "gripping",
                             "clutches", "clutching")


@pytest.mark.parametrize(("text", "clauses"), [
    ("black cloak; carries a silver sword", ["carries a silver sword"]),
    ("black cloak, carrying a lantern, boots", ["carrying a lantern"]),
    ("black cloak; and holds a map", ["and holds a map"]),
    ("Carries a staff", ["Carries a staff"]),
    ("black cloak;carries a sword;wields an axe", ["carries a sword", "wields an axe"]),
    ("black cloak", []),
    ("a cloak with a carrying strap", []),  # the word is not where a clause starts
    ("shareholds a coat", []),  # a whole word only
    ("", []),
])
def test_a_carrying_clause_starts_a_piece_of_the_text_with_a_carrying_word(text, clauses):
    assert L.carried(text) == clauses


@pytest.mark.parametrize(("clause", "prop_id", "names"), [
    ("carries a silver sword", SWORD, True),
    ("carries two Swords", SWORD, True),
    ("carries a pair of boxes", "I_BOX", True),
    ("carries a silver sword", NECKLACE, False),  # "silver" is not the head word
    ("carries a swordfish", SWORD, False),
    ("carries an ax", "I_AX", False),  # a word under three letters never matches
    ("carries a sword", "SWORD", True),  # an ID of one word
    ("carries a sword", None, False),
])
def test_a_clause_names_a_prop_by_the_last_word_of_its_id(clause, prop_id, names):
    assert L.names(clause, prop_id) is names


def test_an_accessory_that_is_carried_is_said_as_its_own_clause():
    look = {"parts": {"outfit": "black cloak", "accessories": "a silver ring, carries a silver sword"}, "faceHidden": False}
    assert L.body(look) == "wearing black cloak; accessories a silver ring; carries a silver sword"
    only = {"parts": {"outfit": "black cloak", "accessories": "carries a silver sword"}, "faceHidden": False}
    assert L.body(only) == "wearing black cloak; carries a silver sword"
    assert L.body(only, costume=False) == ""  # carried things go with the costume, as today


def test_a_look_without_a_carrying_clause_is_said_as_today():
    look = {"parts": {"outfit": "school uniform", "accessories": "a silver ring, a hairpin"}, "faceHidden": False}
    assert L.body(look) == "wearing school uniform; accessories a silver ring, a hairpin"


# --- the per-shot rule (PV-12's S02) -------------------------------------------------------------------------------------


def test_pv12_s02_sh08_the_sword_is_dokyeom_s_and_no_longer_taeo_s():
    graph, found = s02(), looks()
    staged = L.follow_staging(found, start(graph, "S02_SH08"))
    assert said(staged[TAEO]) == TAEO_UNARMED
    assert said(staged[DOGYEOM]) == DOGYEOM_ARMED
    assert said(staged[HAYUN]) == said(found[HAYUN])  # her necklace is no clause of her look: nothing changes
    assert said(found[TAEO]) == TAEO_ARMED  # the looks given are not changed


@pytest.mark.parametrize("shot_id", ["S02_SH01", "S02_SH02", "S02_SH03", "S02_SH04"])
def test_pv12_s02_before_the_hand_over_taeo_keeps_the_sword(shot_id):
    """SH04's first frame is before the put-down: the keyframe draws 태오 still holding it."""
    staged = L.follow_staging(looks(), start(s02(), shot_id))
    assert said(staged[TAEO]) == TAEO_ARMED and said(staged[DOGYEOM]) == DOGYEOM_PLAIN


def test_a_put_down_nobody_picks_up_leaves_it_out_of_every_look():
    graph = s02(sh04=[ev("put_down", TAEO, target=SWORD, to="clearing")])
    staged = L.follow_staging(looks(), start(graph, "S02_SH08"))
    assert said(staged[TAEO]) == TAEO_UNARMED and said(staged[DOGYEOM]) == DOGYEOM_PLAIN


def test_a_thing_staging_does_not_track_is_never_changed():
    people = copy.deepcopy(PEOPLE)
    people[TAEO][2]["outfit"] = "black cloak; carries a lantern"
    found = looks(package(people))
    staged = L.follow_staging(found, start(s02(), "S02_SH08"))
    assert staged[TAEO] == found[TAEO] and staged[DOGYEOM] == found[DOGYEOM]


def test_a_clause_that_names_two_props_is_left_out_when_one_moved_and_given_to_nobody():
    people = copy.deepcopy(PEOPLE)
    people[TAEO][2]["outfit"] = "black cloak; carries a silver sword and a necklace"
    staged = L.follow_staging(looks(package(people)), start(s02(), "S02_SH02"))  # the necklace is 하윤's
    assert said(staged[TAEO]) == TAEO_UNARMED and said(staged[HAYUN]) == said(looks()[HAYUN])


def test_a_holder_whose_look_already_names_it_is_not_given_it_twice():
    people = copy.deepcopy(PEOPLE)
    people[DOGYEOM][4].append("holding a sword")
    found = looks(package(people))
    staged = L.follow_staging(found, start(s02(), "S02_SH08"))
    assert staged[DOGYEOM] == found[DOGYEOM]
    assert said(staged[DOGYEOM]) == "male; age 18; build tall; wearing hiking jacket; holding a sword"


def test_a_carried_accessory_follows_staging_as_the_outfit_s_clause_does():
    people = copy.deepcopy(PEOPLE)
    people[TAEO][2]["outfit"] = "black cloak"
    people[TAEO][4].extend(["a silver ring", "carries a silver sword"])
    found = looks(package(people))
    assert said(found[TAEO]) == ("male; age about 30; hair black; a long scar on the left cheek; wearing black cloak; "
                                 "accessories a silver ring; carries a silver sword")
    staged = L.follow_staging(found, start(s02(), "S02_SH08"))
    assert said(staged[TAEO]) == ("male; age about 30; hair black; a long scar on the left cheek; wearing black cloak; "
                                  "accessories a silver ring")
    assert said(staged[DOGYEOM]) == DOGYEOM_ARMED


def test_every_given_state_must_hold_it_for_the_clause_to_stay():
    graph = s02()
    found = looks()
    both = L.follow_staging(found, start(graph, "S02_SH04"), start(graph, "S02_SH05"))  # SH04's start and its end
    assert said(both[TAEO]) == TAEO_UNARMED
    assert said(both[DOGYEOM]) == DOGYEOM_PLAIN  # 도겸 holds it at the end only: not throughout


def test_no_state_or_no_look_changes_nothing():
    found = looks()
    assert L.follow_staging(found) == found
    assert L.follow_staging({}, start(s02(), "S02_SH08")) == {}
    lonely = {TAEO: found[TAEO], "C_NOBODY": found[HAYUN]}  # an ID the state does not know
    staged = L.follow_staging(lonely, start(s02(), "S02_SH08"))
    assert staged["C_NOBODY"] == found[HAYUN] and said(staged[TAEO]) == TAEO_UNARMED


# --- C-06: the keyframe and clip LOOK lines (v1 and v2) ----------------------------------------------------------------


def test_the_keyframe_look_of_s02_sh08_gives_taeo_no_sword():
    block = sg.look_for_shot(doc(s02()), "S02_SH08", approved=looks())
    assert f"Taeo: {TAEO_UNARMED}." in block.splitlines() and "sword" not in block
    assert L.sent_ids(block, looks()) == [HAYUN, TAEO]


def test_the_keyframe_look_of_s02_sh02_keeps_the_sword():
    block = sg.look_for_shot(doc(s02()), "S02_SH02", approved=looks())
    assert block.splitlines()[1:] == [f"Taeo: {TAEO_ARMED}."]
    assert L.sent_ids(block, looks()) == [TAEO]


def test_the_new_holder_in_frame_is_given_the_sword_and_counted_as_sent():
    block = sg.look_for_shot(doc(s02(sh08_frame=(DOGYEOM, TAEO))), "S02_SH08", approved=looks(), only_approved=True)
    assert block.splitlines()[1:] == [f"Dogyeom: {DOGYEOM_ARMED}.", f"Taeo: {TAEO_UNARMED}."]
    assert L.sent_ids(block, looks()) == [DOGYEOM, TAEO]


def test_v2_gives_the_staged_lines_as_v1(registered):
    for graph in (s02(), s02(sh08_frame=(DOGYEOM, TAEO)), s02(sh04=[ev("put_down", TAEO, target=SWORD, to="clearing")])):
        v1doc, v2doc = doc(graph), doc(stamped(graph))
        for x in graph["scene"]["shots"]:
            for first_frame in (False, True):
                for only in (False, True):
                    a = sg.look_for_shot(v2doc, x["shot_id"], first_frame=first_frame, approved=looks(),
                                         only_approved=only)
                    assert a == sg.look_for_shot(v1doc, x["shot_id"], first_frame=first_frame, approved=looks(),
                                                 only_approved=only), (x["shot_id"], first_frame, only)
    assert f"Taeo: {TAEO_UNARMED}." in sg.look_for_shot(doc(stamped(s02())), "S02_SH08", approved=looks())


def test_without_approved_looks_the_look_block_is_today_s():
    """C-06 off: no approved look reaches the block, and the per-shot rule has nothing to read."""
    for x in s02()["scene"]["shots"]:
        assert sg.look_for_shot(doc(s02()), x["shot_id"]) == sg.look_for_shot(doc(s02()), x["shot_id"], approved={})


def test_sent_ids_counts_a_line_with_its_carried_words_left_out_or_one_added():
    found = looks()
    assert L.sent_ids(f"LOOK:\nTaeo: {TAEO_UNARMED}.", found) == [TAEO]
    assert L.sent_ids(f"LOOK:\nDogyeom: {DOGYEOM_ARMED}.", found) == [DOGYEOM]
    assert L.sent_ids(f"LOOK:\nTaeo: {TAEO_ARMED}.", found) == [TAEO]
    assert L.sent_ids("LOOK:\nTaeo: male; age about 30.", found) == []
    assert L.sent_ids(None, found) == [] and L.sent_ids("", found) == []


# --- 05: the scene's look leaves out what staging moves ------------------------------------------------------------------


def test_the_storyboard_s_s02_look_leaves_the_moving_sword_out_and_notes_it():
    staged = sg.scene_states(doc(s02()))
    block, part = P.storyboard_block(package(), SCRIPT, (), staged)
    people = {p["ids"][0]: p["look"] for s in block["scenes"] if s["scene_id"] == S02 for p in s["people"]}
    assert people[TAEO] == TAEO_UNARMED
    assert people[DOGYEOM] == DOGYEOM_PLAIN  # nobody gains a carried thing at the scene level
    assert {"scene": S02, "id": TAEO, "reason": P.CARRIED_MOVES} in part["notes"]
    assert [n for n in part["notes"] if n["reason"] == P.CARRIED_MOVES] == [
        {"scene": S02, "id": TAEO, "reason": P.CARRIED_MOVES}]


def test_the_storyboard_keeps_a_carried_thing_its_holder_keeps_all_scene():
    graph = s02(sh04=[ev("move", DOGYEOM, to="clearing")])  # nobody touches the sword
    block, part = P.storyboard_block(package(), SCRIPT, (), sg.scene_states(doc(graph)))
    taeo = next(p for s in block["scenes"] for p in s["people"] if p["ids"] == [TAEO])
    assert taeo["look"] == TAEO_ARMED and part["notes"] == []


def test_without_staging_the_storyboard_block_is_as_before_for_the_same_package():
    pkg = package()
    assert P.storyboard_block(pkg, SCRIPT) == P.storyboard_block(pkg, SCRIPT, (), None)
    assert P.storyboard_block(pkg, SCRIPT) == P.storyboard_block(pkg, SCRIPT, (), {})
    assert P.storyboard_block(pkg, SCRIPT) == P.storyboard_block(pkg, SCRIPT, (), {S01: []})


def test_scene_states_reads_only_current_graphs_that_can_be_walked(registered, monkeypatch):
    graph = s02()
    states = sg.scene_states(doc(graph))
    assert list(states) == [S02] and states[S02] == sg.walk(graph)[0] and len(states[S02]) == 9
    assert sg.scene_states(doc(graph, current=False)) == {}
    assert sg.scene_states(None) == {} and sg.scene_states({}) == {}
    broken = doc(graph)
    broken["sceneGraphs"][S02]["error"] = "staging failed"
    assert sg.scene_states(broken) == {}
    assert sg.scene_states(doc(stamped(graph)))[S02][8]["props"][SWORD]["holder"] == DOGYEOM
    monkeypatch.setattr(sg, "_V2_READERS", {})  # a stamped graph with no reader: left out, never raised
    assert sg.scene_states(doc(stamped(graph))) == {}


def test_the_storyboard_handler_passes_the_scene_states_to_the_block():
    path = APP / "workers" / "handlers" / "rc3_storyboard_generation.py"
    fn = next(n for n in ast.parse(path.read_text(encoding="utf-8")).body
              if isinstance(n, ast.AsyncFunctionDef) and n.name == "_step3_looks")
    calls = {node.func.attr: node for node in ast.walk(fn)
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
    assert "scene_states" in calls and "storyboard_block" in calls
    assert calls["scene_states"].lineno < calls["storyboard_block"].lineno
    assert calls["read"].lineno < calls["scene_states"].lineno  # Phase B review L-7: rc4_identity_records.read
    reads = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "read"]
    assert [ast.unparse(r.func) for r in reads] == ["rc4_identity_records.read"]  # the one "read" is the identity read
    assert len(calls["storyboard_block"].args) == 4


# --- D-04: the record questions ask what the LOOK line says ---------------------------------------------------------------


def _outfit_questions(items, who):
    return [i for i in items or [] if i.get("kind") == Q.OUTFIT and i.get("about") == who]


def test_the_keyframe_outfit_question_of_s02_sh08_asks_for_no_sword():
    items = vq.keyframe_checklist(doc(s02()), "S02_SH08", sheet_look=True, record_looks=looks())
    (question,) = _outfit_questions(items, TAEO)
    assert question["question"] == "Is Taeo wearing this: black cloak?"
    items = vq.keyframe_checklist(doc(s02()), "S02_SH02", sheet_look=True, record_looks=looks())
    (question,) = _outfit_questions(items, TAEO)
    assert question["question"] == "Is Taeo wearing this: black cloak; carries a silver sword?"


def test_the_clip_outfit_question_asks_for_the_sword_only_where_it_is_held_throughout():
    items = vq.clip_checklist(doc(s02()), "S02_SH04", None, sheet_look=True, record_looks=looks())
    (question,) = _outfit_questions(items, TAEO)
    assert question["question"] == "Does Taeo wear this throughout the clip: black cloak?"
    items = vq.clip_checklist(doc(s02()), "S02_SH03", None, sheet_look=True, record_looks=looks())
    (question,) = _outfit_questions(items, TAEO)
    assert question["question"] == "Does Taeo wear this throughout the clip: black cloak; carries a silver sword?"


def test_v2_checklists_ask_as_v1(registered):
    graph = s02()
    v1doc, v2doc = doc(graph), doc(stamped(graph))
    for shot_id in ("S02_SH02", "S02_SH04", "S02_SH08"):
        a = vq.keyframe_checklist(v2doc, shot_id, sheet_look=True, record_looks=looks())
        b = vq.keyframe_checklist(v1doc, shot_id, sheet_look=True, record_looks=looks())
        assert _outfit_questions(a, TAEO) == _outfit_questions(b, TAEO), shot_id
        a = vq.clip_checklist(v2doc, shot_id, None, sheet_look=True, record_looks=looks())
        b = vq.clip_checklist(v1doc, shot_id, None, sheet_look=True, record_looks=looks())
        assert _outfit_questions(a, TAEO) == _outfit_questions(b, TAEO), shot_id
    a = vq.keyframe_checklist(v2doc, "S02_SH08", sheet_look=True, record_looks=looks())
    assert _outfit_questions(a, TAEO)[0]["question"] == "Is Taeo wearing this: black cloak?"



def test_a_given_clause_goes_with_the_costume():
    staged = L.follow_staging(looks(), start(s02(), "S02_SH08"))
    assert staged[DOGYEOM]["parts"][L.HELD] == "carries a silver sword"
    assert said(staged[DOGYEOM], costume=False) == "male; age 18; build tall"
    assert L.line("Dogyeom", staged[DOGYEOM], costume=False) == "Dogyeom: male; age 18; build tall."


def test_without_give_nobody_is_given_it():
    staged = L.follow_staging(looks(), start(s02(), "S02_SH08"), give=False)
    assert said(staged[TAEO]) == TAEO_UNARMED and said(staged[DOGYEOM]) == DOGYEOM_PLAIN


def test_a_scene_that_changes_the_outfit_says_no_costume_and_notes_no_carried_move(monkeypatch):
    monkeypatch.setattr(P, "changes_in_scene", lambda package, script_id, scene_id: ["st_other"]
                        if script_id == TAEO else [])
    block, part = P.storyboard_block(package(), SCRIPT, (), sg.scene_states(doc(s02())))
    taeo = next(p for s in block["scenes"] for p in s["people"] if p["ids"] == [TAEO])
    assert taeo["look"] == "male; age about 30; hair black; a long scar on the left cheek"
    assert [n["reason"] for n in part["notes"] if n["id"] == TAEO] == [P.CHANGES_IN_SCENE]


def test_without_carrying_words_the_staged_scene_changes_nothing():
    people = copy.deepcopy(PEOPLE)
    people[TAEO][2]["outfit"] = "black cloak"
    pkg = package(people)
    assert P.storyboard_block(pkg, SCRIPT, (), sg.scene_states(doc(s02()))) == P.storyboard_block(pkg, SCRIPT)
    assert L.follow_staging(looks(pkg), start(s02(), "S02_SH08")) == looks(pkg)


def test_the_handler_sends_the_looks_without_staging_when_the_graphs_cannot_be_read():
    path = APP / "workers" / "handlers" / "rc3_storyboard_generation.py"
    fn = next(n for n in ast.parse(path.read_text(encoding="utf-8")).body
              if isinstance(n, ast.AsyncFunctionDef) and n.name == "_step3_looks")
    guarded = [t for t in ast.walk(fn) if isinstance(t, ast.Try)
               and any(isinstance(c, ast.Call) and getattr(c.func, "attr", None) == "scene_states"
                       for s in t.body for c in ast.walk(s))]
    assert len(guarded) == 1
    (handler,) = guarded[0].handlers
    assigned = [n for n in handler.body if isinstance(n, ast.Assign)]
    assert [ast.unparse(n) for n in assigned] == ["staged = {}"]


# --- review of round 1's survivors (02-mutants.md): the edges the first tests did not pin -------------------------------


@pytest.mark.parametrize(("text", "clauses", "left"), [
    ("black cloak, carrying a lantern, boots", ["carrying a lantern"], "black cloak, boots"),
    ("carries a sword; black cloak; boots", ["carries a sword"], "black cloak; boots"),
    ("black cloak;carries a sword ;  boots", ["carries a sword"], "black cloak ;  boots"),
    ("black cloak; carries a sword, holds a map", ["carries a sword", "holds a map"], "black cloak"),
    ("black cloak; carries a sword, holds a map", ["holds a map"], "black cloak; carries a sword"),
    ("carries a sword", ["carries a sword"], ""),
    ("black cloak; carries a sword", [], "black cloak; carries a sword"),
    ("black cloak; carries a sword", ["black cloak"], "black cloak; carries a sword"),  # only carrying clauses go
])
def test_without_leaves_out_exactly_the_clauses_with_their_separator(text, clauses, left):
    assert L.without(text, clauses) == left


def test_a_field_left_with_nothing_is_removed_so_a_gender_alone_is_no_look():
    people = copy.deepcopy(PEOPLE)
    people[TAEO] = ("chr_taeo", "st_taeo", {"gender": "male", "outfit": "carries a silver sword"}, [], [])
    found = looks(package(people))
    staged = L.follow_staging(found, start(s02(), "S02_SH08"))
    assert "outfit" not in staged[TAEO]["parts"] and said(staged[TAEO]) == "male"
    block, part = P.storyboard_block(package(people), SCRIPT, (), sg.scene_states(doc(s02())))
    assert TAEO not in [i for s in block["scenes"] for p in s["people"] for i in p["ids"]]
    assert {"scene": S02, "id": TAEO, "reason": P.NO_FACTS} in part["leftOut"]


def test_an_id_the_state_does_not_know_keeps_its_carried_words():
    found = looks()
    stranger = {"C_STRANGER": found[TAEO]}
    assert L.follow_staging(stranger, start(s02(), "S02_SH08")) == stranger


def test_two_clauses_for_one_prop_give_the_holder_one_and_two_props_are_joined():
    people = copy.deepcopy(PEOPLE)
    people[HAYUN][2]["outfit"] = "school uniform; holding a sword"  # she claims it too, and never holds it
    staged = L.follow_staging(looks(package(people)), start(s02(), "S02_SH08"))
    assert staged[DOGYEOM]["parts"][L.HELD] == "holding a sword"  # the first by ID (하윤's), once
    graph = s02()
    graph["scene"]["entry"]["props"].append(prop("I_LANTERN", "a lantern", TAEO))
    graph["scene"]["entry"]["characters"][2]["holding"].append("I_LANTERN")
    graph["scene"]["shots"][3]["events"] += [ev("put_down", TAEO, target="I_LANTERN"),
                                             ev("pick_up", DOGYEOM, target="I_LANTERN", carry="hand")]
    people = copy.deepcopy(PEOPLE)
    people[TAEO][2]["outfit"] = "black cloak; carries a silver sword; holds a lantern"
    staged = L.follow_staging(looks(package(people)), start(graph, "S02_SH08"))
    assert staged[DOGYEOM]["parts"][L.HELD] == "carries a silver sword; holds a lantern"
    assert said(staged[DOGYEOM]) == "male; age 18; build tall; wearing hiking jacket; carries a silver sword; holds a lantern"


def test_sent_ids_counts_a_line_left_whole_with_a_carried_clause_in_the_middle_and_one_left_partly():
    people = copy.deepcopy(PEOPLE)
    people[TAEO][2]["outfit"] = "black cloak, carrying a lantern, boots; carries a silver sword"
    found = looks(package(people))
    head = "male; age about 30; hair black; a long scar on the left cheek; wearing black cloak"
    assert L.sent_ids(f"LOOK:\nTaeo: {head}, carrying a lantern, boots; carries a silver sword.", found) == [TAEO]
    assert L.sent_ids(f"LOOK:\nTaeo: {head}, carrying a lantern, boots.", found) == [TAEO]  # only the sword left out
    assert L.sent_ids(f"LOOK:\nTaeo: {head}, boots; carries a silver sword.", found) == [TAEO]  # only the lantern
    assert L.sent_ids(f"LOOK:\nTaeo: {head}, boots.", found) == [TAEO]


def test_sent_ids_counts_only_carrying_clauses_after_the_words():
    found = looks()
    assert L.sent_ids(f"LOOK:\nDogyeom: {DOGYEOM_PLAIN}; wearing a coat.", found) == []
    assert L.sent_ids(f"LOOK:\nDogyeom: {DOGYEOM_PLAIN}; carries a sword; wearing a coat.", found) == []
    assert L.sent_ids(f"LOOK:\nDogyeom: {DOGYEOM_PLAIN}; carries a sword; holds a map.", found) == [DOGYEOM]
    assert L.sent_ids(f"LOOK:\nDogyeom: {DOGYEOM_PLAIN}; carries a sword\nnext.", found) == []  # one line only
    assert L.sent_ids(f": {DOGYEOM_PLAIN}; carries a sword.", found) == [DOGYEOM]  # at the block's very start


def test_sent_ids_tries_at_most_four_carrying_clauses_of_a_look():
    people = copy.deepcopy(PEOPLE)
    people[DOGYEOM][2]["outfit"] = "jacket; holds a; holds b; holds c; holds d; holds e"
    found = looks(package(people))
    base = "male; age 18; build tall; wearing jacket"
    assert L.sent_ids(f"LOOK:\nX: {base}; holds e.", found) == [DOGYEOM]  # the first four left out
    assert L.sent_ids(f"LOOK:\nX: {base}; holds a; holds b; holds c; holds d.", found) == []  # the fifth is never tried


# --- review of round 2's survivors (02-mutants.md) ------------------------------------------------------------------------


def test_the_planning_note_word_is_fixed():
    """The record stores it: a contract word, as the other reasons."""
    assert P.CARRIED_MOVES == "CARRIED_MOVES"


def test_at_the_scene_level_nobody_is_given_a_carried_thing_even_one_held_all_scene():
    graph = s02(sh04=[ev("move", DOGYEOM, to="clearing")])
    graph["scene"]["entry"]["props"][1]["holder"] = DOGYEOM  # 도겸 holds the sword from the start to the end
    graph["scene"]["entry"]["characters"][1]["holding"] = [SWORD]
    graph["scene"]["entry"]["characters"][2]["holding"] = []
    block, part = P.storyboard_block(package(), SCRIPT, (), sg.scene_states(doc(graph)))
    people = {p["ids"][0]: p["look"] for s in block["scenes"] if s["scene_id"] == S02 for p in s["people"]}
    assert people[TAEO] == TAEO_UNARMED and people[DOGYEOM] == DOGYEOM_PLAIN
    assert L.follow_staging(looks(), *sg.scene_states(doc(graph))[S02])[DOGYEOM]["parts"][L.HELD] == \
        "carries a silver sword"  # what giving would have done


# --- review of PV12-F1 (F1R-1, F1R-3, F1R-4) -----------------------------------------------------------------------------

from app.core import rc4_approved_look as _L  # noqa: E402


def _state(holding, props):
    return {"characters": {who: {"holding": list(held)} for who, held in holding.items()}, "props": {p: {} for p in props}}


def test_f1r1_two_swords_of_one_kind_each_stay_with_the_person_who_holds_it():
    looks = {"A": {"parts": {"outfit": "black cloak; carries a silver sword"}},
             "B": {"parts": {"outfit": "brown tunic; carries a wooden sword"}}}
    props = ("I_SILVER_SWORD", "I_WOODEN_SWORD")
    out = _L.follow_staging(looks, _state({"A": ["I_SILVER_SWORD"], "B": ["I_WOODEN_SWORD"]}, props))
    assert out["A"]["parts"]["outfit"] == "black cloak; carries a silver sword"
    assert out["B"]["parts"]["outfit"] == "brown tunic; carries a wooden sword"


def test_f1r1_a_clause_that_cannot_be_told_apart_is_kept_as_written():
    looks = {"A": {"parts": {"outfit": "black cloak; carries a sword"}}}
    out = _L.follow_staging(looks, _state({"A": []}, ("I_SILVER_SWORD", "I_WOODEN_SWORD")))
    assert out["A"]["parts"]["outfit"] == "black cloak; carries a sword"


def test_f1r3_a_prop_word_inside_a_hyphenated_word_names_nothing():
    assert not _L.names("carries a sword-belt and scabbard", "I_SILVER_SWORD")
    assert _L.names("carries a silver sword", "I_SILVER_SWORD")
    looks = {"A": {"parts": {"outfit": "cloak; carries a sword-belt"}}, "B": {"parts": {"outfit": "tunic"}}}
    out = _L.follow_staging(looks, _state({"A": [], "B": ["I_SILVER_SWORD"]}, ("I_SILVER_SWORD",)))
    assert out["A"]["parts"]["outfit"] == "cloak; carries a sword-belt" and _L.HELD not in out["B"]["parts"]


def test_f1r4_a_clause_given_to_someone_else_loses_its_joining_and():
    looks = {"A": {"parts": {"outfit": "cloak, and holds a lantern"}}, "B": {"parts": {"outfit": "tunic"}}}
    out = _L.follow_staging(looks, _state({"A": [], "B": ["I_OLD_LANTERN"]}, ("I_OLD_LANTERN",)))
    assert out["A"]["parts"]["outfit"] == "cloak"
    assert out["B"]["parts"][_L.HELD] == "holds a lantern"
