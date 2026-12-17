"""World model prototype (``rc3_world_model_enabled``): one ``rc4.world.v1`` record per place, a camera solved from
staging, what it sees, the references and text it gets, the layout guide, the chain across a scene boundary, and the
keyframe handler with the switch on and off.

Every place, name and size here is invented (P6): Mina's flat and the corridor outside it, on CD-106's neutral
fixture (``fixtures/cd105_handoff_scene.json``: SCENE_02 in the flat, SCENE_03 at its front door). Offline and $0.
"""

from __future__ import annotations

import copy
import io
import math

import pytest

from app.core import rc3_world_guide as wg
from app.core import rc3_world_model as wm


@pytest.fixture
def registered(monkeypatch):
    """The stamped (v2) scene-graph readers, as the worker registers them at start; isolated per test."""
    from app.core import rc3_scene_graph as sg
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


FLAT = {
    "schema": wm.SCHEMA, "placeKey": "BG:L1", "version": 3, "status": "approved", "units": "m",
    "rooms": [
        {"roomId": "flat", "label": "one-room flat", "height": 2.4,
         "polygon": [[0, 0], [3.0, 0], [3.0, 4.0], [0, 4.0]]},
        {"roomId": "hall", "label": "building corridor", "height": 2.4,
         "polygon": [[3.12, -2.0], [4.7, -2.0], [4.7, 6.0], [3.12, 6.0]]},
    ],
    "openings": [
        {"openingId": "door_front", "kind": "door", "label": "front door", "rooms": ["flat", "hall"],
         "span": [[3.0, 1.0], [3.0, 1.9]], "height": 2.05, "leverHeight": 1.0, "hinge": [3.0, 1.9],
         "swingInto": "flat", "hingeWords": "hinged on its north edge", "stagingIds": ["door_front"]},
    ],
    "objects": [
        {"objectId": "bed", "label": "single bed", "room": "flat", "box": [0.0, 2.0, 1.1, 4.0], "z": [0, 0.5],
         "landmark": True, "scaleNote": "about 2 m long, its mattress at knee height"},
        {"objectId": "desk", "label": "desk", "room": "flat", "box": [1.6, 3.5, 2.6, 4.0], "z": [0, 0.75],
         "landmark": True},
    ],
    "zones": [
        {"zoneId": "zone_bed", "label": "bed", "room": "flat", "at": [1.45, 2.8], "lying": [0.55, 3.0],
         "match": ["bed"]},
        {"zoneId": "zone_entry", "label": "entryway", "room": "flat", "at": [2.55, 1.45], "spread": [0, 1],
         "match": ["entryway"]},
        {"zoneId": "zone_hallway", "label": "corridor outside the door", "room": "hall", "at": [3.9, 1.45],
         "spread": [0, 1], "match": ["corridor"]},
    ],
    "cast": [{"entityId": "C_MINA", "name": "Mina", "height": 1.6},
             {"entityId": "C_JUN", "name": "Jun", "height": 1.9}],
    "props": [{"propId": "phone", "ids": ["prop_phone"], "label": "phone", "size": "hand-sized, about 15 cm"}],
    "pictures": [
        {"pictureId": "master", "room": "flat", "assetId": "BG:L1", "imageKey": "cdn/a.png",
         "pose": {"x": 0.3, "y": 0.2, "z": 1.3, "yaw": 30, "hfov": 90, "pitch": 0}, "size": [16, 9],
         "crops": {"door_front": [12, 0, 16, 9], "bed": [0, 4, 7, 9], "desk": [7, 4, 11, 8]}},
    ],
}

TWO = [{"entity_id": "C_MINA", "screen": "left", "depth": "mid"},
       {"entity_id": "C_JUN", "screen": "right", "depth": "mid"}]
AT_DOOR = [{"entityId": "C_MINA", "name": "Mina", "zone": "zone_entry", "posture": "standing"},
           {"entityId": "C_JUN", "name": "Jun", "zone": "zone_hallway", "posture": "standing"}]


def _plan(camera=None, in_frame=None, people=None, doors=None, **extra):
    shot = {"shotId": "SH", "camera": camera or {"size": "MS", "angle": "eye", "toward": "C_MINA"},
            "inFrame": TWO if in_frame is None else in_frame, "people": AT_DOOR if people is None else people,
            "doors": {"door_front": "open"} if doors is None else doors, **extra}
    return wm.shot_plan(copy.deepcopy(FLAT), shot)


def _u(plan, entity):
    return next(it["box"]["uc"] for it in plan["view"]["items"] if it["id"] == entity)


# --- the record ----------------------------------------------------------------------------------------------------


def test_a_valid_record_has_no_problems():
    assert wm.validate(FLAT) == []


@pytest.mark.parametrize("change, problem", [
    (lambda r: r["objects"][0].update(box=[5.0, 5.0, 6.0, 6.0]), "object bed: outside its room"),
    (lambda r: r["openings"][0].update(rooms=["flat", "attic"]), "opening door_front: rooms"),
    (lambda r: r["openings"][0].update(swingInto="attic"), "opening door_front: swingInto"),
    (lambda r: r["zones"][1].update(at=[9.0, 9.0]), "zone zone_entry: outside its room"),
    (lambda r: r["cast"][0].update(height=0), "cast C_MINA: height"),
    (lambda r: r.update(schema="other"), f"not a {wm.SCHEMA} record"),
])
def test_a_broken_record_says_why(change, problem):
    record = copy.deepcopy(FLAT)
    change(record)
    assert problem in wm.validate(record)


def test_an_unusable_record_plans_nothing():
    record = copy.deepcopy(FLAT)
    record["rooms"] = []
    plan = wm.shot_plan(record, {"camera": {}, "inFrame": [], "people": []})
    assert plan["ok"] is False and plan["reason"] == wm.NO_RECORD


# --- walls, doors and leaves ---------------------------------------------------------------------------------------


def test_a_wall_blocks_and_an_open_door_lets_through():
    inside, outside = (2.5, 1.45), (3.9, 1.45)
    beside = (2.5, 3.0), (3.9, 3.0)
    assert wm.blocked(FLAT, *beside, {"door_front": "open"})  # through the wall
    assert wm.blocked(FLAT, inside, outside, {"door_front": "closed"})
    assert not wm.blocked(FLAT, inside, outside, {"door_front": "open"})


def test_an_ajar_doors_leaf_blocks_the_line_it_crosses_and_not_the_gap_beside_it():
    hinge, tip = wm.door_leaf(FLAT["openings"][0], FLAT, "ajar")
    assert hinge == (3.0, 1.9) and tip[0] < 3.0  # turned into the flat
    assert wm.blocked(FLAT, (2.4, 1.75), (3.9, 1.75), {"door_front": "ajar"})  # across the leaf
    assert not wm.blocked(FLAT, (2.6, 1.05), (3.9, 1.05), {"door_front": "ajar"})  # the gap at the free jamb


# --- people --------------------------------------------------------------------------------------------------------


