"""Stream G wave 1 (M1-9, S3-201): the K-2 record routes of the character page (``app/api/routes/rc3_step3_records.py``).

Read, list and change run on the real M1 Store (``Rc3Step3Store``) over the Store tests' in-memory Firestore client.
Approve and answer run on it too since SP-1 (CD-34): each records the session reference the proxy's internal header
gives (``app.api.rc3_session_ref``), and is refused without one. Until SP-1 they answered 409 ``not_available_yet``
(CD-29, option B).
"""

from __future__ import annotations

import asyncio
import copy
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import rc3_access
from app.api import rc3_session_ref as session_ref_module
from app.api.routes import rc3_approvals
from app.api.routes import rc3_step3_records as route
from app.config import Settings, get_settings
from app.core import rc3_step3_approvers as approvers
from app.core import rc3_step3_link_plan as L
from app.core import rc3_step3_scope as SC
from app.core import rc3_step3_store_plan as P
from app.core import rc3_step3_versions as versions
from app.core.rc3_profiles import PROFILES
from app.services import rc3_step3_store as S
from tests import test_rc3_step3_store_links as links
from tests.fixtures.rc3_step3_links import qa_s1_runs as qa
from tests.test_rc3_step3_store import NOW, Memory, _Collection
from tests.test_rc3_step3_store_plan import (
    KEY,
    MODEL,
    OWNER,
    OWNER_ID,
    PROJECT,
    Db,
    approved,
    conflicted,
    design,
    made,
    person,
    state,
    suggest,
)

PROJECT_ID = "p1"
OWNER_USER = SimpleNamespace(uid=OWNER_ID, role="user")
STRANGER = SimpleNamespace(uid="u9", role="user")
ADMIN = SimpleNamespace(uid="admin1", role="admin")
SWITCHES = ("rc3_step3_records_enabled",)
REF = "k1:" + "ab" * 32  # a reference of the form AR-b gives, for the checks made before any decision


def run(coroutine):
    return asyncio.run(coroutine)


class _DocRef:
    def __init__(self, doc_id):
        self.id = doc_id


class Listing(Memory):
    """The Store tests' in-memory client, with the one listing the routes make (the documents of a collection) beside the
    collection reads the Store's episode read makes (the questions, first records)."""

    def collection(self, path):
        client = self

        class _Listed(_Collection):
            async def list_documents(self):
                prefix = f"{path}/"
                seen = sorted({p[len(prefix):].split("/")[0] for p in client.docs if p.startswith(prefix)})
                for doc_id in seen:
                    yield _DocRef(doc_id)

        return _Listed(client, path)


class Projects:
    def __init__(self, owner=OWNER_ID):
        self.owner = owner

    async def get_project(self, project_id):
        return {"ownerId": self.owner} if project_id == PROJECT_ID else None


class Credits:
    async def is_admin(self, uid):
        return uid == ADMIN.uid


@pytest.fixture
def on(monkeypatch):
    """Both switches on, the test project opted in, its owner known, and the Store on an empty in-memory database."""
    settings = get_settings()
    monkeypatch.setattr(settings, "rc3_step3_foundation_enabled", True)
    monkeypatch.setattr(settings, "rc3_step3_records_enabled", True)
    monkeypatch.setattr(settings, "rc3_step3_records_projects_csv", f"{PROJECT_ID}, other")
    monkeypatch.setattr(settings, "rc3_step3_records_writers_csv", f"{OWNER_ID}, {ADMIN.uid}")
    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: Projects())
    from app.services import credits

    monkeypatch.setattr(credits, "get_credits_service", lambda: Credits())
    # First records (CD-79): the list reads the glossary for its questions; the project has none unless a test gives one.
    from app.services import firestore

    monkeypatch.setattr(firestore, "get_id_converter_service", lambda: Glossaries(None))
    return use(monkeypatch, Db())


def use(monkeypatch, db):
    async def no_wait(seconds):
        pass

    if not P.from_series(db.root):  # Store Phase 4: the project the root names is there, with no series
        db.docs.setdefault(SC.project_root(P.episode_of(db.root)), {})
    client = Listing(db.docs)
    monkeypatch.setattr(route, "_client", client)
    # Store Phase 5: the tests' owner is the one approver (in production the Store reads the server's configuration).
    monkeypatch.setattr(route, "_store", S.Rc3Step3Store(client, now=lambda: NOW, sleep=no_wait, draw=lambda a, b: 0.0,
                                                         approvers=(OWNER_ID,)))
    return db


def status_of(call):
    with pytest.raises(HTTPException) as caught:
        run(call)
    return caught.value.status_code, caught.value.detail["code"]


def change_body(db, *ops, key=KEY, request_id="page_request_1", decisions=None):
    head = db.history(key)["head"] if db.history(key) else None
    return route.Step3ChangeRequest(project_id=PROJECT_ID, record_key=key, request_id=request_id,
                                    decisions=head["decisions"] if decisions is None else decisions, ops=list(ops),
                                    reason="Typed on the character page")


def approve_body(**given):
    return route.Step3ApproveRequest(**{"project_id": PROJECT_ID, "record_key": KEY, "request_id": "page_request_2",
                                        "decisions": 2, "version": 2, "named": ["state_st_adult"], **given})


def answer_body(**given):
    return route.Step3AnswerRequest(**{"project_id": PROJECT_ID, "request_id": "page_request_3",
                                       "question_ids": ["C_NARIN_CHILD"],
                                       "reply": {"answer": "new"}, **given})


# --- the switches -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", SWITCHES)
def test_the_page_switch_is_off_by_default_and_in_no_profile(name):
    assert Settings.model_fields[name].default is False
    assert getattr(Settings(_env_file=None), name) is False
    for profile in sorted(PROFILES):
        assert name not in PROFILES[profile]
        assert getattr(Settings(_env_file=None, rc3_quality_profile=profile), name) is False


def test_every_project_is_opted_in_by_default_but_the_frozen_one():
    from app.core import rc3_step3_access as access

    defaults = Settings(_env_file=None, rc3_step3_foundation_enabled=True, rc3_step3_records_enabled=True)
    assert Settings.model_fields["rc3_step3_records_projects_csv"].default == access.EVERY_PROJECT == "*"
    assert access.opted_in("any_project", defaults) and not access.opted_in("IvPqLgt2BOLTYtxQHMAu", defaults)
    named = Settings(_env_file=None, rc3_step3_records_projects_csv="a", rc3_step3_foundation_enabled=True,
                     rc3_step3_records_enabled=True)
    assert access.opted_in("a", named) and not access.opted_in("b", named)
    assert Settings(_env_file=None, rc3_step3_records_projects_csv=" a, ,b ").rc3_step3_records_projects == {"a", "b"}


