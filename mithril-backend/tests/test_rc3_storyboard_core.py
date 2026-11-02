"""RC3 storyboard core (#982): payload, frame check, image request, settings, missing sheets."""

import copy
import json

from app.core import rc3_direction
from app.core import rc3_storyboard as core
from app.prompts.rc3 import contracts

TESTS = contracts.ROOT / "tests"
SCRIPT = json.loads((TESTS / "script_fixture.json").read_text(encoding="utf-8"))
DIRECTION = json.loads((TESTS / "direction_fixture.json").read_text(encoding="utf-8"))


def prop(doc_id, name):
    return {
        "id": doc_id,
        "name": name,
        "category": "character",
        "description": f"{name} sheet",
        "designSheetImageRef": f"https://cdn/{doc_id}.png",
    }


def bg(doc_id, name, place):
    return {
        "id": doc_id,
        "name": name,
        "description": "",
        "partIndex": 0,
        "matchedLocationId": place,
        "angles": [{"angle": "Front View", "imageRef": f"https://cdn/{doc_id}.png"}],
    }


BUILT = rc3_direction.build_assets([prop("d1", "P1")], [bg("b1", "Alley", "L1")])
LINKED = rc3_direction.link_asset_ids(DIRECTION, SCRIPT, BUILT["assets"])
FRAME = {
    "shot_id": "SH1",
    "asset_ids": ["CHAR:P1", "BG:L1"],
    "start_state": "Start.",
    "visual_instruction": "Draw it.",
}
STORYBOARD = {"frames": [FRAME]}


def test_profile_is_verified_image_model_with_reference_limit():
    profile = core.image_provider_profile("9:16")
    assert profile["verified"] is True
    assert profile["reference_limit"] == 10
    assert profile["aspect_ratio"] == "9:16"
    assert profile["model_id"] == "gemini-3-pro-image-preview"


def test_payload_has_exactly_the_five_inputs_and_brief_unchanged():
    brief = {"style": "s", "provider_profile": {"verified": False}}
    run = {"script": SCRIPT, "brief": brief}
    doc = {"direction": LINKED, "assets": BUILT["assets"]}
    profile = core.image_provider_profile("16:9")
    payload = core.storyboard_payload(run, doc, profile)
    assert set(payload) == {"script", "direction", "assets", "brief", "provider_profile"}
    assert payload["brief"] == {"style": "s", "provider_profile": {"verified": False}}
    assert payload["provider_profile"] is profile
    assert payload["direction"] is LINKED


def test_clean_frames_pass():
    assert core.check_frames(STORYBOARD, LINKED, 10) == []


def test_missing_shot_and_reorder_and_duplicate_are_coverage_errors():
    direction = copy.deepcopy(LINKED)
    direction["shots"].append({**direction["shots"][0], "shot_id": "SH2"})
    assert core.check_frames(STORYBOARD, direction, 10) == [core.FRAME_COVERAGE_OR_ORDER]
    swapped = {"frames": [{**FRAME, "shot_id": "SH2"}, FRAME]}
    assert core.check_frames(swapped, direction, 10) == [core.FRAME_COVERAGE_OR_ORDER]
    assert core.check_frames({"frames": [FRAME, FRAME]}, LINKED, 10) == [core.FRAME_COVERAGE_OR_ORDER]


def test_asset_outside_shot_is_flagged():
    frame = {**FRAME, "asset_ids": ["CHAR:P1", "CHAR:EXTRA"]}
    assert core.check_frames({"frames": [frame]}, LINKED, 10) == [core.FRAME_ASSET_NOT_IN_SHOT]


def test_more_references_than_limit():
    direction = copy.deepcopy(LINKED)
    ids = [f"A{i}" for i in range(11)]
    direction["shots"][0]["asset_ids"] = ids
    frame = {**FRAME, "asset_ids": ids}
    assert core.check_frames({"frames": [frame]}, direction, 10) == [core.REFERENCE_LIMIT]


def test_prompt_is_start_state_blank_line_visual_instruction_only():
    request = core.frame_request(FRAME, BUILT["assetSources"])
    assert request["prompt"] == "Start.\n\nDraw it."


def test_references_in_asset_id_order_with_name_and_role():
    request = core.frame_request(FRAME, BUILT["assetSources"])
    assert request["references"] == [
        {"assetId": "CHAR:P1", "name": "P1", "role": "sheet", "imageRef": "https://cdn/d1.png"},
        {"assetId": "BG:L1", "name": "Alley", "role": "background", "imageRef": "https://cdn/b1.png"},
    ]
    reversed_frame = {**FRAME, "asset_ids": ["BG:L1", "CHAR:P1"]}
    ids = [r["assetId"] for r in core.frame_request(reversed_frame, BUILT["assetSources"])["references"]]
    assert ids == ["BG:L1", "CHAR:P1"]


def test_asset_without_source_image_is_skipped():
    sources = {"CHAR:P1": {"sheetType": "prop", "name": "P1", "imageRef": ""}}
    assert core.frame_request(FRAME, sources)["references"] == []


def test_settings_prefer_image_gen_then_fall_back_with_source():
    assert core.resolve_image_settings(
        {"stylePrompt": " ink ", "aspectRatio": "9:16"}, {"aspectRatio": "1:1"}, {"style": "brief"}
    ) == {
        "stylePrompt": "ink",
        "stylePromptSource": "imageGen",
        "aspectRatio": "9:16",
        "aspectSource": "imageGen",
    }
    assert core.resolve_image_settings({}, {"aspectRatio": "1:1"}, {"style": "brief"}) == {
        "stylePrompt": "brief",
        "stylePromptSource": "brief",
        "aspectRatio": "1:1",
        "aspectSource": "project",
    }
    fallback = core.resolve_image_settings(None, None, {"style": "brief"})
    assert (fallback["aspectRatio"], fallback["aspectSource"]) == ("16:9", "default")


def test_unsupported_aspect_is_ignored():
    settings = core.resolve_image_settings({"aspectRatio": "4:3"}, {"aspectRatio": "9:16"}, {})
    assert (settings["aspectRatio"], settings["aspectSource"]) == ("9:16", "project")


def test_missing_for_shot_lists_actor_and_place_without_sheet():
    shot = LINKED["shots"][0]
    assert core.missing_for_shot(shot, SCRIPT, BUILT["assets"]) == []
    assert core.missing_for_shot(shot, SCRIPT, []) == ["P1", "L1"]
    only_place = rc3_direction.build_assets([], [bg("b1", "Alley", "L1")])["assets"]
    assert core.missing_for_shot(shot, SCRIPT, only_place) == ["P1"]


def test_payload_validates_against_storyboard_schema():
    reply = contracts.wrap(STORYBOARD)
    assert contracts.schema_errors("storyboard", reply) == []


def test_digest_matches_package():
    assert core.storyboard_digest(STORYBOARD) == contracts.digest(STORYBOARD)
