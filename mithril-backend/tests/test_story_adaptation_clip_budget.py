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


def test_animation_states_the_budget_as_a_rule() -> None:
    # Stage 4 v24: the animation prompt states the cap as a formula, not computed numbers.
    prompt = _build_prompt("민준은 검을 놓았다.", "", "30", "", adaptation_mode="animation")
    assert "클립 예산 (엄격 준수)" not in prompt
    assert "전체 합계는 30초를 넘지 마" in prompt
    assert "최대 (목표 초 ÷ 5)개, 권장 (목표 초 ÷ 7.5)개" in prompt


def test_trailer_carries_the_computed_budget() -> None:
    prompt = _build_prompt("민준은 검을 놓았다.", "", "30", "", adaptation_mode="trailer")
    assert "목표 영상 길이: 30\n클립 예산 (엄격 준수)" in prompt
    assert "최대 6개" in prompt


# #910 — start-to-end coverage rule is animation-only; the budget line reaches both modes.
def test_budget_line_compresses_evenly_and_never_cuts_the_tail() -> None:
    line = _build_clip_budget_line("90")
    assert "씬 수를 줄이고" not in line
    assert "전체에 걸쳐 고르게" in line
    assert "통째로 빼지 마세요" in line


def test_animation_prompt_has_full_range_rule() -> None:
    prompt = _build_prompt("민준은 검을 놓았다.", "", "90", "", adaptation_mode="animation")
    assert "원작 처음부터 끝까지 다뤄" in prompt
    assert "뒷부분을 다음 편으로 미루지 말고" in prompt


def test_trailer_prompt_has_no_full_range_rule() -> None:
    # A trailer may leave parts of the source out: neither the rule nor the budget line's
    # "never drop a stretch" sentence may reach it (it would contradict 결말을 직접 보여주지 말고).
    prompt = _build_prompt("민준은 검을 놓았다.", "", "90", "", adaptation_mode="trailer")
    assert "전체 범위 각색" not in prompt
    assert "후속편" not in prompt
    assert "통째로 빼지" not in prompt
    assert "전체에 걸쳐 고르게" not in prompt
    assert "씬 수를 줄이고 merge·compress·omit으로 압축하세요" in prompt


def test_animation_prompt_compresses_evenly() -> None:
    prompt = _build_prompt("민준은 검을 놓았다.", "", "90", "", adaptation_mode="animation")
    assert "시간이 모자라면 전체를 고르게 줄여" in prompt
    assert "씬 수를 줄이고 merge" not in prompt


def test_full_range_rule_asks_for_coverage_not_scene_order() -> None:
    # The opening hook moves a late beat to the front; the rule must not pin the last scene.
    prompt = _build_prompt("민준은 검을 놓았다.", "", "90", "", adaptation_mode="animation")
    assert "원작 처음부터 끝까지 다뤄" in prompt
    assert "마지막 씬은 원작의 마지막 구간에서 가져와야" not in prompt


def test_novel_excerpt_instruction_keeps_id_tags() -> None:
    # #908: excerpts that rewrite C_ tags as names cannot be located by the coverage check.
    prompt = _build_prompt("C_MINJUN_ADULT은 검을 놓았다.", "", "90", "")
    assert "태그 그대로 인용하세요" in prompt


def test_every_interpolated_constant_is_hashed() -> None:
    # A module constant a builder interpolates by name is invisible to getsource(), so it
    # must be in _hash_extra by value or an edit to it ships unversioned (#910).
    import inspect
    import re

    from app.prompts import story_adaptation as module

    names = set()
    for builder in (module._build_animation_prompt, module._build_trailer_prompt):
        names |= set(re.findall(r"\b(_[A-Z][A-Z0-9_]*_INSTRUCTION[A-Z0-9_]*)\b", inspect.getsource(builder)))
    assert names, "expected the builders to interpolate instruction constants"
    hashed = module.ACTIVE_STORY_ADAPTATION_PROMPT._hash_extra
    missing = sorted(n for n in names if getattr(module, n) not in hashed)
    assert not missing, f"not in _hash_extra: {missing}"
