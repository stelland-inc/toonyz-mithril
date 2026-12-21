"""C-12 (S3-202): ``GET /rc4-sheet-looks`` (``app/api/routes/rc4_sheet_looks.py``), the looks the RC3 sheets step draws
character sheets from.

Before any read, in this order: C-12's switch (404), the Step 3 records switch with the foundation switch (404), the
opt-in list (the frozen evidence project never), then the person (owner or admin); a project not opted in and a person
without access get one answer (403 ``forbidden``). Then the run's ID's shape; then the reads, through C-07's gated
package reader. It writes nothing and calls no model. The records are QA-S1 episode 1's, made through the real store
(``tests.test_rc4_sheet_from_record``). Offline and $0.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import rc3_access
from app.api.routes import rc4_sheet_looks as route
from app.config import get_settings
from app.core import rc4_sheet_from_record as S
from tests.test_rc3_step3_store_plan import OWNER_ID
from tests.test_rc4_sheet_from_record import HAYUN, Runs, open_gate

PROJECT_ID = "p1"
FROZEN = "IvPqLgt2BOLTYtxQHMAu"
OWNER_USER = SimpleNamespace(uid=OWNER_ID, role="user")
STRANGER = SimpleNamespace(uid="u9", role="user")
ADMIN = SimpleNamespace(uid="admin1", role="admin")


def run(coroutine):
    return asyncio.run(coroutine)


class Projects:
    """The project documents the access rule reads: ``p1`` and the frozen project, both the owner's."""

    async def get_project(self, project_id):
        return {"ownerId": OWNER_ID} if project_id in (PROJECT_ID, FROZEN) else None


class Credits:
    async def is_admin(self, uid):
        return uid == ADMIN.uid


@pytest.fixture
def gate(monkeypatch):
    """Every switch on, ``p1`` (and the frozen project) on the opt-in list, the owner known, the reads recorded."""
    seen = open_gate(monkeypatch, projects=f"{PROJECT_ID}, other, {FROZEN}")
    monkeypatch.setattr(get_settings(), "rc4_sheet_from_record_enabled", True)
    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: Projects())
    from app.services import credits

    monkeypatch.setattr(credits, "get_credits_service", lambda: Credits())
    runs = Runs()
    monkeypatch.setattr(route, "runs", lambda: runs)
    return SimpleNamespace(seen=seen, runs=runs)


def status_of(call):
    with pytest.raises(HTTPException) as caught:
        run(call)
    return caught.value.status_code, caught.value.detail["code"]


def nothing_read(g):
    return g.runs.calls == [] and g.seen["texts"] == [] and "roots" not in g.seen


def test_the_owner_gets_each_approved_look_and_why_the_others_have_none(gate):
    out = run(route.read_sheet_looks(PROJECT_ID, "run_0001", OWNER_USER))
    assert tuple(out) == S.ANSWER_KEYS and out["refused"] is None
    assert out["looks"]["C_HAYUN"]["text"] == HAYUN
    assert {f["reason"] for f in out["fallback"]} == {S.NOT_APPROVED}
    assert gate.runs.calls == [("run", PROJECT_ID, "run_0001"), ("identity", PROJECT_ID)]


def test_an_admin_may_read(gate):
    assert run(route.read_sheet_looks(PROJECT_ID, "run_0001", ADMIN))["looks"]["C_HAYUN"]["text"] == HAYUN


def test_off_it_answers_404_before_anything_is_read_even_with_every_other_switch_on(gate, monkeypatch):
    monkeypatch.setattr(get_settings(), "rc4_sheet_from_record_enabled", False)
    assert status_of(route.read_sheet_looks(PROJECT_ID, "run_0001", OWNER_USER)) == (404, "sheet_from_record_disabled")
    assert nothing_read(gate)


@pytest.mark.parametrize("switch", ["rc3_step3_records_enabled", "rc3_step3_foundation_enabled"])
def test_without_the_step3_records_switches_it_answers_404_before_anything_is_read(gate, monkeypatch, switch):
    monkeypatch.setattr(get_settings(), switch, False)
    assert status_of(route.read_sheet_looks(PROJECT_ID, "run_0001", OWNER_USER)) == (404, "step3_records_disabled")
    assert nothing_read(gate)


@pytest.mark.parametrize("project_id,user", [
    ("not_opted_in", OWNER_USER),  # not on the list
    (FROZEN, OWNER_USER),  # on the list, but the frozen evidence project never is
    (PROJECT_ID, STRANGER),  # opted in, but not this person's
])
def test_a_project_not_opted_in_and_a_stranger_get_one_answer_and_nothing_is_read(gate, project_id, user):
    assert status_of(route.read_sheet_looks(project_id, "run_0001", user)) == (403, "forbidden")
    assert nothing_read(gate)


def test_the_opt_in_list_is_asked_before_the_project_is_read(gate, monkeypatch):
    asked = []

    class Watched(Projects):
        async def get_project(self, project_id):
            asked.append(project_id)
            return await super().get_project(project_id)

    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: Watched())
    status_of(route.read_sheet_looks("not_opted_in", "run_0001", OWNER_USER))
    assert asked == []
    run(route.read_sheet_looks(PROJECT_ID, "run_0001", OWNER_USER))
    assert asked == [PROJECT_ID]


