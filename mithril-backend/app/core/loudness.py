"""Audio V0 (intent rc3-dialogue-audio-breaks-on-ordinary-lines): master loudness of a cut.

Two-pass EBU R128 normalisation with ffmpeg ``loudnorm``: the first pass measures, the second
applies the measured values in linear mode (no dynamic pumping), and its own report is what the
cut stores. The video stream is copied.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Target:
    lufs: float = -16.0
    true_peak: float = -1.5
    lra: float = 11.0

    def filter(self) -> str:
        return f"loudnorm=I={self.lufs}:TP={self.true_peak}:LRA={self.lra}"


def measure_args(path: str, target: Target) -> list[str]:
    return ["-hide_banner", "-nostats", "-i", path, "-vn", "-af", f"{target.filter()}:print_format=json", "-f", "null", "-"]


def parse_report(stderr: str) -> dict[str, Any]:
    """The last JSON object ``loudnorm`` printed, with numbers as floats."""
    blocks = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr)
    if not blocks:
        raise ValueError("no loudnorm report in the ffmpeg output")
    raw = json.loads(blocks[-1])
    out: dict[str, Any] = {}
    for key, value in raw.items():
        try:
            out[key] = float(value)
        except (TypeError, ValueError):
            out[key] = value
    return out


def normalize_args(src: str, out: str, measured: dict[str, Any], target: Target) -> list[str]:
    loudnorm = (
        f"{target.filter()}:measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
        f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}"
        f":offset={measured['target_offset']}:linear=true:print_format=json"
    )
    return [
        "-y", "-hide_banner", "-nostats", "-i", src,
        "-map", "0:v", "-map", "0:a",
        "-c:v", "copy", "-af", loudnorm,
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart",
        out,
    ]


def summary(measured: dict[str, Any], applied: dict[str, Any], target: Target) -> dict[str, Any]:
    """What the cut stores: before and after, against the target."""
    return {
        "target": {"lufs": target.lufs, "truePeak": target.true_peak, "lra": target.lra},
        "before": {"lufs": measured.get("input_i"), "truePeak": measured.get("input_tp")},
        "lufs": applied.get("output_i"),
        "truePeak": applied.get("output_tp"),
        "lra": applied.get("output_lra"),
        "mode": applied.get("normalization_type"),
    }
