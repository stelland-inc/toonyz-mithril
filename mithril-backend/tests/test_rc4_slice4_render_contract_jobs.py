"""Slice 4: the render contract through the real jobs, with fake provider boundaries (no call leaves the process).

- The keyframe job (``process_rc3_frame``), gate and contract on, on the neutral scene (Mina's flat, Jun at the door):
  - the request the image model would get, rebuilt with the provider's own ``build_parts``:
    - FACTS before SHOT;
    - 05's contradicting sentence removed;
    - the bed's approved design picture as its own labelled image;
  - the contract stored with the picture;
  - the holds before any paid call;
  - a continuity picture without a current contract left out.
- The clip job (``process_rc3_clip``), from the keyframe the real job drew:
  - the same WORLD text in the Seedance submit;
  - a keyframe without a contract, or with 05 changed since, holds before anything is voiced or rendered.
- The 05 recompile (S4-5):
  - the S02_SH01 analog: a waking shot whose stored 05 starts with eyes wide open, corrected at Step 4;
  - the route's recompile and keep, and its switch.

Invented data only (P6).
"""

from __future__ import annotations

import copy

import pytest
from fastapi import HTTPException

from app.core import rc4_fact_gate as g
from app.core import rc4_render_contract as rc
from tests.test_rc4_fact_gate import (  # noqa: F401
    SCENE_PACKAGE,
    _keyframe,
    _scene,
    registered,
    use_places,
)

SHOT = "S02_SH01"  # Mina in bed in the flat (the gate passes it with the flat approved)
PROSE = {"start_state": "Mina lies on the single bed. Across the room, the shoe shelf stands by the door in the "
                        "background.",
         "visual_instruction": "Soft morning light. Render a medium shot."}


def _on(monkeypatch, on=True):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "rc4_render_contract_enabled", on)


def _with_prose(state, **fields):
    state.runs.storyboard["storyboard"]["frames"][0].update({**PROSE, **fields})


def _payload(request):
    """What the Gemini provider would send for ``request``: its own ``build_parts`` with the real part type."""
    from google.genai import types

    from app.prompts.image import ACTIVE_IMAGE_PROMPT
    from app.providers.image import gemini

    full = ACTIVE_IMAGE_PROMPT.render(prompt=request.prompt, style_prompt=request.style_prompt)
    parts = gemini.build_parts(request, full, types.Part)
    return [("text", p.text) if p.text is not None else ("image", p.inline_data.data) for p in parts]


async def _draw(monkeypatch, prepare=None, on=True, shot=SHOT):
    _on(monkeypatch, on)

    def prep(state):
        _with_prose(state)
        if prepare:
            prepare(state)

    return await _keyframe(monkeypatch, shot, (SCENE_PACKAGE, None), prep)


# --- the keyframe ------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_keyframe_request_is_compiled_from_the_facts_and_sends_each_design_picture(monkeypatch, registered):  # noqa: F811
    state, _asked, result, _reads, paid = await _draw(monkeypatch)
    assert result["status"] == "completed", state.queue.failures
    (request, _key), = state.provider.requests
    prompt = request.prompt
    # S4-1: two sections; WORLD and STAGING are facts, FRAMING, the prose and PERFORMANCE the shot
    assert prompt.startswith(rc.FACTS_HEAD) and prompt.index(rc.FACTS_HEAD) < prompt.index(rc.SHOT_HEAD)
    assert prompt.index("WORLD (") < prompt.index("STAGING (keep exactly)") < prompt.index(rc.SHOT_HEAD)
    assert prompt.index(rc.SHOT_HEAD) < prompt.index("FRAMING (") < prompt.index("Mina lies on the single bed.") \
        < prompt.index("PERFORMANCE (") < prompt.index("RULES:")
    assert "shoe shelf stands by the door" not in prompt  # not in this camera's view: removed, never sent
    assert "Soft morning light. Render a medium shot." in prompt  # the creative instruction stays
    # S4-2: the bed's approved design picture is its own reference, named by the object
    design = [i for i, label in enumerate(request.reference_labels) if label.startswith("the single bed: its approved")]
    assert len(design) == 1 and request.reference_roles[design[0]] == "sheet"
    payload = _payload(request)
    texts = [t for kind, t in payload if kind == "text"]
    assert any("the single bed: its approved design" in t for t in texts)
    assert sum(1 for kind, _ in payload if kind == "image") == len(request.reference_images)
    # the contract stored with the picture, each reference traced, the removal a note
    frame = state.runs.frame
    contract = frame["renderContract"]
    assert contract["imageKey"] == frame["imageKey"] and contract["schema"] == rc.SCHEMA
    bed = next(r for r in contract["references"] if r["kind"] == "object")
    assert (bed["designId"], bed["source"]) == ("d_bed", "step3:room_flat:designs/d_bed") and bed["designDigest"]
    assert [r["code"] for r in contract["validation"]["removed"]] == [rc.PROSE_NOT_IN_VIEW]
    assert contract["factsDigest"] == rc.digest(contract["facts"])
    notes = [f for f in frame["factGate"]["findings"] if f["code"] == rc.PROSE_NOT_IN_VIEW]
    assert len(notes) == 1 and notes[0]["level"] == g.NOTE and frame["factGate"]["status"] == g.PASS
    assert paid == []


