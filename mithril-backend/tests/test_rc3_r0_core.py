"""R0 of the room audit (owner 2026-11-19: "Approve all, build R0"): the pure parts.

R0.1 the effective configuration and its sources; R0.2 the staging status of a shot and of an edited direction; R0.3
the background binding of shots and frames and its explicit repair; R0.4 the reference budget, stale plates and views,
and the picture trail. Offline and $0: nothing reads a store or calls a provider.
"""

import pytest

from app.config import Settings
from app.core import (
    rc3_background_binding as bb,
)
from app.core import (
    rc3_env_config,
    rc3_env_trace,
    rc3_places,
    rc3_reference_budget,
    rc3_scene_graph,
    rc3_staging_status,
    rc3_storyboard,
    rc3_zone_views,
)
from app.core.reference_binding import (
    MAX_REFERENCE_IMAGES,
    ordered_references,
    ordered_references_with_drops,
)

# --- R0.1: the effective configuration --------------------------------------------------------------------------------


def _settings(**env):
    return Settings(_env_file=None, **env)


def test_each_switch_says_where_its_value_came_from():
    s = _settings(rc3_quality_profile="rc3.v2", rc3_room_rules_enabled=True, rc3_place_sets_enabled=False)
    rec = rc3_env_config.record(s, bible=None)
    assert rec["schema"] == 1 and rec["profile"] == "rc3.v2" and rec["process"] == rc3_env_config.CREATOR
    assert rec["switches"]["rc3_room_rules_enabled"] is True and rec["sources"]["rc3_room_rules_enabled"] == "env"
    # the profile sets place sets on, the environment says off: the explicit value wins and says so
    assert rec["switches"]["rc3_place_sets_enabled"] is False and rec["sources"]["rc3_place_sets_enabled"] == "env"
    assert rec["switches"]["rc3_shot_spec_enabled"] is True and rec["sources"]["rc3_shot_spec_enabled"] == "profile"
    assert rec["switches"]["rc3_camera_solver_enabled"] is False
    assert rec["sources"]["rc3_camera_solver_enabled"] == "default"
    # an explicit value equal to the default is still the environment's
    assert rc3_env_config.source_of(_settings(rc3_door_model_v2_enabled=False), "rc3_door_model_v2_enabled") == "env"


def test_every_rc3_switch_and_the_render_extras_are_recorded_and_no_credential_ever():
    s = _settings()
    keys = rc3_env_config.recorded_keys(s)
    assert "rc3_keyframe_fixes_enabled" in keys and "image_reference_roles_enabled" in keys
    assert "rc3_staging_guard_enabled" in keys and "rc3_reference_integrity_enabled" in keys
    assert not [k for k in keys if any(w in k.split("_") for w in ("key", "keys", "secret", "token", "password"))]
    assert "gemini_api_key" not in keys and "ark_api_key" not in keys
    assert rc3_env_config._SECRET.search("rc3_keyframe_fixes_enabled") is None
    assert rc3_env_config._SECRET.search("rc3_vision_api_key") is not None


def test_the_digest_is_what_the_configuration_is_not_who_wrote_it():
    s = _settings(rc3_room_rules_enabled=True)
    creator, job = rc3_env_config.record(s, bible=None), rc3_env_config.record(s, process="job", bible=None)
    assert creator["digest"] == job["digest"] and creator["digest"].startswith("sha256:")
    other = rc3_env_config.record(_settings(rc3_room_rules_enabled=False), bible=None)
    assert other["digest"] != creator["digest"]
    assert rc3_env_config.digest(None) is None


def test_a_job_records_only_how_it_differs_from_its_stage_doc():
    stage = rc3_env_config.record(_settings(rc3_room_rules_enabled=True), bible=None)
    same = rc3_env_config.run_record(stage, _settings(rc3_room_rules_enabled=True), bible=None)
    assert same["sameAsStage"] is True and same["diff"] == {} and same["process"] == "job"
    changed = rc3_env_config.run_record(stage, _settings(rc3_room_rules_enabled=False), bible=None)
    assert changed["sameAsStage"] is False
    assert changed["diff"]["rc3_room_rules_enabled"] == {"value": False, "source": "env"}
    assert set(changed["diff"]) == {"rc3_room_rules_enabled"}
    # a stage doc made before R0 has no record: everything is listed
    legacy = rc3_env_config.run_record(None, _settings(), bible=None)
    assert legacy["sameAsStage"] is False and len(legacy["diff"]) == len(rc3_env_config.recorded_keys(_settings()))


