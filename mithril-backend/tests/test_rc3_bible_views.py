"""RC4 E2-6 (V-B): the pure rules of the Bible room's views (owner decisions V-1 to V-10, V-12).

Synthetic fixtures and the E0b test room's views. No Firestore, no network, no model.
"""

import pytest

from app.core import rc3_bible_drafts as drafts
from app.core import rc3_bible_review as review
from app.core import rc3_bible_views as views
from app.core import rc3_environments as env
from app.core.rc3_bible_bindings import BindingError, owner_actor
from tests.test_rc3_bible_drafts import RANKED, narin

OWNER_ID = "u1"
OWNER = owner_actor(OWNER_ID)
AT = "2026-11-18T00:00:00Z"
LATER = "2026-11-18T01:00:00Z"


def layout(version=3):
    """A qualitative layout: objects against walls in order, nothing against S, a finish on E only."""
    return {
        "version": version,
        "walls": [{"wallId": "N", "finish": None, "seenFrom": []}, {"wallId": "E", "finish": "pale beige wallpaper"},
                  {"wallId": "S", "finish": None}, {"wallId": "W", "finish": None}],
        "objects": [
            {"objectId": "obj_door", "name": "front door", "category": "structural", "against": "N", "order": 2,
             "continuityEssential": True},
            {"objectId": "obj_window", "name": "window", "category": "structural", "against": "N", "order": 1,
             "continuityEssential": True},
            {"objectId": "obj_desk", "name": "desk", "category": "furniture", "against": "E", "order": 1,
             "continuityEssential": True},
            {"objectId": "obj_bed", "name": "bed", "category": "furniture", "against": "W", "order": 1,
             "continuityEssential": True},
            {"objectId": "obj_lamp", "name": "ceiling light", "category": "fixture", "against": None,
             "continuityEssential": True},
            {"objectId": "obj_cup", "name": "cup", "category": "prop", "against": "W", "order": 2,
             "continuityEssential": False},
        ],
    }


def view(view_id, wall, state="draft", image="s3://img", **extra):
    return {"viewId": view_id, "faces": wall, "imageRef": image, "approval": {"state": state}, **extra}


ROOM = {"name": {"ko": "나린의 자취방", "en": "Narin's studio"},
        "masterSelection": {"state": "selected", "group": "A", "viewId": "view_master"}}
MASTER = view("view_master", "N", kind="sheet_master")


def check(findings=(), version=3, check_id="chk1", at=AT):
    return {"checkId": check_id, "layoutVersion": version, "at": at, "findings": list(findings)}


# --- coverage (V-3, V-4) ---------------------------------------------------------------------------------------------


def test_coverage_is_derived_per_wall_and_a_rejected_view_covers_nothing():
    rows = [view("v_n", "N", "approved"), view("v_n2", "N"), view("v_e", "E"), view("v_s", "S", "rejected"),
            view("v_x", None), {"viewId": "v_bad", "faces": "Z"}]
    cover = views.coverage(rows)
    assert cover == {"N": {"state": "approved", "viewIds": ["v_n"]}, "E": {"state": "drafted", "viewIds": ["v_e"]},
                     "S": {"state": "uncovered", "viewIds": []}, "W": {"state": "uncovered", "viewIds": []}}
    assert views.coverage(None) == {w: {"state": "uncovered", "viewIds": []} for w in "NESW"}


def test_the_e0b_test_rooms_views_cover_n_and_w_as_drafts_and_leave_e_and_s_uncovered():
    d = drafts.draft_place(RANKED, narin(), "script:e0b", AT)
    group_a = [v for v in d["views"] if v["evidenceGroup"] == "A"]
    cover = views.coverage(group_a)
    assert {w: c["state"] for w, c in cover.items()} == {"N": "drafted", "E": "uncovered", "S": "uncovered",
                                                         "W": "drafted"}


# --- proposals (V-7) -------------------------------------------------------------------------------------------------


