"""Phase 0 P0-4g (SR-22, SR-23, SR-24, SR-26): who may use the RC3 read routes, the admin routes, the series video
guide and the series-level records a project points at.

SR-26: a route that reaches records kept at the series level through the project's stored ``seriesId`` (which the
project's owner can change in the browser) checks the project and then that stored series
(``require_project_and_series_access``; the series' owner or an admin by ``mithrilUsers``), before anything else. Two
routes keep their own project rule and add the series check after it (the voice acknowledgement and the series-sheet
use). Routes that read and write only the project's own records keep the project check alone.

SR-22: the place, identity and series-asset read routes check the project (``require_project_access``).

SR-23: every ``/admin`` route is an admin's by ``mithrilUsers`` (``require_admin`` on the router).

SR-24: the series video guide checks the series (and, for the paid regeneration, the project too) before it reads,
writes or calls the provider.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import app.api.rc3_access as access
from app.api import deps
from app.api.routes import (
    admin,
    rc3_approvals,
    rc3_identity,
    rc3_places,
    rc3_series_assets,
    rc3_voice_bible,
    rc3_world,
    series_video_guide,
)
from app.config import get_settings
from app.models.job import SeriesVideoGuideRegenerateRequest, SeriesVideoGuideUpdateRequest
from tests.test_p0_4f_rc3_world_voice_access import (
    ROUTES,
    VOICE_DOWNSTREAM,
    WORLD_DOWNSTREAM,
    Proceeded,
    _call,
    _Recorder,
)

OWNER = SimpleNamespace(uid="u1", role=None, name=None, email=None)
STRANGER = SimpleNamespace(uid="u3", role="user", name=None, email=None)
ADMIN = SimpleNamespace(uid="a1", role=None, name=None, email=None)
FORGED = SimpleNamespace(uid="u9", role="admin", name=None, email=None)  # says admin, is not one
EMPTY = SimpleNamespace(uid="", role=None, name=None, email=None)
ADMINS = {"a1"}
SERIES = {"s-own": "u1", "s-theirs": "u2", "s-ownerless": None}
PROJECTS = {
    "solo": {"ownerId": "u1"},
    "own-series": {"ownerId": "u1", "seriesId": "s-own"},
    "foreign-series": {"ownerId": "u1", "seriesId": "s-theirs"},  # u1's project pointed at u2's series
    "ownerless-series": {"ownerId": "u1", "seriesId": "s-ownerless"},
    "missing-series": {"ownerId": "u1", "seriesId": "s-gone"},
    "bad-series": {"ownerId": "u1", "seriesId": "a/b"},
    "odd-series": {"ownerId": "u1", "seriesId": 7},
    "theirs": {"ownerId": "u2", "seriesId": "s-theirs"},
    "theirs-solo": {"ownerId": "u2"},
    "admins-own-foreign-series": {"ownerId": "a1", "seriesId": "s-theirs"},  # an admin's own project, u2's series
}
PROJECT_FORBIDDEN = {"code": "forbidden", "message": "Only the project's owner or an admin can do this"}
SERIES_FORBIDDEN = {"code": "forbidden", "message": "Only the series' owner or an admin can do this"}

# The project routes of the story-world and Voice Bible routers that reach series-level records (SR-26), and those that
# touch only the project's own records (its run, its state sheets, its backgrounds).
SERIES_ENDPOINTS = {
    "episodes", "entities", "entity_decision", "ledger", "abilities", "relationships", "identity_states",
    "seed_profiles", "set_voice", "set_traits", "approve_profile", "design_voice", "pick_design", "make_reference",
    "approve_reference", "seed_lexicon", "save_lexicon", "sync_lexicon",
}
PROJECT_ONLY_ENDPOINTS = {"set_timeline", "state_sheets", "background_views"}
OWN_RULE = {
    "set_order": "the stored series' owner exactly (D-3c-6)",
    "acknowledge_drafts": "require_project_decider, then the stored series (P0-4g)",
}
SERIES_ROUTES = [r for r in ROUTES if r[2] in SERIES_ENDPOINTS]
PROJECT_ONLY_ROUTES = [r for r in ROUTES if r[2] in PROJECT_ONLY_ENDPOINTS]
PAID_SERIES = [r for r in SERIES_ROUTES if r[0] in ("world-abilities-draw-effect", "voice-design", "voice-reference")]


@pytest.fixture
def store(monkeypatch):
    """The project and series store, ``mithrilUsers``, and a recorder for whatever a route does after its check."""
    state = SimpleNamespace(project_reads=[], series_reads=[], admin_reads=[], proceeded=[])

    async def get_project(project_id):
        state.project_reads.append(project_id)
        return dict(PROJECTS[project_id]) if project_id in PROJECTS else None

    async def series_owner(series_id):
        state.series_reads.append(series_id)
        return SERIES.get(series_id)

    async def is_admin(uid):
        state.admin_reads.append(uid)
        return uid in ADMINS

    monkeypatch.setattr(
        access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project, series_owner=series_owner)
    )
    import app.services.credits as credits

    monkeypatch.setattr(credits, "get_credits_service", lambda: SimpleNamespace(is_admin=is_admin))
    import app.services.firestore as firestore

    monkeypatch.setattr(firestore, "get_id_converter_service", _Recorder("firestore.get_id_converter_service", state))
    monkeypatch.setattr(firestore, "get_story_splits_service", _Recorder("firestore.get_story_splits_service", state))
    for module, names in (
        (rc3_world, WORLD_DOWNSTREAM),
        (rc3_voice_bible, VOICE_DOWNSTREAM),
        (rc3_places, ("get_rc3_run_service", "places")),
        (rc3_identity, ("get_rc3_run_service", "rc3_identity_assets")),
        (rc3_series_assets, ("rc3_series_assets",)),
        (series_video_guide, ("get_series_video_guide_service", "get_id_converter_service", "download_json_object")),
    ):
        for name in names:
            assert hasattr(module, name), f"{module.__name__}.{name}"
            monkeypatch.setattr(module, name, _Recorder(f"{module.__name__.rsplit('.', 1)[1]}.{name}", state))
    import app.workers.handlers.series_video_guide as guide_handler

    monkeypatch.setattr(guide_handler, "generate_series_video_guide", _Recorder("generate_series_video_guide", state))
    settings = get_settings()
    for flag in ("rc3_story_timeline_enabled", "rc3_world_state_enabled", "rc3_state_refs_enabled",
                 "rc3_abilities_enabled", "rc3_relationships_enabled", "rc3_zone_views_enabled",
                 "rc3_voice_bible_enabled", "rc3_voice_design_enabled", "rc3_voice_language_enabled",
                 "rc3_place_sets_enabled", "rc3_identity_assets_enabled", "rc3_series_assets_enabled"):
        monkeypatch.setattr(settings, flag, True)
    monkeypatch.setattr(settings, "rc3_entity_registry_mode", "on")
    monkeypatch.setattr(settings, "elevenlabs_api_key", "test-key")
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    return state


# ------------------------------------------------------------------------------------------------------------ SR-26


@pytest.mark.asyncio
@pytest.mark.parametrize("route", SERIES_ROUTES, ids=[r[0] for r in SERIES_ROUTES])
@pytest.mark.parametrize(
    "project_id, user",
    [
        ("foreign-series", OWNER),  # own project, another user's series
        ("foreign-series", FORGED),  # the proxy's role is not trusted (refused on the project already)
        ("ownerless-series", OWNER),  # a series with no owner is nobody's
        ("missing-series", OWNER),  # no such series
        ("bad-series", OWNER),  # not a series ID
        ("odd-series", OWNER),  # not a string
    ],
    ids=["foreign", "forged-admin-role", "ownerless", "missing", "malformed", "not-a-string"],
)
async def test_a_series_route_refuses_a_series_that_is_not_the_callers(store, route, project_id, user):
    with pytest.raises(HTTPException) as caught:
        await _call(route, project_id, user)

    assert caught.value.status_code == 403
    assert caught.value.detail == (PROJECT_FORBIDDEN if user is FORGED else SERIES_FORBIDDEN)
    assert store.proceeded == []  # nothing read or written, no spend check, no provider call
    assert store.project_reads == [project_id]  # one read of the project: the series checked is the stored one


@pytest.mark.asyncio
@pytest.mark.parametrize("route", SERIES_ROUTES, ids=[r[0] for r in SERIES_ROUTES])
@pytest.mark.parametrize(
    "project_id, user, series_reads",
    [
        ("own-series", OWNER, ["s-own"]),
        ("solo", OWNER, []),  # no series: the project check alone
        ("theirs", ADMIN, ["s-theirs"]),
        ("foreign-series", ADMIN, ["s-theirs"]),
    ],
    ids=["owner-own-series", "owner-no-series", "admin", "admin-foreign-pointer"],
)
async def test_a_series_route_goes_on_for_the_series_owner_or_an_admin(store, route, project_id, user, series_reads):
    with pytest.raises(Proceeded):
        await _call(route, project_id, user)

    assert store.project_reads == [project_id]
    assert store.series_reads == series_reads
    assert len(store.proceeded) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("route", PAID_SERIES, ids=[r[0] for r in PAID_SERIES])
async def test_a_paid_series_route_checks_the_series_before_the_spend_limit(store, route, monkeypatch):
    _, module, *_ = route
    spent = []

    async def enforce_spend(*args, **kwargs):
        spent.append(args)

    monkeypatch.setattr(module, "enforce_spend", enforce_spend)

    with pytest.raises(HTTPException) as caught:
        await _call(route, "foreign-series", OWNER)
    assert caught.value.detail == SERIES_FORBIDDEN
    assert spent == [] and store.proceeded == []


@pytest.mark.asyncio
@pytest.mark.parametrize("route", PROJECT_ONLY_ROUTES, ids=[r[0] for r in PROJECT_ONLY_ROUTES])
async def test_a_project_only_route_keeps_the_project_check_alone(store, route):
    """These reach only the project's own records: the series it points at is never read, and the project's owner
    goes on whatever it points at (a stranger is still refused, P0-4f)."""
    with pytest.raises(Proceeded):
        await _call(route, "foreign-series", OWNER)
    assert store.series_reads == []
    with pytest.raises(HTTPException) as caught:
        await _call(route, "foreign-series", STRANGER)
    assert caught.value.detail == PROJECT_FORBIDDEN


def test_every_story_world_and_voice_route_is_classified():
    """A new route on these routers must be classified here (series-scoped, project-only, or its own rule)."""
    seen = set()
    for module in (rc3_world, rc3_voice_bible):
        for route in module.router.routes:
            if isinstance(route, APIRoute):
                seen.add(route.endpoint.__name__)
    assert seen == SERIES_ENDPOINTS | PROJECT_ONLY_ENDPOINTS | set(OWN_RULE)
    assert {r[2] for r in ROUTES} == SERIES_ENDPOINTS | PROJECT_ONLY_ENDPOINTS


def _ack(project_id):
    return rc3_voice_bible.AcknowledgeRequest(project_id=project_id, run_id="r", profiles=[])


@pytest.mark.asyncio
async def test_the_voice_acknowledgement_refuses_another_users_series_after_its_own_rule(store):
    with pytest.raises(HTTPException) as caught:
        await rc3_voice_bible.acknowledge_drafts(_ack("foreign-series"), OWNER)
    assert caught.value.detail == SERIES_FORBIDDEN
    assert store.proceeded == []
    assert store.series_reads == ["s-theirs"]


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", ["own-series", "solo"])
async def test_the_voice_acknowledgement_goes_on_for_the_owner_of_both(store, project_id):
    with pytest.raises(Proceeded):
        await rc3_voice_bible.acknowledge_drafts(_ack(project_id), OWNER)


@pytest.mark.asyncio
async def test_the_voice_acknowledgement_still_refuses_a_stranger_first(store):
    with pytest.raises(HTTPException) as caught:
        await rc3_voice_bible.acknowledge_drafts(_ack("own-series"), STRANGER)
    assert caught.value.status_code == 403
    assert store.series_reads == [] and store.proceeded == []


def _use(project_id):
    return rc3_series_assets.Rc3SeriesSheetUseRequest(project_id=project_id, entity_id="C1", from_project_id="x",
                                                      doc_id="d")


@pytest.mark.asyncio
async def test_the_series_sheet_use_refuses_another_users_series(store):
    with pytest.raises(HTTPException) as caught:
        await rc3_series_assets.use_series_sheet(_use("foreign-series"), OWNER)
    assert caught.value.detail == SERIES_FORBIDDEN
    assert store.proceeded == []


@pytest.mark.asyncio
async def test_the_series_sheet_use_goes_on_for_the_owner_of_both(store):
    with pytest.raises(Proceeded):
        await rc3_series_assets.use_series_sheet(_use("own-series"), OWNER)


# ------------------------------------------------------------------------------------------------------------ SR-22

READS = [
    ("place", lambda p, u: rc3_places.get_rc3_place(p, "b1", u)),
    ("place-needs", lambda p, u: rc3_places.get_rc3_place_needs(p, "r", "d", u)),
    ("identity", lambda p, u: rc3_identity.get_rc3_identity(p, u)),
    ("series-assets", lambda p, u: rc3_series_assets.get_series_assets(p, u)),
]
READ_IDS = [r[0] for r in READS]


@pytest.mark.asyncio
@pytest.mark.parametrize("read", READS, ids=READ_IDS)
@pytest.mark.parametrize(
    "project_id, user",
    [("solo", STRANGER), ("solo", FORGED), ("solo", EMPTY), ("missing", OWNER), ("a/b", OWNER)],
    ids=["stranger", "forged-admin-role", "no-uid", "missing", "malformed"],
)
async def test_a_read_route_refuses_another_users_project(store, read, project_id, user):
    with pytest.raises(HTTPException) as caught:
        await read[1](project_id, user)
    assert caught.value.status_code == 403
    assert caught.value.detail == PROJECT_FORBIDDEN
    assert store.proceeded == []
    assert "a/b" not in store.project_reads


@pytest.mark.asyncio
@pytest.mark.parametrize("read", READS, ids=READ_IDS)
@pytest.mark.parametrize("project_id, user", [("solo", OWNER), ("theirs-solo", ADMIN)], ids=["owner", "admin"])
async def test_a_read_route_goes_on_for_the_owner_or_an_admin(store, read, project_id, user):
    with pytest.raises(Proceeded):
        await read[1](project_id, user)
    assert store.project_reads == [project_id]


@pytest.mark.asyncio
async def test_the_series_assets_read_refuses_another_users_series(store):
    """SR-26 too: it lists every episode of the series the project points at."""
    with pytest.raises(HTTPException) as caught:
        await rc3_series_assets.get_series_assets("foreign-series", OWNER)
    assert caught.value.detail == SERIES_FORBIDDEN
    assert store.proceeded == []


@pytest.mark.asyncio
@pytest.mark.parametrize("read", READS, ids=READ_IDS)
async def test_a_read_route_that_is_switched_off_answers_as_before(store, read, monkeypatch):
    for flag in ("rc3_place_sets_enabled", "rc3_identity_assets_enabled", "rc3_series_assets_enabled"):
        monkeypatch.setattr(get_settings(), flag, False)
    with pytest.raises(HTTPException) as caught:
        await read[1]("solo", STRANGER)
    assert caught.value.status_code == 404
    assert store.project_reads == []


# ------------------------------------------------------------------------------------------------------------ SR-24


def _regenerate(project_id, series_id):
    return SeriesVideoGuideRegenerateRequest(project_id=project_id, series_id=series_id)


GUIDE = [
    ("get", lambda p, s, u: series_video_guide.get_series_video_guide(s, u)),
    ("update", lambda p, s, u: series_video_guide.update_series_video_guide(
        SeriesVideoGuideUpdateRequest(series_id=s, genre="x"), u)),
    ("regenerate", lambda p, s, u: series_video_guide.regenerate_series_video_guide(_regenerate(p, s), u)),
]
GUIDE_IDS = [g[0] for g in GUIDE]


@pytest.mark.asyncio
@pytest.mark.parametrize("route", GUIDE, ids=GUIDE_IDS)
@pytest.mark.parametrize(
    "project_id, series_id, user",
    [
        ("solo", "s-theirs", OWNER),  # another user's series
        ("solo", "s-theirs", FORGED),
        ("solo", "s-ownerless", OWNER),
        ("solo", "s-gone", OWNER),
        ("solo", "a/b", OWNER),
    ],
    ids=["foreign-series", "forged-admin-role", "ownerless", "missing", "malformed"],
)
async def test_the_guide_refuses_a_series_that_is_not_the_callers(store, route, project_id, series_id, user):
    with pytest.raises(HTTPException) as caught:
        await route[1](project_id, series_id, user)
    assert caught.value.status_code == 403
    assert caught.value.detail["code"] == "forbidden"
    assert store.proceeded == []  # the guide is neither read nor written, and the provider is never called


@pytest.mark.asyncio
async def test_the_guide_regeneration_refuses_another_users_project(store):
    """The story read into the guide must be the caller's too."""
    with pytest.raises(HTTPException) as caught:
        await series_video_guide.regenerate_series_video_guide(_regenerate("theirs-solo", "s-own"), OWNER)
    assert caught.value.detail == PROJECT_FORBIDDEN
    assert store.proceeded == [] and store.series_reads == []


