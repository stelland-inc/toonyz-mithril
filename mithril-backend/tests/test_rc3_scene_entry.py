"""Audit G8 (2026-12-19): the first shot of a scene, Direction's entry state against the staged start (warnings only)."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_scene_entry as scene_entry
from app.core import rc3_step45_consistency as gate
from tests.test_cd109_step4_gate import (  # noqa: F401 - a fixture
    _doc,
    _facts,
    _job,
    _person,
    _run,
    registered,
)

NAMES = {"C_A": "민아", "C_B": "준호", "C_X": "은호"}


def _who(ref, **kw):
    return {**_person("x", "in the room"), "ref": ref, "name": NAMES[ref], **kw}


def _check(entry_state, *people, names=NAMES):
    doc = _doc(("S1", {}, {"entry_state": entry_state}))
    return [f["code"] for f in scene_entry.check(doc, [_facts("S1", people=list(people))], names)]


@pytest.mark.parametrize(("said", "staged", "expected"), [
    ("민아가 의자에 앉아 있다.", "standing", [scene_entry.POSTURE]), ("민아가 의자에 앉아 있다.", "sitting", []),
    ("민아가 문 앞에 서 있다.", "walking", []), ("Mina is lying on the bed.", "sitting", [scene_entry.POSTURE]),
    ("민아가 무릎을 꿇은 채 숨을 고른다.", "standing", [scene_entry.POSTURE]), ("민아가 문에서 있던 일을 떠올린다.", "sitting", []),
    ("민아는 아직 앉아 있지 않다.", "standing", []), ("민아가 창밖을 본다.", "lying", []),
    ("민아가 앉은 자리에서 일어선 순간.", "lying", []),  # two postures in one clause
])
def test_the_posture_at_the_opening(said, staged, expected):
    assert _check(said, _who("C_A", posture=staged)) == expected


@pytest.mark.parametrize(("said", "holding", "expected"), [
    ("민아가 오른손에 편지를 들고 있다.", [], [scene_entry.HOLDING]), ("민아가 편지를 꼭 쥔 채 기다린다.", ["a letter"], []),
    ("민아가 고개를 들고 준비한다.", [], []), ("민아가 주먹을 쥐고 있다.", [], []), ("민아는 빈손이다.", ["a letter"], [scene_entry.HOLDING]),
    ("Holding a letter.", [], [scene_entry.HOLDING]), ("Holding her breath.", [], []),
])
def test_what_is_in_hand_at_the_opening(said, holding, expected):
    assert _check(said, _who("C_A", holding=holding)) == expected


def test_a_person_staging_does_not_have_is_named():
    two = (_who("C_A"), _who("C_B"))
    assert _check("은호가 창가에 서 있다.", *two) == [scene_entry.ABSENT]
    assert _check("은호의 목소리가 들린다.", *two) == []  # only heard
    assert _check("준호가 창가에 서 있다.", *two) == []


def test_a_clause_about_two_people_or_nobody_in_particular_is_not_compared():
    two = (_who("C_A"), _who("C_B"))
    assert _check("민아가 준호 옆에 앉아 있다.", *two) == []
    assert _check("의자에 앉아 있다.", *two) == []
    assert _check("민아는 서 있고 놀란다, 준호는 앉아 있다.", *two) == [scene_entry.POSTURE]


def test_only_the_first_shot_of_a_scene_is_read_and_the_finding_is_a_warning_with_both_sides():
    doc = _doc(("S1", {}, {"entry_state": "민아가 앉아 있다."}), ("S2", {}, {"entry_state": "민아가 앉아 있다."}))
    facts = [_facts("S1", people=[_who("C_A")]), _facts("S2", people=[_who("C_A")])]
    before = copy.deepcopy((doc, facts))
    (finding,) = scene_entry.check(doc, facts, NAMES)
    assert (finding["shot_id"], finding["level"]) == ("S1", gate.WARNING)
    assert [f["path"] for f in finding["fields"]] == ["direction.shots[0].entry_state",
                                                       "shot_facts[0].start_frame.in_frame[0].posture"]
    assert gate.error_codes([finding]) == [] and (doc, facts) == before
    assert scene_entry.check(doc, [], NAMES) == [] and scene_entry.check(None, None) == []


@pytest.mark.asyncio
async def test_the_storyboard_records_it_and_goes_on(monkeypatch, registered):  # noqa: F811
    state = _job(monkeypatch, True)
    shots = state.runs.direction["direction"]["shots"]
    for shot in shots:
        shot["entry_state"] = "Mina is kneeling, and Jun is kneeling."
    result = await _run()
    assert result["check_errors"] == [] and len(state.sent) == 1  # a warning: 05 still runs
    record = next(w for w in state.runs.writes if "storyboard" in w)["consistency"]
    found = [f for f in record["before"] if f["code"] == scene_entry.POSTURE]
    first = {s["scene_id"]: s["shot_id"] for s in reversed(shots)}
    assert found and {f["shot_id"] for f in found} <= set(first.values()) and record["passed"] is True


@pytest.mark.asyncio
async def test_an_error_in_the_check_never_costs_the_storyboard(monkeypatch, registered):  # noqa: F811
    state = _job(monkeypatch, True)
    monkeypatch.setattr(scene_entry, "check", lambda *a: 1 / 0)
    assert (await _run())["check_errors"] == [] and len(state.sent) == 1
