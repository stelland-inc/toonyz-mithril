"""RC4 SA-P4 P4-C-1: the RC3 v2 readers are registered at Taskiq worker startup, behind a setting that is off by default.

``app.workers.broker`` attaches ``app.workers.worker_startup.register_state_v2_readers`` to
``TaskiqEvents.WORKER_STARTUP``; Taskiq runs it in every worker process before the receiver fetches a task. Off: nothing
is imported or registered, so a stamped graph still fails closed. On: all 18 readers, each the engine's own function,
and the worker refuses to start on any gap. The API (client startup) never registers; the sandbox worker re-exports
the same broker. Offline and free: no Redis, no provider, no Firestore.
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest
from taskiq import TaskiqEvents, TaskiqState
from taskiq.receiver import Receiver

from app.config import Settings, get_settings
from app.core import rc3_profiles
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.workers import broker as broker_module
from app.workers import gpu_broker, worker_startup
from app.workers.worker_startup import register_state_v2_readers
from tests.rc4_p4f_inventory import inventory

BACKEND = Path(__file__).resolve().parents[1]
FLAG = "rc3_state_v2_readers_enabled"
ENV = "RC3_STATE_V2_READERS_ENABLED"
# CD-105 added ``handoff_facts`` (18 readers).
READERS = ["ability_events", "audio_events", "clip_checklist", "compile_performance", "compile_staging", "condition_of",
           "end_state", "episode_end_state", "handoff_facts", "initial_state", "keyframe_checklist", "ledger_events",
           "look_for_shot", "names_for_shot", "places_for_shot", "shot_spec", "vocal_events", "walk"]


@pytest.fixture
def registry(monkeypatch):
    """An empty, isolated v2 registry, restored after the test."""
    monkeypatch.setattr(sg, "_V2_READERS", {})
    return sg._V2_READERS


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setattr(get_settings(), FLAG, True)


@pytest.fixture
def worker(monkeypatch):
    """The production broker, in worker mode for this test only."""
    monkeypatch.setattr(broker_module.broker, "is_worker_process", True)
    return broker_module.broker


def _run(coro):
    return asyncio.run(coro)


def _fresh(code: str, enabled_flag: bool | None) -> subprocess.CompletedProcess:
    """``code`` in a new Python process, with the setting's environment variable set or removed."""
    env = {k: v for k, v in os.environ.items() if k != ENV}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if enabled_flag is not None:
        env[ENV] = "true" if enabled_flag else "false"
    return subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, env=env,
                          check=False)


def _assert_exact(registered):
    assert sorted(registered) == READERS and len(registered) == 18
    for name in READERS:
        assert registered[name] is v2._READERS[name], name
    assert "check" not in registered


# --- T1: the setting --------------------------------------------------------------------------------------------


def test_the_setting_is_a_boolean_that_defaults_to_off(monkeypatch):
    field = Settings.model_fields[FLAG]
    assert field.annotation is bool and field.default is False
    monkeypatch.delenv(ENV, raising=False)
    assert Settings(_env_file=None).rc3_state_v2_readers_enabled is False
    assert get_settings().rc3_state_v2_readers_enabled is False  # this test run: off unless a test overrides it


@pytest.mark.parametrize("value,expected", [("true", True), ("1", True), ("false", False), ("0", False)])
def test_the_environment_variable_maps_to_the_setting(monkeypatch, value, expected):
    monkeypatch.setenv(ENV, value)
    assert Settings(_env_file=None).rc3_state_v2_readers_enabled is expected


@pytest.mark.parametrize("profile", sorted(rc3_profiles.PROFILES))
def test_no_quality_profile_turns_it_on(monkeypatch, profile):
    monkeypatch.delenv(ENV, raising=False)
    assert FLAG not in rc3_profiles.PROFILES[profile] and FLAG not in rc3_profiles.PROFILE_KEYS
    assert Settings(_env_file=None, rc3_quality_profile=profile).rc3_state_v2_readers_enabled is False


# --- T2: off -----------------------------------------------------------------------------------------------------


def test_off_the_hook_registers_nothing(registry, monkeypatch):
    monkeypatch.setattr(get_settings(), FLAG, False)
    assert _run(register_state_v2_readers(TaskiqState())) == []
    assert registry == {}


@pytest.mark.parametrize("flag", [None, False])
def test_off_a_worker_startup_neither_registers_nor_loads_the_engine(flag):
    code = ("import asyncio, sys\n"
            "from app.workers.broker import broker\n"
            "import app.workers.tasks\n"
            "from app.core import rc3_scene_graph as sg\n"
            "broker.is_worker_process = True\n"
            "asyncio.run(broker.startup())\n"
            "assert sg._V2_READERS == {}, sg._V2_READERS\n"
            "assert 'app.core.rc3_state_v2' not in sys.modules, 'the engine was imported with the setting off'\n"
            "print('off')\n")
    done = _fresh(code, flag)
    assert done.returncode == 0 and done.stdout.strip() == "off", done.stderr


