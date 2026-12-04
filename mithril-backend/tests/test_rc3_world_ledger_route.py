"""RC4 SA-P4 N2-1a-3c-1 (D-3c-1 to D-3c-5, D-3c-7, D-3c-9): the ledger route on the guarded ledger methods.

``POST /rc3-world/ledger`` adds a fact through ``create_ledger_fact`` (the client fields only), approves a heal through
``approve_ledger_heal`` (bound to the request's ``key``) and makes every other decision through ``decide_ledger_entry``.
The actor is the authenticated principal (its UID; its name, else email, else UID), never ``editor_name`` or the body;
only the project's owner writes, checked in the transaction before a missing entry is reported; a refusal keeps its
status, code, message and detail. The route runs here against the real service over the in-memory Firestore, both
called directly and over HTTP through the real authentication dependency (the token check patched, nothing real
reached). Nothing here shows what real Firestore does under contention."""

from __future__ import annotations

import json

import google.cloud.firestore_v1 as firestore_v1
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from firebase_admin.exceptions import InvalidArgumentError

from app.api import deps
from app.api.routes import rc3_world as route
from app.core import story_state as ss
from app.services import firestore as fs
from tests import rc4_ledger_firestore as fake

# Phase 0 P0-4f: these tests reach past the story-world and Voice Bible routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_world_access_allowed")

OWNER = "u-owner"
KIM = deps.CurrentUser(uid=OWNER, name="PD Kim", email="kim@example.com")
STRANGER = deps.CurrentUser(uid="u-other", name="Other", email="other@example.com")
ADMIN = deps.CurrentUser(uid="u-admin", email="admin@example.com", role="admin")
GUARD = "series/s1/rc3LedgerGuards/conditions"
ARM = "cond:left arm cut"


@pytest.fixture(autouse=True)
def no_real_client(monkeypatch):
    def refused():
        raise AssertionError("a real Firestore client was asked for")

    monkeypatch.setattr(fs, "get_db", refused)


def docs(db):
    """Every stored document, copied as the fake copies them (the SDK's sentinels kept as they are)."""
    return fake._copy(db.docs)


def entry(db, project, entry_id):
    return db.get(f"projects/{project}/rc3Ledger/{entry_id}")


def ledger(db, project, entry_id, value, *, key=None, status="approved", permanence=None, **extra):
    doc = {"attribute": "condition", "entityId": "C_A", "value": value, "status": status,
           "validFrom": {"sceneId": "S01", "shotId": None}, **extra}
    if key is not None:
        doc["key"] = key
    if permanence is not None:
        doc["permanence"] = permanence
    db.put(f"projects/{project}/rc3Ledger/{entry_id}", doc)


class Calls:
    """Which guarded method the route reached, wrapped around the real one."""

    def __init__(self, service, monkeypatch):
        self.names: list[str] = []
        for name in ("create_ledger_fact", "approve_ledger_heal", "decide_ledger_entry"):
            real = getattr(service, name)

            async def spy(*args, _real=real, _name=name, **kwargs):
                self.names.append(_name)
                return await _real(*args, **kwargs)

            monkeypatch.setattr(service, name, spy)


@pytest.fixture
def env(monkeypatch):
    db = fake.FakeLedgerFirestore()
    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = db
    monkeypatch.setattr(fs.firestore, "async_transactional", fake.async_transactional(db))
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    settings = fs.get_settings()
    monkeypatch.setattr(settings, "rc3_world_state_enabled", True)
    monkeypatch.setattr(settings, "rc3_story_timeline_enabled", False)
    monkeypatch.setattr(settings, "rc3_entity_registry_mode", "off")
    db.put("projects/ep1", {"ownerId": OWNER, "seriesId": "s1"})
    db.put("projects/ep2", {"ownerId": OWNER, "seriesId": "s1", "predecessorId": "ep1"})
    ledger(db, "ep1", "arm", "injured", key=ARM, detail="left arm cut", origin="staging")
    ledger(db, "ep1", "blind", "blind", key="vision", permanence="permanent", origin="pd")
    ledger(db, "ep1", "eye", "bruised eye", key="cond:bruised eye", status="proposed", origin="staging")
    ledger(db, "ep2", "heal", "healed", key=ss.UNRESOLVED_HEAL_KEY, status="proposed", permanence="lasting",
           cause={"verb": "heal"}, validFrom={"sceneId": "S07", "shotId": "SH3"})
    return service, db, Calls(service, monkeypatch)


