"""What a keyframe request tells the image model (2026-12-17, three real keyframes the owner found wrong).

- Two people sharing a zone stand where staging's screen sides put them, not in the order of their IDs, clear of the
  walls, the furniture and an open door's leaf.
- An eye-level camera toward a door stands at a person's eyes and looks level.
- The layout guide is sent when its switch is on (the fact gate too), and the rule names it only when it is sent.
- Two things with one approved picture: the picture is sent once, named for both; each thing's approved look is in words.
- A label RC3 composed reaches the model whole.

Invented data only (P6): a narrow corridor with a front door at its end and a neighbour's door on its side wall.
"""

from __future__ import annotations

import copy
import math

import pytest

from app.core import rc3_world_model as wm
from app.core import rc4_render_contract as rc
from tests.test_rc4_fact_gate import registered  # noqa: F401
from tests.test_rc4_slice4_render_contract_jobs import _draw, _payload

PICTURE = "https://cdn/corridor.png"
CORRIDOR = {
    "schema": wm.SCHEMA, "placeKey": "BG:HALL", "version": 1, "status": "approved", "units": "m",
    "rooms": [{"roomId": "room_hall", "label": "corridor", "height": 2.4,
               "polygon": [[3.0, 0.2], [7.0, 0.2], [7.0, 1.5], [3.0, 1.5]]},
              {"roomId": "room_flat", "label": "flat", "height": 2.4,
               "polygon": [[0, 0], [3.0, 0], [3.0, 5.0], [0, 5.0]]}],
    "openings": [{"openingId": "door_front", "kind": "door", "label": "Mina's front door",
                  "rooms": ["room_flat", "room_hall"], "span": [[3.0, 0.4], [3.0, 1.3]], "height": 2.1,
                  "hinge": [3.0, 1.3], "swingInto": "room_hall", "stagingIds": ["door_front"]}],
    "objects": [{"objectId": "room_hall.obj_side", "label": "neighbour's door", "room": "room_hall",
                 "box": [3.25, 0.2, 4.1, 0.25], "z": [0, 2.1], "category": "structural"},
                {"objectId": "room_hall.obj_front", "label": "front door", "room": "room_hall",
                 "box": [3.0, 0.4, 3.05, 1.3], "z": [0, 2.1], "doorOf": "door_front", "category": "structural"},
                {"objectId": "room_flat.obj_front", "label": "front door", "room": "room_flat",
                 "box": [2.95, 0.4, 3.0, 1.3], "z": [0, 2.1], "doorOf": "door_front", "category": "structural"}],
    "zones": [{"zoneId": "zone_hall", "label": "corridor", "room": "room_hall", "at": [3.6, 0.85]},
              {"zoneId": "zone_entry", "label": "entry", "room": "room_flat", "at": [2.4, 0.85]}],
    "cast": [], "props": [],
    "pictures": [{"pictureId": "room_hall.v_master", "room": "room_hall", "imageRef": PICTURE, "size": [1280, 720],
                  "pose": {"x": 6.6, "y": 0.85, "z": 1.5, "yaw": 270, "hfov": 60, "pitch": 0.0}, "crops": {}}],
}
ROOMS = {"room_hall": {"pack": {
    "objects": [{"objectId": "obj_side", "designId": "d_side"}, {"objectId": "obj_front", "designId": "d_front"}],
    "designs": [{"designId": "d_side", "colour": "pale wood"},
                {"designId": "d_front", "colour": "pale wood", "material": "wood", "look": "one handle, no glass"}]}},
         "room_flat": {"pack": {"objects": [{"objectId": "obj_front", "designId": "d_front"}],
                                "designs": [{"designId": "d_front", "colour": "pale wood", "material": "wood",
                                             "look": "one handle, no glass"}]}}}
# C_ABE comes first by ID; staging puts him on the right
BOTH = [{"entityId": "C_ABE", "name": "Abe", "zone": "zone_hall", "posture": "standing"},
        {"entityId": "C_MINA", "name": "Mina", "zone": "zone_hall", "posture": "standing"}]
SIDES = [{"entity_id": "C_MINA", "screen": "left", "depth": "mid"},
         {"entity_id": "C_ABE", "screen": "right", "depth": "mid"}]