def test_proposals_cover_the_uncovered_walls_with_their_objects_in_order_and_a_note_when_nothing_is_known():
    out = views.proposals(layout(), [MASTER, view("v_w", "W")])
    assert [p["wall"] for p in out] == ["E", "S"]
    east, south = out
    assert [o["name"] for o in east["expectedObjects"]] == ["desk"] and east["finish"] == "pale beige wallpaper"
    assert east["needsNote"] is False and east["pose"] == {"standsAt": "W", "yaw": 90, "hfov": 60,
                                                          "confidence": "convention"}
    assert south["expectedObjects"] == [] and south["finish"] is None and south["needsNote"] is True
    north = views.proposals(layout(), [])[0]
    assert north["wall"] == "N" and [o["name"] for o in north["expectedObjects"]] == ["window", "front door"]


def test_the_master_view_is_the_owners_selection_with_an_image():
    assert views.master_view(ROOM, [MASTER])["viewId"] == "view_master"
    assert views.master_view(ROOM, [view("view_master", "N", image=None)]) is None
    assert views.master_view(ROOM, [view("view_master", "N", "rejected")]) is None
    assert views.master_view({"masterSelection": {"state": "pending", "viewId": "view_master"}}, [MASTER]) is None
    assert views.master_view(None, [MASTER]) is None


@pytest.mark.parametrize("wall,rows,note,code", [
    ("X", [MASTER], "", "WALL"),
    ("N", [MASTER], "", "WALL_COVERED"),  # the master itself faces N (drafted)
    ("N", [view("view_master", "N", "approved", kind="sheet_master")], "", "WALL_COVERED"),
    ("E", [], "", "NO_MASTER_VIEW"),
    ("S", [MASTER], "", "WALL_NEEDS_NOTE"),
])
def test_a_wall_is_drawn_only_when_uncovered_with_a_master_and_enough_to_draw(wall, rows, note, code):
    with pytest.raises(BindingError, match=code):
        views.require_drawable(ROOM, layout(), rows, wall, note)


def test_a_drawable_wall_returns_its_proposal_and_the_master_and_a_rejected_view_frees_the_wall():
    out = views.require_drawable(ROOM, layout(), [MASTER, view("v_s_old", "S", "rejected")], "S", "plain wall")
    assert out["proposal"]["wall"] == "S" and out["master"]["viewId"] == "view_master"
    with pytest.raises(BindingError, match="NOTE_TOO_LONG"):
        views.clean_note("x" * (views.NOTE_MAX + 1))
    assert views.clean_note("  a   plain\nwall ") == "a plain wall"


def test_the_prompt_names_the_wall_its_objects_in_order_the_note_and_forbids_people_and_extras():
    north = views.draw_prompt(ROOM, "N", views.wall_objects(layout(), "N"), None, "",
                              sides=views.side_walls(layout(), "N"))
    assert "show its N wall" in north and "standing by the S wall" in north and "Narin's studio" in north
    assert "1. window; 2. front door" in north and "no people" in north and "Do not add any other door" in north
    south = views.draw_prompt(ROOM, "S", [], None, "a plain white wall with a coat hook",
                              sides=views.side_walls(layout(), "S"))
    assert "Nothing in the room's layout stands against this wall" in south
    assert "The owner's description of this wall: a plain white wall with a coat hook." in south


def test_the_side_walls_are_left_and_right_as_the_camera_sees_them():
    # anchored to the codebase's own convention: facing far (N), left is W and right is E
    north = views.side_walls(layout(), "N")
    assert (north["left"]["wall"], north["right"]["wall"]) == (env.WALL_TO_COMPASS["left"],
                                                               env.WALL_TO_COMPASS["right"])
    assert {wall: (s["left"]["wall"], s["right"]["wall"]) for wall in "NESW"
            for s in [views.side_walls(layout(), wall)]} == {"N": ("W", "E"), "E": ("N", "S"), "S": ("E", "W"),
                                                             "W": ("S", "N")}
    # each side wall carries its own objects in layout order, never the faced wall's
    assert views.side_walls(layout(), "S") == {"left": {"wall": "E", "objects": ["desk"]},
                                               "right": {"wall": "W", "objects": ["bed", "cup"]}}
    assert views.side_walls(layout(), "E") == {"left": {"wall": "N", "objects": ["window", "front door"]},
                                               "right": {"wall": "S", "objects": []}}
    assert views.side_walls(None, "W") == {"left": {"wall": "S", "objects": []}, "right": {"wall": "N", "objects": []}}