@pytest.mark.asyncio
@pytest.mark.parametrize("route", GUIDE, ids=GUIDE_IDS)
@pytest.mark.parametrize(
    "project_id, series_id, user", [("solo", "s-own", OWNER), ("theirs-solo", "s-theirs", ADMIN)],
    ids=["owner", "admin"],
)
async def test_the_guide_goes_on_for_the_series_owner_or_an_admin(store, route, project_id, series_id, user):
    with pytest.raises(Proceeded):
        await route[1](project_id, series_id, user)
    assert store.series_reads == [series_id]
    assert len(store.proceeded) == 1


# ------------------------------------------------------------------------------------------------------------ SR-23

ADMIN_CALLS = [
    ("GET", "/admin/dlq"),
    ("GET", "/admin/dlq?status=failed&limit=500"),  # refused before the query is even validated
    ("POST", "/admin/dlq/d1/retry"),
    ("POST", "/admin/dlq/d1/abandon"),
    ("GET", "/admin/dlq/stats"),
]


@pytest.fixture
def admin_app(store, monkeypatch):
    for name in ("get_job_queue_service", "process_dlq_job"):
        monkeypatch.setattr(admin, name, _Recorder(f"admin.{name}", store))
    application = FastAPI()
    application.include_router(admin.router)
    caller = {}
    application.dependency_overrides[deps.get_current_user] = lambda: deps.CurrentUser(**caller["user"])
    return SimpleNamespace(client=TestClient(application), caller=caller, state=store)


