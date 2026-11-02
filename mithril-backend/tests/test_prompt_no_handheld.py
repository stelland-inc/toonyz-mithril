"""#969 child 5: no instruction source for a shaking camera (v1.1 bans it on every direction type)."""

import re

import pytest

from app.core.camera_choreography import (
    CAMERA_TECHNIQUES,
    OUTPUT_CAMERA_TECHNIQUES,
    build_camera_rebalance_feedback,
    CameraDistributionResult,
)
from app.core.direction_analysis_qa import evaluate_type_avoid_rules_qa
from app.core.shot_camera import select_shot_and_camera
from app.core.story_reasoning import _apply_direction
from app.prompts.direction_analysis import (
    BEATS_RULE_TEXT,
    MULTI_SHOT_RULE_TEXT,
    ROSTER_RULE_TEXT,
    STORY_MASTER_SYSTEM_PROMPT,
    VIDEO_DIRECTION_SCHEMA,
    VIDEO_MASTER_SYSTEM_PROMPT,
    build_direction_type_section,
)
from app.prompts.story_adaptation import (
    DIRECTION_PASS_SCHEMA,
    _build_direction_prompt,
    _build_direction_shot_plan_prompt,
)
from app.prompts.storyboard_clip_spec import build_translation_mode_instructions
from app.services.datasets.direction_type import DIRECTION_TYPES

# The one place the instructions may name the word: a sentence that bans it.
_BAN = re.compile(r"[^\n.]*(?:핸드헬드|흔들리는 카메라)[^\n.]*(?:금지|마세요)[^\n.]*")
_SHAKE = re.compile(r"hand-?held|shaky|핸드헬드|violent handheld", re.IGNORECASE)


def _scene():
    return {
        "sceneTitle": "t", "hookType": "climax", "directionType": "emotional",
        "clips": [{"clipIndex": 0, "action": "a", "emotionalBeat": "e", "estimatedDurationSeconds": 8}],
    }


def _rendered() -> dict[str, str]:
    all_types = set(DIRECTION_TYPES)
    return {
        "da_story_master": STORY_MASTER_SYSTEM_PROMPT,
        "da_video_master": VIDEO_MASTER_SYSTEM_PROMPT,
        "da_multi_shot": MULTI_SHOT_RULE_TEXT,
        "da_beats": BEATS_RULE_TEXT,
        "da_roster": ROSTER_RULE_TEXT,
        "da_type_section": build_direction_type_section(all_types, all_types),
        "pass_b": _build_direction_prompt([_scene()]),
        "pass_b_shot_plan": _build_direction_shot_plan_prompt([_scene()]),
        "storyboard_translation": build_translation_mode_instructions(),
        "camera_rebalance": build_camera_rebalance_feedback(
            CameraDistributionResult(total=4, max_technique="fixed", max_share=0.75, invalid_count=1, is_ok=False)
        ),
    }


@pytest.mark.parametrize("name", list(_rendered()))
def test_rendered_instruction_names_no_shaking_camera(name):
    text = _BAN.sub("", _rendered()[name])
    assert not _SHAKE.search(text), _SHAKE.search(text).group(0)


def test_pass_b_and_video_master_state_the_ban_once_in_words():
    assert _BAN.search(_build_direction_prompt([_scene()]))
    assert _BAN.search(VIDEO_MASTER_SYSTEM_PROMPT)


def test_output_vocabulary_drops_handheld_but_reading_vocabulary_keeps_it():
    assert "handheld" not in OUTPUT_CAMERA_TECHNIQUES
    assert "handheld" in CAMERA_TECHNIQUES
    assert set(OUTPUT_CAMERA_TECHNIQUES) == set(CAMERA_TECHNIQUES) - {"handheld"}


def test_da_output_enum_has_no_handheld():
    props = VIDEO_DIRECTION_SCHEMA["items"]["properties"]["video_direction"]["properties"]
    assert "handheld" not in props["camera_technique"]["enum"]


def test_pass_b_schema_and_merge_have_no_handheld():
    movement = DIRECTION_PASS_SCHEMA["properties"]["scenes"]["items"]["properties"]["movement"]["enum"]
    assert "handheld" not in movement
    scenes = [_scene()]
    _apply_direction(scenes, [{"scene_index": 0, "movement": "handheld", "clips": []}])
    assert "movement" not in scenes[0]


def test_duel_archetype_is_locked_off():
    scene = {"directionArchetype": "duel"}
    assert select_shot_and_camera({"estimatedDurationSeconds": 10}, scene, 0, 1) == ("medium_close_up", "static")


def test_legacy_descriptions_get_the_fast_move_sentence():
    assert "whip pan" in VIDEO_MASTER_SYSTEM_PROMPT


# --- QA scans the style line (FR9) ---------------------------------------------------------

def _doc(**kw):
    base = {
        "directionType": "emotional", "cameraTechnique": "fixed", "cameraMove": "locked-off",
        "lightingNotes": "soft window light", "styleMood": "quiet, locked-off stillness",
        "beats": [{"t": 0, "action": "she looks up"}], "avoid": ["camera shake"],
    }
    base.update(kw)
    return base


def test_qa_warns_on_shake_in_style_mood():
    item = evaluate_type_avoid_rules_qa([_doc(styleMood="gritty, handheld urgency")])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["rule"] == "shake_or_flicker"


def test_qa_still_ignores_the_avoid_list_and_clean_style():
    assert evaluate_type_avoid_rules_qa([_doc()]).status == "pass"
