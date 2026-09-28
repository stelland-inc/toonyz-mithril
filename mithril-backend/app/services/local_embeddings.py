"""Local (GPU-resident) face embeddings feeding WP4's identity/continuity evaluator
(#871, AWS GPU eval lane epic #877).

Same interface shape as `app/services/character_embeddings.py` (`embed_character_image` /
`embed_character_image_from_url`) so the two are swappable: `character_similarity.score()`
only cares that it received a `face_embedding` list, not which side produced it. Today the
Gemini API version is the one wired into `prop_design_judge.py`; this module exists so the
GPU evaluator lane can call a model that lives on the box instead of paying a per-check
Gemini API round trip on the hot path (#871's "independent payoff regardless of the grant").

#875 (WP3) picked the model: CCIP over deepghs anime-face-detector crops — see
`LOCAL_FACE_MODEL` below for why, and `scripts/probe_face_candidates.py` for the numbers.
`_load_backend()` is the single seam it plugs into, still unwired —
everything above it (the public functions, the fail-open contract, the byte-in/vector-out
shape) does not change when that happens.

Fails open (returns None) on any error, same contract as `character_embeddings.py`: no
model wired, a missing dependency, a corrupt image, or a real inference failure are all
"no signal", which `character_similarity.score()` already degrades gracefully from by
redistributing the face weight across the remaining features.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# #875 picked these (measured 2026-09-28, `scripts/probe_face_candidates.py`). ArcFace /
# InsightFace, the original shortlist, are out: InsightFace's weights are non-commercial
# only, and both are trained on photographs while our renders are anime art. CCIP is an
# anime *character* similarity model; its native difference metric is rank-identical to
# cosine over its features (Spearman 1.000), so `character_similarity`'s cosine face term
# consumes it unchanged. Same-project, same-style negatives: AUC 0.992, TPR 0.98 at 5% FPR.
# `_load_backend()` is still unwired — see its docstring.
LOCAL_FACE_DETECTOR = "deepghs/anime_face_detection:face_detect_v1.4_s"
LOCAL_FACE_MODEL: str | None = "deepghs/ccip_onnx:ccip-caformer-24-randaug-pruned"


def _load_backend():
    """Return a loaded local face-embedding backend, or raise if none is configured.

    Deliberately unimplemented until #875 names a model and its weights are staged on
    the GPU box (see the module docstring's cold-start note in #875 about baking a
    checkpoint into the AMI rather than pulling it per container start). Every caller
    below treats any exception here as "no signal" rather than a hard failure.

    Two methods are expected of whatever this returns:
      * `.embed(image_bytes) -> list[float]` — one face crop in, one vector out.
      * `.embed_faces(image_bytes, characters) -> dict[casefolded name, vector | None]`
        — a full frame plus who should be in it, detected and assigned per character.
        Optional: a backend without it degrades to "no signal" rather than to a
        frame-level embedding, see `embed_faces_from_url`.
    """
    raise NotImplementedError(
        "local face embedding backend not wired yet — pending #875 model selection"
    )


async def embed_face(image_bytes: bytes) -> list[float] | None:
    """Embed a character face crop. Returns None on any failure, including "no backend
    configured yet" — see the module docstring's fail-open contract."""
    if not image_bytes:
        return None
    try:
        backend = _load_backend()
    except Exception:
        logger.info("[LOCAL-EMBEDDINGS] no local face backend configured (pending #875)")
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
    the model, so nothing here guesses at it.

    Deliberately does NOT fall back to `embed_face` on the whole frame when the backend
    cannot do per-character assignment — that fallback is the bug this function exists
    to prevent. No backend, no assignment support, or any failure all return all-None.
    """
    empty: dict[str, list[float] | None] = {name.casefold(): None for name in characters}
    if not url or not characters:
        return empty

    try:
        backend = _load_backend()
    except Exception:
        logger.info("[LOCAL-EMBEDDINGS] no local face backend configured (pending #875)")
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
