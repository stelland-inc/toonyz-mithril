"""Gate 2 handler wiring (#679): the multi-batch episode loop in the StorySplitter.

Exercises `_split_story_into_episodes` with the model calls stubbed out, so the
loop mechanics under test are the real ones: reading-batch advance, carry-forward
of a batch's unconsumed tail, serialized numbering across batches, the summary
prepended from batch 2 on, and the no-resolvable-cliffhanger fallback.
"""

import pytest

from app.workers.handlers import story_splitter_generation as handler


def _paragraphs(count: int, sentences: int = 6) -> str:
    blocks = []
    n = 0
    for _ in range(count):
        block = " ".join(f"문장 {n + i} 이것은 충분히 긴 본문 문장입니다." for i in range(sentences))
        n += sentences
        blocks.append(block)
    return "\n\n".join(blocks)


@pytest.fixture
def stub_calls(monkeypatch):
    """Stub the three model calls; record what each batch was asked."""
    calls = {"split": [], "summary": [], "analyze": 0}

    async def fake_analyze(job_id, api_key, part_text, guidelines, part_index, total_parts):
        calls["analyze"] += 1
        return [{"sentence": "s", "reason": "r"}]

    async def fake_summary(job_id, api_key, tail_text, previous_summary):
        calls["summary"].append(tail_text)
        return f"summary-{len(calls['summary'])}"

    async def fake_cancel(job_id):
        return None

    monkeypatch.setattr(handler, "_analyze_part", fake_analyze)
    monkeypatch.setattr(handler, "_summarize_batch_end", fake_summary)
    monkeypatch.setattr(handler, "check_cancellation", fake_cancel)
    return calls


def _stub_split(monkeypatch, calls, picker):
    """`picker(batch_text, next_number, previous_summary, is_final)` -> raw episodes."""

    async def fake_split(api_key, batch_text, guidelines, *, min_chars, max_chars,
                         next_episode_number, previous_summary, is_final_batch):
        calls["split"].append({
            "batch_text": batch_text,
            "next_episode_number": next_episode_number,
            "previous_summary": previous_summary,
            "is_final_batch": is_final_batch,
        })
        return picker(batch_text, next_episode_number, previous_summary, is_final_batch), object()

    monkeypatch.setattr(handler, "_generate_episode_split", fake_split)


def _last_sentence_of(chunk: str) -> str:
    """Last full '…다.' sentence in `chunk`, verbatim."""
    pieces = [p for p in chunk.split("다.") if p.strip()]
    return pieces[-2].strip() + "다." if len(pieces) >= 2 else chunk.strip()


@pytest.mark.asyncio
async def test_single_batch_split_numbers_from_one(monkeypatch, stub_calls):
    text = "첫 사건이 벌어졌다. 그가 뒤를 돌아보았다. 문이 열렸다. 아무도 없었다."

    def picker(batch_text, next_number, prev_summary, is_final):
        return [
            {"cliffhanger_sentence": "그가 뒤를 돌아보았다.", "reason": "긴장"},
            {"cliffhanger_sentence": "아무도 없었다.", "reason": "불안"},
        ]

    _stub_split(monkeypatch, stub_calls, picker)

    parts, outcome = await handler._split_story_into_episodes(
        "job-1", text, "", "key",
        series_id="", min_chars=0, max_chars=0, max_batch_chars=50_000,
    )

    assert len(stub_calls["split"]) == 1
    assert stub_calls["split"][0]["is_final_batch"] is True
    assert stub_calls["split"][0]["previous_summary"] == ""
    assert [p["episodeNumber"] for p in parts] == [1, 2]
    assert outcome.start_episode_number == 1
    assert outcome.last_episode_number == 2
    # Episodes tile the manuscript exactly.
    assert outcome.episodes[0].start_char_index == 0
    assert outcome.episodes[-1].end_char_index == len(text)
    assert outcome.qa_report["overall_pass"] is True
    assert stub_calls["analyze"] == 2


