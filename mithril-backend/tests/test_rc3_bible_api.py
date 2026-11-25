"""RC4 E2-2: the owner's Background Bible review API (E2-D1, E2-D2; Q1-Q4, Q8-Q10).

The route is mounted the way production mounts it (``include_rc3_routers``), with the in-process fake Firestore.
No network, no live Firestore, no model.
"""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.deps import CurrentUser
from app.api.rc3_gate import RC3_ROUTERS, include_rc3_routers
from app.api.routes import rc3_bible
from app.core import rc3_bible_review as review
from app.core.rc3_bible_settings import BibleReviewSettings
from tests.test_rc3_bible_transactions import CHECKLIST, Room

SANDBOX = "toonyz-mithril-sandbox-test"
OWNER, PROJECT_OWNER, STRANGER = "u1", "p-owner", "u9"


class Api:
    def __init__(self, monkeypatch, *, enabled=True, allow=SANDBOX, project=SANDBOX, frozen="", rc3=True,
                 owner=OWNER):
        self.r = Room(owner=owner)
        for p in ("Jxe", "j9o", "YDZ"):
            self.r.db.write(f"projects/{p}", {"ownerId": PROJECT_OWNER if p == "Jxe" else f"o-{p}", "seriesId": "S1"})
        self.user = CurrentUser(uid=OWNER)
        settings = BibleReviewSettings(rc3_bible_review_enabled=enabled, rc3_bible_review_firebase_projects=allow,
                                       rc3_bible_frozen_rooms=frozen)
        monkeypatch.setattr(rc3_bible, "get_bible_settings", lambda: settings)
        monkeypatch.setattr(rc3_bible, "get_settings", lambda: SimpleNamespace(firebase_project_id=project))
        monkeypatch.setattr(rc3_bible, "_db", lambda: self.r.db)
        monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(rc3_enabled=rc3))
        app = FastAPI()
        include_rc3_routers(app)
        app.dependency_overrides[deps.get_current_user] = lambda: self.user
        self.client = TestClient(app)

    def as_user(self, uid, role=None):
        self.user = CurrentUser(uid=uid, role=role)
        return self

    def room(self):
        return self.client.get("/api/v1/rc3-bible/room",
                               params={"root": self.r.root, "envId": self.r.env_id, "roomId": self.r.room_id})

    def decide(self, action, expected, request_id, **fields):
        body = {"root": self.r.root, "envId": self.r.env_id, "roomId": self.r.room_id, "action": action,
                "expectedDecisionVersion": expected, "requestId": request_id, "reason": "because", **fields}
        return self.client.post("/api/v1/rc3-bible/decisions", json=body)


def _code(resp):
    return resp.json()["detail"]["code"]


# --- settings and gates (Q1, Q2) ---------------------------------------------------------------------------------


def test_the_settings_default_to_off_and_empty(monkeypatch):
    for name in ("RC3_BIBLE_REVIEW_ENABLED", "RC3_BIBLE_REVIEW_FIREBASE_PROJECTS", "RC3_BIBLE_FROZEN_ROOMS"):
        monkeypatch.delenv(name, raising=False)
    s = BibleReviewSettings(_env_file=None)
    assert (s.rc3_bible_review_enabled, s.firebase_projects, s.frozen_rooms) == (False, frozenset(), frozenset())
    assert not s.open_for(SANDBOX) and not s.open_for(None)


def test_the_settings_read_their_own_environment(monkeypatch):
    monkeypatch.setenv("RC3_BIBLE_REVIEW_ENABLED", "true")
    monkeypatch.setenv("RC3_BIBLE_REVIEW_FIREBASE_PROJECTS", f" {SANDBOX} , other ")
    monkeypatch.setenv("RC3_BIBLE_FROZEN_ROOMS", "series/S1/environments/e/rooms/r")
    s = BibleReviewSettings(_env_file=None)
    assert s.open_for(SANDBOX) and not s.open_for("toonyz-mithril-prod")
    assert s.frozen_rooms == frozenset({"series/S1/environments/e/rooms/r"})