def test_the_prompt_says_what_the_side_walls_hold():
    # F-3 (V-11): without this the S drawing put a window and a door on the W side, where the bed stands
    south = views.draw_prompt(ROOM, "S", [], None, "a plain wall", sides=views.side_walls(layout(), "S"))
    assert ("Where the side walls show at the picture's edges, they hold only what the layout puts there: "
            "on the left, the E wall, with desk against it; "
            "on the right, the W wall, with bed, cup against it.") in south
    east = views.draw_prompt(ROOM, "E", views.wall_objects(layout(), "E"), "pale beige wallpaper", "",
                             sides=views.side_walls(layout(), "E"))
    assert ("on the left, the N wall, with window, front door against it; "
            "on the right, the S wall, with nothing against it.") in east
    # the side walls come after the wall's own content and before the closing rule
    assert east.index("1. desk") < east.index("The wall's finish") < east.index("Where the side walls") \
        < east.index("Do not add any other door")


def test_a_drawn_view_has_a_new_id_per_request_and_is_stored_under_the_bible_root():
    a, b = views.view_id("room_1", "req-00000001"), views.view_id("room_1", "req-00000002")
    assert a != b and a == views.view_id("room_1", "req-00000001") and a.startswith("view_")
    assert views.image_key("series/S1", "env_1", a) == f"rc3-bible/series/S1/environments/env_1/views/{a}.png"
    doc = views.new_view(env_id="env_1", room_id="room_1", wall="E", view=a, image_ref="s3://x", key="k", by=OWNER,
                         at=AT, model="gemini-3-pro-image", prompt="p", reference_view_id="view_master", note="",
                         cost_usd=0.15, request_id="req-00000001")
    assert (doc["schema"], doc["kind"], doc["faces"], doc["checkStatus"], doc["approval"]) == (
        "rc4.view.v1", "coverage", "E", "unchecked", {"state": "draft"})
    assert doc["cameraPose"] == views.pose("E") and doc["drawn"]["model"] == "gemini-3-pro-image"
    assert (doc["drawn"]["aspectRatio"], doc["drawn"]["imageSize"]) == ("16:9", "1K")
    assert views.VIEW_SCHEMA == drafts.VIEW_SCHEMA


# --- the view check (V-5) ------------------------------------------------------------------------------------------


def test_the_check_payload_names_what_the_wall_should_show_and_what_stands_elsewhere():
    payload = views.check_payload(layout(), "W")
    assert payload == {"wall": "W", "expected": [{"element": "bed", "count": 1}, {"element": "cup", "count": 1}],
                       "otherWalls": ["desk", "front door", "window"]}


@pytest.mark.parametrize("reply", [
    None, [], {"counts": [], "extra": []}, {"counts": "x", "extra": [], "people": 0},
    {"counts": [{"element": "bed", "count": -1}], "extra": [], "people": 0},
    {"counts": [], "extra": [{"element": "tv", "kind": "gadget"}], "people": 0},
    {"counts": [], "extra": [], "people": True},
])
def test_a_malformed_check_reply_is_refused(reply):
    assert views.check_errors(reply)


