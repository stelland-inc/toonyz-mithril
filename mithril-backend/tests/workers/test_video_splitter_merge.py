"""Tests for short-segment merging in the video splitter.

Seedance r2v rejects reference clips shorter than ~1.8s. The splitter must
never emit a sub-minimum clip, while keeping the timeline contiguous (the
restyled clips are concatenated back together in order).
"""

from app.workers.handlers.video_splitter_generation import (
    MIN_SEGMENT_SECONDS,
    _merge_short_segments,
)


def _segs(*spans: tuple[float, float]) -> list[dict]:
    return [
        {
            "shot_index": i,
            "segment_index": 0,
            "start_sec": a,
            "end_sec": b,
            "duration": b - a,
            "s3_clip_url": "",
        }
        for i, (a, b) in enumerate(spans)
    ]


def _assert_contiguous(segments: list[dict]) -> None:
    for prev, nxt in zip(segments, segments[1:]):
        assert prev["end_sec"] == nxt["start_sec"], "timeline must stay contiguous"


def _assert_durations_consistent(segments: list[dict]) -> None:
    for s in segments:
        assert s["duration"] == s["end_sec"] - s["start_sec"]


class TestMergeShortSegments:
    def test_short_shot_in_middle_is_merged(self):
        out = _merge_short_segments(_segs((0, 5), (5, 6.2), (6.2, 11.2)))
        assert len(out) == 2
        _assert_contiguous(out)
        _assert_durations_consistent(out)
        assert all(s["duration"] >= MIN_SEGMENT_SECONDS for s in out)
        # Span endpoints are preserved (no footage lost or duplicated).
        assert out[0]["start_sec"] == 0
        assert out[-1]["end_sec"] == 11.2

    def test_short_tail_is_merged_into_previous(self):
        # 21s shot sub-split into 10 + 10 + 1 → the 1s tail must be absorbed.
        out = _merge_short_segments(_segs((0, 10), (10, 20), (20, 21)))
        assert len(out) == 2
        _assert_contiguous(out)
        assert all(s["duration"] >= MIN_SEGMENT_SECONDS for s in out)
        assert out[-1]["end_sec"] == 21

    def test_short_first_segment_is_merged_forward(self):
        out = _merge_short_segments(_segs((0, 1), (1, 6), (6, 11)))
        assert len(out) == 2
        _assert_contiguous(out)
        assert out[0]["start_sec"] == 0
        assert all(s["duration"] >= MIN_SEGMENT_SECONDS for s in out)

    def test_consecutive_short_segments_collapse(self):
        out = _merge_short_segments(_segs((0, 5), (5, 6), (6, 7), (7, 12)))
        _assert_contiguous(out)
        assert all(s["duration"] >= MIN_SEGMENT_SECONDS for s in out)
        assert out[0]["start_sec"] == 0
        assert out[-1]["end_sec"] == 12

    def test_already_valid_segments_unchanged(self):
        original = _segs((0, 5), (5, 10), (10, 18))
        out = _merge_short_segments(original)
        assert len(out) == 3
        assert [(s["start_sec"], s["end_sec"]) for s in out] == [
            (0, 5),
            (5, 10),
            (10, 18),
        ]

    def test_whole_video_too_short_is_left_as_is(self):
        # Nothing to merge into — the single clip is returned unchanged and the
        # handler logs a warning (it may still be rejected by Seedance).
        out = _merge_short_segments(_segs((0, 1)))
        assert len(out) == 1
        assert out[0]["duration"] == 1

    def test_surviving_segments_keep_unique_identity(self):
        out = _merge_short_segments(_segs((0, 5), (5, 6.2), (6.2, 11.2)))
        identities = [(s["shot_index"], s["segment_index"]) for s in out]
        assert len(identities) == len(set(identities))
