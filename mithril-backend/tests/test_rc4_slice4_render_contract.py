"""Slice 4 (owner brief "Slice 4 — Structured Prompt Compiler", 2026-12-13): the render contract. Approved facts define
what exists; shot instructions define how it is photographed. Invented data only (P6): Hana's loft and its hallway.

Covered here:
- S4-1 screening:
  - the camera's room, a fixed thing not in view, which end of an object is nearer, wall finishes and hair colour;
  - each rule both ways, and valid creative text untouched.
- S4-2/S4-3 design references:
  - selection by visibility;
  - required versus optional, the reference budget;
  - stale, missing and duplicate crops;
  - a whole room picture's out-of-frame objects (A2).
- S4-4: the clip's contract against its keyframe (uncompiled, stale facts, stale instructions).
- S4-5: 05 recompiled without the contradicting sentence, and the structured start.
- The request text: FACTS before SHOT, every block in its section.

The worker, clip and route paths are in ``test_rc4_slice4_render_contract_jobs.py``.
"""

from __future__ import annotations

import copy
import io

import pytest

from app.core import rc3_world_model as wm
from app.core import rc4_fact_gate as g
from app.core import rc4_place_pack as pp
from app.core import rc4_render_contract as rc

LOFT, HALL = "room_loft", "room_hall"
BED_D = {"designId": "d_bed", "name": "single bed", "category": "furniture", "size": {"w": 1.2, "d": 2.0, "h": 0.5},
         "material": "pale wood", "colour": "pale", "look": "slatted frame", "front": "foot", "back": "headboard",
         "reference": {"kind": "crop", "viewId": "master", "objectId": "obj_bed"}}
DESK_D = {"designId": "d_desk", "name": "writing desk", "category": "furniture", "size": {"w": 1.0, "d": 0.5, "h": 0.75},
          "material": "oak", "colour": "honey", "look": None, "front": "drawers", "back": "back",
          "reference": {"kind": "picture", "imageRef": "https://cdn/desk-design.png"}}
WARDROBE_D = {"designId": "d_wardrobe", "name": "narrow wardrobe", "category": "furniture",
              "size": {"w": 0.6, "d": 0.6, "h": 2.1}, "material": "white laminate", "colour": "white", "look": None,
              "front": "doors", "back": "back", "reference": {"kind": "crop", "viewId": "master",
                                                               "objectId": "obj_wardrobe"}}
LAMP_D = {"designId": "d_lamp", "name": "paper lamp", "category": "decor", "size": {"w": 0.3, "d": 0.3, "h": 0.4},
          "material": "paper", "colour": "white", "look": None, "front": None, "back": None,
          "reference": {"kind": "picture", "imageRef": "https://cdn/lamp.png"}}
MASTER = {"viewId": "master", "imageRef": "https://cdn/loft.png", "baseImageRef": None, "role": "master", "faces": None,
          "pose": {"x": 2.0, "y": 0.3, "z": 1.4, "yaw": 0.0, "hfov": 80.0}, "size": [1280, 720],
          "crops": {"obj_bed": [0, 300, 400, 720], "obj_wardrobe": [1000, 100, 1280, 700],
                    "obj_desk": [600, 300, 800, 500]},
          "lookOnly": False, "peopleCheck": "pass", "basis": None}


def _door(swing):
    return {"openingId": "door_main", "objectId": None, "kind": "door", "label": "front door",
            "span": [[4.0, 1.0], [4.0, 2.0]], "height": 2.05, "hinge": [4.0, 2.0], "swingInto": swing,
            "leadsTo": None, "stagingIds": ["door_main"]}


