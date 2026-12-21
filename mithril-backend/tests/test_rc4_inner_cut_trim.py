"""Owner review 2026-12-20 (app/core/clip_checks.py ``keep_span``): a cut the video model made inside a clip never reaches the
film when one uncut part of the clip holds what the clip must show. Times below are the measured ones of 사방신 ep.1's
clips 3-4, 3-8 and 3-3; nothing here reads a story or a language."""

from __future__ import annotations

import pytest

from app.config import Settings
from app.core import clip_checks
from app.workers.handlers import rc3_cut_generation as handler
from tests import test_rc3_cut_handler as cut_tests
from tests.test_rc3_cut_handler import env  # noqa: F401


def test_the_switch_is_off_by_default():
    assert Settings.model_fields["rc4_inner_cut_trim_enabled"].default is False


def test_a_late_cut_after_the_last_line_is_cut_off():
    # 3-4: the last 0.8 s jumped to a wide view with a door the floor plan does not have.
    assert clip_checks.keep_span([10.21], 11.0, [(0.54, 4.42), (5.46, 7.6)]) == (0.0, 10.16)


def test_an_early_cut_before_the_first_line_is_cut_off():
    # 3-8: a second framing from 1.2 s on, and every line after it.
    assert clip_checks.keep_span([1.21], 15.0, [(2.86, 5.64), (6.92, 13.74)]) == (1.26, 15.0)


def test_a_line_across_a_cut_keeps_the_clip_whole():
    # 3-3's cut fell inside its second line: only a new render mends it.
    assert clip_checks.keep_span([5.0], 13.0, [(0.56, 3.08), (3.56, 11.98)]) is None
    # Lines on both sides of a cut: no part holds them all.
    assert clip_checks.keep_span([5.0], 10.0, [(1.0, 2.0), (6.0, 7.0)]) is None


def test_a_clip_without_lines_keeps_its_opening_only_when_it_is_most_of_the_clip():
    assert clip_checks.keep_span([7.0], 9.0, []) == (0.0, 6.95)
    assert clip_checks.keep_span([4.0], 9.0, []) is None  # the opening is less than two thirds
    assert clip_checks.keep_span([6.0], 9.0, []) == (0.0, 5.95)


def test_no_cut_or_a_part_too_short_keeps_the_clip_whole():
    assert clip_checks.keep_span([], 8.0, [(1.0, 2.0)]) is None
    assert clip_checks.keep_span([12.0], 8.0, [(1.0, 2.0)]) is None  # not inside the clip
    assert clip_checks.keep_span([0.9], 8.0, [(0.1, 0.8)]) is None  # 0.85 s is no shot
    assert clip_checks.keep_span([2.0, 6.0], 8.0, [(2.5, 5.5)]) == (2.05, 5.95)


def test_a_trim_the_person_set_or_another_draw_is_never_changed():
    clip = {"videoKey": "k/a.mp4", "clipChecks": {"cuts": [4.0]}, "dialogueTiming": [{"startSec": 1.0, "endSec": 2.0}]}
    assert handler._inner_cut_trim({"shot_id": "S", "video_key": "k/a.mp4"}, clip, 5.0) == (0.0, 3.95)
    assert handler._inner_cut_trim({"shot_id": "S", "video_key": "k/a.mp4", "trim_out": 4.5}, clip, 5.0) is None
    assert handler._inner_cut_trim({"shot_id": "S", "video_key": "k/a.mp4", "trim_in": 0.0}, clip, 5.0) is None
    assert handler._inner_cut_trim({"shot_id": "S", "video_key": "k/old.mp4"}, clip, 5.0) is None
    assert handler._inner_cut_trim({"shot_id": "S", "video_key": "k/a.mp4"}, {**clip, "clipChecks": {}}, 5.0) is None
    assert handler._inner_cut_trim({"shot_id": "S", "video_key": "k/a.mp4"}, None, 5.0) is None


async def _cut(env, monkeypatch, on):  # noqa: F811
    monkeypatch.setattr(handler.get_settings(), "rc4_inner_cut_trim_enabled", on)
    env.runs.clips[0].update({"clipChecks": {"cuts": [4.0]}, "dialogueTiming": [{"startSec": 1.0, "endSec": 2.0}]})
    env.install(cut_tests.make_job([cut_tests.item(s) for s in cut_tests.SHOTS]))
    result = await handler.process_rc3_cut("cut-1234567890")
    assert result["status"] == "completed", result
    return env.runs.cut(), env.ffmpeg_runs[0][0]


@pytest.mark.asyncio
async def test_the_cut_keeps_the_uncut_part_with_the_switch_on(env, monkeypatch):  # noqa: F811
    cut, args = await _cut(env, monkeypatch, True)
    assert cut["innerCutTrims"] == [{"shotId": "SH1", "trimIn": 0.0, "trimOut": 3.95}]
    assert args[args.index("-i") - 4:args.index("-i")] == ["-ss", "0.000", "-t", "3.950"]


@pytest.mark.asyncio
async def test_with_the_switch_off_the_cut_is_as_before(env, monkeypatch):  # noqa: F811
    cut, args = await _cut(env, monkeypatch, False)
    assert "innerCutTrims" not in cut
    assert args[args.index("-i") - 4:args.index("-i")] == ["-ss", "0.000", "-t", "5.000"]
