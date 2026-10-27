"""#977 FR1-FR4, FR6: with the common-rules gate ON each in-scope template renders the block
once, at the front, with only its stage's rules, and without the stage copies it replaces.

Extended per template as the storyboard and direction-analysis wiring lands.
"""

import pytest

from app.prompts.common_rules import render_common_rules
from app.prompts.story_adaptation import (
    _build_action_script_prompt,
    _build_prompt,
    _build_reasoning_prompt,
)
from tests.common_rules_fixtures import _ADAPTED_SCENES, DIALOGUE_LINES, SOURCE


def _animation(common_rules: bool) -> str:
    return _build_prompt(
        SOURCE, "romance", "30초", "", adaptation_mode="animation",
        original_dialogue_lines=DIALOGUE_LINES, common_rules=common_rules,
    )


def _trailer(common_rules: bool) -> str:
    return _build_prompt(
        SOURCE, "romance", "30초", "", adaptation_mode="trailer",
        original_dialogue_lines=DIALOGUE_LINES, common_rules=common_rules,
    )


def _action_script(common_rules: bool) -> str:
    return _build_action_script_prompt(_ADAPTED_SCENES, "문이 닫혔다.", common_rules)


def _reasoning(common_rules: bool) -> str:
    return _build_reasoning_prompt(_ADAPTED_SCENES, common_rules)


STAGE_4 = [
    ("story_adaptation", _animation),
    ("story_adaptation", _trailer),
    ("action_script", _action_script),
    ("reasoning", _reasoning),
]


@pytest.mark.parametrize("stage,render", STAGE_4)
def test_block_is_first_and_appears_once(stage, render):
    block = render_common_rules(stage)
    prompt = render(True)
    assert prompt.startswith(block)
    assert prompt.count(block) == 1
    assert prompt.count("[공통 필수 규칙") == 1


@pytest.mark.parametrize("stage,render", STAGE_4)
def test_gate_off_has_no_block(stage, render):
    assert "[공통 필수 규칙" not in render(False)


@pytest.mark.parametrize("stage,render", STAGE_4)
def test_only_the_stage_rules_render(stage, render):
    prompt = render(True)
    # Rules 5-7 (age words, filler, visible body) are not mapped to Stage 4.
    assert "5. 나이를 드러내는" not in prompt
    assert "6. 내용 없는 수식어" not in prompt
    assert "7. 감정은 감정 단어가 아니라" not in prompt


@pytest.mark.parametrize("render", [_animation, _trailer])
def test_main_prompt_drops_the_stage_copies(render):
    off, on = render(False), render(True)
    for phrase in (
        "원작에 없는 사건은 절대 창작하지 말 것",
        "원작에 없는\n사건은 절대 창작하지 말 것",
        "등장하지 않는 캐릭터를 임의로 생성하지 마세요",
        "언어 규칙 (반드시 준수)",
        "화자 이름·ID를 대사 앞에 붙이지 마세요",
        "대사 안에 글로서리 ID",
        "화자 접두어와 글로서리 ID",
        "위 dialogue 규칙",
    ):
        assert phrase not in on, phrase
    # The OFF render still carries the copies the golden pins.
    assert "등장하지 않는 캐릭터를 임의로 생성하지 마세요" in off
    assert "언어 규칙 (반드시 준수)" in off


@pytest.mark.parametrize("render", [_animation, _trailer])
def test_subtitle_compression_is_gone(render):
    """FR3: no instruction to compress anything into a subtitle line."""
    assert "자막" not in render(True)
    assert "자막 한 줄" in render(False)


@pytest.mark.parametrize("render", [_animation, _trailer])
def test_kept_lines_still_render(render):
    on = render(True)
    assert "한 클립의 dialogue는 한 명의 화자만의 말입니다" in on
    assert "- speaker (선택)" in on
    assert "charactersFeatured: 이 클립에 등장하는 인물의 ID 목록" in on  # ID field list stays
    assert "공통 규칙 2를 지키세요" in on  # original-dialogue block points at rule 2


def test_action_script_stops_asking_for_names():
    off, on = _action_script(False), _action_script(True)
    assert "(NAME)" in off
    assert "(NAME)" not in on
    assert "클립에 없는 사건을 새로 지어내지 마세요" not in on
    assert "같은 언어로 작성하세요" not in on
    assert "- 캐릭터를 문장의 주어로 사용하세요." in on


def test_reasoning_asks_for_an_id():
    """FR6: `primary_focus` is an ID, so `_seed_focus_character` seeds IDs."""
    off, on = _reasoning(False), _reasoning(True)
    assert "가능하면 캐릭터 이름" in off
    assert "가능하면 캐릭터 이름" not in on
    assert "primary_focus: 시청자가 반드시 봐야 할 핵심 대상 (인물이면 C_ ID)" in on


def test_rules_1_to_4_render_with_the_main_prompt():
    prompt = _animation(True)
    for number in ("1. ", "2. ", "3. ", "4. "):
        assert f"\n{number}" in prompt.split("당신은 숏폼")[0]


def test_block_stays_under_the_length_cap():
    """NFR4: ~2,500 Korean characters at the largest (Storyboard)."""
    assert len(render_common_rules("storyboard")) < 2500