def _plan(size="MS", toward="C_ABE", in_frame=None, people=None, door="open", record=None, angle="eye"):
    return wm.shot_plan(copy.deepcopy(record or CORRIDOR), {
        "shotId": "SH", "camera": {"size": size, "angle": angle, "toward": toward},
        "inFrame": SIDES if in_frame is None else in_frame, "people": BOTH if people is None else people,
        "doors": {"door_front": door}})


def _missed(plan):
    """Who staging names that the camera does not show as staging says (a room without a picture is not about them)."""
    return [f for f in plan["findings"] if f["code"] != wm.NO_PICTURE]


def _leaf_distance(plan, entity, state="open"):
    p = plan["placed"][entity]
    return wm._point_segment((p["x"], p["y"]), *wm.door_leaf(CORRIDOR["openings"][0], CORRIDOR, state))


# --- where two people in one zone stand ------------------------------------------------------------------------------


@pytest.mark.parametrize("size, toward", [("MS", "C_ABE"), ("MLS", "C_MINA"), ("MS", "C_MINA")])
def test_two_people_in_one_zone_stand_on_the_sides_staging_names(size, toward):
    plan = _plan(size, toward)
    assert _missed(plan) == [] and plan["camera"]["notes"] == []
    u = {it["id"]: it["box"]["uc"] for it in plan["view"]["items"] if it["kind"] == "person"}
    assert u["C_MINA"] < 0.4 and u["C_ABE"] > 0.6  # the other way round from the order of their IDs
    assert plan["camera"]["room"] == "room_hall" and plan["camera"]["distance"] >= 1.9  # a normal lens, stood back


def test_nobody_stands_in_the_open_door_s_leaf_a_wall_or_furniture():
    record = copy.deepcopy(CORRIDOR)
    record["objects"].append({"objectId": "room_hall.obj_crate", "label": "crate", "room": "room_hall",
                              "box": [4.6, 0.2, 5.4, 1.1], "z": [0, 0.8]})
    for rec in (CORRIDOR, record):
        plan = _plan("MLS", "C_MINA", record=rec)
        for entity in ("C_ABE", "C_MINA"):
            p = plan["placed"][entity]
            assert _leaf_distance(plan, entity) >= wm.BODY
            assert wm._dist_to_edges((p["x"], p["y"]), rec["rooms"][0]["polygon"]) >= wm.WALL_MARGIN
            assert rec is CORRIDOR or not (4.6 < p["x"] < 5.4 and p["y"] < 1.1)


def test_a_shot_the_usual_order_already_solves_keeps_it():
    swapped = [{**SIDES[0], "screen": "right"}, {**SIDES[1], "screen": "left"}]
    usual, _ = wm.place_people(CORRIDOR, BOTH)
    one = _plan("MS", "C_ABE", in_frame=[{**SIDES[1], "screen": "center"}])
    assert {e: (p["x"], p["y"]) for e, p in one["placed"].items()} == {e: (p["x"], p["y"]) for e, p in usual.items()}
    assert _missed(_plan("MS", "C_ABE", in_frame=swapped)) == []


def test_every_other_way_to_stand_moves_one_zone_s_people_together_and_keeps_a_named_axis():
    placed, _ = wm.place_people(CORRIDOR, BOTH)
    ways = wm.arrangements(CORRIDOR, placed, SIDES, {"door_front": "closed"})
    assert ways and all(set(w) == set(placed) for w in ways)
    gaps = {round(math.dist((w["C_ABE"]["x"], w["C_ABE"]["y"]), (w["C_MINA"]["x"], w["C_MINA"]["y"])), 3) for w in ways}
    assert gaps == {wm.SHARED_SPACING, wm.TALKING_SPACING}
    named = copy.deepcopy(CORRIDOR)
    named["zones"][0]["spread"] = [1, 0]
    axis = wm.arrangements(named, placed, SIDES, {"door_front": "closed"})
    assert axis and all(abs(w["C_ABE"]["y"] - w["C_MINA"]["y"]) < 1e-9 for w in axis)
    # nobody to move: one person, nobody of the zone in frame, a lying pair
    alone, _ = wm.place_people(CORRIDOR, BOTH[:1])
    assert wm.arrangements(CORRIDOR, alone, SIDES, {}) == []
    assert wm.arrangements(CORRIDOR, placed, [{"entity_id": "C_X"}], {}) == []
    assert wm.arrangements(CORRIDOR, {e: {**p, "lying": True} for e, p in placed.items()}, SIDES, {}) == []