def test_findings_name_missing_duplicated_and_extra_objects():
    reply = {"counts": [{"element": "bed", "count": 2}], "extra": [{"element": "wardrobe", "kind": "furniture"}],
             "people": 1}
    assert views.check_errors(reply) == []
    payload = views.check_payload(layout(), "W")
    found = views.check_findings(reply, payload["expected"], payload["otherWalls"])
    assert found == [{"code": "ENV_OBJECT_DUPLICATED", "element": "bed", "expected": 1, "shown": 2},
                     {"code": "ENV_VIEW_CONFLICT", "element": "cup", "expected": 1, "shown": 0},
                     {"code": "ENV_VIEW_EXTRA", "element": "wardrobe", "kind": "furniture"}]
    record = views.check_record(view=view("v_w", "W"), request_id="req-check-1", version_number=3,
                                model="gemini-3.5-flash-lite", payload=payload, reply=reply, by=OWNER, at=AT,
                                cost_usd=0.004)
    assert (record["checkId"], record["wall"], record["layoutVersion"], record["people"]) == ("req-check-1", "W", 3, 1)
    assert record["findings"] == found


def test_an_extra_that_stands_against_another_wall_is_no_finding():
    # F-1 (V-11): the model names side-wall objects at the picture's edge as extras although its rule leaves them out
    payload = views.check_payload(layout(), "W")  # other walls: desk, front door, window
    reply = {"counts": [{"element": "bed", "count": 1}, {"element": "cup", "count": 1}], "people": 0,
             "extra": [{"element": "Desk", "kind": "furniture"}, {"element": " front  door ", "kind": "door"},
                       {"element": "window", "kind": "window"}, {"element": "door", "kind": "door"},
                       {"element": "wardrobe", "kind": "furniture"}]}
    found = views.check_findings(reply, payload["expected"], payload["otherWalls"])
    # only names that match another wall's object are dropped; "door" is not "front door"
    assert found == [{"code": "ENV_VIEW_EXTRA", "element": "door", "kind": "door"},
                     {"code": "ENV_VIEW_EXTRA", "element": "wardrobe", "kind": "furniture"}]
    record = views.check_record(view=view("v_w", "W"), request_id="req-check-2", version_number=3,
                                model="gemini-3.5-flash-lite", payload=payload, reply=reply, by=OWNER, at=AT,
                                cost_usd=0.001)
    assert record["findings"] == found and record["reply"] == reply  # the model's own reply is kept as it was
    # the counts are never filtered: an object both on this wall and another (나린's air conditioner on E and W) still
    # gives its count findings
    both = {"counts": [{"element": "air conditioner", "count": 2}], "people": 0,
            "extra": [{"element": "air conditioner", "kind": "fixture"}]}
    assert views.check_findings(both, [{"element": "air conditioner", "count": 1}], ["air conditioner", "bed"]) == [
        {"code": "ENV_OBJECT_DUPLICATED", "element": "air conditioner", "expected": 1, "shown": 2}]
    assert views.check_findings({**both, "counts": []}, [{"element": "air conditioner", "count": 1}],
                                ["air conditioner"]) == [
        {"code": "ENV_VIEW_CONFLICT", "element": "air conditioner", "expected": 1, "shown": 0}]
    # a payload without other walls (a request begun before this rule) drops nothing
    assert views.check_findings({"counts": [], "extra": reply["extra"]}, [], None) == [
        {"code": "ENV_VIEW_EXTRA", "element": e.strip(), "kind": k}
        for e, k in [("Desk", "furniture"), ("front  door", "door"), ("window", "window"), ("door", "door"),
                     ("wardrobe", "furniture")]]
    legacy = {k: v for k, v in payload.items() if k != "otherWalls"}
    assert len(views.check_record(view=view("v_w", "W"), request_id="req-check-3", version_number=3,
                                  model="gemini-3.5-flash-lite", payload=legacy, reply=reply, by=OWNER, at=AT,
                                  cost_usd=0.001)["findings"]) == 5


def test_the_latest_check_is_the_newest():
    assert views.latest_check([check(check_id="a", at=AT), check(check_id="b", at=LATER)])["checkId"] == "b"
    assert views.latest_check([]) is None