@pytest.mark.parametrize("method, path", ADMIN_CALLS, ids=[f"{m} {p}" for m, p in ADMIN_CALLS])
@pytest.mark.parametrize(
    "user", [{"uid": "u3", "role": "user"}, {"uid": "u9", "role": "admin"}, {"uid": ""}],
    ids=["user", "forged-admin-role", "no-uid"],
)
def test_an_admin_route_refuses_a_non_admin(admin_app, method, path, user):
    admin_app.caller["user"] = user
    reply = admin_app.client.request(method, path)
    assert reply.status_code == 403
    assert reply.json() == {"detail": "Admin only"}
    assert admin_app.state.proceeded == []  # the dead-letter queue is neither read nor changed
    assert admin_app.state.admin_reads == [user["uid"]]


@pytest.mark.parametrize("method, path", [c for c in ADMIN_CALLS if "limit=500" not in c[1]],
                         ids=[f"{m} {p}" for m, p in ADMIN_CALLS if "limit=500" not in p])
def test_an_admin_route_goes_on_for_an_admin(admin_app, method, path):
    admin_app.caller["user"] = {"uid": "a1"}
    with pytest.raises(Proceeded):
        admin_app.client.request(method, path)
    assert admin_app.state.proceeded[:1] == ["admin.get_job_queue_service"]


