"""A view drawn from an exact camera of the approved layout (mandate 2026-12-17, Guardians ep.1 fix B).

Two paid views came back with the main picture's camera and a door the place does not have. The layout guide is now
the first reference, the main picture only the look, and the words come from the approved record. Invented data (P6).
Offline and $0.
"""

from __future__ import annotations

import copy
import io
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from PIL import Image, ImageChops, ImageOps

from app.api.routes import rc3_world as route
from app.core import rc3_posed_view as posed
from app.core import rc3_world_guide, rc4_place_pack
from app.core import rc3_world_model as wm
from app.services import rc3_background_views as views
from app.services import rc4_fact_gate as gate_service
from app.workers import completion_guard
from tests import test_rc3_background_views as old

FLAT, HALL = "room_flat", "room_hall"
WEST = {"x": 3.7, "y": 1.2, "yaw": 270.0, "hfov": 75.0}
DOOR = {"openingId": "door_front", "objectId": None, "kind": "door", "label": "front door", "height": 2.1,
        "span": [[4.0, 0.55], [4.0, 1.45]], "hinge": [4.0, 1.45], "stagingIds": ["door_front"]}
MASTER = {"viewId": "v_master", "imageRef": "https://cdn/medium.webp", "role": "master", "size": None, "crops": {},
          "pose": {"x": 2.0, "y": 0.3, "z": 1.4, "yaw": 0.0, "hfov": 75.0}, "lookOnly": False, "peopleCheck": None,
          "faces": None, "baseImageRef": None}


def _entry(polygon, leads, into, objects, **over):
    return {"frameId": "frm_flat", "room": {"polygon": polygon, "height": 2.4, "floor": "oak boards", "ceiling": "white"},
            "openings": [{**DOOR, "leadsTo": leads, "swingInto": into}], "objects": objects, "designs": [], "zones": [],
            "bindings": [], "views": [], "items": [], **over}


def _thing(name, box, z=(0, 0.5)):
    return {"objectId": name, "box": list(box), "z": list(z), "designId": None, "rotation": None, "anchor": "floor"}


def rooms():
    """A flat (4 by 5 m) with a bed on its west wall and a window north; a hallway east of its front door."""
    flat = _entry([[0, 0], [4, 0], [4, 5], [0, 5]], HALL, "here",
                  [_thing("obj_bed", (0.1, 1.5, 2.0, 3.0)), _thing("obj_window", (1, 4.9, 2, 5), (1, 2))],
                  bindings=[{"assetId": "BG:L1"}], views=[MASTER])
    hall = _entry([[4, 0], [8, 0], [8, 2], [4, 2]], FLAT, FLAT, [_thing("obj_shelf", (7.5, 0.2, 7.9, 1.0))],
                  bindings=[{"assetId": "BG:L2"}])
    walls = {"N": {"finish": {"value": {"en": "white plaster"}}}, "W": {"finish": {"value": None}}}
    words = {"obj_bed": "bed", "obj_window": "window", "obj_shelf": "shoe shelf"}
    return {key: {"state": "approved", "pack": pack, "walls": walls, "name": {"value": {"en": name}},
                  "objectWords": {o["objectId"]: {"label": {"en": words[o["objectId"]]}} for o in pack["objects"]}}
            for key, pack, name in ((FLAT, flat, "flat"), (HALL, hall, "hallway"))}


def record():
    return gate_service.place_world(rooms(), ["BG:L1"])


# --- the words and the guide come from the approved record ------------------------------------------------------------


def test_the_words_name_what_this_camera_sees_and_what_it_does_not():
    text = posed.prompt(record(), posed.plan(record(), FLAT, WEST), style="Clean webtoon art.", finishes="floor: oak",
                        description="the bed side")
    assert text.startswith("Clean webtoon art.\nFinish image 1: the draft of one background picture, the empty flat.")
    assert "looking west" in text and "In this picture, left to right: bed" in text
    assert "NOT in this picture, because the camera looks away from them: front door, window." in text
    assert "Finishes: floor: oak." in text and "add no door, window, archway or furniture" in text
    assert "the bed side. Where this note and image 1 differ, image 1 is right." in text
    assert "front door exactly as in the reference" not in text and "no people" in text
    assert "shoe shelf" not in text  # the hallway's, behind a closed door


def test_a_bare_view_says_the_picture_has_no_door_at_all():
    bare = {"x": 7.0, "y": 1.0, "yaw": 0.0, "hfov": 40.0}
    text = posed.prompt(record(), posed.plan(record(), HALL, bare))
    assert "only plain walls, the floor and the ceiling" in text and text.count("this picture has none") == 1


