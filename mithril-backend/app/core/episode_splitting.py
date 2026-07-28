"""Gate 2 Step 2 — episode boundary resolution + deterministic auto-checks (#679).

Pure logic, no LLM, no I/O. Companion to `episode_slicing.py`, which owns the
technical reading-batch unit; this module owns the STORY unit: where an episode
ends, decided by the model, resolved and then verified in code.

Two design rules carried over from the story splitter (`core/story_splitter.py`):

1. **Never trust model character indices.** The issue's `episode[]` schema names
   `start_char_index` / `end_char_index`, but models cannot count characters.
   The model supplies only the verbatim `cliffhanger_sentence`; `resolve_episodes`
   re-derives both indices in code by locating that sentence in the source. As a
   consequence contiguity and numbering are correct *by construction* — the
   corresponding auto-checks below are therefore real regression detectors for
   a broken locator, not decoration.

2. **Warn-only, never gate.** `build_episode_split_qa_report` mirrors
   `id_converter_qa.build_id_converter_qa_report`: it returns a plain dict for
   `qa_report` and the caller wraps it in try/except. No check here fails a job.

Check severity follows the issue: cliffhanger-verbatim, numbering and
no-gap/overlap are critical (`fail`); the episode char-count range is medium and
emits `warn` on a small deviation, `fail` only when an episode lands far outside
the planner-supplied range.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Literal

from app.core.episode_slicing import ReadingBatch, ends_at_sentence_boundary

QAStatus = Literal["pass", "warn", "fail", "not_applicable"]

# A char_count outside [min, max] by more than this share of the bound is a hard
# violation rather than a small deviation. 0.5 => an episode may be up to 50%
# under the floor / over the ceiling before it escalates from warn to fail.
_RANGE_HARD_MARGIN = 0.5

# Locator signature: (sentence, haystack) -> end offset within haystack, or -1.
# The handler injects `story_splitter_generation.find_split_point`; keeping it a
# parameter is what keeps this module free of the handler layer.
LocateFn = Callable[[str, str], int]


@dataclass
class QARubricItem:
    """A single QA rubric evaluation result."""

    item: str
    label: str
    status: QAStatus
    metrics: dict = field(default_factory=dict)
    detail: str = ""


@dataclass
class Episode:
    """One episode of the serialized web novel.

    `start_char_index` / `end_char_index` index the FULL source manuscript and
    are derived in code (see module docstring). `end_char_index` is exclusive
    and lands immediately after `cliffhanger_sentence`.
    """

    episode_number: int
    start_char_index: int
    end_char_index: int
    char_count: int
    cliffhanger_sentence: str
    reason: str = ""

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclass
class EpisodeResolution:
    episodes: list[Episode] = field(default_factory=list)
    unresolved: list[dict] = field(default_factory=list)
    cursor: int = 0  # first char not yet consumed by an episode


@dataclass
class EpisodeSplitQAReport:
    job_id: str
    generated_at: str
    overall_pass: bool
    episode_count: int
    first_episode_number: int | None
    last_episode_number: int | None
    items: list[QARubricItem] = field(default_factory=list)


# ============================================================================
# Boundary resolution
# ============================================================================


def resolve_episodes(
    raw_episodes: list[dict],
    source_text: str,
    *,
    search_start: int,
    search_end: int,
    start_episode_number: int,
    locate: LocateFn,
) -> EpisodeResolution:
    """Turn the model's ordered cliffhanger list into contiguous `Episode` records.

    Each episode runs from the previous boundary to the end of its
    `cliffhanger_sentence`, located with a forward-only cursor so a sentence
    repeated verbatim in the source resolves to the correct occurrence and
    offsets stay monotonically increasing.

    `search_start` / `search_end` bound the current reading batch. An episode
    whose cliffhanger cannot be located inside that window is dropped and
    recorded in `unresolved` — dropping is safe because the following episode
    simply absorbs the text, keeping the sequence gap-free.

    Returns the resolved episodes plus `cursor`, the first character not yet
    consumed; the caller carries `source_text[cursor:]` into the next batch.
    """
    resolution = EpisodeResolution(cursor=search_start)
    cursor = search_start
    number = start_episode_number

    for raw_index, raw in enumerate(raw_episodes):
        sentence = str(raw.get("cliffhanger_sentence") or "").strip()
        if not sentence:
            resolution.unresolved.append({
                "raw_index": raw_index,
                "cliffhanger_sentence": "",
                "reason": "model returned an empty cliffhanger_sentence",
            })
            continue

        rel_end = locate(sentence, source_text[cursor:search_end])
        if rel_end == -1:
            resolution.unresolved.append({
                "raw_index": raw_index,
                "cliffhanger_sentence": sentence[:120],
                "reason": "cliffhanger sentence not found in the remaining batch text",
            })
            continue

        abs_end = cursor + rel_end
        if abs_end <= cursor:
            resolution.unresolved.append({
                "raw_index": raw_index,
                "cliffhanger_sentence": sentence[:120],
                "reason": "resolved boundary did not advance past the previous episode",
            })
            continue

        resolution.episodes.append(
            Episode(
                episode_number=number,
                start_char_index=cursor,
                end_char_index=abs_end,
                char_count=abs_end - cursor,
                cliffhanger_sentence=sentence,
                reason=str(raw.get("reason") or ""),
            )
        )
        cursor = abs_end
        number += 1

    resolution.cursor = cursor
    return resolution


def close_final_episode(
    episodes: list[Episode],
    source_text: str,
    *,
    cursor: int,
    start_episode_number: int,
) -> list[Episode]:
    """Absorb the manuscript tail so the episodes tile the source exactly.

    Called once, after the last reading batch. A short leftover (the model's
    last cliffhanger fell before EOF) is appended to the final episode; if there
    is no final episode yet — every cliffhanger was unresolvable — the whole
    remainder becomes one episode with an empty cliffhanger, which the verbatim
    check then reports.
    """
    total = len(source_text)
    if cursor >= total:
        return episodes
    if not source_text[cursor:].strip():
        # Trailing whitespace only: extend the last episode, no new episode.
        if episodes:
            episodes[-1].end_char_index = total
            episodes[-1].char_count = total - episodes[-1].start_char_index
        return episodes

    if episodes:
        last = episodes[-1]
        last.end_char_index = total
        last.char_count = total - last.start_char_index
        return episodes

    episodes.append(
        Episode(
            episode_number=start_episode_number,
            start_char_index=cursor,
            end_char_index=total,
            char_count=total - cursor,
            cliffhanger_sentence="",
            reason="no resolvable cliffhanger; whole manuscript kept as one episode",
        )
    )
    return episodes


# ============================================================================
# 1. Cliffhanger verbatim (critical)
# ============================================================================


def evaluate_cliffhanger_verbatim_qa(
    episodes: list[Episode],
    source_text: str,
    unresolved: list[dict] | None = None,
) -> QARubricItem:
    """Every `cliffhanger_sentence` must appear character-exact in the source.

    Boundaries are located with a fuzzy fallback (`find_split_point` tolerates
    quote/whitespace variants and minor rewrites), so this is a genuine check:
    it fails whenever the model paraphrased rather than quoted, even though the
    slice itself still landed somewhere sane.
    """
    violations: list[dict] = []

    for episode in episodes:
        sentence = episode.cliffhanger_sentence
        if not sentence:
            violations.append({
                "episode_number": episode.episode_number,
                "cliffhanger_sentence": "",
                "reason": "episode has no cliffhanger sentence",
            })
            continue
        end = episode.end_char_index
        actual = source_text[max(0, end - len(sentence)):end]
        if actual != sentence:
            violations.append({
                "episode_number": episode.episode_number,
                "cliffhanger_sentence": sentence[:160],
                "source_at_boundary": actual[:160],
                "reason": "cliffhanger is not a verbatim quote of the source at the boundary",
            })

    for entry in unresolved or []:
        violations.append({
            "episode_number": None,
            "cliffhanger_sentence": entry.get("cliffhanger_sentence", ""),
            "reason": entry.get("reason", "unresolved cliffhanger"),
        })

    status: QAStatus = "fail" if violations else "pass"
    return QARubricItem(
        item="episode_cliffhanger_verbatim",
        label="Cliffhanger sentence matches the source exactly",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=f"{len(violations)} non-verbatim / unresolved cliffhanger(s)",
    )


# ============================================================================
# 2. Episode numbering continuity (critical)
# ============================================================================


def evaluate_episode_numbering_qa(
    episodes: list[Episode],
    start_episode_number: int,
) -> QARubricItem:
    """Numbers must start at `start_episode_number` and increase by exactly 1.

    `start_episode_number` comes from the persisted series counter, so this also
    guards the serialization requirement: episode numbers continue across jobs
    and never restart at 1 for an ongoing series.
    """
    if not episodes:
        return QARubricItem(
            item="episode_numbering_continuity",
            label="Episode numbers continue in order with no gaps",
            status="not_applicable",
            metrics={"episode_count": 0},
            detail="no episodes produced",
        )

    violations: list[dict] = []
    expected = start_episode_number
    for episode in episodes:
        if episode.episode_number != expected:
            violations.append({
                "expected": expected,
                "actual": episode.episode_number,
            })
        expected = episode.episode_number + 1

    status: QAStatus = "fail" if violations else "pass"
    return QARubricItem(
        item="episode_numbering_continuity",
        label="Episode numbers continue in order with no gaps",
        status=status,
        metrics={
            "violations": violations,
            "violation_count": len(violations),
            "start_episode_number": start_episode_number,
            "first": episodes[0].episode_number,
            "last": episodes[-1].episode_number,
        },
        detail=(
            f"episodes {episodes[0].episode_number}-{episodes[-1].episode_number}, "
            f"{len(violations)} numbering break(s)"
        ),
    )


# ============================================================================
# 3. No gap / overlap between episodes (critical)
# ============================================================================


def evaluate_episode_contiguity_qa(
    episodes: list[Episode],
    total_chars: int,
) -> QARubricItem:
    """Episode N's end must equal episode N+1's start, covering the whole source."""
    if not episodes:
        return QARubricItem(
            item="episode_contiguity",
            label="No gap or overlap between consecutive episodes",
            status="not_applicable",
            metrics={"episode_count": 0},
            detail="no episodes produced",
        )

    violations: list[dict] = []
    if episodes[0].start_char_index != 0:
        violations.append({
            "kind": "leading_gap",
            "expected": 0,
            "actual": episodes[0].start_char_index,
        })

    for prev, nxt in zip(episodes, episodes[1:]):
        if prev.end_char_index != nxt.start_char_index:
            violations.append({
                "kind": "gap" if nxt.start_char_index > prev.end_char_index else "overlap",
                "episode_number": prev.episode_number,
                "prev_end": prev.end_char_index,
                "next_start": nxt.start_char_index,
            })

    if episodes[-1].end_char_index != total_chars:
        violations.append({
            "kind": "trailing_gap",
            "expected": total_chars,
            "actual": episodes[-1].end_char_index,
        })

    for episode in episodes:
        if episode.char_count != episode.end_char_index - episode.start_char_index:
            violations.append({
                "kind": "char_count_mismatch",
                "episode_number": episode.episode_number,
                "char_count": episode.char_count,
                "span": episode.end_char_index - episode.start_char_index,
            })

    status: QAStatus = "fail" if violations else "pass"
    return QARubricItem(
        item="episode_contiguity",
        label="No gap or overlap between consecutive episodes",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=f"{len(violations)} contiguity violation(s) over {len(episodes)} episode(s)",
    )


# ============================================================================
# 4. Episode char-count range (medium — warn on small deviation)
# ============================================================================


def evaluate_episode_char_range_qa(
    episodes: list[Episode],
    min_chars: int,
    max_chars: int,
) -> QARubricItem:
    """Each episode's `char_count` should sit inside the planner-supplied range.

    Medium severity: a small deviation is `warn`, a deviation beyond
    `_RANGE_HARD_MARGIN` of the bound is `fail`. The final episode is exempt from
    the floor — a manuscript rarely divides evenly and a short tail is expected.
    """
    if not episodes:
        return QARubricItem(
            item="episode_char_range",
            label="Episode length within the configured char-count range",
            status="not_applicable",
            metrics={"episode_count": 0},
            detail="no episodes produced",
        )
    if min_chars <= 0 or max_chars <= 0 or min_chars > max_chars:
        return QARubricItem(
            item="episode_char_range",
            label="Episode length within the configured char-count range",
            status="not_applicable",
            metrics={"min_chars": min_chars, "max_chars": max_chars},
            detail="episode char-count range not configured",
        )

    hard_low = min_chars * (1 - _RANGE_HARD_MARGIN)
    hard_high = max_chars * (1 + _RANGE_HARD_MARGIN)

    warnings: list[dict] = []
    violations: list[dict] = []
    last_index = len(episodes) - 1

    for index, episode in enumerate(episodes):
        count = episode.char_count
        if min_chars <= count <= max_chars:
            continue
        if count < min_chars and index == last_index:
            continue  # trailing remainder — expected, not a defect
        row = {
            "episode_number": episode.episode_number,
            "char_count": count,
            "min_chars": min_chars,
            "max_chars": max_chars,
        }
        if count < hard_low or count > hard_high:
            violations.append(row)
        else:
            warnings.append(row)

    if violations:
        status: QAStatus = "fail"
    elif warnings:
        status = "warn"
    else:
        status = "pass"

    counts = [e.char_count for e in episodes]
    return QARubricItem(
        item="episode_char_range",
        label="Episode length within the configured char-count range",
        status=status,
        metrics={
            "violations": violations,
            "violation_count": len(violations),
            "warnings": warnings,
            "warning_count": len(warnings),
            "min_chars": min_chars,
            "max_chars": max_chars,
            "observed_min": min(counts),
            "observed_max": max(counts),
            "char_counts": counts,
        },
        detail=(
            f"{len(violations)} episode(s) far outside [{min_chars}, {max_chars}], "
            f"{len(warnings)} slightly outside"
        ),
    )


# ============================================================================
# 5. Event-balance parity (deliberately not applicable)
# ============================================================================


def evaluate_episode_event_balance_qa(episodes: list[Episode]) -> QARubricItem:
    """Record that event balance is not evaluated on the episode path.

    The classic fixed-`num_parts` path reports `part_event_counts` /
    `guardrail_violation` from `core/story_splitter.select_split_points`, which
    balances narrative events across a *known* part count. Episode mode has no
    such target: the model decides where each episode ends from the story, and
    an unbalanced event count is the intended outcome rather than a defect.

    Computing the counts anyway would mean running the Stage 1 event
    segmentation pass on top of the episode-split pass — a second full-text LLM
    call per job for a metric with no pass criterion.

    Emitted as an explicit `not_applicable` item so the path-A rollup shows the
    rule as skipped rather than silently missing.
    """
    return QARubricItem(
        item="episode_event_balance",
        label="Narrative events balanced across episodes",
        status="not_applicable",
        metrics={"episode_count": len(episodes)},
        detail=(
            "episode boundaries are story-chosen, not event-balanced; "
            "part_event_counts applies to the fixed-num_parts path only"
        ),
    )


# ============================================================================
# 6. Reading-batch slicing checks (Step 1 auto-checks)
# ============================================================================


def evaluate_reading_batch_qa(
    batches: list[ReadingBatch],
    source_text: str,
    max_batch_chars: int,
) -> list[QARubricItem]:
    """Step 1 auto-checks: size cap, sentence-boundary cut, carried summary."""
    if not batches:
        return [
            QARubricItem(
                item="reading_batch_size",
                label="Reading batch within the max-chars cap",
                status="not_applicable",
                metrics={"batch_count": 0},
                detail="source was not batched",
            )
        ]

    oversized = [
        {"batch_index": b.index, "char_count": b.char_count, "max_chars": max_batch_chars}
        for b in batches
        if b.char_count > max_batch_chars
    ]
    size_item = QARubricItem(
        item="reading_batch_size",
        label="Reading batch within the max-chars cap",
        status="fail" if oversized else "pass",
        metrics={
            "violations": oversized,
            "violation_count": len(oversized),
            "batch_count": len(batches),
            "max_chars": max_batch_chars,
            "char_counts": [b.char_count for b in batches],
        },
        detail=f"{len(oversized)} of {len(batches)} batch(es) over {max_batch_chars} chars",
    )

    mid_sentence = [
        {"batch_index": b.index, "end_char": b.end_char, "cut_kind": b.cut_kind}
        for b in batches
        if not ends_at_sentence_boundary(source_text, b.end_char)
    ]
    boundary_item = QARubricItem(
        item="reading_batch_sentence_boundary",
        label="Reading batch cut at a sentence boundary",
        status="fail" if mid_sentence else "pass",
        metrics={
            "violations": mid_sentence,
            "violation_count": len(mid_sentence),
            "cut_kinds": [b.cut_kind for b in batches],
        },
        detail=f"{len(mid_sentence)} batch(es) cut mid-sentence",
    )

    if len(batches) < 2:
        summary_item = QARubricItem(
            item="reading_batch_summary_carry",
            label="Batches after the first carry a summary of the previous batch",
            status="not_applicable",
            metrics={"batch_count": len(batches)},
            detail="single batch — nothing to carry",
        )
    else:
        missing = [
            {"batch_index": b.index}
            for b in batches[1:]
            if not b.has_prev_summary or not (b.summary or "").strip()
        ]
        summary_item = QARubricItem(
            item="reading_batch_summary_carry",
            label="Batches after the first carry a summary of the previous batch",
            status="fail" if missing else "pass",
            metrics={
                "violations": missing,
                "violation_count": len(missing),
                "batch_count": len(batches),
            },
            detail=f"{len(missing)} of {len(batches) - 1} continuation batch(es) missing a summary",
        )

    return [size_item, boundary_item, summary_item]


# ============================================================================
# Top-level entry point
# ============================================================================


def build_episode_split_qa_report(
    job_id: str,
    episodes: list[Episode],
    source_text: str,
    *,
    batches: list[ReadingBatch],
    max_batch_chars: int,
    min_chars: int,
    max_chars: int,
    start_episode_number: int,
    unresolved: list[dict] | None = None,
) -> dict:
    """Run every Gate 2 auto-check and assemble the non-blocking QA report.

    `overall_pass` treats `warn` as passing — the char-range check is medium
    severity and must not drag a structurally sound split to a failing report.
    """
    items: list[QARubricItem] = [
        evaluate_cliffhanger_verbatim_qa(episodes, source_text, unresolved),
        evaluate_episode_numbering_qa(episodes, start_episode_number),
        evaluate_episode_contiguity_qa(episodes, len(source_text)),
        evaluate_episode_char_range_qa(episodes, min_chars, max_chars),
        evaluate_episode_event_balance_qa(episodes),
        *evaluate_reading_batch_qa(batches, source_text, max_batch_chars),
    ]

    overall_pass = all(item.status != "fail" for item in items)

    report = EpisodeSplitQAReport(
        job_id=job_id,
        generated_at=datetime.now(timezone.utc).isoformat(),
        overall_pass=overall_pass,
        episode_count=len(episodes),
        first_episode_number=episodes[0].episode_number if episodes else None,
        last_episode_number=episodes[-1].episode_number if episodes else None,
        items=items,
    )
    return dataclasses.asdict(report)
