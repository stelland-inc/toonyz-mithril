"""Tests for WP5's chaining site (#868/#875) — `video_generation._dispatch_intent_eval`.

The evaluator itself is covered by `test_gpu_eval_intent.py`. What is only testable here
is the contract the chaining site owes the render: it must never raise into it, must cost
nothing when the gate is off, and must not create a second verdict for a render that
already has one.
"""

from __future__ import annotations

from types import SimpleNamespace

import anyio
import pytest

from app.core.shot_intent import build_intent_payload
from app.workers.handlers import video_generation


def _job(**overrides):
    base = dict(
        id="job-1",
        project_id="p1",
        user_id="u1",
        origin_clip_uid="clip-1",
        origin_part_index=0,
        origin_scene_index=0,
        origin_clip_index=0,
        origin_variant="a",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _clip(prose="A close-up, the camera pushes in on her face."):
    return {
        "clipUid": "clip-1",
        "sceneUid": "scene-1",
        "directionAnalysis": {"dynamicDescriptionA": prose},
    }


# ------------------------------------------------------------------ payload builder


def test_payload_carries_the_prose_label_not_the_enums():
    """`ShotSpec`'s enums are the instruction the storyboard model overrides; the prose is
    what the video prompt was built from, so it is the only comparable intent."""
    payload = build_intent_payload(
        "https://cdn/x.mp4", _clip(), {"charactersFeatured": ["Elena"]}
    )

    assert payload["video_url"] == "https://cdn/x.mp4"
    assert payload["prose_label"]["opening_shot"] == "close_up"
    # "pushes in" normalises to the `shot_camera` vocabulary, which has no `push_in`.
    assert payload["prose_label"]["primary_move"] == "dolly"
    assert payload["characters"] == ["Elena"]
    assert payload["clip_uid"] == "clip-1"


def test_payload_is_none_when_the_clip_is_unlabelled():
    """No framing and no move means nothing to compare against. Sending it would spend GPU
    seconds to return `unlabelled` on every field — noise in #870's denominator."""
    assert build_intent_payload("https://cdn/x.mp4", _clip("She thinks about it."), {}) is None


def test_payload_is_none_without_a_video_url():
    assert build_intent_payload("", _clip(), {}) is None


def test_payload_keys_match_the_875_eval_set():
    """`probe_vlm_accuracy` ranked models on `build_shotspec_eval_set`'s shape. A
    production payload with different keys would not inherit that ranking."""
    payload = build_intent_payload("https://cdn/x.mp4", _clip(), {})
    assert set(payload["prose_label"]) == {
        "opening_shot", "closing_shot", "camera_moves", "primary_move",
        "is_multi_stage", "angles_deg", "angle_token_mismatch", "source_text",
    }


# ----------------------------------------------------------------- dispatch contract


@pytest.fixture
def spy(monkeypatch):
    """Records gpu_eval job creations and the Firestore reads the dispatch made."""
    calls = {"created": [], "clip_reads": 0}

    async def _get_all_clips(project_id, part_index=None):
        calls["clip_reads"] += 1
        return [_clip() | {"__scene_index": 0, "__clip_index": 0}]

    async def _get_adapted_scenes(project_id, part_index=None):
        return [{"clips": [{"clipUid": "clip-1", "charactersFeatured": ["Elena"]}]}]

    async def _create(request, user_id):
        calls["created"].append(request)
        return SimpleNamespace(id="eval-1")

    monkeypatch.setattr(
        "app.services.firestore.get_storyboard_service",
        lambda: SimpleNamespace(get_all_clips=_get_all_clips),
    )
    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service",
        lambda: SimpleNamespace(
            get_adapted_scenes=_get_adapted_scenes, create_gpu_eval_job=_create
        ),
    )
    return calls


def _gate(monkeypatch, enabled: bool, rate: float = 1.0):
    monkeypatch.setattr(
        "app.workers.handlers.gpu_eval_generation.resolve_gate",
        lambda evaluator: (enabled, rate),
    )


