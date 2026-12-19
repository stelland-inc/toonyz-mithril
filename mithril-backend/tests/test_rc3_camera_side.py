"""Which side of a door the camera stands on, as the approved Direction's own sentences say it (``app/core/rc3_camera_side.py``),
and the solver that follows it. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_camera_side as cs
from app.core import rc3_scene_graph as sg
from app.core import rc3_world_model as wm
from tests.test_rc3_place_plan import shot, world


@pytest.mark.parametrize("fields,side", [
    ({"camera_movement": "복도 쪽 눈높이에 카메라를 고정하여 좁은 틈의 압박감을 유지한다."}, cs.OUT),
    ({"entry_state": "복도 쪽에서 반쯤 닫힌 문틈 너머로 안쪽의 나린을 바라본 화면."}, cs.OUT),
    ({"entry_state": "현관 안쪽에서 문밖을 비스듬히 바라보는 근접 투샷."}, cs.IN),
    ({"composition": "좁은 문틈 너머 복도에 서 있는 백은호의 클로즈업."}, cs.IN),  # he is out there, so the camera is inside
    ({"entry_state": "The camera looks from the corridor at Narin."}, cs.OUT),
    ({"composition": "Seen through the gap of the door into the room."}, cs.OUT),
    # what comes in from the corridor is filmed from inside
    ({"composition": "오른쪽 복도에서 쑥 들어와 문틈을 막아서는 검은 구두."}, cs.IN),
    ({"entry_state": "복도 창문에서 들어오는 차분한 빛 아래 은호가 서 있다."}, None),
    # a person's side is not the camera's
    ({"entry_state": "현관문 안쪽에서 문밖을 바라보는 나린이 놀란다."}, None),
    ({"camera_movement": "복도에서 걸어오는 은호를 따라간다."}, None),
    ({"camera_movement": "천천히 다가간다."}, None),
    ({}, None),
    # two sentences that disagree say nothing
    ({"camera_movement": "복도 쪽에서 고정한다.", "composition": "좁은 문틈 너머 복도에 서 있는 은호."}, None),
])
def test_only_the_cameras_own_sentence_is_read(fields, side):
    assert (cs.said_side(fields) or {}).get("side") == side


INPUTS = {"people": [{"entityId": "CN", "zone": "entry"}, {"entityId": "CE", "zone": "hall"}], "doors": {"d": "ajar"},
          "doorZones": {"d": {"between": ["entry", "hall"], "labels": ["inside front door", "corridor outside"]}}}


def test_the_side_is_a_zone_only_where_a_door_parts_two_people():
    assert cs.stand_zone(cs.OUT, INPUTS) == "hall" and cs.stand_zone(cs.IN, INPUTS) == "entry"
    assert cs.stand_zone(cs.OUT, {**INPUTS, "doors": {"d": "closed"}}) is None
    assert cs.stand_zone(cs.OUT, {**INPUTS, "people": INPUTS["people"][:1]}) is None
    same = copy.deepcopy(INPUTS)
    same["doorZones"]["d"]["labels"] = ["kitchen", "living room"]
    assert cs.stand_zone(cs.OUT, same) is None


def test_the_direction_is_read_on_the_loaded_document_and_the_owners_choice_wins(monkeypatch):
    monkeypatch.setattr(wm, "shot_inputs", lambda doc, shot_id: INPUTS)
    said = "복도 쪽에서 고정한다."
    doc = {"direction": {"shots": [{"shot_id": "A", "camera_movement": said}, {"shot_id": "B", "camera_movement": said},
                                   {"shot_id": "C"}]},
           "viewpoints": {"B": {"stand": "entry"}}}
    before = copy.deepcopy(doc)
    read = cs.with_stands(doc)
    assert doc == before  # never written into the stored one
    assert read[cs.STANDS] == {"A": {"stand": "hall", "side": cs.OUT, "said": said}}
    assert sg.viewpoint_stands(read) == {"A": "hall", "B": "entry"}
    assert cs.with_stands(read) is read and cs.with_stands(None) is None
    silent = {"direction": {"shots": [{"shot_id": "C"}]}}
    assert cs.with_stands(silent) is silent


@pytest.mark.parametrize("toward,zone,label,inside", [("CN", "s2", "corridor outside", False), ("CE", "entry", "entry", True)])
def test_the_planned_camera_stands_on_the_side_it_was_given(toward, zone, label, inside):
    record, _ = world()
    plan = shot(record, toward, zone, label)
    home = record["placeKey"][3:]
    assert (plan["camera"]["room"] == home) is inside
    assert any(it["kind"] == "person" and it["id"] == toward for it in plan["view"]["items"])
