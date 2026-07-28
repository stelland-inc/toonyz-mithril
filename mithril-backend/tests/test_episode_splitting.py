"""Gate 2 web-novel episode splitting (#679) — slicing + auto-check tests.

Covers the two units the spec insists on keeping apart:
  * reading-sized slicing (`core/episode_slicing.py`) — technical batching,
  * episode splitting (`core/episode_splitting.py`) — story boundaries + the
    deterministic auto-checks over them.
"""

import pytest

from app.core.episode_slicing import (
    ends_at_sentence_boundary,
    next_batch_end,
    slice_reading_batches,
    ReadingBatch,
)
from app.core.episode_splitting import (
    Episode,
    build_episode_split_qa_report,
    close_final_episode,
    evaluate_cliffhanger_verbatim_qa,
    evaluate_episode_char_range_qa,
    evaluate_episode_contiguity_qa,
    evaluate_episode_event_balance_qa,
    evaluate_episode_numbering_qa,
    evaluate_reading_batch_qa,
    resolve_episodes,
)
from app.workers.handlers.story_splitter_generation import find_split_point


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


def _make_text(sentences_per_paragraph: int, paragraphs: int) -> str:
    """Deterministic multi-paragraph Korean-ish manuscript."""
    blocks = []
    n = 0
    for p in range(paragraphs):
        sentences = []
        for _ in range(sentences_per_paragraph):
            sentences.append(f"문장 {n} 이것은 충분히 긴 문장입니다.")
            n += 1
        blocks.append(" ".join(sentences))
    return "\n\n".join(blocks)


def _episodes(spans: list[tuple[int, int, int]]) -> list[Episode]:
    return [
        Episode(
            episode_number=num,
            start_char_index=start,
            end_char_index=end,
            char_count=end - start,
            cliffhanger_sentence="x",
        )
        for num, start, end in spans
    ]


# ---------------------------------------------------------------------------
# Step 1 — reading-sized slicing
# ---------------------------------------------------------------------------


def test_short_text_is_a_single_batch():
    text = _make_text(3, 2)
    result = slice_reading_batches(text, max_chars=50_000)
    assert len(result.batches) == 1
    assert result.batches[0].start_char == 0
    assert result.batches[0].end_char == len(text)
    assert result.batches[0].cut_kind == "eof"


def test_batches_never_exceed_max_chars_and_cover_the_source():
    text = _make_text(4, 60)
    max_chars = 400
    result = slice_reading_batches(text, max_chars=max_chars)

    assert len(result.batches) > 1
    assert all(b.char_count <= max_chars for b in result.batches)
    # Contiguous and complete.
    assert result.batches[0].start_char == 0
    assert result.batches[-1].end_char == len(text)
    for prev, nxt in zip(result.batches, result.batches[1:]):
        assert prev.end_char == nxt.start_char


def test_batch_cut_never_lands_mid_sentence():
    text = _make_text(4, 60)
    result = slice_reading_batches(text, max_chars=400)
    assert result.issues == []
    for batch in result.batches:
        assert ends_at_sentence_boundary(text, batch.end_char), batch


def test_paragraph_break_is_preferred_over_a_sentence_end():
    # Two paragraphs; the paragraph break sits deep enough in the window to win.
    para_a = "가나다 첫 문장입니다. 두 번째 문장입니다."
    para_b = "라마바 세 번째 문장입니다. 네 번째 문장입니다."
    text = f"{para_a}\n\n{para_b}"
    end, kind = next_batch_end(text, 0, max_chars=len(para_a) + 6)
    assert kind == "paragraph"
    assert text[:end].strip() == para_a


def test_unbroken_block_falls_back_to_a_flagged_hard_cut():
    text = "가" * 3000
    result = slice_reading_batches(text, max_chars=1000)
    assert any(i.kind == "hard_cut" for i in result.issues)
    assert all(b.char_count <= 1000 for b in result.batches)
    # Still covers the source despite the hard cut.
    assert result.batches[-1].end_char == len(text)


def test_next_batch_end_always_advances():
    text = "가" * 500
    end, _ = next_batch_end(text, 0, max_chars=10)
    assert end > 0


# ---------------------------------------------------------------------------
# Step 2 — episode boundary resolution
# ---------------------------------------------------------------------------


def test_resolve_episodes_derives_contiguous_spans_from_verbatim_sentences():
    text = "첫 사건이 벌어졌다. 그가 뒤를 돌아보았다. 문이 열렸다. 아무도 없었다."
    raw = [
        {"cliffhanger_sentence": "그가 뒤를 돌아보았다.", "reason": "긴장"},
        {"cliffhanger_sentence": "아무도 없었다.", "reason": "불안"},
    ]
    resolution = resolve_episodes(
        raw, text,
        search_start=0, search_end=len(text),
        start_episode_number=5, locate=find_split_point,
    )

    assert [e.episode_number for e in resolution.episodes] == [5, 6]
    assert resolution.episodes[0].start_char_index == 0
    assert resolution.episodes[0].end_char_index == resolution.episodes[1].start_char_index
    assert resolution.unresolved == []
    assert resolution.cursor == resolution.episodes[-1].end_char_index


