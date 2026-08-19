"""Deterministic accept/reject check for the character-sheet head-crop repair pass.

Pure logic — no genai, no credits. The pass is an unverified image-to-image edit over a finished
sheet, and the flash "is a head visible" judge cannot police it: on identical input it called two
obvious face close-ups headless, and reported the v2 silhouette decapitated when the pixels say it
was untouched. So the guard is arithmetic instead.

The silhouette is the only near-solid-black figure on a sheet, which makes it findable without a
model: take the largest connected component of near-black pixels, then require that blob to still
be intact after the edit. A silhouette that lost its head loses roughly its top fifth.

Counting black pixels sheet-wide would NOT work: the repair legitimately deletes eleven heads of
dark hair, so the global count drops on a perfectly good edit. The count has to be scoped to the
silhouette's own bounding box.

No production edit has tripped this guard yet — v1 and v2 both left the silhouette at 100%. It is
insurance against a known-possible failure, not a fix for an observed one, and its threshold is
calibrated only against synthetic damage (tests/test_head_crop_guard.py).
"""

from __future__ import annotations

import io
from dataclasses import dataclass

import numpy as np
from PIL import Image

BLACK_MAX = 48          # a pixel is "black" when every channel is at or below this
MIN_BLOB_FRACTION = 0.002   # a silhouette smaller than this share of the sheet is not believable
SURVIVAL_RATIO = 0.85   # the blob must keep this share of its black pixels through the edit
_FLOOD_MAX_ITERS = 4000
_SEED_CANDIDATES = 8      # dense blocks tried as flood seeds; the largest resulting blob wins


@dataclass
class SilhouetteVerdict:
    ok: bool
    reason: str
    before_px: int = 0
    after_px: int = 0
    box: tuple[int, int, int, int] | None = None

    @property
    def ratio(self) -> float:
        return (self.after_px / self.before_px) if self.before_px else 0.0


def _black_mask(img: Image.Image) -> np.ndarray:
    arr = np.asarray(img.convert("RGB"), dtype=np.uint8)
    return arr.max(axis=2) <= BLACK_MAX


def _dilate(mask: np.ndarray) -> np.ndarray:
    """4-neighbour dilation via shifts — avoids a scipy dependency the backend does not carry."""
    out = mask.copy()
    out[1:, :] |= mask[:-1, :]
    out[:-1, :] |= mask[1:, :]
    out[:, 1:] |= mask[:, :-1]
    out[:, :-1] |= mask[:, 1:]
    return out


def _largest_blob(mask: np.ndarray) -> np.ndarray | None:
    """Return the biggest connected component of the black mask.

    Seeding on the single densest block is not enough: a solid 40x40 patch of dark hair is just
    as dense as the silhouette and can win on scan order, which made the guard protect the wrong
    blob entirely. So flood from several dense candidates and keep the largest result. Bounded at
    _SEED_CANDIDATES floods, and candidates already swallowed by an earlier blob are skipped.
    """
    if not mask.any():
        return None

    block = 32
    h, w = mask.shape
    ph, pw = (-h) % block, (-w) % block
    padded = np.pad(mask, ((0, ph), (0, pw)))
    dens = padded.reshape(padded.shape[0] // block, block, padded.shape[1] // block, block).sum(axis=(1, 3))

    order = np.argsort(dens, axis=None)[::-1][:_SEED_CANDIDATES]
    best: np.ndarray | None = None
    best_size = 0
    for flat in order:
        if dens.flat[flat] == 0:
            break
        by, bx = np.unravel_index(int(flat), dens.shape)
        window = mask[by * block:(by + 1) * block, bx * block:(bx + 1) * block]
        ys, xs = np.nonzero(window)
        if len(ys) == 0:
            continue
        seed_y, seed_x = by * block + ys[0], bx * block + xs[0]
        if best is not None and best[seed_y, seed_x]:
            continue  # this candidate is part of a component already measured

        blob = np.zeros_like(mask)
        blob[seed_y, seed_x] = True
        for _ in range(_FLOOD_MAX_ITERS):
            grown = _dilate(blob) & mask
            if np.array_equal(grown, blob):
                break
            blob = grown

        size = int(blob.sum())
        if size > best_size:
            best, best_size = blob, size
    return best


def _bbox(blob: np.ndarray) -> tuple[int, int, int, int]:
    ys, xs = np.nonzero(blob)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def check_silhouette_intact(before: bytes, after: bytes) -> SilhouetteVerdict:
    """Reject an edit that damaged the silhouette panel.

    Returns ok=True when the silhouette cannot be located at all — the guard's job is to catch a
    specific known regression, not to veto sheets whose layout it does not recognise. Callers that
    need the difference should read `reason`.
    """
    try:
        src = Image.open(io.BytesIO(before)).convert("RGB")
        dst = Image.open(io.BytesIO(after)).convert("RGB")
    except Exception as e:
        return SilhouetteVerdict(False, f"unreadable image: {type(e).__name__}")

    if src.size != dst.size:
        return SilhouetteVerdict(False, f"size changed {src.size} -> {dst.size}")

    blob = _largest_blob(_black_mask(src))
    if blob is None:
        return SilhouetteVerdict(True, "no black region found — nothing to protect")

    before_px = int(blob.sum())
    if before_px < MIN_BLOB_FRACTION * src.width * src.height:
        return SilhouetteVerdict(True, "no silhouette-sized black region — nothing to protect")

    x0, y0, x1, y1 = _bbox(blob)
    after_px = int(_black_mask(dst)[y0:y1, x0:x1].sum())

    verdict = SilhouetteVerdict(
        ok=after_px >= SURVIVAL_RATIO * before_px,
        reason="",
        before_px=before_px,
        after_px=after_px,
        box=(x0, y0, x1, y1),
    )
    verdict.reason = (
        f"silhouette kept {verdict.ratio:.0%} of its black pixels"
        if verdict.ok
        else f"silhouette lost {1 - verdict.ratio:.0%} of its black pixels (min {SURVIVAL_RATIO:.0%})"
    )
    return verdict