@pytest.mark.parametrize("row,code", [
    (None, "NO_VIEW"), (view("v", "E", "approved"), "VIEW_NOT_DRAFT"), (view("v", "E", "rejected"), "VIEW_NOT_DRAFT"),
    (view("v", None), "VIEW_NO_WALL"), (view("v", "E", image=None), "VIEW_NO_IMAGE"),
])
def test_only_a_live_draft_view_with_a_wall_and_an_image_is_checked(row, code):
    with pytest.raises(BindingError, match=code):
        views.require_checkable(row)


def test_a_draft_view_with_a_wall_is_checkable_e0b_plates_included():
    views.require_checkable(view("v_bed_wall", "W", kind="plate"))


# --- view decisions (V-10) -----------------------------------------------------------------------------------------


def test_a_frozen_room_refuses_only_approving_a_view():
    ref = "series/S1/environments/e/rooms/r"
    assert [a for a in views.VIEW_ACTIONS if views.frozen_refusal(a, ref, [ref])] == ["approve_view"]
    assert views.frozen_refusal("approve_view", ref, [ref])["code"] == "ROOM_FROZEN"
    assert all(views.frozen_refusal(a, ref, []) is None for a in views.VIEW_ACTIONS)
    with pytest.raises(ValueError):
        views.frozen_refusal("delete_view", ref, [ref])


def test_the_owner_approves_a_clean_checked_view_and_nothing_else_of_it_changes():
    before = view("v_e", "E", kind="coverage")
    after = views.approve_view(before, check(), by=OWNER, owner_id=OWNER_ID, at=AT, reason="looks right",
                               current_version=3)
    assert after["approval"] == {"state": "approved", "by": OWNER, "at": AT, "reason": "looks right",
                                 "checkId": "chk1", "override": None}
    assert after["checkStatus"] == "checked"
    assert {k: v for k, v in after.items() if k not in ("approval", "checkStatus")} == {
        k: v for k, v in before.items() if k not in ("approval", "checkStatus")}


@pytest.mark.parametrize("kw,code", [
    ({"by": "owner:u9"}, "OWNER"),
    ({"reason": " "}, "REASON"),
    ({"row": view("v_e", "E", "approved")}, "VIEW_NOT_DRAFT"),
    ({"row": view("v_e", "E", "rejected")}, "VIEW_NOT_DRAFT"),
    ({"row": None}, "NO_VIEW"),
    ({"chk": None}, "VIEW_UNCHECKED"),
    ({"chk": check(version=2)}, "VIEW_CHECK_STALE"),
    ({"chk": check([{"code": "ENV_VIEW_EXTRA"}])}, "VIEW_FINDINGS_OPEN"),
    ({"override": "known"}, "OVERRIDE_UNUSED"),
    ({"chk": check([{"code": "ENV_VIEW_EXTRA"}]), "override": " "}, "OVERRIDE_REASON"),
])
def test_approving_a_view_is_refused_unless_every_rule_holds(kw, code):
    with pytest.raises(BindingError, match=code):
        views.approve_view(kw.get("row", view("v_e", "E")), kw.get("chk", check()), by=kw.get("by", OWNER),
                           owner_id=OWNER_ID, at=AT, reason=kw.get("reason", "ok"), current_version=3,
                           override_reason=kw.get("override"))


def test_findings_are_approved_only_with_an_override_that_records_their_codes():
    found = [{"code": "ENV_VIEW_EXTRA"}, {"code": "ENV_OBJECT_DUPLICATED"}, {"code": "ENV_VIEW_EXTRA"}]
    after = views.approve_view(view("v_e", "E"), check(found), by=OWNER, owner_id=OWNER_ID, at=AT, reason="ok",
                               current_version=3, override_reason=" the plant is fine ")
    assert after["approval"]["override"] == {"reason": "the plant is fine",
                                             "codes": ["ENV_OBJECT_DUPLICATED", "ENV_VIEW_EXTRA"]}