def test_the_guide_is_the_keyframe_s_own_projection_of_the_empty_place():
    view_plan = posed.plan(record(), FLAT, WEST)
    png = posed.guide(record(), view_plan)
    assert png == posed.guide(record(), view_plan) == rc3_world_guide.render(record(), view_plan, (1280, 720))
    assert Image.open(io.BytesIO(png)).size == (1280, 720)
    assert png != posed.guide(record(), posed.plan(record(), FLAT, {**WEST, "yaw": 0.0}))


def test_a_door_is_closed_unless_asked_and_only_a_doorway_of_the_layout_can_be_opened():
    east = {"x": 2.0, "y": 1.0, "yaw": 90.0}
    assert "front door (a door, closed)" in posed.prompt(record(), posed.plan(record(), FLAT, east))
    opened = posed.plan(record(), FLAT, east, {"door_front": "open"})
    assert "front door (a door, open)" in posed.prompt(record(), opened) and opened["view"]["rooms"] == [FLAT, HALL]
    for doors in ({"door_back": "open"}, {"door_front": "broken"}, ["door_front"]):
        with pytest.raises(posed.PoseError) as refused:
            posed.plan(record(), FLAT, east, doors)
        assert refused.value.code == "bad_door"


@pytest.mark.parametrize("pose, code", [
    ({**WEST, "x": 4.5}, "outside_room"), ({**WEST, "y": -1.0}, "outside_room"), ({**WEST, "hfov": 5.0}, "bad_pose"),
    ({**WEST, "pitch": 80.0}, "bad_pose"), ({**WEST, "z": 0.0}, "bad_pose"), ({"x": 1.0, "y": 1.0}, "bad_pose"),
    ({**WEST, "yaw": float("nan")}, "bad_pose"), ({**WEST, "x": True}, "bad_pose"), (None, "bad_pose"),
])
def test_a_camera_the_layout_cannot_give_is_refused(pose, code):
    with pytest.raises(posed.PoseError) as refused:
        posed.plan(record(), FLAT, pose)
    assert refused.value.code == code


# --- a camera too near the wall it looks at ---------------------------------------------------------------------------


def _narrow(**over):
    """The hallway, 1.2 m deep, with the shelf on its south wall: a picture across it shows a bare surface."""
    rec = record()
    for room in rec["rooms"]:
        if room["roomId"] == HALL:
            room["polygon"] = [[4.0, 0.0], [8.0, 0.0], [8.0, 1.2], [4.0, 1.2]]
    return {**rec, **over}


ACROSS = {"x": 7.6, "y": 1.0, "yaw": 180.0}


def test_a_camera_too_near_its_wall_is_drawn_from_straight_back_with_the_wall_behind_it_moved():
    rec = _narrow()
    before = copy.deepcopy(rec)
    shown = posed.plan(rec, HALL, ACROSS)
    assert (shown["pose"]["x"], shown["pose"]["y"]) == (7.6, 1.0)  # the camera asked for is the one recorded
    assert shown["camera"]["x"] == pytest.approx(7.6) and shown["camera"]["y"] == pytest.approx(posed._FULL)
    hall = next(r for r in shown["stage"]["rooms"] if r["roomId"] == HALL)["polygon"]
    assert hall[:2] == [[4.0, 0.0], [8.0, 0.0]]  # the wall looked at stays where the record has it
    assert hall[2][1] == hall[3][1] == pytest.approx(posed._FULL - 1.0 + 1.2 + posed._INSET)
    near = {it["label"] for it in wm.view(rec, shown["pose"], {}, shown["doors"], posed.ASPECT)["items"]}
    far = {it["label"]: it["box"] for it in shown["view"]["items"]}
    assert "shoe shelf" not in near and far["shoe shelf"]["area"] > 0.01  # now it can be seen
    assert rec == before  # the approved record is never changed
    # the guide and the words both read the stepped-back layout
    assert posed.guide(rec, shown) == rc3_world_guide.render(shown["stage"], shown, posed.GUIDE_SIZE)


def test_what_stood_behind_the_asked_camera_is_left_out():
    rec = _narrow()
    rec["objects"].append({"objectId": "obj_behind", "label": "umbrella stand", "room": HALL, "box": [7.0, 1.1, 7.3, 1.2],
                           "z": [0.0, 0.8]})
    shown = posed.plan(rec, HALL, ACROSS)
    assert "umbrella stand" not in {it["label"] for it in shown["view"]["items"]}
    assert "umbrella stand" in posed._things(rec, shown)[1]  # named as not in the picture