def test_the_model_settings_default_to_the_owners_choice(monkeypatch):
    """E2-D7 (a′), then E2-6 V-1 / V-2 (owner 2026-11-18): the view check and the view drawing models."""
    for name in ("RC3_BIBLE_VISION_MODEL", "RC3_BIBLE_IMAGE_MODEL"):
        monkeypatch.delenv(name, raising=False)
    s = BibleReviewSettings(_env_file=None)
    assert (s.rc3_bible_vision_model, s.rc3_bible_image_model) == ("gemini-3.5-flash-lite", "gemini-3-pro-image")


def test_the_model_settings_read_their_own_environment_and_change_nothing_else(monkeypatch):
    for name in ("RC3_BIBLE_REVIEW_ENABLED", "RC3_BIBLE_REVIEW_FIREBASE_PROJECTS", "RC3_BIBLE_FROZEN_ROOMS",
                 "RC3_BIBLE_VIEWS_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("RC3_BIBLE_VISION_MODEL", "vision-model-under-test")
    monkeypatch.setenv("RC3_BIBLE_IMAGE_MODEL", "image-model-under-test")
    s = BibleReviewSettings(_env_file=None)
    assert (s.rc3_bible_vision_model, s.rc3_bible_image_model) == ("vision-model-under-test", "image-model-under-test")
    # setting a model opens nothing: the review and its views stay off and closed everywhere
    assert (s.rc3_bible_review_enabled, s.firebase_projects, s.frozen_rooms) == (False, frozenset(), frozenset())
    assert not s.open_for(SANDBOX) and not s.views_open_for(SANDBOX)


def test_the_views_flag_defaults_off_and_needs_the_review_open(monkeypatch):
    """E2-6: the view routes need their own flag on top of the review's flag and allowlist."""
    for name in ("RC3_BIBLE_REVIEW_ENABLED", "RC3_BIBLE_REVIEW_FIREBASE_PROJECTS", "RC3_BIBLE_VIEWS_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    assert BibleReviewSettings(_env_file=None).rc3_bible_views_enabled is False
    review_only = BibleReviewSettings(_env_file=None, rc3_bible_review_enabled=True,
                                      rc3_bible_review_firebase_projects=SANDBOX)
    assert review_only.open_for(SANDBOX) and not review_only.views_open_for(SANDBOX)
    views_only = BibleReviewSettings(_env_file=None, rc3_bible_views_enabled=True)
    assert not views_only.views_open_for(SANDBOX)
    both = BibleReviewSettings(_env_file=None, rc3_bible_review_enabled=True, rc3_bible_views_enabled=True,
                               rc3_bible_review_firebase_projects=SANDBOX)
    assert both.views_open_for(SANDBOX) and not both.views_open_for("toonyz-mithril-prod")
    monkeypatch.setenv("RC3_BIBLE_VIEWS_ENABLED", "true")
    assert BibleReviewSettings(_env_file=None).rc3_bible_views_enabled is True


def test_the_view_drawing_model_is_priced_like_its_preview():
    """E2-6 V-9: gemini-3-pro-image has its own price row (Google, 2026-11-18), so a drawing never books the default."""
    from app.services.credits import (
        IMAGE_MODEL_PRICING,
        IMAGE_MODEL_THINKING_PRICE,
        image_call_cost,
    )

    assert IMAGE_MODEL_PRICING["gemini-3-pro-image"] == (2.00, 120.00, 0.134)
    assert IMAGE_MODEL_THINKING_PRICE["gemini-3-pro-image"] == 12.00
    assert image_call_cost("gemini-3-pro-image") == 0.134
    # 560 input tokens, one 1K image (1,120 output tokens) and 500 thinking tokens
    assert image_call_cost("gemini-3-pro-image", 560, 1120, 500) == pytest.approx(
        (560 * 2.00 + 1120 * 120.00 + 500 * 12.00) / 1e6)


@pytest.mark.parametrize("kw", [{"enabled": False}, {"allow": ""}, {"project": "toonyz-mithril-prod"}, {"project": ""}])
def test_closed_unless_the_flag_is_on_and_the_project_is_allowlisted(monkeypatch, kw):
    api = Api(monkeypatch, **kw)
    for resp in (api.room(), api.decide("select_master", 0, "req-00000001", group="A"),
                 api.client.get("/api/v1/rc3-bible/project-rooms", params={"projectId": "Jxe"})):
        assert resp.status_code == 404 and _code(resp) == "not_found"
    assert api.r.db.commits == 0


def test_the_rc3_kill_switch_hides_the_route(monkeypatch):
    api = Api(monkeypatch, rc3=False)
    resp = api.room()
    assert resp.status_code == 404 and resp.json()["detail"] == "Not Found"  # the RC3 gate, before our own
    assert rc3_bible.router in RC3_ROUTERS


# --- reads (Q3, Q8, Q10) -----------------------------------------------------------------------------------------


def test_the_owner_reads_the_review_with_what_the_state_admits(monkeypatch):
    api = Api(monkeypatch)
    body = api.room().json()
    assert (body["canDecide"], body["decisionVersion"], body["frozen"]) == (True, 0, False)
    assert body["allowedActions"] == ["select_master"]
    assert [c["status"] for c in body["checks"]["current"]] == ["not_computable"] * 4 and body["checks"]["pending"] is None
    assert body["impact"]["staleFrames"] is None and body["impact"]["resolvesThroughRoom"] is False  # Q8
    assert body["approvedBeforeChecklist"] is False and body["reviewChecklist"] is None


def test_a_bound_projects_owner_reads_only_and_a_stranger_or_admin_is_refused(monkeypatch):
    api = Api(monkeypatch)
    body = api.as_user(PROJECT_OWNER).room().json()
    assert (body["canDecide"], body["allowedActions"]) == (False, [])
    assert api.as_user(STRANGER).room().status_code == 403
    assert api.as_user(STRANGER, role="admin").room().status_code == 403


def test_project_rooms_lists_the_rooms_for_its_owner_and_the_series_owner_only(monkeypatch):
    api = Api(monkeypatch)
    resp = api.as_user(PROJECT_OWNER).client.get("/api/v1/rc3-bible/project-rooms", params={"projectId": "Jxe"})
    assert resp.status_code == 200
    rooms = resp.json()["rooms"]
    assert [(x["backgroundId"], x["roomId"], x["roomApproval"]) for x in rooms] == [("APl", api.r.room_id, "draft")]
    assert api.as_user(OWNER).client.get("/api/v1/rc3-bible/project-rooms", params={"projectId": "Jxe"}).status_code == 200
    assert api.as_user(STRANGER).client.get("/api/v1/rc3-bible/project-rooms",
                                            params={"projectId": "Jxe"}).status_code == 403


# --- authorization of decisions (E2-D2) ---------------------------------------------------------------------------


def test_only_the_owner_decides_and_an_admin_is_no_exception(monkeypatch):
    api = Api(monkeypatch)
    for uid, role in ((STRANGER, None), (STRANGER, "admin"), (PROJECT_OWNER, None)):
        resp = api.as_user(uid, role).decide("select_master", 0, "req-00000001", group="A")
        assert (resp.status_code, _code(resp)) == (403, "not_owner")
    assert api.r.db.commits == 0
    resp = api.as_user(OWNER).decide("select_master", 0, "req-00000001", group="A")
    assert resp.status_code == 200 and resp.json()["decision"]["by"] == "owner:u1"


def test_a_client_sent_actor_is_ignored(monkeypatch):
    api = Api(monkeypatch)
    resp = api.decide("select_master", 0, "req-00000001", group="A", by="owner:someone-else")
    assert resp.status_code == 200 and api.r.db.docs[f"{api.r.room_path}/decisions/0001"]["by"] == "owner:u1"


def test_a_scope_without_an_owner_takes_no_decision(monkeypatch):
    api = Api(monkeypatch, owner=None)
    resp = api.decide("select_master", 0, "req-00000001", group="A")
    assert (resp.status_code, _code(resp)) == (409, "owner_unknown")


@pytest.mark.parametrize("fields,missing", [
    ({"requestId": None}, "requestId"), ({"requestId": "short"}, "requestId"),
    ({"requestId": "has spaces in it"}, "requestId"), ({"expectedDecisionVersion": None}, "expectedDecisionVersion"),
    ({"expectedDecisionVersion": -1}, "expectedDecisionVersion"), ({"reason": ""}, "reason"),
])
def test_request_id_expected_version_and_reason_are_required(monkeypatch, fields, missing):
    api = Api(monkeypatch)
    body = {"root": api.r.root, "envId": api.r.env_id, "roomId": api.r.room_id, "action": "select_master",
            "expectedDecisionVersion": 0, "requestId": "req-00000001", "reason": "x", "group": "A", **fields}
    body = {k: v for k, v in body.items() if v is not None}
    resp = api.client.post("/api/v1/rc3-bible/decisions", json=body)
    assert resp.status_code == 422 and missing in str(resp.json()) and api.r.db.commits == 0


def test_recommend_is_not_an_api_action_and_bad_ids_are_refused(monkeypatch):
    api = Api(monkeypatch)
    assert _code(api.decide("recommend", 0, "req-00000001", group="A")) == "action_not_allowed"
    resp = api.client.post("/api/v1/rc3-bible/decisions", json={
        "root": "projects/../x", "envId": "e", "roomId": "r", "action": "approve", "expectedDecisionVersion": 0,
        "requestId": "req-00000001", "reason": "x"})
    assert (resp.status_code, _code(resp)) == (422, "invalid_root")


# --- concurrency and idempotency through HTTP (Q5, Q6) -------------------------------------------------------------


def test_a_stale_decision_is_a_conflict_with_the_current_version(monkeypatch):
    api = Api(monkeypatch)
    assert api.decide("select_master", 0, "req-00000001", group="A").status_code == 200
    resp = api.decide("select_master", 0, "req-00000002", group="B")
    assert resp.status_code == 409 and resp.json()["detail"]["currentDecisionVersion"] == 1
    assert api.r.room["masterSelection"]["group"] == "A"


def test_a_retried_request_is_replayed_not_repeated(monkeypatch):
    api = Api(monkeypatch)
    first = api.decide("select_master", 0, "req-00000001", group="A").json()
    again = api.decide("select_master", 0, "req-00000001", group="A").json()
    assert (again["replayed"], again["decision"]) == (True, first["decision"]) and len(api.r.log()) == 1
    resp = api.decide("select_master", 0, "req-00000001", group="B")
    assert (resp.status_code, _code(resp)) == (409, "request_mismatch")


# --- freeze (E2-D1) ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("action,fields", [
    ("select_master", {"group": "B"}), ("approve", {"checklist": CHECKLIST}),
    ("approve_change", {"version": 3, "checklist": CHECKLIST}), ("revert", {"to": 1}),
])
def test_the_four_actions_on_a_frozen_room_are_refused_before_any_read(monkeypatch, action, fields):
    probe = Room()
    api = Api(monkeypatch, frozen=f"{probe.ref()},series/S1/environments/x/rooms/y")
    reads = api.r.db.reads
    resp = api.decide(action, 0, "req-00000001", **fields)
    assert (resp.status_code, _code(resp)) == (409, "ROOM_FROZEN")
    assert api.r.db.reads == reads and api.r.db.commits == 0


