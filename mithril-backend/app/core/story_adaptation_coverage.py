"""Source-coverage check over Story Adaptation scenes (issue #907, epic #906).

Pure functions/dataclasses, no I/O, no LLM calls, no credits. Every adapted scene
quotes 2-3 verbatim source sentences in `sourceExcerpt`; locating those quotes in
the source shows which stretches of the source have a scene and which have none.

Rules that keep this from raising false alarms:
- Positions are ordered by *source offset*, never scene order (the opening hook is
  moved to the front on purpose).
- A scene whose excerpt cannot be located is **unlocated**: it covers nothing and is
  not evidence of a drop. Too many unlocated scenes make the status `unverified`,
  which always wins over `partial`.
- Only stretches with no scene at all are reported. `compress`/`omit` scenes still
  count as coverage.
- Each matched sentence is its own span. An excerpt that stitches sentences from far
  apart covers those two points, never the stretch between them.
- A quote that occurs more than once in the source is ambiguous and is not placed —
  guessing the first occurrence would invent a gap after it.

Both texts are NFKC-normalized first (decomposed Hangul from macOS pastes, full-width
digits), so `startChar`/`endChar`/`preview` refer to the NFKC form of the source.

Strictly observability-only: the caller wraps `evaluate_source_coverage` in a
try/except and treats any failure as "no report".
"""

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Literal

CoverageStatus = Literal["full", "partial", "unverified"]

# Calibrated in #908 over 33 verified animation adaptations (old: head/tail 0.15, internal 0.25
# flagged 94% as partial).
# - Internal gaps are structural, not drops: a 30-90s budget leaves 3-6 scenes over a long
#   source, so 55-69% stretches between scenes are normal. 1.0 = never flagged.
# - Head and tail gaps are real drops, so both keep 0.15. The #906 report (episodes 9-10
#   dropped) is a ~20% tail. A head gap's preview starts with the title line ("FILE: x.epub",
#   "Chapter 3"), but the header is <1% of the source: in the 54%-head job the first half of
#   the chapter had no scene. Do not loosen the head limit for "front matter".
HEAD_MAX_RATIO = 0.15
TAIL_MAX_RATIO = 0.15
INTERNAL_GAP_MAX_RATIO = 1.0
# `unverified` when fewer than this many scenes (absolute / share of all scenes) are located.
MIN_LOCATED_SCENES = 2
MIN_LOCATED_SHARE = 0.5

# Sentence fallback: shorter fragments match common phrases anywhere in the source.
MIN_SENTENCE_CHARS = 15
# Fuzzy fallback: window similarity needed, and excerpts shorter than this are not fuzzed.
FUZZY_MIN_RATIO = 0.75
FUZZY_MIN_EXCERPT_CHARS = 20
# A distant second window is only a rival (ambiguous) when it scores within this of the best.
FUZZY_AMBIGUITY_MARGIN = 0.05

GAP_PREVIEW_CHARS = 80

_SENTENCE_SPLIT_RE = re.compile(r"[.!?。！？…\n\r]+")
_WHITESPACE_RE = re.compile(r"\s+")


@dataclass
class CoverageGap:
    start_ratio: float
    end_ratio: float
    start_char: int
    end_char: int
    preview: str

    def to_dict(self) -> dict:
        return {
            "startRatio": self.start_ratio,
            "endRatio": self.end_ratio,
            "startChar": self.start_char,
            "endChar": self.end_char,
            "preview": self.preview,
        }


@dataclass
class CoverageReport:
    status: CoverageStatus
    covered_ratio: float
    gaps: list[CoverageGap] = field(default_factory=list)
    unlocated_scene_count: int = 0
    located_scene_count: int = 0

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "coveredRatio": self.covered_ratio,
            "gaps": [g.to_dict() for g in self.gaps],
            "unlocatedSceneCount": self.unlocated_scene_count,
            "locatedSceneCount": self.located_scene_count,
        }


def _normalize(text: str) -> tuple[str, list[int]]:
    """Keep only letters/digits (case-folded) so whitespace, quote marks and punctuation
    differences vanish. Returns the normalized string and, per normalized char, its
    index in the original text — used to map matches back to original offsets."""
    chars: list[str] = []
    index: list[int] = []
    for i, ch in enumerate(text):
        if not ch.isalnum():
            continue
        for lowered in ch.lower():
            chars.append(lowered)
            index.append(i)
    return "".join(chars), index