def _doored(y0, y1, **over):
    """The narrow hallway with the front door in its west wall at ``y0``..``y1``, beside the asked camera."""
    rec = _narrow(**over)
    for o in rec["openings"]:
        o["span"], o["hinge"] = [[4.0, y0], [4.0, y1]], [4.0, y0]
    return rec


def test_a_side_wall_s_door_behind_the_asked_camera_is_still_drawn():
    """It is in the wider picture: left out, the paid view showed a bare wall where the approved door is."""
    rec = _doored(0.55, 1.15)
    shown = posed.plan(rec, HALL, {"x": 5.2, "y": 0.5, "yaw": 180.0})
    assert shown["pose"]["back"] > 2 and "door_front" in {it["id"] for it in shown["view"]["items"]}
    text = posed.prompt(rec, shown)
    assert "front door (a door, closed)" in text.split("In this picture, left to right: ")[1].split("\n")[0]


def test_the_door_in_the_wall_taken_away_goes_with_it():
    rec = _narrow()
    rec["openings"][0].update(span=[[7.0, 1.2], [7.8, 1.2]], hinge=[7.0, 1.2])
    shown = posed.plan(rec, HALL, ACROSS)
    assert shown["pose"]["back"] and shown["stage"]["openings"] == [] and "front door" in posed._things(rec, shown)[1]


def test_the_camera_stays_where_something_behind_it_would_stand_in_the_picture():
    rec = _narrow()
    rec["objects"].append({"objectId": "obj_rack", "label": "coat rack", "room": HALL, "box": [7.3, 1.05, 7.9, 1.15],
                           "z": [0.0, 2.0]})
    shown = posed.plan(rec, HALL, {**ACROSS, "y": 1.0})
    assert shown["stage"] is rec and "back" not in shown["pose"]
    assert posed._slivers(rec, HALL, posed.checked_pose(rec, HALL, ACROSS)) == 1  # so the tool prefers another camera


def _room(polygon):
    return {"schema": wm.SCHEMA, "rooms": [{"roomId": "R", "label": "room", "height": 2.4, "polygon": polygon}],
            "openings": [], "objects": [], "zones": [], "pictures": [], "cast": []}


@pytest.mark.parametrize("polygon, pose, back", [
    ([[0, 0], [4, 0], [4, 1.5], [0, 1.5]], (2.0, 1.0, 180), True),
    ([[0, 0], [4, 0], [4, 1.5], [0, 1.5]], (2.0, 1.0, 195), True),
    ([[0, 0], [4, 0], [4, 1.5], [0, 1.5]], (2.25, 0.15, 75), False),  # nearly along the wall behind it
    ([[0, 0], [4, 0], [3, 1.5], [1, 1.5]], (2.0, 1.0, 180), False),  # walls that do not run straight back
    ([[0, 0], [5, 0], [5, 4], [3.7, 4], [3.7, 1.3], [1.3, 1.3], [1.3, 4], [0, 4]], (0.6, 2.0, 270), False),  # a U: its other arm
    ([[0, 0], [5, 0], [5, 4], [3.7, 4], [3.7, 1.3], [1.3, 1.3], [1.3, 4], [0, 4]], (2.5, 1.0, 180), False),  # into its gap
    ([[0, 0], [5, 0], [5, 4], [3.7, 4], [3.7, 1.3], [1.3, 1.3], [1.3, 4], [0, 4]], (2.5, 0.3, 0), True),
])
def test_the_camera_steps_back_only_where_everything_it_sees_stays_in_place(polygon, pose, back):
    rec = _room(polygon)
    at = posed.checked_pose(rec, "R", dict(zip(("x", "y", "yaw"), pose, strict=True)))
    stage, camera, step = posed._stepped_back(rec, "R", at)
    assert (stage is not rec, step > 0, camera != at) == (back, back, back)
    if back:  # each wall point the asked camera sees is a wall point of the stepped-back room
        for turn in range(-37, 38, 2):
            was, now = (posed._reach(r["rooms"][0]["polygon"], at, at["yaw"] + turn)[0] for r in (rec, stage))
            assert now == pytest.approx(was)