def test_people_are_placed_at_their_zone_with_their_height_and_spread_when_they_share_it():
    placed, unplaced = wm.place_people(FLAT, [
        {"entityId": "C_MINA", "zone": "zone_entry", "posture": "standing"},
        {"entityId": "C_JUN", "zone": "zone_entry", "posture": "standing"},
        {"entityId": "C_X", "zone": "zone_roof", "zoneLabel": "the roof", "posture": "standing"}])
    assert unplaced == ["C_X"]
    assert placed["C_MINA"]["height"] == 1.6 and placed["C_JUN"]["top"] == 1.9
    assert placed["C_JUN"]["y"] != placed["C_MINA"]["y"] and placed["C_JUN"]["x"] == placed["C_MINA"]["x"]


def test_a_zone_is_found_by_its_label_words_and_a_lying_person_lies_on_the_bed():
    placed, _ = wm.place_people(FLAT, [{"entityId": "C_MINA", "zone": "zone_9", "zoneLabel": "Corner with the bed.",
                                        "posture": "lying"}])
    assert (placed["C_MINA"]["x"], placed["C_MINA"]["y"]) == (0.55, 3.0) and placed["C_MINA"]["lying"]


def test_a_person_in_frame_the_record_cannot_place_leaves_the_shot_as_it_was():
    plan = _plan(people=[{"entityId": "C_MINA", "zone": "zone_roof", "posture": "standing"}],
                 in_frame=[{"entity_id": "C_MINA", "screen": "center", "depth": "mid"}])
    assert plan == {"ok": False, "reason": wm.UNPLACED, "unplaced": ["C_MINA"]}


# --- the camera ----------------------------------------------------------------------------------------------------


def test_the_camera_keeps_each_person_on_the_side_staging_names():
    plan = _plan()
    assert _u(plan, "C_MINA") < 0.4 and _u(plan, "C_JUN") > 0.6
    swapped = _plan(in_frame=[{"entity_id": "C_MINA", "screen": "right", "depth": "mid"},
                              {"entity_id": "C_JUN", "screen": "left", "depth": "mid"}])
    assert _u(swapped, "C_MINA") > 0.6 and _u(swapped, "C_JUN") < 0.4
    assert not [f for f in plan["findings"] if f["code"] == wm.SCREEN_UNSOLVED]


def test_the_camera_stands_where_staging_puts_it():
    inside = _plan(cameraZone="zone_entry")
    outside = _plan(cameraZone="zone_hallway")
    assert inside["camera"]["room"] == "flat" and outside["camera"]["room"] == "hall"


def test_the_camera_never_stands_outside_every_room_and_widens_its_lens_in_a_small_one():
    plan = _plan(camera={"size": "WS", "angle": "eye", "toward": "C_MINA"},
                 in_frame=[{"entity_id": "C_MINA", "screen": "center", "depth": "mid"}],
                 people=[AT_DOOR[0]])
    cam = plan["camera"]
    assert wm.room_of(FLAT, (cam["x"], cam["y"])) is not None
    assert cam["hfov"] > wm.BASE_HFOV


def test_the_shot_size_sets_how_much_of_the_subject_fills_the_frame():
    def height_share(size):
        plan = _plan(camera={"size": size, "angle": "eye", "toward": "C_JUN"},
                     in_frame=[{"entity_id": "C_JUN", "screen": "center", "depth": "mid"}], people=AT_DOOR,
                     cameraZone="zone_hallway")
        box = next(it["box"] for it in plan["view"]["items"] if it["id"] == "C_JUN")
        return box["v1"] - box["v0"]
    assert height_share("CU") > height_share("MS") > height_share("WS")


def test_a_closed_door_hides_the_person_behind_it_and_says_so():
    plan = _plan(doors={"door_front": "closed"}, cameraZone="zone_entry",
                 camera={"size": "MS", "angle": "eye", "toward": "C_MINA"})
    assert any(f["code"] == wm.BLOCKED and f["entityId"] == "C_JUN" for f in plan["findings"])


def test_a_door_as_the_target_aims_low_in_a_close_up():
    plan = _plan(camera={"size": "CU", "angle": "low", "toward": "door_front"})
    assert plan["camera"]["pitch"] < 0 and plan["lookingAt"] == "the front door"


# --- references ----------------------------------------------------------------------------------------------------


def test_a_corridor_camera_never_gets_the_room_picture_and_the_corridor_is_named_unpictured():
    plan = _plan(cameraZone="zone_hallway")
    assert plan["references"]["whole"] is None
    assert "hall" in plan["references"]["missing"]
    assert {"code": wm.NO_PICTURE, "rooms": ["hall"]} in plan["findings"]
    block = wm.world_block(FLAT, plan)
    assert "The building corridor has no approved picture" in block


def test_a_camera_looking_the_pictures_way_gets_the_whole_picture_and_one_looking_back_gets_crops():
    doors = {"door_front": "open"}
    pose = dict(FLAT["pictures"][0]["pose"])
    same_way = wm.choose_references(FLAT, pose, wm.view(FLAT, pose, {}, doors, 16 / 9), 16 / 9)
    back = {**pose, "x": 2.6, "y": 3.2, "yaw": 150}
    looking_back = wm.choose_references(FLAT, back, wm.view(FLAT, back, {}, doors, 16 / 9), 16 / 9)
    assert same_way["whole"]["pictureId"] == "master" and same_way["crops"] == []
    assert looking_back["whole"] is None and looking_back["crops"]
    looking_out = _plan(cameraZone="zone_entry", camera={"size": "MS", "angle": "eye", "toward": "C_JUN"})
    # inside, looking at the door the picture also shows from nearly the same direction: the whole picture
    assert looking_out["references"]["whole"]["yawDiff"] <= wm.WHOLE_PICTURE_YAW


def test_the_pictures_own_view_is_found_by_the_same_projection():
    assert wm.picture_view(FLAT, FLAT["pictures"][0], 16 / 9) >= {"bed", "desk", "door_front"}


# --- text ----------------------------------------------------------------------------------------------------------


def test_the_world_block_names_the_camera_the_view_left_to_right_and_the_sizes():
    plan = _plan(cameraZone="zone_entry", camera={"size": "MS", "angle": "eye", "toward": "C_JUN"})
    block = wm.world_block(FLAT, plan)
    assert block.startswith("WORLD (one fixed layout for this place")
    assert "- Camera: in the one-room flat" in block
    assert "front door (open, hinged on its north edge); through it: the building corridor" in block
    assert "Jun is about 1.90 m tall; Mina is about 1.60 m tall." in block
    assert "Jun is about a head taller than Mina" in block
    assert "The front door is about 2.05 m tall and 0.90 m wide: its top is about 15 cm above Jun's head" in block


def test_scale_words_follow_the_numbers():
    jun = {"name": "Jun", "height": 1.9}
    assert wm._height_relation(0.5, jun) == "it reaches about Jun's knee"
    assert wm._height_relation(1.0, jun) == "it reaches about Jun's hip"
    assert wm._height_relation(1.9, jun) == "its top is level with Jun's head"
    near_same = wm._people_relation({"name": "A", "height": 1.7}, {"name": "B", "height": 1.68})
    assert near_same == "A and B are about the same height"


