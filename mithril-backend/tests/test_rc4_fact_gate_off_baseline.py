"""Fact authority off-identity: with ``rc4_fact_gate_enabled`` off, every keyframe request, every clip submit and every
frame, storyboard, plan and clip write equals the **base's**, with the newest request parts on (CD-109 with the
hand-off, and S2-A): the keyframe job, the storyboard (05) job, and Step 6's plan (06) and clip jobs.

``fixtures/rc4_fact_gate_off_baseline.json`` holds the SHA-256 of each output below as the base ``b29d33faf`` (S2-A
R4-1) produced it. It was written by running this same file on a ``git archive`` of the base, with only this test
added, with ``FACT_GATE_OFF_BASELINE_WRITE=<path>``. On the head the switch is forced off and every output must hash the
same; the frame and storyboard writes are hashed whole (every key), so a ``factGate`` key written with the switch off
would fail here.

The scene is CD-106's neutral fixture (``fixtures/cd105_handoff_scene.json``: Mina, Jun, the flat ``BG:L1`` and Mina's
phone), the same as CD-109's and S2-A's baselines. Offline and $0: no provider is called.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from app.core import rc3_scene_graph as sg
from tests.test_cd105_handoff_off_baseline import CLIP_SHOTS, SHOTS
from tests.test_rc4_render_off_baseline import _norm

GOLDEN = Path(__file__).parent / "fixtures" / "rc4_fact_gate_off_baseline.json"
WRITE = os.environ.get("FACT_GATE_OFF_BASELINE_WRITE")
BASE = "b29d33faf"
SWITCH = "rc4_fact_gate_enabled"
NEWEST = ("rc3_step45_consistency_enabled", "rc3_handoff_carry_enabled", "rc3_step5_request_fixes_enabled")
CASES = ("demo", "identity", "cards", "approved")
OUT: dict[str, str] = {}


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(_norm(value), sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _check(key: str, value) -> None:
    digest = _hash(value)
    if WRITE:
        OUT[key] = digest
        return
    assert digest == json.loads(GOLDEN.read_text())["outputs"][key], key


def _settings(monkeypatch, settings) -> None:
    """The switch off (absent on the base) with the newest request parts on."""
    if SWITCH in type(settings).model_fields:
        monkeypatch.setattr(settings, SWITCH, False)
    for name in NEWEST:
        monkeypatch.setattr(settings, name, True)


@pytest.fixture(autouse=True)
def _no_image_model_left_over():
    """As ``tests/test_s2a_off_baseline.py``: no image model left in the provider's context by an earlier test."""
    from app.providers.image.gemini import IMAGE_MODEL_USED, IMAGE_USAGE

    model, usage = IMAGE_MODEL_USED.set(None), IMAGE_USAGE.set(None)
    yield
    IMAGE_USAGE.reset(usage)
    IMAGE_MODEL_USED.reset(model)


@pytest.fixture
def registered(monkeypatch):
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()


VOLATILE = frozenset({"drawnAt", "latencyMs", "updatedAt", "createdAt", "startedAt", "finishedAt", "durationMs"})


def _stable(value):
    """``value`` without the keys that hold a time or a duration, at any depth."""
    if isinstance(value, dict):
        return {k: _stable(v) for k, v in value.items() if k not in VOLATILE}
    if isinstance(value, list):
        return [_stable(v) for v in value]
    return value


def _frame_doc(frame: dict) -> dict:
    """The whole frame doc, without its times and its run configuration (which lists every switch by name, so a new
    switch changes it; E-04c pins that record's keys), at any depth."""
    return _stable({k: v for k, v in frame.items() if k not in ("runConfig", "envConfig")})


@pytest.mark.asyncio
@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("shot_id", SHOTS)
async def test_the_keyframe_equals_the_base(monkeypatch, registered, shot_id, case):
    from tests.test_cd109_off_baseline import _frame_record, run_keyframe

    def prepare(state, handler):
        _settings(monkeypatch, handler.settings)

    state, asked = await run_keyframe(monkeypatch, shot_id, case, on=True, prepare=prepare)
    assert "factGate" not in state.runs.frame
    _check(f"keyframe {shot_id} {case}", {"record": _frame_record(state, asked), "frame": _frame_doc(state.runs.frame),
                                          "failures": state.queue.failures})


@pytest.mark.asyncio
async def test_the_storyboard_job_equals_the_base(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import storyboard_job

    state = storyboard_job(monkeypatch, ("room",))
    _settings(monkeypatch, handler.settings)
    result = await handler.process_rc3_storyboard("sb-1")
    assert result["status"] == "completed", state.queue.failures
    assert len(state.sent) == 1
    assert not any("factGate" in w for w in state.runs.writes)
    writes = [_stable({k: v for k, v in w.items() if k not in ("runConfig", "envConfig")}) for w in state.runs.writes]
    _check("05", {"sent": state.sent, "writes": writes, "result": result})


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("shot_id", CLIP_SHOTS)
async def test_the_clip_equals_the_base(monkeypatch, registered, shot_id):
    """Step 6: the clip job with the demo's render switches and the newest parts on."""
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct
    from tests.test_cd105_handoff_off_baseline import DEMO_ON, clip_env

    state = clip_env(monkeypatch, shot_id)
    for name in DEMO_ON:
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", False)
    _settings(monkeypatch, handler.settings)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed", state.queue.failures
    clip = state.runs.clips[shot_id]
    assert "factGate" not in clip
    _check(f"clip {shot_id}", {
        "submits": [x.model_dump() for inst in ct.FakeSeedance.instances for x, _ in inst.submits],
        "clip": _stable({k: v for k, v in clip.items() if k not in {"runConfig", "envConfig", *ct.MODEL_FIELDS}}),
        "result": result})


@pytest.mark.asyncio
@pytest.mark.parametrize("room", [False, True])
async def test_the_video_request_job_equals_the_base(monkeypatch, registered, room):
    """Step 6: the 06 job (the clip plan) with the newest parts on."""
    from app.workers.handlers import rc3_video_request_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import video_job

    state = video_job(monkeypatch, True, room)
    _settings(monkeypatch, handler.settings)
    result = await handler.process_rc3_video_request("plan-1")
    assert result["status"] == "completed", state.queue.failures
    assert len(state.sent) == 1 and not any("factGate" in w for w in state.runs.writes)
    writes = [_stable({k: v for k, v in w.items() if k not in ("runConfig", "envConfig")}) for w in state.runs.writes]
    _check(f"06 {int(room)}", {"sent": state.sent, "writes": writes, "result": result})


def test_zz_the_baseline_covers_every_scenario():
    keys = ({f"keyframe {s} {c}" for s in SHOTS for c in CASES} | {"05"} | {f"clip {s}" for s in CLIP_SHOTS}
            | {"06 0", "06 1"})
    if WRITE:
        assert set(OUT) == keys, sorted(keys ^ set(OUT))
        Path(WRITE).write_text(json.dumps({"base": BASE, "outputs": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == BASE and set(golden["outputs"]) == keys
    assert len(keys) == 4 * len(SHOTS) + 1 + len(CLIP_SHOTS) + 2
