"""RC3 direction core (#981): asset list, linking, missing list, check_direction."""

import copy
import json

import pytest

from app.core import rc3_direction as core
from app.prompts.rc3 import contracts

TESTS = contracts.ROOT / "tests"
SCRIPT = json.loads((TESTS / "script_fixture.json").read_text(encoding="utf-8"))
DIRECTION = json.loads((TESTS / "direction_fixture.json").read_text(encoding="utf-8"))


def prop(doc_id, name, **fields):
    base = {
        "id": doc_id,
        "name": name,
        "category": "character",
        "description": f"{name} sheet",
        "designSheetImageRef": f"https://cdn/{doc_id}.png",
    }
    return {**base, **fields}


def bg(doc_id, name, place, part=0, image="https://cdn/bg.png"):
    return {
        "id": doc_id,
        "name": name,
        "description": f"{name} desc",
        "partIndex": part,
        "matchedLocationId": place,
        "angles": [{"angle": "Front View", "imageRef": image}] if image else [],
    }


def test_character_and_variant_assets_object_and_imageless_skipped():
    built = core.build_assets(
        [
            prop("d1", "C_ELISA"),
            prop("d2", "C_ELISA_YOUNG", isVariant=True),
            prop("d3", "I_SWORD", category="object"),
            prop("d4", "C_NOIMAGE", designSheetImageRef=""),
        ],
        [],
    )
    assert [a["asset_id"] for a in built["assets"]] == ["CHAR:C_ELISA", "CHAR:C_ELISA_YOUNG"]
    young = built["assets"][1]
    assert young["entity_ref"] == young["state_ref"] == "C_ELISA_YOUNG"
    assert young["kind"] == "character"
    assert young["design_origin"] == "test_design"
    assert built["assetSources"]["CHAR:C_ELISA"] == {
        "sheetType": "prop",
        "docId": "d1",
        "name": "C_ELISA",
        "imageRef": "https://cdn/d1.png",
    }


def test_duplicate_place_picks_lowest_part_then_name_others_unused():
    built = core.build_assets(
        [],
        [
            bg("b3", "Hall B", "L_HALL", part=1),
            bg("b2", "Hall Z", "L_HALL", part=0),
            bg("b1", "Hall A", "L_HALL", part=0),
        ],
    )
    assert [a["asset_id"] for a in built["assets"]] == ["BG:L_HALL"]
    assert built["assetSources"]["BG:L_HALL"]["docId"] == "b1"
    assert [u["docId"] for u in built["unused"]] == ["b2", "b3"]
    assert built["unused"][0]["locationId"] == "L_HALL"


def test_background_without_place_unlinked_and_imageless_ignored():
    built = core.build_assets(
        [],
        [bg("b1", "Roof", None), bg("b2", "Gate", "L_GATE", image="")],
    )
    assert built["assets"] == []
    assert built["unlinked"] == [{"docId": "b1", "name": "Roof"}]


def test_assets_validate_against_assets_schema():
    built = core.build_assets([prop("d1", "P1")], [bg("b1", "Alley", "L1")])
    assert contracts.schema_errors("assets", contracts.wrap({"assets": built["assets"]})) == []


def test_fixture_passes_check_direction_after_linking():
    assets = core.build_assets([prop("d1", "P1")], [bg("b1", "Alley", "L1")])["assets"]
    linked = core.link_asset_ids(DIRECTION, SCRIPT, assets)
    assert linked["shots"][0]["asset_ids"] == ["CHAR:P1", "BG:L1"]
    assert core.run_check_direction(linked, SCRIPT, assets) == []
    # the input is untouched
    assert DIRECTION["shots"][0]["asset_ids"] == ["A1"]


def test_unknown_model_asset_replaced_but_unknown_asset_still_fails_without_link():
    assets = core.build_assets([prop("d1", "P1")], [bg("b1", "Alley", "L1")])["assets"]
    assert "UNKNOWN_ASSET" in core.run_check_direction(DIRECTION, SCRIPT, assets)


def test_link_skips_refs_without_asset():
    assets = core.build_assets([], [bg("b1", "Alley", "L1")])["assets"]
    linked = core.link_asset_ids(DIRECTION, SCRIPT, assets)
    assert linked["shots"][0]["asset_ids"] == ["BG:L1"]


def test_link_order_beat_actors_then_acting_then_background_deduplicated():
    script = copy.deepcopy(SCRIPT)
    script["scenes"][0]["beats"][0]["actor_refs"] = ["P2", "P1"]
    direction = copy.deepcopy(DIRECTION)
    direction["shots"][0]["acting"] = [
        {"actor_ref": "P3", "beat_id": "B3", "instruction": "x"},
        {"actor_ref": "P1", "beat_id": "B3", "instruction": "y"},
    ]
    assets = core.build_assets(
        [prop("1", "P1"), prop("2", "P2"), prop("3", "P3")], [bg("b", "Alley", "L1")]
    )["assets"]
    ids = core.link_asset_ids(direction, script, assets)["shots"][0]["asset_ids"]
    assert ids == ["CHAR:P2", "CHAR:P1", "CHAR:P3", "BG:L1"]


def test_auxiliary_shot_gets_acting_and_background():
    direction = copy.deepcopy(DIRECTION)
    direction["shots"].append(
        {
            **direction["shots"][0],
            "shot_id": "SH2",
            "primary_beat_ids": [],
            "acting": [{"actor_ref": "P1", "beat_id": "B3", "instruction": "z"}],
        }
    )
    assets = core.build_assets([prop("1", "P1")], [bg("b", "Alley", "L1")])["assets"]
    linked = core.link_asset_ids(direction, SCRIPT, assets)
    assert linked["shots"][1]["asset_ids"] == ["CHAR:P1", "BG:L1"]


def test_missing_entities_in_first_appearance_order():
    script = copy.deepcopy(SCRIPT)
    script["scenes"][0]["beats"][1]["actor_refs"] = ["P9"]
    script["scenes"].append(
        {**script["scenes"][0], "scene_id": "SC2", "location_ref": "L2", "beats": []}
    )
    assets = core.build_assets([prop("1", "P1")], [bg("b", "Alley", "L1")])["assets"]
    assert core.missing_entities(script, assets) == {
        "characters": ["P9"],
        "locations": ["L2"],
    }
    assert core.missing_entities(SCRIPT, assets) == {"characters": [], "locations": []}


def test_missing_entities_all_missing_without_assets():
    assert core.missing_entities(SCRIPT, []) == {"characters": ["P1"], "locations": ["L1"]}


def test_direction_payload_has_exactly_the_five_inputs():
    run = {
        "brief": {"tone": "x"},
        "script": SCRIPT,
        "views": {"story": "story text", "screenplay": "s", "scriptDigest": "d"},
        "storyPack": {"entities": []},
    }
    payload = core.direction_payload(run)
    assert set(payload) == {"brief", "script", "story_view", "StoryPack", "preset_candidates"}
    assert payload["preset_candidates"] == []
    assert payload["story_view"] == "story text"


def test_direction_payload_requires_script():
    with pytest.raises(KeyError):
        core.direction_payload({"views": {"story": "s"}, "storyPack": {}})


def test_digest_matches_package():
    assert core.direction_digest(DIRECTION) == contracts.digest(DIRECTION)