def test_the_qa_asks_where_the_door_is_and_who_is_taller():
    plan = _plan(cameraZone="zone_entry", camera={"size": "MS", "angle": "eye", "toward": "C_JUN"})
    questions = [q["question"] for q in plan["questions"]]
    assert "Is Jun clearly taller than Mina?" in questions
    assert "Does the open front door show the building corridor beyond it?" in questions
    assert all(q["severity"] == "soft" and q["kind"] == "place" for q in plan["questions"])


# --- the guide -----------------------------------------------------------------------------------------------------


def test_the_guide_is_a_png_of_the_frame_size_the_same_for_the_same_plan():
    from PIL import Image

    plan = _plan()
    one, two = wg.render(FLAT, plan, (320, 180)), wg.render(FLAT, plan, (320, 180))
    assert one == two and Image.open(io.BytesIO(one)).size == (320, 180)
    other = _plan(cameraZone="zone_hallway")
    assert wg.render(FLAT, other, (320, 180)) != one


def test_the_guide_draws_each_person_in_their_colour_where_the_projection_puts_them():
    from PIL import Image

    plan = _plan()
    image = Image.open(io.BytesIO(wg.render(FLAT, plan, (640, 360)))).convert("RGB")
    for name, colour in plan["guideColours"].items():
        person = next(p for p in plan["placed"].values() if p["name"] == name)
        u = _u(plan, person["entityId"])
        hits = [x for x in range(640) for y in range(0, 360, 6) if image.getpixel((x, y)) == wg.COLOURS[colour]]
        assert hits and abs(sum(hits) / len(hits) / 640 - u) < 0.08


def test_only_medium_and_wider_shots_want_a_guide():
    assert _plan()["guide"] is True
    assert _plan(camera={"size": "CU", "angle": "eye", "toward": "C_MINA"})["guide"] is False


# --- continuity ----------------------------------------------------------------------------------------------------


DIRECTION = {"shots": [
    {"shot_id": "A1", "scene_id": "SA", "asset_ids": ["BG:L1"]}, {"shot_id": "A2", "scene_id": "SA", "asset_ids": ["BG:L1"]},
    {"shot_id": "B1", "scene_id": "SB", "asset_ids": ["BG:L1"]}, {"shot_id": "B2", "scene_id": "SB", "asset_ids": ["BG:L1"]},
    {"shot_id": "C1", "scene_id": "SC", "asset_ids": ["BG:L2"]}]}


def test_a_scene_that_goes_on_in_the_same_place_waits_for_the_scene_before():
    shots = [s["shot_id"] for s in DIRECTION["shots"]]
    assert wm.chain_starts(DIRECTION, shots) == ["A1", "C1"]
    assert [wm.chain_next(DIRECTION, s) for s in shots] == ["A2", "B1", "B2", None, None]
    assert wm.chain_previous(DIRECTION, "B1") == "A2" and wm.chain_previous(DIRECTION, "C1") is None


def test_the_previous_frame_is_labelled_when_the_view_turns_to_another_room():
    inside = _plan(cameraZone="zone_entry")
    outside = _plan(cameraZone="zone_hallway")
    assert wm.previous_label(outside, inside).startswith("previous shot, taken from another side")
    assert wm.previous_label(inside, inside) is None


def test_the_storyboard_report_flags_a_height_that_changes_between_shots():
    a = _plan()
    b = copy.deepcopy(a)
    b["placed"]["C_MINA"]["height"] = 1.7
    report = wm.storyboard_report(FLAT, [a, b])
    assert {"code": "WORLD_HEIGHT_CHANGED", "entityId": "C_MINA"} in report["findings"]
    assert wm.storyboard_report(FLAT, [a, copy.deepcopy(a)])["findings"] == []


# --- the stamped scene and the handler -----------------------------------------------------------------------------


def test_the_shot_is_read_from_the_verified_walk(registered):
    from tests.test_cd105_handoff_off_baseline import _direction

    doc = _direction()
    shot = wm.shot_inputs(doc, "S03_SH03")
    assert shot["camera"]["toward"] == "C_JUN" and [f["entity_id"] for f in shot["inFrame"]] == ["C_MINA", "C_JUN"]
    zones = {p["entityId"]: p["zone"] for p in shot["people"]}
    assert zones == {"C_MINA": "zone_entry", "C_JUN": "zone_hallway"} and shot["doors"] == {"door_front": "open"}
    plan = wm.shot_plan(FLAT, shot)
    assert plan["ok"] and plan["camera"]["room"] in ("flat", "hall")
    assert wm.shot_inputs({"direction": {"shots": []}}, "S03_SH03") is None


async def _draw(monkeypatch, shot_id, *, on=True, record=FLAT, guide=True):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_cd109_off_baseline import run_keyframe

    calls: list[str] = []

    def prepare(state, _handler):
        async def get_world_record(project_id, place_key):
            calls.append(place_key)
            return copy.deepcopy(record) if record and place_key == record["placeKey"] else None

        state.runs.get_world_record = get_world_record

    monkeypatch.setattr(handler.settings, "rc3_world_model_enabled", on)
    monkeypatch.setattr(handler.settings, "rc3_world_guide_enabled", guide)
    state, asked = await run_keyframe(monkeypatch, shot_id, "demo", on=True, prepare=prepare)
    return state, asked, calls


def _request(state):
    request = state.provider.requests[0][0]
    return request.model_dump(exclude={"reference_images"}), [len(b) for b in request.reference_images]


@pytest.mark.asyncio
async def test_switched_on_the_keyframe_is_planned_from_the_record(monkeypatch, registered):
    state, asked, calls = await _draw(monkeypatch, "S03_SH04")
    frame = state.runs.frame
    sent = frame["sentPrompt"]
    assert calls == ["BG:L1"]
    assert "WORLD (one fixed layout for this place" in sent and "SCALE (keep these proportions" in sent
    assert "SET (" not in sent and wm.WORLD_RULE in sent
    world = frame["worldModel"]
    assert world["ok"] and world["record"] == {"placeKey": "BG:L1", "version": 3, "status": "approved"}
    names = state.provider.requests[0][0].reference_labels
    assert any(n.startswith("layout guide for this exact camera") for n in names)  # MS: a guide
    backgrounds = [r for r in frame["references"] if r["role"] == "background"]
    assert backgrounds and all(r["assetId"].startswith("WORLD:") or r["assetId"] == "BG:L1" for r in backgrounds)
    questions = [q["question"] for q in asked[0]]
    assert any("taller than" in q for q in questions)


@pytest.mark.asyncio
async def test_switched_on_a_close_up_gets_no_guide(monkeypatch, registered):
    state, _asked, _calls = await _draw(monkeypatch, "S03_SH02")
    names = state.provider.requests[0][0].reference_labels
    assert not any(n.startswith("layout guide") for n in names)
    assert state.runs.frame["worldModel"]["ok"]