def test_room_to_stand():
    at, shut, wide = (3.6, 0.85), {"door_front": "closed"}, {"door_front": "open"}
    assert wm._room_to_stand(CORRIDOR, "room_hall", at, (4.6, 0.85), wide)
    assert wm._room_to_stand(CORRIDOR, "room_hall", at, (3.6, 1.05), shut)
    assert not wm._room_to_stand(CORRIDOR, "room_hall", at, (3.6, 1.05), wide)  # within the leaf's reach
    assert not wm._room_to_stand(CORRIDOR, "room_hall", at, (3.6, 1.4), shut)  # against the wall
    assert not wm._room_to_stand(CORRIDOR, "room_hall", at, (2.4, 0.85), wide)  # the other room
    assert not wm._room_to_stand(CORRIDOR, "room_hall", at, (3.7, 0.36), shut)  # against the neighbour's door
    ceiling = copy.deepcopy(CORRIDOR)
    ceiling["objects"] = [{"objectId": "room_hall.obj_lamp", "room": "room_hall", "box": [4.5, 0.7, 4.7, 1.0],
                           "z": [2.3, 2.4]}]
    assert wm._room_to_stand(ceiling, "room_hall", at, (4.6, 0.85), shut)  # overhead: no obstacle


# --- eye level toward a door -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("door", ["open", "ajar", "closed"])
def test_an_eye_level_shot_toward_a_door_is_level_at_a_person_s_eyes(door):
    plan = _plan("MS", "door_front", in_frame=[SIDES[1]], people=BOTH[:1], door=door)
    assert plan["camera"]["pitch"] == 0.0
    assert plan["camera"]["z"] == pytest.approx(1.7 * wm.EYE_FRACTION, abs=1e-3)  # never 93% of the door's height


def test_the_eyes_are_the_people_s_own_when_their_height_is_known():
    record = copy.deepcopy(CORRIDOR)
    record["cast"] = [{"entityId": "C_ABE", "name": "Abe", "height": 1.5}]
    plan = _plan("MS", "door_front", in_frame=[SIDES[1]], people=BOTH[:1], record=record)
    assert plan["camera"]["z"] == pytest.approx(1.5 * wm.EYE_FRACTION, abs=1e-3)


def test_a_door_with_nobody_in_the_shot_and_a_door_in_a_close_up_are_aimed_at_as_before():
    empty = _plan("MS", "door_front", in_frame=[], people=[])
    assert empty["camera"]["pitch"] < 0  # its middle
    foot = _plan("CU", "door_front", in_frame=[], people=[])
    assert foot["camera"]["pitch"] < empty["camera"]["pitch"]  # its lower part
    assert _plan("MS", "door_front", in_frame=[SIDES[1]], people=BOTH[:1], angle="low")["camera"]["z"] == 0.75


# --- one picture for two things --------------------------------------------------------------------------------------


def _design(object_id, image=PICTURE, label="x"):
    return {"assetId": f"DESIGN:{object_id}", "role": "sheet", "imageRef": image, "name": label, "world": "design"}


def test_two_doors_on_one_picture_are_one_picture_named_for_both():
    refs = [{"assetId": "CHAR:C_MINA", "role": "sheet", "imageRef": "https://cdn/mina.png", "name": "Mina"},
            _design("room_hall.obj_side"), _design("room_hall.obj_front"), _design("room_flat.obj_front")]
    before = copy.deepcopy(refs)
    out = rc.share_pictures(refs, CORRIDOR)
    assert refs == before  # nothing given is changed
    assert [r["assetId"] for r in out] == ["CHAR:C_MINA", "DESIGN:room_hall.obj_side"]
    assert out[1]["name"].startswith("the approved design of the neighbour's door (on the left of it); the Mina's front "
                                     "door (in the middle of it): the shape,")
    assert out[1]["alsoDesigns"] == ["DESIGN:room_hall.obj_front", "DESIGN:room_flat.obj_front"]


