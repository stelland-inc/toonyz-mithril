"""Step 3 M4 (S3-302, B-03): the room page's routes (``app.api.routes.rc4_room_records``).

Mounted as production mounts them (``include_rc3_routers``), on the in-process Firestore of the Bible tests with the
recorded test room. C2: the person is the session's, never the body's; access to the project is checked before any
store call; Store A's allowlist is read by the store itself; approvals carry ``configured_reference``. Offline, $0.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import config
from app.api import deps, rc3_access
from app.api.deps import CurrentUser
from app.api.rc3_gate import include_rc3_routers
from app.api.routes import rc4_room_records as route
from app.core import rc3_step3_approvers as guard
from app.services import rc3_bible_room_store as store_module
from tests.rc3_bible_fake_firestore import FakeFirestore
from tests.test_rc3_bible_room_store import existing_docs

OWNER, STRANGER, ADMIN = "uid_owner", "uid_stranger", "uid_admin"
P = "p1"
REF = "k1:" + "c" * 64
BASE = "/api/v1/rc4-room-records"


class Api:
    def __init__(self, monkeypatch, *, enabled=True, projects=P, approvers=OWNER, rc3=True, docs=None,
                 approval=False):
        self.db = FakeFirestore(existing_docs() if docs is None else docs)
        self.db.write(f"projects/{P}", {"ownerId": OWNER})
        self.settings = config.Settings(_env_file=None, rc4_room_records_enabled=enabled,
                                        rc4_room_records_projects=projects, rc3_step3_approver_uids=approvers)
        monkeypatch.setattr(route, "get_settings", lambda: self.settings)
        monkeypatch.setattr(config, "get_settings", lambda: self.settings)  # Store A's guard reads it here
        monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(rc3_enabled=rc3))
        monkeypatch.setattr(route, "_store", store_module.RoomRecordStore(self.db, enabled=enabled))
        db = self.db

        class Projects:
            async def get_project(self, project_id):
                return db.docs.get(f"projects/{project_id}")

        class Credits:
            async def is_admin(self, uid):
                return uid == ADMIN

        monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: Projects())
        import app.services.credits as credits

        monkeypatch.setattr(credits, "get_credits_service", lambda: Credits())
        self.ref = None
        if approval:  # the path SP-1 turns on (CD-29): ready and tested, off in the code
            monkeypatch.setattr(route, "APPROVAL_AVAILABLE", True)
        monkeypatch.setattr(route, "session_reference", lambda user: self.ref)
        self.user = CurrentUser(uid=OWNER)
        app = FastAPI()
        include_rc3_routers(app)
        app.dependency_overrides[deps.get_current_user] = lambda: self.user
        self.client = TestClient(app)
        self.n = 0

    def as_user(self, uid):
        self.user = CurrentUser(uid=uid)
        return self

    def rid(self):
        self.n += 1
        return f"req_{self.n:05d}"

    def get(self, path="", **params):
        return self.client.get(BASE + path, params={"project_id": P, **params})

    def post(self, path, **body):
        return self.client.post(BASE + path, json={"projectId": P, "requestId": self.rid(), **body})

    def imported(self):
        out = self.post("/import", envId="env_x", roomId="room_x")
        assert out.status_code == 200, out.json()
        return out.json()["roomKey"]

    def page(self, key):
        out = self.get("/record", room_key=key)
        assert out.status_code == 200, out.json()
        return out.json()


def code(resp):
    return resp.json()["detail"]["code"]


def test_every_route_is_off_with_the_switch_and_reads_nothing(monkeypatch):
    api = Api(monkeypatch, enabled=False)
    reads = api.db.reads
    for resp in (api.get(), api.get("/record", room_key="room_x"), api.post("/import", envId="env_x", roomId="room_x"),
                 api.post("/accept-wall", roomKey="room_x", decisions=1, wall="N"),
                 api.post("/answer-count", roomKey="room_x", decisions=1, questionId="q_x", keep=[]),
                 api.post("/approve", roomKey="room_x", decisions=1, version=1, reason="x"),
                 api.post("/discard", roomKey="room_x", decisions=1, version=1, reason="x")):
        assert (resp.status_code, code(resp)) == (404, "room_records_off")
    assert api.db.reads == reads and api.db.commits == 0
    assert config.Settings.model_fields["rc4_room_records_projects"].default == ""


def test_only_an_opted_in_project_and_never_the_frozen_one(monkeypatch):
    frozen = next(iter(store_module.FROZEN))
    api = Api(monkeypatch, projects=f" p2 , {frozen} ")
    assert (api.get().status_code, code(api.get())) == (403, "not_opted_in")
    assert route.opted_in("p2") and not route.opted_in(frozen) and not route.opted_in("p1/x")
    assert not route.opted_in(None)
    resp = api.client.get(BASE, params={"project_id": frozen})
    assert (resp.status_code, code(resp)) == (403, "not_opted_in")


def test_reading_needs_the_projects_owner_or_an_admin_and_writing_its_owner(monkeypatch):
    api = Api(monkeypatch)
    key = api.imported()
    reads = api.db.reads
    resp = api.as_user(STRANGER).get("/record", room_key=key)
    assert (resp.status_code, code(resp)) == (403, "forbidden")
    resp = api.post("/accept-wall", roomKey=key, decisions=1, wall="N")
    assert (resp.status_code, code(resp)) == (403, "forbidden")
    assert api.db.reads == reads  # refused before the store read anything
    assert api.as_user(ADMIN).get("/record", room_key=key).status_code == 200
    resp = api.post("/accept-wall", roomKey=key, decisions=1, wall="N")
    assert (resp.status_code, code(resp)) == (403, "forbidden")  # an admin is no owner here


def test_the_projects_owner_not_on_the_allowlist_writes_nothing(monkeypatch):
    api = Api(monkeypatch, approvers="uid_someone_else")
    reads = api.db.reads
    resp = api.post("/import", envId="env_x", roomId="room_x")
    assert (resp.status_code, code(resp)) == (403, "NOT_APPROVER")
    assert api.db.reads == reads and api.db.commits == 0
    api.settings = config.Settings(_env_file=None, rc4_room_records_enabled=True, rc4_room_records_projects=P,
                                   rc3_step3_approver_uids=OWNER)
    key = api.imported()
    api.settings = config.Settings(_env_file=None, rc4_room_records_enabled=True, rc4_room_records_projects=P,
                                   rc3_step3_approver_uids="")
    resp = api.post("/accept-wall", roomKey=key, decisions=1, wall="N")
    assert (resp.status_code, code(resp)) == (403, "NOT_APPROVER")


def test_the_test_room_is_imported_as_suggestions_with_both_units_as_one_question(monkeypatch):
    api = Api(monkeypatch)
    before = {p: d for p, d in api.db.snapshot().items()}
    out = api.post("/import", envId="env_x", roomId="room_x").json()
    assert [q["objects"] for q in out["questions"]] == [["obj_air_conditioner", "obj_air_conditioner_2"]]
    after = api.db.snapshot()
    assert {p: d for p, d in after.items() if p in before} == before  # no existing document changed
    assert all(p.startswith(f"projects/{P}/roomRecords/{out['roomKey']}") for p in after.keys() - before.keys())
    listed = api.get().json()
    assert listed["records"] == [{"roomKey": out["roomKey"], "state": "ready", "name": listed["records"][0]["name"],
                                  "approved": None, "pending": 1}]
    assert listed["rooms"] == [{"envId": "env_x", "roomId": "room_x", "name": before[
        f"projects/{P}/environments/env_x/rooms/room_x"].get("name"), "currentVersion": 3}]
    page = api.page(out["roomKey"])
    assert page["questions"][0]["questionId"] == "q_count_air_conditioner" and page["approvable"] is False
    history = api.db.docs[f"projects/{P}/roomRecords/{out['roomKey']}/decisions/1"]
    assert history["by"] == "script:rc4_room_import"


def test_the_owner_approves_the_test_room_wall_by_wall(monkeypatch):
    api = Api(monkeypatch, approval=True)
    key = api.imported()
    page = api.page(key)
    answer = api.post("/answer-count", roomKey=key, decisions=page["decisions"], questionId="q_count_air_conditioner",
                      keep=["obj_air_conditioner"], by="owner:uid_stranger")  # a body's "by" is never read
    assert answer.status_code == 200, answer.json()
    decision = api.db.docs[f"projects/{P}/roomRecords/{key}/decisions/2"]
    assert decision["by"] == f"owner:{OWNER}"
    for wall in ("N", "E", "S", "W"):
        page = api.page(key)
        if page["walls"]["NESW".index(wall)]["accept"]:
            resp = api.post("/accept-wall", roomKey=key, decisions=page["decisions"], wall=wall)
            assert resp.status_code == 200, resp.json()
    page = api.page(key)
    assert page["approvable"] is True and page["blocking"] == [] and page["counts"]["air_conditioner"] == 1
    resp = api.post("/approve", roomKey=key, decisions=page["decisions"], version=1, reason="checked wall by wall")
    assert (resp.status_code, code(resp)) == (422, "SESSION_REF")  # no session reference: nothing is approved
    api.ref = REF
    resp = api.post("/approve", roomKey=key, decisions=page["decisions"], version=1, reason="checked wall by wall")
    assert resp.status_code == 200, resp.json()
    page = api.page(key)
    assert (page["approved"], page["pending"], page["approvable"]) == (1, None, False)
    version = api.db.docs[f"projects/{P}/roomRecords/{key}/versions/1"]
    assert version["approval"] == {"by": f"owner:{OWNER}", "at": version["approval"]["at"], "identity": "unverified",
                                   "session": REF}


def test_two_units_against_a_count_of_one_cannot_be_approved(monkeypatch):
    api = Api(monkeypatch, approval=True)
    key = "room_test_room"
    # the record of the store tests: a stated count of one and two units listed
    import asyncio

    from tests.test_rc3_bible_room_store import OPS

    asyncio.run(route._store.submit(f"projects/{P}", key, "create", by=f"owner:{OWNER}", at="2026-11-30T10:00:00+07:00",
                                    request_id="req_create_x", args={"ops": OPS, "reason": "x"}))
    page = api.page(key)
    assert {"code": "COUNT", "constraintId": "cnt_air_conditioner", "kindKey": "air_conditioner", "equals": 1,
            "listed": 2} in page["blocking"] and page["approvable"] is False
    assert page["constraints"][0]["listed"] == 2 and page["constraints"][0]["equals"] == 1
    api.ref = REF
    resp = api.post("/approve", roomKey=key, decisions=page["decisions"], version=1, reason="both")
    assert (resp.status_code, code(resp)) == (422, "NOT_APPROVABLE")
    assert api.page(key)["approved"] is None


def test_a_page_that_read_an_older_record_is_refused_and_nothing_is_written(monkeypatch):
    api = Api(monkeypatch, approval=True)
    key = api.imported()
    commits = api.db.commits
    for path, extra in (("/accept-wall", {"wall": "N"}),
                        ("/answer-count", {"questionId": "q_count_air_conditioner", "keep": []})):
        resp = api.post(path, roomKey=key, decisions=7, **extra)
        assert (resp.status_code, code(resp)) == (409, "STALE")
    api.ref = REF
    resp = api.post("/approve", roomKey=key, decisions=7, version=1, reason="x")
    assert (resp.status_code, code(resp)) == (409, "STALE")
    assert api.db.commits == commits


def test_what_the_page_sends_is_checked(monkeypatch):
    api = Api(monkeypatch)
    key = api.imported()
    d = api.page(key)["decisions"]
    resp = api.post("/accept-wall", roomKey=key, decisions=d, wall="X")
    assert (resp.status_code, code(resp)) == (422, "WALL")
    resp = api.post("/accept-wall", roomKey=key, decisions=d, wall="S")
    assert (resp.status_code, code(resp)) == (409, "NOTHING_TO_ACCEPT")
    resp = api.post("/answer-count", roomKey=key, decisions=d, questionId="q_count_air_conditioner", keep=["obj_bed"])
    assert (resp.status_code, code(resp)) == (422, "KEEP")
    resp = api.post("/answer-count", roomKey=key, decisions=d, questionId="q_none", keep=[])
    assert (resp.status_code, code(resp)) == (422, "QUESTION")
    resp = api.post("/accept-wall", roomKey="room_nope", decisions=1, wall="N")
    assert (resp.status_code, code(resp)) == (404, "NO_RECORD")
    resp = api.post("/accept-wall", roomKey="kitchen", decisions=1, wall="N")
    assert (resp.status_code, code(resp)) == (422, "ROOM_KEY")
    resp = api.get("/record", room_key="room_nope")
    assert (resp.status_code, code(resp)) == (404, "no_record")
    resp = api.post("/accept-wall", roomKey=key, decisions=d, wall="N", ops=[{"op": "set", "field": "name"}])
    assert resp.status_code == 200  # an "ops" in the body is never read: the wall's own accepts were applied
    decision = api.db.docs[f"projects/{P}/roomRecords/{key}/decisions/{d + 1}"]
    assert decision["reason"] == "the owner accepted wall N"


def test_a_discard_needs_the_session_reference_too(monkeypatch):
    api = Api(monkeypatch, approval=True)
    key = api.imported()
    page = api.page(key)
    resp = api.post("/discard", roomKey=key, decisions=page["decisions"], version=1, reason="start again")
    assert (resp.status_code, code(resp)) == (422, "SESSION_REF")
    api.ref = REF
    resp = api.post("/discard", roomKey=key, decisions=page["decisions"], version=1, reason="start again")
    assert resp.status_code == 200 and resp.json()["pending"] is None
    resp = api.post("/accept-wall", roomKey=key, decisions=page["decisions"] + 1, wall="N")
    assert (resp.status_code, code(resp)) == (409, "NOTHING_PENDING")


def test_the_session_reference_is_store_as_keyed_hash_of_the_verified_session(monkeypatch):
    settings = {"key": ""}
    monkeypatch.setattr(config, "get_settings", lambda: config.Settings(
        _env_file=None, rc3_step3_session_ref_key=settings["key"], rc3_step3_session_ref_key_id="k7"))
    real = route.session_reference
    assert real(CurrentUser(uid=OWNER)) is None  # no session ID reaches the server
    assert real(SimpleNamespace(uid=OWNER, session_id="")) is None
    assert real(SimpleNamespace(uid=OWNER, session_id="sess-1")) is None  # no key configured (SA-D7)
    settings["key"] = "s" * 40
    made = real(SimpleNamespace(uid=OWNER, session_id="sess-1"))
    assert made == guard.configured_reference("sess-1") and guard.is_reference(made) and made.startswith("k7:")
    assert "sess-1" not in made


def test_who_asks_is_the_signed_in_person_only():
    assert route.writer(CurrentUser(uid=OWNER)) == f"owner:{OWNER}"
    for user in (SimpleNamespace(uid=""), SimpleNamespace(uid=None), SimpleNamespace()):
        with pytest.raises(Exception) as err:
            route.writer(user)
        assert (err.value.status_code, err.value.detail["code"]) == (403, "forbidden")


def test_the_pages_config_follows_the_switch(monkeypatch):
    import asyncio

    from app.api.routes import rc3_approvals

    for on in (False, True):
        monkeypatch.setattr(rc3_approvals, "get_settings",
                            lambda on=on: config.Settings(_env_file=None, rc4_room_records_enabled=on))
        assert asyncio.run(rc3_approvals.rc3_config(CurrentUser(uid=OWNER)))["roomRecords"] is on


def test_approving_and_discarding_are_not_available_yet_and_the_page_is_told(monkeypatch):
    assert route.APPROVAL_AVAILABLE is False and route.available() == {"approve": False, "discard": False}
    api = Api(monkeypatch)
    key = api.imported()
    page = api.page(key)
    assert page["available"] == {"approve": False, "discard": False}
    api.ref = REF
    commits = api.db.commits
    for path in ("/approve", "/discard"):
        resp = api.post(path, roomKey=key, decisions=page["decisions"], version=1, reason="x")
        assert (resp.status_code, code(resp)) == (409, "not_available_yet")
        resp = api.as_user(STRANGER).post(path, roomKey=key, decisions=page["decisions"], version=1, reason="x")
        assert (resp.status_code, code(resp)) == (403, "forbidden")  # the person is checked first
        api.as_user(OWNER)
        resp = api.post(path, roomKey=key, decisions=page["decisions"], version=0, reason="")
        assert resp.status_code == 422  # the K-2 shape is checked first
    assert api.db.commits == commits
