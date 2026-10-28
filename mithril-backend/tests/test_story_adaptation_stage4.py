"""Stage 4 rewrite (v24): pilot rules in the animation prompt, `hold` / `difficulty_flags` on clips."""

import pytest

from app.core.hard_scene import parse_clip_difficulty_flags
from app.prompts.story_adaptation import STORY_ADAPTATION_SCHEMA, _build_prompt, _object_particle
from app.workers.handlers.story_adaptation_generation import _to_camel_case_result


def _animation(**kwargs) -> str:
    return _build_prompt("민준은 검을 놓았다.", "", "60", "", adaptation_mode="animation", **kwargs)


def test_animation_prompt_carries_the_pilot_rules() -> None:
    prompt = _animation()
    assert prompt.startswith("[공통 필수 규칙")
    assert "# 파일럿에서 추가한 조건 (영상 단계 문제 예방)" in prompt
    assert '"hold": true' in prompt
    assert '{"level": 1|2, "codes": ["A2", "B"]}' in prompt
    assert "60초 분량의 숏폼 2D 애니메이션 1편" in prompt
    assert "장르: 없음 / 추가 지시: 없음" in prompt
    assert prompt.rstrip().endswith("민준은 검을 놓았다.")


def test_trailer_prompt_is_unchanged_by_the_rewrite() -> None:
    prompt = _build_prompt("본문", "", "60", "", adaptation_mode="trailer")
    assert "파일럿에서 추가한 조건" not in prompt
    assert "숏폼 트레일러 각색 전문가" in prompt


def test_image_source_keeps_its_segment_format() -> None:
    prompt = _animation(image_to_video=True)
    assert "sourceSegmentId(ep화_c컷)" in prompt
    assert "ep{episode}_c{cut}" in prompt
    assert "seg_{episode}_{paragraph}" not in prompt


@pytest.mark.parametrize(("word", "particle"), [("30초", "를"), ("5분", "을"), ("90s", "을"), ("", "을")])
def test_object_particle(word: str, particle: str) -> None:
    assert _object_particle(word) == particle


def test_schema_has_optional_hold_and_difficulty_flags() -> None:
    clip = STORY_ADAPTATION_SCHEMA["properties"]["adapted_scenes"]["items"]["properties"]["clips"]["items"]
    assert clip["properties"]["hold"] == {"type": "BOOLEAN"}
    assert "difficulty_flags" in clip["properties"]
    assert "hold" not in clip["required"] and "difficulty_flags" not in clip["required"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ({"level": 2, "codes": []}, None),
        ({"level": 2, "codes": ["Z"]}, None),
        ({"level": 2, "codes": ["A1"]}, {"level": 1, "codes": ["A1"]}),  # level from codes, not the model
        ({"level": 1, "codes": ["e", "F"]}, {"level": 2, "codes": ["E", "F"]}),  # two level-1 codes
        ({"level": 1, "codes": ["B", "A1"]}, {"level": 2, "codes": ["A1", "B"]}),
        ({"level": 1, "codes": ["D"]}, {"level": 2, "codes": ["D"]}),
    ],
)
def test_parse_clip_difficulty_flags(raw, expected) -> None:
    assert parse_clip_difficulty_flags(raw) == expected


def test_clip_persists_hold_and_flags() -> None:
    raw = {"adapted_scenes": [{"scene_title": "t", "clips": [
        {"clip_index": 0, "action": "a", "hold": True, "difficulty_flags": {"level": 2, "codes": ["A2"]}},
        {"clip_index": 1, "action": "b"},
    ]}]}
    clips = _to_camel_case_result(raw)["adaptedScenes"][0]["clips"]
    assert clips[0]["hold"] is True and clips[0]["difficultyFlags"] == {"level": 2, "codes": ["A2"]}
    assert clips[1]["hold"] is False and clips[1]["difficultyFlags"] is None
