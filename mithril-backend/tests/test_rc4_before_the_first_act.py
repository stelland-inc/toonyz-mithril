"""Spatial ownership, stage 5: what the first picture is not to show yet, or not to copy from the room's picture (paid test 5D-2,
2026-12-28: she read the contract instead of holding the drawer; a fallen rack and a second wheel came from the picture of the room).
Only with ``rc4_picture_from_approved_enabled``. Invented things and places. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_frame_prompt as fp
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2
from app.core import rc3_world_model as wm
from app.core import rc4_clip_story as cs
from tests.test_rc4_approved_picture import S, approved_doc, draw
from tests.test_rc4_shot_agreement import JUN, MINA
from tests.test_rc4_things_in_hand import HELD, _plan, _record

SAME = "the same one the room's picture shows"
LETTER = "sealed letter about the sale of the farm"


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    rc3_state_v2.register_readers()


def with_letter(*, held_by=None, inside=None, opening="Mina rests a hand on the closed drawer.", events=None, reacts=None, name=LETTER, other=None,
                says="Pull the letter out and let your eyes widen.", korean=None):
    """A Direction whose shot has Mina take a letter; ``app.core.rc3_scene_graph.walk`` is stood in for by the state it gives."""
    act = {"actor": MINA, "verb": "pick_up", "target": "letter", "to": None}
    shot = {"shot_id": S, "events": [act] if events is None else events, "performances": [{"entity_id": MINA, "gaze": "letter", "reacts_to": reacts}]}
    doc = {"direction": {"shots": [{"shot_id": S, "entry_state": opening, "composition": "x", "acting": [{"actor_ref": MINA, "instruction": says}]}]},
           "assets": [{"asset_id": "ITEM:letter", "description": korean}] if korean else []}
    return doc, {"scene": {"shots": [shot]}}, {"props": {"letter": {"holder": held_by, "carry": "hand" if held_by else None, "contained_in": inside, "description": name},
                                                                  **({"other": {"holder": MINA, "carry": "hand", "description": other}} if other else {})}}


@pytest.fixture
def taken(monkeypatch):
    def ask(holding=None, said=None, **how):
        doc, graph, state = with_letter(**how)
        monkeypatch.setattr(sg, "_current_graph_with", lambda *_a: graph)
        monkeypatch.setattr(sg, "walk", lambda _g: ([state], []))
        return cs.taken_later(doc, S, {"people": {MINA: {}}, "holding": holding or {}}, said)
    return ask


# --- what is taken only during the shot -------------------------------------------------------------------------------------


@pytest.mark.parametrize("how,eyes", [
    ({"inside": "desk"}, [MINA]),            # in the drawer: nobody can look at it
    ({"held_by": "C_AWAY"}, [MINA]),         # with somebody who is not in the picture
    ({}, []),                                # it lies there: she may well look at it before she takes it
    ({"reacts": f"{S}#0"}, [MINA])])         # her look answers its being taken
def test_a_thing_taken_during_the_shot_is_in_no_hand_yet(taken, how, eyes):
    assert taken(**how) == [{"id": "letter", "name": LETTER, "names": [LETTER], "who": [MINA], "eyes": eyes}]


@pytest.mark.parametrize("how", [
    {"held_by": MINA},                                                                   # in her hand already
    {"opening": "Mina holds the letter over the open drawer."},                          # the approved words have it there
    {"name": "framed photograph of her late father", "opening": "Mina stands with the photograph before her."},
    {"name": "wooden box of old letters", "opening": "Mina rests her hand on the wooden box."},
    {"name": "folded paper contract", "opening": "Mina holds the papers out toward Jun."},  # by another word
    {"name": "red umbrella (its handle is broken)", "opening": "An umbrella leans by the door."},
    {"name": "An old brass compass. Its lid is engraved", "opening": "Mina looks at the compass."},
    {"events": [{"actor": MINA, "verb": "pick_up", "target": "letter", "timing": "under_way"},
                {"actor": MINA, "verb": "hand_over", "target": "letter", "to": JUN}]},                 # her hand is on it, whatever comes after
    {"other": "letter in a torn envelope"},                                              # another one is in her hand
    {"holding": {MINA: [{"id": "letter", "how": "right palm resting on"}]}},               # she touches it
    {"opening": "미나가 바닥에 놓인 일기장 앞에 있다.", "korean": "가죽 표지에 금박이 있는 오래된 일기장이다."},   # a sentence is no name
    {"opening": "미나가 책을 펴 들고 있다.", "korean": "낡은 책"},                               # one syllable cannot be asked for
    {"events": []},
    {"events": [{"actor": MINA, "verb": "put_down", "target": "letter"}]},
    {"events": [{"actor": MINA, "verb": "pick_up", "target": "letter", "at_cut": True}]},          # done when the picture opens
    {"events": [{"actor": MINA, "verb": "pick_up", "target": "letter", "timing": "under_way"}]},   # her hand is on it
    {"opening": "미나가 닫힌 서랍에 손을 얹고 있다."}])                                       # nothing Korean to ask the sentence for
def test_what_is_there_or_cannot_be_asked_is_left_alone(taken, how):
    assert taken(**{"inside": "desk", **how} if "held_by" not in how else how) == []


def test_a_korean_story_asks_by_its_own_name(taken):
    assert taken(inside="desk", opening="미나가 닫힌 서랍에 손을 얹고 있다.", korean="봉인된 편지")
    assert not taken(inside="desk", opening="미나가 편지를 쥐고 있다.", korean="봉인된 편지")
    told = {"korean": "가죽 표지에 금박이 있는 오래된 일기장이다.", "said": {"letter": "일기장"}}
    assert taken(inside="desk", opening="미나가 닫힌 서랍에 손을 얹고 있다.", **told) and not taken(inside="desk", opening="미나가 일기장 앞에 있다.", **told)


@pytest.mark.parametrize("name,text,named", [
    ("pill bottle inside the top drawer of the desk", "her hand on the desk drawer", False), ("pill bottle inside the top drawer of the desk", "a bottle stands there", True),
    ("wet towel draped on the bench", "she stands by the bench", False), ("wet towel draped on the bench", "a towel over her arm", True),
    ("key ring", "a ring in her palm", True), ("cup of tea", "her steaming cup", True), ("pen, with a cap", "her cap is wet", False),
    ("black in-ear headphones", "headphones round her neck", True), ("wedding ring", "smile at the wedding guests", False),
    ("letter lying on the table", "pull the letter close", True), ("letter torn in two", "the letter", True), ("ring on a chain", "a ring", True),
    ("large painting on the wall", "a painting", True), ("tea set on the tray", "the set", True), ("garden shed by the fence", "a shed", True),
    ("sunflower seed in a cup", "one seed", True), ("pencil drawing by a child", "a drawing", True), ("warm clothing for the trip", "clothing", True), ("서랍 안의 약병", "약병을 쥔다", True)])
def test_a_thing_goes_by_its_own_noun(name, text, named):
    assert cs._says(text, cs._own_nouns([name])) is named


@pytest.mark.parametrize("one,other,same", [
    ("umbrella by the door", "umbrella by the door", True), ("wet towels", "wet towel", True), ("coat", "coat on the hook", True),
    ("red umbrella", "umbrella (red)", True), ("blue tank", "heavy Blue Tank", True), ("single bed", "toy doll bed", False),
    ("boxing ring", "wedding ring", False), ("boxing ring", "photo of the boxing ring", False), ("bench", "wet towel draped on the bench", False),
    ("", "", False), ("glass", "glass of water", True), ("우산", "빨간 우산", True),
    ("scissors", "pair of scissors", True), ("keys", "bunch of keys", True), ("large painting on the wall", "painting", True),
    ("oil painting", "oil painting in a gilt frame", True), ("chess set on the table", "chess set", True), ("wine glasses", "wine glass", True),
    ("reading glasses", "pair of glasses", True), ("papers", "stack of papers", True), ("wooden boxes", "wooden box", True), ("phone", "smartphone", True),
    ("jacket", "jacket thrown over the chair", True), ("towel", "towel neatly folded on the chair", True), ("knives", "kitchen knife", True),
    ("pair of boots", "pair of scissors", False), ("old letters", "wooden box of old letters", True), ("lamp", "lamb", False)])
def test_two_names_for_one_thing(one, other, same):
    assert cs.same_thing(one, other) is same is cs.same_thing(other, one)


def test_only_their_look_at_it_goes_and_their_feeling_stays():
    block = f"PERFORMANCE (keep exactly):\nMina: attentive; looking at {LETTER}. Over the shot: she reads it.\nJun: calm; looking at {LETTER}."
    out = cs.eyes_free(block, [{"id": "letter", "name": LETTER, "who": [MINA], "eyes": [MINA]}], {MINA: "Mina", JUN: "Jun"})
    assert out.splitlines()[1:] == ["Mina: attentive. Over the shot: she reads it.", f"Jun: calm; looking at {LETTER}."]
    facing = block.replace(f"Mina: attentive; looking at {LETTER}", "Mina: attentive; looking at the desk")
    assert cs.eyes_free(facing, [{"id": "letter", "name": LETTER, "who": [MINA], "eyes": [MINA]}], {MINA: "Mina"}) == facing


@pytest.mark.parametrize("said,left", [
    ("Pull the contract out, then let your face go blank.", None),
    ("Yank the drawer open, lift the contract with both hands and let your eyes widen.", None),   # what is left says nothing of a face
    ("Press your lips white, eyes on the drawer, dreading the contract inside.", "Press your lips white, eyes on the drawer"),
    ("Let your eyes widen.", "Let your eyes widen.")])
def test_the_acting_stops_where_it_comes_to_the_thing(said, left):
    thing = [{"id": "c", "names": ["folded paper contract for the sale of the gym"], "who": [MINA], "eyes": []}]
    assert cs.acted_before({MINA: said, JUN: "Watch the contract with narrow eyes."}, thing) == {
        **({MINA: left} if left else {}), JUN: "Watch the contract with narrow eyes."}


# --- what only the room's picture shows -------------------------------------------------------------------------------------


def _room():
    box = {"box": [0.0, 0.0, 1.0, 1.0], "z": [0, 1]}
    return {"madeBy": wm.PLANNED, "rooms": [{"roomId": "r", "label": "pump room"}, {"roomId": "s", "label": "hall"}], "openings": [], "objects": [
        {"objectId": "rack", "label": "steel rack", "room": "r", wm.LEFT_OUT: True, **box}, {"objectId": "tank", "label": "blue tank", "room": "r", **box},
        {"objectId": "far", "label": "banner", "room": "s", wm.LEFT_OUT: True, **box}]}


@pytest.fixture
def away(monkeypatch):
    monkeypatch.setattr(wm, "out_of_sight", lambda record, _plan: [o for o in record["objects"] if o["objectId"] in ("rack", "tank")])


def test_what_the_rooms_picture_shows_and_this_one_does_not_is_named(away):
    assert set(fp._pictured_too(_room(), _plan(), {"r"}, set())) == {"steel rack", "blue tank"}
    assert fp._pictured_too(_room(), _plan(), set(), set()) == []  # no picture of the room is sent
    assert "banner" in fp._pictured_too(_room(), _plan(), {"s"}, set())  # of the room beyond the door as well


def test_a_namesake_that_shows_and_what_is_in_their_hands_are_never_denied(away):
    seen = {**_plan(), "view": {"items": [{"id": "other", "kind": "object", "label": "blue tank"}]}}
    assert "blue tank" not in fp._pictured_too(_room(), seen, {"r"}, set())
    assert "blue tank" not in fp._pictured_too(_room(), _plan(), {"r"}, {"tank"})


def test_what_somebody_has_with_them_is_never_denied(away):
    """The room has one of the same name out of the frame."""
    for said in ("Blue Tank", "tank on a strap"):
        assert set(fp._pictured_too(_room(), _plan(), {"r"}, set(), [said])) == {"steel rack"}
    assert "steel rack" in fp._pictured_too(_room(), _plan(), {"r"}, set(), ["wet towel draped on the steel rack"])  # she has the towel


def test_what_they_hold_is_said_to_be_the_one_of_the_rooms_picture_only_where_one_shows_it():
    shown, = fp.at_their_hands(_record(), _plan(), HELD, {"Mina"}, None, {"wheel"})
    assert SAME in shown["line"]
    assert SAME not in fp.at_their_hands(_record(), _plan(), HELD, {"Mina"})[0]["line"]
    door = _record(openings=[{"openingId": "door", "label": "front door", "rooms": ["r", "s"]}])
    line, = fp.at_their_hands(door, _plan(), [{"name": "Mina", "id": "door", "how": "leaning on"}], {"Mina"}, None, {"door"})
    assert SAME not in line["line"]
    twins = _record(objects=[{"objectId": i, "label": "red wheel", "room": "r"} for i in ("wheel", "other")])
    assert SAME not in fp.at_their_hands(twins, _plan(), HELD, {"Mina"}, None, {"wheel"})[0]["line"]


# --- the whole way, and the way it was ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_the_request_says_it_only_for_an_approved_picture(monkeypatch, on):
    thing = [{"id": "letter", "name": LETTER, "names": [LETTER], "who": [MINA], "eyes": [MINA]}]
    monkeypatch.setattr(cs, "taken_later", lambda *_a: copy.deepcopy(thing))
    state, _ = await draw(monkeypatch, approved_doc(), on=on)
    sent = state.runs.frame["sentPrompt"]
    assert (f"IN NOBODY'S HAND YET (taken in hand only after this moment): {LETTER}." in sent) is on and "do not draw it" not in sent
