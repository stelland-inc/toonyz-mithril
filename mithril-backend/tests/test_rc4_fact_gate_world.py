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
    assert {o["objectId"]: o["label"] for o in record["objects"]} == {"room_flat.obj_bed": "single bed",
                                                                      "room_flat.obj_shelf": "shoe shelf"}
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


def _plan(missing=(), whole=True, items=()):
    return {"ok": True, "refs": [], "plan": {
        "camera": {"room": "room_flat", "x": 1.0, "y": 2.0, "z": 1.4, "yaw": 90.0, "hfov": 60.0},
        "references": {"missing": list(missing), "whole": {"pictureId": "view_90"} if whole else None,
                       "crops": [], "look": None},
        "view": {"items": list(items), "cameraRoom": "room_flat", "rooms": ["room_flat"]}}}


def test_a_room_in_view_with_no_approved_picture_or_no_reference_at_all_holds():
    from app.services import rc4_fact_gate as service

    found = service.world_findings(_plan(missing=["room_hall"]), {}, None, "S1")
    assert [(f["code"], f["subject"], f["step"]) for f in found] == [(g.VIEW_MISSING, "room_hall", "step3")]
    assert found[0]["camera"]["yaw"] == 90.0 and "looking 90 degrees" in found[0]["message"]
    none = service.world_findings(_plan(whole=False), {}, None, "S1")  # review H2: the camera's own room, unshown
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
        pack["views"] = [v for v in pack["views"] if v["role"] == "master"]  # only the master, with no crop
        pack["views"][0]["crops"] = {}
        pack["views"][0]["pose"] = {**pack["views"][0]["pose"], "yaw": 55.0}  # facing away from the camera (235)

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


# --- a doorway to a place with no approved record --------------------------------------------------------------------------


def _flat_with_arch(kind="arch"):
    """The flat (5 by 4 m) with a doorway in its north wall to a kitchen that has no approved record (invented)."""
    from app.core import rc4_place_pack as pp

    pack = {"frameId": "frm_flat", "room": {"polygon": [[0, 0], [5, 0], [5, 4], [0, 4]], "height": 2.5},
            "openings": [{"openingId": "arch_k", "objectId": None, "kind": kind, "label": "kitchen archway",
                          "span": [[2.0, 4.0], [3.0, 4.0]], "height": 2.1, "hinge": None if kind == "arch" else [2.0, 4.0],
                          "swingInto": None, "leadsTo": "room_kitchen", "stagingIds": ["arch_k"]}],
            "objects": [], "zones": [], "bindings": [{"assetId": "BG:L1"}], "views": [], "items": []}
    return pp.world({"room_flat": pack}, place_key="BG:L1")


def _camera(yaw, x=2.5, y=1.0):
    return {"ok": True, "refs": [], "plan": {
        "camera": {"room": "room_flat", "x": x, "y": y, "z": 1.4, "yaw": yaw, "hfov": 60.0, "pitch": 0.0},
        "doors": {}, "references": {"missing": [], "whole": {"pictureId": "master"}, "crops": [], "look": None},
        "view": {"items": [], "cameraRoom": "room_flat", "rooms": ["room_flat"]}}}


def test_a_doorway_whose_far_side_is_not_approved_is_kept_out_of_the_layout_and_listed():
    record = _flat_with_arch()
    assert record["openings"] == [] and [(m["openingId"], m["leadsTo"], m["room"]) for m in record["missing"]] == [
        ("arch_k", "room_kitchen", "room_flat")]
    from app.core import rc3_world_model as wm

    assert wm.validate(record) == []  # the layout stays valid: the solver never sees an unknown far side


def test_a_camera_looking_through_an_open_doorway_to_an_unapproved_place_holds():
    from app.services import rc4_fact_gate as service

    record = _flat_with_arch()
    toward = _camera(yaw=0.0)  # facing north, the archway ahead
    found = service.world_findings(toward, {}, None, "S1", record, "16:9")
    assert [(f["code"], f["subject"], f["step"]) for f in found] == [(g.VIEW_MISSING, "room_kitchen", "step3")]
    assert "kitchen archway" in found[0]["message"]
    assert service.world_findings(_camera(yaw=180.0), {}, None, "S1", record, "16:9") == []  # facing away
    assert service.world_findings(toward, {}, None, "S1", None, "16:9") == []  # no record given: nothing to check


