"""RC3 storyboard core (#982): payload, frame check, image request, settings, missing sheets."""

import copy
import json

import pytest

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
    assert profile["model_id"] == "gemini-3-pro-image"  # image-model audit IM-1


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
    assert core.check_frames(STORYBOARD, LINKED, 10, BUILT["assets"]) == []


def test_missing_shot_and_reorder_and_duplicate_are_coverage_errors():
    direction = copy.deepcopy(LINKED)
    direction["shots"].append({**direction["shots"][0], "shot_id": "SH2"})
    assert core.check_frames(STORYBOARD, direction, 10, BUILT["assets"]) == [core.FRAME_COVERAGE_OR_ORDER]
    swapped = {"frames": [{**FRAME, "shot_id": "SH2"}, FRAME]}
    assert core.check_frames(swapped, direction, 10, BUILT["assets"]) == [core.FRAME_COVERAGE_OR_ORDER]
    assert core.check_frames({"frames": [FRAME, FRAME]}, LINKED, 10, BUILT["assets"]) == [core.FRAME_COVERAGE_OR_ORDER]


def test_asset_outside_shot_is_flagged():
    frame = {**FRAME, "asset_ids": ["CHAR:P1", "CHAR:EXTRA"]}
    assert core.check_frames({"frames": [frame]}, LINKED, 10, BUILT["assets"]) == [core.FRAME_ASSET_NOT_IN_SHOT]


def test_asset_in_direction_but_not_in_shot_passes():
    # #1004: 05 may draw a character the composition shows although the shot list does not link it
    direction = copy.deepcopy(LINKED)
    direction["shots"][0]["asset_ids"] = ["BG:L1"]
    assert "CHAR:P1" in {a["asset_id"] for a in BUILT["assets"]}
    assert core.check_frames(STORYBOARD, direction, 10, BUILT["assets"]) == []


def test_direction_without_assets_flags_every_id():
    assert core.check_frames(STORYBOARD, LINKED, 10, []) == [core.FRAME_ASSET_NOT_IN_SHOT]


def test_more_references_than_limit():
    direction = copy.deepcopy(LINKED)
    ids = [f"A{i}" for i in range(11)]
    direction["shots"][0]["asset_ids"] = ids
    frame = {**FRAME, "asset_ids": ids}
    assets = [{"asset_id": i} for i in ids]
    assert core.check_frames({"frames": [frame]}, direction, 10, assets) == [core.REFERENCE_LIMIT]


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
    # G7 (audit 2026-12-19): the project's chosen style first, as for the sheets; an empty one changes nothing
    chosen = core.resolve_image_settings({"stylePrompt": "old stage"}, None, {"style": "brief"}, " ink wash ")
    assert (chosen["stylePrompt"], chosen["stylePromptSource"]) == ("ink wash", "project")
    assert core.resolve_image_settings({"stylePrompt": "old stage"}, None, {}, " ")["stylePromptSource"] == "imageGen"
    fallback = core.resolve_image_settings(None, None, {"style": "brief"})
    assert (fallback["aspectRatio"], fallback["aspectSource"]) == ("16:9", "default")


def test_projects_drawing_style_wins_over_image_gen_and_brief():
    settings = core.resolve_image_settings(
        {"stylePrompt": "ink"}, None, {"style": "brief"}, art_style=" watercolor "
    )
    assert (settings["stylePrompt"], settings["stylePromptSource"]) == ("watercolor", "project")


def test_sheets_style_wins_over_project_style():
    settings = core.resolve_image_settings({}, None, {}, " ink wash ", art_style=" watercolor ")
    assert (settings["stylePrompt"], settings["stylePromptSource"]) == ("watercolor", "project")
    settings = core.resolve_image_settings({}, None, {}, " ink wash ", art_style=" ")
    assert (settings["stylePrompt"], settings["stylePromptSource"]) == ("ink wash", "project")


@pytest.mark.parametrize("art_style", [None, "", "   "])
def test_unset_drawing_style_changes_nothing(art_style):
    for image_gen in ({"stylePrompt": "ink"}, {}):
        assert core.resolve_image_settings(
            image_gen, None, {"style": "brief"}, art_style=art_style
        ) == core.resolve_image_settings(image_gen, None, {"style": "brief"})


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


# --------------------------------------------------------------------------- #997 edits

from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

FRAME_PROMPT_CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "rc3_frame_prompt_cases.json").read_text(
        encoding="utf-8"
    )
)["cases"]
MODEL = {"frames": [FRAME, {**FRAME, "shot_id": "SH2", "start_state": "Two.", "visual_instruction": "Draw two."}]}


