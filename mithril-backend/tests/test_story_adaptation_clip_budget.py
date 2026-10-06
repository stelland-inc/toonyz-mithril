"""Clip budget line in the Stage 05 adaptation prompt.

Rebalancing can only shorten clips, never drop them, so a plan with more clips than
`target // 5` can never reach its target. The prompt states that ceiling as a number.
"""

import pytest

from app.prompts.story_adaptation import _build_clip_budget_line, _build_prompt


@pytest.mark.parametrize(
    "target, max_clips, recommended",
    [("30", 6, 4), ("90", 18, 11), ("5분", 60, 38), ("1:30", 18, 11)],
)
def test_budget_derives_from_target(target: str, max_clips: int, recommended: int) -> None:
    line = _build_clip_budget_line(target)
    assert f"최대 {max_clips}개" in line
    assert f"{recommended}개 내외" in line


@pytest.mark.parametrize("target", ["", "abc", "0"])
def test_unparseable_target_renders_nothing(target: str) -> None:
    assert _build_clip_budget_line(target) == ""


@pytest.mark.parametrize("mode", ["animation", "trailer"])
def test_both_prompt_modes_carry_the_budget(mode: str) -> None:
    prompt = _build_prompt("민준은 검을 놓았다.", "", "30", "", adaptation_mode=mode)
    assert "목표 영상 길이: 30\n클립 예산 (엄격 준수)" in prompt
    assert "최대 6개" in prompt
