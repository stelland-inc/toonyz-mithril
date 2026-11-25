"""RC4 SA-P4 N2-1a-3c-2 (D-3c-6, U-4, U-6, T-1 to T-6): the episode-order route on the guarded order writer, behind the
series' owner.

``POST /rc3-world/episodes/order`` checks, in this order: the timeline gate; the project ID's shape (404); the order
view (409 ``no_series``); the series' owner, read by ``series_owner`` and compared exactly with the authenticated UID
(one 403 ``forbidden`` for every refusal on ownership, before anything about the listed episodes is said); a listed
episode twice (422); a listed episode outside the series (422). Then ``set_episode_order_guarded`` writes the order as
the principal, recorded against the project acted from, and the order is read again for the answer. The route runs
here against the real service over the in-memory Firestore, both called directly and over HTTP through the real
authentication dependency (only the token check patched, nothing real reached). Nothing here shows what real
Firestore does under contention, and no owner is ever backfilled here."""

from __future__ import annotations

import logging

import google.cloud.firestore_v1 as firestore_v1
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from firebase_admin.exceptions import InvalidArgumentError
from google.api_core.exceptions import ServiceUnavailable

from app.api import deps
from app.api.routes import rc3_world as route
from app.services import firestore as fs
from tests import rc4_ledger_firestore as fake

SERIES_OWNER = "u-series"
PROJECT_OWNER = "u-proj"
MEMBER = "u-member"
OTHER_SERIES_OWNER = "u-s2"
GUARD = "series/s1/rc3LedgerGuards/conditions"
FORBIDDEN = {"code": "forbidden", "message": "Only the series' owner can change its episode order"}

OWNER = deps.CurrentUser(uid=SERIES_OWNER, name="PD Kim", email="kim@example.com")
PROJECT_OWNER_USER = deps.CurrentUser(uid=PROJECT_OWNER, name="Proj", email="proj@example.com")
MEMBER_USER = deps.CurrentUser(uid=MEMBER, name="Member")
ADMIN = deps.CurrentUser(uid="u-admin", email="admin@example.com", role="admin")
OTHER_OWNER_USER = deps.CurrentUser(uid=OTHER_SERIES_OWNER, name="Other PD")
STRANGER = deps.CurrentUser(uid="u-stranger", name="Stranger")


@pytest.fixture(autouse=True)
def no_real_client(monkeypatch):
    def refused():
        raise AssertionError("a real Firestore client was asked for")

    monkeypatch.setattr(fs, "get_db", refused)


def docs(db):
    """Every stored document, copied as the fake copies them (the SDK's sentinels kept as they are)."""
    return fake._copy(db.docs)


def episodes(db, series="s1"):
    return {parts[-1]: data for parts, data in docs(db).items()
            if len(parts) == 4 and parts[:3] == ("series", series, "episodes")}


def written(order, uid=SERIES_OWNER, name="PD Kim"):
    return {"order": order, "status": "pd", "setBy": name, "setByUid": uid, "setAt": firestore_v1.SERVER_TIMESTAMP}


def guard_doc():
    return {"schema": 1, "scope": "series", "scopeId": "s1", "revision": 1, "updatedAt": "earlier",
            "updatedByUid": "u-before", "lastWrite": {"op": "entry_update", "projectId": "ep1", "entryId": "arm"}}


class Env:
    def __init__(self, service, db, trace):
        self.service, self.db, self.trace = service, db, trace


