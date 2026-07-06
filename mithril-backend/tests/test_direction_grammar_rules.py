"""Tests for direction grammar validation rules."""

from app.core.direction_grammar_rules import Severity, validate_direction_sequence


def _scene(
    *,
    goal: str | None = "shock",
    pattern_id: str | None = "S-04",
    triggers: list[str] | None = None,
    confidence: float | None = None,
    clip_count: int = 2,
) -> dict:
    scene = {
        "directionGoal": goal,
        "directionPatternId": pattern_id,
        "clips": [{} for _ in range(clip_count)],
    }
    if triggers is not None:
        scene["directionMatchedTriggers"] = triggers
    if confidence is not None:
        scene["directionPatternConfidence"] = confidence
    return {key: value for key, value in scene.items() if value is not None}


def _rule_ids(scenes: list[dict]) -> list[str]:
    return [msg.rule_id for msg in validate_direction_sequence(scenes).messages]


def test_unknown_pattern_is_hard_and_invalid() -> None:
    result = validate_direction_sequence([_scene(pattern_id="bogus-pattern")])

    assert result.is_valid is False
    assert [(msg.rule_id, msg.severity, msg.scene_index) for msg in result.messages] == [
        ("DG_UNKNOWN_PATTERN", Severity.HARD, 0)
    ]


def test_goal_pattern_mismatch_is_hard() -> None:
    result = validate_direction_sequence([_scene(goal="emotion", pattern_id="S-04")])

    assert result.is_valid is False
    assert [(msg.rule_id, msg.severity, msg.scene_index) for msg in result.messages] == [
        ("DG_GOAL_PATTERN_MISMATCH", Severity.HARD, 0)
    ]


def test_triple_same_goal_fires_once_on_third_scene() -> None:
    scenes = [
        _scene(goal="shock", pattern_id=None),
        _scene(goal="shock", pattern_id=None),
        _scene(goal="shock", pattern_id=None),
    ]

    result = validate_direction_sequence(scenes)

    assert result.is_valid is False
    assert [(msg.rule_id, msg.severity, msg.scene_index) for msg in result.messages] == [
        ("DG_TRIPLE_SAME_GOAL", Severity.HARD, 2)
    ]


def test_two_same_goals_in_a_row_is_allowed() -> None:
    scenes = [
        _scene(goal="shock", pattern_id=None),
        _scene(goal="shock", pattern_id=None),
    ]

    assert validate_direction_sequence(scenes).messages == []


def test_trigger_inconsistent_is_warning_for_non_overlapping_triggers() -> None:
    result = validate_direction_sequence([_scene(triggers=["grief"])])

    assert result.is_valid is True
    assert [(msg.rule_id, msg.severity, msg.scene_index) for msg in result.messages] == [
        ("DG_TRIGGER_INCONSISTENT", Severity.WARNING, 0)
    ]


def test_empty_triggers_do_not_warn() -> None:
    assert validate_direction_sequence([_scene(triggers=[])]).messages == []


def test_clip_count_vs_sequence_warns_when_clip_count_is_too_low() -> None:
    result = validate_direction_sequence([_scene(pattern_id="S-06", clip_count=1)])

    assert result.is_valid is True
    assert [(msg.rule_id, msg.severity, msg.scene_index) for msg in result.messages] == [
        ("DG_CLIP_COUNT_VS_SEQUENCE", Severity.WARNING, 0)
    ]


def test_low_confidence_warns_below_threshold() -> None:
    result = validate_direction_sequence([_scene(confidence=0.2)])

    assert result.is_valid is True
    assert [(msg.rule_id, msg.severity, msg.scene_index) for msg in result.messages] == [
        ("DG_LOW_CONFIDENCE", Severity.WARNING, 0)
    ]


def test_high_confidence_does_not_warn() -> None:
    assert validate_direction_sequence([_scene(confidence=0.9)]).messages == []


def test_missing_confidence_does_not_warn() -> None:
    assert validate_direction_sequence([_scene()]).messages == []


def test_missing_classification_is_info() -> None:
    result = validate_direction_sequence([{}])

    assert result.is_valid is True
    assert [(msg.rule_id, msg.severity, msg.scene_index) for msg in result.messages] == [
        ("DG_MISSING_CLASSIFICATION", Severity.INFO, 0)
    ]


def test_messages_are_scene_then_rule_order_and_partition_by_severity() -> None:
    scenes = [
        _scene(pattern_id="bogus-pattern", confidence=0.2),
        {},
        _scene(goal="emotion", pattern_id="S-04"),
    ]

    result = validate_direction_sequence(scenes)
    grouped = result.by_severity()

    assert _rule_ids(scenes) == [
        "DG_UNKNOWN_PATTERN",
        "DG_LOW_CONFIDENCE",
        "DG_MISSING_CLASSIFICATION",
        "DG_GOAL_PATTERN_MISMATCH",
    ]
    assert [msg.rule_id for msg in grouped[Severity.HARD]] == [
        "DG_UNKNOWN_PATTERN",
        "DG_GOAL_PATTERN_MISMATCH",
    ]
    assert [msg.rule_id for msg in grouped[Severity.WARNING]] == ["DG_LOW_CONFIDENCE"]
    assert [msg.rule_id for msg in grouped[Severity.INFO]] == ["DG_MISSING_CLASSIFICATION"]
