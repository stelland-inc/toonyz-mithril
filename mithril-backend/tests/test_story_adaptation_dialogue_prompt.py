"""#937: Stage 35 dialogue rules, `원문 대사` block and `speaker` field."""

import pytest

from app.prompts.story_adaptation import _build_prompt, build_story_adaptation_schema

_LINES = ["“신경 쓰지 마. 집 근처에 다른 일당 없는지 확인 부탁했으니까.”"]


@pytest.mark.parametrize("mode", ["animation", "trailer"])
def test_rules_present_with_and_without_block(mode):
    bare = _build_prompt("본문", "", "30", "", adaptation_mode=mode)
    assert "원문 대사" not in bare
    assert "speaker" in bare and "글로서리 ID" in bare

    with_block = _build_prompt(
        "본문", "", "30", "", adaptation_mode=mode, original_dialogue_lines=_LINES
    )
    assert "원문 대사 (원작 표현 그대로):" in with_block
    assert _LINES[0] in with_block
    # The block comes after the source text, before the closing instruction.
    assert with_block.index("본문") < with_block.index(_LINES[0])


@pytest.mark.parametrize("mode", ["animation", "trailer"])
def test_copy_rule_drops_quote_marks_and_allows_lines_outside_the_block(mode):
    prompt = _build_prompt(
        "본문", "", "30", "", adaptation_mode=mode, original_dialogue_lines=_LINES
    )
    assert "따옴표를 빼고" in prompt
    assert "블록에 없는 대사는 소설 텍스트에서" in prompt


def test_status_model_keeps_speaker_and_leaks():
    from app.models.job import AdaptedClip

    clip = AdaptedClip(
        clipIndex=0, action="a", emotionalBeat="b", shotType="s", cameraMovement="c",
        transitionOut="t", lightingMood="l", atmosphere="m", estimatedDurationSeconds=5,
        speaker="C_SUWAN_PRESENT", glossaryIdLeaks={"dialogue": ["C_X"]},
    )
    dumped = clip.model_dump(by_alias=True)
    assert dumped["speaker"] == "C_SUWAN_PRESENT"
    assert dumped["glossaryIdLeaks"] == {"dialogue": ["C_X"]}


def test_schema_has_speaker():
    schema = build_story_adaptation_schema()
    clip = schema["properties"]["adapted_scenes"]["items"]["properties"]["clips"]["items"]
    assert clip["properties"]["speaker"] == {"type": "STRING"}
