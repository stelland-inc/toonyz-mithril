"""Hard-scene tagging handler (#971): orchestration, failure isolation, gate OFF."""

from __future__ import annotations

import json
from types import SimpleNamespace

import anyio
import pytest

from app.core.errors import ContentPolicyBlockedError
from app.core.hard_scene import effective_texts
from app.workers.handlers import hard_scene_tagging as handler

BEAT_DA = {
    "staticDescription": "A rooftop at night.",
    "beats": [{"t": 0, "action": "Mina grabs Joon's wrist hard."}],
    "cameraMove": "static",
}
LEGACY_DA = {
    "staticDescription": "A quiet kitchen.",
    "videoPromptA": "Setting: A quiet kitchen. Action: Mina pours tea slowly. Camera: static.",
}


def _settings(**over):
    base = dict(
        hard_scene_tagging_enabled=True,
        hard_scene_llm_provider="gemini",
        hard_scene_llm_model="gemini-2.5-flash",
        hard_scene_max_clips_per_call=10,
        hard_scene_policy_version="0.1-m1",
        hard_scene_disabled_codes_csv="",
        gemini_api_key="k",
    )
    base.update(over)
    return SimpleNamespace(**base)


class _Storyboard:
    def __init__(self, clips, outcome="written"):
        self.clips, self.outcome, self.writes = clips, outcome, []

    async def get_all_clips(self, project_id, part_index=None):
        return self.clips

    async def update_clip_hard_scene(self, project_id, scene, clip, doc, part_index=None):
        self.writes.append((scene, clip, doc, part_index))
        return self.outcome


class _Queue:
    def __init__(self, job):
        self.job, self.verdicts = job, []

    async def get_job(self, job_id):
        return self.job

    async def write_judge_verdict(self, job_id, gate, doc):
        self.verdicts.append((gate, doc))


class _Provider:
    def __init__(self, respond):
        self.respond, self.calls = respond, []

    async def generate_structured(self, model, prompt, schema, **kwargs):
        self.calls.append(prompt)
        result = self.respond(prompt)
        if isinstance(result, Exception):
            raise result
        return result, SimpleNamespace(input_tokens=1, output_tokens=1)


def _clip(scene, clip, da):
    return {"__scene_index": scene, "__clip_index": clip, "directionAnalysis": da}


def _wire(monkeypatch, clips, respond, settings=None, outcome="written"):
    storyboard, queue = _Storyboard(clips, outcome), _Queue(SimpleNamespace(project_id="p1", part_index=0))
    provider = _Provider(respond)
    monkeypatch.setattr(handler, "get_settings", lambda: settings or _settings())
    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: queue)
    monkeypatch.setattr("app.services.firestore.get_storyboard_service", lambda: storyboard)
    monkeypatch.setattr("app.providers.llm.registry.get_llm_provider", lambda _id: provider)
    return storyboard, queue, provider


def _answer_all(codes=(), quote=None):
    """Respond to every `clip_key` in the prompt with `codes`, quoting `quote` for each."""
    def respond(prompt):
        payload = prompt.split("<clips>")[1].split("</clips>")[0]
        keys = [i["clip_key"] for i in json.loads(payload)]
        return {"results": [
            {"clip_key": k, "codes": list(codes), "needs_review": False, "review_reasons": [],
             "evidence": [{"code": c, "quote": quote} for c in codes]}
            for k in keys
        ]}
    return respond


def _run(job_id="job-1"):
    return anyio.run(handler.run_hard_scene_tagging, job_id)


def test_gate_off_calls_nothing(monkeypatch):
    storyboard, queue, provider = _wire(monkeypatch, [_clip(0, 0, BEAT_DA)], _answer_all(),
                                        settings=_settings(hard_scene_tagging_enabled=False))
    assert _run()["status"] == "disabled"
    assert provider.calls == [] and storyboard.writes == [] and queue.verdicts == []


def test_beat_clip_makes_one_entry_and_legacy_at_most_four(monkeypatch):
    storyboard, _, _ = _wire(monkeypatch, [_clip(0, 0, BEAT_DA), _clip(0, 1, LEGACY_DA)], _answer_all())
    assert _run()["status"] == "tagged"
    by_clip = {(s, c): doc for s, c, doc, _ in storyboard.writes}
    assert len(by_clip[(0, 0)]["byText"]) == 1
    assert 1 <= len(by_clip[(0, 1)]["byText"]) <= 4
    assert set(by_clip[(0, 0)]["byText"]) == set(effective_texts(BEAT_DA))
    assert all(a["status"] == "assessed" and a["level"] == 0 for a in by_clip[(0, 0)]["byText"].values())


def test_writes_carry_part_index_and_da_job_id(monkeypatch):
    storyboard, _, _ = _wire(monkeypatch, [_clip(2, 3, BEAT_DA)], _answer_all())
    _run("job-9")
    scene, clip, doc, part = storyboard.writes[0]
    assert (scene, clip, part, doc["daJobId"]) == (2, 3, 0, "job-9")


def test_tagger_exception_withholds_and_never_raises(monkeypatch):
    storyboard, _, _ = _wire(monkeypatch, [_clip(0, 0, BEAT_DA)], lambda p: RuntimeError("boom"))
    assert _run()["status"] == "tagged"
    entry = next(iter(storyboard.writes[0][2]["byText"].values()))
    assert entry["status"] == "withheld" and entry["withheldReason"] == "call_failed"


def test_safety_block_becomes_blocked(monkeypatch):
    storyboard, _, _ = _wire(monkeypatch, [_clip(0, 0, BEAT_DA)], lambda p: ContentPolicyBlockedError("nope"))
    _run()
    entry = next(iter(storyboard.writes[0][2]["byText"].values()))
    assert entry["withheldReason"] == "blocked"


