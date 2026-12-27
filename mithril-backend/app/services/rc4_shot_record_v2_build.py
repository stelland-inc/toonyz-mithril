"""The build of one shadow shot record, as a process of its own (``rc4_shot_record_v2._build`` starts it and is the only
caller): ``python -m app.services.rc4_shot_record_v2_build <the caller's process ID>``.

A place plan is minutes of pure Python for a long Direction. On a thread of the API it made every request of that process
wait for the interpreter (independent review of 2026-12-22, M1); here it takes a processor nobody else waits for, at the
lowest priority. It reads one pickle from its input (the caller's switches, the record's inputs, the plans solved before) and
writes one to its output (the record, the plans solved now). It reads no store, calls no model and writes nothing else.
"""

from __future__ import annotations

import asyncio
import json
import os
import pickle
import sys
import threading
import time
from typing import Any

LOW_PRIORITY = 19
_LOOK_EVERY_S = 1.0


def _stop_with(caller: int) -> None:
    """Ends this process when its caller is gone (killed, so nothing told us): a build nobody will store."""
    while os.getppid() == caller:
        time.sleep(_LOOK_EVERY_S)
    os._exit(1)


def _own(world: Any) -> str:
    # A kept plan's key starts with the solver's address (``rc3_world_model._solved``), which each process has its own of.
    return json.dumps([id(world.wm.shot_plan)])[:-1]


def unpack(world: Any, packed: bytes | None) -> None:
    """Puts the plans of an earlier build (``pack``) in this process's plan cache."""
    for key, plan in pickle.loads(packed) if packed else ():  # noqa: S301 - from our own process
        world._PLANS[_own(world) + key] = plan


def pack(world: Any) -> bytes:
    """This process's solved plans, for the next build: ``[(key without the solver's address, plan)]``, oldest first."""
    own = _own(world)
    return pickle.dumps([(key.removeprefix(own), plan) for key, plan in world._PLANS.items()])


def run(sent: bytes) -> bytes:
    from taskiq import TaskiqState  # noqa: PLC0415

    from app.config import get_settings  # noqa: PLC0415
    from app.core import rc4_shot_record_v2 as core  # noqa: PLC0415
    from app.services import rc3_world_model as world  # noqa: PLC0415
    from app.services import rc4_shot_record_v2 as service  # noqa: PLC0415
    from app.workers.worker_startup import register_state_v2_readers  # noqa: PLC0415

    switches, inputs, packed = pickle.loads(sent)  # noqa: S301 - from the process that started this one
    settings = get_settings()
    for name, value in switches.items():
        setattr(settings, name, value)
    asyncio.run(register_state_v2_readers(TaskiqState()))  # this process's own start-up, as the API's and the worker's
    unpack(world, packed)
    inputs.plan_for = service.planner(inputs.aspect)
    record = core.build(inputs)
    return pickle.dumps((record, pack(world)))


def main() -> None:
    threading.Thread(target=_stop_with, args=(int(sys.argv[1]),), daemon=True).start()
    os.nice(LOW_PRIORITY)
    answer = os.dup(1)
    os.dup2(2, 1)  # whatever prints goes to the log, never into the answer
    sent = sys.stdin.buffer.read()
    with os.fdopen(answer, "wb") as out:
        out.write(run(sent))


if __name__ == "__main__":
    main()
