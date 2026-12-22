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
    PEOPLE,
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
    ("Mina passes the door, her bag open.", [("unclear", None, set())]),
    ("The front door faces the bathroom door he left open.", [("unclear", None, set())]),
    ("The front door faces the front door he left open.", [("open", None, {"front"})]),
    ("Mina swings around as the door opens.", [("open", None, set())]), ("준호가 밀치자 문이 열린다.", [("open", None, set())]),
    ("Mina opens wide the door.", [("open", "wide", set())]), ("With the curtain on the door, closed", [("unclear", None, set())]),
    ("Mina opens a letter by the front door.", []), ("Mina opens her arms wide.", []), ("문이 닫혀 가고 있다.", [("open", None, set())]),
    ("문이 열리려 든다.", [("closed", None, set())]), ("커튼이 문 옆에서 열려 있다.", []), ("가방이 문 앞에 열려 있다.", []),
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



def test_a_wardrobe_s_door_is_meant_only_where_the_scene_has_one():
    said = words.said_doors("미나가 옷장 문을 연다.")
    assert words.between_rooms(said, ["front door"]) == [] and words.between_rooms(said, ["wardrobe door"]) == said

# --- who the words put where ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("entry,put", [
    ("미나가 복도 쪽으로 걷는다.", []),
    ("복도의 준호가 웃는다.", [({JUN}, words.OUTSIDE)]),
    ("복도에 선 준호를 미나가 본다.", [({JUN}, words.OUTSIDE)]),
    ("복도 준호가 손을 든다.", [({JUN}, words.OUTSIDE)]),
    ("복도에 있는 낡은 긴 나무 의자 앞의 준호", [({JUN}, words.OUTSIDE)]),
    ("미나를 보며 복도에 선 준호", [({JUN}, words.OUTSIDE)]),
    ("가게 안, 준호가 앉아 있다.", [({JUN}, words.INSIDE)]),
    ("복도 한가운데 준호가 서 있다.", [({JUN}, words.OUTSIDE)]),
    ("복도 쪽 창문을 미나가 본다.", []),
    ("복도 창문을 미나가 닫는다.", []),
    ("복도의 창문을 미나가 닫는다.", []),
    ("미나가 웃고, 복도에 준호가 서 있다.", [({JUN}, words.OUTSIDE)]),
    ("미나는 복도에, 준호는 거실에 있다.", [({MINA}, words.OUTSIDE), ({JUN}, "living room")]),
    ("미나는 침실에 있고 준호는 복도에 있다.", [({MINA}, "bedroom"), ({JUN}, words.OUTSIDE)]),
    ("침실에서 바라본 모습. 미나가 웃는다.", []),
    ("미나와 준호가 복도에 서 있다.", [({MINA, JUN}, words.OUTSIDE)]),
    ("미나는 웃고, 준호가 복도에 서 있다.", [({JUN}, words.OUTSIDE)]),
    ("미나가 준호에게 복도에서 소리친다.", [({MINA}, words.OUTSIDE)]),
    ("남자가 복도에 서 있다.", [({MINA, JUN}, words.OUTSIDE)]),
    ("미나가 본다. 그는 복도에 서 있다.", [({MINA, JUN}, words.OUTSIDE)]),
    ("복도에 서 있다.", []),
    ("복도에서 미나가 준호를 본다.", [({MINA}, words.OUTSIDE)]),
    ("복도. 미나와 준호가 마주 본다.", [({MINA, JUN}, words.OUTSIDE)]),
    ("침실, 밤. 미나와 준호가 마주 본다.", [({MINA, JUN}, "bedroom")]),
    ("The hallway, night. Mina and Jun talk.", [({MINA, JUN}, words.OUTSIDE)]),
    ("복도. 준호가 거실에 서 있다.", [({MINA, JUN}, words.OUTSIDE), ({JUN}, "living room")]),
    ("미나는 준호를 본다. 복도에 불이 켜져 있다.", []),
    ("Mina looks at Jun, who stands in the hallway.", [({JUN}, words.OUTSIDE)]),
    ("Mina, standing in the hallway, watches Jun.", [({MINA}, words.OUTSIDE)]),
    ("From the living room, Mina sees Jun.", [({MINA}, "living room")]),
    ("The camera waits in the hallway. Mina smiles.", []),
    ("Seen from the hallway, Mina smiles.", []),
    ("Mina is not in the hallway.", []),
    ("Mina never waits in the hallway.", []),
    ("Jun waits in the corridor and Mina stands in the entryway.", [({JUN}, words.OUTSIDE), ({MINA}, words.INSIDE)]),
    ("Mina and Jun stand in the hallway.", [({MINA, JUN}, words.OUTSIDE)]),
    ("Mina smiles while Jun waits in the hallway.", [({JUN}, words.OUTSIDE)]),
    ("Mina smiles as he waits in the hallway.", [({MINA, JUN}, words.OUTSIDE)]),
    ("A man stands in the hallway.", [({MINA, JUN}, words.OUTSIDE)]),
    ("Mina smiles. Rain falls in the street.", []),
    ("Mina, who has met Jun, waits in the hallway.", [({MINA}, words.OUTSIDE)]),
    ("Mina looks at Jun. She stands in the hallway.", [({MINA, JUN}, words.OUTSIDE)]),
    ("Mina comes from the hallway.", [({MINA}, words.OUTSIDE)]),
    ("열린 문 너머로 준호가 보인다. 미나가 웃는다.", [({JUN}, words.BEYOND)]),
    ("미나가 열린 문 너머로 준호를 본다.", [({JUN}, words.BEYOND_FROM)]),
    ("미나가 열린 문 너머를 들여다본다.", []),
    ("준호가 문 너머에서 미나를 부른다.", [({JUN}, words.BEYOND)]),
    ("문 너머에 서서 미나를 부르는 준호.", [({JUN}, words.BEYOND)]),
    ("문 너머에 서서 미나를 부른다.", []),
    ("누군가 문 너머에 서 있다.", [({MINA, JUN}, words.BEYOND)]),
    ("문 너머로 빛이 든다.", []),
    ("Jun waits beyond the door. Mina smiles.", [({JUN}, words.BEYOND)]),
    ("Mina looks through the door.", [({JUN}, words.BEYOND)]),
    ("Mina looks through the door at Jun.", [({JUN}, words.BEYOND_FROM)]),
    ("From beyond the door, Jun calls Mina.", [({JUN}, words.BEYOND)]),
    ("Jun calls Mina from beyond the door.", [({JUN}, words.BEYOND)]),
    ("Somebody waits beyond the door.", [({MINA, JUN}, words.BEYOND)]),
    ("Light falls through the door.", []),
    ("Through the open door, Jun waves at Mina.", [({JUN}, words.BEYOND)]),
    ("Mina waves. Beyond the door, Jun waits.", [({JUN}, words.BEYOND)]),
    ("준호는 회의실에서, 미나는 사무실에서 일한다.", [({JUN}, "meeting room"), ({MINA}, "office")])])
def test_whom_the_words_put_where(entry, put):
    """The one the clause says it of; both where the words leave it open; nobody for a thing of the place or the camera's side."""
    assert [(set(who), where) for who, where in words.places(entry, PEOPLE)] == put


@pytest.mark.parametrize("entry,who", [
    ("준호가 문틀에 기대어 미나를 본다.", [{JUN}]),
    ("A cat sleeps in the doorway.", [])])
def test_the_one_only_looked_at_is_not_on_the_threshold(entry, who):
    assert [set(w) for w, _kinds in words.on_the_threshold(entry, PEOPLE)] == who
