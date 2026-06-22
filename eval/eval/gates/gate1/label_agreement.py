"""Gate 1 categorical label-agreement (issue #337, G1-6b).

Where a model scene aligns to a gold ``SceneLabel`` (token-Jaccard alignment via
``align_scene_to_gold_beat``), score categorical agreement on three fields against
the gold enums:

    model ModelScene.hookType         ↔ gold SceneLabel.hook_type          (HookType)
    model ModelScene.adaptationAction ↔ gold SceneLabel.adaptation_action  (AdaptationAction)
    model ModelScene.scenePurpose     ↔ gold SceneLabel.scene_purpose      (ScenePurpose)

Per-field accuracy and **macro-F1** are computed from a confusion matrix over the
set of observed labels — pure stdlib, no sklearn. ``adaptationAction`` and
``scenePurpose`` are Optional on the model side; when EITHER the model field OR
the gold field is missing/empty for an aligned pair, that pair is skipped for that
field (counted as ``n_skipped``, never as a mismatch).

Near-free directional signal tied to the labeling schema — no threshold, no
pass/fail.
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from eval.gates.gate1.align import align_scene_to_gold_beat
from eval.gates.gate1.schema import ModelRun

logger = logging.getLogger(__name__)

# The three categorical fields scored, as (model_attr, gold_key) pairs.
FIELDS: tuple[tuple[str, str], ...] = (
    ("hookType", "hook_type"),
    ("adaptationAction", "adaptation_action"),
    ("scenePurpose", "scene_purpose"),
)


# ---------------------------------------------------------------------------
# Gold loader
# ---------------------------------------------------------------------------


def load_gold_scene_labels(project_id: str, episodes_dir: Path) -> list[dict]:
    """Load gold scene labels for *project_id* without full SceneBatch validation.

    Mirrors ``bertscore.load_gold_adapted_text``'s tolerant loading: reads the raw
    episode JSON ``{episodes_dir}/{project_id}.json`` and pulls per-scene fields
    directly, so partial fixtures (missing optional fields) still load.

    Args:
        project_id: The project identifier; resolves to ``{episodes_dir}/{project_id}.json``.
        episodes_dir: Directory containing episode SceneBatch JSON files.

    Returns:
        One dict per gold scene, sorted by ``scene_order``, each with:
            ``align_text``        — text used for token-Jaccard alignment
                                    (scene_summary → must_keep_element →
                                     adapted_text → source_text_en, first non-empty)
            ``hook_type``         — Optional[str]
            ``adaptation_action`` — Optional[str]
            ``scene_purpose``     — Optional[str]
        Returns ``[]`` if the file is missing or unparseable.
    """
    fpath = episodes_dir / f"{project_id}.json"
    if not fpath.exists():
        logger.warning("Episode file not found for project %s: %s", project_id, fpath)
        return []

    try:
        raw = json.loads(fpath.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Failed to parse episode file %s: %s", fpath, exc)
        return []

    scenes_raw = raw.get("scenes")
    if not isinstance(scenes_raw, list):
        return []

    def _order(scene: dict) -> Any:
        val = scene.get("scene_order")
        return val if isinstance(val, int) else 0

    sorted_scenes = sorted(
        (s for s in scenes_raw if isinstance(s, dict)), key=_order
    )

    result: list[dict] = []
    for scene in sorted_scenes:
        align_text = ""
        for key in ("scene_summary", "must_keep_element", "adapted_text", "source_text_en"):
            val = scene.get(key)
            if isinstance(val, str) and val.strip():
                align_text = val
                break
        result.append(
            {
                "align_text": align_text,
                "hook_type": scene.get("hook_type"),
                "adaptation_action": scene.get("adaptation_action"),
                "scene_purpose": scene.get("scene_purpose"),
            }
        )
    return result


# ---------------------------------------------------------------------------
# Metric helpers (pure stdlib)
# ---------------------------------------------------------------------------


def _normalize(label: Any) -> Optional[str]:
    """Normalize a label for comparison: stripped, lower-cased string, or None.

    Returns None for missing/empty values so callers can skip the pair.
    """
    if label is None:
        return None
    text = str(label).strip()
    if not text:
        return None
    return text.lower()


def compute_field_metrics(pairs: list[tuple[str, str]]) -> dict:
    """Compute accuracy and macro-F1 for a list of (gold, model) label pairs.

    Both labels in each pair are expected pre-normalized (non-empty strings).

    Macro-F1 is computed from a confusion matrix over the union of observed
    labels. For each class ``c``:
        precision = TP / (TP + FP)   (0.0 if no predictions of c)
        recall    = TP / (TP + FN)   (0.0 if no support for c)
        f1        = 2PR / (P + R)    (0.0 if P + R == 0)
    Macro-F1 is the unweighted mean of per-class F1 over all observed labels.
    This avoids div-by-zero for classes with no predictions or no support.

    Returns:
        Dict with ``accuracy``, ``macro_f1``, ``n`` (pairs scored), and
        ``per_class`` mapping each label to its precision/recall/f1/support.
        When ``pairs`` is empty: accuracy/macro_f1 are None, n=0, per_class={}.
    """
    n = len(pairs)
    if n == 0:
        return {"accuracy": None, "macro_f1": None, "n": 0, "per_class": {}}

    correct = sum(1 for gold, model in pairs if gold == model)
    accuracy = correct / n

    labels = sorted({lbl for pair in pairs for lbl in pair})

    per_class: dict[str, dict[str, float]] = {}
    f1_scores: list[float] = []
    for cls in labels:
        tp = sum(1 for gold, model in pairs if model == cls and gold == cls)
        fp = sum(1 for gold, model in pairs if model == cls and gold != cls)
        fn = sum(1 for gold, model in pairs if gold == cls and model != cls)
        support = sum(1 for gold, _ in pairs if gold == cls)

        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

        per_class[cls] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": support,
        }
        f1_scores.append(f1)

    macro_f1 = sum(f1_scores) / len(f1_scores) if f1_scores else 0.0

    return {
        "accuracy": accuracy,
        "macro_f1": macro_f1,
        "n": n,
        "per_class": per_class,
    }


# ---------------------------------------------------------------------------
# Per-run scoring
# ---------------------------------------------------------------------------


def score_label_agreement(run: ModelRun, gold_scenes: list[dict]) -> dict[str, Any]:
    """Score categorical label agreement for one ModelRun against gold scenes.

    Each model scene is aligned to the gold scene whose ``align_text`` it best
    matches (token Jaccard via ``align_scene_to_gold_beat``). For aligned scenes,
    (gold, model) label pairs are collected per field; a pair is skipped for a
    field when either side is missing/empty for that field.

    Args:
        run: The model output run to evaluate.
        gold_scenes: Gold scene dicts from ``load_gold_scene_labels``.

    Returns:
        Dict with run metadata, ``n_model_scenes``, ``n_gold_scenes``,
        ``n_aligned`` (model scenes that aligned to a gold scene), and a
        ``fields`` map: per field, ``compute_field_metrics`` output plus
        ``n_skipped``.
    """
    gold_texts = [g["align_text"] for g in gold_scenes]
    n_model_scenes = len(run.scenes)
    n_gold_scenes = len(gold_scenes)

    # Collect (gold, model) normalized pairs per field, and a skip count.
    field_pairs: dict[str, list[tuple[str, str]]] = {gold_key: [] for _, gold_key in FIELDS}
    field_skipped: dict[str, int] = {gold_key: 0 for _, gold_key in FIELDS}

    n_aligned = 0
    if gold_texts:
        for scene in run.scenes:
            idx = align_scene_to_gold_beat(scene, gold_texts)
            if idx is None:
                continue
            n_aligned += 1
            gold = gold_scenes[idx]
            for model_attr, gold_key in FIELDS:
                model_val = _normalize(getattr(scene, model_attr, None))
                gold_val = _normalize(gold.get(gold_key))
                if model_val is None or gold_val is None:
                    field_skipped[gold_key] += 1
                    continue
                field_pairs[gold_key].append((gold_val, model_val))

    fields: dict[str, Any] = {}
    for _, gold_key in FIELDS:
        metrics = compute_field_metrics(field_pairs[gold_key])
        metrics["n_skipped"] = field_skipped[gold_key]
        fields[gold_key] = metrics

    return {
        "run_id": run.run_id,
        "project_id": run.project_id,
        "config": run.config,
        "genre": run.genre,
        "n_model_scenes": n_model_scenes,
        "n_gold_scenes": n_gold_scenes,
        "n_aligned": n_aligned,
        "fields": fields,
    }


# ---------------------------------------------------------------------------
# Dataset-level runner
# ---------------------------------------------------------------------------


def run_label_agreement_gate1(
    runs_dir: str | Path,
    episodes_dir: str | Path,
    results_dir: str | Path,
    *,
    run_id_filter: str | None = None,
) -> None:
    """Score all ModelRun files under runs_dir for categorical label agreement.

    Aggregates corpus-level metrics by pooling all aligned (gold, model) pairs
    across every run, AND keeps the per-run breakdown.

    Args:
        runs_dir: Directory of run subdirs (one per run_id, each containing
            per-project JSON files).
        episodes_dir: Directory of episode JSON files (SceneBatch).
        results_dir: Where to write the JSON report.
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
        print(f"[eval][gate1-label-agreement] No run directories found in {runs_dir.resolve()}")
        sys.exit(0)

    run_results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    # Pooled (gold, model) pairs + skip counts per field, for corpus-level metrics.
    corpus_pairs: dict[str, list[tuple[str, str]]] = {gold_key: [] for _, gold_key in FIELDS}
    corpus_skipped: dict[str, int] = {gold_key: 0 for _, gold_key in FIELDS}
    total_aligned = 0

    for run_dir in run_dirs:
        run_json_files = [f for f in sorted(run_dir.glob("*.json")) if f.name != "manifest.json"]
        for fpath in run_json_files:
            try:
                raw = json.loads(fpath.read_text(encoding="utf-8"))
                run = ModelRun.model_validate(raw)
            except Exception as exc:
                errors.append({"file": str(fpath), "error": str(exc)})
                continue

            gold_scenes = load_gold_scene_labels(run.project_id, episodes_dir)
            logger.info(
                "Label-agreement-scoring run %s / project %s — %d gold scenes",
                run.run_id,
                run.project_id,
                len(gold_scenes),
            )

            result = score_label_agreement(run, gold_scenes)
            run_results.append(result)
            total_aligned += result["n_aligned"]

            # Re-collect pooled pairs for the corpus aggregation. We re-run the
            # alignment to gather the raw pairs (per-run dicts hold only metrics).
            gold_texts = [g["align_text"] for g in gold_scenes]
            if gold_texts:
                for scene in run.scenes:
                    idx = align_scene_to_gold_beat(scene, gold_texts)
                    if idx is None:
                        continue
                    gold = gold_scenes[idx]
                    for model_attr, gold_key in FIELDS:
                        model_val = _normalize(getattr(scene, model_attr, None))
                        gold_val = _normalize(gold.get(gold_key))
                        if model_val is None or gold_val is None:
                            corpus_skipped[gold_key] += 1
                            continue
                        corpus_pairs[gold_key].append((gold_val, model_val))

    # --- corpus-level per-field metrics ---
    corpus_fields: dict[str, Any] = {}
    for _, gold_key in FIELDS:
        metrics = compute_field_metrics(corpus_pairs[gold_key])
        metrics["n_skipped"] = corpus_skipped[gold_key]
        corpus_fields[gold_key] = metrics

    # --- write report ---
    ts = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S")
    report: dict[str, Any] = {
        "run_at": datetime.now(tz=timezone.utc).isoformat(),
        "runs_dir": str(runs_dir.resolve()),
        "gate": "gate1",
        "metric": "label_agreement",
        "method": (
            "Categorical accuracy + macro-F1 per field (hook_type, adaptation_action, "
            "scene_purpose) on model scenes aligned to gold scenes via token Jaccard. "
            "Pairs with a missing model or gold field are skipped for that field."
        ),
        "interpretation": (
            "Directional signal only. No threshold or pass/fail. "
            "Higher accuracy / macro-F1 = model labels agree more with gold enums."
        ),
        "summary": {
            "total_runs": len(run_results) + len(errors),
            "scored_runs": len(run_results),
            "parse_errors": len(errors),
            "total_aligned_scenes": total_aligned,
            "corpus_fields": corpus_fields,
        },
        "runs": run_results,
        "errors": errors,
    }

    out_path = results_dir / f"gate1-label-agreement-{ts}.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    total = len(run_results) + len(errors)
    print(
        f"[eval][gate1-label-agreement] Scored {len(run_results)}/{total} runs "
        f"({total_aligned} aligned scene(s), {len(errors)} parse error(s))."
    )
    print("[eval][gate1-label-agreement] Corpus per-field:")
    for _, gold_key in FIELDS:
        m = corpus_fields[gold_key]
        if m["accuracy"] is None:
            print(f"  {gold_key:20s} n=0 (no aligned pairs)  skipped={m['n_skipped']}")
        else:
            print(
                f"  {gold_key:20s} acc={m['accuracy']:.4f}  macro_f1={m['macro_f1']:.4f}  "
                f"n={m['n']}  skipped={m['n_skipped']}"
            )
    if errors:
        print(f"[eval][gate1-label-agreement] {len(errors)} file(s) failed to parse:")
        for e in errors:
            print(f"  {e['file']}: {e['error']}")

    print(f"[eval][gate1-label-agreement] Report written to {out_path}")

    if errors:
        sys.exit(1)
