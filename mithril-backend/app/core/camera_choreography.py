"""Camera choreography distribution gate for storyboard clips.

Ensures each clip's primary camera technique (`cameraTechnique`) is drawn from
a canonical 9-item vocabulary, and that the distribution of techniques across
a sequence of clips stays balanced (not defaulting every cut to "fixed").

Follows the pure-function + Korean-feedback-builder pattern used by the
adaptation_action gate in `app/workers/handlers/story_adaptation_generation.py`
(see `_action_counts`, `_reorder_visualize_share`, `_build_gate_feedback`).
"""

from dataclasses import dataclass, field

# Canonical 9-item camera technique vocabulary. Do not add/change without
# updating the Gemini response schemas and prompt instructions in lockstep.
# `slow_orbit`, `crane_up`, `slow_pan` joined in #923: the direction-type rules
# (direction_type_rules_v1.1.json) name them per moment. The first six predate it.
CAMERA_TECHNIQUES: list[str] = [
    "push_in",
    "pull_out",
    "tracking",
    "fixed",
    "dutch_angle",
    "handheld",
    "slow_orbit",
    "crane_up",
    "slow_pan",
]

# What the models may be asked to produce (#969): v1.1 bans camera shake on every direction type,
# so `handheld` is not offered. `CAMERA_TECHNIQUES` keeps it so old docs still validate on read and
# the trailer judge can still name it.
OUTPUT_CAMERA_TECHNIQUES: list[str] = [t for t in CAMERA_TECHNIQUES if t != "handheld"]

# Distribution thresholds (fractions of total clips).
TARGET_MAX_SHARE = 0.30   # Soft target: `is_ok` (the only thing the regen gate reads) fails here.
# #670: advisory-only, by design — NOT part of `is_ok` and not read by any regen/failure
# path in the codebase. A direction-type camera pick is a stronger, better-grounded signal
# than a flat distribution quota, so a single technique clearing 50% (e.g. a run of one
# type) must never hard-fail a job on its own.
# Keep surfacing it as a metric (storyboard_qa.py) for visibility; do not wire it to a gate.
HARD_MAX_SHARE = 0.50
MIN_DISTINCT_TECHNIQUES = 3  # Minimum number of distinct techniques used.


@dataclass(frozen=True)
class VarietyLimits:
    """How much camera variety a direction type asks for (#924, epic #916)."""

    target_max_share: float
    hard_max_share: float
    min_distinct: int


# Per-direction-type variety (File B v1.1). Emotional and psychological clips default to a
# locked-off `fixed` and move only for a reason (slow push-in / pull-out / pan), so a run of
# `fixed` is the intended look, not a defect. Action is the opposite: every beat has its own
# move (tracking / slow orbit / push-in / crane up), so it is held tighter than today.
# Untyped scenes and the `default` type keep the pre-#924 numbers.
CAMERA_VARIETY_LIMITS: dict[str, VarietyLimits] = {
    "action": VarietyLimits(target_max_share=0.25, hard_max_share=0.40, min_distinct=4),
    "emotional": VarietyLimits(target_max_share=0.80, hard_max_share=0.90, min_distinct=2),
    "psychological": VarietyLimits(target_max_share=0.80, hard_max_share=0.90, min_distinct=2),
}
DEFAULT_VARIETY_LIMITS = VarietyLimits(TARGET_MAX_SHARE, HARD_MAX_SHARE, MIN_DISTINCT_TECHNIQUES)


def variety_limits_for(direction_type: str | None) -> VarietyLimits:
    return CAMERA_VARIETY_LIMITS.get(direction_type or "", DEFAULT_VARIETY_LIMITS)

# Scene tier (from the upstream story-adaptation stage; see
# story_adaptation_generation._derive_scene_tier). Clips belonging to `core`
# scenes — key reveals / crises / cliffhangers — are deliberately allowed to
# repeat the same technique to sustain tension, so they are excluded from the
# distribution math below. Only `standard` / `filler` clips are balanced.
CORE_TIER = "core"


def compute_camera_histogram(clips: list[dict]) -> dict[str, int]:
    """Count `cameraTechnique` values across all clips.

    Only counts values present in CAMERA_TECHNIQUES. Returns a dict
    zero-initialized for all canonical techniques. Invalid/missing values
    are tracked separately via `count_invalid_camera_techniques`.
    """
    histogram = {technique: 0 for technique in CAMERA_TECHNIQUES}
    for clip in clips:
        technique = clip.get("cameraTechnique")
        if technique in histogram:
            histogram[technique] += 1
    return histogram


