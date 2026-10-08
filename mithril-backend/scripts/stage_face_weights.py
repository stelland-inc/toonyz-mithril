"""Stage the CCIP face-embedding weights onto the GPU box's EBS volume (#875 / #871).

`local_embeddings._load_backend()` never downloads — it reads
`<local_face_weights_dir>/<model name>/model_feat.onnx` and fails open if the file is not
there. This script is the one place that fetches it: the exact hub revision #875
measured, checked against the pinned SHA-256, written atomically.

Target EBS, not the instance store. `/mnt/scratch` is wiped on every stop/start (see
`bootstrap_gpu_box.sh`); the root volume survives it and is what an AMI snapshot
captures, so the weights come back with the box instead of being re-pulled. 150 MB, so
the 100 GB root has room.

    # on the box, once, before baking the AMI
    sudo mkdir -p /opt/mithril/face_weights && sudo chown "$USER" /opt/mithril/face_weights
    docker compose -f docker-compose.yml -f docker-compose.gpu.yml run --rm \\
        -v /opt/mithril/face_weights:/out gpu-worker-light-1 \\
        python -m scripts.stage_face_weights --out /out

Then set FACE_WEIGHTS_HOST=/opt/mithril/face_weights and
LOCAL_FACE_WEIGHTS_DIR=/models/face in .env. Idempotent: a staged file with the right hash
is left alone.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

from app.services.local_embeddings import (
    LOCAL_FACE_MODEL,
    LOCAL_FACE_MODEL_REVISION,
    LOCAL_FACE_MODEL_SHA256,
)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="local_face_weights_dir to stage into")
    args = parser.parse_args()

    if not LOCAL_FACE_MODEL:
        print("LOCAL_FACE_MODEL is unset — nothing to stage", file=sys.stderr)
        return 1
    repo, name = LOCAL_FACE_MODEL.split(":", 1)
    dest = args.out / name / "model_feat.onnx"

    if dest.is_file() and _sha256(dest) == LOCAL_FACE_MODEL_SHA256:
        print(f"already staged: {dest}")
        return 0

    from huggingface_hub import hf_hub_download

    cached = Path(hf_hub_download(repo, f"{name}/model_feat.onnx", revision=LOCAL_FACE_MODEL_REVISION))
    digest = _sha256(cached)
    if digest != LOCAL_FACE_MODEL_SHA256:
        print(f"hash mismatch for {repo}@{LOCAL_FACE_MODEL_REVISION}: got {digest}, "
              f"expected {LOCAL_FACE_MODEL_SHA256} — refusing to stage", file=sys.stderr)
        return 1

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".onnx.part")
    shutil.copyfile(cached, tmp)
    tmp.replace(dest)
    print(f"staged {dest} ({dest.stat().st_size / 1e6:.0f} MB, sha256 ok)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
