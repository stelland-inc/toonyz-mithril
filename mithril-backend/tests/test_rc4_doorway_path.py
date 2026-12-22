"""The doorways of one shot asked directly (``rc4_doorway_path``): what each question says, and when one is asked at all."""

from __future__ import annotations

import pytest

from app.core import rc4_doorway_path as path
from app.core import rc4_doorway_words as words
from tests.test_rc4_shot_record_v2_visibility import (
    AT_ONE_WIDTH,
    DOOR,
    MINA,
    ONE_DOOR,
    SAID_HALF,
    ajar,
    place,
    planned,
)

A, B, C = "living", "bedroom", "kitchen"
ZONES = {A: {"description": "Living room"}, B: {"description": "Bedroom"}, C: {"description": "Kitchen"}}
BED_DOOR, ARCH = path.Way("bed", "bedroom door", A, B, True), path.Way("arch", "archway", A, C, False)
OPEN = words.SaidDoor("open", None, frozenset())


def shot(ways=(BED_DOOR,), *, camera=A, states=None, staged=None, said=(), places=(), threshold=(), people=None):
    return path.Doorways(ways=list(ways), zones=ZONES, camera=camera, states={"bed": "open"} if states is None else states,
                         staged=staged or {}, said=list(said), threshold=list(threshold), places=list(places), widths={},
                         people=people or {"m": A})


def test_somebody_in_a_zone_the_scene_does_not_have_is_not_with_the_camera():
    assert path.seen_through("nowhere", "nowhere", ZONES, [BED_DOOR], {"bed": "open"}) == (
        None, {"reason": path.NO_ZONE, "doors": ["bedroom door"]})


def test_an_open_door_only_the_words_have_is_named_as_not_recorded():
    assert shot([ARCH], states={}, said=[OPEN], people={"m": C}).of("m", C) == (None, {"reason": path.NOT_RECORDED, "doors": []})


def test_a_place_question_names_both_sources_and_every_door():
    assert shot([BED_DOOR, ARCH], places=[(frozenset({"m"}), "bedroom")]).of("m", A) == (
        None, {"reason": path.POSITION_DISAGREE, "doors": ["bedroom door"], "sources": {"staging": A, "direction": "bedroom"}})


def test_a_room_staging_has_is_that_room_and_no_other():
    """The kitchen is through an archway: nobody there is seen through a door, whatever the bedroom door does."""
    assert shot([BED_DOOR, ARCH], places=[(frozenset({"m"}), "kitchen")]).of("m", A) == (None, None)


@pytest.mark.parametrize("state,said,direction", [
    ("closed", ["open"], "open"), ("open", ["closed"], "closed"), ("open", ["open", "closed"], "closed/open"),
    ("open", [words.UNCLEAR], words.UNCLEAR), ("closed", [words.UNCLEAR], words.UNCLEAR)])
def test_a_door_question_says_what_each_source_has(state, said, direction):
    doors = [words.SaidDoor(s, None, frozenset()) for s in said]
    assert shot(states={"bed": state}, said=doors, people={"m": B}).of("m", B) == (
        None, {"reason": path.DOOR_DISAGREE, "doors": ["bedroom door"], "sources": {"staging": state, "direction": direction}})


@pytest.mark.parametrize("people,camera,state,asked", [
    ({"m": A}, A, "open", False), ({"m": B}, A, "closed", True), ({"m": "nowhere"}, A, "closed", False),
    ({"m": "nowhere"}, A, "open", True), ({"m": None}, A, "open", True), ({"m": ["living"]}, A, "closed", False)])
def test_a_zone_the_scene_does_not_have_is_a_question_only_while_a_door_is_open(people, camera, state, asked):
    assert shot(camera=camera, states={"bed": state}, people=people).asked() is asked


def test_the_leaf_is_drawn_at_the_widths_in_question_not_as_it_is_planned():
    """From here the leaf hides Mina at 30 degrees, as the plan has it, and neither half open nor wide open."""
    plan = planned(*AT_ONE_WIDTH, doors={"front": "open"})["plan_for"](None, None, None, None)
    found = path.widths(ONE_DOOR, {"door_front": "open"}, SAID_HALF, [ajar(start={"state": "open"})], place(), plan)
    assert found == {"door_front": {"staging": "open", "direction": "half", "seen": {MINA}}} and ONE_DOOR[0].name == DOOR