def test_every_admin_route_carries_the_admin_check():
    routes = [r for r in admin.router.routes if isinstance(r, APIRoute)]
    assert len(routes) == 4
    for route in routes:
        assert deps.require_admin in [d.call for d in route.dependant.dependencies], route.path


# ------------------------------------------------------------------------------------------------------- the helper


@pytest.mark.asyncio
async def test_the_combined_check_reads_the_project_once_and_checks_its_stored_series(store):
    await access.require_project_and_series_access("own-series", OWNER)
    assert store.project_reads == ["own-series"] and store.series_reads == ["s-own"]


@pytest.mark.asyncio
async def test_the_series_of_project_check_ignores_a_project_with_no_series(store):
    await access.require_series_of_project_access("solo", STRANGER)  # the caller's own project rule comes first
    assert store.series_reads == []
    with pytest.raises(HTTPException):
        await access.require_series_of_project_access("foreign-series", OWNER)


# --------------------------------------------------------------------------------------- P4g-R-SW-1 (review M-2)


@pytest.fixture
def state_review(store, monkeypatch):
    """The state-review answer route, with both of its switches on; whatever it does after its checks is recorded."""
    for name in ("get_rc3_run_service", "rc3_derived_inputs"):
        assert hasattr(rc3_approvals, name), name
        monkeypatch.setattr(rc3_approvals, name, _Recorder(f"rc3_approvals.{name}", store))
    settings = get_settings()
    monkeypatch.setattr(settings, "rc3_constrained_staging_v4_enabled", True)
    monkeypatch.setattr(settings, "rc3_state_v2_readers_enabled", True)
    return store