@pytest.mark.asyncio
async def test_multi_batch_carries_summary_and_continues_numbering(monkeypatch, stub_calls):
    text = _paragraphs(12)

    def picker(batch_text, next_number, prev_summary, is_final):
        # One episode per batch, ending on the batch's last complete sentence.
        return [{"cliffhanger_sentence": _last_sentence_of(batch_text), "reason": "r"}]

    _stub_split(monkeypatch, stub_calls, picker)

    parts, outcome = await handler._split_story_into_episodes(
        "job-2", text, "", "key",
        series_id="", min_chars=0, max_chars=0, max_batch_chars=400,
    )

    assert len(outcome.batches) > 2
    # Batch 1 gets no summary; every later batch gets the previous one's.
    assert stub_calls["split"][0]["previous_summary"] == ""
    assert all(c["previous_summary"] for c in stub_calls["split"][1:])
    assert [b.has_prev_summary for b in outcome.batches] == \
        [False] + [True] * (len(outcome.batches) - 1)

    # Numbering is strictly serial across batches — never restarts.
    numbers = [e.episode_number for e in outcome.episodes]
    assert numbers == list(range(1, len(numbers) + 1))

    # Coverage is gap-free and complete.
    assert outcome.episodes[0].start_char_index == 0
    assert outcome.episodes[-1].end_char_index == len(text)
    for prev, nxt in zip(outcome.episodes, outcome.episodes[1:]):
        assert prev.end_char_index == nxt.start_char_index


@pytest.mark.asyncio
async def test_batch_start_follows_the_episode_boundary_not_the_batch_end(monkeypatch, stub_calls):
    """The unconsumed tail of a batch carries into the next batch."""
    text = _paragraphs(10)

    def picker(batch_text, next_number, prev_summary, is_final):
        # Deliberately end the episode well before the batch end, leaving a tail.
        head = batch_text[:len(batch_text) // 2]
        return [{"cliffhanger_sentence": _last_sentence_of(head), "reason": "r"}]

    _stub_split(monkeypatch, stub_calls, picker)

    _parts, outcome = await handler._split_story_into_episodes(
        "job-3", text, "", "key",
        series_id="", min_chars=0, max_chars=0, max_batch_chars=500,
    )

    starts = {e.start_char_index for e in outcome.episodes}
    for prev, nxt in zip(outcome.batches, outcome.batches[1:]):
        # The next batch resumes at an episode boundary strictly inside the
        # previous batch, i.e. the tail was carried rather than dropped.
        assert nxt.start_char < prev.end_char
        assert nxt.start_char in starts


@pytest.mark.asyncio
async def test_unresolvable_batch_emits_a_flagged_fallback_episode(monkeypatch, stub_calls):
    text = _paragraphs(8)

    def picker(batch_text, next_number, prev_summary, is_final):
        return [{"cliffhanger_sentence": "이 문장은 원고에 존재하지 않는 완전히 다른 문장입니다.", "reason": "r"}]

    _stub_split(monkeypatch, stub_calls, picker)

    _parts, outcome = await handler._split_story_into_episodes(
        "job-4", text, "", "key",
        series_id="", min_chars=0, max_chars=0, max_batch_chars=400,
    )

    assert outcome.unresolved  # every batch failed to locate its cliffhanger
    assert outcome.episodes  # but coverage is still complete
    assert outcome.episodes[0].start_char_index == 0
    assert outcome.episodes[-1].end_char_index == len(text)
    # The failure is surfaced, not swallowed.
    verbatim = next(
        i for i in outcome.qa_report["items"] if i["item"] == "episode_cliffhanger_verbatim"
    )
    assert verbatim["status"] == "fail"
    assert outcome.qa_report["overall_pass"] is False


@pytest.mark.asyncio
async def test_reading_batches_respect_the_max_chars_cap(monkeypatch, stub_calls):
    text = _paragraphs(12)

    def picker(batch_text, next_number, prev_summary, is_final):
        return [{"cliffhanger_sentence": _last_sentence_of(batch_text), "reason": "r"}]

    _stub_split(monkeypatch, stub_calls, picker)

    _parts, outcome = await handler._split_story_into_episodes(
        "job-5", text, "", "key",
        series_id="", min_chars=0, max_chars=0, max_batch_chars=400,
    )

    assert all(b.char_count <= 400 for b in outcome.batches)
    size_item = next(
        i for i in outcome.qa_report["items"] if i["item"] == "reading_batch_size"
    )
    assert size_item["status"] == "pass"
