"""Gate 0 faithfulness metrics: AlignScore + SummaC on EN source/adaptation pairs.

Both metrics run independently — if one library is not installed, the other
still produces scores. The combined report has one row per scene with both
columns; missing columns are null.

Language contract (from #308):
  - source  = scene.source_text_en  (machine-translated Korean source)
  - claim   = scene.adapted_text    (English adaptation produced by Mithril)

AlignScore measures factual alignment (hallucination detection).
SummaC (SummaCConv) measures NLI-based entailment (contradiction detection).
They catch different failure modes; both are needed.

Thresholds are PROVISIONAL and must be recalibrated on real data:
  - AlignScore >= 0.80  -> provisionally faithful
  - SummaC    >= 0.50  -> provisionally faithful
  (SummaC raw scores sit in a lower range than AlignScore)

Setup:
  AlignScore  — manual install; see README "AlignScore Setup" section.
  SummaC      — pip install ".[faithfulness]"
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eval.gates.gate0.schema import EpisodeLabel

logger = logging.getLogger(__name__)

# Provisional thresholds — recalibrate before trusting pass/fail counts.
DEFAULT_ALIGNSCORE_THRESHOLD = 0.80
DEFAULT_SUMMAC_THRESHOLD = 0.50


# ---------------------------------------------------------------------------
# Runner wrappers
# ---------------------------------------------------------------------------


class AlignScoreRunner:
    """Wraps AlignScore inference. Gracefully unavailable if not installed."""

    def __init__(self, ckpt_path: str, device: str = "cpu", batch_size: int = 8) -> None:
        try:
            from alignscore import AlignScore  # type: ignore[import-untyped]
        except ImportError as e:
            raise ImportError(
                "AlignScore is not installed. See README 'AlignScore Setup' section.\n"
                "git clone https://github.com/yuh-zha/AlignScore && pip install -e AlignScore/"
            ) from e
        self._scorer = AlignScore(
            model="roberta-large",
            batch_size=batch_size,
            device=device,
            ckpt_path=ckpt_path,
            evaluation_mode="nli_sp",
        )

    def score(self, sources: list[str], claims: list[str]) -> list[float]:
        return self._scorer.score(contexts=sources, claims=claims)  # type: ignore[no-any-return]


class SummaCRunner:
    """Wraps SummaCConv inference. Gracefully unavailable if not installed."""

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

    def score(self, sources: list[str], claims: list[str]) -> list[float]:
        result: dict[str, Any] = self._model.score(sources, claims)
        return result["scores"]  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Core evaluation logic
# ---------------------------------------------------------------------------


def _score_episode(
    episode: EpisodeLabel,
    align_runner: AlignScoreRunner | None,
    summac_runner: SummaCRunner | None,
    align_threshold: float,
    summac_threshold: float,
) -> dict[str, Any]:
    """Score all scoreable scenes in one episode. Returns episode result dict."""
    scoreable = [
        s for s in episode.scenes if s.source_text_en and s.adapted_text
    ]

    if not scoreable:
        return {
            "episode_id": episode.episode_id,
            "title": episode.title,
            "n_scenes": len(episode.scenes),
            "n_scored": 0,
            "alignscore_mean": None,
            "summac_mean": None,
            "scenes": [],
            "warning": "no scenes with both source_text_en and adapted_text",
        }

    sources = [s.source_text_en for s in scoreable]  # type: ignore[misc]
    claims = [s.adapted_text for s in scoreable]  # type: ignore[misc]

    align_scores: list[float | None] = [None] * len(scoreable)
    summac_scores: list[float | None] = [None] * len(scoreable)

    if align_runner is not None:
        try:
            raw = align_runner.score(sources, claims)
            align_scores = [float(v) for v in raw]
        except Exception as exc:
            logger.warning("AlignScore failed on %s: %s", episode.episode_id, exc)

    if summac_runner is not None:
        try:
            raw = summac_runner.score(sources, claims)
            summac_scores = [float(v) for v in raw]
        except Exception as exc:
            logger.warning("SummaC failed on %s: %s", episode.episode_id, exc)

    scene_results: list[dict[str, Any]] = []
    for scene, ascore, sscore in zip(scoreable, align_scores, summac_scores):
        flagged_align = ascore is not None and ascore < align_threshold
        flagged_summac = sscore is not None and sscore < summac_threshold
        scene_results.append(
            {
                "scene_id": scene.scene_id,
                "scene_order": scene.scene_order,
                "alignscore": ascore,
                "summac": sscore,
                "flagged": flagged_align or flagged_summac,
                "flag_reasons": [
                    *(["alignscore_below_threshold"] if flagged_align else []),
                    *(["summac_below_threshold"] if flagged_summac else []),
                ],
            }
        )

    valid_align = [v for v in align_scores if v is not None]
    valid_summac = [v for v in summac_scores if v is not None]

    return {
        "episode_id": episode.episode_id,
        "title": episode.title,
        "n_scenes": len(episode.scenes),
        "n_scored": len(scoreable),
        "alignscore_mean": sum(valid_align) / len(valid_align) if valid_align else None,
        "summac_mean": sum(valid_summac) / len(valid_summac) if valid_summac else None,
        "scenes": scene_results,
    }


# ---------------------------------------------------------------------------
# Dataset runner
# ---------------------------------------------------------------------------


def run_faithfulness(
    dataset_dir: str | Path,
    results_dir: str | Path,
    *,
    alignscore_ckpt: str | None = None,
    device: str = "cpu",
    align_threshold: float = DEFAULT_ALIGNSCORE_THRESHOLD,
    summac_threshold: float = DEFAULT_SUMMAC_THRESHOLD,
    batch_size: int = 8,
) -> None:
    dataset_dir = Path(dataset_dir)
    results_dir = Path(results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)

    files = sorted(dataset_dir.glob("*.json"))
    if not files:
        print(f"[eval][faithfulness] No episode JSON files found in {dataset_dir.resolve()}")
        sys.exit(0)

    # --- initialise runners (skip gracefully if unavailable) ---
    align_runner: AlignScoreRunner | None = None
    summac_runner: SummaCRunner | None = None

    if alignscore_ckpt:
        try:
            align_runner = AlignScoreRunner(
                ckpt_path=alignscore_ckpt, device=device, batch_size=batch_size
            )
            print("[eval][faithfulness] AlignScore loaded.")
        except ImportError as e:
            print(f"[eval][faithfulness] WARNING: AlignScore skipped — {e}")
    else:
        print(
            "[eval][faithfulness] AlignScore skipped (no --alignscore-ckpt provided). "
            "See README for setup."
        )

    try:
        summac_runner = SummaCRunner(device=device)
        print("[eval][faithfulness] SummaC loaded.")
    except ImportError as e:
        print(f"[eval][faithfulness] WARNING: SummaC skipped — {e}")

    if align_runner is None and summac_runner is None:
        print(
            "[eval][faithfulness] ERROR: Neither AlignScore nor SummaC is available. "
            "Install at least one metric library before running."
        )
        sys.exit(1)

    # --- score episodes ---
    episode_results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    all_flags: list[dict[str, Any]] = []

    for fpath in files:
        try:
            raw = json.loads(fpath.read_text(encoding="utf-8"))
            episode = EpisodeLabel.model_validate(raw)
        except Exception as exc:
            errors.append({"file": fpath.name, "error": str(exc)})
            continue

        logger.info("Scoring %s …", episode.episode_id)
        result = _score_episode(
            episode, align_runner, summac_runner, align_threshold, summac_threshold
        )
        episode_results.append(result)

        for scene in result["scenes"]:
            if scene["flagged"]:
                all_flags.append(
                    {
                        "episode_id": result["episode_id"],
                        "scene_id": scene["scene_id"],
                        "scene_order": scene["scene_order"],
                        "alignscore": scene["alignscore"],
                        "summac": scene["summac"],
                        "flag_reasons": scene["flag_reasons"],
                    }
                )

    # --- write report ---
    ts = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S")
    report: dict[str, Any] = {
        "run_at": datetime.now(tz=timezone.utc).isoformat(),
        "dataset_dir": str(dataset_dir.resolve()),
        "thresholds": {
            "alignscore": align_threshold,
            "summac": summac_threshold,
            "note": "Provisional baselines — recalibrate on real data before trusting pass/fail counts.",
        },
        "metrics_available": {
            "alignscore": align_runner is not None,
            "summac": summac_runner is not None,
        },
        "summary": {
            "total_episodes": len(files),
            "scored_episodes": len(episode_results),
            "total_flags": len(all_flags),
            "parse_errors": len(errors),
        },
        "episodes": episode_results,
        "low_score_flags": all_flags,
        "errors": errors,
    }

    out_path = results_dir / f"faithfulness-{ts}.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    # --- print summary ---
    scored = len(episode_results)
    print(
        f"[eval][faithfulness] Scored {scored}/{len(files)} episodes. "
        f"{len(all_flags)} scene(s) flagged below threshold."
    )
    if all_flags:
        print(f"[eval][faithfulness] Low-score flags ({len(all_flags)}):")
        for flag in all_flags[:20]:
            parts = []
            if flag["alignscore"] is not None:
                parts.append(f"align={flag['alignscore']:.3f}")
            if flag["summac"] is not None:
                parts.append(f"summac={flag['summac']:.3f}")
            print(f"  {flag['episode_id']} / {flag['scene_id']}  {' '.join(parts)}")
        if len(all_flags) > 20:
            print(f"  … and {len(all_flags) - 20} more (see report)")
    if errors:
        print(f"[eval][faithfulness] {len(errors)} file(s) failed to parse:")
        for e in errors:
            print(f"  {e['file']}: {e['error']}")

    print(f"[eval][faithfulness] Report written to {out_path}")

    if errors:
        sys.exit(1)