def rooms() -> dict:
    """Approved place records as the gate reads them (K-4 with the place pack read): the loft and its hallway."""
    loft = {"frameId": "frm_loft", "room": {"polygon": [[0, 0], [4, 0], [4, 5], [0, 5]], "height": 2.5,
                                            "floor": "light oak boards", "ceiling": "white plaster"},
            "openings": [{**_door(HALL), "leadsTo": HALL}],
            "objects": [{"objectId": "obj_bed", "box": [0.2, 2.8, 1.4, 4.8], "z": [0.0, 0.5], "designId": "d_bed",
                         "rotation": 180.0, "anchor": "floor", "wall": None},
                        {"objectId": "obj_desk", "box": [2.5, 4.5, 3.5, 5.0], "z": [0.0, 0.75], "designId": "d_desk",
                         "rotation": 180.0, "anchor": "floor", "wall": None},
                        {"objectId": "obj_wardrobe", "box": [3.3, 0.1, 3.9, 0.7], "z": [0.0, 2.1],
                         "designId": "d_wardrobe", "rotation": 0.0, "anchor": "floor", "wall": None},
                        {"objectId": "obj_lamp", "box": [2.0, 4.6, 2.3, 4.9], "z": [0.75, 1.15], "designId": "d_lamp",
                         "rotation": None, "anchor": "floor", "wall": None}],
            "zones": [{"zoneId": "zone_bed", "label": "the bed", "point": [1.0, 3.0], "lying": [0.8, 3.8],
                       "leadsTo": None},
                      {"zoneId": "zone_entry", "label": "tiled entryway inside the door", "point": [3.4, 1.5],
                       "lying": None, "leadsTo": None}],
            "bindings": [{"assetId": "BG:LOFT"}], "views": [copy.deepcopy(MASTER)], "items": [],
            "designs": [copy.deepcopy(BED_D), copy.deepcopy(DESK_D), copy.deepcopy(WARDROBE_D), copy.deepcopy(LAMP_D)]}
    hall = {"frameId": "frm_loft", "room": {"polygon": [[4, 0], [6, 0], [6, 5], [4, 5]], "height": 2.5,
                                            "floor": "grey linoleum", "ceiling": "white"},
            "openings": [{**_door(pp.HERE), "leadsTo": LOFT}], "objects": [], "designs": [],
            "zones": [{"zoneId": "zone_hall", "label": "corridor outside the door", "point": [5.0, 1.5],
                       "lying": None, "leadsTo": None}],
            "bindings": [{"assetId": "BG:HALL"}], "views": [], "items": []}
    walls = {w: {"label": {"value": w}, "finish": {"value": "cream wallpaper"}, "objects": []} for w in "NESW"}
    return {LOFT: {"state": "approved", "roomKey": LOFT, "version": 1, "walls": walls, "objectWords": {}, "pack": loft,
                   "name": {"value": {"en": "loft room"}}},
            HALL: {"state": "approved", "roomKey": HALL, "version": 1, "walls": {}, "objectWords": {}, "pack": hall,
                   "name": {"value": {"en": "building hallway"}}}}


def record(r=None) -> dict:
    r = r or rooms()
    return pp.world({k: v["pack"] for k, v in r.items()}, place_key="BG:LOFT",
                    names={LOFT: "loft room", HALL: "building hallway"},
                    objects={LOFT: {"obj_bed": {"label": "single bed", "look": ""},
                                    "obj_desk": {"label": "writing desk", "look": ""},
                                    "obj_wardrobe": {"label": "narrow wardrobe", "look": ""},
                                    "obj_lamp": {"label": "paper lamp", "look": ""}}})


def plan_at(rec, x, y, yaw, hfov=70.0, door="closed"):
    pose = {"x": x, "y": y, "z": 1.4, "yaw": yaw, "hfov": hfov, "pitch": 0.0}
    seen = wm.view(rec, pose, {}, {"door_main": door}, 16 / 9)
    return {"ok": True, "camera": {**pose, "room": seen["cameraRoom"]}, "view": seen, "placed": {}, "doors": {},
            "references": wm.choose_references(rec, pose, seen, 16 / 9), "findings": [], "scale": []}


def ids(plan):
    return {it["id"] for it in plan["view"]["items"]}


# --- S4-1: screening ---------------------------------------------------------------------------------------------------


def test_a_camera_said_to_stand_in_another_room_is_removed_and_its_own_room_kept():
    rec = record()
    hall_cam = plan_at(rec, 5.5, 1.5, 270.0, door="open")  # in the hallway, looking west through the open door
    assert hall_cam["camera"]["room"] == HALL
    prose = ("Camera is in the tiled entryway inside, looking out through the front door. Hana waits by the bed. "
             "The camera stands in the corridor outside the door.")
    out = rc.screen(prose, record=rec, plan=hall_cam, rooms=rooms())
    assert [r["code"] for r in out["removed"]] == [rc.PROSE_CAMERA]
    assert out["removed"][0]["sentence"].startswith("Camera is in the tiled entryway")
    assert out["text"] == "Hana waits by the bed. The camera stands in the corridor outside the door."
    # the same sentence where the camera does stand inside is kept
    loft_cam = plan_at(rec, 3.2, 1.2, 0.0)
    assert rc.screen(prose, record=rec, plan=loft_cam, rooms=rooms())["removed"][0]["sentence"].startswith(
        "The camera stands in the corridor")


def test_a_fixed_thing_the_camera_does_not_see_is_removed_unless_said_to_be_off_screen():
    rec = record()
    plan = plan_at(rec, 2.0, 1.0, 0.0)  # looking north at the bed and desk; the wardrobe and door are behind
    assert "room_loft.obj_wardrobe" not in ids(plan) and "door_main" not in ids(plan)
    prose = ("Across the room, the narrow wardrobe stands in the background. Keep the front door closed in the "
             "background. The front door is off-screen behind the camera. Morning light falls on the bed.")
    out = rc.screen(prose, record=rec, plan=plan, rooms=rooms())
    assert [r["code"] for r in out["removed"]] == [rc.PROSE_NOT_IN_VIEW, rc.PROSE_NOT_IN_VIEW]
    assert out["text"] == "The front door is off-screen behind the camera. Morning light falls on the bed."
    # a thing in view is never removed for being named
    assert rc.screen("The single bed is visible in the foreground.", record=rec, plan=plan,
                     rooms=rooms())["removed"] == []


