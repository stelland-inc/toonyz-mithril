"""Local (GPU-resident) face embeddings feeding WP4's identity/continuity evaluator
(#871, AWS GPU eval lane epic #877).

Same interface shape as `app/services/character_embeddings.py` (`embed_character_image` /
`embed_character_image_from_url`) so the two are swappable: `character_similarity.score()`
only cares that it received a `face_embedding` list, not which side produced it. Today the
Gemini API version is the one wired into `prop_design_judge.py`; this module exists so the
GPU evaluator lane can call a model that lives on the box instead of paying a per-check
Gemini API round trip on the hot path (#871's "independent payoff regardless of the grant").

#875 (WP3) picked the *verification* model: CCIP over deepghs anime-face-detector crops.
It did **not** settle the assignment model — CCIP is at chance on the cross-generation
test, which is the one `embed_faces_from_url` needs. See `LOCAL_FACE_MODEL` below for both
numbers and `scripts/probe_face_candidates.py` for how they were taken. `_load_backend()`
is the single seam a model plugs into. It loads CCIP for `.embed` (crop in, vector out)
and deliberately nothing for `.embed_faces`, so `embed_faces_from_url` still returns
all-None — the correct answer until assignment is measured.

Fails open (returns None) on any error, same contract as `character_embeddings.py`: no
model wired, a missing dependency, a corrupt image, or a real inference failure are all
"no signal", which `character_similarity.score()` already degrades gracefully from by
redistributing the face weight across the remaining features.
"""

from __future__ import annotations

import functools
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# #875 picked these (measured 2026-09-28, `scripts/probe_face_candidates.py`, raw numbers
# in its `probe_results.json`). ArcFace / InsightFace, the original shortlist, are out:
# InsightFace's weights are non-commercial only, and both are trained on photographs while
# our renders are anime art — a photo detector finds no face in a render, and this module
# would then report "no signal" for every frame forever, which reads as "no continuity
# problems".
#
# CCIP is an anime *character* similarity model. Its native difference metric and plain
# cosine over its features rank pairs identically (every metric in the probe matches to
# 3 dp; the probe also prints their Spearman correlation), so `character_similarity`'s
# cosine face term consumes it unchanged — #871's "the scorer needs zero changes" holds.
#
# Two results, and they disagree. Quoting only the first one is how this slot gets
# mistaken for solved:
#
#   same-project, same-style negatives    AUC 0.992   TPR 0.98 @ 5% FPR   <- CCIP best
#   cross-generation (the deciding test)  AUC 0.526   TPR 0.00 @ 5% FPR   <- CCIP LAST
#                                         1-NN assignment 16/38 = 42%
#
# Cross-generation is two independent generations of one character, which is what
# render-vs-render comparison actually is. There CLIP (AUC 0.724, 1-NN 28/38) and DINOv2
# (AUC 0.660, 1-NN 30/38) both beat CCIP, and none of the three clears a usable bar.
#
# Consequences, both open:
#   * `embed_faces_from_url`'s face-to-name assignment IS the 1-NN column, and the master
#     sheet is a separate generation from the render. CCIP at 42% would name faces wrong
#     more often than right — the exact failure that docstring exists to prevent. Do not
#     build assignment on CCIP without re-measuring; verification and assignment may want
#     different models behind this one seam.
#   * Neither probe test is WP4's real comparison (consecutive rendered clips of one
#     scene). That set does not exist yet and should be built from completed video jobs
#     before this slot is called measured.
#
# `_load_backend()` wires CCIP for `.embed` only — see its docstring. The detector is not
# loaded: nothing calls it until `.embed_faces` exists.
LOCAL_FACE_DETECTOR = "deepghs/anime_face_detection:face_detect_v1.4_s"
LOCAL_FACE_MODEL: str | None = "deepghs/ccip_onnx:ccip-caformer-24-randaug-pruned"

# The exact bytes #875 measured. `scripts/stage_face_weights.py` downloads this revision
# and refuses a file whose hash differs, so a re-staged box cannot silently run a model
# the numbers above were never taken on.
LOCAL_FACE_MODEL_REVISION = "eb2acdd29af1703388d3d0c04221add322bc9110"
LOCAL_FACE_MODEL_SHA256 = "4ea118d16496274f4f6e08d3afc768cc592389e8f7f32f8732ce2215c228ac5f"

