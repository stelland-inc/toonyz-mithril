"""Standalone PIL test for _apply_mask_alpha (issue #218 PART A).

Verifies:
  1. A valid grayscale mask data URI becomes the crop's alpha channel
     (alpha matches the resized mask).
  2. A bad/empty mask returns the original bytes unchanged (no-regression fallback).

Run: python test_apply_mask_alpha.py
"""

import base64
import importlib.util
import io
import os
import sys
import types

from PIL import Image

# Load _apply_mask_alpha from the handler file WITHOUT importing the heavy
# app.* package tree (boto3/firebase/etc. are not needed for this pure-PIL test).
# We stub the handler module's top-level dependencies so importlib can exec it.
_HANDLER_PATH = os.path.join(
    os.path.dirname(__file__),
    "app", "workers", "handlers", "webtoon_bubble_detect_generation.py",
)


def _stub(name: str, **attrs) -> types.ModuleType:
    mod = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    sys.modules[name] = mod
    return mod


def _load_handler():
    _stub("app")
    _stub("app.config", get_settings=lambda: types.SimpleNamespace(gemini_api_key=""))
    _stub("app.core")
    _stub(
        "app.core.errors",
        ErrorCode=object,
        VideoJobError=Exception,
        classify_exception=lambda e: e,
    )
    _stub("app.core.retry", RetryState=object)
    _stub("app.core.state_machine", JobStateMachine=object)
    _stub("app.models")
    _stub("app.models.job", JobDocument=object, JobStatus=object)
    _stub("app.services")
    _stub("app.services.firestore", get_job_queue_service=lambda: None)
    _stub(
        "app.services.s3",
        download_image=None,
        get_bubble_crop_key=None,
        get_image_url=None,
        upload_image=None,
    )
    spec = importlib.util.spec_from_file_location("_wbdg", _HANDLER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_apply_mask_alpha = _load_handler()._apply_mask_alpha


def _make_rgba_crop(w: int, h: int) -> bytes:
    img = Image.new("RGBA", (w, h), (120, 200, 80, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_mask_data_uri(w: int, h: int, value: int) -> str:
    # Synthetic grayscale mask at a DIFFERENT size than the crop to exercise resize.
    mask = Image.new("L", (w, h), value)
    buf = io.BytesIO()
    mask.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def test_valid_mask_becomes_alpha():
    crop_w, crop_h = 40, 30
    crop_bytes = _make_rgba_crop(crop_w, crop_h)
    # Mask is 10x10 of constant value 128; should resize to 40x30 -> alpha ~128.
    mask_uri = _make_mask_data_uri(10, 10, 128)

    out = _apply_mask_alpha(crop_bytes, mask_uri, crop_w, crop_h)
    assert out != crop_bytes, "expected mask to alter the crop bytes"

    img = Image.open(io.BytesIO(out)).convert("RGBA")
    assert img.size == (crop_w, crop_h), f"unexpected size {img.size}"
    alpha = img.getchannel("A")
    # Constant mask -> constant alpha after bilinear resize.
    extrema = alpha.getextrema()
    assert extrema == (128, 128), f"alpha extrema {extrema} != (128, 128)"

    # RGB preserved.
    assert img.getpixel((0, 0))[:3] == (120, 200, 80)
    print("PASS: valid mask applied as soft alpha (extrema=128, RGB preserved)")


def test_gradient_mask_matches_resized_mask():
    crop_w, crop_h = 20, 20
    crop_bytes = _make_rgba_crop(crop_w, crop_h)

    # Build a horizontal gradient mask at crop size, embed as data URI.
    grad = Image.new("L", (crop_w, crop_h))
    for x in range(crop_w):
        for y in range(crop_h):
            grad.putpixel((x, y), int(255 * x / (crop_w - 1)))
    gbuf = io.BytesIO()
    grad.save(gbuf, format="PNG")
    mask_uri = "data:image/png;base64," + base64.b64encode(gbuf.getvalue()).decode("ascii")

    out = _apply_mask_alpha(crop_bytes, mask_uri, crop_w, crop_h)
    alpha = Image.open(io.BytesIO(out)).convert("RGBA").getchannel("A")
    # Same-size mask -> alpha equals mask exactly.
    assert list(alpha.getdata()) == list(grad.getdata()), "alpha channel does not match mask"
    print("PASS: gradient mask matches alpha channel exactly")


def test_bare_base64_accepted():
    crop_w, crop_h = 16, 16
    crop_bytes = _make_rgba_crop(crop_w, crop_h)
    mask = Image.new("L", (crop_w, crop_h), 200)
    mbuf = io.BytesIO()
    mask.save(mbuf, format="PNG")
    bare_b64 = base64.b64encode(mbuf.getvalue()).decode("ascii")  # no data: prefix

    out = _apply_mask_alpha(crop_bytes, bare_b64, crop_w, crop_h)
    alpha = Image.open(io.BytesIO(out)).convert("RGBA").getchannel("A")
    assert alpha.getextrema() == (200, 200)
    print("PASS: bare base64 (no data URI prefix) accepted")


def test_empty_and_bad_mask_fallback():
    crop_w, crop_h = 25, 25
    crop_bytes = _make_rgba_crop(crop_w, crop_h)

    # Empty / None
    assert _apply_mask_alpha(crop_bytes, "", crop_w, crop_h) == crop_bytes
    assert _apply_mask_alpha(crop_bytes, None, crop_w, crop_h) == crop_bytes
    # Bad base64
    assert _apply_mask_alpha(crop_bytes, "data:image/png;base64,!!!notb64!!!", crop_w, crop_h) == crop_bytes
    # data URI with no comma
    assert _apply_mask_alpha(crop_bytes, "data:image/png;base64", crop_w, crop_h) == crop_bytes
    print("PASS: empty/None/bad-base64/malformed mask returns original bytes (no regression)")


if __name__ == "__main__":
    test_valid_mask_becomes_alpha()
    test_gradient_mask_matches_resized_mask()
    test_bare_base64_accepted()
    test_empty_and_bad_mask_fallback()
    print("\nALL TESTS PASSED")
