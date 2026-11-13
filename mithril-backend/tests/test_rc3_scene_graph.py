"""Batch 3, intent rc3-shots-have-no-scene-state: the scene graph engine and STAGING block."""

import copy

from app.core import rc3_scene_graph as sg

NAMES = {"C_NARIN": "Narin", "C_EUNHO": "Eunho", "P_BAG": "her bag", "P_LETTER": "the letter"}
ASSETS = [
    {"asset_id": "CHAR:C_NARIN", "kind": "character", "entity_ref": "C_NARIN"},
    {"asset_id": "CHAR:C_EUNHO", "kind": "character", "entity_ref": "C_EUNHO"},
]


def door_scene(**shot_events):
    """The batch 1 encounter, shortened: Narin opens the front door onto Eunho in the corridor."""
    events = {
        "S03_SH010": [{"verb": "open", "actor": "C_NARIN", "target": "front_door"}],
        "S03_SH020": [],
        "S03_SH030": [],
    }
    events.update(shot_events)
    return {
        "status": "ready",
        "issues": [],
        "scene": {
            "scene_id": "S03_ENCOUNTER",
            "look": {"time_of_day": "morning", "light": "warm sun from the window"},
            "geography": {
                "zones": [
                    {"zone_id": "room", "description": "Narin's small studio apartment"},
                    {"zone_id": "corridor", "description": "the corridor outside the front door"},
                ],
                "openings": [
                    {"opening_id": "front_door", "between": ["room", "corridor"], "description": "the front door"}
                ],
            },
            "entry": {
                "characters": [
                    {
                        "entity_id": "C_NARIN", "present": True, "zone": "room", "posture": "standing",
                        "facing": "front_door", "holding": ["P_BAG"],
                        "outfit": "ivory knit cardigan over a white T-shirt, light-blue jeans", "condition": "",
                    },
                    {
                        "entity_id": "C_EUNHO", "present": True, "zone": "corridor", "posture": "standing",
                        "facing": "front_door", "holding": [],
                        "outfit": "long dark-navy coat with silver cloud embroidery", "condition": "",
                    },
                ],
                "props": [
                    {"prop_id": "P_BAG", "description": "a small crossbody bag", "holder": "C_NARIN", "zone": None, "condition": ""},
                    {"prop_id": "P_LETTER", "description": "a sealed letter", "holder": "C_EUNHO", "zone": None, "condition": ""},
                ],
                "openings": [{"opening_id": "front_door", "state": "closed"}],
            },
            "shots": [
                {
                    "shot_id": "S03_SH010",
                    "camera": {"size": "MS", "angle": "eye", "move": "static", "toward": "front_door"},
                    "in_frame": [{"entity_id": "C_NARIN", "screen": "left", "depth": "fore"}],
                    "events": events["S03_SH010"],
                },
                {
                    "shot_id": "S03_SH020",
                    "camera": {"size": "CU", "angle": "eye", "move": "static", "toward": "C_NARIN"},
                    "in_frame": [
                        {"entity_id": "C_NARIN", "screen": "right", "depth": "fore"},
                        {"entity_id": "C_EUNHO", "screen": "left", "depth": "fore"},
                    ],
                    "events": events["S03_SH020"],
                },
                {
                    "shot_id": "S03_SH030",
                    "camera": {"size": "MCU", "angle": "low", "move": "static", "toward": "C_EUNHO"},
                    "in_frame": [
                        {"entity_id": "C_NARIN", "screen": "right", "depth": "fore"},
                        {"entity_id": "C_EUNHO", "screen": "left", "depth": "mid"},
                    ],
                    "events": events["S03_SH030"],
                },
            ],
        },
    }


SHOTS = ["S03_SH010", "S03_SH020", "S03_SH030"]


def codes(violations, level=None):
    return [v["code"] for v in violations if level is None or v["level"] == level]


def test_a_consistent_scene_has_no_violations_and_states_follow_the_events():
    graph = door_scene()
    states, violations = sg.walk(graph, SHOTS)
    assert violations == []
    assert states[0]["openings"]["front_door"] == "closed"
    assert states[1]["openings"]["front_door"] == "open"  # after S03_SH010
    assert states[-1]["characters"]["C_EUNHO"]["zone"] == "corridor"
    assert sg.check(graph, SHOTS, ASSETS) == []