def test_a_record_that_cannot_be_made_is_recorded_not_raised():
    class Broken:
        model_fields_set = set()
        rc3_quality_profile = "legacy"

    out = rc3_env_config.run_record({}, Broken(), bible=None)
    assert out["process"] == "job" and "error" in out


def test_bible_gates_are_booleans_only():
    class Bible:
        rc3_bible_review_enabled, rc3_bible_views_enabled = True, False
        rc3_bible_review_firebase_projects = "a-project-id"

    rec = rc3_env_config.record(_settings(), bible=Bible())
    assert rec["bible"] == {"reviewEnabled": True, "viewsEnabled": False}


def test_room_resolution_tells_read_roomless_and_unavailable_apart():
    rooms = {"L_A": {"envId": "e", "roomId": "r", "layoutVersion": 3, "approval": "approved", "zones": ["z"]}}
    out = rc3_env_trace.room_resolution(rooms, read=True, failed=False, places=["L_A", "L_B", "L_A", None])
    assert out == {"schema": 1, "read": True, "failed": False, "unavailable": [],
                   "byPlace": {"L_A": {"envId": "e", "roomId": "r", "layoutVersion": 3, "approval": "approved"}},
                   "roomless": ["L_B"]}
    assert rc3_env_trace.room_resolution(rooms, read=False, failed=None, places=["L_A"]) == {"schema": 1, "read": False}
    failed = rc3_env_trace.room_resolution({}, read=True, failed=True, places=["L_A"])
    assert failed["unavailable"] == ["L_A"] and failed["byPlace"] == {} and failed["roomless"] == []


def test_camera_room_comes_from_what_the_camera_core_read():
    shadow = {"status": "solved", "inputs": {"envId": "e", "roomId": "r", "layoutVersion": 2, "roomApproval": "draft"}}
    assert rc3_env_trace.camera_room(shadow) == {"read": True, "readBy": "camera_shadow", "envId": "e",
                                                 "roomId": "r", "layoutVersion": 2, "approval": "draft"}
    assert rc3_env_trace.camera_room({"status": "no_room", "inputs": {}}) == {"read": False, "status": "no_room"}
    assert rc3_env_trace.camera_room(None) == {"read": False, "status": None}


# --- R0.2: staging status ---------------------------------------------------------------------------------------------


def _direction(**fields):
    return {"direction": {"shots": [{"shot_id": "SH1", "scene_id": "S1"}, {"shot_id": "SH2", "scene_id": "S2"}]},
            "directionDigest": "d1", "sceneGraphDigest": "d1",
            "sceneGraphs": {"S1": {"graph": {"scene": {}}}, "S2": {"error": "boom"}}, **fields}


@pytest.mark.parametrize("doc,shot,expected", [
    (_direction(), "SH1", ("current", None)),
    (_direction(), "SH2", ("dropped", "scene_failed")),
    (_direction(), "SH9", ("dropped", "no_shot")),
    (_direction(directionDigest="d2"), "SH1", ("dropped", "stale_graph")),
    (_direction(sceneGraphs={}, sceneGraphDigest=None), "SH1", ("dropped", "no_graph")),
])
def test_a_shot_says_why_its_staging_would_not_be_sent(doc, shot, expected):
    out = rc3_scene_graph.staging_status(doc, shot)
    assert (out["status"], out["reason"]) == expected
    assert out["expectedDigest"] == doc["directionDigest"] and out["actualDigest"] == doc.get("sceneGraphDigest")


def test_with_the_scene_graph_off_staging_is_off_and_a_draw_records_what_went_out():
    off = rc3_scene_graph.staging_status(_direction(), "SH1", enabled=False)
    assert off["status"] == "off" and rc3_scene_graph.staging_record(off, None) == off
    current = rc3_scene_graph.staging_status(_direction(), "SH1")
    assert rc3_scene_graph.staging_record(current, "STAGING: x")["status"] == "sent"
    assert rc3_scene_graph.staging_record(current, None) == {**current, "status": "dropped", "reason": "empty"}
    stale = rc3_scene_graph.staging_status(_direction(directionDigest="d2"), "SH1")
    assert rc3_scene_graph.staging_record(stale, None)["reason"] == "stale_graph"


def test_an_edit_of_staged_shots_is_recorded_as_stale_staging():
    doc = _direction()
    assert rc3_staging_status.staging_stale_record(doc, "d2", "t") == {"since": "t", "expectedDigest": "d2",
                                                                         "actualDigest": "d1"}
    assert rc3_staging_status.staging_stale_record(doc, "d1") is None  # a reset back to the staged shots
    assert rc3_staging_status.staging_stale_record({"directionDigest": "d1"}, "d2") is None  # never staged
    assert rc3_staging_status.staging_stale(_direction(directionDigest="d2"))
    assert not rc3_staging_status.staging_stale(doc) and not rc3_staging_status.staging_stale({})


def test_only_an_approval_of_the_current_shots_that_overrode_stale_staging_with_a_reason_counts():
    approval = {"directionDigest": "d2", "override": {"reason": "positions are fine", "codes": ["STAGING_STALE"]}}
    doc = _direction(directionDigest="d2", approval=approval)
    assert rc3_staging_status.staging_overridden(doc)
    assert not rc3_staging_status.staging_overridden({**doc, "directionDigest": "d3"})
    assert not rc3_staging_status.staging_overridden(
        {**doc, "approval": {**approval, "override": {"reason": "", "codes": ["STAGING_STALE"]}}})
    assert not rc3_staging_status.staging_overridden(
        {**doc, "approval": {**approval, "override": {"reason": "ok ok ok ok", "codes": ["OTHER"]}}})


def test_stale_staging_can_be_overridden_with_a_reason_or_cleared_by_a_rerun():
    from app.core import rc3_workflow

    assert rc3_workflow.repairs_for("STAGING_STALE") == ("override", "rerun")
    assert rc3_workflow.overridable("STAGING_STALE")
    assert not rc3_workflow.overridable("SHOT_BACKGROUND_MISSING")


# --- R0.3: background binding ------------------------------------------------------------------------------------------

SCRIPT = {"scenes": [{"scene_id": "S1", "location_ref": "L_ROOM"}, {"scene_id": "S2", "location_ref": "L_FIELD"},
                     {"scene_id": "S3", "location_ref": "L_NOSHEET"}]}
ASSETS = [{"asset_id": "BG:L_ROOM", "entity_ref": "L_ROOM", "kind": "background"},
          {"asset_id": "BG:L_FIELD", "entity_ref": "L_FIELD", "kind": "background"},
          {"asset_id": "CHAR:C_A", "entity_ref": "C_A", "kind": "character"}]
DIRECTION = {"shots": [{"shot_id": "SH1", "scene_id": "S1", "asset_ids": ["CHAR:C_A", "BG:L_ROOM"]},
                       {"shot_id": "SH2", "scene_id": "S1", "asset_ids": ["CHAR:C_A"]},
                       {"shot_id": "SH3", "scene_id": "S1", "asset_ids": ["BG:L_FIELD"]},
                       {"shot_id": "SH4", "scene_id": "S1", "asset_ids": ["BG:L_ROOM", "BG:L_FIELD"]},
                       {"shot_id": "SH5", "scene_id": "S3", "asset_ids": ["CHAR:C_A"]}]}


def test_each_shot_is_bound_to_its_own_scene_background():
    ids = set(bb.backgrounds_by_place(ASSETS).values())
    shots = {s["shot_id"]: s for s in DIRECTION["shots"]}
    results = {sid: bb.binding(s["asset_ids"], *bb.expected_background(s, SCRIPT, ASSETS), ids)
               for sid, s in shots.items()}
    assert [(sid, r["status"], r["code"]) for sid, r in results.items()] == [
        ("SH1", "ok", None), ("SH2", "missing", "BACKGROUND_MISSING"), ("SH3", "foreign", "BACKGROUND_FOREIGN"),
        ("SH4", "extra", "BACKGROUND_EXTRA"), ("SH5", "no_sheet", "PLACE_WITHOUT_BACKGROUND")]
    assert results["SH3"]["expected"] == "BG:L_ROOM" and results["SH3"]["found"] == ["BG:L_FIELD"]