@pytest.mark.asyncio
async def test_a_design_picture_that_cannot_be_read_holds_before_the_image_call(monkeypatch, registered):  # noqa: F811
    from app.workers.handlers import rc3_frame_generation as handler

    def prepare(state):
        real = handler.download_image

        async def download(url):
            if url == state.runs.direction["assetSources"]["BG:L1"]["imageRef"]:
                raise OSError("gone")  # the view the bed's design picture is cut from cannot be read
            return await real(url)

        monkeypatch.setattr(handler, "download_image", download)

    state, _asked, result, _reads, paid = await _draw(monkeypatch, prepare)
    assert result["status"] == "failed" and rc.OBJECT_REFERENCE_MISSING in result["error"]
    assert state.provider.requests == [] and paid == []
    assert state.runs.frame["factGate"]["status"] == g.HELD


@pytest.mark.asyncio
async def test_more_required_design_pictures_than_the_model_takes_hold(monkeypatch, registered):  # noqa: F811
    from app.workers.handlers import rc3_frame_generation as handler

    monkeypatch.setattr(handler, "_provider_max", lambda: 2)
    state, _asked, result, _reads, _paid = await _draw(monkeypatch)
    assert result["status"] == "failed" and rc.REFERENCE_BUDGET in result["error"]
    assert state.provider.requests == []


@pytest.mark.asyncio
async def test_a_stale_design_view_never_reaches_the_request(monkeypatch, registered):  # noqa: F811
    def prepare(state):
        view = g_rooms(state)["room_flat"]["pack"]["views"][0]
        view["basis"] = {"layout": "an-earlier-layout", "designs": {}}

    state, _asked, result, _reads, _paid = await _draw(monkeypatch, prepare)
    # held before any paid call (the gate refuses the stale picture first; the design plan marks its crop stale too)
    assert result["status"] == "failed" and state.provider.requests == []
    assert state.runs.frame["factGate"]["status"] == g.HELD


def g_rooms(state):
    from tests.test_rc4_fact_gate import PLACES

    return PLACES["rooms"]


@pytest.mark.asyncio
async def test_switch_off_the_request_is_the_slice3_request(monkeypatch, registered):  # noqa: F811
    off_state, *_ = await _draw(monkeypatch, on=False)
    (off, _), = off_state.provider.requests
    assert "renderContract" not in off_state.runs.frame
    assert not off.prompt.startswith(rc.FACTS_HEAD) and "shoe shelf stands by the door" in off.prompt
    assert not any(label.startswith("the single bed: its approved") for label in off.reference_labels)


