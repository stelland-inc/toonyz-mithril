"""Unit tests for the ImageGenerator size/aspect-ratio QA check (#663, Gate 9)."""

import io

from PIL import Image

from app.core.image_size_qa import build_image_size_qa_report, evaluate_image_size_qa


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
