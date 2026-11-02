"""The clip budget line caps scenes as well as clips (a 30s Claude run planned 4 scenes, 12 clips)."""

import pytest

from app.prompts.story_adaptation import _build_clip_budget_line


def _scene_cap(text: str) -> int:
    return int(text.split("씬 수는 최대 ")[1].split("개입니다")[0])


@pytest.mark.parametrize(("target", "clips", "animation_scenes", "trailer_scenes"), [
    ("30초", 6, 3, 3),
    ("1분", 12, 6, 6),
    ("5분", 60, 30, 30),
    ("10초", 2, 1, 1),
    ("5초", 1, 1, 1),
])
def test_scene_cap_follows_the_clip_cap(target, clips, animation_scenes, trailer_scenes):
    animation = _build_clip_budget_line(target)
    trailer = _build_clip_budget_line(target, "trailer")
    assert f"최대 {clips}개입니다" in animation
    assert _scene_cap(animation) == animation_scenes
    assert _scene_cap(trailer) == trailer_scenes


@pytest.mark.parametrize("target", ["30초", "1분", "5분"])
def test_the_minimum_clips_per_scene_fit_under_the_cap(target):
    """The cap it states must be reachable: hook scene 1 clip, every other scene 2."""
    text = _build_clip_budget_line(target)
    clips = int(text.split("전체 클립 수(모든 씬 합계)는 최대 ")[1].split("개")[0])
    assert 1 + 2 * (_scene_cap(text) - 1) <= clips
    assert 1 + 2 * _scene_cap(text) > clips  # and one more scene would not fit


def test_the_hook_exception_is_animation_only():
    assert "오프닝 훅 씬은 1개라 제외" in _build_clip_budget_line("30초")
    assert "오프닝 훅" not in _build_clip_budget_line("30초", "trailer").split("씬 수는 최대")[1]


def test_it_asks_for_the_total_before_the_scenes_and_a_final_sum():
    text = _build_clip_budget_line("30초")
    assert "씬을 나누기 전에 클립 총량 6개 이하를 먼저 정하고" in text
    assert "모든 씬의 클립 수를 합산해 6개 이하인지 확인" in text


def test_no_target_means_no_line():
    assert _build_clip_budget_line("") == ""