@pytest.mark.asyncio
@pytest.mark.parametrize("on, contract", [(False, None), (True, None), (True, "current"), (True, "stale")])
async def test_a_continuity_picture_without_a_current_contract_is_left_out(monkeypatch, registered, on, contract):  # noqa: F811
    """S4-5: the previous shot's picture (passed the gate, its facts fresh) is sent as continuity only when it was drawn
    through the contract from the instructions its shot has now; switch off, as before."""
    from app.workers.handlers import rc3_frame_generation as handler

    monkeypatch.setattr(handler.settings, "rc3_sequential_keyframes_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_neighbour_redraw_enabled", False)
    monkeypatch.setattr(handler.rc4_fact_gate, "fresh", lambda *a, **k: True)  # the facts' freshness: Slice 2's

    def prepare(state):
        real = state.runs.get_frame
        frames = state.runs.storyboard["storyboard"]["frames"]
        frames.insert(0, {**copy.deepcopy(frames[0]), "shot_id": "S02_SH01"})
        frames[1]["shot_id"] = "S02_SH02"
        before = frames[0]

        async def get_frame(*ids):
            if ids[-1] == "S02_SH01":
                doc = {"status": "done", "imageUrl": "https://cdn/prev.png", "imageKey": "prev",
                       "factGate": {"status": g.PASS, "imageKey": "prev", "snapshot": {}, "versions": {}}}
                if contract:
                    from app.core import rc3_direction

                    text = rc3_direction.shot_text(state.runs.direction["direction"], "S02_SH01")
                    sources = rc.sources_digest(before if contract == "current" else {**before, "start_state": "x"},
                                                text, (state.runs.direction.get("viewpoints") or {}).get("S02_SH01"))
                    doc["renderContract"] = {"imageKey": "prev", "sourcesDigest": sources, "factsDigest": "f"}
                return doc
            return await real(*ids)

        state.runs.get_frame = get_frame
        state.job.rc3_shot_id = "S02_SH02"

    state, *_ = await _draw(monkeypatch, prepare, on=on, shot="S02_SH02")
    assert len(state.provider.requests) == 1, state.queue.failures
    sent = "https://cdn/prev.png" in state.downloads
    assert sent is (not on or contract == "current")
    if on and contract != "current":
        notes = [f for f in state.runs.frame["factGate"]["findings"] if f["code"] == g.ANCHOR_LEFT_OUT]
        assert notes and "S02_SH01" in notes[0]["subject"]


# --- the clip (S4-4) ---------------------------------------------------------------------------------------------------


async def _clip(monkeypatch, keyframe_state, *, change_05=None, drop_contract=False, video_text=None):
    """The clip job for SHOT from the keyframe ``keyframe_state`` drew: the same Direction, 05 and approved places; the
    clip's gate record (tested on its own) passes with every reference it would send."""
    from app.services import rc4_fact_gate as gate_service
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct
    from tests.test_cd105_handoff_off_baseline import clip_env

    state = clip_env(monkeypatch, SHOT)
    state.runs.direction.clear()
    state.runs.direction.update(copy.deepcopy(keyframe_state.runs.direction))
    state.runs.direction["assetSources"]["BG:L1"].update(sheetType="background", docId="bg-l1")
    frames05 = copy.deepcopy(keyframe_state.runs.storyboard["storyboard"]["frames"])
    if change_05:
        frames05[0].update(change_05)
    state.runs.storyboard["storyboard"]["frames"] = frames05
    drawn = copy.deepcopy(keyframe_state.runs.frame)
    if drop_contract:
        drawn.pop("renderContract", None)
    state.runs.frames = [{**state.runs.frames[0], **drawn, "shotId": SHOT}]
    if video_text:
        for part in ("plan", "generation", "reply"):
            for job in (state.runs.plan.get(part) or {}).get("jobs") or []:
                if "provider_prompt" in job:
                    job["provider_prompt"] = video_text
    monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", False)

    async def package(runs, project_id, run_id):
        return SCENE_PACKAGE, None

    async def fact_gate(runs, ids, run_id, direction_doc, storyboard_doc, shot_id, frame, sources, live, refs,
                        request, keep=None):
        approved = {r["imageRef"]: g.STEP3 for r in request["references"] if r.get("imageRef")}
        return {"schema": g.SCHEMA, "shotId": shot_id, "status": g.PASS, "findings": [], "tasks": [],
                "versions": {}}, approved

    monkeypatch.setattr(gate_service, "package", package)
    monkeypatch.setattr(handler, "_fact_gate", fact_gate)
    # the storyboard's own approval is not this test's: the keyframe drawn above stands approved
    monkeypatch.setattr(handler.rc3_video, "storyboard_approved", lambda *a, **k: True)
    result = await handler.process_rc3_clip("clip-SH1")
    submits = [s for inst in ct.FakeSeedance.instances for s, _ in inst.submits]
    return state, result, submits


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_clip_is_sent_the_keyframe_s_world_word_for_word(monkeypatch, registered):  # noqa: F811
    keyframe, _a, drawn, _r, _p = await _draw(monkeypatch)
    assert drawn["status"] == "completed"
    world = keyframe.provider.requests[0][0].prompt
    world = world[world.index("WORLD ("):world.index("\n\nSTAGING (keep exactly)")]
    state, result, submits = await _clip(monkeypatch, keyframe)
    assert result["status"] == "completed", state.queue.failures
    (submit,) = submits
    prompt = submit.model_dump()["prompt"]
    assert world in prompt and rc.CLIP_RULE in prompt  # the same layout, designs, sizes and camera, held for the clip
    clip = state.runs.clips[SHOT]
    assert clip["renderContract"]["factsDigest"] == keyframe.runs.frame["renderContract"]["factsDigest"]
    assert clip["renderContract"]["keyframeContractId"] == keyframe.runs.frame["renderContract"]["contractId"]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("change", ["no_contract", "05_changed"])
