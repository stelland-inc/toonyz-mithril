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


@pytest.mark.parametrize("swap", [False, True])
def test_the_next_room_s_side_of_a_shared_wall_is_not_drawn_over_this_room_s(swap):
    """Guardians ep.1: the corridor's side of the front wall stood round the studio's door as a lighter panel."""
    rec = record()
    if swap:
        rec["rooms"].reverse()
    shown = posed.plan(rec, FLAT, {"x": 0.5, "y": 3.0, "yaw": 90.0})
    image = Image.open(io.BytesIO(posed.guide(rec, shown))).convert("RGB")
    alone = copy.deepcopy(rec)
    alone["rooms"] = [r for r in rec["rooms"] if r["roomId"] == FLAT]
    only = Image.open(io.BytesIO(posed.guide(alone, shown | {"stage": alone}))).convert("RGB")
    assert ImageChops.difference(image, only).getbbox() is None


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


# --- every number and word of the module, pinned (mutation testing, 2026-12-17) -----------------------------------------


def test_the_whole_request_word_for_word():
    """The words are what is paid for: an unlabelled opening and thing, a look, a size, a note and the finishes."""
    rec = record()
    bed, window, _shelf = rec["objects"]
    bed.update(size={"w": 1.9, "d": 1.5, "h": 0.5}, look="oak frame")
    window["look"] = "white blind"
    rec["objects"].append({**copy.deepcopy(window), "objectId": "room_flat.obj_x", "label": None, "box": [0.1, 0.1, 0.3, 0.3]})
    rec["openings"].append({**copy.deepcopy(rec["openings"][0]), "openingId": "gap", "kind": "opening", "label": None,
                            "span": [[4.0, 2.0], [4.0, 3.0]]})
    text = posed.prompt(rec, posed.plan(rec, FLAT, {"x": 3.0, "y": 0.6, "yaw": 340.0}), style="Clean art.",
                        finishes="floor: oak.", description="near the bed.")
    assert text.split("\n") == [
        "Clean art.",
        "Finish image 1: the draft of one background picture, the empty flat.",
        "IMAGE 1 IS THE DRAFT TO FINISH: flat grey blocks, already in the right camera. Paint over it and keep its "
        "composition: every line of image 1 (where walls meet, the edge of the ceiling, the sides of each door and piece "
        "of furniture) stays at the same place in the frame and at the same size, cut off by the frame where image 1 cuts "
        "it off. Replace its greys and outlines with finished surfaces.",
        "IMAGE 2 IS THE LOOK ONLY: the same place from a DIFFERENT camera. Take from it the materials, the colours, the "
        "light and the drawing style, and how the things named below are made. Do not take its camera, its composition, "
        "or anything it shows that is not named below.",
        "Camera: about 1.5 m above the floor, looking north.",
        "In this picture, left to right: bed (1.90 × 1.50 m footprint, 0.50 m high; oak frame); window (white blind).",
        "- bed: in the bottom left of the frame",
        "- window: in the centre of the frame",
        "- a corner of the room (two walls meet, floor to ceiling) at the far right",
        "- a corner of the room (two walls meet, floor to ceiling) at the left",
        "NOT in this picture, because the camera looks away from them: front door, door, object.",
        "Finishes: floor: oak.",
        "Note: near the bed. Where this note and image 1 differ, image 1 is right.",
        "Every wall that image 1 shows bare stays bare: add no door, window, archway or furniture that is not named above.",
        "Nobody is in the picture: no people, no characters, no animals, no text or lettering.",
    ]
    bare = posed.prompt(record(), posed.plan(record(), HALL, {"x": 7.0, "y": 1.0, "yaw": 0.0, "hfov": 40.0}))
    assert bare.startswith("Finish image 1: the draft of one background picture, the empty hallway.\n")
    assert "Finishes:" not in bare and "Note:" not in bare
    assert "furniture that is not named above; this picture has none.\n" in bare


def test_a_place_with_everything_in_view_has_no_not_in_this_picture_line():
    rec = _room([[0, 0], [4, 0], [4, 4], [0, 4]])
    text = posed.prompt(rec, posed.plan(rec, "R", {"x": 2.0, "y": 0.2, "yaw": 0.0}))
    assert "NOT in this picture" not in text


