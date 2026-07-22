"""Perceptual-hash copy detection between a generated BG angle and its master frame (#629).

NOT WIRED INTO GENERATION YET — probe first (see scripts/probe_bg_depth_gate.py and the
grid-retry-gate lesson: a detector must be measured for false-positive rate on real slots
before it gates a paid regeneration). Fail-open: any decode error returns is_copy=False.

Uses a hand-rolled dHash (difference hash) instead of adding the `imagehash` dependency --
same algorithm, no new pip package. Similarity is 1 - (hamming_distance / bits).
"""

from dataclasses import dataclass

from PIL import Image

_HASH_SIZE = 8  # 8x9 luminance grid -> 64-bit hash


def _dhash(image_bytes: bytes) -> int:
    from io import BytesIO

    img = Image.open(BytesIO(image_bytes)).convert("L").resize(
        (_HASH_SIZE + 1, _HASH_SIZE), Image.LANCZOS
    )
    pixels = list(img.getdata())
    bits = 0
    for row in range(_HASH_SIZE):
        offset = row * (_HASH_SIZE + 1)
        for col in range(_HASH_SIZE):
            bits <<= 1
            if pixels[offset + col] > pixels[offset + col + 1]:
                bits |= 1
    return bits


def phash_similarity(image_a: bytes, image_b: bytes) -> float:
    """1.0 = identical dHash, 0.0 = maximally different (all 64 bits flipped)."""
    hash_a = _dhash(image_a)
    hash_b = _dhash(image_b)
    hamming = bin(hash_a ^ hash_b).count("1")
    return 1.0 - (hamming / (_HASH_SIZE * _HASH_SIZE))


@dataclass
class CopyVerdict:
    is_copy: bool
    similarity: float
    threshold: float


def check_copy(generated_bytes: bytes, master_bytes: bytes, threshold: float) -> CopyVerdict:
    """Fail-open: a decode error is treated as NOT a copy (similarity=0.0) so a corrupt
    master never blocks a generation."""
    try:
        similarity = phash_similarity(generated_bytes, master_bytes)
    except Exception:
        return CopyVerdict(is_copy=False, similarity=0.0, threshold=threshold)
    return CopyVerdict(is_copy=similarity >= threshold, similarity=similarity, threshold=threshold)
