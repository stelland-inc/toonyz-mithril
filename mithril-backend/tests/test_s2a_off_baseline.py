"""S2-A off-identity: with ``rc3_step5_request_fixes_enabled`` off, every request CD-109 builds **with its own switch
on** (and the hand-off switch on) equals the **base's**: the keyframe requests, the 05 and 06 jobs' requests and
writes, and every stamped text they are built from.

``fixtures/s2a_off_baseline.json`` holds the SHA-256 of each output below as the base ``58ed32939`` (CD-110) produced
it. It was written by running this same file on a ``git archive`` of the base, with only this test added, with
``S2A_OFF_BASELINE_WRITE=<path>``. On the head the switch is forced off and every output must hash the same.

The scene is CD-106's neutral fixture (``fixtures/cd105_handoff_scene.json`` with Mina's phone): every case S2-A
touches is in it: a camera inside at the open door looking out (S03_SH02), a door blocked during a shot (S03_SH06) and
at a shot's start (S03_SH07), a phone description with a momentary state carried from SCENE_02 into SCENE_03 (S03_SH08)
and established in SCENE_02 (S02_SH01, S02_SH02).

- keyframe, per shot and per case (CD-109's five: ``demo``, ``demo_carry_off``, ``identity``, ``cards``,
  ``approved``), CD-109 on: every image request, STAGING, sent prompt, references, identity choice, spec check, SET
  placement, env trace and the questions the check asked;
- pure, per shot, CD-109's reads: the hand-off facts with ``consistency`` (and its PERFORMANCE), STAGING with the
  hand-off, the keyframe check, and the 05/06 shot facts; the worker's picture step (``_outside_picture``);
- the 05 job and the 06 job with CD-109 on: what reached ``call_stage`` and the writes (without the run
  configuration, whose new key is pinned by E-04c).

Offline and $0: no provider is called.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core import rc3_scene_graph as sg
from tests.test_cd105_handoff_off_baseline import SHOTS
from tests.test_cd106_shot_facts_off_baseline import scene_doc
from tests.test_rc4_render_off_baseline import _norm

GOLDEN = Path(__file__).parent / "fixtures" / "s2a_off_baseline.json"
WRITE = os.environ.get("S2A_OFF_BASELINE_WRITE")
BASE = "58ed32939"
SWITCH = "rc3_step5_request_fixes_enabled"
OUT: dict[str, str] = {}
CASES = ("demo", "demo_carry_off", "identity", "cards", "approved")


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(_norm(value), sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _check(key: str, value) -> None:
    digest = _hash(value)
    if WRITE:
        OUT[key] = digest
        return
    assert digest == json.loads(GOLDEN.read_text())["outputs"][key], key


def _off(monkeypatch, settings) -> None:
    """The switch off (absent on the base) with CD-109's switches on."""
    if SWITCH in type(settings).model_fields:
        monkeypatch.setattr(settings, SWITCH, False)
    for name in ("rc3_step45_consistency_enabled", "rc3_handoff_carry_enabled"):
        monkeypatch.setattr(settings, name, True)


@pytest.fixture(autouse=True)
def _no_image_model_left_over():
    """Each test starts with no image model in the provider's context: ``tests/test_rc3_image_cost.py`` sets
    ``IMAGE_MODEL_USED`` in the test thread and never resets it, and the keyframe's ``envTrace.references.provider``
    reads it, so a whole-suite run would otherwise hash another provider name than this file alone."""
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


# --- pure ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("shot_id", SHOTS)
def test_the_pure_outputs_equal_the_base(registered, shot_id):
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_visual_qa
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_cd105_handoff_off_baseline import FIX

    doc = scene_doc()
    out: dict = {}
    facts = carry.facts_for_shot(doc, shot_id, first_frame=True, partners=True, consistency=True, performance=True,
                                 face_hidden={"C_JUN"})
    out["facts:consistency"] = facts
    out["facts:shot"] = carry.facts_for_shot(doc, shot_id, first_frame=True, shot_facts=True)
    out["shot_facts"] = carry.shot_facts(doc, [shot_id], skipped=[])
    for first_frame in (False, True):
        out[f"staging:{int(first_frame)}"] = sg.staging_for_shot(
            doc, shot_id, {}, continuity=True, sheet_look=True, first_frame=first_frame, split_place=True,
            handoff=True, **({"partners": True} if facts and facts.get("partners") else {}))
    items = rc3_visual_qa.keyframe_checklist(doc, shot_id, conditions=True, sheet_look=True, keyframe_fixes=True,
                                             place_record=FIX["placeRecord"], structured=True)
    out["checklist"] = carry.checklist(items, facts)
    refs = [{"assetId": "CHAR:C_JUN", "role": "sheet"}, {"assetId": "BG:L1", "role": "background", "name": "Flat"}]
    trail = SimpleNamespace(picture=lambda asset_id, *a: {"source": "direction_pin"})
    out["picture"] = handler._outside_picture(refs, facts, None, trail)
    _check(f"pure {shot_id}", out)


# --- keyframe ----------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("shot_id", SHOTS)
async def test_the_keyframe_requests_equal_the_base(monkeypatch, registered, shot_id, case):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_cd109_off_baseline import _frame_record, run_keyframe

    if SWITCH in type(handler.settings).model_fields:
        monkeypatch.setattr(handler.settings, SWITCH, False)
    state, asked = await run_keyframe(monkeypatch, shot_id, case, on=True)
    _check(f"keyframe {shot_id} {case}", _frame_record(state, asked))


# --- 05 and 06 ---------------------------------------------------------------------------------------------------------


def _writes(writes: list[dict]) -> list[dict]:
    return [{k: v for k, v in w.items() if k not in ("runConfig", "envConfig")} for w in writes]


@pytest.mark.asyncio
async def test_the_storyboard_job_equals_the_base(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import storyboard_job

    state = storyboard_job(monkeypatch, ("room",))
    _off(monkeypatch, handler.settings)
    result = await handler.process_rc3_storyboard("sb-1")
    assert result["status"] == "completed", state.queue.failures
    assert len(state.sent) == 1
    _check("05", {"sent": state.sent, "writes": _writes(state.runs.writes)})


@pytest.mark.asyncio
@pytest.mark.parametrize("room", [False, True])
async def test_the_video_instruction_job_equals_the_base(monkeypatch, registered, room):
    from app.workers.handlers import rc3_video_request_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import video_job

    state = video_job(monkeypatch, True, room)
    _off(monkeypatch, handler.settings)
    result = await handler.process_rc3_video_request("plan-1")
    assert result["status"] == "completed", state.queue.failures
    assert len(state.sent) == 1
    _check(f"06 {int(room)}", {"sent": state.sent, "writes": _writes(state.runs.writes)})


def test_zz_the_baseline_covers_every_scenario():
    keys = ({f"pure {s}" for s in SHOTS} | {f"keyframe {s} {c}" for s in SHOTS for c in CASES} | {"05"}
            | {"06 0", "06 1"})
    if WRITE:
        assert set(OUT) == keys, sorted(keys ^ set(OUT))
        Path(WRITE).write_text(json.dumps({"base": BASE, "outputs": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == BASE and set(golden["outputs"]) == keys and len(keys) == 63