@pytest.fixture
def env(monkeypatch):
    db = fake.FakeLedgerFirestore()
    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = db
    monkeypatch.setattr(fs.firestore, "async_transactional", fake.async_transactional(db))
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    settings = fs.get_settings()
    monkeypatch.setattr(settings, "rc3_story_timeline_enabled", True)
    monkeypatch.setattr(settings, "rc3_entity_registry_mode", "off")
    db.put("series/s1", {"id": "s1", "name": "Series One", "ownerId": SERIES_OWNER})
    db.put("series/s2", {"id": "s2", "name": "Series Two", "ownerId": OTHER_SERIES_OWNER})
    db.put("projects/ep1", {"ownerId": PROJECT_OWNER, "seriesId": "s1", "name": "One"})
    db.put("projects/ep2", {"ownerId": PROJECT_OWNER, "seriesId": "s1", "predecessorId": "ep1", "name": "Two"})
    db.put("projects/ep3", {"ownerId": MEMBER, "seriesId": "s1", "name": "Three"})
    db.put("projects/away", {"ownerId": OTHER_SERIES_OWNER, "seriesId": "s2", "name": "Away"})
    db.put("projects/lone", {"ownerId": PROJECT_OWNER, "name": "Lone"})
    # The stored order before: ep2 first, then ep1, and a number for a project no longer in the series.
    db.put("series/s1/episodes/ep2", {"order": 1, "status": "pd", "setBy": "Old PD", "setAt": "earlier"})
    db.put("series/s1/episodes/ep1", {"order": 2, "status": "pd", "setBy": "Old PD", "setAt": "earlier"})
    db.put("series/s1/episodes/old", {"order": 3, "status": "pd", "setBy": "Old PD", "setAt": "earlier"})
    db.put(GUARD, guard_doc())
    # Which service method the route reached, in order, wrapped around the real one.
    trace: list[str] = []
    for name in ("episode_order", "series_owner", "set_episode_order_guarded"):
        real = getattr(service, name)

        async def spy(*args, _real=real, _name=name, **kwargs):
            trace.append(_name)
            return await _real(*args, **kwargs)

        monkeypatch.setattr(service, name, spy)
    return Env(service, db, trace)


def call(order, user=OWNER, project="ep1", **fields):
    return route.set_order(route.OrderRequest(project_id=project, order=order, **fields), user)


async def refused_by(awaitable):
    with pytest.raises(HTTPException) as refused:
        await awaitable
    return refused.value.status_code, refused.value.detail


def backfill_warnings(caplog):
    return [r for r in caplog.records if r.levelno == logging.WARNING and "owner backfill" in r.getMessage()]


# --- series_owner: the read-only reader ----------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("owner", [SERIES_OWNER, " u-series ", "PD Kim"])
async def test_a_stored_owner_string_is_returned_exactly_as_stored(env, owner):
    env.db.put("series/s1", {"ownerId": owner})
    assert await env.service.series_owner("s1") == owner  # never stripped or normalized


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", [
    {}, {"ownerId": None}, {"ownerId": ""}, {"ownerId": "   "}, {"ownerId": "\t\n"}, {"ownerId": 42},
    {"ownerId": True}, {"ownerId": ["u-series"]}, {"ownerId": {"uid": "u-series"}},
])
async def test_a_missing_or_malformed_owner_is_none(env, stored):
    env.db.put("series/s1", stored)
    assert await env.service.series_owner("s1") is None


@pytest.mark.asyncio
async def test_a_missing_series_document_is_none(env):
    assert await env.service.series_owner("nowhere") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("series_id", ["", "a/b", "s1/episodes/ep1", None, 5, ["s1"]])
async def test_a_malformed_series_id_is_none_and_nothing_is_read(env, series_id):
    reads = env.db.reads
    assert await env.service.series_owner(series_id) is None
    assert env.db.reads == reads


@pytest.mark.asyncio
async def test_a_failed_read_is_raised_unchanged_never_read_as_no_owner(env):
    failure = ServiceUnavailable("the series could not be read")
    env.db.fail_reads["series/s1"] = failure
    with pytest.raises(ServiceUnavailable) as raised:
        await env.service.series_owner("s1")
    assert raised.value is failure


@pytest.mark.asyncio
async def test_the_reader_writes_nothing(env):
    env.db.put("series/s3", {"name": "No owner"})
    before, writes = docs(env.db), env.db.writes
    for series_id in ("s1", "s2", "s3", "nowhere", "a/b"):
        await env.service.series_owner(series_id)
    assert docs(env.db) == before and env.db.writes == writes