def test_disabled_code_is_dropped_before_grading(monkeypatch):
    quote = "grabs Joon's wrist hard"
    storyboard, _, _ = _wire(monkeypatch, [_clip(0, 0, BEAT_DA)], _answer_all(("A2",), quote),
                             settings=_settings(hard_scene_disabled_codes_csv="A2"))
    _run()
    entry = next(iter(storyboard.writes[0][2]["byText"].values()))
    assert entry["status"] == "assessed" and entry["codes"] == [] and entry["level"] == 0


def test_code_with_backed_quote_is_graded(monkeypatch):
    storyboard, _, _ = _wire(monkeypatch, [_clip(0, 0, BEAT_DA)], _answer_all(("A2",), "grabs Joon's wrist hard"))
    _run()
    entry = next(iter(storyboard.writes[0][2]["byText"].values()))
    assert entry["level"] == 2 and entry["codes"] == ["A2"]


def test_identical_texts_share_one_call_slot(monkeypatch):
    _, _, provider = _wire(monkeypatch, [_clip(0, 0, BEAT_DA), _clip(0, 1, BEAT_DA)], _answer_all())
    _run()
    payload = provider.calls[0].split("<clips>")[1].split("</clips>")[0]
    assert len(json.loads(payload)) == 1


def test_batches_respect_max_clips_per_call(monkeypatch):
    clips = [_clip(0, i, {**BEAT_DA, "beats": [{"t": 0, "action": f"Mina waves number {i} slowly."}]}) for i in range(5)]
    _, _, provider = _wire(monkeypatch, clips, _answer_all(), settings=_settings(hard_scene_max_clips_per_call=2))
    _run()
    assert len(provider.calls) == 3


def test_stale_write_outcome_is_counted_not_raised(monkeypatch):
    _, queue, _ = _wire(monkeypatch, [_clip(0, 0, BEAT_DA)], _answer_all(), outcome="stale")
    assert _run()["writes"] == {"stale": 1}
    assert queue.verdicts[0][1]["details"]["writes"] == {"stale": 1}


def test_clips_without_da_are_skipped(monkeypatch):
    storyboard, _, provider = _wire(monkeypatch, [{"__scene_index": 0, "__clip_index": 0}], _answer_all())
    assert _run()["clips"] == 0
    assert provider.calls == [] and storyboard.writes == []


def test_summary_logs_no_prompt_text(monkeypatch, caplog):
    _wire(monkeypatch, [_clip(0, 0, BEAT_DA)], _answer_all(("A2",), "grabs Joon's wrist hard"))
    with caplog.at_level("INFO"):
        _run()
    assert "wrist" not in caplog.text and "rooftop" not in caplog.text


def test_clip_over_size_cap_is_withheld_and_the_rest_still_written(monkeypatch):
    monkeypatch.setattr("app.core.hard_scene.MAX_DOC_BYTES", 600)

    def respond(prompt):
        payload = prompt.split("<clips>")[1].split("</clips>")[0]
        return {"results": [
            {"clip_key": i["clip_key"], "codes": [], "evidence": [], "needs_review": True,
             "review_reasons": ["x" * 200] * 3}
            for i in json.loads(payload)
        ]}

    storyboard, _, _ = _wire(monkeypatch, [_clip(0, 0, BEAT_DA), _clip(0, 1, BEAT_DA)], respond)
    assert _run()["writes"] == {"written": 2}
    for _, _, doc, _ in storyboard.writes:
        entry = next(iter(doc["byText"].values()))
        assert entry["status"] == "withheld" and entry["withheldReason"] == "invalid_response"


# --- dispatch from the Direction Analysis handler (plan step 9, riskiest step) ------------------


class _Kiq:
    def __init__(self, error=None):
        self.error, self.calls = error, []

    async def __call__(self, job_id):
        self.calls.append(job_id)
        if self.error:
            raise self.error


def _wire_dispatch(monkeypatch, enabled=True, error=None):
    from app.workers import tasks
    from app.workers.handlers import direction_analysis_generation as da

    kiq = _Kiq(error)
    monkeypatch.setattr(tasks.run_hard_scene_tagging_job, "kiq", kiq)
    monkeypatch.setattr(da, "settings", _settings(hard_scene_tagging_enabled=enabled))
    return da, kiq


def test_dispatch_gate_off_sends_nothing(monkeypatch):
    da, kiq = _wire_dispatch(monkeypatch, enabled=False)
    anyio.run(da._dispatch_hard_scene_tagging, "job-1", 3)
    assert kiq.calls == []


def test_dispatch_skips_a_job_that_updated_no_clips(monkeypatch):
    da, kiq = _wire_dispatch(monkeypatch)
    anyio.run(da._dispatch_hard_scene_tagging, "job-1", 0)
    assert kiq.calls == []


def test_dispatch_sends_the_da_job_id(monkeypatch):
    da, kiq = _wire_dispatch(monkeypatch)
    anyio.run(da._dispatch_hard_scene_tagging, "job-1", 3)
    assert kiq.calls == ["job-1"]


def test_dispatch_failure_never_raises_into_the_completed_da_job(monkeypatch):
    # A raise here would reach process_direction_analysis's retry `except` and fail_job a completed job.
    da, kiq = _wire_dispatch(monkeypatch, error=ConnectionError("redis down"))
    anyio.run(da._dispatch_hard_scene_tagging, "job-1", 3)
    assert kiq.calls == ["job-1"]