@pytest.mark.parametrize(("foundation", "records", "expected"),
                         [(False, False, False), (False, True, False), (True, False, False), (True, True, True)])
def test_the_config_says_the_page_is_on_only_with_both_switches(monkeypatch, foundation, records, expected):
    monkeypatch.setattr(get_settings(), "rc3_step3_foundation_enabled", foundation)
    monkeypatch.setattr(get_settings(), "rc3_step3_records_enabled", records)
    config = run(rc3_approvals.rc3_config(OWNER_USER))
    assert config["step3Records"] is expected
    assert route.enabled() is expected


@pytest.mark.parametrize("which", ["rc3_step3_foundation_enabled", "rc3_step3_records_enabled"])
def test_every_route_is_not_found_while_a_switch_is_off(on, monkeypatch, which):
    db = on
    db.create()
    before = copy.deepcopy(db.docs)
    monkeypatch.setattr(get_settings(), which, False)
    calls = [route.list_records(PROJECT_ID, OWNER_USER), route.read_record(PROJECT_ID, KEY, OWNER_USER),
             route.change_record(change_body(db, design("shared.build", "큰 키")), OWNER_USER),
             route.approve_record(approve_body(), OWNER_USER, REF), route.answer_question(answer_body(), OWNER_USER, REF),
             route.start_records(route.Step3StartRequest(project_id=PROJECT_ID), OWNER_USER)]  # first records (CD-79)
    for call in calls:
        assert status_of(call) == (404, "step3_records_disabled")
    assert db.docs == before


def test_the_routes_are_mounted_behind_the_rc3_gate():
    from app.api import rc3_gate

    assert route.router in rc3_gate.RC3_ROUTERS
    paths = {(r.path, tuple(sorted(r.methods))) for r in route.router.routes}
    assert paths == {("/rc3-step3-records", ("GET",)), ("/rc3-step3-records/record", ("GET",)),
                     ("/rc3-step3-records/change", ("POST",)), ("/rc3-step3-records/approve", ("POST",)),
                     ("/rc3-step3-records/answer", ("POST",)), ("/rc3-step3-records/cast", ("GET",)),
                     ("/rc3-step3-records/start", ("POST",)),  # first records (CD-79)
                     # owner decision 2026-12-19
                     ("/rc3-step3-records/use", ("POST",)), ("/rc3-step3-records/carry", ("GET",)),
                     ("/rc3-step3-records/carry", ("POST",)), ("/rc3-step3-records/fill", ("POST",)),
                     ("/rc3-step3-records/guesses", ("POST",))}


# --- Question C and who may ---------------------------------------------------------------------------------------


def test_a_project_not_on_the_opt_in_list_is_refused(on, monkeypatch):
    on.create()
    monkeypatch.setattr(get_settings(), "rc3_step3_records_projects_csv", "other")
    assert status_of(route.list_records(PROJECT_ID, OWNER_USER)) == (403, "forbidden")
    assert status_of(route.change_record(change_body(on, design("shared.build", "x")), OWNER_USER)) == (403, "forbidden")


def test_the_frozen_evidence_project_is_refused_even_when_listed(on, monkeypatch):
    monkeypatch.setattr(get_settings(), "rc3_step3_records_projects_csv", "IvPqLgt2BOLTYtxQHMAu")
    assert route.opted_in("IvPqLgt2BOLTYtxQHMAu") is False
    assert status_of(route.list_records("IvPqLgt2BOLTYtxQHMAu", OWNER_USER)) == (403, "forbidden")


def test_the_frozen_project_is_the_import_planners_own():
    from app.core import rc3_step3_import

    assert route.FROZEN_PROJECTS == rc3_step3_import.FROZEN == {"IvPqLgt2BOLTYtxQHMAu"}


@pytest.mark.parametrize("bad", ["", "a/b", "a.b", "x" * 129, None])
def test_a_project_id_that_is_not_one_is_never_opted_in(on, monkeypatch, bad):
    monkeypatch.setattr(get_settings(), "rc3_step3_records_projects_csv", "a/b,a.b")
    assert route.opted_in(bad) is False


def test_reading_needs_the_owner_or_an_admin(on):
    on.create()
    assert status_of(route.list_records(PROJECT_ID, STRANGER)) == (403, "forbidden")
    assert run(route.list_records(PROJECT_ID, ADMIN))["records"][0]["recordKey"] == KEY
    assert run(route.list_records(PROJECT_ID, OWNER_USER))["records"][0]["recordKey"] == KEY


def test_every_write_needs_the_owner_and_an_admin_is_no_exception(on):
    db = on
    db.create()
    before = copy.deepcopy(db.docs)
    for user in (STRANGER, ADMIN):
        assert status_of(route.change_record(change_body(db, design("shared.build", "큰 키")), user)) == (403, "forbidden")
        assert status_of(route.approve_record(approve_body(), user, REF)) == (403, "forbidden")
        assert status_of(route.answer_question(answer_body(), user, REF)) == (403, "forbidden")
    assert db.docs == before


def test_nobody_may_change_records_by_default():
    assert Settings.model_fields["rc3_step3_records_writers_csv"].default == ""
    assert Settings(_env_file=None).rc3_step3_records_writers == frozenset()
    assert Settings(_env_file=None, rc3_step3_records_writers_csv=" u1, ,u2 ").rc3_step3_records_writers == {"u1", "u2"}


def test_every_write_needs_the_owner_on_the_servers_writer_list(on, monkeypatch):
    db = on
    db.create()
    before = copy.deepcopy(db.docs)
    for listed in ("", "u2", "admin1", "u1x"):
        monkeypatch.setattr(get_settings(), "rc3_step3_records_writers_csv", listed)
        assert status_of(route.change_record(change_body(db, design("shared.build", "큰 키")), OWNER_USER)) == (
            403, "not_a_writer")
        assert status_of(route.approve_record(approve_body(), OWNER_USER, REF)) == (403, "not_a_writer")
        assert status_of(route.answer_question(answer_body(), OWNER_USER, REF)) == (403, "not_a_writer")
    assert db.docs == before
    # Reading needs no place on the list.
    assert run(route.list_records(PROJECT_ID, OWNER_USER))["records"][0]["recordKey"] == KEY
    # Listed but not the project's owner (an admin): still refused, as the owner check comes first.
    monkeypatch.setattr(get_settings(), "rc3_step3_records_writers_csv", "admin1")
    assert status_of(route.change_record(change_body(db, design("shared.build", "큰 키")), ADMIN)) == (403, "forbidden")
    monkeypatch.setattr(get_settings(), "rc3_step3_records_writers_csv", "u1")
    assert run(route.change_record(change_body(db, design("shared.build", "큰 키")), OWNER_USER))["outcome"] == "written"


