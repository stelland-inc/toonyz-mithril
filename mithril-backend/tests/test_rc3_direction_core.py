"""RC3 direction core (#981): asset list, linking, missing list, check_direction."""

import copy
import json
import random
from pathlib import Path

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


def test_a_place_says_which_places_it_opens_onto_and_nothing_without_them():
    hall = {**bg("b1", "Hall", "L_HALL"), "connectedTo": ["L_KITCHEN", " ", 7, "L_STAIRS"]}
    built = core.build_assets([], [hall, {**bg("b2", "Roof", "L_ROOF"), "connectedTo": []}])
    said = {a["entity_ref"]: next(v for v in a.values() if isinstance(v, str) and "desc" in v) for a in built["assets"]}
    assert said["L_HALL"] == "Hall desc Opens directly onto: L_KITCHEN, L_STAIRS."
    assert said["L_ROOF"] == "Roof desc"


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


# --------------------------------------------------------------------------- items (#999)


def _item_script():
    """Fixture script with B2 on SRC2 and B3 on SRC3 + SRC1, so beats reach different items."""
    script = copy.deepcopy(SCRIPT)
    beats = script["scenes"][0]["beats"]
    beats[1]["source_refs"] = ["SRC2"]
    beats[2]["source_refs"] = ["SRC3", "SRC1"]
    return script


ITEM_REFS = {"SRC1": ["I_ORB"], "SRC3": ["I_SWORD", "I_ORB"]}


def item(doc_id, name, **fields):
    return prop(doc_id, name, category="object", **fields)


def test_beat_items_follow_source_refs_then_paragraph_order():
    assert core.beat_items(_item_script(), ITEM_REFS) == {
        "B1": ["I_ORB"],
        "B3": ["I_SWORD", "I_ORB"],
    }
    assert core.script_items(_item_script(), ITEM_REFS) == ["I_ORB", "I_SWORD"]
    assert core.beat_items(SCRIPT, None) == {}
    assert core.beat_items(SCRIPT, {}) == {}


def test_item_assets_only_for_script_items_with_a_sheet():
    built = core.build_assets(
        [
            prop("c1", "P1"),
            item("o1", "I_ORB"),
            item("o2", "I_SWORD", designSheetImageRef=""),
            item("o3", "Demon Sword"),
            item("o4", "I_CROWN"),
            prop("c2", "I_ORB"),  # a character prop never becomes an item
        ],
        [bg("b1", "Alley", "L1")],
        items=["I_ORB", "I_SWORD"],
    )
    ids = [a["asset_id"] for a in built["assets"]]
    assert ids == ["CHAR:P1", "ITEM:I_ORB", "BG:L1"]
    orb = next(a for a in built["assets"] if a["asset_id"] == "ITEM:I_ORB")
    assert orb["kind"] == "prop"
    assert orb["entity_ref"] == orb["state_ref"] == "I_ORB"
    assert built["assetSources"]["ITEM:I_ORB"] == {
        "sheetType": "prop",
        "docId": "o1",
        "name": "I_ORB",
        "imageRef": "https://cdn/o1.png",
    }
    assert contracts.schema_errors("assets", contracts.wrap({"assets": built["assets"]})) == []


def test_build_assets_without_items_matches_pre_999():
    props = [prop("c1", "P1"), item("o1", "I_ORB")]
    backgrounds = [bg("b1", "Alley", "L1")]
    assert core.build_assets(props, backgrounds) == core.build_assets(
        [prop("c1", "P1")], backgrounds
    )


def test_link_order_characters_then_items_then_background():
    script = _item_script()
    assets = core.build_assets(
        [prop("c1", "P1"), item("o1", "I_ORB"), item("o2", "I_SWORD")],
        [bg("b1", "Alley", "L1")],
        items=["I_ORB", "I_SWORD"],
    )["assets"]
    linked = core.link_asset_ids(DIRECTION, script, assets, ITEM_REFS)
    assert linked["shots"][0]["asset_ids"] == ["CHAR:P1", "ITEM:I_ORB", "ITEM:I_SWORD", "BG:L1"]
    assert core.run_check_direction(linked, script, assets) == []


def test_link_without_item_refs_unchanged_and_undrawn_item_skipped():
    script = _item_script()
    assets = core.build_assets(
        [prop("c1", "P1"), item("o1", "I_ORB")], [bg("b1", "Alley", "L1")], items=["I_ORB"]
    )["assets"]
    assert core.link_asset_ids(DIRECTION, script, assets)["shots"][0]["asset_ids"] == [
        "CHAR:P1",
        "BG:L1",
    ]
    linked = core.link_asset_ids(DIRECTION, script, assets, ITEM_REFS)
    assert linked["shots"][0]["asset_ids"] == ["CHAR:P1", "ITEM:I_ORB", "BG:L1"]


def test_auxiliary_shot_gets_no_items():
    direction = copy.deepcopy(DIRECTION)
    direction["shots"].append(
        {
            **direction["shots"][0],
            "shot_id": "SH2",
            "primary_beat_ids": [],
            "acting": [{"actor_ref": "P1", "beat_id": "B3", "instruction": "z"}],
        }
    )
    assets = core.build_assets(
        [prop("c1", "P1"), item("o1", "I_ORB")], [bg("b", "Alley", "L1")], items=["I_ORB"]
    )["assets"]
    linked = core.link_asset_ids(direction, _item_script(), assets, ITEM_REFS)
    assert linked["shots"][1]["asset_ids"] == ["CHAR:P1", "BG:L1"]


