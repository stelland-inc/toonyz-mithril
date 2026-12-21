"""Shot record v2, runtime readiness (phase 3): where the record is made and how it is kept current.

- The viewpoint route (Slice 3, ``rc4_fact_gate_enabled``) starts a background refresh once a stand is written, never
  after a refused or failed write, never holding or changing its answer; off, nothing is read, built or stored.
- The processes that start refreshes (the API's routes and the Taskiq workers) both register the v2 scene readers
  through the one startup hook (``worker_startup.register_state_v2_readers``, ``rc3_state_v2_readers_enabled``). With it
  on, a stamped scene is read and the record is complete; without readers it is explicitly unbuilt (``unreadable``); the
  record never changes the registry.
- A refresh cut short by the process stopping writes nothing and leaves no task behind.

Invented scenes only (Mina and Jun), an in-memory store, offline and $0.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import threading
import time

import pytest
from fastapi import HTTPException
from taskiq import TaskiqEvents, TaskiqState

from app.config import get_settings
from app.core import rc3_scene_graph as sg
from app.core import rc4_shot_record_v2 as core
from app.services import rc4_shot_record_v2 as service
from tests import test_rc3_api_reader_registration as api_registration
from tests import test_rc4_slice3_direction_facts as slice3
from tests.test_rc4_fact_gate import _scene
from tests.test_rc4_shot_record import SAID
from tests.test_rc4_shot_record_v2_service import Store, board, settings, two
from tests.test_rc4_slice3_direction_facts import SH07, _fake_reads

IDS = ("p1", "r1", "d1")
# the fixtures of the modules whose setups these tests share (the v2 readers and place reads; an isolated registry and
# the API's lifespan with the scheduler's loops replaced)
registered = slice3.registered
registry, loops, _serve = api_registration.registry, api_registration.loops, api_registration._serve


class User:
    uid = "owner-1"


@pytest.fixture(autouse=True)
def names(monkeypatch):
    monkeypatch.setattr(service.rc3_script, "entity_names", lambda pack: SAID)


@pytest.fixture(autouse=True)
def nothing_left():
    yield
    assert not service._RUNNING and not service._AGAIN  # no test leaves a refresh behind


class RouteStore(Store):
    """The run service as both the viewpoint route and the record use it: the Direction is written in place."""

    def __init__(self, direction, written=True):
        super().__init__(direction)
        self.written, self.writes = written, 0

    async def transact_direction(self, *args):
        self.calls.append("transact_direction")
        fields = args[-1](copy.deepcopy(self.direction))
        if not self.written or fields is None:
            return None
        self.writes += 1
        self.direction = {**self.direction, **fields}
        return fields


def _route(monkeypatch, store, *, v2=False, extra=None):
    from app.api.routes import rc3_direction_jobs as route

    async def decider(project_id, user):
        return None

    _fake_reads(monkeypatch)
    monkeypatch.setattr(get_settings(), "rc4_fact_gate_enabled", True)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: store)
    monkeypatch.setattr(route, "require_project_access", decider)
    chosen = settings(v2=v2, rc4_fact_gate_enabled=True, **(extra or {}))
    monkeypatch.setattr(service, "get_settings", lambda: chosen)
    return route


def _ask(route, store, stand, shot=SH07, digest=None):
    return route.set_rc3_viewpoint(route.Rc3ViewpointRequest(
        project_id=IDS[0], run_id=IDS[1], direction_id=IDS[2],
        base_digest=digest if digest is not None else store.direction["directionDigest"], shot_id=shot, stand=stand),
        User())


async def _settled():
    while service._RUNNING:
        await asyncio.gather(*list(service._RUNNING.values()), return_exceptions=True)
        await asyncio.sleep(0)


# --- 1. the viewpoint route ---------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_written_stand_starts_one_refresh_after_the_write(monkeypatch, registered):
    store = RouteStore(_scene())
    route = _route(monkeypatch, store)
    asked = []
    monkeypatch.setattr(route.rc4_shot_record_v2, "refresh_later",
                        lambda runs, *ids, **kw: asked.append((runs, ids, kw, store.writes)))
    out = await _ask(route, store, "C_MINA")
    assert asked == [(store, IDS, {"reason": "viewpoint"}, 1)]  # once, the route's own service, after the write
    assert out["camera"]["zone"] == "zone_entry"


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["unknown_stand", "old_digest", "no_shot", "write_refused", "switch_off"])
async def test_a_refused_or_failed_stand_starts_no_refresh(monkeypatch, registered, case):
    store = RouteStore(_scene(), written=case != "write_refused")
    route = _route(monkeypatch, store)
    asked = []
    monkeypatch.setattr(route.rc4_shot_record_v2, "refresh_later", lambda *a, **kw: asked.append(a))
    if case == "switch_off":
        monkeypatch.setattr(get_settings(), "rc4_fact_gate_enabled", False)
    stand, shot, digest = {"unknown_stand": ("zone_nowhere", SH07, None), "old_digest": ("C_MINA", SH07, "old"),
                           "no_shot": ("C_MINA", "SH_NONE", None)}.get(case, ("C_MINA", SH07, None))
    with pytest.raises(HTTPException) as refused:
        await _ask(route, store, stand, shot, digest)
    assert refused.value.status_code in (404, 409, 422, 400)
    assert asked == [] and store.writes == 0


@pytest.mark.asyncio
async def test_off_the_route_reads_builds_and_stores_no_record_and_answers_the_same(monkeypatch, registered):
    answers = []
    for v2 in (False, True):
        store = RouteStore(_scene())
        route = _route(monkeypatch, store, v2=v2)
        answers.append(await _ask(route, store, "C_MINA"))
        if not v2:
            await asyncio.sleep(0)
            assert not service._RUNNING and store.saved == {}
            assert not {c for c in store.calls} - {"transact_direction", "get_direction"}  # the route's own reads only
        await _settled()
    for a in answers:
        for stand in a["viewpoints"].values():
            stand.pop("at")
    assert answers[0] == answers[1]  # the record never changes the route's answer


@pytest.mark.asyncio
async def test_with_the_switch_on_the_stored_record_is_made_from_the_latest_stand(monkeypatch, registered):
    store = RouteStore(_scene())
    route = _route(monkeypatch, store, v2=True)
    for stand in ("C_MINA", "zone_hallway", "C_MINA"):  # three edits in a row, while the first refresh runs
        await _ask(route, store, stand)
    await _settled()
    record = store.saved[service.NO_STORYBOARD]
    assert record["reason"] == "viewpoint" and record["builder"] == core.BUILDER
    assert store.direction["viewpoints"][SH07]["stand"] == "C_MINA"
    now = await service.read(store, *IDS, settings=service.get_settings())
    assert now["current"] is True and now["staleBecause"] == []  # built from the stands as they ended, not older ones
    # the fact-gate path is not resolved by the record: it says so and is never complete (section 4)
    assert record["complete"] is False and "fact_gate_path" in record["limits"]


@pytest.mark.asyncio
async def test_repeated_stands_build_one_at_a_time_and_the_last_build_reads_the_last_stand(monkeypatch, registered):
    store = RouteStore(_scene())
    route = _route(monkeypatch, store, v2=True)
    seen, running = [], {"now": 0, "most": 0}
    real = service._build

    def build(inputs):
        running["now"] += 1
        running["most"] = max(running["most"], running["now"])
        seen.append(inputs.direction["viewpoints"][SH07]["stand"])
        time.sleep(0.02)
        running["now"] -= 1
        return real(inputs)

    monkeypatch.setattr(service, "_build", build)
    for stand in ("C_MINA", "zone_hallway", "zone_entry", "C_MINA", "zone_hallway"):
        await _ask(route, store, stand)
    await _settled()
    assert running["most"] == 1 and len(seen) <= 3  # the first, then one more with the newest inputs (maybe one between)
    assert seen[-1] == "zone_hallway"  # the last build read the last stand written


@pytest.mark.asyncio
async def test_a_refresh_that_fails_leaves_the_stand_written_and_the_answer_unchanged(monkeypatch, registered, caplog):
    class Broken(RouteStore):
        async def get_run(self, *ids):
            raise RuntimeError("store down")

    store = Broken(_scene())
    route = _route(monkeypatch, store, v2=True)
    out = await _ask(route, store, "C_MINA")
    await _settled()
    assert out["viewpoints"][SH07]["stand"] == "C_MINA" and store.writes == 1 and store.saved == {}
    assert "not built (viewpoint)" in caplog.text


@pytest.mark.asyncio
@pytest.mark.filterwarnings("error::RuntimeWarning")  # the refresh it could not start is closed, never left unawaited
async def test_a_refresh_that_cannot_start_never_fails_the_route(monkeypatch, registered):
    store = RouteStore(_scene())
    route = _route(monkeypatch, store, v2=True)

    made = []
    real_refresh = service.refresh

    def counted(*args, **kwargs):
        made.append(real_refresh(*args, **kwargs))
        return made[-1]

    def no_task(*args, **kwargs):
        raise RuntimeError("no loop")

    monkeypatch.setattr(service, "refresh", counted)
    loop = asyncio.get_running_loop()
    loop.create_task = no_task  # the loop's own method shadowed for this one call, then given back
    try:
        out = await _ask(route, store, "C_MINA")
    finally:
        del loop.create_task
    assert out["viewpoints"][SH07]["stand"] == "C_MINA" and not service._RUNNING
    # The refresh that found no loop to take it was closed there and then, never left for the collector to warn about.
    assert len(made) == 1 and inspect.getcoroutinestate(made[0]) == inspect.CORO_CLOSED


# --- 2. the processes that build the record -----------------------------------------------------------------------------


def _build_in_this_process():
    store = Store(two(), board())
    return asyncio.run(service.refresh(store, "p", "r", "d", reason="storyboard", storyboard_id="B1", settings=settings()))


def test_the_api_process_reads_a_stamped_scene_once_its_lifespan_registered_the_readers(monkeypatch, registry, loops):
    monkeypatch.setattr(get_settings(), "rc3_state_v2_readers_enabled", True)  # the demo's and the Sandbox's setting

    before = _serve(lambda: dict(sg._V2_READERS))
    assert before and loops[0].startswith("registered")  # the API's lifespan registered them before serving anything
    record = _build_in_this_process()  # what a route's refresh builds in that process (the registry its lifespan left)
    assert record["complete"] is True and record["unbuilt"] == [] and record["order"] == ["SH1", "SH2"]
    assert dict(sg._V2_READERS) == before  # building changed nothing in the registry


def test_a_worker_process_reads_a_stamped_scene_once_its_startup_hook_ran(monkeypatch, registry):
    from app.workers import broker as broker_module

    monkeypatch.setattr(get_settings(), "rc3_state_v2_readers_enabled", True)
    for hook in broker_module.broker.event_handlers[TaskiqEvents.WORKER_STARTUP]:  # as Taskiq runs them
        asyncio.run(hook(TaskiqState()))
    before = dict(sg._V2_READERS)
    record = _build_in_this_process()
    assert record["complete"] is True and record["unbuilt"] == []
    assert dict(sg._V2_READERS) == before


def test_a_process_without_the_readers_records_every_shot_as_unreadable_and_registers_nothing(monkeypatch, registry):
    monkeypatch.setattr(get_settings(), "rc3_state_v2_readers_enabled", False)
    from app.workers.worker_startup import register_state_v2_readers

    assert asyncio.run(register_state_v2_readers(TaskiqState())) == []  # off: the hook registers nothing
    record = _build_in_this_process()
    assert record["complete"] is False and record["order"] == []
    assert {u["reason"] for u in record["unbuilt"]} == {core.UNREADABLE}  # explicit, never guessed
    assert sg._V2_READERS == {}  # and the record did not register them either


def test_the_service_never_imports_the_registration():
    import inspect

    source = inspect.getsource(service)
    assert "register_readers(" not in source.replace("``rc3_state_v2.register_readers``", "")
    assert "worker_startup" not in source


# --- 3. a process that stops ----------------------------------------------------------------------------------------------


def test_a_refresh_cut_short_by_the_process_stopping_writes_nothing_and_leaves_nothing(monkeypatch):
    from app.core import rc3_state_v2

    monkeypatch.setattr(sg, "_V2_READERS", {})
    rc3_state_v2.register_readers()
    started, release = threading.Event(), threading.Event()
    real = service._build

    def slow(inputs):
        started.set()
        release.wait(5)
        return real(inputs)

    monkeypatch.setattr(service, "_build", slow)
    store = Store(two(), board())

    async def serve_then_stop():
        service.refresh_later(store, "p", "r", "d", reason="storyboard", storyboard_id="B1", settings=settings())
        service.refresh_later(store, "p", "r", "d", reason="storyboard_edit", storyboard_id="B1", settings=settings())
        while not started.is_set():
            await asyncio.sleep(0.005)
        # returning ends the loop: asyncio.run cancels the refresh, as a worker or the API shutting down does

    asyncio.run(serve_then_stop())
    assert not service._RUNNING and not service._AGAIN  # nothing left behind, the waiting ask dropped too
    release.set()
    service._BUILDER.submit(lambda: None).result(5)  # the build thread finishes its shot and is free again
    assert store.saved == {}  # the cut-short build was never written
    # the next process (or loop) starts afresh
    later = asyncio.run(service.refresh(store, "p", "r", "d", reason="storyboard", storyboard_id="B1", settings=settings()))
    assert later["complete"] is True and store.saved[later["storyboardId"]]["reason"] == "storyboard"


def test_the_viewpoint_route_s_service_is_the_record_store_the_other_routes_pass(monkeypatch):
    """The routes all hand ``refresh_later`` the run service (the same repository the workers use), never a copy."""
    import inspect

    from app.api.routes import rc3_approvals, rc3_direction_jobs, rc3_storyboard_jobs

    for module in (rc3_approvals, rc3_storyboard_jobs, rc3_direction_jobs):
        src = inspect.getsource(module)
        for call in [line for line in src.splitlines() if "rc4_shot_record_v2.refresh_later(" in line]:
            assert call.strip().startswith("rc4_shot_record_v2.refresh_later(service,"), call


def test_settings_default_both_record_switches_off():
    from app.config import Settings

    fields = Settings.model_fields
    assert fields["rc4_shot_record_v2_enabled"].default is False and fields["rc4_shot_record_enabled"].default is False
