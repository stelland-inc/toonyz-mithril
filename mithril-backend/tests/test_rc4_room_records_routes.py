"""Step 3 M4 (S3-302, B-03): the room page's routes (``app.api.routes.rc4_room_records``).

Mounted as production mounts them (``include_rc3_routers``), on the in-process Firestore of the Bible tests with the
recorded test room. C2: the person is the session's, never the body's; access to the project is checked before any
store call; Store A's allowlist is read by the store itself; approvals carry the session reference from SP-1's
dependency (``SessionReference``), never one made here. Offline, $0.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import config
from app.api import deps, rc3_access, rc3_session_ref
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
                 approval=False, real_reference=False):
        self.db = FakeFirestore(existing_docs() if docs is None else docs)
        self.db.write(f"projects/{P}", {"ownerId": OWNER})
        self.settings = config.Settings(_env_file=None, rc4_room_records_enabled=enabled,
                                        rc4_room_records_projects=projects, rc3_step3_approver_uids=approvers)
        monkeypatch.setattr(route, "get_settings", lambda: self.settings)
        monkeypatch.setattr(config, "get_settings", lambda: self.settings)  # Store A's guard reads it here
        monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(rc3_enabled=rc3))
        self.store = store_module.RoomRecordStore(self.db, enabled=enabled)
        monkeypatch.setattr(route, "get_store", lambda: self.store)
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
        self.user = CurrentUser(uid=OWNER)
        app = FastAPI()
        include_rc3_routers(app)
        app.dependency_overrides[deps.get_current_user] = lambda: self.user
        if not real_reference:  # SP-1's dependency is tested on its own; here the reference is the test's
            app.dependency_overrides[rc3_session_ref.session_reference] = lambda: self.ref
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
    api = Api(monkeypatch, projects=f" p2 , {frozen} ,p1/x,, p_3 ")
    assert (api.get().status_code, code(api.get())) == (403, "forbidden")
    assert route.opted_in("p2") is True and route.opted_in("p_3") is True
    assert [route.opted_in(p) for p in (frozen, "p1/x", None, "p3", "")] == [False] * 5
    assert route.opted_in_projects() == frozenset({"p2", "p_3"})
    resp = api.client.get(BASE, params={"project_id": frozen})
    assert (resp.status_code, code(resp)) == (403, "forbidden")


def test_a_project_not_opted_in_and_one_you_may_not_use_get_the_same_answer(monkeypatch):
    """Review B-2 (as Stream G's G-3): nobody learns from a refusal which projects are on the opt-in list. The opt-in
    list is still asked first: a project that is not on it is not even looked up."""
    api = Api(monkeypatch, projects=f"{P},p2")
    api.db.write("projects/p2", {"ownerId": "uid_someone_else"})
    api.db.write("projects/p3", {"ownerId": "uid_someone_else"})
    looked_up = []
    real = rc3_access.get_rc3_run_service()

    class Projects:
        async def get_project(self, project_id):
            looked_up.append(project_id)
            return await real.get_project(project_id)

    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: Projects())
    api.as_user(STRANGER)
    for path, method, body in (("", "get", {}), ("/record", "get", {"room_key": "room_x"}),
                               ("/import", "post", {"envId": "env_x", "roomId": "room_x"}),
                               ("/accept-wall", "post", {"roomKey": "room_x", "decisions": 1, "wall": "N"}),
                               ("/approve", "post", {"roomKey": "room_x", "decisions": 1, "version": 1, "reason": "x"})):
        answers = []
        for project in ("p2", "p3"):  # p2 is opted in (someone else's), p3 is not
            if method == "get":
                resp = api.client.get(BASE + path, params={"project_id": project, **body})
            else:
                resp = api.client.post(BASE + path, json={"projectId": project, "requestId": api.rid(), **body})
            answers.append((resp.status_code, resp.json()))
        assert answers[0] == answers[1], path
        assert answers[0] == (403, {"detail": {"code": "forbidden", "message": "Room records are not available to you"}})
    assert "p3" not in looked_up and "p2" in looked_up


def test_a_list_open_to_every_project_still_refuses_the_frozen_one_and_a_bad_id(monkeypatch):
    """G1b (2026-12-19): ``*`` as for the Step 3 cards, read the same way by the page's routes and the draw."""
    from app.services import rc3_approved_rooms

    frozen = next(iter(store_module.FROZEN))
    api = Api(monkeypatch, projects=" * ")
    monkeypatch.setattr(rc3_approved_rooms, "get_settings", lambda: api.settings)
    for opted_in in (route.opted_in, rc3_approved_rooms.opted_in):
        assert [opted_in(p) for p in ("any_project", P, frozen, "p1/x", "*", "", None)] == [True, True] + [False] * 5
    assert route.opted_in_projects("any_project") == {"any_project"} and route.opted_in_projects(frozen) == frozenset()
    assert route.opted_in_projects() == frozenset()


def test_only_an_access_refusal_becomes_the_one_forbidden_answer(monkeypatch):
    """Review B-2: a 403 from the access check becomes ``forbidden``; any other error of that check (a failing project
    lookup) is passed on as it is, never disguised as a refusal, and the store is not called."""
    from fastapi import HTTPException

    api = Api(monkeypatch)

    async def failing(project_id, user):
        raise HTTPException(status_code=503, detail={"code": "busy", "message": "try again"})

    monkeypatch.setattr(route, "require_project_access", failing)
    monkeypatch.setattr(route, "require_project_owner", failing)
    reads = api.db.reads
    for resp in (api.get(), api.post("/accept-wall", roomKey="room_x", decisions=1, wall="N")):
        assert (resp.status_code, resp.json()["detail"]) == (503, {"code": "busy", "message": "try again"})
    assert api.db.reads == reads


def test_an_import_hands_the_store_the_servers_opt_in_list(monkeypatch):
    """Review B-3: the store's own opt-in check stays a second check. Were the route's check skipped, a project not
    on the server's list is still never read for an import."""
    api = Api(monkeypatch, projects=P)
    docs = existing_docs()
    for path, data in docs.items():
        api.db.write(path.replace(f"projects/{P}", "projects/p2", 1), data)
    api.db.write("projects/p2", {"ownerId": OWNER})
    monkeypatch.setattr(route, "opted_in", lambda project_id: True)  # a route that forgot its own check
    reads, commits = api.db.reads, api.db.commits
    resp = api.client.post(BASE + "/import", json={"projectId": "p2", "envId": "env_x", "roomId": "room_x",
                                                   "requestId": api.rid()})
    assert (resp.status_code, code(resp)) == (403, "NOT_OPTED_IN")
    assert (api.db.reads, api.db.commits) == (reads, commits)
    assert not any(p.startswith("projects/p2/roomRecords") for p in api.db.docs)


def test_an_import_records_who_asked_for_it(monkeypatch):
    """Review B-4: the record is the importer's (a machine's suggestions); the request document names the person."""
    api = Api(monkeypatch)
    key = api.imported()
    requests = {p: d for p, d in api.db.docs.items() if p.startswith(f"projects/{P}/roomRecords/{key}/requests/")}
    assert len(requests) == 1
    (request,) = requests.values()
    assert (request["by"], request["requestedBy"]) == ("script:rc4_room_import", f"owner:{OWNER}")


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
    pin = f"projects/{P}/rc3Step3/scope"  # B-PIN: the import's write pins the project, as Store A's first write does
    assert all(p.startswith(f"projects/{P}/roomRecords/{out['roomKey']}") for p in after.keys() - before.keys() - {pin})
    assert after[pin]["doc"]["by"] == "script:rc4_room_import" and "requestedBy" not in after[pin]["doc"]
    listed = api.get().json()
    page = api.page(out["roomKey"])
    assert page["name"]["stated"] and page["name"]["origin"] == "suggested"
    assert listed["records"] == [{"roomKey": out["roomKey"], "state": "ready", "name": page["name"],
                                  "approved": None, "pending": 1}]
    assert listed["rooms"] == [{"envId": "env_x", "roomId": "room_x", "name": before[
        f"projects/{P}/environments/env_x/rooms/room_x"].get("name"), "currentVersion": 3}]
    assert page["questions"][0]["questionId"] == "q_count_air_conditioner" and page["approvable"] is False
    history = api.db.docs[f"projects/{P}/roomRecords/{out['roomKey']}/decisions/1"]
    assert history["by"] == "script:rc4_room_import"
    assert history["reason"] == "brought in from room room_x"
    assert out["leftOut"] and all(item["why"] for item in out["leftOut"])  # the stored room's coordinates, listed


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

    asyncio.run(api.store.submit(f"projects/{P}", key, "create", by=f"owner:{OWNER}", at="2026-11-30T10:00:00+07:00",
                                    request_id="req_create_x", args={"ops": OPS, "reason": "x"},
                                    client=route.client_of()))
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


SESSION_ID = "0123456789abcdef" * 4  # the form of the app's session IDs
INTERNAL = "internal-secret-for-room-tests"


@pytest.mark.parametrize("path", ["/approve", "/discard"])
def test_the_session_reference_comes_from_sp1s_dependency_only(monkeypatch, path):
    """SA-1: approve and discard take the reference from ``SessionReference`` (the proxy's internal header, read only
    beside the internal secret), and the store records only the keyed hash of it, never the session ID."""
    api = Api(monkeypatch, approval=True, real_reference=True)
    api.settings.rc3_step3_session_ref_key = "s" * 40
    api.settings.rc3_step3_session_ref_key_id = "k7"
    api.settings.internal_service_secret = INTERNAL
    monkeypatch.setattr(rc3_session_ref, "get_settings", lambda: api.settings)
    seen = []
    submit = api.store.submit

    async def spy(*args, **kwargs):
        seen.append(kwargs.get("session_ref"))
        return await submit(*args, **kwargs)

    monkeypatch.setattr(api.store, "submit", spy)
    key = api.imported()
    if path == "/approve":  # an approvable room, as in the wall-by-wall test
        page = api.page(key)
        assert api.post("/answer-count", roomKey=key, decisions=page["decisions"],
                        questionId="q_count_air_conditioner", keep=["obj_air_conditioner"]).status_code == 200
        for wall in ("N", "E", "S", "W"):
            page = api.page(key)
            if page["walls"]["NESW".index(wall)]["accept"]:
                assert api.post("/accept-wall", roomKey=key, decisions=page["decisions"], wall=wall).status_code == 200
    seen.clear()
    d = api.page(key)["decisions"]

    def decide(headers):
        return api.client.post(BASE + path, headers=headers, json={"projectId": P, "requestId": api.rid(),
                                                                   "roomKey": key, "decisions": d, "version": 1,
                                                                   "reason": "x"})

    for headers in ({}, {"X-Mithril-Session-Id": SESSION_ID},  # no secret: the header is ignored
                    {"X-Internal-Secret": "wrong", "X-Mithril-Session-Id": SESSION_ID},
                    {"X-Internal-Secret": INTERNAL, "X-Mithril-Session-Id": "not-a-session-id"}):
        resp = decide(headers)
        assert (resp.status_code, code(resp)) == (422, "SESSION_REF")
    assert seen == [None, None, None, None]
    resp = decide({"X-Internal-Secret": INTERNAL, "X-Mithril-Session-Id": SESSION_ID})
    assert resp.status_code == 200, resp.json()
    with monkeypatch.context() as m:
        m.setattr(config, "get_settings", lambda: api.settings)
        expected = guard.configured_reference(SESSION_ID)
    assert seen[-1] == expected and expected.startswith("k7:") and SESSION_ID not in repr(api.db.docs)
    if path == "/approve":
        assert api.db.docs[f"projects/{P}/roomRecords/{key}/versions/1"]["approval"]["session"] == expected


@pytest.mark.parametrize("can", [True, False])
def test_once_on_the_decisions_are_offered_only_when_a_reference_can_be_made(monkeypatch, can):
    """As on Stream G's page (review SP-1 L1): a key that is set but unusable refuses every decision, so none is offered."""
    monkeypatch.setattr(route, "APPROVAL_AVAILABLE", True)
    monkeypatch.setattr(route, "references_can_be_made", lambda: can)
    assert route.available() == {"approve": can, "discard": can}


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


def test_the_room_page_takes_the_place_tools_away_only_where_it_is_opened(monkeypatch):
    """2026-12-19: a project that is not on the list kept neither its place tools nor the room page."""
    import asyncio

    from app.api.routes import rc3_approvals
    from app.services import rc3_approved_rooms

    def told(on, project_id):
        made = config.Settings(_env_file=None, rc4_room_records_enabled=on, rc4_room_records_projects="p1, p2")
        monkeypatch.setattr(rc3_approvals, "get_settings", lambda: made)
        monkeypatch.setattr(rc3_approved_rooms, "get_settings", lambda: made)
        return asyncio.run(rc3_approvals.rc3_config(CurrentUser(uid=OWNER), project_id))["roomRecords"]

    assert told(True, "p2") is True
    assert told(True, "p3") is False and told(True, "") is False and told(False, "p2") is False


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


def test_another_users_project_is_refused_before_the_store_is_called_for_every_route(monkeypatch):
    """Review-d M-2 (C2): access to root's project is checked before any store call, reads included."""
    api = Api(monkeypatch, projects=f"{P},p2")
    api.db.write("projects/p2", {"ownerId": "uid_someone_else"})
    called = []

    class Spy:
        def __getattr__(self, name):
            called.append(name)
            raise AssertionError(f"the store was called: {name}")

    monkeypatch.setattr(route, "get_store", Spy)
    reads, commits = api.db.reads, api.db.commits
    get = {"project_id": "p2"}
    post = {"projectId": "p2", "roomKey": "room_x", "decisions": 1}
    for resp in (api.client.get(BASE, params=get), api.client.get(BASE + "/record", params={**get, "room_key": "room_x"}),
                 api.client.post(BASE + "/import", json={"projectId": "p2", "envId": "env_x", "roomId": "room_x",
                                                         "requestId": api.rid()}),
                 api.client.post(BASE + "/accept-wall", json={**post, "requestId": api.rid(), "wall": "N"}),
                 api.client.post(BASE + "/answer-count", json={**post, "requestId": api.rid(), "questionId": "q_x",
                                                               "keep": []}),
                 api.client.post(BASE + "/approve", json={**post, "requestId": api.rid(), "version": 1, "reason": "x"}),
                 api.client.post(BASE + "/discard", json={**post, "requestId": api.rid(), "version": 1, "reason": "x"})):
        assert (resp.status_code, code(resp)) == (403, "forbidden"), resp.json()
    assert called == [] and (api.db.reads, api.db.commits) == (reads, commits)


def test_the_route_writes_the_servers_client_and_who_asks_from_the_session(monkeypatch):
    """Review-d M-1 and M-2: a body's clientId or by is never read; every document carries the server's client."""
    api = Api(monkeypatch)
    out = api.client.post(BASE + "/import", json={"projectId": P, "envId": "env_x", "roomId": "room_x",
                                                  "requestId": api.rid(), "clientId": "client_b", "by": "owner:x"})
    key = out.json()["roomKey"]
    page = api.page(key)
    api.client.post(BASE + "/answer-count", json={
        "projectId": P, "roomKey": key, "requestId": api.rid(), "decisions": page["decisions"],
        "questionId": "q_count_air_conditioner", "keep": ["obj_air_conditioner"], "clientId": "client_b",
        "clientIdSource": "browser", "by": "owner:uid_stranger"})
    docs = {p: d for p, d in api.db.docs.items() if p.startswith(f"projects/{P}/roomRecords/")}
    assert len(docs) == 6  # head, version 1, decisions 1-2, two requests
    assert all((d["clientId"], d["clientIdSource"]) == ("internal", "server_internal_default") for d in docs.values())
    assert route.client_of() == {"clientId": "internal", "clientIdSource": "server_internal_default"}
    assert docs[f"projects/{P}/roomRecords/{key}/decisions/2"]["by"] == f"owner:{OWNER}"
    assert docs[f"projects/{P}/roomRecords/{key}/decisions/2"]["reason"] == "the owner answered how many there are"


def test_the_store_is_made_once_on_the_servers_firestore(monkeypatch):
    import app.services.firestore as firestore

    made = []
    monkeypatch.setattr(firestore, "get_db", lambda: made.append(1) or FakeFirestore())
    route.get_store.cache_clear()
    try:
        first, second = route.get_store(), route.get_store()
        assert first is second and isinstance(first, store_module.RoomRecordStore) and made == [1]
    finally:
        route.get_store.cache_clear()


def test_an_admin_reads_but_never_writes_and_a_refusal_says_why(monkeypatch):
    api = Api(monkeypatch)
    key = api.imported()
    d = api.page(key)["decisions"]
    api.as_user(ADMIN)
    assert api.get().status_code == 200 and api.get("/record", room_key=key).status_code == 200
    commits = api.db.commits
    for path, extra in (("/import", {"envId": "env_x", "roomId": "room_x"}),
                        ("/accept-wall", {"roomKey": key, "decisions": d, "wall": "N"}),
                        ("/answer-count", {"roomKey": key, "decisions": d, "questionId": "q_count_air_conditioner",
                                           "keep": []}),
                        ("/approve", {"roomKey": key, "decisions": d, "version": 1, "reason": "x"}),
                        ("/discard", {"roomKey": key, "decisions": d, "version": 1, "reason": "x"})):
        resp = api.post(path, **extra)
        assert (resp.status_code, code(resp)) == (403, "forbidden"), path
    assert api.db.commits == commits
    off = Api(monkeypatch, enabled=False).get()
    assert off.json()["detail"] == {"code": "room_records_off", "message": "Room records are off for this deployment"}


def test_a_record_whose_seal_fails_is_never_written_to(monkeypatch):
    api = Api(monkeypatch)
    key = api.imported()
    head = f"projects/{P}/roomRecords/{key}"
    api.db.write(head, {k: v for k, v in api.db.docs[head].items() if k != "decisions"})  # a broken head
    commits = api.db.commits
    resp = api.post("/accept-wall", roomKey=key, decisions=1, wall="N")
    assert (resp.status_code, code(resp)) == (409, "STALE")
    assert api.get("/record", room_key=key).json()["state"] == "broken" and api.db.commits == commits


def test_the_list_names_each_records_approved_version(monkeypatch):
    api = Api(monkeypatch, approval=True)
    key = api.imported()
    page = api.page(key)
    api.post("/answer-count", roomKey=key, decisions=page["decisions"], questionId="q_count_air_conditioner",
             keep=["obj_air_conditioner"])
    for wall in "NESW":
        page = api.page(key)
        if page["walls"]["NESW".index(wall)]["accept"]:
            api.post("/accept-wall", roomKey=key, decisions=page["decisions"], wall=wall)
    api.ref = REF
    api.post("/approve", roomKey=key, decisions=api.page(key)["decisions"], version=1, reason="ok")
    assert api.get().json()["records"][0] | {"name": None} == {"roomKey": key, "state": "ready", "name": None,
                                                               "approved": 1, "pending": None}


def _too(n):
    return "a" * n


@pytest.mark.parametrize("path,field,good,bad", [
    ("/accept-wall", "projectId", "p", ""), ("/accept-wall", "projectId", None, _too(129)),
    ("/accept-wall", "roomKey", "room_" + _too(65), ""), ("/accept-wall", "roomKey", None, "room_" + _too(66)),
    ("/accept-wall", "roomKey", "r", ""),  # one character is past the shape check; the store then refuses its form
    ("/accept-wall", "requestId", _too(8), _too(7)), ("/accept-wall", "requestId", _too(128), _too(129)),
    ("/accept-wall", "decisions", 1, 0), ("/accept-wall", "wall", "N", ""), ("/accept-wall", "wall", None, "NE"),
    ("/answer-count", "questionId", "q", ""), ("/answer-count", "questionId", "q" * 70, "q" * 71),
    ("/answer-count", "keep", ["obj_a"] * 99, ["obj_a"] * 100),
    ("/approve", "version", 1, 0), ("/approve", "reason", "r", ""), ("/approve", "reason", "r" * 500, "r" * 501),
    ("/import", "envId", "e", ""), ("/import", "envId", "e" * 128, "e" * 129),
    ("/import", "roomId", "r", ""), ("/import", "roomId", "r" * 128, "r" * 129),
    ("/import", "requestId", _too(8), _too(7)), ("/import", "requestId", _too(128), _too(129)),
    ("/import", "projectId", "p", ""), ("/import", "projectId", None, _too(129)),
])
def test_what_the_page_may_send_is_bounded(monkeypatch, path, field, good, bad):
    api = Api(monkeypatch)
    body = ({"projectId": P, "envId": "env_x", "roomId": "room_x", "requestId": "req_00001"} if path == "/import" else
            {"projectId": P, "roomKey": "room_x", "requestId": "req_00001", "decisions": 1, "wall": "N",
             "questionId": "q_x", "keep": [], "version": 1, "reason": "x"})
    resp = api.client.post(BASE + path, json={**body, field: bad})
    assert resp.status_code == 422 and isinstance(resp.json()["detail"], list), resp.json()  # refused by its shape
    if good is not None:
        resp = api.client.post(BASE + path, json={**body, field: good})
        assert not isinstance(resp.json().get("detail"), list), resp.json()  # past the shape check


def test_a_project_in_a_series_writes_nothing_through_any_route(monkeypatch):
    """B-PIN (CD-39, A09-R-M1): the route hands the store ``projects/{p}``; the store reads the project's ``seriesId``
    in its transaction and refuses, as Store A does, before anything is written. A record made while the project was in
    no series is not changed once it is in one (the deployed rules do not stop a client from moving it)."""
    api = Api(monkeypatch)
    key = api.imported()
    assert api.db.docs[f"projects/{P}/rc3Step3/scope"]["doc"]["root"] == f"projects/{P}"
    api.db.write(f"projects/{P}", {"ownerId": OWNER, "seriesId": "s1"})
    before, commits = api.db.snapshot(), api.db.commits
    for resp in (api.post("/import", envId="env_x", roomId="room_x"),
                 api.post("/accept-wall", roomKey=key, decisions=1, wall="N")):
        assert (resp.status_code, code(resp)) == (403, "SERIES_GATE_CLOSED")
    assert api.db.snapshot() == before and api.db.commits == commits
