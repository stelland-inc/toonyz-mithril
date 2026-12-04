"""#1071: the sheet edit instruction."""

import pytest

from app.prompts.rc3_sheet_edit import ACTIVE_RC3_SHEET_EDIT_PROMPT, RC3_SHEET_EDIT_MAX_TEXT_CHARS
from app.prompts.registry import ALL_PROMPT_TEMPLATES

KINDS = {
    "character": ("character design sheet", "same person: face, hair, eye colour, body, proportions"),
    "item": ("object design sheet", "same object: shape, proportions"),
}


def render(**kwargs):
    return ACTIVE_RC3_SHEET_EDIT_PROMPT.render(**{"before": "a black coat", "after": "a white hanbok", **kwargs})


def test_registered_at_v1():
    assert ACTIVE_RC3_SHEET_EDIT_PROMPT in ALL_PROMPT_TEMPLATES
    assert ACTIVE_RC3_SHEET_EDIT_PROMPT.version == "v1"


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_each_kind_without_style_or_correction(kind):
    noun, keep = KINDS[kind]
    text = render(kind=kind, style="  ")
    assert text.startswith(f'Edit this {noun}. It was drawn from: "a black coat". It should now show: "a white hanbok".')
    assert keep in text
    assert "exactly the same art style, line work and colouring." in text
    assert "Style:" not in text
    assert "previous attempt" not in text
    assert text.endswith("No text or lettering.")


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_each_kind_with_style_and_correction(kind):
    text = render(kind=kind, style="Western cartoon.", correction="the face turned photographic.")
    assert " Style: Western cartoon. The previous attempt drifted: the face turned photographic. Do not repeat" in text
    assert ".." not in text


def test_long_texts_are_capped():
    long = "x" * (RC3_SHEET_EDIT_MAX_TEXT_CHARS + 500)
    text = render(kind="character", before=long, after=long)
    assert text.count("x" * RC3_SHEET_EDIT_MAX_TEXT_CHARS) == 2
    assert "x" * (RC3_SHEET_EDIT_MAX_TEXT_CHARS + 1) not in text
    assert len(text) < 2 * RC3_SHEET_EDIT_MAX_TEXT_CHARS + 600
