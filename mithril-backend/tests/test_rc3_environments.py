"""RC4: the Background Bible's shared helpers (classification, room types, place-record objects and zones)."""
# ruff: noqa: RUF001

import pytest

from app.core import rc3_environments as env

# --- classification and mapping ------------------------------------------------------------


@pytest.mark.parametrize("text,category", [
    ("air conditioner", "fixture"), ("에어컨", "fixture"), ("desk lamp", "functional"),
    ("built-in wardrobe", "fixture"), ("window with curtains", "structural"), ("현관문", "structural"),
    ("책상", "furniture"), ("문서 더미", "unclassified"), ("a framed painting", "decor"), ("coffee cup", "prop"),
])
def test_objects_are_classified_by_their_words(text, category):
    assert env.classify(text) == category


def test_room_types_check_the_specific_kind_first():
    assert env.room_type("나린의 주방") == "kitchen"
    assert env.room_type("나린의 자취방") == "bedroom"
    assert env.room_type("Narin's studio apartment", "a bedroom with a desk") == "bedroom"
    assert env.room_type("꿈속 들판") == "nature"
    assert env.room_type("somewhere") == "unknown"


RECORD = {
    "elements": [
        {"element": "single bed", "identity": "white metal frame", "wall": "right"},
        {"element": "desk", "identity": "oak desk", "wall": "far"},
        {"element": "window", "identity": "sliding window, white frame", "wall": "far"},
        {"element": "desk", "identity": "a second desk", "wall": "left"},
        {"element": "책", "identity": "", "wall": None},
    ],
    "zones": {"by the bed": "right", "at the desk": "far"},
    "light": "warm lamp light",
}


def test_record_elements_become_objects_against_compass_walls_with_no_coordinates():
    objects = env.objects_from_record(RECORD)
    assert [(o["objectId"], o["category"], o["against"], o["order"]) for o in objects] == [
        ("obj_single_bed", "furniture", "E", 1), ("obj_desk", "furniture", "N", 1),
        ("obj_window", "structural", "N", 2), ("obj_desk_2", "furniture", "W", 1),
        (env.stable_id("obj", "책"), "prop", None, None),
    ]
    bed = objects[0]
    assert (bed["position"], bed["size"], bed["confidence"], bed["permanence"], bed["continuityEssential"]) == (
        None, None, "inferred", "movable", True)
    assert objects[-1]["permanence"] == "temporary" and objects[-1]["continuityEssential"] is False
    zones = env.zones_from_record(RECORD)
    assert [(z["label"], z["wall"], z["polygon"]) for z in zones] == [("by the bed", "E", None), ("at the desk", "N", None)]
