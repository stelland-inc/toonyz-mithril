"""S3-207 (G-03): the cast side by side, the route that says which characters share which scenes
(``GET /rc3-step3-records/cast`` in ``app/api/routes/rc3_step3_records.py``).

The page compares the characters' looks itself (``src/components/Mithril/Rc3Script/utils/step3Cast.ts``); this route only
gives it each scene's cast, by record key and the version (state) the scene's IDs stand for. It reads the episode's links
through the one gated entry point that reads them, the K-3 package (``rc3_step3_package.build_for_episode``), from the
script of the run the page shows. Before any read: the switch, the opt-in list (Question C, the frozen evidence project
never), then the person (owner or admin), as every other read route of the page. It writes nothing and calls no model.

The records and links are QA-S1 episode 1's first run, made through the real store (``tests.test_rc3_step3_package``).
"""

from __future__ import annotations

import asyncio
import copy
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import rc3_access
from app.api.routes import rc3_step3_records as route
from app.config import get_settings
from app.core import rc3_step3_package as K
from app.core import rc3_step3_store_plan as P
from tests.test_rc3_step3_package import Episode, design, scene
from tests.test_rc3_step3_store_plan import OWNER_ID

PROJECT_ID = "p1"
FROZEN = "IvPqLgt2BOLTYtxQHMAu"
RUN_ID = "run_0001"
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


class Reads:
    """Every read the route can make after its checks: the run, and the package's read of the store."""

    def __init__(self, runs):
        self.runs, self.calls = runs, []

    async def read_run(self, project_id, run_id):
        self.calls.append(("run", project_id, run_id))
        return copy.deepcopy(self.runs.get((project_id, run_id)))


SCRIPT = {"scenes": [scene("S01_SCHOOL", "C_HAYUN", "C_MIRA"), scene("S02_HOME", "C_MIRA"),
                     scene("S03_STATION", "C_DOGYEOM", "C_HAYUN", "C_NOBODY"), scene("S04_EMPTY")]}


@pytest.fixture
def ep(monkeypatch):
    """Both switches on, ``p1`` opted in, its owner known, the route's store the episode's, and one run with a script."""
    settings = get_settings()
    monkeypatch.setattr(settings, "rc3_step3_foundation_enabled", True)
    monkeypatch.setattr(settings, "rc3_step3_records_enabled", True)
    monkeypatch.setattr(settings, "rc3_step3_records_projects_csv", f"{PROJECT_ID}, other, {FROZEN}")
    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: Projects())
    from app.services import credits

    monkeypatch.setattr(credits, "get_credits_service", lambda: Credits())
    e = Episode()
    e.change("C_HAYUN", design("shared.build", "큰 키"))
    e.approve("C_HAYUN")  # one approved record, two that are not: the cast names both kinds
    monkeypatch.setattr(route, "_store", e.store)
    monkeypatch.setattr(route, "_client", e.client)
    e.reads = Reads({(PROJECT_ID, RUN_ID): {"script": copy.deepcopy(SCRIPT), "status": "completed"}})
    monkeypatch.setattr(route, "read_run", e.reads.read_run)
    e.package_reads = []
    real = e.store.read_for_package

    async def read_for_package(root):
        e.package_reads.append(root)
        return await real(root)

    monkeypatch.setattr(e.store, "read_for_package", read_for_package)
    return e


def status_of(call):
    with pytest.raises(HTTPException) as caught:
        run(call)
    return caught.value.status_code, caught.value.detail["code"]


def nothing_read(e):
    return e.reads.calls == [] and e.package_reads == []


# --- what it answers -------------------------------------------------------------------------------------------------


