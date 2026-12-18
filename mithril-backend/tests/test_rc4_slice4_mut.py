"""Slice 4 phase end, mutation remediation (campaigns on fb88a3c0c): the render contract's data contract pinned exactly
(the fact snapshot, the design plan, the contract record, each reference's trace, the notes and holds word for word),
each screening rule's fact text and word lists, the nearer end against an independent oracle, the 05 recompile's door
and object paths and its failures, the clip compile's failures. Invented data only (P6): Hana's loft and its hallway.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json

import pytest

from app.core import rc3_world_model as wm
from app.core import rc4_fact_gate as g
from app.core import rc4_place_pack as pp
from app.core import rc4_render_contract as rc
from tests.test_rc4_slice4_render_contract import HALL, LOFT, MASTER, plan_at, record, rooms

LAYOUTS = {"room_hall": "d84f45953cd0eeb8", "room_loft": "cdfa6b24fecb110e"}


def _record_with_heights():
    r = rooms()
    return r, pp.world({k: v["pack"] for k, v in r.items()}, place_key="BG:LOFT",
                       names={LOFT: "loft room", HALL: "building hallway"}, heights={"C_HANA": 1.6})


# --- the data contract, exactly ------------------------------------------------------------------------------------------


def test_the_fact_snapshot_is_exactly_the_approved_world_seen_from_the_camera():
    r, rec = _record_with_heights()
    snap = rc.facts(rec, plan_at(rec, 2.0, 1.0, 0.0), r, world_text="WORLD x")
    assert snap == {
        "schema": "rc4.render_contract.v1", "base": None, "worldDigest": rc.digest("WORLD x"),
        "place": {"placeKey": "BG:LOFT", "layouts": LAYOUTS},
        "camera": {"x": 2.0, "y": 1.0, "z": 1.4, "yaw": 0.0, "hfov": 70.0, "pitch": 0.0, "room": "room_loft"},
        "inView": [{"kind": "object", "id": "room_loft.obj_bed", "label": "single bed", "uc": 0.194, "area": 0.0772},
                   {"kind": "object", "id": "room_loft.obj_lamp", "label": "paper lamp", "uc": 0.53, "area": 0.0088},
                   {"kind": "object", "id": "room_loft.obj_desk", "label": "writing desk", "uc": 0.698,
                    "area": 0.0637}],
        "objects": [
            {"objectId": "room_loft.obj_bed", "label": "single bed", "room": "room_loft", "category": "furniture",
             "designId": "d_bed", "designDigest": "6f3f8b53ea048f13", "size": {"w": 1.2, "d": 2.0, "h": 0.5},
             "material": "pale wood", "colour": "pale", "rotation": 180.0, "z": [0.0, 0.5],
             "corners": [[1.4, 4.8], [0.2, 4.8], [0.2, 2.8], [1.4, 2.8]], "anchor": "floor", "wall": None},
            {"objectId": "room_loft.obj_lamp", "label": "paper lamp", "room": "room_loft", "category": "decor",
             "designId": "d_lamp", "designDigest": "4a3e2a167a003e08", "size": {"w": 0.3, "d": 0.3, "h": 0.4},
             "material": "paper", "colour": "white", "rotation": None, "z": [0.75, 1.15],
             "corners": [[2.0, 4.6], [2.3, 4.6], [2.3, 4.9], [2.0, 4.9]], "anchor": "floor", "wall": None},
            {"objectId": "room_loft.obj_desk", "label": "writing desk", "room": "room_loft", "category": "furniture",
             "designId": "d_desk", "designDigest": "9f8d3b61e8a46b64", "size": {"w": 1.0, "d": 0.5, "h": 0.75},
             "material": "oak", "colour": "honey", "rotation": 180.0, "z": [0.0, 0.75],
             "corners": [[3.5, 5.0], [2.5, 5.0], [2.5, 4.5], [3.5, 4.5]], "anchor": "floor", "wall": None}],
        "openings": [], "people": [{"entityId": "C_HANA", "height": 1.6}]}
    door = rc.facts(rec, plan_at(rec, 3.0, 1.5, 90.0, door="open"), r, world_text="W", stand="C_HANA", base="b1")
    assert door["camera"]["stand"] == "C_HANA" and door["base"] == "b1" and door["objects"] == []
    assert door["openings"] == [{"openingId": "door_main", "kind": "door", "label": "front door",
                                 "rooms": ["room_hall", "room_loft"], "span": [[4.0, 1.0], [4.0, 2.0]],
                                 "height": 2.05, "hinge": [4.0, 2.0], "swingInto": "room_hall", "state": "open"}]


def test_the_snapshot_survives_missing_fields_and_rounds_to_millimetres():
    rec = {"rooms": [], "objects": [{"objectId": "x.o", "room": "x"}], "openings": [], "cast": [{}]}
    plan = {"camera": {"x": 1.23456, "y": 2, "z": "1.4"}, "view": {"items": [
        {"kind": "object", "id": "x.o", "box": {"uc": 0.123456, "area": 0.012345}},
        {"kind": "opening", "id": "gone"}, {"kind": "person", "id": "P"}]}}
    snap = rc.facts(rec, plan, None, world_text="")
    assert snap["camera"] == {"x": 1.235, "y": 2, "z": "1.4", "yaw": None, "hfov": None, "pitch": None, "room": None}
    assert snap["inView"][0] == {"kind": "object", "id": "x.o", "label": None, "uc": 0.123, "area": 0.0123}
    assert snap["inView"][1]["uc"] is None and snap["inView"][2]["id"] == "P"
    assert snap["objects"] == [{"objectId": "x.o", "label": None, "room": "x", "category": None, "designId": None,
                                "designDigest": None, "size": None, "material": None, "colour": None,
                                "rotation": None, "z": [], "corners": [], "anchor": None, "wall": None}]
    assert snap["people"] == [{"entityId": None, "height": None}] and snap["place"]["layouts"] == {}


def test_the_design_plan_is_exactly_each_object_its_design_and_its_picture():
    rec = record()
    entries = rc.design_plan(rec, plan_at(rec, 2.0, 1.0, 0.0), rooms())
    assert entries == [
        {"objectId": "room_loft.obj_bed", "label": "single bed", "room": "room_loft", "designId": "d_bed",
         "designDigest": "6f3f8b53ea048f13", "kind": "crop", "required": True, "area": 0.0772, "viewId": "master",
         "cut": "obj_bed", "imageRef": "https://cdn/loft.png", "box": [0, 300, 400, 720], "size": [1280, 720]},
        {"objectId": "room_loft.obj_desk", "label": "writing desk", "room": "room_loft", "designId": "d_desk",
         "designDigest": "9f8d3b61e8a46b64", "kind": "picture", "required": True, "area": 0.0637,
         "imageRef": "https://cdn/desk-design.png"},
        {"objectId": "room_loft.obj_lamp", "label": "paper lamp", "room": "room_loft", "designId": "d_lamp",
         "designDigest": "4a3e2a167a003e08", "kind": "picture", "required": False, "area": 0.0088,
         "imageRef": "https://cdn/lamp.png"}]


@pytest.mark.parametrize("category, area, required", [
    ("furniture", 0.01, True), ("fixture", 0.05, True), ("structural", 0.05, True), (None, 0.05, True),
    ("furniture", 0.0099, False), ("decor", 0.9, False), ("prop", 0.9, False)])
def test_a_design_picture_is_required_for_a_key_object_covering_a_hundredth_of_the_frame(category, area, required):
    rec = {"objects": [{"objectId": "room_loft.obj_bed", "room": LOFT, "category": category, "label": "bed"}]}
    plan = {"view": {"items": [{"kind": "object", "id": "room_loft.obj_bed", "box": {"area": area}},
                               {"kind": "person", "id": "P", "box": {"area": 1.0}},
                               {"kind": "object", "id": "not.there", "box": {"area": 1.0}}]}}
    (entry,) = rc.design_plan(rec, plan, rooms())
    assert entry["required"] is required and entry["label"] == "bed"
    unnamed = {"objects": [{"objectId": "room_loft.obj_bed", "room": LOFT, "category": category}]}
    assert rc.design_plan(unnamed, plan, rooms())[0]["label"] == "object"


def test_a_design_plan_entry_without_a_usable_reference():
    rec = record()
    plan = plan_at(rec, 2.0, 1.0, 0.0)
    r = rooms()
    r[LOFT]["pack"]["designs"][0]["reference"] = None
    r[LOFT]["pack"]["designs"][1]["reference"] = {"kind": "picture", "imageRef": ""}
    r[LOFT]["pack"]["designs"][3]["reference"] = {"kind": "crop", "viewId": "nowhere"}
    by = {e["objectId"]: e for e in rc.design_plan(rec, plan, r)}
    assert by["room_loft.obj_bed"]["kind"] is None and "imageRef" not in by["room_loft.obj_bed"]
    assert by["room_loft.obj_desk"]["kind"] is None
    assert by["room_loft.obj_lamp"] == {**by["room_loft.obj_lamp"], "kind": "crop", "viewId": "nowhere",
                                        "cut": "obj_lamp", "reason": "missing"}
    sent = [{"assetId": "WORLD:BG:LOFT:room_loft.obj_bed", "world": "crop",
             "imageRef": "world://BG:LOFT/room_loft.master/room_loft.obj_bed.png"},
            {"assetId": "WORLD:BG:LOFT:room_loft.obj_bed", "world": "picture",
             "imageRef": "world://BG:LOFT/room_loft.master/room_loft.obj_bed.png"}]
    bed = next(e for e in rc.design_plan(rec, plan, rooms(), sent) if e["objectId"] == "room_loft.obj_bed")
    assert bed["sentAs"] == "world_crop"
    other_view = [{**sent[0], "imageRef": "world://BG:LOFT/room_loft.other/room_loft.obj_bed.png"}]
    assert "sentAs" not in next(e for e in rc.design_plan(rec, plan, rooms(), other_view)
                                if e["objectId"] == "room_loft.obj_bed")


def test_the_contract_record_and_each_trace_exactly():
    design = {"DESIGN:room_loft.obj_bed": {"label": "single bed", "objectId": "room_loft.obj_bed", "designId": "d_bed",
                                           "designDigest": "dg", "viewId": "master", "room": LOFT}}
    refs = [{"assetId": "DESIGN:room_loft.obj_bed"}, {"assetId": "WORLD:p:look", "world": "look"},
            {"assetId": "WORLD:p:beyond", "world": "beyond"}, {"assetId": "WORLD:p:pic", "world": "picture"},
            {"assetId": "WORLD:p:x"}, {"assetId": "WORLD:p:guide", "world": "guide"},
            {"assetId": "WORLD:p:crop", "world": "crop"}, {"assetId": "CHAR:C_HANA", "role": "sheet"},
            {"assetId": "ITEM:I_X", "role": "sheet"}, {"role": None}]
    out = rc.reference_entries(refs, design)
    assert out == [
        {"slot": 0, "kind": "object", "assetId": "DESIGN:room_loft.obj_bed", "label": "single bed",
         "objectId": "room_loft.obj_bed", "designId": "d_bed", "designDigest": "dg", "viewId": "master",
         "source": "step3:room_loft:designs/d_bed"},
        {"slot": 1, "kind": "room", "assetId": "WORLD:p:look", "source": "step3:view"},
        {"slot": 2, "kind": "room", "assetId": "WORLD:p:beyond", "source": "step3:view"},
        {"slot": 3, "kind": "room", "assetId": "WORLD:p:pic", "source": "step3:view"},
        {"slot": 4, "kind": "room", "assetId": "WORLD:p:x", "source": "step3:view"},
        {"slot": 5, "kind": "guide", "assetId": "WORLD:p:guide", "source": "step3:view"},
        {"slot": 6, "kind": "detail", "assetId": "WORLD:p:crop", "source": "step3:view"},
        {"slot": 7, "kind": "character", "assetId": "CHAR:C_HANA", "source": "step3:character"},
        {"slot": 8, "kind": "sheet", "assetId": "ITEM:I_X", "source": "storyboard"},
        {"slot": 9, "kind": "other", "assetId": "", "source": "storyboard"}]
    c = rc.contract(facts_snapshot={"a": 1}, shot={"b": 2}, references=out[:2], removed=[{"code": "x"}], sources="s",
                    dropped=["place card"])
    trimmed = [{k: r[k] for k in ("slot", "kind", "assetId", "label", "objectId", "designId", "designDigest", "viewId",
                                  "source") if r.get(k) is not None} for r in out[:2]]
    assert c == {"schema": "rc4.render_contract.v1", "facts": {"a": 1}, "factsDigest": rc.digest({"a": 1}),
                 "shot": {"b": 2}, "shotDigest": rc.digest({"b": 2}), "sourcesDigest": "s", "references": trimmed,
                 "validation": {"removed": [{"code": "x"}], "dropped": ["place card"]},
                 "contractId": rc.digest({"facts": rc.digest({"a": 1}), "shot": rc.digest({"b": 2}), "refs": trimmed})}
    assert rc.contract(facts_snapshot={}, shot={}, references=[{"slot": 0, "label": None}], removed=[],
                       sources="s")["references"] == [{"slot": 0}]
    assert rc.contract(facts_snapshot={}, shot={}, references=[], removed=[], sources="s")["validation"] == \
        {"removed": [], "dropped": []}


def test_the_digest_is_sixteen_hex_of_the_canonical_utf8_json():
    value = {"b": "나린", "a": [1, 2]}
    expected = hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
    assert rc.digest(value) == expected and len(expected) == 16
    assert rc.design_digest(None) is None and rc.design_digest({}) is None
    assert rc.design_digest({"designId": "d"}) == pp.design_digest({"designId": "d"})


def test_the_sources_digest_reads_each_of_its_four_sources():
    f = {"start_state": "A.", "visual_instruction": "B."}
    base = rc.sources_digest(f, "t", {"stand": "s"})
    assert base == rc.digest({"start_state": "A.", "visual_instruction": "B.", "direction": "t", "viewpoint": "s"})
    assert rc.sources_digest(None, "t", None) == rc.digest({"start_state": None, "visual_instruction": None,
                                                            "direction": "t", "viewpoint": None})


def test_notes_holds_and_lines_are_said_exactly():
    notes = rc.removed_notes([{"code": rc.PROSE_CAMERA, "sentence": "S.", "fact": "F"},
                              {"code": rc.PROSE_LOOK, "sentence": "T.", "fact": "G", "field": "06"}], "S1",
                             ["place card"])
    assert [(n["subject"], n["message"]) for n in notes] == [
        ("S1:prose:0", 'S1: removed from the prose: "S." (F).'), ("S1:06:1", 'S1: removed from 06: "T." (G).'),
        ("S1:place card", "S1: the place card (read from a picture, not an approved fact) was left out of the "
                          "request.")]
    assert rc.extras_line(["wardrobe"]) == ("- The room picture also shows the wardrobe; this camera does not see it: "
                                            "draw it nowhere in this frame.")
    assert rc.extras_line(["wardrobe", "desk"]) == ("- The room picture also shows the wardrobe, the desk; this camera "
                                                    "does not see them: draw them nowhere in this frame.")
    unc = rc.keyframe_findings({"imageKey": "k"}, facts_digest="f", sources="s", shot_id="S1")
    assert unc[0]["message"] == ("The keyframe of S1 was not drawn through the render contract (drawn with it off, or "
                                 "an older picture restored). Draw it again; nothing was rendered.")
    frame = {"imageKey": "k", "renderContract": {"imageKey": "k", "factsDigest": "f", "sourcesDigest": "s"}}
    assert rc.keyframe_findings({**frame, "renderContract": {"imageKey": "k"}}, facts_digest=None, sources="s",
                                shot_id="S1")[0]["code"] == rc.KEYFRAME_UNCOMPILED
    st = rc.keyframe_findings(frame, facts_digest="g", sources="s", shot_id="S1")[0]
    assert st["message"] == ("Its approved facts changed after the keyframe of S1 was drawn, so the clip would start "
                             "from a different world. Draw the keyframe again; nothing was rendered.")
    assert (st["was"], st["now"]) == ("f", "g")
    assert rc.keyframe_findings(frame, facts_digest="f", sources="t", shot_id="S1")[0]["message"].startswith(
        "Its shot instructions (the direction shot or 05) changed after")
    assert rc.CLIP_RULE.startswith("WORLD above is this clip's first frame") and rc.SCHEMA == "rc4.render_contract.v1"
    assert rc.INLINE == "world://design/" and rc.CONTRACT_UNAVAILABLE == "RC_CONTRACT_UNAVAILABLE"
    assert rc.start_sentence({"shot_id": "S", "acting": [{"instruction": "Hana wakes up. Dae falls asleep."}]},
                             ["Hana"]) == ("Hana is asleep, eyes closed at the start of the shot. Hana is awake, eyes "
                                           "open at the start of the shot.")


# --- screening: each rule's fact text and words --------------------------------------------------------------------------


def _screen(sentence, plan_args=(2.0, 1.0, 0.0), **kw):
    rec = record()
    return rc.screen(sentence, record=rec, plan=plan_at(rec, *plan_args), rooms=kw.pop("r", rooms()), **kw)


def test_each_rule_says_which_fact_the_sentence_broke():
    hall = (5.5, 1.5, 270.0, 70.0, "open")
    assert _screen("Camera is in the tiled entryway inside.", hall)["removed"] == [
        {"code": rc.PROSE_CAMERA, "sentence": "Camera is in the tiled entryway inside.", "field": "prose",
         "fact": "the camera stands in the building hallway (solved from the approved layout), not the loft room"}]
    assert _screen("Across the room, the front door is shut.")["removed"][0]["fact"] == \
        "the front door is not in this camera's view (approved layout and solved camera)"
    assert _screen("Her headboard is nearest the camera.", (1.0, 1.0, 0.0))["removed"][0]["fact"] == \
        "the single bed's foot end is the one nearer the camera (approved facing)"
    assert _screen("Grey tiled walls.", finishes="cream wallpaper")["removed"][0]["fact"] == \
        "no approved word of this place gives its walls 'tiled'"
    assert _screen("Hana's black hair.", look_block="Hana: hair brown, dark")["removed"][0]["fact"] == \
        "Hana's approved hair is brown, not black"
    assert _screen("Hana's black and white hair.", look_block="Hana: hair white, dark")["removed"] == []
    assert _screen("Hana has silver-grey hair.", look_block="Hana: hair silver, grey")["removed"] == []
    assert _screen("Hana's red-gold hair.", look_block="Hana: hair red, gold")["removed"] == []


@pytest.mark.parametrize("finish", ["tiled", "tile", "brick", "concrete", "stone", "marble", "metal", "steel", "glass",
                                    "wooden", "wood", "panelled", "paneled", "plaster", "wallpapered", "wallpaper"])
def test_every_finish_word_is_read_and_licensed_only_by_its_own_wall(finish):
    assert [x["code"] for x in _screen(f"Pale {finish} walls glow.", finishes="cream paint")["removed"]] == \
        [rc.PROSE_FINISH]
    for licence in (finish, finish + "s", finish.rstrip("s") + "d"):
        stem = finish.rstrip("s").replace("tiled", "tile").replace("wooden", "wood")
        if licence in (finish, stem, finish + "s", stem + "s", stem + "d"):
            assert _screen(f"Pale {finish} walls glow.", finishes=f"old {licence}")["removed"] == [], licence
    assert [x["code"] for x in _screen(f"The walls covered in {finish} glisten.", finishes="paint")["removed"]] == \
        [rc.PROSE_FINISH]
    assert _screen(f"The walls covered with {finish}-red light.", finishes="paint")["removed"] == []


def test_a_stemmed_finish_is_licensed_by_its_other_forms():
    assert _screen("Tiled walls.", finishes="white tile")["removed"] == []
    assert _screen("Wooden walls.", finishes="oak wood")["removed"] == []
    assert _screen("Brick walls.", finishes="red bricks")["removed"] == []
    assert _screen("Tile walls.", finishes="tiled")["removed"] == []


@pytest.mark.parametrize("colour", ["black", "brown", "blonde", "blond", "red", "silver", "grey", "gray", "white",
                                    "pink", "blue", "auburn", "chestnut", "golden", "ginger", "purple", "green",
                                    "orange", "platinum"])
def test_every_hair_colour_is_read(colour):
    other = "teal" if colour != "teal" else "black"
    assert rc.hair_words(f"Hana: female; hair {colour}, bob") == {"Hana": {colour}}
    assert [x["code"] for x in _screen(f"Hana's {colour} hair.", look_block=f"Hana: hair {other}")["removed"]] == []
    assert [x["code"] for x in _screen(f"Hana's {colour} hair.", look_block="Hana: hair "
                                       + ("black" if colour != "black" else "brown"))["removed"]] == [rc.PROSE_LOOK]


def test_the_look_lines_and_room_words_are_read_as_written():
    assert rc.hair_words("LOOK (keep exactly):\nno colon here\nHana: female; eyes brown\n  Dae : hair grey") == \
        {"Dae": {"grey"}}
    rec = record()
    vocab = rc._room_vocab(rec, {"zone_entry": "the cramped genkan"})
    assert "genkan" in vocab[LOFT] and "inside" in vocab[LOFT] and "outside" in vocab[HALL]
    assert "door" not in vocab[LOFT] and "corridor" in vocab[HALL]
    assert rc._room_vocab({"rooms": [{"roomId": "a", "label": "x"}], "zones": [{"room": "zz", "label": "ghost"}]}) == \
        {"a": set()}
    names = rc._fixed_names(rec, rooms())
    assert names["door_main"] == ["front door"] and names["room_loft.obj_bed"] == ["single bed"]
    short = rc._fixed_names({"openings": [{"openingId": "o", "label": "ok"}], "objects": [
        {"objectId": "x.a", "room": "x", "label": "lamp"}]}, {"x": {"pack": {"objects": [
            {"objectId": "a", "designId": "d"}], "designs": [{"designId": "d", "name": "tall paper lamp"}]}}})
    assert short == {"o": [], "x.a": ["tall paper lamp", "lamp"]}
    assert rc._words("The   bed, a WIDE one: it's ok") == {"bed"}


def test_off_screen_words_keep_a_named_thing():
    for words in ("off-screen", "offscreen", "out of frame", "out of the frame", "not in frame", "not visible",
                  "not seen", "not shown", "behind the camera", "unseen", "never seen"):
        assert _screen(f"In the background the narrow wardrobe stays {words}.")["removed"] == [], words
    for words in ("in the foreground", "in the frame", "in the shot", "in the distance", "visible", "we see",
                  "in view", "behind her", "beyond him"):
        assert [x["code"] for x in _screen(f"The narrow wardrobe is {words}.")["removed"]] == \
            [rc.PROSE_NOT_IN_VIEW], words


@pytest.mark.parametrize("sentence, removed", [
    ("The camera is placed low in the hallway corridor.", True),
    ("The camera stands just outside in the building hallway.", True),
    ("Shot from the corridor outside the door, Hana waits.", True),
    ("Viewed from outside the door, the bed glows.", True),
    ("The camera is in the loft room, looking toward the corridor.", False),
    ("The camera stays in the loft room as the hallway light flickers.", False),
    ("POV is at the bed, as the corridor light flickers.", False),
])
def test_the_camera_s_place_is_only_the_words_before_it_looks_or_moves(sentence, removed):
    out = _screen(sentence)  # the camera stands in the loft
    assert bool(out["removed"]) is removed, out


def test_the_nearer_end_against_an_independent_oracle():
    """Each turned bed, each camera: the end whose middle projects at the smaller depth is the nearer one."""
    for rotation in (0.0, 90.0, 180.0, 270.0):
        r = rooms()
        r[LOFT]["pack"]["objects"][0]["rotation"] = rotation
        r[LOFT]["pack"]["objects"][0]["box"] = [0.8, 2.8, 2.0, 4.8] if rotation in (0.0, 180.0) else [0.4, 3.2, 2.4,
                                                                                                         4.4]
        rec = record(r)
        bed = next(o for o in rec["objects"] if o["objectId"] == "room_loft.obj_bed")
        for x, y, yaw in ((1.4, 1.0, 0.0), (3.5, 3.8, 270.0), (1.4, 4.95, 180.0), (0.2, 3.8, 90.0)):
            plan = plan_at(rec, x, y, yaw, hfov=100.0)
            pose = wm.pose_of(plan["camera"])
            c = bed["corners"]
            zm = (bed["z"][0] + bed["z"][1]) / 2
            back = wm.project(pose, ((c[0][0] + c[1][0]) / 2, (c[0][1] + c[1][1]) / 2, zm), 16 / 9)
            front = wm.project(pose, ((c[2][0] + c[3][0]) / 2, (c[2][1] + c[3][1]) / 2, zm), 16 / 9)
            want = None if not (back and front) else ("headboard" if back[2] < front[2] else "foot")
            assert rc._nearer(rec, plan, bed, 16 / 9) == want, (rotation, x, y, yaw)
    rec = record()
    bed = next(o for o in rec["objects"] if o["objectId"] == "room_loft.obj_bed")
    plan = plan_at(rec, 1.0, 1.0, 0.0)
    assert rc._nearer(rec, plan, {**bed, "rotation": None}, 16 / 9) is None
    assert rc._nearer(rec, plan, {**bed, "front": None, "back": None}, 16 / 9) is None
    assert rc._nearer(rec, plan, {**bed, "corners": []}, 16 / 9) is None
    assert rc._nearer(rec, plan, {**bed, "back": None}, 16 / 9) == "foot"
    assert rc._nearer(rec, plan_at(rec, 0.8, 4.95, 180.0, hfov=90.0), {**bed, "back": None}, 16 / 9) == "back"
    assert rc._nearer(rec, plan_at(rec, 0.8, 4.95, 180.0, hfov=90.0), {**bed, "front": None}, 16 / 9) == "headboard"
    assert rc._nearer(rec, plan, {**bed, "front": None}, 16 / 9) == "front"


def test_screening_keeps_paragraphs_and_a_named_field():
    text = "Hana sleeps.\n\nAcross the room, the front door is shut. Rain taps.\n\n\n\nLight."
    out = _screen(text)
    assert out["text"] == "Hana sleeps.\n\nRain taps.\n\nLight." and out["removed"][0]["field"] == "prose"
    gone = _screen("Across the room, the front door is shut.\nThe narrow wardrobe is visible.")
    assert gone["text"] == "" and len(gone["removed"]) == 2
    assert _screen("Hana sleeps.", field="05")["text"] == "Hana sleeps."
    assert rc.screen(None, record=record(), plan={}, rooms=None) == {"text": "", "removed": []}
    assert rc.screen("  \n ", record=record(), plan={}, rooms=None) == {"text": "  \n ", "removed": []}


def test_the_out_of_frame_names_need_a_sent_whole_picture_of_this_layout():
    rec = record()
    plan = plan_at(rec, 2.0, 0.5, 0.0, hfov=40.0)
    assert rc.picture_extras(rec, {**plan, "references": {}}) == []
    assert rc.picture_extras(rec, {**plan, "references": {"whole": {"pictureId": "gone"}}}) == []
    plan["references"] = {"whole": {"pictureId": "room_loft.master"}}
    names = rc.picture_extras(rec, plan)
    assert rc.picture_extras(rec, plan, sent=set()) == [] and names
    decor = copy.deepcopy(rec)
    for o in decor["objects"]:
        o["category"] = "decor"
    assert rc.picture_extras(decor, plan) == []
    asset = copy.deepcopy(rec)
    asset["pictures"][0]["assetId"] = "BG:LOFT"
    assert rc.picture_extras(asset, plan, sent={"BG:LOFT"}) == names
    assert rc.picture_extras(asset, plan, sent={"WORLD:BG:LOFT:room_loft.master"}) == []


def test_finish_words_read_every_wall_shape():
    r = rooms()
    r[LOFT]["walls"] = {"N": {"finish": {"value": {"en": "white tiles", "ko": "흰 타일"}}}, "E": {"finish": "brick"},
                        "S": {"finish": None}, "W": "not a wall", "X": {"finish": {"value": 3}}}
    assert rc.finish_words(record(r), r) == "white tiles 흰 타일 brick"
    assert rc.finish_words({"rooms": [{"roomId": "nowhere"}]}, r) == ""


def test_said_phrases_are_whole_words_even_with_punctuation():
    assert rc._says("Her eyes (wide open) stare.", "(wide open)")
    assert rc._says("The door opens.", "door")
    assert not rc._says("The doors open.", "door")
    assert rc._says("Eyes snap open!", "open!")
    assert not rc._says("Reopen.", "open")
    frame = {"start_state": "A wakes.\nB sleeps. C wakes.\n\n\n\nD.", "visual_instruction": "X wakes."}
    out = rc.recompiled_frame(frame, {"start_state": ["wakes"], "visual_instruction": ["wakes"]}, None)
    assert out == {"start_state": "B sleeps.\n\nD.", "visual_instruction": "Draw the frame as FRAMING and STAGING "
                                                                           "give it."}
    assert rc.recompiled_frame({"start_state": "Eyes open.", "visual_instruction": "Hold."},
                               {"start_state": ["Eyes open"]}, None)["start_state"] == \
        "Draw the frame as FRAMING and STAGING give it."
    swapped = rc.recompiled_frame({"start_state": "A is awake. B is awake."}, {"start_state": ["awake"]},
                                  "A is asleep.", replace="awake")
    assert swapped["start_state"] == "A is asleep." and swapped["visual_instruction"] == ""
    assert rc.recompiled_frame({"start_state": "Steel door. Eyes open."}, {"start_state": ["Steel door", "Eyes open"]},
                               "A sleeps.", replace="Eyes open")["start_state"] == "A sleeps."


# --- the service: design pictures, the recompile, the clip ----------------------------------------------------------------


def _png(size=(64, 36)):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", size, (1, 2, 3)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.asyncio
async def test_design_pictures_and_their_holds_exactly():
    from app.services import rc4_render_contract as service

    crop = {"objectId": "o.c", "label": "bed", "kind": "crop", "required": True, "imageRef": "https://v",
            "box": [0, 0, 32, 18], "size": [64, 36]}
    pic = {"objectId": "o.p", "label": "desk", "kind": "picture", "required": True, "imageRef": "https://d"}

    async def download(url):
        return _png()

    out = await service.design_references([crop, pic], download, 5, "S1")
    assert out["refs"] == [
        {"assetId": "DESIGN:o.c", "role": "sheet", "imageRef": "world://design/o.c.png", "name": rc.design_label(crop),
         "world": "design"},
        {"assetId": "DESIGN:o.p", "role": "sheet", "imageRef": "https://d", "name": rc.design_label(pic),
         "world": "design"}]
    assert set(out["bytes"]) == {"world://design/o.c.png", "https://d"} and out["sent"] == {
        "DESIGN:o.c": crop, "DESIGN:o.p": pic} and out["findings"] == []
    stale = await service.design_references([{**crop, "reason": "stale"}, {**pic, "reason": "missing"},
                                             {**pic, "objectId": "o.s", "sentAs": "world_crop", "reason": "stale"},
                                             {**pic, "objectId": "o.n", "kind": None, "reason": "missing"},
                                             {**pic, "objectId": "o.o", "required": False, "reason": "missing"}],
                                            download, 5, "S1")
    assert stale == {"refs": [], "bytes": {}, "sent": {}, "findings": [
        g._finding(rc.OBJECT_REFERENCE_STALE, "step3", "o.c", "S1 shows the bed, whose approved design picture is cut "
                   "from a background picture of an earlier layout. Confirm that picture or choose a current one for "
                   "the design.", name="bed"),
        g._finding(rc.OBJECT_REFERENCE_MISSING, "step3", "o.p", "S1 shows the desk, whose approved design picture "
                   "cannot be found (the picture or its crop is gone). Choose its design picture again.",
                   name="desk")]}
    budget = await service.design_references([crop, pic], download, 1, "S1")
    assert budget["findings"] == [g._finding(
        rc.REFERENCE_BUDGET, "step4", "S1", "S1 shows 2 key objects whose design pictures must be sent, and only 1 "
        "more pictures fit the image model. Frame the shot tighter at Step 4.", objects=["bed", "desk"])]
    assert (await service.design_references([crop], download, -3, "S1"))["findings"][0]["message"].endswith(
        "and only 0 more pictures fit the image model. Frame the shot tighter at Step 4.")

    async def broken(url):
        raise OSError("gone")

    for entry, code in ((crop, rc.OBJECT_REFERENCE_MISSING), (pic, rc.OBJECT_REFERENCE_MISSING)):
        held = await service.design_references([entry], broken, 5, "S1")
        assert held["refs"] == [] and held["bytes"] == {} and held["sent"] == {}
        assert held["findings"] == [g._finding(code, "step3", entry["objectId"], f"S1 shows the {entry['label']}, "
                                               "whose approved design picture could not be read (OSError); nothing "
                                               "was drawn.", name=entry["label"])]
    optional = await service.design_references([{**crop, "required": False}, {**pic, "required": False}], broken, 5,
                                               "S1")
    assert optional == {"refs": [], "bytes": {}, "findings": [], "sent": {}}
    assert service.aspect_of("9:16") == pytest.approx(9 / 16)


def _waking_doc():
    from tests.test_rc4_fact_gate import _scene

    doc = _scene()
    shot = next(s for s in doc["direction"]["shots"] if s["shot_id"] == "S02_SH01")
    shot["entry_state"] = "Mina lies asleep, eyes closed."
    shot["acting"] = [{"actor_ref": "C_MINA", "instruction": "Mina wakes up."}]
    return doc


@pytest.mark.asyncio
async def test_the_recompile_removes_each_door_and_object_phrase_in_its_own_field(monkeypatch, registered):
    from app.services import rc4_fact_gate as gate_service
    from app.services import rc4_render_contract as service
    from tests.test_rc4_slice3_direction_facts import _door_rooms

    doc = _waking_doc()
    places = _door_rooms(doc)
    places["room_flat"]["pack"]["designs"][0]["material"] = "pale wood"

    async def approved_places(project_id, strict=False):
        assert strict is True
        return copy.deepcopy(places)

    monkeypatch.setattr(gate_service, "approved_places", approved_places)
    frame = {"shot_id": "S02_SH01", "asset_ids": ["CHAR:C_MINA", "BG:L1"],
             "start_state": "Mina lies asleep. A steel door looms. Her phone glows.",
             "visual_instruction": "Hold on the iron door. A steel single bed creaks. Soft light."}
    plan = await service.recompile_plan(None, "p", "r", doc, frame, "S02_SH01", keyframe_fixes=True)
    assert plan["fields"] == {"start_state": "Mina lies asleep. Her phone glows.",
                              "visual_instruction": "Soft light."}
    removed = sorted((r["field"], r["code"], r["phrase"]) for r in plan["removed"])
    assert [(f, c) for f, c, _p in removed] == [("start_state", g.DOOR_CONFLICT), ("visual_instruction", g.DOOR_CONFLICT),
                                                ("visual_instruction", g.OBJECT_CONFLICT)]
    # each field keeps the phrase its own text said (CD-109's reader quotes it with its article)
    assert "steel door" in removed[0][2] and "iron door" in removed[1][2] and removed[2][2] == "steel single bed"
    assert all(r["fact"] for r in plan["removed"])


@pytest.mark.asyncio
async def test_the_recompile_never_writes_on_a_failed_read(monkeypatch, registered):
    from app.core import rc3_scene_graph as sg
    from app.services import rc4_fact_gate as gate_service
    from app.services import rc4_render_contract as service

    async def broken(project_id, strict=False):
        raise RuntimeError("store down")

    monkeypatch.setattr(gate_service, "approved_places", broken)
    with pytest.raises(service.RecompileUnavailableError, match="RuntimeError: store down"):
        await service.recompile_plan(None, "p", "r", _waking_doc(), {"shot_id": "S02_SH01"}, "S02_SH01",
                                     keyframe_fixes=True)

    async def stamped(project_id, strict=False):
        raise sg.StampedGraphError("no reader")

    monkeypatch.setattr(gate_service, "approved_places", stamped)
    with pytest.raises(service.RecompileUnavailableError, match="the shot's staged scene cannot be read: no reader"):
        await service.recompile_plan(None, "p", "r", _waking_doc(), {"shot_id": "S02_SH01"}, "S02_SH01",
                                     keyframe_fixes=True)


@pytest.mark.asyncio
async def test_the_recompile_reads_only_step5_findings_and_replaces_only_a_start_first_moment(monkeypatch, registered):
    from app.core import rc4_direction_facts as dfacts
    from app.services import rc4_fact_gate as gate_service
    from app.services import rc4_render_contract as service

    async def places(project_id, strict=False):
        return {}

    monkeypatch.setattr(gate_service, "approved_places", places)
    findings = [g._finding(g.FIRST_MOMENT, "step4", "S02_SH01:waking", "m", path="direction.entry_state",
                           change="waking", said="eyes open"),
                g._finding(g.FIRST_MOMENT, "step5", "S02_SH01:waking", "m", path="storyboard.visual_instruction",
                           change="waking", said="wakes up"),
                g._finding(g.OBJECT_CONFLICT, "step5", "x", "makes it steel ('steel bed').", path="direction.x"),
                g._finding(g.OBJECT_CONFLICT, "step5", "x", "no quoted phrase", path="storyboard.start_state"),
                g._finding(g.DOOR_CONFLICT, "step5", "d", "m", fields=[
                    {"source": "place_pack", "path": "storyboard.start_state", "value": "Mina"},
                    {"source": "storyboard", "path": "direction.x", "value": "Mina"},
                    {"source": "storyboard", "path": "storyboard.start_state", "value": ""}])]
    monkeypatch.setattr(dfacts, "first_moment", lambda *a, **k: findings)
    monkeypatch.setattr(dfacts, "pack_door_conflicts", lambda *a, **k: [])
    monkeypatch.setattr(dfacts, "object_conflicts", lambda *a, **k: [])
    frame = {"shot_id": "S02_SH01", "start_state": "Mina sleeps. Mina is here.",
             "visual_instruction": "She wakes up fast. Light."}
    plan = await service.recompile_plan(None, "p", "r", _waking_doc(), frame, "S02_SH01", keyframe_fixes=True)
    assert plan == {"fields": {"visual_instruction": "Light."}, "removed": [
        {"field": "visual_instruction", "code": g.FIRST_MOMENT, "phrase": "wakes up", "fact": "m"}]}


@pytest.mark.asyncio
async def test_the_clip_compile_holds_with_its_reason_when_it_cannot_run(monkeypatch, registered):
    from app.services import rc3_world_model as world_service
    from app.services import rc4_fact_gate as gate_service
    from app.services import rc4_render_contract as service
    from tests.test_rc4_fact_gate import SCENE_PACKAGE

    doc = _waking_doc()

    async def package(runs, project_id, run_id):
        return SCENE_PACKAGE, None

    async def none(project_id, strict=False):
        return {}

    monkeypatch.setattr(gate_service, "package", package)
    monkeypatch.setattr(gate_service, "approved_places", none)
    sb = {"storyboard": {"frames": [{"shot_id": "S02_SH01", "asset_ids": ["BG:L1"]}]}}
    out = await service.for_clip(None, "p", "r", doc, sb, {"aspectRatio": "16:9"}, "S02_SH01", keyframe_fixes=True)
    assert out == {"ok": False, "findings": [g._finding(
        rc.CONTRACT_UNAVAILABLE, "step5", "S02_SH01", "The render contract of S02_SH01 could not be compiled for its "
        "clip (ValueError: the shot has no approved layout); nothing was rendered.")]}
    from tests.test_rc4_fact_gate import use_places

    places = use_places(doc)

    async def some(project_id, strict=False):
        return copy.deepcopy(places)

    monkeypatch.setattr(gate_service, "approved_places", some)
    monkeypatch.setattr(world_service, "plan_only", lambda *a, **k: {"ok": False, "trace": {"reason": "WORLD_X"}})
    out = await service.for_clip(None, "p", "r", doc, sb, {}, "S02_SH01", keyframe_fixes=True)
    assert out["findings"][0]["message"].endswith("(ValueError: the shot cannot be planned (WORLD_X)); nothing was "
                                                  "rendered.")
    monkeypatch.setattr(world_service, "plan_only", lambda *a, **k: {"ok": False})
    out = await service.for_clip(None, "p", "r", doc, None, {}, "S02_SH01", keyframe_fixes=True)
    assert "(None)" in out["findings"][0]["message"]


@pytest.mark.asyncio
async def test_the_clip_compile_reads_the_owner_s_stand_and_returns_every_part(monkeypatch, registered):
    from app.services import rc4_fact_gate as gate_service
    from app.services import rc4_render_contract as service
    from tests.test_rc4_fact_gate import SCENE_PACKAGE, use_places

    doc = _waking_doc()
    doc["viewpoints"] = {"S02_SH01": {"stand": "C_MINA", "by": "owner", "at": "t"}}
    places = use_places(doc)

    async def package(runs, project_id, run_id):
        return SCENE_PACKAGE, None

    async def some(project_id, strict=False):
        return copy.deepcopy(places)

    monkeypatch.setattr(gate_service, "package", package)
    monkeypatch.setattr(gate_service, "approved_places", some)
    sb = {"storyboard": {"frames": [{"shot_id": "S02_SH01", "asset_ids": ["CHAR:C_MINA", "BG:L1"],
                                     "start_state": "A.", "visual_instruction": "B."}]}}
    out = await service.for_clip(None, "p", "r", doc, sb, {"aspectRatio": "16:9", "imageKey": "k"}, "S02_SH01",
                                 keyframe_fixes=True)
    assert out["ok"] is True and out["facts"]["camera"]["stand"] == "C_MINA"
    assert set(out) == {"ok", "facts", "factsDigest", "sources", "world", "extras", "record", "plan", "rooms",
                        "findings"}
    assert out["factsDigest"] == rc.digest(out["facts"]) and out["world"].startswith("WORLD (")
    from app.core import rc3_direction

    assert out["sources"] == rc.sources_digest(sb["storyboard"]["frames"][0], rc3_direction.shot_text(
        doc["direction"], "S02_SH01"), doc["viewpoints"]["S02_SH01"])
    assert [f["code"] for f in out["findings"]] == [rc.KEYFRAME_UNCOMPILED]


@pytest.fixture
def registered(monkeypatch):
    from app.config import get_settings
    from app.core import rc3_scene_graph as sg
    from app.core import rc3_state_v2 as v2
    from tests.test_rc4_fact_gate import _fake_places

    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()
    monkeypatch.setattr(get_settings(), "rc3_step3_approver_uids", "owner-1")
    monkeypatch.setattr(get_settings(), "rc4_fact_gate_enabled", True)
    _fake_places(monkeypatch)


def test_the_master_view_fixture_is_the_one_the_plans_use():
    assert MASTER["crops"]["obj_bed"] == [0, 300, 400, 720]