def test_missing_items_only_with_item_refs():
    assets = core.build_assets(
        [prop("c1", "P1"), item("o1", "I_ORB")], [bg("b1", "Alley", "L1")], items=["I_ORB"]
    )["assets"]
    assert core.missing_entities(_item_script(), assets, ITEM_REFS) == {
        "characters": [],
        "locations": [],
        "items": ["I_SWORD"],
    }
    assert core.missing_entities(_item_script(), assets) == {"characters": [], "locations": []}
    assert core.missing_entities(SCRIPT, assets, {}) == {
        "characters": [],
        "locations": [],
        "items": [],
    }


def test_linked_items_reach_the_video_plan_and_clip_request():
    """R6: no video code changes; the plan copies shot asset_ids, the clip request sends sheets."""
    from app.core import rc3_video

    script = _item_script()
    built = core.build_assets(
        [prop("c1", "P1"), item("o1", "I_ORB")], [bg("b1", "Alley", "L1")], items=["I_ORB"]
    )
    linked = core.link_asset_ids(DIRECTION, script, built["assets"], ITEM_REFS)
    plan = rc3_video.build_plan(script, linked, rc3_video.shot_lengths(script, linked))
    job = plan["jobs"][0]
    assert job["reference_ids"] == ["CHAR:P1", "ITEM:I_ORB", "BG:L1"]

    frame = {"imageKey": "k", "imageUrl": "https://cdn/k.png"}
    request = rc3_video.clip_request(job, frame, built["assetSources"], "Prompt.")
    assert [r["imageRef"] for r in request["references"]] == [
        "https://cdn/c1.png",
        "https://cdn/o1.png",
        "https://cdn/bg.png",
    ]
    assert request["skipped"] == []


def test_hand_linked_unreached_item_reaches_the_video_plan_and_clip_request():
    """R11: an item no beat reaches is in the snapshot, the PD adds it, 06 and the clip use it."""
    from app.core import rc3_video

    script = _item_script()
    built = core.build_assets(
        [prop("c1", "P1"), item("o1", "I_ORB"), item("o5", "I_CAKE")],
        [bg("b1", "Alley", "L1")],
        items=["I_ORB", "I_CAKE"],
    )
    linked = core.link_asset_ids(DIRECTION, script, built["assets"], ITEM_REFS)
    shot = linked["shots"][0]
    assert "ITEM:I_CAKE" in [a["asset_id"] for a in built["assets"]]
    assert "ITEM:I_CAKE" not in shot["asset_ids"]  # tag-only rule: nothing links it by itself

    allowed = [a["asset_id"] for a in built["assets"]]
    edited, records = core.apply_shot_edit(
        linked,
        shot["shot_id"],
        {"asset_ids": [*shot["asset_ids"][:-1], "ITEM:I_CAKE", shot["asset_ids"][-1]]},
        allowed,
    )
    assert [r["field"] for r in records] == ["asset_ids"]
    assert edited["shots"][0]["asset_ids"] == [
        "CHAR:P1", "ITEM:I_ORB", "ITEM:I_CAKE", "BG:L1",
    ]

    plan = rc3_video.build_plan(script, edited, rc3_video.shot_lengths(script, edited))
    job = plan["jobs"][0]
    assert job["reference_ids"] == ["CHAR:P1", "ITEM:I_ORB", "ITEM:I_CAKE", "BG:L1"]

    frame = {"imageKey": "k", "imageUrl": "https://cdn/k.png"}
    request = rc3_video.clip_request(job, frame, built["assetSources"], "Prompt.")
    assert "https://cdn/o5.png" in [r["imageRef"] for r in request["references"]]
    assert request["skipped"] == []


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


# --------------------------------------------------------------------------- PD edits (#996)

ALLOWED = ["A1", "A2", "A3"]


def edit(fields, direction=None):
    return core.apply_shot_edit(direction or DIRECTION, "SH1", fields, ALLOWED)


def code_of(fields, direction=None, allowed=None):
    with pytest.raises(core.Rc3DirectionEditError) as exc:
        core.apply_shot_edit(direction or DIRECTION, "SH1", fields, allowed or ALLOWED)
    return exc.value.code


@pytest.mark.parametrize("name", core.SHOT_TEXT_FIELDS)
def test_text_field_changes_only_that_field(name):
    new, records = edit({name: "changed"})
    before = DIRECTION["shots"][0]
    after = new["shots"][0]
    assert after[name] == "changed"
    assert {k: v for k, v in after.items() if k != name} == {
        k: v for k, v in before.items() if k != name
    }
    assert records == [
        {"kind": "edit", "shotId": "SH1", "field": name, "actingKey": None,
         "before": before[name], "after": "changed"}
    ]
    assert DIRECTION["shots"][0][name] == before[name]  # input untouched


def test_acting_instruction_change_one_record_with_key():
    entry = DIRECTION["shots"][0]["acting"][0]
    new, records = edit({"acting": [{**entry, "instruction": "숨을 고른다"}]})
    assert new["shots"][0]["acting"][0]["instruction"] == "숨을 고른다"
    assert len(records) == 1
    assert records[0]["field"] == "acting"
    assert records[0]["actingKey"] == "B3|P1"
    assert records[0]["before"] == entry["instruction"]


def test_acting_added_removed_or_repointed_is_locked():
    entry = DIRECTION["shots"][0]["acting"][0]
    assert code_of({"acting": [entry, entry]}) == "acting_locked"
    assert code_of({"acting": []}) == "acting_locked"
    assert code_of({"acting": [{**entry, "actor_ref": "P2"}]}) == "acting_locked"
    assert code_of({"acting": [{**entry, "beat_id": "B1"}]}) == "acting_locked"