def test_opening_the_door_again_is_caught():
    # The batch 1 06 prompt for S03_SH020 began "As she opens the door…".
    graph = door_scene(S03_SH020=[{"verb": "open", "actor": "C_NARIN", "target": "front_door"}])
    violations = sg.check(graph, SHOTS, ASSETS)
    assert codes(violations) == ["ALREADY_OPEN"] and violations[0]["shot_id"] == "S03_SH020"


def test_someone_who_left_cannot_be_in_frame_until_they_come_back():
    graph = door_scene(S03_SH020=[{"verb": "exit", "actor": "C_EUNHO"}])
    assert codes(sg.check(graph, SHOTS, ASSETS)) == ["NOT_PRESENT"]
    back = door_scene(
        S03_SH020=[{"verb": "exit", "actor": "C_EUNHO"}],
        S03_SH030=[{"verb": "enter", "actor": "C_EUNHO", "to": "corridor"}],
    )
    assert sg.check(back, SHOTS, ASSETS) == []
    twice = door_scene(S03_SH010=[{"verb": "enter", "actor": "C_EUNHO", "to": "corridor"}])
    assert codes(sg.check(twice, SHOTS, ASSETS)) == ["ENTER_WHILE_PRESENT"]


def test_holders_agree_from_either_side_and_a_conflict_is_an_error():
    state = sg.initial_state(door_scene())
    assert state["characters"]["C_EUNHO"]["holding"] == ["P_LETTER"]  # from the prop's holder
    conflict = door_scene()
    conflict["scene"]["entry"]["characters"][1]["holding"] = ["P_BAG"]
    assert "HOLDER_CONFLICT" in codes(sg.check(conflict, SHOTS, ASSETS))


def test_a_letter_stays_with_whoever_received_it():
    graph = door_scene(
        S03_SH020=[{"verb": "hand_over", "actor": "C_EUNHO", "target": "P_LETTER", "to": "C_NARIN"}],
    )
    states, violations = sg.walk(graph, SHOTS)
    assert violations == []
    assert "P_LETTER" in states[-1]["characters"]["C_NARIN"]["holding"]
    assert states[-1]["props"]["P_LETTER"]["holder"] == "C_NARIN"
    again = door_scene(
        S03_SH020=[{"verb": "hand_over", "actor": "C_EUNHO", "target": "P_LETTER", "to": "C_NARIN"}],
        S03_SH030=[{"verb": "hand_over", "actor": "C_EUNHO", "target": "P_LETTER", "to": "C_NARIN"}],
    )
    assert codes(sg.check(again, SHOTS, ASSETS)) == ["NOT_HOLDING"]
    grab = door_scene(S03_SH020=[{"verb": "pick_up", "actor": "C_EUNHO", "target": "P_BAG"}])
    assert codes(sg.check(grab, SHOTS, ASSETS)) == ["HELD_BY_OTHER"]


def test_an_outfit_changes_only_with_a_source_paragraph():
    # Batch 1: Narin "gets dressed" while already in her cardigan; the beat never says she dresses.
    bare = door_scene(S03_SH010=[{"verb": "change_outfit", "actor": "C_NARIN", "outfit": "school uniform"}])
    assert codes(sg.check(bare, SHOTS, ASSETS)) == ["OUTFIT_WITHOUT_SOURCE"]
    sourced = door_scene(
        S03_SH010=[{"verb": "change_outfit", "actor": "C_NARIN", "outfit": "school uniform", "source_refs": ["P0040"]}]
    )
    states, violations = sg.walk(sourced, SHOTS)
    assert violations == [] and states[-1]["characters"]["C_NARIN"]["outfit"] == "school uniform"