# CCIP's preprocessing, copied from dghs-imgutils `metrics/ccip.py` rather than imported
# (its numpy<2 pin has no py3.13 wheel). Square resize with no aspect-preserving pad, CLIP
# mean/std. Change any of these and the vectors stop matching what the probe scored.
_CCIP_SIZE = 384
_CCIP_MEAN = (0.48145466, 0.4578275, 0.40821073)
_CCIP_STD = (0.26862954, 0.26130258, 0.27577711)


def local_face_weights_path() -> Path | None:
    """Where the staged CCIP feature model lives, or None if nothing is configured.

    `<local_face_weights_dir>/<model name>/model_feat.onnx` — the model name is the part
    of `LOCAL_FACE_MODEL` after the colon, the same subpath the hub repo uses, so the
    staging script and this loader cannot disagree about layout.
    """
    if not LOCAL_FACE_MODEL:
        return None
    from app.config import get_settings

    root = get_settings().local_face_weights_dir
    if not root:
        return None
    return Path(root) / LOCAL_FACE_MODEL.split(":", 1)[1] / "model_feat.onnx"


def _ccip_preprocess(image_bytes: bytes):
    import io

    import numpy as np
    from PIL import Image

    image = Image.open(io.BytesIO(image_bytes))
    # Transparent crops composite onto white, as imgutils' `load_image` does. Converting
    # straight to RGB instead turns transparent pixels black — a different input.
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        image = Image.new("RGBA", rgba.size, "white")
        image.paste(rgba, (0, 0), mask=rgba)
    image = image.convert("RGB").resize((_CCIP_SIZE, _CCIP_SIZE), resample=Image.BILINEAR)

    data = np.asarray(image, dtype=np.float32).transpose(2, 0, 1) / 255.0
    mean = np.asarray(_CCIP_MEAN, dtype=np.float32)[:, None, None]
    std = np.asarray(_CCIP_STD, dtype=np.float32)[:, None, None]
    return ((data - mean) / std)[None].astype(np.float32)


class CcipBackend:
    """CCIP feature extraction over raw onnxruntime. `.embed` only — no `.embed_faces`,
    on purpose (see `_load_backend`)."""

    def __init__(self, session) -> None:
        self._session = session
        self._input = session.get_inputs()[0].name

    def embed(self, image_bytes: bytes) -> list[float]:
        (features,) = self._session.run(["output"], {self._input: _ccip_preprocess(image_bytes)})
        return features[0].astype(float).tolist()


@functools.lru_cache(maxsize=1)
def _open_ccip(path: str) -> CcipBackend:
    import onnxruntime as ort

    # CUDA when the image has it, CPU otherwise — CCIP is 0.5 s/face on a laptop CPU, so
    # a missing CUDA provider costs throughput, not correctness.
    # Dockerfile.gpu's `-runtime` base ships no cuDNN; the torch cu128 wheel brings it as
    # nvidia-* pip packages, and this points onnxruntime at those.
    if hasattr(ort, "preload_dlls"):
        try:
            ort.preload_dlls()
        except Exception:
            logger.info("[LOCAL-EMBEDDINGS] onnxruntime preload_dlls failed", exc_info=True)
    available = set(ort.get_available_providers())
    providers = [p for p in ("CUDAExecutionProvider", "CPUExecutionProvider") if p in available]
    session = ort.InferenceSession(path, providers=providers)
    logger.info("[LOCAL-EMBEDDINGS] loaded CCIP from %s on %s", path, session.get_providers())
    return CcipBackend(session)