def test_who_asks_is_the_signed_in_person_and_never_the_request():
    assert route.writer(SimpleNamespace(uid="u1")) == "owner:u1"
    for user in (SimpleNamespace(uid=""), SimpleNamespace(uid=None), SimpleNamespace()):
        with pytest.raises(HTTPException) as caught:
            route.writer(user)
        assert caught.value.status_code == 403
    assert "by" not in route.Step3ChangeRequest.model_fields and "at" not in route.Step3ChangeRequest.model_fields


# --- reading ------------------------------------------------------------------------------------------------------


def test_the_list_is_each_record_as_it_stands_with_what_is_approved_and_what_waits(on):
    db = on
    db.create()
    db.do("approve")
    db.change(suggest("states.st_adult.hairColour", "검은 머리"), design("states.st_adult.build", "마른 체형"))
    listed = run(route.list_records(PROJECT_ID, OWNER_USER))
    assert listed["more"] is False and listed["questions"] == []
    assert listed["available"] == {"read": True, "change": True, "approve": False, "answer": False,
                                   "start": True}  # FRR-5: the owner, a writer and an approver
    (record,) = listed["records"]
    history = db.history()
    assert record == {"recordKey": KEY, "readable": True, "changeable": True, "content": versions.current(history),
                      "approvedVersion": 1, "pendingVersion": 2, "decisions": 3, "waiting": ["state_st_adult"],
                      "approvedParts": versions.approved(history, 1)["parts"]}
    assert record["content"]["states"][0]["appearance"]["hairColour"]["origin"] == "suggested"
    assert record["content"]["states"][0]["appearance"]["build"]["origin"] == "design"


def test_a_new_record_has_no_approved_version_and_everything_waits(on):
    db = on
    db.create()
    (record,) = run(route.list_records(PROJECT_ID, OWNER_USER))["records"]
    assert (record["approvedVersion"], record["pendingVersion"], record["approvedParts"]) == (None, 1, [])
    assert set(record["waiting"]) == set(versions.waiting(db.history()))


def test_the_list_is_sorted_reads_characters_only_and_skips_keys_with_no_record(on):
    db = on
    db.create(person("chr_b"))
    db.create(person("chr_a"))
    db.docs["projects/p1/rc3Characters/chr_ghost/requests/request_x1234567"] = {"doc": {}, "meta": {}}
    db.docs["projects/p1/rc3Items/itm_1"] = {"doc": {}, "meta": {}}
    keys = [r["recordKey"] for r in run(route.list_records(PROJECT_ID, OWNER_USER))["records"]]
    assert keys == ["chr_a", "chr_b"]


def test_a_record_the_store_cannot_read_is_listed_as_unreadable_and_never_repaired(on):
    db = on
    db.create()
    path = P.version_path(db.root, KEY, 1)
    db.docs[path]["doc"]["content"]["names"]["display"] = {"ko": "고쳐 쓴 이름"}  # the seal no longer holds
    before = copy.deepcopy(db.docs)
    (record,) = run(route.list_records(PROJECT_ID, OWNER_USER))["records"]
    assert (record["readable"], record["changeable"], record["content"]) == (False, False, None)
    assert db.docs == before


def test_a_record_written_by_newer_rules_is_readable_and_not_changeable(on):
    db = on
    db.create()
    for path in [p for p in db.docs if "/rc3Characters/" in p]:
        db.docs[path]["meta"]["rules"] = P.RULES + 1
    (record,) = run(route.list_records(PROJECT_ID, OWNER_USER))["records"]
    assert (record["readable"], record["changeable"]) == (True, False)


def test_more_records_than_a_page_lists_are_said(on, monkeypatch):
    db = on
    for n in range(3):
        db.create(person(f"chr_{n}"))
    monkeypatch.setattr(route, "MOST_RECORDS", 2)
    listed = run(route.list_records(PROJECT_ID, OWNER_USER))
    assert [r["recordKey"] for r in listed["records"]] == ["chr_0", "chr_1"] and listed["more"] is True
    monkeypatch.setattr(route, "MOST_RECORDS", 3)
    assert run(route.list_records(PROJECT_ID, OWNER_USER))["more"] is False


def test_one_record_is_read_by_its_key(on):
    db = on
    db.create()
    read = run(route.read_record(PROJECT_ID, KEY, OWNER_USER))
    assert read["record"]["recordKey"] == KEY and read["available"]["approve"] is False
    assert status_of(route.read_record(PROJECT_ID, "chr_none", OWNER_USER)) == (404, "record_unknown")
    assert status_of(route.read_record(PROJECT_ID, "../x", OWNER_USER)) == (404, "record_unknown")


# --- changing -----------------------------------------------------------------------------------------------------


def test_a_typed_value_is_a_design_of_the_pd_written_by_the_store(on):
    db = on
    db.create()
    result = run(route.change_record(change_body(db, design("states.st_adult.outfit", "교복")), OWNER_USER))
    assert result["outcome"] == "written"
    fact = db.content()["states"][0]["appearance"]["outfit"]
    assert (fact["origin"], fact["text"], fact["by"]) == ("design", {"ko": "교복"}, OWNER)
    assert db.history()["decisions"][-1]["by"] == OWNER
    assert versions.history_errors(db.history()) == []


def test_accepting_a_suggestion_makes_it_the_pds_design_and_nothing_is_approved(on):
    db = on
    db.create()
    db.change(suggest("states.st_adult.eyes", "갈색 눈"), by="script:import")
    result = run(route.change_record(change_body(db, {"op": "accept", "where": "states.st_adult.eyes"}), OWNER_USER))
    assert result["outcome"] == "written"
    fact = db.content()["states"][0]["appearance"]["eyes"]
    assert (fact["origin"], fact["by"], fact["suggestedBy"]) == ("design", OWNER, "script:import")
    assert db.history()["head"]["approvedVersion"] is None


def test_the_same_change_sent_twice_is_done_once(on):
    db = on
    db.create()
    body = change_body(db, design("states.st_adult.outfit", "교복"))
    first = run(route.change_record(body, OWNER_USER))
    second = run(route.change_record(body, OWNER_USER))
    assert (first["outcome"], second["outcome"]) == ("written", "repeat") and first["answer"] == second["answer"]
    assert db.history()["head"]["decisions"] == 2


@pytest.mark.parametrize("op", [suggest("shared.build", "x"),
                                {"op": "state", "where": "shared.build", "text": {"ko": "x"}, "quote": "x",
                                 "paragraph": "P0001", "episode": "ep1"},
                                {"op": "addState", "stateKey": "st_x"}, {"op": "role", "value": "main"},
                                {"op": "sheet", "cardId": "c1"}, "design", {"where": "shared.build"}])