@pytest.mark.parametrize("case", FRAME_PROMPT_CASES, ids=lambda c: c["name"])
def test_frame_prompt_matches_shared_fixture_and_frame_request(case):
    assert core.frame_prompt(case["frame"]) == case["prompt"]
    assert core.frame_request(case["frame"], {})["prompt"] == case["prompt"]


def _code(call):
    with pytest.raises(core.Rc3StoryboardEditError) as exc:
        call()
    return exc.value.code


def test_edit_changes_only_the_named_field_on_that_frame():
    new, records = core.apply_frame_edit(MODEL, "SH1", {"start_state": "New start."})
    assert new["frames"][0]["start_state"] == "New start."
    assert new["frames"][0]["visual_instruction"] == "Draw it."
    assert new["frames"][1] == MODEL["frames"][1]
    assert MODEL["frames"][0]["start_state"] == "Start."  # input untouched
    assert records == [
        {"kind": "edit", "shotId": "SH1", "field": "start_state", "before": "Start.", "after": "New start."}
    ]

    new, records = core.apply_frame_edit(MODEL, "SH2", {"visual_instruction": "Other."})
    assert new["frames"][1]["visual_instruction"] == "Other." and new["frames"][1]["start_state"] == "Two."
    assert [r["field"] for r in records] == ["visual_instruction"]


def test_edit_both_fields_gives_one_record_each_and_skips_unchanged_ones():
    new, records = core.apply_frame_edit(
        MODEL, "SH1", {"start_state": "A", "visual_instruction": "B"}
    )
    assert (new["frames"][0]["start_state"], new["frames"][0]["visual_instruction"]) == ("A", "B")
    assert [r["field"] for r in records] == ["start_state", "visual_instruction"]
    _, records = core.apply_frame_edit(MODEL, "SH1", {"start_state": "A2", "visual_instruction": "Draw it."})
    assert [r["field"] for r in records] == ["start_state"]


def test_edit_refusals():
    assert _code(lambda: core.apply_frame_edit(MODEL, "SH1", {"start_state": "   "})) == "empty_text"
    assert _code(lambda: core.apply_frame_edit(MODEL, "SH1", {"visual_instruction": ""})) == "empty_text"
    assert _code(lambda: core.apply_frame_edit(MODEL, "SH1", {"start_state": 5})) == "empty_text"
    for key in ("shot_id", "asset_ids", "other"):
        assert _code(lambda: core.apply_frame_edit(MODEL, "SH1", {key: "x"})) == "unknown_field"
    assert _code(lambda: core.apply_frame_edit(MODEL, "SH9", {"start_state": "x"})) == "shot_not_found"
    assert _code(lambda: core.apply_frame_edit(MODEL, "SH1", {"start_state": "Start."})) == "nothing_to_change"
    assert _code(lambda: core.apply_frame_edit(MODEL, "SH1", {})) == "nothing_to_change"


def test_resets_restore_the_model_copy_and_need_one():
    edited, _ = core.apply_frame_edit(MODEL, "SH1", {"start_state": "A", "visual_instruction": "B"})
    edited, _ = core.apply_frame_edit(edited, "SH2", {"start_state": "C"})

    one, records = core.reset_frame(edited, MODEL, "SH1")
    assert one["frames"][0] == MODEL["frames"][0] and one["frames"][1]["start_state"] == "C"
    assert records[0]["kind"] == "reset_shot" and records[0]["shotId"] == "SH1"

    everything, records = core.reset_storyboard(edited, MODEL)
    assert everything == MODEL and everything is not MODEL
    assert records[0]["kind"] == "reset_all" and records[0]["shotId"] is None

    assert _code(lambda: core.reset_frame(MODEL, MODEL, "SH1")) == "nothing_to_change"
    assert _code(lambda: core.reset_storyboard(MODEL, MODEL)) == "nothing_to_change"
    assert _code(lambda: core.reset_frame(edited, None, "SH1")) == "no_model_storyboard"
    assert _code(lambda: core.reset_storyboard(edited, None)) == "no_model_storyboard"
    assert _code(lambda: core.reset_frame(edited, MODEL, "SH9")) == "shot_not_found"


# --------------------------------------------------------------------------- frame history (#1019)


