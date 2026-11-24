"""RC4 E2-4b (R-A): the pure rules of reading an approved Bible view into layout suggestions (D-1 to D-12, S-1 to S-5).

Synthetic fixtures shaped like 나린's layout v3 (two air conditioners, on E and on W). No Firestore, no network, no
model.
"""

import pytest

from app.core import rc3_bible_read as read
from app.core.rc3_bible_bindings import BindingError

AT = "2026-11-18T00:00:00Z"
LATER = "2026-11-18T01:00:00Z"
ROOM_ID = "room_narin"


def obj(object_id, name, wall, order, description="", category="furniture", **extra):
    return {"objectId": object_id, "name": name, "against": wall, "order": order, "description": description,
            "category": category, "permanence": "movable", "continuityEssential": True, "confidence": "inferred",
            **extra}


def narin(zones=()):
    """나린's v3 objects: N window, nightstand, door; E air conditioner, desk; W air conditioner, bed; S nothing."""
    return {"version": 3, "zones": list(zones), "objects": [
        obj("obj_window", "window", "N", 1, "white sliding window", "structural"),
        obj("obj_nightstand", "nightstand", "N", 2, "small wooden nightstand"),
        obj("obj_door", "door", "N", 3, "white front door with a metal handle", "structural"),
        obj("obj_ac_e", "air conditioner", "E", 1, "slim white wall unit", "fixture"),
        obj("obj_desk", "desk", "E", 2, "light wooden desk with drawers"),
        obj("obj_ac_w", "air conditioner", "W", 1, "white wall unit with a blue logo", "fixture"),
        obj("obj_bed", "bed", "W", 2, "single bed with white sheets"),
    ]}


def view(view_id="view_master", wall="N", state="approved", image="s3://master.png", room_id=ROOM_ID):
    return {"viewId": view_id, "faces": wall, "imageRef": image, "roomId": room_id, "approval": {"state": state}}


def el(element, wall, identity=""):
    return {"element": element, "identity": identity, "wall": wall}


def stored(record, wall="N", view_id="view_master", read_id="r1", **kw):
    return read.read_record(view=view(view_id, wall), request_id=read_id, version_number=3,
                            model="gemini-3.5-flash-lite", prompt_version="v1", payload={"name": "x", "notes": ""},
                            record=record, by="owner:u1", at=kw.get("at", AT), cost_usd=0.002)


# --- what may be read (D-2, D-12) and the payload (S-4) --------------------------------------------------------------


def test_only_an_approved_view_that_faces_a_wall_and_has_an_image_is_read():
    read.require_readable(view())
    for bad, code in [(None, "NO_VIEW"), (view(state="draft"), "VIEW_NOT_APPROVED"),
                      (view(state="rejected"), "VIEW_NOT_APPROVED"), (view(wall=None), "VIEW_NO_WALL"),
                      (view(wall="hallway"), "VIEW_NO_WALL"), (view(image=""), "VIEW_NO_IMAGE")]:
        with pytest.raises(BindingError, match=code):
            read.require_readable(bad)


def test_the_payload_is_the_rooms_name_with_empty_notes():
    assert read.read_payload({"name": {"ko": "나린의 자취방", "en": "Narin's studio"}}) == {"name": "Narin's studio",
                                                                                         "notes": ""}
    assert read.read_payload({"name": {"ko": "나린의 자취방"}}) == {"name": "나린의 자취방", "notes": ""}
    assert read.read_payload({"name": "나린의 자취방"}) == {"name": "나린의 자취방", "notes": ""}
    assert read.read_payload(None) == {"name": "", "notes": ""}


# --- walls (D-9) -------------------------------------------------------------------------------------------------------


def test_far_is_the_faced_wall_and_left_and_right_are_its_side_walls_for_every_facing():
    record = {"elements": [el("bed", "left"), el("desk", "far"), el("window", "right"), el("rug", "behind"),
                           {"element": "", "wall": "far"}, "junk"]}
    expected = {"N": ("W", "N", "E"), "E": ("N", "E", "S"), "S": ("E", "S", "W"), "W": ("S", "W", "N")}
    for wall, (left, far, right) in expected.items():
        mapped = read.map_record(record, wall)
        assert [(m["index"], m["element"], m["side"], m["against"]) for m in mapped] == [
            (0, "bed", "left", left), (1, "desk", "far", far), (2, "window", "right", right)]
    assert read.map_record(None, "N") == []


