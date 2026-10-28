"""#978 FR4, FR6, FR7: Direction Analysis (video layer) renders the character reference format."""

import pytest

from app.models.job import CharacterRefFormat
from app.prompts.common_rules import CHARACTER_REF_FORMAT_HASH_EXTRA, DEFAULT_CHARACTER_SLOT, character_slot_for
from app.prompts.direction_analysis import (
    ACTIVE_DIRECTION_ANALYSIS_VIDEO_PROMPT,
    ROSTER_RULE_TEXT_COMMON,
    ROSTER_RULE_TEXT_COMMON_ID_ONLY,
    _build_video_prompt_input,
)

ID_ONLY = CharacterRefFormat.ID_ONLY
ID_APPEARANCE = CharacterRefFormat.ID_APPEARANCE

ROSTER = {(0, 0): {"characters": ["C_A", "C_B"], "focus": "C_A"}}


def _render(**kw) -> str:
    clip = {"__scene_index": 0, "__clip_index": 0, "imagePrompt": "x"}
    return _build_video_prompt_input([], [clip], roster_lookup=ROSTER, **kw)


def test_id_only_swaps_the_slot_and_the_roster_rule():
    prompt = _render(common_rules=True, character_ref_format=ID_ONLY)
    assert prompt.count(character_slot_for("da_video", ID_ONLY)) == 1
    assert DEFAULT_CHARACTER_SLOT["da_video"] not in prompt
    assert ROSTER_RULE_TEXT_COMMON_ID_ONLY in prompt
    assert ROSTER_RULE_TEXT_COMMON not in prompt


def test_id_only_roster_rule_drops_the_appearance_example():
    assert "the woman in the grey coat" not in ROSTER_RULE_TEXT_COMMON_ID_ONLY
    assert "{C_HANGYEOUL_PRESENT} turns toward the door" in ROSTER_RULE_TEXT_COMMON_ID_ONLY
    assert ROSTER_RULE_TEXT_COMMON_ID_ONLY != ROSTER_RULE_TEXT_COMMON


def test_id_appearance_keeps_todays_video_text():
    # No da_video entry for ID + appearance: the binder needs the braces, so the wording stays.
    assert character_slot_for("da_video", ID_APPEARANCE) is None
    assert _render(common_rules=True, character_ref_format=ID_APPEARANCE) == _render(common_rules=True)


@pytest.mark.parametrize("fmt", [ID_ONLY, ID_APPEARANCE])
def test_gate_off_ignores_the_format(fmt):
    assert _render(common_rules=False, character_ref_format=fmt) == _render(common_rules=False)


def test_no_format_renders_the_default_slot_and_roster_rule():
    prompt = _render(common_rules=True, character_ref_format=None)
    assert DEFAULT_CHARACTER_SLOT["da_video"] in prompt
    assert ROSTER_RULE_TEXT_COMMON in prompt


def test_id_only_without_a_roster_adds_no_roster_rule():
    clip = {"__scene_index": 0, "__clip_index": 0, "imagePrompt": "x"}
    prompt = _build_video_prompt_input([], [clip], common_rules=True, character_ref_format=ID_ONLY)
    assert ROSTER_RULE_TEXT_COMMON_ID_ONLY not in prompt


def test_video_template_hashes_the_format_slots():
    extra = "".join(ACTIVE_DIRECTION_ANALYSIS_VIDEO_PROMPT._hash_extra)
    assert CHARACTER_REF_FORMAT_HASH_EXTRA in extra
    assert ROSTER_RULE_TEXT_COMMON_ID_ONLY in extra


# --- FR4: inherit from the scene stamps, Default when they differ --------------------------------

import inspect

from app.core.character_ref_format import (
    SCENE_STAMP_KEY,
    char_ref_meta,
    inherit_from_clips,
    parse_stamp,
    stamp_direction_analysis,
)
from app.workers.handlers import direction_analysis_generation as handler


def _clips(*stamps):
    return [{SCENE_STAMP_KEY: s} for s in stamps]


@pytest.mark.parametrize(
    "stamps,expected",
    [
        (("id_only", "id_only"), (ID_ONLY, False)),
        (("id_appearance",), (ID_APPEARANCE, False)),
        ((None, None), (None, False)),
        (("bogus", None), (None, False)),
        ((), (None, False)),
        (("id_only", "id_appearance"), (None, True)),
        (("id_only", None), (None, True)),
    ],
)
def test_inherit_from_clips(stamps, expected):
    assert inherit_from_clips(_clips(*stamps)) == expected


def test_clips_without_the_key_are_default():
    assert inherit_from_clips([{}, {}]) == (None, False)
    assert parse_stamp(None) is None


def test_stamp_only_when_the_format_took_effect():
    assert stamp_direction_analysis({"a": 1}, ID_ONLY, True) == {"a": 1, "characterRefFormat": "id_only"}
    assert stamp_direction_analysis({"a": 1}, ID_ONLY, False) == {"a": 1}
    assert stamp_direction_analysis({"a": 1}, None, True) == {"a": 1}


def test_meta_matches_the_storyboard_shape():
    assert char_ref_meta(ID_ONLY, True) == {"character_ref_format": "id_only", "character_ref_format_applied": True}
    assert char_ref_meta(None, True) == {"character_ref_format": None, "character_ref_format_applied": False}


def test_handler_inherits_instead_of_reading_the_setting():
    src = inspect.getsource(handler.process_direction_analysis)
    assert "get_character_ref_format" not in src
    assert src.count("inherit_from_clips(clips)") == 1
    assert src.count("character_ref_format=character_ref_format") == 1  # the video render
    assert src.count("**char_ref_job_meta") == 1  # the video call meta
    assert "stamp_direction_analysis(built[\"doc\"], character_ref_format, common_rules)" in src
    assert "different characterRefFormat" in src  # mixed stamps log a warning


def test_get_all_clips_exposes_the_scene_stamp():
    from app.services.firestore import StoryboardService

    assert '"__scene_char_ref_format"' in inspect.getsource(StoryboardService.get_all_clips)