def test_which_end_is_nearer_comes_from_the_plan():
    rec = record()
    plan = plan_at(rec, 1.0, 1.0, 0.0)  # south of the bed, looking north: its foot (south end) is nearer
    bed = next(o for o in rec["objects"] if o["objectId"] == "room_loft.obj_bed")
    assert rc._nearer(rec, plan, bed, 16 / 9) == "foot"
    wrong = rc.screen("Her headboard is nearest the camera.", record=rec, plan=plan, rooms=rooms())
    assert [r["code"] for r in wrong["removed"]] == [rc.PROSE_ORIENTATION] and wrong["text"] == ""
    assert rc.screen("The foot of the bed is toward the camera.", record=rec, plan=plan, rooms=rooms())["removed"] == []
    assert rc.screen("The headboard is far from the camera.", record=rec, plan=plan, rooms=rooms())["removed"] == []
    assert rc.screen("The single bed points toward the camera.", record=rec, plan=plan, rooms=rooms())["removed"] == []
    behind = plan_at(rec, 0.8, 4.95, 180.0, hfov=90.0)  # at the head, looking south: the headboard is nearer
    assert rc._nearer(rec, behind, bed, 16 / 9) == "headboard"
    assert [r["code"] for r in rc.screen("The single bed points toward the camera.", record=rec, plan=behind,
                                         rooms=rooms())["removed"]] == [rc.PROSE_ORIENTATION]


def test_a_wall_finish_the_place_does_not_have_is_removed():
    rec = record()
    plan = plan_at(rec, 2.0, 1.0, 0.0)
    finishes = rc.finish_words(rec, rooms())
    assert "cream wallpaper" in finishes and "tiled" not in finishes  # the entryway zone's tiles are no wall's
    out = rc.screen("Grey tiled walls close in around her. Cream wallpaper glows.", record=rec, plan=plan,
                    rooms=rooms(), finishes=finishes)
    assert [r["code"] for r in out["removed"]] == [rc.PROSE_FINISH] and out["text"] == "Cream wallpaper glows."
    papered = rooms()
    papered[LOFT]["walls"]["N"]["finish"] = {"value": "white tiles"}
    assert rc.screen("Grey tiled walls close in.", record=rec, plan=plan, rooms=papered,
                     finishes=rc.finish_words(rec, papered))["removed"] == []


def test_a_named_person_s_other_hair_colour_is_removed():
    rec = record()
    plan = plan_at(rec, 2.0, 1.0, 0.0)
    look = "LOOK (keep exactly, as on each character's sheet):\nHana: female; hair dark brown, bob; eyes brown\n" \
           "Dae: male; hair silver-grey, short"
    assert rc.hair_words(look) == {"Hana": {"brown"}, "Dae": {"silver", "grey"}}
    out = rc.screen("Hana's jet-black hair falls over her face. Hana's brown hair is messy.", record=rec, plan=plan,
                    rooms=rooms(), look_block=look)
    assert [r["code"] for r in out["removed"]] == [rc.PROSE_LOOK] and out["text"] == "Hana's brown hair is messy."
    # two people named: whose hair is meant is not guessed
    assert rc.screen("Hana looks at Dae's black hair.", record=rec, plan=plan, rooms=rooms(),
                     look_block=look)["removed"] == []


def test_valid_creative_instructions_stay_exactly_as_written():
    rec = record()
    plan = plan_at(rec, 2.0, 1.0, 0.0)
    prose = ("Medium shot, slightly low angle. Hana sits up with a start, clutching the blanket.\n\nWarm golden "
             "morning light rakes across the room; dust floats in the beam. Slow push-in on her worried face.")
    out = rc.screen(prose, record=rec, plan=plan, rooms=rooms(), look_block="Hana: hair dark brown",
                    finishes=rc.finish_words(rec, rooms()))
    assert out == {"text": prose, "removed": []}
    assert rc.screen("", record=rec, plan=plan, rooms=rooms()) == {"text": "", "removed": []}


# --- S4-2 / S4-3: design references --------------------------------------------------------------------------------------


def test_each_object_in_view_resolves_to_its_approved_design_and_version():
    rec = record()
    plan = plan_at(rec, 2.0, 1.0, 0.0)
    entries = {e["objectId"]: e for e in rc.design_plan(rec, plan, rooms())}
    assert set(entries) == {i for i in ids(plan) if i.startswith(LOFT)}
    bed = entries["room_loft.obj_bed"]
    assert (bed["designId"], bed["kind"], bed["viewId"], bed["required"]) == ("d_bed", "crop", "master", True)
    assert bed["designDigest"] == pp.design_digest(BED_D) and bed["box"] == MASTER["crops"]["obj_bed"]
    desk = entries["room_loft.obj_desk"]
    assert (desk["kind"], desk["imageRef"]) == ("picture", "https://cdn/desk-design.png")
    if "room_loft.obj_lamp" in entries:  # decor: sent only when room is left
        assert entries["room_loft.obj_lamp"]["required"] is False