def test_a_stored_picture_is_read_from_the_camera_it_was_drawn_from():
    rec = _narrow()
    shown = posed.plan(rec, HALL, ACROSS)
    drawn = {it["id"] for it in shown["view"]["items"]}
    picture = {"pictureId": "p", "room": HALL, "pose": shown["pose"], "crops": {}, "lookOnly": False}
    assert drawn and wm.picture_view(rec, picture, posed.ASPECT) == drawn
    asked_only = {**picture, "pose": {k: v for k, v in shown["pose"].items() if k != "back"}}
    assert wm.picture_view(rec, asked_only, posed.ASPECT) != drawn
    # a layout that no longer allows it: read as the camera asked for, never an error
    assert posed.drawn_from(_room([[0, 0], [4, 0], [3, 1.5], [1, 1.5]]), "R", {"x": 2.0, "y": 1.0, "yaw": 180.0, "back": 2.0}
                            )[1] == {"x": 2.0, "y": 1.0, "yaw": 180.0}


@pytest.mark.parametrize("back, kept", [(2.2, True), (0, True), (-1, False), (11, False), ("2", False)])
def test_the_place_record_keeps_how_far_back_a_picture_was_drawn_from(back, kept):
    view = {**MASTER, "pose": {**MASTER["pose"], "back": back}}
    problems = rc4_place_pack._entry_errors("views", {**view, "origin": "design", "by": "owner:x", "at": "t"}, set())
    assert any("POSE" in p for p in problems) is (not kept)


def test_the_camera_never_steps_back_through_another_room_or_when_it_has_room_enough():
    rec = _narrow()
    rec["rooms"].append({"roomId": "room_next", "label": "next flat", "height": 2.4,
                         "polygon": [[4.0, 1.2], [8.0, 1.2], [8.0, 5.0], [4.0, 5.0]]})
    blocked = posed.plan(rec, HALL, ACROSS)
    assert blocked["stage"] is rec and blocked["camera"]["y"] == 1.0
    wide = posed.plan(record(), FLAT, WEST)  # 3.7 m to the wall
    assert wide["stage"] == record() and wide["camera"]["x"] == WEST["x"]


def test_a_camera_that_cuts_a_thing_to_a_sliver_is_counted():
    rec = record()
    edge = [p for p in range(0, 360, 5) if posed._slivers(rec, FLAT, posed.checked_pose(
        rec, FLAT, {"x": 3.0, "y": 3.5, "yaw": p, "hfov": 50.0}))]
    clear = posed.checked_pose(rec, FLAT, {"x": 3.8, "y": 2.2, "yaw": 270.0})
    assert edge and posed._slivers(rec, FLAT, clear) == 0


# --- does the picture have the asked camera ---------------------------------------------------------------------------


def _painted(png, shift=0):
    """The guide "painted": other colours, its lines ``shift`` pixels to the right."""
    with Image.open(io.BytesIO(png)) as image:
        moved = ImageChops.offset(image.convert("RGB"), shift, 0)
    out = io.BytesIO()
    ImageOps.colorize(moved.convert("L"), (60, 40, 20), (250, 240, 210)).save(out, "PNG")
    return out.getvalue()


def test_a_picture_with_the_guide_s_lines_matches_and_another_camera_s_does_not():
    rec = record()
    west = posed.guide(rec, posed.plan(rec, FLAT, WEST))
    other = posed.guide(rec, posed.plan(rec, FLAT, {"x": 2.0, "y": 0.3, "yaw": 0.0}))
    assert posed.follows(west, _painted(west)) > 0.95
    assert posed.follows(west, _painted(west, 4)) > 0.9  # a line a few pixels off is the same line
    assert posed.follows(west, _painted(other)) < posed.FOLLOWS
    flat = io.BytesIO()
    Image.new("RGB", (1280, 720), "white").save(flat, "PNG")
    assert posed.follows(west, flat.getvalue()) == 0.0
    assert posed.follows(flat.getvalue(), west) == 1.0  # a guide with no line says nothing


# --- which cameras the shots need --------------------------------------------------------------------------------------


def _need(shot_id, room, x, y, yaw, doors=None, hfov=50.0):
    rec = record()
    camera = {"x": x, "y": y, "z": 1.5, "yaw": float(yaw), "hfov": hfov, "pitch": 0.0,
              "room": wm.room_of(rec, (x, y))}
    return {"shotId": shot_id, "room": room, "camera": camera,
            "view": wm.view(rec, camera, {}, {"door_front": "closed", **(doors or {})}, posed.ASPECT)}