def test_acting_reordered_is_locked():
    d = copy.deepcopy(DIRECTION)
    first = d["shots"][0]["acting"][0]
    second = {**first, "beat_id": "B2", "instruction": "둘째"}
    d["shots"][0]["acting"] = [first, second]
    assert code_of({"acting": [second, first]}, d) == "acting_locked"


def test_asset_ids_override_keeps_pd_order_and_allows_empty():
    new, records = edit({"asset_ids": ["A3", "A1"]})
    assert new["shots"][0]["asset_ids"] == ["A3", "A1"]
    assert records[0]["field"] == "asset_ids"
    assert records[0]["before"] == ["A1"]
    assert records[0]["after"] == ["A3", "A1"]
    new, _ = edit({"asset_ids": []})
    assert new["shots"][0]["asset_ids"] == []


def test_asset_ids_duplicate_or_unknown():
    assert code_of({"asset_ids": ["A1", "A1"]}) == "asset_unknown"
    assert code_of({"asset_ids": ["NOPE"]}) == "asset_unknown"


def test_blank_text_or_instruction_is_empty_text():
    assert code_of({"purpose": "   "}) == "empty_text"
    entry = DIRECTION["shots"][0]["acting"][0]
    assert code_of({"acting": [{**entry, "instruction": " "}]}) == "empty_text"


def test_locked_and_unknown_fields_are_unknown_field():
    for name in ("shot_id", "scene_id", "primary_beat_ids", "bogus"):
        assert code_of({name: "x"}) == "unknown_field"


def test_no_change_and_missing_shot():
    assert code_of({"purpose": DIRECTION["shots"][0]["purpose"]}) == "nothing_to_change"
    with pytest.raises(core.Rc3DirectionEditError) as exc:
        core.apply_shot_edit(DIRECTION, "SH9", {"purpose": "x"}, ALLOWED)
    assert exc.value.code == "shot_not_found"


def test_override_survives_later_text_edit():
    once, _ = edit({"asset_ids": ["A3"]})
    twice, _ = edit({"purpose": "새 목적"}, once)
    assert twice["shots"][0]["asset_ids"] == ["A3"]


def test_reset_shot_and_all_restore_model():
    edited, _ = edit({"purpose": "x", "asset_ids": ["A3"]})
    restored, records = core.reset_shot(edited, DIRECTION, "SH1")
    assert restored == DIRECTION
    assert records[0]["kind"] == "reset_shot" and records[0]["shotId"] == "SH1"
    restored, records = core.reset_all(edited, DIRECTION)
    assert restored == DIRECTION
    assert records[0]["kind"] == "reset_all" and records[0]["shotId"] is None


def test_reset_without_model_or_change():
    with pytest.raises(core.Rc3DirectionEditError) as exc:
        core.reset_shot(DIRECTION, None, "SH1")
    assert exc.value.code == "no_model_direction"
    with pytest.raises(core.Rc3DirectionEditError) as exc:
        core.reset_all(DIRECTION, None)
    assert exc.value.code == "no_model_direction"
    with pytest.raises(core.Rc3DirectionEditError) as exc:
        core.reset_all(DIRECTION, DIRECTION)
    assert exc.value.code == "nothing_to_change"


def test_storyboard_is_current_match_mismatch_missing():
    assert core.storyboard_is_current({"directionDigest": "a"}, {"directionDigest": "a"})
    assert not core.storyboard_is_current({"directionDigest": "a"}, {"directionDigest": "b"})
    assert core.storyboard_is_current({}, {"directionDigest": "b"})
    assert core.storyboard_is_current({"directionDigest": "a"}, {})


# --- #1000: sheet pin and sheet currency -------------------------------------------------

_SHEET_PIN_FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "rc3_sheet_pin_cases.json").read_text(encoding="utf-8")
)
SHEET_PIN_CASES = _SHEET_PIN_FIXTURE["cases"]
_ADDRESS_FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "rc3_image_address_cases.json").read_text(encoding="utf-8")
)


def _marked(direction):
    """S3-007 (O-8): the direction as it is stored when it was made with enforcement on."""
    return {**direction, core.SHEET_PIN_IMAGE_MARK: True}


def test_build_assets_pins_raw_description_and_stamp_for_every_source():
    built = core.build_assets(
        [
            prop("d1", "C_ELISA", description="  tall, silver hair \n", sheetDrawnAt=1700),
            prop("d2", "I_ORB", category="object", description=""),
        ],
        [
            {
                **bg("b1", "Hall", "L_HALL"),
                "angles": [
                    {"angle": "Front View", "imageRef": "https://cdn/f.png", "sheetDrawnAt": 5},
                    {"angle": "medium", "imageRef": "https://cdn/m.png", "sheetDrawnAt": 1800},
                ],
            }
        ],
        items=["I_ORB"],
    )
    assert set(built["sheetPin"]) == set(built["assetSources"])
    # Raw text, not _asset's trimmed / entity_ref fallback.
    assert built["sheetPin"]["CHAR:C_ELISA"] == {"description": "  tall, silver hair \n", "drawnAt": 1700}
    assert built["sheetPin"]["ITEM:I_ORB"] == {"description": "", "drawnAt": None}
    assert built["sheetPin"]["BG:L_HALL"] == {"description": "Hall desc", "drawnAt": 1800}


def test_build_assets_background_without_medium_angle_pins_null_stamp():
    built = core.build_assets([], [bg("b1", "Hall", "L_HALL")])
    assert built["sheetPin"]["BG:L_HALL"]["drawnAt"] is None