def test_unlocatable_cliffhanger_is_dropped_not_guessed():
    text = "첫 사건이 벌어졌다. 문이 열렸다."
    raw = [
        {"cliffhanger_sentence": "완전히 다른 텍스트가 여기 있습니다 정말로.", "reason": "x"},
        {"cliffhanger_sentence": "문이 열렸다.", "reason": "y"},
    ]
    resolution = resolve_episodes(
        raw, text,
        search_start=0, search_end=len(text),
        start_episode_number=1, locate=find_split_point,
    )

    assert len(resolution.unresolved) == 1
    # The surviving episode absorbs the dropped one's text — no gap is created.
    assert len(resolution.episodes) == 1
    assert resolution.episodes[0].start_char_index == 0
    assert resolution.episodes[0].end_char_index == len(text)


def test_close_final_episode_absorbs_the_manuscript_tail():
    text = "가" * 100
    episodes = _episodes([(1, 0, 60)])
    closed = close_final_episode(episodes, text, cursor=60, start_episode_number=2)
    assert len(closed) == 1
    assert closed[0].end_char_index == 100
    assert closed[0].char_count == 100


def test_close_final_episode_creates_one_episode_when_nothing_resolved():
    text = "가" * 100
    closed = close_final_episode([], text, cursor=0, start_episode_number=7)
    assert len(closed) == 1
    assert closed[0].episode_number == 7
    assert closed[0].cliffhanger_sentence == ""
    assert (closed[0].start_char_index, closed[0].end_char_index) == (0, 100)


# ---------------------------------------------------------------------------
# Auto-checks
# ---------------------------------------------------------------------------


def test_cliffhanger_verbatim_check_passes_on_an_exact_quote():
    text = "첫 사건이 벌어졌다. 문이 열렸다."
    resolution = resolve_episodes(
        [{"cliffhanger_sentence": "문이 열렸다.", "reason": "y"}], text,
        search_start=0, search_end=len(text),
        start_episode_number=1, locate=find_split_point,
    )
    item = evaluate_cliffhanger_verbatim_qa(resolution.episodes, text)
    assert item.status == "pass"


def test_cliffhanger_verbatim_check_fails_on_a_paraphrase():
    # The fuzzy locator still finds a boundary, but the quote is not verbatim —
    # exactly the case this critical check exists to catch.
    text = "그는 천천히 문을 열고 밖으로 걸어 나갔다."
    paraphrase = "그는 천천히 문을 열고 밖으로 걸어 나갔다"  # trailing period dropped
    episodes = [
        Episode(
            episode_number=1,
            start_char_index=0,
            end_char_index=len(text),
            char_count=len(text),
            cliffhanger_sentence=paraphrase,
        )
    ]
    item = evaluate_cliffhanger_verbatim_qa(episodes, text)
    assert item.status == "fail"
    assert item.metrics["violation_count"] == 1


def test_cliffhanger_check_reports_unresolved_entries():
    item = evaluate_cliffhanger_verbatim_qa(
        [], "text", unresolved=[{"cliffhanger_sentence": "x", "reason": "not found"}]
    )
    assert item.status == "fail"


def test_numbering_check_passes_when_continuing_a_series():
    item = evaluate_episode_numbering_qa(_episodes([(12, 0, 5), (13, 5, 9)]), 12)
    assert item.status == "pass"
    assert item.metrics["first"] == 12


def test_numbering_check_fails_when_the_series_restarts_at_one():
    item = evaluate_episode_numbering_qa(_episodes([(1, 0, 5), (2, 5, 9)]), 12)
    assert item.status == "fail"


def test_numbering_check_fails_on_a_gap():
    item = evaluate_episode_numbering_qa(_episodes([(1, 0, 5), (3, 5, 9)]), 1)
    assert item.status == "fail"
    assert item.metrics["violations"] == [{"expected": 2, "actual": 3}]


def test_contiguity_check_passes_on_a_clean_tiling():
    item = evaluate_episode_contiguity_qa(_episodes([(1, 0, 5), (2, 5, 9)]), total_chars=9)
    assert item.status == "pass"


@pytest.mark.parametrize(
    "spans,total,kind",
    [
        ([(1, 0, 5), (2, 6, 9)], 9, "gap"),
        ([(1, 0, 7), (2, 5, 9)], 9, "overlap"),
        ([(1, 2, 5), (2, 5, 9)], 9, "leading_gap"),
        ([(1, 0, 5), (2, 5, 8)], 9, "trailing_gap"),
    ],
)
def test_contiguity_check_fails_on_gap_or_overlap(spans, total, kind):
    item = evaluate_episode_contiguity_qa(_episodes(spans), total_chars=total)
    assert item.status == "fail"
    assert kind in [v["kind"] for v in item.metrics["violations"]]


def test_char_range_check_passes_inside_the_range():
    item = evaluate_episode_char_range_qa(_episodes([(1, 0, 5000), (2, 5000, 11000)]), 4000, 7000)
    assert item.status == "pass"