def test_one_picture_serves_every_shot_that_looks_about_the_same_way():
    open_door = {"door_front": "open"}
    needs = [_need("S1", FLAT, 6.5, 1.0, 270, open_door), _need("S2", FLAT, 6.0, 1.2, 255, open_door),
             _need("S3", FLAT, 3.5, 1.5, 280), _need("S4", HALL, 5.0, 1.0, 90)]
    found = posed.propose(record(), needs)
    assert [(f["room"], f["shots"]) for f in found] == [(FLAT, ["S1", "S2", "S3"]), (HALL, ["S4"])]
    for f in found:
        posed.checked_pose(record(), f["room"], f["pose"])  # each is a camera draw_view accepts
    # with those pictures approved, the gate's own rule finds one for every shot
    rec = record()
    rec["pictures"] += [{"pictureId": f"new{i}", "room": f["room"], "pose": f["pose"], "crops": {}, "lookOnly": False}
                        for i, f in enumerate(found)]
    for n in needs:
        refs = wm.choose_references(rec, n["camera"], n["view"], posed.ASPECT)
        plan = {"camera": n["camera"], "view": n["view"], "references": refs}
        assert n["room"] not in dict(gate_service.uncovered_rooms(rec, plan)), n["shotId"]


def test_shots_looking_opposite_ways_need_two_pictures_and_an_unknown_room_none():
    found = posed.propose(record(), [_need("S1", FLAT, 3.5, 1.5, 270), _need("S2", FLAT, 0.5, 1.0, 90),
                                     {**_need("S3", FLAT, 0.5, 1.0, 90), "room": "room_gone"}])
    assert sorted(s for f in found for s in f["shots"]) == ["S1", "S2"] and len(found) == 2
    assert posed.propose(record(), []) == []


def test_the_needs_are_read_with_the_gate_s_own_plan_and_request_fixes(monkeypatch):
    """The cameras proposed are for the cameras the storyboard's gate plans, under the same switches; a shot that cannot
    be placed is left to its own hold."""
    from app.core import rc3_handoff_carry, rc4_fact_gate
    from app.core import rc3_step5_request_fixes as fixes
    from app.services import rc3_world_model as world_service

    need, inside = _need("S1", HALL, 5.0, 1.0, 90), []
    seen = {"camera": need["camera"], "view": need["view"],
            "references": wm.choose_references(record(), need["camera"], need["view"], posed.ASPECT)}

    def plan_only(doc, shot_id, rec, handoff, aspect_ratio):
        inside.append((shot_id, rec["placeKey"], handoff, aspect_ratio))
        return {"ok": shot_id == "S1", "plan": seen, "trace": {"reason": "WORLD_UNPLACED"}}

    primed = []
    monkeypatch.setattr(fixes, "prime", lambda doc: primed.append(doc.get("id")))
    monkeypatch.setattr(world_service, "plan_only", plan_only)
    monkeypatch.setattr(rc3_handoff_carry, "facts_for_shot", lambda doc, shot_id, first_frame: {"first": first_frame})
    monkeypatch.setattr(rc4_fact_gate, "_place_ids", lambda doc, shot_id, frame: ["BG:L9" if shot_id == "S3" else "BG:L1"])
    doc = {"id": "d1", "direction": {"shots": [{"shot_id": "S1"}, {"shot_id": "S2"}, {"shot_id": "S3"}, {}, None]}}
    needs = gate_service.view_needs(doc, rooms(), keyframe_fixes=True, aspect_ratio="9:16")
    assert [(n["shotId"], n["room"], n["why"], n["aspect"]) for n in needs] == [("S1", HALL, "none", 9 / 16)]
    assert inside == [("S1", "BG:L1", {"first": True}, "9:16"), ("S2", "BG:L1", {"first": True}, "9:16")]
    assert primed == ["d1"]
    assert gate_service.view_needs({}, rooms(), keyframe_fixes=True) == []


# --- the paid step -----------------------------------------------------------------------------------------------------


@pytest.fixture
def world(monkeypatch):
    base = old.fake_world(monkeypatch)
    base.rooms = rooms()
    base.runs.backgrounds["bg1"]["matchedLocationId"] = "L1"

    async def approved(project_id, strict=False):
        return base.rooms

    monkeypatch.setattr(gate_service, "approved_places", approved)

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(completion_guard, "_sleep", no_wait)
    return base


USER = SimpleNamespace(uid="u1", name="PD Kim", email=None)
pytestmark = pytest.mark.usefixtures("rc3_world_access_allowed")


