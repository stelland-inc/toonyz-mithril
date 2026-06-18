"""Gate 0 coverage / omission check (issue #310).

Measures *recall* of source beats in the adaptation — the complementary check to
faithfulness (#309). AlignScore/SummaC catch hallucination (adaptation asserts
things the source doesn't). This catches omission (adaptation dropped important
story beats).

Method chosen: sentence-level NLI recall via SummaC (same library as #309,
no extra deps or API keys required).

  For each source sentence s_i:
    nli_score(s_i) = SummaCConv.score(documents=[adapted_text], claims=[s_i])
  coverage_score = mean(nli_scores)
  omitted_beats  = sentences where nli_score < threshold

Rationale over alternatives:
  - QA-based (Gemini): more semantic but requires API key and adds latency.
    Viable future upgrade — same output contract, just swap the scorer.
  - String/token overlap (ROUGE-R): doesn't handle paraphrase, too noisy.
  - Reverse BERTScore recall: no entailment signal, conflates topic with coverage.

Important nuance (from issue): good adaptation intentionally compresses/reorders.
Low coverage is NOT a failure — it surfaces beats for human judgement. Pair with
faithfulness: low coverage + high faithfulness = deliberate compression (often fine);
low coverage + low faithfulness = problematic free-form rewrite.

Default threshold: 0.50 (provisional — recalibrate on real data).
"""
from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eval.gates.gate0.schema import EpisodeLabel

logger = logging.getLogger(__name__)

DEFAULT_COVERAGE_THRESHOLD = 0.50


# ---------------------------------------------------------------------------
# Sentence splitter (no nltk dependency)
# ---------------------------------------------------------------------------

_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"‘“’”])")


def _split_sentences(text: str) -> list[str]:
    """Split English text into sentences using punctuation heuristics."""
    sentences = _SENT_SPLIT_RE.split(text.strip())
    return [s.strip() for s in sentences if s.strip()]


# ---------------------------------------------------------------------------
# SummaC wrapper (same as faithfulness.py, reversed direction)
# ---------------------------------------------------------------------------


class SummaCCoverageRunner:
    """SummaCConv run in reverse: source sentences as claims, adaptation as document."""

    def __init__(self, device: str = "cpu") -> None:
        try:
            from summac.model_summac import SummaCConv  # type: ignore[import-untyped]
        except ImportError as e:
            raise ImportError(
                "SummaC is not installed. Run: pip install summac"
            ) from e
        self._model = SummaCConv(
            models=["vitc"],
            bins="percentile",
            granularity="sentence",
            nli_labels="e",
            device=device,
            agg="mean",
        )

    def score_sentences(
        self, adaptation: str, source_sentences: list[str]
    ) -> list[float]:
        """Return one NLI entailment score per source sentence against the adaptation."""
        if not source_sentences:
            return []
        documents = [adaptation] * len(source_sentences)
        result: dict[str, Any] = self._model.score(documents, source_sentences)
        return result["scores"]  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Core evaluation logic
# ---------------------------------------------------------------------------


def _score_scene_coverage(
    scene_id: str,
    scene_order: int,
    source_text_en: str,
    adapted_text: str,
    runner: SummaCCoverageRunner,
    threshold: float,
) -> dict[str, Any]:
    sentences = _split_sentences(source_text_en)
    if not sentences:
        return {
            "scene_id": scene_id,
            "scene_order": scene_order,
            "coverage_score": None,
            "n_source_sentences": 0,
            "omitted_beats": [],
            "warning": "source_text_en produced no sentences after splitting",
        }

    scores = runner.score_sentences(adapted_text, sentences)
    float_scores = [float(s) for s in scores]

    omitted = [
        {"sentence": sent, "nli_score": score}
        for sent, score in zip(sentences, float_scores)
        if score < threshold
    ]

    coverage_score = sum(float_scores) / len(float_scores)

    return {
        "scene_id": scene_id,
        "scene_order": scene_order,
        "coverage_score": coverage_score,
        "n_source_sentences": len(sentences),
        "n_omitted": len(omitted),
        "omitted_beats": omitted,
    }


