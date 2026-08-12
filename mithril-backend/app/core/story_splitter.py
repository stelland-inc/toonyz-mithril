"""Story-splitter Stage 2: deterministic split-point selection.

Pure logic, no LLM, no I/O. Given the cliffhanger candidates extracted in
Stage 1 (each tagged with an event_id, an intensity score, and a re-derived
character offset), choose the N-1 split points that partition the story's
narrative events as evenly as possible.

Selection priority (exact order):
  1. Minimize variance of event-count per part (event balance).
  2. Tiebreak: maximize the summed intensity of the chosen boundary sentences.
  3. Hard guardrail (filter, not objective): every part's character length must
     stay within [avg * 0.5, avg * 1.5].
  4. If no combination satisfies the guardrail, pick the one with the fewest
     violating parts and set guardrail_violation = True.

The search space (N-1 boundaries over a few dozen candidate events) is tiny, so
a dynamic program over event index is exact and runs in milliseconds.
"""

from __future__ import annotations

from dataclasses import dataclass

# Guardrail band on per-part character length, relative to the average part
# length. Tighter than the legacy [0.4, 1.8] size-target band.
_GUARDRAIL_MIN_RATIO = 0.5
_GUARDRAIL_MAX_RATIO = 1.5


@dataclass
class Candidate:
    """A cliffhanger candidate with its re-derived source offset.

    char_end is the character index in the full source text where `sentence`
    ends (derived in code via find_split_point — never trusted from the model).
    """

    sentence: str
    intensity_score: int
    event_id: int
    char_end: int


@dataclass
class SelectionResult:
    boundaries: list[Candidate]        # exactly num_parts - 1, sorted by position
    part_event_counts: list[int]       # events per part; length == num_parts
    guardrail_violation: bool


class SplitSelectionError(ValueError):
    """Raised when the candidate set cannot support the requested split."""


def select_split_points(
    candidates: list[Candidate],
    total_event_count: int,
    num_parts: int,
    total_chars: int,
) -> SelectionResult:
    """Select num_parts-1 boundaries. See module docstring for priority order."""
    if num_parts < 1:
        raise SplitSelectionError(f"num_parts must be >= 1, got {num_parts}")
    if num_parts == 1:
        return SelectionResult(boundaries=[], part_event_counts=[total_event_count],
                               guardrail_violation=False)
    if total_event_count < num_parts:
        raise SplitSelectionError(
            f"Not enough narrative events ({total_event_count}) to fill "
            f"{num_parts} parts with at least one event each."
        )

    need = num_parts - 1

    # Best candidate per event (highest intensity; earliest offset breaks ties).
    # A cut "after event e" is realized by this event's boundary sentence.
    best_by_event: dict[int, Candidate] = {}
    for c in candidates:
        if not (0 <= c.event_id < total_event_count):
            continue
        if c.char_end <= 0 or c.char_end >= total_chars:
            continue  # unlocatable / degenerate offset — cannot slice here
        cur = best_by_event.get(c.event_id)
        if (
            cur is None
            or c.intensity_score > cur.intensity_score
            or (c.intensity_score == cur.intensity_score and c.char_end < cur.char_end)
        ):
            best_by_event[c.event_id] = c

    # Eligible cut events: have a candidate AND leave >=1 event for the last part
    # (event index must be <= total_event_count - 2).
    eligible = sorted(e for e in best_by_event if e <= total_event_count - 2)
    if len(eligible) < need:
        raise SplitSelectionError(
            f"Only {len(eligible)} usable cut points for {need} required "
            f"boundaries — Stage 1 produced too few / poorly distributed candidates."
        )

    # Try with the guardrail as a hard filter; if infeasible, retry counting
    # violations and flag the result.
    chosen = _solve(eligible, best_by_event, total_event_count, num_parts,
                    total_chars, apply_guardrail=True)
    guardrail_violation = False
    if chosen is None:
        chosen = _solve(eligible, best_by_event, total_event_count, num_parts,
                        total_chars, apply_guardrail=False)
        guardrail_violation = True
    if chosen is None:  # defensive — the unfiltered DP always yields a path
        raise SplitSelectionError("No valid split-point combination found.")

    boundaries = [best_by_event[e] for e in chosen]
    part_event_counts = _event_counts(chosen, total_event_count)
    return SelectionResult(
        boundaries=boundaries,
        part_event_counts=part_event_counts,
        guardrail_violation=guardrail_violation,
    )