async def test_a_keyframe_that_is_not_current_holds_its_clip_before_anything_is_paid(monkeypatch, registered, change):  # noqa: F811
    keyframe, *_ = await _draw(monkeypatch)
    state, result, submits = await _clip(
        monkeypatch, keyframe, drop_contract=change == "no_contract",
        change_05={"start_state": "Mina sits up, wide awake."} if change == "05_changed" else None)
    assert result["status"] == "failed" and submits == []
    code = rc.KEYFRAME_UNCOMPILED if change == "no_contract" else rc.KEYFRAME_STALE
    assert code in result["error"] and state.credits.rows == []


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_clip_s_video_text_is_screened_like_05(monkeypatch, registered):  # noqa: F811
    keyframe, *_ = await _draw(monkeypatch)
    state, result, submits = await _clip(
        monkeypatch, keyframe,
        video_text="Mina stirs on the single bed. Keep the shoe shelf visible in the background. Slow push-in.")
    assert result["status"] == "completed", state.queue.failures
    prompt = submits[0].model_dump()["prompt"]
    assert "shoe shelf visible" not in prompt and "Slow push-in." in prompt
    notes = [f for f in state.runs.clips[SHOT]["factGate"]["findings"] if f["code"] == rc.PROSE_NOT_IN_VIEW]
    assert notes and state.runs.clips[SHOT]["providerPrompt"].endswith("Slow push-in.")


# --- 05 compiled again (S4-5) ------------------------------------------------------------------------------------------


def _waking(doc):
    shot = next(s for s in doc["direction"]["shots"] if s["shot_id"] == SHOT)
    shot["entry_state"] = "Mina lies asleep in the single bed, eyes closed."  # corrected at Step 4
    shot["acting"] = [{"actor_ref": "C_MINA", "instruction": "Mina wakes up with a start."}]
    return doc


@pytest.mark.asyncio
async def test_the_s02_sh01_analog_loses_its_wide_eyed_start_and_gets_the_structured_one(monkeypatch, registered):  # noqa: F811
    from app.services import rc4_fact_gate as gate_service
    from app.services import rc4_render_contract as service

    doc = _waking(_scene())
    use_places(doc)

    async def package(runs, project_id, run_id):
        return SCENE_PACKAGE, None

    monkeypatch.setattr(gate_service, "package", package)
    frame = {"shot_id": SHOT, "asset_ids": ["CHAR:C_MINA", "BG:L1"],
             "start_state": "Mina lies in bed with wide surprised eyes. Her phone glows.",
             "visual_instruction": "Hold on her face as the alarm rings. Keep the shoe shelf in the background."}
    plan = await service.recompile_plan(None, "p", "r", doc, frame, SHOT, keyframe_fixes=True)
    assert plan["fields"] == {"start_state": "Mina is asleep, eyes closed at the start of the shot. Her phone glows."}
    # review H1: screening (the shoe shelf out of view) is never written into 05; it is removed at draw time
    assert {r["code"] for r in plan["removed"]} == {g.FIRST_MOMENT}
    assert not any("wide surprised eyes" in v for v in plan["fields"].values())
    # compiled again, the frame is no longer held at Step 5 for its first moment
    from app.core import rc4_direction_facts as dfacts

    rewritten = {**frame, **plan["fields"]}
    shot = next(s for s in doc["direction"]["shots"] if s["shot_id"] == SHOT)
    assert dfacts.first_moment(shot, SHOT, frame=frame) and not [
        f for f in dfacts.first_moment(shot, SHOT, frame=rewritten) if f["step"] == "step5"]
    # every phrase of the start that shows the result goes in one recompile (re-review Low 1)
    twice = {**frame, "start_state": "Mina's eyes open wide. Her phone glows. She is wide-eyed."}
    once = await service.recompile_plan(None, "p", "r", doc, twice, SHOT, keyframe_fixes=True)
    assert once["fields"]["start_state"] == "Mina is asleep, eyes closed at the start of the shot. Her phone glows."
    # a clean frame compiles to itself
    again = await service.recompile_plan(None, "p", "r", doc, rewritten, SHOT, keyframe_fixes=True)
    assert again == {"fields": {}, "removed": []}