def test_a_closed_door_to_an_unapproved_place_does_not_hold_but_an_open_one_does():
    from app.services import rc4_fact_gate as service

    record = _flat_with_arch(kind="door")
    shut = _camera(yaw=0.0)
    assert service.world_findings(shut, {}, None, "S1", record, "16:9") == []
    opened = _camera(yaw=0.0)
    opened["plan"]["doors"] = {"arch_k": "open"}
    assert [f["code"] for f in service.world_findings(opened, {}, None, "S1", record, "16:9")] == [g.VIEW_MISSING]


def test_the_layout_names_rooms_by_their_record_names():
    from app.services import rc4_fact_gate as service

    doc = _scene()
    rooms = use_places(doc)
    rooms["room_flat"]["name"] = {"value": {"ko": "미나의 집", "en": "Mina's flat"}, "origin": "design"}
    record = service.place_world(rooms, ["BG:L1"])
    assert [r["label"] for r in record["rooms"]] == ["Mina's flat"]


def test_the_solver_keeps_the_staged_state_of_a_door_to_an_unapproved_place():
    """Review H1, on the real solver path: the staging opens a door whose far side has no approved record; the plan
    knows it is open, so a camera facing it holds."""
    from app.core import rc3_world_model as wm
    from app.services import rc4_fact_gate as service

    record = _flat_with_arch(kind="door")
    record["zones"] = [{"zoneId": "z_mid", "label": "the middle", "room": "room_flat", "at": [2.5, 2.8], "match": []}]
    shot = {"shotId": "S1", "camera": {"size": "MS"}, "inFrame": [{"entity_id": "C_A", "screen": "center"}],
            "people": [{"entityId": "C_A", "name": "A", "zone": "z_mid", "posture": "standing"}],
            "doors": {"arch_k": "open"}, "props": []}
    plan = wm.shot_plan(record, shot)
    assert plan["ok"] and plan["doors"]["arch_k"] == "open"
    facing = {**plan, "camera": {**plan["camera"], "x": 2.5, "y": 1.0, "yaw": 0.0}}
    found = service.world_findings({"ok": True, "plan": facing}, {}, None, "S1", record, "16:9")
    assert (g.VIEW_MISSING, "room_kitchen") in [(f["code"], f["subject"]) for f in found]
    shut = wm.shot_plan(record, {**shot, "doors": {"arch_k": "closed"}})
    assert shut["doors"]["arch_k"] == "closed"


def test_a_room_seen_through_a_doorway_needs_a_picture_looking_this_way():
    """Review H2 / re-review R-4: a connected room in view is shown only by the picture the request sends for it (the
    solver's ``beyond``, within its angle); a second room beyond, or one with no picture that way, holds."""
    from app.services import rc4_fact_gate as service

    record = {"rooms": [{"roomId": "room_flat", "label": "flat"}, {"roomId": "room_hall", "label": "hall"},
                        {"roomId": "room_kit", "label": "kitchen"}],
              "pictures": [{"pictureId": "hall_n", "room": "room_hall", "pose": {"yaw": 0.0}},
                           {"pictureId": "flat_s", "room": "room_flat", "pose": {"yaw": 170.0}},
                           {"pictureId": "flat_n", "room": "room_flat", "pose": {"yaw": 0.0}}], "missing": []}
    plan = _camera(yaw=180.0)["plan"]
    plan["view"]["rooms"] = ["room_flat", "room_hall"]
    assert service.uncovered_rooms(record, plan) == [("room_hall", "beyond")]
    plan["references"]["beyond"] = {"pictureId": "hall_s", "room": "room_hall"}
    assert service.uncovered_rooms(record, plan) == []
    plan["view"]["rooms"].append("room_kit")  # a second room beyond: no picture of it is sent
    assert service.uncovered_rooms(record, plan) == [("room_kit", "beyond")]