def _event_counts(cut_events: list[int], total_event_count: int) -> list[int]:
    """Events per part given the cut event indices (cut 'after' each event)."""
    counts: list[int] = []
    prev = -1
    for e in cut_events:
        counts.append(e - prev)
        prev = e
    counts.append((total_event_count - 1) - prev)
    return counts


def _solve(
    eligible: list[int],
    best_by_event: dict[int, Candidate],
    total_event_count: int,
    num_parts: int,
    total_chars: int,
    apply_guardrail: bool,
) -> list[int] | None:
    """DP over eligible cut events. Returns chosen event ids, or None if the
    guardrail filter makes every path infeasible.

    Cost per completed part is a lexicographic tuple:
        (guardrail_violations, squared_event_deviation, -intensity)
    accumulated additively across parts and compared lexicographically.
    """
    need = num_parts - 1
    target_events = total_event_count / num_parts
    avg_char = total_chars / num_parts
    lo = avg_char * _GUARDRAIL_MIN_RATIO
    hi = avg_char * _GUARDRAIL_MAX_RATIO

    # Nodes: index 0 = start sentinel (before event 0, char 0);
    # indices 1..n = eligible events; virtual end handled in the final hop.
    events = [-1] + eligible
    chars = [0] + [best_by_event[e].char_end for e in eligible]
    intens = [0] + [best_by_event[e].intensity_score for e in eligible]
    n = len(eligible)  # eligible occupy node indices 1..n

    def seg(a: int, b_event: int, b_char: int) -> tuple[int, float] | None:
        """Cost of the part spanning (node a) -> boundary at (b_event, b_char).
        Returns (violations, sq_dev) or None if guardrail-filtered out.
        """
        ev_count = b_event - events[a]
        char_len = b_char - chars[a]
        violated = char_len < lo or char_len > hi
        if apply_guardrail and violated:
            return None
        sq_dev = (ev_count - target_events) ** 2
        return (1 if violated else 0, sq_dev)

    NEG_INF_TUPLE = None  # sentinel for "unreachable"

    # dp[k][i] = best (violations, sq_dev, -intensity) reaching node i (1..n)
    # as the k-th boundary; parent[k][i] = previous node index.
    dp: list[list[tuple[int, float, int] | None]] = [
        [None] * (n + 1) for _ in range(need + 1)
    ]
    parent: list[list[int]] = [[-1] * (n + 1) for _ in range(need + 1)]

    # k = 1: hop from start sentinel (node 0) to each eligible node.
    for i in range(1, n + 1):
        s = seg(0, events[i], chars[i])
        if s is None:
            continue
        dp[1][i] = (s[0], s[1], -intens[i])
        parent[1][i] = 0

    for k in range(2, need + 1):
        for i in range(1, n + 1):
            best: tuple[int, float, int] | None = None
            best_j = -1
            for j in range(1, i):
                prev = dp[k - 1][j]
                if prev is None:
                    continue
                s = seg(j, events[i], chars[i])
                if s is None:
                    continue
                cand = (prev[0] + s[0], prev[1] + s[1], prev[2] - intens[i])
                if best is None or cand < best:
                    best = cand
                    best_j = j
            dp[k][i] = best
            parent[k][i] = best_j

    # Final hop: from the need-th boundary to the virtual end (last event,
    # total_chars). This closes the last part.
    best_total: tuple[int, float, int] | None = None
    best_last = -1
    for i in range(1, n + 1):
        prev = dp[need][i]
        if prev is None:
            continue
        s = seg(i, total_event_count - 1, total_chars)
        if s is None:
            continue
        total = (prev[0] + s[0], prev[1] + s[1], prev[2])
        if best_total is None or total < best_total:
            best_total = total
            best_last = i

    if best_last == -1:
        return None

    # Backtrack.
    chosen_nodes: list[int] = []
    node = best_last
    for k in range(need, 0, -1):
        chosen_nodes.append(node)
        node = parent[k][node]
    chosen_nodes.reverse()
    return [events[i] for i in chosen_nodes]