# --- the series' owner, and only the owner ---------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_series_owner_sets_the_order_as_the_principal(env):
    out = await call(["ep1", "ep2", "ep3"], editor_name="Mallory")
    assert episodes(env.db) == {"ep1": written(1), "ep2": written(2), "ep3": written(3)}  # "old" removed
    guard = env.db.get(GUARD)
    assert (guard["revision"], guard["updatedByUid"]) == (2, SERIES_OWNER)
    assert guard["lastWrite"] == {"op": "episode_order", "projectId": "ep1", "entryId": None}
    assert env.trace == ["episode_order", "series_owner", "set_episode_order_guarded", "episode_order"]
    # The answer is the order as read again after the write, in the existing shape.
    assert out == {"seriesId": "s1", "problems": [], "episodes": [
        {"projectId": "ep1", "name": "One", "predecessorId": None, "order": 1, "source": "pd"},
        {"projectId": "ep2", "name": "Two", "predecessorId": "ep1", "order": 2, "source": "pd"},
        {"projectId": "ep3", "name": "Three", "predecessorId": None, "order": 3, "source": "pd"},
    ]}


async def assert_forbidden(env, awaitable):
    before = docs(env.db)
    status, detail = await refused_by(awaitable)
    assert (status, detail) == (403, FORBIDDEN)  # the same answer, whatever the reason; no detail beyond it
    assert docs(env.db) == before  # no episode written, the guard unchanged, no owner assigned
    assert env.db.get(GUARD)["revision"] == 1
    assert "set_episode_order_guarded" not in env.trace and env.db.attempts == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(("user", "fields"), [
    (PROJECT_OWNER_USER, {}),  # owns the project acted from and every listed one
    (MEMBER_USER, {}),  # owns a project of the series
    (ADMIN, {}),  # an admin is no owner
    (OTHER_OWNER_USER, {}),  # owns another series
    (STRANGER, {"editor_name": SERIES_OWNER}),  # names the owner's UID
    (STRANGER, {"editor_name": "PD Kim"}),  # names the owner
])
async def test_anyone_but_the_series_owner_is_refused(env, caplog, user, fields):
    caplog.set_level(logging.WARNING, logger=route.logger.name)
    await assert_forbidden(env, call(["ep1", "ep2"], user=user, **fields))
    assert env.trace == ["episode_order", "series_owner"]
    assert backfill_warnings(caplog) == []  # an ordinary non-owner is no missing owner


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", [
    {"name": "Series One"}, {"ownerId": None}, {"ownerId": ""}, {"ownerId": "   "}, {"ownerId": 42},
    {"ownerId": ["u-series"]}, {"ownerId": {"uid": "u-series"}}, None,
])
async def test_a_series_without_a_valid_owner_is_refused_and_flagged_for_backfill(env, caplog, stored):
    caplog.set_level(logging.WARNING, logger=route.logger.name)
    if stored is None:
        env.db.docs.pop(("series", "s1"))  # the series document itself is missing
    else:
        env.db.put("series/s1", stored)
    await assert_forbidden(env, call(["ep1", "ep2"]))
    assert env.db.get("series/s1") == stored  # never repaired, never assigned to whoever asked
    warnings = backfill_warnings(caplog)
    assert len(warnings) == 1 and "s1" in warnings[0].getMessage()


@pytest.mark.asyncio
async def test_an_owner_is_compared_exactly(env, caplog):
    caplog.set_level(logging.WARNING, logger=route.logger.name)
    env.db.put("series/s1", {"ownerId": " u-series "})
    await assert_forbidden(env, call(["ep1", "ep2"]))
    assert backfill_warnings(caplog) == []  # a stored owner, only not this one


@pytest.mark.asyncio
@pytest.mark.parametrize("order", [["away"], ["ep1", "nowhere"], ["ep1", "ep1"]])
async def test_a_non_owner_learns_nothing_about_the_series_from_the_order(env, order):
    # The owner check comes before the duplicate and membership checks (T-1): 403 where the owner would get 422.
    await assert_forbidden(env, call(order, user=OTHER_OWNER_USER))
    await assert_forbidden(env, call(order, user=PROJECT_OWNER_USER))