@pytest.fixture
def edit(monkeypatch, rc3_project_access_allowed):
    from tests import test_rc3_storyboard_route as sr

    service = sr._EditService()
    monkeypatch.setattr(sr.route, "get_rc3_run_service", lambda: service)
    return sr, service


def _plan(monkeypatch, fields, removed):
    from app.services import rc4_render_contract as service

    calls = []

    async def recompile_plan(runs, project_id, run_id, direction, frame, shot_id, *, keyframe_fixes):
        calls.append((shot_id, frame["shot_id"]))
        return {"fields": fields, "removed": removed}

    monkeypatch.setattr(service, "recompile_plan", recompile_plan)
    return calls


def _switches(monkeypatch, gate=True, contract=True):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "rc4_fact_gate_enabled", gate)
    monkeypatch.setattr(get_settings(), "rc4_render_contract_enabled", contract)


@pytest.mark.asyncio
async def test_the_recompile_route_writes_the_compiled_text_as_a_recompile_record(monkeypatch, edit):
    sr, service = edit
    _switches(monkeypatch)
    removed = [{"field": "start_state", "code": g.FIRST_MOMENT, "phrase": "eyes wide open", "fact": "…"}]
    calls = _plan(monkeypatch, {"start_state": "Mina is asleep, eyes closed at the start of the shot."}, removed)
    response = await sr.route.edit_rc3_storyboard(sr._edit_request(service, reset="recompile", fields=None), sr.USER)
    (args,) = service.calls
    assert calls == [(sr.FIRST, sr.FIRST)] and response.edits_appended == 1
    frame = next(f for f in args[5]["frames"] if f["shot_id"] == sr.FIRST)
    assert frame["start_state"] == "Mina is asleep, eyes closed at the start of the shot."
    assert [(r["kind"], r["field"]) for r in args[7]] == [("recompile", "start_state")]
    assert args[7][0]["removed"] == removed
    assert service.kwargs["source_ko_change"]["fields"] == {"start_state": None}  # its Korean copy is stale now
    assert service.kwargs["shot_directions"] is None or sr.FIRST in service.kwargs["shot_directions"]


@pytest.mark.asyncio
async def test_a_clean_frame_recompiles_to_a_record_only(monkeypatch, edit):
    sr, service = edit
    _switches(monkeypatch)
    _plan(monkeypatch, {}, [])
    await sr.route.edit_rc3_storyboard(sr._edit_request(service, reset="recompile", fields=None), sr.USER)
    (args,) = service.calls
    assert [r["kind"] for r in args[7]] == ["recompile"] and args[5] == service.doc["storyboard"]


@pytest.mark.asyncio
async def test_keep_is_refused_for_a_frame_the_compiler_would_change_and_recompile_needs_the_switch(monkeypatch, edit):
    from app.core import rc3_storyboard

    sr, service = edit
    _switches(monkeypatch)
    _plan(monkeypatch, {"start_state": "new"}, [{"field": "start_state", "code": rc.PROSE_CAMERA, "phrase": "x",
                                                 "fact": "y"}])
    monkeypatch.setattr(rc3_storyboard, "keep_frame", lambda doc, direction, shot: (doc["storyboard"], [
        {"kind": "keep", "shotId": shot, "field": None, "before": None, "after": None}]))
    with pytest.raises(HTTPException) as err:
        await sr.route.edit_rc3_storyboard(sr._edit_request(service, reset="keep", fields=None), sr.USER)
    assert err.value.detail["code"] == "recompile_needed" and err.value.detail["errors"] == []  # no raw codes
    assert service.calls == []
    _switches(monkeypatch, contract=False)
    with pytest.raises(HTTPException) as err:
        await sr.route.edit_rc3_storyboard(sr._edit_request(service, reset="recompile", fields=None), sr.USER)
    assert err.value.detail["code"] == "recompile_off" and service.calls == []
    # off, keep is as before (no compile is read)
    calls = _plan(monkeypatch, {"start_state": "new"}, [])
    await sr.route.edit_rc3_storyboard(sr._edit_request(service, reset="keep", fields=None), sr.USER)
    assert calls == [] and [r["kind"] for r in service.calls[0][7]] == ["keep"]


