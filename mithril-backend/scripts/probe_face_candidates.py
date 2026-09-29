"""#875 (WP3) — pick the face-identity model for WP4 (#871) on our own art, not on photos.

The #875 table shortlisted "ArcFace, InsightFace" for the face slot. Both are ruled out
before any number is taken:

* **Licence.** InsightFace's pretrained weights (buffalo_l and the rest of its model zoo)
  are "for non-commercial research only". The library is MIT; the weights are not. An
  evaluator inside a commercial pipeline is commercial use.
* **Domain.** ArcFace is trained on photographs of real faces and its detectors (RetinaFace
  / SCRFD) are too. Mithril renders are 2D anime/webtoon art ("2020 JAPANESE ANIME, PASTEL
  COLORS" is written on the sheets themselves). A photo-face detector that finds no face
  returns no signal, and `local_embeddings` then correctly reports "no signal" — for every
  frame, forever, which reads as "no continuity problems".

So the candidates here are anime-domain or domain-agnostic, all licence-clean:

    detector   deepghs anime face detection (YOLO, MIT) via dghs-imgutils `detect_faces`
    ccip       deepghs CCIP — contrastive anime *character* similarity (OpenRAIL). Scored
               twice: its native learned difference metric, and plain cosine over its
               features, because `character_similarity._face_feature_score` is cosine and
               #871 promised the scorer needs zero changes.
    dinov2     facebook/dinov2-base CLS token (Apache-2.0), cosine
    clip       openai/clip-vit-base-patch16 image embedding (MIT), cosine

All embedders see the same detector crops, so detection is held constant across them.

TWO TESTS
---------
1. **Same-project** (`build_face_identity_set.py`). Positives: two faces of one character.
   Negatives: faces of two *different characters in the same project* — same art style,
   which is the only negative WP4 ever meets (`identity_continuity.py` compares shots
   within one scene). Most positives here are views off one master sheet, i.e. one
   generation, so they are easier than production. Reported, but not the deciding number.
2. **Cross-generation.** Two IPs were each generated twice, in separate projects, months
   apart: same character, independent generations, possibly drifted styles. That is the
   render-vs-render comparison continuity actually makes, and the drift it exists to
   catch. `SERIES_GROUPS` below names them by hand — name matching across projects is not
   safe in general (#827: no token↔master join exists). Leon is excluded: one project has
   him as a child, the other as an adult, and "same identity" is not the right label there.

Metrics: ROC AUC, TPR at 5% FPR (the operating point — #870 caps FP at 15% of verdicts, and
most pairs are true continuations, so the per-pair FPR has to sit well under that), and
1-NN assignment accuracy — which of the other project's characters is this face? — the
exact face-to-name assignment problem #871 left open.

CPU is fine: these are small models and the question is accuracy. Needs a venv with
dghs-imgutils (its numpy<2 pin has no py3.13 wheel; `pip install --no-deps dghs-imgutils`
then its runtime deps works), torch, transformers, scikit-learn, scipy.

    python -m scripts.probe_face_candidates --set outputs/face_identity_set
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001 - best effort, never fatal
        pass

# project_id -> {identity key: substring that must appear in the casefolded name}
SERIES_GROUPS: list[dict[str, dict[str, str]]] = [
    {  # 이번생 — same IP, two projects (see setup_series_identity_demo.py)
        "OUyVC8Q73uNAaJJqczz2": {"elisa": "elisa", "william": "william"},
        "eUCJRyDwDHS0ozuoeeg0": {"elisa": "elisa", "william": "william"},
    },
    {
        "THXqfSVnACGNJ8CKn8pA": {"minhee": "minhee", "eunju": "eunju",
                                 "yoonjae": "yoonjae", "sua": "sua_"},
        "WD18kzSA6MX7MaqweDXM": {"minhee": "minhee", "eunju": "eunju",
                                 "yoonjae": "yoonjae", "sua": "sua_"},
    },
]

FACE_PAD = 0.25  # fraction of box size added on each side: hairline + jaw carry identity


@dataclass
class Face:
    project: str
    character: str
    image: str
    crop: Image.Image


def detect(set_dir: Path, manifest: dict) -> tuple[list[Face], dict]:
    from imgutils.detect import detect_faces

    faces: list[Face] = []
    per_kind: dict[str, list[int]] = defaultdict(list)
    for p in manifest["projects"]:
        for c in p["characters"]:
            for img in c["images"]:
                im = Image.open(set_dir / img["path"]).convert("RGB")
                boxes = detect_faces(im)
                per_kind[img["kind"]].append(len(boxes))
                for (x0, y0, x1, y1), _label, _score in boxes:
                    w, h = x1 - x0, y1 - y0
                    box = (max(0, x0 - FACE_PAD * w), max(0, y0 - FACE_PAD * h),
                           min(im.width, x1 + FACE_PAD * w), min(im.height, y1 + FACE_PAD * h))
                    faces.append(Face(p["project_id"], c["character_id"], img["path"],
                                      im.crop(tuple(int(v) for v in box))))
    stats = {k: {"images": len(v), "zero_faces": sum(1 for n in v if n == 0),
                 "mean_faces": round(float(np.mean(v)), 2)} for k, v in per_kind.items()}
    return faces, stats


# ---- embedders: each returns (features [N, D], similarity matrix [N, N], sec/face) ----

def _cos_matrix(x: np.ndarray) -> np.ndarray:
    x = x / np.linalg.norm(x, axis=1, keepdims=True).clip(min=1e-8)
    return x @ x.T


def embed_ccip(crops):
    from imgutils.metrics import ccip_batch_differences, ccip_extract_feature

    t = time.perf_counter()
    feats = np.stack([ccip_extract_feature(c) for c in crops])
    sec = (time.perf_counter() - t) / len(crops)
    return {
        "ccip_native": (-ccip_batch_differences(list(feats)), sec),
        "ccip_cosine": (_cos_matrix(feats), sec),
    }


def _hf_embed(crops, model_id, kind):
    import torch
    from transformers import AutoImageProcessor, AutoModel, CLIPModel

    proc = AutoImageProcessor.from_pretrained(model_id)
    model = (CLIPModel if kind == "clip" else AutoModel).from_pretrained(model_id).eval()
    out = []
    t = time.perf_counter()
    with torch.no_grad():
        for i in range(0, len(crops), 16):
            batch = proc(images=crops[i:i + 16], return_tensors="pt")
            if kind == "clip":
                v = model.get_image_features(**batch)
                v = v if isinstance(v, torch.Tensor) else v.pooler_output
            else:
                v = model(**batch).pooler_output
            out.append(v.float().numpy())
    sec = (time.perf_counter() - t) / len(crops)
    return _cos_matrix(np.concatenate(out)), sec


def embed_all(crops) -> dict[str, tuple[np.ndarray, float]]:
    sims = embed_ccip(crops)
    sims["dinov2"] = _hf_embed(crops, "facebook/dinov2-base", "dinov2")
    sims["clip"] = _hf_embed(crops, "openai/clip-vit-base-patch16", "clip")
    return sims


def ccip_metric_agreement(sims: dict[str, tuple[np.ndarray, float]]) -> float | None:
    """Spearman between CCIP's native difference metric and cosine over its features.

    `local_embeddings.LOCAL_FACE_MODEL` justifies feeding CCIP straight into
    `character_similarity`'s cosine face term by claiming the two rank pairs identically.
    Matching AUCs are consistent with that but do not state it, so the probe computes the
    claim it is cited for. Off-diagonal upper triangle only — the diagonal is self-pairs.
    """
    from scipy.stats import spearmanr

    native, cosine = sims["ccip_native"][0], sims["ccip_cosine"][0]
    iu = np.triu_indices_from(native, k=1)
    return round(float(spearmanr(native[iu], cosine[iu]).statistic), 4)


# ---- metrics ----

def _pair_metrics(pos: list[float], neg: list[float]) -> dict:
    from sklearn.metrics import roc_auc_score, roc_curve

    if not pos or not neg:
        return {"n_pos": len(pos), "n_neg": len(neg)}
    y = [1] * len(pos) + [0] * len(neg)
    s = pos + neg
    fpr, tpr, _ = roc_curve(y, s)
    return {
        "n_pos": len(pos), "n_neg": len(neg),
        "auc": round(float(roc_auc_score(y, s)), 3),
        "tpr_at_fpr5": round(float(np.interp(0.05, fpr, tpr)), 3),
    }


def same_project(faces: list[Face], sim: np.ndarray) -> dict:
    same_img, cross_img, neg = [], [], []
    for i, j in itertools.combinations(range(len(faces)), 2):
        a, b = faces[i], faces[j]
        if a.project != b.project:
            continue
        if a.character == b.character:
            (same_img if a.image == b.image else cross_img).append(float(sim[i, j]))
        else:
            neg.append(float(sim[i, j]))
    return {"all_pos": _pair_metrics(same_img + cross_img, neg),
            "cross_image_pos": _pair_metrics(cross_img, neg)}


def _series_key(face: Face, names: dict[str, str]) -> str | None:
    table = next((g[face.project] for g in SERIES_GROUPS if face.project in g), None)
    if table is None:
        return None
    name = names[(face.project, face.character)].casefold()
    hits = [k for k, needle in table.items() if needle in name]
    return hits[0] if len(hits) == 1 else None


def cross_generation(faces: list[Face], sim: np.ndarray, names) -> dict:
    keyed = [(i, _series_key(f, names)) for i, f in enumerate(faces)]
    keyed = [(i, k) for i, k in keyed if k]
    pos, neg = [], []
    for (i, ki), (j, kj) in itertools.combinations(keyed, 2):
        pi, pj = faces[i].project, faces[j].project
        same_group = any(pi in g and pj in g for g in SERIES_GROUPS)
        if pi == pj or not same_group:
            continue
        (pos if ki == kj else neg).append(float(sim[i, j]))

    # 1-NN assignment: each face vs the OTHER project's faces of the same series. Mean
    # similarity per candidate identity, argmax. This is the face-to-name problem #871
    # left open, with the other generation playing the reference sheet.
    hits = total = 0
    for i, ki in keyed:
        per_key: dict[str, list[float]] = defaultdict(list)
        for j, kj in keyed:
            if faces[j].project != faces[i].project and any(
                faces[i].project in g and faces[j].project in g for g in SERIES_GROUPS
            ):
                per_key[kj].append(float(sim[i, j]))
        if ki in per_key and len(per_key) > 1:
            total += 1
            hits += max(per_key, key=lambda k: np.mean(per_key[k])) == ki
    return {**_pair_metrics(pos, neg),
            "nn_assign": f"{hits}/{total}", "nn_acc": round(hits / total, 3) if total else None}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--set", type=Path, default=Path("outputs/face_identity_set"))
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    manifest = json.loads((args.set / "manifest.json").read_text(encoding="utf-8"))
    names = {(p["project_id"], c["character_id"]): c["name"]
             for p in manifest["projects"] for c in p["characters"]}

    t = time.perf_counter()
    faces, det_stats = detect(args.set, manifest)
    print(f"detector: {len(faces)} faces in {time.perf_counter() - t:.1f}s")
    for kind, s in det_stats.items():
        print(f"  {kind:13} images={s['images']:3}  zero-face={s['zero_faces']:3}  "
              f"mean faces/image={s['mean_faces']}")

    results = {"detector": det_stats, "faces": len(faces), "models": {}}
    sims = embed_all([f.crop for f in faces])
    results["ccip_native_vs_cosine_spearman"] = ccip_metric_agreement(sims)
    for model, (sim, sec) in sims.items():
        results["models"][model] = {
            "sec_per_face_cpu": round(sec, 4),
            "same_project": same_project(faces, sim),
            "cross_generation": cross_generation(faces, sim, names),
        }

    print(f"\n{'model':12} {'CPU s/face':>10} | {'same-proj AUC':>13} {'xImg AUC':>8} "
          f"{'TPR@5':>6} | {'xGen AUC':>8} {'TPR@5':>6} {'1-NN':>9}  (pos/neg)")
    for model, r in results["models"].items():
        sp, spx, xg = r["same_project"]["all_pos"], r["same_project"]["cross_image_pos"], \
            r["cross_generation"]
        print(f"{model:12} {r['sec_per_face_cpu']:>10} | {sp.get('auc', '-'):>13} "
              f"{spx.get('auc', '-'):>8} {sp.get('tpr_at_fpr5', '-'):>6} | "
              f"{xg.get('auc', '-'):>8} {xg.get('tpr_at_fpr5', '-'):>6} {xg['nn_assign']:>9}  "
              f"sp {sp['n_pos']}/{sp['n_neg']}  xg {xg['n_pos']}/{xg['n_neg']}")

    print(f"\nccip native-vs-cosine Spearman: {results['ccip_native_vs_cosine_spearman']} "
          f"(1.000 = cosine is a drop-in for CCIP's own metric)")
    print("xGen is the deciding column — it is the render-vs-render comparison WP4 makes.")

    out = args.out or args.set / "probe_results.json"
    out.write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