def test_only_the_pds_own_operations_are_taken_from_the_page(on, op):
    db = on
    db.create()
    before = copy.deepcopy(db.docs)
    body = route.Step3ChangeRequest.model_construct(project_id=PROJECT_ID, record_key=KEY, request_id="page_request_9",
                                                    decisions=1, ops=[op], reason="x")
    assert status_of(route.change_record(body, OWNER_USER)) == (422, "operation")
    assert db.docs == before


def test_the_change_request_says_what_is_wanted_and_never_who_or_when():
    body = route.Step3ChangeRequest(project_id=PROJECT_ID, record_key=KEY, request_id="page_request_1", decisions=4,
                                    ops=[design("shared.build", "큰 키")], reason="Typed")
    request = json.loads(route.change_request(body))
    assert request == {"requestId": "page_request_1", "kind": "change", "recordKey": KEY, "reason": "Typed",
                       "decisions": 4, "ops": [design("shared.build", "큰 키")]}
    assert P.read_request(route.change_request(body)) == request


def test_a_change_from_an_older_reading_is_refused_and_writes_nothing(on):
    db = on
    db.create()
    stale = change_body(db, design("states.st_adult.outfit", "교복"), decisions=0)
    db.change(design("shared.build", "큰 키"))
    before = copy.deepcopy(db.docs)
    assert status_of(route.change_record(stale, OWNER_USER)) == (409, "stale")
    assert db.docs == before


def test_a_change_the_record_refuses_is_a_conflict_the_page_words(on):
    db = on
    db.create()
    before = copy.deepcopy(db.docs)
    body = change_body(db, {"op": "accept", "where": "states.st_adult.eyes"})  # nothing is suggested there
    code = status_of(route.change_record(body, OWNER_USER))
    assert code[0] == 409 and code[1] not in ("busy", "defect")
    assert db.docs == before


def test_a_change_of_a_record_that_does_not_exist_is_refused(on):
    db = on
    body = change_body(db, design("shared.build", "큰 키"), key="chr_none", decisions=0)
    before = copy.deepcopy(db.docs)
    assert status_of(route.change_record(body, OWNER_USER))[0] == 409
    assert db.docs == before and not any("/rc3Characters/" in p for p in db.docs)


@pytest.mark.parametrize(("result", "expected"), [
    (S.StoreResult(S.WRITTEN, answer={"n": 2}), {"outcome": "written", "answer": {"n": 2}}),
    (S.StoreResult(S.REPEAT, answer={"n": 2}), {"outcome": "repeat", "answer": {"n": 2}}),
])
def test_a_stored_decision_is_answered_with_its_answer(result, expected):
    assert route.answered(result) == expected


@pytest.mark.parametrize(("result", "expected"), [
    (S.StoreResult(S.REFUSED, code="STALE"), (409, "stale")),
    (S.StoreResult(S.REFUSED, code="STORE_WRITES", defect=True), (500, "defect")),
    (S.StoreResult(S.BUSY, code="IN_DOUBT"), (503, "busy")),
    (S.StoreResult(S.BUSY, code="COLLIDED"), (503, "busy")),
])
def test_what_the_store_did_not_do_is_an_error_the_page_can_word(result, expected):
    with pytest.raises(HTTPException) as caught:
        route.answered(result)
    assert (caught.value.status_code, caught.value.detail["code"]) == expected


# --- approve and answer (SP-1): decisions, each with the session reference the proxy's header gives -----------------

SECRET = "internal-secret-for-tests"
SESSION = "0123456789abcdef" * 4  # one of the app's session IDs (64 lowercase hex characters)


@pytest.fixture
def decides(on, monkeypatch):
    """``on``, with the internal secret and a session reference key configured."""
    settings = get_settings()
    monkeypatch.setattr(settings, "internal_service_secret", SECRET)
    monkeypatch.setattr(settings, "rc3_step3_session_ref_key", "k" * 32)
    monkeypatch.setattr(settings, "rc3_step3_session_ref_key_id", "k1")
    return on


def proxied():
    """The reference the dependency makes of the proxy's header, beside the internal secret."""
    return session_ref_module.reference_of(SECRET, SESSION)


def waiting_approval(db):
    """The page's approval of the version that waits, with everything that waits named."""
    head = db.history()["head"]
    return approve_body(decisions=head["decisions"], version=head["pendingVersion"],
                        named=versions.waiting(db.history()), reason="")


def no_session_in(docs):
    return SESSION not in repr(docs)


def test_approving_through_the_route_records_the_proxied_sessions_reference(decides):
    db = decides
    db.create()
    ref = proxied()
    assert ref == approvers.configured_reference(SESSION)
    result = run(route.approve_record(waiting_approval(db), OWNER_USER, ref))
    assert result["outcome"] == "written"
    history = db.history()
    assert history["head"]["approvedVersion"] == 1 and history["head"]["pendingVersion"] is None
    meta = [doc["meta"] for path, doc in db.docs.items() if "/decisions/" in path and doc["meta"].get("session")]
    assert meta == [{**meta[0], "identity": "unverified", "session": ref}]
    assert no_session_in(db.docs) and no_session_in(result)
    # the server wrote its reason, since the page gave none: the plain words the decision log shows (M1-3)
    assert "approved on the character page" in repr(db.docs)


def test_an_approval_done_before_is_answered_as_a_repeat(decides):
    db = decides
    db.create()
    body = waiting_approval(db)
    assert run(route.approve_record(body, OWNER_USER, proxied()))["outcome"] == "written"
    assert run(route.approve_record(body, OWNER_USER, proxied()))["outcome"] == "repeat"


def test_without_a_session_reference_a_decision_is_refused_before_the_store(decides, monkeypatch):
    db = decides
    db.create()
    before = copy.deepcopy(db.docs)
    monkeypatch.setattr(route, "_store", None)  # the Store is never reached: building one would fail the test
    monkeypatch.setattr(route, "get_store", lambda: pytest.fail("the Store was called"))
    assert status_of(route.approve_record(waiting_approval(db), OWNER_USER, None)) == (409, "session_ref")
    assert status_of(route.answer_question(answer_body(), OWNER_USER, None)) == (409, "session_ref")
    assert db.docs == before


@pytest.mark.parametrize("given", [None, "wrong"])
def test_a_caller_without_the_internal_secret_decides_nothing(decides, given):
    db = decides
    db.create()
    before = copy.deepcopy(db.docs)
    ref = session_ref_module.reference_of(given, SESSION)
    assert ref is None
    assert status_of(route.approve_record(waiting_approval(db), OWNER_USER, ref)) == (409, "session_ref")
    assert db.docs == before