def test_a_missing_project_opted_in_gets_the_stranger_s_answer(gate, monkeypatch):
    monkeypatch.setattr(get_settings(), "rc3_step3_records_projects_csv", "p1, gone")
    assert status_of(route.read_sheet_looks("gone", "run_0001", OWNER_USER)) == (403, "forbidden")
    assert nothing_read(gate)


@pytest.mark.parametrize("run_id", ["", "../x", "a/b", "x" * 129, "run 1"])
def test_a_run_id_of_another_shape_is_unknown_and_nothing_is_read(gate, run_id):
    assert status_of(route.read_sheet_looks(PROJECT_ID, run_id, OWNER_USER)) == (404, "run_unknown")
    assert nothing_read(gate)


def test_a_failing_read_answers_no_look_never_an_error(gate, monkeypatch):
    gate.runs.broken = True
    out = run(route.read_sheet_looks(PROJECT_ID, "run_0001", OWNER_USER))
    assert out == S.answer(refused=S.IDENTITY_UNREADABLE)


def test_the_route_is_mounted_behind_the_rc3_gate_and_reads_only():
    from app.api.rc3_gate import RC3_ROUTERS

    assert route.router in RC3_ROUTERS
    assert [(sorted(r.methods), r.path) for r in route.router.routes] == [(["GET"], "/rc4-sheet-looks")]


def test_the_page_reads_the_switch_only_with_the_step3_records_switches(monkeypatch):
    from app.api.routes import rc3_approvals

    settings = get_settings()
    for foundation in (False, True):
        for records_on in (False, True):
            for own in (False, True):
                monkeypatch.setattr(settings, "rc3_step3_foundation_enabled", foundation)
                monkeypatch.setattr(settings, "rc3_step3_records_enabled", records_on)
                monkeypatch.setattr(settings, "rc4_sheet_from_record_enabled", own)
                config = run(rc3_approvals.rc3_config(OWNER_USER))
                assert config["sheetFromRecord"] is (foundation and records_on and own)


@pytest.mark.parametrize("rc3_on", [False, True])
def test_mounted_it_answers_404_while_rc3_is_off_and_asks_who_is_there_while_it_is_on(monkeypatch, rc3_on):
    """The RC3 router gate (#991) before anything of C-12's: off, 404 before the sign-in check; on, the sign-in check
    runs (no credentials here: refused, never 404). ``tests/test_rc3_gate.py::test_every_rc3_route_is_gated`` cannot see
    included routes on this FastAPI (it fails on the base 07cb912d1 too); this checks C-12's route through a request."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api import deps
    from app.api.rc3_gate import include_rc3_routers

    monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(rc3_enabled=rc3_on))
    app = FastAPI()
    include_rc3_routers(app)
    res = TestClient(app).get("/api/v1/rc4-sheet-looks", params={"project_id": PROJECT_ID, "run_id": "run_0001"})
    assert (res.status_code == 404) is (not rc3_on), res.status_code
    if rc3_on:
        assert res.status_code in (401, 403)


@pytest.mark.parametrize("call,detail", [
    ("off", {"code": "sheet_from_record_disabled", "message": "Sheets from records are off for this deployment"}),
    ("records_off", {"code": "step3_records_disabled", "message": "Step 3 records are off for this deployment"}),
    ("not_opted_in", {"code": "forbidden", "message": "These records are not available to you"}),
    ("stranger", {"code": "forbidden", "message": "These records are not available to you"}),
    ("bad_run", {"code": "run_unknown", "message": "There is no such script"}),
])
def test_each_refusal_says_what_it_is_in_the_route_s_own_words(gate, monkeypatch, call, detail):
    """The access rule's own 403 (its own words) becomes the route's one answer, so the answer never tells a stranger
    apart from a project that is not opted in."""
    settings = get_settings()
    project, user, run_id = PROJECT_ID, OWNER_USER, "run_0001"
    if call == "off":
        monkeypatch.setattr(settings, "rc4_sheet_from_record_enabled", False)
    elif call == "records_off":
        monkeypatch.setattr(settings, "rc3_step3_records_enabled", False)
    elif call == "not_opted_in":
        project = "not_opted_in"
    elif call == "stranger":
        user = STRANGER
    else:
        run_id = "../x"
    with pytest.raises(HTTPException) as caught:
        run(route.read_sheet_looks(project, run_id, user))
    assert caught.value.detail == detail


@pytest.mark.parametrize("code", [401, 404, 500])
def test_any_other_refusal_of_the_access_rule_is_passed_on_unchanged(gate, monkeypatch, code):
    refusal = HTTPException(status_code=code, detail={"code": "own", "message": "the rule's"})

    async def refuse(project_id, user):
        raise refusal

    monkeypatch.setattr(route, "require_project_access", refuse)
    with pytest.raises(HTTPException) as caught:
        run(route.read_sheet_looks(PROJECT_ID, "run_0001", OWNER_USER))
    assert caught.value is refusal
    assert nothing_read(gate)


def test_the_reads_go_to_the_server_s_run_service_and_the_route_is_tagged(monkeypatch):
    from app.services import firestore

    service = object()
    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: service)
    assert route.runs() is service
    assert route.router.prefix == "/rc4-sheet-looks" and route.router.tags == ["rc4-sheet-looks"]
