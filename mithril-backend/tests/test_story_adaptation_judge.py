"""Tests for #677 B5b — Gate 4 StoryAdaptation dual-model story-break judge.

Focus is the two properties the issue actually constrains: the cost gate (only
reorder/visualize scenes reach a model) and the disagreement rule (two differing
opinions become human review, never an auto-resolved verdict).
"""

import asyncio

from app.workers.handlers.judge_qa import run_judge_gate
from app.workers.handlers.story_adaptation_judge import (
    GATE,
    RISKY_ACTIONS,
    _usage_to_dict,
    build_prompt,
    combine,
    select_risky_scenes,
)


def _model(
    name: str,
    ok: bool,
    verdict: str | None,
    answers: list[dict],
    reason: str = "",
    usage: dict | None = None,
) -> dict:
    return {
        "ok": ok, "verdict": verdict, "reason": reason, "answers": answers,
        "model": name, "usage": usage or {},
    }


def _answers(transition: str = "pass", direction: str = "pass", cause: str = "pass") -> list[dict]:
    return [
        {"question": "transition_integrity", "verdict": transition, "scene_indexes": [], "reason": ""},
        {"question": "direction_matches_mood", "verdict": direction, "scene_indexes": [], "reason": ""},
        {"question": "cause_effect_flow", "verdict": cause, "scene_indexes": [], "reason": ""},
    ]


# --- cost gate ------------------------------------------------------------


def test_only_reorder_and_visualize_scenes_are_selected() -> None:
    scenes = [
        {"adaptationAction": "keep"},
        {"adaptationAction": "reorder"},
        {"adaptationAction": "compress"},
        {"adaptationAction": "visualize"},
        {"adaptationAction": "omit"},
        {"adaptationAction": "merge"},
    ]
    picked = select_risky_scenes(scenes, max_scenes=100)
    assert [i for i, _ in picked] == [1, 3]
    assert set(RISKY_ACTIONS) == {"reorder", "visualize"}


def test_original_scene_indexes_survive_filtering() -> None:
    """The judge reports scene_indexes — they must address the full adaptation."""
    scenes = [{"adaptationAction": "keep"}] * 5 + [{"adaptationAction": "visualize"}]
    assert [i for i, _ in select_risky_scenes(scenes, 100)] == [5]


def test_missing_action_defaults_to_keep_and_is_skipped() -> None:
    assert select_risky_scenes([{"sceneTitle": "x"}], 100) == []


def test_max_scenes_caps_the_prompt() -> None:
    scenes = [{"adaptationAction": "reorder"} for _ in range(30)]
    assert len(select_risky_scenes(scenes, max_scenes=12)) == 12


def test_capped_selection_spreads_across_the_story_instead_of_truncating() -> None:
    """Head-truncation would make late-story breakage permanently unreachable."""
    scenes = [{"adaptationAction": "reorder", "sceneTitle": str(i)} for i in range(30)]
    picked = select_risky_scenes(scenes, max_scenes=6)
    indexes = [i for i, _ in picked]

    assert len(picked) == 6
    assert indexes == sorted(set(indexes))       # ordered, no scene judged twice
    assert indexes[0] == 0                       # story opening still covered
    assert indexes[-1] >= 24                     # and so is the cliffhanger end


def test_non_dict_scenes_are_ignored() -> None:
    assert select_risky_scenes([None, "x", {"adaptationAction": "reorder"}], 100) == [
        (2, {"adaptationAction": "reorder"})
    ]


# --- prompt ---------------------------------------------------------------


def test_prompt_states_unmeasured_telemetry_rather_than_zero() -> None:
    scenes = [{"adaptationAction": "reorder", "sceneTitle": "a", "clips": []}]
    prompt = build_prompt("source", select_risky_scenes(scenes, 100), scenes)
    assert "not measured" in prompt
    assert "spoiler score: 0" not in prompt


def test_prompt_includes_b5a_telemetry_when_present() -> None:
    scenes = [{
        "adaptationAction": "visualize", "sceneTitle": "a", "clips": [],
        "openQuestionCount": 3, "spoilerScore": 0.2,
    }]
    prompt = build_prompt("source", select_risky_scenes(scenes, 100), scenes)
    assert "open questions after scene: 3" in prompt
    assert "spoiler score: 0.2" in prompt


def test_prompt_carries_neighbour_context_for_unjudged_scenes() -> None:
    scenes = [
        {"adaptationAction": "keep", "sceneTitle": "before", "narrativeBeat": "b0"},
        {"adaptationAction": "reorder", "sceneTitle": "judged", "clips": []},
        {"adaptationAction": "keep", "sceneTitle": "after", "narrativeBeat": "b2"},
    ]
    prompt = build_prompt("source", select_risky_scenes(scenes, 100), scenes)
    assert "before" in prompt and "after" in prompt


# --- combine --------------------------------------------------------------


def test_both_pass_is_pass() -> None:
    out = combine(_model("a", True, "pass", _answers()), _model("b", True, "pass", _answers()))
    assert out["verdict"] == "pass"


def test_both_fail_is_fail_not_human_review() -> None:
    out = combine(
        _model("a", True, "fail", _answers(transition="fail")),
        _model("b", True, "fail", _answers(transition="fail")),
    )
    assert out["verdict"] == "fail"


