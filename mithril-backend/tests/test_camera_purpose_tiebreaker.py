"""Tests for #670: emotionIntensity as a tiebreaker among codebook camera candidates."""

from app.core.camera_purpose import build_camera_purpose_block
from app.core.camera_choreography import build_camera_rebalance_feedback, evaluate_camera_distribution
from app.core.storyboard_qa import evaluate_camera_purpose_qa


def test_multi_candidate_purpose_gets_tiebreaker_instruction():
    scenes = [{"sceneTitle": "s1", "scenePurpose": "danger"}]  # danger: [push_in, handheld]
    block = build_camera_purpose_block(scenes)
    assert "emotionIntensity" in block


def test_single_candidate_purpose_has_no_tiebreaker_instruction():
    scenes = [{"sceneTitle": "s1", "scenePurpose": "cliffhanger"}]  # cliffhanger: [slow_push_in] only
    block = build_camera_purpose_block(scenes)
    assert "emotionIntensity를 선택 기준" not in block


def test_unrecognized_purpose_produces_empty_block():
    scenes = [{"sceneTitle": "s1", "scenePurpose": "unknown_purpose"}]
    assert build_camera_purpose_block(scenes) == ""


def test_rebalance_feedback_no_longer_claims_hard_failure():
    dist = evaluate_camera_distribution([{"cameraTechnique": "fixed"}] * 10)
    feedback = build_camera_rebalance_feedback(dist)
    assert "절대 금지" not in feedback


def test_camera_purpose_qa_reports_mean_intensity_per_technique_non_blocking():
    scenes = [{
        "scenePurpose": "danger",
        "clips": [
            {"cameraTechnique": "push_in", "emotionIntensity": 2},
            {"cameraTechnique": "handheld", "emotionIntensity": 8},
        ],
    }]
    result = evaluate_camera_purpose_qa([], result_scenes=scenes)
    assert result.status == "pass"
    means = result.metrics["mean_emotion_intensity_by_technique"]
    assert means["push_in"] == 2
    assert means["handheld"] == 8