def test_each_scene_lists_its_cast_by_record_and_version_in_the_scripts_order(ep):
    answer = run(route.read_cast(PROJECT_ID, RUN_ID, OWNER_USER))
    hayun, mira, dogyeom = ep.key("C_HAYUN"), ep.key("C_MIRA"), ep.key("C_DOGYEOM")
    assert answer == {"scenes": [
        {"sceneId": "S01_SCHOOL", "number": 1, "cast": [
            {"recordKey": hayun, "stateKeys": [ep.age("C_HAYUN")]}, {"recordKey": mira, "stateKeys": [ep.age("C_MIRA")]}]},
        {"sceneId": "S02_HOME", "number": 2, "cast": [{"recordKey": mira, "stateKeys": [ep.age("C_MIRA")]}]},
        # An ID no link holds is left out: the page never shows a raw ID, and a person without a record has no card.
        {"sceneId": "S03_STATION", "number": 3, "cast": [
            {"recordKey": dogyeom, "stateKeys": [ep.age("C_DOGYEOM")]}, {"recordKey": hayun, "stateKeys": [ep.age("C_HAYUN")]}]},
        {"sceneId": "S04_EMPTY", "number": 4, "cast": []},
    ]}
    assert ep.reads.calls == [("run", PROJECT_ID, RUN_ID)] and ep.package_reads == [f"projects/{PROJECT_ID}"]


def test_the_cast_is_the_packages_own_reading_of_the_links(ep):
    """The route adds nothing of its own: each scene's records are the K-3 package's cast, built from the same read."""
    package = K.build(ep.read(), episode=PROJECT_ID, script=SCRIPT, paragraphs=[])
    assert route.cast_of(package) == run(route.read_cast(PROJECT_ID, RUN_ID, OWNER_USER))["scenes"]
    for got, (scene_id, built) in zip(route.cast_of(package), package["scenes"].items(), strict=True):
        assert got["sceneId"] == scene_id
        assert [m["recordKey"] for m in got["cast"]] == [m["recordKey"] for m in built["cast"] if m["recordKey"]]


def test_a_person_named_by_two_ids_of_two_versions_in_one_scene_carries_both_versions():
    package = {"lookup": {"A": {"recordKey": "r1", "stateKey": "st_b"}, "B": {"recordKey": "r1", "stateKey": "st_a"},
                          "C": {"recordKey": "r2", "stateKey": None}},
               "scenes": {"S1": {"cast": [{"recordKey": "r1", "ids": ["A", "B", "A"]}, {"recordKey": "r2", "ids": ["C"]},
                                          {"recordKey": None, "ids": ["Z"]}]}}}
    assert route.cast_of(package) == [{"sceneId": "S1", "number": 1, "cast": [
        {"recordKey": "r1", "stateKeys": ["st_a", "st_b"]}, {"recordKey": "r2", "stateKeys": []}]}]


def test_an_id_the_lookup_does_not_hold_gives_no_version_and_never_fails():
    package = {"lookup": {"A": {"recordKey": "r1", "stateKey": "st_a"}},
               "scenes": {"S1": {"cast": [{"recordKey": "r1", "ids": ["Q", "A"]}]}}}
    assert route.cast_of(package) == [{"sceneId": "S1", "number": 1, "cast": [{"recordKey": "r1", "stateKeys": ["st_a"]}]}]


def test_a_member_without_an_id_of_the_lookup_has_no_version():
    """A member who appears by a paragraph (``appearsIn``) has no ID: it is in the cast with no version."""
    package = {"lookup": {}, "scenes": {"S1": {"cast": [{"recordKey": "r9", "ids": []}]}}}
    assert route.cast_of(package) == [{"sceneId": "S1", "number": 1, "cast": [{"recordKey": "r9", "stateKeys": []}]}]


def test_it_writes_nothing_and_an_admin_may_read_it_too(ep):
    docs = copy.deepcopy(ep.client.docs)
    assert run(route.read_cast(PROJECT_ID, RUN_ID, ADMIN))["scenes"][0]["cast"]
    assert ep.client.docs == docs


def test_the_route_is_a_get_behind_the_rc3_gate():
    from app.api import rc3_gate

    assert route.router in rc3_gate.RC3_ROUTERS
    assert ("/rc3-step3-records/cast", ("GET",)) in {(r.path, tuple(sorted(r.methods))) for r in route.router.routes}