@pytest.mark.asyncio
@pytest.mark.parametrize("record, reason", [(None, wm.NO_RECORD), ({**FLAT, "status": "draft"}, wm.NOT_APPROVED)])
async def test_with_no_approved_record_the_request_is_the_switched_off_one(monkeypatch, registered, record, reason):
    on, _asked, _calls = await _draw(monkeypatch, "S03_SH04", record=record)
    off, _asked2, calls = await _draw(monkeypatch, "S03_SH04", on=False)
    assert calls == []  # off: never read
    assert _request(on) == _request(off)
    assert on.runs.frame["worldModel"]["reason"] == reason and "worldModel" not in off.runs.frame


@pytest.mark.asyncio
async def test_a_record_measured_on_another_picture_sends_no_crop_of_it(monkeypatch, registered):
    record = copy.deepcopy(FLAT)
    record["pictures"][0]["imageKey"] = "cdn/older.png"
    state, _asked, _calls = await _draw(monkeypatch, "S03_SH04", record=record)
    world = state.runs.frame["worldModel"]
    assert world["ok"] and {"code": wm.PICTURE_STALE, "pictureId": "master"} in world["findings"]
    assert not [r for r in state.runs.frame["references"] if str(r.get("assetId")).startswith("WORLD:BG:L1:")
                and not r["assetId"].endswith(":guide")]


