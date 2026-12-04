"""RC4 E2-6 (V-E): the owner's view routes, mounted as production mounts them, on the in-process fake Firestore.

The provider step (``app.services.rc3_bible_views``, covered in ``test_rc3_bible_view_providers``) is faked here, and
a sentinel makes any real image or LLM provider call fail the test. No network, no live Firestore, no store.
"""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.deps import CurrentUser
from app.api.rc3_gate import include_rc3_routers
from app.api.routes import rc3_bible
from app.core import rc3_bible_read as bible_read
from app.core import rc3_bible_views as bible_views
from app.core.rc3_bible_settings import BibleReviewSettings
from app.providers import llm as llm_module
from app.providers.image import gemini as image_module
from app.services import credits
from app.services import rc3_bible_views as view_service
from app.services.rc3_background_bible import is_bible_path
from tests.test_rc3_bible_transactions import CHECKLIST, Room

SANDBOX = "toonyz-mithril-sandbox-test"
OWNER, STRANGER = "u1", "u9"
DRAW_USD = bible_views.draw_estimate(credits.IMAGE_MODEL_PRICING["gemini-3-pro-image"],
                                     credits.IMAGE_MODEL_THINKING_PRICE["gemini-3-pro-image"])
CHECK_USD = bible_views.check_estimate(credits.TOKEN_PRICING["gemini-3.5-flash-lite"])
CLEAN = {"counts": [{"element": "desk", "count": 1}], "extra": [], "people": 0}


class ViewsApi:
    def __init__(self, monkeypatch, *, views=True, review=True, frozen="", image_model="gemini-3-pro-image",
                 reply=CLEAN, draw_error=None):
        self.r = Room()
        self.user = CurrentUser(uid=OWNER)
        self.draws, self.checks = [], []
        settings = BibleReviewSettings(_env_file=None, rc3_bible_review_enabled=review,
                                       rc3_bible_review_firebase_projects=SANDBOX, rc3_bible_views_enabled=views,
                                       rc3_bible_frozen_rooms=frozen, rc3_bible_image_model=image_model)
        monkeypatch.setattr(rc3_bible, "get_bible_settings", lambda: settings)
        monkeypatch.setattr(rc3_bible, "get_settings",
                            lambda: SimpleNamespace(firebase_project_id=SANDBOX, gemini_api_key="test-key"))
        monkeypatch.setattr(rc3_bible, "_db", lambda: self.r.db)
        monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(rc3_enabled=True))

        async def draw(plan, *, api_key, owner_uid, root, request_id):
            self.draws.append({"plan": plan, "owner": owner_uid, "root": root, "request": request_id})
            if draw_error:
                raise view_service.ViewProviderError(draw_error, "blocked", 0.0)
            return {"imageRef": f"https://bucket/{plan['imageKey']}", "costUsd": 0.155, "model": plan["model"]}

        async def check(plan, *, api_key, owner_uid, root, request_id):
            self.checks.append({"plan": plan, "owner": owner_uid, "request": request_id})
            return {"reply": reply, "costUsd": 0.0037}

        monkeypatch.setattr(view_service, "draw", draw)
        monkeypatch.setattr(view_service, "check", check)

        def no_provider(*_a, **_k):
            raise AssertionError("a real provider was reached")

        monkeypatch.setattr(image_module.GeminiImageProvider, "generate_image", no_provider)
        monkeypatch.setattr(llm_module, "get_llm_provider", no_provider)
        app = FastAPI()
        include_rc3_routers(app)
        app.dependency_overrides[deps.get_current_user] = lambda: self.user
        self.client = TestClient(app)

    def as_user(self, uid):
        self.user = CurrentUser(uid=uid)
        return self

    def where(self):
        return {"root": self.r.root, "envId": self.r.env_id, "roomId": self.r.room_id}

    def views(self):
        return self.client.get("/api/v1/rc3-bible/views", params=self.where())

    def draw(self, wall, request_id, confirm=DRAW_USD, **extra):
        return self.client.post("/api/v1/rc3-bible/views/draw", json={**self.where(), "wall": wall,
                                                                      "requestId": request_id,
                                                                      "confirmCostUsd": confirm, **extra})

    def check(self, view_id, request_id, confirm=CHECK_USD):
        return self.client.post("/api/v1/rc3-bible/views/check", json={**self.where(), "viewId": view_id,
                                                                       "requestId": request_id,
                                                                       "confirmCostUsd": confirm})

    def decide(self, action, view_id, request_id, **extra):
        return self.client.post("/api/v1/rc3-bible/views/decision",
                                json={**self.where(), "action": action, "viewId": view_id, "requestId": request_id,
                                      "reason": "because", **extra})


def _code(resp):
    return resp.json()["detail"]["code"]


async def _select(api):
    await api.r.decide("select_master", 0, "req-select-a", group="A")


@pytest.fixture
def api(monkeypatch):
    import asyncio

    a = ViewsApi(monkeypatch)
    asyncio.run(_select(a))
    return a


def _drawn(api, wall="E", request_id="req-draw-east"):
    resp = api.draw(wall, request_id)
    assert resp.status_code == 200, resp.json()
    return resp.json()["viewId"]


