"""Mutation triage G (2026-12-17): the gap the run-3 survivors of ``app/core/rc3_posed_view.py`` showed.

The flat and its front door are ``tests/test_rc3_posed_view.py``'s invented rooms. Offline and $0: no provider, no
network, no emulator.
"""

from __future__ import annotations

from app.core import rc3_posed_view as posed
from app.core import rc3_world_model as wm
from tests.test_rc3_posed_view import FLAT, record

POSE = {"x": 2.0, "y": 3.0, "yaw": 180.0}


def _open_leaf(rec: dict) -> dict:
    """The front door swung open into the flat: its leaf stands along the wall's edge, off the doorway."""
    rec["objects"].append({"objectId": "leaf", "label": "door leaf", "room": FLAT, "box": [3.2, 1.40, 4.0, 1.46],
                           "z": [0, 2.1], "look": "", "doorOf": "door_front"})
    return rec


def test_a_door_whose_open_leaf_the_draft_shows_is_never_said_to_be_out_of_the_picture():
    rec = _open_leaf(record())
    shown = posed.plan(rec, FLAT, POSE, {"door_front": "open"})
    drawn = {it["id"] for it in wm.view(rec, shown["camera"], {}, shown["doors"], posed.ASPECT, 0.0)["items"]}
    assert "leaf" in drawn and "door_front" not in drawn  # the draft shows the leaf, not the doorway itself
    inside, outside = posed._things(rec, shown)
    assert "front door" not in " ".join([*inside, *outside])


def test_without_its_leaf_in_the_picture_the_door_is_named_as_not_in_it():
    rec = record()
    inside, outside = posed._things(rec, posed.plan(rec, FLAT, POSE, {"door_front": "open"}))
    assert "front door" in outside and "front door" not in " ".join(inside)
