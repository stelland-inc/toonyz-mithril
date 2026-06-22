"""Gate 1 coverage / omission on model output (issue #334).

Reuses Gate 0 coverage mechanics (gate0/coverage.py) — sentence-level NLI recall
via SummaCConv — but pointed at the *model output* rather than the gold adaptation.

  reference = gold must-keep beats  (source_text_en split into sentences)
  hypothesis = flattened model output (all scenes joined)

For each gold beat sentence b_i:
    nli_score(b_i) = SummaCConv.score(documents=[model_output], claims=[b_i])

Beats below the threshold are reported as omissions for human review.

Interpretation note: good adaptation intentionally compresses / reorders. Low
coverage is NOT automatically a failure — it surfaces beats for human judgment.
Pair with gate1/faithfulness: low coverage + high faithfulness = deliberate
compression (often fine); low coverage + low faithfulness = problematic rewrite.

Default threshold: 0.50 (provisional — recalibrate on real data).
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eval.gates.gate0.coverage import (
    DEFAULT_COVERAGE_THRESHOLD,
    SummaCCoverageRunner,
    _split_sentences,
)
from eval.gates.gate1.generate import load_episode_text
from eval.gates.gate1.schema import ModelRun

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Core scoring
# ---------------------------------------------------------------------------


def _join_model_output(run: ModelRun) -> str:
    """Concatenate all flattened scene texts into a single hypothesis string."""
    return "\n\n".join(s.flattened_text for s in run.scenes)


def score_coverage(
    run: ModelRun,
    gold_beats: list[str],
    runner: SummaCCoverageRunner,
    threshold: float,
) -> dict[str, Any]:
    """Score one ModelRun against gold_beats.

    Args:
        run: The model output run to evaluate.
        gold_beats: List of gold beat sentences (source_text_en split).
        runner: SummaCCoverageRunner instance (claims = beats, doc = model output).
        threshold: NLI score below which a beat is flagged as omitted.

    Returns a dict with coverage_score (mean), omitted_beats list, and metadata.
    """
    model_output = _join_model_output(run)

    if not gold_beats or not model_output:
        return {
            "run_id": run.run_id,
            "project_id": run.project_id,
            "config": run.config,
            "genre": run.genre,
            "n_gold_beats": len(gold_beats),
            "n_scored": 0,
            "coverage_score": None,
            "n_omitted": 0,
            "omitted_beats": [],
            "warning": "no gold beats or empty model output",
        }

    scores = runner.score_sentences(model_output, gold_beats)
    float_scores = [float(s) for s in scores]

    omitted = [
        {"sentence": sent, "nli_score": score}
        for sent, score in zip(gold_beats, float_scores)
        if score < threshold
    ]

    coverage_score = sum(float_scores) / len(float_scores)

    return {
        "run_id": run.run_id,
        "project_id": run.project_id,
        "config": run.config,
        "genre": run.genre,
        "n_gold_beats": len(gold_beats),
        "n_scored": len(gold_beats),
        "coverage_score": coverage_score,
        "n_omitted": len(omitted),
        "omitted_beats": omitted,
    }


# ---------------------------------------------------------------------------
# Dataset runner
# ---------------------------------------------------------------------------


def run_coverage_gate1(
    runs_dir: str | Path,
    episodes_dir: str | Path,
    results_dir: str | Path,
    *,
    device: str = "cpu",
    threshold: float = DEFAULT_COVERAGE_THRESHOLD,
    run_id_filter: str | None = None,
) -> None:
    """Score all ModelRun files under runs_dir for coverage against gold beats.

    Args:
        runs_dir: Directory of run subdirs (one per run_id, each containing
            per-project JSON files).
        episodes_dir: Directory of episode JSON files with source_text_en.
        results_dir: Where to write the output report.
        device: PyTorch device for SummaC (default "cpu").
        threshold: NLI score threshold for flagging omitted beats.
        run_id_filter: If set, only process the run with this run_id directory name.
    """
    runs_dir = Path(runs_dir)
    episodes_dir = Path(episodes_dir)
    results_dir = Path(results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)

    run_dirs = sorted(d for d in runs_dir.iterdir() if d.is_dir()) if runs_dir.exists() else []
    if run_id_filter:
        run_dirs = [d for d in run_dirs if d.name == run_id_filter]

    if not run_dirs:
        print(f"[eval][gate1-coverage] No run directories found in {runs_dir.resolve()}")
        sys.exit(0)

    try:
        runner = SummaCCoverageRunner(device=device)
        print("[eval][gate1-coverage] SummaC loaded.")
    except ImportError as e:
        print(f"[eval][gate1-coverage] ERROR: {e}")
        sys.exit(1)

    run_results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    all_omissions: list[dict[str, Any]] = []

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
            gold_beats = _split_sentences(source_text)
            logger.info(
                "Coverage-scoring run %s / project %s — %d gold beats",
                run.run_id,
                run.project_id,
                len(gold_beats),
            )

            result = score_coverage(run, gold_beats, runner, threshold)
            run_results.append(result)

            for beat in result.get("omitted_beats", []):
                all_omissions.append(
                    {
                        "run_id": result["run_id"],
                        "project_id": result["project_id"],
                        "config": result["config"],
                        "nli_score": beat["nli_score"],
                        "sentence": beat["sentence"],
                    }
                )

    ts = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S")
    report: dict[str, Any] = {
        "run_at": datetime.now(tz=timezone.utc).isoformat(),
        "runs_dir": str(runs_dir.resolve()),
        "gate": "gate1",
        "metric": "coverage_omission",
        "method": "sentence-level NLI recall via SummaCConv (gold beats → model output)",
        "threshold": threshold,
        "threshold_note": (
            "Provisional — recalibrate on real data. "
            "Low coverage is NOT automatically a failure: "
            "good adaptation intentionally compresses. "
            "Pair with gate1-faithfulness to distinguish deliberate compression "
            "from problematic rewrites."
        ),
        "summary": {
            "total_runs": len(run_results) + len(errors),
            "scored_runs": len(run_results),
            "total_omitted_beats": len(all_omissions),
            "parse_errors": len(errors),
        },
        "runs": run_results,
        "omitted_beats": all_omissions,
        "errors": errors,
    }

    out_path = results_dir / f"gate1-coverage-{ts}.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    scored = len(run_results)
    total = scored + len(errors)
    print(
        f"[eval][gate1-coverage] Scored {scored}/{total} runs. "
        f"{len(all_omissions)} likely-omitted beat(s) below threshold={threshold}."
    )
    if all_omissions:
        print(f"[eval][gate1-coverage] Sample omitted beats ({min(5, len(all_omissions))} of {len(all_omissions)}):")
        for entry in all_omissions[:5]:
            snippet = entry["sentence"][:80] + ("..." if len(entry["sentence"]) > 80 else "")
            print(
                f"  {entry['run_id']} / {entry['project_id']}  "
                f"nli={entry['nli_score']:.3f}  \"{snippet}\""
            )
    if errors:
        print(f"[eval][gate1-coverage] {len(errors)} file(s) failed to parse:")
        for e in errors:
            print(f"  {e['file']}: {e['error']}")

    print(f"[eval][gate1-coverage] Report written to {out_path}")

    if errors:
        sys.exit(1)