def test_a_changed_design_has_another_version_and_a_crop_of_a_stale_view_is_marked():
    rec = record()
    plan = plan_at(rec, 2.0, 1.0, 0.0)
    changed = rooms()
    changed[LOFT]["pack"]["designs"][0]["material"] = "black steel"
    before = {e["objectId"]: e["designDigest"] for e in rc.design_plan(rec, plan, rooms())}
    after = {e["objectId"]: e["designDigest"] for e in rc.design_plan(rec, plan, changed)}
    assert before["room_loft.obj_bed"] != after["room_loft.obj_bed"]
    assert before["room_loft.obj_desk"] == after["room_loft.obj_desk"]
    stale = rooms()
    stale[LOFT]["pack"]["views"][0]["basis"] = {"layout": "an-earlier-layout", "designs": {}}
    bed = next(e for e in rc.design_plan(rec, plan, stale) if e["objectId"] == "room_loft.obj_bed")
    assert bed["reason"] == "stale" and "imageRef" not in bed
    gone = rooms()
    gone[LOFT]["pack"]["views"][0]["crops"].pop("obj_bed")
    assert next(e for e in rc.design_plan(rec, plan, gone) if e["objectId"] == "room_loft.obj_bed")["reason"] == \
        "missing"


def test_a_crop_the_world_references_already_send_is_not_sent_twice():
    rec = record()
    plan = plan_at(rec, 2.0, 1.0, 0.0)
    sent = [{"assetId": "WORLD:BG:LOFT:room_loft.obj_bed", "world": "crop",
             "imageRef": "world://BG:LOFT/room_loft.master/room_loft.obj_bed.png"}]
    bed = next(e for e in rc.design_plan(rec, plan, rooms(), sent) if e["objectId"] == "room_loft.obj_bed")
    assert bed["sentAs"] == "world_crop"


def test_a_whole_room_picture_s_objects_outside_this_frame_are_named_a2():
    rec = record()
    plan = plan_at(rec, 2.0, 0.5, 0.0, hfov=40.0)  # nearly the master's camera, narrower: sees less than the picture
    plan["references"] = {**plan["references"], "whole": {"pictureId": "room_loft.master"}}
    extras = rc.picture_extras(rec, plan)
    shown = wm.picture_view(rec, next(p for p in rec["pictures"] if p["pictureId"] == "room_loft.master"), 16 / 9)
    expected = sorted(o["label"] for o in rec["objects"]
                      if o["objectId"] in shown - ids(plan) and o.get("category") in rc.KEY_CATEGORIES)
    assert sorted(extras) == expected and expected
    line = rc.extras_line(extras)
    assert line.startswith("- The room picture also shows the ") and "draw" in line
    assert rc.extras_line([]) is None
    plan["references"]["whole"] = None
    assert rc.picture_extras(rec, plan) == []


@pytest.mark.asyncio
async def test_design_pictures_are_cut_labelled_and_held_when_they_cannot_be_sent():
    from PIL import Image

    from app.services import rc4_render_contract as service

    rec = record()
    plan = plan_at(rec, 2.0, 1.0, 0.0)
    entries = rc.design_plan(rec, plan, rooms())
    buf = io.BytesIO()
    Image.new("RGB", (640, 360), (200, 180, 160)).save(buf, format="PNG")
    downloads: list[str] = []

    async def download(url):
        downloads.append(url)
        return buf.getvalue()

    out = await service.design_references(entries, download, 8, "S1")
    # one download per view for all its crops, and each design picture read before the draw (review L8b)
    assert out["findings"] == [] and downloads.count("https://cdn/loft.png") == 1
    assert "https://cdn/desk-design.png" in downloads
    assert out["bytes"]["https://cdn/desk-design.png"] == buf.getvalue()
    bed = next(r for r in out["refs"] if r["assetId"] == "DESIGN:room_loft.obj_bed")
    assert bed["role"] == "sheet" and bed["imageRef"] in out["bytes"] and "single bed" in bed["name"]
    assert Image.open(io.BytesIO(out["bytes"][bed["imageRef"]])).size == (200, 210)  # the crop at the picture's scale
    assert out["sent"]["DESIGN:room_loft.obj_bed"]["designId"] == "d_bed"
    # more required pictures than room: held before anything is paid
    tight = await service.design_references(entries, download, 0, "S1")
    assert [f["code"] for f in tight["findings"]] == [rc.REFERENCE_BUDGET] and tight["refs"] == []
    assert g.LEVEL[rc.REFERENCE_BUDGET] == g.HOLD
    # a required crop that cannot be read
    async def broken(url):
        raise OSError("gone")

    failed = await service.design_references(entries, broken, 8, "S1")
    assert [f["code"] for f in failed["findings"]] == [rc.OBJECT_REFERENCE_MISSING] and failed["refs"] == []
    # a required crop of a stale view
    stale = rooms()
    stale[LOFT]["pack"]["views"][0]["basis"] = {"layout": "old", "designs": {}}
    held = await service.design_references(rc.design_plan(rec, plan, stale), download, 8, "S1")
    assert rc.OBJECT_REFERENCE_STALE in [f["code"] for f in held["findings"]]


