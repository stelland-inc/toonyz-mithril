"""CD-106 off-identity: with ``rc3_handoff_carry_enabled`` off, every storyboard (05), video-instruction (06), keyframe,
clip and visual-QA request equals the **base's**, and so does every text, reference list and checklist it is built from.

``fixtures/cd106_shot_facts_off_baseline.json`` holds the SHA-256 of each output below as the base ``090f14eff`` (the
head of CD-105, ``work/cd105-handoff-carry``) produced it. It was written by running this same file on a
``git archive`` of the base, with only this test added, with ``CD106_OFF_BASELINE_WRITE=<path>``. On the head the
switch is forced off and every output must hash the same.

The scene is CD-105's (``fixtures/cd105_handoff_scene.json``: the 2026-12-07 demo's scenes 2 and 3, stamped rc4.1
graphs, door model v2, a roomless place, names and free text replaced), with a Step 3 item added: Mina's phone
(``ITEM:I_MINA_PHONE``, a drawn sheet), which staging tracks as its own ``prop_phone`` (picked up in S03_SH06, held in
S03_SH08).

- 05: the storyboard job for the four 05 templates (plain, room, Step 3 looks, both): what reaches ``call_stage``
  (template ID, version, system text, payload, stage, schema, file, model) and the storyboard's writes;
- 06: the video-instruction job for the four 06 templates (neighbours x room), its shot renamed into the scene;
- keyframe: every shot, with the demo's render switches on, the item's sheet among the sources, once with the
  storyboard naming the item and once without: every image request, the stored STAGING, sent prompt, references,
  spec check and the questions the check asked;
- clip: four shots, as CD-105's baseline, with the item's sheet among the sources;
- pure: the shot spec's ``validate`` with the item's sheet, ``reference_budget.classify``, FRAMING, the keyframe
  checklist, ``storyboard_payload`` and ``video_payload``; and CD-105's **switched-on** pure outputs through CD-105's
  own calls (STAGING with ``handoff``, ``facts_for_shot``, the CD-105 checklist and camera line), which CD-106 must not
  move either: CD-106 adds only through its own new arguments.

Offline and $0: no provider is called.
"""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core import rc3_scene_graph as sg
from app.models.job import JobStatus
from tests.test_cd105_handoff_off_baseline import (
    CLIP_SHOTS,
    DEMO_ON,
    FIX,
    SHOTS,
    _direction,
    clip_env,
    keyframe_env,
)
from tests.test_rc4_render_off_baseline import FIXTURE_PNG, _norm

