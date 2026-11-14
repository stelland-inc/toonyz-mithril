"""RC4: the Background Bible's pure data model, inventory, ranking, draft reconstruction and shadow place.
Nothing here is wired into production; the service and worker hook are parked for E1."""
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


BACKGROUND = {
    "id": "bg1", "name": "나린의 자취방", "description": "a small bedroom",
    "angles": [
        {"angle": "medium", "imageRef": "https://cdn/m.png"},
        {"angle": "view:bed wall", "rc3View": True, "faces": "right", "imageRef": "https://cdn/v.png", "description": "bed"},
        {"angle": "Rear", "imageRef": "https://cdn/rear.png"},
        {"angle": "Front", "imageRef": ""},
    ],
}


def test_views_get_a_conventional_pose_from_the_wall_they_face():
    views = env.views_from_background(BACKGROUND, "p1")
    assert [(v["role"], v["faces"], (v["cameraPose"] or {}).get("standsAt"), (v["cameraPose"] or {}).get("yaw"),
             v["checkStatus"]) for v in views] == [
        ("master", "N", "S", 0, "unchecked"), ("plate", "E", "W", 90, "unchecked"), ("angle", None, None, None, "unregistered"),
    ]


# --- M1 inventory and M2 ranking -----------------------------------------------------------


def projects():
    return [
        {"projectId": "ep1", "entries": [{"id": "L_STUDIO", "type": "LOCATION", "name": "나린의 자취방"}],
         "backgrounds": [BACKGROUND, {"id": "bg_free", "name": "loose", "angles": []}],
         "records": {"bg1": RECORD}, "scenes": ["L_STUDIO", "L_STUDIO", "L_DREAM"]},
        {"projectId": "ep2", "entries": [{"id": "L_FLAT", "type": "LOCATION", "name": "나린의 집"}],
         "backgrounds": [{"id": "bg2", "matchedLocationId": "L_FLAT", "name": "flat", "angles": [{"angle": "medium", "imageRef": "x"}]}],
         "records": {}, "scenes": ["L_FLAT"]},
    ]


KEYS = {"ep1": {"L_STUDIO": "L:narin_home", "L_DREAM": "L:dream"}, "ep2": {"L_FLAT": "L:narin_home"}}


def test_inventory_groups_by_series_identity_and_accounts_for_every_background():
    data = projects()
    data[0]["backgrounds"][0] = {**BACKGROUND, "matchedLocationId": "L_STUDIO"}
    inv = env.inventory(data, KEYS)
    home = inv["places"]["L:narin_home"]
    assert home["episodes"] == ["ep1", "ep2"] and home["scenesByEpisode"] == {"ep1": 2, "ep2": 1}
    assert home["locationIds"] == {"ep1": ["L_STUDIO"], "ep2": ["L_FLAT"]}
    assert [b["backgroundId"] for b in home["backgrounds"]] == ["bg1", "bg2"]
    assert inv["places"]["L:dream"]["backgrounds"] == []
    assert [u["backgroundId"] for u in inv["unlinked"]] == ["bg_free"]
    ranking = env.rank(inv)
    assert [(r["placeKey"], r["rank"], r["reuseCount"], r["recurring"]) for r in ranking] == [
        ("L:narin_home", 1, 6, True), ("L:dream", 2, 1, False),
    ]
    # The threshold is configurable (T2).
    assert env.rank(inv, {"episodes": 3, "scenesInEpisode": 5})[0]["recurring"] is False


def test_without_a_series_the_glossary_id_is_the_place():
    inv = env.inventory(projects()[1:], {})
    assert list(inv["places"]) == ["L_FLAT"]


# --- M3 draft reconstruction ---------------------------------------------------------------


def test_a_place_becomes_a_draft_environment_and_room_with_inferred_layout():
    data = projects()
    data[0]["backgrounds"][0] = {**BACKGROUND, "matchedLocationId": "L_STUDIO"}
    inv = env.inventory(data, KEYS)
    row = env.rank(inv)[0]
    backgrounds = {(p["projectId"], d["id"]): d for p in data for d in p["backgrounds"]}
    records = {("ep1", "bg1"): RECORD}
    draft = env.reconstruct(inv["places"]["L:narin_home"], row, backgrounds, records, "uid", "now")
    e, item = draft["environment"], draft["rooms"][0]
    assert (e["envId"], e["kind"], e["setting"], e["approval"]["state"], e["recurring"]) == (
        "env_l_narin_home", "residence", "interior", "draft", True)
    assert e["placeIds"] == ["L_FLAT", "L_STUDIO"] and e["migration"]["state"] == "reconstructed"
    room, version, views = item["room"], item["version"], item["views"]
    assert room["roomType"] == "bedroom" and [b["role"] for b in room["backgrounds"]] == ["master", "candidate"]
    assert version["coverage"] == {"N": "drafted", "E": "drafted", "S": "uncovered", "W": "uncovered"}
    assert version["shape"] == {"type": "unknown"} and len(version["objects"]) == 5
    assert [v.get("identityReview") is not None for v in views] == [False, False, False, True]
    assert "rc3Places:ep1/bg1" in e["migration"]["source"]


def test_a_place_with_no_drawn_background_is_not_drafted():
    inv = env.inventory(projects(), KEYS)
    draft = env.reconstruct(inv["places"]["L:dream"], {"rank": 2}, {}, {}, "uid", "now")
    assert draft == {"environment": None, "rooms": [], "reason": "no drawn background"}


def test_the_shadow_place_says_which_binding_production_would_use():
    assert env.shadow_place(None, None, None)["binding"] == "none"
    assert env.shadow_place("bg1", None, None)["binding"] == "legacy"
    draft = env.shadow_place("bg1", {"envId": "e", "roomId": "r"}, {"approval": {"state": "draft"}})
    assert (draft["binding"], draft["roomId"], draft["placeUnapproved"]) == ("legacy", "r", True)
    approved = env.shadow_place("bg1", {"envId": "e", "roomId": "r"}, {"approval": {"state": "approved"}})
    assert (approved["binding"], approved["placeUnapproved"]) == ("bible", False)
