"""Unit tests for app.core.story_splitter.build_split_metadata (#763).

Pure Python, no async, no network. Covers what the storySplits document keeps
of a completed split: the metadata subset, the one-step degradation when the
LLM-written cliffhangers push it over the Firestore budget, and the give-up
case where even the scalars do not fit.
"""

from app.core.story_splitter import (
    MAX_SPLIT_METADATA_BYTES,
    build_split_metadata,
)


def _part(index: int, *, text_chars: int = 4000, reason_chars: int = 40) -> dict:
    return {
        "text": "본문" * (text_chars // 2),
        "cliffhangers": [
            {"sentence": f"문장 {index}", "reason": "이유" * (reason_chars // 2)}
        ],
        "episodeNumber": index + 1,
        "cliffhangerSentence": f"문장 {index}",
        "charCount": text_chars,
    }


def test_drops_text_and_keeps_the_cut_record():
    result = build_split_metadata([_part(0), _part(1)])

    assert result.dropped_cliffhangers is False
    assert result.parts is not None
    assert [set(part) for part in result.parts] == [
        {"episodeNumber", "cliffhangerSentence", "charCount", "cliffhangers"}
    ] * 2
    assert result.parts[0]["episodeNumber"] == 1
    assert result.parts[0]["cliffhangers"][0]["reason"].startswith("이유")
    # The whole point: the episode text never reaches Firestore.
    assert all("text" not in part for part in result.parts)


def test_classic_path_part_carries_event_count_and_no_episode_fields():
    part = {"text": "본문", "cliffhangers": [], "eventCount": 7}

    result = build_split_metadata([part])

    assert result.parts == [{"eventCount": 7, "cliffhangers": []}]


def test_zero_event_count_is_kept_not_treated_as_absent():
    result = build_split_metadata([{"text": "본문", "cliffhangers": [], "eventCount": 0}])

    assert result.parts is not None
    assert result.parts[0]["eventCount"] == 0


def test_empty_split_writes_an_empty_list():
    result = build_split_metadata([])

    assert result.parts == []
    assert result.size_bytes == 0


def test_oversized_cliffhangers_degrade_to_scalars():
    # Neither the cliffhanger count nor the `reason` length is capped by the
    # schema, so this is the realistic way the document blows up.
    parts = [_part(i, reason_chars=200_000) for i in range(4)]

    result = build_split_metadata(parts)

    assert result.dropped_cliffhangers is True
    assert result.parts is not None
    assert all("cliffhangers" not in part for part in result.parts)
    assert result.parts[0]["episodeNumber"] == 1
    assert result.size_bytes <= MAX_SPLIT_METADATA_BYTES


def test_gives_up_when_even_the_scalars_do_not_fit():
    parts = [_part(i, reason_chars=10) for i in range(200_000)]

    result = build_split_metadata(parts)

    assert result.parts is None
    assert result.size_bytes > MAX_SPLIT_METADATA_BYTES


def test_budget_is_measured_in_utf8_bytes_not_characters():
    # Korean is 3 bytes per character; a character-counted guard would let this
    # through at roughly a third of its real Firestore footprint.
    parts = [{"cliffhangerSentence": "가" * 300_000, "episodeNumber": 1, "text": ""}]

    result = build_split_metadata(parts, max_bytes=400_000)

    assert result.parts is None
