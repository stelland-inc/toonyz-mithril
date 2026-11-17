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
    assert refused == {"select_master", "approve", "approve_change", "revert"}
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


def test_only_the_bible_modules_and_the_decision_cli_use_the_review_rules():
    root = pathlib.Path(__file__).resolve().parents[1]
    allowed = {"app/core/rc3_bible_review.py", "app/core/rc3_bible_decisions.py",
               "app/services/rc3_background_bible.py", "scripts/rc3_bible_decide.py"}
    users = {str(p.relative_to(root)) for folder in ("app", "scripts") for p in (root / folder).rglob("*.py")
             if "rc3_bible_review" in p.read_text(encoding="utf-8")}
    assert users <= allowed and "app/core/rc3_bible_decisions.py" in users
