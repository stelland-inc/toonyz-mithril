"""Audit G4, G5 and G6 (2026-12-19): the moments that must land get a shot of their own weight, the editor is told when
one does not, and the storyboard (05) is told which shots carry them. No provider call."""

from __future__ import annotations

import copy
import json

import pytest

from app.core import rc3_direction_editor as editor
from app.core import rc3_key_shots as key_shots
from app.prompts import rc4_shot_intent
from app.prompts.rc3_templates import storyboard_template
from app.workers.handlers import rc3_storyboard_generation as storyboard_handler
from tests.test_rc3_storyboard_handler import (  # noqa: F401 - env is a fixture
    _process,
    env,
    frames_reply,
)


def _shot(shot_id, composition, beats=(), scene="S1"):
    return {"shot_id": shot_id, "scene_id": scene, "primary_beat_ids": list(beats), "composition": composition}


def _reading(*moments, scenes=(), shots=()):
    return {"must_land": [{"beat_id": b, "effect": e, "withhold": w, "one_take": "고정된 화면"} for b, e, w in moments],
            "scenes": list(scenes), "shots": list(shots)}


# --- the framing Direction's words say -----------------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "expected"), [
    ("Medium close-up, eye level, the door behind her.", (2, 0)), ("Low-angle wide shot of the yard.", (6, -1)),
    ("민아의 얼굴 클로즈업, 로우 앵글.", (1, -1)), ("익스트림 클로즈업으로 젖은 눈.", (0, None)),
    ("미디엄 클로즈업, 눈높이.", (2, 0)), ("바스트 샷.", (2, None)), ("현관 전체가 보이는 풀샷, 부감.", (5, 1)),
    ("와이드 샷, 하이 앵글.", (6, 1)), ("미디엄 투 샷.", (3, None)), ("미디엄 풀샷.", (4, None)),
    ("클로즈업이 아닌 미디엄 샷.", (3, None)), ("풀샷 대신 클로즈업.", (1, None)),
    ("두 사람이 문가에 서 있다.", (None, None)), ("와이드 샷에서 클로즈업으로.", (None, None)), (None, (None, None)),
])
def test_the_size_and_angle_are_read_only_when_said_once(text, expected):
    assert key_shots.framing({"composition": text}) == expected


# --- KEY_WEAK --------------------------------------------------------------------------------------------------------------


def _weak(shots, *moments):
    return [(f["shot_id"], f["code"]) for f in key_shots.weak({"shots": shots}, _reading(*moments))]


def test_a_moment_framed_like_the_shot_before_it_is_weak():
    shots = [_shot("A", "미디엄 샷, 눈높이.", ["B1"]), _shot("B", "미디엄 샷, 눈높이.", ["B2"])]
    assert _weak(shots, ("B2", "진실이 드러난다", "")) == [("B", key_shots.KEY_WEAK)]
    assert _weak(shots, ("B1", "진실이 드러난다", "")) == []  # nothing before it
    assert _weak(shots) == []  # no moment that must land
    for other in ("클로즈업, 눈높이.", "미디엄 샷, 로우 앵글.", "두 사람이 마주 본다."):
        assert _weak([shots[0], _shot("B", other, ["B2"])], ("B2", "진실이 드러난다", "")) == [], other
    assert _weak([shots[0], _shot("B", "미디엄 샷, 눈높이.", ["B2"], scene="S2")], ("B2", "x", "")) == []  # a new scene


def test_a_moment_on_a_face_is_weak_in_a_shot_too_wide_to_read_it():
    wide, medium = _shot("A", "풀샷.", ["B1"]), _shot("A", "미디엄 샷.", ["B1"])
    assert _weak([wide], ("B1", "그녀의 표정에서 배신감을 읽는다", "")) == [("A", key_shots.KEY_WEAK)]
    assert _weak([wide], ("B1", "a door nobody can open", "")) == []
    assert _weak([medium], ("B1", "그녀의 표정에서 배신감을 읽는다", "")) == []


