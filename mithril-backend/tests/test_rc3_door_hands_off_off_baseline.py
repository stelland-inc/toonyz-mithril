"""Hands off the door, off-identity: with ``rc3_door_hands_off_enabled`` off and **S2-A on** (with CD-109's switches),
every request equals the **base's**: the keyframe requests, the 05 and 06 jobs' requests and writes, the clip's
request, and every stamped text they are built from.

``fixtures/rc3_door_hands_off_off_baseline.json`` holds the SHA-256 of each output below as the base ``2c330bcea``
produced it. It was written by running this same file on a ``git archive`` of the base, with only this test added (and
app/config.py's new field, which this file never reads), with ``DOOR_HANDS_OFF_OFF_BASELINE_WRITE=<path>``. On the head
the switch is forced off and every output must hash the same.

The scene is CD-106's neutral fixture (Mina inside her flat, Jun in the corridor), with Jun's S03_SH06 intent set to a
foot block ("wedge his shoe into the door gap"), so every reader the switch would change has its evidence: the door is
blocked by Jun during S03_SH06 and at S03_SH07's start. The clip and 06 also run on S03_SH07.

Offline and $0: no provider is called.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from app.core import rc3_scene_graph as sg
from tests.test_cd105_handoff_off_baseline import CLIP_SHOTS, SHOTS
from tests.test_cd106_shot_facts_off_baseline import scene_doc
from tests.test_rc4_render_off_baseline import _norm

GOLDEN = Path(__file__).parent / "fixtures" / "rc3_door_hands_off_off_baseline.json"
WRITE = os.environ.get("DOOR_HANDS_OFF_OFF_BASELINE_WRITE")
BASE = "2c330bcea"
SWITCH = "rc3_door_hands_off_enabled"
S2A = "rc3_step5_request_fixes_enabled"
OUT: dict[str, str] = {}
CASES = ("demo", "demo_carry_off", "identity", "cards", "approved")
FOOT_INTENT = "wedge his shoe into the door gap to stop it closing"


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(_norm(value), sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _check(key: str, value) -> None:
    digest = _hash(value)
    if WRITE:
        OUT[key] = digest
        return
    assert digest == json.loads(GOLDEN.read_text())["outputs"][key], key


def _off(monkeypatch, settings) -> None:
    """The switch off (absent on the base), with S2-A and CD-109's switches on."""
    if SWITCH in type(settings).model_fields:
        monkeypatch.setattr(settings, SWITCH, False)
    for name in ("rc3_step45_consistency_enabled", "rc3_handoff_carry_enabled", S2A):
        monkeypatch.setattr(settings, name, True)


def _foot(doc: dict) -> dict:
    """Jun's S03_SH06 intent as a foot block, and SCENE_03 inheriting from SCENE_02 (the engine's chain)."""
    doc["stateChain"] = [{"sceneId": "SCENE_02", "inheritsFrom": None, "timeline": "main"},
                         {"sceneId": "SCENE_03", "inheritsFrom": "SCENE_02", "timeline": "main"}]
    for shot in doc["sceneGraphs"]["SCENE_03"]["graph"]["scene"]["shots"]:
        if shot["shot_id"] == "S03_SH06":
            for p in shot.get("performances") or []:
                if p.get("entity_id") == "C_JUN":
                    p["intent"] = FOOT_INTENT
    return doc


@pytest.fixture(autouse=True)
def _no_image_model_left_over():
    """As in ``tests/test_s2a_off_baseline.py``: no image model left in the provider's context by another test."""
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


# --- pure, inside S2-A's context (as the jobs read them) -----------------------------------------------------------------


@pytest.mark.parametrize("shot_id", SHOTS)
def test_the_pure_outputs_equal_the_base(registered, shot_id):
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_step5_request_fixes as fx
    from app.core import rc3_visual_qa
    from tests.test_cd105_handoff_off_baseline import FIX

    doc = _foot(scene_doc())
    out: dict = {}
    with fx.applied(True):
        fx.prime(doc)
        facts = carry.facts_for_shot(doc, shot_id, first_frame=True, partners=True, consistency=True,
                                     performance=True, face_hidden={"C_JUN"})
        out["facts:consistency"] = facts
        out["shot_facts"] = carry.shot_facts(doc, [shot_id], skipped=[])
        for first_frame in (False, True):
            out[f"staging:{int(first_frame)}"] = sg.staging_for_shot(
                doc, shot_id, {}, continuity=True, sheet_look=True, first_frame=first_frame, split_place=True,
                handoff=True, **({"partners": True} if facts and facts.get("partners") else {}))
        items = rc3_visual_qa.keyframe_checklist(doc, shot_id, conditions=True, sheet_look=True, keyframe_fixes=True,
                                                 place_record=FIX["placeRecord"], structured=True)
        out["checklist"] = carry.checklist(items, facts)
    _check(f"pure {shot_id}", out)