def test_rejecting_keeps_the_view_and_an_approved_view_is_never_rejected():
    after = views.reject_view(view("v_e", "E"), by=OWNER, owner_id=OWNER_ID, at=AT, reason="wrong door")
    assert after["approval"] == {"state": "rejected", "by": OWNER, "at": AT, "reason": "wrong door"}
    assert views.coverage([after])["E"]["state"] == "uncovered"
    with pytest.raises(BindingError, match="VIEW_NOT_DRAFT"):
        views.reject_view(view("v_e", "E", "approved"), by=OWNER, owner_id=OWNER_ID, at=AT, reason="no")
    with pytest.raises(BindingError, match="OWNER"):
        views.reject_view(view("v_e", "E"), by="owner:u9", owner_id=OWNER_ID, at=AT, reason="no")


# --- room checks (V-5, V-6) ----------------------------------------------------------------------------------------


def _approved(view_id, wall, findings=(), checked=True):
    return view(view_id, wall, "approved", **({"latestCheck": check(findings)} if checked else {}))


def test_view_conflict_is_computed_only_once_a_view_is_approved():
    assert views.view_conflict([view("v", "N", latestCheck=check())]) is None  # drafts are not evidence (Q1)
    assert views.view_conflict([_approved("v_n", "N"), _approved("v_e", "E")])["status"] == "clear"
    opened = views.view_conflict([_approved("v_n", "N", [{"code": "ENV_VIEW_CONFLICT", "element": "door"},
                                                         {"code": "ENV_VIEW_EXTRA", "element": "tv"}]),
                                  _approved("v_e", "E", [{"code": "ENV_VIEW_EXTRA", "element": "plant"}])])
    assert opened["status"] == "open" and opened["n"] == 1 and opened["items"] == [
        {"viewId": "v_n", "wall": "N", "findings": [{"code": "ENV_VIEW_CONFLICT", "element": "door"}]}]
    assert views.view_conflict([_approved("v_n", "N", checked=False)])["status"] == "not_computable"


def test_object_unseen_follows_the_walls_the_approved_views_cover():
    version = layout()
    assert views.object_unseen(version, [view("v_n", "N")]) is None
    partial = views.object_unseen(version, [_approved("v_n", "N")])
    assert partial["status"] == "open" and partial["n"] == 2  # desk (E) and bed (W)
    # a draft view is not evidence (Q1): drafts facing E and W leave their objects unseen
    with_drafts = views.object_unseen(version, [_approved("v_n", "N"), view("v_e", "E"), view("v_w", "W")])
    assert with_drafts["status"] == "open" and with_drafts["n"] == 2
    assert {i["objectId"] for i in with_drafts["items"] if not i["seen"]} == {"obj_desk", "obj_bed", "obj_lamp"}
    all_walls = [_approved(f"v_{w}", w) for w in "NESW"]
    assert views.object_unseen(version, all_walls)["status"] == "not_computable"  # the ceiling light has no wall
    walled = {**version, "objects": [o for o in version["objects"] if o["against"]]}
    assert views.object_unseen(walled, all_walls)["status"] == "clear"


def test_the_review_keeps_e2_1s_reason_until_a_view_is_approved():
    checks = review.approval_checks(layout(), [MASTER, view("v_w", "W", latestCheck=check())])
    conflict = checks[2]
    assert (conflict["status"], conflict["reasonKey"], conflict["reason"]) == (
        "not_computable", "view_unchecked", "no view has been checked against the layout yet: view checks arrive in E2-6")


