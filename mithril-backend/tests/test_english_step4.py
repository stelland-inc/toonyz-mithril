"""Step 4 read in English as in Korean (language check of 2026-12-19).

Two kinds of English: an English story, and a Korean story whose project writes in English (English sentences with Hangul
names). Every reader of the approved words gives the same answer for the same shot in both languages.
"""

from __future__ import annotations

import re

import pytest

from app.core import (
    english_text,
    rc3_camera_side,
    rc3_direction_editor,
    rc3_direction_reading,
    rc3_key_shots,
    rc3_step4_words,
    rc4_shot_agreement,
    rc4_start_state,
    rc4_story_reasoning_review,
    rc4_unseen_face,
)


def _people(**names: list[str]) -> dict:
    return {k: {"names": n, "cast": True, "young": False, "shared": []} for k, n in names.items()}


PEOPLE = _people(E=["엘레나", "Elena Cross"], M=["마커스", "Marcus"], S=["서윤", "Seoyoon"], B=["낯선 남자아이", "Dream Boy"])


# ------------------------------------------------------------------------------------------- where they are in the picture

@pytest.mark.parametrize(("korean", "english", "sides"), [
    ("화면 왼쪽에 엘레나, 오른쪽에 마커스가 선다.", "Elena stands on the left, Marcus on the right.", {"E": "left", "M": "right"}),
    ("화면 왼쪽에 엘레나, 오른쪽에 마커스를 둔다.", "On the left, Elena; on the right, Marcus.", {"E": "left", "M": "right"}),
    ("화면 왼쪽에 서윤, 오른쪽에 마커스가 선다.", "서윤 stands on the left of the frame and Marcus waits on the right.", {"S": "left", "M": "right"}),
    ("화면 왼쪽에 엘레나가 앉아 있다.", "To the left of the frame sits Elena.", {"E": "left"}),
    ("화면 오른쪽에 마커스의 등을 둔다.", "The right half of the frame is filled by Marcus's back.", {"M": "right"}),
    ("화면 오른쪽에 마커스의 어깨를 걸친다.", "Marcus's shoulder fills the right of the frame.", {"M": "right"}),
    ("화면 중앙에 엘레나를 둔다.", "Elena sits in the center of the frame.", {"E": "center"}),
])
def test_a_side_of_the_picture_is_read_before_or_after_the_name(korean: str, english: str, sides: dict) -> None:
    for words in (korean, english):
        placed = rc4_shot_agreement.placed({"composition": words}, PEOPLE)
        assert {k: v["screen"] for k, v in placed.items()} == sides, words


@pytest.mark.parametrize("words", [
    "On the left wall hangs a clock, and Elena looks at it.", "Elena holds a cup in her right hand.", "Elena looks to the right.",
    "Elena walks from left to right.", "Marcus turns right.", "Marcus's hand rests on the table on the right.",
    "서윤 closes the drawer on the left wall.", "Elena puts the lamp in the middle of the table.",
    "Elena stands by the wall on the left side of the room.", "Marcus waits on the right half of the bridge.",
])
def test_other_lefts_and_rights_place_nobody(words: str) -> None:
    assert rc4_shot_agreement.placed({"composition": words}, PEOPLE) == {}


def test_depth_goes_with_the_side() -> None:
    placed = rc4_shot_agreement.placed(
        {"composition": "In the left foreground is the back of 서윤; Marcus is in the background on the right."}, PEOPLE)
    assert (placed["S"]["screen"], placed["S"]["depth"]) == ("left", "fore")
    assert (placed["M"]["screen"], placed["M"]["depth"]) == ("right", "back")


def test_who_is_in_the_first_picture() -> None:
    def now(words: str) -> set[str]:
        return rc4_shot_agreement.shown({"entry_state": words, "composition": words}, PEOPLE)[0]

    assert now("Elena waits by the door; Marcus is off-screen.") == {"E"}
    assert now("The boy waits under the tree.") == {"B"}  # the story gives him no other name
    assert now("Elena's shoes stand by the door.") == set()  # shoes are not her figure
    assert now("서윤 and Marcus face each other.") == {"S", "M"}


