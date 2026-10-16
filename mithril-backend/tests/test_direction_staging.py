import pytest

from app.prompts.direction_staging import build_direction_staging_block
from app.prompts.story_adaptation import _build_prompt


def test_work_type_rules_are_injected_in_full():
    block = build_direction_staging_block("romance")
    assert "연출 유형은 emotional" in block
    assert "고백·폭로·이별 통보 대사 뒤에는 상대 반응 클립 1개 이상" in block
    assert "감정 정점 클립은 대사 없이" in block


def test_lean_types_are_borrowable_but_work_type_is_not_repeated():
    emotional = build_direction_staging_block("romance")
    assert "임팩트 뒤에는 맞은 쪽 반응" in emotional  # action borrowed
    assert emotional.count("고백·폭로·이별 통보 대사 뒤에는") == 1  # emotional not re-borrowed

    action = build_direction_staging_block("action")
    assert "한 클립에 여러 동작 연결 금지" in action
    assert "romance_tension" in action  # emotional borrowed


def test_unmapped_or_missing_genre_resolves_to_default():
    for genre in ("", None, "unheard-of"):
        assert "연출 유형은 default" in build_direction_staging_block(genre)


def test_psychological_and_default_are_never_borrowed():
    block = build_direction_staging_block("romance")
    assert "위협 대상보다 주인공·피해자의 반응 우선" not in block


@pytest.mark.parametrize("mode", ["animation", "trailer"])
def test_block_reaches_both_adaptation_prompts(mode):
    prompt = _build_prompt("본문", "action", "5분", "", adaptation_mode=mode)
    assert "연출 규칙 — 씬을 클립으로 나눌 때 적용" in prompt
    assert "연출 유형은 action" in prompt


def test_only_types_in_play_are_injected():
    full = build_direction_staging_block("action")
    assert len(full) < 2200
