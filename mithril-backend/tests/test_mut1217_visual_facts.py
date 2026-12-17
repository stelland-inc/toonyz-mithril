"""Surviving mutants of ``rc4_visual_facts.checklist``, ``is_door`` and ``is_window`` (bugfix mutation run 1,
2026-12-17). The questions and corrections a keyframe is checked with are pinned word for word: the vision model reads
the questions, and a redraw is told the corrections. Invented data only (P6). Offline and $0."""

from __future__ import annotations

import pytest

from app.core import rc4_visual_facts as vf
from tests.test_rc4_slice5_visual_facts import _contract, _door

SWING_Q = "Which way does its leaf (the door panel) open, as seen from this camera?"
HINGE_Q = "On which edge of the doorway, as seen in the picture, is its leaf attached (hinged)?"
ANGLE_Q = ("How is this picture seen? level: at eye height; looking_down: from above at an angle, with the walls still "
           "visible; top_down: from almost straight above, looking at the floor; looking_up: from below.")
COUNT_Q = ("Count what is drawn in the checked picture, including anything partly in view: how many doors (door leaves "
           "or door frames), how many windows, and how many archways (open passages with no door)?")
FINISH_Q = "What are the walls in the checked picture covered with? (plain: plain paint or plaster)"
SWING = ["toward_camera", "away_from_camera", "no_leaf_visible", "closed", "unsure"]
FINISHES = ["plain", "wallpaper", "tiles", "wood_panels", "brick", "stone", "other", "unsure"]
FRONT_FIX = ("the front door's leaf opens toward the camera, into the flat, hinged on its left edge as seen here: draw "
             "the open leaf on the near side of the doorway")
MINA_FIX = "Mina's approved hair is dark brown, shoulder-length bob: draw it exactly so, as on Mina's reference pictures"
JUN_FIX = "Jun's approved hair is cropped: draw it exactly so, as on Jun's reference pictures"
ANGLE = {"kind": vf.ANGLE, "severity": "hard", "subject": "camera", "question": ANGLE_Q,
         "options": ["level", "looking_down", "top_down", "looking_up", "unsure"],
         "expect": ["level", "looking_down", "looking_up"],
         "correction": "the camera is level from about 1.5 m above the floor, at eye height: not from above",
         "pitch": 0.0}


def _rich():
    """Every kind of question at once: a labelled open door seen hinge and all; an unlabelled ajar door swinging away,
    its hinge behind the camera; a labelled and an unlabelled archway; a window opening; an opening of no layout here;
    windows that are objects (known by label, known by ID); a thing that shares a person's ID; two finishes."""
    openings = [
        _door(),
        _door(openingId="door_bath", label=None, state="ajar", swingInto="hall", span=[[2.0, -1.0], [2.0, 3.0]],
              hinge=[2.0, -1.0]),
        {"openingId": "arch_kitchen", "kind": "archway", "label": "kitchen archway", "rooms": ["flat", "kitchen"]},
        {"openingId": "arch_2", "kind": "archway", "rooms": ["flat", "study"]},
        {"openingId": "win_1", "kind": "window", "label": "big window", "rooms": ["flat"]},
    ]
    in_view = [
        {"kind": "opening", "id": "door_front", "label": "front door", "area": 0.4},
        {"kind": "opening", "id": "door_bath", "area": 0.1},
        {"kind": "opening", "id": "arch_kitchen", "label": "kitchen archway", "area": 0.1},
        {"kind": "opening", "id": "arch_2", "area": 0.1},
        {"kind": "opening", "id": "win_1", "label": "big window", "area": 0.1},
        {"kind": "opening", "id": "gone_1", "label": "an opening of another layout", "area": 0.1},
        {"kind": "object", "id": "flat.obj_7", "label": "window", "area": 0.05},
        {"kind": "object", "id": "flat.window_2", "area": 0.05},
        {"kind": "object", "id": "C_LEE", "label": "poster", "area": 0.05},
        {"kind": "person", "id": "C_MINA", "label": "Mina", "area": 0.2},
        {"kind": "person", "id": "C_JUN", "label": "Jun", "area": 0.2},
    ]
    people = [
        {"entityId": "C_MINA", "name": "Mina", "hair": "dark brown, shoulder-length bob",
         "colours": ["black", "brown"], "lengths": ["medium"]},
        {"entityId": "C_JUN", "name": "Jun", "hair": "cropped", "colours": [], "lengths": ["short"]},  # no colour
        {"entityId": "C_LEE", "name": "Lee", "hair": "red", "colours": ["red"], "lengths": ["long"]},  # no person in view
    ]
    return _contract(openings=openings, in_view=in_view, people=people, finishes=["wood_panels", "tiles"])