def test_with_no_key_configured_nothing_is_approved_and_the_page_is_not_offered_it(decides, monkeypatch):
    db = decides
    db.create()
    assert route.available() == {"read": True, "change": True, "approve": True, "answer": True, "start": False}
    # review L1: a key that is set but too short makes no reference either, so the page is not offered decisions
    monkeypatch.setattr(get_settings(), "rc3_step3_session_ref_key", "k" * 31)
    assert route.available() == {"read": True, "change": True, "approve": False, "answer": False, "start": False}
    assert status_of(route.approve_record(waiting_approval(db), OWNER_USER, proxied())) == (409, "session_ref")
    monkeypatch.setattr(get_settings(), "rc3_step3_session_ref_key", "")
    assert route.available() == {"read": True, "change": True, "approve": False, "answer": False, "start": False}
    before = copy.deepcopy(db.docs)
    assert status_of(route.approve_record(waiting_approval(db), OWNER_USER, proxied())) == (409, "session_ref")
    assert db.docs == before


def test_the_store_refuses_a_reference_made_any_other_way_too(decides):
    db = decides
    db.create()
    before = copy.deepcopy(db.docs)
    # the route only passes on what it is given: a value of another form reaches the Store, which refuses it
    assert status_of(route.approve_record(waiting_approval(db), OWNER_USER, "not-a-reference")) == (409, "session_ref")
    assert db.docs == before


@pytest.mark.parametrize("who", ["stranger", "admin", "not_opted_in"])
def test_another_users_project_is_403_and_nothing_is_written_or_read(decides, monkeypatch, who):
    db = decides
    db.create()
    before = copy.deepcopy(db.docs)
    monkeypatch.setattr(route, "get_store", lambda: pytest.fail("the Store was called"))
    user = {"stranger": STRANGER, "admin": ADMIN, "not_opted_in": OWNER_USER}[who]
    project = "elsewhere" if who == "not_opted_in" else PROJECT_ID
    assert status_of(route.approve_record(waiting_approval(db).model_copy(update={"project_id": project}), user,
                                          proxied())) == (403, "forbidden")
    assert status_of(route.answer_question(answer_body(project_id=project), user, proxied())) == (403, "forbidden")
    assert db.docs == before


def test_the_owner_not_on_the_writers_list_decides_nothing(decides, monkeypatch):
    db = decides
    db.create()
    before = copy.deepcopy(db.docs)
    monkeypatch.setattr(get_settings(), "rc3_step3_records_writers_csv", ADMIN.uid)
    assert status_of(route.approve_record(waiting_approval(db), OWNER_USER, proxied())) == (403, "not_a_writer")
    assert db.docs == before


def test_who_decides_is_the_verified_user_never_the_request(decides, monkeypatch):
    db = decides
    db.create()
    seen = []
    real = route.get_store()

    class Spy:
        async def submit(self, raw, *, root, by, session_ref=None):
            seen.append((root, by, session_ref, json.loads(raw)))
            return await real.submit(raw, root=root, by=by, session_ref=session_ref)

    monkeypatch.setattr(route, "get_store", lambda: Spy())
    assert run(route.approve_record(waiting_approval(db), OWNER_USER, proxied()))["outcome"] == "written"
    ((root, by, ref, request),) = seen
    assert (root, by, ref) == (f"projects/{PROJECT_ID}", f"owner:{OWNER_ID}", proxied())
    assert set(request) == {"requestId", "kind", "recordKey", "reason", "decisions", "version", "named"}
    assert request["kind"] == "approve" and SESSION not in json.dumps(request)


def test_the_approval_request_is_the_stores_own_shape():
    body = approve_body(reason="  ")
    request = json.loads(route.approve_request(body))
    assert request == {"requestId": "page_request_2", "kind": "approve", "recordKey": KEY, "reason": route.APPROVE_REASON,
                       "decisions": 2, "version": 2, "named": ["state_st_adult"]}
    assert json.loads(route.approve_request(approve_body(reason="맞다")))["reason"] == "맞다"


def test_the_approval_request_is_sent_as_utf8_so_its_size_is_the_texts_own():
    """The Store measures a request by the bytes that arrive (``REQUEST_SIZE``). Escaping non-ASCII text (``\\uXXXX``)
    would double a Korean reason's size and could refuse a reason the limit allows."""
    raw = route.approve_request(approve_body(reason="맞다"))
    assert "맞다".encode("utf-8") in raw and b"\\u" not in raw


# --- answers ---------------------------------------------------------------------------------------------------------


class Glossaries:
    def __init__(self, glossary):
        self.glossary = glossary
        self.asked = []

    async def get_data(self, project_id):
        self.asked.append(project_id)
        return None if self.glossary is None else {"glossary": copy.deepcopy(self.glossary)}


def with_episode(monkeypatch, glossary):
    """The route's Store on an in-memory episode the resolver has read twice (QA-S1's two hand-written runs: 태오 is asked
    about), and the server's glossary as ``glossary``."""
    from app.services import firestore

    client, store = links.a_store({SC.project_root(PROJECT_ID): {}})
    assert links.resolve(store, 1, qa.RUN_1).outcome == S.WRITTEN
    assert links.resolve(store, 2, qa.RUN_2).outcome == S.WRITTEN
    monkeypatch.setattr(route, "_client", client)
    monkeypatch.setattr(route, "_store", store)
    glossaries = Glossaries(glossary)
    monkeypatch.setattr(firestore, "get_id_converter_service", lambda: glossaries)
    return client, glossaries


def test_answering_a_question_through_the_route_on_the_servers_own_run(decides, monkeypatch):
    client, glossaries = with_episode(monkeypatch, qa.RUN_2)
    body = answer_body(question_ids=["C_TAEO"], reply={"answer": "new"})
    result = run(route.answer_question(body, OWNER_USER, proxied()))
    assert result == {"outcome": "written", "answer": {"kind": "answer", "answered": 1, "records": 1, "states": 0, "links": 1}}
    assert glossaries.asked == [PROJECT_ID]
    assert client.docs[L.answers_path(PROJECT, 1)]["meta"] == {"rules": P.RULES, "identity": "unverified", "session": proxied()}
    assert no_session_in(client.docs)
    assert "answered on the character page" in repr(client.docs)  # the server's reason, in the words the log shows


def test_an_answer_to_a_question_the_servers_run_does_not_ask_is_refused(decides, monkeypatch):
    client, _ = with_episode(monkeypatch, qa.RUN_1)  # the glossary as it was before: nobody is asked about
    before = copy.deepcopy(client.docs)
    status, code = status_of(route.answer_question(answer_body(question_ids=["C_TAEO"], reply={"answer": "new"}),
                                                   OWNER_USER, proxied()))
    assert status == 409 and code != "written"
    assert client.docs == before