def test_a_stored_read_keeps_the_record_and_its_mapping_and_names_the_views_room():
    record = {"elements": [el("bed", "left", "single bed")], "zones": {}, "light": "day"}
    doc = stored(record, wall="E", read_id="req-read-1")
    assert (doc["readId"], doc["viewId"], doc["roomId"], doc["faces"], doc["imageRef"]) == (
        "req-read-1", "view_master", ROOM_ID, "E", "s3://master.png")
    assert doc["record"] == record and doc["mapped"] == [
        {"index": 0, "element": "bed", "identity": "single bed", "side": "left", "against": "N"}]
    assert (doc["model"], doc["promptVersion"], doc["layoutVersion"], doc["costUsd"]) == (
        "gemini-3.5-flash-lite", "v1", 3, 0.002)


# --- suggestions (D-10, D-11) ------------------------------------------------------------------------------------------


def test_a_master_read_of_narins_room_confirms_each_object_once_and_suggests_the_chair_as_new():
    record = {"elements": [el("window", "far"), el("nightstand", "far"), el("door", "far"),
                           el("air conditioner", "left"), el("bed", "left"), el("air conditioner", "right"),
                           el("desk", "right"), el("office chair", "right", "black office chair on wheels")]}
    out = read.suggestions(stored(record, "N"), narin())
    assert [(s["kind"], s["element"], s["against"], s.get("objectId")) for s in out] == [
        ("confirmed", "window", "N", "obj_window"), ("confirmed", "nightstand", "N", "obj_nightstand"),
        ("confirmed", "door", "N", "obj_door"), ("confirmed", "air conditioner", "W", "obj_ac_w"),
        ("confirmed", "bed", "W", "obj_bed"), ("confirmed", "air conditioner", "E", "obj_ac_e"),
        ("confirmed", "desk", "E", "obj_desk"), ("new", "office chair", "E", None)]
    chair = out[-1]
    assert (chair["order"], chair["category"], chair["description"]) == (3, "furniture", "black office chair on wheels")


def test_each_object_is_matched_once_and_one_more_than_the_room_has_is_new():
    # a third air conditioner, seen on the far wall before the two the side walls confirm
    record = {"elements": [el("air conditioner", "far"), el("air conditioner", "left"), el("air conditioner", "right")]}
    out = read.suggestions(stored(record, "N"), narin())
    assert [(s["kind"], s["against"], s.get("objectId"), s.get("order")) for s in out] == [
        ("new", "N", None, 4), ("confirmed", "W", "obj_ac_w", None), ("confirmed", "E", "obj_ac_e", None)]


def test_new_objects_go_to_the_end_of_their_wall_in_read_order():
    record = {"elements": [el("wardrobe", "far"), el("shelf", "far"), el("mirror", "left")]}
    out = read.suggestions(stored(record, "S"), narin())  # facing S: far S (empty), left E
    assert [(s["kind"], s["against"], s["order"]) for s in out] == [("new", "S", 1), ("new", "S", 2), ("new", "E", 3)]


def test_an_object_read_on_another_wall_is_a_conflict_and_an_anchored_one_cannot_move():
    record = {"elements": [el("desk", "far"), el("door", "right")]}  # facing W: far W, right N... desk is on E
    out = read.suggestions(stored(record, "W"), narin())
    assert out[0] == {"index": 0, "element": "desk", "identity": "", "side": "far", "against": "W", "kind": "conflict",
                      "objectId": "obj_desk", "from": "E", "anchored": False, "order": 3}
    assert out[1]["kind"] == "confirmed"  # the door is on N, the plate's right
    anchored = narin(zones=[{"zoneId": "z_door", "anchors": ["obj_door"]}])
    moved = read.suggestions(stored({"elements": [el("door", "far")]}, "E"), anchored)
    assert moved == [{"index": 0, "element": "door", "identity": "", "side": "far", "against": "E", "kind": "conflict",
                      "objectId": "obj_door", "from": "N", "anchored": True}]