# --- T3: on ------------------------------------------------------------------------------------------------------


def test_on_the_hook_registers_exactly_the_18_readers(registry, enabled):
    assert _run(register_state_v2_readers(TaskiqState())) == READERS
    _assert_exact(registry)
    assert v2.registry_gaps() == []


# --- T4: the production broker's worker startup, and the client (API) startup -----------------------------------


@pytest.mark.parametrize("flag,expected", [(True, "client 0, worker 18, engine True"),
                                           (False, "client 0, worker 0, engine False")])
def test_the_production_broker_registers_at_worker_startup_only(flag, expected):
    code = ("import asyncio, sys\n"
            "from app.workers.broker import broker\n"
            "import app.workers.tasks\n"
            "from app.core import rc3_scene_graph as sg\n"
            "assert sg._V2_READERS == {} and broker.is_worker_process is False\n"
            "asyncio.run(broker.startup())  # the API's path: CLIENT_STARTUP\n"
            "client = len(sg._V2_READERS)\n"
            "broker.is_worker_process = True  # what `taskiq worker` sets before startup\n"
            "asyncio.run(broker.startup())\n"
            "worker = len(sg._V2_READERS)\n"
            "if worker:\n"
            "    from app.core import rc3_state_v2\n"
            "    assert all(sg._V2_READERS[n] is f for n, f in rc3_state_v2._READERS.items())\n"
            "print(f\"client {client}, worker {worker}, engine {'app.core.rc3_state_v2' in sys.modules}\")\n")
    done = _fresh(code, flag)
    assert done.returncode == 0 and done.stdout.strip() == expected, (done.stdout, done.stderr)


def test_client_startup_never_registers(registry, enabled, monkeypatch):
    monkeypatch.setattr(broker_module.broker, "is_worker_process", False)
    _run(broker_module.broker.startup())
    assert registry == {}


# --- T5: registered before the first fetch ------------------------------------------------------------------------


def test_registration_completes_before_taskiq_fetches_the_first_message(registry, enabled, worker, monkeypatch):
    """Taskiq's own receiver: ``listen()`` runs the broker's startup, then fetches. The fake fetch records the registry
    it sees, then ends the stream."""
    finish = asyncio.Event()
    seen: list[dict] = []

    async def first_fetch():
        seen.append(dict(sg._V2_READERS))
        finish.set()
        return
        yield  # an async generator, as ``broker.listen()`` is

    monkeypatch.setattr(worker, "listen", first_fetch)
    _run(Receiver(broker=worker).listen(finish))
    assert len(seen) == 1
    _assert_exact(seen[0])


# --- T6: one hook, on WORKER_STARTUP of the CPU broker only --------------------------------------------------------


def test_the_hook_is_attached_once_to_worker_startup_only():
    handlers = broker_module.broker.event_handlers
    assert handlers[TaskiqEvents.WORKER_STARTUP] == [register_state_v2_readers]
    for event in (TaskiqEvents.CLIENT_STARTUP, TaskiqEvents.WORKER_SHUTDOWN, TaskiqEvents.CLIENT_SHUTDOWN):
        assert register_state_v2_readers not in handlers[event], event
    for gpu in (gpu_broker.gpu_broker_vlm, gpu_broker.gpu_broker_light):
        assert gpu is not broker_module.broker
        assert not any(register_state_v2_readers in hs for hs in gpu.event_handlers.values())


# --- T7: an incomplete or corrupted registry stops the worker ------------------------------------------------------


def _skip(name):
    real = sg.register_v2_reader

    def register(n, reader):
        if n != name:
            real(n, reader)
    return register


def _wrong(name):
    real = sg.register_v2_reader

    def register(n, reader):
        real(n, (lambda *a, **k: None) if n == name else reader)
    return register


@pytest.mark.parametrize("corrupt,gap", [
    (lambda mp, reg: mp.setattr(sg, "register_v2_reader", _skip("walk")), "walk: not registered"),
    (lambda mp, reg: mp.setattr(sg, "register_v2_reader", _wrong("shot_spec")),
     "shot_spec: registered to another function"),
    (lambda mp, reg: reg.update(check=lambda *a, **k: None), "check: registered, but no v2 reader has this name"),
])
def test_an_incomplete_registry_fails_worker_startup_and_logs_critical(registry, enabled, worker, monkeypatch, caplog,
                                                                       corrupt, gap):
    corrupt(monkeypatch, registry)
    caplog.set_level(logging.INFO, logger=worker_startup.__name__)
    with pytest.raises(RuntimeError, match="registry incomplete") as raised:
        _run(worker.startup())
    assert gap in str(raised.value)
    critical = [r for r in caplog.records if r.name == worker_startup.__name__ and r.levelno == logging.CRITICAL]
    assert len(critical) == 1 and gap in critical[0].getMessage()
    assert not any(r.levelno == logging.INFO for r in caplog.records if r.name == worker_startup.__name__)


