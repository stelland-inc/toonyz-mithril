"""The place plan (owner decision 2026-12-19): what each place holds, worked out from the script, and the one record in
metres every shot reads. Pure: no I/O, $0.

The pinned case is the owner's: Narin opens her front door and Eunho stands in the corridor. From her side the corridor
shows through the door; from his the studio does; one door, hinged on one side, seen from both."""

from __future__ import annotations

import copy
import json
import random

import pytest

from app.core import rc3_place_plan as pp
from app.core import rc3_posed_view as posed
from app.core import rc3_world_model as wm

HOME, HALL = "L_NARIN_ROOM", "X_CORRIDOR"
PLACES = [{"id": HOME, "name": "Narin's studio", "notes": [], "refs": ["P0001"]}]
STORY = [{"id": "P0001", "text": "Narin sat on her narrow wooden bed."}, {"id": "P0002", "text": "It rained."}]


def thing(name, wall, along, w, d, h, floor=0.0, category="furniture", **more):
    return {"id": name.replace(" ", "_"), "label": {"ko": "", "en": name}, "wall": wall, "along": along, "w": w, "d": d,
            "h": h, "from_floor": floor, "look": f"plain {name}", "category": category, "landmark": True,
            "basis": "guess", "quote": "", "paragraph": "", **more}


def room(key, label, w, d, things=(), spots=(), **more):
    return {"key": key, "kind": "indoor", "label": {"ko": "", "en": label}, "size": {"w": w, "d": d, "h": 2.4},
            "light": "", "finishes": "", "basis": "guess", "quote": "", "paragraph": "", "things": list(things),
            "spots": list(spots), **more}


def door(name, a, b, wall, along, hinge="left", into=None, **more):
    return {"id": name, "kind": "door", "label": {"ko": "", "en": f"{name} door"}, "between": [a, b], "wall": wall,
            "along": along, "w": 0.9, "h": 2.05, "hinge": hinge, "opens_into": into or b, "look": "", "basis": "guess",
            "quote": "", "paragraph": "", **more}


def reply():
    return {
        "rooms": [
            room(HOME, "Narin's studio", 4.0, 5.0, [
                thing("bed", "W", 0.8, 2.0, 1.2, 0.5, basis="stated", quote="her narrow wooden bed", paragraph="P0001"),
                thing("desk", "N", 0.8, 1.2, 0.6, 0.75),
                thing("shoe cabinet", "S", 0.6, 1.1, 0.35, 1.1, basis="stated", quote="a red shoe cabinet",
                      paragraph="P0001")],
                 [{"id": "entry", "label": "entry", "near": "front", "words": ["entry", "inside door"]}]),
            room(HALL, "corridor", 10.0, 1.6, [
                thing("extinguisher", "S", 0.6, 0.3, 0.2, 0.6, category="small"),
                thing("meter box", "S", 0.5, 0.6, 0.1, 0.6, 1.2, category="fixture")])],
        "openings": [door("front", HOME, HALL, "S", 0.25)]}


def plan_of(given=None, places=PLACES):
    return pp.read_reply(given or reply(), places, STORY, "ep1")


def world(plan=None, cast=None):
    record, notes = pp.to_world(plan or plan_of(), cast=cast if cast is not None else {
        "CN": {"height": 1.6, "name": "Narin"}, "CE": {"height": 1.8, "name": "Eunho"}})
    return {**record, "status": "approved", "placeKey": f"BG:{HOME}", "version": 1}, notes


def shot(record, toward, zone, label):
    """The door scene, staged with names the record does not know (``s2``, ``op_1``)."""
    return wm.shot_plan(record, {
        "shotId": "SH01", "camera": {"size": "MS", "angle": "eye", "toward": toward},
        "inFrame": [{"entity_id": toward, "screen": "center", "depth": "mid"}],
        "people": [{"entityId": "CN", "name": "Narin", "zone": "entry", "posture": "standing"},
                   {"entityId": "CE", "name": "Eunho", "zone": "s2", "zoneLabel": "corridor outside", "posture": "standing"}],
        "doors": {"op_1": "open"},
        "doorZones": {"op_1": {"between": ["entry", "s2"], "labels": ["entry", "corridor outside"]}},
        "cameraZone": zone, "cameraZoneLabel": label})


# --- the owner's case ---------------------------------------------------------------------------------------------------


def test_the_open_door_is_one_door_seen_from_both_sides():
    record, notes = world()
    assert wm.validate(record) == [] and notes == []

    from_narin = shot(record, "CE", "entry", "entry")
    words = wm.world_block(record, from_narin)
    assert from_narin["ok"] and from_narin["camera"]["room"] == HOME
    assert "Camera: in Narin's studio" in words and "looking south toward Eunho" in words
    assert "hinged on its left edge as seen here, opening into the corridor, away from the camera" in words
    assert "Through the front door only part of the corridor shows: the meter box (plain meter box) on its far wall" in words
    assert "Behind the camera, so never in this frame: bed, desk." in words

    from_eunho = shot(record, "CN", "s2", "corridor outside")
    words = wm.world_block(record, from_eunho)
    assert from_eunho["ok"] and from_eunho["camera"]["room"] == HALL
    assert "Camera: in the corridor" in words and "looking north toward Narin" in words
    assert "hinged on its right edge as seen here, opening into the corridor, toward the camera" in words
    assert "the bed (plain bed) at the left of the doorway; the desk (plain desk) at the right of the doorway" in words
    assert "Behind the camera, so never in this frame: extinguisher, meter box." in words


def test_the_same_plan_always_gives_the_same_place():
    assert world() == world()


# --- stated, guessed ----------------------------------------------------------------------------------------------------


def test_a_quote_that_is_not_in_the_story_makes_it_a_guess():
    bed, _, shoes = plan_of()["rooms"][0]["things"]
    assert (bed["basis"], bed["quote"], bed["paragraph"]) == ("stated", "her narrow wooden bed", "P0001")
    assert (shoes["basis"], shoes["quote"], shoes["paragraph"]) == ("guess", "", "")
    record, _ = world()
    assert {o["objectId"]: o["source"]["basis"] for o in record["objects"]}["shoe_cabinet"] == "guess"


def test_only_the_places_asked_about_and_the_spaces_behind_their_doors():
    given = reply()
    given["rooms"].append(room("L_SOMEWHERE_ELSE", "elsewhere", 3, 3))
    given["openings"].append(door("side", HOME, "L_SOMEWHERE_ELSE", "E", 0.5))
    plan = plan_of(given, [*PLACES, {"id": "L_ROOF", "name": "Roof", "notes": [], "refs": []}])
    assert [r["key"] for r in plan["rooms"]] == [HOME, HALL, "L_ROOF"]  # the place left out is there, empty
    assert [o["id"] for o in plan["openings"]] == ["front"]
    assert [pp.script_places(g) for g in pp.groups(plan)] == [[HOME], ["L_ROOF"]]


def test_values_out_of_bounds_are_brought_back_and_ids_are_made_unique():
    given = reply()
    given["rooms"][0]["size"] = {"w": 400, "d": None, "h": -1}
    given["rooms"][0]["things"] = [thing("bed", "Q", 9, 0, 99, 1), thing("bed", "N", 0.2, 1, 1, 1)]
    home = plan_of(given)["rooms"][0]
    assert home["size"] == {"w": 30.0, "d": 4.0, "h": 2.0}
    assert [(t["id"], t["wall"], t["along"]) for t in home["things"]] == [("bed", "middle", 1.0), ("bed_2", "N", 0.2)]


@pytest.mark.parametrize("bad", [None, {}, {"rooms": []}, {"rooms": [{}], "openings": []}, {"rooms": [{"key": "L"}]}])
def test_a_reply_with_no_places_is_refused(bad):
    assert pp.reply_errors(bad)


# --- the geometry -------------------------------------------------------------------------------------------------------


def boxes(record):
    return {r["roomId"]: (*map(min, zip(*r["polygon"], strict=True)), *map(max, zip(*r["polygon"], strict=True)))
            for r in record["rooms"]}


def apart(a, b):
    return min(a[2], b[2]) - max(a[0], b[0]) <= 0.011 or min(a[3], b[3]) - max(a[1], b[1]) <= 0.011


def sound(record):
    """Nothing stands in anything else, and every doorway is on the wall its two rooms share."""
    rooms = boxes(record)
    keys = sorted(rooms)
    assert all(apart(rooms[a], rooms[b]) for i, a in enumerate(keys) for b in keys[i + 1:])
    for o in record["openings"]:
        for key in o["rooms"]:
            x0, y0, x1, y1 = rooms[key]
            for x, y in o["span"]:
                on = (abs(x - x0) < 0.002 or abs(x - x1) < 0.002) and y0 - 0.002 <= y <= y1 + 0.002 or (
                    abs(y - y0) < 0.002 or abs(y - y1) < 0.002) and x0 - 0.002 <= x <= x1 + 0.002
                assert on, (o["openingId"], key)
    for i, a in enumerate(record["objects"]):
        x0, y0, x1, y1 = rooms[a["room"]]
        assert x0 - 0.002 <= a["box"][0] and a["box"][2] <= x1 + 0.002 and y0 - 0.002 <= a["box"][1] and a["box"][3] <= y1 + 0.002
        for b in record["objects"][i + 1:]:
            if a["room"] == b["room"] and min(a["z"][1], b["z"][1]) - max(a["z"][0], b["z"][0]) > 0.02:
                assert apart(a["box"], b["box"]), (a["objectId"], b["objectId"])


def test_a_worked_out_room_gives_way_to_the_others_and_a_stated_one_never_does():
    size = {"basis": "stated", "quote": "It rained.", "paragraph": "P0002"}
    given = {"rooms": [room("L_A", "hall", 6, 4, **size), room("L_B", "kitchen", 5, 5, **size), room("L_C", "store", 5, 5)],
             "openings": [door("c", "L_A", "L_C", "N", 0.2), door("b", "L_A", "L_B", "N", 0.85)]}
    places = [{"id": k, "name": k, "notes": [], "refs": []} for k in ("L_A", "L_B", "L_C")]
    record, notes = pp.to_world(plan_of(given, places))
    sound(record)
    rooms = boxes(record)
    assert rooms["L_B"][2] - rooms["L_B"][0] == pytest.approx(5) and "smaller:L_B" not in notes
    assert {o["openingId"] for o in record["openings"]} == {"b", "c"}


def test_a_worked_out_room_placed_first_is_moved_for_a_stated_one():
    size = {"basis": "stated", "quote": "It rained.", "paragraph": "P0002"}
    # L_D is stated and joined to the guessed X_H; the guessed X_G was put where L_D must go
    given = {"rooms": [room("L_A", "hall", 4, 4, **size), room("X_H", "passage", 4, 1.5), room("X_G", "store", 8, 8),
                       room("L_D", "big room", 9, 9, **size)],
             "openings": [door("h", "L_A", "X_H", "N", 0.5), door("g", "X_H", "X_G", "N", 0.5),
                          door("d", "X_H", "L_D", "N", 0.2)]}
    places = [{"id": k, "name": k, "notes": [], "refs": []} for k in ("L_A", "L_D")]
    record, notes = pp.to_world(plan_of(given, places))
    sound(record)
    rooms = boxes(record)
    assert rooms["L_D"][2] - rooms["L_D"][0] == pytest.approx(9)
    assert "apart:L_D" not in notes and "d" in {o["openingId"] for o in record["openings"]}


def test_things_do_not_stand_in_each_other_nor_before_a_door():
    given = reply()
    given["rooms"][0]["things"] = [
        thing("wardrobe", "S", 0.25, 1.2, 0.6, 2.0), thing("bed", "N", 0.5, 2.0, 1.4, 0.5),
        thing("shelf", "N", 0.5, 1.0, 0.4, 1.8), thing("lamp", "N", 0.5, 0.2, 0.2, 0.3, 1.9, category="light")]
    record, _ = world(plan_of(given))
    sound(record)
    assert len(record["objects"]) == 4 + 2 - 0
    wardrobe = next(o for o in record["objects"] if o["objectId"] == "wardrobe")
    (x0, _), (x1, _) = record["openings"][0]["span"]
    assert wardrobe["box"][2] <= x0 + 0.01 or wardrobe["box"][0] >= x1 - 0.01 or wardrobe["box"][1] >= 0.69


def test_a_guess_with_no_room_is_left_out_and_a_stated_thing_never_is():
    given = reply()
    quoted = {"basis": "stated", "quote": "narrow wooden bed", "paragraph": "P0001"}
    given["rooms"][0]["size"] = {"w": 2.0, "d": 2.0, "h": 2.4}
    given["rooms"][0]["things"] = [thing(f"box {n}", "N", 0.5, 2.0, 1.9, 2.0) for n in range(3)] + [
        thing("bed", "N", 0.5, 2.0, 1.9, 2.0, **quoted)]
    record, notes = world(plan_of(given))
    assert "bed" in {o["objectId"] for o in record["objects"]} and wm.validate(record) == []
    assert any(n.startswith("no_room:box") for n in notes)


def test_two_doors_between_the_same_rooms_and_a_loop_of_three():
    places = [{"id": k, "name": k, "notes": [], "refs": []} for k in ("L_A", "L_B", "L_C")]
    given = {"rooms": [room("L_A", "a", 6, 4), room("L_B", "b", 6, 3), room("L_C", "c", 3, 7)],
             "openings": [door("one", "L_A", "L_B", "N", 0.2), door("two", "L_A", "L_B", "N", 0.8),
                          door("ac", "L_A", "L_C", "E", 0.5), door("bc", "L_B", "L_C", "E", 0.5)]}
    record, notes = pp.to_world(plan_of(given, places))
    sound(record)
    made = {o["openingId"] for o in record["openings"]}
    assert {"one", "two", "ac"} <= made and ("bc" in made or "not_joined:bc" in notes)
    one, two = (next(o for o in record["openings"] if o["openingId"] == k) for k in ("one", "two"))
    assert one["span"] != two["span"]


@pytest.mark.parametrize("wall,hinge,low", [("N", "left", True), ("S", "left", False), ("E", "left", False),
                                            ("W", "left", True), ("N", "right", False), ("S", "right", True)])
def test_the_hinge_side_is_read_facing_the_wall_from_inside(wall, hinge, low):
    given = reply()
    given["rooms"][0]["things"], given["openings"] = [], [door("front", HOME, HALL, wall, 0.3, hinge=hinge)]
    (o,) = world(plan_of(given))[0]["openings"]
    assert o["hinge"] == o["span"][0 if low else 1]


def test_any_plan_is_a_place_that_holds_together():
    """Random plans (seeded): always a usable record, nothing inside anything else when nothing had to give way."""
    rng = random.Random(7)
    for _ in range(60):
        keys = ["L_A", "L_B", "L_C", "X_D"][: rng.randint(1, 4)]
        rooms = [room(k, k.lower(), rng.uniform(1.2, 9), rng.uniform(1.2, 9), [
            thing(f"{k} t{n}", rng.choice([*pp.WALLS, "middle"]), rng.random(), rng.uniform(0.2, 2), rng.uniform(0.1, 1),
                  rng.uniform(0.2, 2), rng.choice([0, 0, 1.0])) for n in range(rng.randint(0, 7))],
            basis="guess") for k in keys]
        openings = [door(f"o{n}", keys[rng.randrange(n)], keys[n], rng.choice(pp.WALLS), rng.random(),
                         rng.choice(["left", "right"])) for n in range(1, len(keys))]
        places = [{"id": k, "name": k, "notes": [], "refs": []} for k in keys if k != "X_D"]
        record, notes = pp.to_world(plan_of({"rooms": rooms, "openings": openings}, places))
        assert wm.validate(record) == []
        if not any(n.startswith(("no_room", "apart")) for n in notes):
            sound(record)


def test_outdoor_places_have_a_height_and_their_own_words():
    given = reply()
    given["rooms"][0].update(kind="outdoor", size={"w": 8, "d": 8, "h": 0}, label={"ko": "", "en": "back yard"})
    record, _ = world(plan_of(given))
    assert record["rooms"][0]["kind"] == "outdoor" and wm.validate(record) == []
    words = wm.world_block(record, shot(record, "CE", "entry", "entry"))
    assert "keep it plain (ground and sky)" in words and "Nothing else stands there" in words


# --- where people stand -------------------------------------------------------------------------------------------------


def test_every_room_has_a_spot_at_each_door_and_its_middle_and_none_is_inside_a_thing():
    record, _ = world()
    for key in (HOME, HALL):
        assert any(z["room"] == key for z in record["zones"])
    for z in record["zones"]:
        assert not any(o["box"][0] < z["at"][0] < o["box"][2] and o["box"][1] < z["at"][1] < o["box"][3]
                       for o in record["objects"] if o["z"][0] < 1.2)
    assert wm.resolve_zone(record, "nobody_knows", "corridor outside")["room"] == HALL
    given = reply()
    given["rooms"][0]["spots"].append({"id": "bed spot", "label": "bed", "near": "bed", "words": ["on bed"]})
    bed = next(z for z in world(plan_of(given))[0]["zones"] if z["zoneId"] == "bed_spot")
    assert bed["lying"] == [0.6, 4.0]


def test_words_that_name_two_rooms_name_neither():
    given = reply()
    given["rooms"][1]["spots"] = [{"id": "o", "label": "end of the corridor", "near": "E", "words": ["entry"]}]
    record, _ = world(plan_of(given))
    assert wm.resolve_zone(record, None, "entry") is None
    assert wm.resolve_zone(record, "entry", None)["room"] == HOME


# --- storage ------------------------------------------------------------------------------------------------------------


def nested(value, inside=False):
    if isinstance(value, dict):
        return any(nested(v) for v in value.values())
    if isinstance(value, list):
        return inside or any(nested(v, True) for v in value)
    return False


def test_what_is_stored_has_no_list_in_a_list_and_comes_back_whole():
    record, _ = world()
    assert nested(record) and not nested(pp.packed(record))
    assert pp.unpacked(json.loads(json.dumps(pp.packed(record)))) == json.loads(json.dumps(record))
    measured = {"schema": wm.SCHEMA, "rooms": []}
    assert pp.unpacked(measured) is measured and pp.unpacked(None) is None


# --- the person's corrections -------------------------------------------------------------------------------------------


def test_what_the_person_decides_outlives_the_next_run():
    plan = pp.change(plan_of(), "edit", room=HOME, target="desk", values={"where": "left", "look": "black steel desk"})
    plan = pp.change(plan, "remove", room=HOME, target="shoe_cabinet")
    plan = pp.change(plan, "add", room=HOME, values={"label": {"ko": "거울", "en": "mirror"}, "where": "door"})
    plan = pp.change(plan, "edit", room=HOME, target="front", values={"opens": "in"})
    home = plan["rooms"][0]
    assert {t["id"]: (t["wall"], t["basis"]) for t in home["things"]} == {
        "bed": ("W", "stated"), "desk": ("W", "user"), "mirror": ("S", "user")}
    assert (plan["openings"][0]["opens_into"], plan["openings"][0]["basis"]) == (HOME, "user")
    again = pp.merge(plan, plan_of())
    assert {t["id"] for t in again["rooms"][0]["things"]} == {"bed", "desk", "mirror"}
    assert next(t for t in again["rooms"][0]["things"] if t["id"] == "desk")["look"] == "black steel desk"
    assert [o["opens_into"] for o in again["openings"]] == [HOME]
    assert pp.decided(plan)["removed"] == ["shoe cabinet"]
    assert pp.merge(None, plan) is plan


def test_a_new_name_replaces_the_old_one_in_both_languages():
    plan = pp.change(plan_of(), "edit", room=HOME, target="desk", values={"label": {"ko": "책장", "en": ""}})
    assert next(t for t in plan["rooms"][0]["things"] if t["id"] == "desk")["label"] == {"ko": "책장", "en": "책장"}


@pytest.mark.parametrize("op,kwargs,code", [
    ("edit", {"room": HOME, "target": "nothing"}, "not_found"), ("remove", {"target": "nothing"}, "not_found"),
    ("add", {"room": "L_NOWHERE", "values": {"label": {"en": "x"}}}, "no_place"),
    ("add", {"room": HOME, "values": {"label": {"en": " "}}}, "no_name"),
    ("edit", {"room": HOME, "target": "desk", "values": {"label": {"ko": "", "en": ""}}}, "no_name")])
def test_a_change_that_cannot_be_made_says_why(op, kwargs, code):
    with pytest.raises(pp.ChangeRefused) as refused:
        pp.change(plan_of(), op, **kwargs)
    assert refused.value.code == code


# --- links, problems, digests -------------------------------------------------------------------------------------------


def test_places_are_linked_straight_or_through_a_space_the_script_does_not_name():
    places = [{"id": k, "name": k, "notes": [], "refs": []} for k in ("L_A", "L_B", "L_C")]
    given = {"rooms": [room("L_A", "a", 3, 3), room("L_B", "b", 3, 3), room("L_C", "c", 3, 3), room(HALL, "corridor", 9, 1.5)],
             "openings": [door("a", "L_A", HALL, "S", 0.5), door("b", "L_B", HALL, "S", 0.5), door("c", "L_B", "L_C", "N", 0.5)]}
    plan = plan_of(given, places)
    assert pp.links_of(plan) == {"L_A": ["L_B"], "L_B": ["L_A", "L_C"], "L_C": ["L_B"]}
    wrong = pp.plan_problems(plan, {"L_A": ["L_C", "L_B"]})
    assert [w for w in wrong if "opens onto" in w] == ["L_A opens onto L_C: give the opening between them, or the X_ space they share"]


def test_a_link_the_person_changed_is_theirs():
    assert pp.links_are_ours({}) and pp.links_are_ours({"connectedTo": ["L_B"], "connectedToPlan": ["L_B"]})
    assert not pp.links_are_ours({"connectedTo": ["L_B"]})
    assert not pp.links_are_ours({"connectedTo": [], "connectedToPlan": ["L_B"]})  # removed: stays removed


def test_the_places_and_their_scenes_come_from_the_script():
    script = {"scenes": [{"scene_id": "SC1", "location_ref": "L_A", "time_context": "night", "purpose": "meet",
                          "beats": [{"text": "She opens the door."}]}, {"scene_id": "SC2", "location_ref": "L_B", "beats": []}]}
    pack = {"locations": [{"location_id": "L_A", "source_refs": ["P0001"], "facts": "a studio"},
                          {"location_id": "L_UNUSED", "source_refs": [], "facts": "-"}]}
    glossary = [{"name": "Narin's studio", "variants": [{"id": "L_A", "description": "small"}]}]
    places = pp.places_of(glossary, pack, script)
    assert [(p["id"], p["name"], p["notes"], p["refs"]) for p in places] == [
        ("L_A", "Narin's studio", ["a studio", "small"], ["P0001"]), ("L_B", "L_B", [], [])]
    sent = pp.payload(places, STORY, script=script, links={"L_A": ["L_B"]}, heights={"C": 1.6})
    assert sent["scenes"][0]["what_happens"] == ["meet", "She opens the door."]
    assert sent["places"][0]["opens_onto"] == ["L_B"] and sent["story"] == STORY
    before = pp.input_digests(places, script, {})
    script["scenes"][1]["beats"] = [{"text": "It rains."}]
    after = pp.input_digests(places, script, {})
    assert before["L_A"] == after["L_A"] and before["L_B"] != after["L_B"]


# --- pictures -----------------------------------------------------------------------------------------------------------


def test_two_pictures_of_each_room_looking_in_and_back_at_the_door():
    record, _ = world()
    order = pp.picture_order(record)
    assert [(p["pictureId"], p["look"]) for p in order] == [
        (f"{HOME}:in", None), (f"{HOME}:back", f"{HOME}:in"), (f"{HALL}:back", f"{HOME}:back"), (f"{HALL}:in", f"{HALL}:back")]
    seen = {}
    for p in order:
        view = posed.plan(record, p["room"], pp.poses(record, p["room"])[p["view"]])
        seen[p["pictureId"]] = set(pp.crops_of(record, view, (1280, 720)))
    assert "front" not in seen[f"{HOME}:in"] and {"bed", "desk"} <= seen[f"{HOME}:in"]
    assert "front" in seen[f"{HOME}:back"] and "front" in seen[f"{HALL}:back"] and "meter_box" in seen[f"{HALL}:in"]


def test_a_narrow_corridor_is_shown_whole_the_wall_behind_taken_away_with_what_is_past_it():
    given = reply()
    given["rooms"][1]["size"].update(d=1.4, w=6.0)
    record, _ = world(plan_of(given))
    cameras = pp.poses(record, HALL)
    for name, wanted in (("back", "front"), ("in", "meter_box")):
        assert "back" not in posed.plan(record, HALL, cameras[name])["pose"]  # the place gate's own views stay as they were
        view = posed.plan(record, HALL, cameras[name], film_set=True)
        assert view["pose"]["filmSet"] is True and view["pose"]["back"] > 1.5
        assert (HOME in [r["roomId"] for r in view["stage"]["rooms"]]) is (name == "back")  # behind the camera only for "in"
        box = next(i["box"] for i in view["view"]["items"] if i["id"] == wanted)
        assert 0.0 <= box["u0"] and box["u1"] <= 1.0 and box["v0"] >= 0.0  # the whole of it, not a bare surface
        stage, camera = posed.drawn_from(record, HALL, view["pose"])  # a stored picture is read as it was drawn
        assert camera == {k: v for k, v in view["camera"].items() if k != "room"} and stage == view["stage"]
    assert "filmSet" not in posed.plan(record, HOME, pp.poses(record, HOME)["in"], film_set=True)["pose"]  # deep enough


def test_the_camera_steps_aside_from_a_wardrobe_that_would_hide_the_room():
    given = reply()
    given["rooms"][0]["size"].update(w=4.4, d=4.4)
    given["openings"][0]["along"] = 0.85
    given["rooms"][0]["things"] = [thing("wardrobe", "W", 0.25, 1.2, 0.6, 2.1), thing("bed", "N", 0.8, 1.2, 2.0, 0.5),
                                   thing("window", "E", 0.5, 1.6, 0.1, 1.2, floor=0.9, category="window")]
    record, _ = world(plan_of(given))
    pose = pp.poses(record, HOME)["in"]
    assert pose["x"] > max(p[0] for p in record["openings"][0]["span"]) + 0.3
    seen = {i["id"]: i["box"] for i in posed.plan(record, HOME, pose, film_set=True)["view"]["items"]}
    assert "bed" in seen and "window" in seen