GOLDEN = Path(__file__).parent / "fixtures" / "cd106_shot_facts_off_baseline.json"
WRITE = os.environ.get("CD106_OFF_BASELINE_WRITE")
BASE = "090f14eff"
SWITCH = "rc3_handoff_carry_enabled"
ITEM = "ITEM:I_MINA_PHONE"
VIDEO_SHOT = "S03_SH04"
ITEM_SOURCE = {"name": "I_MINA_PHONE", "imageRef": "https://cdn/phone.png", "sheetType": "prop", "docId": "p1"}
ASSETS = [
    {"asset_id": "CHAR:C_MINA", "entity_ref": "C_MINA", "state_ref": "C_MINA", "kind": "character",
     "description": "student", "design_origin": "sheet", "source_refs": []},
    {"asset_id": "CHAR:C_JUN", "entity_ref": "C_JUN", "state_ref": "C_JUN", "kind": "character",
     "description": "visitor", "design_origin": "sheet", "source_refs": []},
    {"asset_id": ITEM, "entity_ref": "I_MINA_PHONE", "state_ref": "I_MINA_PHONE", "kind": "prop",
     "description": "Mina's phone", "design_origin": "sheet", "source_refs": []},
    {"asset_id": "BG:L1", "entity_ref": "L_FLAT", "state_ref": "L_FLAT", "kind": "background",
     "description": "Mina's flat", "design_origin": "sheet", "source_refs": []},
]
SOURCES = {
    "CHAR:C_MINA": {"name": "Mina", "imageRef": "https://cdn/mina.png", "sheetType": "character"},
    "CHAR:C_JUN": {"name": "Jun", "imageRef": "https://cdn/jun.png", "sheetType": "character"},
    ITEM: ITEM_SOURCE,
    "BG:L1": {"name": "Flat", "imageRef": "https://cdn/l1.png", "sheetType": "background"},
}
ROOM_SETS = {"L_FLAT": ["bed", "window", "desk", "door"]}
LOOKS = {"SCENE_03": {"ids": {"C_MINA": ["C_MINA"]}, "looks": {"C_MINA": "grey hoodie"}}}
OUT: dict[str, str] = {}


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(_norm(value), sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _check(key: str, value) -> None:
    digest = _hash(value)
    if WRITE:
        OUT[key] = digest
        return
    assert digest == json.loads(GOLDEN.read_text())["outputs"][key], key


def _off(monkeypatch, settings) -> None:
    monkeypatch.setattr(settings, SWITCH, False)


@pytest.fixture
def registered(monkeypatch):
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()


def scene_doc() -> dict:
    """CD-105's demo direction with the assets and sheets of its two people, its place and Mina's phone."""
    doc = _direction()
    doc["assets"] = copy.deepcopy(ASSETS)
    doc["assetSources"] = copy.deepcopy(SOURCES)
    return doc


def _template(template) -> dict:
    return {"id": template.id, "version": template.version,
            "system": hashlib.sha256(template.render().encode()).hexdigest()}


# --- pure ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("shot_id", SHOTS)
def test_the_pure_outputs_equal_the_base(registered, shot_id):
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_reference_budget, rc3_shot_spec, rc3_visual_qa

    doc = scene_doc()
    out: dict = {}
    spec = rc3_shot_spec.build(doc, shot_id, set())
    out["spec"] = spec
    for ids in (["CHAR:C_MINA", "CHAR:C_JUN", "BG:L1"], ["CHAR:C_MINA", "CHAR:C_JUN", ITEM, "BG:L1"], [ITEM], []):
        out["validate:" + ",".join(ids)] = rc3_shot_spec.validate(spec, list(ids), copy.deepcopy(SOURCES))
    refs = [{"assetId": a, "role": "background" if a.startswith("BG:") else "sheet", "imageRef": s["imageRef"]}
            for a, s in SOURCES.items()]
    out["classify"] = rc3_reference_budget.classify(refs, spec)
    out["classify:none"] = rc3_reference_budget.classify(refs, None)
    for named in (False, True):
        out[f"framing:{int(named)}"] = rc3_shot_spec.framing_line(spec, named=named)
    for keyfix, structured in itertools.product((False, True), repeat=2):
        items = rc3_visual_qa.keyframe_checklist(
            doc, shot_id, conditions=True, sheet_look=True, keyframe_fixes=keyfix, structured=structured,
            place_record=FIX["placeRecord"])
        out[f"checklist:{int(keyfix)}{int(structured)}"] = items
        out[f"checklist-none:{int(keyfix)}{int(structured)}"] = carry.checklist(items, None)
    # CD-105's switched-on outputs through CD-105's own calls: CD-106 must not move them.
    facts = carry.facts_for_shot(doc, shot_id)
    out["cd105:facts"] = facts
    for first_frame in (False, True):
        facts_ff = carry.facts_for_shot(doc, shot_id, first_frame=first_frame)
        out[f"cd105:staging:{int(first_frame)}"] = sg.staging_for_shot(
            doc, shot_id, {}, continuity=True, sheet_look=True, first_frame=first_frame, split_place=True,
            handoff=True)
        items = rc3_visual_qa.keyframe_checklist(doc, shot_id, conditions=True, sheet_look=True,
                                                 keyframe_fixes=first_frame, place_record=FIX["placeRecord"])
        out[f"cd105:checklist:{int(first_frame)}"] = carry.checklist(items, facts_ff)
    out["cd105:framing"] = rc3_shot_spec.framing_line(
        spec, named=True, camera=(facts["camera"] or {}).get("line") if facts else None)
    _check(f"pure {shot_id}", out)


def test_the_payload_builders_equal_the_base():
    from app.core import rc3_storyboard, rc3_video

    doc = scene_doc()
    run = {"script": {"scenes": []}, "brief": {"style": "ink"}}
    profile = rc3_storyboard.image_provider_profile("16:9")
    out = {"05": rc3_storyboard.storyboard_payload(run, doc, profile),
           "05:room": rc3_storyboard.storyboard_payload(run, doc, profile, ROOM_SETS)}
    from tests import test_rc3_video_request_handler as vt

    direction = copy.deepcopy(vt.DIRECTION)
    direction["shots"][0]["shot_id"] = VIDEO_SHOT
    video_doc = {**doc, "direction": direction}
    plan = {"jobs": [{"job_id": "VJ-1", "shot_ids": [VIDEO_SHOT]}]}
    storyboard = {"frames": [{"shot_id": VIDEO_SHOT, "start_state": "S", "visual_instruction": "V"}]}
    for neighbours, room in itertools.product((False, True), repeat=2):
        out[f"06:{int(neighbours)}{int(room)}"] = rc3_video.video_payload(
            {"script": vt.SCRIPT}, video_doc, storyboard, vt.BRIEF, plan, neighbours, ROOM_SETS if room else None)
    _check("payloads", out)


# --- 05 ----------------------------------------------------------------------------------------------------------------


STORYBOARD_CASES = {"plain": (), "room": ("room",), "step3": ("step3",), "room_step3": ("room", "step3")}


class _StoryboardRuns:
    def __init__(self, run, direction_doc, storyboard_doc):
        self.run, self.direction, self.storyboard, self.writes = run, direction_doc, storyboard_doc, []

    async def get_run(self, project_id, run_id):
        return copy.deepcopy(self.run)

    async def get_direction(self, project_id, run_id, direction_id):
        return copy.deepcopy(self.direction)

    async def get_storyboard(self, project_id, run_id, direction_id, storyboard_id):
        return copy.deepcopy(self.storyboard)

    async def update_storyboard(self, project_id, run_id, direction_id, storyboard_id, fields):
        self.writes.append(copy.deepcopy(fields))


class _Queue:
    def __init__(self, job):
        self.job, self.statuses, self.failures = job, [], []

    async def get_job(self, job_id):
        return self.job

    async def update_job_status(self, job_id, status, **kwargs):
        self.statuses.append(status)

    async def fail_job(self, job_id, code, message, retryable=False):
        self.failures.append((code, message))


def storyboard_job(monkeypatch, parts: tuple[str, ...]):
    """The storyboard (05) job on the scene; ``sent`` holds what reached ``call_stage``. The reply is ``blocked``, so
    the job ends after the call. ``parts``: ``room`` (the room rules and their room sets) and ``step3`` (approved looks
    from the Step 3 package, through the handler's own seam ``_step3_looks``)."""
    from app.core import rc3_storyboard
    from app.workers.handlers import rc3_storyboard_generation as handler

    run = {"script": {"scenes": [{"scene_id": "SCENE_03", "beats": []}]}, "brief": {"style": "ink"},
           "model": {"provider": "gemini", "model": "gemini-test-pro"}}
    doc = scene_doc()
    storyboard_doc = {"status": "running", "directionDigest": doc["directionDigest"],
                      "providerProfile": rc3_storyboard.image_provider_profile("16:9")}
    job = SimpleNamespace(id="sb-1", project_id="proj-1", rc3_run_id="run-1", rc3_direction_id="dir-1",
                          status=JobStatus.PENDING, cancellation_requested=False, user_id="u1")
    state = SimpleNamespace(sent=[], runs=_StoryboardRuns(run, doc, storyboard_doc), queue=_Queue(job))

    async def call_stage(recorder, **kwargs):
        state.sent.append({**{k: v for k, v in kwargs.items() if k not in ("recorder", "provider", "template",
                                                                             "api_key")},
                           "template": _template(kwargs["template"])})
        return {"status": "blocked", "payload": None, "issues": []}

    async def room_sets_for(runs, project_id, direction_doc):
        return copy.deepcopy(ROOM_SETS)

    async def unchanged(*_a, **_k):
        return False

    async def looks(*_a, **_k):
        return copy.deepcopy(LOOKS), {"sent": True}

    for name in ("rc3_scene_graph_enabled", "rc3_keyframe_fixes_enabled"):
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.settings, "rc3_room_rules_enabled", "room" in parts)
    monkeypatch.setattr(handler.settings, "rc3_step3_planning_enabled", "step3" in parts)
    monkeypatch.setattr(handler.settings, "rc3_per_shot_currency_enabled", False)
    monkeypatch.setattr(handler.settings, "gemini_api_key", "key")
    _off(monkeypatch, handler.settings)
    monkeypatch.setattr(handler, "get_job_queue_service", lambda: state.queue)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: state.runs)
    monkeypatch.setattr(handler, "get_llm_provider", lambda provider_id: object())
    monkeypatch.setattr(handler, "bind_job_context", lambda job: None)
    monkeypatch.setattr(handler, "call_stage", call_stage)
    monkeypatch.setattr(handler, "_step3_looks", looks)
    monkeypatch.setattr(handler.rc3_places_service, "room_sets_for", room_sets_for)
    monkeypatch.setattr(handler, "script_changed_since", unchanged)
    monkeypatch.setattr(handler, "direction_changed_since", unchanged)
    return state


