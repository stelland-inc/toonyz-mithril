"""Phase 0 P0C-SW-1 (SR-26 class): the blocking plan reads the Background Bible rooms of the series the project points at.

``GET /rc3-blocking`` checked the project only (``require_project_decider``: an admin by the proxy's role, or the
project's owner), and ``bible_rooms`` then read the project's ``seriesId`` and loaded that series' rooms into the plan.
The project's owner can set ``seriesId``, so owning the project gave another owner's series rooms. Now the route also
checks the stored series (``require_series_of_project_access``: the series' owner or an admin by ``mithrilUsers``; no
series, no series check), and ``bible_rooms`` compares the link it reads with the one checked (P0-4i, SR-30); a changed
link is the series' shared 403 (``SeriesCheckedRoute``). Offline and $0: every store is an in-memory stand-in."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import app.api.rc3_access as access
import app.services.firestore as fs
import app.services.rc3_background_bible as bible
from app.api import deps
from app.api.routes import rc3_blocking as route
from app.core import rc3_blocking as core
from app.core.series_link import SeriesLinkChanged, bind_checked_series
from app.services.rc3_blocking import bible_rooms

OWNER = SimpleNamespace(uid="u1", role=None, name=None, email=None)
STRANGER = SimpleNamespace(uid="u3", role="user", name=None, email=None)
ADMIN = SimpleNamespace(uid="a1", role="admin", name=None, email=None)  # an admin by the proxy and by mithrilUsers
FORGED = SimpleNamespace(uid="u9", role="admin", name=None, email=None)  # the proxy says admin; mithrilUsers does not
ADMINS = {"a1"}
SERIES = {"s-own": "u1", "s-own2": "u1", "s-theirs": "u2", "s-ownerless": None}
PROJECTS = {
    "solo": {"ownerId": "u1"},
    "empty-link": {"ownerId": "u1", "seriesId": ""},  # an empty link is no series
    "own-series": {"ownerId": "u1", "seriesId": "s-own"},
    "foreign-series": {"ownerId": "u1", "seriesId": "s-theirs"},  # u1's project pointed at u2's series
    "ownerless-series": {"ownerId": "u1", "seriesId": "s-ownerless"},
    "missing-series": {"ownerId": "u1", "seriesId": "s-gone"},
    "bad-series": {"ownerId": "u1", "seriesId": "a/b"},
    "odd-series": {"ownerId": "u1", "seriesId": 7},
}
SERIES_FORBIDDEN = {"code": "forbidden", "message": "Only the series' owner or an admin can do this"}
PROJECT_FORBIDDEN = {"code": "forbidden", "message": "Only the project's owner or an admin can make this decision"}
ROOMS = {"L_ROOM": {"envId": "e", "roomId": "r", "zones": ["z1"]}}


class Store:
    """The project, series and run store, with every read recorded; ``mithrilUsers`` is ``ADMINS``."""

    def __init__(self):
        self.projects = {k: dict(v) for k, v in PROJECTS.items()}
        self.reads: list[tuple[str, object]] = []
        self.fail: set[str] = set()

    async def get_project(self, project_id):
        self.reads.append(("project", project_id))
        if "project" in self.fail:
            raise RuntimeError("project read failed")
        project = self.projects.get(project_id)
        return dict(project) if project is not None else None

    async def series_owner(self, series_id):
        self.reads.append(("series", series_id))
        if "series" in self.fail:
            raise RuntimeError("series read failed")
        return SERIES.get(series_id) if isinstance(series_id, str) else None

    async def get_direction(self, project_id, run_id, direction_id):
        self.reads.append(("direction", project_id))
        return {"sceneGraphs": {}} if direction_id == "d1" else None

    async def get_run(self, project_id, run_id):
        self.reads.append(("run", project_id))
        return {"script": {"scenes": []}}


@pytest.fixture
def env(monkeypatch):
    """The route on the recording store; the Bible's rooms recorded by root; the plan echoes the rooms it was given."""
    store = Store()
    roots: list[str] = []

    class Bible:
        def __init__(self, db):
            assert db == "db"

        async def rooms_by_place(self, root):
            roots.append(root)
            return ROOMS

    async def is_admin(uid):
        return uid in ADMINS

    import app.services.credits as credits

    monkeypatch.setattr(credits, "get_credits_service", lambda: SimpleNamespace(is_admin=is_admin))
    monkeypatch.setattr(access, "get_rc3_run_service", lambda: store)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: store)
    monkeypatch.setattr(fs, "get_db", lambda: "db")
    monkeypatch.setattr(bible, "BibleStore", Bible)
    monkeypatch.setattr(core, "plan", lambda direction, script, rooms: {"scenes": [], "rooms": rooms})
    return SimpleNamespace(store=store, roots=roots)