def test_a_project_with_no_glossary_answers_nothing(decides, monkeypatch):
    client, _ = with_episode(monkeypatch, None)
    before = copy.deepcopy(client.docs)
    assert status_of(route.answer_question(answer_body(question_ids=["C_TAEO"], reply={"answer": "new"}), OWNER_USER,
                                           proxied()))[0] == 409
    assert client.docs == before


def test_the_answer_sent_to_the_store_is_the_servers_with_the_pages_reply_only(decides, monkeypatch):
    with_episode(monkeypatch, qa.RUN_2)
    seen = []
    real = route.get_store()

    class Spy:
        async def submit_links(self, body, *, root, by, session_ref=None):
            seen.append((copy.deepcopy(body), root, by, session_ref))
            return await real.submit_links(body, root=root, by=by, session_ref=session_ref)

    monkeypatch.setattr(route, "get_store", lambda: Spy())
    run(route.answer_question(answer_body(question_ids=["C_TAEO"], reply={"answer": "new", "ids": ["C_TAEO"]}),
                              OWNER_USER, proxied()))
    ((body, root, by, ref),) = seen
    assert (root, by, ref) == (f"projects/{PROJECT_ID}", f"owner:{OWNER_ID}", proxied())
    assert body == {"requestId": "page_request_3", "kind": "answer", "reason": route.ANSWER_REASON,
                    "run": qa.run(qa.RUN_2), "questionIds": ["C_TAEO"], "reply": {"answer": "new", "ids": ["C_TAEO"]}}


@pytest.mark.parametrize(("reply", "expected"), [
    ({"answer": "new"}, {"answer": "new"}),
    ({"answer": "new", "ids": ["A"], "name": {"ko": "가", "en": "Ga"}}, {"answer": "new", "ids": ["A"], "name": {"ko": "가", "en": "Ga"}}),
    ({"answer": "same", "record_key": KEY, "states": {"A": None}}, {"answer": "same", "recordKey": KEY, "states": {"A": None}}),
    ({"answer": "not_same", "record_key": KEY, "ids": ["A"]}, {"answer": "not_same", "recordKey": KEY, "ids": ["A"]}),
    ({"answer": "new", "record_key": KEY}, {"answer": "new", "recordKey": KEY}),  # passed on, for the resolver to refuse
])
def test_the_reply_is_put_in_the_resolvers_words(reply, expected):
    assert route.store_reply(route.Step3AnswerReply(**reply)) == expected


def test_a_reply_the_resolver_does_not_take_is_refused_and_nothing_is_written(decides, monkeypatch):
    client, _ = with_episode(monkeypatch, qa.RUN_2)
    before = copy.deepcopy(client.docs)
    bad = answer_body(question_ids=["C_TAEO"], reply={"answer": "new", "record_key": KEY})
    assert status_of(route.answer_question(bad, OWNER_USER, proxied()))[0] == 409
    assert client.docs == before


@pytest.mark.parametrize("bad", [{"version": 0}, {"named": []}, {"request_id": "short"}, {"record_key": "1bad"},
                                 {"decisions": -1}])
def test_an_approval_has_the_k2_shape(bad):
    with pytest.raises(ValueError):
        approve_body(**bad)


@pytest.mark.parametrize("bad", [{"reply": {"answer": "maybe"}}, {"question_ids": []}, {"request_id": "x"}])
def test_an_answer_has_the_k2_shape(bad):
    with pytest.raises(ValueError):
        answer_body(**bad)


def test_the_store_is_made_once_on_the_servers_client(monkeypatch):
    made_on = []
    monkeypatch.setattr(route, "_store", None)
    monkeypatch.setattr(route, "_client", None)
    from app.services import firestore

    monkeypatch.setattr(firestore, "get_db", lambda: made_on.append(1) or Listing({}))
    first, second = route.get_store(), route.get_store()
    assert first is second and made_on == [1] and route.get_client() is first._client


def test_nothing_here_builds_a_request_for_a_model_or_a_picture():
    """The fill (owner decision 2026-12-19) is checked, counted and queued here; its call is the worker's."""
    import ast
    from pathlib import Path

    source = Path(route.__file__).read_text(encoding="utf-8")
    imported = {node.module for node in ast.walk(ast.parse(source)) if isinstance(node, ast.ImportFrom)}
    assert imported <= {"__future__", "typing", "fastapi", "pydantic", "app.api.deps", "app.api.rc3_access",
                        "app.api.rc3_session_ref", "app.api.rc3_spend", "app.config", "app.core", "app.services",
                        "app.services.firestore", "app.workers.tasks"}
    assert "rc3_step3_import" not in source and "rc3_step3_store_plan" not in source
    for word in ("prompt", "gemini", "openai", "image_request", "ledger"):
        assert word not in source.lower()


def test_an_approved_record_listed_through_the_store_is_what_the_planner_approved(on, monkeypatch):
    db = use(monkeypatch, approved())
    (record,) = run(route.list_records(PROJECT_ID, OWNER_USER))["records"]
    assert (record["approvedVersion"], record["pendingVersion"], record["waiting"]) == (1, None, [])
    assert record["approvedParts"] == versions.approved(db.history(), 1)["parts"]
    db2 = use(monkeypatch, made())
    (fresh,) = run(route.list_records(PROJECT_ID, OWNER_USER))["records"]
    assert fresh["approvedVersion"] is None and db2.history()["head"]["pendingVersion"] == 1


# --- after the first mutation campaign (2026-11-30): what its survivors showed untested ----------------------------


def test_rejecting_a_suggestion_through_the_route_leaves_the_field_not_known(on):
    db = on
    db.create()
    db.change(suggest("states.st_adult.eyes", "갈색 눈"), by="script:import")
    body = change_body(db, {"op": "reject", "where": "states.st_adult.eyes", "reason": "다른 인물"})
    assert run(route.change_record(body, OWNER_USER))["outcome"] == "written"
    fact = db.content()["states"][0]["appearance"]["eyes"]
    assert fact["origin"] == "unknown" and [o["kind"] for o in fact["others"]] == ["rejected"]


def test_a_design_beside_a_story_fact_through_the_route_keeps_the_story_fact(on):
    db = on
    db.create()
    db.change(state("states.st_adult.hairColour", "검은 머리"), by=MODEL)
    body = change_body(db, {"op": "override", "where": "states.st_adult.hairColour", "text": {"ko": "은발"},
                            "reason": "시리즈 설정"})
    assert run(route.change_record(body, OWNER_USER))["outcome"] == "written"
    fact = db.content()["states"][0]["appearance"]["hairColour"]
    assert (fact["origin"], fact["text"]) == ("source", {"ko": "검은 머리"})
    assert (fact["override"]["text"], fact["override"]["reason"], fact["override"]["by"]) == ({"ko": "은발"}, "시리즈 설정", OWNER)