def test_a_frozen_room_reads_as_frozen_and_offers_no_frozen_action(monkeypatch):
    probe = Room()
    api = Api(monkeypatch, frozen=probe.ref())
    body = api.room().json()
    assert body["frozen"] is True and not set(body["allowedActions"]) & set(review.FROZEN_ACTIONS)


# --- checklist, pending versions, coordinates ----------------------------------------------------------------------


def test_approval_needs_the_checklist_and_a_change_stays_pending(monkeypatch):
    api = Api(monkeypatch)
    assert api.decide("select_master", 0, "req-00000001", group="A").status_code == 200
    resp = api.decide("approve", 1, "req-00000002")
    assert (resp.status_code, _code(resp)) == (422, "CHECKLIST_INCOMPLETE")
    resp = api.decide("approve", 1, "req-00000003", checklist=CHECKLIST, overrideReason="nothing is open")
    assert (resp.status_code, _code(resp)) == (422, "OVERRIDE_UNUSED")
    assert api.decide("approve", 1, "req-00000004", checklist=CHECKLIST).status_code == 200
    current = api.r.db.docs[f"{api.r.room_path}/versions/2"]
    resp = api.decide("propose_change", 2, "req-00000005", version={**current, "kind": "renovation"})
    assert resp.status_code == 200 and (api.r.room["currentVersion"], api.r.room["pendingVersion"]) == (2, 3)
    body = api.room().json()
    assert body["pendingVersion"]["version"] == 3 and body["checks"]["pending"] is not None
    assert "approve_change" in body["allowedActions"]


