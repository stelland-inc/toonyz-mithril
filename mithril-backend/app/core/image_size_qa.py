"""Deterministic size/aspect-ratio check for ImageGenerator output (#663, Gate 9).

Trivial by design (#657 child scoping): Stage 10 is a near copy-paste of
Stages 06/07, so problems almost never originate here — one assert, one
report field. Pure, no I/O beyond decoding the already-in-memory image bytes;
never raises. Non-blocking, observability-only: the caller wraps the entry
point in a try/except and sets `qa_report=None` on any failure. No AI
judgment, no human review, no gating.
"""

import dataclasses
import io
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

from PIL import Image

QAStatus = Literal["pass", "fail", "not_applicable"]


@dataclass
class QARubricItem:
    """A single QA rubric evaluation result."""

    item: str
    label: str
    status: QAStatus
    metrics: dict = field(default_factory=dict)
    detail: str = ""


@dataclass
class ImageSizeQAReport:
    """Top-level QA report attached to a completed image generation job."""

    job_id: str
    generated_at: str
    overall_pass: bool
    items: list[QARubricItem] = field(default_factory=list)
    repaired: list[dict] = field(default_factory=list)


# Matches ImageJobSubmitRequest.aspect_ratio / BgJobSubmitRequest.aspect_ratio.
_ASPECT_RATIOS: dict[str, float] = {
    "16:9": 16 / 9,
    "9:16": 9 / 16,
    "1:1": 1.0,
}
_ASPECT_RATIO_TOLERANCE = 0.02  # ~2% slack for provider encoder rounding


def evaluate_image_size_qa(
    image_bytes: bytes,
    expected_aspect_ratio: str | None,
) -> QARubricItem:
    """Assert the output image's dimensions match the requested aspect ratio spec."""
    item = "image_size_aspect_ratio"
    label = "Output image dimensions match requested aspect ratio"

    expected = _ASPECT_RATIOS.get(expected_aspect_ratio or "")
    if expected is None:
        return QARubricItem(
            item=item, label=label, status="not_applicable",
            detail=f"Unrecognized/missing aspect_ratio={expected_aspect_ratio!r}",
        )

    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            width, height = img.size
    except Exception as exc:
        return QARubricItem(
            item=item, label=label, status="fail",
            metrics={"error": str(exc)},
            detail="Could not decode image to read dimensions",
        )

    if not width or not height:
        return QARubricItem(
            item=item, label=label, status="fail",
            metrics={"width": width, "height": height},
            detail=f"Degenerate dimensions {width}x{height}",
        )

    actual = width / height
    deviation_pct = round(abs(actual - expected) / expected * 100, 2)
    status: QAStatus = "pass" if deviation_pct / 100 <= _ASPECT_RATIO_TOLERANCE else "fail"

    return QARubricItem(
        item=item,
        label=label,
        status=status,
        metrics={
            "width": width,
            "height": height,
            "actual_ratio": round(actual, 4),
            "expected_ratio": round(expected, 4),
            "expected_aspect_ratio": expected_aspect_ratio,
            "deviation_pct": deviation_pct,
        },
        detail=(
            f"{width}x{height} (ratio={actual:.3f}) vs expected {expected_aspect_ratio} "
            f"(ratio={expected:.3f}, deviation={deviation_pct}%)"
        ),
    )


# ============================================================================
# Repair-in-code: deterministic center-crop to the spec aspect ratio (#663)
# ============================================================================


def repair_image_to_aspect_ratio(
    image_bytes: bytes,
    expected_aspect_ratio: str | None,
) -> tuple[bytes, dict | None]:
    """Center-crop `image_bytes` onto the requested aspect ratio when it is off
    spec (beyond `_ASPECT_RATIO_TOLERANCE`). Returns (possibly-new PNG bytes,
    repair record or None).

    This gate is essentially all repair (#663) — no reroll. Center-crop is
    chosen over pad so the corrected frame carries no letterbox bars (it feeds
    video generation downstream). Pure and never-raise: any decode/encode
    failure returns the original bytes unchanged with a None record.
    """
    expected = _ASPECT_RATIOS.get(expected_aspect_ratio or "")
    if expected is None:
        return image_bytes, None

    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            width, height = img.size
            if not width or not height:
                return image_bytes, None

            actual = width / height
            if abs(actual - expected) / expected <= _ASPECT_RATIO_TOLERANCE:
                return image_bytes, None

            if actual > expected:
                # too wide -> crop width
                new_w = max(1, round(height * expected))
                left = (width - new_w) // 2
                box = (left, 0, left + new_w, height)
            else:
                # too tall -> crop height
                new_h = max(1, round(width / expected))
                top = (height - new_h) // 2
                box = (0, top, width, top + new_h)

            cropped = img.crop(box)
            buf = io.BytesIO()
            cropped.save(buf, format="PNG")
            new_bytes = buf.getvalue()

    except Exception:
        return image_bytes, None

    return new_bytes, {
        "field": "dimensions",
        "method": "center_crop",
        "old": [width, height],
        "new": list(cropped.size),
        "expected_aspect_ratio": expected_aspect_ratio,
    }


def build_image_size_qa_report(
    job_id: str,
    image_bytes: bytes,
    expected_aspect_ratio: str | None,
    repaired: list[dict] | None = None,
) -> dict:
    """Run the size QA check and assemble the report.

    `repaired` carries any record produced by `repair_image_to_aspect_ratio`.
    Returns a plain dict (JSON/Firestore-serializable) via `dataclasses.asdict`.
    """
    items = [evaluate_image_size_qa(image_bytes, expected_aspect_ratio)]
    overall_pass = all(item.status in ("pass", "not_applicable") for item in items)

    report = ImageSizeQAReport(
        job_id=job_id,
        generated_at=datetime.now(timezone.utc).isoformat(),
        overall_pass=overall_pass,
        items=items,
        repaired=repaired or [],
    )

    return dataclasses.asdict(report)
