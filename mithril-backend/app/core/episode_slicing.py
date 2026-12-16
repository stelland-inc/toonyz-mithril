"""Gate 2 Step 1 — reading-sized slicing of a web-novel manuscript (#679).

Pure logic, no LLM, no I/O.

This is the TECHNICAL unit only: the most source text the model can digest in
one pass (~50k chars). It has nothing to do with where an episode ends — that
is a story decision made by the model in Step 2 (`episode_splitting.py`).
Conflating the two is the single mistake the Gate 2 spec calls out, so the two
modules stay separate on purpose.

Rules implemented here:
  - A batch never exceeds `max_chars`.
  - A batch is never cut mid-sentence. Preference order for the cut point:
      1. a paragraph break (blank line) — the closest deterministic proxy for
         "a resolved event", which the spec asks us to prefer;
      2. a sentence terminator;
      3. a hard cut at `max_chars` (only when the window contains neither,
         e.g. one unbroken 50k-char block). Flagged, never silent.
  - Batch 2 onward carries a short summary of where the previous batch ended;
    producing that summary is the caller's job (it needs the model), recording
    whether it was present is this module's.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Sentence terminators across Latin and CJK punctuation.
_TERMINATORS = frozenset(".!?…。！？")

# Characters allowed to trail a terminator and still belong to the same
# sentence (closing quotes / brackets). A cut lands *after* these.
_CLOSERS = frozenset("\"'’”)]}」』》›»〉")

# A cut point must consume at least this share of the window, otherwise the
# batch degenerates into a tiny slice and the pass count explodes.
_MIN_FILL_RATIO = 0.5


@dataclass
class ReadingBatch:
    """One reading-sized pass over the source text.

    `start_char` / `end_char` index the FULL source text, not the batch. Batch
    starts are not necessarily the previous batch's end: the runtime carries
    the unconsumed tail of a batch (text after its last episode boundary)
    forward, so `start_char` is normally the previous batch's last episode end.
    """

    index: int
    start_char: int
    end_char: int
    cut_kind: str = "eof"  # "paragraph" | "sentence" | "hard" | "eof"
    has_prev_summary: bool = False
    summary: str = ""

    @property
    def char_count(self) -> int:
        return self.end_char - self.start_char


@dataclass
class BatchSliceIssue:
    """A deterministic problem found while slicing (surfaced in the QA report)."""

    batch_index: int
    kind: str
    detail: str = ""


@dataclass
class SliceResult:
    batches: list[ReadingBatch] = field(default_factory=list)
    issues: list[BatchSliceIssue] = field(default_factory=list)


def _cut_offsets(segment: str) -> tuple[int, int]:
    """Return (last_paragraph_break_offset, last_sentence_end_offset) in `segment`.

    Both offsets are exclusive ends — `segment[:offset]` is a clean slice. 0
    means "no such cut point".
    """
    paragraph_end = 0
    sentence_end = 0

    length = len(segment)
    i = 0
    while i < length:
        char = segment[i]

        if char == "\n":
            # Consume the whole run of whitespace; a run containing >=2 newlines
            # is a paragraph break.
            j = i
            newlines = 0
            while j < length and segment[j].isspace():
                if segment[j] == "\n":
                    newlines += 1
                j += 1
            # Cut after the terminator's line, before the next paragraph's text.
            sentence_end = max(sentence_end, i + 1)
            if newlines >= 2:
                paragraph_end = max(paragraph_end, j)
            i = j
            continue

        if char in _TERMINATORS:
            j = i + 1
            # Absorb terminator runs ("...", "?!") and any closing quotes.
            while j < length and (segment[j] in _TERMINATORS or segment[j] in _CLOSERS):
                j += 1
            sentence_end = max(sentence_end, j)
            i = j
            continue

        i += 1

    return paragraph_end, sentence_end


def next_batch_end(text: str, start: int, max_chars: int) -> tuple[int, str]:
    """End index (exclusive) of the batch beginning at `start`, plus its cut kind.

    Never returns `start` — a batch always makes forward progress, otherwise the
    caller's loop cannot terminate.
    """
    if max_chars <= 0:
        raise ValueError(f"max_chars must be positive, got {max_chars}")
    if start >= len(text):
        return len(text), "eof"

    remaining = len(text) - start
    if remaining <= max_chars:
        return len(text), "eof"

    window = text[start:start + max_chars]
    paragraph_end, sentence_end = _cut_offsets(window)
    floor = int(max_chars * _MIN_FILL_RATIO)

    if paragraph_end >= floor:
        return start + paragraph_end, "paragraph"
    if sentence_end >= floor:
        return start + sentence_end, "sentence"
    # Neither cut point sits deep enough into the window — accept a shallower
    # sentence cut over a mid-sentence one before falling back to a hard cut.
    if sentence_end > 0:
        return start + sentence_end, "sentence"
    if paragraph_end > 0:
        return start + paragraph_end, "paragraph"
    return start + max_chars, "hard"


def slice_reading_batches(text: str, max_chars: int) -> SliceResult:
    """Slice `text` front-to-back into reading-sized batches.

    Used for the standalone auto-check and as the reference implementation. The
    runtime path calls `next_batch_end` incrementally instead, because each
    batch's real start depends on where the model put the last episode boundary
    (carry-forward). Both produce `ReadingBatch` records that
    `episode_splitting.build_episode_split_qa_report` can check.
    """
    result = SliceResult()
    if not text:
        return result

    cursor = 0
    index = 0
    while cursor < len(text):
        end, cut_kind = next_batch_end(text, cursor, max_chars)
        batch = ReadingBatch(
            index=index,
            start_char=cursor,
            end_char=end,
            cut_kind=cut_kind,
            has_prev_summary=index > 0,
        )
        result.batches.append(batch)
        if cut_kind == "hard":
            result.issues.append(
                BatchSliceIssue(
                    batch_index=index,
                    kind="hard_cut",
                    detail=(
                        "no sentence or paragraph boundary found in the window; "
                        "cut mid-sentence at max_chars"
                    ),
                )
            )
        cursor = end
        index += 1

    return result


def ends_at_sentence_boundary(text: str, end: int) -> bool:
    """True when `text[:end]` ends on a sentence/paragraph boundary or at EOF."""
    if end >= len(text):
        return True
    if end <= 0:
        return False
    tail = text[:end].rstrip()
    # Closing quotes/brackets belong to the sentence they close, so peel them
    # off before looking for the terminator itself.
    while tail and tail[-1] in _CLOSERS:
        tail = tail[:-1]
    if not tail:
        return False
    return tail[-1] in _TERMINATORS


_NEAREST_SENTENCE_END_WINDOW = 20

# Zero-width characters the splitter's normalizer already ignores (`_normalize_char`).
_ZERO_WIDTH = "\u200b\ufeff"


def _is_blank(ch: str) -> bool:
    return ch.isspace() or ch in _ZERO_WIDTH


def _rstrip_blanks(text: str) -> str:
    end = len(text)
    while end and _is_blank(text[end - 1]):
        end -= 1
    return text[:end]


def extend_over_closers(text: str, end: int) -> int:
    """Move `end` past any terminators and closing marks directly after it (#1141 D2).

    A match for a cliffhanger sentence may stop before its final `.` or `”` when
    the model left them out; the cut belongs after them.
    """
    end = max(end, 0)
    while end < len(text) and (text[end] in _TERMINATORS or text[end] in _CLOSERS):
        end += 1
    if end and text[end - 1] in _CLOSERS:
        while end < len(text) and text[end] in _ZERO_WIDTH:
            end += 1
    return end


def is_whole_cut(text: str, end: int) -> bool:
    """True when a cut at `end` is at the end of the text, or follows a terminator or
    closing mark and is followed by whitespace (#1141 D4).

    Stricter than `ends_at_sentence_boundary`, which accepts a cut that leaves a
    closing quote behind. That function is unchanged: reading batches use it.
    """
    if end >= len(text):
        return True
    if end <= 0:
        return False
    tail = _rstrip_blanks(text[:end])
    if not tail or (tail[-1] not in _TERMINATORS and tail[-1] not in _CLOSERS):
        return False
    return _is_blank(text[end]) or _is_blank(text[end - 1])


def _is_sentence_end(text: str, end: int) -> bool:
    """A whole cut whose text before it ends in a terminator once closers are peeled."""
    # The end itself sits right after the punctuation, not after the space that follows it.
    if not is_whole_cut(text, end) or _is_blank(text[min(end, len(text)) - 1]):
        return False
    tail = _rstrip_blanks(text[:end])
    while tail and tail[-1] in _CLOSERS:
        tail = tail[:-1]
    return bool(tail) and tail[-1] in _TERMINATORS


def nearest_sentence_end(text: str, end: int, window: int = _NEAREST_SENTENCE_END_WINDOW) -> int:
    """Move a fuzzy `end` that is inside a sentence to the nearest sentence end (#1141 D3).

    Looks `window` characters either side; on a tie the later end wins. With none
    in range, `end` is returned unchanged.
    """
    if _is_sentence_end(text, end):
        return end
    for distance in range(1, window + 1):
        for candidate in (end + distance, end - distance):
            if 0 < candidate <= len(text) and _is_sentence_end(text, candidate):
                return candidate
    return end