def _writes(writes: list[dict]) -> list[dict]:
    """The storyboard's writes without its run configuration (a digest of every setting, pinned elsewhere)."""
    return [{k: v for k, v in w.items() if k not in ("runConfig", "envConfig")} for w in writes]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(STORYBOARD_CASES))
async def test_the_storyboard_requests_equal_the_base(monkeypatch, registered, case):
    from app.workers.handlers import rc3_storyboard_generation as handler

    state = storyboard_job(monkeypatch, STORYBOARD_CASES[case])
    result = await handler.process_rc3_storyboard("sb-1")
    assert result["status"] == "completed", state.queue.failures
    assert len(state.sent) == 1, case
    _check(f"05 {case}", {"sent": state.sent, "writes": _writes(state.runs.writes)})


# --- 06 ----------------------------------------------------------------------------------------------------------------


VIDEO_CASES = {f"{int(n)}{int(r)}": (n, r) for n in (False, True) for r in (False, True)}


def video_job(monkeypatch, neighbours: bool, room: bool):
    """The video-instruction (06) job (``test_rc3_video_request_handler.env``) with its one shot renamed into the
    scene (``S03_SH04``) and the scene's graphs on its direction; ``sent`` holds what reached ``call_stage``."""
    from app.workers.handlers import rc3_video_request_generation as handler
    from tests import test_rc3_video_request_handler as vt

    state = vt.env.__wrapped__(monkeypatch)
    state.sent = []
    runs = state.runs
    direction = copy.deepcopy(vt.DIRECTION)
    direction["shots"][0]["shot_id"] = VIDEO_SHOT
    doc = scene_doc()
    runs.direction = {**runs.direction, "direction": direction, "assets": doc["assets"],
                      "assetSources": doc["assetSources"], "sceneGraphs": doc["sceneGraphs"],
                      "sceneGraphDigest": runs.direction["directionDigest"]}
    frame = {**vt.STORYBOARD["frames"][0], "shot_id": VIDEO_SHOT}
    runs.storyboard = {**runs.storyboard, "storyboard": {"frames": [frame]}}
    runs.frames = [{**runs.frames[0], "shotId": VIDEO_SHOT}]

    async def call_stage(recorder, **kwargs):
        state.sent.append({**{k: v for k, v in kwargs.items() if k not in ("recorder", "provider", "template",
                                                                             "api_key")},
                           "template": _template(kwargs["template"])})
        return {"status": "blocked", "payload": None, "issues": []}

    async def room_sets_for(runs, project_id, direction_doc):
        return copy.deepcopy(ROOM_SETS)

    for name in ("rc3_scene_graph_enabled", "rc3_keyframe_fixes_enabled"):
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.settings, "rc3_neighbour_context_enabled", neighbours)
    monkeypatch.setattr(handler.settings, "rc3_room_rules_enabled", room)
    monkeypatch.setattr(handler.settings, "rc4_video_request_keyframes_enabled", False)
    _off(monkeypatch, handler.settings)
    monkeypatch.setattr(handler, "call_stage", call_stage)
    monkeypatch.setattr(handler.rc3_places_service, "room_sets_for", room_sets_for)
    return state


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(VIDEO_CASES))
async def test_the_video_instruction_requests_equal_the_base(monkeypatch, registered, case):
    from app.workers.handlers import rc3_video_request_generation as handler

    state = video_job(monkeypatch, *VIDEO_CASES[case])
    result = await handler.process_rc3_video_request("plan-1")
    assert result["status"] == "completed", state.queue.failures
    assert len(state.sent) == 1, case
    _check(f"06 {case}", {"sent": state.sent,
                          "writes": [{k: v for k, v in w.items() if k not in ("runConfig", "envConfig")}
                                     for w in state.runs.writes]})


