"""Owner review of clip 1-2, 2026-12-20 (``rc4_backlight_words_enabled``): the approved words have the backlight surge dark
twice over the boy, whose face is buried in it; the video model flickered the whole picture. Invented shots. Offline, $0."""

from __future__ import annotations

import pytest

from app.core import rc4_clip_review_words as rw
from app.workers.handlers import rc3_clip_generation as handler
from tests import test_rc3_clip_handler as clip_tests
from tests.test_rc4_clip_story import _clip_env, doc, shot

GLARE = "아이의 얼굴이 등 뒤 역광에 눈부시게 묻혀 있다."


@pytest.mark.parametrize("field", ["composition", "camera_movement", "entry_state", "exit_state", "focus"])
def test_a_backlight_named_in_any_framing_word_is_told_as_glare(field):
    assert rw.backlight(doc(shot(**{field: GLARE})), "SH1") == rw.BACKLIGHT


@pytest.mark.parametrize("words", ["The boy stands backlit by the sun.", "A strong back-light hides his face.", "back light"])
def test_english_words_for_a_backlight_count_too(words):
    assert rw.backlight(doc(shot(composition=words)), "SH1") == rw.BACKLIGHT


def test_a_backlight_in_the_acting_counts():
    assert rw.backlight(doc(shot(acting=[("P1", "B1", "역광 속에 얼굴을 묻은 채 서 있다.")])), "SH1") == rw.BACKLIGHT


@pytest.mark.parametrize("words", ["창으로 아침 햇살이 들어온다.", "feedback lighting on the desk", "a backlog of letters", ""])
def test_no_backlight_no_line(words):
    assert rw.backlight(doc(shot(composition=words, exit_state=words or "멈춰 있다.")), "SH1") is None


def test_a_backlight_only_in_the_sound_words_is_not_a_picture():
    assert rw.backlight(doc(shot(audio_intent="역광이 스칠 때 바람 소리가 잦아든다.")), "SH1") is None
    assert rw.backlight(None, "SH1") is None and rw.backlight(doc(shot(composition=GLARE)), "OTHER") is None


def test_the_line_keeps_the_picture_steady_and_moves_only_the_glare():
    for words in ("glare and haze around that person", "hides their face", "only that glare around them swells and fades",
                  "no flicker", "no darkening of the picture or of its edges"):
        assert words in rw.BACKLIGHT


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("on", [True, False])
async def test_the_clip_is_told_of_its_backlight_only_with_the_switch(monkeypatch, on):
    state = _clip_env(monkeypatch, True)
    for one in state.runs.direction["direction"]["shots"]:
        one["composition"] = GLARE
    monkeypatch.setattr(handler.settings, "rc4_backlight_words_enabled", on)
    await handler.process_rc3_clip("clip-SH2")
    sent = clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt
    assert (rw.BACKLIGHT in sent) is on
    if on:
        assert sent.rstrip().endswith(rw.BACKLIGHT)


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_shot_without_a_backlight_is_told_nothing_of_it(monkeypatch):
    _clip_env(monkeypatch, True)
    monkeypatch.setattr(handler.settings, "rc4_backlight_words_enabled", True)
    await handler.process_rc3_clip("clip-SH2")
    assert rw.BACKLIGHT not in clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt
