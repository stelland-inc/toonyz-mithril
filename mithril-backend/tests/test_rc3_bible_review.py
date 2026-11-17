"""RC4 E2-1: the rules of the owner's layout review (design §4.10, §14.3, T2; E2-D1, D3, D4, D8, D9; Q1-Q3).

Synthetic fixtures only: the design's shared fixture F1, Host's flat (§15.1). No Firestore, no network, no model.
"""

import pathlib

import pytest

from app.core import rc3_bible_review as review
from app.core.rc3_bible_bindings import BindingError

OWNER = "owner:u1"
AT = "2026-11-17T00:00:00Z"
CHECKLIST = {"structure": "ok", "connectivity": "ok", "objects": "ok", "spatialConsistency": "ok", "views": "ok"}


def host_bedroom(shape="unknown"):
    """F1's bedroom as a layout version at the qualitative level: objects against walls, no coordinates."""
    return {
        "version": 2, "kind": "master_selection", "shape": {"type": shape},
        "objects": [
            {"objectId": "obj_aircon", "category": "fixture", "against": "N", "order": 1, "continuityEssential": True},
            {"objectId": "obj_desk", "category": "furniture", "against": "N", "order": 2, "continuityEssential": True},
            {"objectId": "obj_bed", "category": "furniture", "against": "E", "order": 1, "continuityEssential": True},
            {"objectId": "obj_wardrobe", "category": "furniture", "against": "S", "continuityEssential": True},
            {"objectId": "obj_cup", "category": "prop", "against": "N", "continuityEssential": False},
            {"objectId": "obj_ceiling_light", "category": "fixture", "against": None, "continuityEssential": True},
        ],
    }


VIEWS = [{"viewId": "view_master", "faces": "N", "kind": "sheet_master"},
         {"viewId": "view_desk", "faces": "W", "kind": "plate"},
         {"viewId": "view_hall", "faces": None, "kind": "plate"}]


# --- checks (E2-D3, Q1) -------------------------------------------------------------------------------------------


def test_with_todays_data_every_check_is_not_computable_with_a_reason_and_none_is_clear():
    checks = review.approval_checks(host_bedroom(), VIEWS)
    assert [c["code"] for c in checks] == list(review.APPROVAL_CHECKS)
    assert {c["status"] for c in checks} == {review.NOT_COMPUTABLE}
    assert all(c["reason"].strip() for c in checks)
    assert "E5" in checks[0]["reason"] and "coordinates" in checks[1]["reason"] and "E2-6" in checks[2]["reason"]


def test_object_unseen_lists_the_essential_objects_but_an_unchecked_view_is_not_evidence():
    unseen = review.approval_checks(host_bedroom(), VIEWS)[3]
    assert unseen["status"] == review.NOT_COMPUTABLE and "E2-6" in unseen["reason"]
    assert [(i["objectId"], i["wall"], i["draftedViewFacesWall"]) for i in unseen["items"]] == [
        ("obj_aircon", "N", True), ("obj_bed", "E", False), ("obj_ceiling_light", None, False),
        ("obj_desk", "N", True), ("obj_wardrobe", "S", False)]  # the cup is not essential


@pytest.mark.parametrize("version,views,connections", [
    (None, [], None),
    ({}, None, []),
    (host_bedroom("rect"), VIEWS, [{"connId": "conn_bed_hall"}]),
    (host_bedroom(), [{"faces": "E"}, {"faces": "S"}, {"faces": "N"}, {"faces": "W"}], None),  # every wall faced
])
def test_no_input_makes_a_check_clear_or_open_in_e2_1(version, views, connections):
    checks = review.approval_checks(version, views, connections)
    assert {c["status"] for c in checks} == {review.NOT_COMPUTABLE}


def test_known_data_changes_the_reason_not_the_status():
    plain = review.approval_checks(host_bedroom(), VIEWS)
    richer = review.approval_checks(host_bedroom("rect"), VIEWS, [{"connId": "c1"}, {"connId": "c2"}])
    assert richer[0]["reason"] != plain[0]["reason"] and "2 room connection(s)" in richer[0]["reason"]
    assert richer[1]["reason"] != plain[1]["reason"] and "rect" in richer[1]["reason"]
    assert [c["status"] for c in richer] == [c["status"] for c in plain]


# --- RC4 E2-4.2 (F4): a stable key and parameters for every reason ---------------------------------------------------

# The six English sentences as they read before E2-4.2, byte for byte (D2): the UI's English and every stored record.
REASONS = {
    "conn_none": "no room connections are recorded for this environment (connected rooms arrive in E5)",
    "conn_unchecked": "2 room connection(s) are recorded, but their geometry is not checked before E5",
    "overlap_unknown": "the room's shape and position are unknown: layouts carry no coordinates (E2-D6)",
    "overlap_shape": "the room has a rect shape, but room footprints are not compared before E5",
    "view_unchecked": "no view has been checked against the layout yet: view checks arrive in E2-6",
    "object_unseen": "no view can be approved before E2-6, so whether an approved view shows each of the 5 essential "
                     "object(s) is not known",
}


def _by_key(checks):
    return {c["reasonKey"]: c for c in checks}


def test_every_reason_has_a_stable_key_and_its_english_sentence_is_unchanged():
    plain = review.approval_checks(host_bedroom(), VIEWS)
    richer = review.approval_checks(host_bedroom("rect"), VIEWS, [{"connId": "c1"}, {"connId": "c2"}])
    assert [c["reasonKey"] for c in plain] == ["conn_none", "overlap_unknown", "view_unchecked", "object_unseen"]
    assert [c["reasonKey"] for c in richer] == ["conn_unchecked", "overlap_shape", "view_unchecked", "object_unseen"]
    seen = {**_by_key(plain), **_by_key(richer)}
    # RC4 E2-6 adds the keys of a computed ENV_VIEW_CONFLICT (tests/test_rc3_bible_views.py); E2-1's six are unchanged.
    assert set(seen) == set(REASONS) and set(REASONS) <= set(review.CHECK_REASON_KEYS)
    assert {key: c["reason"] for key, c in seen.items()} == REASONS


def test_reason_params_carry_the_values_their_sentence_names():
    richer = _by_key(review.approval_checks(host_bedroom("rect"), VIEWS, [{"connId": "c1"}, {"connId": "c2"}]))
    assert richer["conn_unchecked"]["params"] == {"n": 2}
    assert richer["overlap_shape"]["params"] == {"shape": "rect"}  # the raw value (D4)
    assert richer["object_unseen"]["params"] == {"n": 5} and len(richer["object_unseen"]["items"]) == 5
    plain = _by_key(review.approval_checks(host_bedroom(), VIEWS))
    assert plain["conn_none"]["params"] == plain["overlap_unknown"]["params"] == plain["view_unchecked"]["params"] == {}
    empty = _by_key(review.approval_checks(None, []))
    assert empty["object_unseen"]["params"] == {"n": 0} and "each of the 0 essential" in empty["object_unseen"]["reason"]
    for value in (richer["conn_unchecked"]["params"]["n"], richer["object_unseen"]["params"]["n"]):
        assert type(value) is int
    assert type(richer["overlap_shape"]["params"]["shape"]) is str


def test_an_approval_records_the_checks_without_their_keys():
    checks = review.approval_checks(host_bedroom(), VIEWS)
    record = review.approval_review(checks, CHECKLIST, version=2, by=OWNER, at=AT)
    assert [set(c) for c in record["checks"]] == [{"code", "status", "reason"}] * 4
    assert [c["reason"] for c in record["checks"]] == [c["reason"] for c in checks]


# --- checklist ----------------------------------------------------------------------------------------------------


def test_a_flat_or_wrapped_checklist_is_recorded_for_its_version():
    flat = review.checklist({**CHECKLIST, "views": {"status": "issue", "note": "  S wall uncovered  "}},
                            version=2, by=OWNER, at=AT)
    assert flat["version"] == 2 and (flat["by"], flat["at"]) == (OWNER, AT)
    assert flat["items"]["views"] == {"status": "issue", "note": "S wall uncovered"}
    assert flat["items"]["structure"] == {"status": "ok", "note": None}
    wrapped = review.checklist({"version": 2, "items": CHECKLIST}, version=2, by=OWNER, at=AT)
    assert wrapped["items"] == review.checklist(CHECKLIST, version=2, by=OWNER, at=AT)["items"]
    assert list(wrapped["items"]) == list(review.CHECKLIST_ITEMS)


@pytest.mark.parametrize("raw", [
    None, {}, [], "ok",
    {k: v for k, v in CHECKLIST.items() if k != "objects"},
    {**CHECKLIST, "lighting": "ok"},
    {**CHECKLIST, "views": "fine"},
    {**CHECKLIST, "views": {"status": "issue"}},
    {**CHECKLIST, "views": {"status": "issue", "note": "   "}},
    {"items": CHECKLIST, "comment": "extra top-level key"},
    {"items": ["structure"]},
])
def test_an_incomplete_or_invalid_checklist_is_refused(raw):
    with pytest.raises(BindingError, match="CHECKLIST_INCOMPLETE"):
        review.checklist(raw, version=2, by=OWNER, at=AT)


@pytest.mark.parametrize("declared", [1, 3, "2"])
def test_a_checklist_for_another_version_is_refused(declared):
    with pytest.raises(BindingError, match="CHECKLIST_VERSION"):
        review.checklist({"version": declared, "items": CHECKLIST}, version=2, by=OWNER, at=AT)


# --- the gate -----------------------------------------------------------------------------------------------------


def _checks(**status):
    return [{"code": code, "status": status.get(code, review.NOT_COMPUTABLE), "reason": "r"}
            for code in review.APPROVAL_CHECKS]


def test_not_computable_checks_never_block_and_never_need_an_override():
    record = review.approval_review(_checks(), CHECKLIST, version=2, by=OWNER, at=AT)
    assert record["override"] is None and [c["status"] for c in record["checks"]] == [review.NOT_COMPUTABLE] * 4
    assert record["checklist"]["version"] == 2
    with pytest.raises(BindingError, match="OVERRIDE_UNUSED"):
        review.approval_review(_checks(), CHECKLIST, version=2, by=OWNER, at=AT, override_reason="to be safe")


def test_clear_checks_pass_without_an_override():
    record = review.approval_review(_checks(**dict.fromkeys(review.APPROVAL_CHECKS, review.CLEAR)), CHECKLIST,
                                    version=2, by=OWNER, at=AT)
    assert record["override"] is None


def test_an_open_check_blocks_unless_an_override_gives_a_reason():
    opened = _checks(ROOM_OVERLAP=review.OPEN, ENV_VIEW_CONFLICT=review.OPEN)
    with pytest.raises(BindingError, match="CHECKS_OPEN") as err:
        review.approval_review(opened, CHECKLIST, version=2, by=OWNER, at=AT)
    assert "ROOM_OVERLAP" in str(err.value) and "ENV_VIEW_CONFLICT" in str(err.value)
    for blank in ("", "   "):
        with pytest.raises(BindingError, match="OVERRIDE_REASON"):
            review.approval_review(opened, CHECKLIST, version=2, by=OWNER, at=AT, override_reason=blank)
    record = review.approval_review(opened, CHECKLIST, version=2, by=OWNER, at=AT, override_reason=" known ")
    assert record["override"] == {"reason": "known", "codes": ["ROOM_OVERLAP", "ENV_VIEW_CONFLICT"], "by": OWNER, "at": AT}


def test_the_checklist_is_required_even_when_every_check_is_clear():
    with pytest.raises(BindingError, match="CHECKLIST_INCOMPLETE"):
        review.approval_review(_checks(**dict.fromkeys(review.APPROVAL_CHECKS, review.CLEAR)), None,
                               version=2, by=OWNER, at=AT)


@pytest.mark.parametrize("checks", [
    [],
    _checks()[:3],
    [*_checks(), {"code": "ENV_WALL_UNCOVERED", "status": "open", "reason": "r"}],
    [{**c, "status": "maybe"} if c["code"] == "ROOM_OVERLAP" else c for c in _checks()],
    [{**c, "reason": " "} if c["code"] == "ROOM_OVERLAP" else c for c in _checks()],
])
def test_malformed_checks_are_refused(checks):
    with pytest.raises(BindingError, match="CHECKS"):
        review.approval_review(checks, CHECKLIST, version=2, by=OWNER, at=AT)


# --- change kinds (E2-D9) -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["correction", "renovation"])
def test_corrections_and_renovations_are_allowed(kind):
    review.require_change_kind({"kind": kind})


@pytest.mark.parametrize("kind", ["persistent_change", "destruction", "seasonal"])
def test_story_changes_go_to_the_ledger(kind):
    with pytest.raises(BindingError, match="STORY_CHANGE_NEEDS_LEDGER"):
        review.require_change_kind({"kind": kind})


@pytest.mark.parametrize("version", [None, {}, {"kind": "initial"}, {"kind": "master_selection"}, {"kind": "Correction"}])
def test_any_other_kind_is_refused(version):
    with pytest.raises(BindingError, match="CHANGE_KIND"):
        review.require_change_kind(version)


# --- the freeze (E2-D1) -------------------------------------------------------------------------------------------


def test_a_frozen_room_refuses_only_the_decisions_that_move_its_approval_or_current_version():
    ref = review.room_ref("series/S1", "env_host_flat", "room_host_bedroom")
    assert ref == "series/S1/environments/env_host_flat/rooms/room_host_bedroom"
    frozen = [ref]
    refused = {a for a in review.DECISION_ACTIONS if review.frozen_refusal(a, ref, frozen)}
    # RC4 E2-4: a draft edit moves the current version, so it is frozen too; proposing objects and withdrawing a
    # pending change touch neither the approval nor the current version.
    assert refused == {"select_master", "approve", "approve_change", "revert", "edit_draft_objects"}
    assert review.frozen_refusal("propose_objects", ref, frozen) is None
    assert review.frozen_refusal("withdraw_change", ref, frozen) is None
    assert review.frozen_refusal("approve_change", ref, frozen)["code"] == "ROOM_FROZEN"
    other = review.room_ref("series/S1", "env_host_flat", "room_host_hall")
    assert all(review.frozen_refusal(a, other, frozen) is None for a in review.DECISION_ACTIONS)
    assert all(review.frozen_refusal(a, ref, []) is None for a in review.DECISION_ACTIONS)
    assert all(review.frozen_refusal(a, ref, None) is None for a in review.DECISION_ACTIONS)


def test_an_unknown_action_is_an_error_not_a_pass():
    with pytest.raises(ValueError):
        review.frozen_refusal("delete", "series/S1/environments/e/rooms/r", [])


# --- approved before the checklist (E2-D4) ------------------------------------------------------------------------


@pytest.mark.parametrize("room,expected", [
    (None, False),
    ({"approval": {"state": "draft"}}, False),
    ({"approval": {"state": "approved", "version": 3}}, True),
    ({"approval": {"state": "approved", "version": 3}, "reviewChecklist": None}, True),
    ({"approval": {"state": "approved", "version": 3}, "reviewChecklist": {"version": 2}}, True),
    ({"approval": {"state": "approved", "version": 3}, "reviewChecklist": {"version": 3}}, False),
])
def test_approved_without_checklist(room, expected):
    assert review.approved_without_checklist(room) is expected


# --- recurrence threshold (T2, E2-D8) -----------------------------------------------------------------------------


def test_the_threshold_defaults_when_the_series_sets_nothing():
    for doc in (None, {}, {"settings": None}, {"settings": "x"}, {"settings": {"recurrence": "x"}}):
        t = review.recurrence_threshold(doc)
        assert (t["episodes"], t["scenesInEpisode"]) == (2, 3)
        assert t["source"] == {"episodes": "default", "scenesInEpisode": "default"}


def test_the_series_setting_wins_per_value_and_invalid_values_fall_back():
    t = review.recurrence_threshold({"settings": {"recurrence": {"episodes": 3, "scenesInEpisode": 0}}})
    assert (t["episodes"], t["scenesInEpisode"]) == (3, 3)
    assert t["source"] == {"episodes": "series", "scenesInEpisode": "default"}
    for bad in (-1, "4", True, 2.5, None):
        assert review.recurrence_threshold({"settings": {"recurrence": {"episodes": bad}}})["episodes"] == 2


def test_is_recurring_uses_the_threshold():
    assert review.is_recurring(2, 0) and review.is_recurring(1, 3) and not review.is_recurring(1, 2)
    strict = review.recurrence_threshold({"settings": {"recurrence": {"episodes": 4, "scenesInEpisode": 5}}})
    assert not review.is_recurring(3, 4, strict) and review.is_recurring(4, 0, strict)


# --- impact assessment --------------------------------------------------------------------------------------------


ROOM = {"placeIds": ["L_HOST_STUDIO_APARTMENT"], "masterSelection": {"group": "A"},
        "evidenceGroups": {"A": {"scenes": 4, "shots": 30}, "B": {"scenes": 3, "shots": 12}}}
BINDINGS = [{"projectId": "p1", "backgroundId": "bg1", "state": "approved"},
            {"projectId": "p2", "backgroundId": "bg9", "state": "approved"},
            {"projectId": "p3", "backgroundId": "bg3", "state": "draft"}]