def test_build_assets_keeps_pre_1000_keys_unchanged():
    built = core.build_assets([prop("d1", "P1")], [bg("b1", "Alley", "L1")])
    assert {"assets", "assetSources", "unused", "unlinked"} <= set(built)
    assert set(built["assetSources"]["CHAR:P1"]) == {"sheetType", "docId", "name", "imageRef"}


@pytest.mark.parametrize("case", SHEET_PIN_CASES, ids=[c["name"] for c in SHEET_PIN_CASES])
def test_direction_sheets_current_shared_cases(case):
    changed = core.direction_sheets_current(case["direction"], case["props"], case["backgrounds"])
    assert changed == case["expected"]


def _has_image_ref(case):
    return any(isinstance((s or {}).get("imageRef"), str) for s in (case["direction"].get("assetSources") or {}).values())


@pytest.mark.parametrize("case", SHEET_PIN_CASES, ids=[c["name"] for c in SHEET_PIN_CASES])
def test_every_shared_case_with_enforcement_on_and_a_marked_direction(case):
    """S3-007: every case runs marked and enforced too, none filtered out. A case that pins an image states its answer
    (`expectedPinned`); one that pins none may leave it out, because enforcement cannot change it."""
    if "expectedPinned" not in case:
        assert not _has_image_ref(case), "a case that pins an image must state expectedPinned"
    changed = core.direction_sheets_current(
        _marked(case["direction"]), case["props"], case["backgrounds"], pin_image=True
    )
    assert changed == case.get("expectedPinned", case["expected"])


@pytest.mark.parametrize("case", SHEET_PIN_CASES, ids=[c["name"] for c in SHEET_PIN_CASES])
def test_an_unmarked_direction_is_never_refused_for_its_image_even_with_enforcement_on(case):
    """S3-007 AT12 (O-8, forward only): a direction made before enforcement (no marker) answers exactly as with the
    switches off, and so does a marked one while enforcement is off."""
    direction, props, backgrounds = case["direction"], case["props"], case["backgrounds"]
    assert core.direction_sheets_current(direction, props, backgrounds, pin_image=True) == case["expected"]
    assert core.direction_sheets_current(_marked(direction), props, backgrounds) == case["expected"]


@pytest.mark.parametrize("case", SHEET_PIN_CASES, ids=[c["name"] for c in SHEET_PIN_CASES])
def test_shadow_mode_names_exactly_what_enforcement_would_add(case):
    """S3-007 shadow (O-8): the image-only changes, marker aside, are the marked answer minus the plain answer."""
    shadow = core.direction_image_changes(case["direction"], case["props"], case["backgrounds"])
    pinned = case.get("expectedPinned", case["expected"])
    assert shadow == [a for a in pinned if a not in case["expected"]]
    assert core.direction_image_changes(_marked(case["direction"]), case["props"], case["backgrounds"]) == shadow


@pytest.mark.parametrize("mark", [None, False, "true", 1, "yes"])
def test_only_a_marker_that_is_exactly_true_counts(mark):
    direction = {"sheetPin": {}} if mark is None else {"sheetPin": {}, core.SHEET_PIN_IMAGE_MARK: mark}
    assert core.sheet_pin_image_enforced(direction, True) is False
    assert core.sheet_pin_image_enforced(_marked(direction), True) is True
    assert core.sheet_pin_image_enforced(_marked(direction), False) is False


def test_no_case_waits_for_a_decision_any_more():
    """S3-007-D1..D4 are decided (O-7..O-10, 2026-11-23): the four formerly pending cases are ordinary cases now."""
    assert "pendingDecisions" not in _SHEET_PIN_FIXTURE
    decided = [c for c in SHEET_PIN_CASES if "decision" in c]
    assert len(decided) == 4 and all(c["expectedPinned"] == [] for c in decided)


def test_the_switch_cases_exercise_the_image_comparison():
    """The image branch really runs: cases that pin an image, and cases the switch changes."""
    pinned = [c for c in SHEET_PIN_CASES if _has_image_ref(c)]
    differs = [c for c in SHEET_PIN_CASES if c.get("expectedPinned", c["expected"]) != c["expected"]]
    assert len(pinned) >= 12
    assert len(differs) >= 6


@pytest.mark.parametrize(
    "case", [c for c in SHEET_PIN_CASES if "builtFrom" in c], ids=lambda c: c["name"][:80]
)
def test_a_realistic_case_holds_the_direction_build_assets_made(case):
    """S3-007: a `builtFrom` case is a direction as it is stored today: build_assets made it from those docs."""
    src = case["builtFrom"]
    built = core.build_assets(src["props"], src["backgrounds"], items=src["items"])
    assert case["direction"] == {"assetSources": built["assetSources"], "sheetPin": built["sheetPin"]}


def test_a_snapshot_reads_current_against_its_own_docs_with_the_image_pinned():
    """S3-007: build_assets and the check read a sheet's image the same way, so a fresh snapshot is current."""
    props = [
        prop("d1", "C_ELISA", sheetDrawnAt=10, designSheetImageRef="  https://cdn/e.png "),
        prop("d2", "I_ORB", category="object", designSheetImageRef="https://cdn/o.png"),
    ]
    backgrounds = [
        {
            **bg("b1", "Hall", "L_HALL"),
            "angles": [
                {"angle": "Front View", "imageRef": " "},
                {"angle": "medium", "imageRef": "https://cdn/m.png ", "sheetDrawnAt": 5},
            ],
        }
    ]
    built = core.build_assets(props, backgrounds, items=["I_ORB"])
    direction = _marked({"assetSources": built["assetSources"], "sheetPin": built["sheetPin"]})
    assert core.direction_sheets_current(direction, props, backgrounds, pin_image=True) == []
    props[0]["designSheetImageRef"] = "https://cdn/e-2.png"  # replaced with no draw stamp
    assert core.direction_sheets_current(direction, props, backgrounds) == []
    assert core.direction_sheets_current(direction, props, backgrounds, pin_image=True) == ["CHAR:C_ELISA"]
    assert core.direction_image_changes(direction, props, backgrounds) == ["CHAR:C_ELISA"]