def test_a_small_thing_the_draft_shows_is_named_and_never_denied():
    """The corridor's ceiling lamp: drawn in image 1, while the words said it was not in the picture."""
    pose = {"x": 2.0, "y": 0.5, "yaw": 0.0}
    for size, named in ((0.2, True), (0.03, False)):
        rec = _room([[0, 0], [4, 0], [4, 5], [0, 5]])
        rec["objects"] = [{"objectId": "lamp", "label": "ceiling lamp", "room": "R", "look": "",
                           "box": [2.0, 4.0, 2.0 + size, 4.0 + size], "z": [2.4 - size / 4, 2.4]}]
        shown = posed.plan(rec, "R", pose)
        assert wm.view(rec, shown["camera"], {}, {}, posed.ASPECT)["items"] == []  # too small for the gate's own view
        inside, outside = posed._things(rec, shown)
        assert (inside, outside) == (["ceiling lamp"] if named else [], [])


def test_an_archway_is_open_and_called_a_doorway():
    rec = record()
    rec["openings"][0]["kind"] = "opening"
    shown = posed.plan(rec, FLAT, {"x": 1.0, "y": 1.0, "yaw": 90.0})
    assert shown["doors"] == {"door_front": "open"}
    text = posed.prompt(rec, shown)
    assert "left to right: front door (a doorway, open)" in text and "(a door, " not in text
    ajar = posed.plan(record(), FLAT, {"x": 1.0, "y": 1.0, "yaw": 90.0}, {"door_front": "ajar"})
    assert "front door (a door, ajar)" in posed.prompt(record(), ajar)


def test_a_door_s_own_leaf_is_named_once_with_its_door():
    rec = record()
    rec["objects"].append({"objectId": "leaf", "label": "door leaf", "room": FLAT, "box": [3.9, 0.55, 4.0, 1.45],
                           "z": [0, 2.1], "look": "", "doorOf": "door_front"})
    for yaw in (90.0, 270.0):
        inside, outside = posed._things(rec, posed.plan(rec, FLAT, {"x": 2.5, "y": 1.0, "yaw": yaw}))
        assert "door leaf" not in " ".join([*inside, *outside])
        assert sum("front door" in w for w in [*inside, *outside]) == 1


@pytest.mark.parametrize("pose, words", [
    ({**WEST, "z": 5}, "The camera's z must be between 0.3 and 2.2"),
    ({"x": 1.0, "yaw": 1.0}, "Give the camera's x and y (metres) and the way it looks (degrees)"),
    ({**WEST, "x": 4.5}, "That camera does not stand inside the flat"),
])
def test_a_refused_camera_says_why(pose, words):
    with pytest.raises(posed.PoseError) as refused:
        posed.checked_pose(record(), FLAT, pose)
    assert str(refused.value) == words
    with pytest.raises(posed.PoseError) as unknown:
        posed.checked_pose(record(), "room_gone", WEST)
    assert unknown.value.code == "outside_room" and str(unknown.value).endswith("inside the place")


@pytest.mark.parametrize("at, far, wall", [
    ((1.0, 2.0, 0.0), 3.0, 2), ((1.0, 2.0, 90.0), 3.0, 1), ((1.0, 2.0, 180.0), 2.0, 0), ((1.0, 2.0, 270.0), 1.0, 3),
    ((1.0, 1.0, 45.0), 3 * 2 ** 0.5, 1), ((3.5, 1.0, 200.0), 1.064178, 0), ((0.5, 4.0, 330.0), 1.0, 3),
])
def test_how_far_the_wall_ahead_is(at, far, wall):
    for dx, dy in ((0, 0), (10, 20), (-7, -3)):  # wherever the layout puts its zero point
        room = [[0 + dx, 0 + dy], [4 + dx, 0 + dy], [4 + dx, 5 + dy], [0 + dx, 5 + dy]]
        found = posed._reach(room, {"x": at[0] + dx, "y": at[1] + dy}, at[2])
        assert (round(found[0], 5), found[1]) == (round(far, 5), wall)
    assert posed._reach([[0, 0], [1, 0], [1, 1], [0, 1]], {"x": 5.0, "y": 0.5}, 90.0) is None  # it looks away from all