def test_without_usage_the_impact_is_what_the_cli_always_showed():
    out = review.impact(ROOM, BINDINGS)
    assert (out["projects"], out["sheets"]) == (["p1", "p2"], ["p1/bg1", "p2/bg9"])
    assert (out["scenes"], out["shots"], out["staleFrames"], out["staleClips"]) == (4, 30, None, None)
    assert out["resolvesThroughRoom"] is False and "M5" in out["note"] and "not measured" in out["note"]


def test_with_usage_only_approved_projects_and_the_rooms_places_count():
    usage = [
        {"projectId": "p1",
         "scenes": [{"sceneId": "S01", "locationRef": "L_HOST_STUDIO_APARTMENT"}, {"sceneId": "S02", "locationRef": "L_CAFE"}],
         "shots": [{"shotId": "SH1", "sceneId": "S01"}, {"shotId": "SH2", "sceneId": "S01"}, {"shotId": "SH3", "sceneId": "S02"}],
         "frames": [{"shotId": "SH1"}, {"shotId": "SH2"}, {"shotId": "SH3"}], "clips": [{"shotId": "SH1"}]},
        {"projectId": "p3",  # a draft binding: not affected
         "scenes": [{"sceneId": "S01", "locationRef": "L_HOST_STUDIO_APARTMENT"}],
         "shots": [{"shotId": "SH1", "sceneId": "S01"}], "frames": [{"shotId": "SH1"}], "clips": []},
    ]
    out = review.impact(ROOM, BINDINGS, usage)
    assert (out["scenes"], out["shots"], out["staleFrames"], out["staleClips"]) == (1, 2, 2, 1)
    assert out["byProject"] == {"p1": {"scenes": 1, "shots": 2, "frames": 2, "clips": 1}}
    assert out["resolvesThroughRoom"] is False and out["note"] == review.IMPACT_NOTE
    assert review.impact(ROOM, BINDINGS, [])["byProject"] == {} and review.impact(None, [], [])["scenes"] == 0


# --- isolation (boundary 3) ---------------------------------------------------------------------------------------


def _users(name):
    """Files that name the module (a whole word: ``rc3_bible_review_enabled`` is a setting, not the module)."""
    import re

    word = re.compile(rf"\b{re.escape(name)}\b")
    root = pathlib.Path(__file__).resolve().parents[1]
    return {str(p.relative_to(root)) for folder in ("app", "scripts") for p in (root / folder).rglob("*.py")
            if word.search(p.read_text(encoding="utf-8"))}


def test_only_the_bible_modules_the_bible_route_and_the_decision_cli_use_the_review_rules():
    allowed = {"app/core/rc3_bible_review.py", "app/core/rc3_bible_decisions.py",
               "app/services/rc3_background_bible.py", "scripts/rc3_bible_decide.py",
               "app/services/rc3_bible_transactions.py", "app/api/routes/rc3_bible.py"}  # RC4 E2-2
    users = _users("rc3_bible_review")
    assert users <= allowed and "app/core/rc3_bible_decisions.py" in users


def test_the_e2_2_api_modules_are_used_only_by_the_route_and_the_rc3_gate():
    assert _users("rc3_bible_transactions") <= {"app/services/rc3_bible_transactions.py", "app/api/routes/rc3_bible.py"}
    assert _users("rc3_bible_settings") <= {"app/core/rc3_bible_settings.py", "app/api/routes/rc3_bible.py"}
    gate = (pathlib.Path(__file__).resolve().parents[1] / "app/api/rc3_gate.py").read_text(encoding="utf-8")
    assert gate.count("rc3_bible") == 2  # exactly the import and the router entry


# The store methods E1 reads through (``rooms_by_place`` and the readers it calls), hashed as they were at the E2-1
# baseline ``bcca6d70``. E2 must never change them (E2-2 isolation).
_E1_READ_PATH = {
    "rooms_by_place": "702176244d273110dc49693e23e044577ce21b3ae3cf65454ac4863f993fe980",
    "_get": "2711d822ea8bd2d7282dc80b2390dbe55cc6aecc093941cb655803fd5ff17d03",
    "_list": "947f48c2aed07c8b34fdcf2b92f26410f41c0c00e0d19c6e37462eb9874c9c95",
    "_where": "20dfb3c52bd14800264b745c2620eac3d1465d04280619318dabb7f714d41747",
    "bindings_in": "58c96cb29f8da0cda586819d58e551bbce0cffac9d0998bce58193c80c1729e2",
    "owner_of": "5fb614a61ffe9f9510b111b27fa551d1f2c0500047c12f3fbe8e4b737dad7481",
    "is_bible_path": "9d68cdf0d8d867ced1e3c39d4e7df8dd6ac28025c5c42115b4ef07aa4aa07cb4",
}