def test_the_review_carries_reason_keys_and_an_approval_stores_its_checks_without_them(monkeypatch):
    """RC4 E2-4.2: the current and the pending checks reach the client with their keys and parameters; the approved
    version's ``reviewChecks`` and the decision log keep exactly ``{code, status, reason}``."""
    api = Api(monkeypatch)
    first = api.room().json()["checks"]["current"]
    assert [(c["reasonKey"], c["params"]) for c in first] == [
        ("conn_none", {}), ("overlap_unknown", {}), ("view_unchecked", {}), ("object_unseen", {"n": 3})]
    assert api.decide("select_master", 0, "req-00000001", group="A").status_code == 200
    assert api.decide("approve", 1, "req-00000002", checklist=CHECKLIST).status_code == 200
    version = api.r.db.docs[f"{api.r.room_path}/versions/2"]
    log = api.r.db.docs[f"{api.r.room_path}/decisions/0002"]
    for stored in (version["reviewChecks"], log["checks"]):
        assert [set(c) for c in stored] == [{"code", "status", "reason"}] * 4
        assert [c["reason"] for c in stored] == [c["reason"] for c in first]
    objects = [{**o, "continuityEssential": False} if o["objectId"] == "obj_desk" else o for o in version["objects"]]
    resp = api.decide("propose_change", 2, "req-00000003", version={**version, "kind": "correction", "objects": objects})
    assert resp.status_code == 200
    checks = api.room().json()["checks"]
    current = {c["reasonKey"]: c["params"] for c in checks["current"]}
    pending = {c["reasonKey"]: c["params"] for c in checks["pending"]}
    assert (current["object_unseen"], pending["object_unseen"]) == ({"n": 3}, {"n": 2})  # each version's own count