@pytest.mark.parametrize("dx, dy", [(0, 0), (10, 20), (-9, -6)])
@pytest.mark.parametrize("pose, moved, wall", [
    ((2.0, 1.0, 180.0), (2.0, 3.2), [[0, 0], [4, 0], [4, 3.85], [0, 3.85]]),
    ((2.0, 0.5, 0.0), (2.0, -1.7), [[0, -2.35], [4, -2.35], [4, 1.5], [0, 1.5]]),
])
def test_the_step_back_is_the_same_wherever_the_zero_point_is(dx, dy, pose, moved, wall):
    rec = _room([[0 + dx, 0 + dy], [4 + dx, 0 + dy], [4 + dx, 1.5 + dy], [0 + dx, 1.5 + dy]])
    at = {"x": pose[0] + dx, "y": pose[1] + dy, "yaw": pose[2]}
    stage, camera, step = posed._stepped_back(rec, "R", at)
    assert step == pytest.approx(2.2) and (camera["x"], camera["y"]) == pytest.approx((moved[0] + dx, moved[1] + dy))
    assert stage["rooms"][0]["polygon"] == [pytest.approx([x + dx, y + dy]) for x, y in wall]


def test_the_camera_steps_back_only_when_the_wall_ahead_is_nearer_than_two_metres():
    rec = _room([[0, 0], [4, 0], [4, 2.5], [0, 2.5]])
    assert posed._stepped_back(rec, "R", {"x": 2.0, "y": 2.0, "yaw": 180.0}) == (rec, {"x": 2.0, "y": 2.0, "yaw": 180.0}, 0.0)
    assert posed._stepped_back(rec, "R", {"x": 2.0, "y": 1.99, "yaw": 180.0})[2] == pytest.approx(1.21)
    shown = posed.plan(rec, "R", {"x": 2.0, "y": 1.98765, "yaw": 180.0})
    assert shown["pose"]["back"] == 1.212  # kept to the millimetre


@pytest.mark.parametrize("span, stays", [
    ([[1.0, 1.5], [1.8, 1.5]], False), ([[0.0, 1.5], [4.0, 1.5]], False), ([[1.0, 0.0], [1.8, 0.0]], True),
    ([[0.0, 0.6], [0.0, 1.4]], True), ([[4.0, 0.7], [4.0, 1.5]], True),
])
@pytest.mark.parametrize("dx, dy", [(0, 0), (10, 20)])
def test_only_a_doorway_in_the_wall_taken_away_goes_with_it(span, stays, dx, dy):
    rec = _room([[dx, dy], [4 + dx, dy], [4 + dx, 1.5 + dy], [dx, 1.5 + dy]])
    rec["rooms"].append({"roomId": "far", "label": "far", "height": 2.4, "polygon": [[90, 90], [91, 90], [91, 91], [90, 91]]})
    gap = {"openingId": "gap", "kind": "opening", "label": "gap", "rooms": ["R", None], "height": 2.1,
           "span": [[x + dx, y + dy] for x, y in span], "stagingIds": []}
    elsewhere = {**gap, "openingId": "else", "rooms": ["far", None], "span": [[1.0 + dx, 1.5 + dy], [1.8 + dx, 1.5 + dy]]}
    rec["openings"] = [gap, elsewhere]
    stage = posed._stepped_back(rec, "R", {"x": 2.0 + dx, "y": 1.0 + dy, "z": 1.5, "yaw": 180.0, "hfov": 75.0})[0]
    assert stage is not rec and [o["openingId"] for o in stage["openings"]] == (["gap"] if stays else []) + ["else"]
    assert stage["rooms"][1] == rec["rooms"][1]  # another room keeps its walls


