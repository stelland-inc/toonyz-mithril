"""#875/#871 — score face-to-name ASSIGNMENT on the set `build_face_continuity_set.py` built.

This answers the one question blocking `local_embeddings.embed_faces_from_url`: given a
face out of a generated image and the project's character sheets, does nearest-reference
pick the right name?

THE HEADLINE IS 1-NN ACCURACY, NOT AUC
--------------------------------------
Pair AUC says whether same-character pairs score higher than different-character pairs on
average. Assignment is harsher: the correct reference must beat EVERY other reference in
that project, every time. A model can hold a good AUC and still lose the argmax whenever
two characters are close. Only the argmax ships, so only the argmax decides.

The pair metrics are still reported, because they are what a threshold would be set on if
assignment is abandoned and the evaluator is restricted to single-character clips.

WHAT COUNTS AS A CANDIDATE
--------------------------
Every reference character in the sample's own project — the real production choice set.
Scoring against a global pool across projects would be easier and meaningless: two art
styles apart is a trivial negative and production never asks it (#871's
`identity_continuity` compares within one scene of one project).

A character's reference score is the MEAN similarity over that character's reference
faces, not the max. Max rewards a single lucky crop; the sheet has several views and the
operation in production will have them all.

THE BAR IS SET HERE, BEFORE THE NUMBER
--------------------------------------
See `VERDICTS`. Writing it down in advance is #870's rule and the thing the grid retry
gate (10/12 false positives) and the anchor-ratio detector (71% over-fire) both skipped.

    python -m scripts.score_face_assignment --set outputs/face_continuity_set

Same venv as `probe_face_candidates.py` — dghs-imgutils, torch, transformers,
scikit-learn, scipy. CPU is fine.
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent.parent))

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001 - best effort, never fatal
        pass

# Detector padding and the embedder bank are the probe's, imported so the two scripts
# cannot drift into scoring different pipelines and calling both results "CCIP".
from scripts.probe_face_candidates import FACE_PAD, _pair_metrics, embed_all  # noqa: E402

# Decision bar. Written before the measurement exists.
#
#   >= 0.90   nearest-reference assignment is good enough to wire `.embed_faces`.
#   >= 0.42   better than the cross-generation proxy but not shippable as general
#             assignment. The honest product is an evaluator restricted to
#             single-character clips, where no assignment is needed at all.
#   <  0.42   reference-cosine assignment is dead; identity needs a different lever
#             (tracking across adjacent frames, or single-character clips only).
VERDICTS = (
    (0.90, "SHIP", "wire `.embed_faces` with this model"),
    (0.42, "RESTRICT", "single-character clips only — do not ship general assignment"),
    (0.00, "DEAD", "reference-cosine assignment does not work; change the lever"),
)


@dataclass
class Face:
    project: str
    role: str  # "sample" or "reference"
    character: str  # reference name — the label for a sample, the identity for a reference
    source: str  # manifest path the crop came from
    clip_uid: str | None = None  # groups the A/B/C/D variants of one clip together


def verdict_for(accuracy: float) -> tuple[str, str]:
    """Map a 1-NN accuracy onto the pre-registered verdict."""
    for threshold, name, advice in VERDICTS:
        if accuracy >= threshold:
            return name, advice
    return VERDICTS[-1][1], VERDICTS[-1][2]


def assign(
    sample_index: int,
    similarity: np.ndarray,
    reference_indices: dict[str, list[int]],
) -> str | None:
    """Nearest-reference-character for one sample face.

    `reference_indices` maps character name -> row indices of that character's reference
    faces. Mean over each character's faces, then argmax. None when there is nothing to
    choose between (fewer than two candidates), which is not a hit and not a miss.
    """
    if len(reference_indices) < 2:
        return None
    means = {
        name: float(np.mean([similarity[sample_index, j] for j in rows]))
        for name, rows in reference_indices.items()
        if rows
    }
    if len(means) < 2:
        return None
    return max(means, key=lambda n: means[n])


def assignment_accuracy(faces: list[Face], similarity: np.ndarray) -> dict:
    """1-NN assignment over every sample face, scored within its own project."""
    refs_by_project: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for i, face in enumerate(faces):
        if face.role == "reference":
            refs_by_project[face.project][face.character].append(i)

    hits = total = 0
    misses: list[dict] = []
    for i, face in enumerate(faces):
        if face.role != "sample":
            continue
        predicted = assign(i, similarity, refs_by_project[face.project])
        if predicted is None:
            continue
        total += 1
        if predicted == face.character:
            hits += 1
        else:
            misses.append(
                {"expected": face.character, "predicted": predicted, "source": face.source}
            )

    return {
        "hits": hits,
        "total": total,
        "accuracy": round(hits / total, 3) if total else None,
        "misses": misses[:20],
        **_breakdown(faces, similarity, refs_by_project),
    }


def _breakdown(
    faces: list[Face],
    similarity: np.ndarray,
    refs_by_project: dict[str, dict[str, list[int]]],
) -> dict:
    """Per-(project, character) accuracy, plus a clip-deduplicated overall.

    The pooled number is not trustworthy on this corpus and the shape of the corpus is why:
    one project contributes 27 of 46 candidate samples, all of ONE character, against a
    3-way choice. Pooling lets that one easy case carry the headline — the same failure as
    the adaptation-pair 98.7% "pooled and meaningless" figure.

    Two corrections are reported next to the pooled figure:

      * `per_group` — accuracy for each (project, character). `weakest_group` is the one
        that should drive the verdict, because assignment has to work for every character,
        not on average.
      * `by_clip` — the A/B/C/D frames of one clip are four prompt variants of the SAME
        moment and rise and fall together. Collapsing each clip to one majority vote gives
        the effective sample count, which is far smaller than the face count.
    """
    groups: dict[tuple[str, str], list[bool]] = defaultdict(list)
    clips: dict[tuple[str, str, str], list[bool]] = defaultdict(list)

    for i, face in enumerate(faces):
        if face.role != "sample":
            continue
        predicted = assign(i, similarity, refs_by_project[face.project])
        if predicted is None:
            continue
        correct = predicted == face.character
        groups[(face.project, face.character)].append(correct)
        clips[(face.project, face.character, face.clip_uid or face.source)].append(correct)

    per_group = {
        f"{project}/{character}": {
            "n": len(results),
            "accuracy": round(sum(results) / len(results), 3),
        }
        for (project, character), results in sorted(groups.items())
    }
    clip_hits = sum(1 for results in clips.values() if sum(results) * 2 > len(results))

    return {
        "per_group": per_group,
        "weakest_group": (
            min(per_group.items(), key=lambda kv: kv[1]["accuracy"]) if per_group else None
        ),
        "by_clip": {
            "n": len(clips),
            "accuracy": round(clip_hits / len(clips), 3) if clips else None,
        },
    }


def sample_pair_metrics(faces: list[Face], similarity: np.ndarray) -> dict:
    """Sample-vs-sample separation: two faces of one character vs two of different ones.

    This is what a continuity threshold would be set on if assignment is abandoned and the
    evaluator only ever runs on single-character clips.
    """
    pos, neg = [], []
    for i, j in itertools.combinations(range(len(faces)), 2):
        a, b = faces[i], faces[j]
        if a.role != "sample" or b.role != "sample" or a.project != b.project:
            continue
        if a.source == b.source:
            continue  # two crops of one image is not a continuity pair
        (pos if a.character == b.character else neg).append(float(similarity[i, j]))
    return _pair_metrics(pos, neg)


def reference_pair_metrics(faces: list[Face], similarity: np.ndarray) -> dict:
    """Sample-vs-reference separation — the same comparison `assign` ranks, scored as a
    threshold problem rather than an argmax problem."""
    pos, neg = [], []
    for i, a in enumerate(faces):
        if a.role != "sample":
            continue
        for j, b in enumerate(faces):
            if b.role != "reference" or a.project != b.project:
                continue
            (pos if a.character == b.character else neg).append(float(similarity[i, j]))
    return _pair_metrics(pos, neg)


def detect(set_dir: Path, manifest: dict) -> tuple[list[Face], list[Image.Image], dict]:
    """Crop every face out of both sides of the set, padded as the probe pads."""
    from imgutils.detect import detect_faces

    faces: list[Face] = []
    crops: list[Image.Image] = []
    stats: dict[str, dict[str, int]] = {
        "sample": {"images": 0, "zero_faces": 0, "faces": 0},
        "reference": {"images": 0, "zero_faces": 0, "faces": 0},
    }

    def _take(
        project: str, role: str, character: str, rel: str, clip_uid: str | None = None
    ) -> None:
        image = Image.open(set_dir / rel).convert("RGB")
        boxes = detect_faces(image)
        stats[role]["images"] += 1
        stats[role]["faces"] += len(boxes)
        if not boxes:
            stats[role]["zero_faces"] += 1
        for (x0, y0, x1, y1), _label, _score in boxes:
            w, h = x1 - x0, y1 - y0
            box = (
                max(0, x0 - FACE_PAD * w),
                max(0, y0 - FACE_PAD * h),
                min(image.width, x1 + FACE_PAD * w),
                min(image.height, y1 + FACE_PAD * h),
            )
            crops.append(image.crop(tuple(int(v) for v in box)))
            faces.append(Face(project, role, character, rel, clip_uid))

    for project in manifest["projects"]:
        pid = project["project_id"]
        for reference in project["references"]:
            for rel in reference["paths"]:
                _take(pid, "reference", reference["name"], rel)
        for sample in project["samples"]:
            for rel in sample["paths"]:
                _take(
                    pid,
                    "sample",
                    sample["reference_name"],
                    rel,
                    sample.get("clip_uid")
                    or f"s{sample.get('scene_index')}c{sample.get('clip_index')}",
                )

    return faces, crops, stats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--set", type=Path, default=Path("outputs/face_continuity_set"))
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    manifest = json.loads((args.set / "manifest.json").read_text(encoding="utf-8"))
    faces, crops, det_stats = detect(args.set, manifest)

    n_samples = sum(1 for f in faces if f.role == "sample")
    n_refs = sum(1 for f in faces if f.role == "reference")
    print(f"source: {manifest.get('source')}")
    for role, s in det_stats.items():
        print(
            f"  {role:9} images={s['images']:4}  zero-face={s['zero_faces']:4}  "
            f"faces={s['faces']:4}"
        )
    if n_samples == 0 or n_refs == 0:
        print("\nNo faces on one side of the set — nothing to score.")
        return 1

    results = {
        "source": manifest.get("source"),
        "detector": det_stats,
        "sample_faces": n_samples,
        "reference_faces": n_refs,
        "models": {},
    }
    for model, (similarity, sec) in embed_all(crops).items():
        results["models"][model] = {
            "sec_per_face_cpu": round(sec, 4),
            "assignment": assignment_accuracy(faces, similarity),
            "sample_pairs": sample_pair_metrics(faces, similarity),
            "reference_pairs": reference_pair_metrics(faces, similarity),
        }

    print(
        f"\n{'model':12} {'1-NN assign':>12} {'acc':>6} | {'samplePair AUC':>14} {'TPR@5':>6} "
        f"| {'refPair AUC':>11} {'TPR@5':>6}"
    )
    for model, r in results["models"].items():
        a, sp, rp = r["assignment"], r["sample_pairs"], r["reference_pairs"]
        ratio = f"{a['hits']}/{a['total']}"
        print(
            f"{model:12} {ratio:>12} {str(a['accuracy']):>6} | "
            f"{str(sp.get('auc', '-')):>14} {str(sp.get('tpr_at_fpr5', '-')):>6} | "
            f"{str(rp.get('auc', '-')):>11} {str(rp.get('tpr_at_fpr5', '-')):>6}"
        )

    best = max(
        results["models"].items(),
        key=lambda kv: kv[1]["assignment"]["accuracy"] or 0.0,
    )
    accuracy = best[1]["assignment"]["accuracy"]
    if accuracy is None:
        print("\nNo scorable assignments — every project had fewer than 2 reference characters.")
        return 1

    # The verdict is driven by the WEAKEST (project, character) group, not the pooled
    # accuracy. Assignment has to work for every character in a project; a pooled figure
    # lets one over-represented easy character carry the headline, which on this corpus it
    # would — see `_breakdown`.
    assignment = best[1]["assignment"]
    weakest = assignment["weakest_group"]
    deciding = weakest[1]["accuracy"] if weakest else accuracy
    name, advice = verdict_for(deciding)
    results["verdict"] = {
        "model": best[0],
        "pooled_accuracy": accuracy,
        "deciding_accuracy": deciding,
        "deciding_group": weakest[0] if weakest else None,
        "verdict": name,
    }

    print("\nper (project, character) — the pooled number hides an unbalanced corpus:")
    for group, stats in assignment["per_group"].items():
        print(f"  {group:52} n={stats['n']:>3}  acc={stats['accuracy']}")
    by_clip = assignment["by_clip"]
    print(
        f"\n  clip-deduplicated: {by_clip['accuracy']} over {by_clip['n']} clips "
        f"(A/B/C/D frames of one clip are one moment, not four samples)"
    )

    print("\nVERDICT (pre-registered in VERDICTS, not chosen after the fact)")
    print(f"  best model:  {best[0]}")
    print(f"  pooled:      {accuracy:.3f} over {assignment['total']} faces")
    if weakest:
        print(f"  weakest group: {weakest[0]} at {deciding:.3f} (n={weakest[1]['n']}) <- decides")
    print(f"  {name}: {advice}")

    if by_clip["n"] < 20 or len(assignment["per_group"]) < 4:
        print(
            f"\n  ...on {by_clip['n']} independent clips across "
            f"{len(assignment['per_group'])} (project, character) groups. That is enough to\n"
            "  rank models against each other. It is NOT enough to ship assignment on, and\n"
            "  not enough to calibrate a false-positive rate (#870)."
        )

    out = args.out or args.set / "assignment_results.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