def test_every_question_and_correction_is_pinned_word_for_word():
    assert vf.checklist(_rich()) == [
        {"id": "q1", "kind": vf.DOOR_SWING, "severity": "hard", "subject": "door_front",
         "question": f"Look at the front door. {SWING_Q}", "options": SWING, "expect": ["toward_camera"],
         "correction": FRONT_FIX},
        {"id": "q2", "kind": vf.DOOR_HINGE, "severity": "hard", "subject": "door_front",
         "question": f"Look at the front door. {HINGE_Q}", "options": ["left", "right", "unsure"], "expect": ["left"],
         "correction": FRONT_FIX},
        {"id": "q3", "kind": vf.DOOR_SWING, "severity": "hard", "subject": "door_bath",
         "question": f"Look at the door. {SWING_Q}", "options": SWING, "expect": ["away_from_camera"],
         "correction": "the door's leaf opens away from the camera, into the hall: draw the open leaf on the far side "
                       "of the doorway"},
        {"id": "q4", **ANGLE},
        {"id": "q5", "kind": vf.HAIR_COLOUR, "severity": "hard", "subject": "C_MINA",
         "question": "What colour is Mina's hair as drawn in the checked picture? (light: silver, grey or white)",
         "options": ["black", "brown", "blonde", "light", "red", "other", "unsure"], "expect": ["black", "brown"],
         "correction": MINA_FIX},
        {"id": "q6", "kind": vf.HAIR_LENGTH, "severity": "hard", "subject": "C_MINA",
         "question": "How long is Mina's hair as drawn in the checked picture? (medium: about shoulder length)",
         "options": ["long", "medium", "short", "unsure"], "expect": ["medium"], "correction": MINA_FIX},
        {"id": "q7", "kind": vf.HAIR_LENGTH, "severity": "hard", "subject": "C_JUN",
         "question": "How long is Jun's hair as drawn in the checked picture? (medium: about shoulder length)",
         "options": ["long", "medium", "short", "unsure"], "expect": ["short"], "correction": JUN_FIX},
        {"id": "q8", "kind": vf.OPENINGS, "severity": "hard", "subject": "room", "question": COUNT_Q, "options": [],
         "expect": [],
         "correction": "in view are only: the front door, the door_bath, the kitchen archway, the arch_2, the big "
                       "window, the window, the flat.window_2; every other wall is plain: add no door, window or "
                       "archway",
         "report": "counts", "counts": {"doors": 2, "windows": 3, "archways": 2}},
        {"id": "q9", "kind": vf.LEAF, "severity": "hard", "subject": "arch_kitchen",
         "question": "Look at the kitchen archway. Is there a door leaf (a door panel) in it?",
         "options": ["yes", "no", "unsure"], "expect": ["no"],
         "correction": "the kitchen archway is an open archway with no door leaf in it"},
        {"id": "q10", "kind": vf.LEAF, "severity": "hard", "subject": "arch_2",
         "question": "Look at the archway. Is there a door leaf (a door panel) in it?",
         "options": ["yes", "no", "unsure"], "expect": ["no"],
         "correction": "the archway is an open archway with no door leaf in it"},
        {"id": "q11", "kind": vf.FINISH, "severity": "hard", "subject": "walls", "question": FINISH_Q,
         "options": FINISHES, "expect": ["other", "plain", "tiles", "wallpaper", "wood_panels"],
         "correction": "the walls are finished in tiles, wood panels, in the room's own finishes: no tiles, wood "
                       "panels, brick or stone of your own"},
    ]


def test_an_empty_view_is_pinned_word_for_word():
    assert vf.checklist(_contract(openings=[], in_view=[], people=[])) == [
        {"id": "q1", **ANGLE},
        {"id": "q2", "kind": vf.OPENINGS, "severity": "hard", "subject": "room", "question": COUNT_Q, "options": [],
         "expect": [],
         "correction": "in view are only: no door, window or archway; every other wall is plain: add no door, window "
                       "or archway",
         "report": "counts", "counts": {"doors": 0, "windows": 0, "archways": 0}},
        {"id": "q3", "kind": vf.FINISH, "severity": "hard", "subject": "walls", "question": FINISH_Q,
         "options": FINISHES, "expect": ["other", "plain", "wallpaper"],
         "correction": "the walls are plain, in the room's own finishes: no tiles, wood panels, brick or stone of your "
                       "own"},
    ]


def test_a_window_opening_and_a_window_object_without_a_label_are_counted_as_windows():
    in_view = [{"kind": "opening", "id": "win_1", "area": 0.1}, {"kind": "object", "id": "flat.window_2", "area": 0.05}]
    openings = [{"openingId": "win_1", "kind": "window", "rooms": ["flat"]}]
    items = vf.checklist(_contract(openings=openings, in_view=in_view, people=[]))
    count = next(it for it in items if it["kind"] == vf.OPENINGS)
    assert count["counts"] == {"doors": 0, "windows": 2, "archways": 0}
    assert count["correction"].startswith("in view are only: the win_1, the flat.window_2;")
    assert vf.LEAF not in {it["kind"] for it in items}  # a window has no leaf question


@pytest.mark.parametrize("label", ["inside door", "in-wall door", "behind door"])
def test_a_door_label_that_starts_with_a_word_that_ends_a_name_is_still_a_door(label):
    """The label's head is its first non-blank piece; a blank piece before the first such word is no head."""
    assert vf.is_door(label, "flat.obj_1") is True


def test_hair_with_colour_words_only_asks_only_the_colour():
    people = [{"entityId": "C_MINA", "name": "Mina", "hair": "jet black", "colours": ["black"], "lengths": []}]
    items = [it for it in vf.checklist(_contract(people=people)) if it["subject"] == "C_MINA"]
    assert [(it["kind"], it["expect"]) for it in items] == [(vf.HAIR_COLOUR, ["black"])]
    assert items[0]["correction"] == "Mina's approved hair is jet black: draw it exactly so, as on Mina's reference pictures"
