"""RC4 E2-4: the owner's wall-order edit of a room's objects (pure; E2-D6, E2-4 Q5-Q8, Q10, Q12).

Synthetic fixture: the design's shared fixture F1, Host's flat (§15.1), at the qualitative level.
"""

import copy

import pytest

from app.core import rc3_bible_layout as layout
from app.core.rc3_bible_bindings import BindingError

OWNER = "owner:u1"


def obj(oid, name, category, wall, order, essential=True, permanence=None):
    return {"objectId": oid, "name": name, "category": category, "description": name,
            "permanence": permanence or {"structural": "fixed", "fixture": "fixed"}.get(category, "movable"),
            "against": wall, "order": order, "position": None, "size": None, "yaw": None,
            "continuityEssential": essential, "confidence": "inferred", "source": "rc3Places", "evidenceGroup": "A"}


def base():
    return {
        "version": 2, "basedOn": 1, "kind": "master_selection", "reason": "master selected: group A",
        "approval": {"state": "approved"}, "approvedBy": OWNER, "reviewChecklist": {"version": 2},
        "shape": {"type": "unknown"}, "walkable": None, "look": {"light": "window N"},
        "walls": [{"wallId": w, "finish": None, "seenFrom": []} for w in "NESW"],
        "coverage": {"N": "drafted", "E": "uncovered", "S": "uncovered", "W": "drafted"},
        "objects": [
            obj("obj_window", "window", "structural", "N", 1),
            obj("obj_desk", "desk", "furniture", "N", 2),
            obj("obj_door", "door", "structural", "N", 3),
            obj("obj_bed", "bed", "furniture", "E", 1),
            obj("obj_lamp", "lamp", "functional", "E", 2, essential=False),
            obj("obj_ceiling_light", "ceiling light", "fixture", None, None),
        ],
        "zones": [
            {"zoneId": "z_door", "anchors": ["obj_door"], "wall": "N", "boundary": True, "connection": None},
            {"zoneId": "z_bed", "anchors": ["obj_bed"], "wall": "E"},
            {"zoneId": "z_open_floor", "anchors": [], "wall": None},
        ],
        "otherEvidence": {"B": {"objects": [obj("obj_sofa", "sofa", "furniture", "S", 1)], "zones": []}},
    }


def as_edit(version):
    """The edit that keeps every object as it is (what the editor starts from)."""
    return [{"objectId": o["objectId"], "against": o["against"], "order": o["order"], "permanence": o["permanence"],
             "continuityEssential": o["continuityEssential"]} for o in version["objects"]]


def edited(change):
    items = as_edit(base())
    change(items)
    return items


def by_id(objects):
    return {o["objectId"]: o for o in objects}


def compose(items, kind="correction", versions=None):
    b = base()
    return layout.compose_version(b, items, versions if versions is not None else [b], kind=kind, reason="fix",
                                  by=OWNER, number=3)


# --- what an edit can do ----------------------------------------------------------------------------------------------


def test_reordering_marks_only_the_object_the_owner_moved_not_the_one_renumbered():
    def move_desk_up(items):  # the editor's "move desk up": desk moved by the owner, window renumbered
        d = next(i for i in items if i["objectId"] == "obj_desk")
        w = next(i for i in items if i["objectId"] == "obj_window")
        d["order"], d["moved"], w["order"] = 1, True, 2

    v = compose(edited(move_desk_up))
    objs = by_id(v["objects"])
    assert (objs["obj_desk"]["order"], objs["obj_window"]["order"]) == (1, 2)
    assert (objs["obj_desk"]["confidence"], objs["obj_desk"]["source"]) == ("measured", "owner:u1 v3")
    # Q8: renumbered, not modified by the owner: confidence and source stay as they were.
    assert (objs["obj_window"]["confidence"], objs["obj_window"]["source"]) == ("inferred", "rc3Places")
    assert objs["obj_door"]["confidence"] == "inferred"
    assert "moved" not in objs["obj_desk"]  # the hint is never stored
    # The change list stays factual: both orders changed.
    assert {(c["objectId"], c["change"]) for c in v["changes"]} == {("obj_desk", "reordered"), ("obj_window", "reordered")}


def test_an_order_change_without_the_moved_hint_marks_nothing():
    def swap(items):
        next(i for i in items if i["objectId"] == "obj_desk")["order"] = 1
        next(i for i in items if i["objectId"] == "obj_window")["order"] = 2

    objs = by_id(compose(edited(swap))["objects"])
    assert {objs[k]["confidence"] for k in ("obj_desk", "obj_window")} == {"inferred"}


def test_objects_renumbered_by_a_removal_or_a_wall_move_keep_their_confidence():
    def remove_desk(items):  # door renumbered 3 -> 2
        items[:] = [i for i in items if i["objectId"] != "obj_desk"]
        next(i for i in items if i["objectId"] == "obj_door")["order"] = 2

    door = by_id(compose(edited(remove_desk))["objects"])["obj_door"]
    assert (door["order"], door["confidence"], door["source"]) == (2, "inferred", "rc3Places")

    def desk_to_s(items):  # the desk changes wall (owner-changed); the door is renumbered 3 -> 2
        next(i for i in items if i["objectId"] == "obj_desk").update(against="S", order=1, moved=True)
        next(i for i in items if i["objectId"] == "obj_door")["order"] = 2

    objs = by_id(compose(edited(desk_to_s))["objects"])
    assert objs["obj_desk"]["confidence"] == "measured" and objs["obj_door"]["confidence"] == "inferred"


def test_a_moved_hint_without_an_order_change_marks_nothing_and_must_be_a_boolean():
    def flag_only(items):
        next(i for i in items if i["objectId"] == "obj_lamp")["continuityEssential"] = True
        next(i for i in items if i["objectId"] == "obj_bed")["moved"] = True  # moved, but its order did not change

    objs = by_id(compose(edited(flag_only))["objects"])
    assert objs["obj_lamp"]["confidence"] == "measured" and objs["obj_bed"]["confidence"] == "inferred"
    with pytest.raises(BindingError, match="OBJECT_FIELD"):
        compose(edited(lambda items: items[0].update(moved="yes", order=2) or items[1].update(order=1)))


def test_moving_an_object_between_walls_needs_both_walls_numbered_1_to_k():
    def move_lamp_to_n(items):
        lamp = next(i for i in items if i["objectId"] == "obj_lamp")
        lamp["against"], lamp["order"] = "N", 4

    v = compose(edited(move_lamp_to_n))
    lamp = by_id(v["objects"])["obj_lamp"]
    assert (lamp["against"], lamp["order"]) == ("N", 4)
    assert {"objectId": "obj_lamp", "change": "moved", "from": "E", "to": "N"} in v["changes"]

    def gap(items):
        next(i for i in items if i["objectId"] == "obj_lamp")["order"] = 3  # E would be 1, 3

    with pytest.raises(BindingError, match="OBJECT_ORDER"):
        compose(edited(gap))


def test_adding_an_object_makes_a_fresh_id_with_defaults_from_its_category():
    def add(items):
        items.append({"name": "desk", "category": "furniture", "against": "S", "order": 1})
        items.append({"name": "Plant pot", "category": "decor", "against": None, "order": None, "description": "a fern"})

    v = compose(edited(add), versions=[base(), {"objects": [{"objectId": "obj_desk_2"}]}])
    added = [o for o in v["objects"] if o["objectId"] not in by_id(base()["objects"])]
    ids = sorted(o["objectId"] for o in added)
    assert ids == ["obj_desk_3", "obj_plant_pot"]  # obj_desk and obj_desk_2 were used before: never reused (Q6)
    desk = by_id(added)["obj_desk_3"]
    assert (desk["permanence"], desk["continuityEssential"], desk["confidence"], desk["evidenceGroup"]) == (
        "movable", True, "measured", None)
    plant = by_id(added)["obj_plant_pot"]
    assert (plant["permanence"], plant["continuityEssential"], plant["description"]) == ("movable", False, "a fern")
    assert all(plant[k] is None for k in ("position", "size", "yaw"))


def test_an_id_from_other_evidence_is_never_reused():
    v = compose(edited(lambda items: items.append({"name": "sofa", "category": "furniture", "against": "S", "order": 1})))
    assert "obj_sofa" not in by_id(v["objects"]) and "obj_sofa_2" in by_id(v["objects"])


def test_removing_an_unanchored_object_and_changing_flags():
    def change(items):
        items[:] = [i for i in items if i["objectId"] != "obj_lamp"]
        bed = next(i for i in items if i["objectId"] == "obj_bed")
        bed["continuityEssential"], bed["permanence"] = False, "fixed"

    v = compose(edited(change))
    assert "obj_lamp" not in by_id(v["objects"])
    assert {(c["objectId"], c["change"]) for c in v["changes"]} == {
        ("obj_lamp", "removed"), ("obj_bed", "essential"), ("obj_bed", "permanence")}


def test_everything_but_the_objects_is_copied_from_the_base():
    b = base()
    v = compose(edited(lambda items: items.__setitem__(4, {**items[4], "continuityEssential": True})), kind="renovation")
    for key in ("shape", "walkable", "look", "walls", "coverage", "zones", "otherEvidence"):
        assert v[key] == b[key]
    assert (v["kind"], v["reason"]) == ("renovation", "fix")
    for gone in ("version", "basedOn", "approval", "approvedBy", "reviewChecklist"):
        assert gone not in v
    assert b == base()  # the base is not mutated


# --- refusals ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("change,code", [
    (lambda items: items.__setitem__(slice(None), [i for i in items if i["objectId"] != "obj_door"]), "OBJECT_ANCHORS_ZONE"),
    (lambda items: next(i for i in items if i["objectId"] == "obj_bed").update(against="S", order=1), "OBJECT_ANCHORS_ZONE"),
    (lambda items: items.append({"objectId": "obj_ghost", "against": "S", "order": 1}), "OBJECT_ID"),
    (lambda items: items.append(dict(items[0])), "OBJECT_ID"),
    (lambda items: items[0].update(name="big window"), "OBJECT_FIELD"),
    (lambda items: items[0].update(category="decor"), "OBJECT_FIELD"),
    (lambda items: items[0].update(position={"x": 1}), "OBJECT_FIELD"),
    (lambda items: items[0].update(permanence="forever"), "OBJECT_FIELD"),
    (lambda items: items[0].update(continuityEssential="yes"), "OBJECT_FIELD"),
    (lambda items: items[0].update(against="X"), "OBJECT_ORDER"),
    (lambda items: items[5].update(order=1), "OBJECT_ORDER"),
    (lambda items: items[0].update(order=0), "OBJECT_ORDER"),
    (lambda items: items.append({"name": " ", "category": "decor", "against": None, "order": None}), "OBJECT_FIELD"),
    (lambda items: items.append({"name": "x" * 81, "category": "decor", "against": None, "order": None}), "OBJECT_FIELD"),
    (lambda items: items.append({"name": "rug", "category": "carpet", "against": None, "order": None}), "OBJECT_FIELD"),
    (lambda items: items.append({"name": "rug", "category": "decor", "against": None, "order": None,
                                 "description": "d" * 301}), "OBJECT_FIELD"),
    (lambda items: items.extend({"name": f"cup {n}", "category": "prop", "against": None, "order": None}
                                for n in range(100)), "OBJECT_LIMIT"),
    (lambda items: None, "NO_CHANGE"),
])
def test_invalid_edits_are_refused(change, code):
    with pytest.raises(BindingError, match=code):
        compose(edited(change))


def test_an_anchored_object_can_still_be_reordered_on_its_wall_and_have_its_flags_changed():
    def change(items):
        door = next(i for i in items if i["objectId"] == "obj_door")
        window = next(i for i in items if i["objectId"] == "obj_window")
        door["order"], window["order"], door["continuityEssential"] = 1, 3, False

    v = compose(edited(change))
    assert by_id(v["objects"])["obj_door"]["order"] == 1


def test_the_objects_must_be_a_list_of_objects():
    for bad in (None, {}, "x", [1]):
        with pytest.raises(BindingError, match="OBJECT_FIELD"):
            compose(bad)


def test_change_list_and_used_ids():
    before = copy.deepcopy(base()["objects"])
    assert layout.object_changes(before, before) == []
    assert layout.used_ids([base()]) >= {"obj_window", "obj_sofa"}
    assert layout.anchored_ids(base()) == {"obj_door", "obj_bed"}
    assert layout.new_object_id("window", {"obj_window"}) == "obj_window_2"
