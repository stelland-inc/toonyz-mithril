"""#938: Storyboard dialogue rules, `원문 대사` block, `speaker` field and leak check."""

from types import SimpleNamespace

import pytest

from app.core.original_dialogue import annotate_glossary_id_leaks
from app.prompts.storyboard import (
    ACTIVE_STORYBOARD_FREE_FORM_PROMPT,
    ACTIVE_STORYBOARD_SLOT_PROMPT,
    ACTIVE_STORYBOARD_TRAILER_PROMPT,
)

_LINES = ["“신경 쓰지 마. 집 근처에 다른 일당 없는지 확인 부탁했으니까.”"]


def _job():
    return SimpleNamespace(
        story_condition="", image_condition="", video_condition="", sound_condition="",
        image_guide="", video_guide="", custom_instruction="", background_instruction="",
        negative_instruction="", video_instruction="", image_instruction="",
        image_prompt_qa="", adapted_scenes=None,
    )


def _free(lines=None):
    return ACTIVE_STORYBOARD_FREE_FORM_PROMPT.render(
        job=_job(), source_text="본문", exact_clip_count=3, adapted_mode=False,
        attention_guidance="", detected_locations_block="", continuation_block="",
        rag_storyboard_block="", adapted_scenes_block="", original_dialogue_lines=lines,
    )


def _trailer(lines=None):
    return ACTIVE_STORYBOARD_TRAILER_PROMPT.render(
        job=_job(), source_text="본문", exact_clip_count=3, num_trailer_lines=1,
        clips_per_scene=3, trailer_script_text="1. x", cinematic_palette_block="",
        adapted_scenes_block="", rag_storyboard_block_trailer="", original_dialogue_lines=lines,
    )


def _slot(lines=None):
    slot = SimpleNamespace(structure_slot="hook")
    return ACTIVE_STORYBOARD_SLOT_PROMPT.render(
        job=_job(), slot=slot, template_block="", rag_block="", prior_context_block="",
        slot_index=0, total_slots=1, source_text="본문", original_dialogue_lines=lines,
    )


@pytest.mark.parametrize("render", [_free, _trailer, _slot])
def test_rules_present_with_and_without_block(render):
    bare = render()
    assert "원문 대사" not in bare
    assert "**speaker**" in bare and "글로서리 ID" in bare

    with_block = render(_LINES)
    assert "원문 대사 (원작 표현 그대로):" in with_block
    assert _LINES[0] in with_block
    assert with_block.index("본문") < with_block.index(_LINES[0])
    assert "따옴표를 빼고" in with_block


def test_leak_check_covers_tts_fields_and_clears_stale():
    scenes = [{"clips": [
        {"dialogue": "C_SUWAN_PRESENT: 안녕", "narration": "L_HOSPITAL에서", "dialogueEn": "hi"},
        {"dialogue": "안녕", "glossaryIdLeaks": {"dialogue": ["C_OLD"]}},
    ]}]
    fields = ("dialogue", "dialogueEn", "narration", "narrationEn")
    assert annotate_glossary_id_leaks(scenes, fields) == 1
    first, second = scenes[0]["clips"]
    assert set(first["glossaryIdLeaks"]) == {"dialogue", "narration"}
    assert "glossaryIdLeaks" not in second


_SPLIT = "화자마다 별도 클립으로 나누고"


def _free_clip_level():
    return ACTIVE_STORYBOARD_FREE_FORM_PROMPT.render(
        job=_job(), source_text="본문", exact_clip_count=2, adapted_mode=True,
        attention_guidance="", detected_locations_block="", continuation_block="",
        rag_storyboard_block="", adapted_scenes_block="",
        clip_spec_block="CLIP SPECIFICATIONS (follow exactly — do not invent content):",
        translation_mode_instructions="Do not merge or split clips.",
    )


@pytest.mark.parametrize("render", [_free, _trailer, _slot])
def test_split_rule_where_the_storyboard_draws_clip_boundaries(render):
    assert _SPLIT in render()


def test_clip_level_mode_drops_only_the_split_rule():
    # Stage 35 already applied one-speaker-per-clip and translation mode forbids splitting.
    prompt = _free_clip_level()
    assert _SPLIT not in prompt
    assert "화자 이름·ID를 대사 앞에 붙이지 마세요" in prompt
    assert "글로서리 ID" in prompt and "**speaker**" in prompt
