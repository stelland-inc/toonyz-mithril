"""RC4 SA-P4 P4-D-4d (owner decisions AS-16, D1): the API process registers the v2 readers in its lifespan.

``app.main.lifespan`` calls the worker's own startup hook (``worker_startup.register_state_v2_readers``) before it
serves any request:
- **Off** (``rc3_state_v2_readers_enabled``, the default): nothing is imported or registered, so a stamped graph still
  fails closed.
- **On:** all 18 readers, each the engine's own function, and the API refuses to start on any gap, as a worker does.
- Importing the API registers nothing, and the sandbox API serves the same app.

Offline and free: the scheduler's loops are replaced, and there is no Redis, provider or Firestore.
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import main
from app.config import get_settings
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.services import scheduler
from tests.test_rc3_worker_startup_registration import READERS, _assert_exact

BACKEND = Path(__file__).resolve().parents[1]
FLAG = "rc3_state_v2_readers_enabled"
ENV = "RC3_STATE_V2_READERS_ENABLED"


@pytest.fixture
def registry(monkeypatch):
    """An empty, isolated v2 registry, restored after the test."""
    monkeypatch.setattr(sg, "_V2_READERS", {})
    return sg._V2_READERS


@pytest.fixture
def loops(monkeypatch):
    """The scheduler's loops replaced: ``events`` records the order of registration and of the loops' start."""
    events: list[str] = []
    real = main.register_state_v2_readers

    async def register(state):
        names = await real(state)
        events.append(f"registered {len(names)}")
        return names

    monkeypatch.setattr(main, "register_state_v2_readers", register)
    monkeypatch.setattr(scheduler, "start_background_tasks", lambda: events.append("loops started") or [])

    async def stop(tasks):
        events.append("loops stopped")

    monkeypatch.setattr(scheduler, "stop_background_tasks", stop)
    return events


def _serve(check=None):
    """Run the API's lifespan around ``check`` (what is true while it serves)."""

    async def run():
        async with main.lifespan(main.app):
            return check() if check else None

    return asyncio.run(run())


def _fresh(code: str, enabled: bool) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != ENV}
    env.update({"PYTHONDONTWRITEBYTECODE": "1", ENV: "true" if enabled else "false"})
    return subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, env=env,
                          check=False)


SERVE = (
    "import asyncio, sys\n"
    "from app.services import scheduler\n"
    "scheduler.start_background_tasks = lambda: []\n"
    "async def stop(tasks): pass\n"
    "scheduler.stop_background_tasks = stop\n"
    "from app import main\n"
    "import app.core.rc3_scene_graph as sg\n"
    "assert sg._V2_READERS == {} and 'app.core.rc3_state_v2' not in sys.modules, 'importing the API registered'\n"
    "async def serve():\n"
    "    async with main.lifespan(main.app):\n"
    "        print(sorted(sg._V2_READERS), 'app.core.rc3_state_v2' in sys.modules)\n"
    "asyncio.run(serve())\n"
)


# --- off ----------------------------------------------------------------------------------------------------------------


def test_off_the_api_registers_nothing(registry, loops, monkeypatch):
    monkeypatch.setattr(get_settings(), FLAG, False)
    assert _serve(lambda: dict(sg._V2_READERS)) == {}
    assert loops == ["registered 0", "loops started", "loops stopped"]


def test_off_a_fresh_api_process_never_loads_the_engine():
    done = _fresh(SERVE, enabled=False)
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip().splitlines()[-1] == "[] False"


# --- on -----------------------------------------------------------------------------------------------------------------


def test_on_the_api_registers_exactly_the_18_readers_before_it_serves(registry, loops, monkeypatch):
    monkeypatch.setattr(get_settings(), FLAG, True)
    seen = _serve(lambda: (dict(sg._V2_READERS), v2.registry_gaps()))
    _assert_exact(seen[0])
    assert seen[1] == []
    assert loops == ["registered 18", "loops started", "loops stopped"]  # before anything else starts


def test_on_a_fresh_api_process_registers_the_engine_s_readers():
    done = _fresh(SERVE, enabled=True)
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip().splitlines()[-1] == f"{READERS} True"


def test_a_gap_stops_the_api_before_it_serves(registry, loops, monkeypatch, caplog):
    monkeypatch.setattr(get_settings(), FLAG, True)
    monkeypatch.setattr(v2, "registry_gaps", lambda: ["walk: not registered"])
    with caplog.at_level(logging.CRITICAL), pytest.raises(RuntimeError, match="registry incomplete"):
        _serve(lambda: pytest.fail("the API served with an incomplete registry"))
    assert loops == []  # no loop ever started
    assert any(r.levelno == logging.CRITICAL and "the API will not start" in r.getMessage() for r in caplog.records)


def test_repeated_startup_is_idempotent(registry, loops, monkeypatch):
    monkeypatch.setattr(get_settings(), FLAG, True)
    first = _serve(lambda: dict(sg._V2_READERS))
    second = _serve(lambda: dict(sg._V2_READERS))
    assert first == second
    _assert_exact(second)


# --- the API's own import, and the sandbox API ------------------------------------------------------------------------


def test_importing_the_api_registers_nothing_even_when_on():
    code = ("import sys\nfrom app import main\nimport app.core.rc3_scene_graph as sg\n"
            "print(sg._V2_READERS == {}, 'app.core.rc3_state_v2' in sys.modules)\n")
    done = _fresh(code, enabled=True)
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip().splitlines()[-1] == "True False"


def test_the_sandbox_api_serves_this_same_app_and_lifespan():
    source = (BACKEND / "sandbox" / "main.py").read_text()
    assert "from app.main import app" in source  # uvicorn sandbox.main:app runs app.main's lifespan