@pytest.mark.asyncio
@pytest.mark.parametrize("room", [5, 6])
async def test_design_pictures_never_crowd_out_the_previous_shot(monkeypatch, registered, room):  # noqa: F811
    """Review H2: the room for design pictures is what is left after the continuity picture the draw may add, so the
    approved previous frame is still sent and the request stays within the model's maximum."""
    from app.core import rc3_direction
    from app.workers.handlers import rc3_frame_generation as handler

    monkeypatch.setattr(handler.settings, "rc3_sequential_keyframes_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_neighbour_redraw_enabled", False)
    monkeypatch.setattr(handler.rc4_fact_gate, "fresh", lambda *a, **k: True)
    monkeypatch.setattr(handler, "_provider_max", lambda: room)

    def prepare(state):
        real = state.runs.get_frame
        frames = state.runs.storyboard["storyboard"]["frames"]
        frames.insert(0, {**copy.deepcopy(frames[0]), "shot_id": "S02_SH01"})
        frames[1]["shot_id"] = "S02_SH02"
        before = frames[0]

        async def get_frame(*ids):
            if ids[-1] == "S02_SH01":
                text = rc3_direction.shot_text(state.runs.direction["direction"], "S02_SH01")
                return {"status": "done", "imageUrl": "https://cdn/prev.png", "imageKey": "prev",
                        "factGate": {"status": g.PASS, "imageKey": "prev", "snapshot": {}, "versions": {}},
                        "renderContract": {"imageKey": "prev", "factsDigest": "f", "sourcesDigest": rc.sources_digest(
                            before, text, (state.runs.direction.get("viewpoints") or {}).get("S02_SH01"))}}
            return await real(*ids)

        state.runs.get_frame = get_frame
        state.job.rc3_shot_id = "S02_SH02"

    state, *_ = await _draw(monkeypatch, prepare, shot="S02_SH02")
    (request, _), = state.provider.requests
    assert len(request.reference_images) <= room  # never past the model's maximum
    assert any("its approved design" in label for label in request.reference_labels)  # the facts first
    if room == 6:
        assert "https://cdn/prev.png" in state.downloads and request.reference_labels[-1] == "previous shot"
    else:  # no room left after the required design picture: the previous shot is left out and recorded
        assert "https://cdn/prev.png" not in state.downloads
        notes = [f for f in state.runs.frame["factGate"]["findings"] if f["code"] == g.ANCHOR_LEFT_OUT]
        assert notes and "design pictures" in notes[0]["message"]


@pytest.mark.asyncio
@pytest.mark.parametrize("gate, contract, sent", [(True, True, True), (True, False, False), (False, True, False)])
async def test_the_page_is_told_the_contract_runs_only_with_the_gate(monkeypatch, gate, contract, sent):
    """Review M6: the rewrite action shows only where the server runs the contract (sent only while on)."""
    from app.api.routes import rc3_approvals

    _switches(monkeypatch, gate=gate, contract=contract)
    config = await rc3_approvals.rc3_config(None)
    assert ("renderContract" in config) is sent and config.get("renderContract", True) is True


# --- phase end, mutation remediation (campaigns on fb88a3c0c) ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_stored_contract_says_what_was_sent_and_from_what(monkeypatch, registered):  # noqa: F811
    from app.core import rc3_direction

    def prepare(state):
        state.runs.direction["viewpoints"] = {SHOT: {"stand": "C_MINA", "by": "owner", "at": "t"}}
        state.runs.direction["approval"] = {**state.runs.direction["approval"],
                                            "viewpointsDigest": g.viewpoints_digest(state.runs.direction)}

    state, *_ = await _draw(monkeypatch, prepare)
    frame = state.runs.frame
    assert "renderContract" in frame, [(f["code"], f["message"][:120]) for f in frame["factGate"]["findings"]]
    c = frame["renderContract"]
    assert set(c) == {"schema", "facts", "factsDigest", "shot", "shotDigest", "sourcesDigest", "references",
                      "validation", "contractId", "worldExtras", "imageKey"}
    assert set(c["shot"]) == {"firstMoment", "framing", "prose", "performance"}
    assert c["shot"]["prose"] == "Mina lies on the single bed.\n\nSoft morning light. Render a medium shot."
    assert c["shot"]["framing"].startswith("FRAMING (") and c["shot"]["performance"].startswith("PERFORMANCE (")
    assert c["facts"]["camera"]["stand"] == "C_MINA"
    assert c["worldExtras"] == ("How these things look (approved; the same in every shot):\n"
                                "- single bed: pale, wood, pale wood.")
    fr = state.runs.storyboard["storyboard"]["frames"][0]
    assert c["sourcesDigest"] == rc.sources_digest(fr, rc3_direction.shot_text(state.runs.direction["direction"], SHOT),
                                                   state.runs.direction["viewpoints"][SHOT])
    assert [r["field"] for r in c["validation"]["removed"]] == ["05"] and c["validation"]["dropped"] == []
    bed = next(r for r in c["references"] if r["kind"] == "object")
    assert bed["viewId"] == "master" and bed["assetId"] == "DESIGN:room_flat.obj_bed"
    assert state.queue.failures == []