def test_char_range_check_warns_on_a_small_deviation():
    # 7800 chars: over the 7000 ceiling but inside the 50% hard margin.
    item = evaluate_episode_char_range_qa(_episodes([(1, 0, 7800), (2, 7800, 13000)]), 4000, 7000)
    assert item.status == "warn"
    assert item.metrics["warning_count"] == 1
    assert item.metrics["violation_count"] == 0


def test_char_range_check_fails_on_a_large_deviation():
    item = evaluate_episode_char_range_qa(_episodes([(1, 0, 40000), (2, 40000, 45000)]), 4000, 7000)
    assert item.status == "fail"


def test_char_range_check_exempts_the_short_trailing_episode():
    item = evaluate_episode_char_range_qa(_episodes([(1, 0, 5000), (2, 5000, 5200)]), 4000, 7000)
    assert item.status == "pass"


def test_char_range_check_is_not_applicable_without_a_configured_range():
    item = evaluate_episode_char_range_qa(_episodes([(1, 0, 5000)]), 0, 0)
    assert item.status == "not_applicable"


def test_reading_batch_checks_flag_missing_continuation_summary():
    text = _make_text(4, 40)
    batches = [
        ReadingBatch(index=0, start_char=0, end_char=200, has_prev_summary=False),
        ReadingBatch(index=1, start_char=200, end_char=400, has_prev_summary=True, summary=""),
    ]
    items = {i.item: i for i in evaluate_reading_batch_qa(batches, text, max_batch_chars=50_000)}
    assert items["reading_batch_summary_carry"].status == "fail"


def test_reading_batch_summary_check_not_applicable_for_a_single_batch():
    text = _make_text(2, 2)
    batches = [ReadingBatch(index=0, start_char=0, end_char=len(text))]
    items = {i.item: i for i in evaluate_reading_batch_qa(batches, text, max_batch_chars=50_000)}
    assert items["reading_batch_summary_carry"].status == "not_applicable"
    assert items["reading_batch_size"].status == "pass"


def test_reading_batch_size_check_fails_when_over_the_cap():
    text = _make_text(4, 40)
    batches = [ReadingBatch(index=0, start_char=0, end_char=len(text))]
    items = {i.item: i for i in evaluate_reading_batch_qa(batches, text, max_batch_chars=10)}
    assert items["reading_batch_size"].status == "fail"


# ---------------------------------------------------------------------------
# Report assembly
# ---------------------------------------------------------------------------


def test_report_is_serializable_and_passes_on_a_clean_split():
    text = "첫 사건이 벌어졌다. 그가 뒤를 돌아보았다. 문이 열렸다. 아무도 없었다."
    raw = [
        {"cliffhanger_sentence": "그가 뒤를 돌아보았다.", "reason": "긴장"},
        {"cliffhanger_sentence": "아무도 없었다.", "reason": "불안"},
    ]
    resolution = resolve_episodes(
        raw, text, search_start=0, search_end=len(text),
        start_episode_number=1, locate=find_split_point,
    )
    episodes = close_final_episode(
        resolution.episodes, text, cursor=resolution.cursor, start_episode_number=3,
    )
    batches = [ReadingBatch(index=0, start_char=0, end_char=len(text))]

    report = build_episode_split_qa_report(
        "job-1", episodes, text,
        batches=batches, max_batch_chars=50_000,
        min_chars=0, max_chars=0,  # range not configured -> not_applicable
        start_episode_number=1,
    )

    assert isinstance(report, dict)
    assert report["overall_pass"] is True
    assert report["episode_count"] == 2
    assert (report["first_episode_number"], report["last_episode_number"]) == (1, 2)
    assert {i["item"] for i in report["items"]} == {
        "episode_cliffhanger_verbatim",
        "episode_numbering_continuity",
        "episode_contiguity",
        "episode_char_range",
        "episode_event_balance",
        "reading_batch_size",
        "reading_batch_sentence_boundary",
        "reading_batch_summary_carry",
    }


def test_event_balance_is_reported_as_explicitly_not_applicable():
    """Episode mode has no event-balance target; the rule must be visibly skipped
    in the rollup rather than silently absent."""
    item = evaluate_episode_event_balance_qa(_episodes([(1, 0, 5000), (2, 5000, 9000)]))
    assert item.status == "not_applicable"
    assert item.metrics["episode_count"] == 2


def test_report_overall_pass_tolerates_warn_but_not_fail():
    text = "가" * 13800
    warn_episodes = _episodes([(1, 0, 7800), (2, 7800, 13800)])
    report = build_episode_split_qa_report(
        "job-2", warn_episodes, text,
        batches=[ReadingBatch(index=0, start_char=0, end_char=len(text))],
        max_batch_chars=50_000, min_chars=4000, max_chars=7000,
        start_episode_number=1,
    )
    statuses = {i["item"]: i["status"] for i in report["items"]}
    assert statuses["episode_char_range"] == "warn"
    # The cliffhangers here are placeholders, so verbatim fails and drags the
    # report down — proving `fail` is what flips overall_pass, not `warn`.
    assert statuses["episode_cliffhanger_verbatim"] == "fail"
    assert report["overall_pass"] is False