def test_several_equally_fitting_objects_elsewhere_are_ambiguous_and_a_description_decides():
    plain = read.suggestions(stored({"elements": [el("air conditioner", "far")]}, "S"), narin())
    assert plain[0]["kind"] == "ambiguous" and plain[0]["candidates"] == ["obj_ac_e", "obj_ac_w"]
    told = read.suggestions(stored({"elements": [el("air conditioner", "far", "unit with a blue logo")]}, "S"),
                            narin())
    assert (told[0]["kind"], told[0]["objectId"], told[0]["from"]) == ("conflict", "obj_ac_w", "W")


def test_on_one_wall_the_description_picks_which_of_two_namesakes_is_confirmed():
    version = narin()
    version["objects"] += [obj("obj_chair_red", "chair", "E", 3, "red wooden chair"),
                           obj("obj_chair_grey", "chair", "E", 4, "grey office chair")]
    record = {"elements": [el("chair", "far", "grey office chair"), el("chair", "far", "red chair")]}
    out = read.suggestions(stored(record, "E"), version)
    assert [s["objectId"] for s in out] == ["obj_chair_grey", "obj_chair_red"]


def test_names_match_ignoring_case_and_spacing_and_no_read_or_layout_suggests_nothing_or_all_new():
    out = read.suggestions(stored({"elements": [el(" Air  Conditioner ", "left")]}, "N"), narin())
    assert (out[0]["kind"], out[0]["objectId"]) == ("confirmed", "obj_ac_w")
    assert read.suggestions(None, narin()) == []
    assert [s["kind"] for s in read.suggestions(stored({"elements": [el("bed", "far")]}, "N"), None)] == ["new"]


# --- the cache (S-2) and the estimate ---------------------------------------------------------------------------------


def test_an_earlier_read_of_the_same_image_prompt_and_model_is_reused():
    v = view()
    older, newer = stored({"elements": []}, read_id="r1"), stored({"elements": []}, read_id="r2", at=LATER)
    other_model = {**newer, "readId": "r3", "model": "gemini-3.8-flash"}
    other_image = {**newer, "readId": "r4", "imageRef": "s3://other.png"}
    other_prompt = {**newer, "readId": "r5", "promptVersion": "v2"}
    rows = [older, newer, other_model, other_image, other_prompt]
    assert read.cached_read(rows, v, "gemini-3.5-flash-lite", "v1")["readId"] == "r2"
    assert read.cached_read(rows, v, "gemini-3.8-flash", "v1")["readId"] == "r3"
    assert read.cached_read([older], v, "gemini-3.5-flash-lite", "v2") is None
    assert read.cached_read(None, v, "gemini-3.5-flash-lite", "v1") is None
    assert read.latest_read(rows)["at"] == LATER and read.latest_read([]) is None


def test_the_estimate_comes_from_the_models_price_row():
    assert read.read_estimate((0.30, 2.50)) == pytest.approx((1_920 * 0.30 + 1_500 * 2.50) / 1_000_000)
    assert read.read_estimate(None) is None


# --- the fromRead hint (S-1) ------------------------------------------------------------------------------------------


def hinted(record, wall="N"):
    doc = stored(record, wall)
    return doc, {doc["readId"]: doc}


def check_hint(hint, entry, current, reads, base=None, room_id=ROOM_ID):
    return read.hint_confidence(hint, entry, current, reads=reads, base=base or narin(), room_id=room_id)


def test_a_new_object_taken_as_suggested_is_read_and_one_changed_further_is_measured():
    doc, reads = hinted({"elements": [el("window", "far"), el("office chair", "right", "black chair")]})
    hint = {"viewId": "view_master", "readId": "r1", "index": 1}
    entry = {"name": "office chair", "category": "furniture", "against": "E", "order": 3, "description": "black chair"}
    assert check_hint(hint, entry, None, reads) == {"confidence": "read", "source": "read:view_master/r1"}
    assert check_hint(hint, {**entry, "permanence": "movable", "continuityEssential": True}, None, reads)["confidence"] \
        == "read"
    for changed in ({"moved": True}, {"category": "decor"}, {"permanence": "fixed"}, {"continuityEssential": False}):
        assert check_hint(hint, {**entry, **changed}, None, reads) is None