@pytest.mark.asyncio
async def test_optional_design_pictures_fill_only_the_room_left():
    from app.services import rc4_render_contract as service

    entries = [{"objectId": "o1", "label": "a", "kind": "picture", "imageRef": "https://cdn/a.png", "required": True},
               {"objectId": "o2", "label": "b", "kind": "picture", "imageRef": "https://cdn/b.png", "required": False},
               {"objectId": "o3", "label": "c", "kind": "picture", "imageRef": "https://cdn/c.png", "required": False},
               {"objectId": "o4", "label": "d", "kind": None, "required": False}]
    async def download(url):
        if url.endswith("b.png"):
            raise OSError("gone")
        return b"png"

    out = await service.design_references(entries, download, 3, "S1")
    # an optional picture that cannot be read is left out, never failing the frame (review L8b)
    assert [r["assetId"] for r in out["refs"]] == ["DESIGN:o1", "DESIGN:o3"] and out["findings"] == []
    assert [r["assetId"] for r in (await service.design_references(entries, download, 2, "S1"))["refs"]] == [
        "DESIGN:o1"]
    # review H2: the places kept for continuity come before the optional pictures, never before the required ones
    kept = await service.design_references([entries[0], entries[2]], download, 2, "S1", reserve=1)
    assert [r["assetId"] for r in kept["refs"]] == ["DESIGN:o1"]
    assert [r["assetId"] for r in (await service.design_references([entries[0]], download, 1, "S1", reserve=1))[
        "refs"]] == ["DESIGN:o1"]
    held = await service.design_references([{**entries[1], "required": True}], download, 3, "S1")
    assert [f["code"] for f in held["findings"]] == [rc.OBJECT_REFERENCE_MISSING]


# --- the fact snapshot, the contract and the keyframe check (S4-3, S4-4, S4-5) -----------------------------------------


def test_the_snapshot_holds_designs_doors_camera_and_is_the_same_for_the_same_facts():
    rec = record()
    plan = plan_at(rec, 3.0, 1.5, 90.0, door="open")  # looking east at the open front door
    text = wm.world_block(rec, plan)
    snap = rc.facts(rec, plan, rooms(), world_text=text, stand="C_HANA")
    assert snap["camera"]["room"] == LOFT and snap["camera"]["stand"] == "C_HANA"
    door = next(o for o in snap["openings"] if o["openingId"] == "door_main")
    assert (door["hinge"], door["swingInto"], door["height"]) == ([4.0, 2.0], HALL, 2.05)
    assert snap["place"]["layouts"] == {LOFT: g.layout_digest(rooms()[LOFT]), HALL: g.layout_digest(rooms()[HALL])}
    assert rc.digest(snap) == rc.digest(rc.facts(record(), plan_at(record(), 3.0, 1.5, 90.0, door="open"), rooms(),
                                                 world_text=text, stand="C_HANA"))
    plan2 = plan_at(rec, 2.0, 1.0, 0.0)
    snap2 = rc.facts(rec, plan2, rooms(), world_text=wm.world_block(rec, plan2))
    bed = next(o for o in snap2["objects"] if o["designId"] == "d_bed")
    assert bed["designDigest"] == pp.design_digest(BED_D) and bed["size"] == BED_D["size"]
    assert bed["rotation"] == 180.0 and bed["material"] == "pale wood"
    changed = rooms()
    changed[LOFT]["pack"]["designs"][0]["colour"] = "black"
    assert rc.digest(rc.facts(rec, plan2, changed, world_text=wm.world_block(rec, plan2))) != rc.digest(snap2)


def _contract(sources="src-1", facts_digest_of=None):
    snap = {"schema": rc.SCHEMA, "camera": {"room": LOFT}}
    c = rc.contract(facts_snapshot=facts_digest_of or snap, shot={"prose": "p"}, references=[], removed=[],
                    sources=sources)
    return c, rc.digest(facts_digest_of or snap)