def test_the_direction_check_errors_on_missing_and_foreign_only_and_details_every_problem():
    errors, details = bb.direction_check(DIRECTION, SCRIPT, ASSETS)
    assert errors == ["SHOT_BACKGROUND_MISSING", "SHOT_BACKGROUND_FOREIGN"]
    assert [(d["shotId"], d["code"]) for d in details] == [
        ("SH2", "SHOT_BACKGROUND_MISSING"), ("SH3", "SHOT_BACKGROUND_FOREIGN"), ("SH4", "SHOT_BACKGROUND_EXTRA"),
        ("SH5", "PLACE_WITHOUT_BACKGROUND")]


def test_a_frame_marked_no_background_is_exempt_only_while_it_has_none():
    frames = [{"shot_id": "SH1", "asset_ids": ["CHAR:C_A"]}, {"shot_id": "SH2", "asset_ids": ["BG:L_FIELD"]}]
    exceptions = {"SH1": {"kind": "no_background", "reason": "black insert"},
                  "SH2": {"kind": "no_background", "reason": "black insert"}}
    errors, details = bb.frames_check(frames, DIRECTION, SCRIPT, ASSETS, exceptions)
    assert errors == ["FRAME_BACKGROUND_FOREIGN"] and [d["shotId"] for d in details] == ["SH2"]
    assert bb.frame_binding(frames[0], DIRECTION, SCRIPT, ASSETS, exceptions["SH1"])["status"] == "exempt"
    # a frame of a shot that is not in the direction is check_frames' own coverage error, not a binding one
    assert bb.frames_check([{"shot_id": "SH9", "asset_ids": []}], DIRECTION, SCRIPT, ASSETS) == ([], [])


def test_the_storyboard_check_adds_binding_errors_only_with_the_switch_on():
    storyboard = {"frames": [{"shot_id": s["shot_id"], "asset_ids": ["CHAR:C_A"], "start_state": "s",
                              "visual_instruction": "v"} for s in DIRECTION["shots"]]}
    doc = {"direction": DIRECTION, "assets": ASSETS}
    off_errors, off_details = rc3_storyboard.full_check(storyboard, doc, SCRIPT, 10, None, False)
    on_errors, on_details = rc3_storyboard.full_check(storyboard, doc, SCRIPT, 10, None, True)
    assert "FRAME_BACKGROUND_MISSING" not in off_errors and "FRAME_BACKGROUND_MISSING" in on_errors
    assert off_details == on_details and {d["code"] for d in on_details} == {"FRAME_BACKGROUND_MISSING",
                                                                             "PLACE_WITHOUT_BACKGROUND"}
    assert off_errors == rc3_storyboard.check_frames(storyboard, DIRECTION, 10, ASSETS)


def _storyboard(*frames):
    return {"frames": [{"shot_id": sid, "asset_ids": ids, "start_state": "s", "visual_instruction": "v"}
                       for sid, ids in frames]}


def test_the_repair_puts_the_scene_background_back_and_clears_a_no_background_mark():
    doc = {"direction": DIRECTION, "assets": ASSETS}
    sb = _storyboard(("SH3", ["CHAR:C_A", "BG:L_FIELD"]))
    new, exceptions, records = rc3_storyboard.apply_binding_action(
        sb, doc, SCRIPT, "SH3", "use_scene_background", {"SH3": {"kind": "no_background"}}, None, {"id": "u"}, "t")
    assert new["frames"][0]["asset_ids"] == ["CHAR:C_A", "BG:L_ROOM"] and exceptions == {}
    assert records == [{"kind": "binding", "shotId": "SH3", "field": "asset_ids", "action": "use_scene_background",
                        "before": ["CHAR:C_A", "BG:L_FIELD"], "after": ["CHAR:C_A", "BG:L_ROOM"]}]
    assert sb["frames"][0]["asset_ids"] == ["CHAR:C_A", "BG:L_FIELD"]  # the input is not changed


def test_marking_no_background_needs_a_reason_and_drops_every_background():
    doc = {"direction": DIRECTION, "assets": ASSETS}
    sb = _storyboard(("SH3", ["CHAR:C_A", "BG:L_FIELD"]))
    with pytest.raises(rc3_storyboard.Rc3StoryboardEditError) as exc:
        rc3_storyboard.apply_binding_action(sb, doc, SCRIPT, "SH3", "mark_no_background", None, "short", {}, "t")
    assert exc.value.code == "reason_required"
    new, exceptions, _ = rc3_storyboard.apply_binding_action(
        sb, doc, SCRIPT, "SH3", "mark_no_background", None, "  a black insert card  ", {"id": "u", "name": "Kim"}, "t")
    assert new["frames"][0]["asset_ids"] == ["CHAR:C_A"]
    assert exceptions == {"SH3": {"kind": "no_background", "reason": "a black insert card",
                                  "by": {"id": "u", "name": "Kim"}, "at": "t"}}