# --- keyframe ------------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("shot_id", SHOTS)
async def test_the_keyframe_requests_equal_the_base(monkeypatch, registered, shot_id, case):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_cd109_off_baseline import _frame_record, run_keyframe

    def prepare(state, _handler):
        _off(monkeypatch, handler.settings)
        _foot(state.runs.direction)

    state, asked = await run_keyframe(monkeypatch, shot_id, case, on=True, prepare=prepare)
    _check(f"keyframe {shot_id} {case}", _frame_record(state, asked))


# --- 05, 06 and the clip -------------------------------------------------------------------------------------------------


def _writes(writes: list[dict]) -> list[dict]:
    return [{k: v for k, v in w.items() if k not in ("runConfig", "envConfig")} for w in writes]


@pytest.mark.asyncio
async def test_the_storyboard_job_equals_the_base(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import storyboard_job

    state = storyboard_job(monkeypatch, ("room",))
    _foot(state.runs.direction)
    _off(monkeypatch, handler.settings)
    result = await handler.process_rc3_storyboard("sb-1")
    assert result["status"] == "completed", state.queue.failures
    assert len(state.sent) == 1
    _check("05", {"sent": state.sent, "writes": _writes(state.runs.writes)})


@pytest.mark.asyncio
@pytest.mark.parametrize("shot_id", ["S03_SH04", "S03_SH07"])
@pytest.mark.parametrize("room", [False, True])
async def test_the_video_instruction_job_equals_the_base(monkeypatch, registered, room, shot_id):
    from app.workers.handlers import rc3_video_request_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import video_job

    state = video_job(monkeypatch, True, room)
    runs = state.runs
    runs.direction["direction"]["shots"][0]["shot_id"] = shot_id
    runs.storyboard["storyboard"]["frames"][0]["shot_id"] = shot_id
    runs.frames[0]["shotId"] = shot_id
    _foot(runs.direction)
    _off(monkeypatch, handler.settings)
    result = await handler.process_rc3_video_request("plan-1")
    assert result["status"] == "completed", state.queue.failures
    assert len(state.sent) == 1
    _check(f"06 {shot_id} {int(room)}", {"sent": state.sent, "writes": _writes(state.runs.writes)})


@pytest.mark.asyncio
@pytest.mark.parametrize("shot_id", CLIP_SHOTS)
async def test_the_clip_request_equals_the_base(monkeypatch, registered, shot_id):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests.test_cd105_handoff_off_baseline import DEMO_ON, clip_env

    state = clip_env(monkeypatch, shot_id)
    _foot(state.runs.direction)
    for name in DEMO_ON:
        monkeypatch.setattr(handler.settings, name, True)
    _off(monkeypatch, handler.settings)
    monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", False)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed", state.queue.failures
    clip = state.runs.clips[shot_id]
    _check(f"clip {shot_id}", {"stagingBlock": clip.get("stagingBlock"), "sentPrompt": clip.get("sentPrompt"),
                               "prompt": clip.get("prompt")})


def test_zz_the_baseline_covers_every_scenario():
    keys = ({f"pure {s}" for s in SHOTS} | {f"keyframe {s} {c}" for s in SHOTS for c in CASES} | {"05"}
            | {f"06 {s} {r}" for s in ("S03_SH04", "S03_SH07") for r in (0, 1)} | {f"clip {s}" for s in CLIP_SHOTS})
    if WRITE:
        assert set(OUT) == keys, sorted(keys ^ set(OUT))
        Path(WRITE).write_text(json.dumps({"base": BASE, "outputs": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == BASE and set(golden["outputs"]) == keys and len(keys) == len(SHOTS) * 6 + 9