async def _attempt(call):
    """Run in its own task (as a request is), so what the check records does not outlive it; the outcome."""
    try:
        return await asyncio.create_task(call)
    except Exception as exc:  # noqa: BLE001 - the outcome is examined by the test
        return exc


def _get(project_id, user):
    return route.get_rc3_blocking(project_id, "r1", "d1", user)


def _series_reads(store):
    return [v for kind, v in store.reads if kind == "series"]


# --- the series check ---------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_owner_of_the_project_and_its_series_gets_the_plan_with_the_series_rooms(env):
    plan = await _attempt(_get("own-series", OWNER))
    assert plan == {"scenes": [], "rooms": ROOMS}
    assert env.roots == ["series/s-own"]
    assert _series_reads(env.store) == ["s-own"]


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", ["foreign-series", "ownerless-series", "missing-series", "bad-series",
                                        "odd-series"],
                         ids=["foreign", "ownerless", "missing", "malformed", "not-a-string"])
async def test_a_project_naming_a_series_that_is_not_the_callers_is_refused_before_any_read(env, project_id):
    outcome = await _attempt(_get(project_id, OWNER))
    assert isinstance(outcome, HTTPException), outcome
    assert (outcome.status_code, outcome.detail) == (403, SERIES_FORBIDDEN)
    assert env.roots == []  # no Bible read
    assert [kind for kind, _ in env.store.reads if kind in ("direction", "run")] == []  # nor the direction or run


@pytest.mark.asyncio
async def test_a_forged_admin_role_passes_the_project_rule_but_not_another_users_series(env):
    outcome = await _attempt(_get("foreign-series", FORGED))
    assert isinstance(outcome, HTTPException) and outcome.detail == SERIES_FORBIDDEN
    assert env.roots == []


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id, root", [("foreign-series", "series/s-theirs"), ("own-series", "series/s-own"),
                                              ("solo", "projects/solo")])
async def test_an_admin_passes(env, project_id, root):
    plan = await _attempt(_get(project_id, ADMIN))
    assert plan == {"scenes": [], "rooms": ROOMS}
    assert env.roots == [root]


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", ["solo", "empty-link"])
async def test_a_project_with_no_series_gets_its_own_rooms_and_no_series_is_read(env, project_id):
    plan = await _attempt(_get(project_id, OWNER))
    assert plan == {"scenes": [], "rooms": ROOMS}
    assert env.roots == [f"projects/{project_id}"]
    assert _series_reads(env.store) == []


@pytest.mark.asyncio
async def test_a_stranger_is_still_refused_by_the_project_rule_first(env):
    outcome = await _attempt(_get("own-series", STRANGER))
    assert isinstance(outcome, HTTPException)
    assert (outcome.status_code, outcome.detail) == (403, PROJECT_FORBIDDEN)
    assert _series_reads(env.store) == [] and env.roots == []


@pytest.mark.asyncio
@pytest.mark.parametrize("failing", ["project", "series"])
async def test_a_failed_read_in_the_series_check_is_an_error_never_access(env, failing):
    env.store.fail.add(failing)
    # An admin by role passes the project rule without a read, so the series check's own project read is the one
    # that fails when "project" fails.
    outcome = await _attempt(_get("foreign-series", ADMIN))
    assert isinstance(outcome, RuntimeError), outcome
    assert env.roots == []


@pytest.mark.asyncio
async def test_a_missing_direction_is_still_404_after_both_checks(env):
    outcome = await _attempt(route.get_rc3_blocking("own-series", "r1", "d9", OWNER))
    assert isinstance(outcome, HTTPException) and outcome.status_code == 404
    assert env.roots == []


# --- P0-4i: the series window now covers the Bible room read --------------------------------------------------------


def _flip_after_check(monkeypatch, store, project_id, new_series):
    """Right after the route's series check, a concurrent write moves the project to ``new_series`` (None: out of its
    series)."""
    real = access._require_stored_series_access

    async def checked_then_moved(*args, **kwargs):
        await real(*args, **kwargs)
        project = store.projects[project_id]
        project.pop("seriesId", None)
        if new_series:
            project["seriesId"] = new_series

    monkeypatch.setattr(access, "_require_stored_series_access", checked_then_moved)