def test_a_clip_starts_only_from_a_keyframe_compiled_from_the_same_facts_and_instructions():
    c, facts_digest = _contract()
    frame = {"imageKey": "k1", "renderContract": {**c, "imageKey": "k1"}}
    assert rc.keyframe_findings(frame, facts_digest=facts_digest, sources="src-1", shot_id="S1") == []
    assert rc.current(frame, "src-1") and not rc.current(frame, "src-2")
    stale_facts = rc.keyframe_findings(frame, facts_digest="other", sources="src-1", shot_id="S1")
    stale_text = rc.keyframe_findings(frame, facts_digest=facts_digest, sources="src-2", shot_id="S1")
    assert [f["code"] for f in stale_facts + stale_text] == [rc.KEYFRAME_STALE, rc.KEYFRAME_STALE]
    assert "approved facts" in stale_facts[0]["message"] and "instructions" in stale_text[0]["message"]
    for uncompiled in ({"imageKey": "k1"}, {"imageKey": "k2", "renderContract": {**c, "imageKey": "k1"}}, None):
        found = rc.keyframe_findings(uncompiled, facts_digest=facts_digest, sources="src-1", shot_id="S1")
        assert [f["code"] for f in found] == [rc.KEYFRAME_UNCOMPILED]
        assert not rc.current(uncompiled, "src-1")
    assert all(g.LEVEL[code] == g.HOLD for code in (rc.KEYFRAME_STALE, rc.KEYFRAME_UNCOMPILED))
    assert all(g.LEVEL[code] == g.NOTE for code in rc.PROSE_CODES)


def test_the_sources_digest_follows_05_the_direction_text_and_the_stand():
    frame = {"start_state": "Hana sleeps.", "visual_instruction": "Hold."}
    base = rc.sources_digest(frame, "shot text", {"stand": "C_HANA", "by": "owner", "at": "t"})
    assert base == rc.sources_digest(dict(frame), "shot text", {"stand": "C_HANA", "by": "x", "at": "u"})
    assert base != rc.sources_digest({**frame, "start_state": "Hana is awake."}, "shot text", {"stand": "C_HANA"})
    assert base != rc.sources_digest(frame, "other text", {"stand": "C_HANA"})
    assert base != rc.sources_digest(frame, "shot text", {"stand": "zone_entry"})
    assert rc.sources_digest(frame, "shot text", None) == rc.sources_digest(frame, "shot text", "not a dict")


def test_the_contract_traces_every_reference_to_its_source():
    refs = [{"assetId": "CHAR:C_HANA", "role": "sheet"}, {"assetId": "WORLD:BG:LOFT:room_loft.master",
                                                          "world": "picture"},
            {"assetId": "WORLD:BG:LOFT:room_loft.obj_bed", "world": "crop"},
            {"assetId": "DESIGN:room_loft.obj_bed", "role": "sheet"}, {"assetId": "ITEM:I_PHONE", "role": "sheet"}]
    design = {"DESIGN:room_loft.obj_bed": {"label": "single bed", "objectId": "room_loft.obj_bed", "designId": "d_bed",
                                           "designDigest": "dg", "viewId": "master", "room": LOFT}}
    out = rc.reference_entries(refs, design)
    assert [(e["slot"], e["kind"]) for e in out] == [(0, "character"), (1, "room"), (2, "detail"), (3, "object"),
                                                     (4, "sheet")]
    assert out[3]["source"] == "step3:room_loft:designs/d_bed" and out[3]["designDigest"] == "dg"
    c = rc.contract(facts_snapshot={"a": 1}, shot={"b": 2}, references=out, removed=[], sources="s")
    assert c["contractId"] == rc.contract(facts_snapshot={"a": 1}, shot={"b": 2}, references=out, removed=[],
                                          sources="s")["contractId"]
    assert c["contractId"] != rc.contract(facts_snapshot={"a": 1}, shot={"b": 3}, references=out, removed=[],
                                          sources="s")["contractId"]


# --- the request text ------------------------------------------------------------------------------------------------------


def test_facts_come_before_the_shot_and_each_block_is_in_its_section():
    text = rc.keyframe_text(constraints="CONSTRAINT", look="LOOK", world="WORLD", extras="- EXTRA", staging="STAGING",
                            lasting="LASTING", moment="MOMENT", framing="FRAMING", prose="PROSE",
                            performance="PERFORMANCE", abilities="ABILITY", rules=["RULE 1", "", "RULE 2"])
    order = ["FACTS (", "CONSTRAINT", "LOOK", "WORLD\n- EXTRA", "STAGING", "LASTING", "SHOT (", "MOMENT", "FRAMING",
             "PROSE", "PERFORMANCE", "ABILITY", "RULES:\nRULE 1\nRULE 2"]
    at = [text.index(x) for x in order]
    assert at == sorted(at)
    sparse = rc.keyframe_text(constraints=None, look=None, world="WORLD", extras=None, staging=None, lasting=None,
                              moment=None, framing="FRAMING", prose="", performance=None, abilities=None, rules=[])
    assert sparse == f"{rc.FACTS_HEAD}\n\nWORLD\n\n{rc.SHOT_HEAD}\n\nFRAMING"
    assert rc.clip_facts("WORLD", "- EXTRA") == f"{rc.FACTS_HEAD}\nWORLD\n- EXTRA\n{rc.CLIP_RULE}"
    assert rc.clip_facts(None, None) is None