# --- refusals: nothing is read ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("which", ["rc3_step3_foundation_enabled", "rc3_step3_records_enabled"])
def test_with_a_switch_off_it_is_not_found_and_nothing_is_read(ep, monkeypatch, which):
    monkeypatch.setattr(get_settings(), which, False)
    assert status_of(route.read_cast(PROJECT_ID, RUN_ID, OWNER_USER)) == (404, "step3_records_disabled")
    assert nothing_read(ep)


def test_a_project_not_opted_in_is_refused_before_any_read(ep, monkeypatch):
    monkeypatch.setattr(get_settings(), "rc3_step3_records_projects_csv", "other")
    assert status_of(route.read_cast(PROJECT_ID, RUN_ID, OWNER_USER)) == (403, "forbidden")
    assert nothing_read(ep)


def test_the_frozen_evidence_project_is_refused_even_when_listed(ep):
    assert status_of(route.read_cast(FROZEN, RUN_ID, OWNER_USER)) == (403, "forbidden")
    assert nothing_read(ep)


@pytest.mark.parametrize("user", [STRANGER, SimpleNamespace(uid="", role="user"), SimpleNamespace(uid=None, role="admin")])
def test_a_person_who_neither_owns_the_project_nor_is_an_admin_is_refused_before_any_read(ep, user):
    assert status_of(route.read_cast(PROJECT_ID, RUN_ID, user)) == (403, "forbidden")
    assert nothing_read(ep)


def test_a_project_that_does_not_exist_is_refused_like_one_without_access(ep, monkeypatch):
    monkeypatch.setattr(get_settings(), "rc3_step3_records_projects_csv", "p2")
    assert status_of(route.read_cast("p2", RUN_ID, OWNER_USER)) == (403, "forbidden")
    assert nothing_read(ep)


def test_an_outsider_with_a_malformed_run_id_is_refused_as_an_outsider_and_nothing_is_read(ep):
    """S207-R-L6: the person is asked before the run ID is even looked at, so an outsider learns nothing from it."""
    for run_id in ("a/b", "", None):
        assert status_of(route.read_cast(PROJECT_ID, run_id, STRANGER)) == (403, "forbidden")
    assert nothing_read(ep)


def test_the_person_is_asked_before_the_run_is_read(ep, monkeypatch):
    order = []

    async def access(project_id, user):
        order.append("access")

    async def read_run(project_id, run_id):
        order.append("run")
        return {"script": SCRIPT}

    monkeypatch.setattr(route, "require_project_access", access)
    monkeypatch.setattr(route, "read_run", read_run)
    run(route.read_cast(PROJECT_ID, RUN_ID, OWNER_USER))
    assert order == ["access", "run"]


@pytest.mark.parametrize("run_id", ["", "a/b", "../x", "x" * 129, "a b", None])
def test_a_run_id_that_is_not_one_is_refused_and_no_run_is_read(ep, run_id):
    assert status_of(route.read_cast(PROJECT_ID, run_id, OWNER_USER)) == (404, "run_unknown")
    assert nothing_read(ep)


@pytest.mark.parametrize("stored", [None, {}, {"script": None}, {"script": "text"}, {"script": []}])
def test_a_run_with_no_script_is_refused_and_the_records_are_not_read(ep, stored):
    ep.reads.runs = {(PROJECT_ID, RUN_ID): stored} if stored is not None else {}
    assert status_of(route.read_cast(PROJECT_ID, RUN_ID, OWNER_USER)) == (404, "run_unknown")
    assert ep.reads.calls == [("run", PROJECT_ID, RUN_ID)] and ep.package_reads == []


def test_a_script_the_package_cannot_read_is_a_refusal_the_page_words(ep):
    ep.reads.runs = {(PROJECT_ID, RUN_ID): {"script": {"scenes": [scene("S1"), scene("S1")]}}}
    assert status_of(route.read_cast(PROJECT_ID, RUN_ID, OWNER_USER)) == (409, "script_unreadable")


