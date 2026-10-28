"""#978 FR3, FR11: the Storyboard handler reads the format once, passes it to every render site,
stamps the scenes and records it in the LLM call meta."""

import inspect

import pytest

from app.models.job import CharacterRefFormat
from app.workers.handlers import storyboard_generation as handler


def test_meta_records_the_format_and_whether_it_applied():
    assert handler._char_ref_meta(CharacterRefFormat.ID_ONLY, True) == {
        "character_ref_format": "id_only", "character_ref_format_applied": True,
    }
    assert handler._char_ref_meta(CharacterRefFormat.ID_APPEARANCE, False) == {
        "character_ref_format": "id_appearance", "character_ref_format_applied": False,
    }
    assert handler._char_ref_meta(None, True) == {
        "character_ref_format": None, "character_ref_format_applied": False,
    }


SITES = [
    ("_generate_template_storyboard_with_gemini", 1),
    ("_derive_clip_variants", 1),
    ("_generate_storyboard_with_gemini", 1),
    ("_generate_trailer_storyboard_with_gemini", 2),
]


@pytest.mark.parametrize("name,renders", SITES)
def test_site_passes_the_format_to_its_renders_and_meta(name, renders):
    fn = getattr(handler, name)
    assert "character_ref_format" in inspect.signature(fn).parameters
    src = inspect.getsource(fn)
    assert src.count("character_ref_format=character_ref_format") >= renders
    assert src.count("**_char_ref_meta(character_ref_format, common_rules)") == renders
    assert "get_character_ref_format" not in src  # read once in process_storyboard, not per site


def test_process_storyboard_reads_once_and_hands_it_to_every_generator():
    src = inspect.getsource(handler.process_storyboard)
    assert src.count("get_character_ref_format(") == 1
    # template, trailer, free-form single call, free-form batched
    assert src.count("character_ref_format=character_ref_format") == 4


def test_process_storyboard_stamps_scenes_only_when_the_gate_is_on():
    src = inspect.getsource(handler.process_storyboard)
    assert 'scene["characterRefFormat"] = character_ref_format.value' in src
    assert "if character_ref_format and settings.common_prompt_rules_enabled" in src