# --- S4-5: 05 compiled again -----------------------------------------------------------------------------------------------


def test_a_recompiled_frame_loses_only_the_flagged_sentences_and_an_emptied_start_gets_the_structured_one():
    frame = {"start_state": "Hana lies in bed, eyes wide open. Her phone rings on the pillow.",
             "visual_instruction": "Hold on her face. Keep the front door closed in the background."}
    out = rc.recompiled_frame(frame, {"start_state": ["eyes wide open"],
                                      "visual_instruction": ["Keep the front door closed in the background."]},
                              "Hana is asleep, eyes closed at the start of the shot.")
    assert out == {"start_state": "Her phone rings on the pillow.", "visual_instruction": "Hold on her face."}
    emptied = rc.recompiled_frame({"start_state": "Eyes wide open.", "visual_instruction": "Hold."},
                                  {"start_state": ["eyes wide open"]}, "Hana is asleep, eyes closed at the start of "
                                                                         "the shot.")
    assert emptied["start_state"] == "Hana is asleep, eyes closed at the start of the shot."
    assert emptied["visual_instruction"] == "Hold."
    # review M5: a phrase is matched as words of its own, never inside another word
    assert rc.recompiled_frame({"start_state": "The door opens. It is open.", "visual_instruction": "B."},
                               {"start_state": ["open"]}, None)["start_state"] == "The door opens."
    assert rc.recompiled_frame({"start_state": "A.", "visual_instruction": "B."}, {}, None) == \
        {"start_state": "A.", "visual_instruction": "B."}
    # the start's own wrong moment is replaced in place by the structured start, never appended after the old text
    replaced = rc.recompiled_frame({"start_state": "High angle. Hana lies in bed, eyes wide open. A phone rings.",
                                    "visual_instruction": "Hold."}, {"start_state": ["eyes wide open"]},
                                   "Hana is asleep, eyes closed at the start of the shot.", replace="eyes wide open")
    assert replaced["start_state"] == ("High angle. Hana is asleep, eyes closed at the start of the shot. A phone "
                                       "rings.")


def test_the_structured_start_names_the_one_person_in_frame():
    waking = {"shot_id": "S1", "acting": [{"actor_ref": "C_HANA", "instruction": "잠에서 깨어난다."}]}
    assert rc.start_sentence(waking, ["Hana"]) == "Hana is asleep, eyes closed at the start of the shot."
    assert rc.start_sentence(waking, ["Hana", "Dae"]) == ("The person who wakes is asleep, eyes closed at the start of "
                                                           "the shot.")
    assert rc.start_sentence({"shot_id": "S1", "acting": []}, ["Hana"]) is None


def test_removed_sentences_become_notes_on_step5():
    notes = rc.removed_notes([{"code": rc.PROSE_CAMERA, "sentence": "Camera inside.", "fact": "the camera stands in "
                                                                                                 "the hallway",
                               "field": "05"}], "S1", ["place card"])
    assert [(n["code"], n["level"], n["step"]) for n in notes] == [(rc.PROSE_CAMERA, g.NOTE, "step5"),
                                                                   (rc.UNAPPROVED_BLOCK, g.NOTE, "step5")]
    assert '"Camera inside."' in notes[0]["message"] and notes[0]["fact"].startswith("the camera stands")
    result = g.with_findings({"shotId": "S1", "status": g.PASS, "findings": []}, notes)
    assert result["status"] == g.PASS  # a removed sentence never holds the shot


# --- review round 1 (H1, H3, M7, L8a, L8c): what screening must never remove -------------------------------------------


@pytest.mark.parametrize("sentence", [
    "The camera looks through the open front door at the bed.",  # looking into another room is no placement
    "The camera pans to follow Hana into the loft.",
    "Slow dolly toward the door; the camera tilts up to the loft's ceiling.",
])
def test_a_camera_that_looks_or_moves_into_another_room_is_never_removed(sentence):
    rec = record()
    hall_cam = plan_at(rec, 5.5, 1.5, 270.0, door="open")
    assert rc.screen(sentence, record=rec, plan=hall_cam, rooms=rooms())["removed"] == []


@pytest.mark.parametrize("sentence", [
    "Hana keeps thinking about the front door.", "She shows fear as footsteps approach the front door.",
    "The narrow wardrobe creaks somewhere behind the camera.",
])
def test_a_fixed_thing_named_without_being_placed_in_the_picture_is_kept(sentence):
    rec = record()
    plan = plan_at(rec, 2.0, 1.0, 0.0)
    assert rc.screen(sentence, record=rec, plan=plan, rooms=rooms())["removed"] == []


