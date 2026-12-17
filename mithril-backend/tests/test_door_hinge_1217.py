"""Door hinge investigation (2026-12-17, Scene 3 Shot 6): one door, one hinge, from every camera.

Shot 6 was drawn twice with the front door's leaf on the wrong side. The provider's own payload (the run's request tap)
showed the geometry and the words were right ("hinged on its right edge as seen here, ... toward the camera"), the
place's picture was sent unchanged (not mirrored, not cut) and shows the hinges on the right, and the layout guide made
for this camera draws the open leaf on the right of the doorway. That guide was never sent: the keyframe counted the
three door designs that were the corridor's own picture as three more images, found no room left for the continuity
pictures and dropped the guide, although the request sent 6 of the model's 10 pictures. With the guide (11:58) the
hinge came out right; without it (14:16, 14:23) it came out left, twice.

The tests rebuild both halves with invented data:

- The hinge side is screen space, worked out from the camera, never a word stored on the door: a camera on either side
  of the same door, and a turned or moved camera, gets the side it really sees; WORLD's words, the hard check's
  expected answer and the guide's leaf always agree, and swapping the hinge end swaps all three.
- A design that is a picture the request already sends takes no place: it never pushes the layout guide out, never
  raises a false budget hold; a crop of that picture is a new image and still counts.

Invented data only (P6): a corridor, a flat behind its front door, Mina and Abe.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_world_model as wm
from app.core import rc4_render_contract as rc
from app.core import rc4_visual_facts as vf
from tests.test_rc3_keyframe_information import CORRIDOR, PICTURE
from tests.test_rc4_fact_gate import registered  # noqa: F401
from tests.test_rc4_slice4_render_contract_jobs import _draw

DOOR = CORRIDOR["openings"][0]  # on the wall x = 3; span (3, 0.4)-(3, 1.3); hinge (3, 1.3); opens into the corridor
HALL, FLAT = "room_hall", "room_flat"
# y grows to the north; a camera with yaw 270 looks west, 90 east (the record's compass)
IN_HALL = {"x": 6.6, "y": 0.85, "z": 1.6, "yaw": 270.0, "hfov": 60.0, "pitch": 0.0}
IN_FLAT = {"x": 0.6, "y": 0.85, "z": 1.6, "yaw": 90.0, "hfov": 60.0, "pitch": 0.0}


def _door(hinge_north=True):
    door = copy.deepcopy(DOOR)
    door["hinge"] = [3.0, 1.3] if hinge_north else [3.0, 0.4]
    record = copy.deepcopy(CORRIDOR)
    record["openings"] = [door]
    return record, door


def _words_side(record, door, cam, room):
    text = wm.door_words(record, door, wm.pose_of(cam), room)
    side = "left" if "hinged on its left edge" in text else "right" if "hinged on its right edge" in text else None
    swing = "toward" if "toward the camera" in text else "away" if "away from the camera" in text else None
    return side, swing


def _u(cam, point):
    hit = wm.project(wm.pose_of(cam), (float(point[0]), float(point[1]), 1.0), 16 / 9)
    assert hit is not None
    return hit[0]


@pytest.mark.parametrize("hinge_north, cam, room, side, swing", [
    (True, IN_HALL, HALL, "right", "toward"),   # Shot 6's case: corridor camera, the leaf swings at it
    (True, IN_FLAT, FLAT, "left", "away"),      # the same door from inside the flat: the hinge is on the other hand
    (False, IN_HALL, HALL, "left", "toward"),   # the hinge at the other end swaps both
    (False, IN_FLAT, FLAT, "right", "away"),
])
def test_one_door_s_hinge_is_on_the_side_each_camera_sees(hinge_north, cam, room, side, swing):
    record, door = _door(hinge_north)
    assert _words_side(record, door, cam, room) == (side, swing)  # WORLD's words
    assert vf.hinge_side(cam, door) == side  # the hard check's expected answer, from the same camera


@pytest.mark.parametrize("hinge_north", [True, False])
def test_the_guide_s_open_leaf_stands_on_the_side_the_words_name(hinge_north):
    """The layout guide draws ``door_leaf`` where WORLD says the hinge is, from both sides of the doorway."""
    record, door = _door(hinge_north)
    hinge, free = wm.door_leaf(door, record, "open")
    middle = (3.0, 0.85)
    for cam, room in ((IN_HALL, HALL), (IN_FLAT, FLAT)):
        side, _swing = _words_side(record, door, cam, room)
        on_right = _u(cam, hinge) > _u(cam, middle)
        assert on_right is (side == "right")
    # from the corridor the leaf swings toward the camera: all of it stays on the hinge's side of the doorway
    side, _ = _words_side(record, door, IN_HALL, HALL)
    assert all((_u(IN_HALL, p) > _u(IN_HALL, middle)) is (side == "right") for p in (hinge, free))


@pytest.mark.parametrize("x, y", [(6.8, 1.35), (6.8, 0.3), (5.0, 0.85), (4.2, 1.2), (4.2, 0.4)])
def test_a_moved_or_turned_camera_never_flips_the_hinge(x, y):
    """Shot 6's camera stood off the corridor's axis, turned 14 degrees (yaw 256): the side stays the seen side."""
    import math

    record, door = _door(True)
    aim = (math.degrees(math.atan2(3.0 - x, 0.85 - y)) % 360)  # compass bearing to the doorway's middle
    for turn in (-12.0, 0.0, 12.0):
        cam = {**IN_HALL, "x": x, "y": y, "yaw": (aim + turn) % 360}
        assert _words_side(record, door, cam, HALL) == ("right", "toward")
        assert vf.hinge_side(cam, door) == "right"
    for fx, fy in ((0.6, 0.85), (1.5, 2.5), (2.2, 0.3)):
        aim = math.degrees(math.atan2(3.0 - fx, 0.85 - fy)) % 360
        cam = {**IN_FLAT, "x": fx, "y": fy, "yaw": aim}
        assert _words_side(record, door, cam, FLAT) == ("left", "away") and vf.hinge_side(cam, door) == "left"


# --- the layout guide is never dropped for room a shared picture never took -----------------------------------------


def _ref(asset, image, world=None):
    return {"assetId": asset, "role": "sheet" if world == "design" else "background", "imageRef": image,
            "name": asset, **({"world": world} if world else {})}


def test_a_shared_design_picture_is_one_image_sent():
    place = _ref("WORLD:BG:HALL:room_hall.v_master", PICTURE, "picture")
    designs = [_ref(f"{rc.DESIGN_PREFIX}room_hall.obj_side", PICTURE, "design"),
               _ref(f"{rc.DESIGN_PREFIX}room_hall.obj_front", PICTURE, "design"),
               _ref(f"{rc.DESIGN_PREFIX}room_flat.obj_front", PICTURE, "design")]
    assert rc.pictures_sent([place, *designs], copy.deepcopy(CORRIDOR)) == 1  # what Shot 6 counted as 4
    assert rc.pictures_sent([place, _ref("ITEM:I", "https://cdn/i.png")], copy.deepcopy(CORRIDOR)) == 2


@pytest.mark.asyncio
async def test_a_design_that_is_a_picture_already_sent_takes_no_room():
    from app.services import rc4_render_contract as service

    async def download(url):
        return b"x"

    whole = {"objectId": "room_hall.obj_front", "label": "front door", "kind": "picture", "imageRef": PICTURE,
             "required": True, "area": 0.2}
    other = {**whole, "objectId": "room_hall.obj_side", "label": "neighbour's door", "imageRef": "https://cdn/side.png"}
    # no room left: the shared one is still sent (it costs nothing); a new picture holds
    shared = await service.design_references([whole], download, 0, "SH", have=[PICTURE])
    assert shared["findings"] == [] and [r["imageRef"] for r in shared["refs"]] == [PICTURE]
    held = await service.design_references([whole, other], download, 0, "SH", have=[PICTURE])
    assert [f["code"] for f in held["findings"]] == [rc.REFERENCE_BUDGET]
    assert (await service.design_references([whole], download, 0, "SH"))["findings"]  # unshared: counted, as before
    # an optional design that is already sent is kept even with the reserve taking every place
    optional = await service.design_references([{**whole, "required": False}], download, 1, "SH", reserve=1,
                                               have=[PICTURE])
    assert [r["imageRef"] for r in optional["refs"]] == [PICTURE]


@pytest.mark.asyncio
async def test_a_crop_of_a_picture_already_sent_is_a_new_image_and_still_counts():
    from app.services import rc4_render_contract as service

    crop = {"objectId": "room_hall.obj_front", "label": "front door", "kind": "crop", "imageRef": PICTURE,
            "box": [0, 0, 10, 10], "size": [20, 20], "required": True, "area": 0.2}

    async def download(url):
        return b"x"

    out = await service.design_references([crop], download, 0, "SH", have=[PICTURE])
    assert [f["code"] for f in out["findings"]] == [rc.REFERENCE_BUDGET]


@pytest.mark.asyncio
@pytest.mark.parametrize("room, kept", [(4, False), (5, True), (6, True)])  # 5: dropped before the fix
async def test_the_guide_is_kept_when_the_designs_are_the_place_s_own_picture(monkeypatch, registered, room,  # noqa: F811
                                                                            kept):
    """Shot 6 end to end, through the real keyframe job: the door designs are the corridor's own picture, so they take
    no place, and the guide is sent beside them (it was dropped for room the shared picture never took)."""
    from app.config import get_settings
    from app.workers.handlers import rc3_frame_generation as handler

    monkeypatch.setattr(get_settings(), "rc3_world_guide_enabled", True)
    real_plan, real_designs = wm.shot_plan, handler.rc4_render_contract.design_plan

    def wide(*a, **k):
        out = real_plan(*a, **k)
        if out.get("ok"):
            out["guide"] = True
        return out

    def shared(record, plan, rooms, refs):
        """Every design a whole picture: the place's own picture, as the corridor's doors were."""
        place = next(r["imageRef"] for r in refs if r.get("world") == "picture")
        return [{**e, "kind": "picture", "imageRef": place, "box": None, "size": None, "reason": None}
                for e in real_designs(record, plan, rooms, refs) if e.get("kind")]

    monkeypatch.setattr(wm, "shot_plan", wide)
    monkeypatch.setattr(handler.rc4_render_contract, "design_plan", shared)
    monkeypatch.setattr(handler.settings, "rc3_sequential_keyframes_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_neighbour_redraw_enabled", False)
    monkeypatch.setattr(handler.rc4_fact_gate, "fresh", lambda *a, **k: True)
    monkeypatch.setattr(handler, "_provider_max", lambda: room)
    state, _asked, result, _reads, _paid = await _draw(monkeypatch)
    assert result["status"] == "completed", state.queue.failures
    (request, _key), = state.provider.requests
    assert len(request.reference_images) <= room
    assert any(label.startswith("layout guide") for label in request.reference_labels) is kept
    assert (wm.WORLD_RULE in request.prompt) is kept
    # the stored plan says what was sent: a guide left out is named, never listed as sent
    stored = state.runs.frame.get("worldModel") or {}
    assert ("guideLeftOut" in stored) is not kept
    assert any(str(r.get("assetId")).endswith(":guide") for r in stored.get("references") or []) is kept
