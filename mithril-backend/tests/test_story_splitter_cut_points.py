"""#1141: a story part ends after a whole sentence (R1-R12). Short made-up Korean, not a client's story."""

import asyncio
import logging
from unittest.mock import AsyncMock, patch

from app.core.episode_slicing import extend_over_closers, is_whole_cut, nearest_sentence_end
from app.core.story_splitter import Candidate
from app.workers.handlers import story_splitter_generation as ssg
from app.workers.handlers.story_splitter_generation import _derive_char_ends, find_split_point

SENTENCE = "“하……. 내 꼴이 정말 우습구나.”"


def _end_ok(text: str, end: int, expect_tail: str) -> bool:
    return end != -1 and text[:end].endswith(expect_tail)


# R1
def test_r1_break_inside_word_cut_after_closing_quote():
    text = "그는 웃었다. “하……. 내 꼴이 정말 우습구\n나.” 그리고 문을 닫았다."
    end = find_split_point(SENTENCE, text)
    assert text[:end].endswith("우습구\n나.”")
    assert text[end:].startswith(" 그리고")


# R2
def test_r2_one_two_three_breaks_cut_after_final_period():
    for broken in ("정말 우습\n구나.", "정말 우\n습\n구나.", "정\n말 우\n습\n구나."):
        text = f"앞 문장이다. 내 꼴이 {broken} 다음 문장이다."
        end = find_split_point("내 꼴이 정말 우습구나.", text)
        assert text[:end].endswith("구나."), broken
        assert text[end:].startswith(" 다음"), broken


# R3
def test_r3_sentence_lost_to_breaks_is_found():
    text = "가나다라마바사. 그녀는 아무도 없는 복\n도를 천천\n히 걸어갔다. 끝."
    assert find_split_point("그녀는 아무도 없는 복도를 천천히 걸어갔다.", text) != -1


# R4
def test_r4_missing_final_punctuation_is_included():
    text = "시작이다. “하……. 내 꼴이 정말 우습구나.” 다음이다."
    end = find_split_point("“하……. 내 꼴이 정말 우습구나", text)
    assert text[:end].endswith("우습구나.”")
    end = find_split_point("“하……. 내 꼴이 정말 우습구나.", text)
    assert text[:end].endswith("우습구나.”")


# R5
def test_r5_no_breaks_same_offsets_as_before_for_complete_quotes():
    text = "시작이다. 그는 문을 열었다. “안녕하세요.” 다음이다."
    sentence = "그는 문을 열었다."
    assert find_split_point(sentence, text) == text.index(sentence) + len(sentence)
    quote = "“안녕하세요.”"
    assert find_split_point(quote, text) == text.index(quote) + len(quote)


# R6
def test_r6_repeated_sentence_resolves_to_successive_occurrences():
    text = "그는 떠났다. 중간 이야기가 있다. 그는 떠났다. 마지막 이야기다. 그는 떠났다."
    raw = [{"sentence": "그는 떠났다.", "event_id": i, "intensity_score": 5} for i in range(3)]
    ends = [c.char_end for c in _derive_char_ends(raw, text)]
    assert len(ends) == 3 and ends == sorted(set(ends))
    assert ends[0] == text.index("그는 떠났다.") + len("그는 떠났다.")


# R7
def test_r7_reworded_sentence_lands_on_sentence_end_or_stays():
    text = "비가 오는 밤이었다. 그녀는 아무도 없는 긴 복도를 천천히 걸어갔다. 문이 열렸다."
    end = find_split_point("그녀는 아무도 없는 긴 복도를 아주 천천히 걸어갔다.", text)
    assert text[:end].endswith("걸어갔다.")
    # nothing within 20 characters: stays
    flat = "가" * 100
    assert nearest_sentence_end(flat, 50) == 50


# R8
def test_r8_absent_text_returns_minus_one():
    assert find_split_point("전혀 다른 이야기를 하는 문장이다.", "비가 오는 밤이었다. 문이 열렸다.") == -1


# R9
def test_r9_short_sentence_skips_whitespace_free_match():
    # "나가자" is 3 chars; split across a break it must not match through the compact step.
    text = "그는 말했다. 나\n가자. 끝."
    assert ssg._whitespace_free_find_split_point("나가자", "나 가자", [0, 1, 2]) == -1
    assert find_split_point("나가자", text) == -1


# helpers
def test_helpers():
    t = "그는 웃었다.” 다음."
    assert extend_over_closers(t, t.index(".")) == t.index("”") + 1
    assert is_whole_cut(t, t.index("”") + 1)
    assert not is_whole_cut(t, t.index("."))  # leaves the closing quote behind
    assert not is_whole_cut(t, 3)
    assert is_whole_cut(t, len(t))
    z = "끝났다.”\u200b\n\n다음."
    assert extend_over_closers(z, z.index(".") + 1) == z.index("\n")
    assert is_whole_cut(z, z.index("\n"))


def _run_split(text, ends):
    cands = [Candidate(sentence=f"s{i}", intensity_score=5, event_id=i, char_end=e) for i, e in enumerate(ends)]
    with (
        patch.object(ssg, "_extract_candidates", AsyncMock(return_value=(cands, len(cands) + 1, None))),
        patch.object(ssg, "_analyze_part", AsyncMock(return_value=[])),
        patch.object(ssg, "select_split_points") as sel,
    ):
        from app.core.story_splitter import SelectionResult
        sel.return_value = SelectionResult(
            boundaries=[cands[0]], part_event_counts=[1, 1], guardrail_violation=False
        )
        return asyncio.run(ssg._split_story_with_gemini("job1", text, "", 2, "key"))


# R10
def test_r10_cut_without_final_punctuation_is_valid_and_warns(caplog):
    text = "제목 없음\n첫째 줄\n둘째 줄이다. 셋째 줄."
    end = text.index("첫째 줄") + len("첫째 줄")
    with caplog.at_level(logging.WARNING):
        parts, *_ = _run_split(text, [end])
    assert len(parts) == 2
    warnings = [r for r in caplog.records if "not at a sentence end" in r.getMessage()]
    assert len(warnings) == 1 and "job1" in warnings[0].getMessage() and str(end) in warnings[0].getMessage()


# R11
def test_r11_parts_joined_equal_source_without_whitespace(caplog):
    text = "그는 웃었다. “하……. 내 꼴이 정말 우습구\n나.” 그리고 문을 닫았다."
    end = find_split_point(SENTENCE, text)
    parts, *_ = _run_split(text, [end])
    assert "".join(p["text"] for p in parts).split() == text.split() or (
        "".join("".join(p["text"].split()) for p in parts) == "".join(text.split())
    )
    assert not any("not at a sentence end" in r.getMessage() for r in caplog.records)
