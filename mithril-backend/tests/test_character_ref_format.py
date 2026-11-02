"""#978 FR1, FR6, FR7: the character reference format value and its rule 3 slot texts."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.job import CharacterRefFormat
from app.prompts.common_rules import (
    CHARACTER_REF_FORMAT_HASH_EXTRA,
    CHARACTER_REF_FORMAT_SLOTS,
    DEFAULT_CHARACTER_SLOT,
    character_slot_for,
    render_common_rules,
)
from app.prompts.storyboard import (
    ACTIVE_STORYBOARD_FREE_FORM_PROMPT,
    ACTIVE_STORYBOARD_SLOT_PROMPT,
    ACTIVE_STORYBOARD_TRAILER_PROMPT,
    _common_block,
)
from app.prompts.storyboard_derive import ACTIVE_STORYBOARD_DERIVE_PROMPT
from app.services.firestore import JobQueueService
from tests.common_rules_fixtures import DIALOGUE_LINES, SOURCE, _job

ID_ONLY = CharacterRefFormat.ID_ONLY
ID_APPEARANCE = CharacterRefFormat.ID_APPEARANCE


# --- FR1: firestore read ----------------------------------------------------------------------


def _service(settings: dict | None, *, fail: bool = False) -> JobQueueService:
    snap = SimpleNamespace(exists=settings is not None, to_dict=lambda: settings)
    pipeline_ref = MagicMock()
    pipeline_ref.get = AsyncMock(side_effect=RuntimeError("down") if fail else None, return_value=snap)
    service = JobQueueService.__new__(JobQueueService)
    service.db = MagicMock()
    service.db.collection.return_value.document.return_value.collection.return_value.document.return_value = pipeline_ref
    return service


@pytest.mark.parametrize(
    "settings,fail,expected",
    [
        ({"characterRefFormat": "id_only"}, False, ID_ONLY),
        ({"characterRefFormat": "id_appearance"}, False, ID_APPEARANCE),
        ({"characterRefFormat": ""}, False, None),
        ({"characterRefFormat": "ID_ONLY"}, False, None),
        ({"characterRefFormat": "appearance_only"}, False, None),
        ({"characterRefFormat": {"x": 1}}, False, None),
        ({"genreHint": "romance"}, False, None),
        ({}, False, None),
        (None, False, None),
        ({"characterRefFormat": "id_only"}, True, None),
    ],
)
def test_get_character_ref_format(settings, fail, expected):
    assert asyncio.run(_service(settings, fail=fail).get_character_ref_format("p1")) == expected


# --- FR6: slot selection ----------------------------------------------------------------------


def test_default_format_has_no_override():
    for stage in DEFAULT_CHARACTER_SLOT:
        assert character_slot_for(stage, None) is None


def test_only_the_three_in_scope_stages_are_overridden():
    covered = {stage for slots in CHARACTER_REF_FORMAT_SLOTS.values() for stage in slots}
    assert covered <= {"storyboard", "storyboard_derive", "da_video"}
    assert character_slot_for("da_story", ID_ONLY) is None
    assert character_slot_for("story_adaptation", ID_ONLY) is None


def test_id_appearance_keeps_todays_text_at_video():
    # The binder needs the braces, so the video slot stays the default (spec 5.4).
    assert character_slot_for("da_video", ID_APPEARANCE) is None


def test_id_only_slot_forbids_appearance_and_keeps_position():
    slot = character_slot_for("storyboard", ID_ONLY)
    assert "외형은 쓰지 마세요" in slot
    assert "왼쪽/오른쪽" in slot


def test_id_appearance_slot_names_the_appearance_block():
    slot = character_slot_for("storyboard", ID_APPEARANCE)
    assert "C_ID (외형)" in slot
    assert "왼쪽/오른쪽" in slot


@pytest.mark.parametrize("stage", ["storyboard", "storyboard_derive"])
@pytest.mark.parametrize("fmt", [ID_ONLY, ID_APPEARANCE])
def test_block_renders_the_formats_slot_once_in_place_of_the_default(stage, fmt):
    block = render_common_rules(stage, character_slot_for(stage, fmt))
    assert block.count(character_slot_for(stage, fmt)) == 1
    assert DEFAULT_CHARACTER_SLOT[stage] not in block


def test_the_format_value_never_reaches_prompt_text():
    for fmt in CharacterRefFormat:
        for stage in ("storyboard", "storyboard_derive", "da_video"):
            assert fmt.value not in render_common_rules(stage, character_slot_for(stage, fmt))


# --- FR6/FR7 through the templates ------------------------------------------------------------


def _free_form(**kw) -> str:
    return ACTIVE_STORYBOARD_FREE_FORM_PROMPT.render(
        job=_job(), source_text=SOURCE, exact_clip_count=3, adapted_mode=False,
        attention_guidance="", detected_locations_block="", continuation_block="",
        rag_storyboard_block="", adapted_scenes_block="",
        original_dialogue_lines=DIALOGUE_LINES, **kw,
    )


def _trailer(**kw) -> str:
    return ACTIVE_STORYBOARD_TRAILER_PROMPT.render(
        job=_job(), source_text=SOURCE, exact_clip_count=3, num_trailer_lines=1,
        clips_per_scene=3, trailer_script_text="1. 수완이 병원에 도착한다",
        cinematic_palette_block="", adapted_scenes_block="", rag_storyboard_block_trailer="",
        original_dialogue_lines=DIALOGUE_LINES, **kw,
    )


def _slot(**kw) -> str:
    return ACTIVE_STORYBOARD_SLOT_PROMPT.render(
        job=_job(), slot=SimpleNamespace(structure_slot="hook"), template_block="",
        rag_block="", prior_context_block="", slot_index=0, total_slots=1,
        source_text=SOURCE, original_dialogue_lines=DIALOGUE_LINES, **kw,
    )


def _derive(**kw) -> str:
    digest = [{
        "sceneIndex": 0, "clipIndex": 0, "imagePrompt": "C_SUWAN_PRESENT opens the door",
        "attentionDevice": "door handle", "attentionAction": "pushes the door",
        "attentionExpression": "tense eyes", "attentionMood": "dread",
        "backgroundId": "1", "backgroundPrompt": "hospital corridor",
    }]
    return ACTIVE_STORYBOARD_DERIVE_PROMPT.render(clips_digest=digest, **kw)


RENDERS = [
    ("storyboard", _free_form),
    ("storyboard", _trailer),
    ("storyboard", _slot),
    ("storyboard_derive", _derive),
]


@pytest.mark.parametrize("stage,render", RENDERS)
@pytest.mark.parametrize("fmt", [ID_ONLY, ID_APPEARANCE])
def test_each_template_renders_the_formats_slot(stage, render, fmt):
    prompt = render(common_rules=True, character_ref_format=fmt)
    assert prompt.count(character_slot_for(stage, fmt)) == 1
    assert DEFAULT_CHARACTER_SLOT[stage] not in prompt


@pytest.mark.parametrize("stage,render", RENDERS)
@pytest.mark.parametrize("fmt", [ID_ONLY, ID_APPEARANCE])
def test_gate_off_ignores_the_format(stage, render, fmt):
    assert render(common_rules=False, character_ref_format=fmt) == render(common_rules=False)


@pytest.mark.parametrize("stage,render", RENDERS)
def test_no_format_renders_the_default_slot(stage, render):
    assert render(common_rules=True, character_ref_format=None) == render(common_rules=True)
    assert DEFAULT_CHARACTER_SLOT[stage] in render(common_rules=True)


def test_common_block_without_format_matches_the_plain_render():
    assert _common_block("storyboard", True) == render_common_rules("storyboard") + "\n"
    assert _common_block("storyboard", False, ID_ONLY) == ""


# --- NFR3: the slot texts are part of the template hash ----------------------------------------


@pytest.mark.parametrize(
    "template",
    [
        ACTIVE_STORYBOARD_FREE_FORM_PROMPT,
        ACTIVE_STORYBOARD_TRAILER_PROMPT,
        ACTIVE_STORYBOARD_SLOT_PROMPT,
        ACTIVE_STORYBOARD_DERIVE_PROMPT,
    ],
)
def test_templates_hash_the_format_slots(template):
    assert CHARACTER_REF_FORMAT_HASH_EXTRA in "".join(template._hash_extra)
