"""#985: gate-off free-form prompt is byte-identical; bound sibling lists numbers and first_new."""

import json
from pathlib import Path
from types import SimpleNamespace

from app.core.location_binding import first_new_number, known_places, number_places_locally
from app.prompts.storyboard import (
    ACTIVE_STORYBOARD_FREE_FORM_LOCATION_BOUND_PROMPT,
    ACTIVE_STORYBOARD_FREE_FORM_PROMPT,
    build_bound_locations_block,
    build_detected_locations_block,
)

# Captured from the template before the #985 refactor (v11).
FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "storyboard_free_form_gate_off.json").read_text(encoding="utf-8")
)


def _job():
    return SimpleNamespace(
        story_condition="", image_condition="", video_condition="", sound_condition="",
        image_guide="", video_guide="", custom_instruction="", background_instruction="",
        negative_instruction="", video_instruction="", image_instruction="",
        image_prompt_qa="", adapted_scenes=None,
    )


def _render(template, block):
    return template.render(
        job=_job(), source_text="본문", exact_clip_count=3, adapted_mode=False,
        attention_guidance="", detected_locations_block=block, continuation_block="",
        rag_storyboard_block="", adapted_scenes_block="",
    )


def test_gate_off_prompt_is_byte_identical_to_fixture():
    rows = FIXTURE["rows"]
    assert _render(ACTIVE_STORYBOARD_FREE_FORM_PROMPT, build_detected_locations_block(rows)) == FIXTURE["with_locations"]
    assert _render(ACTIVE_STORYBOARD_FREE_FORM_PROMPT, build_detected_locations_block([])) == FIXTURE["without_locations"]


def test_bound_prompt_lists_numbers_and_first_new():
    places = number_places_locally(FIXTURE["rows"])
    known = known_places(places, previous_numbers=[7])
    block = build_bound_locations_block(places, first_new_number(known))
    prompt = _render(ACTIVE_STORYBOARD_FREE_FORM_LOCATION_BOUND_PROMPT, block)
    assert "  1  수완의 집 (L_SUWAN_HOUSE_PRESENT)" in prompt
    assert "  2  나루 파출소 (L_NARU_POLICE_BOX)" in prompt
    assert "8번부터 번호를 매기십시오" in prompt
    assert "새 ID를 즉흥적으로 생성하지 마십시오" not in prompt
    assert "번호 체계(1-1, 1-2 등)를 적용할 수 있습니다" not in prompt


def test_bound_template_is_a_sibling_with_its_own_identity():
    assert ACTIVE_STORYBOARD_FREE_FORM_LOCATION_BOUND_PROMPT.id == "storyboard_free_form_location_bound"
    assert ACTIVE_STORYBOARD_FREE_FORM_LOCATION_BOUND_PROMPT.content_hash != ACTIVE_STORYBOARD_FREE_FORM_PROMPT.content_hash


def test_empty_bound_block_is_empty():
    assert build_bound_locations_block([], 1) == ""
