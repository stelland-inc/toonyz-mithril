"""Gate 1 scene alignment helpers — pure stdlib, no ML dependencies."""
from __future__ import annotations

import re

from eval.gates.gate1.schema import ModelScene

_PUNCT_RE = re.compile(r"[^\w\s]")


def _tokenize(text: str) -> set[str]:
    cleaned = _PUNCT_RE.sub(" ", text.lower())
    return {t for t in cleaned.split() if t}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 0.0
    union = a | b
    return len(a & b) / len(union)


def align_scene_to_source(
    scene_title: str, source_chunks: list[str]
) -> int | None:
    """Return the index of the source chunk most similar to *scene_title*.

    Uses token-level Jaccard similarity; returns None when no overlap exists.
    Short scene titles tend to produce low Jaccard scores against long chunks —
    comparing against the title rather than the full flattened text is
    intentional so that section-boundary tokens (names, locations) dominate.
    """
    title_tokens = _tokenize(scene_title)
    best_score = 0.0
    best_idx: int | None = None
    for i, chunk in enumerate(source_chunks):
        score = _jaccard(title_tokens, _tokenize(chunk))
        if score > best_score:
            best_score = score
            best_idx = i
    return best_idx if best_score > 0.0 else None


def align_scene_to_gold_beat(
    scene: ModelScene, gold_beats: list[str]
) -> int | None:
    """Return the index of the gold beat most similar to *scene.flattened_text*.

    Uses token-level Jaccard similarity; returns None when no overlap exists.
    """
    scene_tokens = _tokenize(scene.flattened_text)
    best_score = 0.0
    best_idx: int | None = None
    for i, beat in enumerate(gold_beats):
        score = _jaccard(scene_tokens, _tokenize(beat))
        if score > best_score:
            best_score = score
            best_idx = i
    return best_idx if best_score > 0.0 else None


def compute_coverage(
    scenes: list[ModelScene], gold_beats: list[str]
) -> dict:
    """Return a coverage summary dict.

    Keys:
        total_gold_beats  — length of gold_beats
        covered           — gold beat indices hit by at least one scene
        omitted           — total_gold_beats - covered
        coverage_ratio    — covered / total_gold_beats  (0.0 when list is empty)
        alignment_map     — per-scene aligned gold beat index (None if no match)
    """
    alignment_map: list[int | None] = [
        align_scene_to_gold_beat(s, gold_beats) for s in scenes
    ]
    covered_indices = {idx for idx in alignment_map if idx is not None}
    total = len(gold_beats)
    covered = len(covered_indices)
    return {
        "total_gold_beats": total,
        "covered": covered,
        "omitted": total - covered,
        "coverage_ratio": covered / total if total > 0 else 0.0,
        "alignment_map": alignment_map,
    }
