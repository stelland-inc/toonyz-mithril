"""Shot record v2, the process its build runs in (``app/services/rc4_shot_record_v2_build.py``; independent review of
2026-12-22, M1 and L1): the same record as a build here, never a processor's worth of work beside the requests, killed when
the refresh is cancelled or too long, and gone when its caller is. Real processes, invented stories, offline and $0.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import pickle
import subprocess
import sys
import time
from datetime import UTC
from types import SimpleNamespace

import pytest
from google.api_core.datetime_helpers import DatetimeWithNanoseconds

from app.config import get_settings
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2
from app.core import rc4_shot_record_v2 as core
from app.services import rc3_world_model as world
from app.services import rc4_shot_record_v2 as service
from app.services import rc4_shot_record_v2_build as child
from tests.test_rc4_shot_record_v2_service import Store, board, settings, two

SLOW = "tests.shot_record_v2_stuck_build"  # writes its process ID where STUCK_BUILD_PID says, then never ends


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    monkeypatch.setattr(service, "_SOLVED", {})
    monkeypatch.setattr(world, "_PLANS", type(world._PLANS)())
    rc3_state_v2.register_readers()


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def until(condition, seconds=10):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.02)


def _inputs(direction=None):
    return asyncio.run(service.gather(Store(direction or two(), board()), "p", "r", "d", storyboard_id="B1",
                                      settings=settings()))


# --- the same record ----------------------------------------------------------------------------------------------------


def test_the_process_builds_the_record_a_build_here_gives(monkeypatch):
    monkeypatch.setattr(get_settings(), "rc3_state_v2_readers_enabled", True)
    direction = two()
    direction["assets"] = {"at": DatetimeWithNanoseconds(2026, 1, 2, 3, 4, 5, nanosecond=123456789, tzinfo=UTC)}
    inputs = _inputs(direction)
    record = asyncio.run(service._build(inputs))
    assert record == core.build(inputs) and record["complete"] is True and set(record["shots"]) == {"SH1", "SH2"}
    assert core.current(record, core.sources_of(inputs))  # a store's time stamp survives the way there: it settles
    assert inputs.plan_for is not None  # the caller's inputs are as they were


def test_without_the_readers_switch_the_process_registers_none_and_every_shot_is_unreadable(monkeypatch):
    monkeypatch.setattr(get_settings(), "rc3_state_v2_readers_enabled", False)
    record = asyncio.run(service._build(_inputs()))
    assert record["complete"] is False and {u["reason"] for u in record["unbuilt"]} == {core.UNREADABLE}


def test_the_switches_sent_are_this_process_s_rc3_and_rc4_ones(monkeypatch):
    monkeypatch.setattr(get_settings(), "rc4_clip_joins_enabled", True)
    sent = service._switches()
    assert sent["rc4_clip_joins_enabled"] is True and "rc3_state_v2_readers_enabled" in sent
    assert all(k.startswith(("rc3_", "rc4_")) and isinstance(v, bool) for k, v in sent.items())  # no key, no address


# --- the plans solved before ----------------------------------------------------------------------------------------------


def test_plans_go_from_one_build_to_the_next_whatever_address_the_solver_has(monkeypatch):
    monkeypatch.setattr(world, "_PLANS", type(world._PLANS)())
    solved = []

    def solver(record, inputs, aspect, previous, **how):
        solved.append(inputs["shotId"])
        return {"ok": True, "shotId": inputs["shotId"]}

    monkeypatch.setattr(world.wm, "shot_plan", solver)
    for shot in ("SH1", "SH2"):
        world._solved({"k": 1}, {"shotId": shot}, 1.5, None)
    packed = child.pack(world)
    assert [plan["shotId"] for _, plan in pickle.loads(packed)] == ["SH1", "SH2"]
    world._PLANS.clear()
    monkeypatch.setattr(world.wm, "shot_plan", lambda *args, **how: solver(*args, **how))  # another process's own
    child.unpack(world, packed)
    assert world._solved({"k": 1}, {"shotId": "SH1"}, 1.5, None) == {"ok": True, "shotId": "SH1"}
    assert solved == ["SH1", "SH2"]  # not solved a third time
    child.unpack(world, None)  # the first build of a process is handed none
    assert len(world._PLANS) == 2


def test_a_build_takes_the_caller_s_switches_and_gives_back_what_it_solved(monkeypatch):
    monkeypatch.setattr(get_settings(), "rc3_state_v2_readers_enabled", False)
    monkeypatch.setattr(get_settings(), "rc4_clip_joins_enabled", False)
    seen = {}

    def build(inputs):
        seen.update(joins=get_settings().rc4_clip_joins_enabled, readers=bool(sg._V2_READERS), kept=list(world._PLANS.values()),
                    plan=inputs.plan_for({}, {}, "SH1", None))
        world._PLANS[child._own(world) + ", new]"] = {"n": 2}
        return {"made": True}

    monkeypatch.setattr(sg, "_V2_READERS", {})
    monkeypatch.setattr(core, "build", build)
    monkeypatch.setattr(world, "plan_for", lambda *args: ("planned", args[-1]))
    sent = pickle.dumps(({"rc4_clip_joins_enabled": True, "rc3_state_v2_readers_enabled": True},
                         core.Inputs(direction={}, aspect="9:16"), pickle.dumps([(", old]", {"n": 1})])))
    record, packed = pickle.loads(child.run(sent))
    assert record == {"made": True}
    assert seen == {"joins": True, "readers": True, "kept": [{"n": 1}], "plan": ("planned", "9:16")}
    assert pickle.loads(packed) == [(", old]", {"n": 1}), (", new]", {"n": 2})]


# --- one at a time, and never past its caller ----------------------------------------------------------------------------


class Process:
    """A build process that answers with the switches, the storyboard and the plans it was handed."""

    now, most, handed, started = 0, 0, [], []

    def __init__(self, code=0):
        self.returncode, self.code = None, code

    @classmethod
    def reset(cls):
        cls.now, cls.most, cls.handed, cls.started = 0, 0, [], []

    async def communicate(self, sent):
        cls = type(self)
        cls.now += 1
        cls.most = max(cls.most, cls.now)
        _, inputs, packed = pickle.loads(sent)
        assert inputs.plan_for is None
        cls.handed.append(packed)
        await asyncio.sleep(0.01)
        cls.now -= 1
        self.returncode = self.code
        return pickle.dumps((core.build(inputs), b"plans %d" % len(cls.handed))), None


def _processes(monkeypatch, code=0):
    Process.reset()

    async def start(*args, **kwargs):
        Process.started.append((args, kwargs))
        return Process(code)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)


def test_builds_run_one_at_a_time_each_handed_the_plans_of_the_one_before(monkeypatch):
    _processes(monkeypatch)
    monkeypatch.setenv("PYTHONPATH", "/elsewhere")

    async def go():
        return await asyncio.gather(*(service.refresh(Store(two(), board()), "p", "r", f"d{i}", reason="storyboard",
                                                      storyboard_id="B1", settings=settings()) for i in range(3)))

    assert all(asyncio.run(go()))
    assert Process.most == 1 and Process.handed == [None, b"plans 1", b"plans 2"]
    args, kwargs = Process.started[0]
    assert args == (sys.executable, "-m", child.__name__, str(os.getpid()))
    assert kwargs["env"] == {**os.environ, "PYTHONPATH": service._ROOT + os.pathsep + "/elsewhere"}
    assert os.path.isdir(os.path.join(service._ROOT, "app"))
    assert all(asyncio.run(go()))  # another event loop has a turn of its own


def test_a_build_process_that_fails_stores_nothing_and_says_so(monkeypatch, caplog):
    _processes(monkeypatch, code=3)
    monkeypatch.delenv("PYTHONPATH", raising=False)
    store = Store(two(), board())
    with caplog.at_level(logging.WARNING, logger=service.__name__):
        assert asyncio.run(service.refresh(store, "p", "r", "d", reason="storyboard", storyboard_id="B1",
                                           settings=settings())) is None
    assert store.saved == {} and service._SOLVED == {}
    assert "not built (storyboard)" in caplog.text and "the build process ended with 3" in caplog.text
    assert Process.started[0][1]["env"]["PYTHONPATH"] == service._ROOT


@pytest.fixture
def stuck(monkeypatch, tmp_path):
    where = tmp_path / "pid"
    monkeypatch.setenv("STUCK_BUILD_PID", str(where))
    monkeypatch.setattr(service, "_BUILD_MODULE", SLOW)
    return where


def test_a_stop_kills_the_build_and_never_waits_for_it(stuck):
    store = Store(two(), board())

    async def serve_then_stop():
        service.refresh_later(store, "p", "r", "d", reason="storyboard", storyboard_id="B1", settings=settings())
        while not (stuck.exists() and stuck.read_text()):
            await asyncio.sleep(0.02)
        return time.monotonic()

    stopped = asyncio.run(serve_then_stop())  # the loop ends: the refresh is cancelled
    assert time.monotonic() - stopped < 5  # the stuck build would run for ten minutes
    assert gone(int(stuck.read_text())) and store.saved == {} and not service._RUNNING and not service._AGAIN


def test_a_build_past_its_limit_is_killed_and_the_next_one_can_start(stuck, monkeypatch, caplog):
    monkeypatch.setattr(service, "BUILD_LIMIT_S", 1.5)
    store = Store(two(), board())
    assert asyncio.run(service.refresh(store, "p", "r", "d", reason="storyboard", storyboard_id="B1",
                                       settings=settings())) is None
    assert gone(int(stuck.read_text())) and store.saved == {} and "not built (storyboard)" in caplog.text
    monkeypatch.setattr(service, "BUILD_LIMIT_S", 60)
    monkeypatch.setattr(service, "_BUILD_MODULE", child.__name__)
    assert asyncio.run(service.refresh(store, "p", "r", "d", reason="storyboard", storyboard_id="B1", settings=settings()))


def test_a_build_whose_caller_is_gone_ends_by_itself():
    """Its input stays open and nothing is sent: only the missing caller can end it."""
    env = {**os.environ, "PYTHONPATH": service._ROOT}
    process = subprocess.Popen([sys.executable, "-m", child.__name__, "1"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               env=env)
    try:
        assert process.wait(10) == 1
    finally:
        process.kill()
        process.communicate()


def test_the_watch_ends_the_process_only_once_the_caller_is_gone(monkeypatch):
    parents, ended = iter([7, 7, 1]), []
    monkeypatch.setattr(child, "os", SimpleNamespace(getppid=lambda: next(parents), _exit=ended.append))
    slept = []
    monkeypatch.setattr(child, "time", SimpleNamespace(sleep=slept.append))
    child._stop_with(7)
    assert ended == [1] and slept == [child._LOOK_EVERY_S] * 2


def test_the_process_takes_the_lowest_priority_and_keeps_its_answer_clean():
    """What the build prints goes to the log: the answer is the pickle alone."""
    code = ("import os, sys, json, pickle\n"
            "from app.services import rc4_shot_record_v2_build as b\n"
            "def run(sent):\n"
            "    print('noise')\n"
            "    return json.dumps({'nice': os.nice(0), 'sent': sent.decode()}).encode()\n"
            "b.run = run\n"
            f"sys.argv = ['x', '{os.getpid()}']\n"
            "b.main()\n")
    done = subprocess.run([sys.executable, "-c", code], input=b"hello", capture_output=True, timeout=30,
                          env={**os.environ, "PYTHONPATH": service._ROOT})
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {"nice": min(19, os.nice(0) + child.LOW_PRIORITY), "sent": "hello"}
    assert b"noise" in done.stderr


def test_the_priority_and_the_limit_are_as_reviewed():
    """The lowest priority there is, and half an hour: a first build of a long Direction takes minutes on the Sandbox."""
    assert child.LOW_PRIORITY == 19 and service.BUILD_LIMIT_S == 1800


def test_nothing_else_of_the_app_starts_the_build_process():
    root = os.path.join(service._ROOT, "app")
    named = [os.path.relpath(os.path.join(d, f), root) for d, _, files in os.walk(root) for f in files
             if f.endswith(".py") and "rc4_shot_record_v2_build" in open(os.path.join(d, f), encoding="utf-8").read()]
    assert sorted(named) == ["services/rc4_shot_record_v2.py", "services/rc4_shot_record_v2_build.py"]