def count_invalid_camera_techniques(clips: list[dict]) -> int:
    """Count clips whose `cameraTechnique` is missing or not in the canonical vocabulary."""
    invalid = 0
    for clip in clips:
        technique = clip.get("cameraTechnique")
        if technique not in CAMERA_TECHNIQUES:
            invalid += 1
    return invalid


@dataclass
class CameraDistributionResult:
    """Result of evaluating a sequence of clips' camera technique distribution."""

    histogram: dict[str, int] = field(default_factory=dict)
    total: int = 0
    invalid_count: int = 0
    excluded_core_count: int = 0
    distinct_count: int = 0
    max_technique: str = ""
    max_share: float = 0.0
    exceeds_target: bool = False
    exceeds_hard_limit: bool = False
    has_min_distinct: bool = False
    is_ok: bool = True
    direction_type: str = ""
    target_max_share: float = TARGET_MAX_SHARE
    min_distinct: int = MIN_DISTINCT_TECHNIQUES


def evaluate_camera_distribution(
    clips: list[dict],
    clip_tiers: list[str] | None = None,
    direction_type: str | None = None,
) -> CameraDistributionResult:
    """Pure function computing the camera technique distribution health of a clip sequence.

    ``clip_tiers``, when provided, is a per-clip sceneTier list positionally
    aligned with ``clips`` (missing entries default to non-core). Clips whose
    tier is ``core`` are excluded from the distribution math: sustained-tension
    passages may legitimately repeat one technique, so counting them would
    false-fail the gate. The number of excluded clips is reported via
    ``excluded_core_count``. When ``clip_tiers`` is None, every clip is counted
    (backward-compatible behavior).

    ``direction_type`` (the work's type, #924) picks the share cap and distinct-technique
    minimum from `CAMERA_VARIETY_LIMITS`; None or an unlisted type keeps the original numbers.

    If there are no eligible clips, returns a trivially-ok result.
    """
    limits = variety_limits_for(direction_type)
    if clip_tiers is None:
        eligible = clips
        excluded_core_count = 0
    else:
        eligible = [
            clip
            for idx, clip in enumerate(clips)
            if (clip_tiers[idx] if idx < len(clip_tiers) else "") != CORE_TIER
        ]
        excluded_core_count = len(clips) - len(eligible)

    total = len(eligible)
    if total == 0:
        return CameraDistributionResult(
            histogram={technique: 0 for technique in CAMERA_TECHNIQUES},
            total=0,
            invalid_count=0,
            excluded_core_count=excluded_core_count,
            distinct_count=0,
            max_technique="",
            max_share=0.0,
            exceeds_target=False,
            exceeds_hard_limit=False,
            has_min_distinct=True,
            is_ok=True,
            direction_type=direction_type or "",
            target_max_share=limits.target_max_share,
            min_distinct=limits.min_distinct,
        )

    histogram = compute_camera_histogram(eligible)
    invalid_count = count_invalid_camera_techniques(eligible)
    distinct_count = sum(1 for count in histogram.values() if count > 0)

    max_technique = ""
    max_count = 0
    for technique in CAMERA_TECHNIQUES:
        count = histogram[technique]
        if count > max_count:
            max_count = count
            max_technique = technique

    max_share = (max_count / total) if total else 0.0
    exceeds_target = max_share > limits.target_max_share
    exceeds_hard_limit = max_share > limits.hard_max_share
    has_min_distinct = distinct_count >= limits.min_distinct

    is_ok = (not exceeds_target) and has_min_distinct and invalid_count == 0

    return CameraDistributionResult(
        histogram=histogram,
        total=total,
        invalid_count=invalid_count,
        excluded_core_count=excluded_core_count,
        distinct_count=distinct_count,
        max_technique=max_technique,
        max_share=max_share,
        exceeds_target=exceeds_target,
        exceeds_hard_limit=exceeds_hard_limit,
        has_min_distinct=has_min_distinct,
        is_ok=is_ok,
        direction_type=direction_type or "",
        target_max_share=limits.target_max_share,
        min_distinct=limits.min_distinct,
    )


# A borrowed scene is often only a few clips; a share cap or distinct-move minimum over 2-3 clips
# fails by arithmetic, not by direction. Below this many eligible clips a type group is reported
# but not judged — unless it is the only group, which keeps the pre-#924 behaviour.
MIN_GROUP_CLIPS = 5
UNTYPED = "untyped"