def test_the_store_methods_e1_reads_through_are_byte_identical_to_the_e2_1_baseline():
    import ast
    import hashlib

    path = pathlib.Path(__file__).resolve().parents[1] / "app/services/rc3_background_bible.py"
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    found = {n.name: hashlib.sha256("".join(lines[n.lineno - 1:n.end_lineno]).encode()).hexdigest()
             for n in ast.walk(ast.parse(text))
             if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name in _E1_READ_PATH}
    assert found == _E1_READ_PATH


# --- RC4 E2-2: coordinates (Q9), the API's actions (Q4) and what the state admits ---------------------------------


def test_stored_qualitative_layouts_carry_no_coordinates():
    assert review.coordinate_fields(host_bedroom()) == []
    stored_like = {"shape": {"type": "unknown"}, "walkable": None,
                   "walls": [{"wallId": "N", "finish": None, "seenFrom": []}],
                   "objects": [{"objectId": "o", "position": None, "size": None, "yaw": None}],
                   "zones": [{"zoneId": "z", "polygon": None}]}
    assert review.coordinate_fields(stored_like) == []
    review.require_no_coordinates(stored_like)
    review.require_no_coordinates(None)


@pytest.mark.parametrize("version,where", [
    ({"shape": {"type": "rect"}}, "shape.type=rect"),
    ({"shape": {"type": "unknown", "width": 3.2}}, "shape.width"),
    ({"walkable": {"polygon": [[0, 0]]}}, "walkable"),
    ({"walls": [{"wallId": "N", "from": [0, 4]}]}, "walls[N].from"),
    ({"objects": [{"objectId": "obj_bed", "position": {"x": 1}}]}, "objects[obj_bed].position"),
    ({"objects": [{"objectId": "obj_bed", "size": {"w": 1}}]}, "objects[obj_bed].size"),
    ({"objects": [{"objectId": "obj_bed", "yaw": 180}]}, "objects[obj_bed].yaw"),
    ({"objects": [{"objectId": "obj_ac", "mountHeight": 2.1}]}, "objects[obj_ac].mountHeight"),
    ({"zones": [{"zoneId": "z_bed", "polygon": [[0, 0]]}]}, "zones[z_bed].polygon"),
])
def test_any_coordinate_is_found_and_refused(version, where):
    assert where in review.coordinate_fields(version)
    with pytest.raises(BindingError, match="NO_COORDINATES"):
        review.require_no_coordinates(version)


def test_the_api_actions_leave_recommend_to_the_cli():
    assert "recommend" not in review.API_ACTIONS
    assert set(review.API_ACTIONS) == set(review.DECISION_ACTIONS) - {"recommend"}


@pytest.mark.parametrize("room,frozen,expected", [
    ({"masterSelection": {"state": "pending", "candidates": ["A", "B"]}}, False, ["select_master"]),
    ({"masterSelection": {"state": "pending", "candidates": ["A"], "recommendation": {"status": "provisional"}},
      "decisionVersion": 1}, False, ["select_master", "reject_recommendation", "revert"]),
    ({"masterSelection": {"state": "selected", "candidates": ["A"]}, "decisionVersion": 2}, False,
     ["select_master", "approve", "revert", "edit_draft_objects"]),
    ({"masterSelection": {"state": "selected", "candidates": ["A"]}, "decisionVersion": 2}, True, []),  # E2-4: frozen
    ({"masterSelection": {"state": "selected"}, "approval": {"state": "approved"}, "decisionVersion": 3}, False,
     ["propose_change", "propose_objects", "revert"]),
    ({"approval": {"state": "approved"}, "pendingVersion": 4, "decisionVersion": 4}, False,
     ["approve_change", "withdraw_change", "revert"]),
    ({"approval": {"state": "approved"}, "pendingVersion": 4, "decisionVersion": 4}, True, ["withdraw_change"]),
    ({"approval": {"state": "approved"}, "decisionVersion": 3}, True, ["propose_change", "propose_objects"]),
    (None, False, []),
])
def test_allowed_actions_follow_the_state_and_the_freeze(room, frozen, expected):
    assert review.allowed_actions(room, frozen) == [a for a in review.API_ACTIONS if a in expected]