# --- the request checks, for the owner ------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_timeline_gate_comes_before_everything(env, monkeypatch):
    monkeypatch.setattr(fs.get_settings(), "rc3_story_timeline_enabled", False)
    reads = env.db.reads
    for project, user in (("a/b", STRANGER), ("ep1", STRANGER), ("ep1", OWNER)):
        status, detail = await refused_by(call(["ep1", "ep1"], user=user, project=project))
        assert (status, detail["code"]) == (403, "story_timeline_disabled")
    assert env.trace == [] and env.db.reads == reads


@pytest.mark.asyncio
@pytest.mark.parametrize("project", ["a/b", "series/s1", "/"])
async def test_a_malformed_project_id_is_not_found_before_anything_is_read(env, project):
    reads = env.db.reads
    status, detail = await refused_by(call(["ep1"], user=STRANGER, project=project))
    assert (status, detail) == (404, {"code": "not_found", "message": "No such project"})
    assert env.trace == [] and env.db.reads == reads


@pytest.mark.asyncio
@pytest.mark.parametrize("project", ["lone", "ghost"])
async def test_a_project_without_a_series_is_no_series_before_any_owner_is_read(env, project):
    status, detail = await refused_by(call(["ep1"], user=STRANGER, project=project))
    assert (status, detail) == (409, {"code": "no_series", "message": "The project is not in a series"})
    assert env.trace == ["episode_order"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("order", "detail"), [
    (["ep1", "ep2", "ep1"], {"code": "duplicate_episode", "message": "An episode is listed twice"}),
    (["ep1", "away", "nowhere"], {"code": "not_in_series", "message": "Not in this series: away, nowhere"}),
])
async def test_the_owner_gets_the_request_checks_with_no_transaction(env, order, detail):
    before = docs(env.db)
    assert await refused_by(call(order)) == (422, detail)
    assert env.trace == ["episode_order", "series_owner"] and env.db.attempts == 0 and docs(env.db) == before


@pytest.mark.asyncio
async def test_a_project_moved_to_another_series_after_the_check_is_a_series_change(env, monkeypatch):
    checked = env.service.series_owner

    async def then_moved(series_id):
        owner = await checked(series_id)
        env.db.put("projects/ep1", {"ownerId": PROJECT_OWNER, "seriesId": "s2", "name": "One"})
        return owner

    monkeypatch.setattr(env.service, "series_owner", then_moved)
    status, detail = await refused_by(call(["ep1", "ep2"]))
    assert (status, detail["code"]) == (409, "series_changed")
    assert set(episodes(env.db)) == {"ep1", "ep2", "old"} and episodes(env.db)["ep1"]["setBy"] == "Old PD"
    assert env.db.get(GUARD)["revision"] == 1 and env.db.get("series/s2/rc3LedgerGuards/conditions") is None


@pytest.mark.asyncio
async def test_an_episode_leaving_the_series_after_the_check_is_caught_in_the_transaction(env, monkeypatch):
    checked = env.service.series_owner

    async def then_left(series_id):
        owner = await checked(series_id)
        env.db.put("projects/ep3", {"ownerId": MEMBER, "seriesId": "s2", "name": "Three"})
        return owner

    monkeypatch.setattr(env.service, "series_owner", then_left)
    status, detail = await refused_by(call(["ep1", "ep2", "ep3"]))
    # The route's own check passed on the view it read; the transaction read the series again.
    assert (status, detail) == (422, {"code": "not_in_series", "message": "Not in this series: ep3",
                                      "projectIds": ["ep3"]})
    assert episodes(env.db)["ep1"]["setBy"] == "Old PD" and env.db.get(GUARD)["revision"] == 1


def test_the_owner_backfill_prerequisite_is_recorded_on_the_route():
    doc = " ".join(route.set_order.__doc__.split())
    assert ("Activation prerequisite: a series without a valid ``ownerId`` must be resolved through the approved owner "
            "backfill before the timeline gate is enabled for that series. This route never assigns an owner.") in doc


# --- over HTTP, through the real authentication dependency -----------------------------------------------------------------