def test_a_design_on_the_place_s_own_picture_is_named_on_it():
    place = {"assetId": "WORLD:BG:HALL:room_hall.v_master", "role": "background", "imageRef": PICTURE,
             "name": "the corridor: how it looks", "world": "picture"}
    (out,) = rc.share_pictures([place, _design("room_hall.obj_front"), _design("room_hall.obj_side")], CORRIDOR)
    assert (out["assetId"], out["role"]) == (place["assetId"], "background")
    assert out["name"].startswith("the corridor: how it looks. It also shows the approved design of the Mina's front door "
                                  "(in the middle of it); the neighbour's door (on the left of it): keep")


def test_a_design_with_its_own_picture_and_anything_else_is_sent_as_it_was():
    other = _design("room_hall.obj_side", image="https://cdn/door.png", label="the neighbour's door: its design")
    unknown = _design("room_gone.obj_x", image="https://cdn/x.png")
    sheet = {"assetId": "ITEM:I", "role": "sheet", "imageRef": "https://cdn/i.png", "name": "phone"}
    assert rc.share_pictures([other, unknown, sheet], CORRIDOR) == [other, unknown, sheet]


def test_a_design_picture_whose_own_camera_does_not_see_the_thing_is_not_sent_as_its_design():
    record = copy.deepcopy(CORRIDOR)
    record["objects"].append({"objectId": "room_hall.obj_bin", "label": "bin", "room": "room_hall",
                              "box": [6.8, 0.3, 6.95, 0.5], "z": [0, 0.5]})  # behind the picture's camera
    (kept,) = rc.share_pictures([_design("room_hall.obj_bin"), _design("room_hall.obj_side")], record)
    assert kept["assetId"] == "DESIGN:room_hall.obj_side" and "alsoDesigns" not in kept
    assert kept["name"].startswith("the approved design of the neighbour's door (on the left of it): the shape")
    unknown = _design("room_hall.obj_bin", image="https://cdn/bin.png")  # no view of that picture: sent as it was
    assert rc.share_pictures([unknown], record) == [unknown]


def test_the_approved_look_of_what_is_in_view_is_said_in_words_once_per_door():
    plan = {"view": {"items": [{"kind": "opening", "id": "door_front"}, {"kind": "object", "id": "room_hall.obj_side"},
                               {"kind": "object", "id": "room_hall.obj_front"},
                               {"kind": "object", "id": "room_flat.obj_front"}, {"kind": "object", "id": "gone"}]}}
    assert rc.design_words(CORRIDOR, plan, ROOMS) == (
        "How these things look (approved; the same in every shot):\n- neighbour's door: pale wood.\n"
        "- Mina's front door: pale wood, wood, one handle, no glass.")
    assert rc.design_words(CORRIDOR, {"view": {"items": []}}, ROOMS) == ""
    assert rc.design_words(CORRIDOR, plan, {}) == ""


# --- through the real job --------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_the_guide_is_sent_when_its_switch_is_on_and_the_rule_names_it_only_then(monkeypatch, registered, on):  # noqa: F811
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "rc3_world_guide_enabled", on)
    monkeypatch.setattr(get_settings(), "rc4_rc3_reference_roles_enabled", True)
    monkeypatch.setattr(get_settings(), "rc3_no_lettering_enabled", True)
    plan = {}
    real = wm.shot_plan

    def wide(*a, **k):  # the scene's shot framed wide enough for a guide
        out = real(*a, **k)
        if out.get("ok"):
            out["guide"] = True
        plan.update(out)
        return out

    monkeypatch.setattr(wm, "shot_plan", wide)
    state, _asked, result, _reads, _paid = await _draw(monkeypatch)
    assert result["status"] == "completed", state.queue.failures
    (request, _key), = state.provider.requests
    guides = [label for label in request.reference_labels if label.startswith("layout guide for this exact camera")]
    assert len(guides) == int(on)
    assert (wm.WORLD_RULE in request.prompt) is on and (wm.world_rule(False) in request.prompt) is not on
    assert rc.NO_LABELS in request.prompt and "- single bed: pale, wood, pale wood." in request.prompt
    if on:
        texts = [t for kind, t in _payload(request) if kind == "text"]
        assert any("never its flat look or colours" in t for t in texts)  # the whole label, its rule included
        assert any(str(r["assetId"]).endswith(":guide") for r in state.runs.frame["renderContract"]["references"])


