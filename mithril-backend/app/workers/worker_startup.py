"""Taskiq worker-process startup (RC4 SA-P4 P4-C-1).

``app.workers.broker`` attaches ``register_state_v2_readers`` to ``TaskiqEvents.WORKER_STARTUP``. Taskiq 0.12.1 runs
WORKER_STARTUP handlers in every worker process (``taskiq worker`` starts several and restarts any that die), after the
task modules are imported and before the receiver fetches its first message. The API's broker never runs them: it
would get CLIENT_STARTUP. The sandbox worker re-exports the same broker object, so it runs the same hook.

RC4 SA-P4 P4-D-4d (owner decisions AS-16, D1): the API process calls this same function from its own lifespan
(``app.main.lifespan``), before it serves any request, because accepting a staged value recomputes a v4 direction's
derived fields there. The same setting, the same 17 readers and the same gap check apply; a gap stops the API from
starting. (The ``worker startup`` wording of the log lines below is unchanged; the API logs its own line too.)

Off (``rc3_state_v2_readers_enabled``, the default): the hook returns at once, imports nothing and registers nothing,
so a stamped graph still fails closed. On: it registers every v2 reader, checks that the registry is exactly the
engine's readers, and stops the worker from starting otherwise. Importing this module registers nothing and loads no
engine.
"""

from __future__ import annotations

import logging

from taskiq import TaskiqState

from app.config import get_settings

logger = logging.getLogger(__name__)


async def register_state_v2_readers(state: TaskiqState) -> list[str]:
    """WORKER_STARTUP (and, since P4-D-4d, the API's lifespan): register the RC4 v2 readers when
    ``rc3_state_v2_readers_enabled`` is on. Returns the names registered (``[]`` when off). Raises ``RuntimeError``, so
    the worker stops before it fetches any task (and the API before it serves any request), when the registry is not
    exactly the engine's readers. Idempotent: a second run registers the same functions again."""
    if not get_settings().rc3_state_v2_readers_enabled:
        return []
    # The engine loads only here, in a worker that turned the setting on.
    from app.core import rc3_state_v2

    names = rc3_state_v2.register_readers()
    gaps = rc3_state_v2.registry_gaps()
    if gaps:
        logger.critical("RC4 v2 reader registry incomplete at worker startup; the worker will not start: %s", gaps)
        raise RuntimeError(f"RC4 v2 reader registry incomplete at worker startup: {gaps}")
    logger.info("RC4 v2 readers registered at worker startup: %d", len(names))
    return names
