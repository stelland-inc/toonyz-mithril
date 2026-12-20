"""Owner review of clips 3-3 and 3-4, 2026-12-20 (``rc4_clip_place_drawn_enabled``): "the camera may move, but the room has
to stay the same". The clip is told the PLACE list its first picture was drawn from. Offline, $0."""

from __future__ import annotations

import pytest

from app.core import rc4_clip_story as cs
from app.workers.handlers import rc3_clip_generation as handler
from tests import test_rc3_clip_handler as clip_tests
from tests import test_rc4_clip_story as story_tests

# The first picture of 3-4, as it was asked for (rc3_frame_prompt joins its blocks with a blank line).
PLACE = ("PLACE: Narin's Studio. The place is the same in every picture: only the camera moves, and its walls, doors, windows "
         "and furniture keep their spots, sizes and the way they face.\n"
         "- Compact Wardrobe, on the left, small, about 3 m from the camera and well behind Narin and Baek Eunho.\n"
         "- Built-in Kitchenette, on the left and low.\n"
         "- Other walls are plain: no door, window or furniture.")
PICTURE = "\n\n".join(["SHOT: medium close-up, eye level on Narin.", "WHO (keep exactly):\n- Narin, on the left.", PLACE,
                       "LIGHT: Bright, cool morning sunlight.", "How people, things and rooms look comes from the pictures."])


def test_the_place_list_of_the_first_picture_goes_word_for_word_under_the_rule():
    told = cs.place_drawn(PICTURE)
    assert told == f"{cs.DRAWN_FROM}\n{PLACE[len('PLACE: '):]}"
    assert "LIGHT" not in told and "WHO" not in told and "How people" not in told


def test_a_place_list_that_opens_or_ends_the_request_is_found_too():
    assert cs.place_drawn(PLACE) == f"{cs.DRAWN_FROM}\n{PLACE[len('PLACE: '):]}"
    assert cs.place_drawn(f"SHOT: wide.\n\n{PLACE}") == f"{cs.DRAWN_FROM}\n{PLACE[len('PLACE: '):]}"


@pytest.mark.parametrize("request_text", [None, "", "SHOT: wide.\n\nLIGHT: dusk.", "PLACE: ", "SHOT: wide.\n\nPLACE:   \n\nLIGHT: dusk.",
                                          "A PLACE: in the middle of a line is no list."])
def test_no_list_without_a_place_paragraph(request_text):
    assert cs.place_drawn(request_text) is None


def test_the_rule_keeps_what_the_camera_moves_past():
    for words in ("stays in the same spot", "when it comes closer", "moves back or turns", "turns into a plain wall",
                  "no door, window, glass panel or furniture"):
        assert words in cs.DRAWN_FROM


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("on", [True, False])
async def test_the_clip_is_told_the_first_pictures_place_only_with_the_switch(monkeypatch, on):
    story_tests._clip_env(monkeypatch, True, sentPrompt=PICTURE)
    monkeypatch.setattr(handler.settings, "rc4_clip_place_drawn_enabled", on)
    await handler.process_rc3_clip("clip-SH2")
    sent = clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt
    assert (cs.DRAWN_FROM in sent) is on
    assert ("- Built-in Kitchenette, on the left and low." in sent) is on
    if on:  # after the place stays, under its own head
        assert sent.index(cs.STAYS) < sent.index(cs.DRAWN_FROM)


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_no_place_list_where_the_first_picture_had_none(monkeypatch):
    story_tests._clip_env(monkeypatch, True, sentPrompt="SHOT: wide.")
    monkeypatch.setattr(handler.settings, "rc4_clip_place_drawn_enabled", True)
    await handler.process_rc3_clip("clip-SH2")
    assert cs.DRAWN_FROM not in clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_no_place_list_where_the_clip_is_told_nothing_of_its_place(monkeypatch):
    """Without the story words (and so no place text), the clip gets no list either."""
    story_tests._clip_env(monkeypatch, False, sentPrompt=PICTURE)
    monkeypatch.setattr(handler.settings, "rc4_clip_place_drawn_enabled", True)
    await handler.process_rc3_clip("clip-SH2")
    assert cs.DRAWN_FROM not in clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt
