"""Step 5 asks for its pictures in the approved Direction's own words (owner, 2026-12-19): ``rc3_step4_words``, and what
the request, the camera and the gate do with them. Invented data only. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.config import get_settings
from app.core import rc3_camera_side as cs
from app.core import rc3_frame_prompt as fp
from app.core import rc3_scene_graph as sg
from app.core import rc3_step4_words as sw
from app.core import rc3_world_model as wm
from app.services import rc3_world_model as world_service
from app.services import rc4_cast_gate as gate_service
from tests.test_rc3_frame_prompt import _compile, _plan, _record, _spec

RECORD = {
    "objects": [{"objectId": "bed", "label": "Single Bed", "labelKo": "싱글 침대"},
                {"objectId": "east", "label": "East Window", "labelKo": "동쪽 창문"},
                {"objectId": "hallwin", "label": "Corridor Window", "labelKo": "복도 창문"},
                {"objectId": "plate", "label": "Unit Number Plate", "labelKo": "호실 번호판"}],
    "openings": [{"openingId": "front", "kind": "door", "label": "Front Door", "labelKo": "자취방 현관문"}]}


def names(entry="", composition=""):
    return sw.named({"entry_state": entry, "composition": composition}, RECORD)


# --- what the words name --------------------------------------------------------------------------------------------


def test_things_are_found_by_their_step_3_names():
    assert set(names("배경으로 침대와 동쪽 창문에서 들어오는 빛이 보인다.")) == {"bed", "east"}
    assert set(names("문 옆 벽에 호수판이 붙어 있고, 뒤편으로 복도 창문이 보인다.")) == {"plate", "hallwin"}
    assert set(names("She sits on the single bed.")) == {"bed"}
    assert names("창문으로 빛이 든다.") == {}  # two windows: which one is not said
    assert names() == {} and sw.named(None, RECORD) == {}


def test_the_first_picture_counts_more_than_the_framing_of_the_whole_shot():
    found = names("침대가 보인다.", "화면 왼쪽에 현관문을 두고, 오른쪽 벽의 침대가 보인다.")
    assert found["bed"]["first"] is True and found["front"] == {"side": "left", "first": False}


def test_a_side_is_one_of_the_picture_and_not_of_the_room():
    assert names("오른쪽 벽의 침대가 보인다.")["bed"]["side"] is None
    assert names("The bed stands on the left of the frame.")["bed"]["side"] == "left"


@pytest.mark.parametrize("entry,staged,now", [
    ("나린이 현관문을 바깥 복도 쪽으로 밀어 열며 내딛는 순간.", {"d": "closed"}, {"d": "open"}),
    ("굳게 닫힌 현관문 안쪽에 선 나린.", {"d": "closed"}, {"d": "closed"}),
    ("나린이 현관문을 밀어 열며 내딛는 순간.", {"d": "ajar"}, {"d": "ajar"}),
    ("나린이 서 있다.", {"d": "closed"}, {"d": "closed"}),
])
def test_a_door_the_first_words_open_is_open(entry, staged, now):
    assert sw.doors({"entry_state": entry}, RECORD, staged) == now


def test_touch_shut_eyes_and_hands():
    assert sw.touching({"entry_state": "은호가 나린을 꼭 끌어안고 있다."}) and sw.touching({"entry_state": "He hugs her."})
    assert not sw.touching({"entry_state": "두 사람이 마주 서 있다."}) and not sw.touching(None)
    assert sw.eyes_shut({"entry_state": "나린이 눈을 감고 있다."}) and not sw.eyes_shut({"entry_state": "눈을 크게 뜬다."})
    assert sw.hands_shown({"composition": "하단에 오른손 끝만 걸린다."}) and not sw.hands_shown({"composition": "얼굴만."})


# --- who and what is in the shot -------------------------------------------------------------------------------------

DOC = {"assets": [{"asset_id": "ITEM:PHONE", "description": "Mina's phone"}],
       "direction": {"shots": [
           {"shot_id": "A", "entry_state": "미나가 걷는다.", "asset_ids": ["CHAR:MINA", "CHAR:JOON", "BG:FLAT"]},
           {"shot_id": "B", "entry_state": "미나가 phone을 든다.", "asset_ids": ["CHAR:MINA"]},
           {"shot_id": "C", "entry_state": "미나.", "asset_ids": ["ITEM:PHONE"]},
           {"shot_id": "D", "asset_ids": []}]}}
HELD = {"props": [{"entityId": "PHONE", "heldBy": "MINA", "description": "Mina's phone"},
                  {"entityId": "BAG", "heldBy": "MINA", "description": "bag"}]}


def test_the_frame_gets_back_whom_the_storyboard_left_out():
    frame = {"shot_id": "A", "asset_ids": ["CHAR:MINA", "ITEM:X"]}
    assert sw.as_directed(DOC, frame)["asset_ids"] == ["CHAR:MINA", "ITEM:X", "CHAR:JOON", "BG:FLAT"]
    assert frame["asset_ids"] == ["CHAR:MINA", "ITEM:X"]
    whole = {"shot_id": "B", "asset_ids": ["CHAR:MINA"]}
    assert sw.as_directed(DOC, whole) is whole and sw.as_directed(None, whole) is whole


@pytest.mark.parametrize("shot_id,left", [("A", ["BAG"]), ("B", ["PHONE", "BAG"]), ("C", ["PHONE", "BAG"]), ("D", ["PHONE", "BAG"])])
def test_an_object_the_direction_neither_lists_nor_names_is_in_no_hand(shot_id, left):
    """Only a Step 3 object: the bag has no card, and a shot without words (D) is left as staging has it."""
    assert [p["entityId"] for p in sw.directed_spec(DOC, shot_id, HELD)["props"]] == left


def test_a_close_two_shot_keeps_both_people():
    graph = {"scene": {"shots": [{"shot_id": "A", "camera": {"size": "CU", "toward": "J"},
                                  "in_frame": [{"entity_id": "M"}, {"entity_id": "J"}]}]}}
    state = {"characters": {"M": {"present": True}, "J": {"present": True}}}
    cast = lambda g: [i["entity_id"] for i in sg.first_frame_cast(state, g["scene"]["shots"][0])]  # noqa: E731
    doc = {"direction": {"shots": [{"shot_id": "A", "composition": "클로즈업 투샷."}, {"shot_id": "B", "composition": "원샷."}]}}
    read = cs.with_stands(doc)
    assert read[cs.TWO_SHOTS] == ["A"] and cs.TWO_SHOTS not in doc and cs.with_stands(read) is read
    assert cast(graph) == ["J"]
    assert cast(sg.with_stands(graph, {}, read[cs.TWO_SHOTS])) == ["M", "J"]
    assert sg.with_stands(graph, {}, ["B"]) is graph


# --- the request -----------------------------------------------------------------------------------------------------

WORDS = {"shot_id": "A", "entry_state": "나린이 책상 앞에 서 있다.", "composition": "미디엄 샷.", "focus": "나린의 얼굴."}


def test_what_happens_is_the_directions_own_words_and_not_the_retelling():
    made = _compile("Narin dances on the roof.", words=WORDS)
    assert "WHAT HAPPENS (the approved direction, word for word" in made["text"]
    assert "“나린이 책상 앞에 서 있다.”" in made["text"] and "“미디엄 샷. 나린의 얼굴.”" in made["text"]
    assert "roof" not in made["text"]
    assert made["removed"] == [{"text": "Narin dances on the roof.", "why": "direction"}]
    assert "eyes glaring" in made["text"] and "cream cardigan" in made["text"]  # who she is and feels stays


def test_without_words_the_storyboards_text_is_sent_as_before():
    assert _compile("Narin holds her phone.", words={"shot_id": "A"})["text"] == _compile("Narin holds her phone.")["text"]


def test_the_persons_own_sentence_still_wins_over_the_direction():
    made = _compile("Narin waits. She holds a red cup.", words=WORDS, own=["She holds a red cup."])["text"]
    assert "ASKED FOR THIS PICTURE (these words win over any line above): She holds a red cup." in made


def test_what_the_words_name_and_the_camera_does_not_see_is_said_to_be_left_out():
    record = _record(labelKo="현관문")
    words = {**WORDS, "entry_state": "나린이 현관문 앞에 서 있다."}
    made = _compile(words=words, record=record, plan=_plan(record))["text"]  # the camera has the door behind it
    assert "out of this camera's view, so leave it out: Front Door." in made
    assert not fp.conflicts(spec=_spec(), record=record, plan=_plan(record), text=made)


def test_shut_eyes_have_no_look_in_them():
    made = _compile(words={**WORDS, "entry_state": "나린이 눈을 감고 누워 있다."})["text"]
    assert "Expression" not in made and "눈을 감고" in made


def test_a_hand_the_framing_names_is_not_cut_away():
    spec = {**_spec("CU"), "props": [{"entityId": "P", "heldBy": "C_NARIN", "description": "a phone"}]}
    plain, hands = (_compile(words={**WORDS, "composition": c}, spec=spec)["text"] for c in ("얼굴만.", "오른손 끝만 걸린다."))
    assert "no chest, hands or legs" in plain and "In hand" not in plain
    assert "no chest, hands or legs" not in hands and "In hand: a phone." in hands


# --- the camera, the check and the gate ------------------------------------------------------------------------------


def test_the_camera_turns_to_what_the_first_words_name():
    from tests.test_rc3_place_plan import HOME, world

    record, _ = world()
    inputs = {"shotId": "S", "camera": {"size": "MS", "angle": "eye", "toward": "CN"}, "doors": {"op_1": "closed"},
              "inFrame": [{"entity_id": "CN", "screen": "center", "depth": "mid"}], "doorZones": {},
              "people": [{"entityId": "CN", "name": "Narin", "zone": "entry", "posture": "standing"}]}

    def seen(named):
        plan = wm.shot_plan(record, {**inputs, "named": named}, 16 / 9)
        items = {it["id"]: it["box"]["uc"] for it in plan["view"]["items"]}
        assert plan["ok"] and "CN" in items  # never at the price of the person
        return items

    plain = seen({})
    things = [o["objectId"] for o in record["objects"] if o["room"] == HOME]
    hidden = [k for k in things if k not in plain]
    assert hidden == ["bed", "desk"]
    assert [k for k in hidden if k in seen({k: {"side": None, "first": True}})] == hidden


def test_the_check_does_not_stand_a_hug_apart_nor_ask_for_a_phone_nobody_holds():
    hug = {"entry_state": "은호가 나린을 끌어안고 있다."}
    apart = [{"kind": "story", "severity": "soft", "question": "Do A and B stand close to each other (about 0.9 m apart)?"}]
    items = [{"kind": "holding", "question": "Is Narin holding Narin's phone?"}, {"kind": "cast", "question": "Is Narin visible?"}]
    asked = world_service.qa_items(copy.deepcopy(items), apart, ["Narin's phone"], hug)
    assert [i["question"] for i in asked] == ["Is Narin visible?"]
    assert len(world_service.qa_items(copy.deepcopy(items), apart, None, None)) == 3


def test_the_gate_checks_whom_the_request_shows(monkeypatch):
    settings = get_settings()
    frames = {"A": {"asset_ids": ["CHAR:MINA"]}}
    monkeypatch.setattr(settings, "rc3_place_plan_enabled", True)
    assert gate_service._frames(DOC, frames)["A"]["asset_ids"] == ["CHAR:MINA", "CHAR:JOON", "BG:FLAT"]
    monkeypatch.setattr(settings, "rc3_place_plan_enabled", False)
    assert gate_service._frames(DOC, frames) is frames