@dataclass
class TypedCameraDistribution:
    """One direction type's share of a clip sequence (#924)."""

    direction_type: str
    result: CameraDistributionResult
    judged: bool


def evaluate_camera_distribution_by_type(
    clips: list[dict],
    clip_types: list[str | None],
    clip_tiers: list[str] | None = None,
) -> list[TypedCameraDistribution]:
    """`evaluate_camera_distribution` per scene direction type, each with its own limits.

    ``clip_types`` is positionally aligned with ``clips``; None (an unstamped scene) groups
    under `UNTYPED` with the original numbers. Groups come back in first-seen order.
    """
    order: list[str] = []
    members: dict[str, list[int]] = {}
    for i, clip_type in enumerate(clip_types):
        key = clip_type or UNTYPED
        if key not in members:
            order.append(key)
            members[key] = []
        members[key].append(i)

    groups: list[TypedCameraDistribution] = []
    for key in order:
        idx = members[key]
        result = evaluate_camera_distribution(
            [clips[i] for i in idx],
            clip_tiers=[clip_tiers[i] for i in idx] if clip_tiers is not None else None,
            direction_type=None if key == UNTYPED else key,
        )
        judged = len(order) == 1 or result.total >= MIN_GROUP_CLIPS
        groups.append(TypedCameraDistribution(direction_type=key, result=result, judged=judged))
    return groups


def summarize_typed_distribution(groups: list[TypedCameraDistribution]) -> tuple[bool, dict[str, dict]]:
    """(all judged groups ok, per-type metrics) for a QA rubric item."""
    ok = all(g.result.is_ok for g in groups if g.judged)
    metrics = {
        g.direction_type: {
            "judged": g.judged,
            "is_ok": g.result.is_ok,
            "total": g.result.total,
            "max_technique": g.result.max_technique,
            "max_share": g.result.max_share,
            "distinct_count": g.result.distinct_count,
            "target_max_share": g.result.target_max_share,
            "min_distinct": g.result.min_distinct,
        }
        for g in groups
    }
    return ok, metrics


def build_camera_rebalance_feedback(result: CameraDistributionResult) -> str:
    """Korean feedback block appended to a regeneration prompt when the camera
    distribution gate fires, asking the model to rebalance `cameraTechnique`
    assignment across the clip sequence."""
    vocab_str = ", ".join(f"`{t}`" for t in OUTPUT_CAMERA_TECHNIQUES)
    overused_line = ""
    if result.max_technique:
        overused_line = (
            f"직전 결과에서 `{result.max_technique}` 기법이 전체 클립의 "
            f"{result.max_share * 100:.1f}%를 차지하여 과도하게 편중되었습니다.\n"
        )

    invalid_line = ""
    if result.invalid_count > 0:
        invalid_line = (
            f"또한 {result.invalid_count}개 클립의 cameraTechnique 값이 비어있거나 "
            f"표준 값 중 하나가 아니었습니다. 모든 클립은 반드시 다음 {len(OUTPUT_CAMERA_TECHNIQUES)}가지 표준 값 중 "
            f"정확히 하나를 사용해야 합니다.\n"
        )

    return (
        f"\n\n[카메라 재배분 피드백]\n"
        f"{overused_line}"
        f"{invalid_line}"
        f"카메라 기법(cameraTechnique)은 다음 {len(OUTPUT_CAMERA_TECHNIQUES)}가지 표준 값 중 정확히 하나여야 합니다: {vocab_str}.\n"
        f"분배 규칙은 sceneTier가 standard 또는 filler인 클립만을 대상으로 계산합니다. "
        f"이 대상 집합에서 단일 기법이 30%를 초과하면 목표 위반입니다 (#670: 정성적 권고일 뿐, 작업을 "
        f"실패시키지 않습니다).\n"
        f"sceneTier가 core인 씬(핵심 반전·위기·클리프행어)은 분배 계산에서 제외되며, "
        f"긴장을 지속시키기 위해 동일한 기법을 의도적으로 반복해도 됩니다.\n"
        f"또한 대상 집합에서 최소 3종 이상의 기법을 사용해야 합니다.\n"
        f"이번에는 각 클립의 cameraTechnique을 신중히 재배정하여 위 분배 규칙을 만족시키십시오. "
        f"모든 컷을 기본값으로 `fixed`로 처리하지 마십시오. "
        f"또한 각 클립의 videoPrompt에 사용된 카메라 지시문(camera language)도 새로 배정한 "
        f"cameraTechnique과 일치하도록 함께 조정하십시오."
    )