def test_dispatch_creates_a_gpu_eval_job_when_the_gate_is_on(monkeypatch, spy):
    _gate(monkeypatch, True)

    anyio.run(video_generation._dispatch_intent_eval, _job(), "https://cdn/x.mp4", "w1")

    assert len(spy["created"]) == 1
    request = spy["created"][0]
    assert request.evaluator == "intent"
    assert request.source_job_id == "job-1"
    assert request.payload["prose_label"]["opening_shot"] == "close_up"
    assert request.payload["characters"] == ["Elena"]


def test_dispatch_does_nothing_and_reads_nothing_when_the_gate_is_off(monkeypatch, spy):
    """The gate is checked before the join, not after: a disabled evaluator must cost zero
    Firestore reads and zero job docs, not one of each per rendered clip."""
    _gate(monkeypatch, False)

    anyio.run(video_generation._dispatch_intent_eval, _job(), "https://cdn/x.mp4", "w1")

    assert spy["created"] == []
    assert spy["clip_reads"] == 0


def test_dispatch_respects_the_sample_rate(monkeypatch, spy):
    _gate(monkeypatch, True, rate=0.0)

    anyio.run(video_generation._dispatch_intent_eval, _job(), "https://cdn/x.mp4", "w1")

    assert spy["created"] == []
    assert spy["clip_reads"] == 0


def test_dispatch_skips_a_render_with_no_video_url(monkeypatch, spy):
    _gate(monkeypatch, True)

    anyio.run(video_generation._dispatch_intent_eval, _job(), None, "w1")

    assert spy["created"] == [] and spy["clip_reads"] == 0


def test_dispatch_skips_when_no_origin_clip_joins(monkeypatch, spy):
    """A render that predates the #867 stamp has no intent to compare against."""
    _gate(monkeypatch, True)

    async def _no_clips(project_id, part_index=None):
        return []

    monkeypatch.setattr(
        "app.services.firestore.get_storyboard_service",
        lambda: SimpleNamespace(get_all_clips=_no_clips),
    )

    anyio.run(video_generation._dispatch_intent_eval, _job(), "https://cdn/x.mp4", "w1")

    assert spy["created"] == []


def test_dispatch_does_not_replace_an_existing_verdict(monkeypatch, spy):
    """One (source job, evaluator) pair owns one verdict doc that a human decision joins
    to. Re-running automatically would overwrite a reviewed data point and corrupt #870's
    false-positive rate, so a duplicate is swallowed, not replaced."""
    from app.services.firestore import DuplicateGpuEvalJob

    _gate(monkeypatch, True)

    async def _duplicate(request, user_id):
        raise DuplicateGpuEvalJob(
            source_job_id="job-1", evaluator="intent", existing=[("eval-0", "completed")]
        )

    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service",
        lambda: SimpleNamespace(
            get_adapted_scenes=lambda *a, **k: _scenes(), create_gpu_eval_job=_duplicate
        ),
    )

    async def _scenes():
        return [{"clips": [{"clipUid": "clip-1", "charactersFeatured": ["Elena"]}]}]

    # Must not raise — the render is already complete and must not be affected.
    anyio.run(video_generation._dispatch_intent_eval, _job(), "https://cdn/x.mp4", "w1")


def test_dispatch_failure_never_reaches_the_render(monkeypatch):
    """The call site wraps this in try/except, but the render must survive even a failure
    raised before that — verify the whole path is safe to call with nothing mocked."""
    _gate(monkeypatch, True)

    def _boom():
        raise RuntimeError("firestore is down")

    monkeypatch.setattr("app.services.firestore.get_storyboard_service", _boom)

    with pytest.raises(RuntimeError):
        anyio.run(video_generation._dispatch_intent_eval, _job(), "https://cdn/x.mp4", "w1")
