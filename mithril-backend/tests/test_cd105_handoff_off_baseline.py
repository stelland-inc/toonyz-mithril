"""CD-105 off-identity: with ``rc3_handoff_carry_enabled`` off, every keyframe, clip and visual-QA request equals the
**base's**, and so does every STAGING, FRAMING, SET and checklist text it is built from.

``fixtures/cd105_handoff_off_baseline.json`` holds the SHA-256 of each output below as the base ``4cbf6cf7e``
(integration ``21950b0d3`` + CD-104) produced it. It was written by running this same file on a ``git archive`` of the
base, with only this test and ``fixtures/cd105_handoff_scene.json`` added, with ``CD105_OFF_BASELINE_WRITE=<path>``.
On the head the switch is forced off and every output must hash the same.

The scene is the 2026-12-07 demo's scene 2 and scene 3 (``cd105_handoff_scene.json``: stamped rc4.1 graphs, door model
v2, a roomless place, its names and free text replaced): a front door between an entryway and a corridor, open, then
ajar and held, then closed; close-ups whose partner the close-up rule removes; a shot of the corridor alone.

- pure: per shot, STAGING over the 16 flag combinations, PERFORMANCE, the shot spec, FRAMING (named or not), the
  shown places, the keyframe checklist (keyframe fixes, place record, structured), the clip checklist, the SET as
  ``room_set`` / ``clip_room_set`` place it for four camera records, and the keyframe env trace;
- handlers: the keyframe of every shot and the clip of four shots, with the demo's render switches on (scene graph,
  performance, continuity, sheet look, keyframe fixes, zone views, place sets, room rules, camera solver with the
  demo's ``no_room`` record, shot spec, visual QA, no lettering): every Gemini request and Seedance submit, and the
  stored STAGING block, sent prompt, SET placement, env-trace warnings and set, and the questions the check asked.

Offline and $0: no provider is called, images are ``FIXTURE_PNG``.
"""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import os
from pathlib import Path

import pytest

from app.core import rc3_scene_graph as sg
from tests.test_rc4_render_off_baseline import FIXTURE_PNG, _norm

GOLDEN = Path(__file__).parent / "fixtures" / "cd105_handoff_off_baseline.json"
SCENE = Path(__file__).parent / "fixtures" / "cd105_handoff_scene.json"
WRITE = os.environ.get("CD105_OFF_BASELINE_WRITE")
BASE = "4cbf6cf7e"
SWITCH = "rc3_handoff_carry_enabled"
FIX = json.loads(SCENE.read_text())
SHOTS = sorted(FIX["stored"])
CLIP_SHOTS = ("S02_SH02", "S03_SH04", "S03_SH06", "S03_SH07")
SHADOWS = {
    "no_room": {"status": "no_room", "inputs": {"sceneId": "SCENE_03", "placeId": "L_FLAT"}, "shotState": None},
    "none": None,
    "doorway": {"status": "unknown", "shotState": {"unknown": {"code": "target_outside_room", "detail": "d"},
                                                   "walls": {}}},
    "solved": {"status": "solved", "shotState": {"walls": {"faced": "N"}}},
}
DEMO_ON = ("rc3_scene_graph_enabled", "rc3_performance_enabled", "rc3_continuity_fixes_enabled", "rc3_sheet_look_enabled",
           "rc3_keyframe_fixes_enabled", "rc3_zone_views_enabled", "rc3_place_sets_enabled", "rc3_room_rules_enabled",
           "rc3_camera_solver_enabled", "rc3_shot_spec_enabled", "rc3_visual_qa_enabled", "rc3_no_lettering_enabled")