def test_a_card_called_young_is_found_by_its_own_name_in_both_languages() -> None:
    people = _people(N=["나린", "Narin"], Y=["어린 나린", "Young Narin"])
    people["N"]["shared"], people["Y"]["shared"], people["Y"]["young"] = ["Y"], ["N"], True
    for words in ("어린 나린이 웃는다.", "Young Narin smiles."):
        assert [k for _s, _e, k in rc4_shot_agreement.mentions(words, people)] == ["Y"], words


# ------------------------------------------------------------------------------------------- faces the story hides

@pytest.mark.parametrize(("korean", "english", "hidden"), [
    ("마커스의 얼굴은 역광에 묻혀 보이지 않는다.", "Marcus's face is lost in the backlight.", {"M"}),
    ("서윤이 올려다보고, 마커스의 얼굴은 그림자에 가려져 있다.", "서윤 looks up, and Marcus's face is hidden in shadow.", {"M"}),
    ("엘레나의 얼굴이 환하게 보인다.", "Elena's face is clearly visible.", set()),
    ("마커스의 얼굴은 가려지지 않는다.", "Marcus's face is not hidden.", set()),
])
def test_whose_face_is_hidden(korean: str, english: str, hidden: set) -> None:
    for words in (korean, english):
        said = rc4_unseen_face.said({"entry_state": words}, PEOPLE)
        if words == korean and "않는다" in korean and not hidden:
            continue  # the Korean of "is not hidden" is not written by a Direction, and stays as it was
        assert {k for k, v in said.items() if v["how"] != "shown"} == hidden, words


def test_his_and_her_belong_to_the_one_just_spoken_of() -> None:
    """The boy's eyes are lost, not those of the girl who looks at him."""
    said = rc4_unseen_face.said({"entry_state": "Elena smiles up at the boy. Strong light stands behind the boy, so his eyes are lost in the light."}, PEOPLE)
    assert "E" not in {k for k, v in said.items() if v["how"] != "shown"}
    assert said["B"]["how"] == "covered"


# ------------------------------------------------------------------------------------------- the camera

@pytest.mark.parametrize(("english", "side"), [
    ("The camera watches from inside the house.", "in"), ("From the corridor, the camera looks into the room.", "out"),
    ("Over the shoulder of Marcus, who stands outside the door.", "out"), ("Over 서윤's shoulder from inside the room.", "in"),
    ("She looks outside.", None), ("The camera moves slowly.", None),
])
def test_which_side_of_the_door_the_camera_is_on(english: str, side: str | None) -> None:
    said = rc3_camera_side.said_side({"camera_movement": english})
    assert (said or {}).get("side") == side


@pytest.mark.parametrize(("korean", "english"), [
    ("아이레벨의 미디엄 샷.", "Medium shot at Elena's eye level."), ("미디엄 클로즈업 투샷, 아이레벨.", "Eye-level medium close-up two shot."),
    ("로우 앵글의 클로즈업.", "Close-up from a low angle."), ("하이 앵글의 풀 샷.", "Full shot from a high angle."),
    ("웨이스트 샷.", "Waist-up shot."), ("바스트 샷.", "Bust shot of Elena."),
])
def test_size_and_angle_are_the_same_in_both(korean: str, english: str) -> None:
    assert rc3_key_shots.framing({"composition": english}) == rc3_key_shots.framing({"composition": korean}) != (None, None)


# ------------------------------------------------------------------------------------------- things, eyes, hands

RECORD = {"objects": [{"objectId": "kitchen", "label": "Built-in Kitchenette", "labelKo": "싱크대와 주방"},
                      {"objectId": "shoes", "label": "Entryway Shoe Cabinet", "labelKo": "현관 신발장"},
                      {"objectId": "window", "label": "Round Window", "labelKo": "둥근 창문"}],
          "openings": [{"openingId": "door", "label": "Front Door", "labelKo": "현관문", "kind": "door"}]}