@pytest.mark.parametrize("change,code", [
    ({"kind": "correction", "walkable": {"polygon": [[0, 0], [1, 0], [1, 1]]}}, "NO_COORDINATES"),
    ({"kind": "correction", "shape": {"type": "rect", "width": 3.2, "depth": 4.0}}, "NO_COORDINATES"),
    ({"kind": "persistent_change"}, "STORY_CHANGE_NEEDS_LEDGER"),
    ({"kind": "repaint"}, "CHANGE_KIND"),
])
def test_proposals_with_coordinates_or_the_wrong_kind_are_refused(monkeypatch, change, code):
    api = Api(monkeypatch)
    api.decide("select_master", 0, "req-00000001", group="A")
    api.decide("approve", 1, "req-00000002", checklist=CHECKLIST)
    before = api.r.db.snapshot()
    current = api.r.db.docs[f"{api.r.room_path}/versions/2"]
    resp = api.decide("propose_change", 2, "req-00000003", version={**current, **change})
    assert (resp.status_code, _code(resp)) == (422, code) and api.r.db.snapshot() == before


def test_state_refusals_are_conflicts(monkeypatch):
    api = Api(monkeypatch)
    resp = api.decide("approve", 0, "req-00000001", checklist=CHECKLIST)
    assert (resp.status_code, _code(resp)) == (409, "NO_MASTER")