def test_build_assets_never_writes_the_marker_or_a_normalized_address():
    """S3-007: the marker is added when the direction doc is created (both switches on), not by build_assets, and
    ``imageRef`` keeps the address as build_assets always read it (O-7: normalization is for comparing only)."""
    props = [prop("d1", "C_ELISA", designSheetImageRef=" https://cdn/e.png?t=1 ")]
    backgrounds = [{**bg("b1", "Hall", "L_HALL"), "angles": [{"angle": "medium", "imageRef": " https://cdn/m.png?t=2"}]}]
    built = core.build_assets(props, backgrounds)
    assert core.SHEET_PIN_IMAGE_MARK not in built
    assert built["assetSources"]["CHAR:C_ELISA"]["imageRef"] == "https://cdn/e.png?t=1"
    assert built["assetSources"]["BG:L_HALL"]["imageRef"] == " https://cdn/m.png?t=2"


# --- S3-007 (O-7): image address normalization, shared with the page ------------------------


@pytest.mark.parametrize("case", _ADDRESS_FIXTURE["cases"], ids=[c["name"] for c in _ADDRESS_FIXTURE["cases"]])
def test_normalize_image_address_shared_cases(case):
    assert core.normalize_image_address(case["input"]) == case["expected"]


def test_the_trimmed_characters_are_pythons_and_javascripts_whitespace_together():
    python = {chr(c) for c in range(0x110000) if chr(c).isspace()}
    assert set(core.IMAGE_ADDRESS_SPACE) == python | {"\ufeff"}  # U+FEFF: trimmed by JavaScript only
    assert len(core.IMAGE_ADDRESS_SPACE) == len(set(core.IMAGE_ADDRESS_SPACE))
    assert _ADDRESS_FIXTURE["space"] == core.IMAGE_ADDRESS_SPACE  # the page checks its set against the same string


def test_the_generated_address_cases_are_reproducible_and_this_side_gives_their_answers():
    """The parity snapshot: inputs regenerated from the fixture's seed, answers computed here; the page must agree."""
    generated = _ADDRESS_FIXTURE["generated"]
    rng = random.Random(generated["seed"])
    inputs = [
        "".join(rng.choice(generated["pieces"]) for _ in range(rng.randint(0, 10)))
        for _ in range(generated["count"])
    ]
    assert [case[0] for case in generated["cases"]] == inputs
    assert [core.normalize_image_address(value) for value in inputs] == [case[1] for case in generated["cases"]]
    assert sum(1 for value, answer in generated["cases"] if value != answer) >= 50


def test_pin_from_build_assets_reads_current_against_the_same_docs():
    props = [prop("d1", "C_ELISA", sheetDrawnAt=10)]
    backgrounds = [bg("b1", "Hall", "L_HALL")]
    built = core.build_assets(props, backgrounds)
    direction = {"assetSources": built["assetSources"], "sheetPin": built["sheetPin"]}
    assert core.direction_sheets_current(direction, props, backgrounds) == []
    props[0]["sheetDrawnAt"] = 11
    assert core.direction_sheets_current(direction, props, backgrounds) == ["CHAR:C_ELISA"]


# --- any_sheet_drawn (batch 2: an auto-start waits for the sheets) ------------------------


def test_any_sheet_drawn_needs_one_script_character_or_place_with_a_sheet():
    script = {"scenes": [{"scene_id": "S1", "location_ref": "L1", "beats": [{"actor_refs": ["P1"]}]}]}
    char = {"asset_id": "CHAR:P1", "kind": "character", "entity_ref": "P1"}
    place = {"asset_id": "BG:L1", "kind": "background", "entity_ref": "L1"}
    other = {"asset_id": "CHAR:P9", "kind": "character", "entity_ref": "P9"}
    assert core.any_sheet_drawn(script, []) is False
    assert core.any_sheet_drawn(script, [other]) is False  # a sheet the script never uses
    assert core.any_sheet_drawn(script, [char]) is True
    assert core.any_sheet_drawn(script, [place]) is True


# --- #1024: sheets that appeared for something the direction listed as missing -----------


def test_sheet_exists_matches_build_assets_per_kind():
    props = [
        prop("d1", "C_ELISA"),
        prop("d2", "I_ORB", category="object"),
        prop("d3", "I_NOIMG", category="object", designSheetImageRef=""),
    ]
    backgrounds = [bg("b1", "Hall", "L_HALL")]
    assert core.sheet_exists("character", "C_ELISA", props, backgrounds)
    assert core.sheet_exists("item", "I_ORB", props, backgrounds)
    assert core.sheet_exists("background", "L_HALL", props, backgrounds)
    assert not core.sheet_exists("item", "I_NOIMG", props, backgrounds)
    assert not core.sheet_exists("character", "I_ORB", props, backgrounds)
    assert not core.sheet_exists("background", "Hall", props, backgrounds)  # name is never a link
    assert not core.sheet_exists("character", "  ", props, backgrounds)
    assert not core.sheet_exists("nonsense", "C_ELISA", props, backgrounds)