def test_settling_two_story_statements_through_the_route(on, monkeypatch):
    db = use(monkeypatch, conflicted(root=PROJECT))
    body = change_body(db, {"op": "choose", "where": "shared.eyes", "text": {"ko": "검은색"}, "reason": "2화가 맞다"})
    assert run(route.change_record(body, OWNER_USER))["outcome"] == "written"
    fact = db.content()["shared"]["eyes"]
    assert fact["text"] == {"ko": "검은색"} and all(o["settled"] for o in fact["others"])


def test_the_page_operations_are_exactly_the_pds_own():
    assert route.PAGE_OPERATIONS == {"design", "accept", "reject", "override", "choose"}


def test_a_page_lists_at_most_two_hundred_records():
    assert route.MOST_RECORDS == 200


def test_the_module_starts_with_no_store_and_no_client():
    import subprocess
    import sys

    code = ("from app.api.routes import rc3_step3_records as r; "
            "print(r._store is None, r._client is None)")
    out = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, check=True,
                         cwd=str(__import__("pathlib").Path(route.__file__).resolve().parents[3]))
    assert out.stdout.split() == ["True", "True"]


def test_a_refusal_carries_a_code_and_a_message_for_the_proxy():
    err = route._refused("stale", "The record changed")
    assert (err.status_code, err.detail) == (409, {"code": "stale", "message": "The record changed"})
    assert route._refused("x", "y", 404).status_code == 404


def test_who_asks_without_a_name_is_refused_as_forbidden():
    with pytest.raises(HTTPException) as caught:
        route.writer(SimpleNamespace(uid=""))
    assert (caught.value.status_code, caught.value.detail["code"]) == (403, "forbidden")


def test_an_unreadable_record_says_nothing_else_about_itself(on):
    db = on
    db.create()
    db.docs[P.version_path(db.root, KEY, 1)]["doc"]["content"]["names"]["display"] = {"ko": "고쳐 쓴 이름"}
    (record,) = run(route.list_records(PROJECT_ID, OWNER_USER))["records"]
    assert record == {"recordKey": KEY, "readable": False, "changeable": False, "content": None, "approvedVersion": None,
                      "pendingVersion": None, "decisions": 0, "waiting": [], "approvedParts": []}


def test_a_record_with_a_document_out_of_place_is_unreadable(on):
    db = on
    db.create()
    db.docs[f"{P.record_path(db.root, KEY)}/versions/000009"] = copy.deepcopy(db.docs[P.version_path(db.root, KEY, 1)])
    (record,) = run(route.list_records(PROJECT_ID, OWNER_USER))["records"]
    assert (record["readable"], record["content"]) == (False, None)


def test_a_record_whose_documents_are_not_the_stores_is_unreadable_and_nothing_raises():
    read = S.RecordRead(exists=True, history=None, newer_rules=False, stored_errors=["head: not the store's"],
                        seal_errors=[], history_errors=None)
    assert route.page_record(KEY, read)["readable"] is False
    read = S.RecordRead(exists=True, history=None, newer_rules=False, stored_errors=[], seal_errors=[],
                        history_errors=None)
    assert route.page_record(KEY, read)["readable"] is False
    assert route.page_record(KEY, S.RecordRead(False, None, False, [], [], None)) is None


def test_one_record_is_read_by_an_admin_and_by_an_owner_who_may_not_change_it(on, monkeypatch):
    db = on
    db.create()
    assert run(route.read_record(PROJECT_ID, KEY, ADMIN))["record"]["recordKey"] == KEY
    monkeypatch.setattr(get_settings(), "rc3_step3_records_writers_csv", "")
    assert run(route.read_record(PROJECT_ID, KEY, OWNER_USER))["record"]["recordKey"] == KEY
    assert status_of(route.read_record(PROJECT_ID, KEY, STRANGER)) == (403, "forbidden")


def test_the_change_request_keeps_korean_as_utf_8():
    body = route.Step3ChangeRequest(project_id=PROJECT_ID, record_key=KEY, request_id="page_request_1", decisions=0,
                                    ops=[design("shared.build", "큰 키")], reason="키")
    assert "큰 키".encode("utf-8") in route.change_request(body)


def test_a_refusal_for_a_reason_in_code_is_logged(caplog):
    with caplog.at_level("ERROR", logger=route.__name__), pytest.raises(HTTPException):
        route.answered(S.StoreResult(S.REFUSED, code="STORE_WRITES", defect=True))
    assert any("STORE_WRITES" in r.getMessage() for r in caplog.records)


def _constraints(model):
    schema = model.model_json_schema()
    keep = ("minLength", "maxLength", "minimum", "maxItems", "minItems", "pattern", "default", "enum")
    out = {}
    for name, prop in schema["properties"].items():
        options = prop.get("anyOf", [prop])
        out[name] = {k: v for o in options for k, v in o.items() if k in keep} | {
            k: prop[k] for k in keep if k in prop}
    return out


def test_the_k2_request_shapes_and_their_limits():
    rk, rid = route._RECORD_KEY, route._REQUEST_ID
    assert _constraints(route.Step3ChangeRequest) == {
        "project_id": {}, "record_key": {"pattern": rk}, "request_id": {"pattern": rid}, "decisions": {"minimum": 0},
        "ops": {"minItems": 1, "maxItems": 50}, "reason": {"minLength": 1, "maxLength": 2000}}
    assert _constraints(route.Step3ApproveRequest) == {
        "project_id": {}, "record_key": {"pattern": rk}, "request_id": {"pattern": rid}, "decisions": {"minimum": 0},
        "version": {"minimum": 1}, "named": {"minItems": 1, "maxItems": 100},
        "reason": {"maxLength": 2000, "default": ""}}
    assert _constraints(route.Step3AnswerReply) == {
        "answer": {"enum": ["same", "new", "not_same"]}, "record_key": {"pattern": rk, "default": None},
        "states": {"default": None}, "ids": {"maxItems": 100, "default": None}, "name": {"default": None}}
    assert _constraints(route.Step3AnswerRequest) == {
        "project_id": {}, "request_id": {"pattern": rid}, "question_ids": {"minItems": 1, "maxItems": 100}, "reply": {},
        "run_id": {"pattern": route._RUN_ID, "default": None}}  # CD-103: the page's run


# --- after the rebuild on Store A (eb096c1b, CD-27) ------------------------------------------------------------------