@pytest.mark.parametrize("box, room, door_of, kept", [
    ((3.5, 0.2, 3.8, 0.5), "R", None, True), ((3.7, 1.1, 3.95, 1.4), "R", None, False),
    ((3.7, 1.1, 3.95, 1.4), "R", "gap", True), ((3.7, 1.1, 3.95, 1.4), "far", None, True),
    ((3.7, 0.5, 3.95, 1.4), "R", None, True),  # more of it ahead of the camera than behind
])
@pytest.mark.parametrize("dx, dy", [(0, 0), (10, 20)])
def test_only_what_stood_behind_the_camera_in_its_own_room_is_left_out(box, room, door_of, kept, dx, dy, monkeypatch):
    rec = _room([[dx, dy], [4 + dx, dy], [4 + dx, 1.5 + dy], [dx, 1.5 + dy]])
    rec["objects"] = [{"objectId": "o", "label": "o", "room": room, "z": [0, 0.3], "look": "",
                       "box": [box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy], **({"doorOf": door_of} if door_of else {})}]
    monkeypatch.setattr(wm, "view", lambda *_a: {"items": []})  # nothing comes into the frame
    stage = posed._stepped_back(rec, "R", {"x": 1.0 + dx, "y": 1.0 + dy, "yaw": 180.0})[0]
    assert stage is not rec and bool(stage["objects"]) is kept


@pytest.mark.parametrize("a, b, shared", [
    ((0, 0, 2, 2), (1, 1, 3, 3), True), ((0, 0, 2, 2), (2, 0, 3, 2), False), ((0, 0, 2, 2), (0, 2, 2, 3), False),
    ((0, 0, 2, 2), (1.99, 0, 3, 2), False), ((0, 0, 2, 2), (1.9, 1.9, 3, 3), True), ((5, 5, 6, 6), (5, 5.5, 6, 7), True),
    ((5, 5, 6, 6), (7, 5, 8, 6), False), ((5, 5, 6, 6), (5, 7, 6, 8), False),
])
def test_two_rooms_overlap_only_when_they_share_more_than_an_edge(a, b, shared):
    def square(x0, y0, x1, y1):
        return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]

    assert posed._overlap(square(*a), square(*b)) is shared and posed._overlap(square(*b), square(*a)) is shared


def _lines(*boxes, size=(640, 360), ground=200, ink=40):
    from PIL import ImageDraw

    image = Image.new("L", size, ground)
    draw = ImageDraw.Draw(image)
    for box in boxes:
        draw.rectangle(box, fill=ink)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def test_a_line_is_found_up_to_five_pixels_away_and_only_in_its_own_direction():
    for of, moved in (((200, 0, 639, 359), lambda d: (200 + d, 0, 639, 359)),
                      ((0, 150, 639, 359), lambda d: (0, 150 + d, 639, 359))):
        guide = _lines(of)
        for d in (-5, -3, 0, 3, 5):
            assert posed.follows(guide, _lines(moved(d))) == 1.0, d
        for d in (-9, 9):
            assert posed.follows(guide, _lines(moved(d))) == 0.0, d
    upright, level = _lines((200, 0, 639, 359)), _lines((0, 150, 639, 359))
    assert posed.follows(upright, level) < 0.1 and posed.follows(level, upright) < 0.1
    both = _lines((200, 0, 639, 359), (0, 150, 639, 359))
    assert posed.follows(both, upright) == 0.42  # 141 of its 332 pixels of line, to a hundredth


def test_the_edge_of_the_frame_and_the_faintest_lines_are_not_read():
    nothing = _lines()
    for box in ((0, 0, 4, 359), (635, 0, 639, 359), (0, 0, 639, 4), (0, 355, 639, 359)):
        assert posed.follows(_lines(box), nothing) == 1.0  # the guide has no line that counts
    for box in ((0, 0, 14, 359), (625, 0, 639, 359), (0, 0, 639, 14), (0, 345, 639, 359)):
        assert posed.follows(_lines(box), nothing) == 0.0
    half = (320, 0, 639, 359)
    assert posed.follows(_lines(half, ground=200, ink=188), nothing) == 1.0  # a step of 12 is no line
    assert posed.follows(_lines(half, ground=200, ink=187), nothing) == 0.0
    assert posed.follows(_lines(half), _lines(half, ground=200, ink=188)) == 0.0  # nor in the picture
    assert posed.follows(_lines(half), _lines(half, ground=200, ink=187)) == 1.0


