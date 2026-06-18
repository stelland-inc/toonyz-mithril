"""Eyeball the bubble matte on a REAL bubble crop (not synthetic).

Standalone manual script (run directly, not via pytest). Feeds an image through
the exact pipeline path the worker uses (`_crop_png` -> `_build_bubble_matte`)
and writes artifacts you can open:

  <stem>.matte.png     - the raw alpha matte (white = kept)
  <stem>.cropped.png   - the RGBA output the worker would upload (transparent bg)
  <stem>.preview.png   - that output composited over a checkerboard, so the
                         transparency is visible at a glance

Usage:
  python tests/test_irregular_bubble_matte.py [IMAGE_PATH] [--kind speech|thought|narration]

Defaults to references/feedback/irregular-bubble-1.png and kind=thought.
The generated *.matte/*.cropped/*.preview PNGs are gitignored.
"""

import argparse
import os
import sys

from PIL import Image

_BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _BACKEND_ROOT)

from app.workers.handlers.webtoon_bubble_detect_generation import (  # noqa: E402
    _build_bubble_matte,
    _crop_png,
)

_DEFAULT_IMG = os.path.join(
    _BACKEND_ROOT, "..", "references", "feedback", "irregular-bubble-1.png",
)


def _checkerboard(size, tile=16):
    """Grey checkerboard so transparent regions are obvious in the preview."""
    w, h = size
    bg = Image.new("RGB", (w, h), (255, 255, 255))
    px = bg.load()
    for y in range(h):
        for x in range(w):
            if ((x // tile) + (y // tile)) % 2 == 0:
                px[x, y] = (200, 200, 200)
    return bg


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("image", nargs="?", default=_DEFAULT_IMG)
    ap.add_argument("--kind", default="thought",
                    choices=["speech", "thought", "narration"])
    args = ap.parse_args()

    img_path = os.path.abspath(args.image)
    if not os.path.exists(img_path):
        print(f"ERROR: image not found: {img_path}")
        return 1

    with open(img_path, "rb") as f:
        raw = f.read()

    src = Image.open(img_path).convert("RGBA")
    w, h = src.size
    stem = os.path.splitext(img_path)[0]
    print(f"input: {img_path}  ({w}x{h}, kind={args.kind})")

    # 1) Raw matte for inspection.
    matte = _build_bubble_matte(src)
    if matte is None:
        print("matte: None  -> pipeline would fall back to an OPAQUE rectangle")
        print("       (no transparency; surrounding art would be pasted as-is)")
    else:
        coverage = matte.histogram()[255] / float(w * h)
        matte.save(f"{stem}.matte.png")
        print(f"matte: coverage={coverage:.3f}  saved {stem}.matte.png")

    # 2) Exact bytes the worker would upload (full-image bbox = the crop itself).
    bbox = {"x": 0, "y": 0, "w": w, "h": h}
    out_bytes = _crop_png(raw, bbox, args.kind)
    with open(f"{stem}.cropped.png", "wb") as f:
        f.write(out_bytes)
    out = Image.open(f"{stem}.cropped.png").convert("RGBA")
    print(f"crop : saved {stem}.cropped.png  (mode={out.mode}, has alpha)")

    # 3) Composite over a checkerboard so the kept region is obvious.
    board = _checkerboard(out.size)
    board.paste(out, (0, 0), out)
    board.save(f"{stem}.preview.png")
    print(f"prev : saved {stem}.preview.png  (open this to eyeball the cutout)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