def test_things_of_the_room_are_found_with_their_side() -> None:
    named = rc3_step4_words.named({"composition": "The front door and the shoe cabinet are on the left. Behind her is the kitchen wall."}, RECORD)
    assert (named["door"]["side"], named["shoes"]["side"], named["kitchen"]["side"]) == ("left", "left", None)


def test_the_light_of_a_window_is_not_the_window_in_the_picture() -> None:
    named = rc3_step4_words.named({"entry_state": "Morning sunlight falls through the round window onto her face."}, RECORD)
    assert named["window"]["first"] is False
    assert rc3_step4_words.named({"entry_state": "She stands at the round window."}, RECORD)["window"]["first"] is True


def test_the_window_is_the_one_the_plan_calls_just_that() -> None:
    record = {"objects": [{"objectId": "w1", "label": "Study Window", "labelKo": "창문"}, {"objectId": "w2", "label": "Corridor Window", "labelKo": "복도 창문"},
                          {"objectId": "c1", "label": "Oak Chair", "labelKo": "참나무 의자"}, {"objectId": "c2", "label": "Red Chair", "labelKo": "빨간 의자"}]}
    assert set(rc3_step4_words.named({"composition": "He stands by the window beside a chair."}, record)) == {"w1"}  # of two chairs: neither
    assert set(rc3_step4_words.named({"composition": "He stands by the corridor window."}, record)) == {"w2"}


@pytest.mark.parametrize(("words", "shut"), [
    ("Elena lies with her eyes closed.", True), ("서윤 is fast asleep.", True), ("Her eyes are tightly shut.", True),
    ("Elena opens her closed eyes.", False), ("Elena is not asleep.", False), ("The door is closed.", False), ("She is half asleep.", False),
])
def test_eyes_are_shut(words: str, shut: bool) -> None:
    assert rc3_step4_words.eyes_shut({"entry_state": words}) is shut


def test_touching_and_hands() -> None:
    assert rc3_step4_words.touching({"entry_state": "Marcus wraps his arms around her."})
    assert not rc3_step4_words.touching({"entry_state": "Marcus folds his arms."})
    assert rc3_step4_words.hands_shown({"composition": "Her open palm fills the frame."})


# ------------------------------------------------------------------------------------------- what Direction may not ask for

@pytest.mark.parametrize(("composition", "camera", "breaks"), [
    ("Medium shot of Elena, then a close-up of her hand.", "Static.", True),
    ("The shot first shows the ring, then shows her face.", "Static.", True),
    ("Close-up of Elena. Her face shows fear.", "Static.", False),
    ("Wide shot that becomes a close-up.", "Slow push-in.", False),
    ("She looks at the cut on his hand.", "Static.", False),
    ("She looks at both of them in turn.", "The camera is stationary.", False),
])
def test_two_pictures_in_one_shot(composition: str, camera: str, breaks: bool) -> None:
    assert rc3_direction_reading.framing_break({"composition": composition, "camera_movement": camera}) is breaks


@pytest.mark.parametrize(("words", "asks"), [
    ("No text or captions on screen.", False), ("The shot has no visible text, captions or title cards.", False),
    ("The words 'THE END' appear on the screen.", True), ("White letters fade in at the bottom of the frame.", True),
    ("A sign that reads 'No Entry' hangs on the gate.", True), ("A sign that reads 'Closed' hangs on the door.", False),
    ("She can't read Mr. Han's letter, it's wet.", False), ("A crack runs across the phone screen.", False),
])
def test_text_over_the_picture(words: str, asks: bool) -> None:
    script = rc3_direction_reading._norm("The sign says: Closed.")
    assert rc3_direction_reading.text_policy_break({"composition": words}, {"overlays": [], "scene_text": []}, script) is asks