# --- gates -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kw", [{"views": False}, {"review": False}])
def test_the_view_routes_do_not_exist_unless_both_flags_are_on(monkeypatch, kw):
    a = ViewsApi(monkeypatch, **kw)
    for resp in (a.views(), a.draw("E", "req-draw-east"), a.check("view_x", "req-check-1"),
                 a.decide("approve_view", "view_x", "req-approve-1")):
        assert resp.status_code == 404 and _code(resp) == "not_found"
    assert a.draws == a.checks == [] and a.r.db.commits == 0


def test_the_room_review_says_whether_the_views_section_exists(monkeypatch):
    on = ViewsApi(monkeypatch)
    assert on.client.get("/api/v1/rc3-bible/room", params=on.where()).json()["viewsEnabled"] is True
    off = ViewsApi(monkeypatch, views=False)
    assert off.client.get("/api/v1/rc3-bible/room", params=off.where()).json()["viewsEnabled"] is False


# --- reads -----------------------------------------------------------------------------------------------------------


def test_the_owner_reads_coverage_views_proposals_models_and_estimates(api):
    out = api.views().json()
    assert {w: c["state"] for w, c in out["coverage"].items()} == {"N": "drafted", "E": "uncovered",
                                                                  "S": "uncovered", "W": "drafted"}
    assert [p["wall"] for p in out["proposals"]] == ["E", "S"] and out["proposals"][1]["needsNote"] is True
    assert out["models"] == {"image": "gemini-3-pro-image", "vision": "gemini-3.5-flash-lite", "drawUsd": DRAW_USD,
                             "checkUsd": CHECK_USD,
                             "readUsd": bible_read.read_estimate(credits.TOKEN_PRICING["gemini-3.5-flash-lite"])}
    assert out["reads"] == {}  # RC4 E2-4b: no view is approved, so none is read
    assert out["canDecide"] and out["masterViewId"] == api.r.room["masterSelection"]["viewId"]
    assert all("latestCheck" in v for v in out["views"])
    assert api.as_user(STRANGER).views().status_code == 403


# --- drawing ---------------------------------------------------------------------------------------------------------


def test_a_drawing_needs_the_current_estimate_confirmed_and_calls_nothing_otherwise(api):
    resp = api.draw("E", "req-draw-east", confirm=0.01)
    assert resp.status_code == 409 and _code(resp) == "cost_changed"
    assert resp.json()["detail"]["estimateUsd"] == DRAW_USD and api.draws == [] and api.r.db.commits == 1


def test_an_unpriced_image_model_is_never_called(monkeypatch):
    import asyncio

    a = ViewsApi(monkeypatch, image_model="some-unpriced-image-model")
    asyncio.run(_select(a))
    assert a.views().json()["models"]["drawUsd"] is None
    resp = a.draw("E", "req-draw-east", confirm=0)
    assert resp.status_code == 409 and _code(resp) == "model_unavailable" and a.draws == []


def test_only_the_scope_owner_draws(api):
    resp = api.as_user(STRANGER).draw("E", "req-draw-east")
    assert resp.status_code == 403 and _code(resp) == "not_owner" and api.draws == []


def test_a_drawing_is_recorded_drawn_once_and_registered_and_a_repeat_replays(api):
    commits = api.r.db.commits
    resp = api.draw("E", "req-draw-east")
    out = resp.json()
    assert resp.status_code == 200 and out["state"] == "done" and out["wall"] == "E" and out["costUsd"] == 0.155
    [call] = api.draws
    assert call["plan"]["model"] == "gemini-3-pro-image" and call["owner"] == OWNER and call["root"] == api.r.root
    assert call["plan"]["referenceViewId"] == api.r.room["masterSelection"]["viewId"]
    doc = api.r.db.docs[f"{api.r.env_path}/views/{out['viewId']}"]
    assert (doc["faces"], doc["kind"], doc["approval"]["state"]) == ("E", "coverage", "draft")
    assert api.r.db.commits - commits == 3  # recorded, uploaded, registered
    replay = api.draw("E", "req-draw-east")
    assert replay.status_code == 200 and replay.json()["replayed"] and len(api.draws) == 1
    clash = api.draw("S", "req-draw-east", note="plain wall")
    assert clash.status_code == 409 and _code(clash) == "request_mismatch" and len(api.draws) == 1
    written = [p for p in api.r.db.docs if "req-draw-east" in p or p.endswith(out["viewId"])]
    assert written and all(is_bible_path(p, [api.r.root]) for p in written)


@pytest.mark.parametrize("wall,extra,status,code", [
    ("N", {}, 409, "WALL_COVERED"), ("S", {}, 422, "WALL_NEEDS_NOTE"), ("S", {"note": "x" * 700}, 422, "NOTE_TOO_LONG"),
])
def test_a_drawing_follows_the_wall_rules(api, wall, extra, status, code):
    resp = api.draw(wall, "req-draw-x1", **extra)
    assert resp.status_code == status and _code(resp) == code and api.draws == []