def test_a_crop_shows_the_camera_s_room_only_from_a_picture_looking_its_way():
    """Re-review R-2: a crop cut from a picture facing the other way shows a thing, not the walls behind it."""
    from app.services import rc4_fact_gate as service

    record = {"rooms": [{"roomId": "room_flat", "label": "flat"}],
              "pictures": [{"pictureId": "flat_s", "room": "room_flat", "pose": {"yaw": 170.0}},
                           {"pictureId": "flat_n", "room": "room_flat", "pose": {"yaw": 0.0}}], "missing": []}
    plan = _camera(yaw=180.0)["plan"]
    plan["references"].update(whole=None, crops=[{"pictureId": "flat_n", "id": "arch"}])
    assert service.uncovered_rooms(record, plan) == [("room_flat", "facing")]
    plan["references"]["crops"] = [{"pictureId": "flat_s", "id": "bed"}]
    assert service.uncovered_rooms(record, plan) == []


def test_two_layouts_or_no_layout_hold():
    from app.services import rc4_fact_gate as service

    doc = _scene()
    rooms = use_places(doc)
    assert service.world_missing(rooms, ["BG:L1"], "S1") == []
    other = copy.deepcopy(rooms["room_flat"])
    other["pack"].update(frameId="frm_other", bindings=[{"assetId": "BG:L2"}])
    found = service.world_missing({**rooms, "room_other": other}, ["BG:L1", "BG:L2"], "S1")
    assert [(f["code"], f["subject"], f["step"]) for f in found] == [(g.WORLD_UNPLACED, "WORLD_FRAMES", "step3")]
    found = service.world_missing(rooms, ["BG:L9"], "S1")
    assert [(f["code"], f["subject"]) for f in found] == [(g.WORLD_UNPLACED, "WORLD_NO_RECORD")]


def test_solver_findings_that_waste_a_draw_hold_at_step4_and_a_screen_side_is_a_note():
    from app.services import rc4_fact_gate as service

    plan = _plan()
    plan["plan"]["findings"] = [{"code": "WORLD_OUT_OF_FRAME", "entityId": "C_A"},
                                {"code": "WORLD_SCREEN_UNSOLVED", "entityId": "C_B"}]
    found = service.world_findings(plan, {}, None, "S1")
    assert [(f["code"], f["subject"], f["step"]) for f in found] == [(g.WORLD_UNPLACED, "WORLD_OUT_OF_FRAME", "step4")]


def test_two_place_records_that_disagree_on_a_shared_doorway_hold():
    from app.core import rc4_place_pack as pp
    from app.services import rc4_fact_gate as service

    def side(key, other, into, poly):
        return {"frameId": "frm_f", "room": {"polygon": poly, "height": 2.5},
                "openings": [{"openingId": "d1", "objectId": None, "kind": "door", "label": "door",
                              "span": [[2, 0], [3, 0]], "height": 2.1, "hinge": [2, 0], "swingInto": into,
                              "leadsTo": other, "stagingIds": []}],
                "objects": [], "zones": [], "bindings": [], "views": [], "items": []}

    a = side("room_a", "room_b", "here", [[0, 0], [5, 0], [5, 4], [0, 4]])
    b = side("room_b", "room_a", "here", [[0, -3], [5, -3], [5, 0], [0, 0]])
    record = pp.world({"room_a": a, "room_b": b})
    assert record["conflicts"] == [{"openingId": "d1", "rooms": ["room_a", "room_b"]}]
    found = service.world_findings(_plan(), {}, None, "S1", record)
    assert (g.WORLD_UNPLACED, "d1") in [(f["code"], f["subject"]) for f in found]
    b["openings"][0]["swingInto"] = "room_a"  # both say it opens into room_a
    assert pp.world({"room_a": a, "room_b": b})["conflicts"] == []


def test_an_item_link_is_read_in_this_place_only_and_by_record_key_too():
    from app.services import rc4_fact_gate as service

    rooms = {"room_flat": {"pack": {"items": [{"objectId": "obj_bed", "itemId": "itm_bed"}]}},
             "room_far": {"pack": {"items": [{"objectId": "obj_bed", "itemId": "I_OTHER"}]}}}
    record = {"rooms": [{"roomId": "room_flat"}], "pictures": [], "missing": []}
    items = [{"id": "room_flat.obj_bed", "kind": "object", "label": "bed"}]  # re-review N-1: the layout's own ID
    package = {"lookup": {"I_BED": {"approved": True, "recordKey": "itm_bed"}, "I_OTHER": {"approved": False}}}
    assert service.world_findings(_plan(items=items), rooms, package, "S1", record) == []
    package["lookup"]["I_BED"]["approved"] = False
    assert [f["subject"] for f in service.world_findings(_plan(items=items), rooms, package, "S1", record)] == [
        "itm_bed"]