def test_a_conflict_taken_as_suggested_is_read_and_one_moved_further_is_measured():
    doc, reads = hinted({"elements": [el("desk", "far")]}, wall="W")
    hint = {"viewId": "view_master", "readId": "r1", "index": 0}
    desk = narin()["objects"][4]
    entry = {"objectId": "obj_desk", "against": "W", "order": 3}
    assert check_hint(hint, entry, desk, reads) == {"confidence": "read", "source": "read:view_master/r1"}
    for changed in ({"moved": True}, {"permanence": "fixed"}, {"continuityEssential": False}):
        assert check_hint(hint, {**entry, **changed}, desk, reads) is None


@pytest.mark.parametrize("hint, entry, current", [
    ("r1", {"name": "office chair", "category": "furniture", "against": "E"}, None),  # not an object
    ({"viewId": "view_master", "readId": "nope", "index": 1},
     {"name": "office chair", "category": "furniture", "against": "E"}, None),  # no such read
    ({"viewId": "view_other", "readId": "r1", "index": 1},
     {"name": "office chair", "category": "furniture", "against": "E"}, None),  # another view
    ({"viewId": "view_master", "readId": "r1", "index": 9},
     {"name": "office chair", "category": "furniture", "against": "E"}, None),  # no such element
    ({"viewId": "view_master", "readId": "r1", "index": True},
     {"name": "office chair", "category": "furniture", "against": "E"}, None),  # a bool is no index
    ({"viewId": "view_master", "readId": "r1", "index": 1},
     {"name": "sofa", "category": "furniture", "against": "E"}, None),  # another name
    ({"viewId": "view_master", "readId": "r1", "index": 1},
     {"name": "office chair", "category": "furniture", "against": "S"}, None),  # another wall
    ({"viewId": "view_master", "readId": "r1", "index": 0},
     {"name": "window", "category": "structural", "against": "N"}, None),  # a confirmed element suggests nothing new
    ({"viewId": "view_master", "readId": "r1", "index": 1}, {"objectId": "obj_desk", "against": "E"},
     narin()["objects"][4]),  # a new-object suggestion does not move an existing object
])
def test_a_hint_that_names_no_suggestion_the_entry_takes_is_refused(hint, entry, current):
    _, reads = hinted({"elements": [el("window", "far"), el("office chair", "right")]})
    with pytest.raises(BindingError, match="READ_HINT"):
        check_hint(hint, entry, current, reads)


def test_a_hint_from_another_rooms_read_or_onto_an_anchored_or_wrong_wall_is_refused():
    _, reads = hinted({"elements": [el("office chair", "right")]})
    with pytest.raises(BindingError, match="READ_HINT"):
        check_hint({"viewId": "view_master", "readId": "r1", "index": 0},
                   {"name": "office chair", "category": "furniture", "against": "E"}, None, reads, room_id="room_other")
    anchored = narin(zones=[{"zoneId": "z_door", "anchors": ["obj_door"]}])
    _, door_reads = hinted({"elements": [el("door", "far")]}, wall="E")
    door = anchored["objects"][2]
    with pytest.raises(BindingError, match="READ_HINT"):
        check_hint({"viewId": "view_master", "readId": "r1", "index": 0}, {"objectId": "obj_door", "against": "E"},
                   door, door_reads, base=anchored)
    _, desk_reads = hinted({"elements": [el("desk", "far")]}, wall="W")
    with pytest.raises(BindingError, match="READ_HINT"):
        check_hint({"viewId": "view_master", "readId": "r1", "index": 0}, {"objectId": "obj_desk", "against": "S"},
                   narin()["objects"][4], desk_reads)
    with pytest.raises(BindingError, match="READ_HINT"):  # the conflict names the desk, not the bed
        check_hint({"viewId": "view_master", "readId": "r1", "index": 0}, {"objectId": "obj_bed", "against": "W"},
                   narin()["objects"][6], desk_reads)