def call(action, project="ep1", user=KIM, **fields):
    return route.ledger(route.LedgerRequest(project_id=project, action=action, **fields), user)


async def refused_by(awaitable):
    with pytest.raises(HTTPException) as refused:
        await awaitable
    return refused.value.status_code, refused.value.detail


# --- add: create_ledger_fact, the client fields only -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_added_fact_is_created_by_the_guarded_method_as_the_principal(env):
    service, db, calls = env
    out = await call("add", entity_id="C_A", name="Narin", attribute="condition", value="burned hand.", scene_id="S05",
                     detail="a burn", editor_name="Mallory")
    stored = entry(db, "ep1", out["entryId"])
    assert out == {"entryId": out["entryId"], "status": "approved"} and calls.names == ["create_ledger_fact"]
    assert stored["key"] == "cond:burned hand" and stored["value"] == "burned hand"  # D-3c-5: a canonical cond: key
    assert (stored["status"], stored["origin"], stored["decidedBy"], stored["decidedByUid"]) == (
        "approved", "pd", "PD Kim", OWNER)
    assert db.get(GUARD)["lastWrite"] == {"op": "fact_create", "projectId": "ep1", "entryId": out["entryId"]}


@pytest.mark.asyncio
async def test_an_added_plain_key_is_kept_and_server_fields_in_the_body_are_ignored(env):
    service, db, calls = env
    request = route.LedgerRequest.model_validate({
        "project_id": "ep1", "action": "add", "entity_id": "C_B", "attribute": "condition", "key": "vision",
        "value": "blind", "scene_id": "S05", "permanence": "permanent", "status": "proposed", "decidedBy": "Mallory",
        "decidedByUid": "u-evil", "origin": "staging", "uid": "u-evil", "actor": {"uid": "u-evil", "name": "Mallory"}})
    out = await route.ledger(request, KIM)
    stored = entry(db, "ep1", out["entryId"])
    assert (stored["key"], stored["permanence"], stored["status"], stored["origin"]) == (
        "vision", "permanent", "approved", "pd")
    assert (stored["decidedBy"], stored["decidedByUid"]) == ("PD Kim", OWNER)


@pytest.mark.asyncio
@pytest.mark.parametrize(("fields", "status", "code"), [
    ({"key": "injury", "value": "injured"}, 422, "legacy_key_refused"),
    ({"key": "heal:x", "value": "injured"}, 422, "reserved_key"),
    ({"key": "other:vision", "value": "blind"}, 422, "noncanonical_key"),
    ({"attribute": "mood", "value": "sad"}, 422, "unknown_attribute"),
    ({"entity_id": None, "value": "sad"}, 422, "missing_fields"),
    ({"value": " . "}, 422, "missing_fields"),
])
async def test_an_added_fact_is_refused_by_the_builder_with_its_own_code(env, fields, status, code):
    service, db, calls = env
    before = docs(db)
    request = {"entity_id": "C_A", "attribute": "condition", "scene_id": "S05", **fields}
    refused_status, detail = await refused_by(call("add", **request))
    assert (refused_status, detail["code"]) == (status, code)
    assert docs(db) == before


@pytest.mark.asyncio
async def test_the_same_fact_twice_is_exists(env):
    service, db, calls = env
    await call("add", entity_id="C_A", attribute="condition", value="burned hand", scene_id="S05")
    status, detail = await refused_by(call("add", entity_id="C_A", attribute="condition", value="burned hand",
                                           scene_id="S05"))
    assert (status, detail["code"], detail["message"]) == (409, "exists", "The same fact is already in the ledger")


