"""Stream B (2026-12-17): the video lengths a script may be asked for, checked when the script job is submitted.

Story setup offers 30, 60, 90, 120 and 180 seconds (``TARGET_DURATION_CHOICES_SEC``, the same list as the page's
``RC3_TARGET_DURATIONS``); the Script step lets the producer type another whole number of seconds. Every later step
scales with the length (the shot budget is about target / 5 shots, Step 6 fills to the target, the final cut takes 60
clips and 600 s). The one fixed ceiling is the final cut's music track, 180 s (``RC3_MUSIC_MAX_SEC`` in
app/models/job.py), so a script longer than that could never get its music: it is refused here, before any model call.

A brief without ``target_duration_sec`` is not refused (an old client; the prompts read the package's default then).
"""

from __future__ import annotations

import math
from typing import Any

TARGET_DURATION_CHOICES_SEC: tuple[int, ...] = (30, 60, 90, 120, 180)
MIN_TARGET_DURATION_SEC = 1
MAX_TARGET_DURATION_SEC = 180
# The refusal's ``detail.code`` (the Script page words it in the producer's language).
TARGET_DURATION_OUT_OF_RANGE = "target_duration_out_of_range"


def target_duration_problem(brief: Any) -> str | None:
    """Why the brief's length cannot be used, in plain words; None when it can (or is absent)."""
    if not isinstance(brief, dict) or "target_duration_sec" not in brief:
        return None
    value = brief["target_duration_sec"]
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return "The video length must be a number of seconds."
    if value < MIN_TARGET_DURATION_SEC or value > MAX_TARGET_DURATION_SEC:
        return f"The video length must be between {MIN_TARGET_DURATION_SEC} and {MAX_TARGET_DURATION_SEC} seconds."
    return None