def test_the_review_computes_env_view_conflict_from_approved_views():
    clean = review.approval_checks(layout(), [_approved("v_n", "N")])[2]
    assert (clean["status"], clean["reasonKey"], clean["params"]) == ("clear", "view_conflict_clear", {"n": 1})
    opened = review.approval_checks(layout(), [_approved("v_n", "N", [{"code": "ENV_VIEW_CONFLICT"}])])[2]
    assert (opened["status"], opened["reasonKey"], opened["params"]) == ("open", "view_conflict_open", {"n": 1})
    unchecked = review.approval_checks(layout(), [_approved("v_n", "N", checked=False)])[2]
    assert (unchecked["status"], unchecked["reasonKey"]) == ("not_computable", "view_approved_unchecked")
    assert {"view_conflict_open", "view_conflict_clear", "view_approved_unchecked"} <= set(review.CHECK_REASON_KEYS)
    # an open conflict blocks the room's approval unless overridden, like every open check
    gate = review.approval_checks(layout(), [_approved("v_n", "N", [{"code": "ENV_VIEW_CONFLICT"}])])
    checklist = dict.fromkeys(review.CHECKLIST_ITEMS, "ok")
    with pytest.raises(BindingError, match="CHECKS_OPEN"):
        review.approval_review(gate, checklist, version=3, by=OWNER, at=AT)
    record = review.approval_review(gate, checklist, version=3, by=OWNER, at=AT, override_reason="redraw later")
    # V-6: with one approved view (N), the essential objects on E and W are unseen, so that check is open too
    assert record["override"]["codes"] == ["ENV_VIEW_CONFLICT", "ENV_OBJECT_UNSEEN"]


def test_the_review_keeps_e2_1s_object_unseen_until_a_view_is_approved():
    unseen = review.approval_checks(layout(), [MASTER, view("v_w", "W")])[3]
    assert (unseen["status"], unseen["reasonKey"]) == ("not_computable", "object_unseen")
    assert unseen["reason"] == ("no view can be approved before E2-6, so whether an approved view shows each of the 5 "
                                "essential object(s) is not known")
    assert unseen["items"][0] == {"objectId": "obj_bed", "wall": "W", "draftedViewFacesWall": True}


def test_the_review_computes_object_unseen_from_the_walls_the_approved_views_show():
    opened = review.approval_checks(layout(), [_approved("v_n", "N")])[3]
    assert (opened["status"], opened["reasonKey"], opened["params"]) == ("open", "object_unseen_open", {"n": 2})
    assert {i["objectId"]: i["seen"] for i in opened["items"]} == {
        "obj_bed": False, "obj_desk": False, "obj_door": True, "obj_lamp": False, "obj_window": True}
    every_wall = [_approved(f"v_{w}", w) for w in "NESW"]
    no_wall = review.approval_checks(layout(), every_wall)[3]
    assert (no_wall["status"], no_wall["reasonKey"], no_wall["params"]) == ("not_computable", "object_unseen_no_wall",
                                                                            {"n": 1})
    walled = {**layout(), "objects": [o for o in layout()["objects"] if o["against"]]}
    clear = review.approval_checks(walled, every_wall)[3]
    assert (clear["status"], clear["reasonKey"]) == ("clear", "object_unseen_clear")
    assert {"object_unseen_open", "object_unseen_clear", "object_unseen_no_wall"} <= set(review.CHECK_REASON_KEYS)
    # an unseen essential object opens the room's approval gate, like any open check
    checklist = dict.fromkeys(review.CHECKLIST_ITEMS, "ok")
    with pytest.raises(BindingError, match="CHECKS_OPEN"):
        review.approval_review(review.approval_checks(layout(), [_approved("v_n", "N")]), checklist,
                               version=3, by=OWNER, at=AT)


# --- estimates -----------------------------------------------------------------------------------------------------


def test_the_estimates_come_from_the_price_rows_and_an_unpriced_model_has_none():
    assert views.draw_estimate((2.00, 120.00, 0.134), 12.00) == pytest.approx(0.134 + (1920 * 2.00 + 1500 * 12.00) / 1e6)
    assert views.check_estimate((0.30, 2.50)) == pytest.approx((3120 * 0.30 + 1000 * 2.50) / 1e6)
    assert views.draw_estimate(None, 12.0) is None and views.check_estimate(None) is None
