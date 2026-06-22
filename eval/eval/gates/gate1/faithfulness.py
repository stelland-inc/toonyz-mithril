"""Gate 1 faithfulness: AlignScore + SummaC on flattened model-output scenes."""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eval.gates.gate0.faithfulness import (
    AlignScoreRunner,
    DEFAULT_ALIGNSCORE_THRESHOLD,
    DEFAULT_SUMMAC_THRESHOLD,
    SummaCRunner,
)
from eval.gates.gate1.generate import load_episode_text
from eval.gates.gate1.schema import ModelRun

logger = logging.getLogger(__name__)


def score_run(
    run: ModelRun,
    source_text: str,
    *,
    align_runner: AlignScoreRunner | None,
    summac_runner: SummaCRunner | None,
    align_threshold: float,
    summac_threshold: float,
) -> dict[str, Any]:
    """Score all scenes in a ModelRun against the full episode source text.

    The whole source text is used as the premise for every scene — scenes are
    not evaluated in isolation but against the entire episode context, matching
    the Gate 0 contract where source_text_en is the per-scene translation of
    the original.  Using the full episode as premise is intentionally coarser
    but avoids a scene-alignment problem in Gate 1 where we have no
    source-scene boundary information.
    """
    scenes = run.scenes
    n = len(scenes)

    if not scenes or not source_text:
        return {
            "run_id": run.run_id,
            "project_id": run.project_id,
            "config": run.config,
            "genre": run.genre,
            "n_scenes": n,
            "n_scored": n,
            "alignscore_mean": None,
            "summac_mean": None,
            "scenes": [
                {
                    "scene_index": s.sceneIndex,
                    "scene_title": s.sceneTitle,
                    "hook_type": s.hookType,
                    "adaptation_action": s.adaptationAction,
                    "alignscore": None,
                    "summac": None,
                    "flagged": False,
                    "flag_reasons": [],
                }
                for s in scenes
            ],
        }

    sources = [source_text] * n
    claims = [s.flattened_text for s in scenes]

    align_scores: list[float | None] = [None] * n
    summac_scores: list[float | None] = [None] * n

    if align_runner is not None:
        try:
            raw = align_runner.score(sources, claims)
            align_scores = [float(v) for v in raw]
        except Exception as exc:
            logger.warning("AlignScore failed on run %s: %s", run.run_id, exc)

    if summac_runner is not None:
        try:
            raw = summac_runner.score(sources, claims)
            summac_scores = [float(v) for v in raw]
        except Exception as exc:
            logger.warning("SummaC failed on run %s: %s", run.run_id, exc)

    scene_results: list[dict[str, Any]] = []
    for scene, ascore, sscore in zip(scenes, align_scores, summac_scores):
        flagged_align = ascore is not None and ascore < align_threshold
        flagged_summac = sscore is not None and sscore < summac_threshold
        scene_results.append(
            {
                "scene_index": scene.sceneIndex,
                "scene_title": scene.sceneTitle,
                "hook_type": scene.hookType,
                "adaptation_action": scene.adaptationAction,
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
        "run_id": run.run_id,
        "project_id": run.project_id,
        "config": run.config,
        "genre": run.genre,
        "n_scenes": n,
        "n_scored": n,
        "alignscore_mean": sum(valid_align) / len(valid_align) if valid_align else None,
        "summac_mean": sum(valid_summac) / len(valid_summac) if valid_summac else None,
        "scenes": scene_results,
    }


def run_faithfulness_gate1(
    runs_dir: str | Path,
    episodes_dir: str | Path,
    results_dir: str | Path,
    *,
    alignscore_ckpt: str | None = None,
    device: str = "cpu",
    align_threshold: float = DEFAULT_ALIGNSCORE_THRESHOLD,
    summac_threshold: float = DEFAULT_SUMMAC_THRESHOLD,
    batch_size: int = 8,
    run_id_filter: str | None = None,
) -> None:
    runs_dir = Path(runs_dir)
    episodes_dir = Path(episodes_dir)
    results_dir = Path(results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)

    # Each subdirectory under runs_dir is one run_id.
    run_dirs = sorted(d for d in runs_dir.iterdir() if d.is_dir()) if runs_dir.exists() else []
    if run_id_filter:
        run_dirs = [d for d in run_dirs if d.name == run_id_filter]

    if not run_dirs:
        print(f"[eval][gate1-faithfulness] No run directories found in {runs_dir.resolve()}")
        sys.exit(0)

    # --- initialise runners (skip gracefully if unavailable) ---
    align_runner: AlignScoreRunner | None = None
    summac_runner: SummaCRunner | None = None

    if alignscore_ckpt:
        try:
            align_runner = AlignScoreRunner(
                ckpt_path=alignscore_ckpt, device=device, batch_size=batch_size
            )
            print("[eval][gate1-faithfulness] AlignScore loaded.")
        except ImportError as e:
            print(f"[eval][gate1-faithfulness] WARNING: AlignScore skipped — {e}")
    else:
        print(
            "[eval][gate1-faithfulness] AlignScore skipped (no --alignscore-ckpt provided). "
            "See README for setup."
        )

    try:
        summac_runner = SummaCRunner(device=device)
        print("[eval][gate1-faithfulness] SummaC loaded.")
    except ImportError as e:
        print(f"[eval][gate1-faithfulness] WARNING: SummaC skipped — {e}")

    if align_runner is None and summac_runner is None:
        print(
            "[eval][gate1-faithfulness] ERROR: Neither AlignScore nor SummaC is available. "
            "Install at least one metric library before running."
        )
        sys.exit(1)

    # --- iterate runs ---
    run_results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    all_flags: list[dict[str, Any]] = []

    for run_dir in run_dirs:
        run_json_files = [f for f in sorted(run_dir.glob("*.json")) if f.name != "manifest.json"]
        for fpath in run_json_files:
            try:
                raw = json.loads(fpath.read_text(encoding="utf-8"))
                run = ModelRun.model_validate(raw)
            except Exception as exc:
                errors.append({"file": str(fpath), "error": str(exc)})
                continue

            source_text, _ = load_episode_text(run.project_id, episodes_dir)
            logger.info("Scoring run %s / project %s …", run.run_id, run.project_id)

            result = score_run(
                run,
                source_text,
                align_runner=align_runner,
                summac_runner=summac_runner,
                align_threshold=align_threshold,
                summac_threshold=summac_threshold,
            )
            run_results.append(result)

            for scene in result["scenes"]:
                if scene["flagged"]:
                    all_flags.append(
                        {
                            "run_id": result["run_id"],
                            "project_id": result["project_id"],
                            "scene_index": scene["scene_index"],
                            "scene_title": scene["scene_title"],
                            "alignscore": scene["alignscore"],
                            "summac": scene["summac"],
                            "flag_reasons": scene["flag_reasons"],
                        }
                    )

    # --- write report ---
    ts = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S")
    report: dict[str, Any] = {
        "run_at": datetime.now(tz=timezone.utc).isoformat(),
        "runs_dir": str(runs_dir.resolve()),
        "gate": "gate1",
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
            "total_runs": len(run_results) + len(errors),
            "scored_runs": len(run_results),
            "total_flags": len(all_flags),
            "parse_errors": len(errors),
        },
        "runs": run_results,
        "low_score_flags": all_flags,
        "errors": errors,
    }

    out_path = results_dir / f"gate1-faithfulness-{ts}.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    # --- print summary ---
    scored = len(run_results)
    total = scored + len(errors)
    print(
        f"[eval][gate1-faithfulness] Scored {scored}/{total} runs. "
        f"{len(all_flags)} scene(s) flagged below threshold."
    )
    if all_flags:
        print(f"[eval][gate1-faithfulness] Low-score flags ({len(all_flags)}):")
        for flag in all_flags[:20]:
            parts = []
            if flag["alignscore"] is not None:
                parts.append(f"align={flag['alignscore']:.3f}")
            if flag["summac"] is not None:
                parts.append(f"summac={flag['summac']:.3f}")
            print(f"  {flag['run_id']} / {flag['scene_title']}  {' '.join(parts)}")
        if len(all_flags) > 20:
            print(f"  … and {len(all_flags) - 20} more (see report)")
    if errors:
        print(f"[eval][gate1-faithfulness] {len(errors)} file(s) failed to parse:")
        for e in errors:
            print(f"  {e['file']}: {e['error']}")

    print(f"[eval][gate1-faithfulness] Report written to {out_path}")

    if errors:
        sys.exit(1)