# --- Split metadata for Firestore (#763) -----------------------------------
#
# The split result itself lives in S3 (`split_result_s3_key`); the storySplits
# document only ever held `{guidelines, jobId, resultKey}`, so the record of
# *where each episode was cut and why* died with the job. That record is pure
# metadata — episode number, char count, cliffhanger sentence and its reason —
# and it is small enough to keep in Firestore next to the S3 pointer.
#
# It is written under `partsMetadata`, deliberately NOT `parts`: every existing
# reader treats a non-empty `parts` as the whole split and reads `part.text`
# off it (MithrilContext.tsx:686, getStorySplits, _load_story_split_parts,
# whose StorySplitterPart requires `text`). Text-less entries under that key
# would render empty episodes, not a degraded read.

# Firestore's hard limit is 1 MiB per document, counting field names, the other
# fields, and index overhead. Budget well under it: the metadata is the last
# thing written and must never be what pushes the document over.
MAX_SPLIT_METADATA_BYTES = 700_000

# Scalars carried verbatim from the part dicts the handler builds. `text` and
# anything else is dropped.
_METADATA_SCALAR_FIELDS = ("episodeNumber", "cliffhangerSentence", "charCount", "eventCount")


@dataclass(frozen=True)
class SplitMetadata:
    """Result of shrinking split parts down to their Firestore-safe metadata.

    `parts` is None when even the scalars do not fit, in which case nothing
    should be written and readers fall back to the S3 result key.
    """

    parts: list[dict] | None
    dropped_cliffhangers: bool
    size_bytes: int


def _metadata_size_bytes(parts: list[dict]) -> int:
    """Approximate the Firestore footprint of `parts`.

    JSON with the keys included is a close over-estimate of Firestore's own
    accounting (UTF-8 string bytes + 1, field name per map entry), which is the
    direction an eviction guard should err in.
    """
    import json

    return len(json.dumps(parts, ensure_ascii=False).encode("utf-8"))


def _strip_parts(parts: list[dict], *, with_cliffhangers: bool) -> list[dict]:
    stripped: list[dict] = []
    for part in parts:
        meta: dict = {
            field: part[field]
            for field in _METADATA_SCALAR_FIELDS
            if part.get(field) is not None
        }
        if with_cliffhangers:
            meta["cliffhangers"] = part.get("cliffhangers") or []
        stripped.append(meta)
    return stripped


def build_split_metadata(
    parts: list[dict],
    max_bytes: int = MAX_SPLIT_METADATA_BYTES,
) -> SplitMetadata:
    """Reduce split parts to the metadata worth persisting, under a size cap.

    Degrades in one step before giving up: `cliffhangers` is the only unbounded
    field (an LLM-sized list of LLM-written `reason` strings, neither capped by
    the schema), so dropping it keeps the episode boundaries — the numbers a
    later reader cannot recompute — even for a split that would not otherwise
    fit.
    """
    if not parts:
        return SplitMetadata(parts=[], dropped_cliffhangers=False, size_bytes=0)

    full = _strip_parts(parts, with_cliffhangers=True)
    size = _metadata_size_bytes(full)
    if size <= max_bytes:
        return SplitMetadata(parts=full, dropped_cliffhangers=False, size_bytes=size)

    scalars_only = _strip_parts(parts, with_cliffhangers=False)
    size = _metadata_size_bytes(scalars_only)
    if size <= max_bytes:
        return SplitMetadata(parts=scalars_only, dropped_cliffhangers=True, size_bytes=size)

    return SplitMetadata(parts=None, dropped_cliffhangers=True, size_bytes=size)