@pytest.mark.asyncio
async def test_an_added_heal_needs_its_target_and_the_refusal_keeps_its_detail(env):
    service, db, calls = env
    before = docs(db)
    heal = {"project": "ep2", "entity_id": "C_A", "attribute": "condition", "value": "healed", "scene_id": "S08"}
    # No key: the builder's dry run refuses before any fact is read (D-3b2-6), so there are no candidates to give.
    status, detail = await refused_by(call("add", **heal))
    assert (status, detail) == (422, {"code": "heal_target_required", "message": "A heal must name the condition it ends"})
    # A key no active condition has: decided in the transaction, with every candidate (an owner's heal: all eligible).
    status, detail = await refused_by(call("add", key="cond:nothing", **heal))
    assert (status, detail["code"]) == (422, "heal_target_unknown")
    assert {c["key"] for c in detail["candidates"]} == {ARM, "vision"} and detail["suggested"] is None
    json.dumps(detail)  # JSON-safe as it is
    assert docs(db) == before
    out = await call("add", project="ep2", entity_id="C_A", attribute="condition", value="healed", scene_id="S08",
                     key=ARM)
    stored = entry(db, "ep2", out["entryId"])
    assert stored["healTarget"]["entryId"] == "arm" and db.get(GUARD)["lastWrite"]["op"] == "heal_create"


# --- decisions: decide_ledger_entry ----------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_ordinary_approval_is_a_guarded_decision(env):
    service, db, calls = env
    assert await call("approve", entry_id="eye") == {"entryId": "eye", "status": "approved"}
    stored = entry(db, "ep1", "eye")
    assert (stored["status"], stored["decidedBy"], stored["decidedByUid"]) == ("approved", "PD Kim", OWNER)
    assert stored["decidedAt"] is firestore_v1.SERVER_TIMESTAMP
    assert calls.names == ["decide_ledger_entry"]
    assert db.get(GUARD)["lastWrite"] == {"op": "entry_update", "projectId": "ep1", "entryId": "eye"}


@pytest.mark.asyncio
async def test_retire_edit_and_end_keep_their_responses(env):
    service, db, calls = env
    assert await call("retire", entry_id="eye") == {"entryId": "eye", "status": "retired"}
    assert await call("edit", entry_id="arm", value="badly cut.", detail=" deep ") == {
        "entryId": "arm", "value": "badly cut", "detail": "deep", "origin": "staging+pd"}
    assert await call("edit", entry_id="blind", detail="both eyes") == {
        "entryId": "blind", "detail": "both eyes", "origin": "pd"}
    assert await call("end", entry_id="arm", until_scene_id="S09", until_project_id="ep3") == {
        "entryId": "arm", "validUntil": {"projectId": "ep3", "sceneId": "S09"}}
    assert await call("end", entry_id="eye", until_scene_id="S02") == {
        "entryId": "eye", "validUntil": {"projectId": "ep1", "sceneId": "S02"}}
    assert entry(db, "ep1", "arm")["validUntil"] == {"projectId": "ep3", "sceneId": "S09"}
    assert set(calls.names) == {"decide_ledger_entry"}


@pytest.mark.asyncio
async def test_the_edit_origin_is_the_stored_entry_s_as_the_transaction_reads_it(env):
    service, db, calls = env
    # Between this attempt's read and its commit, the entry becomes the PD's own: the retry decides on that.
    db.once(lambda attempt: db.put("projects/ep1/rc3Ledger/arm", {**entry(db, "ep1", "arm"), "origin": "pd"}))
    out = await call("edit", entry_id="arm", detail="deep")
    assert out["origin"] == "pd" and entry(db, "ep1", "arm")["origin"] == "pd"


@pytest.mark.asyncio
@pytest.mark.parametrize(("action", "entry_id", "fields", "code"), [
    ("retire", "blind", {}, "permanent_requires_heal"),
    ("end", "blind", {"until_scene_id": "S04"}, "permanent_requires_heal"),
    ("edit", "blind", {"permanence": "lasting"}, "permanent_requires_heal"),
    ("edit", "arm", {"value": "healed"}, "heal_requires_add"),
    ("edit", "arm", {"value": "none"}, "heal_requires_add"),
])
async def test_the_d6_and_d_i_rules_refuse_with_their_messages(env, action, entry_id, fields, code):
    service, db, calls = env
    before = docs(db)
    status, detail = await refused_by(call(action, entry_id=entry_id, **fields))
    assert (status, detail["code"]) == (422, code) and detail["message"]
    assert docs(db) == before


