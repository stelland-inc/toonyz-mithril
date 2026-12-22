"""Whole sentences through the whole builder: who is seen through a doorway, by the reviewers' labels
(``fixtures/doorway_sentences.json``). A row with ``now`` is a known limit of a reader that works by patterns: when it changes,
the row is corrected on purpose, never silently."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from app.core import rc3_state_v2
from app.core import rc4_doorway_words as words
from app.core import rc4_shot_record_v2 as v2
from tests.rc4_e1_support import graph, scene_input, shot
from tests.test_rc4_shot_record import BOTH, JUN, MINA, named, told
from tests.test_rc4_shot_record_v2_visibility import (  # noqa: F401  (readers: autouse)
    ALL,
    AS_STAGED,
    build,
    readers,
    seen,
)

TABLE = json.loads((Path(__file__).parent / "fixtures" / "doorway_sentences.json").read_text(encoding="utf-8"))
ANSWER = {v2.THROUGH: "Y", v2.NOT_THROUGH: "N", v2.NOT_ASKED: "N", v2.UNRESOLVED: "U"}


def answered(row):
    place = TABLE["places"][row["place"]]
    g = graph("S1", [named(MINA, row["mina"], "Mina"), named(JUN, row["jun"], "Jun")], [shot("SH1", [], in_frame=BOTH)],
              openings=[{"opening_id": o[0], "state": state} for o, state in zip(place["openings"], row["states"], strict=True)],
              zones=place["zones"])
    g["scene"]["geography"]["openings"] = [{"opening_id": i, "between": [a, b], "description": name} for i, a, b, name in place["openings"]]
    walked = rc3_state_v2.evaluate_episode([scene_input(g, "S1", release="all", with_room=False, with_beats=False)])
    told_shot = told("SH1", entry=row["entry"], composition="투샷.", camera_movement=row.get("camera", ""), assets=("BG:L_HALL",))
    doc = {"direction": {"shots": [told_shot]}, "sceneGraphs": {"S1": rc3_state_v2.scene_record(g, walked["scenes"][0])}, "assets": [],
           "sceneGraphDigest": "d1", "directionDigest": "d1",
           **({"viewpoints": {"SH1": {"stand": row["stand"]}}} if row["stand"] else {})}
    status = seen(build(doc, ALL if row.get("agree", True) else AS_STAGED))
    return "".join(ANSWER[status[who][0]] for who in (MINA, JUN))


@pytest.mark.parametrize("row", TABLE["rows"], ids=lambda r: f"{r['mina']}-{r['jun']}-{r['entry'][:40]}")
def test_a_whole_sentence_gives_its_labelled_answer(row):
    assert answered(row) == row.get("now", row["expect"]), row


def test_the_known_wrong_answers_are_few_and_the_same():
    """A wrong answer is one that is confirmed and differs from the label; a needless question is not wrong."""
    wrong = [r["entry"] for r in TABLE["rows"] for now, label in zip(r.get("now", ""), r["expect"], strict=False) if now not in (label, "U")]
    needless = Counter(now for r in TABLE["rows"] for now, label in zip(r.get("now", ""), r["expect"], strict=False) if now != label)["U"]
    assert (len(TABLE["rows"]), len(wrong), needless) == (529, 5, 37), wrong


# --- the words the reader knows, one by one -----------------------------------------------------------------------------

@pytest.mark.parametrize("name,kind", [
    ("현관문", "front"), ("대문", "front"), ("entry door", "front"), ("욕실 문", "bath"), ("화장실 문", "bath"), ("toilet door", "bath"),
    ("침실 문", "bed"), ("안방 문", "bed"), ("방문", "bed"), ("bedroom door", "bed"), ("옷장 문", "closet"), ("벽장", "closet"),
    ("붙박이장", "closet"), ("wardrobe door", "closet"), ("cabinet door", "closet"), ("베란다 문", "balcony"), ("발코니 문", "balcony"),
    ("terrace door", "balcony"), ("교실 문", "class"), ("classroom door", "class"), ("엘리베이터 문", "lift"), ("승강기 문", "lift"),
    ("elevator door", "lift"), ("옥상 문", "roof"), ("rooftop door", "roof"), ("차 문", "car"), ("car door", "car"), ("냉장고 문", "fridge"),
    ("oven door", "fridge")])
def test_every_kind_of_door_is_known_in_both_languages(name, kind):
    assert words.kinds(name) == {kind}


@pytest.mark.parametrize("text,room", [
    ("침실", "bedroom"), ("안방", "bedroom"), ("거실", "living room"), ("Living room", "living room"), ("부엌", "kitchen"),
    ("주방", "kitchen"), ("욕실", "bathroom"), ("화장실", "bathroom"), ("Restroom", "bathroom"), ("베란다", "balcony"), ("발코니", "balcony"),
    ("Balcony", "balcony"), ("교실", "classroom"), ("Classroom", "classroom"), ("사무실", "office"), ("Office", "office"),
    ("회의실", "meeting room"), ("Meeting room", "meeting room"), ("병실", "hospital room"), ("Hospital room", "hospital room")])
def test_every_room_is_known_in_both_languages(text, room):
    assert words.rooms(text) == {room} and words.kind_of(text) == room


@pytest.mark.parametrize("opening_id,name,window", [
    ("kitchen_window_2", "", True), ("kitchen_window_2", None, True), ("window_1", "front door", False), ("door_1", "", False)])
def test_the_id_says_what_an_opening_is_only_where_it_has_no_name(opening_id, name, window):
    assert words.is_window(opening_id, name) is window


def test_an_opening_without_a_name_is_a_door_by_the_words_of_its_id():
    assert words.is_doorway("hall_door_2", None) and not words.is_doorway("hall_window_2", None)


@pytest.mark.parametrize("entry,doors", [
    ("미나가 논문을 열어 읽는다.", []), ("준호가 본문을 연다. 현관문은 닫혀 있다.", [("closed", None, {"front"})]),
    ("Mina leaves the bathroom and the door is open.", [("open", None, set())]),
    ("The door is open. Mina swings around.", [("open", None, set())]),
    ("현관문이 열려 있다. 준호가 밀치고 들어온다.", [("open", None, {"front"})]),
    ("현관문이 열려 있다. 준호가 노크한다.", [("open", None, {"front"})]),
    ("The door is cracked.", [("open", "narrow", set())]), ("The door cracks open.", [("open", "narrow", set()), ("open", None, set())]),
    ("준호는 욕실에 문이 열린 것을 본다.", [("open", None, set())]), ("닫히지않은 문 앞에 준호가 있다.", [("open", None, set())]),
    ("Mina opens the entrance.", [("open", None, {"front"})]), ("Mina opens the bathroom door.", [("open", None, {"bath"})]),
    ("Mina opens the parcel. The door is closed.", [("closed", None, set())]),
    ("Mina holds the door to the bathroom open.", [("open", None, {"bath"})]),
    ("The curtain beside the door is closed.", [("unclear", None, set())]),
    ("살짝 문을 닫고 문이 열려 있다.", [("closed", None, set()), ("open", None, set())]),
    ("문이 천천히 조금 열린다.", [("open", "narrow", set())]), ("The door is open, wide and white.", [("open", None, set())]),
    ("문 열며 미나가 웃는다.", [("open", None, set())]), ("현관문 하단이 닫혀 있다.", [("closed", None, {"front"})]),
    ("The door never opens.", [("closed", None, set())]), ("The door of the bathroom is closed.", [("closed", None, {"bath"})]),
    *[(f"문이 닫힌 {then} 준호가 가방을 든다.", [("closed", None, set())])
      for then in ("채", "상태", "상태로", "상태에서", "순간", "듯", "뒤", "후", "사이")],
    ("문이 닫힌 상태다. 준호가 웃는다.", [("closed", None, set())])])
def test_which_door_a_word_for_opening_belongs_to(entry, doors):
    assert [(d.state, d.width, set(d.kinds)) for d in words.said_doors(entry)] == doors