def test_a_refusal_of_the_store_is_a_refusal_the_page_words(ep, monkeypatch):
    async def refused(root):
        raise P.PlanError("SCOPE_MOVED", "the records moved")

    monkeypatch.setattr(ep.store, "read_for_package", refused)
    assert status_of(route.read_cast(PROJECT_ID, RUN_ID, OWNER_USER)) == (409, "scope_moved")


def test_the_packages_own_gate_refusals_keep_the_routes_answers(ep, monkeypatch):
    """The package asks the switch and the opt-in again with the server's settings; if they changed between the route's
    check and its own, its refusal is the route's answer, never a server error."""
    for code, expected in ((K.OFF, (404, "step3_records_disabled")), (K.NOT_OPTED_IN, (403, "forbidden"))):
        async def gate(*args, _code=code, **kwargs):
            raise K.PackageError(_code, "refused")

        monkeypatch.setattr(K, "build_for_episode", gate)
        assert status_of(route.read_cast(PROJECT_ID, RUN_ID, OWNER_USER)) == expected


def test_any_other_error_is_not_hidden(ep, monkeypatch):
    async def broken(root):
        raise ValueError("no code")

    monkeypatch.setattr(ep.store, "read_for_package", broken)
    with pytest.raises(ValueError):
        run(route.read_cast(PROJECT_ID, RUN_ID, OWNER_USER))


def test_the_route_reads_the_package_through_its_entry_point_only_and_with_the_servers_settings(ep, monkeypatch):
    seen = []
    real = K.build_for_episode

    async def entry(store, root, **kwargs):
        seen.append((store, root, sorted(kwargs)))
        return await real(store, root, **kwargs)

    monkeypatch.setattr(K, "build_for_episode", entry)
    run(route.read_cast(PROJECT_ID, RUN_ID, OWNER_USER))
    assert seen == [(ep.store, f"projects/{PROJECT_ID}", ["paragraphs", "script"])]
    source = route.__file__ and open(route.__file__, encoding="utf-8").read()
    assert "read_for_package" not in source and "rc3_step3_package.build(" not in source


def test_the_run_is_the_projects_own_read_from_the_run_service(monkeypatch):
    from app.services import firestore

    calls = []

    class Runs:
        async def get_run(self, project_id, run_id):
            calls.append((project_id, run_id))
            return {"script": SCRIPT} if (project_id, run_id) == (PROJECT_ID, RUN_ID) else None

    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: Runs())
    assert run(route.read_run(PROJECT_ID, RUN_ID)) == {"script": SCRIPT}
    assert run(route.read_run("p2", RUN_ID)) is None
    assert calls == [(PROJECT_ID, RUN_ID), ("p2", RUN_ID)]


def message_of(call):
    with pytest.raises(HTTPException) as caught:
        run(call)
    return caught.value.detail["message"]


def test_each_refusal_says_in_plain_words_what_is_refused(ep, monkeypatch):
    """The proxy passes the message on as the answer's ``error``; it names no ID and no rule."""
    assert message_of(route.read_cast(PROJECT_ID, "a/b", OWNER_USER)) == "There is no such script"
    ep.reads.runs = {}
    assert message_of(route.read_cast(PROJECT_ID, RUN_ID, OWNER_USER)) == "There is no such script"
    ep.reads.runs = {(PROJECT_ID, RUN_ID): {"script": {"scenes": [scene("S1"), scene("S1")]}}}
    assert message_of(route.read_cast(PROJECT_ID, RUN_ID, OWNER_USER)) == "The scenes of this script cannot be read"
    ep.reads.runs = {(PROJECT_ID, RUN_ID): {"script": SCRIPT}}

    async def refused(root):
        raise P.PlanError("SCOPE_MOVED", "the records moved")

    monkeypatch.setattr(ep.store, "read_for_package", refused)
    assert message_of(route.read_cast(PROJECT_ID, RUN_ID, OWNER_USER)) == "These records cannot be read here"

    async def off(*args, **kwargs):
        raise K.PackageError(K.OFF, "refused")

    monkeypatch.setattr(K, "build_for_episode", off)
    assert message_of(route.read_cast(PROJECT_ID, RUN_ID, OWNER_USER)) == "Step 3 records are off for this deployment"