def test_one_fact_per_shot_and_the_editor_is_told_it():
    shots = [_shot("A", "풀샷.", ["B1"]), _shot("B", "풀샷.", ["B2", "B3"])]
    reading = _reading(("B2", "얼굴이 굳는다", ""), ("B3", "눈물이 고인다", ""))
    facts = key_shots.weak({"shots": shots}, reading)
    assert len(facts) == 1 and "B2, B3" in facts[0]["detail"] and "너무 넓다" in facts[0]["detail"] and "같아" in facts[0]["detail"]
    script = {"scenes": [{"scene_id": "S1", "beats": []}]}
    assert facts[0] in editor.code_facts({"shots": shots}, script, None, reading)
    assert key_shots.KEY_WEAK not in [f["code"] for f in editor.code_facts({"shots": shots}, script, None, None)]


def test_a_continuity_finding_becomes_a_fact_of_its_shot():
    found = [{"code": "KNOWLEDGE_BEFORE_LEARNED", "ref": "S1_SH01", "message": {"ko": "아직 모르는 사실.", "en": "x"}}]
    (fact,) = editor.knowledge_facts(found)
    assert (fact["shot_id"], fact["code"]) == ("S1_SH01", "KNOWLEDGE_BEFORE_LEARNED")
    assert fact["detail"].startswith("아직 모르는 사실.")


# --- shot_intent ----------------------------------------------------------------------------------------------------------


DOC = {
    "direction": {"shots": [_shot("A", "x", ["B1"]), _shot("B", "x", ["B2"]), _shot("C", "x", ["B3"], scene="S2")]},
    "reading": _reading(("B2", "문밖의 남자를 본다", "남자의 얼굴"), scenes=[{"scene_id": "S1", "tension": 4}],
                        shots=[{"shot_id": "B", "take": {"path": "fixed", "reason": "문틈만 보이게", "faces_seen": []}}]),
}


def test_each_shot_says_what_it_must_do_and_the_shot_before_a_moment_what_not_to_show():
    before = copy.deepcopy(DOC)
    assert key_shots.shot_intent(DOC) == [
        {"shot_id": "A", "key": False, "tension": 4, "hold_back": "남자의 얼굴"},
        {"shot_id": "B", "key": True, "effect": "문밖의 남자를 본다", "tension": 4, "camera_reason": "문틈만 보이게"},
        {"shot_id": "C", "key": False}]
    assert DOC == before


@pytest.mark.parametrize("doc", [None, {}, {**DOC, "reading": None}, {**DOC, "reading": {"version": 3, "shots": []}}])
def test_a_direction_with_no_moments_sends_nothing(doc):
    assert key_shots.shot_intent(doc) == []


def test_the_block_is_last_and_has_its_own_id_and_hash():
    base = storyboard_template(False)
    made = rc4_shot_intent.storyboard(base)
    assert made.render() == base.render() + "\n\n" + rc4_shot_intent.RC4_SHOT_INTENT_RULES
    assert made.id == f"{base.id}_intent" and made.content_hash != base.content_hash
    assert rc4_shot_intent.storyboard(base) is made


@pytest.mark.asyncio
@pytest.mark.parametrize(("on", "read"), [(True, True), (False, True), (True, False)])
async def test_05_is_sent_the_moments_only_with_the_switch_and_a_reading(env, monkeypatch, on, read):  # noqa: F811
    direction = env.runs.direction
    first = direction["direction"]["shots"][0]
    if read:
        direction["reading"] = _reading((first["primary_beat_ids"][0], "숨이 멎는다", ""))
    monkeypatch.setattr(storyboard_handler.settings, "rc4_shot_intent_enabled", on)
    await _process(env, [frames_reply()])
    (call,) = env.provider.calls
    sent = json.loads(call["prompt"])
    if on and read:
        assert list(sent)[-1] == key_shots.FIELD and sent[key_shots.FIELD][0]["effect"] == "숨이 멎는다" and sent[key_shots.FIELD][0]["key"]
        assert call["system_instruction"].endswith(rc4_shot_intent.RC4_SHOT_INTENT_RULES)
    else:
        assert key_shots.FIELD not in sent and "shot_intent" not in call["system_instruction"]