def test_an_outdoor_place_is_drawn_as_open_ground_and_sky():
    import io

    from PIL import Image

    given = reply()
    given["rooms"][0].update(kind="outdoor", size={"w": 14, "d": 14, "h": 0}, label={"ko": "", "en": "field"}, things=[])
    record, _ = world(plan_of(given))
    record["openings"] = []
    record["rooms"], record["objects"] = record["rooms"][:1], []
    view = posed.plan(record, HOME, pp.poses(record, HOME)["in"], film_set=True)
    with Image.open(io.BytesIO(posed.guide(record, view))) as image:
        colours = {image.convert("RGB").getpixel((640, y)) for y in range(5, 715)}
    assert len(colours) == 3  # the sky, the ground and the line between
    words = posed.prompt(record, view)
    assert "only open ground and sky" in words and "It is outdoors" in words and "ceiling" not in words


def test_both_sides_of_a_door_are_told_how_it_looks():
    given = reply()
    given["openings"][0]["look"], sides = "dark grey steel, a keypad", []
    record, _ = world(plan_of(given))
    for key in (HOME, HALL):
        view = posed.plan(record, key, pp.poses(record, key)["back"], film_set=True)
        words = posed.prompt(record, view)
        assert "(a door, closed; dark grey steel, a keypad; its handle is on the " in words
        sides.append("its handle is on the LEFT" in words)
    assert sides[0] != sides[1]  # one door, seen from its two sides


def drawn(record, view="in"):
    pose = pp.poses(record, HOME)[view]
    return {"pictureId": f"{HOME}:{view}", "room": HOME, "view": view, "imageRef": "https://x/a.png", "pose": pose,
            "size": [1280, 720], "crops": {"bed": [1, 2, 3, 4]}, "layoutDigest": pp.layout_digest(record)}


def test_a_picture_of_another_layout_is_only_a_look():
    record, _ = world()
    record["pictures"] = [drawn(record)]
    moved, _ = world(pp.change(plan_of(), "remove", room=HOME, target="desk"))
    (pic,) = pp.carry_pictures(record, moved)
    assert pic["lookOnly"] is True and pic["crops"] == {}
    (back,) = pp.carry_pictures({"pictures": [pic]}, record)  # the list is as it was again: so is the picture
    assert "lookOnly" not in back and back["crops"] == {"bed": [1, 2, 3, 4]}
    shown = {p["place"]: p for p in pp.summary({**moved, "pictures": [pic]})}[HOME]["pictures"]
    assert [(p["view"], p["outOfDate"]) for p in shown] == [("in", True), ("back", False)]


def test_who_decided_a_thing_does_not_put_its_pictures_out_of_date():
    record, _ = world()
    other = copy.deepcopy(record)
    other["objects"][0]["source"] = {"basis": "user", "quote": "", "paragraph": ""}
    assert pp.layout_digest(record) == pp.layout_digest(other)


# --- for the page and for directing -------------------------------------------------------------------------------------


def test_the_page_is_told_walls_as_one_comes_in_and_never_a_number():
    record, _ = world()
    home, hall = pp.summary(record)
    assert {t["id"]: t["where"] for t in home["things"]} == {"bed": "left", "desk": "far", "shoe_cabinet": "door"}
    assert home["opensOnto"][0]["opens"] == "out" and hall["opensOnto"][0]["opens"] == "in" and hall["workedOut"]
    assert home["opensOnto"][0]["toLabel"]["en"] == "corridor"


def test_directing_is_told_names_and_places_in_words():
    record, _ = world()
    told = pp.for_staging(record, HOME)
    assert [r["room_id"] for r in told["rooms"]] == [HOME, HALL]
    assert told["openings"] == [{"opening_id": "front", "name": "front door", "kind": "door", "joins": [HOME, HALL],
                                 "opens_into": HALL}]
    assert {"zone_id": "entry", "description": "entry"} in told["rooms"][0]["spots"]
    assert "spots" not in pp.for_staging(record, HOME, short=True)["rooms"][0]
