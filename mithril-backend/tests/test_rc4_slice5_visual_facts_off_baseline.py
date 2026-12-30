"""Slice 5 off baseline: with ``rc4_visual_facts_enabled`` off (the default), or with it on and the render contract
off, every keyframe request, its stored frame and the clip submit are byte-identical to the base cfbdf2455 (Slices 1-4
and CC-8 slice 2 merged). Golden: ``tests/fixtures/rc4_visual_facts_off_baseline.json``, written by running this file
on the base with ``RC4_VF_GOLDEN_WRITE=<path>`` (the switch does not exist there; setting it is a no-op). A picture
is compared by its decoded pixels (``_picture``), so the golden holds on Python 3.11's image as on the 3.12 venv.

Invented data only (P6): the neutral scene's flat.
The three contract-on entries were re-recorded on 2026-12-17 after a reviewed change of the contract's wording (the
golden's ``rerecorded`` field names them and why). S02_SH01's entries and the plans were re-recorded on 2026-12-19: a
thing partly outside the frame is placed by what the frame shows of it (``rc3_world_model.screen_box``), so its bed is
"in the bottom left", not "in the bottom"; no camera changed. Every other contract-off entry is still the base's.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import os
from pathlib import Path

import pytest

from tests.test_rc4_fact_gate import SCENE_PACKAGE, _keyframe, registered  # noqa: F401

BASE = "cfbdf2455"
GOLDEN = Path(__file__).parent / "fixtures" / "rc4_visual_facts_off_baseline.json"
WRITE = os.environ.get("RC4_VF_GOLDEN_WRITE")
OUT: dict[str, str] = {}
# (shot, contract, facts): the facts switch off with the contract on and off; on with the contract off
SCENARIOS = [("S02_SH01", True, False), ("S02_SH02", True, False), ("S02_SH01", False, False),
             ("S02_SH01", False, True)]


def _picture(v: bytes) -> dict:
    """A picture by what it shows (mode, size, decoded pixels), not by its encoding: the same pixels saved as PNG by
    another zlib (Python 3.11's image has 1.3.1, the 3.12 venv 1.2.12) compress to other bytes. Bytes that are no
    picture (the fakes' stand-ins) are digested as they are."""
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(v)) as im:
            im.load()
            return {"picture": {"mode": im.mode, "size": list(im.size),
                                "pixels": hashlib.sha256(im.tobytes()).hexdigest()}}
    except (UnidentifiedImageError, OSError, ValueError):
        return {"bytes": hashlib.sha256(v).hexdigest()}


def _digest(value) -> str:
    def norm(v):
        if isinstance(v, bytes):
            return _picture(v)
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


def _set(monkeypatch, name: str, value: bool) -> None:
    from app.config import get_settings

    if name in type(get_settings()).model_fields:  # the base has no such switch
        monkeypatch.setattr(get_settings(), name, value)


async def _draw(monkeypatch, shot, contract, facts):
    _set(monkeypatch, "rc4_render_contract_enabled", contract)
    _set(monkeypatch, "rc4_visual_facts_enabled", facts)
    calls: list = []
    try:
        from app.workers.handlers import rc4_visual_facts_check as check

        async def ask(*a, **k):
            calls.append(a)
            raise AssertionError("the fact check ran with its switch off")

        monkeypatch.setattr(check, "_ask", ask)
    except ImportError:  # the base
        pass
    out = await _keyframe(monkeypatch, shot, (SCENE_PACKAGE, None))
    assert calls == []
    return out


@pytest.mark.asyncio
@pytest.mark.parametrize("shot, contract, facts", SCENARIOS)
async def test_the_keyframe_equals_the_base(monkeypatch, registered, shot, contract, facts):  # noqa: F811
    state, _asked, result, _reads, _paid = await _draw(monkeypatch, shot, contract, facts)
    assert result["status"] == "completed", state.queue.failures
    (request, _key), = state.provider.requests
    frame = state.runs.frame
    assert "visualFacts" not in frame
    _check(f"keyframe {shot} contract={contract} facts={facts}", {
        "request": request.model_dump(), "sentPrompt": frame.get("sentPrompt"), "references": frame.get("references"),
        "factGate": {k: (frame.get("factGate") or {}).get(k) for k in ("status", "findings", "snapshot")},
        "renderContract": frame.get("renderContract"), "keys": sorted(frame)})


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_clip_submit_equals_the_base(monkeypatch, registered):  # noqa: F811
    """The clip of S02_SH01 from the keyframe drawn with the contract on and the facts switch off; its gate record
    (tested on its own) passes with every reference it sends."""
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
    _check("clip S02_SH01 contract=True facts=False", {"submits": submits, "sentPrompt": clip.get("sentPrompt"),
                                                       "factGate": clip.get("factGate"), "keys": sorted(set(clip) - ct.MODEL_FIELDS)})


def test_the_world_model_plan_equals_the_base():
    """The solver with no limit (the switch off) plans every camera as before, the steep ones included."""
    from app.core import rc3_world_model as wm
    from tests.test_rc3_world_model import FLAT

    plans = {}
    for size in ("ECU", "CU", "MCU", "MS", "WS"):
        for angle in ("eye", "high", "low", "overhead"):
            shot = {"shotId": "SH", "camera": {"size": size, "angle": angle, "toward": "C_MINA"},
                    "inFrame": [{"entity_id": "C_MINA", "screen": "center", "depth": "mid"}],
                    "people": [{"entityId": "C_MINA", "name": "Mina", "zone": "zone_bed", "posture": "lying"}],
                    "doors": {"door_front": "open"}}
            plans[f"{size}-{angle}"] = wm.shot_plan(copy.deepcopy(FLAT), shot)
    _check("world model plans", plans)


def test_zz_the_baseline_covers_every_scenario():
    keys = ({f"keyframe {s} contract={c} facts={f}" for s, c, f in SCENARIOS}
            | {"clip S02_SH01 contract=True facts=False", "world model plans"})
    if WRITE:
        assert set(OUT) == keys, sorted(keys - set(OUT))
        Path(WRITE).write_text(json.dumps({"base": BASE, "outputs": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == BASE and set(golden["outputs"]) == keys