# --- keyframe and clip -----------------------------------------------------------------------------------------------


def _demo_switches(monkeypatch, settings) -> None:
    for name in DEMO_ON:
        monkeypatch.setattr(settings, name, True)
    _off(monkeypatch, settings)


@pytest.mark.asyncio
@pytest.mark.parametrize("named", [False, True])
@pytest.mark.parametrize("shot_id", SHOTS)
async def test_the_keyframe_requests_equal_the_base(monkeypatch, registered, shot_id, named):
    """``named``: the storyboard frame names the item's sheet too."""
    from app.workers.handlers import rc3_frame_generation as handler

    state, asked = keyframe_env(monkeypatch, shot_id)
    state.runs.direction["assets"] = copy.deepcopy(ASSETS)
    state.runs.direction["assetSources"][ITEM] = dict(ITEM_SOURCE)
    if named:
        state.runs.storyboard["storyboard"]["frames"][0]["asset_ids"].append(ITEM)
    _demo_switches(monkeypatch, handler.settings)

    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed", state.queue.failures
    requests = [r.model_dump() for r, _ in state.provider.requests]
    assert requests and all(img == FIXTURE_PNG for r in requests for img in r["reference_images"]), shot_id
    frame = state.runs.frame
    _check(f"keyframe {shot_id} {int(named)}", {
        "requests": requests, "stagingBlock": frame.get("stagingBlock"), "sentPrompt": frame.get("sentPrompt"),
        "references": frame.get("references"), "specCheck": frame.get("specCheck"),
        "warnings": (frame.get("envTrace") or {}).get("warnings"),
        "budget": (frame.get("envTrace") or {}).get("references"), "questions": asked})


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("shot_id", CLIP_SHOTS)
async def test_the_clip_submits_equal_the_base(monkeypatch, registered, shot_id):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct

    state = clip_env(monkeypatch, shot_id)
    state.runs.direction["assets"] = copy.deepcopy(ASSETS)
    state.runs.direction["assetSources"][ITEM] = dict(ITEM_SOURCE)
    for name in DEMO_ON:
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", False)
    _off(monkeypatch, handler.settings)

    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed", state.queue.failures
    clip = state.runs.clips[shot_id]
    assert clip.get("stagingBlock"), shot_id
    _check(f"clip {shot_id}", {
        "submits": [s.model_dump() for inst in ct.FakeSeedance.instances for s, _ in inst.submits],
        "stagingBlock": clip.get("stagingBlock"), "roomSet": clip.get("roomSet"), "sentPrompt": clip.get("sentPrompt")})


def test_zz_the_baseline_covers_every_scenario():
    keys = ({f"pure {s}" for s in SHOTS} | {"payloads"} | {f"05 {c}" for c in STORYBOARD_CASES}
            | {f"06 {c}" for c in VIDEO_CASES} | {f"keyframe {s} {n}" for s in SHOTS for n in (0, 1)}
            | {f"clip {s}" for s in CLIP_SHOTS})
    if WRITE:
        assert set(OUT) == keys, sorted(keys ^ set(OUT))
        Path(WRITE).write_text(json.dumps({"base": BASE, "outputs": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == BASE and set(golden["outputs"]) == keys and len(keys) == 43