def test_a_keyframe_drawn_from_a_view_removed_since_is_stale():
    """Re-review R-3: the snapshot names each place view a keyframe was drawn from; a view no longer approved makes the
    keyframe stale for its clip and for 06, even though the layout did not change."""
    from app.services import rc4_fact_gate as service

    world = {"refs": [{"assetId": "WORLD:BG:L1:view_180", "imageRef": "https://cdn/flat-view-180.png"},
                      {"assetId": "WORLD:BG:L1:obj_bed", "imageRef": "world://BG:L1/master/obj_bed.png"}]}
    record = {"pictures": [{"pictureId": "master", "imageRef": "https://cdn/flat.png"},
                           {"pictureId": "view_180", "imageRef": "https://cdn/flat-view-180.png"}]}
    snap = service.world_snapshot(world, record)
    assert snap["WORLD:BG:L1:obj_bed"]["view"] == "https://cdn/flat.png"
    assert snap["WORLD:BG:L1:view_180"]["view"] == "https://cdn/flat-view-180.png"
    frame = {"imageUrl": "u", "factGate": {"status": "pass", "snapshot": snap, "versions": {"base": "b"}}}
    rooms = {"room_flat": {"pack": {"frameId": "frm_flat", "bindings": [{"assetId": "BG:L1"}],
                                    "views": [{"imageRef": "https://cdn/flat.png"},
                                              {"imageRef": "https://cdn/flat-view-180.png"}]}},
             # re-review N-4: another place keeping the same picture does not keep this one's view approved
             "room_far": {"pack": {"frameId": "frm_far", "bindings": [{"assetId": "BG:L9"}],
                                   "views": [{"imageRef": "https://cdn/flat-view-180.png"}]}}}
    assert g.fresh_views(frame, rooms) and g.fresh_views(frame, None)
    rooms["room_flat"]["pack"]["views"].pop()
    assert not g.fresh_views(frame, rooms)
    assert g.fresh_views({"factGate": {"snapshot": {}}}, rooms)


def test_a_closed_door_to_an_unapproved_place_is_named_closed_in_world():
    """Re-review R-5: the camera sees the closed door to the kitchen (no approved record): WORLD says it stays closed."""
    from app.core import rc3_world_model as wm

    record = _flat_with_arch(kind="door")
    plan = {"camera": {"room": "room_flat", "x": 2.5, "y": 1.0, "z": 1.4, "yaw": 0.0, "hfov": 60.0, "pitch": 0.0},
            "doors": {}}
    assert wm.closed_beyond(record, plan) == ["kitchen archway"]
    assert wm.closed_beyond(record, {**plan, "doors": {"arch_k": "open"}}) == []
    assert wm.closed_beyond(record, {**plan, "camera": {**plan["camera"], "yaw": 180.0}}) == []