# --- RC4 E2-4: the wall-order edit through HTTP --------------------------------------------------------------------


def _edit(api, version, toggle=0):
    v = api.r.db.docs[f"{api.r.room_path}/versions/{version}"]
    items = [{"objectId": o["objectId"], "against": o.get("against"), "order": o.get("order"),
              "permanence": o.get("permanence"), "continuityEssential": bool(o.get("continuityEssential"))}
             for o in v["objects"]]
    items[toggle]["continuityEssential"] = not items[toggle]["continuityEssential"]
    return items


def test_the_review_offers_the_edit_that_fits_the_room_state(monkeypatch):
    api = Api(monkeypatch)
    api.decide("select_master", 0, "req-00000001", group="A")
    assert "edit_draft_objects" in api.room().json()["allowedActions"]  # a draft with a master
    api.decide("approve", 1, "req-00000002", checklist=CHECKLIST)
    actions = api.room().json()["allowedActions"]
    assert "propose_objects" in actions and "edit_draft_objects" not in actions
    api.decide("propose_objects", 2, "req-00000003", objects=_edit(api, 2))
    actions = api.room().json()["allowedActions"]
    assert {"approve_change", "withdraw_change"} <= set(actions) and "propose_objects" not in actions


def test_a_draft_edit_and_an_approved_proposal_through_http(monkeypatch):
    api = Api(monkeypatch)
    api.decide("select_master", 0, "req-00000001", group="A")
    resp = api.decide("edit_draft_objects", 1, "req-00000002", objects=_edit(api, 2))
    assert resp.status_code == 200 and resp.json()["decision"]["kind"] == "edit_layout"
    assert api.r.room["currentVersion"] == 3
    api.decide("approve", 2, "req-00000003", checklist=CHECKLIST)
    resp = api.decide("propose_objects", 3, "req-00000004", objects=_edit(api, 3), kind="renovation")
    assert resp.status_code == 200 and (api.r.room["currentVersion"], api.r.room["pendingVersion"]) == (3, 4)
    assert api.r.db.docs[f"{api.r.room_path}/versions/4"]["kind"] == "renovation"
    resp = api.decide("withdraw_change", 4, "req-00000005")
    assert resp.status_code == 200 and api.r.room["pendingVersion"] is None and api.r.room["currentVersion"] == 3


@pytest.mark.parametrize("fields,code", [
    ({}, "missing_fields"),
    ({"objects": [{"objectId": "obj_ghost", "against": "N", "order": 1}]}, "OBJECT_ID"),
    ({"objects": "not a list"}, None),  # rejected by the body model (422)
    ({"kind": "destruction"}, "STORY_CHANGE_NEEDS_LEDGER"),
])
def test_object_edits_are_validated(monkeypatch, fields, code):
    api = Api(monkeypatch)
    api.decide("select_master", 0, "req-00000001", group="A")
    body = {"objects": _edit(api, 2), **fields} if fields.get("kind") else fields
    before = api.r.db.snapshot()
    resp = api.decide("edit_draft_objects", 1, "req-00000002", **body)
    assert resp.status_code == 422 and api.r.db.snapshot() == before
    if code:
        assert _code(resp) == code


def test_a_draft_edit_on_a_frozen_room_is_refused_before_any_read_but_a_proposal_is_not(monkeypatch):
    probe = Room()
    api = Api(monkeypatch, frozen=probe.ref())
    reads = api.r.db.reads
    resp = api.decide("edit_draft_objects", 1, "req-00000001", objects=[{"objectId": "x"}])
    assert (resp.status_code, _code(resp)) == (409, "ROOM_FROZEN") and api.r.db.reads == reads
    resp = api.decide("withdraw_change", 0, "req-00000002")
    assert resp.status_code == 409 and _code(resp) == "NO_PENDING"  # not frozen: it reached the rules