def test_a_failed_startup_never_reaches_the_first_fetch(registry, enabled, worker, monkeypatch):
    monkeypatch.setattr(sg, "register_v2_reader", _skip("walk"))
    fetched = []

    async def first_fetch():
        fetched.append(True)
        return
        yield

    monkeypatch.setattr(worker, "listen", first_fetch)
    with pytest.raises(RuntimeError, match="registry incomplete"):
        _run(Receiver(broker=worker).listen(asyncio.Event()))
    assert fetched == []


def test_registry_gaps_is_empty_only_for_exactly_the_engines_readers(registry):
    assert v2.registry_gaps() == [f"{n}: not registered" for n in READERS]
    v2.register_readers()
    assert v2.registry_gaps() == []
    registry["walk"] = v2._READERS["shot_spec"]
    registry["check"] = v2._READERS["walk"]
    assert v2.registry_gaps() == ["walk: registered to another function",
                                  "check: registered, but no v2 reader has this name"]
    del registry["check"], registry["names_for_shot"]
    registry["walk"] = v2._READERS["walk"]
    assert v2.registry_gaps() == ["names_for_shot: not registered"]


def test_registry_gaps_reads_no_graph():
    tree_source = Path(v2.__file__).read_text()
    start = tree_source.index("def registry_gaps")
    body = tree_source[start:tree_source.index("\n\n\n", start)]
    for key in ("graph", "sceneGraphs", "events", "entry", "in_frame", "performances", "stamp"):
        assert f'"{key}"' not in body, key
    assert "_V2_READERS" in body and "_READERS" in body


# --- T8: idempotent ----------------------------------------------------------------------------------------------


def test_repeated_startup_is_idempotent(registry, enabled, worker, caplog):
    caplog.set_level(logging.INFO, logger=worker_startup.__name__)
    first = _run(register_state_v2_readers(TaskiqState()))
    snapshot = dict(registry)
    _run(worker.startup())
    _run(worker.startup())
    assert first == READERS and registry == snapshot
    _assert_exact(registry)
    infos = [r.getMessage() for r in caplog.records if r.name == worker_startup.__name__]
    assert infos == ["RC4 v2 readers registered at worker startup: 18"] * 3


# --- T9 and T10: the sandbox worker, and imports ------------------------------------------------------------------

SANDBOX = ("import asyncio, sys\n"
           "import sandbox.guard\n"
           "sandbox.guard.enforce = lambda: None  # stubbed in this process only: the real guard makes an STS call\n"
           "import sandbox.broker\n"
           "import app.workers.tasks\n"
           "from app.workers import broker as prod\n"
           "from app.workers.worker_startup import register_state_v2_readers\n"
           "from taskiq import TaskiqEvents\n"
           "from app.core import rc3_scene_graph as sg\n"
           "assert sandbox.broker.broker is prod.broker\n"
           "assert sandbox.broker.broker.event_handlers[TaskiqEvents.WORKER_STARTUP] == [register_state_v2_readers]\n"
           "imported = len(sg._V2_READERS), 'app.core.rc3_state_v2' in sys.modules\n"
           "sandbox.broker.broker.is_worker_process = True\n"
           "asyncio.run(sandbox.broker.broker.startup())\n"
           "print(f\"import {imported[0]} {imported[1]}, startup {len(sg._V2_READERS)}\")\n")


@pytest.mark.parametrize("flag,expected", [(True, "import 0 False, startup 18"), (False, "import 0 False, startup 0")])
def test_the_sandbox_worker_shares_the_broker_and_follows_the_setting(flag, expected):
    done = _fresh(SANDBOX, flag)
    assert done.returncode == 0 and done.stdout.strip() == expected, (done.stdout, done.stderr)


def test_importing_the_broker_the_tasks_and_the_sandbox_broker_registers_nothing_even_when_on():
    code = ("import sys\n"
            "import sandbox.guard\n"
            "sandbox.guard.enforce = lambda: None\n"
            "import app.workers.broker, app.workers.tasks, app.workers.worker_startup, sandbox.broker\n"
            "from app.core import rc3_scene_graph as sg\n"
            "from app.config import get_settings\n"
            "assert get_settings().rc3_state_v2_readers_enabled is True\n"
            "assert sg._V2_READERS == {}, sg._V2_READERS\n"
            "assert 'app.core.rc3_state_v2' not in sys.modules\n"
            "print('isolated')\n")
    done = _fresh(code, True)
    assert done.returncode == 0 and done.stdout.strip() == "isolated", done.stderr


# --- T11: the P4-F closure ---------------------------------------------------------------------------------------


def test_the_closure_inventory_does_not_see_the_startup_hook():
    """The hook registers readers (the engine's dispatch configuration) and reads no scene-graph state: it is not in
    the inventory, so the P4-F closure classification is unchanged."""
    found = inventory()
    for module in ("app/workers/worker_startup.py", "app/workers/broker.py", "app/config.py"):
        assert not any(key.startswith(module + "::") for key in found), module