def test_image_prompt_snapshot_cases():
    snap = core.image_prompt_snapshot
    assert snap({"imagePrompt": "kept", "prompt": "new", "status": "done", "imageKey": "k"}) == "kept"
    assert snap({"prompt": "p", "status": "done", "imageKey": "k"}) == "p"
    assert snap({"prompt": "p", "status": "failed", "imageKey": "k"}) is None
    assert snap({"prompt": "p", "status": "drawing", "imageKey": "k"}) is None
    assert snap({"prompt": "p", "status": "queued", "imageKey": "k"}) is None
    assert snap({"prompt": "p", "status": "done"}) is None
    assert snap({}) is None


def test_history_entry_shape_uses_snapshot():
    previous = {
        "imageKey": "k1", "imageUrl": "u1", "drawnAt": "t1", "costUsd": 0.04,
        "prompt": "NEW TEXT", "imagePrompt": "image text", "status": "drawing",
    }
    assert core.history_entry(previous) == {
        "imageKey": "k1", "imageUrl": "u1", "drawnAt": "t1", "prompt": "image text", "costUsd": 0.04,
    }
    pre_ship = {"imageKey": "k", "imageUrl": "u", "drawnAt": "t", "prompt": "p", "status": "done"}
    entry = core.history_entry(pre_ship)
    assert entry["prompt"] == "p" and entry["costUsd"] is None


def _frame():
    return {
        "status": "done", "imageKey": "cur", "imageUrl": "cur-url", "drawnAt": "t2", "costUsd": 0.05,
        "prompt": "T", "imagePrompt": "T",
        "history": [
            {"imageKey": "old", "imageUrl": "old-url", "drawnAt": "t1", "prompt": "T", "costUsd": 0.04},
            {"imageKey": "other", "imageUrl": "o-url", "drawnAt": "t0", "prompt": "Older", "costUsd": None},
            {"imageKey": "bare", "imageUrl": "b-url", "drawnAt": "tb"},
        ],
    }


def test_restore_frame_swaps_current_and_entry():
    frame = _frame()
    fields = core.restore_frame(frame, "old", "T")
    assert fields["imageKey"] == "old" and fields["imageUrl"] == "old-url"
    assert fields["drawnAt"] == "t1" and fields["costUsd"] == 0.04
    assert fields["prompt"] == "T" and fields["imagePrompt"] == "T"
    assert fields["status"] == "done" and fields["error"] is None
    keys = [e["imageKey"] for e in fields["history"]]
    assert keys == ["other", "bare", "cur"]
    assert fields["history"][-1] == {
        "imageKey": "cur", "imageUrl": "cur-url", "drawnAt": "t2", "prompt": "T", "costUsd": 0.05,
    }
    assert "approval" not in fields and "references" not in fields
    assert len(frame["history"]) == 3  # input untouched


def test_restore_frame_errors():
    import pytest

    with pytest.raises(core.Rc3FrameRestoreError) as e:
        core.restore_frame(_frame(), "missing", "T")
    assert e.value.code == "entry_not_found"
    with pytest.raises(core.Rc3FrameRestoreError) as e:
        core.restore_frame(_frame(), "other", "T")
    assert e.value.code == "entry_older_text"
    with pytest.raises(core.Rc3FrameRestoreError) as e:
        core.restore_frame(_frame(), "bare", "T")
    assert e.value.code == "entry_older_text"


def test_restore_frame_after_failed_draw_keeps_outgoing_text():
    frame = _frame()
    frame.update({"status": "failed", "prompt": "NEWER", "imagePrompt": "T"})
    fields = core.restore_frame(frame, "old", "T")
    assert fields["history"][-1]["prompt"] == "T"


def test_restore_cases_fixture():
    path = Path(__file__).parent / "fixtures" / "rc3_frame_restore_cases.json"
    for case in json.loads(path.read_text(encoding="utf-8"))["cases"]:
        frame = {"imageKey": "cur", "history": [{"imageKey": "e", "prompt": case["entryPrompt"]}]}
        current = core.frame_prompt(case["storyboardFrame"])
        try:
            core.restore_frame(frame, "e", current)
            ok = True
        except core.Rc3FrameRestoreError:
            ok = False
        assert ok == case["restorable"], case["name"]


def test_shot_directions_pin_matches_shared_fixture():
    from pathlib import Path

    cases = json.loads(
        (Path(__file__).parent / "fixtures" / "rc3_shot_currency_cases.json").read_text(
            encoding="utf-8"
        )
    )["pins"]
    assert core.shot_directions(cases["direction"]) == cases["shotDirections"]