def test_opposite_verdicts_go_to_human_review() -> None:
    out = combine(
        _model("a", True, "pass", _answers()),
        _model("b", True, "fail", _answers(cause="fail")),
    )
    assert out["verdict"] == "needs_human_review"
    assert "cause_effect_flow" in out["reason"]


def test_same_overall_verdict_but_different_questions_still_needs_review() -> None:
    """Both say 'fail' for different reasons — that is a disagreement, not a consensus."""
    out = combine(
        _model("a", True, "fail", _answers(transition="fail")),
        _model("b", True, "fail", _answers(cause="fail")),
    )
    assert out["verdict"] == "needs_human_review"
    assert out["details"]["disagreement_questions"] == ["transition_integrity", "cause_effect_flow"]


def test_disagreement_reason_names_both_models() -> None:
    out = combine(
        _model("gemini/x", True, "pass", _answers()),
        _model("openai/y", True, "fail", _answers(direction="fail")),
    )
    assert "gemini/x" in out["reason"] and "openai/y" in out["reason"]


def test_one_model_down_degrades_to_the_survivor() -> None:
    out = combine(
        _model("a", False, None, [], reason="boom"),
        _model("b", True, "pass", _answers()),
    )
    assert out["verdict"] == "pass"
    assert "single-model verdict" in out["reason"]
    assert "boom" in out["reason"]


def test_both_models_down_is_error() -> None:
    out = combine(_model("a", False, None, [], "x"), _model("b", False, None, [], "y"))
    assert out["verdict"] == "error"


def test_details_always_carry_both_opinions() -> None:
    out = combine(_model("a", True, "pass", _answers()), _model("b", True, "pass", _answers()))
    assert out["details"]["model_a"]["model"] == "a"
    assert out["details"]["model_b"]["model"] == "b"


def test_details_carry_per_model_token_usage_for_cost_measurement() -> None:
    """#677 wants the 2x spend measured from real sampled runs, not estimated."""
    out = combine(
        _model("a", True, "pass", _answers(), usage={"total_tokens": 900}),
        _model("b", True, "pass", _answers(), usage={"total_tokens": 1100}),
    )
    assert out["details"]["model_a"]["usage"] == {"total_tokens": 900}
    assert out["details"]["model_b"]["usage"] == {"total_tokens": 1100}
    # Rollup so the 2x spend is readable without summing the two sub-dicts.
    assert out["details"]["total_tokens"] == 2000


def test_usage_dataclass_is_unpacked_not_dropped() -> None:
    """`generate_structured` returns the `Usage` DATACLASS, not a dict.

    An isinstance(usage, dict) guard silently yields {} for every real run, which
    would leave #677's "measure the dual-model cost before wide enable" unanswerable.
    """
    from app.providers.llm.base import Usage

    out = _usage_to_dict(Usage(input_tokens=400, output_tokens=100, total_tokens=500))
    # 12-17: Usage also carries the provider's breakdown (cached, reasoning, image tokens, provider, model, request
    # id) for the cost ledger; the counts this test is about are unchanged.
    assert {k: out[k] for k in ("input_tokens", "output_tokens", "total_tokens", "thinking_tokens")} == {
        "input_tokens": 400, "output_tokens": 100, "total_tokens": 500, "thinking_tokens": 0
    }
    assert out["cached_input_tokens"] == out["reasoning_tokens"] == 0


def test_usage_accepts_plain_dict_and_degrades_on_anything_else() -> None:
    assert _usage_to_dict({"total_tokens": 7}) == {"total_tokens": 7}
    assert _usage_to_dict(None) == {}
    assert _usage_to_dict("nonsense") == {}


def test_total_tokens_rollup_survives_a_missing_usage() -> None:
    out = combine(
        _model("a", True, "pass", _answers(), usage={"total_tokens": 900}),
        _model("b", True, "pass", _answers()),
    )
    assert out["details"]["total_tokens"] == 900


def test_missing_answers_are_treated_as_pass_not_disagreement() -> None:
    out = combine(_model("a", True, "pass", []), _model("b", True, "pass", _answers()))
    assert out["verdict"] == "pass"


# --- harness passthrough --------------------------------------------------


def test_harness_persists_details(monkeypatch) -> None:
    written: dict = {}

    class _FakeService:
        async def write_judge_verdict(self, job_id: str, gate: str, doc: dict) -> None:
            written.update(doc)

    import app.services.firestore as fs
    monkeypatch.setattr(fs, "get_job_queue_service", lambda: _FakeService())

    async def judge_fn() -> dict:
        return {"verdict": "needs_human_review", "reason": "r", "model": "a + b",
                "details": {"model_a": {}, "model_b": {}}}

    asyncio.run(run_judge_gate("job-1", GATE, judge_fn, enabled=True, sample_rate=1.0))
    assert written["verdict"] == "needs_human_review"
    assert written["details"] == {"model_a": {}, "model_b": {}}


def test_harness_details_default_none_for_other_gates(monkeypatch) -> None:
    written: dict = {}

    class _FakeService:
        async def write_judge_verdict(self, job_id: str, gate: str, doc: dict) -> None:
            written.update(doc)

    import app.services.firestore as fs
    monkeypatch.setattr(fs, "get_job_queue_service", lambda: _FakeService())

    async def judge_fn() -> dict:
        return {"verdict": "pass", "reason": "r", "model": "m"}

    asyncio.run(run_judge_gate("job-2", "gate7_x", judge_fn, enabled=True, sample_rate=1.0))
    assert written["details"] is None