def _norm_only(text: str) -> str:
    return _normalize(text)[0]


def _span(index: list[int], n_start: int, n_end: int) -> tuple[int, int]:
    """Normalized [n_start, n_end) to original [start, end)."""
    return index[n_start], index[n_end - 1] + 1


class _AmbiguousMatchError(Exception):
    """The quote occurs more than once in the source, so it cannot be placed."""


def _locate_exact(norm_src: str, norm_ex: str) -> tuple[int, int] | None:
    """Normalized span of the single occurrence; None when absent. Raises _AmbiguousMatchError
    when it occurs more than once."""
    pos = norm_src.find(norm_ex)
    if pos < 0:
        return None
    if norm_src.find(norm_ex, pos + 1) >= 0:
        raise _AmbiguousMatchError
    return pos, pos + len(norm_ex)


def _locate_sentences(norm_src: str, excerpt: str) -> list[tuple[int, int]]:
    """One span per sentence of the excerpt that occurs exactly once. Sentences are kept
    apart so a quote stitched from distant passages does not cover the text between.
    Raises _AmbiguousMatchError when sentences matched but every one of them was repeated."""
    hits: list[tuple[int, int]] = []
    saw_ambiguous = False
    for sentence in _SENTENCE_SPLIT_RE.split(excerpt):
        norm = _norm_only(sentence)
        if len(norm) < MIN_SENTENCE_CHARS:
            continue
        try:
            hit = _locate_exact(norm_src, norm)
        except _AmbiguousMatchError:
            saw_ambiguous = True
            continue
        if hit:
            hits.append(hit)
    if not hits and saw_ambiguous:
        raise _AmbiguousMatchError
    return hits