def test_only_a_label_rc3_composed_may_be_long():
    from app.models.reference_roles import MAX_COMPOSED_LABEL_CHARS, MAX_LABEL_CHARS, sanitize_label

    assert len(sanitize_label("x" * 900)) == MAX_LABEL_CHARS == 80
    assert len(sanitize_label("x" * 900, MAX_COMPOSED_LABEL_CHARS)) == MAX_COMPOSED_LABEL_CHARS == 600


# --- seen through an ajar door ---------------------------------------------------------------------------------------

THROUGH = [{"entityId": "C_ABE", "name": "Abe", "zone": "zone_hall", "posture": "standing"},
           {"entityId": "C_MINA", "name": "Mina", "zone": "zone_entry", "posture": "standing"}]
THROUGH_SIDES = [{"entity_id": "C_MINA", "screen": "left", "depth": "mid"},
                 {"entity_id": "C_ABE", "screen": "right", "depth": "fore"}]


def test_someone_seen_through_an_ajar_door_steps_towards_its_gap_so_the_camera_can_stand_back():
    shot = {"shotId": "SH", "camera": {"size": "MS", "angle": "eye", "toward": "door_front"},
            "inFrame": THROUGH_SIDES, "people": THROUGH, "doors": {"door_front": "ajar"}, "cameraZone": "zone_hall"}
    plan = wm.shot_plan(copy.deepcopy(CORRIDOR), shot)
    assert _missed(plan) == [] and plan["camera"]["hfov"] < wm.MAX_HFOV and plan["camera"]["distance"] >= 1.9
    mina = plan["placed"]["C_MINA"]
    assert mina["x"] == 2.4 and 0.4 < mina["y"] < 0.85  # along the wall, towards the gap at the free jamb
    assert plan["placed"]["C_ABE"]["x"] == 3.6  # who stands in the camera's room does not move


def test_gap_positions():
    placed, _ = wm.place_people(CORRIDOR, THROUGH)
    ways = wm.gap_positions(CORRIDOR, placed, THROUGH_SIDES, {"door_front": "ajar"}, "room_hall")
    assert [round(w["C_MINA"]["y"], 2) for w in ways] == [0.75, 0.65, 0.55, 0.45, 0.35]
    assert all(w["C_ABE"] == placed["C_ABE"] and w["C_MINA"]["x"] == 2.4 for w in ways)
    assert wm.gap_positions(CORRIDOR, placed, THROUGH_SIDES, {"door_front": "open"}, "room_hall") == []
    assert wm.gap_positions(CORRIDOR, placed, THROUGH_SIDES, {"door_front": "ajar"}, "room_flat") == []
    assert wm.gap_positions(CORRIDOR, placed, [THROUGH_SIDES[1]], {"door_front": "ajar"}, "room_hall") == []
    lying = {**placed, "C_MINA": {**placed["C_MINA"], "lying": True}}
    assert wm.gap_positions(CORRIDOR, lying, THROUGH_SIDES, {"door_front": "ajar"}, "room_hall") == []


# --- the trace's warnings read what was sent ------------------------------------------------------------------------


def test_a_door_s_swing_printed_in_world_counts_as_stated():
    from app.core import rc3_handoff_carry as carry

    record = copy.deepcopy(CORRIDOR)
    record["openings"][0]["sized"] = True  # its size and swing are approved: WORLD prints them
    plan = _plan("MS", "door_front", in_frame=[SIDES[1]], people=BOTH[:1], door="ajar", record=record)
    text = wm.world_block(record, plan)
    assert wm.HINGED in text and wm.OPENING_INTO in text
    facts = {"doors": [{"door": "Mina's front door", "position": "ajar", "moves": False}]}
    assert carry.doors_swing_unknown(facts, text) == []
    assert carry.doors_swing_unknown(facts, text.replace(wm.HINGED, "x").replace(wm.OPENING_INTO, "y")) == [
        "Mina's front door"]