@pytest.mark.parametrize("shot,action,code", [
    ("SH5", "use_scene_background", "no_scene_background"),  # the place has no sheet
    ("SH1", "use_scene_background", "nothing_to_change"),
    ("SH9", "use_scene_background", "shot_not_found"),
    ("SH1", "draw_it_anyway", "unknown_action"),
])
def test_a_repair_that_cannot_apply_is_refused(shot, action, code):
    doc = {"direction": DIRECTION, "assets": ASSETS}
    sb = _storyboard(("SH1", ["CHAR:C_A", "BG:L_ROOM"]), ("SH5", ["CHAR:C_A"]), ("SH9", []))
    with pytest.raises(rc3_storyboard.Rc3StoryboardEditError) as exc:
        rc3_storyboard.apply_binding_action(sb, doc, SCRIPT, shot, action, None, None, {}, "t")
    assert exc.value.code == code


# --- R0.4: reference budget -------------------------------------------------------------------------------------------

SPEC = {"visibleCast": [{"entityId": "C_A"}, {"entityId": "C_B"}], "props": [{"entityId": "I_PHONE"}]}


def _refs():
    return [
        {"assetId": "CHAR:C_A", "role": "sheet", "crop": "face", "imageRef": "a-face"},
        {"assetId": "CHAR:C_A", "role": "sheet", "crop": "body", "imageRef": "a-body"},
        {"assetId": "CHAR:C_B", "role": "sheet", "crop": "face", "imageRef": "b-face"},
        {"assetId": "CHAR:C_B", "role": "sheet", "crop": "body", "imageRef": "b-body"},
        {"assetId": "CHAR:C_Z", "role": "sheet", "imageRef": "z-sheet"},  # not in frame
        {"assetId": "ITEM:I_PHONE", "role": "sheet", "imageRef": "phone"},
        {"assetId": "ITEM:I_BAG", "role": "sheet", "imageRef": "bag"},  # not in frame
        {"assetId": "BG:L_ROOM", "role": "background", "imageRef": "room"},
        {"assetId": "BG:L_FIELD", "role": "background", "imageRef": "field"},
        {"assetId": "FX:fire", "role": "sheet", "imageRef": "fire"},
    ]


def test_every_reference_gets_a_kind_and_a_tier():
    kinds = [(e["kind"], e["tier"]) for e in rc3_reference_budget.classify(_refs(), SPEC)]
    assert kinds == [("crop_face", "optional"), ("crop_body", "mandatory"), ("crop_face", "optional"),
                     ("crop_body", "mandatory"), ("sheet_not_in_frame", "optional"), ("item", "mandatory"),
                     ("sheet_not_in_frame", "optional"), ("background", "mandatory"),
                     ("background_extra", "optional"), ("effect", "optional")]
    # without a shot spec nothing can be told optional (but a second background is still extra)
    no_spec = [e["kind"] for e in rc3_reference_budget.classify(_refs(), None)]
    assert "sheet_not_in_frame" not in no_spec and no_spec[4] == "sheet" and no_spec[6] == "item"


@pytest.mark.parametrize("budget,omitted", [
    (10, []),
    (8, ["z-sheet", "bag"]),  # the last of a kind goes first: bag, then the character not in frame
    (6, ["z-sheet", "bag", "field", "fire"]),
    (4, ["z-sheet", "bag", "field", "fire", "b-face", "a-face"]),  # D12: faces last, the last character's first
])
def test_optional_references_go_in_the_set_order(budget, omitted):
    plan = rc3_reference_budget.fit(rc3_reference_budget.classify(_refs(), SPEC), budget)
    assert sorted(e["ref"]["imageRef"] for e in plan["omitted"]) == sorted(omitted)
    assert len(plan["keep"]) <= budget and not plan["exceeded"]
    assert all(e["reason"] == "budget" for e in plan["omitted"])
    # the kept references keep their order
    assert [e["slot"] for e in plan["keep"]] == sorted(e["slot"] for e in plan["keep"])