def test_an_in_view_name_that_contains_an_out_of_view_name_is_not_removed():
    rec = record()
    r = rooms()
    r[LOFT]["pack"]["designs"][3]["name"] = "writing desk lamp"  # the lamp's design name contains "writing desk"
    rec = record(r)
    plan = plan_at(rec, 2.0, 1.0, 0.0)
    plan["view"]["items"] = [it for it in plan["view"]["items"] if it["id"] != "room_loft.obj_desk"]
    if "room_loft.obj_lamp" not in ids(plan):
        pytest.skip("the lamp is not in this view")
    assert rc.screen("The writing desk lamp is visible, glowing softly.", record=rec, plan=plan, rooms=r)["removed"] == []
    assert [x["code"] for x in rc.screen("The writing desk is visible in the background.", record=rec, plan=plan,
                                         rooms=r)["removed"]] == [rc.PROSE_NOT_IN_VIEW]


def test_a_correct_two_ended_sentence_is_kept():
    rec = record()
    plan = plan_at(rec, 1.0, 1.0, 0.0)  # the foot is nearer
    assert rc.screen("The foot of the bed faces us, its headboard away from the camera.", record=rec, plan=plan,
                     rooms=rooms())["removed"] == []
    assert [x["code"] for x in rc.screen("The headboard is toward the camera, the foot away from the camera.",
                                         record=rec, plan=plan, rooms=rooms())["removed"]] == [rc.PROSE_ORIENTATION]


def test_hair_things_and_colour_compounds_are_not_hair_or_finishes():
    rec = record()
    plan = plan_at(rec, 2.0, 1.0, 0.0)
    look = "Hana: female; hair dark brown, bob"
    finishes = rc.finish_words(rec, rooms())
    for sentence in ("Hana, in a red hair band, smiles.", "Shadows fall on the brick-red walls.",
                     "Hana ties her black hair ribbon."):
        assert rc.screen(sentence, record=rec, plan=plan, rooms=rooms(), look_block=look,
                         finishes=finishes)["removed"] == [], sentence


def test_a_tiled_floor_or_a_plaster_ceiling_never_licenses_such_walls():
    rec = record()
    plan = plan_at(rec, 2.0, 1.0, 0.0)
    r = rooms()
    r[LOFT]["pack"]["room"]["floor"] = "grey ceramic tiles"
    finishes = rc.finish_words(rec, r)
    assert finishes == "cream wallpaper cream wallpaper cream wallpaper cream wallpaper"
    for sentence in ("Grey tiled walls close in around her.", "White plaster walls rise behind her."):
        assert [x["code"] for x in rc.screen(sentence, record=rec, plan=plan, rooms=r,
                                             finishes=finishes)["removed"]] == [rc.PROSE_FINISH], sentence


def test_text_with_nothing_removed_comes_back_exactly_as_written():
    rec = record()
    plan = plan_at(rec, 2.0, 1.0, 0.0)
    text = "  Medium shot.\n\n\n   Hana  stirs.  "
    assert rc.screen(text, record=rec, plan=plan, rooms=rooms())["text"] == text


def test_a_key_object_with_no_category_yet_is_required_as_the_gate_holds_it():
    r = rooms()
    r[LOFT]["pack"]["designs"][0]["category"] = None
    rec = record(r)
    plan = plan_at(rec, 2.0, 1.0, 0.0)
    bed = next(e for e in rc.design_plan(rec, plan, r) if e["objectId"] == "room_loft.obj_bed")
    assert bed["required"] is True


def test_the_out_of_frame_line_names_nothing_when_the_whole_picture_was_not_sent():
    rec = record()
    plan = plan_at(rec, 2.0, 0.5, 0.0, hfov=40.0)
    plan["references"] = {**plan["references"], "whole": {"pictureId": "room_loft.master"}}
    assert rc.picture_extras(rec, plan)
    assert rc.picture_extras(rec, plan, sent={"CHAR:C_HANA"}) == []
    assert rc.picture_extras(rec, plan, sent={"WORLD:BG:LOFT:room_loft.master"})


def test_every_contract_code_has_its_level():
    holds = (rc.OBJECT_REFERENCE_MISSING, rc.OBJECT_REFERENCE_STALE, rc.REFERENCE_BUDGET, rc.KEYFRAME_UNCOMPILED,
             rc.KEYFRAME_STALE, rc.CONTRACT_UNAVAILABLE)
    assert {c: g.LEVEL[c] for c in holds} == {c: g.HOLD for c in holds}
    assert {c: g.LEVEL[c] for c in (*rc.PROSE_CODES, rc.UNAPPROVED_BLOCK)} == \
        {c: g.NOTE for c in (*rc.PROSE_CODES, rc.UNAPPROVED_BLOCK)}