# --- review C (2026-12-17) -------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("integrity", [False, True])
@pytest.mark.parametrize("room, guide_sent, previous_sent", [(5, False, False), (6, False, True), (7, True, True)])
async def test_the_layout_guide_is_counted_and_gives_way_to_designs_and_the_previous_shot(
        monkeypatch, registered, integrity, room, guide_sent, previous_sent):  # noqa: F811
    """Review C-2/C-3: with the guide on, never more pictures than the model takes (integrity on or off), and the guide
    is left out before the previous shot loses the place kept for it."""
    from app.config import get_settings
    from app.core import rc3_direction
    from app.core import rc4_fact_gate as g
    from app.workers.handlers import rc3_frame_generation as handler

    monkeypatch.setattr(get_settings(), "rc3_world_guide_enabled", True)
    real_plan = wm.shot_plan

    def wide(*a, **k):
        out = real_plan(*a, **k)
        if out.get("ok"):
            out["guide"] = True
        return out

    monkeypatch.setattr(wm, "shot_plan", wide)
    monkeypatch.setattr(handler.settings, "rc3_sequential_keyframes_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_neighbour_redraw_enabled", False)
    monkeypatch.setattr(handler.settings, "rc3_reference_integrity_enabled", integrity)
    monkeypatch.setattr(handler.rc4_fact_gate, "fresh", lambda *a, **k: True)
    monkeypatch.setattr(handler, "_provider_max", lambda: room)

    def prepare(state):
        real = state.runs.get_frame
        frames = state.runs.storyboard["storyboard"]["frames"]
        frames.insert(0, {**copy.deepcopy(frames[0]), "shot_id": "S02_SH01"})
        frames[1]["shot_id"] = "S02_SH02"
        first = frames[0]

        async def get_frame(*ids):
            if ids[-1] == "S02_SH01":
                text = rc3_direction.shot_text(state.runs.direction["direction"], "S02_SH01")
                return {"status": "done", "imageUrl": "https://cdn/prev.png", "imageKey": "prev",
                        "factGate": {"status": g.PASS, "imageKey": "prev", "snapshot": {}, "versions": {}},
                        "renderContract": {"imageKey": "prev", "factsDigest": "f", "sourcesDigest": rc.sources_digest(
                            first, text, (state.runs.direction.get("viewpoints") or {}).get("S02_SH01"))}}
            return await real(*ids)

        state.runs.get_frame = get_frame
        state.job.rc3_shot_id = "S02_SH02"

    state, _asked, result, _reads, _paid = await _draw(monkeypatch, prepare, shot="S02_SH02")
    assert result["status"] == "completed", state.queue.failures
    (request, _key), = state.provider.requests
    assert len(request.reference_images) <= room
    assert any(label.startswith("layout guide") for label in request.reference_labels) is guide_sent
    assert ("https://cdn/prev.png" in state.downloads) is previous_sent
    assert any(label.startswith("the shoe shelf") for label in request.reference_labels)  # the required design
    assert (wm.WORLD_RULE in request.prompt) is guide_sent and (wm.world_rule(False) in request.prompt) is not guide_sent


def test_a_picture_sent_for_two_doors_traces_to_both_in_the_stored_contract():
    """Review C-4: the contract names every design a shared picture was sent for."""
    refs = rc.share_pictures([_design("room_hall.obj_side"), _design("room_hall.obj_front")], copy.deepcopy(CORRIDOR))
    entries = rc.reference_entries(refs, {
        f"{rc.DESIGN_PREFIX}room_hall.obj_side": {"objectId": "room_hall.obj_side", "designId": "d_side", "room": "h"},
        f"{rc.DESIGN_PREFIX}room_hall.obj_front": {"objectId": "room_hall.obj_front", "designId": "d_front",
                                                   "room": "h"}})
    assert len(refs) == 1
    assert sorted((e["slot"], e["objectId"]) for e in entries) == [(0, "room_hall.obj_front"),
                                                                   (0, "room_hall.obj_side")]
    stored = rc.contract(facts_snapshot={}, shot={}, references=entries, removed=[], sources="s")["references"]
    assert [r.get("shared") for r in stored].count(True) == 1  # re-review N-4: the merged one says so