def _answer(project_id, answer="accept_staged"):
    return rc3_approvals.answer_rc3_state_review(
        rc3_approvals.Rc3StateReviewAnswerRequest(
            project_id=project_id, run_id="r", direction_id="d", direction_digest="dd", scene_id="S1", item_id="i1",
            answer=answer, reason="the staged state is right"),
        OWNER if project_id != "admins-own-foreign-series" else ADMIN)


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", ["foreign-series", "ownerless-series", "missing-series", "bad-series"])
async def test_the_state_review_answer_refuses_a_series_that_is_not_the_owners(state_review, project_id):
    """The project's owner, whose project points at a series that is not theirs, is refused before anything is read,
    written or derived: the series' ledger, abilities and profiles stay unread and its guard unwritten."""
    with pytest.raises(HTTPException) as caught:
        await _answer(project_id)
    assert caught.value.status_code == 403
    assert caught.value.detail == SERIES_FORBIDDEN
    assert state_review.proceeded == []


@pytest.mark.asyncio
@pytest.mark.parametrize("user", [STRANGER, FORGED, ADMIN], ids=["stranger", "forged-admin-role", "admin-not-owner"])
async def test_the_state_review_answer_still_refuses_anyone_but_the_projects_owner(state_review, user):
    """Its own rule is unchanged (D-9: the owner answers; no admin exception), and it is answered first."""
    request = rc3_approvals.Rc3StateReviewAnswerRequest(
        project_id="own-series", run_id="r", direction_id="d", direction_digest="dd", scene_id="S1", item_id="i1",
        answer="keep_inherited")
    with pytest.raises(HTTPException) as caught:
        await rc3_approvals.answer_rc3_state_review(request, user)
    assert caught.value.status_code == 403
    assert caught.value.detail["code"] == "forbidden" and caught.value.detail != SERIES_FORBIDDEN
    assert state_review.proceeded == [] and state_review.series_reads == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "project_id, series_reads",
    [("own-series", ["s-own"]), ("solo", []), ("admins-own-foreign-series", ["s-theirs"])],
    ids=["owner-own-series", "owner-no-series", "admin-owner-foreign-series"],
)
async def test_the_state_review_answer_goes_on_for_the_owner_of_the_project_and_its_series(
        state_review, project_id, series_reads):
    with pytest.raises(Proceeded):
        await _answer(project_id)
    assert state_review.series_reads == series_reads
    assert state_review.proceeded == ["rc3_approvals.get_rc3_run_service"]


@pytest.mark.asyncio
async def test_the_state_review_answer_switched_off_answers_as_before(state_review, monkeypatch):
    monkeypatch.setattr(get_settings(), "rc3_constrained_staging_v4_enabled", False)
    with pytest.raises(HTTPException) as caught:
        await _answer("foreign-series")
    assert caught.value.status_code == 404
    assert state_review.project_reads == [] and state_review.proceeded == []