def test_a_character_whose_face_crop_is_all_it_has_keeps_it():
    # 사방신 ep.1 direction #7, shots 06-10: after an outfit change only the face crop is sent
    refs = [{"assetId": "CHAR:C_A", "role": "sheet", "crop": "face", "imageRef": "a-face"},
            {"assetId": "CHAR:C_B", "role": "sheet", "crop": "face", "imageRef": "b-face"},
            {"assetId": "CHAR:C_B", "role": "sheet", "crop": "body", "imageRef": "b-body"},
            {"assetId": "BG:L_ROOM", "role": "background", "imageRef": "room"}]
    entries = rc3_reference_budget.classify(refs, SPEC)
    assert [(e["kind"], e["tier"]) for e in entries] == [("crop_face", "mandatory"), ("crop_face", "optional"),
                                                         ("crop_body", "mandatory"), ("background", "mandatory")]
    plan = rc3_reference_budget.fit(entries, 3)
    assert [e["ref"]["imageRef"] for e in plan["omitted"]] == ["b-face"] and not plan["exceeded"]
    assert rc3_reference_budget.fit(entries, 2)["exceeded"]  # C_A's only image is never dropped


def test_mandatory_references_are_never_dropped_and_say_when_they_do_not_fit():
    plan = rc3_reference_budget.fit(rc3_reference_budget.classify(_refs(), SPEC), 3)
    assert plan["exceeded"] and [e["kind"] for e in plan["keep"]] == ["crop_body", "crop_body", "item", "background"]


def test_a_repeated_image_is_left_out_once_as_a_duplicate():
    refs = [{"assetId": "BG:L_ROOM", "role": "background", "imageRef": "room"},
            {"assetId": "BG:L_ROOM", "role": "background", "imageRef": "room"}]
    plan = rc3_reference_budget.fit(rc3_reference_budget.classify(refs, SPEC), 10)
    assert [e["reason"] for e in plan["omitted"]] == ["duplicate"] and len(plan["keep"]) == 1


def test_the_style_anchor_counts_against_the_budget_and_the_record_shows_it():
    assert rc3_reference_budget.budget_for(10, 1) == 9 and rc3_reference_budget.budget_for(1, 3) == 0
    entry = rc3_reference_budget.continuity_entry("previous_shot", "SH1", "k1", "continuity")
    rec = rc3_reference_budget.record("m", 10, 1, [entry], [{**entry, "reason": "budget"}], True)
    assert rec == {"provider": "m", "max": 10, "anchors": 1, "budget": 9, "applied": True,
                   "sent": [{"kind": "previous_shot", "tier": "optional", "role": "continuity", "imageRef": "k1",
                             "shotId": "SH1"}],
                   "omitted": [{"kind": "previous_shot", "tier": "optional", "role": "continuity", "imageRef": "k1",
                                "shotId": "SH1", "reason": "budget"}]}


def test_seedance_drops_past_its_maximum_are_now_returned():
    urls = [f"u{i}" for i in range(12)]
    ordered, dropped = ordered_references_with_drops("start", None, urls, [f"id{i}" for i in range(12)])
    assert ordered == ordered_references("start", None, urls, [f"id{i}" for i in range(12)])
    assert len(ordered) == MAX_REFERENCE_IMAGES and [d.url for d in dropped] == ["u8", "u9", "u10", "u11"]
    assert [d.id for d in dropped] == ["id8", "id9", "id10", "id11"]
    assert ordered_references_with_drops("start", None, ["start", "u1"], None)[1] == []  # a repeat is not a drop


# --- R0.4: stale plates and views, the picture trail ------------------------------------------------------------------


def test_a_stale_plate_is_never_picked_with_integrity_on():
    views = [{"name": "bed-old", "faces": "left", "imageRef": "old", "stale": True},
             {"name": "bed", "faces": "left", "imageRef": "new", "peopleCheck": "pass"}]
    assert rc3_places.pick_plate(views, "left")["name"] == "bed-old"  # today's behaviour, switch off
    assert rc3_places.pick_plate(views, "left", skip_stale=True)["name"] == "bed"
    assert rc3_places.pick_plate(views[:1], "left", skip_stale=True) is None
    assert rc3_places.stale_plates(views, "left") == ["bed-old"] and rc3_places.stale_plates(views, "far") == []