def test_sheets_appeared_ignores_a_non_dict_missing():
    assert core.sheets_appeared({"missing": None}, [], []) == []
    assert core.sheets_appeared({}, [], []) == []


# --- #1024 R7: the stale check and a fresh build never disagree --------------------------


def _fresh_direction(props, backgrounds):
    """What the direction handler stores: assets, sources, pin and ``missing`` for one script."""
    script = _item_script()
    items = core.script_items(script, ITEM_REFS)
    built = core.build_assets(props, backgrounds, items=items)
    return {
        "assetSources": built["assetSources"],
        "sheetPin": built["sheetPin"],
        "missing": core.missing_entities(script, built["assets"], ITEM_REFS),
        "_asset_ids": {a["asset_id"] for a in built["assets"]},
    }


def _leaving_missing(before, after):
    """``missing`` entries of ``before`` absent from ``after``, as asset ids."""
    gone: list[str] = []
    for key, prefix in (("characters", "CHAR:"), ("items", "ITEM:"), ("locations", "BG:")):
        gone.extend(prefix + r for r in before["missing"][key] if r not in after["missing"][key])
    return gone


PARITY_SETS = {
    "character": ([], [], [prop("c1", "P1")], []),
    "place": ([], [], [], [bg("b1", "Alley", "L1")]),
    "item": ([], [], [item("o1", "I_ORB")], []),
    "all three": ([], [], [prop("c1", "P1"), item("o1", "I_ORB"), item("o2", "I_SWORD")], [bg("b1", "Alley", "L1")]),
    "character with surrounding spaces": ([], [], [prop("c1", "  P1 ")], []),
    "place with surrounding spaces": ([], [], [], [bg("b1", "Alley", " L1 ")]),
    "no image": ([], [], [prop("c1", "P1", designSheetImageRef="  ")], [bg("b1", "Alley", "L1", image="")]),
    "unlinked background": ([], [], [], [bg("b1", "Alley", None)]),
    "object prop for an item the script does not reach": ([], [], [item("o9", "I_CROWN")], []),
    "entity the script never uses": ([], [], [prop("c9", "C_UNUSED")], [bg("b9", "Far", "L_FAR")]),
}


@pytest.mark.parametrize("name", PARITY_SETS)
def test_sheets_appeared_equals_entries_leaving_missing(name):
    props_before, bgs_before, props_added, bgs_added = PARITY_SETS[name]
    before = _fresh_direction(props_before, bgs_before)
    props_after = props_before + props_added
    bgs_after = bgs_before + bgs_added
    after = _fresh_direction(props_after, bgs_after)

    appeared = core.sheets_appeared(before, props_after, bgs_after)
    assert sorted(appeared) == sorted(_leaving_missing(before, after))
    # A direction made after the sheet change is current against the same docs.
    assert core.direction_sheets_current(after, props_after, bgs_after) == []
    # The old direction is stale exactly when something left `missing`.
    assert core.direction_sheets_current(before, props_after, bgs_after) == appeared


def test_parity_unused_entity_gains_an_asset_but_is_not_stale():
    props = [prop("c9", "C_UNUSED")]
    backgrounds = [bg("b9", "Far", "L_FAR")]
    before = _fresh_direction([], [])
    after = _fresh_direction(props, backgrounds)
    assert after["_asset_ids"] - before["_asset_ids"] == {"CHAR:C_UNUSED", "BG:L_FAR"}
    assert core.sheets_appeared(before, props, backgrounds) == []
    assert _leaving_missing(before, after) == []


# --- #1025: script characters and places with no sheet (shared with the page) ---------------

MISSING_SHEET_CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "rc3_missing_sheet_cases.json").read_text(
        encoding="utf-8"
    )
)["cases"]


@pytest.mark.parametrize("case", MISSING_SHEET_CASES, ids=[c["name"] for c in MISSING_SHEET_CASES])
def test_missing_entities_match_shared_fixture(case):
    built = core.build_assets(case["props"], case["backgrounds"])
    missing = core.missing_entities(case["script"], built["assets"])
    assert {"characters": missing["characters"], "locations": missing["locations"]} == case[
        "expected"
    ]


def test_auto_start_blockers_keep_characters_and_places_and_ignore_items():
    missing = {"characters": ["C_A", "", 3], "locations": ["L_B"], "items": ["I_X"]}
    assert core.auto_start_blockers(missing) == {"characters": ["C_A"], "locations": ["L_B"]}
    assert core.auto_start_blockers({"items": ["I_X"]}) == {"characters": [], "locations": []}
    assert core.auto_start_blockers(None) == {"characters": [], "locations": []}


# --- IA (owner decisions F-1..F-3, 2026-11-19): an item named as a beat actor ------------------

IA_SCRIPT = {
    "scenes": [
        {"scene_id": "S1", "location_ref": "L1", "beats": [
            {"beat_id": "B1", "kind": "reaction", "actor_refs": ["C_A", "I_PHONE"], "source_refs": ["P2"]},
            {"beat_id": "B2", "kind": "action", "actor_refs": ["C_A"], "source_refs": ["P1"]},
        ]},
    ]
}
IA_REFS = {"P1": ["I_KEY"], "P2": []}
IA_ASSETS = [
    {"asset_id": "CHAR:C_A", "kind": "character", "entity_ref": "C_A"},
    {"asset_id": "BG:L1", "kind": "background", "entity_ref": "L1"},
]
PHONE_SHEET = {"asset_id": "ITEM:I_PHONE", "kind": "prop", "entity_ref": "I_PHONE"}


