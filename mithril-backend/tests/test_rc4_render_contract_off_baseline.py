"""Slice 4 off baseline: with ``rc4_render_contract_enabled`` off (the default), or with it on and the fact gate off,
every keyframe and clip request is byte-identical to the base f49de0e45 (Slice 3 merged). Golden:
``tests/fixtures/rc4_render_contract_off_baseline.json``, written by running this file on the base with
``RC4_CONTRACT_GOLDEN_WRITE=<path>`` (the switch does not exist there; setting it is a no-op).
One deliberate change since (demo 2026-12-19, shot 2-1): a thing partly outside the frame is placed by what the frame shows
of it (``rc3_world_model.screen_box``), so S02_SH01's bed is "in the bottom left", not "in the bottom"; nothing else.

Invented data only (P6): the neutral scene's flat with a 05 text that the contract would screen.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

from tests.test_rc4_fact_gate import SCENE_PACKAGE, _keyframe, registered  # noqa: F401

BASE = "f49de0e45"
GOLDEN = Path(__file__).parent / "fixtures" / "rc4_render_contract_off_baseline.json"
WRITE = os.environ.get("RC4_CONTRACT_GOLDEN_WRITE")
OUT: dict[str, str] = {}
PROSE = {"start_state": "Mina lies on the single bed. Across the room, the shoe shelf stands by the door in the "
                        "background.",
         "visual_instruction": "Soft morning light. Render a medium shot."}
SCENARIOS = [("S02_SH01", True, False), ("S02_SH02", True, False), ("S02_SH01", False, True)]


def _digest(value) -> str:
    def norm(v):
        if isinstance(v, bytes):
            return {"bytes": hashlib.sha256(v).hexdigest()}
        if isinstance(v, dict):
            return {k: norm(x) for k, x in v.items()}
        if isinstance(v, list | tuple):
            return [norm(x) for x in v]
        return v

    return hashlib.sha256(json.dumps(norm(value), sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _check(key: str, value) -> None:
    OUT[key] = _digest(value)
    if not WRITE:
        golden = json.loads(GOLDEN.read_text())
        assert golden["outputs"][key] == OUT[key], key


async def _draw(monkeypatch, shot, gate, contract):
    from app.config import get_settings
    from app.workers.handlers import rc3_frame_generation as handler

    if "rc4_render_contract_enabled" in type(get_settings()).model_fields:  # the base has no such switch
        monkeypatch.setattr(get_settings(), "rc4_render_contract_enabled", contract)

    def prep(state):
        state.runs.storyboard["storyboard"]["frames"][0].update(PROSE)

    if not gate:
        real = monkeypatch.setattr

        def no_gate(target, name, value, *a, **k):
            if name == "rc4_fact_gate_enabled":
                value = False
            return real(target, name, value, *a, **k)

        monkeypatch.setattr = no_gate  # type: ignore[method-assign]
        try:
            out = await _keyframe(monkeypatch, shot, (SCENE_PACKAGE, None), prep)
        finally:
            monkeypatch.setattr = real  # type: ignore[method-assign]
        assert handler.settings.rc4_fact_gate_enabled is False
        return out
    return await _keyframe(monkeypatch, shot, (SCENE_PACKAGE, None), prep)


@pytest.mark.asyncio
@pytest.mark.parametrize("shot, gate, contract", SCENARIOS)
async def test_the_keyframe_request_equals_the_base(monkeypatch, registered, shot, gate, contract):  # noqa: F811
    state, _asked, result, _reads, _paid = await _draw(monkeypatch, shot, gate, contract)
    assert result["status"] == "completed", state.queue.failures
    (request, _key), = state.provider.requests
    frame = state.runs.frame
    _check(f"keyframe {shot} gate={gate} contract={contract}", {
        "request": request.model_dump(), "sentPrompt": frame.get("sentPrompt"), "references": frame.get("references"),
        "factGate": {k: (frame.get("factGate") or {}).get(k) for k in ("status", "findings", "snapshot")},
        "keys": sorted(frame)})


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_clip_submit_equals_the_base(monkeypatch, registered):  # noqa: F811
    """The clip of S02_SH01 from the keyframe drawn with the gate on and the contract off; its gate record (tested on
    its own) passes with every reference it sends."""
    from app.services import rc4_fact_gate as gate_service
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct
    from tests.test_cd105_handoff_off_baseline import clip_env

    keyframe, *_ = await _draw(monkeypatch, "S02_SH01", True, False)
    state = clip_env(monkeypatch, "S02_SH01")
    state.runs.direction.clear()
    state.runs.direction.update(copy.deepcopy(keyframe.runs.direction))
    state.runs.direction["assetSources"]["BG:L1"].update(sheetType="background", docId="bg-l1")
    state.runs.storyboard["storyboard"]["frames"] = copy.deepcopy(keyframe.runs.storyboard["storyboard"]["frames"])
    state.runs.frames = [{**state.runs.frames[0], **copy.deepcopy(keyframe.runs.frame), "shotId": "S02_SH01"}]
    monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", False)

    async def package(runs, project_id, run_id):
        return SCENE_PACKAGE, None

    async def fact_gate(runs, ids, run_id, direction_doc, storyboard_doc, shot_id, frame, sources, live, refs,
                        request, keep=None):
        from app.core import rc4_fact_gate as g

        approved = {r["imageRef"]: g.STEP3 for r in request["references"] if r.get("imageRef")}
        return {"schema": g.SCHEMA, "shotId": shot_id, "status": g.PASS, "findings": [], "tasks": [],
                "versions": {}}, approved

    monkeypatch.setattr(gate_service, "package", package)
    monkeypatch.setattr(handler, "_fact_gate", fact_gate)
    monkeypatch.setattr(handler.rc3_video, "storyboard_approved", lambda *a, **k: True)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed", state.queue.failures
    submits = [s.model_dump() for inst in ct.FakeSeedance.instances for s, _ in inst.submits]
    clip = state.runs.clips["S02_SH01"]
    _check("clip S02_SH01 gate=True contract=False", {"submits": submits, "sentPrompt": clip.get("sentPrompt"),
                                                      "keys": sorted(set(clip) - ct.MODEL_FIELDS)})


def test_zz_the_baseline_covers_every_scenario():
    keys = {f"keyframe {s} gate={g} contract={c}" for s, g, c in SCENARIOS} | {"clip S02_SH01 gate=True contract=False"}
    if WRITE:
        assert set(OUT) == keys, sorted(keys - set(OUT))
        Path(WRITE).write_text(json.dumps({"base": BASE, "outputs": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == BASE and set(golden["outputs"]) == keys
