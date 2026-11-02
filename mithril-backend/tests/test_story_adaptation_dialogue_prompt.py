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


def test_character_id_block_lists_source_ids_only():
    from app.prompts.story_adaptation import _build_prompt

    source = "C_SUWAN_PRESENT가 L_HOSPITAL에 갔다. C_SUWAN_PAST는 웃었다. C_SUWAN_PRESENT가 울었다."
    prompt = _build_prompt(source, "", "30초", "")
    block = prompt.split("등장 인물 ID", 1)[1].split("\n\n", 1)[0]
    assert block.count("C_SUWAN_PRESENT") == 1
    assert "C_SUWAN_PAST" in block and "L_HOSPITAL" not in block
    assert "캐릭터명" not in prompt  # old name-based wording is gone
    # #954: scene-level list pinned, and the #937 name rule scoped to the text fields.
    assert "씬 레벨 charactersFeatured" in prompt
    assert "dialogue와 internalThought 텍스트에만 적용되며, 인물 필드는 항상 ID" in prompt


def test_character_id_block_absent_without_tags():
    from app.prompts.story_adaptation import _build_prompt

    assert "등장 인물 ID" not in _build_prompt("수완이 병원에 갔다.", "", "30초", "")
