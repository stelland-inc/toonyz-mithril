"""#1037 step 6 — read-back check: verdict rule, reader parsing, fail-open, clip wiring."""

import json

import pytest

from app.core import rc3_scene_text as st
from app.workers.handlers import rc3_scene_text_check as check

WORDS = "고마워요, 서윤 누나."


def frames(*seen):
    return [{"at": f, "seen": s} for f, s in zip(st.READ_FRACTIONS, seen)]


# --- core: timestamps and verdict -----------------------------------------------------------


def test_timestamps_are_15_50_85_percent():
    assert st.read_timestamps(10.0) == [1.5, 5.0, 8.5]
    assert st.read_timestamps(0) == [] and st.read_timestamps(-1) == []


def test_exact_in_one_frame_and_nothing_else_is_ok():
    out = st.check_result([WORDS], frames([], [WORDS], []))
    assert out["ok"] is True and out["expected"] == [WORDS]


def test_exact_in_every_frame_is_ok_and_punctuation_spacing_is_ignored():
    assert st.check_result([WORDS], frames([WORDS], ["고마워요 서윤 누나"], [WORDS]))["ok"] is True


def test_missing_words_is_not_ok():
    assert st.check_result([WORDS], frames([], [], []))["ok"] is False


def test_other_writing_in_any_frame_is_not_ok_even_when_exact_elsewhere():
    assert st.check_result([WORDS], frames([WORDS], ["아빠, 오늘은 다리로 가지 마세요"], []))["ok"] is False


def test_partial_text_counts_as_other_writing():
    assert st.check_result([WORDS], frames([WORDS], ["고마워요, 서윤"], []))["ok"] is False


def test_two_expected_texts_need_each_to_appear():
    assert st.check_result(["가자", "출구"], frames(["가자"], ["출구"], []))["ok"] is True
    assert st.check_result(["가자", "출구"], frames(["가자"], [], []))["ok"] is False


def test_nothing_expected_is_never_ok():
    assert st.check_result([], frames([], [], []))["ok"] is False


# --- reader parsing -------------------------------------------------------------------------


def test_parse_reading_keeps_order_and_fills_short_replies():
    raw = json.dumps({"frames": [{"index": 2, "texts": ["a"]}, {"index": 1, "texts": []}]})
    assert check.parse_reading(raw, 3) == [[], ["a"], []]


def test_parse_reading_ignores_odd_entries():
    raw = json.dumps({"frames": [{"index": "x", "texts": ["a"]}, {"index": 1, "texts": ["b", 5, None]}]})
    assert check.parse_reading(raw, 1) == [["b"]]


# --- check_clip -----------------------------------------------------------------------------


class FakeMedia:
    def __init__(self, duration=10.0, fail=False):
        self.duration, self.fail = duration, fail

    async def video_duration(self, path):
        if self.fail:
            raise RuntimeError("ffprobe")
        return self.duration


@pytest.fixture
def patched(monkeypatch):
    seen = {}

    def fake_extract(path, timestamps):
        seen["timestamps"] = timestamps
        return [b"jpg"] * len(timestamps)

    monkeypatch.setattr(check, "extract_frames", fake_extract)
    return seen


def reader_for(readings):
    async def reader(frames_, api_key):
        assert len(frames_) == len(readings) and api_key == "key"
        return readings

    return reader


@pytest.mark.asyncio
async def test_match_is_ok_true(patched):
    out = await check.check_clip("v.mp4", FakeMedia(), [WORDS], "key", reader_for([[], [WORDS], []]))
    assert out["ok"] is True and patched["timestamps"] == [1.5, 5.0, 8.5]
    assert out["frames"] == [{"at": 0.15, "seen": []}, {"at": 0.5, "seen": [WORDS]}, {"at": 0.85, "seen": []}]


@pytest.mark.asyncio
async def test_mismatch_is_ok_false(patched):
    out = await check.check_clip("v.mp4", FakeMedia(), [WORDS], "key", reader_for([["다른 글자"], [], []]))
    assert out["ok"] is False


@pytest.mark.asyncio
async def test_provider_error_is_ok_none_and_does_not_raise(patched):
    async def boom(frames_, api_key):
        raise RuntimeError("503")

    out = await check.check_clip("v.mp4", FakeMedia(), [WORDS], "key", boom)
    assert out == {"expected": [WORDS], "frames": [], "ok": None}


@pytest.mark.asyncio
async def test_unreadable_video_is_ok_none(patched):
    out = await check.check_clip("v.mp4", FakeMedia(fail=True), [WORDS], "key", reader_for([]))
    assert out["ok"] is None


@pytest.mark.asyncio
async def test_clip_with_no_length_is_ok_none_and_makes_no_call(patched):
    called = []

    async def reader(frames_, api_key):
        called.append(1)
        return []

    out = await check.check_clip("v.mp4", FakeMedia(duration=0.0), [WORDS], "key", reader)
    assert out["ok"] is None and called == []
