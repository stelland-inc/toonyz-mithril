"""Mutation triage C (2026-12-17): the falling-asleep change of ``rc4_direction_facts``, pinned.

The run-1 survivors were all in the second listed change (``falling_asleep``): its ID, its ``state`` words (what the
camera's own fields may say) and the end said to the owner. Invented shots only (P6). Offline and $0.
"""

from __future__ import annotations

import pytest

from app.core import rc4_direction_facts as dfacts
from app.core import rc4_fact_gate as g


def _shot(**fields):
    return {"shot_id": "S1", "scene_id": "SC1", "acting": [], **fields}


FALLS = {"acting": [{"instruction": "소파에서 잠이 든다."}]}


def test_a_shot_that_falls_asleep_is_named_by_its_change_and_its_owner_words():
    shot = _shot(entry_state="소파에 앉은 유리.", **FALLS)
    assert [c["id"] for c in dfacts.performed(shot)] == ["falling_asleep"]
    assert dfacts.start_line(shot) == (
        "FIRST MOMENT: this keyframe is the instant before the shot's change: the person who falls asleep is awake, eyes "
        "open (the falling asleep happens after this frame: do not draw them asleep, eyes closed).")


def test_a_falling_asleep_shot_that_starts_asleep_is_held_with_the_whole_message():
    shot = _shot(entry_state="소파에서 잠든 유리.", **FALLS)
    (found,) = dfacts.first_moment(shot, "S1")
    assert found["code"] == g.FIRST_MOMENT and found["change"] == "falling_asleep"
    assert found["subject"] == "S1:falling_asleep" and found["said"] == "잠든" and found["path"] == "direction.entry_state"
    assert found["message"] == (
        "The Direction starts S1 with '잠든', which is the result of the shot's own change (falling asleep). The keyframe "
        "is the shot's first moment: start awake, eyes open; the change happens during the shot, and its end (asleep, "
        "eyes closed) is the shot's exit state.")


@pytest.mark.parametrize("field", ["composition", "focus"])
@pytest.mark.parametrize("text, held", [
    ("소파에서 잠든 유리의 얼굴.", True),           # a state word: the camera shows her already asleep
    ("Yuri, asleep on the sofa.", True),
    ("Yuri, her eyes closed, on the sofa.", True),
    ("소파 위의 유리, 눈을 감고 있다.", False),       # a result word only: the camera's field may narrate the change
    ("Yuri, sleeping by the end, on the sofa.", False),
    ("소파에 앉은 유리.", False),
])
def test_the_camera_s_fields_of_a_falling_asleep_shot_are_read_with_its_state_words_only(field, text, held):
    shot = _shot(entry_state="소파에 앉은 유리.", **FALLS, **{field: text})
    found = dfacts.first_moment(shot, "S1")
    assert [f["path"] for f in found] == ([f"direction.{field}"] if held else [])