def test_an_item_named_as_an_actor_is_listed_as_an_item_never_as_a_character():
    # Named by the glossary only (no paragraph carries it): it joins the items after the paragraph items.
    missing = core.missing_entities(IA_SCRIPT, IA_ASSETS, IA_REFS, ["I_PHONE", "I_KEY"])
    assert missing == {"characters": [], "locations": [], "items": ["I_KEY", "I_PHONE"]}
    # Named by a paragraph instead of the glossary: the same.
    refs = {"P1": ["I_KEY"], "P2": ["I_PHONE"]}
    assert core.missing_entities(IA_SCRIPT, IA_ASSETS, refs)["characters"] == []
    assert core.missing_entities(IA_SCRIPT, IA_ASSETS, refs)["items"] == ["I_PHONE", "I_KEY"]
    # With its item sheet it is missing nowhere.
    with_sheet = core.missing_entities(IA_SCRIPT, [*IA_ASSETS, PHONE_SHEET], IA_REFS, ["I_PHONE"])
    assert with_sheet == {"characters": [], "locations": [], "items": ["I_KEY"]}


def test_an_item_actor_no_longer_holds_the_automatic_start():
    missing = core.missing_entities(IA_SCRIPT, IA_ASSETS, IA_REFS, ["I_PHONE"])
    assert core.auto_start_blockers(missing) == {"characters": [], "locations": []}
    # Glossary ids without paragraph refs: no items key, as before, and still no blocker.
    assert core.missing_entities(IA_SCRIPT, IA_ASSETS, None, ["I_PHONE"]) == {"characters": [], "locations": []}


def test_an_i_ref_actor_is_an_item_even_without_an_item_signal():
    # Merge of #1039 (D1): an ``I_`` ID is always an item, so it is never a missing character, signal or not.
    assert core.missing_entities(IA_SCRIPT, IA_ASSETS)["characters"] == []
    assert core.missing_entities(IA_SCRIPT, [*IA_ASSETS, PHONE_SHEET])["characters"] == []
    # An actor named as an item but drawn as a character is missing nowhere.
    drawn = [*IA_ASSETS, {"asset_id": "CHAR:I_PHONE", "kind": "character", "entity_ref": "I_PHONE"}]
    assert core.missing_entities(IA_SCRIPT, drawn, IA_REFS, ["I_PHONE"]) == {
        "characters": [], "locations": [], "items": ["I_KEY"],
    }
# --- #1027 S1, S4: per-shot pins -------------------------------------------------------

SHOT_CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "rc3_shot_currency_cases.json").read_text(encoding="utf-8")
)


def test_shot_beats_pin_matches_shared_fixture():
    pins = SHOT_CASES["pins"]
    assert core.shot_beats(pins["direction"], pins["script"]) == pins["shotBeats"]


def test_shot_beats_no_beats_is_empty_and_unknown_beat_reads_empty_text():
    script = {"scenes": [{"scene_id": "S1", "beats": [{"beat_id": "B1", "actor_refs": [], "text": "x"}]}]}
    assert core.beats_text(script, {"primary_beat_ids": []}) == ""
    assert core.beats_text(script, {"primary_beat_ids": ["B9"]}) == "B9\t\t"


def test_shot_beats_changes_only_for_the_edited_beat():
    pins = SHOT_CASES["pins"]
    edited = json.loads(json.dumps(pins["script"]))
    edited["scenes"][0]["beats"][1]["text"] = "snow falls"
    after = core.shot_beats(pins["direction"], edited)
    assert after["SH1"] != pins["shotBeats"]["SH1"]
    assert after["SH2"] == pins["shotBeats"]["SH2"]


def test_shot_text_covers_fields_acting_and_assets_and_ignores_other_shots():
    pins = SHOT_CASES["pins"]
    base = core.shot_text(pins["direction"], "SH1")
    assert core.shot_text(pins["direction"], "NOPE") == ""
    for mutate in (
        lambda s: s.update(purpose="changed"),
        lambda s: s["acting"][0].update(instruction="changed"),
        lambda s: s.update(asset_ids=[]),
    ):
        changed = json.loads(json.dumps(pins["direction"]))
        mutate(changed["shots"][0])
        assert core.shot_text(changed, "SH1") != base
        assert core.shot_text(changed, "SH2") == core.shot_text(pins["direction"], "SH2")
    # primary_beat_ids is not part of the text a frame reads
    same = json.loads(json.dumps(pins["direction"]))
    same["shots"][0]["primary_beat_ids"] = []
    assert core.shot_text(same, "SH1") == base


@pytest.mark.parametrize(
    "case", [c for c in SHOT_CASES["currency"] if c["kind"] == "storyboard"], ids=lambda c: c["name"]
)
def test_storyboard_is_current_follows_shared_fixture(case):
    assert core.storyboard_is_current(case["direction"], case["doc"]) is case["expect"]


def test_storyboard_with_pin_is_current_when_direction_has_no_shots_yet():
    assert core.storyboard_is_current({"direction": None}, {"shotDirections": {"A": "x"}}) is True


# --- #1027 S3: the beat note ---------------------------------------------------------------


def _pinned_doc():
    pins = SHOT_CASES["pins"]
    return {"direction": pins["direction"], "shotBeats": dict(pins["shotBeats"])}, pins["script"]


def test_beats_changed_names_exactly_the_shots_that_read_the_edited_beat():
    doc, script = _pinned_doc()
    assert core.beats_changed(doc, script) == []
    edited = json.loads(json.dumps(script))
    edited["scenes"][0]["beats"][1]["text"] = "snow falls"
    assert core.beats_changed(doc, edited) == ["SH1"]
    assert core.beats_changed(doc, script) == []  # editing back clears it (R5)