OUT: dict[str, str] = {}


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(_norm(value), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _check(key: str, value) -> None:
    digest = _hash(value)
    if WRITE:
        OUT[key] = digest
        return
    assert digest == json.loads(GOLDEN.read_text())["outputs"][key], key


def _off(monkeypatch, settings) -> None:
    if SWITCH in type(settings).model_fields:  # absent on the base
        monkeypatch.setattr(settings, SWITCH, False)


@pytest.fixture
def registered(monkeypatch):
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()


def _direction() -> dict:
    return copy.deepcopy(FIX["direction"])


# --- pure ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("shot_id", SHOTS)
def test_the_pure_outputs_equal_the_base(registered, shot_id):
    from app.core import rc3_env_trace, rc3_places, rc3_shot_spec, rc3_visual_qa

    doc, record = _direction(), FIX["placeRecord"]
    out: dict = {}
    for flags in itertools.product((False, True), repeat=4):
        continuity, sheet_look, first_frame, split_place = flags
        out["staging:" + "".join(str(int(f)) for f in flags)] = sg.staging_for_shot(
            doc, shot_id, {}, continuity=continuity, sheet_look=sheet_look, first_frame=first_frame,
            split_place=split_place)
    for first_frame in (False, True):
        out[f"performance:{int(first_frame)}"] = sg.performance_for_shot(doc, shot_id, {}, first_frame=first_frame)
        out[f"places:{int(first_frame)}"] = sg.places_for_shot(doc, shot_id, first_frame=first_frame)
    spec = rc3_shot_spec.build(doc, shot_id, set())
    out["spec"] = spec
    for named in (False, True):
        out[f"framing:{int(named)}"] = rc3_shot_spec.framing_line(spec, named=named)
    for keyfix, with_record, structured in itertools.product((False, True), repeat=3):
        out[f"keyframe_checklist:{int(keyfix)}{int(with_record)}{int(structured)}"] = rc3_visual_qa.keyframe_checklist(
            doc, shot_id, conditions=True, sheet_look=True, keyframe_fixes=keyfix,
            place_record=record if with_record else None, structured=structured)
    out["clip_checklist"] = rc3_visual_qa.clip_checklist(doc, shot_id, conditions=True, sheet_look=True)
    out["set_block"] = rc3_places.set_block(record)
    for name, shadow in SHADOWS.items():
        placed = rc3_places.room_set(record, shadow, spec)
        out[f"room_set:{name}"] = placed
        frame = {"placeSet": {"BG:L1": {"wall": None, "view": "medium", "reason": "words"}}, "cameraShadow": shadow,
                 "shotSpec": spec, **({"roomSet": placed[1]} if placed[1] else {})}
        out[f"clip_room_set:{name}"] = rc3_places.clip_room_set(record, frame)
    out["frame_trace"] = rc3_env_trace.frame_trace(
        staging={"status": "sent", "reason": None}, camera_shadow=SHADOWS["no_room"], backgrounds=[],
        set_kind="plain", set_record={"recordAssetId": "BG:L1", "recordVersion": 2}, binding=None, references=None)
    _check(f"pure {shot_id}", out)


# --- handlers --------------------------------------------------------------------------------------------------------


def _demo_switches(monkeypatch, settings) -> None:
    for name in DEMO_ON:
        monkeypatch.setattr(settings, name, True)
    _off(monkeypatch, settings)


def _char(name: str) -> dict:
    return {"name": name, "imageRef": f"https://cdn/{name.lower()}.png", "sheetType": "character",
            "category": "character"}


def keyframe_env(monkeypatch, shot_id: str):
    """The frame handler's fakes (``test_rc3_frame_handler.env``) for one shot of this scene: the scene's direction,
    the two characters' sheets, the place's background with its record and a people check that passes, the demo's
    ``no_room`` camera record, and a visual check that records the questions it was asked and then fails (the
    handler's check is fail-open). Returns ``(state, asked)``."""
    from app.services import rc3_places as places_service
    from app.workers.handlers import rc3_frame_generation as handler
    from app.workers.handlers import rc3_visual_qa_check
    from tests import test_rc3_frame_handler as ft

    state = ft.env.__wrapped__(monkeypatch)
    asked: list = []

    async def download(url):
        state.downloads.append(url)
        return FIXTURE_PNG

    async def people(runs, job, project_id, image_ref, image=None, *, check_now=True, record=None):
        return {"status": "pass"}

    async def get_record(project_id, background_id):
        return copy.deepcopy(FIX["placeRecord"])

    async def background(project_id, background_id):
        return {"id": background_id, "angles": [{"angle": "medium", "imageRef": "https://cdn/a.png"}]}

    async def shadow_for_frame(runs, project_id, run_id, direction_doc, shot_id):
        return copy.deepcopy(SHADOWS["no_room"])

    async def run_check(**kwargs):
        asked.append(kwargs["items"])
        raise RuntimeError("offline: the check is not run")  # the handler's check is fail-open

    monkeypatch.setattr(handler, "download_image", download)
    monkeypatch.setattr(places_service, "people_check", people)
    monkeypatch.setattr(handler.rc3_camera_shadow, "shadow_for_frame", shadow_for_frame)
    monkeypatch.setattr(rc3_visual_qa_check, "run_check", run_check)
    state.runs.get_place_record, state.runs.get_background = get_record, background
    state.job.rc3_shot_id = shot_id
    state.runs.direction.update(_direction())
    state.runs.direction["assetSources"].update({"CHAR:C_MINA": _char("Mina"), "CHAR:C_JUN": _char("Jun")})
    state.runs.storyboard["storyboard"]["frames"] = [{
        "shot_id": shot_id, "asset_ids": ["CHAR:C_MINA", "CHAR:C_JUN", "BG:L1"],
        "start_state": "The door stands as staged.", "visual_instruction": "Draw the moment."}]
    return state, asked


@pytest.mark.asyncio
@pytest.mark.parametrize("shot_id", SHOTS)
async def test_the_keyframe_requests_equal_the_base(monkeypatch, registered, shot_id):
    from app.workers.handlers import rc3_frame_generation as handler

    state, asked = keyframe_env(monkeypatch, shot_id)
    _demo_switches(monkeypatch, handler.settings)

    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed", state.queue.failures
    requests = [r.model_dump() for r, _ in state.provider.requests]
    assert requests and all(img == FIXTURE_PNG for r in requests for img in r["reference_images"]), shot_id
    frame = state.runs.frame
    trace = frame.get("envTrace") or {}
    assert asked, shot_id  # the check was built and reached the (stubbed) model call
    _check(f"keyframe {shot_id}", {
        "requests": requests, "stagingBlock": frame.get("stagingBlock"), "sentPrompt": frame.get("sentPrompt"),
        "roomSet": frame.get("roomSet"), "placeSet": frame.get("placeSet"), "warnings": trace.get("warnings"),
        "set": trace.get("set"), "questions": asked})


def clip_env(monkeypatch, shot_id: str):
    """The clip handler's fakes (``test_rc3_clip_handler.env``) for one shot of this scene: its storyboard frame, its
    keyframe (drawn with the place's plain SET and the demo's ``no_room`` camera record), its plan and generation job
    and its clip; the scene's direction; the place record. Returns the fakes' state."""
    from app.core import rc3_shot_spec
    from tests import test_rc3_clip_handler as ct

    state = ct.env.__wrapped__(monkeypatch)
    doc = _direction()
    runs = state.runs
    state.job.rc3_shot_id = shot_id
    runs.direction.update(doc)
    runs.direction["assetSources"]["BG:L1"].update(sheetType="background", docId="bg-l1")
    runs.storyboard["storyboard"]["frames"] = [{"shot_id": shot_id, "start_state": "S", "visual_instruction": "V"}]
    runs.frames = [{
        **runs.frames[0], "shotId": shot_id, "inputReferences": None,
        "references": [{"assetId": "CHAR:P1", "role": "sheet", "imageRef": "https://cdn/p1-face.png"},
                       {"assetId": "BG:L1", "role": "background", "view": "medium", "imageRef": "https://cdn/l1.png"}],
        "placeSet": {"BG:L1": {"wall": None, "view": "medium", "reason": "words", "people": "pass"}},
        "cameraShadow": copy.deepcopy(SHADOWS["no_room"]), "shotSpec": rc3_shot_spec.build(doc, shot_id, set())}]
    runs.plan = copy.deepcopy(runs.plan)
    runs.plan["plan"]["jobs"] = [{**runs.plan["plan"]["jobs"][0], "shot_ids": [shot_id]}]
    runs.plan["generation"]["jobs"] = [{**runs.plan["generation"]["jobs"][0], "shot_ids": [shot_id]}]
    runs.clips = {shot_id: {"shotId": shot_id, "order": 0, "status": "queued"}}

    async def get_place_record(project_id, background_id):
        return copy.deepcopy(FIX["placeRecord"])

    runs.get_place_record = get_place_record
    return state


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("shot_id", CLIP_SHOTS)
async def test_the_clip_submits_equal_the_base(monkeypatch, registered, shot_id):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct

    state = clip_env(monkeypatch, shot_id)
    for name in DEMO_ON:
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", False)  # the clip check is not this baseline's
    _off(monkeypatch, handler.settings)

    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed", state.queue.failures
    clip = state.runs.clips[shot_id]
    assert clip.get("stagingBlock"), shot_id  # the scene's staging reached the clip
    _check(f"clip {shot_id}", {
        "submits": [s.model_dump() for inst in ct.FakeSeedance.instances for s, _ in inst.submits],
        "stagingBlock": clip.get("stagingBlock"), "roomSet": clip.get("roomSet"), "sentPrompt": clip.get("sentPrompt")})


def test_zz_the_baseline_covers_every_scenario():
    keys = ({f"pure {s}" for s in SHOTS} | {f"keyframe {s}" for s in SHOTS} | {f"clip {s}" for s in CLIP_SHOTS})
    if WRITE:
        assert set(OUT) == keys, sorted(keys - set(OUT))
        Path(WRITE).write_text(json.dumps({"base": BASE, "outputs": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == BASE and set(golden["outputs"]) == keys and len(keys) == 24