def test_unknown_ids_zones_and_shot_lists_are_errors():
    graph = door_scene(S03_SH010=[{"verb": "move", "actor": "C_NARIN", "to": "kitchen"}])
    assert codes(sg.check(graph, SHOTS, ASSETS)) == ["UNKNOWN_ZONE"]
    graph = door_scene(S03_SH010=[{"verb": "open", "actor": "C_GHOST", "target": "front_door"}])
    assert codes(sg.check(graph, SHOTS, ASSETS)) == ["UNKNOWN_ENTITY"]
    assert codes(sg.check(door_scene(), ["S03_SH010", "S03_SH020"], ASSETS)) == ["SHOTS_MISMATCH"]


def test_warnings_for_a_character_without_a_sheet_and_swapped_sides():
    only_narin = ASSETS[:1]
    assert codes(sg.check(door_scene(), SHOTS, only_narin), "warning") == ["NO_SHEET", "NO_SHEET"]

    swapped = door_scene()
    swapped["scene"]["shots"][2]["in_frame"] = [
        {"entity_id": "C_NARIN", "screen": "left", "depth": "fore"},
        {"entity_id": "C_EUNHO", "screen": "right", "depth": "mid"},
    ]
    found = sg.check(swapped, SHOTS, ASSETS)
    assert codes(found, "warning") == ["SIDES_SWAPPED"] and sg.errors(found) == []
    panned = copy.deepcopy(swapped)
    panned["scene"]["shots"][2]["camera"]["move"] = "pan"
    assert sg.check(panned, SHOTS, ASSETS) == []


def test_the_end_state_is_where_the_next_scene_starts():
    end = sg.end_state(door_scene())
    assert end["openings"]["front_door"] == "open"
    assert end["characters"]["C_NARIN"]["outfit"].startswith("ivory knit cardigan")
    assert sg.end_state(None) is None


def test_staging_block_for_the_shot_after_the_door_opened():
    block = sg.compile_staging(door_scene(), "S03_SH020", NAMES)
    assert block.splitlines() == [
        "STAGING (keep exactly):",
        "Place: Narin's small studio apartment; morning, warm sun from the window.",
        "The front door is open at the start.",
        "In frame: Narin at screen right, in the foreground, standing, facing the front door, wearing ivory "
        "knit cardigan over a white T-shirt, light-blue jeans, holding a small crossbody bag.",
        "In frame: Eunho at screen left, in the foreground, standing, facing the front door, wearing long "
        "dark-navy coat with silver cloud embroidery, holding a sealed letter.",
        "Nobody else is in the frame.",
    ]


def test_staging_names_who_is_present_but_out_of_frame_and_what_happens():
    block = sg.compile_staging(door_scene(), "S03_SH010", NAMES)
    assert "The front door is closed at the start." in block
    assert "Not in frame: Eunho (the corridor outside the front door)." in block
    assert block.splitlines()[-2] == "In this shot: Narin opens the front door."
    assert sg.compile_staging(door_scene(), "NOPE", NAMES) is None


def test_staging_is_used_only_while_the_graph_matches_the_direction():
    doc = {
        "directionDigest": "d1",
        "sceneGraphDigest": "d1",
        "sceneGraphs": {"S03_ENCOUNTER": {"graph": door_scene(), "violations": [], "error": None}},
    }
    assert sg.staging_for_shot(doc, "S03_SH020", NAMES).startswith("STAGING")
    assert sg.staging_for_shot({**doc, "directionDigest": "d2"}, "S03_SH020", NAMES) is None
    failed = {**doc, "sceneGraphs": {"S03_ENCOUNTER": {"graph": None, "error": "boom"}}}
    assert sg.staging_for_shot(failed, "S03_SH020", NAMES) is None
    assert sg.staging_for_shot(None, "S03_SH020", NAMES) is None


def test_the_graph_name_wins_over_ids_and_given_names():
    graph = door_scene()
    graph["scene"]["entry"]["characters"][0]["name"] = "Narin"
    block = sg.compile_staging(graph, "S03_SH020", {"C_NARIN": "나린"})
    assert "In frame: Narin at screen right" in block
    plain = sg.compile_staging(door_scene(), "S03_SH020", {})
    assert "In frame: C_NARIN at screen right" in plain  # no name anywhere: the id, as a last resort
    assert "holding a small crossbody bag" in plain  # props by description
