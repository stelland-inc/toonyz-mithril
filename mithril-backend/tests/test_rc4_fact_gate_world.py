"""Slice 2 (D5, D7): every shot's camera is solved in the approved place layout, and its environment pictures are the
approved views that show what that camera sees, chosen before anything is paid for.

Invented data only (P6): CD-106's neutral scene (Mina, Jun, the flat BG:L1, the hallway beyond the door) with an approved
place record built by ``tests.test_rc4_fact_gate.use_places``. Offline and $0.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc4_fact_gate as g
from tests.test_rc4_fact_gate import PLACES, SCENE_PACKAGE, _bind, _fake_places, _scene, use_places


@pytest.fixture
def registered(monkeypatch):
    from app.config import get_settings
    from app.core import rc3_scene_graph as sg
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()
    monkeypatch.setattr(get_settings(), "rc3_step3_approver_uids", "owner-1")
    _fake_places(monkeypatch)


# --- the service ----------------------------------------------------------------------------------------------------------


def test_place_world_joins_the_approved_records_of_one_frame_and_states_no_height(registered):
    from app.services import rc4_fact_gate as service

    doc = _scene()
    rooms = use_places(doc)
    hall = copy.deepcopy(rooms["room_flat"])
    hall["pack"].update(bindings=[], zones=[], objects=[], views=[],
                        room={"polygon": [[5, 0], [9, 0], [9, 2], [5, 2]], "height": 2.6})
    other = copy.deepcopy(hall)
    other["pack"]["frameId"] = "frm_elsewhere"
    record = service.place_world({**rooms, "room_hall": hall, "room_far": other}, ["CHAR:C_MINA", "BG:L1"])
    assert [r["roomId"] for r in record["rooms"]] == ["room_flat", "room_hall"]  # not the other frame's room
    assert record["cast"] == [] and record["placeKey"] == "BG:L1"
    assert {o["objectId"]: o["label"] for o in record["objects"]} == {"obj_bed": "single bed", "obj_shelf": "shoe shelf"}
    assert service.place_world({}, ["BG:L1"]) is None and service.place_world(rooms, ["CHAR:C_MINA"]) is None


@pytest.mark.parametrize("trace, step, words", [
    ({"reason": "WORLD_UNPLACED", "unplaced": ["C_MINA"]}, "step3", "does not map (C_MINA)"),
    ({"reason": "WORLD_NO_STAGING"}, "step4", "cannot be filmed in the approved layout"),
    ({"reason": "WORLD_SCREEN_UNSOLVED"}, "step4", "cannot be filmed in the approved layout"),
    ({"reason": "WORLD_ERROR"}, "step3", "could not be read"),
    ({}, "step3", "could not be read"),
])
def test_a_shot_the_approved_layout_cannot_place_holds_at_its_step(trace, step, words):
    from app.services import rc4_fact_gate as service

    found = service.world_findings({"ok": False, "trace": trace}, {}, None, "S1")
    assert [(f["code"], f["step"], f["level"]) for f in found] == [(g.WORLD_UNPLACED, step, g.HOLD)]
    assert words in found[0]["message"]
    assert service.world_findings(None, {}, None, "S1") == []


def _plan(missing=(), refs=({"assetId": "WORLD:BG:L1:view_0", "imageRef": "https://cdn/v.png"},), items=()):
    return {"ok": True, "refs": list(refs), "plan": {
        "camera": {"room": "room_flat", "x": 1.0, "y": 2.0, "z": 1.4, "yaw": 90.0, "hfov": 60.0},
        "references": {"missing": list(missing)}, "view": {"items": list(items)}}}


def test_a_room_in_view_with_no_approved_picture_or_no_reference_at_all_holds():
    from app.services import rc4_fact_gate as service

    found = service.world_findings(_plan(missing=["room_hall"]), {}, None, "S1")
    assert [(f["code"], f["subject"], f["step"]) for f in found] == [(g.VIEW_MISSING, "room_hall", "step3")]
    assert found[0]["camera"]["yaw"] == 90.0 and "looking 90 degrees" in found[0]["message"]
    none = service.world_findings(_plan(refs=()), {}, None, "S1")
    assert [(f["code"], f["subject"]) for f in none] == [(g.VIEW_MISSING, "room_flat")]
    assert service.world_findings(_plan(), {}, None, "S1") == []


def test_a_designed_object_in_view_needs_its_approved_step3_item():
    from app.services import rc4_fact_gate as service

    rooms = {"room_flat": {"pack": {"items": [{"objectId": "obj_bed", "itemId": "I_MINA_BED"}]}}}
    items = [{"id": "obj_bed", "kind": "object", "label": "single bed"}, {"id": "door_front", "kind": "opening"}]
    package = {"lookup": {"I_MINA_BED": {"approved": False}}}
    found = service.world_findings(_plan(items=items), rooms, package, "S1")
    assert [(f["code"], f["subject"]) for f in found] == [(g.PROP_NOT_APPROVED, "I_MINA_BED")]
    assert "the single bed, which is the Step 3 item I_MINA_BED" in found[0]["message"]
    package["lookup"]["I_MINA_BED"]["approved"] = True
    assert service.world_findings(_plan(items=items), rooms, package, "S1") == []


def test_world_references_are_approved_pictures():
    from app.services import rc4_fact_gate as service

    world = {"refs": [{"assetId": "WORLD:BG:L1:view_0", "imageRef": "https://cdn/v.png"},
                      {"assetId": "WORLD:BG:L1:obj_bed", "imageRef": "world://BG:L1/master/obj_bed.png"},
                      {"assetId": "x"}]}
    assert service.world_approved(world) == {"https://cdn/v.png": g.STEP3,
                                             "world://BG:L1/master/obj_bed.png": g.STEP3}
    assert service.world_approved(None) == {}


# --- the keyframe job -----------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_keyframe_is_drawn_from_the_approved_views_its_camera_needs(monkeypatch, registered):
    from tests.test_rc4_fact_gate import _keyframe

    state, _asked, result, _reads, paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None))
    assert result["status"] == "completed", state.queue.failures
    frame = state.runs.frame
    world = frame["factGate"]["world"]
    assert world["ok"] and world["camera"]["room"] == "room_flat"
    sent = [r for r in frame["references"] if r.get("world")]
    assert sent and all(r["imageRef"].startswith("https://cdn/flat-view-") or r["imageRef"].startswith("world://")
                        for r in sent)
    snapshot = frame["factGate"]["snapshot"]
    assert all(r["assetId"] in snapshot for r in sent)
    prompt = state.provider.requests[0][0].prompt
    assert "WORLD" in prompt and "m tall" not in prompt.split("SCALE")[-1].split("Mina is")[0]  # no person height
    assert "Mina is about" not in prompt  # D7: a character's height is not a Step 3 fact: never stated


@pytest.mark.asyncio
async def test_a_person_in_a_zone_the_approved_place_does_not_map_holds_before_anything_is_paid(monkeypatch,
                                                                                              registered):
    from tests.test_rc4_fact_gate import _keyframe

    def prepare(state):
        PLACES["rooms"]["room_flat"]["pack"]["zones"] = [
            z for z in PLACES["rooms"]["room_flat"]["pack"]["zones"] if z["zoneId"] != "zone_bed"]

    state, asked, result, _reads, paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "failed" and g.WORLD_UNPLACED in result["error"]
    assert state.provider.requests == [] and paid == [] and asked == []


@pytest.mark.asyncio
async def test_a_camera_no_approved_view_shows_holds_before_anything_is_paid(monkeypatch, registered):
    from tests.test_rc4_fact_gate import _keyframe

    def prepare(state):
        pack = PLACES["rooms"]["room_flat"]["pack"]
        pack["views"] = [v for v in pack["views"] if v["role"] == "master"]  # only the master, looking north
        pack["views"][0]["pose"] = {**pack["views"][0]["pose"], "yaw": 180.0}  # and it looks the other way

    state, asked, result, _reads, paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "failed" and g.VIEW_MISSING in result["error"]
    assert state.provider.requests == [] and paid == []


@pytest.mark.asyncio
async def test_without_an_approved_place_the_world_is_never_planned(monkeypatch, registered):
    from app.services import rc3_world_model as world_service
    from tests.test_rc4_fact_gate import _keyframe

    calls: list = []
    real = world_service.prepare

    async def spy(*a, **k):
        calls.append(k.get("record"))
        return await real(*a, **k)

    def prepare(state):
        PLACES["rooms"] = {}
        monkeypatch.setattr(world_service, "prepare", spy)

    state, _asked, result, _reads, _paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert result["status"] == "failed" and g.PLACE_NOT_APPROVED in result["error"] and calls == []


def test_the_scene_s_shots_that_need_the_hallway_still_hold(registered):
    """The hallway's record is not approved in this fixture: SC003-like shots stay held for it, Step 3 named."""
    from app.services import rc4_fact_gate as service

    doc = _scene()
    _bind(doc)
    record = service.storyboard_shots(doc, built=SCENE_PACKAGE, refused=None, sources=doc["assetSources"],
                                      frames=None, keyframe_fixes=True, rooms=use_places(doc))
    hall = [t for t in record["tasks"] if t["subject"] == "zone_hallway"]
    assert hall and hall[0]["step"] == "step3" and "S02_SH01" not in record["held"]
