import re

import pytest

from app.prompts import expression_dictionary
from app.prompts.storyboard import (
    ACTIVE_STORYBOARD_FREE_FORM_PROMPT,
    ACTIVE_STORYBOARD_SLOT_PROMPT,
    ACTIVE_STORYBOARD_TRAILER_PROMPT,
)

_STORYBOARD_TEMPLATES = (
    ACTIVE_STORYBOARD_FREE_FORM_PROMPT,
    ACTIVE_STORYBOARD_TRAILER_PROMPT,
    ACTIVE_STORYBOARD_SLOT_PROMPT,
)


def test_no_flicker_or_jitter_lighting():
    # The video prompt bans temporal flicker; the dictionary must not prescribe it (#919).
    for entry in expression_dictionary.EXPRESSION_DICTIONARY:
        text = f"{entry['visual']} {entry['lighting']}"
        assert not re.search(r"flicker|jitter", text, re.IGNORECASE), entry["id"]


@pytest.mark.parametrize("template", _STORYBOARD_TEMPLATES, ids=lambda t: t.id)
def test_storyboard_hash_covers_dictionary_text(template):
    # The table is rendered from data, so only _hash_extra makes a dictionary edit
    # show up in the prompt lockfile.
    assert expression_dictionary.format_expression_dictionary_block() in template._hash_extra
    assert expression_dictionary.EXPRESSION_ENFORCEMENT_RULE in template._hash_extra