def ask(**over):
    body = {"action": "draw", "view_name": "west", "description": "the bed side", "pose": WEST, **over}
    return route.BackgroundViewRequest(project_id="p1", background_id="bg1", **body)


@pytest.mark.asyncio
async def test_a_view_with_a_camera_sends_the_layout_first_and_the_main_picture_as_the_look(world):
    drawn = await route.background_views(ask(), USER)
    (sent,) = world.provider.requests
    assert sent.reference_images[0] == posed.guide(record(), posed.plan(record(), FLAT, WEST))
    assert len(sent.reference_images) == 2 and sent.reference_labels == [posed.GUIDE_LABEL, posed.LOOK_LABEL]
    assert sent.reference_roles == ["background", "background"] and sent.allow_fallback is False
    assert sent.prompt.startswith("2D 한국 웹툰풍.") and "floor: oak boards; ceiling: white; north wall: white plaster" in \
        sent.prompt
    digest = rc4_place_pack.layout_digest(rooms()[FLAT]["pack"])
    assert drawn["pose"] == {**WEST, "z": 1.5, "pitch": 0.0, "roomKey": FLAT, "layoutDigest": digest}
    assert 0.0 <= drawn["layoutMatch"] < posed.FOLLOWS  # the fake picture is not this camera's: kept, and said so
    listed = await route.background_views(ask(action="list", pose=None), USER)
    assert listed["views"][0]["layoutMatch"] == drawn["layoutMatch"]
    assert listed["views"][0]["pose"] == drawn["pose"] and len(world.booked) == 1


@pytest.mark.asyncio
async def test_a_view_without_a_camera_is_drawn_as_before(world):
    drawn = await route.background_views(ask(pose=None), USER)
    (sent,) = world.provider.requests
    assert len(sent.reference_images) == 1 and sent.prompt == views.prompt_for(old.room(), "the bed side")
    assert "pose" not in drawn and "layoutMatch" not in drawn


@pytest.mark.asyncio
@pytest.mark.parametrize("change, code, status", [
    (lambda w: w.rooms.clear(), "no_layout", 409),
    (lambda w: w.rooms[HALL]["pack"]["bindings"].append({"assetId": "BG:L1"}), "no_layout", 409),  # two places: which?
    (lambda w: w.runs.backgrounds["bg1"].pop("matchedLocationId"), "no_layout", 409),
])
async def test_nothing_is_paid_when_the_place_has_no_one_approved_layout(world, change, code, status):
    change(world)
    with pytest.raises(HTTPException) as refused:
        await route.background_views(ask(), USER)
    assert refused.value.status_code == status and refused.value.detail["code"] == code
    assert world.provider.requests == [] and world.booked == [] and world.runs.writes == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("over", [{"pose": {**WEST, "x": 9.0}}, {"doors": {"door_back": "open"}}])
async def test_nothing_is_paid_for_a_camera_outside_the_layout(world, over):
    with pytest.raises(HTTPException) as refused:
        await route.background_views(ask(**over), USER)
    assert refused.value.status_code == 422 and world.provider.requests == [] and world.runs.writes == 0


@pytest.mark.asyncio
async def test_a_paid_picture_survives_a_short_storage_failure(world, monkeypatch):
    tries = []

    async def upload(data, key, content_type="image/png"):
        tries.append(key)
        if len(tries) < 3:
            raise ConnectionError("network down")
        return f"https://cdn/{key}"

    monkeypatch.setattr("app.services.s3.upload_image", upload)
    drawn = await route.background_views(ask(), USER)
    assert len(tries) == 3 and len(set(tries)) == 1 and drawn["imageRef"].endswith(tries[0])
    assert len(world.provider.requests) == 1 and len(world.booked) == 1  # stored again, never drawn again


@pytest.mark.asyncio
async def test_a_picture_that_cannot_be_stored_is_a_clear_refusal_and_never_redrawn(world, monkeypatch):
    async def upload(data, key, content_type="image/png"):
        raise ConnectionError("network down")

    monkeypatch.setattr("app.services.s3.upload_image", upload)
    with pytest.raises(HTTPException) as refused:
        await route.background_views(ask(), USER)
    assert refused.value.status_code == 502 and refused.value.detail["code"] == "store_error"
    assert "was drawn" in refused.value.detail["message"]
    assert len(world.provider.requests) == 1 and len(world.booked) == 1 and world.runs.writes == 0