def test_the_cameras_tried_stand_off_the_walls_a_step_apart_and_look_every_way():
    tried = posed._candidates({"polygon": [[1, 2], [1.2, 2], [1.2, 3.0], [1, 3.0]]})
    assert [c["yaw"] for c in tried[:24]] == [float(y) for y in range(0, 360, 15)]
    assert list(dict.fromkeys((c["x"], c["y"]) for c in tried)) == [(1.1, 2.15), (1.1, 2.383), (1.1, 2.617), (1.1, 2.85)]
    assert tried[0] == {"x": 1.1, "y": 2.15, "z": 1.5, "yaw": 0.0, "hfov": 75.0, "pitch": 0.0} and len(tried) == 96
    assert sorted({c["x"] for c in posed._candidates({"polygon": [[0, 0], [0.8, 0], [0.8, 0.2], [0, 0.2]]})}) == [0.15, 0.4, 0.65]


@pytest.mark.parametrize("at, stands", [
    ((1.0, 2.0, 0.0), 5.0), ((0.35, 2.0, 0.0), 3.8), ((3.65, 2.0, 0.0), 3.8), ((1.0, 4.5, 90.0), 4.0),
    ((1.0, 0.5, 90.0), 4.0), ((3.5, 1.0, 200.0), 2.3),
])
def test_how_well_a_camera_stands(at, stands):
    for dx, dy in ((0, 0), (10, 20)):
        room = {"polygon": [[dx, dy], [4 + dx, dy], [4 + dx, 5 + dy], [dx, 5 + dy]]}
        found = posed._room_around(room, {"x": at[0] + dx, "y": at[1] + dy, "yaw": at[2]})
        assert found == pytest.approx(stands, abs=0.21)


def test_the_proposed_cameras_exactly():
    """The search itself: which camera wins, for shots that look alike, apart, and with none possible."""
    open_door = {"door_front": "open"}
    needs = [_need("S1", FLAT, 6.5, 1.0, 270, open_door), _need("S2", FLAT, 6.0, 1.2, 255, open_door),
             _need("S3", FLAT, 3.5, 1.5, 280), _need("S4", HALL, 5.0, 1.0, 90), _need("S5", FLAT, 0.5, 1.0, 90)]
    before = copy.deepcopy(needs)
    assert posed.propose(record(), needs) == [
        {"room": FLAT, "pose": {"x": 3.85, "y": 1.139, "z": 1.5, "yaw": 270.0, "hfov": 75.0, "pitch": 0.0},
         "shots": ["S1", "S2", "S3"]},
        {"room": FLAT, "pose": {"x": 0.15, "y": 1.139, "z": 1.5, "yaw": 90.0, "hfov": 75.0, "pitch": 0.0}, "shots": ["S5"]},
        {"room": HALL, "pose": {"x": 4.15, "y": 0.879, "z": 1.5, "yaw": 90.0, "hfov": 75.0, "pitch": 0.0}, "shots": ["S4"]},
    ] and needs == before


@pytest.mark.parametrize("deep", [0.02, 0.03, 0.05, 0.07, 0.1, 0.2])
@pytest.mark.parametrize("wall", ["N", "S", "E", "W"])
def test_a_thin_thing_on_the_other_side_of_a_wall_is_not_in_the_picture(wall, deep):
    """The number plate beside a flat's front door hangs in the corridor. It was drawn inside the room (2026-12-19)."""
    from app.core import rc3_place_plan as pp
    from tests.test_rc3_place_plan import HALL, HOME, door, plan_of, reply, thing, world

    given = reply()
    other = {"N": "S", "S": "N", "E": "W", "W": "E"}[wall]
    given["openings"] = [door("front", HOME, HALL, wall, 0.5)]
    given["rooms"][1]["size"] = {"w": 4.0, "d": 4.0, "h": 2.4}
    given["rooms"][1]["things"] = [thing("plate", other, along, 0.3, deep, 0.2, 1.5, category="fixture") for along in (0.25,)]
    rec, _ = world(plan_of(given))
    assert wm.validate(rec) == []
    inside, outside = (posed.plan(rec, key, pp.poses(rec, key)["back"], film_set=True) for key in (HOME, HALL))
    assert "plate" not in [it["label"] for it in inside["view"]["items"]] and "plate" not in posed.prompt(rec, inside)
    assert "plate" in [it["label"] for it in outside["view"]["items"]]  # where it hangs it is seen