@pytest.mark.asyncio
async def test_a_design_hold_fails_the_frame_as_an_invalid_request(monkeypatch, registered):  # noqa: F811
    from app.workers.handlers import rc3_frame_generation as handler

    monkeypatch.setattr(handler, "_provider_max", lambda: 2)
    state, *_ = await _draw(monkeypatch)
    assert state.queue.failures[0][0] == "invalid_request" and state.runs.frame["status"] == "failed"
    assert any(f["code"] == rc.REFERENCE_BUDGET for f in state.runs.frame["factGate"]["findings"])


@pytest.mark.asyncio
@pytest.mark.parametrize("redraw", [False, True])
async def test_a_redraw_keeps_two_places_for_its_neighbours_and_a_first_draw_one(monkeypatch, registered, redraw):  # noqa: F811
    """Re-review Low 3: with the neighbour redraw on, two places are kept only for a frame that has a picture."""
    from app.services import rc4_render_contract as service
    from app.workers.handlers import rc3_frame_generation as handler

    monkeypatch.setattr(handler.settings, "rc3_neighbour_redraw_enabled", True)
    seen: list[int] = []
    real = service.design_references

    async def spy(entries, download, room, shot_id, reserve=0, have=()):
        seen.append(reserve)
        return await real(entries, download, room, shot_id, reserve=reserve, have=have)

    monkeypatch.setattr(handler.rc4_render_contract_service, "design_references", spy)

    def prepare(state):
        if redraw:
            state.runs.frame = {**(state.runs.frame or {}), "imageKey": "old.png", "imageUrl": "https://cdn/old.png"}

    await _draw(monkeypatch, prepare)
    assert seen == [2 if redraw else 0]


@pytest.mark.asyncio
async def test_a_previous_shot_drawn_from_another_stand_is_not_current(monkeypatch, registered):  # noqa: F811
    from app.core import rc3_direction
    from app.workers.handlers import rc3_frame_generation as handler

    monkeypatch.setattr(handler.settings, "rc3_sequential_keyframes_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_neighbour_redraw_enabled", False)
    monkeypatch.setattr(handler.rc4_fact_gate, "fresh", lambda *a, **k: True)

    def prepare(state):
        real = state.runs.get_frame
        frames = state.runs.storyboard["storyboard"]["frames"]
        frames.insert(0, {**copy.deepcopy(frames[0]), "shot_id": "S02_SH01"})
        frames[1]["shot_id"] = "S02_SH02"
        before = frames[0]
        state.runs.direction["viewpoints"] = {"S02_SH01": {"stand": "C_JUN"}}

        async def get_frame(*ids):
            if ids[-1] == "S02_SH01":
                text = rc3_direction.shot_text(state.runs.direction["direction"], "S02_SH01")
                return {"status": "done", "imageUrl": "https://cdn/prev.png", "imageKey": "prev",
                        "factGate": {"status": g.PASS, "imageKey": "prev", "snapshot": {}, "versions": {}},
                        "renderContract": {"imageKey": "prev", "sourcesDigest": rc.sources_digest(
                            before, text, {"stand": "C_MINA"})}}  # drawn from another stand
            return await real(*ids)

        state.runs.get_frame = get_frame
        state.job.rc3_shot_id = "S02_SH02"

    state, *_ = await _draw(monkeypatch, prepare, shot="S02_SH02")
    assert "https://cdn/prev.png" not in state.downloads


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_clip_records_which_keyframe_contract_it_starts_from(monkeypatch, registered):  # noqa: F811
    keyframe, *_ = await _draw(monkeypatch)
    keyframe.runs.frame["renderContract"]["worldExtras"] = "- The room picture also shows the desk; TEST."
    state, result, submits = await _clip(monkeypatch, keyframe)
    assert result["status"] == "completed", state.queue.failures
    clip = state.runs.clips[SHOT]
    kc = keyframe.runs.frame["renderContract"]
    assert clip["renderContract"] == {"factsDigest": kc["factsDigest"], "sourcesDigest": kc["sourcesDigest"],
                                      "keyframeContractId": kc["contractId"],
                                      "keyframeImageKey": keyframe.runs.frame["imageKey"]}
    prompt = submits[0].model_dump()["prompt"]
    assert "- The room picture also shows the desk; TEST.\n" + rc.CLIP_RULE in prompt  # the keyframe's line, word for word


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_clip_s_removed_sentences_are_notes_of_06(monkeypatch, registered):  # noqa: F811
    keyframe, *_ = await _draw(monkeypatch)
    state, result, _submits = await _clip(monkeypatch, keyframe,
                                          video_text="Keep the shoe shelf visible in the background. Slow push-in.")
    notes = [f for f in state.runs.clips[SHOT]["factGate"]["findings"] if f["code"] == rc.PROSE_NOT_IN_VIEW]
    assert notes and notes[0]["subject"] == f"{SHOT}:06:0" and notes[0]["level"] == g.NOTE