TOKENS = {
    "owner": {"uid": SERIES_OWNER, "name": "PD Kim", "email": "kim@example.com"},
    "owner-no-name": {"uid": SERIES_OWNER, "email": "kim@example.com"},
    "owner-bare": {"uid": SERIES_OWNER},
    "other": {"uid": "u-other", "name": "Other"},
}
PATH = "/api/v1/rc3-world/episodes/order"
ORDER = {"project_id": "ep1", "order": ["ep1", "ep2", "ep3"]}


@pytest.fixture
def http(env, monkeypatch):
    def verify(token):
        if token not in TOKENS:
            raise InvalidArgumentError("the token is not valid")
        return dict(TOKENS[token])

    monkeypatch.setattr(deps, "init_firebase", lambda: None)
    monkeypatch.setattr(deps.auth, "verify_id_token", verify)
    monkeypatch.setattr(deps.settings, "internal_service_secret", "s3cret")
    app = FastAPI()
    app.include_router(route.router, prefix="/api/v1")
    return TestClient(app), env


def post(client, body, token=None, headers=None):
    sent = dict(headers or {})
    if token:
        sent["Authorization"] = f"Bearer {token}"
    return client.post(PATH, json=body, headers=sent)


@pytest.mark.parametrize(("token", "headers"), [
    (None, None), ("forged", None), (None, {"X-Internal-Secret": "wrong", "X-User-Id": SERIES_OWNER}),
    (None, {"X-User-Id": SERIES_OWNER, "X-User-Email": "kim@example.com"}),
])
def test_no_order_without_an_authenticated_principal(http, token, headers):
    client, env = http
    before = docs(env.db)
    response = post(client, ORDER, token, headers)
    assert response.status_code == 401, response.text
    assert docs(env.db) == before and env.trace == []


@pytest.mark.parametrize(("token", "name"), [("owner", "PD Kim"), ("owner-no-name", "kim@example.com"),
                                             ("owner-bare", SERIES_OWNER)])
def test_a_firebase_principal_is_the_actor_whatever_the_body_says(http, token, name):
    client, env = http
    body = {**ORDER, "editor_name": "Mallory", "uid": "u-evil", "name": "Mallory", "setBy": "Mallory",
            "setByUid": "u-evil", "actor": {"uid": "u-evil", "name": "Mallory"}}
    response = post(client, body, token)
    assert response.status_code == 200, response.text
    assert [e["projectId"] for e in response.json()["episodes"]] == ["ep1", "ep2", "ep3"]
    assert episodes(env.db) == {"ep1": written(1, name=name), "ep2": written(2, name=name),
                                "ep3": written(3, name=name)}
    assert env.db.get(GUARD)["updatedByUid"] == SERIES_OWNER


def test_a_proxied_principal_is_the_actor_by_its_email_not_the_editor_name(http):
    client, env = http
    headers = {"X-Internal-Secret": "s3cret", "X-User-Id": SERIES_OWNER, "X-User-Email": "kim@example.com"}
    response = post(client, {**ORDER, "editor_name": "PD Kim (display)"}, headers=headers)
    assert response.status_code == 200, response.text
    assert episodes(env.db)["ep1"] == written(1, name="kim@example.com")


@pytest.mark.parametrize(("token", "headers", "body"), [
    ("other", None, ORDER),
    ("other", None, {**ORDER, "uid": SERIES_OWNER, "editor_name": "PD Kim", "actor": {"uid": SERIES_OWNER}}),
    (None, {"X-Internal-Secret": "s3cret", "X-User-Id": "u-admin", "X-User-Role": "admin"}, ORDER),
    (None, {"X-Internal-Secret": "s3cret", "X-User-Id": PROJECT_OWNER}, ORDER),
])
def test_a_signed_in_non_owner_or_admin_is_403_over_http_and_nothing_is_written(http, token, headers, body):
    client, env = http
    before = docs(env.db)
    response = post(client, body, token, headers)
    assert response.status_code == 403, response.text
    assert response.json() == {"detail": FORBIDDEN}
    assert docs(env.db) == before and "set_episode_order_guarded" not in env.trace