def test_a_writer_the_stores_approver_list_does_not_name_is_refused_by_the_store(on, monkeypatch):
    db = on
    db.create()
    before = copy.deepcopy(db.docs)
    route_store = route._store
    monkeypatch.setattr(route, "_store", S.Rc3Step3Store(route_store._client, now=lambda: NOW, approvers=("someone_else",)))
    assert status_of(route.change_record(change_body(db, design("shared.build", "큰 키")), OWNER_USER)) == (409, "not_approver")
    assert db.docs == before


def test_the_store_is_built_with_the_servers_approver_configuration_and_never_given_approvers():
    import ast
    from pathlib import Path

    tree = ast.parse(Path(route.__file__).read_text(encoding="utf-8"))
    built = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "Rc3Step3Store"]
    assert len(built) == 1 and [k.arg for k in built[0].keywords] == [] and len(built[0].args) == 1


@pytest.mark.parametrize(("project", "code"), [(None, "no_project")])
def test_a_read_the_projects_scope_does_not_allow_is_refused_and_never_a_server_error(on, project, code):
    db = on
    db.create()
    place = SC.project_root(PROJECT_ID)
    db.docs.pop(place, None)
    status, got = status_of(route.list_records(PROJECT_ID, OWNER_USER))
    assert (status, got) == (409, code)
    assert status_of(route.read_record(PROJECT_ID, KEY, OWNER_USER))[0] == 409


def test_c2_by_is_the_sessions_and_root_the_checked_projects(on, monkeypatch):
    """C2 (M1 security review): the Store is called with ``owner:<session uid>`` and ``projects/<the checked project>``,
    whatever the request says."""
    db = on
    db.create()
    seen = {}
    real = route._store.submit

    async def spy(raw, *, root, by, **kw):
        seen.update(root=root, by=by, raw=json.loads(raw))
        return await real(raw, root=root, by=by, **kw)

    monkeypatch.setattr(route._store, "submit", spy)
    body = change_body(db, design("shared.build", "큰 키"))
    run(route.change_record(body, OWNER_USER))
    assert (seen["root"], seen["by"]) == (f"projects/{PROJECT_ID}", f"owner:{OWNER_ID}")
    assert not {"by", "root", "at", "owner_id", "session_ref"} & set(seen["raw"])


def test_an_error_of_the_store_that_names_no_refusal_is_not_hidden(on, monkeypatch):
    on.create()

    class Broken:
        async def read_record(self, root, key):
            raise ValueError("not a refusal")

    monkeypatch.setattr(route, "_store", Broken())
    with pytest.raises(ValueError, match="not a refusal"):
        run(route.read_for_page(f"projects/{PROJECT_ID}", KEY))

    class Refusing:
        async def read_record(self, root, key):
            err = ValueError("NO_PROJECT: there is no such project")
            err.code = "NO_PROJECT"
            raise err

    monkeypatch.setattr(route, "_store", Refusing())
    with pytest.raises(HTTPException) as caught:
        run(route.read_for_page(f"projects/{PROJECT_ID}", KEY))
    assert (caught.value.status_code, caught.value.detail["code"]) == (409, "no_project")
    assert isinstance(caught.value.__cause__, ValueError)


# --- review G-1..G-3 (sec-review-m1, CD-33) -------------------------------------------------------------------------


def test_an_empty_record_key_is_no_record_and_never_reaches_the_store(on, monkeypatch):
    """G-1: ``record_key=""`` is refused by the key pattern (404 ``record_unknown``); it never reaches the Store, which
    would refuse it as an address (409)."""
    on.create()
    calls = []
    real = route._store.read_record

    async def spy(root, key, **kw):
        calls.append(key)
        return await real(root, key, **kw)

    monkeypatch.setattr(route._store, "read_record", spy)
    assert status_of(route.read_record(PROJECT_ID, "", OWNER_USER)) == (404, "record_unknown")
    assert calls == []


def _refusal(call):
    with pytest.raises(HTTPException) as caught:
        run(call)
    return caught.value.status_code, caught.value.detail


def test_a_project_not_opted_in_and_a_project_one_may_not_read_get_the_same_answer(on, monkeypatch):
    """G-3: a person who owns neither project cannot tell which one is on the opt-in list."""
    on.create()
    monkeypatch.setattr(get_settings(), "rc3_step3_records_projects_csv", PROJECT_ID)
    not_mine = _refusal(route.list_records(PROJECT_ID, STRANGER))  # opted in, someone else's
    not_listed = _refusal(route.list_records("q2", STRANGER))  # not opted in
    assert not_mine == not_listed == (403, {"code": "forbidden", "message": "These records are not available to you"})
    for write in (route.change_record(change_body(on, design("shared.build", "x")), STRANGER),
                  route.approve_record(approve_body(), STRANGER, REF), route.answer_question(answer_body(), STRANGER, REF)):
        assert _refusal(write) == not_listed
    monkeypatch.setattr(get_settings(), "rc3_step3_records_projects_csv", "")
    assert _refusal(route.read_record(PROJECT_ID, KEY, OWNER_USER)) == not_listed


def test_an_access_check_error_that_is_no_refusal_is_not_hidden(on, monkeypatch):
    async def broken(project_id, user):
        raise HTTPException(status_code=503, detail={"code": "busy", "message": "x"})

    monkeypatch.setattr(route, "require_project_access", broken)
    assert status_of(route.list_records(PROJECT_ID, OWNER_USER)) == (503, "busy")


@pytest.mark.parametrize(("who", "listed"), [("stranger", True), ("owner", False)])
def test_a_refused_read_reads_nothing(on, monkeypatch, who, listed):
    """G-2: for another person's project, or a project not opted in, neither the collection listing nor the Store is
    called, and a project that is not opted in is not even looked up."""
    on.create()
    if not listed:
        monkeypatch.setattr(get_settings(), "rc3_step3_records_projects_csv", "other")
    user = STRANGER if who == "stranger" else OWNER_USER
    seen = {"keys": 0, "read": 0, "project": 0}

    async def keys(root):
        seen["keys"] += 1
        return [], False

    async def read(root, key, **kw):
        seen["read"] += 1

    class CountingProjects(Projects):
        async def get_project(self, project_id):
            seen["project"] += 1
            return await super().get_project(project_id)

    monkeypatch.setattr(route, "record_keys", keys)
    monkeypatch.setattr(route._store, "read_record", read)
    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: CountingProjects())
    assert status_of(route.list_records(PROJECT_ID, user)) == (403, "forbidden")
    assert status_of(route.read_record(PROJECT_ID, KEY, user)) == (403, "forbidden")
    assert (seen["keys"], seen["read"]) == (0, 0)
    if not listed:
        assert seen["project"] == 0
