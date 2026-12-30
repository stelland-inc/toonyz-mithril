"""#1209 D10: the Comic step writes one paragraph per panel, so both ways of cutting give the same paragraphs."""

import pytest

from app.core.rc3_script import PARAGRAPH_SPLIT_BLANK, PARAGRAPH_SPLIT_LINE, split_paragraphs

# The format comicText.ts `episodeText` writes (comicText.test.ts checks it).
TEXT = '민준이 문을 열고 수아를 바라본다. 민준: "어디 가?"\n\n수아(생각): "들켰나." 내레이션: "그날 밤."'


@pytest.mark.parametrize("mode", [PARAGRAPH_SPLIT_BLANK, PARAGRAPH_SPLIT_LINE])
def test_paragraph_n_is_panel_n(mode):
    assert [p["text"] for p in split_paragraphs(TEXT, mode)] == TEXT.split("\n\n")