def _load_backend():
    """Return the loaded local face-embedding backend, or raise if none is available.

    Loads CCIP from staged weights (`settings.local_face_weights_dir`), once per process.
    Never downloads: weights are staged onto EBS ahead of time by
    `scripts/stage_face_weights.py` and baked into the AMI, not pulled per container
    start. Unset directory, missing file, or no onnxruntime all raise, and every caller
    below treats any exception here as "no signal" rather than a hard failure. A failed
    load is not cached, so staging the weights later takes effect without a restart.

    Two methods are expected of whatever this returns:
      * `.embed(image_bytes) -> list[float]` — one face crop in, one vector out.
      * `.embed_faces(image_bytes, characters) -> dict[casefolded name, vector | None]`
        — a full frame plus who should be in it, detected and assigned per character.
        Optional: a backend without it degrades to "no signal" rather than to a
        frame-level embedding, see `embed_faces_from_url`.

    `CcipBackend` has no `.embed_faces`. The character-to-face assignment rule (token
    match against the master sheet vs a positional heuristic) is still open, and CCIP's
    1-NN assignment on the cross-generation test is 42% — see `LOCAL_FACE_MODEL`.
    """
    path = local_face_weights_path()
    if path is None:
        raise RuntimeError("local_face_weights_dir is not set — CCIP weights not staged")
    if not path.is_file():
        raise FileNotFoundError(f"CCIP weights not staged at {path}")
    return _open_ccip(str(path))


async def embed_face(image_bytes: bytes) -> list[float] | None:
    """Embed a character face crop. Returns None on any failure, including "no backend
    configured yet" — see the module docstring's fail-open contract."""
    if not image_bytes:
        return None
    try:
        backend = _load_backend()
    except Exception as exc:
        logger.info("[LOCAL-EMBEDDINGS] no local face backend available: %s", exc)
        return None

    try:
        import asyncio

        return await asyncio.to_thread(backend.embed, image_bytes)
    except Exception:
        logger.warning("[LOCAL-EMBEDDINGS] failed to embed face crop", exc_info=True)
        return None


async def embed_face_from_url(url: str) -> list[float] | None:
    """Download and embed a character face crop by S3/CDN URL. Returns None on any
    failure, mirroring `character_embeddings.embed_character_image_from_url`."""
    if not url:
        return None
    try:
        from app.services.s3 import download_image

        image_bytes = await download_image(url)
    except Exception:
        logger.warning("[LOCAL-EMBEDDINGS] failed to download image %s", url[:80], exc_info=True)
        return None
    return await embed_face(image_bytes)


async def embed_faces_from_url(
    url: str, characters: list[str]
) -> dict[str, list[float] | None]:
    """Embed one face per named character in a rendered frame.

    Returns a dict keyed by **casefolded character name**, matching how
    `identity_continuity.py` compares names. A character with no resolvable face maps
    to None rather than being omitted, so callers see "asked, got nothing" distinctly
    from "never asked".

    This is the per-character seam, and it exists because the frame-level shortcut is
    wrong in a way that is invisible once it ships: embedding the whole frame and
    reusing that one vector for every character in it produces N identical scores
    wearing N different names, which inflates both halves of #870's false-positive
    ratio — the number the whole GPU eval lane is gated on.

    The hard part is not detection, it is **assignment**: a detector returns N unlabeled
    faces, and deciding which one is "Elena" needs a per-character reference embedding
    (the character sheet / master image, the same operand `character_similarity.score()`
    calls `master`) or a positional heuristic. That choice belongs to #875 along with
    the model, so nothing here guesses at it. The shipped `CcipBackend` has no
    `.embed_faces`, so today this always returns all-None.

    Deliberately does NOT fall back to `embed_face` on the whole frame when the backend
    cannot do per-character assignment — that fallback is the bug this function exists
    to prevent. No backend, no assignment support, or any failure all return all-None.
    """
    empty: dict[str, list[float] | None] = {name.casefold(): None for name in characters}
    if not url or not characters:
        return empty

    try:
        backend = _load_backend()
    except Exception as exc:
        logger.info("[LOCAL-EMBEDDINGS] no local face backend available: %s", exc)
        return empty

    embed_faces = getattr(backend, "embed_faces", None)
    if embed_faces is None:
        logger.warning(
            "[LOCAL-EMBEDDINGS] backend %s cannot assign faces to characters; "
            "refusing to fall back to a frame-level embedding",
            type(backend).__name__,
        )
        return empty

    try:
        from app.services.s3 import download_image

        image_bytes = await download_image(url)
    except Exception:
        logger.warning("[LOCAL-EMBEDDINGS] failed to download image %s", url[:80], exc_info=True)
        return empty

    try:
        import asyncio

        resolved = await asyncio.to_thread(embed_faces, image_bytes, characters)
    except Exception:
        logger.warning("[LOCAL-EMBEDDINGS] failed to embed faces", exc_info=True)
        return empty

    return {name: (resolved or {}).get(name) for name in empty}
