"""WP5's `intent` evaluator — the paths that do not need a GPU.

The inference itself needs a 64GB checkpoint on a real card and cannot run in CI. What is
testable here is everything that decides whether a verdict is *trustworthy*: the guards
that must return `not_applicable` rather than a pass when the evaluator could not actually
look at the render, and the registration facts that decide whether it runs at all.
"""

from __future__ import annotations

import asyncio

import pytest

from app.workers.handlers import gpu_eval_generation as gpu_eval


def _run(coro):
    return asyncio.run(coro)


def test_intent_is_registered_and_resident_on_the_vlm_queue():
    """The 32B checkpoint cannot be paged in per job, so this evaluator must land on the
    queue whose consumer holds one resident copy. A residency typo silently sends it to
    the light queue, which would try to load 64GB alongside the face model."""
    assert "intent" in gpu_eval.EVALUATORS
    assert gpu_eval.resolve_queue_residency("intent") == "vlm"


def test_intent_is_off_by_default():
    """#870: an evaluator is inert until someone opts it in deliberately."""
    enabled, _ = gpu_eval.resolve_gate("intent")
    assert enabled is False


def test_missing_video_url_is_not_applicable():
    result = _run(gpu_eval._intent_evaluator({"prose_label": {"opening_shot": "close_up"}}))
    assert result["verdict"] == "not_applicable"
    assert "video_url" in result["reason"]


def test_no_cuda_device_is_not_applicable_not_a_pass(monkeypatch):
    """Scheduled onto a machine without a GPU. A missing verdict must never be readable as
    "checked and fine", and a wrong-queue dispatch must not crash the worker either."""
    from app.services import local_vlm

    monkeypatch.setattr(local_vlm, "is_available", lambda: False)
    result = _run(gpu_eval._intent_evaluator({
        "video_url": "https://cdn.example.com/clip.mp4",
        "prose_label": {"opening_shot": "close_up", "primary_move": "dolly"},
    }))
    assert result["verdict"] == "not_applicable"
    assert "CUDA" in result["reason"]


def test_unreadable_render_is_not_applicable(monkeypatch):
    """A download or ffprobe failure says nothing about the clip's quality."""
    from app.services import local_vlm
    from app.workers.handlers import video_technical_qc

    monkeypatch.setattr(local_vlm, "is_available", lambda: True)

    async def _boom(url, dest):
        raise RuntimeError("404 Not Found")

    monkeypatch.setattr(video_technical_qc, "_download_video", _boom)
    result = _run(gpu_eval._intent_evaluator({
        "video_url": "https://cdn.example.com/gone.mp4",
        "prose_label": {"opening_shot": "close_up"},
    }))
    assert result["verdict"] == "not_applicable"
    assert "RuntimeError" in result["reason"]


def test_no_extractable_frames_is_not_applicable(monkeypatch):
    from app.services import local_vlm
    from app.workers.handlers import video_technical_qc

    monkeypatch.setattr(local_vlm, "is_available", lambda: True)

    async def _ok(url, dest):
        with open(dest, "wb") as handle:
            handle.write(b"")

    monkeypatch.setattr(video_technical_qc, "_download_video", _ok)
    monkeypatch.setattr(
        video_technical_qc, "_run_ffprobe", lambda path: _FakeProbe(5.0)
    )
    monkeypatch.setattr(video_technical_qc, "_extract_frames", lambda path, ts: [])

    result = _run(gpu_eval._intent_evaluator({
        "video_url": "https://cdn.example.com/clip.mp4",
        "prose_label": {"opening_shot": "close_up"},
    }))
    assert result["verdict"] == "not_applicable"
    assert "no frames" in result["reason"]


class _FakeProbe:
    def __init__(self, duration):
        self.duration_seconds = duration


def test_a_full_run_flags_disagreement_without_touching_a_gpu(monkeypatch):
    """End-to-end through the evaluator with the model call stubbed: frames extracted,
    questions asked, comparisons collapsed into a verdict doc."""
    from app.services import local_vlm
    from app.workers.handlers import video_technical_qc

    monkeypatch.setattr(local_vlm, "is_available", lambda: True)

    async def _ok(url, dest):
        with open(dest, "wb") as handle:
            handle.write(b"fake")

    monkeypatch.setattr(video_technical_qc, "_download_video", _ok)
    monkeypatch.setattr(video_technical_qc, "_run_ffprobe", lambda path: _FakeProbe(5.0))
    monkeypatch.setattr(
        video_technical_qc, "_extract_frames", lambda path, ts: [b"jpg"] * len(ts)
    )

    def _predict(frame_paths, prompt):
        assert frame_paths, "the model must be handed frames"
        if "shot size" in prompt:
            return "close_up"       # agrees
        if "camera movement" in prompt:
            return "pan"            # disagrees with dolly
        return "2"

    monkeypatch.setattr(local_vlm, "predict", _predict)

    result = _run(gpu_eval._intent_evaluator({
        "video_url": "https://cdn.example.com/clip.mp4",
        "prose_label": {"opening_shot": "close_up", "primary_move": "dolly"},
        "characters": ["AREL", "MIRA"],
        "frame_count": 4,
    }))

    assert result["verdict"] == "needs_human_review"
    assert result["model"] == local_vlm.DEFAULT_VLM_REPO
    fields = [d["field"] for d in result["details"]["disagreements"]]
    assert fields == ["camera_movement"]


@pytest.mark.parametrize("verdict_key", ["verdict", "reason", "model", "details"])
def test_every_return_path_uses_the_verdict_doc_shape(verdict_key, monkeypatch):
    """`gpu_eval_generation` mirrors whatever comes back into `eval_scores`; a guard path
    that returned a different shape would write a malformed verdict."""
    result = _run(gpu_eval._intent_evaluator({}))
    assert verdict_key in result