def test_a_failed_drawing_is_recorded_its_wall_released_and_a_repeat_replays_the_failure(monkeypatch):
    import asyncio

    a = ViewsApi(monkeypatch, draw_error="provider_error")
    asyncio.run(_select(a))
    resp = a.draw("E", "req-draw-east")
    assert resp.status_code == 502 and _code(resp) == "provider_error" and resp.json()["detail"]["costUsd"] == 0.0
    assert a.r.db.docs[f"{a.r.room_path}/viewRequests/req-draw-east"]["state"] == "failed"
    assert a.r.db.docs[f"{a.r.room_path}/viewLocks/E"]["state"] == "released"
    replay = a.draw("E", "req-draw-east")
    assert replay.status_code == 200 and replay.json()["state"] == "failed" and len(a.draws) == 1


# --- checks and view decisions ------------------------------------------------------------------------------------


def test_a_checked_view_is_approved_by_the_owner_and_covers_its_wall(api):
    vid = _drawn(api)
    unchecked = api.decide("approve_view", vid, "req-approve-1")
    assert unchecked.status_code == 409 and _code(unchecked) == "VIEW_UNCHECKED"
    checked = api.check(vid, "req-check-east")
    assert checked.status_code == 200 and checked.json()["findings"] == [] and len(api.checks) == 1
    assert api.checks[0]["plan"]["model"] == "gemini-3.5-flash-lite"
    assert api.check(vid, "req-check-east").json()["replayed"] and len(api.checks) == 1
    assert api.as_user(STRANGER).decide("approve_view", vid, "req-approve-2").status_code == 403
    approved = api.as_user(OWNER).decide("approve_view", vid, "req-approve-2")
    assert approved.status_code == 200 and approved.json()["approval"]["state"] == "approved"
    assert api.views().json()["coverage"]["E"]["state"] == "approved"
    again = api.check(vid, "req-check-again")
    assert again.status_code == 409 and _code(again) == "VIEW_NOT_DRAFT" and len(api.checks) == 1


def test_findings_are_approved_only_with_an_override(monkeypatch):
    import asyncio

    a = ViewsApi(monkeypatch, reply={"counts": [], "extra": [], "people": 0})
    asyncio.run(_select(a))
    vid = _drawn(a)
    assert [f["code"] for f in a.check(vid, "req-check-east").json()["findings"]] == ["ENV_VIEW_CONFLICT"]
    blocked = a.decide("approve_view", vid, "req-approve-1")
    assert blocked.status_code == 409 and _code(blocked) == "VIEW_FINDINGS_OPEN"
    ok = a.decide("approve_view", vid, "req-approve-2", overrideReason="redraw later")
    assert ok.status_code == 200 and ok.json()["approval"]["override"]["codes"] == ["ENV_VIEW_CONFLICT"]
    # the room's approval now sees the conflict through the existing decisions route
    room = a.client.post("/api/v1/rc3-bible/decisions", json={
        **a.where(), "action": "approve", "expectedDecisionVersion": a.r.room["decisionVersion"],
        "requestId": "req-approve-room", "reason": "ok", "checklist": CHECKLIST})
    assert room.status_code == 422 and _code(room) == "CHECKS_OPEN"  # the decisions route's existing mapping


def test_a_frozen_room_draws_and_checks_but_refuses_approval_before_any_read(monkeypatch):
    import asyncio

    probe = Room()
    a = ViewsApi(monkeypatch, frozen=probe.ref())
    asyncio.run(_select(a))
    vid = _drawn(a)
    assert a.check(vid, "req-check-east").status_code == 200
    reads = a.r.db.reads
    resp = a.decide("approve_view", vid, "req-approve-1")
    assert resp.status_code == 409 and _code(resp) == "ROOM_FROZEN" and a.r.db.reads == reads
    assert a.decide("reject_view", vid, "req-reject-1").status_code == 200


def test_an_unknown_view_or_action_is_refused(api):
    resp = api.decide("approve_view", "view_missing", "req-approve-1")
    assert resp.status_code == 404 and _code(resp) == "NO_VIEW"
    resp = api.decide("delete_view", "view_missing", "req-delete-1")
    assert resp.status_code == 422 and _code(resp) == "action_not_allowed"


@pytest.mark.parametrize("where, code", [
    ({"root": "users/u1"}, "invalid_root"),
    ({"root": "series/../s1"}, "invalid_root"),
    ({"envId": "env/../x"}, "invalid_id"),
    ({"roomId": "room 1"}, "invalid_id"),
])
def test_a_malformed_place_is_refused_on_every_view_write_before_any_read(api, where, code):
    """Phase 0 close-out (route mutants RM053, RM056): the paid view actions and the decision check the root and the
    IDs first; a malformed one is a 422 before the owner is looked up, anything is recorded or a provider is called."""
    commits = api.r.db.commits
    good = api.where
    api.where = lambda: {**good(), **where}
    for resp in (api.draw("E", "req-draw-bad"), api.check("view_x", "req-check-bad"),
                 api.decide("approve_view", "view_x", "req-approve-bad")):
        assert resp.status_code == 422 and _code(resp) == code, resp.json()
    assert api.draws == api.checks == [] and api.r.db.commits == commits
