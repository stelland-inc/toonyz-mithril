"""Owner review of clips 3-3, 3-4 and 3-8, 2026-12-20 (``rc4_end_picture_long_enabled``): the room held in every clip sent a
last picture and broke in the three longest clips, sent none. A clip of ``LONG_SEC`` or more also gets one. Offline, $0."""

from __future__ import annotations

import pytest

from app.core import rc3_binding
from app.core import rc4_end_picture as ep
from app.workers.handlers import rc3_clip_generation as clip_handler
from tests import test_rc3_clip_handler as clip_tests
from tests.test_rc4_clip_story import _clip_env, doc, shot

ENDS = "미라가 창가에 서서 밖을 내다본다."
NOBODY = {"people": [], "items": []}


@pytest.mark.parametrize("sec,long", [(10, True), (10.0, True), (15, True), ("12", True), (9.9, False), (4, False),
                                      (0, False), (None, False), ("long", False), ([10], False)])
def test_a_clip_of_ten_seconds_or_more_is_long(sec, long):
    assert ep.is_long(sec) is long


def test_a_long_clip_with_an_ending_needs_a_last_picture_and_a_short_one_does_not():
    d = doc(shot(exit_state=ENDS))
    assert ep.needed(d, "SH1", NOBODY, [], long=True)
    assert not ep.needed(d, "SH1", NOBODY, [], long=False) and not ep.needed(d, "SH1", NOBODY, [])
    assert not ep.needed(doc(shot(exit_state="  ")), "SH1", NOBODY, [], long=True)  # no approved ending to draw


def test_a_long_clip_is_told_its_place_is_the_same_at_both_ends():
    line = ep.last_frame_line(NOBODY, long=True)
    assert line.startswith(f"{ep.LAST_FRAME_LINE} {ep.ROOM_HOLDS} ")
    assert ep.ROOM_HOLDS not in ep.last_frame_line(NOBODY) and ep.ROOM_HOLDS not in ep.last_frame_line(NOBODY, True)
    assert ep.last_frame_line(NOBODY, True, True).index(ep.ROOM_HOLDS) < ep.last_frame_line(NOBODY, True, True).index(ep.NO_FURTHER)


def _long(monkeypatch, *, switch, end=True, limit=8.0):
    state = _clip_env(monkeypatch, True)
    for one in state.runs.direction["direction"]["shots"]:
        one.update(exit_state=ENDS)
    monkeypatch.setattr(clip_handler.settings, "rc4_end_picture_enabled", end)
    monkeypatch.setattr(clip_handler.settings, "rc4_end_picture_long_enabled", switch)
    monkeypatch.setattr(ep, "LONG_SEC", limit)  # the test clip is 8 s
    asked = []

    async def made(job, **kw):
        asked.append(kw["text"](None))
        return {"imageUrl": "https://cdn/end.png", "imageKey": "e", "wrong": [], "spentUsd": 0.05, "madeFrom": "m"}

    monkeypatch.setattr(clip_handler.rc4_end_picture_draw, "make", made)
    return state, asked


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_long_clip_ends_on_a_last_picture_drawn_first(monkeypatch):
    state, asked = _long(monkeypatch, switch=True)
    await clip_handler.process_rc3_clip("clip-SH2")
    request = clip_tests.FakeSeedance.instances[-1].submits[-1][0]
    assert len(asked) == 1 and ENDS in asked[0]
    assert request.image_end_url == "https://cdn/end.png" and state.runs.clips["SH2"]["status"] == "done"
    assert f"{rc3_binding.FIRST_FRAME_LINE} {ep.LAST_FRAME_LINE} {ep.ROOM_HOLDS}" in request.prompt


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("switch,end,limit", [(False, True, 8.0), (True, False, 8.0), (True, True, 8.5)])
async def test_no_last_picture_with_the_switch_off_without_last_pictures_or_for_a_shorter_clip(monkeypatch, switch, end, limit):
    state, asked = _long(monkeypatch, switch=switch, end=end, limit=limit)
    await clip_handler.process_rc3_clip("clip-SH2")
    request = clip_tests.FakeSeedance.instances[-1].submits[-1][0]
    assert asked == [] and request.image_end_url is None
    assert ep.LAST_FRAME_LINE not in request.prompt and ep.ROOM_HOLDS not in request.prompt
    assert state.runs.clips["SH2"].get("endPicture") is None
