"""Gate 1 BERTScore: corpus-level P/R/F1 of model output vs gold adapted text.

Directional signal only — no threshold, no pass/fail.
Gold: SceneBatch.scenes[*].adapted_text (joined per episode).
Model: ModelRun.scenes[*].flattened_text (joined per run).
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eval.gates.gate0.schema import SceneBatch
from eval.gates.gate1.schema import ModelRun

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Gold text loader
# ---------------------------------------------------------------------------


def load_gold_adapted_text(project_id: str, episodes_dir: Path) -> str:
    """Load and join gold adapted_text (or source_text_en fallback) from episode file.

    Args:
        project_id: The project identifier; resolves to {episodes_dir}/{project_id}.json.
        episodes_dir: Directory containing episode SceneBatch JSON files.

    Returns:
        A single string joining scene texts with "\\n\\n", sorted by scene_order.
        Returns "" if the file is missing, unparseable, or has no usable text.
    """
    fpath = episodes_dir / f"{project_id}.json"
    if not fpath.exists():
        logger.warning("Episode file not found for project %s: %s", project_id, fpath)
        return ""

    try:
        raw = json.loads(fpath.read_text(encoding="utf-8"))
        batch = SceneBatch.model_validate(raw)
    except Exception as exc:
        logger.warning("Failed to parse episode file %s: %s", fpath, exc)
        return ""

    # Sort by scene_order
    sorted_scenes = sorted(batch.scenes, key=lambda s: s.scene_order)

    # Primary: adapted_text
    adapted_texts = [
        s.adapted_text
        for s in sorted_scenes
        if s.adapted_text is not None and s.adapted_text.strip()
    ]
    if adapted_texts:
        return "\n\n".join(adapted_texts)

    # Fallback: source_text_en
    source_texts = [
        s.source_text_en
        for s in sorted_scenes
        if s.source_text_en is not None and s.source_text_en.strip()
    ]
    if source_texts:
        return "\n\n".join(source_texts)

    return ""


# ---------------------------------------------------------------------------
# BERTScore runner
# ---------------------------------------------------------------------------


class BERTScoreRunner:
    """Thin wrapper around the bert_score library for corpus-level P/R/F1."""

    def __init__(self, model_type: str = "roberta-large", device: str = "cpu") -> None:
        try:
            import bert_score  # noqa: F401
        except ImportError as exc:
            raise ImportError(
                "bert-score is not installed. Run: pip install bert-score"
            ) from exc
        self.model_type = model_type
        self.device = device

    def score(
        self, hypotheses: list[str], references: list[str]
    ) -> tuple[list[float], list[float], list[float]]:
        """Compute BERTScore P/R/F1 for parallel hypothesis/reference lists.

        Args:
            hypotheses: Model output strings.
            references: Gold reference strings.

        Returns:
            (precision_list, recall_list, f1_list) — one float per pair.
        """
        from bert_score import score as _score

        P, R, F1 = _score(
            hypotheses,
            references,
            model_type=self.model_type,
            device=self.device,
            verbose=False,
        )
        return P.tolist(), R.tolist(), F1.tolist()


# ---------------------------------------------------------------------------
# Per-run scoring
# ---------------------------------------------------------------------------


def score_run_bertscore(
    run: ModelRun,
    gold_text: str,
    *,
    runner: BERTScoreRunner,
) -> dict[str, Any]:
    """Score one ModelRun against the gold adapted text using BERTScore.

    Args:
        run: The model output run to evaluate.
        gold_text: Gold reference string (joined adapted_text / source_text_en).
        runner: BERTScoreRunner instance.

    Returns:
        Dict with run metadata and bertscore_precision/recall/f1,
        or skipped=True with all score fields None if scoring is not possible.
    """
    model_text = "\n\n".join(s.flattened_text for s in run.scenes)
    n_model_scenes = len(run.scenes)

    base: dict[str, Any] = {
        "run_id": run.run_id,
        "project_id": run.project_id,
        "config": run.config,
        "genre": run.genre,
        "n_model_scenes": n_model_scenes,
        "n_gold_chars": len(gold_text),
        "bertscore_precision": None,
        "bertscore_recall": None,
        "bertscore_f1": None,
        "skipped": False,
        "skip_reason": None,
    }

    if not gold_text:
        base["skipped"] = True
        base["skip_reason"] = f"no gold adapted_text available for project {run.project_id}"
        return base

    if not run.scenes:
        base["skipped"] = True
        base["skip_reason"] = "no model output"
        return base

    P_list, R_list, F1_list = runner.score([model_text], [gold_text])
    base["bertscore_precision"] = P_list[0]
    base["bertscore_recall"] = R_list[0]
    base["bertscore_f1"] = F1_list[0]
    return base


# ---------------------------------------------------------------------------
# Dataset-level runner
# ---------------------------------------------------------------------------


def run_bertscore_gate1(
    runs_dir: str | Path,
    episodes_dir: str | Path,
    results_dir: str | Path,
    *,
    bertscore_model: str = "roberta-large",
    device: str = "cpu",
    run_id_filter: str | None = None,
) -> None:
    """Score all ModelRun files under runs_dir for BERTScore vs gold adapted text.

    Args:
        runs_dir: Directory of run subdirs (one per run_id).
        episodes_dir: Directory of episode JSON files (SceneBatch).
        results_dir: Where to write the JSON report.
        bertscore_model: HuggingFace model name for BERTScore (default: roberta-large).
        device: PyTorch device (cpu / cuda / mps).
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
        print(f"[eval][gate1-bertscore] No run directories found in {runs_dir.resolve()}")
        sys.exit(0)

    # Initialise runner — exit 1 if bert-score is not installed.
    try:
        runner = BERTScoreRunner(model_type=bertscore_model, device=device)
        print(f"[eval][gate1-bertscore] BERTScore runner loaded (model={bertscore_model}).")
    except ImportError as exc:
        print(f"[eval][gate1-bertscore] ERROR: {exc}")
        sys.exit(1)

    run_results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for run_dir in run_dirs:
        run_json_files = [f for f in sorted(run_dir.glob("*.json")) if f.name != "manifest.json"]
        for fpath in run_json_files:
            try:
                raw = json.loads(fpath.read_text(encoding="utf-8"))
                run = ModelRun.model_validate(raw)
            except Exception as exc:
                errors.append({"file": str(fpath), "error": str(exc)})
                continue

            gold_text = load_gold_adapted_text(run.project_id, episodes_dir)
            logger.info(
                "BERTScore-scoring run %s / project %s …", run.run_id, run.project_id
            )

            result = score_run_bertscore(run, gold_text, runner=runner)
            run_results.append(result)

    # --- compute summary stats ---
    scored = [r for r in run_results if not r["skipped"]]
    skipped = [r for r in run_results if r["skipped"]]

    def _mean(values: list[float | None]) -> float | None:
        valid = [v for v in values if v is not None]
        return sum(valid) / len(valid) if valid else None

    corpus_precision_mean = _mean([r["bertscore_precision"] for r in scored])
    corpus_recall_mean = _mean([r["bertscore_recall"] for r in scored])
    corpus_f1_mean = _mean([r["bertscore_f1"] for r in scored])

    # --- write report ---
    ts = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S")
    report: dict[str, Any] = {
        "run_at": datetime.now(tz=timezone.utc).isoformat(),
        "runs_dir": str(runs_dir.resolve()),
        "gate": "gate1",
        "metric": "bertscore",
        "method": (
            "BERTScore P/R/F1 (model flattened_text vs gold adapted_text, per-episode corpus join)"
        ),
        "bertscore_model": bertscore_model,
        "interpretation": (
            "Directional signal only. No threshold or pass/fail. "
            "Higher F1 = model output more similar to gold adapted text."
        ),
        "summary": {
            "total_runs": len(run_results) + len(errors),
            "scored_runs": len(scored),
            "skipped_runs": len(skipped),
            "parse_errors": len(errors),
            "corpus_precision_mean": corpus_precision_mean,
            "corpus_recall_mean": corpus_recall_mean,
            "corpus_f1_mean": corpus_f1_mean,
        },
        "runs": run_results,
        "errors": errors,
    }

    out_path = results_dir / f"gate1-bertscore-{ts}.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    total = len(run_results) + len(errors)
    print(
        f"[eval][gate1-bertscore] Scored {len(scored)}/{total} runs "
        f"({len(skipped)} skipped, {len(errors)} parse error(s))."
    )
    if corpus_f1_mean is not None:
        print(
            f"[eval][gate1-bertscore] Corpus means — "
            f"P={corpus_precision_mean:.4f}  R={corpus_recall_mean:.4f}  F1={corpus_f1_mean:.4f}"
        )
    if errors:
        print(f"[eval][gate1-bertscore] {len(errors)} file(s) failed to parse:")
        for e in errors:
            print(f"  {e['file']}: {e['error']}")

    print(f"[eval][gate1-bertscore] Report written to {out_path}")

    if errors:
        sys.exit(1)