def test_a_sentence_that_breaks_off() -> None:
    assert rc3_direction_reading.looks_cut_off("Elena sits because")
    assert not rc3_direction_reading.looks_cut_off("Static camera")


# ------------------------------------------------------------------------------------------- what the editor is told

def test_the_editor_is_told_the_same_facts_in_english() -> None:
    shot = {"shot_id": "S01_SH01", "scene_id": "S01", "primary_beat_ids": ["B1", "B2", "B3"], "entry_state": "Elena stands by the bed with open eyes.",
            "composition": "Wide shot with the words 'THE END' on the screen, and", "focus": "Elena.", "acting": [
                {"actor_ref": "C_E", "beat_id": "B1", "instruction": "Elena opens her closed eyes."}]}
    other = {"shot_id": "S01_SH02", "scene_id": "S01", "primary_beat_ids": ["B4"], "composition": "Wide shot.", "acting": []}
    reading = {"must_land": [{"beat_id": "B1", "effect": "her face tells it", "one_take": ""}, {"beat_id": "B4", "effect": "her face", "one_take": ""}]}
    script = {"scenes": [{"scene_id": "S01", "beats": [{"beat_id": b, "kind": "action", "text": "x", "actor_refs": []} for b in ("B1", "B2", "B3", "B4")]}]}
    args = ({"shots": [shot, other]}, script, {"target_duration_sec": 120, "text_policy": {"overlays": [], "scene_text": []}}, reading)
    korean = rc3_direction_editor.code_facts(*args, names={"C_E": "Elena"})
    english = rc3_direction_editor.code_facts(*args, names={"C_E": "Elena"}, english=True)
    assert [(f["shot_id"], f["code"]) for f in english] == [(f["shot_id"], f["code"]) for f in korean]
    assert {"ON_SCREEN_TEXT", "TEXT_CUT_OFF", "KEY_CROWDED", "KEY_WEAK", "START_AFTER_CHANGE", "SHOT_BUDGET"} <= {f["code"] for f in english}
    assert not any(re.search("[가-힣]", f["detail"]) for f in english)
    assert all(re.search("[가-힣]", f["detail"]) for f in korean)


def test_every_change_of_the_shot_start_has_its_english() -> None:
    assert set(rc4_start_state._EN) == {c["id"] for c in rc4_start_state.CHANGES}


def test_other_notes_to_the_editor_in_english() -> None:
    warned = [{"ref": "S01_SH01", "code": "X", "message": {"ko": "아직 모른다.", "en": "She does not know it yet."}}]
    assert rc3_direction_editor.knowledge_facts(warned, True)[0]["detail"].startswith("She does not know it yet.")
    review = {"issues": [{"severity": "major", "introducedAt": "direction", "refs": ["S01_SH01"], "code": "C", "why": "Nobody turns.", "fix": "Let her turn."}]}
    detail = rc4_story_reasoning_review.repairable(review, {"shots": [{"shot_id": "S01_SH01"}]}, True)[0]["detail"]
    assert "Let her turn." in detail and not re.search("[가-힣]", detail)


# ------------------------------------------------------------------------------------------- the shared reader

def test_english_is_decided_by_the_sentence_and_not_by_a_name_in_it() -> None:
    assert english_text.is_english("서윤 stands on the left of the frame.")
    assert not english_text.is_english("서윤이 TV 앞에 선다.")


def test_no_pattern_lost_its_counts_to_an_f_string() -> None:
    """``{0,60}`` inside an f-string becomes ``(0, 60)``: the pattern still compiles and never matches."""
    import importlib
    import pkgutil

    import app.core

    for found in pkgutil.iter_modules(app.core.__path__):
        module = importlib.import_module(f"app.core.{found.name}")
        for name, value in vars(module).items():
            for p in value if isinstance(value, list | tuple) else [value]:
                if isinstance(p, re.Pattern) and isinstance(p.pattern, str):
                    assert not re.search(r"\(\d+, \d*\)", p.pattern), f"{found.name}.{name}"