# --- #1027 S5: the direction note ----------------------------------------------------------


def _pinned():
    from pathlib import Path

    pins = json.loads(
        (Path(__file__).parent / "fixtures" / "rc3_shot_currency_cases.json").read_text(encoding="utf-8")
    )["pins"]
    direction_doc = {"direction": pins["direction"]}
    storyboard_doc = {
        "storyboard": {"frames": [{"shot_id": "SH1"}, {"shot_id": "SH2"}]},
        "shotDirections": dict(pins["shotDirections"]),
    }
    return direction_doc, storyboard_doc


def test_direction_changed_shots_names_only_the_edited_shot_and_clears_when_edited_back():
    direction_doc, board = _pinned()
    assert core.direction_changed_shots(direction_doc, board) == []
    edited = {"direction": json.loads(json.dumps(direction_doc["direction"]))}
    edited["direction"]["shots"][1]["purpose"] = "changed"
    assert core.direction_changed_shots(edited, board) == ["SH2"]
    assert core.direction_changed_shots(direction_doc, board) == []


def test_keep_frame_and_refresh_follow_the_note():
    direction_doc, board = _pinned()
    edited = {"direction": json.loads(json.dumps(direction_doc["direction"]))}
    edited["direction"]["shots"][1]["purpose"] = "changed"
    storyboard, records = core.keep_frame(board, edited, "SH2")
    assert storyboard == board["storyboard"]
    assert [(r["kind"], r["shotId"]) for r in records] == [("keep", "SH2")]
    assert core.refresh_shot_directions(edited, board, ["SH2"]) == {
        "SH2": core.shot_directions(edited["direction"])["SH2"]
    }
    for shot_id, code in (("NOPE", "shot_not_found"), ("SH1", "nothing_to_change")):
        with pytest.raises(core.Rc3StoryboardEditError) as exc:
            core.keep_frame(board, edited, shot_id)
        assert exc.value.code == code


def test_a_storyboard_without_pins_has_no_direction_note():
    direction_doc, board = _pinned()
    del board["shotDirections"]
    assert core.direction_changed_shots(direction_doc, board) == []
    assert core.refresh_shot_directions(direction_doc, board, ["SH1"]) is None


# --- #1037 D7: text cards in the frame request ----------------------------------------------

_CARD = {"itemId": "I_NOTE", "text": "가자", "imageRef": "https://cdn/card.png"}


def _scene_frame(extra=()):
    return {"shot_id": "A", "start_state": "S", "visual_instruction": "V", "asset_ids": ["ITEM:I_NOTE", *extra]}


def _scene_sources(extra=()):
    sources = {"ITEM:I_NOTE": {"name": "쪽지", "imageRef": "https://cdn/0.png", "sheetType": "prop"}}
    for asset_id in extra:
        sources[asset_id] = {"name": asset_id, "imageRef": f"https://cdn/{asset_id}.png", "sheetType": "prop"}
    return sources


def test_frame_request_without_cards_is_unchanged():
    out = core.frame_request(_scene_frame(), _scene_sources())
    assert set(out) == {"prompt", "references"}
    assert core.frame_request(_scene_frame(), _scene_sources(), None) == out
    assert core.frame_request(_scene_frame(), _scene_sources(), []) == out


def test_frame_request_with_cards_keeps_references_and_prompt_and_adds_the_rest():
    base = core.frame_request(_scene_frame(), _scene_sources())
    out = core.frame_request(_scene_frame(), _scene_sources(), [_CARD])
    assert out["prompt"] == base["prompt"] and out["references"] == base["references"]
    assert out["sceneTextNoRoom"] is False
    assert out["sceneTextRefs"] == [
        {
            "itemId": "I_NOTE",
            "text": "가자",
            "imageRef": "https://cdn/card.png",
            "name": "the words written on 쪽지 (show exactly '가자')",
        }
    ]
    assert out["sentPrompt"] == (
        base["prompt"] + "\n\nThe words written on 쪽지 read exactly '가자'; no other writing on it."
    )


def test_frame_request_over_the_reference_limit_keeps_the_sheets_and_flags():
    limit = core.GEMINI_IMAGE_CONSTRAINTS.max_reference_images
    extra = [f"CHAR:C_{i}" for i in range(1, limit)]
    out = core.frame_request(_scene_frame(extra), _scene_sources(extra), [_CARD])
    assert len(out["references"]) == limit
    assert out["sceneTextRefs"] == [] and out["sceneTextNoRoom"] is True and "sentPrompt" not in out
