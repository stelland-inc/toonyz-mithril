"""RC3 shot budget for prompt 03 and clip lengths for the plan (batch 2, intent
rc3-shot-count-ignores-target-duration).

Nothing ties RC3's shot count to the target duration: prompt 03 is told not to force a cut
count, every shot becomes at least one 5 s clip, and ``fill_to_target`` only lengthens shots. With
one framing per shot (batch 1) the 2026-11-13 run planned 28 shots for 29 beats, 140 s for a 60 s
target, and more clips than the final cut accepted.

``RC3_SHOT_BUDGET_RULES`` is Mithril's own block for the 03 system text (Korean, after the language
block and after the one-framing block when that gate is on; the package files stay
byte-identical). It asks for about ``brief.target_duration_sec / 5`` shots, within 15 %, and says
when to split and when to combine. ``shot_budget`` is the same range in code, and
``budget_report`` records a direction's count against it (warn-only).

``BUDGET_REQUEST_DURATIONS_SEC``: Seedance 2.0 takes any whole second from 4 to 15 (ModelArk API
reference, read 2026-11-13). With the gate, RC3 plans 4–10 s clips instead of 5/8/10, so a
reaction or an insert can be 4 s.

Pure: no I/O.
"""

from __future__ import annotations

import math
from typing import Any

MEAN_CLIP_SEC = 5
TOLERANCE = 0.15
BUDGET_REQUEST_DURATIONS_SEC = list(range(4, 11))

_HEADER = "## 목표 길이에 맞는 샷 수"

_LINES = (
    "- 샷 하나는 4~10초 영상 한 번이다. 전체 샷 수는 brief.target_duration_sec ÷ 5에 가깝게 잡고, "
    "그보다 15% 넘게 많거나 적지 않게 한다(60초면 10~14샷).",
    "- 비트마다 샷을 하나씩 만들지 않는다. 같은 프레이밍 안에서 함께 보이는 짧은 행동, 대사, 반응은 "
    "한 샷의 primary_beat_ids에 함께 묶는다.",
    "- 샷을 나누는 경우: 행동을 읽으려면 프레이밍이 달라져야 할 때, 손이나 몸이 닿는 지점을 정확히 "
    "보여야 할 때, 중요한 사건에 대한 다른 인물의 반응이 꼭 필요할 때, 시간이 건너뛸 때.",
    "- 한 샷에 서로 다른 행동을 서너 개씩 몰아넣지 않는다. 일어나서 준비하고 나가는 것 같은 연속 "
    "동작은 두세 개의 샷과 시간 건너뛰기로 나눈다.",
)

RC3_SHOT_BUDGET_RULES: str = _HEADER + "\n" + "\n".join(_LINES)


def shot_budget(target_sec: object) -> tuple[int, int] | None:
    """``(low, high)`` shot count for a target duration, or None without a usable target."""
    if type(target_sec) not in (int, float) or not math.isfinite(target_sec) or target_sec <= 0:  # type: ignore[arg-type]
        return None
    mid = target_sec / MEAN_CLIP_SEC  # type: ignore[operator]
    return max(1, math.floor(mid * (1 - TOLERANCE))), max(1, math.ceil(mid * (1 + TOLERANCE)))


def budget_report(direction: dict[str, Any] | None, target_sec: object) -> dict[str, Any] | None:
    """The direction's shot count against the budget, for the PD (warn-only); None without a target."""
    budget = shot_budget(target_sec)
    if budget is None:
        return None
    shots = len((direction or {}).get("shots") or [])
    low, high = budget
    return {
        "targetSec": target_sec,
        "low": low,
        "high": high,
        "shots": shots,
        "over": shots > high,
        "under": shots < low,
    }


def over_target(total_sec: float, target_sec: object) -> bool:
    """True when the plan runs more than ``TOLERANCE`` over a usable target."""
    if type(target_sec) not in (int, float) or not math.isfinite(target_sec) or target_sec <= 0:  # type: ignore[arg-type]
        return False
    return total_sec > target_sec * (1 + TOLERANCE)  # type: ignore[operator]