def test_two_rooms_of_one_layout_never_share_a_picture_or_object_id():
    """Re-review N-1: two rooms of one layout each with a view called ``master`` and an object called ``obj_bed``: every
    ID in the layout is its room's own, so the camera in one room is never sent the other room's picture."""
    from app.core import rc3_world_model as wm
    from app.core import rc4_place_pack as pp
    from app.services import rc4_fact_gate as service

    def room(poly, ref, yaw):
        return {"frameId": "frm_f", "room": {"polygon": poly, "height": 2.5}, "openings": [],
                "objects": [{"objectId": "obj_bed", "box": [poly[0][0] + 0.2, 0.2, poly[0][0] + 1.2, 1.2], "z": [0, 0.5]}],
                "zones": [], "bindings": [], "items": [],
                "views": [{"viewId": "master", "imageRef": ref, "role": "master", "faces": None,
                           "pose": {"x": poly[0][0] + 2, "y": 3.5, "z": 1.4, "yaw": yaw, "hfov": 70.0},
                           "size": [1280, 720], "crops": {"obj_bed": [0, 300, 400, 720]}, "lookOnly": False}]}

    record = pp.world({"room_a": room([[0, 0], [4, 0], [4, 4], [0, 4]], "https://cdn/A.png", 180.0),
                       "room_b": room([[10, 0], [14, 0], [14, 4], [10, 4]], "https://cdn/B.png", 180.0)})
    ids = [p["pictureId"] for p in record["pictures"]]
    assert ids == ["room_a.master", "room_b.master"] and len(set(ids)) == 2
    assert [o["objectId"] for o in record["objects"]] == ["room_a.obj_bed", "room_b.obj_bed"]
    assert [list(p["crops"]) for p in record["pictures"]] == [["room_a.obj_bed"], ["room_b.obj_bed"]]
    assert wm.validate(record) == []
    world = {"refs": [{"assetId": "WORLD:BG:L1:room_a.master", "imageRef": "https://cdn/A.png"},
                      {"assetId": "WORLD:BG:L1:room_a.obj_bed", "imageRef": "world://BG:L1/room_a.master/room_a.obj_bed.png"}]}
    snap = service.world_snapshot(world, record)
    assert {v["view"] for v in snap.values()} == {"https://cdn/A.png"}


# --- mutation remediation (campaign on f30c42330) -------------------------------------------------------------------------


def test_an_ajar_door_to_an_unapproved_place_holds_and_a_hidden_one_does_not():
    from app.services import rc4_fact_gate as service

    record = _flat_with_arch(kind="door")
    ajar = _camera(yaw=0.0)
    ajar["plan"]["doors"] = {"arch_k": "ajar"}
    assert [f["subject"] for f in service.world_findings(ajar, {}, None, "S1", record, "16:9")] == ["room_kitchen"]
    behind = _camera(yaw=0.0, y=3.9)  # standing in the doorway's own wall line, looking away: not in view
    behind["plan"]["doors"] = {"arch_k": "open"}
    behind["plan"]["camera"]["yaw"] = 180.0
    assert service.unapproved_doorways(record, behind["plan"]) == []
    assert service.unapproved_doorways({**record, "missing": ["arch_k"]}, ajar["plan"]) == []  # a bare name: ignored


def test_the_snapshot_skips_references_with_no_id_or_address():
    from app.services import rc4_fact_gate as service

    world = {"refs": [{"assetId": "WORLD:BG:L1:x", "imageRef": None}, {"imageRef": "https://cdn/v.png"},
                      {"assetId": "WORLD:BG:L1:room_flat.master", "imageRef": "https://cdn/v.png"},
                      {"assetId": "WORLD:BG:L1:odd", "imageRef": "world://short"}]}
    snap = service.world_snapshot(world, {"pictures": []})
    assert list(snap) == ["WORLD:BG:L1:room_flat.master", "WORLD:BG:L1:odd"]
    assert snap["WORLD:BG:L1:room_flat.master"] == {"imageRef": "https://cdn/v.png", "source": g.STEP3,
                                                    "view": "https://cdn/v.png"}
    assert "view" not in snap["WORLD:BG:L1:odd"]  # a crop address that names no picture: no view recorded
    assert service.world_snapshot(None, None) == {}


def test_the_camera_s_room_is_read_from_the_camera_when_the_view_does_not_name_it():
    from app.services import rc4_fact_gate as service

    record = {"rooms": [{"roomId": "room_flat"}], "pictures": [{"pictureId": "p", "room": "room_flat",
                                                                 "pose": {"yaw": 180.0}}], "missing": []}
    plan = _camera(yaw=180.0)["plan"]
    plan["view"].pop("cameraRoom")
    plan["references"].update(whole=None, crops=[{"pictureId": "p", "id": "x"}])
    assert service.uncovered_rooms(record, plan) == []
    plan["references"]["crops"] = []
    assert service.uncovered_rooms(record, plan) == [("room_flat", "facing")]
    plan["references"]["missing"] = ["room_flat"]
    assert service.uncovered_rooms(record, plan) == [("room_flat", "none")]  # listed once, as unpictured
