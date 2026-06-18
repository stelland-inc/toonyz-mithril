"""Bilingual spot-check: sample KO/EN pairs for a Korean-reading reviewer.

Outputs a JSONL report that a reviewer reads to validate translation quality.
After review, the reviewer updates the episode's translation_meta.spot_check_status
to "passed" or "issues_filed" and records notes.

Usage:
    python -m eval spotcheck --n 20 --output results/spotcheck-TIMESTAMP.json
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eval.gates.gate0.schema import EpisodeLabel


def sample_pairs(
    dataset_dir: str | Path,
    n: int = 20,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Sample up to n translated scene pairs (source_text_ko + source_text_en) from the dataset.

    Returns list of dicts with episode_id, scene_id, ko, en fields.
    Only includes scenes that have both ko and en text.
    """
    dataset_dir = Path(dataset_dir)
    rng = random.Random(seed)

    pool: list[dict[str, Any]] = []
    for fpath in sorted(dataset_dir.glob("*.json")):
        raw = json.loads(fpath.read_text(encoding="utf-8"))
        try:
            episode = EpisodeLabel.model_validate(raw)
        except Exception:
            continue

        for scene in episode.scenes:
            if scene.source_text_ko and scene.source_text_en:
                pool.append(
                    {
                        "episode_id": episode.episode_id,
                        "scene_id": scene.scene_id,
                        "ko": scene.source_text_ko,
                        "en": scene.source_text_en,
                    }
                )

    if not pool:
        return []

    k = min(n, len(pool))
    return rng.sample(pool, k)


def run_spot_check(
    dataset_dir: str | Path,
    results_dir: str | Path,
    n: int = 20,
    seed: int = 42,
) -> Path:
    """Generate a spot-check report file and return its path.

    The report is a JSON file with sampled pairs plus reviewer instructions.
    Exit: always exits 0 (spot-check is informational; sign-off is manual).
    """
    results_dir = Path(results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)

    pairs = sample_pairs(dataset_dir, n=n, seed=seed)

    ts = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S")
    out_path = results_dir / f"spotcheck-{ts}.json"

    report: dict[str, Any] = {
        "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "dataset_dir": str(Path(dataset_dir).resolve()),
        "n_requested": n,
        "n_sampled": len(pairs),
        "seed": seed,
        "instructions": (
            "Review each pair below. For each item, verify the English translation "
            "accurately conveys the Korean meaning, preserves names/honorifics, and "
            "reads naturally. Mark the overall check 'passed' if translation quality "
            "is acceptable, or 'issues_filed' if errors were found (file a GitHub issue "
            "per problem, record issue numbers in reviewer_notes). "
            "Update translation_meta.spot_check_status in the episode JSON files after review."
        ),
        "reviewer_sign_off": {
            "status": "pending",
            "reviewer": None,
            "reviewed_at": None,
            "reviewer_notes": None,
        },
        "pairs": pairs,
    }

    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return out_path
