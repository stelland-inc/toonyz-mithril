"""Direction selection trace: `select_direction_pattern` + the reasoning override step.

The trace is observation-only — every case also asserts the (goal, pattern) result is what
the pre-trace inline coercion in `_to_camel_case_result` produced.
"""

from app.core.story_reasoning import _apply_reasoning_direction_prior, select_direction_pattern
from app.workers.handlers.story_adaptation_generation import _to_camel_case_result


def _actions(trace: dict) -> list[str]:
    return [s.get("action") or s["stage"] for s in trace["steps"]]


def test_valid_llm_pattern_is_kept() -> None:
    goal, pattern, trace = select_direction_pattern(
        "emotion", "E-04", "grief", confidence=0.8, triggers=["suppressed_tears"]
    )
    assert (goal, pattern) == ("emotion", "E-04")
    assert _actions(trace) == ["kept"]
    assert trace["llm"] == {
        "goal": "emotion", "patternId": "E-04", "confidence": 0.8, "triggers": ["suppressed_tears"],
    }
    assert trace["final"] == {"goal": "emotion", "patternId": "E-04", "source": "llm"}


def test_unknown_pattern_is_dropped_then_default_filled() -> None:
    goal, pattern, trace = select_direction_pattern("emotion", "E-99", None)
    assert (goal, pattern) == ("emotion", "E-01")
    assert trace["steps"] == [
        {"stage": "parse", "action": "invalid_id_dropped", "value": "E-99"},
        {"stage": "parse", "action": "default_filled", "to": "E-01"},
    ]
    assert trace["llm"]["patternId"] == "E-99"
    assert trace["final"]["source"] == "default"


def test_goal_pattern_mismatch_trusts_pattern() -> None:
    goal, pattern, trace = select_direction_pattern("emotion", "S-04", None)
    assert (goal, pattern) == ("shock", "S-04")
    assert trace["steps"] == [{"stage": "parse", "action": "goal_corrected", "from": "emotion", "to": "shock"}]
    assert trace["final"]["source"] == "llm"


def test_abstained_goal_falls_back_to_purpose_then_default() -> None:
    goal, pattern, trace = select_direction_pattern(None, None, "grief")
    assert (goal, pattern) == ("emotion", "E-01")
    assert _actions(trace) == ["goal_from_purpose", "default_filled"]
    assert trace["final"]["source"] == "default"


def test_invalid_goal_string_is_dropped() -> None:
    goal, pattern, trace = select_direction_pattern("sadness", None, None)
    assert (goal, pattern) == (None, None)
    assert trace["steps"] == [{"stage": "parse", "action": "invalid_goal_dropped", "value": "sadness"}]
    assert trace["final"] == {"goal": None, "patternId": None, "source": None}


def test_nothing_resolvable_leaves_empty_trace() -> None:
    goal, pattern, trace = select_direction_pattern(None, None, None)
    assert (goal, pattern) == (None, None)
    assert trace["steps"] == []
    assert trace["final"]["source"] is None


def test_valid_pattern_without_goal_keeps_legacy_behavior() -> None:
    # Pre-trace behavior: the goal is not derived from the pattern; scenePurpose fills it,
    # even when that disagrees with the pattern's family. Preserved deliberately — the
    # trace makes the disagreement visible instead of fixing it here.
    goal, pattern, trace = select_direction_pattern(None, "S-04", "grief")
    assert (goal, pattern) == ("emotion", "S-04")
    assert _actions(trace) == ["goal_from_purpose"]
    assert trace["final"] == {"goal": "emotion", "patternId": "S-04", "source": "llm"}


def test_unhashable_raw_values_do_not_crash() -> None:
    goal, pattern, trace = select_direction_pattern(["emotion"], ["E-01"], None)
    assert (goal, pattern) == (None, None)
    assert _actions(trace) == ["invalid_goal_dropped", "invalid_id_dropped"]


def _scene(goal: str | None, pattern: str | None, reasoning: dict | None) -> dict:
    g, p, trace = select_direction_pattern(goal, pattern, None)
    return {"directionGoal": g, "directionPatternId": p, "directionSelectionTrace": trace, "reasoning": reasoning}


def test_reasoning_override_records_replaced_pattern() -> None:
    scene = _scene("emotion", "E-04", {"narrativeFunction": "emotional_transition", "revealTiming": "delayed"})
    _apply_reasoning_direction_prior([scene])
    assert scene["directionPatternId"] == "E-01"
    trace = scene["directionSelectionTrace"]
    assert trace["steps"][-1] == {
        "stage": "reasoning_override",
        "rule": "emotional_transition",
        "revealTiming": "delayed",
        "fromGoal": "emotion",
        "toGoal": "emotion",
        "from": "E-04",
        "to": "E-01",
    }
    assert trace["final"] == {"goal": "emotion", "patternId": "E-01", "source": "reasoning"}
    # The model's original pick survives on the trace.
    assert trace["llm"]["patternId"] == "E-04"


def test_reasoning_override_shock_rule_name() -> None:
    scene = _scene("tension", "T-03", {"emotionalArc": {"from": "calm", "to": "Shock"}})
    _apply_reasoning_direction_prior([scene])
    step = scene["directionSelectionTrace"]["steps"][-1]
    assert step["rule"] == "arc_to_shock"
    assert (step["fromGoal"], step["toGoal"]) == ("tension", "shock")


def test_reasoning_override_tension_rule_name() -> None:
    scene = _scene(None, None, {"narrativeFunction": "conflict_start", "emotionalArc": {"from": "calm", "to": "fear"}})
    _apply_reasoning_direction_prior([scene])
    step = scene["directionSelectionTrace"]["steps"][-1]
    assert step["rule"] == "conflict_start_rising_arc"
    assert (step["from"], step["to"]) == (None, "T-01")


def test_no_matching_rule_leaves_trace_untouched() -> None:
    scene = _scene("emotion", "E-04", {"narrativeFunction": "setup"})
    before = [dict(s) for s in scene["directionSelectionTrace"]["steps"]]
    _apply_reasoning_direction_prior([scene])
    assert scene["directionPatternId"] == "E-04"
    assert scene["directionSelectionTrace"]["steps"] == before
    assert scene["directionSelectionTrace"]["final"]["source"] == "llm"


def test_override_on_scene_without_trace_still_applies() -> None:
    # Older in-memory scenes (or callers that skip the parser) carry no trace.
    scene = {"directionGoal": "tension", "directionPatternId": "T-03",
             "reasoning": {"narrativeFunction": "emotional_transition"}}
    _apply_reasoning_direction_prior([scene])
    assert (scene["directionGoal"], scene["directionPatternId"]) == ("emotion", "E-01")
    assert "directionSelectionTrace" not in scene


def test_parser_writes_trace_onto_scene() -> None:
    raw = {"adapted_scenes": [
        {"scene_title": "a", "direction_goal": "emotion", "direction_pattern_id": "E-04",
         "direction_matched_triggers": ["suppressed_tears"], "clips": []},
        {"scene_title": "b", "scene_purpose": "grief", "clips": []},
    ]}
    scenes = _to_camel_case_result(raw)["adaptedScenes"]
    assert scenes[0]["directionPatternId"] == "E-04"
    assert scenes[0]["directionSelectionTrace"]["final"]["source"] == "llm"
    assert scenes[0]["directionSelectionTrace"]["llm"]["triggers"] == ["suppressed_tears"]
    assert scenes[1]["directionPatternId"] == "E-01"
    assert _actions(scenes[1]["directionSelectionTrace"]) == ["goal_from_purpose", "default_filled"]