def _locate_fuzzy(norm_src: str, norm_ex: str) -> tuple[int, int] | None:
    """Best-matching window; raises _AmbiguousMatchError when a window at least one excerpt-length
    away scores nearly as well (the text repeats)."""
    n = len(norm_ex)
    if n < FUZZY_MIN_EXCERPT_CHARS or len(norm_src) < n:
        return None
    stride = max(n // 4, 1)
    matcher = difflib.SequenceMatcher(autojunk=False)
    matcher.set_seq2(norm_ex)
    last = len(norm_src) - n
    positions = list(range(0, last + 1, stride))
    if positions[-1] != last:
        positions.append(last)
    qualifying: list[tuple[float, int]] = []
    for pos in positions:
        matcher.set_seq1(norm_src[pos : pos + n])
        if matcher.real_quick_ratio() < FUZZY_MIN_RATIO or matcher.quick_ratio() < FUZZY_MIN_RATIO:
            continue
        ratio = matcher.ratio()
        if ratio >= FUZZY_MIN_RATIO:
            qualifying.append((ratio, pos))
    if not qualifying:
        return None
    best_ratio, best_pos = max(qualifying, key=lambda q: (q[0], -q[1]))
    if any(
        abs(pos - best_pos) >= n and ratio >= best_ratio - FUZZY_AMBIGUITY_MARGIN
        for ratio, pos in qualifying
    ):
        raise _AmbiguousMatchError
    return best_pos, best_pos + n


def _locate_excerpt(norm_src: str, src_index: list[int], excerpt: str) -> list[tuple[int, int]]:
    """Original-text spans the excerpt falls in; empty when it cannot be located or
    is ambiguous. An ambiguous match never falls through to a looser step — the
    looser step would just pick one of the repeats."""
    norm_ex = _norm_only(excerpt)
    if not norm_ex:
        return []
    try:
        exact = _locate_exact(norm_src, norm_ex)
        if exact:
            hits = [exact]
        else:
            hits = _locate_sentences(norm_src, excerpt)
            if not hits:
                fuzzy = _locate_fuzzy(norm_src, norm_ex)
                hits = [fuzzy] if fuzzy else []
    except _AmbiguousMatchError:
        return []
    return [_span(src_index, *hit) for hit in hits]


def _scene_excerpt(scene: dict) -> str:
    value = scene.get("sourceExcerpt")
    if value is None:
        value = scene.get("source_excerpt")
    return value if isinstance(value, str) else ""


def _preview(source_text: str, start: int, end: int) -> str:
    return _WHITESPACE_RE.sub(" ", source_text[start:end]).strip()[:GAP_PREVIEW_CHARS]


def _make_gap(source_text: str, start: int, end: int) -> CoverageGap:
    total = len(source_text)
    # A gap begins at the first real character: skip the punctuation/whitespace left over
    # from the sentence the previous scene ended in.
    while start < end and not source_text[start].isalnum():
        start += 1
    return CoverageGap(
        start_ratio=start / total,
        end_ratio=end / total,
        start_char=start,
        end_char=end,
        preview=_preview(source_text, start, end),
    )


def evaluate_source_coverage(source_text: str, scenes: list[dict]) -> CoverageReport:
    """Report which stretches of `source_text` no scene's `sourceExcerpt` falls in.

    Accepts scene dicts with either `sourceExcerpt` (persisted) or `source_excerpt`
    (raw LLM output). Never raises on empty or malformed input."""
    source_text = unicodedata.normalize("NFKC", source_text or "")
    scenes = [s for s in (scenes or []) if isinstance(s, dict)]
    total_scenes = len(scenes)

    if not source_text.strip() or not total_scenes:
        return CoverageReport(
            status="unverified",
            covered_ratio=0.0,
            unlocated_scene_count=total_scenes,
        )

    norm_src, src_index = _normalize(source_text)
    spans: list[tuple[int, int]] = []
    located = 0
    for scene in scenes:
        excerpt = unicodedata.normalize("NFKC", _scene_excerpt(scene))
        scene_spans = _locate_excerpt(norm_src, src_index, excerpt) if excerpt and norm_src else []
        if scene_spans:
            spans.extend(scene_spans)
            located += 1

    unlocated = total_scenes - located
    if not located:
        return CoverageReport(
            status="unverified",
            covered_ratio=0.0,
            unlocated_scene_count=unlocated,
            located_scene_count=0,
        )

    total = len(source_text)
    spans.sort()
    gaps: list[CoverageGap] = []

    if spans[0][0] / total > HEAD_MAX_RATIO:
        gaps.append(_make_gap(source_text, 0, spans[0][0]))

    reach = spans[0][1]
    for start, end in spans[1:]:
        if start > reach and (start - reach) / total > INTERNAL_GAP_MAX_RATIO:
            gaps.append(_make_gap(source_text, reach, start))
        reach = max(reach, end)

    if (total - reach) / total > TAIL_MAX_RATIO:
        gaps.append(_make_gap(source_text, reach, total))

    covered = max(0.0, 1.0 - sum(g.end_ratio - g.start_ratio for g in gaps))

    if located < MIN_LOCATED_SCENES or located / total_scenes < MIN_LOCATED_SHARE:
        # Too little was placed to trust any gap: report no gaps and no ratio, so a
        # consumer cannot show an unverified gap as if it were a real drop.
        return CoverageReport(
            status="unverified",
            covered_ratio=0.0,
            unlocated_scene_count=unlocated,
            located_scene_count=located,
        )
    status: CoverageStatus = "partial" if gaps else "full"

    return CoverageReport(
        status=status,
        covered_ratio=covered,
        gaps=gaps,
        unlocated_scene_count=unlocated,
        located_scene_count=located,
    )


def build_gap_feedback(report: CoverageReport) -> str:
    """Korean feedback block appended to the prompt on the coverage retry (#909), naming
    each uncovered stretch by position and opening text. Empty when there is nothing to
    ask for — only a `partial` report with gaps produces feedback."""
    if report.status != "partial" or not report.gaps:
        return ""
    lines = [
        "\n\n[재각색 피드백]",
        "직전 결과에는 원작의 아래 구간을 다루는 씬이 하나도 없었습니다. "
        "원작을 처음부터 끝까지 각색해야 합니다.\n",
    ]
    for i, gap in enumerate(report.gaps, start=1):
        lines.append(
            f"{i}. 원작의 {gap.start_ratio * 100:.0f}%~{gap.end_ratio * 100:.0f}% 구간 "
            f'(시작: "{gap.preview}")'
        )
    lines.append(
        "\n위 구간마다 씬을 최소 하나 이상 포함하세요. 모든 문장을 각색할 필요는 없으며 "
        "merge·compress·omit으로 압축해도 됩니다. 다만 구간 전체를 통째로 빼지는 마세요. "
        "원작에 없는 사건을 새로 만들어내지 말고, 각 씬의 sourceExcerpt는 원문 그대로 인용하세요."
    )
    return "\n".join(lines)