@pytest.mark.asyncio
@pytest.mark.parametrize("reset, code, status", [("recompile", "recompile_off", 409)])
async def test_route_refusals_have_their_status(monkeypatch, edit, reset, code, status):
    sr, service = edit
    _switches(monkeypatch, contract=False)
    with pytest.raises(HTTPException) as err:
        await sr.route.edit_rc3_storyboard(sr._edit_request(service, reset=reset, fields=None), sr.USER)
    assert (err.value.status_code, err.value.detail["code"]) == (status, code)
    assert err.value.detail["message"] == "Rewriting a frame from the Direction is not switched on"


@pytest.mark.asyncio
async def test_the_route_s_recompile_refusals_and_records_exactly(monkeypatch, edit):
    from app.core import rc3_storyboard
    from app.services import rc4_render_contract as service_mod

    sr, service = edit
    _switches(monkeypatch)
    with pytest.raises(HTTPException) as err:
        await sr.route.edit_rc3_storyboard(sr._edit_request(service, reset="recompile", fields=None, shot_id=None),
                                           sr.USER)
    assert (err.value.status_code, err.value.detail) == (404, {"code": "shot_not_found", "message":
                                                               "reset=recompile needs shot_id", "errors": []})
    with pytest.raises(HTTPException) as err:
        await sr.route.edit_rc3_storyboard(sr._edit_request(service, reset="recompile", fields=None,
                                                            shot_id="NOPE"), sr.USER)
    assert err.value.status_code == 404 and err.value.detail["message"] == "Shot NOPE is not in this storyboard"

    async def unavailable(*a, **k):
        raise service_mod.RecompileUnavailableError("store down")

    monkeypatch.setattr(service_mod, "recompile_plan", unavailable)
    with pytest.raises(HTTPException) as err:
        await sr.route.edit_rc3_storyboard(sr._edit_request(service, reset="recompile", fields=None), sr.USER)
    assert (err.value.status_code, err.value.detail["code"]) == (503, "recompile_unavailable")
    assert err.value.detail["message"] == "The Direction or the approved facts could not be read: store down"
    assert service.calls == []
    _plan(monkeypatch, {}, [{"field": "start_state", "code": "X", "phrase": "p", "fact": "f"}])
    await sr.route.edit_rc3_storyboard(sr._edit_request(service, reset="recompile", fields=None), sr.USER)
    assert service.calls[-1][7] == [{"kind": "recompile", "shotId": sr.FIRST, "field": None, "before": None,
                                     "after": None, "removed": [{"field": "start_state", "code": "X", "phrase": "p",
                                                                 "fact": "f"}]}]
    assert service.kwargs["source_ko_change"] == {"reset": None, "shot_id": sr.FIRST, "fields": {}, "source_ko": None}
    monkeypatch.setattr(rc3_storyboard, "keep_frame", lambda doc, direction, shot: (doc["storyboard"], [
        {"kind": "keep", "shotId": shot, "field": None, "before": None, "after": None}]))
    _plan(monkeypatch, {"start_state": "x"}, [])
    with pytest.raises(HTTPException) as err:
        await sr.route.edit_rc3_storyboard(sr._edit_request(service, reset="keep", fields=None), sr.USER)
    assert err.value.status_code == 409 and err.value.detail["message"] == (
        "This frame's text contradicts the Direction or the approved facts; rewrite it from the Direction instead of "
        "keeping it")
    _plan(monkeypatch, {}, [])
    await sr.route.edit_rc3_storyboard(sr._edit_request(service, reset="keep", fields=None), sr.USER)
    assert [r["kind"] for r in service.calls[-1][7]] == ["keep"]  # a clean frame is kept
    calls = _plan(monkeypatch, {}, [])
    await sr.route.edit_rc3_storyboard(sr._edit_request(service, reset="recompile", fields=None), sr.USER)
    assert calls == [(sr.FIRST, sr.FIRST)]