def test_a_design_picture_left_out_because_its_camera_does_not_see_the_thing_is_recorded():
    """Review C-5: never dropped in silence; a note (the look is sent in words), not a hold."""
    from app.core import rc4_fact_gate as g

    record = copy.deepcopy(CORRIDOR)
    record["pictures"][0]["pose"]["yaw"] = 90  # the corridor's picture looks away from both doors
    not_shown: list[str] = []
    assert rc.share_pictures([_design("room_hall.obj_front")], record, not_shown) == []
    assert not_shown == [f"{rc.DESIGN_PREFIX}room_hall.obj_front"]
    (note,) = rc.not_shown_notes(not_shown, record, "SH", ROOMS)
    assert note["code"] == rc.DESIGN_NOT_SHOWN and note["level"] == g.NOTE and note["name"] == "Mina's front door"
    # re-review N-2: a design that says nothing in words either cannot be conveyed at all: it holds, never a false note
    rooms = copy.deepcopy(ROOMS)
    rooms["room_hall"]["pack"]["designs"][1] = {"designId": "d_front"}
    (hold,) = rc.not_shown_notes(not_shown, record, "SH", rooms)
    assert hold["code"] == rc.OBJECT_REFERENCE_MISSING and hold["level"] == g.HOLD and hold["name"] == "Mina's front door"


def test_people_are_never_moved_onto_someone_else():
    """Review C-6: a third person stands at a zone next to the pair (the arrangement put Abe 0.05 m from Jun)."""
    record = copy.deepcopy(CORRIDOR)
    record["zones"].append({"zoneId": "zone_mid", "label": "mid", "room": "room_hall", "at": [4.2, 0.85]})
    people = [*BOTH, {"entityId": "C_JUN", "name": "Jun", "zone": "zone_mid", "posture": "standing"}]
    in_frame = [*SIDES, {"entity_id": "C_JUN", "screen": "center", "depth": "back"}]
    placed, _ = wm.place_people(record, people)
    ways = wm.arrangements(record, placed, in_frame, {"door_front": "closed"})
    assert ways
    for way in ways:
        for a, b in (("C_ABE", "C_JUN"), ("C_MINA", "C_JUN")):
            assert math.dist((way[a]["x"], way[a]["y"]), (way[b]["x"], way[b]["y"])) >= 2 * wm.BODY
    shot = {"shotId": "S", "camera": {"size": "MLS", "angle": "eye", "toward": "C_MINA"}, "inFrame": in_frame,
            "people": people, "doors": {"door_front": "closed"}}
    plan = wm.shot_plan(record, shot)
    if plan.get("ok"):
        spots = plan["placed"]
        assert all(math.dist((spots[a]["x"], spots[a]["y"]), (spots["C_JUN"]["x"], spots["C_JUN"]["y"]))
                   >= 2 * wm.BODY for a in ("C_ABE", "C_MINA"))


def test_turned_furniture_is_kept_clear_by_its_own_outline():
    """Review C-11: a box drawn around a turned table is not where it stands."""
    record = copy.deepcopy(CORRIDOR)
    record["objects"].append({"objectId": "room_flat.obj_table", "label": "table", "room": "room_flat",
                              "box": [0.5, 2.0, 2.5, 4.0], "z": [0, 0.75],
                              "corners": [[1.5, 2.0], [2.5, 3.0], [1.5, 4.0], [0.5, 3.0]]})
    at = (2.4, 0.85)
    assert not wm._room_to_stand(record, "room_flat", at, (1.5, 3.0), {})  # its middle
    assert wm._room_to_stand(record, "room_flat", at, (0.7, 2.2), {})  # inside the box, outside the turned table
    assert not wm._room_to_stand(record, "room_flat", at, (2.0, 1.5), {}, [(2.1, 1.5)])  # someone stands there


def test_two_things_with_one_name_keep_each_their_own_look():
    """Review C-8: a red chair and a blue chair are both said."""
    record = copy.deepcopy(CORRIDOR)
    record["objects"] += [{"objectId": f"room_hall.obj_c{i}", "label": "chair", "room": "room_hall",
                           "box": [5.0 + i, 0.3, 5.4 + i, 0.7], "z": [0, 0.9], "category": "furniture"}
                          for i in (1, 2)]
    rooms = copy.deepcopy(ROOMS)
    rooms["room_hall"]["pack"]["objects"] += [{"objectId": "obj_c1", "designId": "d_c1"},
                                              {"objectId": "obj_c2", "designId": "d_c2"}]
    rooms["room_hall"]["pack"]["designs"] += [{"designId": "d_c1", "colour": "red"},
                                              {"designId": "d_c2", "colour": "blue"}]
    plan = {"view": {"items": [{"kind": "object", "id": "room_hall.obj_c1"},
                               {"kind": "object", "id": "room_hall.obj_c2"}]}}
    words = rc.design_words(record, plan, rooms)
    assert "- chair: red." in words and "- chair: blue." in words