def _score_episode_coverage(
    episode: EpisodeLabel,
    runner: SummaCCoverageRunner,
    threshold: float,
) -> dict[str, Any]:
    scoreable = [
        s for s in episode.scenes if s.source_text_en and s.adapted_text
    ]

    if not scoreable:
        return {
            "episode_id": episode.episode_id,
            "title": episode.title,
            "n_scenes": len(episode.scenes),
            "n_scored": 0,
            "coverage_mean": None,
            "scenes": [],
            "warning": "no scenes with both source_text_en and adapted_text",
        }

    scene_results: list[dict[str, Any]] = []
    coverage_scores: list[float] = []

    for scene in scoreable:
        result = _score_scene_coverage(
            scene_id=scene.scene_id,
            scene_order=scene.scene_order,
            source_text_en=scene.source_text_en,  # type: ignore[arg-type]
            adapted_text=scene.adapted_text,  # type: ignore[arg-type]
            runner=runner,
            threshold=threshold,
        )
        scene_results.append(result)
        if result.get("coverage_score") is not None:
            coverage_scores.append(result["coverage_score"])

    coverage_mean = (
        sum(coverage_scores) / len(coverage_scores) if coverage_scores else None
    )

    return {
        "episode_id": episode.episode_id,
        "title": episode.title,
        "n_scenes": len(episode.scenes),
        "n_scored": len(scoreable),
        "coverage_mean": coverage_mean,
        "scenes": scene_results,
    }


# ---------------------------------------------------------------------------
# Dataset runner
# ---------------------------------------------------------------------------


def run_coverage(
    dataset_dir: str | Path,
    results_dir: str | Path,
    *,
    device: str = "cpu",
    threshold: float = DEFAULT_COVERAGE_THRESHOLD,
) -> None:
    dataset_dir = Path(dataset_dir)
    results_dir = Path(results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)

    files = sorted(dataset_dir.glob("*.json"))
    if not files:
        print(f"[eval][coverage] No episode JSON files found in {dataset_dir.resolve()}")
        sys.exit(0)

    try:
        runner = SummaCCoverageRunner(device=device)
        print("[eval][coverage] SummaC loaded.")
    except ImportError as e:
        print(f"[eval][coverage] ERROR: {e}")
        sys.exit(1)

    episode_results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    all_omissions: list[dict[str, Any]] = []

    for fpath in files:
        try:
            raw = json.loads(fpath.read_text(encoding="utf-8"))
            episode = EpisodeLabel.model_validate(raw)
        except Exception as exc:
            errors.append({"file": fpath.name, "error": str(exc)})
            continue

        logger.info("Coverage-scoring %s ...", episode.episode_id)
        result = _score_episode_coverage(episode, runner, threshold)
        episode_results.append(result)

        for scene in result["scenes"]:
            for beat in scene.get("omitted_beats", []):
                all_omissions.append(
                    {
                        "episode_id": result["episode_id"],
                        "scene_id": scene["scene_id"],
                        "scene_order": scene["scene_order"],
                        "nli_score": beat["nli_score"],
                        "sentence": beat["sentence"],
                    }
                )

    ts = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S")
    report: dict[str, Any] = {
        "run_at": datetime.now(tz=timezone.utc).isoformat(),
        "dataset_dir": str(dataset_dir.resolve()),
        "method": "sentence-level NLI recall via SummaCConv (reverse direction)",
        "threshold": threshold,
        "threshold_note": (
            "Provisional — recalibrate on real data. "
            "Low coverage is NOT automatically a failure: good adaptation intentionally compresses. "
            "Pair with faithfulness report to distinguish deliberate compression from problematic rewrites."
        ),
        "summary": {
            "total_episodes": len(files),
            "scored_episodes": len(episode_results),
            "total_omitted_beats": len(all_omissions),
            "parse_errors": len(errors),
        },
        "episodes": episode_results,
        "omitted_beats": all_omissions,
        "errors": errors,
    }

    out_path = results_dir / f"coverage-{ts}.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    scored = len(episode_results)
    print(
        f"[eval][coverage] Scored {scored}/{len(files)} episodes. "
        f"{len(all_omissions)} likely-omitted beat(s) below threshold={threshold}."
    )
    if all_omissions:
        print(f"[eval][coverage] Sample omitted beats ({min(5, len(all_omissions))} of {len(all_omissions)}):")
        for entry in all_omissions[:5]:
            snippet = entry["sentence"][:80] + ("..." if len(entry["sentence"]) > 80 else "")
            print(
                f"  {entry['episode_id']} / {entry['scene_id']}  "
                f"nli={entry['nli_score']:.3f}  \"{snippet}\""
            )
    if errors:
        print(f"[eval][coverage] {len(errors)} file(s) failed to parse:")
        for e in errors:
            print(f"  {e['file']}: {e['error']}")

    print(f"[eval][coverage] Report written to {out_path}")

    if errors:
        sys.exit(1)