@pytest.mark.asyncio
@pytest.mark.parametrize(("action", "fields", "code"), [
    ("edit", {}, "missing_fields"), ("edit", {"value": " "}, "missing_fields"), ("end", {}, "missing_fields"),
    ("fly", {}, "unknown_action"), ("edit", {"permanence": "forever"}, "unknown_permanence"),
])
async def test_request_checks_come_first_and_write_nothing(env, action, fields, code):
    service, db, calls = env
    status, detail = await refused_by(call(action, entry_id="arm", **fields))
    assert (status, detail["code"]) == (422, code)
    assert db.attempts == 0 and calls.names == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("project", "entry_id", "action"), [
    ("a/b", "arm", "approve"), ("ep1", "x/y", "retire"), ("ep1", None, "approve"), ("ep1", "", "end"),
    ("a/b", None, "add"),
])
async def test_a_malformed_id_is_not_found_before_any_transaction(env, project, entry_id, action):
    service, db, calls = env
    status, detail = await refused_by(call(action, project=project, entry_id=entry_id, until_scene_id="S1",
                                           entity_id="C_A", attribute="condition", value="x", scene_id="S1"))
    assert (status, detail["code"]) == (404, "not_found") and db.attempts == 0 and calls.names == []


# --- approve: the heal dispatch -----------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_heal_is_approved_by_its_own_method_with_the_requested_key(env):
    service, db, calls = env
    out = await call("approve", project="ep2", entry_id="heal", key=ARM)
    assert (out["entryId"], out["status"], out["key"], out["changed"]) == ("heal", "approved", ARM, True)
    assert out["healTarget"]["entryId"] == "arm" and calls.names == ["approve_ledger_heal"]
    stored = entry(db, "ep2", "heal")
    assert (stored["key"], stored["status"], stored["decidedByUid"]) == (ARM, "approved", OWNER)
    assert db.get(GUARD)["lastWrite"] == {"op": "heal_approve", "projectId": "ep2", "entryId": "heal"}


@pytest.mark.asyncio
async def test_a_heal_without_a_key_gets_the_candidates_and_no_choice_is_made(env):
    service, db, calls = env
    before = docs(db)
    status, detail = await refused_by(call("approve", project="ep2", entry_id="heal"))
    assert (status, detail["code"]) == (422, "heal_target_required")
    by_key = {c["key"]: c for c in detail["candidates"]}
    assert detail["suggested"] == ARM and by_key["vision"]["eligible"] is False  # suggested, never selected
    assert docs(db) == before and calls.names == ["approve_ledger_heal"]


@pytest.mark.asyncio
async def test_a_staging_heal_of_a_permanent_condition_is_refused_with_its_target(env):
    service, db, calls = env
    status, detail = await refused_by(call("approve", project="ep2", entry_id="heal", key="vision"))
    assert (status, detail["code"], detail["target"]["key"]) == (422, "heal_target_permanent", "vision")


@pytest.mark.asyncio
async def test_approving_a_heal_again_is_200_unchanged_or_409_and_never_a_plain_decision(env):
    service, db, calls = env
    await call("approve", project="ep2", entry_id="heal", key=ARM)
    commits = db.commits
    again = await call("approve", project="ep2", entry_id="heal", key=ARM)
    assert again["changed"] is False and db.commits == commits  # D-3c-4: 200, no write
    for key in ("vision", None):
        status, detail = await refused_by(call("approve", project="ep2", entry_id="heal", key=key))
        assert (status, detail["code"]) == (409, "heal_already_decided")
    assert set(calls.names) == {"approve_ledger_heal"}  # a heal never reaches decide_ledger_entry


@pytest.mark.asyncio
async def test_a_heal_that_stopped_being_one_after_the_dispatch_read_is_refused(env, monkeypatch):
    service, db, calls = env
    real = service.get_ledger_entry

    async def stale(project_id, entry_id):
        found = await real(project_id, entry_id)
        db.put("projects/ep2/rc3Ledger/heal", {**entry(db, "ep2", "heal"), "value": "injured"})
        return found

    monkeypatch.setattr(service, "get_ledger_entry", stale)
    status, detail = await refused_by(call("approve", project="ep2", entry_id="heal", key=ARM))
    assert (status, detail["code"]) == (409, "heal_context_changed") and calls.names == ["approve_ledger_heal"]
    assert entry(db, "ep2", "heal")["status"] == "proposed"


@pytest.mark.asyncio
async def test_a_condition_that_became_a_heal_after_the_dispatch_read_is_not_approved(env, monkeypatch):
    service, db, calls = env
    real = service.get_ledger_entry

    async def stale(project_id, entry_id):
        found = await real(project_id, entry_id)
        db.put("projects/ep1/rc3Ledger/eye", {**entry(db, "ep1", "eye"), "value": "healed"})
        return found

    monkeypatch.setattr(service, "get_ledger_entry", stale)
    status, detail = await refused_by(call("approve", entry_id="eye"))
    assert (status, detail["code"]) == (422, "heal_target_required") and calls.names == ["decide_ledger_entry"]
    assert entry(db, "ep1", "eye")["status"] == "proposed"


@pytest.mark.asyncio
async def test_a_client_key_never_makes_an_ordinary_entry_a_heal(env):
    service, db, calls = env
    assert await call("approve", entry_id="eye", key=ARM) == {"entryId": "eye", "status": "approved"}
    assert calls.names == ["decide_ledger_entry"] and entry(db, "ep1", "eye")["key"] == "cond:bruised eye"


# --- the owner, before anything is said about the entry -----------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("action", "project", "fields"), [
    ("approve", "ep1", {"entry_id": "eye"}), ("approve", "ep2", {"entry_id": "heal", "key": ARM}),
    ("retire", "ep1", {"entry_id": "eye"}), ("edit", "ep1", {"entry_id": "arm", "detail": "x"}),
    ("end", "ep1", {"entry_id": "arm", "until_scene_id": "S09"}),
    ("add", "ep1", {"entity_id": "C_A", "attribute": "condition", "value": "burned", "scene_id": "S05"}),
    ("approve", "ep1", {"entry_id": "missing"}), ("retire", "ep1", {"entry_id": "missing"}),
])
@pytest.mark.parametrize("user", [STRANGER, ADMIN])
async def test_only_the_owner_writes_and_a_missing_entry_is_hidden_from_others(env, action, project, fields, user):
    service, db, calls = env
    before = docs(db)
    status, detail = await refused_by(call(action, project=project, user=user, **fields))
    assert (status, detail["code"]) == (403, "forbidden")  # never 404: the entry's existence is not told
    assert docs(db) == before


@pytest.mark.asyncio
async def test_the_owner_learns_a_missing_entry(env):
    service, db, calls = env
    for action in ("approve", "retire"):
        status, detail = await refused_by(call(action, entry_id="missing"))
        assert (status, detail["code"]) == (404, "not_found")
    assert calls.names == ["decide_ledger_entry", "decide_ledger_entry"]  # a missing entry is no heal


@pytest.mark.asyncio
async def test_a_malformed_guard_is_503_with_its_reason(env):
    service, db, calls = env
    db.put(GUARD, {"schema": 2, "scope": "series", "scopeId": "s1", "revision": 1, "updatedAt": "t",
                   "updatedByUid": "u", "lastWrite": {"op": "entry_update", "projectId": "ep1", "entryId": "arm"}})
    status, detail = await refused_by(call("retire", entry_id="eye"))
    assert (status, detail["code"], detail["reason"]) == (503, "ledger_guard_invalid", "schema")


@pytest.mark.asyncio
async def test_the_world_gate_still_comes_first(env, monkeypatch):
    service, db, calls = env
    monkeypatch.setattr(fs.get_settings(), "rc3_world_state_enabled", False)
    assert (await refused_by(call("fly", project="a/b")))[1]["code"] == "world_state_disabled"
    assert db.attempts == 0


# --- over HTTP, through the real authentication dependency -----------------------------------------------------------------

TOKENS = {
    "kim": {"uid": OWNER, "name": "PD Kim", "email": "kim@example.com"},
    "kim-no-name": {"uid": OWNER, "email": "kim@example.com"},
    "kim-bare": {"uid": OWNER},
    "other": {"uid": "u-other", "name": "Other"},
}


@pytest.fixture
def http(env, monkeypatch):
    service, db, calls = env

    def verify(token):
        if token not in TOKENS:
            raise InvalidArgumentError("the token is not valid")
        return dict(TOKENS[token])

    monkeypatch.setattr(deps, "init_firebase", lambda: None)
    monkeypatch.setattr(deps.auth, "verify_id_token", verify)
    monkeypatch.setattr(deps.settings, "internal_service_secret", "s3cret")
    app = FastAPI()
    app.include_router(route.router, prefix="/api/v1")
    return TestClient(app), db, calls