@pytest.mark.asyncio
async def test_a_fault_in_the_world_model_draws_as_before(monkeypatch, registered):
    from app.services import rc3_world_model as service

    def broken(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(service.wm, "shot_plan", broken)
    on, _asked, _calls = await _draw(monkeypatch, "S03_SH04")
    off, _asked2, _calls2 = await _draw(monkeypatch, "S03_SH04", on=False)
    assert _request(on) == _request(off)
    assert on.runs.frame["worldModel"]["reason"] == "WORLD_ERROR"


def test_the_switches_are_off_by_default_and_in_no_profile():
    from app.config import Settings
    from app.core import rc3_profiles

    fields = Settings.model_fields
    assert fields["rc3_world_model_enabled"].default is False and fields["rc3_world_guide_enabled"].default is False
    text = repr({k: v for k, v in vars(rc3_profiles).items() if not k.startswith("__")})
    assert "rc3_world_model_enabled" not in text and "rc3_world_guide_enabled" not in text


def test_the_yaw_helpers():
    assert wm._yaw_to((0, 0), (0, 1)) == 0.0 and math.isclose(wm._yaw_to((0, 0), (1, 0)), 90.0)
    assert wm._yaw_diff(350, 10) == 20 and wm._compass(90) == "east"


@pytest.mark.asyncio
async def test_a_crop_or_guide_made_for_the_draw_never_costs_a_card_read(monkeypatch, registered):
    """Found by the SC002-SC003 replay: with the cards on, the first background reference got a card read (a paid
    vision call) even when it was a crop or the layout guide made for this draw."""
    from app.workers.handlers import rc3_frame_generation as handler

    read: list[str] = []

    async def card_for(runs, job, project_id, kind, name, notes, image_ref, image):
        read.append(image_ref)
        return None

    monkeypatch.setattr(handler.rc3_sheet_cards_service, "card_for", card_for)
    monkeypatch.setattr(handler.settings, "rc3_keyframe_consistency_enabled", True)
    state, _asked, _calls = await _draw(monkeypatch, "S03_SH04")
    assert any(str(r["imageRef"]).startswith("world://") for r in state.runs.frame["references"])
    assert read and not [r for r in read if str(r).startswith("world://")]


def test_a_mounted_object_is_placed_by_where_it_sits():
    record = copy.deepcopy(FLAT)
    record["objects"].append({"objectId": "shelf", "label": "wall shelf", "room": "flat", "box": [0.0, 1.0, 0.3, 1.8],
                              "z": [1.5, 1.7]})
    seen = {"cameraRoom": "flat", "items": [{"kind": "object", "id": "shelf", "label": "wall shelf", "room": "flat",
                       "box": {"area": 0.05}}]}
    placed, _ = wm.place_people(record, [AT_DOOR[1]])
    assert wm.scale_lines(record, placed, seen)[-1] == \
        "The wall shelf sits about 1.5 to 1.7 m above the floor: it reaches about Jun's chin."  # 1.7 / 1.9 = 0.89


def test_the_camera_is_near_a_zone_only_when_close_to_it():
    assert wm._near_words(FLAT, {"x": 2.4, "y": 1.4}, "flat") == "near the entryway"
    assert wm._near_words(FLAT, {"x": 1.4, "y": 0.4}, "flat") is None


def test_things_seen_through_a_doorway_get_no_scale_line():
    plan = _plan(cameraZone="zone_hallway", camera={"size": "WS", "angle": "eye", "toward": "C_MINA"})
    seen_rooms = {it.get("room") for it in plan["view"]["items"] if it["kind"] == "object"}
    assert seen_rooms == {"flat"} and plan["camera"]["room"] == "hall"
    assert not [line for line in plan["scale"] if line.startswith(("The single bed", "The desk"))]
    assert any(line.startswith("The front door is about") for line in plan["scale"])


# --- a door no record ID names: matched by the two zones it joins (Guardians ep.1, 2026-12-16) ----------------------
# Every Direction plan names its doors anew; a door the record does not know was read as closed, so the solver filmed a
# shut door where staging has it open. The doorway is found from the two zones the staging opening joins, never guessed.

NEW_DOOR = {"door_x9": {"between": ["zone_entry", "zone_hallway"], "labels": ["entryway", "corridor"]}}


def _record(**change):
    record = copy.deepcopy(FLAT)
    record.update(change)
    return record


def _plan_in(record, doors, door_zones, **extra):
    return wm.shot_plan(record, {"shotId": "SH", "camera": {"size": "MS", "angle": "eye", "toward": "C_MINA"},
                                 "inFrame": TWO, "people": AT_DOOR, "doors": doors, "doorZones": door_zones, **extra})


@pytest.mark.parametrize("position, state", [("open", "open"), ("ajar", "ajar"), ("closed", "closed")])
def test_a_renamed_door_takes_its_staged_state_from_the_zones_it_joins(position, state):
    plan = _plan(doors={"door_x9": position}, doorZones=NEW_DOOR)
    assert plan["doors"] == {"door_front": state}
    # the whole plan is the one the record's own ID gives
    assert plan == _plan(doors={"door_front": position}, doorZones={})


def test_the_zones_order_does_not_matter():
    zones = {"door_x9": {"between": ["zone_hallway", "zone_entry"], "labels": [None, None]}}
    assert _plan(doors={"door_x9": "open"}, doorZones=zones)["doors"] == {"door_front": "open"}


def test_renamed_zones_resolve_by_their_label_words():
    zones = {"door_x9": {"between": ["z_1", "z_2"], "labels": ["tiled entryway", "long corridor"]}}
    assert _plan(doors={"door_x9": "open"}, doorZones=zones)["doors"] == {"door_front": "open"}


@pytest.mark.parametrize("zones", [
    {"between": ["zone_bed", "zone_entry"], "labels": [None, None]},  # both in one room
    {"between": ["zone_entry", "zone_roof"], "labels": ["entryway", "the roof"]},  # a zone the record does not map
    {"between": ["zone_roof", "zone_hallway"], "labels": [None, None]},
    {"between": ["zone_entry"], "labels": ["entryway"]},
    {"between": ["zone_entry", "zone_hallway", "zone_bed"], "labels": []},
    {"between": None, "labels": None},
    {},
])
def test_a_door_whose_zones_do_not_settle_it_is_never_guessed(zones):
    plan = _plan(doors={"door_x9": "open"}, doorZones={"door_x9": zones})
    assert plan["doors"] == {"door_front": "closed"}


def test_a_door_with_no_zones_stays_unmatched():
    assert _plan(doors={"door_x9": "open"})["doors"] == {"door_front": "closed"}


def test_two_doorways_between_the_same_rooms_are_ambiguous():
    second = {**copy.deepcopy(FLAT["openings"][0]), "openingId": "door_back", "span": [[3.0, 3.0], [3.0, 3.8]],
              "hinge": [3.0, 3.8], "stagingIds": []}
    record = _record(openings=[*copy.deepcopy(FLAT["openings"]), second])
    plan = _plan_in(record, {"door_x9": "open"}, NEW_DOOR)
    assert plan["doors"] == {"door_front": "closed", "door_back": "closed"}


def test_two_staging_doors_that_lead_to_one_doorway_are_ambiguous():
    zones = {"door_x8": NEW_DOOR["door_x9"], "door_x9": NEW_DOOR["door_x9"]}
    assert _plan(doors={"door_x8": "open", "door_x9": "ajar"}, doorZones=zones)["doors"] == {"door_front": "closed"}
    # one of them without a position still makes the other ambiguous
    assert _plan(doors={"door_x9": "open"}, doorZones=zones)["doors"] == {"door_front": "closed"}


def test_an_id_match_wins_over_a_zone_match():
    record = _record()
    record["openings"][0]["stagingIds"] = ["door_known"]
    zones = {"door_known": NEW_DOOR["door_x9"], "door_x9": NEW_DOOR["door_x9"]}
    plan = _plan_in(record, {"door_known": "closed", "door_x9": "open"}, zones)
    assert plan["doors"] == {"door_front": "closed"}
    # also when the named door has no position of its own
    assert _plan_in(record, {"door_x9": "open"}, zones)["doors"] == {"door_front": "closed"}


def test_a_doorway_with_no_approved_far_side_is_matched_by_id_only():
    gap = {**copy.deepcopy(FLAT["openings"][0]), "openingId": "door_balcony", "rooms": ["flat", "hall"],
           "span": [[0.0, 1.0], [0.0, 1.9]], "hinge": [0.0, 1.9], "stagingIds": ["door_known"], "room": "flat"}
    record = _record(openings=[], missing=[gap])
    assert "door_balcony" not in _plan_in(record, {"door_x9": "open"}, NEW_DOOR)["doors"]
    assert _plan_in(record, {"door_known": "open"}, {})["doors"] == {"door_balcony": "open"}


def test_an_archway_has_no_leaf_to_close():
    record = _record()
    record["openings"][0].update(kind="archway", hinge=None, swingInto=None)
    assert _plan_in(record, {"door_x9": "closed"}, NEW_DOOR)["doors"] == {"door_front": "open"}


def test_the_camera_looks_toward_a_renamed_door():
    camera = {"size": "CU", "angle": "low", "toward": "door_x9"}
    plan = _plan(camera=camera, in_frame=[], doors={"door_x9": "ajar"}, doorZones=NEW_DOOR)
    same = _plan(camera={**camera, "toward": "door_front"}, in_frame=[], doors={"door_front": "ajar"})
    assert plan["ok"] and plan["camera"] == same["camera"] and plan["lookingAt"] == same["lookingAt"] == "the front door"
    # unsettled zones: no subject is made up
    assert wm.shot_plan(_record(), {"shotId": "SH", "camera": camera, "inFrame": [], "people": [],
                                    "doors": {"door_x9": "ajar"}, "doorZones": {}})["ok"] is False


def test_the_shots_inputs_name_the_zones_each_door_joins(registered):
    from tests.test_cd105_handoff_off_baseline import _direction

    inputs = wm.shot_inputs(_direction(), "S02_SH01")
    assert inputs["doorZones"]["door_front"]["between"] == ["zone_entry", "zone_hallway"]
    assert all(isinstance(w, str) and w for w in inputs["doorZones"]["door_front"]["labels"])


@pytest.mark.parametrize("said, is_doorway", [
    ("The wide window between the flat and the corridor", False), ("복도 쪽 창문", False),
    ("A glass door beside the window", True), ("현관문", True), (None, True), ("창문이 있는 문", True),
    ("A window beside the door", False), ("Window in the doorway wall.", False), ("문 옆 창문", False), ("미닫이 창", False),
])
def test_a_window_between_two_zones_is_not_their_doorway(registered, said, is_doorway):
    """Matched by its zones, an open window opened the front door."""
    from app.core import rc3_scene_graph as sg
    from tests.test_cd105_handoff_off_baseline import _direction

    doc = _direction()
    for opening in sg._scene(sg._current_graph_with(doc, "S02_SH01"))["geography"]["openings"]:
        opening["description"] = said
    assert ("door_front" in wm.shot_inputs(doc, "S02_SH01")["doorZones"]) is is_doorway


# --- someone framed through an ajar door (Guardians ep.1 S03_SH11) ----------------------------------------------------

THROUGH = {"camera": {"size": "MCU", "angle": "eye", "toward": "C_MINA"}, "cameraZone": "zone_hallway",
           "in_frame": [{"entity_id": "C_MINA", "screen": "center", "depth": "mid"}]}


def test_someone_framed_through_an_ajar_door_stands_where_its_gap_shows_them():
    """The zone's point lies behind the leaf of a door that is only ajar: no camera in the corridor sees it."""
    plan = _plan(doors={"door_front": "ajar"}, **THROUGH)
    assert plan["camera"]["room"] == "hall" and plan["findings"] == [{"code": wm.NO_PICTURE, "rooms": ["hall"]}]
    mina = plan["placed"]["C_MINA"]
    assert mina["x"] == 2.55 and 1.45 - 0.5 - 1e-9 <= mina["y"] < 1.45  # along the wall, away from the hinge (y 1.9)
    assert "C_MINA" in {it["id"] for it in plan["view"]["items"]}
    assert plan["placed"]["C_JUN"] == _plan()["placed"]["C_JUN"]  # nobody else moves


@pytest.mark.parametrize("change", [
    {"doors": {"door_front": "open"}},  # an open door hides nobody
    {"cameraZone": "zone_entry"},  # the camera is on their side
    {"cameraZone": None},  # staging names no side: the solver stands where it sees them
])
def test_nobody_moves_when_the_camera_can_see_them(change):
    plan = _plan(**{**THROUGH, "doors": {"door_front": "ajar"}, **change})
    assert plan["placed"]["C_MINA"]["y"] == 1.45


def test_a_closed_door_still_blocks_whoever_is_behind_it():
    plan = _plan(doors={"door_front": "closed"}, **THROUGH)
    assert plan["placed"]["C_MINA"]["y"] == 1.45
    assert {f["code"] for f in plan["findings"]} & {wm.BLOCKED, wm.CAMERA_ROOM}


def test_one_whom_no_step_along_the_wall_shows_stays_where_the_zone_puts_them():
    record = copy.deepcopy(FLAT)
    record["zones"][1]["at"] = [2.55, 3.2]  # far up the wall, behind more than the leaf
    placed, _ = wm.place_people(record, [AT_DOOR[0]])
    assert wm._into_the_gap(record, placed, THROUGH["in_frame"], {"door_front": "ajar"}, "hall", (3.9, 1.45)) is None


# --- golden: every output of the module pinned on invented data ---------------------------------------------------
# tests/fixtures/rc3_world_model_golden.json holds, for the neutral fixture's ten shots read through ``shot_inputs``
# (stamped, as the worker reads them) and for hand-made cases, the whole plan (camera, view, references, findings,
# scale, questions), the WORLD block, the guide's SHA-256 and the storyboard report. Each value was read before it was
# recorded (the SC002-SC003 replay and the guide sheet were checked by eye on the real data first). Re-record only for a
# deliberate change: RC3_WORLD_GOLDEN_WRITE=1 pytest tests/test_rc3_world_model.py -k golden.

import json  # noqa: E402
import os  # noqa: E402
from pathlib import Path  # noqa: E402

GOLDEN = Path(__file__).parent / "fixtures" / "rc3_world_model_golden.json"
WRITE = os.environ.get("RC3_WORLD_GOLDEN_WRITE") == "1"
CASES = {
    "two_inside_ms": {},
    "two_hall_ms": {"cameraZone": "zone_hallway"},
    "two_entry_cu_jun": {"cameraZone": "zone_entry", "camera": {"size": "CU", "angle": "eye", "toward": "C_JUN"}},
    "door_low_cu": {"camera": {"size": "CU", "angle": "low", "toward": "door_front"}},
    "closed_door_high": {"doors": {"door_front": "closed"}, "camera": {"size": "MLS", "angle": "high",
                                                                        "toward": "C_MINA"}},
    "ajar_door_hall": {"doors": {"door_front": "ajar"}, "cameraZone": "zone_hallway"},
    "lying_ecu": {"people": [{"entityId": "C_MINA", "name": "Mina", "zone": "zone_bed", "posture": "lying"}],
                  "in_frame": [{"entity_id": "C_MINA", "screen": "center", "depth": "mid"}],
                  "camera": {"size": "ECU", "angle": "overhead", "toward": "C_MINA"}},
    "sitting_ws": {"people": [{"entityId": "C_MINA", "name": "Mina", "zone": "zone_bed", "posture": "sitting"},
                              {"entityId": "C_JUN", "name": "Jun", "zone": "zone_bed", "posture": "standing"}],
                   "in_frame": [{"entity_id": "C_MINA", "screen": "left", "depth": "fore"},
                                {"entity_id": "C_JUN", "screen": "right", "depth": "back"}],
                   "camera": {"size": "WS", "angle": "eye", "toward": "C_JUN"}, "props": ["prop_phone"]},
}


def _round(value):
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, dict):
        return {k: _round(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_round(v) for v in value]
    return value


def _guide_signature(png: bytes) -> dict:
    from PIL import Image

    image = Image.open(io.BytesIO(png)).convert("RGB")
    counts: dict = {}
    boxes: dict = {}
    w, h = image.size
    names = {v: k for k, v in wg.COLOURS.items()}
    for y in range(h):
        for x in range(w):
            c = image.getpixel((x, y))
            counts[c] = counts.get(c, 0) + 1
            name = names.get(c)
            if name:
                b = boxes.setdefault(name, [x, y, x, y])
                boxes[name] = [min(b[0], x), min(b[1], y), max(b[2], x), max(b[3], y)]
    shares = {f"{r},{g},{b}": round(n / (w * h), 3) for (r, g, b), n in counts.items() if n / (w * h) >= 0.01}
    return {"size": [w, h], "figures": boxes, "shares": shares}


def _close_guide(got: dict, want: dict) -> bool:
    if got["size"] != want["size"] or set(got["figures"]) != set(want["figures"]):
        return False
    if any(abs(a - b) > 3 for k in want["figures"] for a, b in zip(got["figures"][k], want["figures"][k])):
        return False
    keys = set(got["shares"]) | set(want["shares"])
    return all(abs(got["shares"].get(k, 0) - want["shares"].get(k, 0)) <= 0.02 for k in keys)


def _snap(record, plan):
    if not plan.get("ok"):
        return _round(plan)
    return _round({**plan, "block": wm.world_block(record, plan),
                   # what the guide shows, not its bytes (PNG, numpy and PIL builds differ between Python 3.11 and
                   # 3.12): each figure's box and each colour's share, compared with a small tolerance
                   "guide": _guide_signature(wg.render(record, plan, (192, 108)))})


def _golden_outputs():
    from tests.test_cd105_handoff_off_baseline import _direction

    out = {}
    plans = []
    for name, case in CASES.items():
        case = dict(case)
        plan = _plan(camera=case.pop("camera", None), in_frame=case.pop("in_frame", None),
                     people=case.pop("people", None), doors=case.pop("doors", None), **case)
        out[f"case {name}"] = _snap(FLAT, plan)
    doc = _direction()
    previous = None
    for shot in [s["shot_id"] for s in doc["direction"]["shots"]]:
        inputs = wm.shot_inputs(doc, shot)
        out[f"inputs {shot}"] = _round(inputs)
        plan = wm.shot_plan(copy.deepcopy(FLAT), inputs, 16 / 9, previous)
        out[f"fixture {shot}"] = _snap(FLAT, plan)
        out[f"previous {shot}"] = wm.previous_label(plan, previous)
        plans.append(plan)
        previous = plan if plan.get("ok") else None
    out["report"] = _round(wm.storyboard_report(FLAT, plans))
    return out


def test_golden_every_output_is_as_recorded(registered):
    got = json.loads(json.dumps(_golden_outputs(), sort_keys=True, default=str))
    if WRITE:
        GOLDEN.write_text(json.dumps(got, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
        return
    want = json.loads(GOLDEN.read_text())
    assert set(got) == set(want)
    for key in sorted(want):
        g, w = dict(got[key]) if isinstance(got[key], dict) else got[key], want[key]
        if isinstance(w, dict) and "guide" in w:
            assert _close_guide(g.pop("guide"), w["guide"]), (key, "guide")
            w = {k: v for k, v in w.items() if k != "guide"}
        assert g == w, key


# --- the small functions, pinned directly ------------------------------------------------------------------------


@pytest.mark.parametrize("yaw, word", [(0, "north"), (45, "north-east"), (90, "east"), (135, "south-east"),
                                       (180, "south"), (225, "south-west"), (270, "west"), (315, "north-west"),
                                       (22, "north"), (23, "north-east"), (359, "north")])
def test_compass(yaw, word):
    assert wm._compass(yaw) == word


@pytest.mark.parametrize("position, state", [("open", "open"), ("OPEN", "open"), ("ajar", "ajar"), ("closed", "closed"),
                                             (None, "closed"), ("held", "closed")])
def test_door_state(position, state):
    assert wm.door_state(position) == state


def test_screen_words_and_sides():
    assert [wm._screen_word(u) for u in (0.39, 0.4, 0.5, 0.6, 0.61)] == ["left", "center", "center", "center", "right"]
    a, b = {"x": 0.0, "y": 0.0}, {"x": 0.0, "y": 1.0}
    assert (wm._side((-1, 0.5), a, b), wm._side((1, 0.5), a, b), wm._side((0, 2), a, b)) == (1, -1, 0)


def test_geometry_helpers():
    square = [[0, 0], [2, 0], [2, 2], [0, 2]]
    assert wm.point_in_polygon((1, 1), square) and not wm.point_in_polygon((3, 1), square)
    assert wm._dist_to_edges((1, 1), square) == 1.0 and wm._dist_to_edges((0.5, 1), square) == 0.5
    assert wm._point_segment((1, 1), (0, 0), (2, 0)) == 1.0 and wm._point_segment((3, 0), (0, 0), (2, 0)) == 1.0
    assert wm._point_segment((1, 1), (0, 0), (0, 0)) == math.sqrt(2)
    assert wm._cross_point((0, -1), (0, 1), (-1, 0), (1, 0)) == (0.0, 0.0)
    assert wm._cross_point((0, -1), (0, 1), (1, 0), (2, 0)) is None
    assert wm._cross_point((0, 0), (1, 0), (0, 1), (1, 1)) is None  # parallel
    assert wm._close((1.0, 2.0), (1.0, 2.0)) and not wm._close((1.0, 2.0), (1.0, 2.1))
    assert math.isclose(wm._vfov(90, 1.0), 90) and math.isclose(wm._hfov_for(wm._vfov(60, 16 / 9), 16 / 9), 60)
    assert wm._in_gap((3.0, 1.5), FLAT["openings"][0]) and wm._in_gap((3.2, 1.5), FLAT["openings"][0])
    assert not wm._in_gap((3.3, 1.5), FLAT["openings"][0]) and not wm._in_gap((3.0, 2.0), FLAT["openings"][0])


def test_projection():
    pose = {"x": 0.0, "y": 0.0, "z": 1.0, "yaw": 0.0, "hfov": 90.0, "pitch": 0.0}
    u, v, depth = wm.project(pose, (0.0, 2.0, 1.0), 1.0)
    assert (u, v, depth) == (0.5, 0.5, 2.0)
    u, v, _ = wm.project(pose, (2.0, 2.0, 3.0), 1.0)
    assert math.isclose(u, 1.0) and math.isclose(v, 0.0, abs_tol=1e-9)
    assert wm.project(pose, (0.0, -1.0, 1.0), 1.0) is None and wm.project(pose, (0.0, 0.04, 1.0), 1.0) is None
    up = wm.project({**pose, "pitch": 10.0}, (0.0, 2.0, 1.0), 1.0)
    assert up[1] > 0.5  # a camera tilted up sees the point lower
    box = wm.screen_box(pose, [(-0.5, 2.0, 0.5), (0.5, 2.0, 1.5)], 1.0)
    assert box == {"u0": 0.375, "u1": 0.625, "v0": 0.375, "v1": 0.625, "area": 0.0625, "depth": 2.0, "uc": 0.5}
    assert wm.screen_box(pose, [(5.0, 2.0, 1.0)], 1.0) is None and wm.screen_box(pose, [(0, -2.0, 1.0)], 1.0) is None


def test_record_lookups():
    assert wm.room_of(FLAT, (1, 1)) == "flat" and wm.room_of(FLAT, (4, 1)) == "hall" and wm.room_of(FLAT, (9, 9)) is None
    assert wm.cast_height(FLAT, "C_JUN") == 1.9 and wm.cast_height(FLAT, "C_X") is None
    assert wm.cast_name(FLAT, "C_JUN") == "Jun" and wm.cast_name(FLAT, "C_X", "Xu") == "Xu"
    assert wm.cast_name(FLAT, "C_X") == "C_X"
    assert wm._opening_for(FLAT, "door_front")["openingId"] == "door_front" and wm._opening_for(FLAT, "x") is None
    assert wm.resolve_zone(FLAT, "zone_entry")["zoneId"] == "zone_entry"
    assert wm.resolve_zone(FLAT, None, "the corridor, outside.")["zoneId"] == "zone_hallway"
    assert wm.resolve_zone(FLAT, "zone_x", "the roof") is None
    assert wm._record_id(FLAT) == {"placeKey": "BG:L1", "version": 3, "status": "approved"}
    subject = wm._opening_subject(FLAT, "door_front")
    assert (subject["x"], subject["y"], subject["top"], subject["opening"]) == (3.0, 1.45, 2.05, True)
    assert wm._opening_subject(FLAT, "") is None and wm._opening_subject(FLAT, "nope") is None


def test_door_leaf_angles():
    door = FLAT["openings"][0]
    assert wm.door_leaf(door, FLAT, "closed") == ((3.0, 1.9), (3.0, 1.0))
    hinge, tip = wm.door_leaf(door, FLAT, "open")
    assert hinge == (3.0, 1.9) and math.isclose(math.hypot(tip[0] - 3.0, tip[1] - 1.9), 0.9)
    assert tip[0] < 3.0 - 0.85  # 80 degrees into the flat
    assert wm.door_leaf({**door, "kind": "arch"}, FLAT, "open") is None
    assert wm.door_leaf({**door, "hinge": None}, FLAT, "open") is None
    assert wm.DOOR_ANGLE == {"open": 80.0, "ajar": 30.0, "closed": 0.0}


def test_the_record_problems_are_each_named():
    record = copy.deepcopy(FLAT)
    record["rooms"].append({"roomId": "bad", "polygon": [[0, 0], [1, 0]], "height": 0})
    record["openings"].append({"openingId": "o2", "rooms": ["flat", "hall"], "span": [[0, 0]]})
    record["objects"].append({"objectId": "o3", "room": "nowhere", "box": [0, 0, 1, 1]})
    record["zones"].append({"zoneId": "z2", "room": "nowhere", "at": [0, 0]})
    assert wm.validate(record) == ["room bad: polygon needs three points", "room bad: height", "opening o2: span",
                                   "object o3: room or box", "zone z2: outside its room"]
    assert wm.validate({**FLAT, "rooms": []})[0] == "no rooms"
    assert wm.validate(None) == [f"not a {wm.SCHEMA} record"] and wm.SCHEMA == "rc4.world.v1"


def test_the_storyboard_report_names_versions_wrong_pictures_and_failed_shots():
    a = _plan()
    b = copy.deepcopy(a)
    b["record"]["version"] = 4
    c = copy.deepcopy(a)
    c["camera"]["room"] = "hall"
    c["references"]["whole"] = {"pictureId": "master"}
    report = wm.storyboard_report(FLAT, [a, b, c, {"ok": False, "shotId": "X", "reason": "R"}])
    assert report["findings"] == [{"code": "WORLD_RECORD_VERSIONS", "versions": ["3", "4"]},
                                  {"code": "WORLD_WRONG_ROOM_PICTURE", "shotId": "SH"}]
    assert report["perShot"][-1] == {"shotId": "X", "ok": False, "reason": "R"}
    assert report["perShot"][0] == {"shotId": "SH", "ok": True, "room": a["camera"]["room"],
                                    "findings": [f["code"] for f in a["findings"]]}


def test_guide_label_and_previous_label_threshold():
    assert wm.guide_label({"Mina": "orange"}) == (
        "layout guide for this exact camera: grey blocks are the walls, doors and furniture in their true places, "
        "orange figure = Mina, each at true height; copy only positions, sizes and perspective from it, never its flat "
        "look or colours")
    a = _plan(cameraZone="zone_entry")
    turned = copy.deepcopy(a)
    turned["camera"]["yaw"] = (a["camera"]["yaw"] + 100) % 360
    assert wm.previous_label(turned, a) is None
    turned["camera"]["yaw"] = (a["camera"]["yaw"] + 101) % 360
    assert wm.previous_label(turned, a) is not None
    assert wm.previous_label(None, a) is None and wm.previous_label(a, {"ok": False}) is None


def test_chain_edges():
    assert wm.chain_next(DIRECTION, "C1") is None and wm.chain_next(DIRECTION, "nope") is None
    assert wm.chain_next(None, "A1") is None and wm.chain_previous(DIRECTION, "A1") is None
    assert wm.chain_starts(DIRECTION, ["B1", "B2"]) == ["B1"]  # its scene before is not in this storyboard


def _with_hall_pictures():
    record = copy.deepcopy(FLAT)
    record["pictures"] += [
        {"pictureId": "hall_out", "room": "hall", "imageRef": "https://cdn/hall-out.png", "imageKey": "hall-out.png",
         "pose": {"x": 2.6, "y": 1.45, "z": 1.5, "yaw": 90, "hfov": 70, "pitch": 0}, "size": [16, 9], "crops": {}},
        {"pictureId": "hall_in", "room": "hall", "imageRef": "https://cdn/hall-in.png", "imageKey": "hall-in.png",
         "pose": {"x": 4.5, "y": 1.45, "z": 1.5, "yaw": 270, "hfov": 70, "pitch": 0}, "size": [16, 9],
         "crops": {"door_front": [4, 0, 12, 9]}}]
    return record


def test_a_room_seen_through_the_doorway_gets_its_picture_taken_looking_the_same_way():
    record = _with_hall_pictures()
    doors = {"door_front": "open"}
    looking_out = {"x": 2.0, "y": 1.45, "z": 1.5, "yaw": 90.0, "hfov": 50.0, "pitch": 0.0}
    refs = wm.choose_references(record, looking_out, wm.view(record, looking_out, {}, doors, 16 / 9), 16 / 9)
    assert refs["beyond"] == {"pictureId": "hall_out", "room": "hall", "yawDiff": 0.0} and refs["missing"] == []
    sideways = {**looking_out, "yaw": 25.0}
    seen = wm.view(record, sideways, {}, doors, 16 / 9)
    assert wm.choose_references(record, sideways, seen, 16 / 9)["beyond"] is None or "hall" not in seen["rooms"]
    closed = wm.choose_references(record, looking_out, wm.view(record, looking_out, {}, {"door_front": "closed"},
                                                               16 / 9), 16 / 9)
    assert closed["beyond"] is None  # a closed door shows nothing beyond it


def test_from_the_corridor_the_door_crop_is_its_corridor_face():
    record = _with_hall_pictures()
    record["pictures"][2]["pose"]["yaw"] = 200  # not the whole picture: crops
    pose = {"x": 4.5, "y": 1.45, "z": 1.5, "yaw": 270.0, "hfov": 50.0, "pitch": 0.0}
    refs = wm.choose_references(record, pose, wm.view(record, pose, {}, {"door_front": "open"}, 16 / 9), 16 / 9)
    assert refs["whole"] is None and refs["crops"][0] == {"pictureId": "hall_in", "id": "door_front",
                                                          "label": "front door", "box": [4, 0, 12, 9]}


@pytest.mark.asyncio
async def test_a_picture_with_its_own_url_is_sent_for_the_room_beyond_the_door(monkeypatch, registered):
    state, _asked, _calls = await _draw(monkeypatch, "S03_SH02", record=_with_hall_pictures())
    beyond = [r for r in state.runs.frame["references"] if r.get("world") == "beyond"]
    world = state.runs.frame["worldModel"]
    if "hall" in world["rooms"] and world["camera"]["room"] == "flat":
        assert beyond and beyond[0]["imageRef"] == "https://cdn/hall-out.png"
        assert beyond[0]["name"].startswith("the building corridor beyond the open doorway")
        assert "https://cdn/hall-out.png" in state.downloads


def test_a_look_only_picture_is_sent_for_its_room_looking_its_way_and_never_as_a_whole_picture():
    record = _with_hall_pictures()
    record["pictures"].append({"pictureId": "hall_walls", "room": "hall", "imageRef": "https://cdn/hall-walls.png",
                               "lookOnly": True, "pose": {"x": 4.5, "y": 1.45, "z": 1.5, "yaw": 250, "hfov": 40}})
    record["pictures"] = [p for p in record["pictures"] if p["pictureId"] != "hall_in"]
    pose = {"x": 4.5, "y": 1.45, "z": 1.5, "yaw": 270.0, "hfov": 50.0, "pitch": 0.0}
    refs = wm.choose_references(record, pose, wm.view(record, pose, {}, {"door_front": "open"}, 16 / 9), 16 / 9)
    assert refs["look"] == {"pictureId": "hall_walls", "yawDiff": 20.0} and refs["whole"] is None
    back = {**pose, "yaw": 90.0}
    seen = wm.view(record, back, {}, {"door_front": "open"}, 16 / 9)
    assert wm.choose_references(record, back, seen, 16 / 9)["look"] is None
    inside = {"x": 2.0, "y": 1.45, "z": 1.5, "yaw": 90.0, "hfov": 50.0, "pitch": 0.0}
    out = wm.choose_references(record, inside, wm.view(record, inside, {}, {"door_front": "open"}, 16 / 9), 16 / 9)
    assert out["beyond"]["pictureId"] == "hall_out" and out["look"] is None
