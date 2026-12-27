"""Stages 4C and 4D: what code says of the sentences a model wrote again. It never says that one tells the choice; it says where one plainly
tells another thing, and which ones a person has to read. The sentences are the counter-examples of three independent reviews (2026-12-28)."""

from __future__ import annotations

import pytest

from app.core import rc4_position_review as pr
from app.core import rc4_words_read as reading

A, B = "C_A", "C_B"
FAKE = {"D1": {"opening_id": "D1", "description": "front door", "kind": "door", "between": ["Z1", "Z2"], "state": "closed"}}


def _people(text):
    names = {A: "미나", B: "준호"} if any("가" <= c <= "힣" for c in text) else {A: "Mina", B: "Junho"}
    shot = {"shot_id": "S", "acting": [], "exit_state": text}
    doc = {"direction": {"shots": [shot]}}
    return doc, shot, reading.people_in(doc, "S", names, {A: "Mina", B: "Junho"}, [A, B])


def _other(what, value, text, when="end", who=A, openings=None, **texts):
    doc, shot, people = _people(text)
    shot.update({"exit_state": "", ("entry_state" if when == "start" else "exit_state"): text, **texts})
    return reading.says_other(doc, "S", when, what, who, value, openings or {}, people)


def _against(text, posture="standing", here=True, doors=None):
    _doc, _shot, people = _people(text)
    return reading.against(text, people, {A}, {"people": [{"who": B, "here": here, "posture": posture}]}, doors or {}, FAKE)


def test_there_is_no_yes():
    assert not hasattr(reading, "SAYS")


@pytest.mark.parametrize(("what", "value", "text", "other"), [
    (pr.POSTURE, "standing", "Mina is sitting on the chair.", True), (pr.POSTURE, "standing", "미나는 의자에 앉아 있다.", True), (pr.POSTURE, "standing", "Mina is standing.", False),
    (pr.POSTURE, "standing", "Mina waits.", False), (pr.PLACE, {"zone": "Z", "doorway": None}, "Mina is in the hallway.", False)])
def test_what_plainly_tells_another_thing(what, value, text, other):
    assert _other(what, value, text) is other


@pytest.mark.parametrize(("value", "text", "other"), [("open", "The front door is closed.", True), ("closed", "The front door is open.", True), ("open", "The front door is open.", False)])
def test_a_door_that_is_told_otherwise(value, text, other):
    assert _other(pr.DOOR, value, text, who="D1", openings=FAKE) is other


@pytest.mark.parametrize(("what", "value", "composition", "other"), [
    (pr.IN_PICTURE, "no", "Mina at the left of the frame.", True), (pr.IN_PICTURE, "yes", "Mina at the left of the frame.", False), (pr.IN_PICTURE, "no", "Wide shot of the room.", False),
    (pr.SIDE, "right", "Mina at the left of the frame.", True), (pr.SIDE, "center", "Mina at the left of the frame.", False), (pr.SIDE, "left", "Mina at the left of the frame.", False)])
def test_a_picture_that_is_told_otherwise(what, value, composition, other):
    assert _other(what, value, "Mina is there.", "start", composition=composition) is other


@pytest.mark.parametrize("text", [
    "Junho is lying on the floor.", "Junho lies on the floor.", "Mina stands and Junho is sitting.", "Junho has left the room.", "Junho has left.", "준호는 바닥에 누워 있다.",
    "미나는 서 있고, 준호는 앉아 있다.", "준호는 방에서 나갔다."])
def test_somebody_else_plainly_otherwise_is_against_the_data(text):
    assert _against(text)


@pytest.mark.parametrize("text", [
    "Junho's smile is gone.", "Junho's patience has gone.", "Junho sees her coat is gone.", "Junho, whose friend has left the room, waits.", "Junho knows everyone has left.",
    "Junho looks at the seated old man.", "Junho steps past the sitting dog.", "Junho lies about her age.", "Junho sits in for Mina.", "Junho is standing by the door.", "Junho is not sitting.",
    "Junho has left her coat on the chair.", "Junho has left the room key on the table.", "Junho has left the house lights on.", "Mina sees Junho sitting.", "준호의 미소가 사라졌다.", "준호는 서 있다.", "준호는 미나가 앉아 있는 의자를 본다.", "Junho's sitting room is dark."])
def test_a_right_sentence_about_somebody_else_is_not(text):
    assert not _against(text)


def test_a_door_nobody_decided_about():
    assert _against("The front door is closed.", doors={"D1": "open"}) and not _against("The front door is open.", doors={"D1": "open"})


@pytest.mark.parametrize("text", [
    "She is in the hallway now.", "One of the men has left.", "The old man collapses.", "The woman by the window lies down.", "The front door is open.", "Junho waits.", "Mina stands over him as he lies there.",
    "아이는 방에서 나갔다.", "여자는 바닥에 누워 있다.", "미나는 그를 내려다본다."])
def test_what_is_not_surely_about_the_decided_alone_is_to_be_read(text):
    assert reading.told_of_others(text, _people(text)[2], {A}, False)


@pytest.mark.parametrize("text", ["Mina is standing.", "미나는 서 있다."])
def test_a_sentence_about_the_decided_alone_is_not_listed(text):
    assert not reading.told_of_others(text, _people(text)[2], {A}, False)