def post(client, body, token=None, headers=None):
    sent = dict(headers or {})
    if token:
        sent["Authorization"] = f"Bearer {token}"
    return client.post("/api/v1/rc3-world/ledger", json=body, headers=sent)


APPROVE_EYE = {"project_id": "ep1", "action": "approve", "entry_id": "eye"}
BODIES = [
    APPROVE_EYE, {"project_id": "ep1", "action": "retire", "entry_id": "eye"},
    {"project_id": "ep1", "action": "edit", "entry_id": "arm", "detail": "x"},
    {"project_id": "ep1", "action": "end", "entry_id": "arm", "until_scene_id": "S09"},
    {"project_id": "ep1", "action": "add", "entity_id": "C_A", "attribute": "condition", "value": "burned",
     "scene_id": "S05"},
]


@pytest.mark.parametrize("body", BODIES)
@pytest.mark.parametrize(("token", "headers"), [
    (None, None), ("forged", None), (None, {"X-Internal-Secret": "wrong", "X-User-Id": OWNER}),
    (None, {"X-User-Id": OWNER, "X-User-Email": "kim@example.com"}),
])
def test_no_write_without_an_authenticated_principal(http, body, token, headers):
    client, db, calls = http
    before = docs(db)
    response = post(client, body, token, headers)
    assert response.status_code == 401, response.text
    assert docs(db) == before and calls.names == []


@pytest.mark.parametrize(("token", "name"), [("kim", "PD Kim"), ("kim-no-name", "kim@example.com"),
                                             ("kim-bare", OWNER)])
def test_a_firebase_principal_is_the_actor_whatever_the_body_says(http, token, name):
    client, db, calls = http
    body = {**APPROVE_EYE, "editor_name": "Mallory", "uid": "u-evil", "decidedByUid": "u-evil",
            "actor": {"uid": "u-evil", "name": "Mallory"}}
    response = post(client, body, token)
    assert response.status_code == 200, response.text
    assert response.json() == {"entryId": "eye", "status": "approved"}
    stored = entry(db, "ep1", "eye")
    assert (stored["decidedBy"], stored["decidedByUid"]) == (name, OWNER)
    assert db.get(GUARD)["updatedByUid"] == OWNER


def test_a_proxied_principal_is_the_actor_by_its_email_not_the_editor_name(http):
    client, db, calls = http
    headers = {"X-Internal-Secret": "s3cret", "X-User-Id": OWNER, "X-User-Email": "kim@example.com"}
    response = post(client, {**APPROVE_EYE, "editor_name": "PD Kim (display)"}, headers=headers)
    assert response.status_code == 200, response.text
    stored = entry(db, "ep1", "eye")
    assert (stored["decidedBy"], stored["decidedByUid"]) == ("kim@example.com", OWNER)


@pytest.mark.parametrize(("token", "headers"), [
    ("other", None), (None, {"X-Internal-Secret": "s3cret", "X-User-Id": "u-admin", "X-User-Role": "admin"}),
])
@pytest.mark.parametrize("body", BODIES)
def test_a_signed_in_non_owner_or_admin_is_403_and_writes_nothing(http, token, headers, body):
    client, db, calls = http
    before = docs(db)
    response = post(client, body, token, headers)
    assert response.status_code == 403, response.text
    assert response.json()["detail"]["code"] == "forbidden" and docs(db) == before


def test_a_refusal_reaches_the_client_with_its_whole_detail(http):
    client, db, calls = http
    response = post(client, {"project_id": "ep2", "action": "approve", "entry_id": "heal"}, "kim")
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "heal_target_required" and detail["message"]
    assert detail["suggested"] == ARM and {c["key"] for c in detail["candidates"]} == {ARM, "vision"}


def test_a_repeated_heal_approval_is_200_unchanged_over_http(http):
    client, db, calls = http
    body = {"project_id": "ep2", "action": "approve", "entry_id": "heal", "key": ARM}
    assert post(client, body, "kim").json()["changed"] is True
    response = post(client, body, "kim")
    assert response.status_code == 200 and response.json()["changed"] is False