MOVES = [("own-series", "s-theirs"), ("solo", "s-theirs"), ("own-series", "s-own2"), ("own-series", None)]


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id, new_series", MOVES, ids=["own-to-theirs", "solo-to-theirs", "own-to-own2",
                                                               "own-to-none"])
async def test_a_series_link_changed_after_the_check_is_refused_before_the_bible_is_read(
        env, monkeypatch, project_id, new_series):
    _flip_after_check(monkeypatch, env.store, project_id, new_series)
    outcome = await _attempt(_get(project_id, OWNER))
    assert isinstance(outcome, SeriesLinkChanged), outcome
    assert outcome.project_id == project_id
    assert env.roots == []


def _client():
    application = FastAPI()
    application.include_router(route.router)
    application.dependency_overrides[deps.get_current_user] = lambda: deps.CurrentUser(uid="u1", role=None)
    return TestClient(application, raise_server_exceptions=False)


def test_over_http_a_changed_link_is_the_series_shared_403(env, monkeypatch):
    _flip_after_check(monkeypatch, env.store, "own-series", "s-theirs")
    response = _client().get("/rc3-blocking", params={"project_id": "own-series", "run_id": "r1", "direction_id": "d1"})
    assert (response.status_code, response.json().get("detail")) == (403, SERIES_FORBIDDEN)
    assert env.roots == []


@pytest.mark.parametrize("project_id, status", [("own-series", 200), ("solo", 200), ("foreign-series", 403)])
def test_over_http_the_series_check_answers_as_the_helper_does(env, project_id, status):
    response = _client().get("/rc3-blocking", params={"project_id": project_id, "run_id": "r1", "direction_id": "d1"})
    assert response.status_code == status
    if status == 403:
        assert response.json()["detail"] == SERIES_FORBIDDEN and env.roots == []
    else:
        assert response.json() == {"scenes": [], "rooms": ROOMS}


def test_mounted_as_the_api_mounts_it_a_changed_link_is_still_the_series_shared_403(env, monkeypatch):
    """Through ``include_rc3_routers`` (the /api/v1 prefix and the kill-switch dependency), as the API serves it."""
    from app.api.rc3_gate import include_rc3_routers

    monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(rc3_enabled=True))
    application = FastAPI()
    include_rc3_routers(application)
    application.dependency_overrides[deps.get_current_user] = lambda: deps.CurrentUser(uid="u1", role=None)
    client = TestClient(application, raise_server_exceptions=False)
    params = {"project_id": "own-series", "run_id": "r1", "direction_id": "d1"}
    assert client.get("/api/v1/rc3-blocking", params=params).json() == {"scenes": [], "rooms": ROOMS}
    env.roots.clear()
    _flip_after_check(monkeypatch, env.store, "own-series", "s-theirs")
    response = client.get("/api/v1/rc3-blocking", params=params)
    assert (response.status_code, response.json().get("detail")) == (403, SERIES_FORBIDDEN)
    assert env.roots == []


def test_every_blocking_route_maps_the_refusal():
    assert route.router.route_class is access.SeriesCheckedRoute
    assert route.router.routes and all(isinstance(r, access.SeriesCheckedRoute) for r in route.router.routes)


# --- the reader on its own -----------------------------------------------------------------------------------------------


async def _in_task(fn):
    return await asyncio.create_task(fn())


@pytest.mark.asyncio
async def test_with_no_check_recorded_the_reader_reads_the_stored_link_as_before(env):
    """A caller that made no route check (a script, a test) records nothing, so nothing is compared."""
    assert await _in_task(lambda: bible_rooms(env.store, "foreign-series")) == ROOMS
    assert env.roots == ["series/s-theirs"]


@pytest.mark.asyncio
async def test_the_reader_compares_the_link_it_reads_with_the_one_checked(env):
    async def checked_own_then_read():
        bind_checked_series("own-series", "s-own")
        env.store.projects["own-series"]["seriesId"] = "s-theirs"
        return await bible_rooms(env.store, "own-series")

    outcome = await _attempt(checked_own_then_read())
    assert isinstance(outcome, SeriesLinkChanged) and env.roots == []

    async def checked_same_then_read():
        bind_checked_series("solo", None)
        return await bible_rooms(env.store, "solo")

    assert await _attempt(checked_same_then_read()) == ROOMS
    assert env.roots == ["projects/solo"]


@pytest.mark.asyncio
async def test_any_other_failure_of_the_reader_still_gives_no_rooms(env):
    env.store.fail.add("project")
    assert await _in_task(lambda: bible_rooms(env.store, "own-series")) == {}
    assert env.roots == []