def _background(medium="m1", base="m0"):
    return {"id": "bg1", "description": "a room", "angles": [
        {"angle": "medium", "imageRef": medium},
        {"angle": "view:desk", "rc3View": True, "description": "the desk corner", "imageRef": "desk", "baseImageRef": base},
    ]}


def test_a_view_drawn_from_an_earlier_master_is_marked_and_skipped():
    views = rc3_zone_views.views_of(_background())
    assert views[1]["stale"] is True and "stale" not in views[0]
    assert "stale" not in rc3_zone_views.views_of(_background(base="m1"))[1]
    sources = {"BG:L1": {"sheetType": "background", "docId": "bg1", "imageRef": "m1"}}
    picked = rc3_zone_views.sources_for_shot(sources, [_background()], ["the desk corner"])
    assert picked["BG:L1"]["imageRef"] == "desk"  # switch off: as before
    skipped = rc3_zone_views.sources_for_shot(sources, [_background()], ["the desk corner"], skip_stale=True)
    assert skipped["BG:L1"] == sources["BG:L1"]  # only the master is left, so the pin stands


def test_an_active_state_sheet_is_never_replaced_by_a_view():
    sources = {"BG:L1": {"sheetType": "background", "docId": "bg1", "imageRef": "burnt", "stateKey": "burnt"}}
    out = rc3_zone_views.sources_for_shot(sources, [_background(base="m1")], ["the desk corner"],
                                          locked=rc3_env_trace.state_locked(sources))
    assert out["BG:L1"] == sources["BG:L1"]
    assert rc3_env_trace.state_locked({"CHAR:C_A": {"stateKey": "x"}}) == frozenset()


def test_the_trail_says_which_picture_was_sent_and_what_it_replaced():
    pinned = {"BG:L1": {"sheetType": "background", "imageRef": "m1"}, "CHAR:C_A": {"imageRef": "a"}}
    trail = rc3_env_trace.PictureTrail(pinned)
    trail.step(rc3_env_trace.STATE_SHEET, {**pinned, "BG:L1": {**pinned["BG:L1"], "imageRef": "burnt"}})
    trail.step(rc3_env_trace.ZONE_VIEW, {"BG:L1": {"sheetType": "background", "imageRef": "desk", "view": "view:desk"}})
    trail.step(rc3_env_trace.PLATE, {"BG:L1": {"sheetType": "background", "imageRef": "m1", "view": "medium"}},
               {"BG:L1": {"fallback": {"from": "view:desk"}}})
    picture = trail.picture("BG:L1", {"people": "fail", "stalePlates": ["bed-old"]})
    assert picture == {"source": "master_fallback", "view": "medium", "imageRef": "m1", "peopleCheck": "fail",
                       "stale": False, "skippedStale": ["bed-old"],
                       "replaced": [{"source": "state_sheet", "view": None}, {"source": "zone_view", "view": "view:desk"}]}
    assert trail.picture("BG:L1")["peopleCheck"] is None
    assert rc3_env_trace.PictureTrail({}).picture("BG:X")["source"] == "direction_pin"


def test_the_warnings_a_person_should_see():
    trace = rc3_env_trace.frame_trace(
        staging={"status": "dropped", "reason": "stale_graph"}, camera_shadow=None,
        backgrounds=[{"picture": {"peopleCheck": "fail", "replaced": [{"source": "state_sheet"}]},
                      "placeRecord": {"readFromCurrent": False}}],
        set_kind=None, set_record=None, binding=None, references=None)
    assert trace["warnings"] == ["STAGING_NOT_SENT", "BACKGROUND_PEOPLE_CHECK_FAILED",
                                 "PLACE_RECORD_FROM_OLD_PICTURE", "STATE_SHEET_REPLACED"]
    assert trace["set"] == {"kind": None} and trace["room"] == {"read": False, "status": None}
    assert rc3_env_trace.record_info({"version": 2, "updatedBy": {"by": "pd"}}, "m1") == {
        "version": 2, "updatedBy": "pd", "readFromCurrent": None}
    assert rc3_env_trace.record_info({"version": 1, "readFrom": "m0"}, "m1")["readFromCurrent"] is False
    assert rc3_env_trace.record_info(None, "m1") is None
