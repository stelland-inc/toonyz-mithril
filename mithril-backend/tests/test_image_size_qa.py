"""Unit tests for the ImageGenerator size/aspect-ratio QA check (#663, Gate 9)."""

import io

from PIL import Image

from app.core.image_size_qa import (
    build_image_size_qa_report,
    evaluate_image_size_qa,
    repair_image_to_aspect_ratio,
)


def _png_bytes(width: int, height: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color="white").save(buf, format="PNG")
    return buf.getvalue()


def test_matching_16_9_pass() -> None:
    item = evaluate_image_size_qa(_png_bytes(1920, 1080), "16:9")
    assert item.status == "pass"


def test_matching_9_16_pass() -> None:
    item = evaluate_image_size_qa(_png_bytes(1080, 1920), "9:16")
    assert item.status == "pass"


def test_matching_1_1_pass() -> None:
    item = evaluate_image_size_qa(_png_bytes(1024, 1024), "1:1")
    assert item.status == "pass"


def test_mismatched_ratio_fail() -> None:
    item = evaluate_image_size_qa(_png_bytes(1024, 1024), "16:9")
    assert item.status == "fail"
    assert item.metrics["deviation_pct"] > 2.0


def test_within_tolerance_pass() -> None:
    # 1918x1080 is within the ~2% rounding tolerance of 16:9.
    item = evaluate_image_size_qa(_png_bytes(1918, 1080), "16:9")
    assert item.status == "pass"


def test_unrecognized_aspect_ratio_not_applicable() -> None:
    item = evaluate_image_size_qa(_png_bytes(1024, 1024), "4:3")
    assert item.status == "not_applicable"


def test_missing_aspect_ratio_not_applicable() -> None:
    item = evaluate_image_size_qa(_png_bytes(1024, 1024), None)
    assert item.status == "not_applicable"


def test_undecodable_bytes_fail() -> None:
    item = evaluate_image_size_qa(b"not an image", "16:9")
    assert item.status == "fail"
    assert "error" in item.metrics


def test_build_report_pass() -> None:
    report = build_image_size_qa_report("job1", _png_bytes(1920, 1080), "16:9")
    assert report["overall_pass"] is True
    assert report["items"][0]["item"] == "image_size_aspect_ratio"


def test_build_report_fail_still_never_raises() -> None:
    report = build_image_size_qa_report("job1", b"garbage", "16:9")
    assert report["overall_pass"] is False


# ---------------------------------------------------------------------------
# Repair-in-code: center-crop to aspect ratio (#663)
# ---------------------------------------------------------------------------


def _dims(image_bytes: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(image_bytes)) as img:
        return img.size


def test_repair_crops_too_wide_to_16_9() -> None:
    # 1080x1080 requested as 16:9 -> crop height stays, width kept, height cropped
    new_bytes, record = repair_image_to_aspect_ratio(_png_bytes(1080, 1080), "16:9")
    assert record is not None
    w, h = _dims(new_bytes)
    assert abs(w / h - 16 / 9) / (16 / 9) <= 0.02
    assert w == 1080  # wider axis kept, height cropped down
    assert record["method"] == "center_crop"
    assert record["old"] == [1080, 1080]


def test_repair_crops_too_tall_to_9_16() -> None:
    new_bytes, record = repair_image_to_aspect_ratio(_png_bytes(1080, 1080), "9:16")
    assert record is not None
    w, h = _dims(new_bytes)
    assert abs(w / h - 9 / 16) / (9 / 16) <= 0.02


def test_repair_noop_when_already_on_spec() -> None:
    original = _png_bytes(1920, 1080)
    new_bytes, record = repair_image_to_aspect_ratio(original, "16:9")
    assert record is None
    assert new_bytes is original


def test_repair_noop_on_unrecognized_ratio() -> None:
    original = _png_bytes(1024, 1024)
    new_bytes, record = repair_image_to_aspect_ratio(original, "4:3")
    assert record is None
    assert new_bytes is original


def test_repair_never_raises_on_garbage() -> None:
    new_bytes, record = repair_image_to_aspect_ratio(b"garbage", "16:9")
    assert record is None
    assert new_bytes == b"garbage"


def test_repair_then_check_passes() -> None:
    new_bytes, _ = repair_image_to_aspect_ratio(_png_bytes(1080, 1080), "16:9")
    item = evaluate_image_size_qa(new_bytes, "16:9")
    assert item.status == "pass"


def test_build_report_surfaces_repaired_records() -> None:
    repaired = [{"field": "dimensions", "method": "center_crop", "old": [1080, 1080], "new": [1080, 608]}]
    report = build_image_size_qa_report("job1", _png_bytes(1920, 1080), "16:9", repaired=repaired)
    assert report["repaired"] == repaired