def test_beats_changed_is_empty_for_a_direction_without_pins():
    doc, script = _pinned_doc()
    del doc["shotBeats"]
    edited = json.loads(json.dumps(script))
    edited["scenes"][0]["beats"][0]["text"] = "changed"
    assert core.beats_changed(doc, edited) == []


def test_keep_shot_returns_the_direction_unchanged_with_one_keep_record():
    doc, script = _pinned_doc()
    edited = json.loads(json.dumps(script))
    edited["scenes"][0]["beats"][0]["text"] = "changed"
    direction, records = core.keep_shot(doc, edited, "SH1")
    assert direction == doc["direction"] and direction is not doc["direction"]
    assert [(r["kind"], r["shotId"]) for r in records] == [("keep", "SH1")]


def test_keep_shot_refuses_an_unknown_shot_a_shot_without_a_note_and_an_old_direction():
    doc, script = _pinned_doc()
    for shot_id, code in (("NOPE", "shot_not_found"), ("SH2", "nothing_to_change")):
        with pytest.raises(core.Rc3DirectionEditError) as exc:
            core.keep_shot(doc, script, shot_id)
        assert exc.value.code == code
    del doc["shotBeats"]
    with pytest.raises(core.Rc3DirectionEditError) as exc:
        core.keep_shot(doc, script, "SH1")
    assert exc.value.code == "nothing_to_change"


def test_refresh_shot_beats_gives_only_the_asked_shots_and_none_for_an_old_direction():
    doc, script = _pinned_doc()
    out = core.refresh_shot_beats(doc, doc["direction"], script, ["SH1"])
    assert out == {"SH1": SHOT_CASES["pins"]["shotBeats"]["SH1"]}
    del doc["shotBeats"]
    assert core.refresh_shot_beats(doc, doc["direction"], script, ["SH1"]) is None


# --- #1027 S9, S10: live sheets and the stamp-only change ------------------------------------


@pytest.mark.parametrize("case", SHOT_CASES["sheets"], ids=lambda c: c["name"])
def test_direction_sheets_current_follows_the_shot_currency_fixture(case):
    assert (
        core.direction_sheets_current(case["direction"], case["props"], case["backgrounds"])
        == case["expected"]
    )


@pytest.mark.parametrize("case", SHOT_CASES["liveSources"], ids=lambda c: c["name"])
def test_live_asset_sources_follow_shared_fixture(case):
    assert (
        core.live_asset_sources(case["direction"], case["props"], case["backgrounds"])
        == case["expected"]
    )


def test_live_asset_sources_does_not_change_the_direction_it_reads():
    case = SHOT_CASES["liveSources"][0]
    before = json.loads(json.dumps(case["direction"]))
    core.live_asset_sources(case["direction"], case["props"], case["backgrounds"])
    assert case["direction"] == before


def test_live_sources_equal_the_snapshot_for_sheets_nobody_touched():
    """The image rule is build_assets' rule: a fresh direction reads back what it snapshotted."""
    props = [prop("d1", "C_ELISA"), prop("d2", "I_ORB", category="object")]
    backgrounds = [bg("b1", "Hall", "L_HALL")]
    built = core.build_assets(props, backgrounds, items=["I_ORB"])
    direction = {"assetSources": built["assetSources"], "sheetPin": built["sheetPin"]}
    assert core.live_asset_sources(direction, props, backgrounds) == built["assetSources"]


# --- #1039: an I_ ID is always an item ---------------------------------------------------


def test_item_named_character_doc_makes_no_char_asset_1039():
    built = core.build_assets(
        [prop("c", "I_PAPER_NOTE"), item("o", "I_PAPER_NOTE")], [], items=["I_PAPER_NOTE"]
    )
    assert [a["asset_id"] for a in built["assets"]] == ["ITEM:I_PAPER_NOTE"]
    assert core.sheet_exists("character", "I_PAPER_NOTE", [prop("c", "I_PAPER_NOTE")], []) is False


def test_item_actor_ref_links_to_item_asset_1039():
    script = copy.deepcopy(SCRIPT)
    script["scenes"][0]["beats"][0]["actor_refs"] = ["P1", "I_PAPER_NOTE"]
    direction = copy.deepcopy(DIRECTION)
    direction["shots"][0]["acting"] = [{"actor_ref": "I_PAPER_NOTE", "beat_id": "B3", "instruction": "x"}]
    assets = core.build_assets(
        [prop("1", "P1"), prop("c", "I_PAPER_NOTE"), item("o", "I_PAPER_NOTE")],
        [],
        items=["I_PAPER_NOTE"],
    )["assets"]
    ids = core.link_asset_ids(direction, script, assets)["shots"][0]["asset_ids"]
    assert ids == ["CHAR:P1", "ITEM:I_PAPER_NOTE"]


def test_item_actor_ref_never_missing_character_1039():
    script = copy.deepcopy(SCRIPT)
    script["scenes"][0]["beats"][0]["actor_refs"] = ["I_PAPER_NOTE"]
    assets = core.build_assets([], [])["assets"]
    without = core.missing_entities(script, assets)
    assert "I_PAPER_NOTE" not in without["characters"]
    assert "items" not in without
    with_items = core.missing_entities(script, assets, {})
    assert "I_PAPER_NOTE" not in with_items["characters"]
    assert with_items["items"] == ["I_PAPER_NOTE"]
    assert core.auto_start_blockers(with_items)["characters"] == without["characters"]
