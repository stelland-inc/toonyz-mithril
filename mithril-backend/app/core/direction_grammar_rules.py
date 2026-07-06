"""Declarative rule engine for Layer-1 direction-grammar classifier output.

Runs over the `adaptedScenes` list from `_parse_adapted_story` and emits
HARD / WARNING / INFO messages without performing any I/O.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

from app.core.direction_grammar import DIRECTION_PATTERNS

# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------

MAX_CONSECUTIVE_SAME_GOAL = 2
MIN_PATTERN_CONFIDENCE = 0.4
MIN_CLIP_TO_BEAT_RATIO = 0.5


# ---------------------------------------------------------------------------
# Core types
# ---------------------------------------------------------------------------


class Severity(str, Enum):
    HARD = "HARD"
    WARNING = "WARNING"
    INFO = "INFO"


@dataclass(frozen=True)
class ValidationMessage:
    rule_id: str
    severity: Severity
    message: str
    scene_index: int


@dataclass
class ValidationResult:
    messages: list[ValidationMessage] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return not any(m.severity == Severity.HARD for m in self.messages)

    def by_severity(self) -> dict[Severity, list[ValidationMessage]]:
        result: dict[Severity, list[ValidationMessage]] = {s: [] for s in Severity}
        for msg in self.messages:
            result[msg.severity].append(msg)
        return result


CheckFn = Callable[[list[dict[str, Any]], int], str | None]


@dataclass(frozen=True)
class Rule:
    rule_id: str
    severity: Severity
    check: CheckFn


# ---------------------------------------------------------------------------
# Rule implementations
# ---------------------------------------------------------------------------


def _check_unknown_pattern(scenes: list[dict[str, Any]], i: int) -> str | None:
    pattern_id = scenes[i].get("directionPatternId")
    if not pattern_id:
        return None
    if pattern_id not in DIRECTION_PATTERNS:
        return f"Unknown directionPatternId '{pattern_id}' (not in 30-pattern catalog)."
    return None


def _check_goal_pattern_mismatch(scenes: list[dict[str, Any]], i: int) -> str | None:
    scene = scenes[i]
    goal = scene.get("directionGoal")
    pattern_id = scene.get("directionPatternId")
    if not goal or not pattern_id:
        return None
    pattern = DIRECTION_PATTERNS.get(pattern_id)
    if pattern is None:
        return None  # DG_UNKNOWN_PATTERN already catches this
    if pattern["goal"] != goal:
        return (
            f"directionGoal '{goal}' does not match pattern '{pattern_id}' "
            f"(expected goal '{pattern['goal']}')."
        )
    return None


def _check_triple_same_goal(scenes: list[dict[str, Any]], i: int) -> str | None:
    goal = scenes[i].get("directionGoal")
    if not goal:
        return None
    run_length = 1
    for j in range(i - 1, -1, -1):
        if scenes[j].get("directionGoal") == goal:
            run_length += 1
        else:
            break
    # Fire exactly once: when this scene completes the over-long run.
    if run_length == MAX_CONSECUTIVE_SAME_GOAL + 1:
        return (
            f"Scene completes a run of {run_length} consecutive '{goal}' scenes "
            f"(max allowed: {MAX_CONSECUTIVE_SAME_GOAL})."
        )
    return None


def _check_trigger_inconsistent(scenes: list[dict[str, Any]], i: int) -> str | None:
    scene = scenes[i]
    triggers = scene.get("directionMatchedTriggers") or []
    if not triggers:
        return None  # no-op when model returned no triggers
    pattern_id = scene.get("directionPatternId")
    if not pattern_id:
        return None
    pattern = DIRECTION_PATTERNS.get(pattern_id)
    if pattern is None:
        return None
    use_when: set[str] = set(pattern.get("useWhen", []))
    if use_when and not set(triggers) & use_when:
        return (
            f"directionMatchedTriggers {triggers} share no elements with "
            f"pattern '{pattern_id}' useWhen triggers {sorted(use_when)}."
        )
    return None


def _check_clip_count_vs_sequence(scenes: list[dict[str, Any]], i: int) -> str | None:
    scene = scenes[i]
    pattern_id = scene.get("directionPatternId")
    if not pattern_id:
        return None
    pattern = DIRECTION_PATTERNS.get(pattern_id)
    if pattern is None:
        return None
    beats = len(pattern.get("sequence", []))
    if beats == 0:
        return None
    clips = scene.get("clips") or []
    clip_count = len(clips)
    if clip_count < MIN_CLIP_TO_BEAT_RATIO * beats:
        return (
            f"Scene has {clip_count} clip(s) but pattern '{pattern_id}' "
            f"requires at least {MIN_CLIP_TO_BEAT_RATIO * beats:.1f} clips "
            f"({beats} beats × {MIN_CLIP_TO_BEAT_RATIO} ratio)."
        )
    return None


def _check_low_confidence(scenes: list[dict[str, Any]], i: int) -> str | None:
    confidence = scenes[i].get("directionPatternConfidence")
    if confidence is None:
        return None
    if confidence < MIN_PATTERN_CONFIDENCE:
        return (
            f"directionPatternConfidence {confidence:.2f} is below "
            f"threshold {MIN_PATTERN_CONFIDENCE}."
        )
    return None


def _check_missing_classification(scenes: list[dict[str, Any]], i: int) -> str | None:
    scene = scenes[i]
    if not scene.get("directionGoal") and not scene.get("directionPatternId"):
        return "Classifier abstained: no directionGoal or directionPatternId present."
    return None


# ---------------------------------------------------------------------------
# Rule registry
# ---------------------------------------------------------------------------

DIRECTION_SEQUENCE_RULES: list[Rule] = [
    Rule("DG_UNKNOWN_PATTERN", Severity.HARD, _check_unknown_pattern),
    Rule("DG_GOAL_PATTERN_MISMATCH", Severity.HARD, _check_goal_pattern_mismatch),
    Rule("DG_TRIPLE_SAME_GOAL", Severity.HARD, _check_triple_same_goal),
    Rule("DG_TRIGGER_INCONSISTENT", Severity.WARNING, _check_trigger_inconsistent),
    Rule("DG_CLIP_COUNT_VS_SEQUENCE", Severity.WARNING, _check_clip_count_vs_sequence),
    Rule("DG_LOW_CONFIDENCE", Severity.WARNING, _check_low_confidence),
    Rule("DG_MISSING_CLASSIFICATION", Severity.INFO, _check_missing_classification),
]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def validate_direction_sequence(
    scenes: list[dict[str, Any]],
    rules: list[Rule] = DIRECTION_SEQUENCE_RULES,
) -> ValidationResult:
    """Validate classifier output over an ordered list of adapted scenes.

    Iterates scenes in order, then rules in order for each scene, preserving
    scene-then-rule ordering in the returned ValidationResult.
    """
    result = ValidationResult()
    for i, _ in enumerate(scenes):
        for rule in rules:
            msg_text = rule.check(scenes, i)
            if msg_text is not None:
                result.messages.append(
                    ValidationMessage(
                        rule_id=rule.rule_id,
                        severity=rule.severity,
                        message=msg_text,
                        scene_index=i,
                    )
                )
    return result
